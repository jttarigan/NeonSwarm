// Renderer.swift — Metal renderer for the simulation.
//
// Pipeline per frame:
//   1. offscreen HDR pass (rgba16Float, configurable resolution):
//        grid background  →  instanced SDF quads (additive)
//   2. blit pass to the drawable: aspect-fit + tonemap
//   Capture mode (research): the scene pass also writes auxiliary targets
//   (motion vectors / age / overlap, object class), the tonemapped image goes to
//   an LDR texture first, and colour + aux are copied to shared buffers for the
//   FrameCapture writer. Aux pipelines exist only while a capture sink is set.
//
// The offscreen target is double-buffered so `previousFrameTexture` is always
// available — the frame-interpolation backends need frame N-1 and frame N.
//   Frame generation (frameGenMode COREML, model FUSION — FrameGenerator.swift): the scene pass writes the aux
//   targets with motion vectors per simulation tick; fgPrep derives the model's planes; on a render slot with a
//   previous frame, fgPack builds the Core ML input, the command buffer is committed and waited for, Core ML runs,
//   and a second command buffer composes the generated frame and presents it; the real frame follows on the next
//   (in-between) slot — the Android NNAPI structure (one present period of latency, like MetalFX interpolation).
//   frameGenPipeline ASYNC (render:present 1:2): the render draw presents the real frame k-1 first (own command
//   buffer), then scene + prep + pack(k-1, k); Core ML starts on a background queue when that command buffer completes
//   and the draw returns. The next draw waits for the prediction, composes and presents gen(k-1, k); the following
//   render draw presents k. Same order on screen, one more present period of latency, and the Neural Engine runs
//   across the slot boundary instead of inside the render draw.
import MetalKit
import CoreML

final class Renderer {
    struct Settings {
        /// Explicit offscreen size when both are set (e.g. 720x1280 benchmarks);
        /// otherwise the short side is `renderShortSide` and the long side follows
        /// the drawable aspect (portrait or landscape).
        var renderWidth: Int? = nil
        var renderHeight: Int? = nil
        var renderShortSide = 720
        /// Offscreen at the drawable's native pixels, rounded down to a multiple of 16 (heavy scenes; overrides the above).
        var renderNative = false
        /// Render-cost effects (SceneEffects): bloom + dynamic lights; all off by default.
        var effects = SceneEffects.Settings()
        /// World units from the view centre to the left/right edge (portrait framing).
        var viewHalfWidth: Float = 10
        var exposure: Float = 1.0
    }

    struct FrameTiming {
        var cpuEncodeMs: Double = 0     // measured: CPU build+commit span after the in-flight wait, drawable acquisition excluded (see render())
        var cpuWaitMs: Double = 0       // measured: in-flight semaphore wait + drawable acquisition wait (not in cpuEncodeMs)
        var gpuMs: Double = 0           // measured: MTLCommandBuffer gpuStart→gpuEnd
        var fps: Double = 0             // measured: EMA of draw-call interval
    }

    /// Decouples the rendered-frame rate from the presented-frame rate. With
    /// renderRateHz 30 / presentRateHz 60 the scene is rendered on every second
    /// draw and the previous result is re-presented in between — exactly the
    /// input condition a frame-generation backend will later fill in.
    struct Presentation {
        var presentRateHz = 60
        var renderRateHz = 60
        var divisor: Int { max(1, presentRateHz / max(1, renderRateHz)) }
        /// §7 modeSchedule (NeonScheduleMode, set every draw by the controller): FG = as configured; N60 = render every
        /// draw; N30 = render at renderRateHz and re-present. In N60/N30 the frame generator stays loaded but idle, so a
        /// switch costs what a game would pay (no model reload); FUSION re-prepares its inputs after a pause (`prepared`).
        var scheduleMode = Int(NEON_MODE_FG.rawValue)
        var renderDivisor: Int { scheduleMode == Int(NEON_MODE_N60.rawValue) ? 1 : divisor }
    }

    let device: MTLDevice
    var settings = Settings()
    var presentation = Presentation()
    private(set) var timing = FrameTiming()
    private(set) var renderedFrames = 0     // scene passes executed
    private(set) var presentedFrames = 0    // drawables presented
    private(set) var lastFrameRenderedScene = false
    /// Reports (frame id, gpu ms) on the main queue when a frame's command buffer completes.
    var onGpuTime: ((Int, Double) -> Void)?
    var onPresented: ((Int, CFTimeInterval) -> Void)?   // (frame id, MTLDrawable.presentedTime) once the drawable reached the display

    /// When set, every rendered frame is exported through it (ground-truth capture).
    var captureSink: FrameCapture? { didSet { if captureSink != nil { ensureCaptureResources() } } }
    private(set) var captureReady = false

    // Frame generation (see header). Configured per job; created lazily once the offscreen size is known.
    private var frameGenMode = UInt32(NEON_FRAMEGEN_NONE.rawValue), frameGenModel = UInt32(NEON_FGMODEL_BLEND.rawValue)
    private var frameGenPipeline = UInt32(NEON_FGPIPE_SERIAL.rawValue)
    /// ASYNC: the pair packed by the last render draw, composed and presented by the next draw.
    private struct PendingGen { let gen: FrameGenerator; let prev: Int; let cur: Int; let params: FgParams; let dumpTick: UInt64? }
    private var pendingGen: PendingGen?
    /// ASYNC2: the in-between draw composed gen(k-1, k) into the generator's output (its Core ML ms); the next render draw presents it.
    private var pendingShow: Double?
    var frameGenComputeUnits: MLComputeUnits = .cpuAndNeuralEngine
    var frameGenDump: FrameGenerator.DumpRequest? { didSet { frameGenerator?.setDump(frameGenDump); metalFX?.setDump(frameGenDump) } }
    /// `-fgProfile 1`: each pass of a frame-generation frame in its own command buffer → per-pass GPU spans in
    /// summary.json frameGenBackend.gpuProfileMs (diagnostic: the split adds a few submits; gpu_ms stays their sum).
    var frameGenProfile = false
    /// `-mfxHDR 1`: MetalFX interpolates the HDR frames (default: the tonemapped frames as presented, like FUSION).
    var metalFXHDR = false
    private(set) var frameGenerator: FrameGenerator?
    private(set) var metalFX: MetalFXFrameGen?          // frameGenMode METALFX: the vendor baseline (MetalFXFrameGen.swift)
    private(set) var frameGenStatus: String?
    private var frameGenFailed = false
    private(set) var lastFrameGenerated = false
    private(set) var lastFgMs: Double = -1
    private var dumpStaging: (motion: MTLBuffer, cls: MTLBuffer, gen: MTLBuffer)?
    private var mfxDumpStaging: (gen: MTLBuffer, f0: MTLBuffer, f1: MTLBuffer)?   // MetalFX dump: output + its two LDR inputs
    // Camera displacement over the last simulation tick: the model's motion vectors are per 60 Hz tick.
    private var prevDrawCamera = SIMD2<Float>(0, 0), tickCameraDelta = SIMD2<Float>(0, 0)
    private var prevDrawTick: UInt64 = 0, havePrevDraw = false
    private var auxMotion: MTLTexture?
    private var auxClass: MTLTexture?
    private var ldrTexture: MTLTexture?
    private var instanceAuxPipeline: MTLRenderPipelineState?
    private var gridAuxPipeline: MTLRenderPipelineState?
    private let viewPixelFormat: MTLPixelFormat
    private var lastRenderedTick: UInt64 = 0
    private var lastRenderedCamera = SIMD2<Float>(0, 0)
    private var haveLastRendered = false
    private(set) var offscreenSize = (width: 0, height: 0)
    private(set) var lastInstanceCount = 0

    private let queue: MTLCommandQueue
    private let instancePipeline: MTLRenderPipelineState
    private let gridPipeline: MTLRenderPipelineState
    private let blitPipeline: MTLRenderPipelineState
    private let offscreenFormat = MTLPixelFormat.rgba16Float
    private let effects: SceneEffects

    private var offscreen: [MTLTexture] = []
    private var writeIndex = 0              // next offscreen slot to render into
    private var lastRenderedIndex = 0
    /// Most recently rendered scene (frame N) and the one before it (frame N-1).
    var currentFrameTexture: MTLTexture? { offscreen.count < 2 ? nil : offscreen[lastRenderedIndex] }
    var previousFrameTexture: MTLTexture? { offscreen.count < 2 ? nil : offscreen[(lastRenderedIndex + 1) % 2] }

    private let maxInFlight = 3
    private let inFlight: DispatchSemaphore
    private var instanceBuffers: [MTLBuffer] = []
    private var instanceCapacity = 0
    private var frameIndex = 0
    private var lastDrawTime: CFTimeInterval = 0

    enum RendererError: Error { case noLibrary, noFunction(String) }

    init(view: MTKView) throws {
        guard let device = view.device, let queue = device.makeCommandQueue() else { throw RendererError.noLibrary }
        self.device = device
        self.queue = queue
        self.viewPixelFormat = view.colorPixelFormat
        inFlight = DispatchSemaphore(value: maxInFlight)
        guard let library = device.makeDefaultLibrary() else { throw RendererError.noLibrary }

        func fn(_ name: String) throws -> MTLFunction {
            guard let f = library.makeFunction(name: name) else { throw RendererError.noFunction(name) }
            return f
        }

        let inst = MTLRenderPipelineDescriptor()
        inst.label = "instances"
        inst.vertexFunction = try fn("instanceVS")
        inst.fragmentFunction = try fn("instanceFS")
        inst.colorAttachments[0].pixelFormat = offscreenFormat
        inst.colorAttachments[0].isBlendingEnabled = true
        inst.colorAttachments[0].sourceRGBBlendFactor = .one
        inst.colorAttachments[0].destinationRGBBlendFactor = .one
        inst.colorAttachments[0].sourceAlphaBlendFactor = .one
        inst.colorAttachments[0].destinationAlphaBlendFactor = .one
        instancePipeline = try device.makeRenderPipelineState(descriptor: inst)

        let grid = MTLRenderPipelineDescriptor()
        grid.label = "grid"
        grid.vertexFunction = try fn("gridVS")
        grid.fragmentFunction = try fn("gridFS")
        grid.colorAttachments[0].pixelFormat = offscreenFormat
        gridPipeline = try device.makeRenderPipelineState(descriptor: grid)

        let blit = MTLRenderPipelineDescriptor()
        blit.label = "blit"
        blit.vertexFunction = try fn("blitVS")
        blit.fragmentFunction = try fn("blitFS")
        blit.colorAttachments[0].pixelFormat = view.colorPixelFormat
        blitPipeline = try device.makeRenderPipelineState(descriptor: blit)
        effects = try SceneEffects(device: device, library: library, hdrFormat: offscreenFormat)

        precondition(MemoryLayout<NeonInstance>.stride == 64, "NeonInstance layout drifted from Shaders.metal")
    }

    // MARK: - Capture resources (created on demand, never used in plain benchmark runs)

    private func ensureCaptureResources() {
        guard offscreenSize.width > 0 else { return }   // created lazily once the offscreen size is known
        if instanceAuxPipeline == nil {
            do {
                guard let library = device.makeDefaultLibrary() else { throw RendererError.noLibrary }
                func fn(_ name: String) throws -> MTLFunction {
                    guard let f = library.makeFunction(name: name) else { throw RendererError.noFunction(name) }
                    return f
                }
                func auxBlend(_ a: MTLRenderPipelineColorAttachmentDescriptor, format: MTLPixelFormat) {
                    a.pixelFormat = format
                    a.isBlendingEnabled = true
                    a.sourceRGBBlendFactor = .sourceAlpha          // alpha = coverage: core pixels overwrite
                    a.destinationRGBBlendFactor = .oneMinusSourceAlpha
                    a.sourceAlphaBlendFactor = .one                 // alpha accumulates overlap count
                    a.destinationAlphaBlendFactor = .one
                }
                let inst = MTLRenderPipelineDescriptor()
                inst.label = "instances+aux"
                inst.vertexFunction = try fn("instanceVS")
                inst.fragmentFunction = try fn("instanceFS_aux")
                inst.colorAttachments[0].pixelFormat = offscreenFormat
                inst.colorAttachments[0].isBlendingEnabled = true
                inst.colorAttachments[0].sourceRGBBlendFactor = .one
                inst.colorAttachments[0].destinationRGBBlendFactor = .one
                inst.colorAttachments[0].sourceAlphaBlendFactor = .one
                inst.colorAttachments[0].destinationAlphaBlendFactor = .one
                auxBlend(inst.colorAttachments[Int(AuxAttachmentMotion.rawValue)], format: .rgba16Float)
                auxBlend(inst.colorAttachments[Int(AuxAttachmentClass.rawValue)], format: .rg16Float)
                instanceAuxPipeline = try device.makeRenderPipelineState(descriptor: inst)

                let grid = MTLRenderPipelineDescriptor()
                grid.label = "grid+aux"
                grid.vertexFunction = try fn("gridVS")
                grid.fragmentFunction = try fn("gridFS_aux")
                grid.colorAttachments[0].pixelFormat = offscreenFormat
                auxBlend(grid.colorAttachments[Int(AuxAttachmentMotion.rawValue)], format: .rgba16Float)
                auxBlend(grid.colorAttachments[Int(AuxAttachmentClass.rawValue)], format: .rg16Float)
                gridAuxPipeline = try device.makeRenderPipelineState(descriptor: grid)
            } catch {
                print("Renderer: capture pipelines unavailable: \(error)")
                captureReady = false
                return
            }
        }
        let (w, h) = offscreenSize
        if auxMotion == nil || auxMotion!.width != w || auxMotion!.height != h {
            func make(_ format: MTLPixelFormat, usage: MTLTextureUsage, label: String) -> MTLTexture? {
                let d = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: format, width: w, height: h, mipmapped: false)
                d.usage = usage; d.storageMode = .private
                let t = device.makeTexture(descriptor: d); t?.label = label; return t
            }
            auxMotion = make(.rgba16Float, usage: [.renderTarget, .shaderRead], label: "auxMotion")   // shaderRead: fgPrep
            auxClass = make(.rg16Float, usage: [.renderTarget, .shaderRead], label: "auxClass")
            ldrTexture = make(viewPixelFormat, usage: [.renderTarget, .shaderRead], label: "ldr")
        }
        captureReady = auxMotion != nil && auxClass != nil && ldrTexture != nil && instanceAuxPipeline != nil && gridAuxPipeline != nil
    }

    // MARK: - Resources

    private func ensureOffscreen(drawableSize: CGSize) {
        guard drawableSize.width > 0, drawableSize.height > 0 else { return }
        let w: Int, h: Int
        if settings.renderNative { w = max(16, Int(drawableSize.width) / 16 * 16); h = max(16, Int(drawableSize.height) / 16 * 16) }
        else if let ew = settings.renderWidth, let eh = settings.renderHeight, ew > 0, eh > 0 { w = ew; h = eh }
        else {
            let aspect = Double(drawableSize.width) / Double(drawableSize.height)
            let s = max(16, settings.renderShortSide)
            if aspect >= 1 { h = s; w = max(16, Int((Double(s) * aspect).rounded())) } else { w = s; h = max(16, Int((Double(s) / aspect).rounded())) }
        }
        if offscreen.count == 2 && offscreenSize.width == w && offscreenSize.height == h { return }
        let d = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: offscreenFormat, width: w, height: h, mipmapped: false)
        d.usage = [.renderTarget, .shaderRead]
        d.storageMode = .private
        offscreen = (0..<2).compactMap { i in
            let t = device.makeTexture(descriptor: d)
            t?.label = "offscreen\(i)"
            return t
        }
        writeIndex = 0
        lastRenderedIndex = 1
        offscreenSize = (w, h)
        auxMotion = nil; auxClass = nil; ldrTexture = nil
        frameGenerator = nil; frameGenFailed = false; dumpStaging = nil; mfxDumpStaging = nil; pendingGen = nil; pendingShow = nil   // sized to the offscreen images
        if captureSink != nil { ensureCaptureResources() }
    }

    // MARK: - Frame generation

    /// Per job (BenchmarkRunner.onJobStart): frameGenMode/Model/Pipeline from the config. Clears a previous failure.
    func configureFrameGeneration(mode: UInt32, model: UInt32, pipeline: UInt32) {
        _ = frameGenerator?.waitPrediction()            // ASYNC: no prediction may outlive the job
        pendingGen = nil; pendingShow = nil
        frameGenPipeline = pipeline
        if mode != frameGenMode || model != frameGenModel { frameGenerator = nil; metalFX = nil }
        frameGenerator?.prepared = [false, false]      // a new job restarts the simulation: never pair frames across jobs
        frameGenerator?.resetProfile()
        metalFX?.resetHistory(); metalFX?.resetProfile()
        frameGenMode = mode; frameGenModel = model
        frameGenFailed = false; frameGenStatus = nil
    }

    private func ensureFrameGen() {
        if frameGenMode == UInt32(NEON_FRAMEGEN_METALFX.rawValue) { frameGenerator = nil; ensureMetalFX(); return }
        metalFX = nil
        guard frameGenMode == UInt32(NEON_FRAMEGEN_COREML.rawValue) else { frameGenerator = nil; return }
        guard presentation.divisor >= 2, captureSink == nil else { frameGenerator = nil; return }
        if let g = frameGenerator, g.width == offscreenSize.width, g.height == offscreenSize.height { return }
        guard !frameGenFailed, offscreenSize.width > 0 else { return }
        frameGenerator = nil
        func fail(_ why: String) { frameGenStatus = "FG unavailable: \(why)"; frameGenFailed = true; print("NeonSwarm \(frameGenStatus!)") }
        guard frameGenModel == UInt32(NEON_FGMODEL_FUSION.rawValue) else { return fail("the COREML backend runs frameGenModel FUSION only") }
        ensureCaptureResources()               // aux pipelines + targets (shared with capture)
        guard captureReady, let library = device.makeDefaultLibrary() else { return fail("aux render targets unavailable") }
        do {
            let g = try FrameGenerator(device: device, library: library, width: offscreenSize.width, height: offscreenSize.height, computeUnits: frameGenComputeUnits)
            g.setDump(frameGenDump)
            frameGenerator = g
            frameGenStatus = nil
        } catch { fail("\(error)") }
    }

    private func ensureMetalFX() {
        guard presentation.divisor >= 2, captureSink == nil else { metalFX = nil; return }
        if let m = metalFX, m.width == offscreenSize.width, m.height == offscreenSize.height { return }
        guard !frameGenFailed, offscreenSize.width > 0 else { return }
        metalFX = nil
        func fail(_ why: String) { frameGenStatus = "FG unavailable: \(why)"; frameGenFailed = true; print("NeonSwarm \(frameGenStatus!)") }
        ensureCaptureResources()               // aux targets: the engine motion vectors MetalFX gets
        guard captureReady, let library = device.makeDefaultLibrary() else { return fail("aux render targets unavailable") }
        do {
            metalFX = try MetalFXFrameGen(device: device, library: library, queue: queue, width: offscreenSize.width, height: offscreenSize.height,
                                          hdrFormat: offscreenFormat, ldrFormat: viewPixelFormat, hdr: metalFXHDR)
            metalFX?.setDump(frameGenDump)
            frameGenStatus = nil
        } catch { fail("\(error)") }
    }

    /// summary.json "frameGenBackend": backend facts, or why generation is off; nil when no generator was requested.
    var frameGenInfo: [String: Any]? {
        if let g = frameGenerator { _ = g.waitPrediction(); return g.infoJSON }   // ASYNC: no prediction writing meanwhile
        if let m = metalFX { return m.infoJSON }
        if frameGenMode == UInt32(NEON_FRAMEGEN_METALFX.rawValue) { return ["backend": "METALFX", "available": false, "status": frameGenStatus ?? "not started"] }
        if frameGenMode == UInt32(NEON_FRAMEGEN_COREML.rawValue) { return ["backend": "COREML", "available": false, "status": frameGenStatus ?? "not started"] }
        return nil
    }

    private func ensureInstanceBuffers(capacity: Int) {
        guard capacity != instanceCapacity || instanceBuffers.count != maxInFlight else { return }
        let length = max(1, capacity) * MemoryLayout<NeonInstance>.stride
        instanceBuffers = (0..<maxInFlight).compactMap { i in
            let b = device.makeBuffer(length: length, options: .storageModeShared)
            b?.label = "instances\(i)"
            return b
        }
        instanceCapacity = capacity
    }

    // MARK: - Frame

    /// Returns false when nothing was presented (resources missing, no command buffer, no drawable);
    /// the caller must not log a frame record for such a call.
    func render(world: CoreWorld, in view: MTKView) -> Bool {
        let drawStart = CACurrentMediaTime()
        if lastDrawTime > 0 {
            let dt = drawStart - lastDrawTime
            if dt > 0 { timing.fps = timing.fps == 0 ? 1 / dt : timing.fps * 0.9 + (1 / dt) * 0.1 }
        }
        lastDrawTime = drawStart

        ensureOffscreen(drawableSize: view.drawableSize)
        ensureInstanceBuffers(capacity: world.instanceCapacity)
        guard offscreen.count == 2, !instanceBuffers.isEmpty else { return false }
        ensureFrameGen()                               // one-off (model load + first prediction): outside the timed span

        let waitStart = CACurrentMediaTime()
        inFlight.wait()
        let semaphoreWaitS = CACurrentMediaTime() - waitStart
        // cpu_encode_ms = CPU time to build + commit this frame's command buffer. It starts after the
        // in-flight wait and excludes the drawable acquisition and capture-slot waits below (they can
        // block for most of a frame on hardware when the CPU runs ahead of the display), matching the
        // Android span, which starts after vkWaitForFences/vkAcquireNextImageKHR and excludes its fg waits.
        // On generated frames the GPU wait + Core ML prediction are excluded too (gpu_ms / fg_ms), as on Android.
        let cpuStart = CACurrentMediaTime()
        var blockedS: CFTimeInterval = 0
        let slot = frameIndex % maxInFlight
        frameIndex += 1
        let instanceBuffer = instanceBuffers[slot]

        let renderNewFrame = presentedFrames % presentation.renderDivisor == 0 || renderedFrames == 0
        var count = 0
        if renderNewFrame {
            // The core writes render instances straight into the shared buffer.
            let ptr = instanceBuffer.contents().bindMemory(to: NeonInstance.self, capacity: instanceCapacity)
            count = world.fillInstances(into: ptr, capacity: instanceCapacity)
            lastInstanceCount = count
        }

        let target = renderNewFrame ? offscreen[writeIndex] : offscreen[lastRenderedIndex]
        let aspect = Float(target.width) / Float(target.height)
        let cam = world.camera
        let cfg = world.config
        let stats = world.stats
        let camNow = SIMD2<Float>(cam.x, cam.y)
        // Camera displacement over the last simulation tick (exact in lockstep, one tick per draw; an average over
        // the draw otherwise). A new job restarts the tick count: keep the last delta for that draw.
        if havePrevDraw && stats.tick > prevDrawTick { tickCameraDelta = (camNow - prevDrawCamera) / Float(stats.tick &- prevDrawTick) }
        prevDrawCamera = camNow; prevDrawTick = stats.tick; havePrevDraw = true
        var frameDt: Float = 0
        var cameraDelta = SIMD2<Float>(0, 0)
        if renderNewFrame && haveLastRendered {
            frameDt = Float(stats.tick &- lastRenderedTick) * cfg.fixedDeltaTime
            cameraDelta = camNow - lastRenderedCamera
        }
        let fgLive = presentation.scheduleMode == Int(NEON_MODE_FG.rawValue)   // paused (N60/N30): loaded, unused
        let fg = captureSink == nil && fgLive ? frameGenerator : nil
        let mfx = captureSink == nil && fgLive ? metalFX : nil
        let fgOn = fg != nil || mfx != nil           // either backend: aux targets + motion vectors per tick
        // frameGenPipeline ASYNC / ASYNC2 (Core ML, render:present 1:2 only — see header). ASYNC2: the render draw presents the
        // previous pair's generated frame and packs the new pair; the in-between draw presents the real frame k-1, waits for
        // the prediction and composes gen(k-1, k) for the next render draw — one more period for the Neural Engine.
        let wantAsync = frameGenPipeline == UInt32(NEON_FGPIPE_ASYNC.rawValue), wantAsync2 = frameGenPipeline == UInt32(NEON_FGPIPE_ASYNC2.rawValue)
        let asyncFG = fg != nil && wantAsync && presentation.divisor == 2
        let async2FG = fg != nil && wantAsync2 && presentation.divisor == 2
        fg?.pipeline = asyncFG ? "ASYNC" : async2FG ? "ASYNC2" : wantAsync ? "SERIAL (ASYNC needs render:present 1:2)" : wantAsync2 ? "SERIAL (ASYNC2 needs render:present 1:2)" : "SERIAL"
        let prevSlot = lastRenderedIndex
        if renderNewFrame, let p = pendingGen { _ = p.gen.waitPrediction(); pendingGen = nil }   // only after a failed present
        if !fgLive, let p = pendingGen { _ = p.gen.waitPrediction(); pendingGen = nil }   // paused mid-pair: drop it, no prediction left running
        let composing = !renderNewFrame && asyncFG && pendingGen?.gen === fg ? pendingGen : nil  // ASYNC: this draw shows gen(k-1, k)
        let between2 = !renderNewFrame && async2FG && pendingGen?.gen === fg ? pendingGen : nil  // ASYNC2: this draw shows k-1, composes gen(k-1, k)
        if !renderNewFrame { pendingGen = nil }
        if !async2FG { pendingShow = nil }
        let asyncPack = asyncFG && renderNewFrame && haveLastRendered && fg!.prepared[prevSlot] && auxMotion != nil && auxClass != nil
        let async2Pack = async2FG && renderNewFrame && haveLastRendered && fg!.prepared[prevSlot] && auxMotion != nil && auxClass != nil
        // Capture: motion vectors over the rendered-frame window (index.csv frame_dt_s). Frame generation: over ONE
        // tick — the unit the model was trained on (FusionContract), whatever the render rate.
        var uniforms = FrameUniforms(
            cameraPos: camNow,
            viewHalfExtent: SIMD2<Float>(settings.viewHalfWidth, settings.viewHalfWidth / aspect),
            arenaHalf: SIMD2<Float>(cfg.arenaHalfWidth, cfg.arenaHalfHeight),
            resolution: SIMD2<Float>(Float(target.width), Float(target.height)),
            time: stats.time, frameDt: fgOn ? cfg.fixedDeltaTime : frameDt, cameraDelta: fgOn ? tickCameraDelta : cameraDelta)

        if captureSink != nil && !captureReady { ensureCaptureResources() }
        let sink = (renderNewFrame && captureReady) ? captureSink : nil
        let slotStart = CACurrentMediaTime()
        let captureSlot = sink?.acquireSlot()          // blocks while the writer catches up (bounded memory)
        blockedS += CACurrentMediaTime() - slotStart

        guard var cmd = queue.makeCommandBuffer() else { inFlight.signal(); return false }
        cmd.label = "frame \(frameIndex)"
        // -fgProfile: commit the work so far under `label` and continue in a fresh command buffer.
        let profiling = frameGenProfile && fgOn && (renderNewFrame || composing != nil || between2 != nil) && sink == nil
        var profiled: [(String, MTLCommandBuffer)] = []
        func split(_ label: String) {
            guard profiling, let next = queue.makeCommandBuffer() else { return }
            cmd.label = "frame \(frameIndex) \(label)"; cmd.commit(); profiled.append((label, cmd))
            next.label = "frame \(frameIndex)"; cmd = next
        }
        let frameId = presentedFrames
        var presented = false                          // set when the drawable is enqueued; final by completion time
        let captureMeta = CaptureFrameMeta(tick: stats.tick, simTime: stats.time, cameraX: camNow.x, cameraY: camNow.y,
                                           cameraDX: cameraDelta.x, cameraDY: cameraDelta.y, frameDt: frameDt)

        // Present pass: aspect-fit + tonemap (passthrough 1 = the source is already LDR) into the drawable.
        func encodePresent(_ cb: MTLCommandBuffer, source: MTLTexture, passthrough: Float) {
            let acquireStart = CACurrentMediaTime()
            let drawable = view.currentDrawable            // may block until CAMetalLayer has a free drawable
            blockedS += CACurrentMediaTime() - acquireStart
            guard let drawable, let presentPass = view.currentRenderPassDescriptor,
                  let enc = cb.makeRenderCommandEncoder(descriptor: presentPass) else { return }
            let srcAspect = Double(source.width) / Double(source.height)
            let dstAspect = Double(view.drawableSize.width) / Double(max(1, view.drawableSize.height))
            var blit = BlitUniforms(uvScale: SIMD2<Float>(1, 1), uvOffset: SIMD2<Float>(0, 0), exposure: settings.exposure, passthrough: passthrough, pad1: 0, pad2: 0)
            if srcAspect > dstAspect { blit.uvScale.y = Float(srcAspect / dstAspect) } else { blit.uvScale.x = Float(dstAspect / srcAspect) }
            var u = uniforms
            enc.label = "present"
            enc.setRenderPipelineState(blitPipeline)
            enc.setVertexBytes(&u, length: MemoryLayout<FrameUniforms>.stride, index: Int(BufferIndexUniforms.rawValue))
            enc.setFragmentBytes(&blit, length: MemoryLayout<BlitUniforms>.stride, index: 0)
            enc.setFragmentTexture(source, index: 0)
            enc.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: 3)
            enc.endEncoding()
            #if !targetEnvironment(simulator)   // presentedTime / addPresentedHandler do not exist in the simulator SDK
            drawable.addPresentedHandler { [weak self] d in
                let t = d.presentedTime                   // host time the drawable was displayed; 0 if it never was
                guard t > 0 else { return }
                DispatchQueue.main.async { self?.onPresented?(frameId, t) }
            }
            #endif
            cb.present(drawable)
            presented = true
        }

        // ASYNC render draw: the real frame k-1 reaches the display first, in its own command buffer ahead of the scene.
        // ASYNC2 render draw: the previous pair's generated frame first (the real k-1 before the first pair); ASYNC2 in-between
        // draw: the pair's first real frame k-1 first, then the wait + compose.
        var realCmd: MTLCommandBuffer?
        var shownGenFgMs: Double?                      // ASYNC2 render draw presenting a generated frame: its Core ML ms
        if asyncPack || async2Pack || between2 != nil {
            guard let rc = queue.makeCommandBuffer() else { inFlight.signal(); return false }
            rc.label = "frame \(frameIndex) first"
            if async2Pack, let fg, let shown = pendingShow {
                encodePresent(rc, source: fg.generated, passthrough: 1); shownGenFgMs = shown
            } else if let b = between2 {
                encodePresent(rc, source: offscreen[b.prev], passthrough: 0)
            } else {
                encodePresent(rc, source: offscreen[prevSlot], passthrough: 0)
            }
            if async2Pack { pendingShow = nil }
            rc.commit()
            realCmd = rc
        }

        // Pass 1 — offscreen HDR scene (skipped on re-presented frames); aux targets for capture / frame generation
        let scenePass = MTLRenderPassDescriptor()
        scenePass.colorAttachments[0].texture = target
        scenePass.colorAttachments[0].loadAction = .clear
        scenePass.colorAttachments[0].storeAction = .store
        scenePass.colorAttachments[0].clearColor = MTLClearColor(red: 0, green: 0, blue: 0, alpha: 1)
        let capturing = sink != nil
        let withAux = capturing || (fgOn && renderNewFrame)
        if withAux, let m = auxMotion, let c = auxClass {
            for (i, t) in [(Int(AuxAttachmentMotion.rawValue), m), (Int(AuxAttachmentClass.rawValue), c)] {
                scenePass.colorAttachments[i].texture = t
                scenePass.colorAttachments[i].loadAction = .clear
                scenePass.colorAttachments[i].storeAction = .store
                scenePass.colorAttachments[i].clearColor = MTLClearColor(red: 0, green: 0, blue: 0, alpha: 0)
            }
        }
        // Render-cost effects (heavy scenes): lights before the scene pass, bloom after it.
        let fx = settings.effects
        if renderNewFrame && fx.any {
            effects.ensure(width: target.width, height: target.height, settings: fx)
            if fx.lightCount > 0 { effects.encodeLights(cmd, instances: instanceBuffer, count: count, uniforms: &uniforms, settings: fx) }
        }
        let lit = renderNewFrame && fx.lightCount > 0 && effects.lightTexture != nil
        if lit && withAux && effects.gridLitAuxPipeline == nil, let library = device.makeDefaultLibrary() {   // once
            effects.ensureLitAuxPipeline(library: library, hdrFormat: offscreenFormat)
        }
        if renderNewFrame, let enc = cmd.makeRenderCommandEncoder(descriptor: scenePass) {
            enc.label = withAux ? "scene+aux" : "scene"
            if lit, let lightTex = effects.lightTexture, let litPso = withAux ? effects.gridLitAuxPipeline : effects.gridLitPipeline {
                enc.setRenderPipelineState(litPso)
                effects.bindLitGrid(enc, light: lightTex, instances: instanceBuffer, count: count, settings: fx)
            } else {
                enc.setRenderPipelineState(withAux ? gridAuxPipeline! : gridPipeline)
            }
            enc.setVertexBytes(&uniforms, length: MemoryLayout<FrameUniforms>.stride, index: Int(BufferIndexUniforms.rawValue))
            enc.setFragmentBytes(&uniforms, length: MemoryLayout<FrameUniforms>.stride, index: Int(BufferIndexUniforms.rawValue))
            enc.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: 3)
            if count > 0 {
                enc.setRenderPipelineState(withAux ? instanceAuxPipeline! : instancePipeline)
                enc.setVertexBuffer(instanceBuffer, offset: 0, index: Int(BufferIndexInstances.rawValue))
                enc.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: 6, instanceCount: count)
            }
            enc.endEncoding()
            if fx.bloomLevels > 0 { effects.encodeBloom(cmd, hdr: target, settings: fx) }
        }

        // Capture: tonemap into the LDR texture at render resolution (what the player sees).
        var presentSource = target
        var presentPassthrough: Float = 0
        if capturing, let ldr = ldrTexture {
            let pass = MTLRenderPassDescriptor()
            pass.colorAttachments[0].texture = ldr
            pass.colorAttachments[0].loadAction = .dontCare
            pass.colorAttachments[0].storeAction = .store
            if let enc = cmd.makeRenderCommandEncoder(descriptor: pass) {
                var blit = BlitUniforms(uvScale: SIMD2<Float>(1, 1), uvOffset: SIMD2<Float>(0, 0), exposure: settings.exposure, passthrough: 0, pad1: 0, pad2: 0)
                enc.label = "tonemap→ldr"
                enc.setRenderPipelineState(blitPipeline)
                enc.setVertexBytes(&uniforms, length: MemoryLayout<FrameUniforms>.stride, index: Int(BufferIndexUniforms.rawValue))
                enc.setFragmentBytes(&blit, length: MemoryLayout<BlitUniforms>.stride, index: 0)
                enc.setFragmentTexture(target, index: 0)
                enc.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: 3)
                enc.endEncoding()
            }
            presentSource = ldr
            presentPassthrough = 1
        }

        // Frame generation: prep every rendered frame; on a render slot with a prepared previous frame, pack
        // (k-1, k) → commit + wait → Core ML → a second command buffer composes and presents gen(k-1, k).
        var fgParams = FgParams()
        var fgFrame = false
        // MetalFX baseline: gen(k-1, k) on the GPU in this command buffer, presented through the tonemapping blit.
        var mfxFrame = false
        var mfxDumpTick: UInt64?                      // MetalFX verification dump of this draw's generated frame
        if let mfx, renderNewFrame, !mfx.hdr, mfx.ldr.count == 2, let enc = cmd.makeRenderCommandEncoder(descriptor: {
            let d = MTLRenderPassDescriptor()
            d.colorAttachments[0].texture = mfx.ldr[writeIndex]; d.colorAttachments[0].loadAction = .dontCare; d.colorAttachments[0].storeAction = .store
            return d }()) {
            // LDR mode: this rendered frame as presented (the same tonemap blit as capture) — MetalFX's colour input
            var blit = BlitUniforms(uvScale: SIMD2<Float>(1, 1), uvOffset: SIMD2<Float>(0, 0), exposure: settings.exposure, passthrough: 0, pad1: 0, pad2: 0)
            enc.label = "mfx tonemap"
            enc.setRenderPipelineState(blitPipeline)
            enc.setVertexBytes(&uniforms, length: MemoryLayout<FrameUniforms>.stride, index: Int(BufferIndexUniforms.rawValue))
            enc.setFragmentBytes(&blit, length: MemoryLayout<BlitUniforms>.stride, index: 0)
            enc.setFragmentTexture(target, index: 0)
            enc.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: 3)
            enc.endEncoding()
        }
        if let mfx, renderNewFrame, let m = auxMotion, let c = auxClass, haveLastRendered && mfx.prepared[prevSlot] {
            let pxPerUnit = 0.5 * Float(target.width) / settings.viewHalfWidth
            split("scene")
            mfx.encode(cmd, prev: mfx.hdr ? offscreen[prevSlot] : mfx.ldr[prevSlot], cur: mfx.hdr ? target : mfx.ldr[writeIndex], auxMotion: m, auxClass: c,
                       bgMv: SIMD2<Float>(-tickCameraDelta.x * pxPerUnit, tickCameraDelta.y * pxPerUnit),
                       ticks: Float(stats.tick &- lastRenderedTick), tickS: cfg.fixedDeltaTime)
            split("metalfx")
            mfxFrame = true
            let genTick = (lastRenderedTick + stats.tick) / 2
            if mfx.wantsDump(generatedTick: genTick) { mfxDumpTick = genTick }
        }
        if let fg, renderNewFrame, let m = auxMotion, let c = auxClass {
            let pxPerUnit = 0.5 * Float(target.width) / settings.viewHalfWidth   // same scale on both axes
            fgParams = fg.params(exposure: settings.exposure, bgMv: SIMD2<Float>(-tickCameraDelta.x * pxPerUnit, tickCameraDelta.y * pxPerUnit))
            split("scene")
            fg.encodePrep(cmd, hdr: target, motion: m, cls: c, slot: writeIndex, params: &fgParams)
            split("prep")
            fg.slotTick[writeIndex] = stats.tick
            if haveLastRendered && fg.prepared[prevSlot] {
                fg.encodePack(cmd, prev: prevSlot, cur: writeIndex, params: &fgParams)
                fgFrame = true
            }
        }
        var fgGpuMs: Double = 0
        var fgMs: Double = -1
        var dumpTick: UInt64?
        var dumpPair = (prev: prevSlot, cur: writeIndex, params: fgParams)   // the pair a dump of this draw belongs to
        var serialFgCmd: MTLCommandBuffer?            // SERIAL: the command buffer after the Core ML wait (compose + present)
        if fgFrame, let fg {
            let genTick = (fg.slotTick[prevSlot] + stats.tick) / 2
            if fg.wantsDump(generatedTick: genTick), let m = auxMotion, let c = auxClass, let staging = ensureDumpStaging(), let blit = cmd.makeBlitCommandEncoder() {
                let size = MTLSize(width: m.width, height: m.height, depth: 1)
                blit.copy(from: m, sourceSlice: 0, sourceLevel: 0, sourceOrigin: MTLOrigin(), sourceSize: size, to: staging.motion, destinationOffset: 0,
                          destinationBytesPerRow: m.width * 8, destinationBytesPerImage: m.width * 8 * m.height)
                blit.copy(from: c, sourceSlice: 0, sourceLevel: 0, sourceOrigin: MTLOrigin(), sourceSize: size, to: staging.cls, destinationOffset: 0,
                          destinationBytesPerRow: m.width * 4, destinationBytesPerImage: m.width * 4 * m.height)
                blit.endEncoding()
                dumpTick = genTick
            }
            if realCmd != nil {
                // ASYNC: Core ML starts when this command buffer completes; the next draw composes and presents.
                fg.predictAfter(cmd)
                pendingGen = PendingGen(gen: fg, prev: prevSlot, cur: writeIndex, params: fgParams, dumpTick: dumpTick)
                dumpTick = nil
            } else {
                cmd.commit()
                let blockStart = CACurrentMediaTime()
                cmd.waitUntilCompleted()
                fgGpuMs = (cmd.gpuEndTime - cmd.gpuStartTime) * 1000
                fgMs = cmd.status == .completed ? fg.predict() : -1
                blockedS += CACurrentMediaTime() - blockStart
                guard let b = queue.makeCommandBuffer() else { inFlight.signal(); return false }
                b.label = "frame \(frameIndex) fg"
                serialFgCmd = b
                if fgMs >= 0 { fg.encodeCompose(b, prev: prevSlot, cur: writeIndex, params: &fgParams) }
                if profiling, let c = queue.makeCommandBuffer() {
                    b.label = "frame \(frameIndex) compose"; b.commit(); profiled.append(("compose", b))
                    c.label = "frame \(frameIndex) present"; serialFgCmd = c
                }
            }
        }
        // ASYNC composing draw / ASYNC2 in-between draw: wait for the prediction of the pair the last render draw packed, then
        // compose it (ASYNC presents it in this draw; ASYNC2 keeps it in the generator's output for the next render draw).
        if let p = composing ?? between2, let fg {
            let blockStart = CACurrentMediaTime()
            fgMs = fg.waitPrediction()
            let waitS = CACurrentMediaTime() - blockStart
            blockedS += waitS
            fg.recordAsyncWait(waitS * 1000)
            if fgMs >= 0 {
                var params = p.params
                fg.encodeCompose(cmd, prev: p.prev, cur: p.cur, params: &params)
                if composing != nil { split("compose") }   // ASYNC2: compose is the last buffer of this draw
            }
            dumpTick = p.dumpTick
            dumpPair = (p.prev, p.cur, p.params)
            if between2 != nil { pendingShow = fgMs >= 0 ? fgMs : nil }
        }
        // The last command buffer of this draw in queue order: GPU time, profile row, in-flight slot. It also carries the
        // present pass unless a first command buffer (realCmd) already presented.
        let presentCmd = serialFgCmd ?? cmd
        let composedNow = between2 != nil && fgMs >= 0                   // ASYNC2: composed here, shown by the next render draw
        let showGenerated = (fgFrame && fgMs >= 0) || (composing != nil && fgMs >= 0) || mfxFrame || shownGenFgMs != nil
        if let fg, showGenerated, !mfxFrame { presentSource = fg.generated; presentPassthrough = 1 }   // already LDR (as presented)
        if let mfx, mfxFrame { presentSource = mfx.generated; presentPassthrough = mfx.hdr ? 0 : 1 }   // HDR: tonemap like a real frame
        let splitGpuMs = fgGpuMs
        // Spans summed into gpu_ms besides the last buffer's: the -fgProfile splits and the first (present) command buffer.
        let firstLabel = shownGenFgMs != nil ? "present" : "presentReal"
        let earlier = (profiling && (showGenerated || realCmd != nil) ? profiled : []) + (realCmd.map { [(firstLabel, $0)] } ?? [])
        let profileRow = profiling && (showGenerated || realCmd != nil)
        let lastLabel = realCmd != nil ? (renderNewFrame ? "pack" : "compose") : "present"
        let serialRow = realCmd == nil && composing == nil
        // Profile rows go to the backend that generated this draw's frame (FUSION or MetalFX).
        let recordProfile: (([String: Double]) -> Void)? = frameGenerator.map { g in { g.recordProfile($0) } } ?? metalFX.map { m in { m.recordProfile($0) } }
        presentCmd.addCompletedHandler { [weak self] buffer in
            let own = (buffer.gpuEndTime - buffer.gpuStartTime) * 1000
            var gpu = own + splitGpuMs                 // split submit: both spans, not the wait
            var row = [lastLabel: own]                 // the earlier buffers ran first on this queue: their spans are final
            if splitGpuMs > 0 { row["pack"] = splitGpuMs }
            for (label, c) in earlier { let s = (c.gpuEndTime - c.gpuStartTime) * 1000; row[label] = s; gpu += s }
            if profileRow {
                if serialRow { row["total"] = gpu }
                recordProfile?(row)
            }
            if let sink, let slot = captureSlot { sink.commit(slot: slot, meta: captureMeta) }
            DispatchQueue.main.async {
                guard let self else { return }
                self.timing.gpuMs = gpu
                if presented { self.onGpuTime?(frameId, gpu) }
            }
            self?.inFlight.signal()
        }

        // Pass 2 — present (aspect-fit + tonemap unless already LDR); ASYNC render draws presented k-1 up front.
        if realCmd == nil { encodePresent(presentCmd, source: presentSource, passthrough: presentPassthrough) }

        // Capture readback: colour + aux into the writer's shared buffers.
        if let sink, let slotIndex = captureSlot, let ldr = ldrTexture, let m = auxMotion, let c = auxClass,
           let blit = cmd.makeBlitCommandEncoder() {
            let slot = sink.slot(slotIndex)
            let size = MTLSize(width: ldr.width, height: ldr.height, depth: 1)
            func copy(_ t: MTLTexture, _ b: MTLBuffer, _ bpr: Int) {
                blit.copy(from: t, sourceSlice: 0, sourceLevel: 0, sourceOrigin: MTLOrigin(x: 0, y: 0, z: 0), sourceSize: size,
                          to: b, destinationOffset: 0, destinationBytesPerRow: bpr, destinationBytesPerImage: bpr * ldr.height)
            }
            blit.label = "capture readback"
            copy(ldr, slot.color, sink.colorBytesPerRow)
            copy(m, slot.motion, sink.motionBytesPerRow)
            copy(c, slot.cls, sink.classBytesPerRow)
            blit.endEncoding()
        }

        // Verification dump (debug only, blocks): the generated frame joins the staged aux targets.
        if let fg, let tick = dumpTick, showGenerated || composedNow, let staging = dumpStaging, let blit = presentCmd.makeBlitCommandEncoder() {
            let g = fg.generated
            blit.copy(from: g, sourceSlice: 0, sourceLevel: 0, sourceOrigin: MTLOrigin(), sourceSize: MTLSize(width: g.width, height: g.height, depth: 1),
                      to: staging.gen, destinationOffset: 0, destinationBytesPerRow: g.width * 4, destinationBytesPerImage: g.width * 4 * g.height)
            blit.endEncoding()
            presentCmd.commit()
            let dumpStart = CACurrentMediaTime()
            presentCmd.waitUntilCompleted()
            fg.writeDump(generatedTick: tick, prev: dumpPair.prev, cur: dumpPair.cur, params: dumpPair.params, fgMs: fgMs, auxMotion: staging.motion, auxClass: staging.cls, gen: staging.gen)
            blockedS += CACurrentMediaTime() - dumpStart
        } else if let mfx, mfxFrame, let tick = mfxDumpTick, let staging = ensureMfxDumpStaging(), let blit = presentCmd.makeBlitCommandEncoder() {
            // MetalFX verification dump (debug only, blocks): the presented generated frame + its two LDR inputs.
            func copy(_ t: MTLTexture, _ b: MTLBuffer) {
                blit.copy(from: t, sourceSlice: 0, sourceLevel: 0, sourceOrigin: MTLOrigin(), sourceSize: MTLSize(width: t.width, height: t.height, depth: 1),
                          to: b, destinationOffset: 0, destinationBytesPerRow: t.width * 4, destinationBytesPerImage: t.width * 4 * t.height)
            }
            copy(mfx.generated, staging.gen); copy(mfx.ldr[prevSlot], staging.f0); copy(mfx.ldr[writeIndex], staging.f1)
            blit.endEncoding()
            presentCmd.commit()
            let dumpStart = CACurrentMediaTime()
            presentCmd.waitUntilCompleted()
            mfx.writeDump(generatedTick: tick, tick0: lastRenderedTick, tick1: stats.tick, gen: staging.gen, f0: staging.f0, f1: staging.f1)
            blockedS += CACurrentMediaTime() - dumpStart
        } else {
            presentCmd.commit()
        }
        if renderNewFrame {
            frameGenerator?.prepared[writeIndex] = fg != nil
            metalFX?.prepared[writeIndex] = mfx != nil
            lastRenderedIndex = writeIndex
            writeIndex = (writeIndex + 1) % 2
            renderedFrames += 1
            lastRenderedTick = stats.tick
            lastRenderedCamera = camNow
            haveLastRendered = true
        }
        if presented { presentedFrames += 1 }
        lastFrameRenderedScene = renderNewFrame
        lastFrameGenerated = showGenerated
        lastFgMs = showGenerated ? (shownGenFgMs ?? fgMs) : -1
        timing.cpuEncodeMs = (CACurrentMediaTime() - cpuStart - blockedS) * 1000
        timing.cpuWaitMs = (semaphoreWaitS + blockedS) * 1000
        return presented
    }

    private func ensureMfxDumpStaging() -> (gen: MTLBuffer, f0: MTLBuffer, f1: MTLBuffer)? {
        if let d = mfxDumpStaging { return d }
        let (w, h) = offscreenSize
        guard let g = device.makeBuffer(length: w * h * 4, options: .storageModeShared), let a = device.makeBuffer(length: w * h * 4, options: .storageModeShared),
              let b = device.makeBuffer(length: w * h * 4, options: .storageModeShared) else { return nil }
        mfxDumpStaging = (g, a, b)
        return mfxDumpStaging
    }

    private func ensureDumpStaging() -> (motion: MTLBuffer, cls: MTLBuffer, gen: MTLBuffer)? {
        if let d = dumpStaging { return d }
        let (w, h) = offscreenSize
        guard let m = device.makeBuffer(length: w * h * 8, options: .storageModeShared), let c = device.makeBuffer(length: w * h * 4, options: .storageModeShared),
              let g = device.makeBuffer(length: w * h * 4, options: .storageModeShared) else { return nil }
        dumpStaging = (m, c, g)
        return dumpStaging
    }
}
