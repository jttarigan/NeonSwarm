// FrameGenerator.swift — Core ML frame-generation backend (frameGenMode COREML, frameGenModel FUSION).
//
// The trained interpolator (training/nsfg, deployed to models/fg by tools/deploy_fg_model.sh) is split the way the
// phones need it: Metal compute passes (FrameGen.metal) derive the engine-side planes, warp both rendered frames with
// the engine's motion vectors and pack the model input; Core ML runs the convolution-only fusion core
// (fusion_core.mlmodelc, meant for the Neural Engine); a last Metal pass recombines
//   frame = clamp(sigmoid(m) * w0 + (1 - sigmoid(m)) * w1 + residual, 0, 1).
// Input x [1, cin·b², H/b, W/b] and output y [1, 4·b², H/b, W/b] live in IOSurface-backed fp16 pixel buffers that
// Metal writes and reads through no-copy MTLBuffer views — the layout Core ML hands to the Neural Engine without a
// copy. If that setup fails, plain shared buffers are used instead (Core ML copies) and `infoJSON` says so.
// b = the space-to-depth block, read off the model's input shape: exports since 2026-10-02 are convolutions only and
// fgPack/fgCompose do space-to-depth in PyTorch's CRD order (as on Android) — pixel_unshuffle/pixel_shuffle inside
// the Core ML model cost a third of its Neural Engine time; b = 1 is an older export that still does it itself.
// Model lookup: Documents/models/fusion_core.mlmodelc + fusion_core.json (pushed, no rebuild) before the bundle.
// frameGenPipeline ASYNC: `predictAfter` runs the prediction on a background queue once the command buffer that packed x
// has completed; the next draw blocks in `waitPrediction` before it composes (Renderer.swift). ASYNC2 uses the same two
// calls: the in-between draw waits and composes into `generated`, the render draw after it presents `generated` first.
import Foundation
import Metal
import CoreML
import CoreVideo
import IOSurface
import QuartzCore

final class FrameGenerator {
    struct Manifest: Decodable {
        struct Tensor: Decodable { let shape_nhwc: [Int] }
        struct Group: Decodable { let name: String; let offset: Int; let channels: Int }
        struct Contract: Decodable {
            let version: Int
            let use_mv: Bool, use_masks: Bool, use_aux: Bool, use_fwd: Bool
            let fuse_down: Int?             // > 1: the core runs at 1/fuse_down resolution (training --fuse-down)
            let planes: [String]
            let groups: [Group]
            let born_window: Double, life_s: Double, tick_s: Double
        }
        let format: String
        let input: Tensor
        let output: Tensor
        let contract: Contract?
    }

    enum FGError: Error, CustomStringConvertible {
        case unavailable(String)
        var description: String { if case .unavailable(let m) = self { return m }; return "?" }
    }

    /// One fp16 tensor shared by Metal (buffer) and Core ML (multi-array).
    struct Tensor {
        let array: MLMultiArray
        let buffer: MTLBuffer
        let channels: Int, rows: Int    // [1, channels, rows, W/b]
        let rowStride: Int              // halfs between rows
        let pixelBuffer: CVPixelBuffer? // nil = plain shared buffer
        var backing: String { pixelBuffer == nil ? "buffer" : "iosurface" }
        var bytes: Int { channels * rows * rowStride * 2 }
    }

    /// Debug/verification dump: raw inputs, planes, tensors and the generated frame for `count` generated frames from
    /// `fromTick` on (training/nsfg/verify_runtime.py checks them against PyTorch and the ground-truth capture).
    struct DumpRequest { let directory: URL; let fromTick: UInt64; let count: Int }

    static let planeNames = ["born", "dying", "particle", "solid", "youth", "doom"]

    let width: Int, height: Int, cin: Int
    let block: Int                      // space-to-depth block of x/y (1 = the model does it)
    let fuseDown: Int                   // the core runs at (H, W) / fuseDown (contract fuse_down; 1 = full resolution)
    let contract: Manifest.Contract
    let computeUnits: MLComputeUnits
    let ldr: [MTLBuffer]                // per slot: RGB8 per pixel as presented + the binary planes as alpha bits
    let mv: [MTLBuffer]                 // per slot: half2 engine motion per pixel
    let aux: [MTLBuffer]                // per slot: half2 (youth, doom) per pixel, written only when auxPlanes
    let x: Tensor, y: Tensor
    let generated: MTLTexture
    var prepared = [false, false]       // slot holds a prepped frame of the current model
    var slotTick: [UInt64] = [0, 0]
    private(set) var dump: DumpRequest?
    private(set) var dumped = 0
    func setDump(_ d: DumpRequest?) { dump = d; dumped = 0 }
    private let model: MLModel
    private let modelOrigin: String
    private let source: Any?
    private let prepPipeline: MTLComputePipelineState, packPipeline: MTLComputePipelineState, composePipeline: MTLComputePipelineState
    private let provider: MLDictionaryFeatureProvider
    private let options = MLPredictionOptions()
    private var outputMode = "iosurface"   // or "buffer" (Core ML writes a plain backing) or "copy" (result copied into y)
    private var loadMs = 0.0, firstPredictMs = -1.0
    private var computePlan: [String: Any]?
    private var profile: [String: [Double]] = [:]   // -fgProfile: GPU ms per pass of each generated frame
    private let lock = NSLock()
    // frameGenPipeline ASYNC: one prediction in flight at a time, started by a command-buffer completion.
    private let predictQueue = DispatchQueue(label: "neonswarm.fg.predict", qos: .userInteractive)
    private let predictGroup = DispatchGroup()
    private var asyncFgMs = -1.0
    private var asyncWaits: [Double] = []           // the composing draw's CPU wait for the prediction, ms
    var pipeline = "SERIAL"                         // summary: SERIAL / ASYNC as actually run (set by the renderer)

    init(device: MTLDevice, library: MTLLibrary, width: Int, height: Int, computeUnits: MLComputeUnits) throws {
        self.width = width; self.height = height; self.computeUnits = computeUnits
        let t0 = CACurrentMediaTime()
        guard let found = FrameGenerator.locateModel(width: width, height: height) else { throw FGError.unavailable("no fusion_core.mlmodelc + fusion_core.json in Documents/models or the app bundle (models/fg)") }
        modelOrigin = found.origin
        let manifest = try JSONDecoder().decode(Manifest.self, from: Data(contentsOf: found.manifest))
        source = found.source.flatMap { try? JSONSerialization.jsonObject(with: Data(contentsOf: $0)) }
        guard manifest.format == "neonswarm-fusion-core-v1", let c = manifest.contract else { throw FGError.unavailable("fusion_core.json: unknown format or no contract (re-export)") }
        contract = c
        let shape = manifest.input.shape_nhwc          // the core's size: frame / fuse_down
        let fdm = c.fuse_down ?? 1
        guard shape.count == 4, shape[1] * fdm == height, shape[2] * fdm == width else {
            throw FGError.unavailable("model exported for \(shape.count == 4 ? "\(shape[2] * fdm)x\(shape[1] * fdm)" : "?"), render size is \(width)x\(height)")
        }
        let channels = shape[3]
        cin = channels
        try FrameGenerator.validate(c, cin: channels)

        let cfg = MLModelConfiguration()
        cfg.computeUnits = computeUnits
        let m = try MLModel(contentsOf: found.compiled, configuration: cfg)
        guard let xs = m.modelDescription.inputDescriptionsByName["x"]?.multiArrayConstraint?.shape.map({ $0.intValue }),
              let yd = m.modelDescription.outputDescriptionsByName["y"] else {
            throw FGError.unavailable("Core ML model has no multi-array input x / output y")
        }
        // x [1, cin·b², H/(f·b), W/(f·b)]: f = contract fuse_down, b from the channel count; the rest must agree.
        let fd = c.fuse_down ?? 1
        let bb = xs.count == 4 && xs[1] % channels == 0 ? xs[1] / channels : 0
        let b = Int(Double(bb).squareRoot().rounded())
        let ys = yd.multiArrayConstraint?.shape.map { $0.intValue } ?? []
        guard b >= 1, b * b == bb, height % (fd * b) == 0, width % (fd * b) == 0,
              xs == [1, channels * bb, height / (fd * b), width / (fd * b)],
              ys.isEmpty || ys == [1, 4 * bb, height / (fd * b), width / (fd * b)] else {
            throw FGError.unavailable("Core ML model takes x \(xs) / returns y \(ys); expected x [1, \(channels)·b², \(height)/(\(fd)·b), \(width)/(\(fd)·b)], y [1, 4·b², …]")
        }
        block = b; fuseDown = fd
        model = m

        func sharedBuffer(_ bytes: Int, _ label: String) throws -> MTLBuffer {
            guard let b = device.makeBuffer(length: bytes, options: .storageModeShared) else { throw FGError.unavailable("buffer \(label)") }
            b.label = label; return b
        }
        ldr = try (0..<2).map { try sharedBuffer(width * height * 4, "fg.ldr\($0)") }
        mv = try (0..<2).map { try sharedBuffer(width * height * 4, "fg.mv\($0)") }
        aux = try (0..<2).map { try sharedBuffer(width * height * 4, "fg.aux\($0)") }
        let xt = try FrameGenerator.makeTensor(device: device, channels: channels * bb, height: height / (fd * b), width: width / (fd * b), label: "fg.x")
        let yt = try FrameGenerator.makeTensor(device: device, channels: 4 * bb, height: height / (fd * b), width: width / (fd * b), label: "fg.y")
        x = xt; y = yt
        let td = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: .rgba8Unorm, width: width, height: height, mipmapped: false)
        td.usage = [.shaderWrite, .shaderRead]; td.storageMode = .private
        guard let g = device.makeTexture(descriptor: td) else { throw FGError.unavailable("generated texture") }
        g.label = "fg.generated"; generated = g

        func pipeline(_ name: String) throws -> MTLComputePipelineState {
            guard let f = library.makeFunction(name: name) else { throw FGError.unavailable("Metal function \(name) missing") }
            return try device.makeComputePipelineState(function: f)
        }
        prepPipeline = try pipeline("fgPrep"); packPipeline = try pipeline("fgPack"); composePipeline = try pipeline("fgCompose")

        provider = try MLDictionaryFeatureProvider(dictionary: ["x": MLFeatureValue(multiArray: xt.array)])
        options.outputBackings = ["y": yt.array]
        if yt.pixelBuffer == nil { outputMode = "buffer" }
        loadMs = (CACurrentMediaTime() - t0) * 1000
        firstPredictMs = predict()          // first call pays the device compile/load; keep it out of the measured frames
        if firstPredictMs < 0 { throw FGError.unavailable("first Core ML prediction failed") }
        startComputePlan(url: found.compiled, configuration: cfg)
        print("NeonSwarm FG: Core ML fusion core ready (\(modelOrigin), x \(x.backing), y \(outputMode), load \(Int(loadMs)) ms, first predict \(Int(firstPredictMs)) ms)")
    }

    deinit {
        for t in [x, y] { if let pb = t.pixelBuffer { CVPixelBufferUnlockBaseAddress(pb, []) } }
    }

    /// The export for this render size: fusion_core_<W>x<H> (nsfg.export --w/--h; heavy scenes at native resolution),
    /// else fusion_core (720x1280). Pushed Documents/models win over the bundle.
    private static func locateModel(width: Int, height: Int) -> (compiled: URL, manifest: URL, source: URL?, origin: String)? {
        let fm = FileManager.default
        let docs = fm.urls(for: .documentDirectory, in: .userDomainMask)[0].appendingPathComponent("models", isDirectory: true)
        for stem in ["fusion_core_\(width)x\(height)", "fusion_core"] {
            let dc = docs.appendingPathComponent(stem + ".mlmodelc"), dm = docs.appendingPathComponent(stem + ".json")
            if fm.fileExists(atPath: dc.path) && fm.fileExists(atPath: dm.path) {
                let s = docs.appendingPathComponent("fusion_core_source.json")
                return (dc, dm, fm.fileExists(atPath: s.path) ? s : nil, "documents")
            }
            if let bc = Bundle.main.url(forResource: stem, withExtension: "mlmodelc"), let bm = Bundle.main.url(forResource: stem, withExtension: "json") {
                return (bc, bm, Bundle.main.url(forResource: "fusion_core_source", withExtension: "json"), "bundle")
            }
        }
        return nil
    }

    /// Same rule as neonrt::FusionCoreModel::runtimeSupported (Android): engine mv + masks [+ aux planes], no forward warp.
    private static func validate(_ c: Manifest.Contract, cin: Int) throws {
        for p in c.planes where !planeNames.contains(p) { throw FGError.unavailable("unknown plane \(p)") }
        if c.use_fwd { throw FGError.unavailable("forward-warp (splat) inputs are not implemented in the runtime shaders yet") }
        if let fd = c.fuse_down, fd < 1 || fd > 4 { throw FGError.unavailable("fuse_down \(fd) unsupported") }
        guard c.planes.count <= 6 else { throw FGError.unavailable("too many planes") }
        var expect: [(String, Int)] = [("f0", 3), ("f1", 3)]
        if c.use_mv { expect += [("w0", 3), ("w1", 3)] }
        if !c.planes.isEmpty { expect += [("m0", c.planes.count), ("m1", c.planes.count)] }
        guard expect.count == c.groups.count, zip(expect, c.groups).allSatisfy({ $0.0 == $1.name && $0.1 == $1.channels }),
              expect.reduce(0, { $0 + $1.1 }) == cin else { throw FGError.unavailable("unexpected input groups \(c.groups.map { $0.name })") }
    }

    static func makeTensor(device: MTLDevice, channels: Int, height: Int, width: Int, label: String) throws -> Tensor {
        let shape = [1, channels, height, width].map { NSNumber(value: $0) }
        // IOSurface-backed OneComponent16Half pixel buffer, width W × height C·H: CoreVideo pads rows (64 B) the way the
        // Neural Engine wants them, and Core ML reads/writes it in place. Metal sees the same memory as a buffer.
        var pb: CVPixelBuffer?
        let attrs = [kCVPixelBufferIOSurfacePropertiesKey: [:] as CFDictionary] as CFDictionary
        if CVPixelBufferCreate(nil, width, channels * height, kCVPixelFormatType_OneComponent16Half, attrs, &pb) == kCVReturnSuccess, let pb {
            if CVPixelBufferLockBaseAddress(pb, []) == kCVReturnSuccess, let base = CVPixelBufferGetBaseAddress(pb),
               let surface = CVPixelBufferGetIOSurface(pb)?.takeUnretainedValue(),
               let buf = device.makeBuffer(bytesNoCopy: base, length: IOSurfaceGetAllocSize(surface), options: .storageModeShared, deallocator: nil) {
                let arr = MLMultiArray(pixelBuffer: pb, shape: shape)
                let rowStride = CVPixelBufferGetBytesPerRow(pb) / 2
                if arr.strides.map({ $0.intValue }) == [channels * height * rowStride, height * rowStride, rowStride, 1] {
                    buf.label = label
                    return Tensor(array: arr, buffer: buf, channels: channels, rows: height, rowStride: rowStride, pixelBuffer: pb)
                }
                print("NeonSwarm FG: \(label) pixel-buffer strides \(arr.strides) unexpected — using a plain buffer")
            }
            CVPixelBufferUnlockBaseAddress(pb, [])
        }
        guard let buf = device.makeBuffer(length: channels * height * width * 2, options: .storageModeShared) else { throw FGError.unavailable("buffer \(label)") }
        buf.label = label
        let strides = [channels * height * width, height * width, width, 1].map { NSNumber(value: $0) }
        let arr = try MLMultiArray(dataPointer: buf.contents(), shape: shape, dataType: .float16, strides: strides, deallocator: nil)
        return Tensor(array: arr, buffer: buf, channels: channels, rows: height, rowStride: width, pixelBuffer: nil)
    }

    // MARK: - Per frame

    func params(exposure: Float, bgMv: SIMD2<Float>) -> FgParams {
        var p = FgParams()
        p.width = Int32(width); p.height = Int32(height)
        p.useMv = contract.use_mv ? 1 : 0; p.nPlanes = Int32(contract.planes.count)
        let idx = contract.planes.map { Int32(FrameGenerator.planeNames.firstIndex(of: $0) ?? 0) } + Array(repeating: Int32(0), count: 6)
        p.plane = (idx[0], idx[1], idx[2], idx[3], idx[4], idx[5])
        p.cin = Int32(cin); p.block = Int32(block)
        p.exposure = exposure; p.tickS = Float(contract.tick_s); p.bornWindow = Float(contract.born_window); p.lifeS = Float(contract.life_s)
        p.bgMv = bgMv
        p.xRowStride = Int32(x.rowStride); p.yRowStride = Int32(y.rowStride)
        p.fuseDown = Int32(fuseDown)
        // youth/doom only when the contract reads them — or a verification dump wants all six planes
        p.auxPlanes = idx.prefix(contract.planes.count).contains { $0 >= 4 } || dump != nil ? 1 : 0
        return p
    }

    /// One thread per pixel.
    private func dispatch(_ enc: MTLComputeCommandEncoder, _ pso: MTLComputePipelineState) {
        let w = pso.threadExecutionWidth, h = max(1, pso.maxTotalThreadsPerThreadgroup / w)
        enc.dispatchThreads(MTLSize(width: width, height: height, depth: 1), threadsPerThreadgroup: MTLSize(width: w, height: min(h, 8), depth: 1))
    }

    func encodePrep(_ cmd: MTLCommandBuffer, hdr: MTLTexture, motion: MTLTexture, cls: MTLTexture, slot: Int, params p: inout FgParams) {
        guard let enc = cmd.makeComputeCommandEncoder() else { return }
        enc.label = "fg prep"
        enc.setComputePipelineState(prepPipeline)
        enc.setTexture(hdr, index: 0); enc.setTexture(motion, index: 1); enc.setTexture(cls, index: 2)
        enc.setBuffer(ldr[slot], offset: 0, index: 0); enc.setBuffer(mv[slot], offset: 0, index: 1)
        enc.setBytes(&p, length: MemoryLayout<FgParams>.stride, index: 2)
        enc.setBuffer(aux[slot], offset: 0, index: 3)
        dispatch(enc, prepPipeline)
        enc.endEncoding()
    }

    private func bindPair(_ enc: MTLComputeCommandEncoder, prev: Int, cur: Int) {
        enc.setBuffer(ldr[prev], offset: 0, index: 0); enc.setBuffer(ldr[cur], offset: 0, index: 1)
        enc.setBuffer(mv[prev], offset: 0, index: 2); enc.setBuffer(mv[cur], offset: 0, index: 3)
    }

    func encodePack(_ cmd: MTLCommandBuffer, prev: Int, cur: Int, params p: inout FgParams) {
        guard let enc = cmd.makeComputeCommandEncoder() else { return }
        enc.label = "fg pack"
        enc.setComputePipelineState(packPipeline)
        bindPair(enc, prev: prev, cur: cur)
        enc.setBuffer(x.buffer, offset: 0, index: 4)
        enc.setBytes(&p, length: MemoryLayout<FgParams>.stride, index: 5)
        enc.setBuffer(aux[prev], offset: 0, index: 6); enc.setBuffer(aux[cur], offset: 0, index: 7)
        // One thread per core pixel on a (cells, core rows, dx) grid — see fgPack.
        let w = packPipeline.threadExecutionWidth, h = max(1, min(2, packPipeline.maxTotalThreadsPerThreadgroup / (w * block)))
        enc.dispatchThreads(MTLSize(width: width / (fuseDown * block), height: height / fuseDown, depth: block),
                            threadsPerThreadgroup: MTLSize(width: w, height: h, depth: block))
        enc.endEncoding()
    }

    func encodeCompose(_ cmd: MTLCommandBuffer, prev: Int, cur: Int, params p: inout FgParams) {
        guard let enc = cmd.makeComputeCommandEncoder() else { return }
        enc.label = "fg compose"
        enc.setComputePipelineState(composePipeline)
        bindPair(enc, prev: prev, cur: cur)
        enc.setBuffer(y.buffer, offset: 0, index: 4)
        enc.setBytes(&p, length: MemoryLayout<FgParams>.stride, index: 5)
        enc.setTexture(generated, index: 0)
        dispatch(enc, composePipeline)
        enc.endEncoding()
    }

    /// ASYNC: predicts once `cmd` (the command buffer that packs x) has completed, on a background queue. Call before
    /// committing `cmd`; `waitPrediction` returns the result. x and y must not be touched until then.
    func predictAfter(_ cmd: MTLCommandBuffer) {
        predictGroup.enter()
        cmd.addCompletedHandler { [self] buffer in
            let ok = buffer.status == .completed
            predictQueue.async { [self] in
                asyncFgMs = ok ? predict() : -1
                predictGroup.leave()
            }
        }
    }

    /// Blocks until the prediction started by `predictAfter` is done (returns at once when none is in flight); its wall
    /// time in ms, or -1 on failure.
    func waitPrediction() -> Double {
        predictGroup.wait()
        return asyncFgMs
    }

    func recordAsyncWait(_ ms: Double) { lock.lock(); asyncWaits.append(ms); lock.unlock() }

    /// Runs the fusion core on x → y. Returns the prediction wall time in ms, or -1 on failure.
    func predict() -> Double {
        let t0 = CACurrentMediaTime()
        do {
            let out = try model.prediction(from: provider, options: options)
            if outputMode != "copy", let r = out.featureValue(for: "y")?.multiArrayValue, r !== y.array {
                outputMode = "copy"                    // the backing was not honoured: copy from now on
                print("NeonSwarm FG: Core ML ignored the output backing — copying y")
            }
            if outputMode == "copy", let r = out.featureValue(for: "y")?.multiArrayValue { copyOut(r) }
        } catch {
            if outputMode != "copy" {                  // retry once without the output backing
                outputMode = "copy"; options.outputBackings = [:]
                print("NeonSwarm FG: prediction with output backing failed (\(error)) — retrying with a copy")
                return predict()
            }
            print("NeonSwarm FG: Core ML prediction failed: \(error)")
            return -1
        }
        return (CACurrentMediaTime() - t0) * 1000
    }

    private func copyOut(_ r: MLMultiArray) {
        let cols = width / (fuseDown * block)
        guard r.dataType == .float16, r.shape.map({ $0.intValue }) == [1, y.channels, y.rows, cols] else { return }
        let s = r.strides.map { $0.intValue }
        r.withUnsafeBufferPointer(ofType: Float16.self) { src in
            let dst = y.buffer.contents().bindMemory(to: Float16.self, capacity: y.buffer.length / 2)
            for c in 0..<y.channels { for row in 0..<y.rows {
                let so = c * s[1] + row * s[2], d = (c * y.rows + row) * y.rowStride
                if s[3] == 1 { (dst + d).update(from: src.baseAddress! + so, count: cols) }
                else { for col in 0..<cols { dst[d + col] = src[so + col * s[3]] } }
            } }
        }
    }

    // MARK: - Facts for summary.json "frameGenBackend"

    private func startComputePlan(url: URL, configuration: MLModelConfiguration) {
        guard #available(iOS 17.4, *) else { return }
        Task.detached { [weak self] in
            guard let plan = try? await MLComputePlan.load(contentsOf: url, configuration: configuration) else { return }
            var counts: [String: Int] = [:]
            func visit(_ ops: [MLModelStructure.Program.Operation]) {
                for op in ops {
                    if let u = plan.deviceUsage(for: op) {
                        let k: String
                        switch u.preferred { case .cpu: k = "cpu"; case .gpu: k = "gpu"; case .neuralEngine: k = "neuralEngine"; @unknown default: k = "other" }
                        counts[k, default: 0] += 1
                    }
                    for b in op.blocks { visit(b.operations) }
                }
            }
            if case .program(let program) = plan.modelStructure, let main = program.functions["main"] { visit(main.block.operations) }
            self?.setComputePlan(["preferredDeviceOps": counts])
        }
    }

    private func setComputePlan(_ p: [String: Any]) { lock.lock(); computePlan = p; lock.unlock() }

    /// One generated frame's GPU spans by pass (Renderer, -fgProfile 1); called from a command-buffer completion handler.
    func recordProfile(_ row: [String: Double]) {
        lock.lock(); for (k, v) in row { profile[k, default: []].append(v) }; lock.unlock()
    }

    func resetProfile() { lock.lock(); profile = [:]; asyncWaits = []; lock.unlock() }

    var infoJSON: [String: Any] {
        lock.lock(); defer { lock.unlock() }
        var j: [String: Any] = [
            "backend": "COREML", "available": true, "frameGenModel": "FUSION",
            "computeUnits": FrameGenerator.name(computeUnits), "modelOrigin": modelOrigin,
            "inputBacking": x.backing, "outputBacking": outputMode,
            "tensorLayout": FrameGenerator.layoutName(block), "block": block, "fuseDown": fuseDown,
            "loadMs": (loadMs * 10).rounded() / 10, "firstPredictMs": (firstPredictMs * 10).rounded() / 10, "pipeline": pipeline,
            "model": "fusion core: x [1,\(x.channels),\(x.rows),\(width / (fuseDown * block))] fp16 -> y [1,\(y.channels),\(y.rows),\(width / (fuseDown * block))] (\(cin) input channels at \(width)x\(height), core at 1/\(fuseDown), space-to-depth block \(block)); planes \(contract.planes), born window \(contract.born_window), mv \(contract.use_mv)",
        ]
        if let source { j["modelSource"] = source }
        if let computePlan { j["computePlan"] = computePlan }
        func r(_ v: Double) -> Double { (v * 1000).rounded() / 1000 }
        func stats(_ v: [Double]) -> [String: Any] {
            let s = v.sorted()
            return ["count": s.count, "p50": r(s[s.count / 2]), "p95": r(s[min(s.count - 1, s.count * 95 / 100)]),
                    "mean": r(s.reduce(0, +) / Double(s.count)), "min": r(s[0]), "max": r(s[s.count - 1])]
        }
        if !profile.isEmpty {
            j["gpuProfileMs"] = profile.mapValues { stats($0) }
            j["gpuProfileNote"] = pipeline == "ASYNC"
                ? "-fgProfile 1, ASYNC: render draw = presentReal (the previous real frame), scene (scene+aux), prep, pack; composing draw = compose, present — each in its own command buffer; no total (two draws); whole job incl. warm-up"
                : pipeline == "ASYNC2"
                ? "-fgProfile 1, ASYNC2: render draw = present (the previous pair's generated frame; presentReal before the first pair), scene (scene+aux), prep, pack; in-between draw = presentReal (the pair's first real frame), compose — each in its own command buffer; no total (two draws); whole job incl. warm-up"
                : "-fgProfile 1: each generated frame's passes in separate command buffers (scene = scene+aux, prep, pack, compose, present; total = their sum = gpu_ms); whole job incl. warm-up"
        }
        if !asyncWaits.isEmpty {
            j["asyncWaitMs"] = stats(asyncWaits)
            j["asyncWaitNote"] = (pipeline == "ASYNC2" ? "ASYNC2" : "ASYNC") + ": CPU wait of the in-between draw for the Core ML prediction started by the render draw (ASYNC2: after it presented the real frame; the compose follows and the next render draw presents it); 0 = the Neural Engine finished in time; whole job incl. warm-up"
        }
        return j
    }

    /// verify_runtime's name for the x/y layout: plain NCHW, or NCHW of the space-to-depth tensor (CRD channels).
    static func layoutName(_ block: Int) -> String { block > 1 ? "nchw_s2d_crd" : "nchw" }

    static func name(_ u: MLComputeUnits) -> String {
        switch u { case .cpuOnly: return "cpuOnly"; case .cpuAndGPU: return "cpuAndGPU"; case .all: return "all"; case .cpuAndNeuralEngine: return "cpuAndNeuralEngine"; @unknown default: return "unknown" }
    }

    static func computeUnits(named n: String?) -> MLComputeUnits {
        switch n { case "all": return .all; case "cpuAndGPU": return .cpuAndGPU; case "cpuOnly": return .cpuOnly; default: return .cpuAndNeuralEngine }
    }

    // MARK: - Verification dump

    func wantsDump(generatedTick: UInt64) -> Bool {
        guard let d = dump else { return false }
        return dumped < d.count && generatedTick >= d.fromTick
    }

    /// A slot's planes in the dump's (and the pre-2026-10-03 runtime's) layout: 8 halfs per pixel (mv_x, mv_y, born, dying,
    /// particle, solid, youth, doom), rebuilt from mv, the ldr alpha bits and aux (always written while a dump is armed).
    private func planesData(_ slot: Int) -> Data {
        let px = width * height
        let l = ldr[slot].contents().bindMemory(to: UInt32.self, capacity: px)
        let m = mv[slot].contents().bindMemory(to: Float16.self, capacity: 2 * px), a = aux[slot].contents().bindMemory(to: Float16.self, capacity: 2 * px)
        var out = [Float16](repeating: 0, count: 8 * px)
        for i in 0..<px {
            out[8 * i] = m[2 * i]; out[8 * i + 1] = m[2 * i + 1]
            for k in 0..<4 { out[8 * i + 2 + k] = (l[i] >> (24 + UInt32(k))) & 1 == 1 ? 1 : 0 }
            out[8 * i + 6] = a[2 * i]; out[8 * i + 7] = a[2 * i + 1]
        }
        return out.withUnsafeBytes { Data($0) }
    }

    /// Call after the frame's command buffers completed. auxMotion/auxClass/gen are shared staging copies.
    func writeDump(generatedTick: UInt64, prev: Int, cur: Int, params p: FgParams, fgMs: Double, auxMotion: MTLBuffer, auxClass: MTLBuffer, gen: MTLBuffer) {
        guard let d = dump else { return }
        let dir = d.directory.appendingPathComponent(String(format: "gen-%06llu", generatedTick), isDirectory: true)
        do {
            try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            func put(_ name: String, _ b: MTLBuffer, _ bytes: Int) throws { try Data(bytes: b.contents(), count: bytes).write(to: dir.appendingPathComponent(name)) }
            let px = width * height
            try put("f0.rgba8", ldr[prev], px * 4); try put("f1.rgba8", ldr[cur], px * 4)
            try planesData(prev).write(to: dir.appendingPathComponent("p0.f16")); try planesData(cur).write(to: dir.appendingPathComponent("p1.f16"))
            try put("aux1_motion.f16", auxMotion, px * 8); try put("aux1_class.f16", auxClass, px * 4)
            try put("x.f16", x.buffer, x.bytes); try put("y.f16", y.buffer, y.bytes)
            try put("gen.rgba8", gen, px * 4)
            let meta: [String: Any] = [
                "generatedTick": generatedTick, "tick0": slotTick[prev], "tick1": slotTick[cur], "width": width, "height": height,
                "cin": cin, "xRowStride": x.rowStride, "yRowStride": y.rowStride, "xLayout": FrameGenerator.layoutName(block), "block": block, "fuseDown": fuseDown,
                "exposure": p.exposure,
                "bgMv": [p.bgMv.x, p.bgMv.y], "tickS": p.tickS, "bornWindow": p.bornWindow, "lifeS": p.lifeS,
                "fgMs": fgMs, "frameGenBackend": infoJSON,
                "layout": "f*.rgba8 = RGBA8 per pixel as presented (alpha = the binary planes as bits 0..3: born, dying, particle, solid); p*.f16 = 8 halfs per pixel (mv_x, mv_y, born, dying, particle, solid, youth, doom); "
                        + "aux1_* = frame t+1 aux targets (motion rgba16f, class rg16f); x/y = Core ML tensors [1,C*b*b,H/b,W/b] fp16 (xLayout, block b; channel c*b*b + dy*b + dx) with rows of xRowStride/yRowStride halfs; gen.rgba8 = presented generated frame",
            ]
            try JSONSerialization.data(withJSONObject: meta, options: [.prettyPrinted, .sortedKeys]).write(to: dir.appendingPathComponent("meta.json"))
            dumped += 1
            print("NeonSwarm FG dump: \(dir.lastPathComponent) (ticks \(slotTick[prev]) → \(generatedTick) ← \(slotTick[cur]))")
        } catch {
            print("NeonSwarm FG dump failed: \(error)"); dumped = d.count
        }
    }
}
