// rng.h — PCG32 deterministic pseudo-random generator.
//
// Every subsystem owns its own stream derived from the master seed so that, for
// example, changing the particle workload never perturbs enemy spawning.
#pragma once
#include <cstdint>

namespace neon {

inline uint64_t splitmix64(uint64_t& state) {
    uint64_t z = (state += 0x9E3779B97F4A7C15ULL);
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
    return z ^ (z >> 31);
}

class Rng {
public:
    Rng() : Rng(0, 0) {}
    // `stream` selects an independent sequence for the same seed.
    Rng(uint64_t seed, uint64_t stream) { reseed(seed, stream); }

    void reseed(uint64_t seed, uint64_t stream) {
        uint64_t s = seed ^ (stream * 0xD1B54A32D192ED03ULL);
        uint64_t initState = splitmix64(s);
        uint64_t initSeq   = splitmix64(s);
        state_ = 0u;
        inc_   = (initSeq << 1u) | 1u;
        nextU32();
        state_ += initState;
        nextU32();
    }

    uint32_t nextU32() {
        uint64_t old = state_;
        state_ = old * 6364136223846793005ULL + inc_;
        uint32_t xorshifted = static_cast<uint32_t>(((old >> 18u) ^ old) >> 27u);
        uint32_t rot = static_cast<uint32_t>(old >> 59u);
        return (xorshifted >> rot) | (xorshifted << ((~rot + 1u) & 31u));
    }

    // Uniform in [0, 1).
    float nextFloat01() { return static_cast<float>(nextU32() >> 8) * (1.0f / 16777216.0f); }
    // Uniform in [lo, hi).
    float range(float lo, float hi) { return lo + (hi - lo) * nextFloat01(); }
    // Uniform integer in [0, n). n must be > 0.
    uint32_t below(uint32_t n) { return static_cast<uint32_t>((static_cast<uint64_t>(nextU32()) * n) >> 32); }

private:
    uint64_t state_;
    uint64_t inc_;
};

// Stream ids — append only; renumbering changes benchmark reproduction.
enum RngStream : uint64_t {
    RNG_STREAM_SPAWN     = 1,
    RNG_STREAM_WEAPON    = 2,
    RNG_STREAM_PARTICLES = 3,
    RNG_STREAM_AUTOPILOT = 4,
    RNG_STREAM_ARENA     = 5,
    RNG_STREAM_AMBIENT   = 6
};

} // namespace neon
