// api.cpp — C ABI implementation (thin wrapper around neon::World).
#include "neon/neon_core.h"
#include "world.h"
#include <cstdio>
#include <new>

struct NeonWorld { neon::World impl; explicit NeonWorld(const NeonConfig& c) : impl(c) {} };

extern "C" {

void neon_config_default(NeonConfig* out) {
    if (!out) return;
    NeonConfig c{};
    c.seed = 12345;
    c.fixedDeltaTime = 1.0f / 60.0f;
    c.arenaHalfWidth = 24.0f;  c.arenaHalfHeight = 36.0f;    // portrait arena (48 x 72 world units)
    c.maxEnemies = 1024;       c.maxProjectiles = 512;   c.maxParticles = 20000;
    c.spawnIntervalStart = 0.6f; c.spawnIntervalMin = 0.12f; c.spawnRampSeconds = 120.0f;
    c.maxAliveEnemies = 300;   c.spawnRadiusMin = 24.0f; c.spawnRadiusMax = 28.0f; c.spawnCount = 1;   // beyond the ~21.7-unit visible half-height
    c.playerMoveSpeed = 7.0f;  c.playerMaxHp = 100.0f;   c.playerRadius = 0.5f; c.playerInvulnerableSeconds = 0.6f;
    c.playerInvulnerable = 0;
    c.weaponFireInterval = 0.14f; c.weaponProjectileSpeed = 24.0f; c.weaponDamage = 1.0f;
    c.weaponProjectileLifetime = 1.2f; c.weaponRange = 16.0f; c.weaponPierce = 0;
    c.particlesPerEnemyDeath = 40; c.particlesPerImpact = 6; c.particlesPerMuzzle = 2;
    c.particleSpeedScale = 1.0f; c.particleLifetimeScale = 1.0f; c.particleSizeScale = 1.0f;
    c.ambientParticleTarget = 0;
    c.ambientSpeedMin = 1.0f;  c.ambientSpeedMax = 6.0f;
    c.ambientLifetimeMin = 1.0f; c.ambientLifetimeMax = 3.0f;
    c.ambientSizeMin = 0.05f;  c.ambientSizeMax = 0.12f;
    c.ambientSpawnHalfWidth = 11.0f; c.ambientSpawnHalfHeight = 23.0f;   // ≈ the portrait view at viewHalfWidth 10 (9:19.5)
    c.ambientStreakPercent = 30;
    c.autopilotMode = NEON_AUTOPILOT_OFF;
    c.recordEvents = 1;
    *out = c;
}

NeonWorld* neon_world_create(const NeonConfig* cfg) {
    NeonConfig c; if (cfg) c = *cfg; else neon_config_default(&c);
    return new (std::nothrow) NeonWorld(c);
}
void neon_world_destroy(NeonWorld* w) { delete w; }
void neon_world_reset(NeonWorld* w, const NeonConfig* cfg) {
    if (!w) return;
    NeonConfig c; if (cfg) c = *cfg; else c = w->impl.config();
    w->impl.reset(c);
}
void neon_world_step(NeonWorld* w, NeonInput in) { if (w) w->impl.step(in); }

uint32_t neon_world_fill_instances(const NeonWorld* w, NeonInstance* out, uint32_t cap) {
    return (w && out) ? w->impl.fillInstances(out, cap) : 0u;
}
uint32_t neon_world_instance_capacity(const NeonWorld* w) { return w ? w->impl.instanceCapacity() : 0u; }
NeonStats  neon_world_get_stats(const NeonWorld* w)  { return w ? w->impl.stats() : NeonStats{}; }
NeonCamera neon_world_get_camera(const NeonWorld* w) { return w ? w->impl.camera() : NeonCamera{}; }
NeonConfig neon_world_get_config(const NeonWorld* w) { if (w) return w->impl.config(); NeonConfig c; neon_config_default(&c); return c; }
uint64_t neon_world_state_hash(const NeonWorld* w) { return w ? w->impl.stateHash() : 0u; }
uint64_t neon_world_event_hash(const NeonWorld* w) { return w ? w->impl.eventHash() : 0u; }
const char* neon_core_version(void) { return NEON_CORE_VERSION_STRING; }

const char* neon_core_build_info(void) {
    static char buf[512];
    if (!buf[0]) {
        // FMA canary: with separate rounding a*b rounds to 1+2^-22 and the sum is exactly 0;
        // a fused multiply-add keeps the 2^-46 term and returns non-zero.
        volatile float a = 1.0f + 1.1920929e-7f;   // 1 + 2^-23
        volatile float b = a;
        volatile float c = -(1.0f + 2.3841858e-7f); // -(1 + 2^-22)
        volatile float r = a * b + c;
        const bool contracted = r != 0.0f;
#if defined(__clang_version__)
        const char* compiler = "clang " __clang_version__;
#elif defined(__VERSION__)
        const char* compiler = __VERSION__;
#else
        const char* compiler = "unknown";
#endif
#if defined(__OPTIMIZE__)
        const bool optimized = true;
#else
        const bool optimized = false;
#endif
#if defined(__FAST_MATH__)
        const bool fastMath = true;
#else
        const bool fastMath = false;
#endif
#if defined(NDEBUG)
        const bool ndebug = true;
#else
        const bool ndebug = false;
#endif
        // Git facts arrive as -D macros from the build scripts (tools/*.sh); absent in IDE builds.
#ifdef NEON_GIT_SHA
        const char* gitSha = NEON_GIT_SHA;
#else
        const char* gitSha = "";
#endif
#ifdef NEON_GIT_BRANCH
        const char* gitBranch = NEON_GIT_BRANCH;
#else
        const char* gitBranch = "";
#endif
#ifdef NEON_GIT_DIRTY
        const char* gitDirty = NEON_GIT_DIRTY ? "true" : "false";
#else
        const char* gitDirty = "null";
#endif
#ifdef NEON_BUILD_TIME
        const char* buildTime = NEON_BUILD_TIME;
#else
        const char* buildTime = "";
#endif
        std::snprintf(buf, sizeof buf,
                      "{\"compiler\":\"%s\",\"optimized\":%s,\"fastMath\":%s,\"ndebug\":%s,\"fmaContracted\":%s,"
                      "\"gitSha\":\"%s\",\"gitBranch\":\"%s\",\"gitDirty\":%s,\"buildTimeUtc\":\"%s\"}",
                      compiler, optimized ? "true" : "false", fastMath ? "true" : "false", ndebug ? "true" : "false", contracted ? "true" : "false",
                      gitSha, gitBranch, gitDirty, buildTime);
    }
    return buf;
}

} // extern "C"
