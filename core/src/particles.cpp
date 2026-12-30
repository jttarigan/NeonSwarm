#include "particles.h"
#include <cmath>

namespace neon {

void ParticlePool::reset(uint32_t capacity) {
    capacity_ = capacity; count_ = 0; spawnedTotal_ = 0; dropped_ = 0; ambientCount_ = 0;
    auto rs = [capacity](auto& v) { v.assign(capacity, {}); };
    rs(px); rs(py); rs(vx); rs(vy); rs(age); rs(life); rs(size); rs(rot);
    rs(cr); rs(cg); rs(cb); rs(ci); rs(shape); rs(drag); rs(isAmbient);
}

void ParticlePool::emitBurst(Rng& rng, Vec2 origin, const BurstParams& p,
                             float speedScale, float lifeScale, float sizeScale) {
    for (uint32_t k = 0; k < p.count; ++k) {
        // Always consume the RNG so the sequence is identical whether or not the
        // pool had room — keeps particle behaviour comparable across caps.
        float a  = rng.range(0.0f, kTau);
        float sp = rng.range(p.speedMin, p.speedMax) * speedScale;
        float lf = rng.range(p.lifeMin, p.lifeMax) * lifeScale;
        float sz = rng.range(p.sizeMin, p.sizeMax) * sizeScale;
        if (count_ >= capacity_) { ++dropped_; continue; }
        uint32_t i = count_++;
        Vec2 v = Vec2::fromAngle(a, sp) + p.inheritVelocity;
        px[i] = origin.x; py[i] = origin.y; vx[i] = v.x; vy[i] = v.y;
        age[i] = 0.0f; life[i] = lf; size[i] = sz; rot[i] = a;
        cr[i] = p.r; cg[i] = p.g; cb[i] = p.b; ci[i] = p.intensity;
        shape[i] = p.shape; drag[i] = p.drag; isAmbient[i] = 0;
        ++spawnedTotal_;
    }
}

bool ParticlePool::emitOne(Vec2 pos, Vec2 vel, float startAge, float lifetime, float sz,
                           float r, float g, float b, float intensity, uint32_t shp, float dragCoeff, bool ambient) {
    if (count_ >= capacity_) { ++dropped_; return false; }
    uint32_t i = count_++;
    px[i] = pos.x; py[i] = pos.y; vx[i] = vel.x; vy[i] = vel.y;
    age[i] = startAge; life[i] = lifetime; size[i] = sz; rot[i] = vel.angle();
    cr[i] = r; cg[i] = g; cb[i] = b; ci[i] = intensity;
    shape[i] = shp; drag[i] = dragCoeff; isAmbient[i] = ambient ? 1 : 0;
    if (ambient) ++ambientCount_;
    ++spawnedTotal_;
    return true;
}

void ParticlePool::step(float dt) {
    for (uint32_t i = 0; i < count_;) {
        age[i] += dt;
        if (age[i] >= life[i]) { removeAt(i); continue; }
        if (drag[i] != 0.0f) {
            float damp = det::exp(-drag[i] * dt);
            vx[i] *= damp; vy[i] *= damp;
        }
        px[i] += vx[i] * dt; py[i] += vy[i] * dt;
        if (shape[i] == 5 /*STREAK*/ && (vx[i] * vx[i] + vy[i] * vy[i]) > 1e-6f)
            rot[i] = det::atan2(vy[i], vx[i]);
        ++i;
    }
}

void ParticlePool::removeAt(uint32_t i) {
    if (isAmbient[i]) --ambientCount_;
    uint32_t l = --count_;
    if (i == l) return;
    px[i] = px[l]; py[i] = py[l]; vx[i] = vx[l]; vy[i] = vy[l];
    age[i] = age[l]; life[i] = life[l]; size[i] = size[l]; rot[i] = rot[l];
    cr[i] = cr[l]; cg[i] = cg[l]; cb[i] = cb[l]; ci[i] = ci[l];
    shape[i] = shape[l]; drag[i] = drag[l]; isAmbient[i] = isAmbient[l];
}

} // namespace neon
