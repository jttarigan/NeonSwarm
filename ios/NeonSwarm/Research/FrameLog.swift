// FrameLog.swift — per-frame benchmark records, kept in memory during a run and
// written as CSV afterwards (no file I/O in the frame loop).
//
// Every column is a measured value. Columns that cannot be measured on a given
// platform are written empty, never estimated.
import Foundation

struct FrameRecord {
    var frame: Int32 = 0
    var phase: UInt8 = 0                 // 0 warmup, 1 measure
    var wallS: Double = 0                // seconds since job start (CACurrentMediaTime)
    var tick: UInt64 = 0
    var simS: Float = 0
    var presentIntervalMs: Double = 0    // time since previous draw callback
    var cpuEncodeMs: Double = 0          // CPU build+commit span after the in-flight wait, drawable acquisition excluded (Renderer.render)
    var gpuMs: Double = -1               // MTLCommandBuffer gpuStart→gpuEnd; -1 until reported
    var rendered: UInt8 = 0              // 1 if the scene pass ran this frame (vs re-present)
    var simSteps: Int32 = 0              // fixed steps executed this frame
    var longFrame: UInt8 = 0             // presentInterval > 1.5 × expected
    var enemies: UInt32 = 0
    var projectiles: UInt32 = 0
    var particles: UInt32 = 0
    var particlesAmbient: UInt32 = 0
    var particlesDropped: UInt32 = 0
    var instances: UInt32 = 0
    var playerX: Float = 0
    var playerY: Float = 0
    var kills: UInt32 = 0
    var events: UInt32 = 0
    var thermalState: Int32 = 0          // ProcessInfo.ThermalState raw value (0 nominal … 3 critical)
    var memoryMB: Float = -1             // phys_footprint via task_info; -1 if unavailable
    var generated: UInt8 = 0             // 1 = presented image was synthesised by the frame generator (Core ML, FrameGenerator)
    var fgMs: Double = -1                // synthesis wall time; -1 = none
    var presentedS: Double = -1          // MTLDrawable.presentedTime relative to job start; -1 until the handler reports it
    var presentedIntervalMs: Double = -1 // delta to the previous presented frame's presentedS (true presentation interval); -1 = unavailable
    var mode: Int8 = -1                  // NeonScheduleMode (FG/N60/N30) of a frame-generation job's frame; -1 = none (empty cell)
    var lightLoop: Int32 = -1            // lightLoop the frame was rendered with (lightLoopSchedule); -1 = unknown (empty cell)
}

final class FrameLog {
    private(set) var records: [FrameRecord] = []

    /// Shared schema with runtime/src/frame_log.cpp. The five power columns are
    /// empty on iOS: there is no public API for battery current or per-block
    /// temperature (Instruments/MetricKit are out-of-process).
    static let csvHeader = "frame,phase,wall_s,tick,sim_s,present_interval_ms,cpu_encode_ms,gpu_ms,rendered,sim_steps,long_frame,enemies,projectiles,particles,particles_ambient,particles_dropped,instances,player_x,player_y,kills,events,thermal_state,memory_mb,battery_current_ma,battery_voltage_mv,power_w,battery_temp_c,thermal_headroom,generated,fg_ms,presented_interval_ms,mode,light_loop"

    static let modeNames = ["FG", "N60", "N30"]   // NeonScheduleMode

    init(expectedFrames: Int = 8192) { records.reserveCapacity(expectedFrames) }

    func reset(expectedFrames: Int) {
        records.removeAll(keepingCapacity: true)
        records.reserveCapacity(expectedFrames)
    }

    func append(_ r: FrameRecord) { records.append(r) }

    /// GPU times arrive asynchronously from command-buffer completion handlers.
    func setGpu(frame index: Int, ms: Double) {
        guard index >= 0, index < records.count else { return }
        records[index].gpuMs = ms
    }

    /// Presentation times arrive asynchronously from MTLDrawable presented handlers.
    func setPresented(frame index: Int, s: Double) {
        guard index >= 0, index < records.count else { return }
        records[index].presentedS = s
    }

    /// Fills presentedIntervalMs from consecutive presented frames. Idempotent; call before csv()/summary.
    func computePresentedIntervals() {
        var last: Double = -1
        for i in records.indices {
            let t = records[i].presentedS
            guard t >= 0 else { records[i].presentedIntervalMs = -1; continue }
            records[i].presentedIntervalMs = last >= 0 ? (t - last) * 1000 : -1
            last = t
        }
    }

    func csv() -> String {
        var s = FrameLog.csvHeader + "\n"
        s.reserveCapacity(records.count * 160)
        for r in records {
            s += "\(r.frame),\(r.phase == 1 ? "measure" : "warmup"),\(fmt(r.wallS, 4)),\(r.tick),\(fmt(Double(r.simS), 4)),"
            s += "\(fmt(r.presentIntervalMs, 3)),\(fmt(r.cpuEncodeMs, 3)),\(r.gpuMs >= 0 ? fmt(r.gpuMs, 3) : ""),\(r.rendered),\(r.simSteps),\(r.longFrame),"
            s += "\(r.enemies),\(r.projectiles),\(r.particles),\(r.particlesAmbient),\(r.particlesDropped),\(r.instances),"
            s += "\(fmt(Double(r.playerX), 4)),\(fmt(Double(r.playerY), 4)),\(r.kills),\(r.events),\(r.thermalState),\(r.memoryMB >= 0 ? fmt(Double(r.memoryMB), 1) : ""),,,,,,\(r.generated),\(r.fgMs >= 0 ? fmt(r.fgMs, 3) : ""),\(r.presentedIntervalMs >= 0 ? fmt(r.presentedIntervalMs, 3) : ""),"
            s += "\(r.mode >= 0 && r.mode < 3 ? FrameLog.modeNames[Int(r.mode)] : ""),\(r.lightLoop >= 0 ? String(r.lightLoop) : "")\n"
        }
        return s
    }

    private func fmt(_ v: Double, _ digits: Int) -> String { String(format: "%.\(digits)f", v) }
}

/// Descriptive statistics over a measured series (all values, no trimming).
struct SeriesStats: Encodable {
    let count: Int
    let mean: Double
    let min: Double
    let max: Double
    let p50: Double
    let p95: Double
    let p99: Double
    let stddev: Double

    init?(_ values: [Double]) {
        guard !values.isEmpty else { return nil }
        let sorted = values.sorted()
        func pct(_ p: Double) -> Double {
            let rank = p / 100 * Double(sorted.count - 1)
            let lo = Int(rank.rounded(.down)), hi = Swift.min(lo + 1, sorted.count - 1)
            return sorted[lo] + (sorted[hi] - sorted[lo]) * (rank - Double(lo))
        }
        count = sorted.count
        mean = sorted.reduce(0, +) / Double(sorted.count)
        min = sorted.first!; max = sorted.last!
        p50 = pct(50); p95 = pct(95); p99 = pct(99)
        let m = mean
        stddev = (sorted.reduce(0) { $0 + ($1 - m) * ($1 - m) } / Double(sorted.count)).squareRoot()
    }
}
