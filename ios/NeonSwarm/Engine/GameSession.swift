// GameSession.swift — fixed-timestep driver. Decouples the simulation rate
// (config.fixedDeltaTime) from the render/presentation rate of the display.
import QuartzCore

final class GameSession {
    let world: CoreWorld
    /// Present when the session was started from a benchmark file (Research Mode).
    private(set) var benchmark: NeonBenchmarkConfig?
    var input = NeonInput(moveX: 0, moveY: 0)
    let fixedDt: Double
    /// Indices of the last presets applied via hotkeys (nil = not preset-driven).
    private(set) var particlePresetIndex: UInt32?
    private(set) var motionPresetIndex: UInt32?
    /// Filled once the benchmark's end tick is reached; the simulation then freezes.
    private(set) var benchmarkResult: BenchmarkResult?

    struct BenchmarkResult {
        let testId: String
        let tick: UInt64
        let eventHash: UInt64
        let stateHash: UInt64
        var summary: String { String(format: "DONE tick %llu  event %016llx  state %016llx", tick, eventHash, stateHash) }
    }

    /// Tick at which a benchmark run is complete (warm-up + duration), if any.
    var benchmarkEndTick: UInt64? {
        guard let b = benchmark else { return nil }
        return UInt64(((Double(b.warmupSeconds) + Double(b.durationSeconds)) / fixedDt).rounded())
    }
    /// Upper bound on catch-up steps per frame; beyond this we drop simulated
    /// time rather than spiral. Counted in `droppedSimTime` so benchmarks can see it.
    var maxStepsPerFrame = 8
    /// Lockstep mode (frame capture): advance exactly this many ticks per draw,
    /// ignoring wall time, so frame N always shows tick N * ticksPerFrame.
    var lockstepTicksPerFrame: Int?

    private var accumulator: Double = 0
    private var lastTime: CFTimeInterval?
    private(set) var stepsLastFrame = 0
    private(set) var droppedSimTime: Double = 0
    private(set) var totalSteps: UInt64 = 0

    init(config: NeonConfig = CoreWorld.defaultConfig()) {
        world = CoreWorld(config: config)
        fixedDt = Double(config.fixedDeltaTime)
    }

    convenience init(benchmark: NeonBenchmarkConfig) {
        self.init(config: benchmark.sim)
        self.benchmark = benchmark
        particlePresetIndex = benchmark.particlePreset == NEON_PRESET_NONE ? nil : benchmark.particlePreset
        motionPresetIndex = benchmark.motionPreset == NEON_PRESET_NONE ? nil : benchmark.motionPreset
    }

    // MARK: Live workload switching (developer hotkeys / Research UI)

    func applyParticlePreset(_ preset: UInt32) {
        var c = world.config
        neon_config_apply_particle_preset(&c, preset)
        particlePresetIndex = preset
        restart(config: c)
    }

    func applyMotionPreset(_ preset: UInt32) {
        var c = world.config
        neon_config_apply_motion_preset(&c, preset)
        motionPresetIndex = preset
        restart(config: c)
    }

    func cycleMotionPreset(by delta: Int) {
        let count = Int(NEON_MOTION_PRESET_COUNT.rawValue)
        let cur = Int(motionPresetIndex ?? NEON_MOTION_MEDIUM.rawValue)
        applyMotionPreset(UInt32((cur + delta + count) % count))
    }

    var isGameOver: Bool { world.stats.playerAlive == 0 }

    /// Fraction of a tick elapsed since the last step (for render interpolation later).
    var interpolationAlpha: Float { Float(accumulator / fixedDt) }

    func advance(now: CFTimeInterval) {
        if let n = lockstepTicksPerFrame {
            var steps = 0
            while steps < n {
                if let end = benchmarkEndTick, world.stats.tick >= end { finishBenchmark(); break }
                world.step(input)
                steps += 1
            }
            stepsLastFrame = steps
            totalSteps += UInt64(steps)
            lastTime = now
            return
        }
        guard let last = lastTime else { lastTime = now; stepsLastFrame = 0; return }
        var frame = now - last
        lastTime = now
        if frame > 0.25 { frame = 0.25 }          // app was suspended; don't try to replay it all
        accumulator += frame

        var steps = 0
        while accumulator >= fixedDt && steps < maxStepsPerFrame {
            if let end = benchmarkEndTick, world.stats.tick >= end { finishBenchmark(); accumulator = 0; break }
            world.step(input)
            accumulator -= fixedDt
            steps += 1
        }
        if accumulator >= fixedDt {                // still behind after the cap
            droppedSimTime += accumulator
            accumulator = 0
        }
        stepsLastFrame = steps
        totalSteps += UInt64(steps)
    }

    func restart(config: NeonConfig? = nil) {
        world.reset(config: config)
        accumulator = 0
        lastTime = nil
        droppedSimTime = 0
        totalSteps = 0
        benchmarkResult = nil
    }

    /// Freezes the simulation at the end tick and captures the fingerprints.
    /// Exporting is the BenchmarkRunner's job.
    private func finishBenchmark() {
        guard benchmarkResult == nil, let b = benchmark else { return }
        benchmarkResult = BenchmarkResult(testId: b.testIdString, tick: world.stats.tick, eventHash: world.eventHash, stateHash: world.stateHash)
    }

    func setAutopilot(_ on: Bool) {
        var c = world.config
        c.autopilotMode = on ? UInt32(NEON_AUTOPILOT_WAYPOINTS.rawValue) : UInt32(NEON_AUTOPILOT_OFF.rawValue)
        restart(config: c)
    }

    var autopilotEnabled: Bool { world.config.autopilotMode == NEON_AUTOPILOT_WAYPOINTS.rawValue }
}
