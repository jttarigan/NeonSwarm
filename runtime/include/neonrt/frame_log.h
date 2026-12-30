// frame_log.h — per-frame benchmark records and CSV (same schema as
// ios/NeonSwarm/Research/FrameLog.swift; tools/summarize.py reads both).
#pragma once
#include <cstdint>
#include <optional>
#include <string>
#include <vector>

namespace neonrt {

struct FrameRecord {
    int32_t  frame = 0;
    uint8_t  phase = 0;               // 0 warmup, 1 measure
    double   wallS = 0;
    uint64_t tick = 0;
    float    simS = 0;
    double   presentIntervalMs = 0;   // delta between frame-loop iteration starts (not presentation timestamps)
    double   cpuEncodeMs = 0;         // CPU fill/record/submit span after fence wait + acquire; excludes fg waits (see gpu_ms/fg_ms)
    double   gpuMs = -1;              // -1 until reported
    uint8_t  rendered = 0;
    int32_t  simSteps = 0;
    uint8_t  longFrame = 0;
    uint32_t enemies = 0, projectiles = 0, particles = 0, particlesAmbient = 0, particlesDropped = 0, instances = 0;
    float    playerX = 0, playerY = 0;
    uint32_t kills = 0, events = 0;
    int32_t  thermalState = -1;
    float    memoryMB = -1;
    float    batteryCurrentMa = -1;
    float    batteryVoltageMv = -1;
    float    batteryTempC = -1000;
    float    thermalHeadroom = -1;
    uint8_t  generated = 0;           // 1 = the presented image was synthesised by the frame generator
    double   fgMs = -1;               // frame-generator compute wall time (Android: the NNAPI compute() call; GPU copies are in gpu_ms); -1 = none
    double   presentedIntervalMs = -1; // delta between presentation timestamps of consecutive presented frames (iOS: MTLDrawable.presentedTime); -1 = unavailable (Android)
    int8_t   mode = -1;               // NeonScheduleMode (FG/N60/N30) of a frame-generation job's frame; -1 = none (empty cell)
    int32_t  lightLoop = -1;          // lightLoop the frame was rendered with; -1 = unknown (empty cell)
};

struct SeriesStats {
    int count = 0;
    double mean = 0, min = 0, max = 0, p50 = 0, p95 = 0, p99 = 0, stddev = 0;
    static std::optional<SeriesStats> of(std::vector<double> values);   // same percentile rule as the Swift version
    std::string json() const;
};

class FrameLog {
public:
    static const char* csvHeader();
    void reset(size_t expected) { records_.clear(); records_.reserve(expected); }
    void append(const FrameRecord& r) { records_.push_back(r); }
    void setGpu(int index, double ms) { if (index >= 0 && index < (int)records_.size()) records_[index].gpuMs = ms; }
    const std::vector<FrameRecord>& records() const { return records_; }
    std::string csv() const;

private:
    std::vector<FrameRecord> records_;
};

} // namespace neonrt
