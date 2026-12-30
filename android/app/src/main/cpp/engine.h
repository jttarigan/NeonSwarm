// engine.h — native game/benchmark loop for Android. Owns the session (or the
// benchmark runner), the Vulkan renderer and a render thread; the Kotlin side
// only forwards surface, input and platform state.
#pragma once
#include <android/native_window.h>
#include <atomic>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <vector>
#include "neonrt/benchmark_runner.h"
#include "vk_renderer.h"

class Engine {
public:
    struct JobSpec { std::string name; std::string json; };
    Engine(const std::string& resultsRoot, const std::string& deviceInfoJson, const std::string& buildInfoJson,
           const std::vector<JobSpec>& jobs, bool exitWhenDone, bool hudEnabled);
    ~Engine();

    void setWindow(ANativeWindow* window);       // takes ownership (acquire/release); null = surface gone
    void setPaused(bool paused) { paused_ = paused; }
    void setInput(float x, float y) { inputX_ = x; inputY_ = y; }
    void setPlatformState(int thermal, float battery, float currentMa, float voltageMv, float tempC, float headroom) {
        thermal_ = thermal; battery_ = battery; currentMa_ = currentMa; voltageMv_ = voltageMv; batteryTempC_ = tempC; headroom_ = headroom;
    }
    void setFgAblation(int a) { fgAblation_ = a; }
    void setFgProfile(bool on) { fgProfile_ = on; }   // `--ez fgProfile true`
    void setVkValidation(bool on) { vkValidation_ = on; }   // `--ez vkValidation true`: applied when the surface binds
    void setFgDump(long long fromTick, int count) { fgDumpFrom_ = fromTick < 0 ? 0 : uint64_t(fromTick); fgDumpCount_ = count; }   // `--ei fgDumpFrom/fgDumpCount`
    void setFgPreference(int p, bool burst) { fgPreference_ = p; fgBurst_ = burst; }
    void setFgDevice(const std::string& pin) { fgDevice_ = pin; }   // `--es fgDevice <substring>`
    /// `--ez fgLatencySweep true`: time the cores in `dir` (fg_sweep.cpp) on the render thread before the suite starts.
    void setFgSweep(const std::string& dir) { std::lock_guard<std::mutex> g(fgModelMutex_); fgSweepDir_ = dir; }
    /// models/fg export from the APK assets (frameGenModel FUSION). Parsed here; handed to the renderer on the
    /// render thread at the next job start. Returns false (and logs) if the export is unusable.
    bool setFgModel(const std::string& manifestJson, const std::vector<uint8_t>& weights, const std::string& sourceJson);
    void noteInterruption(const std::string& kind) { if (runner_) runner_->noteInterruption(kind); }   // summary.json "interruptions"
    void setRunStateJson(const std::string& json) { std::lock_guard<std::mutex> g(stateMutex_); runStateJson_ = json; }
    void startNpuProbe();
    void tap();
    void toggleAutopilot();
    std::string hudText();
    bool shouldExit() const { return shouldExit_; }

private:
    void threadMain();
    void frame();
    void applyJobPresentation();
    void paceToPresentRate();
    neonrt::GameSession* activeSession();
    static float readResidentMB();

    std::unique_ptr<VkRenderer> renderer_;
    std::unique_ptr<neonrt::BenchmarkRunner> runner_;
    std::unique_ptr<neonrt::GameSession> game_;
    std::string statusNote_;

    std::mutex windowMutex_;
    ANativeWindow* window_ = nullptr;
    ANativeWindow* boundWindow_ = nullptr;
    std::atomic<bool> running_{false}, paused_{false}, shouldExit_{false};
    std::atomic<float> inputX_{0}, inputY_{0};
    std::atomic<int> thermal_{-1};
    std::atomic<float> battery_{-1}, currentMa_{-1}, voltageMv_{-1}, batteryTempC_{-1000}, headroom_{-1};
    std::thread probeThread_;
    std::string resultsRoot_;
    std::atomic<bool> tapRequested_{false}, autopilotToggleRequested_{false};
    std::thread thread_;
    std::mutex hudMutex_;
    std::string hud_;
    std::mutex stateMutex_;
    std::string runStateJson_;
    double fpsEma_ = 0, lastFrameWall_ = 0, lastGpuMs_ = 0, lastFgMs_ = -1;
    int renderFails_ = 0;
    int fgAblation_ = 0;
    int fgPreference_ = 2; bool fgBurst_ = true; bool fgProfile_ = false;
    std::string fgDevice_;
    std::atomic<bool> vkValidation_{false};
    std::string fgSweepDir_;     // guarded by fgModelMutex_; cleared once the sweep has run
    void runFgSweepIfRequested();
    std::atomic<uint64_t> fgDumpFrom_{0}; std::atomic<int> fgDumpCount_{0};
    std::mutex fgModelMutex_;
    std::shared_ptr<const neonrt::FusionCoreModel> fgModel_;
    std::string fgModelSource_;
    double nextDeadline_ = 0;
};
