// MetalFXFrameGen.swift — the vendor baseline (frameGenMode METALFX): Apple's MetalFX frame interpolation
// (MTLFXFrameInterpolator, iOS 26) in the same slot structure as FUSION — on a render slot with a previous rendered
// frame it generates gen(k-1, k) from the HDR frames k-1 and k and presents it; the real frame k follows on the next
// slot. All GPU, no CPU wait. Inputs it gets from the engine, like the FUSION path:
//  - motion: the scene pass's aux motion (px per 60 Hz tick, +y down, object cores only) completed with the camera
//    motion on the background by fxMotion (FrameGen.metal); MetalFX wants vectors pointing from a pixel back to where
//    it was in the previous frame, i.e. × −(ticks between rendered frames) via motionVectorScaleX/Y;
//  - depth: a constant (the scene is 2D, so no disocclusion cue beyond the colours);
//  - colour: by default the frames as presented (tonemapped, 8-bit — what shipped frame generation interpolates, and
//    what FUSION gets): each rendered frame is tonemapped into `ldr[slot]` first and the output is presented as is.
//    `-mfxHDR 1` instead interpolates the HDR frames (rgba16f) and tonemaps the output (the 2026-10-02 runs A/B).
// Diagnostics (2026-10-13, to-do 6(d)): `-fgProfile 1` records per-pass GPU spans of each MetalFX frame (scene = scene+aux
// + bloom + the LDR tonemap, metalfx = motion build + the interpolator, present; total) in frameGenBackend.gpuProfileMs, the
// same way FrameGenerator does for FUSION; `-fgDumpFrom/-fgDumpCount` dump the generated frame (+ its two LDR inputs) as
// `gen.rgba8` / `f0.rgba8` / `f1.rgba8` + meta.json (backend METALFX) into <job>/fgdump/gen-<tick>/ for
// `python -m nsfg.verify_runtime --capture …` (PSNR vs the real frame; LDR mode only — the HDR mode's output is not the
// presented image until the present pass tonemaps it).
import Metal
import QuartzCore

/// Per-pass GPU spans and the verification dump shared by the two iOS frame-generation backends.
enum FgDiagnostics {
    static func stats(_ v: [Double]) -> [String: Any] {
        func r(_ x: Double) -> Double { (x * 1000).rounded() / 1000 }
        let s = v.sorted(); let n = s.count
        func pct(_ p: Double) -> Double { n == 0 ? 0 : s[min(n - 1, Int((Double(n - 1) * p).rounded()))] }
        return ["count": n, "p50": r(pct(0.5)), "p95": r(pct(0.95)), "mean": r(n == 0 ? 0 : v.reduce(0, +) / Double(n)), "min": r(s.first ?? 0), "max": r(s.last ?? 0)]
    }
}
#if canImport(MetalFX)   // not in the iOS Simulator SDK: a stub below reports the backend unavailable there
import MetalFX

final class MetalFXFrameGen {
    let width: Int, height: Int
    let generated: MTLTexture              // output (private): LDR → presented as is; HDR → tonemapped by the present pass
    let hdr: Bool                          // interpolate the HDR frames instead of the presented LDR ones
    let ldr: [MTLTexture]                  // LDR mode: per slot, the rendered frame as presented (tonemapped)
    private let interpolator: AnyObject          // MTLFXFrameInterpolator (iOS 26; the app's deployment target is lower)
    private let motion: MTLTexture         // rg16f, px per tick: object mv or camera motion
    private let depth: MTLTexture          // depth32Float, cleared once
    private let motionPipeline: MTLComputePipelineState
    var prepared = [false, false]          // slot holds a rendered frame of the current job
    private var needsReset = true
    private let createMs: Double
    private let lock = NSLock()
    private var profile: [String: [Double]] = [:]   // -fgProfile: GPU ms per pass of each MetalFX frame (Renderer splits)
    private(set) var dump: FrameGenerator.DumpRequest?
    private(set) var dumped = 0

    enum MFXError: Error, CustomStringConvertible {
        case unavailable(String)
        var description: String { if case .unavailable(let m) = self { return m }; return "?" }
    }

    init(device: MTLDevice, library: MTLLibrary, queue: MTLCommandQueue, width: Int, height: Int, hdrFormat: MTLPixelFormat,
         ldrFormat: MTLPixelFormat, hdr: Bool) throws {
        self.width = width; self.height = height; self.hdr = hdr
        let colorFormat = hdr ? hdrFormat : ldrFormat
        let t0 = CACurrentMediaTime()
        guard #available(iOS 26.0, *) else { throw MFXError.unavailable("MetalFX frame interpolation needs iOS 26") }
        guard MTLFXFrameInterpolatorDescriptor.supportsDevice(device) else { throw MFXError.unavailable("MetalFX frame interpolation not supported on this device") }
        let d = MTLFXFrameInterpolatorDescriptor()
        d.colorTextureFormat = colorFormat
        d.outputTextureFormat = colorFormat
        d.depthTextureFormat = .depth32Float
        d.motionTextureFormat = .rg16Float
        d.inputWidth = width; d.inputHeight = height
        d.outputWidth = width; d.outputHeight = height
        guard let fi = d.makeFrameInterpolator(device: device) else { throw MFXError.unavailable("makeFrameInterpolator returned nil") }
        interpolator = fi

        func texture(_ format: MTLPixelFormat, _ usage: MTLTextureUsage, _ label: String) throws -> MTLTexture {
            let td = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: format, width: width, height: height, mipmapped: false)
            td.usage = usage; td.storageMode = .private
            guard let t = device.makeTexture(descriptor: td) else { throw MFXError.unavailable("texture \(label)") }
            t.label = label; return t
        }
        generated = try texture(colorFormat, fi.outputTextureUsage.union([.shaderRead]), "mfx.generated")
        ldr = hdr ? [] : try (0..<2).map { try texture(ldrFormat, fi.colorTextureUsage.union([.renderTarget, .shaderRead]), "mfx.ldr\($0)") }
        motion = try texture(.rg16Float, fi.motionTextureUsage.union([.shaderWrite]), "mfx.motion")
        depth = try texture(.depth32Float, fi.depthTextureUsage.union([.renderTarget]), "mfx.depth")
        guard let f = library.makeFunction(name: "fxMotion") else { throw MFXError.unavailable("Metal function fxMotion missing") }
        motionPipeline = try device.makeComputePipelineState(function: f)

        // Constant depth (reversed-Z: 0 = far) — cleared once.
        let pass = MTLRenderPassDescriptor()
        pass.depthAttachment.texture = depth; pass.depthAttachment.loadAction = .clear; pass.depthAttachment.storeAction = .store
        pass.depthAttachment.clearDepth = 0
        if let cmd = queue.makeCommandBuffer(), let enc = cmd.makeRenderCommandEncoder(descriptor: pass) {
            enc.endEncoding(); cmd.commit(); cmd.waitUntilCompleted()
        }
        createMs = (CACurrentMediaTime() - t0) * 1000
        print("NeonSwarm FG: MetalFX frame interpolator ready (\(width)x\(height), \(Int(createMs)) ms)")
    }

    func resetHistory() { prepared = [false, false]; needsReset = true }
    func recordProfile(_ row: [String: Double]) { lock.lock(); for (k, v) in row { profile[k, default: []].append(v) }; lock.unlock() }
    func resetProfile() { lock.lock(); profile = [:]; lock.unlock() }
    func setDump(_ d: FrameGenerator.DumpRequest?) { dump = d; dumped = 0 }
    func wantsDump(generatedTick: UInt64) -> Bool { guard let d = dump, !hdr else { return false }; return dumped < d.count && generatedTick >= d.fromTick }

    /// Call after the frame's command buffers completed; the buffers are shared staging copies (RGBA8, tightly packed).
    func writeDump(generatedTick: UInt64, tick0: UInt64, tick1: UInt64, gen: MTLBuffer, f0: MTLBuffer, f1: MTLBuffer) {
        guard let d = dump else { return }
        let dir = d.directory.appendingPathComponent(String(format: "gen-%06llu", generatedTick), isDirectory: true)
        do {
            try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            let bytes = width * height * 4
            func put(_ name: String, _ b: MTLBuffer) throws { try Data(bytes: b.contents(), count: bytes).write(to: dir.appendingPathComponent(name)) }
            try put("gen.rgba8", gen); try put("f0.rgba8", f0); try put("f1.rgba8", f1)
            let meta: [String: Any] = [
                "backend": "METALFX", "generatedTick": generatedTick, "tick0": tick0, "tick1": tick1, "width": width, "height": height,
                "frameGenBackend": infoJSON,
                "layout": "gen.rgba8 = the presented MetalFX frame (RGBA8); f0/f1.rgba8 = the two rendered frames as presented (the interpolator's colour inputs); no planes/tensors (vendor baseline)",
            ]
            try JSONSerialization.data(withJSONObject: meta, options: [.prettyPrinted, .sortedKeys]).write(to: dir.appendingPathComponent("meta.json"))
            dumped += 1
            print("NeonSwarm MetalFX dump: \(dir.lastPathComponent) (ticks \(tick0) → \(generatedTick) ← \(tick1))")
        } catch {
            print("NeonSwarm MetalFX dump failed: \(error)"); dumped = d.count
        }
    }

    /// Encodes gen(prev, cur) into `generated`. `ticks` = simulation ticks between the two rendered frames.
    func encode(_ cmd: MTLCommandBuffer, prev: MTLTexture, cur: MTLTexture, auxMotion: MTLTexture, auxClass: MTLTexture,
                bgMv: SIMD2<Float>, ticks: Float, tickS: Float) {
        if let enc = cmd.makeComputeCommandEncoder() {
            enc.label = "mfx motion"
            enc.setComputePipelineState(motionPipeline)
            enc.setTexture(auxMotion, index: 0); enc.setTexture(auxClass, index: 1); enc.setTexture(motion, index: 2)
            var bg = bgMv
            enc.setBytes(&bg, length: MemoryLayout<SIMD2<Float>>.stride, index: 0)
            let w = motionPipeline.threadExecutionWidth, h = max(1, min(8, motionPipeline.maxTotalThreadsPerThreadgroup / w))
            enc.dispatchThreads(MTLSize(width: width, height: height, depth: 1), threadsPerThreadgroup: MTLSize(width: w, height: h, depth: 1))
            enc.endEncoding()
        }
        guard #available(iOS 26.0, *), let fi = interpolator as? MTLFXFrameInterpolator else { return }
        fi.colorTexture = cur
        fi.prevColorTexture = prev
        fi.depthTexture = depth
        fi.motionTexture = motion
        fi.motionVectorScaleX = -ticks          // per-tick px → back to the previous rendered frame
        fi.motionVectorScaleY = -ticks
        fi.deltaTime = ticks * tickS
        fi.nearPlane = 0.1; fi.farPlane = 100; fi.fieldOfView = 60; fi.aspectRatio = Float(width) / Float(height)
        fi.jitterOffsetX = 0; fi.jitterOffsetY = 0
        fi.shouldResetHistory = needsReset
        fi.outputTexture = generated
        fi.encode(commandBuffer: cmd)
        needsReset = false
    }

    var infoJSON: [String: Any] {
        var j: [String: Any] = ["backend": "METALFX", "available": true, "createMs": (createMs * 10).rounded() / 10, "colour": hdr ? "hdr" : "ldr", "pipeline": "SERIAL",
         "model": "MTLFXFrameInterpolator \(width)x\(height), colour \(hdr ? "rgba16f HDR in/out (tonemapped at present)" : "8-bit as presented in/out"), motion rg16f (engine mv + camera motion, scale -ticks), constant depth"]
        lock.lock(); let p = profile; lock.unlock()
        if !p.isEmpty {
            j["gpuProfileMs"] = p.mapValues { FgDiagnostics.stats($0) }
            j["gpuProfileNote"] = "-fgProfile 1: each MetalFX frame's passes in their own command buffers — scene (scene+aux, bloom, LDR tonemap), metalfx (motion build + MTLFXFrameInterpolator), present; total = their sum; the split adds submits (diagnostic, not the timing run); whole job incl. warm-up"
        }
        return j
    }
}
#else
final class MetalFXFrameGen {
    let width = 0, height = 0
    var prepared = [false, false]
    var generated: MTLTexture { fatalError("MetalFX unavailable") }
    struct Unavailable: Error, CustomStringConvertible { var description: String { "MetalFX is not in this SDK (Simulator)" } }
    let hdr = false
    let ldr: [MTLTexture] = []
    init(device: MTLDevice, library: MTLLibrary, queue: MTLCommandQueue, width: Int, height: Int, hdrFormat: MTLPixelFormat,
         ldrFormat: MTLPixelFormat, hdr: Bool) throws { throw Unavailable() }
    func resetHistory() {}
    func recordProfile(_ row: [String: Double]) {}
    func resetProfile() {}
    func setDump(_ d: FrameGenerator.DumpRequest?) {}
    func wantsDump(generatedTick: UInt64) -> Bool { false }
    func writeDump(generatedTick: UInt64, tick0: UInt64, tick1: UInt64, gen: MTLBuffer, f0: MTLBuffer, f1: MTLBuffer) {}
    func encode(_ cmd: MTLCommandBuffer, prev: MTLTexture, cur: MTLTexture, auxMotion: MTLTexture, auxClass: MTLTexture,
                bgMv: SIMD2<Float>, ticks: Float, tickS: Float) {}
    var infoJSON: [String: Any] { ["backend": "METALFX", "available": false] }
}
#endif
