// particles.h — CPU structure-of-arrays particle pool.
//
// Particles are a pure render workload: nothing in gameplay reads them, and they
// consume their own RNG stream. The pool is fixed-capacity; requests beyond the
// cap are counted in `dropped` (benchmarks must report the real active count).
#pragma once
#include <cstdint>
#include <vector>
#include "vec2.h"
#include "rng.h"

namespace neon {

struct BurstParams {
    uint32_t count = 0;
    float speedMin = 2.0f, speedMax = 8.0f;
    float lifeMin = 0.3f, lifeMax = 0.9f;
    float sizeMin = 0.06f, sizeMax = 0.14f;
    float drag = 2.5f;                  // exponential velocity damping (1/s)
    float r = 1.0f, g = 1.0f, b = 1.0f;
    float intensity = 1.0f;
    uint32_t shape = 4;                 // NEON_SHAPE_GLOW or NEON_SHAPE_STREAK
    Vec2 inheritVelocity{};             // added to every particle
};

class ParticlePool {
public:
    void reset(uint32_t capacity);
    void emitBurst(Rng& rng, Vec2 origin, const BurstParams& p,
                   float speedScale, float lifeScale, float sizeScale);
    // Single particle with explicit parameters (used by the ambient emitter).
    // Returns false (and counts a drop) when the pool is full.
    bool emitOne(Vec2 pos, Vec2 vel, float startAge, float lifetime, float sz,
                 float r, float g, float b, float intensity, uint32_t shp, float dragCoeff, bool ambient);
    void step(float dt);

    uint32_t count() const { return count_; }
    uint32_t ambientCount() const { return ambientCount_; }
    uint32_t capacity() const { return capacity_; }
    uint32_t spawnedTotal() const { return spawnedTotal_; }
    uint32_t dropped() const { return dropped_; }

    // SoA storage (public for renderer/hasher access; read-only outside).
    std::vector<float> px, py, vx, vy, age, life, size, rot;
    std::vector<float> cr, cg, cb, ci;
    std::vector<uint32_t> shape;
    std::vector<float> drag;
    std::vector<uint8_t> isAmbient;

private:
    void removeAt(uint32_t i);
    uint32_t count_ = 0, capacity_ = 0, spawnedTotal_ = 0, dropped_ = 0, ambientCount_ = 0;
};

} // namespace neon
