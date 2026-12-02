// world.h — owns all simulation state and advances it one fixed tick at a time.
//
// Tick order (documented because it defines the deterministic contract):
//   1. resolve input (host input or seeded autopilot)
//   2. player movement + timers
//   3. enemy spawner
//   4. spatial grid rebuild (from enemy positions at start of tick)
//   5. enemy steering (seek + separation), contact damage to player
//   6. auto-fire weapon
//   7. projectile integration + hit detection
//   8. enemy death compaction (xp, events, particle bursts)
//   9. particle integration, then ambient emitter top-up (visual only)
//  10. camera follow (part of the sim so captured frames are reproducible)
#pragma once
#include "neon/neon_core.h"
#include "vec2.h"
#include "rng.h"
#include "entities.h"
#include "particles.h"
#include "spatial_grid.h"
#include "events.h"

namespace neon {

class World {
public:
    explicit World(const NeonConfig& cfg) { reset(cfg); }

    void reset(const NeonConfig& cfg);
    void step(NeonInput input);

    uint32_t fillInstances(NeonInstance* out, uint32_t capacity) const;
    uint32_t instanceCapacity() const { return cfg_.maxParticles + cfg_.maxProjectiles + cfg_.maxEnemies + 4; }

    NeonStats  stats() const;
    NeonCamera camera() const { return {camera_.x, camera_.y}; }
    const NeonConfig& config() const { return cfg_; }
    uint64_t stateHash() const;
    uint64_t eventHash() const { return events_.hash(); }

private:
    NeonInput resolveInput(NeonInput host);
    void stepPlayer(NeonInput in, float dt);
    void stepSpawner(float dt);
    void stepEnemies(float dt);
    void stepWeapon(float dt);
    void stepProjectiles(float dt);
    void compactDeadEnemies();
    void stepCamera(float dt);
    void stepAmbient();
    void spawnAmbientParticle(bool prewarm);
    void initAutopilot();
    void damagePlayer(float amount, Vec2 from);
    void emitImpact(Vec2 pos, Vec2 vel);
    void emitDeath(Vec2 pos, const EnemyTypeDef& t);
    void emitMuzzle(Vec2 pos, Vec2 vel);
    void burst(Vec2 pos, const BurstParams& p);

    NeonConfig cfg_{};
    Bounds     arena_{};
    uint64_t   tick_ = 0;
    float      time_ = 0.0f;

    Rng rngSpawn_, rngWeapon_, rngParticles_, rngAutopilot_, rngAmbient_;

    Player         player_;
    Autopilot      autopilot_;
    EnemyPool      enemies_;
    ProjectilePool projectiles_;
    ParticlePool   particles_;
    SpatialGrid    grid_;
    EventLog       events_;
    Vec2           camera_;

    float    spawnTimer_ = 0.0f;
    uint32_t enemiesSpawnedTotal_ = 0;
};

} // namespace neon
