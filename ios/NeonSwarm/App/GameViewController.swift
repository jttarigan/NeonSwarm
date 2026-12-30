// GameViewController.swift — hosts the MTKView and drives one frame:
//   input → fixed-step simulation → render → HUD.
// Developer shortcuts: three-finger tap or `P` toggles the autopilot, `R` restarts,
// `1`–`5` apply particle presets P0–P4, `[` / `]` cycle motion presets.
// Research Mode: launch with `-benchmark <name>[,<name>...]` to run configs/bench-<name>.json
// back to back; add `-exitWhenDone 1` for unattended automation.
import UIKit
import MetalKit
import GameController

final class GameViewController: UIViewController, MTKViewDelegate {
    private var mtkView: MTKView { view as! MTKView }
    private var renderer: Renderer!
    private var gameSession: GameSession?
    private var runner: BenchmarkRunner?
    private var session: GameSession { runner?.session ?? gameSession! }
    private var input: InputController!
    private let hud = HUDView()
    private var hudFrameCounter = 0
    private var hudEnabled = true      // Research Mode: off unless `-hud 1` (the HUD is UI work inside the measured frame loop)
    private var keyLatch: Set<GCKeyCode> = []
    private var statusNote = ""

    override func loadView() {
        guard let device = MTLCreateSystemDefaultDevice() else { fatalError("Metal is not supported on this device") }
        let v = MTKView(frame: UIScreen.main.bounds, device: device)
        v.colorPixelFormat = .bgra8Unorm
        v.depthStencilPixelFormat = .invalid
        v.preferredFramesPerSecond = 60          // presentation rate; simulation rate lives in NeonConfig
        v.framebufferOnly = true
        // Keep the default drawable pool (3). maximumDrawableCount = 2 was tried on 2026-09-08 to bound
        // CPU run-ahead: on the iPhone 12 it halved the presentation rate (every presented interval =
        // 2 refresh periods) in all eight matrix jobs — see docs/ARCHITECTURE.md.
        v.isMultipleTouchEnabled = true
        v.backgroundColor = .black
        view = v
    }

    override func viewDidLoad() {
        super.viewDidLoad()
        do { renderer = try Renderer(view: mtkView) } catch { fatalError("Renderer init failed: \(error)") }
        configureSession()
        input = InputController(hostView: view)
        input.onThreeFingerTap = { [weak self] in self?.toggleAutopilot() }
        if hudEnabled { hud.install(in: view) }
        mtkView.delegate = self
        print("NeonSwarm core \(CoreWorld.coreVersion), seed \(session.world.config.seed)")
    }

    /// Game Mode by default; Research Mode when benchmark files are requested.
    private func configureSession() {
        if let names = BenchmarkLoader.requestedName()?.split(separator: ",").map({ String($0).trimmingCharacters(in: .whitespaces) }), !names.isEmpty {
            let exitWhenDone = UserDefaults.standard.bool(forKey: "exitWhenDone")
            hudEnabled = UserDefaults.standard.object(forKey: "hud") != nil && UserDefaults.standard.bool(forKey: "hud")
            let r = BenchmarkRunner(names: names, deviceInfo: DeviceInfo.current(metal: renderer.device), exitWhenDone: exitWhenDone, hudEnabled: hudEnabled)
            r.onJobStart = { [weak self, weak r] job in
                self?.applyPresentation(job.config)
                // `-fgDumpFrom <tick> -fgDumpCount <n>`: write the generator's inputs/outputs for n generated frames
                // (training/nsfg/verify_runtime.py); `-fgComputeUnits all|cpuAndNeuralEngine|cpuAndGPU|cpuOnly`;
                // `-fgProfile 1`: per-pass GPU spans of the generated frames (summary.json frameGenBackend.gpuProfileMs).
                let d = UserDefaults.standard
                if let r, d.object(forKey: "fgDumpCount") != nil, d.integer(forKey: "fgDumpCount") > 0 {
                    self?.renderer.frameGenDump = FrameGenerator.DumpRequest(directory: r.jobDirectory().appendingPathComponent("fgdump", isDirectory: true),
                                                                             fromTick: UInt64(max(0, d.integer(forKey: "fgDumpFrom"))), count: d.integer(forKey: "fgDumpCount"))
                }
                self?.renderer.frameGenComputeUnits = FrameGenerator.computeUnits(named: d.string(forKey: "fgComputeUnits"))
                self?.renderer.frameGenProfile = d.bool(forKey: "fgProfile")
                self?.renderer.metalFXHDR = d.bool(forKey: "mfxHDR")   // `-mfxHDR 1`: MetalFX on the HDR frames
            }
            if !r.loadErrors.isEmpty {
                statusNote = r.loadErrors.joined(separator: "; ")
                print("NeonSwarm: \(statusNote)")
            }
            if UserDefaults.standard.bool(forKey: "fgLatencySweep") {
                // `-fgLatencySweep 1`: time the candidate fusion cores in Documents/fg_sweep first, with the view paused
                // (nothing else on the GPU/ANE), then run the suite as usual (FgLatencySweep.swift).
                mtkView.isPaused = true
                gameSession = GameSession()            // placeholder until the suite starts (viewDidLoad reads `session`)
                FgLatencySweep.run(device: renderer.device, deviceInfo: DeviceInfo.current(metal: renderer.device), outDir: r.rootURL) { [weak self] in
                    guard let self else { return }
                    if r.startNextJob(renderer: self.renderer) { self.runner = r }   // else: stays in the placeholder Game Mode
                    self.mtkView.isPaused = false
                }
                return
            }
            if r.startNextJob(renderer: renderer) {
                runner = r
                print("NeonSwarm research mode: \(r.jobs.map { $0.config.testIdString }.joined(separator: ", ")) → \(r.rootURL.path)")
                return
            }
            print("NeonSwarm: no runnable benchmark — falling back to Game Mode")
        }
        gameSession = GameSession()
    }

    private func applyPresentation(_ bench: NeonBenchmarkConfig) {
        if bench.renderWidth > 0 && bench.renderHeight > 0 {
            renderer.settings.renderWidth = Int(bench.renderWidth)
            renderer.settings.renderHeight = Int(bench.renderHeight)
        } else {
            renderer.settings.renderWidth = nil
            renderer.settings.renderHeight = nil
        }
        renderer.settings.renderNative = bench.renderNative != 0
        renderer.settings.effects = SceneEffects.Settings(bloomLevels: Int(bench.bloomLevels), bloomIntensity: bench.bloomIntensity,
                                                          bloomThreshold: bench.bloomThreshold, lightCount: Int(bench.lightCount),
                                                          lightRadius: bench.lightRadius, lightIntensity: bench.lightIntensity,
                                                          lightLoop: Int(bench.lightLoop))
        renderer.presentation = Renderer.Presentation(presentRateHz: Int(bench.presentRateHz), renderRateHz: Int(bench.renderRateHz))
        renderer.configureFrameGeneration(mode: bench.frameGenMode, model: bench.frameGenModel, pipeline: bench.frameGenPipeline)
        mtkView.preferredFramesPerSecond = Int(bench.presentRateHz)
    }

    private var workloadLine: String {
        var parts: [String] = []
        if let b = session.benchmark { parts.append("TEST \(b.testIdString)") } else { parts.append("GAME MODE") }
        if let p = session.particlePresetIndex { parts.append(BenchmarkLoader.presetName(field: "particlePreset", value: p)) }
        if let m = session.motionPresetIndex { parts.append(BenchmarkLoader.presetName(field: "motionPreset", value: m)) }
        parts.append("RENDER \(renderer.presentation.renderRateHz)Hz → PRESENT \(renderer.presentation.presentRateHz)Hz")
        parts.append("FRAMES \(renderer.renderedFrames)/\(renderer.presentedFrames)")
        if let r = runner { parts.append(r.statusLine) }
        if let r = session.benchmarkResult { parts.append(r.summary) }
        if !statusNote.isEmpty { parts.append(statusNote) }
        return parts.joined(separator: "  ")
    }

    override var prefersStatusBarHidden: Bool { true }
    override var prefersHomeIndicatorAutoHidden: Bool { true }
    override var supportedInterfaceOrientations: UIInterfaceOrientationMask { .portrait }

    // MARK: MTKViewDelegate

    func mtkView(_ view: MTKView, drawableSizeWillChange size: CGSize) {}

    func draw(in view: MTKView) {
        pollDeveloperKeys()
        let now = CACurrentMediaTime()
        runner?.prepareFrame(renderer: renderer)
        session.input = input.currentInput()
        session.advance(now: now)
        runner?.applySchedules(renderer: renderer)
        if renderer.render(world: session.world, in: view) {   // false = nothing presented → no frame record
            runner?.recordFrame(now: now, renderer: renderer)
        }

        hudFrameCounter += 1
        if hudEnabled && hudFrameCounter % 6 == 0 {
            hud.update(stats: session.world.stats, timing: renderer.timing, renderSize: renderer.offscreenSize,
                       instances: renderer.lastInstanceCount, autopilot: session.autopilotEnabled, gameOver: session.isGameOver,
                       workloadLine: workloadLine)
        }
    }

    private func pollDeveloperKeys() {
        func edge(_ code: GCKeyCode, _ action: () -> Void) {
            if input.isKeyPressed(code) { if !keyLatch.contains(code) { keyLatch.insert(code); action() } }
            else { keyLatch.remove(code) }
        }
        edge(.keyP) { toggleAutopilot() }
        edge(.keyR) { session.restart() }
        let particleKeys: [GCKeyCode] = [.one, .two, .three, .four, .five]
        for (i, k) in particleKeys.enumerated() { edge(k) { session.applyParticlePreset(UInt32(i)) } }
        edge(.openBracket) { session.cycleMotionPreset(by: -1) }
        edge(.closeBracket) { session.cycleMotionPreset(by: 1) }
    }

    private func toggleAutopilot() { session.setAutopilot(!session.autopilotEnabled) }

    // MARK: Touches

    override func touchesBegan(_ touches: Set<UITouch>, with event: UIEvent?) {
        if session.isGameOver { session.restart(); return }
        input.touchesBegan(touches, with: event)
    }
    override func touchesMoved(_ touches: Set<UITouch>, with event: UIEvent?) { input.touchesMoved(touches, with: event) }
    override func touchesEnded(_ touches: Set<UITouch>, with event: UIEvent?) { input.touchesEnded(touches, with: event) }
    override func touchesCancelled(_ touches: Set<UITouch>, with event: UIEvent?) { input.touchesEnded(touches, with: event) }
}
