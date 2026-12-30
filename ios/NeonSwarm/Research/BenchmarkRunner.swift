// BenchmarkRunner.swift — runs a queue of benchmark configs back to back:
//   load config → configure renderer/display → reset simulation → warm-up →
//   measure → write frames.csv + summary.json + config.json → next.
// The view controller calls `recordFrame` once per draw; everything else is
// driven from the simulation tick so runs are reproducible.
import Foundation
import MetalKit

final class BenchmarkRunner {
    struct Job {
        let name: String
        let config: NeonBenchmarkConfig
    }

    enum Phase: String { case idle, warmup, measure, done }

    private(set) var jobs: [Job] = []
    private(set) var loadErrors: [String] = []
    private(set) var jobIndex = -1
    private(set) var session: GameSession?
    private(set) var phase: Phase = .idle
    let runId: String
    let rootURL: URL
    let exitWhenDone: Bool

    /// Called before a job starts so the host can apply resolution / rates.
    var onJobStart: ((Job) -> Void)?

    private let log = FrameLog()
    private let deviceInfo: DeviceInfo
    private var jobStartWall: CFTimeInterval = 0
    private var jobStartDate = Date()
    private var lastDrawWall: CFTimeInterval?
    private var rendererFrameAtStart = 0
    private var thermalStart: Int32 = 0
    private var batteryStart: Float?
    private var warmupTicks: UInt64 = 0
    private var expectedIntervalMs: Double = 1000.0 / 60.0
    private var ticksPerDraw = 1
    private var capture: FrameCapture?
    private var captureTarget = 0
    private var captureDone = false

    let hudEnabled: Bool
    private var stateStart = RunState.current()

    /// Platform events that can disturb the running job (summary.json "interruptions", same kinds as the
    /// shared runtime): inactive/active = app lost/regained focus (call, Control Centre, notification pull-down),
    /// background, memoryWarning, batteryStateChanged, lowPowerModeChanged.
    struct Interruption: Encodable { let kind: String; let wallS: Double; let phase: String }
    private var interruptions: [Interruption] = []
    private var observers: [NSObjectProtocol] = []
    private var wasInactive = false
    private var lastBatteryState = UIDevice.current.batteryState

    init(names: [String], deviceInfo: DeviceInfo, exitWhenDone: Bool, hudEnabled: Bool) {
        self.deviceInfo = deviceInfo
        self.exitWhenDone = exitWhenDone
        self.hudEnabled = hudEnabled
        let f = ISO8601DateFormatter(); f.formatOptions = [.withFullDate, .withTime, .withColonSeparatorInTime]
        runId = f.string(from: Date()).replacingOccurrences(of: ":", with: "-")
        let docs = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
        rootURL = docs.appendingPathComponent("NeonSwarmResults", isDirectory: true).appendingPathComponent(runId, isDirectory: true)
        for n in names {
            do { jobs.append(Job(name: n, config: try BenchmarkLoader.load(name: n))) }
            catch { loadErrors.append("\(error)") }
        }
        observeInterruptions()
    }

    deinit { observers.forEach(NotificationCenter.default.removeObserver) }

    private func observeInterruptions() {
        UIDevice.current.isBatteryMonitoringEnabled = true
        lastBatteryState = UIDevice.current.batteryState
        func on(_ name: Notification.Name, _ body: @escaping (BenchmarkRunner) -> Void) {
            observers.append(NotificationCenter.default.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in
                if let self { body(self) }
            })
        }
        on(UIApplication.willResignActiveNotification) { $0.wasInactive = true; $0.noteInterruption("inactive") }
        // The launch-time didBecomeActive is not an interruption; only a return from an inactive spell is.
        on(UIApplication.didBecomeActiveNotification) { if $0.wasInactive { $0.wasInactive = false; $0.noteInterruption("active") } }
        on(UIApplication.didEnterBackgroundNotification) { $0.noteInterruption("background") }
        on(UIApplication.didReceiveMemoryWarningNotification) { $0.noteInterruption("memoryWarning") }
        on(UIDevice.batteryStateDidChangeNotification) {
            let now = UIDevice.current.batteryState
            if now != $0.lastBatteryState { $0.lastBatteryState = now; $0.noteInterruption("batteryStateChanged") }
        }
        on(.NSProcessInfoPowerStateDidChange) { $0.noteInterruption("lowPowerModeChanged") }
    }

    /// Ignored between jobs, like the shared runtime.
    func noteInterruption(_ kind: String) {
        guard phase == .warmup || phase == .measure else { return }
        interruptions.append(Interruption(kind: kind, wallS: ((CACurrentMediaTime() - jobStartWall) * 1000).rounded() / 1000, phase: phase.rawValue))
        print("NeonSwarm benchmark interruption: \(kind)")
    }

    var isFinished: Bool { phase == .done && jobIndex >= jobs.count - 1 }

    // MARK: Job lifecycle

    @discardableResult
    func startNextJob(renderer: Renderer) -> Bool {
        jobIndex += 1
        guard jobIndex < jobs.count else { phase = .done; return false }
        let job = jobs[jobIndex]
        onJobStart?(job)
        let s = GameSession(benchmark: job.config)
        session = s
        warmupTicks = UInt64((Double(job.config.warmupSeconds) / s.fixedDt).rounded())
        expectedIntervalMs = 1000.0 / Double(max(1, job.config.presentRateHz))
        let expectedFrames = Int((Double(job.config.warmupSeconds + job.config.durationSeconds) * Double(job.config.presentRateHz)).rounded()) + 64
        log.reset(expectedFrames: expectedFrames)
        jobStartWall = CACurrentMediaTime()
        jobStartDate = Date()
        lastDrawWall = nil
        interruptions.removeAll()
        rendererFrameAtStart = renderer.presentedFrames
        thermalStart = ProcessMetrics.thermalState()
        batteryStart = ProcessMetrics.batteryLevel()
        stateStart = RunState.current()
        phase = warmupTicks > 0 ? .warmup : .measure
        ticksPerDraw = max(1, Int((1.0 / s.fixedDt / Double(max(1, job.config.presentRateHz))).rounded()))
        captureTarget = Int(job.config.captureFrames)
        captureDone = false
        capture = nil
        renderer.captureSink = nil
        // Every benchmark job runs in lockstep: each draw advances exactly ticksPerDraw simulation ticks,
        // so frame k shows the same simulated content on every device and run (wall-clock stepping made
        // the per-frame content depend on frame jitter, and frame generation changed that jitter).
        // Pacing is measured independently (present_interval_ms / presented_interval_ms). Capture runs
        // additionally block on readback and are flagged non-representative for timing.
        s.lockstepTicksPerFrame = ticksPerDraw
        renderer.onGpuTime = { [weak self] frameId, ms in
            guard let self else { return }
            self.log.setGpu(frame: frameId - self.rendererFrameAtStart, ms: ms)
        }
        renderer.onPresented = { [weak self] frameId, t in
            guard let self else { return }
            self.log.setPresented(frame: frameId - self.rendererFrameAtStart, s: t - self.jobStartWall)
        }
        print("NeonSwarm benchmark start [\(jobIndex + 1)/\(jobs.count)] \(job.config.testIdString)")
        return true
    }

    /// Call once per draw, *before* the simulation advances: arms frame capture
    /// so that the first captured frame is the first measure-phase frame.
    func prepareFrame(renderer: Renderer) {
        guard let s = session, captureTarget > 0, !captureDone, capture == nil else { return }
        let nextTick = s.world.stats.tick + UInt64(ticksPerDraw)
        guard nextTick >= warmupTicks else { return }
        let dir = jobDirectory().appendingPathComponent("capture", isDirectory: true)
        guard let c = FrameCapture(device: renderer.device, directory: dir, width: renderer.offscreenSize.width, height: renderer.offscreenSize.height, maxFrames: captureTarget) else {
            print("NeonSwarm capture: could not create capture buffers"); captureDone = true; return
        }
        capture = c
        renderer.captureSink = c
        print("NeonSwarm capture: \(captureTarget) frames → \(dir.path)")
    }

    /// §7 schedules at the current simulation time (warm-up included; lockstep, so the same content gets the same step on
    /// every device): the job's NeonScheduleMode and lightLoop (NEON_MODE_FG / config.lightLoop without a schedule).
    /// Call once per draw after the simulation advanced, before rendering.
    func applySchedules(renderer: Renderer) {
        guard let s = session, jobIndex >= 0, jobIndex < jobs.count, phase == .warmup || phase == .measure else { return }
        let t = Double(s.world.stats.tick) * s.fixedDt
        var config = jobs[jobIndex].config
        renderer.presentation.scheduleMode = Int(neon_benchmark_mode_at(&config, t))
        renderer.settings.effects.lightLoop = Int(neon_benchmark_light_loop_at(&config, t))
    }

    /// Call once per draw, after the simulation advanced and the frame was encoded.
    func recordFrame(now: CFTimeInterval, renderer: Renderer) {
        guard let s = session, phase == .warmup || phase == .measure else { return }
        let stats = s.world.stats
        if stats.tick >= warmupTicks { phase = .measure }

        var r = FrameRecord()
        r.frame = Int32(renderer.presentedFrames - 1 - rendererFrameAtStart)
        r.phase = phase == .measure ? 1 : 0
        r.wallS = now - jobStartWall
        r.tick = stats.tick
        r.simS = stats.time
        if let last = lastDrawWall { r.presentIntervalMs = (now - last) * 1000 }
        lastDrawWall = now
        r.cpuEncodeMs = renderer.timing.cpuEncodeMs
        r.rendered = renderer.lastFrameRenderedScene ? 1 : 0
        r.simSteps = Int32(s.stepsLastFrame)
        r.longFrame = (r.frame > 0 && r.presentIntervalMs > expectedIntervalMs * 1.5) ? 1 : 0
        r.enemies = stats.enemiesAlive; r.projectiles = stats.projectilesAlive
        r.particles = stats.particlesAlive; r.particlesAmbient = stats.particlesAmbient; r.particlesDropped = stats.particlesDropped
        r.instances = UInt32(renderer.lastInstanceCount)
        r.playerX = stats.playerX; r.playerY = stats.playerY
        r.kills = stats.kills; r.events = stats.eventCount
        r.thermalState = ProcessMetrics.thermalState()
        r.memoryMB = ProcessMetrics.memoryFootprintMB()
        r.generated = renderer.lastFrameGenerated ? 1 : 0
        r.fgMs = renderer.lastFgMs
        if jobs[jobIndex].config.frameGenMode != UInt32(NEON_FRAMEGEN_NONE.rawValue) { r.mode = Int8(renderer.presentation.scheduleMode) }
        r.lightLoop = Int32(renderer.settings.effects.lightLoop)
        log.append(r)

        if let c = capture, !captureDone, c.isComplete {
            renderer.captureSink = nil
            captureDone = true
            let ticks = ticksPerDraw
            DispatchQueue.global(qos: .utility).async { [weak self] in
                c.finish(extra: ["ticks_per_drawn_frame": ticks, "render_rate_hz": renderer.presentation.renderRateHz,
                                 "present_rate_hz": renderer.presentation.presentRateHz, "test_id": self?.jobs[self?.jobIndex ?? 0].config.testIdString ?? ""])
                print("NeonSwarm capture: wrote \(c.framesWritten) frames (\(c.writeErrors) errors)")
            }
        }
        if s.benchmarkResult != nil { finishJob(renderer: renderer) }
    }

    func jobDirectory() -> URL {
        rootURL.appendingPathComponent(String(format: "%02d-%@", jobIndex, jobs[jobIndex].config.testIdString), isDirectory: true)
    }

    private func finishJob(renderer: Renderer) {
        guard let s = session, let result = s.benchmarkResult, jobIndex < jobs.count else { return }
        let job = jobs[jobIndex]
        // GPU times for the last few frames may still be in flight; write after a short grace period.
        phase = .done
        renderer.onGpuTime = nil
        renderer.onPresented = nil
        renderer.captureSink = nil
        // finish() is idempotent and waits for pending writes, so framesWritten is final for the summary.
        if let c = capture { captureDone = true; c.finish(extra: ["ticks_per_drawn_frame": ticksPerDraw]) }
        let summary = makeSummary(job: job, session: s, result: result, renderer: renderer)
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) { [weak self] in
            guard let self else { return }
            self.writeOutputs(job: job, summary: summary)
            if self.startNextJob(renderer: renderer) { return }
            print("NeonSwarm benchmark suite done: \(self.rootURL.path)")
            if self.exitWhenDone { exit(0) }
        }
    }

    // MARK: Output

    struct Summary: Encodable {
        struct Measure: Encodable {
            let frames: Int
            let renderedFrames: Int
            let generatedFrames: Int
            let longFrames: Int
            let wallSeconds: Double
            let simSeconds: Double
            let presentIntervalMs: SeriesStats?
            let presentedIntervalMs: SeriesStats?   // from MTLDrawable.presentedTime (true presentation interval)
            let longPresentedFrames: Int            // presented interval > 1.5x expected (true drops)
            let cpuEncodeMs: SeriesStats?
            let gpuMs: SeriesStats?
            let fgMs: SeriesStats?
            let enemies: SeriesStats?
            let particles: SeriesStats?
            let particlesAmbient: SeriesStats?
            let memoryMB: SeriesStats?
            let maxParticlesDropped: UInt32
            let thermalStateStart: Int32
            let thermalStateEnd: Int32
            let batteryLevelStart: Float?
            let batteryLevelEnd: Float?
            let droppedSimTimeSeconds: Double

            enum CodingKeys: String, CodingKey {
                case frames, renderedFrames, generatedFrames, longFrames, wallSeconds, simSeconds
                case presentIntervalMs, presentedIntervalMs, longPresentedFrames
                case cpuEncodeMs, gpuMs, fgMs, enemies, particles, particlesAmbient, memoryMB
                case maxParticlesDropped, thermalStateStart, thermalStateEnd, batteryLevelStart, batteryLevelEnd
                case droppedSimTimeSeconds
            }

            /// Hand-written so nil series/battery values are written as JSON `null`, matching the shared
            /// runtime's summary.json (the synthesized encoder would drop the key instead).
            func encode(to encoder: Encoder) throws {
                var c = encoder.container(keyedBy: CodingKeys.self)
                try c.encode(frames, forKey: .frames)
                try c.encode(renderedFrames, forKey: .renderedFrames)
                try c.encode(generatedFrames, forKey: .generatedFrames)
                try c.encode(longFrames, forKey: .longFrames)
                try c.encode(wallSeconds, forKey: .wallSeconds)
                try c.encode(simSeconds, forKey: .simSeconds)
                try c.encode(presentIntervalMs, forKey: .presentIntervalMs)
                try c.encode(presentedIntervalMs, forKey: .presentedIntervalMs)
                try c.encode(longPresentedFrames, forKey: .longPresentedFrames)
                try c.encode(cpuEncodeMs, forKey: .cpuEncodeMs)
                try c.encode(gpuMs, forKey: .gpuMs)
                try c.encode(fgMs, forKey: .fgMs)
                try c.encode(enemies, forKey: .enemies)
                try c.encode(particles, forKey: .particles)
                try c.encode(particlesAmbient, forKey: .particlesAmbient)
                try c.encode(memoryMB, forKey: .memoryMB)
                try c.encode(maxParticlesDropped, forKey: .maxParticlesDropped)
                try c.encode(thermalStateStart, forKey: .thermalStateStart)
                try c.encode(thermalStateEnd, forKey: .thermalStateEnd)
                try c.encode(batteryLevelStart, forKey: .batteryLevelStart)
                try c.encode(batteryLevelEnd, forKey: .batteryLevelEnd)
                try c.encode(droppedSimTimeSeconds, forKey: .droppedSimTimeSeconds)
            }
        }
        let runId: String
        let testId: String
        let jobIndex: Int
        let startedAt: String
        let endedAt: String
        let device: DeviceInfo
        let build: BuildInfo
        let stateStart: RunState
        let stateEnd: RunState
        let frameGenBackend: JSONValue   // Core ML facts (FrameGenerator.infoJSON) or null; Android: NNAPI facts
        let hudEnabled: Bool
        let renderWidth: Int
        let renderHeight: Int
        let renderRateHz: Int
        let presentRateHz: Int
        let frameGenMode: String
        let frameGenModel: String
        let frameGenPipeline: String
        let captureFrames: Int
        let interruptions: [Interruption]
        let finalTick: UInt64
        let eventHash: String
        let stateHash: String
        let measure: Measure
        let notes: [String]

        enum CodingKeys: String, CodingKey {
            case runId, testId, jobIndex, startedAt, endedAt, device, build, stateStart, stateEnd, frameGenBackend, hudEnabled
            case renderWidth, renderHeight, renderRateHz, presentRateHz, frameGenMode, frameGenModel, frameGenPipeline, captureFrames, interruptions, finalTick, eventHash, stateHash, measure, notes
        }
        func encode(to encoder: Encoder) throws {   // frameGenBackend must appear as null, not be dropped (runtime parity)
            var c = encoder.container(keyedBy: CodingKeys.self)
            try c.encode(runId, forKey: .runId); try c.encode(testId, forKey: .testId); try c.encode(jobIndex, forKey: .jobIndex)
            try c.encode(startedAt, forKey: .startedAt); try c.encode(endedAt, forKey: .endedAt)
            try c.encode(device, forKey: .device); try c.encode(build, forKey: .build)
            try c.encode(stateStart, forKey: .stateStart); try c.encode(stateEnd, forKey: .stateEnd)
            try c.encode(frameGenBackend, forKey: .frameGenBackend); try c.encode(hudEnabled, forKey: .hudEnabled)
            try c.encode(renderWidth, forKey: .renderWidth); try c.encode(renderHeight, forKey: .renderHeight)
            try c.encode(renderRateHz, forKey: .renderRateHz); try c.encode(presentRateHz, forKey: .presentRateHz)
            try c.encode(frameGenMode, forKey: .frameGenMode); try c.encode(frameGenModel, forKey: .frameGenModel)
            try c.encode(frameGenPipeline, forKey: .frameGenPipeline)
            try c.encode(captureFrames, forKey: .captureFrames); try c.encode(interruptions, forKey: .interruptions)
            try c.encode(finalTick, forKey: .finalTick); try c.encode(eventHash, forKey: .eventHash); try c.encode(stateHash, forKey: .stateHash)
            try c.encode(measure, forKey: .measure); try c.encode(notes, forKey: .notes)
        }
    }

    private func makeSummary(job: Job, session s: GameSession, result: GameSession.BenchmarkResult, renderer: Renderer) -> Summary {
        log.computePresentedIntervals()
        let m = log.records.filter { $0.phase == 1 }
        func series(_ f: (FrameRecord) -> Double, where pred: (FrameRecord) -> Bool = { _ in true }) -> SeriesStats? {
            SeriesStats(m.filter(pred).map(f))
        }
        let iso = ISO8601DateFormatter()
        let measure = Summary.Measure(
            frames: m.count,
            renderedFrames: m.filter { $0.rendered == 1 }.count,
            generatedFrames: m.filter { $0.generated == 1 }.count,
            longFrames: m.filter { $0.longFrame == 1 }.count,
            wallSeconds: (m.last?.wallS ?? 0) - (m.first?.wallS ?? 0),
            simSeconds: Double((m.last?.simS ?? 0) - (m.first?.simS ?? 0)),
            presentIntervalMs: series({ $0.presentIntervalMs }, where: { $0.frame > 0 }),
            presentedIntervalMs: series({ $0.presentedIntervalMs }, where: { $0.presentedIntervalMs >= 0 }),
            longPresentedFrames: m.filter { $0.presentedIntervalMs > expectedIntervalMs * 1.5 }.count,
            cpuEncodeMs: series({ $0.cpuEncodeMs }),
            gpuMs: series({ $0.gpuMs }, where: { $0.gpuMs >= 0 }),
            fgMs: series({ $0.fgMs }, where: { $0.fgMs >= 0 }),
            enemies: series({ Double($0.enemies) }),
            particles: series({ Double($0.particles) }),
            particlesAmbient: series({ Double($0.particlesAmbient) }),
            memoryMB: series({ Double($0.memoryMB) }, where: { $0.memoryMB >= 0 }),
            maxParticlesDropped: m.map { $0.particlesDropped }.max() ?? 0,
            thermalStateStart: thermalStart,
            thermalStateEnd: ProcessMetrics.thermalState(),
            batteryLevelStart: batteryStart,
            batteryLevelEnd: ProcessMetrics.batteryLevel(),
            droppedSimTimeSeconds: s.droppedSimTime)
        var notes = ["All values measured; empty/nil means not measurable on this platform.",
                     "LOCKSTEP: every draw advances exactly \(ticksPerDraw) simulation tick(s) (sim_steps), so per-frame content is identical across devices/runs; a stalled frame delays the simulation instead of dropping ticks (droppedSimTimeSeconds stays 0) - look at present interval maxima for stalls."]
        if job.config.captureFrames > 0 { notes.append("CAPTURE RUN (lockstep, readback + PNG encode active): timing is NOT representative; use for ground truth only.") }
        notes += [
                     "cpu_encode_ms = CPU time to build + commit the frame's command buffer, after the in-flight wait and excluding drawable acquisition (same span as Android's post-acquire timer); on generated frames also excluding the GPU wait and the Core ML prediction.",
                     "fg_ms = Core ML prediction wall time of the generated frame (generated=1); the Metal prep/pack/compose passes are part of gpu_ms, which sums the frame's two command buffers.",
                     "frameGenPipeline ASYNC: the render draw (rendered=1, generated=0) presents the previous real frame and runs scene+prep+pack, Core ML runs on a background queue, the next draw (rendered=0, generated=1) composes and presents the generated frame - a pair's GPU cost is the sum of both rows; frameGenBackend.asyncWaitMs = that draw's CPU wait for the prediction.",
                     "frameGenPipeline ASYNC2: the render draw (rendered=1, generated=1, fg_ms = that frame's prediction) presents the PREVIOUS pair's generated frame and runs scene+prep+pack; the next draw (rendered=0, generated=0) presents the pair's first real frame, waits for the prediction (frameGenBackend.asyncWaitMs) and composes the generated frame for the next render draw - two more presentation periods of latency than SERIAL; a pair's GPU cost is still the sum of both rows.",
                     "gpu_ms = MTLCommandBuffer gpuEndTime-gpuStartTime (includes both passes).",
                     "present_interval_ms = delta between draw-callback starts (CACurrentMediaTime at the top of draw(in:)), not presentation timestamps.",
                     "presented_interval_ms = delta between MTLDrawable.presentedTime of consecutive presented frames (true presentation interval); empty until the presented handler fires, so the last frames of a job can be blank. longPresentedFrames = presented intervals > 1.5x expected (true drops).",
                     "long_frame = present interval > 1.5x expected (callback-based).",
                     "stateStart/stateEnd = platform state sampled at job start/end (batteryState, lowPowerMode, brightness 0..1, refreshHz = UIScreen.maximumFramesPerSecond, thermalState); build = git + toolchain + core compile facts of this binary.",
                     "interruptions = platform events during this job (kind, wallS since job start, phase): inactive/active = app lost/regained focus, background, memoryWarning, batteryStateChanged, lowPowerModeChanged. A job with any entry is not a clean sample.",
                     "CAMetalLayer drawable pool = default (3)."]
        if deviceInfo.isSimulator { notes.append("SIMULATOR RUN: timing/thermal/memory are not representative of hardware.") }
        return Summary(
            runId: runId, testId: job.config.testIdString, jobIndex: jobIndex,
            startedAt: iso.string(from: jobStartDate), endedAt: iso.string(from: Date()),
            device: deviceInfo,
            build: BuildInfo.current(buildConfiguration: deviceInfo.buildConfiguration),
            stateStart: stateStart, stateEnd: RunState.current(),
            frameGenBackend: JSONValue(renderer.frameGenInfo), hudEnabled: hudEnabled,
            renderWidth: renderer.offscreenSize.width, renderHeight: renderer.offscreenSize.height,
            renderRateHz: renderer.presentation.renderRateHz, presentRateHz: renderer.presentation.presentRateHz,
            frameGenMode: BenchmarkLoader.presetName(field: "frameGenMode", value: job.config.frameGenMode),
            frameGenModel: BenchmarkLoader.presetName(field: "frameGenModel", value: job.config.frameGenModel),
            frameGenPipeline: BenchmarkLoader.presetName(field: "frameGenPipeline", value: job.config.frameGenPipeline),
            captureFrames: capture?.framesWritten ?? 0,
            interruptions: interruptions,
            finalTick: result.tick,
            eventHash: String(format: "%016llx", result.eventHash), stateHash: String(format: "%016llx", result.stateHash),
            measure: measure, notes: notes)
    }

    private func writeOutputs(job: Job, summary: Summary) {
        let dir = jobDirectory()
        do {
            try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            log.computePresentedIntervals()   // late presented handlers may have landed during the grace period
            try log.csv().write(to: dir.appendingPathComponent("frames.csv"), atomically: true, encoding: .utf8)
            try BenchmarkLoader.toJSON(job.config).write(to: dir.appendingPathComponent("config.json"), atomically: true, encoding: .utf8)
            let enc = JSONEncoder(); enc.outputFormatting = [.prettyPrinted, .sortedKeys]
            try enc.encode(summary).write(to: dir.appendingPathComponent("summary.json"))
            print("NeonSwarm benchmark wrote \(dir.lastPathComponent): frames=\(log.records.count) event=\(summary.eventHash)")
        } catch {
            print("NeonSwarm benchmark: failed to write results: \(error)")
        }
    }

    var statusLine: String {
        guard jobIndex >= 0, jobIndex < jobs.count, let s = session else {
            return jobs.isEmpty ? "NO JOBS \(loadErrors.joined(separator: "; "))" : "SUITE DONE (\(jobs.count) runs)"
        }
        let cfg = jobs[jobIndex].config
        let t = Double(s.world.stats.time)
        let total = Double(cfg.warmupSeconds + cfg.durationSeconds)
        var line = String(format: "RUN %d/%d %@ %@ %.1f/%.0fs", jobIndex + 1, jobs.count, cfg.testIdString, phase.rawValue.uppercased(), t, total)
        if let c = capture { line += " CAPTURE \(c.framesWritten)/\(captureTarget)" }
        return line
    }
}

/// A JSON value for summary fields built from JSONSerialization-style dictionaries (e.g. frameGenBackend): encodes
/// objects, arrays, strings, numbers, booleans and null, so the key appears as a JSON object like on Android.
enum JSONValue: Encodable {
    case null, bool(Bool), number(Double), string(String), array([JSONValue]), object([String: JSONValue])

    init(_ any: Any?) {
        switch any {
        case nil: self = .null
        case let b as Bool: self = .bool(b)
        case let n as NSNumber: self = CFGetTypeID(n) == CFBooleanGetTypeID() ? .bool(n.boolValue) : .number(n.doubleValue)
        case let i as Int: self = .number(Double(i))
        case let d as Double: self = .number(d)
        case let f as Float: self = .number(Double(f))
        case let u as UInt64: self = .number(Double(u))
        case let s as String: self = .string(s)
        case let a as [Any]: self = .array(a.map { JSONValue($0) })
        case let o as [String: Any]: self = .object(o.mapValues { JSONValue($0) })
        default: self = .string("\(any!)")
        }
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.singleValueContainer()
        switch self {
        case .null: try c.encodeNil()
        case .bool(let b): try c.encode(b)
        case .number(let n): try c.encode(n)
        case .string(let s): try c.encode(s)
        case .array(let a): try c.encode(a)
        case .object(let o): try c.encode(o)
        }
    }
}
