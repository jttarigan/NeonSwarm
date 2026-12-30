// platform.h — the few things the shared runtime needs from a host platform.
// Every value is a measurement or "unknown" (-1); the runtime never estimates.
#pragma once
#include <functional>
#include <string>

namespace neonrt {

// Instantaneous power-related readings; -1 (or NaN-free sentinel -1) = unknown.
struct PowerSample {
    float batteryCurrentMa = -1;   // instantaneous battery current (sign per platform; magnitude is what matters)
    float batteryVoltageMv = -1;
    float batteryTempC = -1000;    // -1000 = unknown
    float thermalHeadroom = -1;    // Android PowerManager.getThermalHeadroom(0): 1.0 = severe throttling
};

struct PlatformHooks {
    std::function<double()>      nowSeconds;      // monotonic clock
    std::function<int()>         thermalState;    // platform scale, -1 unknown (iOS: 0..3; Android: PowerManager THERMAL_STATUS_* 0..6)
    std::function<float()>       memoryMB;        // resident footprint, -1 unknown
    std::function<float()>       batteryLevel;    // 0..1, -1 unknown
    std::function<PowerSample()> power;           // optional
    std::function<void(const std::string&)> log;  // diagnostic output
    // Per-job platform state (JSON object; same keys on every platform, null when unknown):
    // {"batteryState","lowPowerMode","brightness","refreshHz","thermalState"} — sampled at job start and end.
    std::function<std::string()> runState;
    std::string deviceInfoJson = "{}";            // written verbatim into summary.json ("device")
    std::string buildInfoJson = "{}";             // written verbatim into summary.json ("build"): git, toolchain, core build facts
    bool hudEnabled = true;                       // whether the on-screen HUD was drawn during the run
    std::string resultsRoot;                      // directory that receives <runId>/<nn-testId>/
};

} // namespace neonrt
