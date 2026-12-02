// benchmark_runner.h — job queue + per-frame recording + result export.
// Portable twin of ios/NeonSwarm/Research/BenchmarkRunner.swift. The host
// (Android JNI layer, or a headless test) owns the renderer and calls:
//   startNextJob()   → configure display from currentJob()
//   prepareFrame()   → (capture arming; no-op until capture exists here)
//   session()->advance(now)
//   recordFrame(sample)
// and reports GPU timestamps via reportGpuTime(frameId, ms). Lifecycle events that can disturb a job
// (app lost focus, surface lost, memory pressure, charger plugged …) go to noteInterruption(kind).
#pragma once
#include "frame_log.h"
#include "game_session.h"
#include "platform.h"
#include <atomic>
#include <memory>
#include <mutex>
#include <string>
#include <vector>

namespace neonrt {

struct Job {
    std::string name;
    NeonBenchmarkConfig config{};
};

// What the renderer knows about the frame it just produced.
struct FrameSample {
    int    rendererFrameId = 0;      // monotonically increasing presented-frame counter
    bool   renderedScene = true;     // false when a previous frame was re-presented
    bool   generatedScene = false;   // true when the presented image was synthesised by the frame generator
    double fgMs = -1;                // frame-generator compute wall time (Android: the NNAPI compute() call; GPU copies are in gpu_ms); -1 = none
    double cpuEncodeMs = 0;          // CPU fill/record/submit span after fence wait + acquire; excludes fg waits
    int    instanceCount = 0;
    int    renderWidth = 0, renderHeight = 0;
    int    renderRateHz = 60, presentRateHz = 60;
    int    scheduleMode = -1;        // NeonScheduleMode the frame ran in (frame-generation jobs), -1 = not a frame-generation job
    int    lightLoop = -1;           // lightLoop the frame was rendered with (lightLoopSchedule), -1 = unknown
    std::string fgBackendJson;       // frame-generator backend facts (JSON object), empty = none → summary "frameGenBackend": null
};

class BenchmarkRunner {
public:
    enum class Phase { Idle, Warmup, Measure, Done };

    BenchmarkRunner(PlatformHooks hooks, bool exitWhenDone);

    // Adds a job from JSON text; returns false and records the error if invalid.
    bool addJobJson(const std::string& name, const std::string& json);
    const std::vector<std::string>& loadErrors() const { return loadErrors_; }
    const std::vector<Job>& jobs() const { return jobs_; }
    int jobIndex() const { return jobIndex_; }
    const Job* currentJob() const { return (jobIndex_ >= 0 && jobIndex_ < (int)jobs_.size()) ? &jobs_[jobIndex_] : nullptr; }

    bool startNextJob(int rendererFrameCounter);
    void recordFrame(double nowSeconds, const FrameSample& sample);
    void reportGpuTime(int rendererFrameId, double ms);
    // Records a platform event against the running job (summary.json "interruptions"); ignored between
    // jobs. Thread-safe: hosts call it from their UI thread. Kinds shared with iOS: inactive, active,
    // background, memoryWarning, batteryStateChanged, lowPowerModeChanged; Android adds surfaceLost, surfaceBound.
    void noteInterruption(const std::string& kind);

    GameSession* session() const { return session_.get(); }
    // §7 schedules at the current simulation time (warm-up included; lockstep, so the same content gets the same step on
    // every device): the job's NeonScheduleMode and lightLoop (NEON_MODE_FG / config.lightLoop without a schedule).
    uint32_t scheduledMode() const;
    uint32_t scheduledLightLoop() const;
    Phase phase() const { return phase_; }
    bool finished() const { return phase_ == Phase::Done && jobIndex_ >= (int)jobs_.size() - 1; }
    bool shouldExit() const { return exitWhenDone_ && finished(); }
    const std::string& runId() const { return runId_; }
    std::string rootDir() const;
    std::string jobDir() const;          // <rootDir>/<nn>-<testId> of the current job (created when the job is written)
    std::string statusLine() const;

private:
    void finishJob(const FrameSample& last);
    std::string makeSummaryJson(const FrameSample& last) const;

    PlatformHooks hooks_;
    bool exitWhenDone_;
    std::string runId_;
    std::vector<Job> jobs_;
    std::vector<std::string> loadErrors_;
    int jobIndex_ = -1;
    std::unique_ptr<GameSession> session_;
    std::atomic<Phase> phase_{Phase::Idle};   // read by noteInterruption() from the host's UI thread
    FrameLog log_;
    double jobStartWall_ = 0;
    std::string stateStartJson_;
    std::string jobStartIso_;
    std::optional<double> lastDrawWall_;
    int rendererFrameAtStart_ = 0;
    int thermalStart_ = -1;
    float batteryStart_ = -1;
    uint64_t warmupTicks_ = 0;
    double expectedIntervalMs_ = 1000.0 / 60.0;
    int ticksPerDraw_ = 1;
    struct Interruption { std::string kind; double wallS; bool measure; };
    mutable std::mutex interruptionMutex_;   // guards interruptions_ (UI thread writes, render thread reads/clears)
    std::vector<Interruption> interruptions_;
};

} // namespace neonrt
