#include "neonrt/game_session.h"
#include <cmath>

namespace neonrt {

GameSession::GameSession(const NeonConfig& cfg) : config_(cfg) {
    world_ = neon_world_create(&config_);
    fixedDt_ = config_.fixedDeltaTime;
}

GameSession::GameSession(const NeonBenchmarkConfig& bench) : GameSession(bench.sim) {
    bench_ = bench;
}

GameSession::~GameSession() { neon_world_destroy(world_); }

std::optional<uint64_t> GameSession::benchmarkEndTick() const {
    if (!bench_) return std::nullopt;
    return static_cast<uint64_t>(std::llround((double(bench_->warmupSeconds) + double(bench_->durationSeconds)) / fixedDt_));
}

void GameSession::finishBenchmark() {
    if (result_ || !bench_) return;
    result_ = BenchmarkResult{ stats().tick, neon_world_event_hash(world_), neon_world_state_hash(world_) };
}

void GameSession::advance(double now) {
    auto end = benchmarkEndTick();
    if (lockstepTicksPerFrame) {
        int steps = 0;
        while (steps < *lockstepTicksPerFrame) {
            if (end && stats().tick >= *end) { finishBenchmark(); break; }
            neon_world_step(world_, input);
            ++steps;
        }
        stepsLastFrame_ = steps;
        lastTime_ = now;
        return;
    }
    if (!lastTime_) { lastTime_ = now; stepsLastFrame_ = 0; return; }
    double frame = now - *lastTime_;
    lastTime_ = now;
    if (frame > 0.25) frame = 0.25;
    accumulator_ += frame;
    int steps = 0;
    while (accumulator_ >= fixedDt_ && steps < maxStepsPerFrame) {
        if (end && stats().tick >= *end) { finishBenchmark(); accumulator_ = 0; break; }
        neon_world_step(world_, input);
        accumulator_ -= fixedDt_;
        ++steps;
    }
    if (accumulator_ >= fixedDt_) { droppedSimTime_ += accumulator_; accumulator_ = 0; }
    stepsLastFrame_ = steps;
}

void GameSession::restart() {
    neon_world_reset(world_, &config_);
    accumulator_ = 0; lastTime_.reset(); droppedSimTime_ = 0; result_.reset();
}

} // namespace neonrt
