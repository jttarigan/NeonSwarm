#include "neonrt/frame_log.h"
#include <algorithm>
#include <cmath>
#include <cstdio>

namespace neonrt {

const char* FrameLog::csvHeader() {
    return "frame,phase,wall_s,tick,sim_s,present_interval_ms,cpu_encode_ms,gpu_ms,rendered,sim_steps,long_frame,enemies,projectiles,particles,particles_ambient,particles_dropped,instances,player_x,player_y,kills,events,thermal_state,memory_mb,battery_current_ma,battery_voltage_mv,power_w,battery_temp_c,thermal_headroom,generated,fg_ms,presented_interval_ms,mode,light_loop";
}

std::optional<SeriesStats> SeriesStats::of(std::vector<double> v) {
    if (v.empty()) return std::nullopt;
    std::sort(v.begin(), v.end());
    auto pct = [&](double p) {
        double rank = p / 100.0 * double(v.size() - 1);
        size_t lo = size_t(std::floor(rank)), hi = std::min(lo + 1, v.size() - 1);
        return v[lo] + (v[hi] - v[lo]) * (rank - double(lo));
    };
    SeriesStats s;
    s.count = int(v.size());
    double sum = 0; for (double x : v) sum += x;
    s.mean = sum / double(v.size());
    s.min = v.front(); s.max = v.back();
    s.p50 = pct(50); s.p95 = pct(95); s.p99 = pct(99);
    double var = 0; for (double x : v) var += (x - s.mean) * (x - s.mean);
    s.stddev = std::sqrt(var / double(v.size()));
    return s;
}

std::string SeriesStats::json() const {
    char b[320];
    std::snprintf(b, sizeof b, "{\"count\":%d,\"mean\":%.6g,\"min\":%.6g,\"max\":%.6g,\"p50\":%.6g,\"p95\":%.6g,\"p99\":%.6g,\"stddev\":%.6g}",
                  count, mean, min, max, p50, p95, p99, stddev);
    return b;
}

std::string FrameLog::csv() const {
    std::string s = csvHeader(); s += '\n';
    s.reserve(records_.size() * 160);
    char b[512];
    for (const FrameRecord& r : records_) {
        char gpu[32] = ""; if (r.gpuMs >= 0) std::snprintf(gpu, sizeof gpu, "%.3f", r.gpuMs);
        char mem[32] = ""; if (r.memoryMB >= 0) std::snprintf(mem, sizeof mem, "%.1f", r.memoryMB);
        char cur[32] = "", volt[32] = "", pw[32] = "", bt[32] = "", hr[32] = "";
        if (r.batteryCurrentMa != -1) std::snprintf(cur, sizeof cur, "%.1f", r.batteryCurrentMa);
        if (r.batteryVoltageMv > 0) std::snprintf(volt, sizeof volt, "%.0f", r.batteryVoltageMv);
        if (r.batteryCurrentMa != -1 && r.batteryVoltageMv > 0)   // product of two measured values, at the battery terminals
            std::snprintf(pw, sizeof pw, "%.3f", std::fabs(r.batteryCurrentMa) * r.batteryVoltageMv / 1e6);
        if (r.batteryTempC > -999) std::snprintf(bt, sizeof bt, "%.1f", r.batteryTempC);
        if (r.thermalHeadroom >= 0) std::snprintf(hr, sizeof hr, "%.3f", r.thermalHeadroom);
        char fg[32] = ""; if (r.fgMs >= 0) std::snprintf(fg, sizeof fg, "%.3f", r.fgMs);
        char pres[32] = ""; if (r.presentedIntervalMs >= 0) std::snprintf(pres, sizeof pres, "%.3f", r.presentedIntervalMs);
        static const char* const kModes[] = { "FG", "N60", "N30" };
        const char* mode = (r.mode >= 0 && r.mode < 3) ? kModes[r.mode] : "";
        char loop[16] = ""; if (r.lightLoop >= 0) std::snprintf(loop, sizeof loop, "%d", r.lightLoop);
        std::snprintf(b, sizeof b, "%d,%s,%.4f,%llu,%.4f,%.3f,%.3f,%s,%u,%d,%u,%u,%u,%u,%u,%u,%u,%.4f,%.4f,%u,%u,%d,%s,%s,%s,%s,%s,%s,%u,%s,%s,%s,%s\n",
                      r.frame, r.phase == 1 ? "measure" : "warmup", r.wallS, (unsigned long long)r.tick, r.simS,
                      r.presentIntervalMs, r.cpuEncodeMs, gpu, r.rendered, r.simSteps, r.longFrame,
                      r.enemies, r.projectiles, r.particles, r.particlesAmbient, r.particlesDropped, r.instances,
                      r.playerX, r.playerY, r.kills, r.events, r.thermalState, mem, cur, volt, pw, bt, hr, r.generated, fg, pres, mode, loop);
        s += b;
    }
    return s;
}

} // namespace neonrt
