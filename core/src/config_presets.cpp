// config_presets.cpp — workload presets as data.
//
// A preset only writes NeonConfig fields; a benchmark file can still override
// any individual field afterwards. Numbers are the brief's starting targets and
// are expected to be revised once devices are profiled — when they change,
// bump NEON_CORE_VERSION_STRING so runs remain attributable.
#include "neon/neon_core.h"
#include <algorithm>

extern "C" {

void neon_config_apply_particle_preset(NeonConfig* c, uint32_t preset) {
    if (!c) return;
    static const uint32_t kTargets[NEON_PARTICLES_PRESET_COUNT] = { 0, 2500, 5000, 10000, 20000 };
    if (preset >= NEON_PARTICLES_PRESET_COUNT) return;
    uint32_t target = kTargets[preset];
    c->ambientParticleTarget = target;
    if (preset == NEON_PARTICLES_P0) {
        // P0 is the "particles disabled" control: no bursts either.
        c->particlesPerEnemyDeath = 0; c->particlesPerImpact = 0; c->particlesPerMuzzle = 0;
    }
    // Headroom for gameplay bursts on top of the sustained field.
    c->maxParticles = std::max<uint32_t>(c->maxParticles, target + 5000);
}

void neon_config_apply_motion_preset(NeonConfig* c, uint32_t preset) {
    if (!c) return;
    struct M { float speed, life; };
    static const M kMotion[NEON_MOTION_PRESET_COUNT] = {
        { 0.5f, 1.5f },   // SLOW
        { 1.0f, 1.0f },   // MEDIUM
        { 2.0f, 0.75f },  // FAST
        { 4.0f, 0.5f },   // EXTREME
    };
    if (preset >= NEON_MOTION_PRESET_COUNT) return;
    c->particleSpeedScale    = kMotion[preset].speed;
    c->particleLifetimeScale = kMotion[preset].life;
}

void neon_config_apply_enemy_preset(NeonConfig* c, uint32_t preset) {
    if (!c) return;
    struct E { uint32_t maxAlive; float intervalStart, intervalMin; uint32_t spawnCount; };
    static const E kEnemies[NEON_ENEMIES_PRESET_COUNT] = {
        {   10, 1.00f, 1.00f,  1 },  // S0 control
        {  100, 0.20f, 0.05f,  2 },  // S1 low
        {  250, 0.10f, 0.03f,  3 },  // S2 medium
        {  500, 0.05f, 0.02f,  5 },  // S3 high
        { 1000, 0.05f, 0.01f, 10 },  // S4 extreme
    };
    if (preset >= NEON_ENEMIES_PRESET_COUNT) return;
    const E& e = kEnemies[preset];
    c->maxAliveEnemies    = e.maxAlive;
    c->spawnIntervalStart = e.intervalStart;
    c->spawnIntervalMin   = e.intervalMin;
    c->spawnCount         = e.spawnCount;
    c->spawnRampSeconds   = 30.0f;       // reach the population early in the run
    c->maxEnemies         = std::max<uint32_t>(c->maxEnemies, e.maxAlive + 64);
}

void neon_config_apply_effects_preset(NeonBenchmarkConfig* c, uint32_t preset) {
    if (!c || preset >= NEON_EFFECTS_PRESET_COUNT) return;
    // Starting points for the heavy-scene axis (iPhone 12 / Poco to be profiled; revise with the measurements).
    struct E { uint32_t bloom; uint32_t lights; float radius; uint32_t loop; };
    static const E kEffects[NEON_EFFECTS_PRESET_COUNT] = {
        { 0, 0,    8.0f,  0 },    // E0: off (the original renderer)
        { 5, 0,    8.0f,  0 },    // E1: HDR bloom
        { 5, 256,  8.0f,  0 },    // E2: bloom + 256 dynamic lights on the floor
        { 6, 1024, 12.0f, 0 },    // E3: bloom + 1024 larger lights
        // E4 v1 {6, 2048, 20} (2026-10-13) added no cost at native: iPhone 12 14.77 vs E3 14.98 ms, Poco 14.99 vs 14.83 ms
        // with the GPU clocking 337 -> 383 MHz to absorb it (2026-10-16). Additive light discs blend in tile memory, so
        // more light fill is the wrong knob (docs/e4-redesign-plan.md). E4 v2 (2026-10-17) = E3 + the per-pixel light
        // loop: the floor evaluates the first 32 lights per pixel. Starting point from ALU estimates, not yet measured:
        // calibrate with explicit `lightLoop` values at native on the iPhone 12 and the Poco (target 18-22 ms) and
        // revise the number here, not in the configs.
        { 6, 1024, 12.0f, 32 },   // E4: E3 + a 32-light per-pixel loop on the floor
    };
    c->bloomLevels = kEffects[preset].bloom;
    c->lightCount = kEffects[preset].lights;
    c->lightRadius = kEffects[preset].radius;
    c->lightLoop = kEffects[preset].loop;
}

} // extern "C"
