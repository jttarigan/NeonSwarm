#include "engine.h"
#include "fg_sweep.h"
#include "npu_probe.h"
#include <android/log.h>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>

#define LOGI(...) __android_log_print(ANDROID_LOG_INFO, "NeonSwarm", __VA_ARGS__)

namespace {
double monotonicSeconds() { return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count(); }
}

Engine::Engine(const std::string& resultsRoot, const std::string& deviceInfoJson, const std::string& buildInfoJson,
               const std::vector<JobSpec>& jobs, bool exitWhenDone, bool hudEnabled)
    : resultsRoot_(resultsRoot) {
    renderer_ = std::make_unique<VkRenderer>();
    if (!jobs.empty()) {
        neonrt::PlatformHooks hooks;
        hooks.nowSeconds = [] { return monotonicSeconds(); };
        hooks.thermalState = [this] { return thermal_.load(); };
        hooks.memoryMB = [] { return readResidentMB(); };
        hooks.batteryLevel = [this] { return battery_.load(); };
        hooks.power = [this] { neonrt::PowerSample p; p.batteryCurrentMa = currentMa_; p.batteryVoltageMv = voltageMv_; p.batteryTempC = batteryTempC_; p.thermalHeadroom = headroom_; return p; };
        hooks.log = [](const std::string& s) { LOGI("%s", s.c_str()); };
        hooks.deviceInfoJson = deviceInfoJson;
        hooks.runState = [this] { std::lock_guard<std::mutex> g(stateMutex_); return runStateJson_; };
        // Kotlin's git/toolchain facts + the core library's own compile-time facts (optimisation, fp-contract canary).
        std::string build = buildInfoJson.empty() ? "{}" : buildInfoJson;
        build.insert(build.size() - 1, std::string(build.size() > 2 ? "," : "") + "\"core\":" + neon_core_build_info());
        hooks.buildInfoJson = build;
        hooks.hudEnabled = hudEnabled;
        hooks.resultsRoot = resultsRoot;
        runner_ = std::make_unique<neonrt::BenchmarkRunner>(hooks, exitWhenDone);
        for (const auto& j : jobs) runner_->addJobJson(j.name, j.json);
        for (const auto& e : runner_->loadErrors()) { LOGI("config error: %s", e.c_str()); statusNote_ += e + " "; }
        if (runner_->jobs().empty()) { runner_.reset(); LOGI("no runnable benchmark, falling back to Game Mode"); }
    }
    if (!runner_) {
        NeonConfig c; neon_config_default(&c);
        game_ = std::make_unique<neonrt::GameSession>(c);
    }
    running_ = true;
    thread_ = std::thread([this] { threadMain(); });
}

Engine::~Engine() {
    running_ = false;
    if (thread_.joinable()) thread_.join();
    if (probeThread_.joinable()) probeThread_.join();
    renderer_.reset();
    if (boundWindow_) ANativeWindow_release(boundWindow_);
    if (window_ && window_ != boundWindow_) ANativeWindow_release(window_);
}

void Engine::setWindow(ANativeWindow* window) {
    std::lock_guard<std::mutex> g(windowMutex_);
    if (window_ && window_ != boundWindow_) ANativeWindow_release(window_);
    window_ = window;
}

void Engine::runFgSweepIfRequested() {
    std::string dir;
    { std::lock_guard<std::mutex> g(fgModelMutex_); dir.swap(fgSweepDir_); }
    if (dir.empty()) return;
    statusNote_ = "FG LATENCY SWEEP RUNNING";
    std::string json = runFgSweep(renderer_->vkDevice(), renderer_->vkPhysicalDevice(), dir, fgPreference_, fgBurst_,
                                  [](const std::string& m) { LOGI("%s", m.c_str()); });
    std::string out = (runner_ ? runner_->rootDir() : resultsRoot_);
    std::error_code ec; std::filesystem::create_directories(out, ec);
    std::ofstream(out + "/fg_sweep.json") << json;
    LOGI("FG sweep written to %s/fg_sweep.json", out.c_str());
    statusNote_ = "";
}

void Engine::startNpuProbe() {
    probeThread_ = std::thread([this] {
        statusNote_ = "NPU PROBE RUNNING";
        std::string json = runNpuProbe([](const std::string& m) { LOGI("%s", m.c_str()); });
        std::ofstream f(resultsRoot_ + "/npu_probe.json"); f << json;
        LOGI("npu probe written to %s/npu_probe.json", resultsRoot_.c_str());
        statusNote_ = "NPU PROBE DONE";
    });
}

bool Engine::setFgModel(const std::string& manifestJson, const std::vector<uint8_t>& weights, const std::string& sourceJson) {
    auto m = std::make_shared<neonrt::FusionCoreModel>();
    std::string err;
    if (!m->load(manifestJson, weights, err)) { LOGI("fg model: %s", err.c_str()); return false; }
    LOGI("fg model: %dx%d cin %d, %zu convs, %.2f GMAC, source %s", m->width, m->height, m->cin, m->convs.size(), m->gmac(m->height, m->width), sourceJson.c_str());
    std::lock_guard<std::mutex> g(fgModelMutex_);
    fgModel_ = std::move(m);
    fgModelSource_ = sourceJson.empty() ? "null" : sourceJson;
    return true;
}

void Engine::tap() { tapRequested_ = true; }
void Engine::toggleAutopilot() { autopilotToggleRequested_ = true; }

neonrt::GameSession* Engine::activeSession() { return runner_ ? runner_->session() : game_.get(); }

float Engine::readResidentMB() {
    std::ifstream f("/proc/self/status");
    std::string line;
    while (std::getline(f, line))
        if (line.rfind("VmRSS:", 0) == 0) { long kb = 0; std::sscanf(line.c_str() + 6, "%ld", &kb); return float(kb) / 1024.0f; }
    return -1.0f;
}

void Engine::applyJobPresentation() {
    const neonrt::Job* job = runner_ ? runner_->currentJob() : nullptr;
    if (!job) return;
    renderer_->settings.renderWidth = (int)job->config.renderWidth;
    renderer_->settings.renderHeight = (int)job->config.renderHeight;
    renderer_->settings.presentRateHz = (int)job->config.presentRateHz;
    renderer_->settings.renderRateHz = (int)job->config.renderRateHz;
    // Render cost (heavy scenes): native-resolution offscreen, bloom, dynamic lights — all off in older configs.
    renderer_->settings.renderNative = job->config.renderNative != 0;
    renderer_->settings.bloomLevels = (int)job->config.bloomLevels;
    renderer_->settings.bloomIntensity = job->config.bloomIntensity; renderer_->settings.bloomThreshold = job->config.bloomThreshold;
    renderer_->settings.lightCount = (int)job->config.lightCount;
    renderer_->settings.lightRadius = job->config.lightRadius; renderer_->settings.lightIntensity = job->config.lightIntensity;
    renderer_->settings.lightLoop = (int)job->config.lightLoop;
    renderer_->settings.scheduleMode = NEON_MODE_FG;
    renderer_->settings.frameGenMode = (int)job->config.frameGenMode;
    renderer_->settings.fgAblation = fgAblation_;
    renderer_->settings.fgPreference = fgPreference_; renderer_->settings.fgBurst = fgBurst_;
    renderer_->settings.fgDevice = fgDevice_;
    renderer_->settings.fgProfile = fgProfile_;
    renderer_->settings.frameGenModel = (int)job->config.frameGenModel;
    renderer_->settings.frameGenPipeline = (int)job->config.frameGenPipeline;
    { std::lock_guard<std::mutex> g(fgModelMutex_); renderer_->setFusionModel(fgModel_, fgModelSource_); }
    renderer_->resetFrameGenHistory();
    renderer_->logValidationTotals();   // vkValidation: running totals in logcat at every job start
    renderer_->setFgDump(fgDumpCount_ > 0 ? runner_->jobDir() + "/fgdump" : std::string(), fgDumpFrom_, fgDumpCount_);
    if (boundWindow_)   // minSdk 30: ask the display for the configured refresh rate (120 Hz panels → 60)
        ANativeWindow_setFrameRate(boundWindow_, float(job->config.presentRateHz), ANATIVEWINDOW_FRAME_RATE_COMPATIBILITY_FIXED_SOURCE);
}

void Engine::threadMain() {
    bool started = false;
    while (running_) {
        // Bind / rebind the surface.
        {
            std::lock_guard<std::mutex> g(windowMutex_);
            if (window_ != boundWindow_) {
                renderer_->destroy();
                if (boundWindow_) ANativeWindow_release(boundWindow_);
                boundWindow_ = window_;
                if (boundWindow_) {
                    std::string err;
                    renderer_->setValidation(vkValidation_);
                    if (!renderer_->init(boundWindow_, err)) { statusNote_ = "Vulkan init failed: " + err; LOGI("%s", statusNote_.c_str()); }
                    else if (runner_ && !started) { runFgSweepIfRequested(); started = runner_->startNextJob(renderer_->presentedFrames()); applyJobPresentation(); }
                    else if (runner_) applyJobPresentation();
                    renderer_->onGpuTime = [this](int id, double ms) { lastGpuMs_ = ms; if (runner_) runner_->reportGpuTime(id, ms); };
                }
            }
        }
        if (!renderer_->ready() || paused_) { std::this_thread::sleep_for(std::chrono::milliseconds(5)); nextDeadline_ = 0; continue; }
        paceToPresentRate();
        frame();
    }
}

// App-side pacing: some OEM "smart refresh" policies (HyperOS on the Poco X6)
// ignore display-mode requests and keep a 120 Hz panel at 120 Hz. Holding each
// frame to a 1/presentRateHz deadline makes presentation happen every other
// vsync there, and is a no-op when the panel already runs at the target rate.
// The measured present interval in frames.csv always shows what really happened.
void Engine::paceToPresentRate() {
    int hz = renderer_->settings.presentRateHz;
    if (hz <= 0) return;
    const double period = 1.0 / double(hz);
    double now = monotonicSeconds();
    if (nextDeadline_ <= 0) { nextDeadline_ = now + period; return; }
    if (now < nextDeadline_ - 0.0015) std::this_thread::sleep_for(std::chrono::duration<double>(nextDeadline_ - 0.0015 - now));
    while (monotonicSeconds() < nextDeadline_) { /* spin the last ~1.5 ms for precision */ }
    now = monotonicSeconds();
    nextDeadline_ += period;
    if (nextDeadline_ < now + period * 0.25) nextDeadline_ = now + period;   // fell behind: resync instead of bursting
}

void Engine::frame() {
    neonrt::GameSession* s = activeSession();
    if (!s) { std::this_thread::sleep_for(std::chrono::milliseconds(5)); return; }
    if (tapRequested_.exchange(false) && !runner_ && s->isGameOver()) s->restart();
    if (autopilotToggleRequested_.exchange(false) && !runner_) {
        NeonConfig c = s->config();
        c.autopilotMode = c.autopilotMode == NEON_AUTOPILOT_WAYPOINTS ? NEON_AUTOPILOT_OFF : NEON_AUTOPILOT_WAYPOINTS;
        game_ = std::make_unique<neonrt::GameSession>(c); s = game_.get();
    }
    double now = monotonicSeconds();
    s->input = NeonInput{inputX_.load(), inputY_.load()};
    s->advance(now);
    if (runner_ && runner_->currentJob()) {   // §7 schedules: mode + lightLoop at this frame's simulation time
        renderer_->settings.scheduleMode = (int)runner_->scheduledMode();
        renderer_->settings.lightLoop = (int)runner_->scheduledLightLoop();
    }

    int jobBefore = runner_ ? runner_->jobIndex() : -1;
    VkFrameResult r;
    if (!renderer_->render(s->world(), r)) {
        if (++renderFails_ % 300 == 1) LOGI("render() failing repeatedly (count %d)", renderFails_);
        return;
    }
    renderFails_ = 0;
    if (runner_) {
        neonrt::FrameSample fs;
        fs.rendererFrameId = r.rendererFrameId; fs.renderedScene = r.renderedScene; fs.cpuEncodeMs = r.cpuEncodeMs;
        fs.generatedScene = r.generatedScene; fs.fgMs = r.fgMs;
        fs.instanceCount = r.instanceCount; fs.renderWidth = r.renderWidth; fs.renderHeight = r.renderHeight;
        fs.renderRateHz = renderer_->settings.renderRateHz; fs.presentRateHz = renderer_->settings.presentRateHz;
        fs.scheduleMode = renderer_->settings.frameGenMode != NEON_FRAMEGEN_NONE ? renderer_->settings.scheduleMode : -1;
        fs.lightLoop = renderer_->settings.lightLoop;
        // Only the job's last frame reaches summary.json (finishJob): build the backend JSON (stats sorts) just then.
        if (renderer_->settings.frameGenMode != NEON_FRAMEGEN_NONE && s->benchmarkResult()) fs.fgBackendJson = renderer_->fgInfoJson();
        runner_->recordFrame(now, fs);
        if (runner_->jobIndex() != jobBefore) applyJobPresentation();
        if (runner_->shouldExit()) shouldExit_ = true;
        // recordFrame ends a finished job by replacing its session: `s` may be gone (SIGSEGV in stats() on the
        // Tab S6 Lite, 2026-10-14, whenever a job switch fell on a HUD frame).
        s = activeSession();
        if (!s) return;
    }

    if (lastFrameWall_ > 0) { double dt = now - lastFrameWall_; if (dt > 0) fpsEma_ = fpsEma_ == 0 ? 1 / dt : fpsEma_ * 0.9 + (1 / dt) * 0.1; }
    lastFrameWall_ = now;
    if (r.fgMs >= 0) lastFgMs_ = r.fgMs;
    if (r.rendererFrameId % 6 == 0) {
        NeonStats st = s->stats();
        char fg[96] = "";
        if (renderer_->settings.frameGenMode != NEON_FRAMEGEN_NONE)
            std::snprintf(fg, sizeof fg, "  FG %.2fms %s", lastFgMs_, renderer_->fgStatus().c_str());
        char b[640];
        std::snprintf(b, sizeof b,
            "HP %3.0f  LV %u  XP %u  KILLS %u\nENEMIES %u  PROJ %u  PARTICLES %u (ambient %u)\nFPS %4.1f  CPU %.2fms  GPU %.2fms%s\nRENDER %dx%d  INST %d  TICK %llu  %s\n%s %s%s",
            st.playerHp, st.playerLevel, st.playerXp, st.kills, st.enemiesAlive, st.projectilesAlive, st.particlesAlive, st.particlesAmbient,
            fpsEma_, r.cpuEncodeMs, lastGpuMs_, fg, r.renderWidth, r.renderHeight, r.instanceCount, (unsigned long long)st.tick,
            s->config().autopilotMode == NEON_AUTOPILOT_WAYPOINTS ? "AUTOPILOT" : "MANUAL",
            runner_ ? runner_->statusLine().c_str() : "GAME MODE", renderer_->gpuName().c_str(), statusNote_.empty() ? "" : ("  " + statusNote_).c_str());
        std::lock_guard<std::mutex> g(hudMutex_);
        hud_ = b;
        if (!runner_ && s->isGameOver()) hud_ += "\n\nGAME OVER — tap to restart";
    }
}

std::string Engine::hudText() { std::lock_guard<std::mutex> g(hudMutex_); return hud_; }
