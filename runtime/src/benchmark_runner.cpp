#include "neonrt/benchmark_runner.h"
#include <chrono>
#include <cmath>
#include <cstdio>
#include <ctime>
#include <filesystem>
#include <fstream>

namespace neonrt {
namespace {

std::string isoNow(bool fileSafe) {
    std::time_t t = std::time(nullptr);
    std::tm tm{};
#if defined(_WIN32)
    gmtime_s(&tm, &t);
#else
    gmtime_r(&t, &tm);
#endif
    char b[32];
    std::strftime(b, sizeof b, fileSafe ? "%Y-%m-%dT%H-%M-%SZ" : "%Y-%m-%dT%H:%M:%SZ", &tm);
    return b;
}

std::string jsonStr(const std::string& s) {
    std::string o = "\"";
    for (char c : s) { if (c == '"' || c == '\\') { o += '\\'; o += c; } else if (c == '\n') o += "\\n"; else o += c; }
    return o + "\"";
}

std::string optStats(const std::optional<SeriesStats>& s) { return s ? s->json() : "null"; }

std::string enumName(const char* field, uint32_t value) {
    for (uint32_t i = 0; i < neon_field_count(); ++i)
        if (std::string(neon_field_name(i)) == field) { const char* n = neon_field_enum_name(i, value); return n ? n : "-"; }
    return "-";
}

} // namespace

BenchmarkRunner::BenchmarkRunner(PlatformHooks hooks, bool exitWhenDone)
    : hooks_(std::move(hooks)), exitWhenDone_(exitWhenDone), runId_(isoNow(true)) {}

bool BenchmarkRunner::addJobJson(const std::string& name, const std::string& json) {
    Job j; j.name = name;
    char err[256];
    int rc = neon_benchmark_config_from_json(json.c_str(), &j.config, err, sizeof err);
    if (rc != 0) { loadErrors_.push_back(name + ": " + err); return false; }
    jobs_.push_back(j);
    return true;
}

std::string BenchmarkRunner::rootDir() const { return hooks_.resultsRoot + "/" + runId_; }

std::string BenchmarkRunner::jobDir() const {
    char b[128]; std::snprintf(b, sizeof b, "/%02d-%s", jobIndex_, jobs_[jobIndex_].config.testId);
    return rootDir() + b;
}

bool BenchmarkRunner::startNextJob(int rendererFrameCounter) {
    ++jobIndex_;
    if (jobIndex_ >= (int)jobs_.size()) { phase_ = Phase::Done; return false; }
    const Job& job = jobs_[jobIndex_];
    session_ = std::make_unique<GameSession>(job.config);
    warmupTicks_ = static_cast<uint64_t>(std::llround(double(job.config.warmupSeconds) / session_->fixedDt()));
    expectedIntervalMs_ = 1000.0 / double(std::max<uint32_t>(1, job.config.presentRateHz));
    ticksPerDraw_ = std::max(1, (int)std::llround(1.0 / session_->fixedDt() / double(std::max<uint32_t>(1, job.config.presentRateHz))));
    size_t expected = size_t((double(job.config.warmupSeconds + job.config.durationSeconds) * double(job.config.presentRateHz))) + 64;
    log_.reset(expected);
    jobStartWall_ = hooks_.nowSeconds();
    jobStartIso_ = isoNow(false);
    lastDrawWall_.reset();
    { std::lock_guard<std::mutex> g(interruptionMutex_); interruptions_.clear(); }
    rendererFrameAtStart_ = rendererFrameCounter;
    thermalStart_ = hooks_.thermalState ? hooks_.thermalState() : -1;
    batteryStart_ = hooks_.batteryLevel ? hooks_.batteryLevel() : -1;
    stateStartJson_ = hooks_.runState ? hooks_.runState() : "";
    phase_ = warmupTicks_ > 0 ? Phase::Warmup : Phase::Measure;
    // Every benchmark job runs in lockstep (same as iOS): each draw advances exactly ticksPerDraw_
    // ticks, so per-frame content is identical across devices and runs; pacing is measured separately.
    // (Android capture export is still not implemented; lockstep already gives the tick↔frame mapping.)
    session_->lockstepTicksPerFrame = ticksPerDraw_;
    if (hooks_.log) hooks_.log(std::string("benchmark start ") + job.config.testId);
    return true;
}

uint32_t BenchmarkRunner::scheduledMode() const {
    const Job* job = currentJob();
    if (!job || !session_) return NEON_MODE_FG;
    return neon_benchmark_mode_at(&job->config, double(session_->stats().tick) * session_->fixedDt());
}

uint32_t BenchmarkRunner::scheduledLightLoop() const {
    const Job* job = currentJob();
    if (!job || !session_) return 0;
    return neon_benchmark_light_loop_at(&job->config, double(session_->stats().tick) * session_->fixedDt());
}

void BenchmarkRunner::reportGpuTime(int rendererFrameId, double ms) {
    log_.setGpu(rendererFrameId - rendererFrameAtStart_, ms);
}

void BenchmarkRunner::noteInterruption(const std::string& kind) {
    if (!(phase_ == Phase::Warmup || phase_ == Phase::Measure)) return;
    std::lock_guard<std::mutex> g(interruptionMutex_);
    interruptions_.push_back({kind, hooks_.nowSeconds() - jobStartWall_, phase_ == Phase::Measure});
    if (hooks_.log) hooks_.log("benchmark interruption: " + kind);
}

void BenchmarkRunner::recordFrame(double now, const FrameSample& s) {
    if (!session_ || !(phase_ == Phase::Warmup || phase_ == Phase::Measure)) return;
    NeonStats st = session_->stats();
    if (st.tick >= warmupTicks_) phase_ = Phase::Measure;

    FrameRecord r;
    r.frame = s.rendererFrameId - rendererFrameAtStart_;
    r.phase = phase_ == Phase::Measure ? 1 : 0;
    r.wallS = now - jobStartWall_;
    r.tick = st.tick; r.simS = st.time;
    if (lastDrawWall_) r.presentIntervalMs = (now - *lastDrawWall_) * 1000.0;
    lastDrawWall_ = now;
    r.cpuEncodeMs = s.cpuEncodeMs;
    r.rendered = s.renderedScene ? 1 : 0;
    r.generated = s.generatedScene ? 1 : 0;
    r.fgMs = s.fgMs;
    r.mode = static_cast<int8_t>(s.scheduleMode); r.lightLoop = s.lightLoop;
    r.simSteps = session_->stepsLastFrame();
    r.longFrame = (r.frame > 0 && r.presentIntervalMs > expectedIntervalMs_ * 1.5) ? 1 : 0;
    r.enemies = st.enemiesAlive; r.projectiles = st.projectilesAlive;
    r.particles = st.particlesAlive; r.particlesAmbient = st.particlesAmbient; r.particlesDropped = st.particlesDropped;
    r.instances = (uint32_t)s.instanceCount;
    r.playerX = st.playerX; r.playerY = st.playerY; r.kills = st.kills; r.events = st.eventCount;
    r.thermalState = hooks_.thermalState ? hooks_.thermalState() : -1;
    r.memoryMB = hooks_.memoryMB ? hooks_.memoryMB() : -1.0f;
    if (hooks_.power) { PowerSample ps = hooks_.power(); r.batteryCurrentMa = ps.batteryCurrentMa; r.batteryVoltageMv = ps.batteryVoltageMv; r.batteryTempC = ps.batteryTempC; r.thermalHeadroom = ps.thermalHeadroom; }
    log_.append(r);

    if (session_->benchmarkResult()) finishJob(s);
}

std::string BenchmarkRunner::makeSummaryJson(const FrameSample& last) const {
    const Job& job = jobs_[jobIndex_];
    const auto& result = *session_->benchmarkResult();
    std::vector<FrameRecord> m;
    for (const auto& r : log_.records()) if (r.phase == 1) m.push_back(r);
    auto series = [&](auto f, auto pred) { std::vector<double> v; for (const auto& r : m) if (pred(r)) v.push_back(f(r)); return SeriesStats::of(v); };
    auto all = [](const FrameRecord&) { return true; };
    int rendered = 0, generated = 0, longFrames = 0, longPresented = 0; uint32_t maxDropped = 0;
    for (const auto& r : m) {
        rendered += r.rendered; generated += r.generated; longFrames += r.longFrame; maxDropped = std::max(maxDropped, r.particlesDropped);
        if (r.presentedIntervalMs > expectedIntervalMs_ * 1.5) ++longPresented;
    }
    double wall = m.empty() ? 0 : m.back().wallS - m.front().wallS;
    double sim = m.empty() ? 0 : double(m.back().simS - m.front().simS);
    float batteryEnd = hooks_.batteryLevel ? hooks_.batteryLevel() : -1;
    int thermalEnd = hooks_.thermalState ? hooks_.thermalState() : -1;
    char hashes[64]; std::snprintf(hashes, sizeof hashes, "\"eventHash\":\"%016llx\",\"stateHash\":\"%016llx\"",
                                   (unsigned long long)result.eventHash, (unsigned long long)result.stateHash);
    std::string notes = "[\"All values measured; empty/nil means not measurable on this platform.\","
                        "\"LOCKSTEP: every draw advances exactly " + std::to_string(ticksPerDraw_) + " simulation tick(s) (sim_steps), so per-frame content is identical across devices/runs; a stalled frame delays the simulation instead of dropping ticks (droppedSimTimeSeconds stays 0) - look at present interval maxima for stalls.\"";
    if (job.config.captureFrames > 0) notes += ",\"CAPTURE RUN (lockstep): timing is NOT representative; use for ground truth only.\"";
    notes += ",\"cpu_encode_ms = CPU time to fill/record/submit the frame's command buffers, starting after the fence wait + swapchain acquire; on generated frames the fg fence wait and NPU inference are excluded (see gpu_ms/fg_ms).\","
             "\"present_interval_ms = delta between frame-loop iteration starts, not presentation timestamps.\","
             "\"stateStart/stateEnd = platform state sampled at job start/end (batteryState, lowPowerMode, brightness 0..1, refreshHz = active display mode, thermalState); build = git + toolchain + core compile facts of this binary.\","
             "\"presented_interval_ms = delta between presentation timestamps of consecutive presented frames (iOS: MTLDrawable.presentedTime); empty on Android (no presentation timestamps). longPresentedFrames = presented intervals > 1.5x expected.\","
             "\"gpu_ms = GPU timestamp query span of the frame's command buffer.\",\"long_frame = present interval > 1.5x expected.\","
             "\"power_w = |battery_current| x battery_voltage at the battery terminals (BatteryManager); whole-device, includes display.\","
             "\"interruptions = platform events during this job (kind, wallS since job start, phase): inactive/active = app lost/regained focus, background, memoryWarning, batteryStateChanged, lowPowerModeChanged, Android surfaceLost/surfaceBound. A job with any entry is not a clean sample.\","
             "\"fg_ms = NPU inference wall time for the generated frame (generated=1); GPU copies in/out of the NPU buffers are part of gpu_ms.\","
             "\"frameGenPipeline ASYNC: the render slot row (rendered=1, generated=0) presents the previous real frame + scene/prep/pack + the NPU run; the next row (rendered=0, generated=1) composes + presents the generated frame. ASYNC2: the render slot row (rendered=1, generated=1, fg_ms = that frame's NPU time) presents the PREVIOUS pair's generated frame + scene/prep/pack (no wait); the next row (rendered=0, generated=0) presents the pair's first real frame, waits for the pack, runs the NPU (frameGenBackend.asyncBlockMs) and composes for the next render slot. A pair's GPU cost = the sum of both rows (tools/summarize.py gpu/rf).\"]";
    auto num = [](float v) { char b[32]; if (v < 0) return std::string("null"); std::snprintf(b, sizeof b, "%.4g", v); return std::string(b); };

    std::string j = "{\n";
    j += "  \"runId\": " + jsonStr(runId_) + ",\n";
    j += "  \"testId\": " + jsonStr(job.config.testId) + ",\n";
    j += "  \"jobIndex\": " + std::to_string(jobIndex_) + ",\n";
    j += "  \"startedAt\": " + jsonStr(jobStartIso_) + ",\n";
    j += "  \"endedAt\": " + jsonStr(isoNow(false)) + ",\n";
    j += "  \"device\": " + hooks_.deviceInfoJson + ",\n";
    j += "  \"build\": " + (hooks_.buildInfoJson.empty() ? std::string("null") : hooks_.buildInfoJson) + ",\n";
    std::string stateEnd = hooks_.runState ? hooks_.runState() : "";
    j += "  \"stateStart\": " + (stateStartJson_.empty() ? std::string("null") : stateStartJson_) + ",\n";
    j += "  \"stateEnd\": " + (stateEnd.empty() ? std::string("null") : stateEnd) + ",\n";
    j += "  \"frameGenBackend\": " + (last.fgBackendJson.empty() ? std::string("null") : last.fgBackendJson) + ",\n";
    j += std::string("  \"hudEnabled\": ") + (hooks_.hudEnabled ? "true" : "false") + ",\n";
    j += "  \"renderWidth\": " + std::to_string(last.renderWidth) + ", \"renderHeight\": " + std::to_string(last.renderHeight) + ",\n";
    j += "  \"renderRateHz\": " + std::to_string(last.renderRateHz) + ", \"presentRateHz\": " + std::to_string(last.presentRateHz) + ",\n";
    j += "  \"frameGenMode\": " + jsonStr(enumName("frameGenMode", job.config.frameGenMode)) + ",\n";
    j += "  \"frameGenModel\": " + jsonStr(enumName("frameGenModel", job.config.frameGenModel)) + ",\n";
    j += "  \"frameGenPipeline\": " + jsonStr(enumName("frameGenPipeline", job.config.frameGenPipeline)) + ",\n";
    j += "  \"captureFrames\": 0,\n";
    {
        std::lock_guard<std::mutex> g(interruptionMutex_);
        j += "  \"interruptions\": [";
        for (size_t i = 0; i < interruptions_.size(); ++i) {
            char b[64]; std::snprintf(b, sizeof b, ",\"wallS\":%.3f,\"phase\":", interruptions_[i].wallS);
            j += std::string(i ? "," : "") + "{\"kind\":" + jsonStr(interruptions_[i].kind) + b + (interruptions_[i].measure ? "\"measure\"}" : "\"warmup\"}");
        }
        j += "],\n";
    }
    j += "  \"finalTick\": " + std::to_string(result.tick) + ",\n";
    j += std::string("  ") + hashes + ",\n";
    j += "  \"measure\": {\n";
    j += "    \"frames\": " + std::to_string(m.size()) + ", \"renderedFrames\": " + std::to_string(rendered) + ", \"generatedFrames\": " + std::to_string(generated) + ", \"longFrames\": " + std::to_string(longFrames) + ",\n";
    char wb[96]; std::snprintf(wb, sizeof wb, "    \"wallSeconds\": %.6f, \"simSeconds\": %.6f,\n", wall, sim); j += wb;
    j += "    \"presentIntervalMs\": " + optStats(series([](const FrameRecord& r) { return r.presentIntervalMs; }, [](const FrameRecord& r) { return r.frame > 0; })) + ",\n";
    j += "    \"presentedIntervalMs\": " + optStats(series([](const FrameRecord& r) { return r.presentedIntervalMs; }, [](const FrameRecord& r) { return r.presentedIntervalMs >= 0; })) + ",\n";
    j += "    \"longPresentedFrames\": " + std::to_string(longPresented) + ",\n";
    j += "    \"cpuEncodeMs\": " + optStats(series([](const FrameRecord& r) { return r.cpuEncodeMs; }, all)) + ",\n";
    j += "    \"gpuMs\": " + optStats(series([](const FrameRecord& r) { return r.gpuMs; }, [](const FrameRecord& r) { return r.gpuMs >= 0; })) + ",\n";
    j += "    \"fgMs\": " + optStats(series([](const FrameRecord& r) { return r.fgMs; }, [](const FrameRecord& r) { return r.fgMs >= 0; })) + ",\n";
    j += "    \"enemies\": " + optStats(series([](const FrameRecord& r) { return double(r.enemies); }, all)) + ",\n";
    j += "    \"particles\": " + optStats(series([](const FrameRecord& r) { return double(r.particles); }, all)) + ",\n";
    j += "    \"particlesAmbient\": " + optStats(series([](const FrameRecord& r) { return double(r.particlesAmbient); }, all)) + ",\n";
    j += "    \"memoryMB\": " + optStats(series([](const FrameRecord& r) { return double(r.memoryMB); }, [](const FrameRecord& r) { return r.memoryMB >= 0; })) + ",\n";
    j += "    \"powerW\": " + optStats(series([](const FrameRecord& r) { return std::fabs(double(r.batteryCurrentMa)) * double(r.batteryVoltageMv) / 1e6; },
                                            [](const FrameRecord& r) { return r.batteryCurrentMa != -1 && r.batteryVoltageMv > 0; })) + ",\n";
    j += "    \"batteryTempC\": " + optStats(series([](const FrameRecord& r) { return double(r.batteryTempC); }, [](const FrameRecord& r) { return r.batteryTempC > -999; })) + ",\n";
    j += "    \"thermalHeadroom\": " + optStats(series([](const FrameRecord& r) { return double(r.thermalHeadroom); }, [](const FrameRecord& r) { return r.thermalHeadroom >= 0; })) + ",\n";
    j += "    \"maxParticlesDropped\": " + std::to_string(maxDropped) + ",\n";
    j += "    \"thermalStateStart\": " + std::to_string(thermalStart_) + ", \"thermalStateEnd\": " + std::to_string(thermalEnd) + ",\n";
    j += "    \"batteryLevelStart\": " + num(batteryStart_) + ", \"batteryLevelEnd\": " + num(batteryEnd) + ",\n";
    char db[64]; std::snprintf(db, sizeof db, "    \"droppedSimTimeSeconds\": %.6f\n", session_->droppedSimTime()); j += db;
    j += "  },\n";
    j += "  \"notes\": " + notes + "\n}\n";
    return j;
}

void BenchmarkRunner::finishJob(const FrameSample& last) {
    if (!session_ || !session_->benchmarkResult() || jobIndex_ >= (int)jobs_.size()) return;
    phase_ = Phase::Done;
    const Job& job = jobs_[jobIndex_];
    std::string dir = jobDir();
    std::error_code ec;
    std::filesystem::create_directories(dir, ec);
    std::string summary = makeSummaryJson(last);
    {
        std::ofstream f(dir + "/frames.csv"); f << log_.csv();
        std::ofstream c(dir + "/config.json");
        std::string buf(neon_benchmark_config_to_json(&job.config, nullptr, 0) + 1, '\0');
        neon_benchmark_config_to_json(&job.config, &buf[0], (uint32_t)buf.size());
        c << buf.c_str();
        std::ofstream s(dir + "/summary.json"); s << summary;
    }
    if (hooks_.log) hooks_.log(std::string("benchmark wrote ") + dir + " frames=" + std::to_string(log_.records().size()));
    startNextJob(last.rendererFrameId + 1);
}

std::string BenchmarkRunner::statusLine() const {
    const Job* job = currentJob();
    if (!job || !session_) return jobs_.empty() ? "NO JOBS" : "SUITE DONE";
    const char* ph = phase_ == Phase::Warmup ? "WARMUP" : phase_ == Phase::Measure ? "MEASURE" : phase_ == Phase::Done ? "DONE" : "IDLE";
    char b[160];
    std::snprintf(b, sizeof b, "RUN %d/%d %s %s %.1f/%.0fs", jobIndex_ + 1, (int)jobs_.size(), job->config.testId, ph,
                  double(session_->stats().time), double(job->config.warmupSeconds + job->config.durationSeconds));
    return b;
}

} // namespace neonrt
