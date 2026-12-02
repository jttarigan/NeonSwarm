// game_session.h — fixed-timestep driver around the C core (portable twin of
// ios/NeonSwarm/Engine/GameSession.swift).
#pragma once
#include "neon/neon_core.h"
#include <cstdint>
#include <optional>

namespace neonrt {

struct BenchmarkResult {
    uint64_t tick = 0;
    uint64_t eventHash = 0;
    uint64_t stateHash = 0;
};

class GameSession {
public:
    explicit GameSession(const NeonConfig& cfg);
    explicit GameSession(const NeonBenchmarkConfig& bench);
    ~GameSession();
    GameSession(const GameSession&) = delete;
    GameSession& operator=(const GameSession&) = delete;

    void advance(double nowSeconds);
    void restart();

    NeonWorld* world() const { return world_; }
    const NeonConfig& config() const { return config_; }
    const std::optional<NeonBenchmarkConfig>& benchmark() const { return bench_; }
    double fixedDt() const { return fixedDt_; }
    NeonInput input{0.0f, 0.0f};
    int maxStepsPerFrame = 8;
    std::optional<int> lockstepTicksPerFrame;     // set for every benchmark job (and capture): exact ticks per draw

    int stepsLastFrame() const { return stepsLastFrame_; }
    double droppedSimTime() const { return droppedSimTime_; }
    std::optional<uint64_t> benchmarkEndTick() const;
    const std::optional<BenchmarkResult>& benchmarkResult() const { return result_; }
    NeonStats stats() const { return neon_world_get_stats(world_); }
    bool isGameOver() const { return stats().playerAlive == 0; }

private:
    void finishBenchmark();
    NeonConfig config_{};
    std::optional<NeonBenchmarkConfig> bench_;
    NeonWorld* world_ = nullptr;
    double fixedDt_ = 1.0 / 60.0;
    double accumulator_ = 0.0;
    std::optional<double> lastTime_;
    int stepsLastFrame_ = 0;
    double droppedSimTime_ = 0.0;
    std::optional<BenchmarkResult> result_;
};

} // namespace neonrt
