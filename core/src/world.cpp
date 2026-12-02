#include "world.h"
#include "hash.h"
#include <cmath>

namespace neon {

namespace {
constexpr float kSeparationStrength = 6.0f;
constexpr float kKnockbackDamping   = 8.0f;
constexpr float kFlashDecay         = 10.0f;
constexpr float kCameraStiffness    = 6.0f;
constexpr float kMaxEnemyRadius     = 0.7f;   // query padding; keep >= largest EnemyTypeDef radius
constexpr float kGridCellSize       = 2.0f;
constexpr float kProjectileRadius   = 0.16f;
constexpr float kProjectileKnockback = 3.0f;

uint32_t xpToNextLevel(uint32_t level) { return 5 + level * 3; }
} // namespace

// ---------------------------------------------------------------------------
void World::reset(const NeonConfig& cfg) {
    cfg_ = cfg;
    if (cfg_.fixedDeltaTime <= 0.0f) cfg_.fixedDeltaTime = 1.0f / 60.0f;
    arena_ = {cfg_.arenaHalfWidth, cfg_.arenaHalfHeight};
    tick_ = 0; time_ = 0.0f; spawnTimer_ = 0.0f; enemiesSpawnedTotal_ = 0;

    rngSpawn_.reseed(cfg_.seed, RNG_STREAM_SPAWN);
    rngWeapon_.reseed(cfg_.seed, RNG_STREAM_WEAPON);
    rngParticles_.reseed(cfg_.seed, RNG_STREAM_PARTICLES);
    rngAutopilot_.reseed(cfg_.seed, RNG_STREAM_AUTOPILOT);
    rngAmbient_.reseed(cfg_.seed, RNG_STREAM_AMBIENT);

    player_ = Player{};
    player_.hp = cfg_.playerMaxHp;

    enemies_.reset(cfg_.maxEnemies);
    projectiles_.reset(cfg_.maxProjectiles);
    particles_.reset(cfg_.maxParticles);
    grid_.reset(arena_, kGridCellSize, cfg_.maxEnemies);
    events_.reset(cfg_.recordEvents != 0);
    camera_ = player_.pos;

    autopilot_ = Autopilot{};
    if (cfg_.autopilotMode == NEON_AUTOPILOT_WAYPOINTS) initAutopilot();

    // Pre-warm the ambient field with randomised ages so the workload is in
    // steady state from tick 0 instead of a synchronised birth/death wave.
    uint32_t target = std::min(cfg_.ambientParticleTarget, cfg_.maxParticles);
    for (uint32_t i = 0; i < target; ++i) spawnAmbientParticle(true);
}

void World::initAutopilot() {
    autopilot_.count = 6;
    autopilot_.current = 0;
    for (int i = 0; i < autopilot_.count; ++i) {
        autopilot_.waypoints[i] = {
            rngAutopilot_.range(-0.75f * arena_.halfW, 0.75f * arena_.halfW),
            rngAutopilot_.range(-0.75f * arena_.halfH, 0.75f * arena_.halfH)};
    }
}

// ---------------------------------------------------------------------------
void World::step(NeonInput hostInput) {
    const float dt = cfg_.fixedDeltaTime;
    NeonInput in = resolveInput(hostInput);

    stepPlayer(in, dt);
    stepSpawner(dt);
    grid_.build(enemies_.px.data(), enemies_.py.data(), enemies_.count);
    stepEnemies(dt);
    stepWeapon(dt);
    stepProjectiles(dt);
    compactDeadEnemies();
    particles_.step(dt);
    stepAmbient();          // after integration so the end-of-tick count equals the target
    stepCamera(dt);

    ++tick_;
    time_ = static_cast<float>(tick_) * dt;
}

NeonInput World::resolveInput(NeonInput host) {
    if (cfg_.autopilotMode != NEON_AUTOPILOT_WAYPOINTS || autopilot_.count == 0) {
        Vec2 m = Vec2{host.moveX, host.moveY}.clampedLength(1.0f);
        return {m.x, m.y};
    }
    Vec2 to = autopilot_.waypoints[autopilot_.current] - player_.pos;
    if (to.lengthSq() < 0.6f * 0.6f) {
        autopilot_.current = (autopilot_.current + 1) % autopilot_.count;
        to = autopilot_.waypoints[autopilot_.current] - player_.pos;
    }
    Vec2 d = to.normalizedOrZero();
    return {d.x, d.y};
}

// ---------------------------------------------------------------------------
void World::stepPlayer(NeonInput in, float dt) {
    if (player_.invulnTimer > 0.0f) player_.invulnTimer -= dt;
    if (player_.hitFlash > 0.0f) player_.hitFlash = std::max(0.0f, player_.hitFlash - kFlashDecay * dt);
    if (!player_.alive) { player_.vel = {}; return; }

    Vec2 move{in.moveX, in.moveY};
    player_.vel = move * cfg_.playerMoveSpeed;
    if (move.lengthSq() > 1e-4f) player_.heading = move.angle();
    player_.pos = arena_.clamp(player_.pos + player_.vel * dt);
}

void World::damagePlayer(float amount, Vec2 from) {
    if (!player_.alive || player_.invulnTimer > 0.0f) return;
    if (cfg_.playerInvulnerable) {
        // Benchmark mode: keep the flash/invulnerability window so contact
        // timing still shows up in the event log, but never lose HP.
        player_.invulnTimer = cfg_.playerInvulnerableSeconds;
        player_.hitFlash = 1.0f;
        events_.record(tick_, EV_PLAYER_DAMAGE, static_cast<uint32_t>(amount), from.x, from.y);
        return;
    }
    player_.hp -= amount;
    player_.invulnTimer = cfg_.playerInvulnerableSeconds;
    player_.hitFlash = 1.0f;
    events_.record(tick_, EV_PLAYER_DAMAGE, static_cast<uint32_t>(amount), from.x, from.y);
    if (player_.hp <= 0.0f) {
        player_.hp = 0.0f;
        player_.alive = false;
        events_.record(tick_, EV_PLAYER_DEATH, 0, player_.pos.x, player_.pos.y);
        BurstParams b; b.count = cfg_.particlesPerEnemyDeath * 4; b.speedMin = 3.0f; b.speedMax = 14.0f;
        b.lifeMin = 0.6f; b.lifeMax = 1.6f; b.r = 0.6f; b.g = 0.9f; b.b = 1.0f; b.intensity = 1.5f; b.shape = NEON_SHAPE_STREAK;
        burst(player_.pos, b);
    }
}

// ---------------------------------------------------------------------------
void World::stepSpawner(float dt) {
    // Linear ramp from start interval to the floor over spawnRampSeconds.
    float t = cfg_.spawnRampSeconds > 0.0f ? clampf(time_ / cfg_.spawnRampSeconds, 0.0f, 1.0f) : 1.0f;
    float interval = lerpf(cfg_.spawnIntervalStart, cfg_.spawnIntervalMin, t);
    if (interval < 1e-3f) interval = 1e-3f;

    spawnTimer_ += dt;
    // Bounded loop so a long interval floor can never spawn unboundedly.
    for (int guard = 0; spawnTimer_ >= interval && guard < 32; ++guard) {
        spawnTimer_ -= interval;
        uint32_t perEvent = cfg_.spawnCount == 0 ? 1u : cfg_.spawnCount;
        for (uint32_t n = 0; n < perEvent; ++n) {
            if (enemies_.count >= cfg_.maxAliveEnemies || enemies_.full()) break; // consume the slot, keep timing

            uint32_t totalWeight = 0;
            for (uint32_t k = 0; k < ENEMY_TYPE_COUNT; ++k) totalWeight += enemyType(k).spawnWeight;
            uint32_t pick = totalWeight > 0 ? rngSpawn_.below(totalWeight) : 0;
            uint32_t typeId = 0;
            for (uint32_t k = 0; k < ENEMY_TYPE_COUNT; ++k) {
                uint32_t w = enemyType(k).spawnWeight;
                if (pick < w) { typeId = k; break; }
                pick -= w;
            }

            float angle  = rngSpawn_.range(0.0f, kTau);
            float radius = rngSpawn_.range(cfg_.spawnRadiusMin, cfg_.spawnRadiusMax);
            Vec2 pos = arena_.clamp(player_.pos + Vec2::fromAngle(angle, radius));
            enemies_.spawn(pos, typeId);
            ++enemiesSpawnedTotal_;
            events_.record(tick_, EV_ENEMY_SPAWN, typeId, pos.x, pos.y);
        }
    }
}

// ---------------------------------------------------------------------------
void World::stepEnemies(float dt) {
    const float kbDamp = det::exp(-kKnockbackDamping * dt);
    for (uint32_t i = 0; i < enemies_.count; ++i) {
        const EnemyTypeDef& t = enemyType(enemies_.type[i]);
        Vec2 pos{enemies_.px[i], enemies_.py[i]};
        Vec2 toPlayer = player_.pos - pos;
        Vec2 dir = toPlayer.normalizedOrZero();
        Vec2 desired = dir * t.moveSpeed;

        // Separation from neighbours (prevents the swarm collapsing into one blob).
        Vec2 push{};
        grid_.query(pos, t.radius + kMaxEnemyRadius, [&](uint32_t j) {
            if (j == i) return;
            Vec2 d = pos - Vec2{enemies_.px[j], enemies_.py[j]};
            float minD = t.radius + enemyType(enemies_.type[j]).radius;
            float d2 = d.lengthSq();
            if (d2 < minD * minD && d2 > 1e-6f) {
                float dist = std::sqrt(d2);
                push += d * ((minD - dist) / dist);
            }
        });

        Vec2 kb{enemies_.kbx[i], enemies_.kby[i]};
        Vec2 vel = desired + push * kSeparationStrength + kb;
        kb *= kbDamp;
        enemies_.kbx[i] = kb.x; enemies_.kby[i] = kb.y;

        pos = arena_.clamp(pos + vel * dt);
        enemies_.px[i] = pos.x; enemies_.py[i] = pos.y;
        enemies_.vx[i] = vel.x; enemies_.vy[i] = vel.y;
        if (enemies_.flash[i] > 0.0f) enemies_.flash[i] = std::max(0.0f, enemies_.flash[i] - kFlashDecay * dt);
        enemies_.age[i] += dt;

        // Contact damage
        if (player_.alive) {
            float rr = t.radius + cfg_.playerRadius;
            if ((player_.pos - pos).lengthSq() < rr * rr) {
                damagePlayer(t.contactDamage, pos);
                Vec2 away = (pos - player_.pos).normalizedOrZero();
                enemies_.kbx[i] += away.x * 6.0f; enemies_.kby[i] += away.y * 6.0f;
            }
        }
    }
}

// ---------------------------------------------------------------------------
void World::stepWeapon(float dt) {
    player_.fireCooldown -= dt;
    if (player_.fireCooldown > 0.0f) return;
    if (!player_.alive || enemies_.count == 0 || projectiles_.full()) { player_.fireCooldown = 0.0f; return; }

    // Nearest living enemy within range; ties resolve to the lowest index.
    float bestD2 = cfg_.weaponRange * cfg_.weaponRange;
    int best = -1;
    for (uint32_t i = 0; i < enemies_.count; ++i) {
        if (enemies_.hp[i] <= 0.0f) continue;
        float d2 = (Vec2{enemies_.px[i], enemies_.py[i]} - player_.pos).lengthSq();
        if (d2 < bestD2) { bestD2 = d2; best = static_cast<int>(i); }
    }
    if (best < 0) { player_.fireCooldown = 0.0f; return; }

    player_.fireCooldown += cfg_.weaponFireInterval;   // accumulate: exact average fire rate
    Vec2 target{enemies_.px[best], enemies_.py[best]};
    Vec2 dir = (target - player_.pos).normalizedOrZero();
    Vec2 vel = dir * cfg_.weaponProjectileSpeed;
    Vec2 origin = player_.pos + dir * cfg_.playerRadius;
    projectiles_.spawn(origin, vel, cfg_.weaponProjectileLifetime, cfg_.weaponDamage, kProjectileRadius, cfg_.weaponPierce);
    events_.record(tick_, EV_SHOT_FIRED, static_cast<uint32_t>(best), origin.x, origin.y);
    emitMuzzle(origin, vel);
}

// ---------------------------------------------------------------------------
void World::stepProjectiles(float dt) {
    for (uint32_t i = 0; i < projectiles_.count;) {
        projectiles_.age[i] += dt;
        Vec2 pos{projectiles_.px[i] + projectiles_.vx[i] * dt, projectiles_.py[i] + projectiles_.vy[i] * dt};
        projectiles_.px[i] = pos.x; projectiles_.py[i] = pos.y;
        if (projectiles_.age[i] >= projectiles_.life[i] || !arena_.contains(pos)) { projectiles_.removeAt(i); continue; }

        bool consumed = false;
        Vec2 vel{projectiles_.vx[i], projectiles_.vy[i]};
        float pr = projectiles_.radius[i];
        // TODO: a piercing projectile can currently re-hit the same enemy on
        // consecutive ticks; track recently-hit ids once pierce upgrades exist.
        grid_.query(pos, pr + kMaxEnemyRadius, [&](uint32_t j) {
            if (consumed || enemies_.hp[j] <= 0.0f) return;
            float rr = pr + enemyType(enemies_.type[j]).radius;
            Vec2 d = Vec2{enemies_.px[j], enemies_.py[j]} - pos;
            if (d.lengthSq() >= rr * rr) return;

            enemies_.hp[j] -= projectiles_.damage[i];
            enemies_.flash[j] = 1.0f;
            Vec2 kb = vel.normalizedOrZero() * kProjectileKnockback;
            enemies_.kbx[j] += kb.x; enemies_.kby[j] += kb.y;
            events_.record(tick_, EV_ENEMY_HIT, j, pos.x, pos.y);
            emitImpact(pos, vel);
            if (projectiles_.pierceLeft[i] == 0) consumed = true; else --projectiles_.pierceLeft[i];
        });
        if (consumed) { projectiles_.removeAt(i); continue; }
        ++i;
    }
}

void World::compactDeadEnemies() {
    for (uint32_t i = 0; i < enemies_.count;) {
        if (enemies_.hp[i] > 0.0f) { ++i; continue; }
        const EnemyTypeDef& t = enemyType(enemies_.type[i]);
        Vec2 pos{enemies_.px[i], enemies_.py[i]};
        events_.record(tick_, EV_ENEMY_DEATH, enemies_.type[i], pos.x, pos.y);
        emitDeath(pos, t);
        player_.kills++;
        player_.xp += static_cast<uint32_t>(t.xpValue);
        while (player_.xp >= xpToNextLevel(player_.level)) {
            player_.xp -= xpToNextLevel(player_.level);
            player_.level++;
            // TODO(Milestone 4/15): upgrade selection. Level-ups are only recorded for now.
            events_.record(tick_, EV_LEVEL_UP, player_.level, player_.pos.x, player_.pos.y);
        }
        enemies_.removeAt(i);
    }
}

void World::stepCamera(float dt) {
    float a = 1.0f - det::exp(-kCameraStiffness * dt);
    camera_ += (player_.pos - camera_) * a;
}

// ---------------------------------------------------------------------------
// Particle effects — purely cosmetic, own RNG stream.
void World::burst(Vec2 pos, const BurstParams& p) {
    if (p.count == 0) return;
    particles_.emitBurst(rngParticles_, pos, p, cfg_.particleSpeedScale, cfg_.particleLifetimeScale, cfg_.particleSizeScale);
}

void World::emitImpact(Vec2 pos, Vec2 vel) {
    BurstParams b; b.count = cfg_.particlesPerImpact;
    b.speedMin = 3.0f; b.speedMax = 9.0f; b.lifeMin = 0.15f; b.lifeMax = 0.4f;
    b.sizeMin = 0.05f; b.sizeMax = 0.1f; b.drag = 4.0f;
    b.r = 1.0f; b.g = 0.85f; b.b = 0.5f; b.intensity = 1.3f; b.shape = NEON_SHAPE_STREAK;
    b.inheritVelocity = vel * -0.15f;
    burst(pos, b);
}

void World::emitDeath(Vec2 pos, const EnemyTypeDef& t) {
    BurstParams b; b.count = cfg_.particlesPerEnemyDeath;
    b.speedMin = 2.0f; b.speedMax = 11.0f; b.lifeMin = 0.35f; b.lifeMax = 1.1f;
    b.sizeMin = 0.06f; b.sizeMax = 0.16f; b.drag = 2.5f;
    b.r = t.r; b.g = t.g; b.b = t.b; b.intensity = 1.2f; b.shape = NEON_SHAPE_GLOW;
    burst(pos, b);
}

void World::emitMuzzle(Vec2 pos, Vec2 vel) {
    BurstParams b; b.count = cfg_.particlesPerMuzzle;
    b.speedMin = 1.0f; b.speedMax = 4.0f; b.lifeMin = 0.08f; b.lifeMax = 0.2f;
    b.sizeMin = 0.04f; b.sizeMax = 0.08f; b.drag = 3.0f;
    b.r = 0.8f; b.g = 0.95f; b.b = 1.0f; b.intensity = 1.0f; b.shape = NEON_SHAPE_GLOW;
    b.inheritVelocity = vel * 0.25f;
    burst(pos, b);
}

// ---------------------------------------------------------------------------
// Ambient (sustained) particle workload.
namespace {
struct Palette { float r, g, b; };
constexpr Palette kAmbientPalette[4] = {
    {0.30f, 0.90f, 1.00f},   // cyan
    {1.00f, 0.35f, 0.75f},   // magenta
    {0.55f, 0.45f, 1.00f},   // violet
    {0.95f, 0.95f, 0.60f},   // warm white
};
} // namespace

void World::stepAmbient() {
    uint32_t target = std::min(cfg_.ambientParticleTarget, cfg_.maxParticles);
    uint32_t have = particles_.ambientCount();
    if (target == 0 || have >= target) return;
    // Top up only what expired this tick (plus any room the pool has). Bursts
    // may temporarily push the total above target; that is reported, not hidden.
    uint32_t deficit = target - have;
    for (uint32_t k = 0; k < deficit; ++k) {
        if (particles_.count() >= particles_.capacity()) break;
        spawnAmbientParticle(false);
    }
}

void World::spawnAmbientParticle(bool prewarm) {
    // Consume the RNG in a fixed order regardless of pool state.
    float ox   = rngAmbient_.range(-cfg_.ambientSpawnHalfWidth, cfg_.ambientSpawnHalfWidth);
    float oy   = rngAmbient_.range(-cfg_.ambientSpawnHalfHeight, cfg_.ambientSpawnHalfHeight);
    float ang  = rngAmbient_.range(0.0f, kTau);
    float spd  = rngAmbient_.range(cfg_.ambientSpeedMin, cfg_.ambientSpeedMax) * cfg_.particleSpeedScale;
    float life = rngAmbient_.range(cfg_.ambientLifetimeMin, cfg_.ambientLifetimeMax) * cfg_.particleLifetimeScale;
    float sz   = rngAmbient_.range(cfg_.ambientSizeMin, cfg_.ambientSizeMax) * cfg_.particleSizeScale;
    uint32_t pal = rngAmbient_.below(4);
    bool streak  = rngAmbient_.below(100) < cfg_.ambientStreakPercent;
    float age    = prewarm ? rngAmbient_.range(0.0f, life) : 0.0f;
    if (life <= 0.0f) return;

    Vec2 vel = Vec2::fromAngle(ang, spd);
    Vec2 pos = player_.pos + Vec2{ox, oy} + vel * age;   // straight-line motion, so prewarm can advance exactly
    const Palette& c = kAmbientPalette[pal];
    particles_.emitOne(pos, vel, age, life, sz, c.r, c.g, c.b, 0.9f,
                       streak ? NEON_SHAPE_STREAK : NEON_SHAPE_GLOW, 0.0f, true);
}

// ---------------------------------------------------------------------------
uint32_t World::fillInstances(NeonInstance* out, uint32_t capacity) const {
    uint32_t n = 0;
    auto put = [&](float x, float y, float size, float rot, float r, float g, float b, float inten, uint32_t shape,
                   float vx, float vy, float age, float remaining, uint32_t cls) {
        if (n >= capacity) return;
        NeonInstance& o = out[n++];
        o.x = x; o.y = y; o.size = size; o.rotation = rot;
        o.r = r; o.g = g; o.b = b; o.intensity = inten; o.shape = shape;
        o.vx = vx; o.vy = vy; o.age = age; o.objectClass = cls;
        o.remaining = remaining; o.pad1 = o.pad2 = 0;
    };

    // Particles (back)
    for (uint32_t i = 0; i < particles_.count(); ++i) {
        float t = particles_.age[i] / particles_.life[i];
        float fade = 1.0f - t;
        put(particles_.px[i], particles_.py[i], particles_.size[i] * (0.6f + 0.4f * fade), particles_.rot[i],
            particles_.cr[i], particles_.cg[i], particles_.cb[i], particles_.ci[i] * fade * fade, particles_.shape[i],
            particles_.vx[i], particles_.vy[i], particles_.age[i], particles_.life[i] - particles_.age[i], NEON_CLASS_PARTICLE);
    }
    // Projectiles
    for (uint32_t i = 0; i < projectiles_.count; ++i) {
        float rot = det::atan2(projectiles_.vy[i], projectiles_.vx[i]);
        put(projectiles_.px[i], projectiles_.py[i], 0.26f, rot, 1.0f, 0.92f, 0.6f, 1.4f, NEON_SHAPE_STREAK,
            projectiles_.vx[i], projectiles_.vy[i], projectiles_.age[i], projectiles_.life[i] - projectiles_.age[i], NEON_CLASS_PROJECTILE);
    }
    // Enemies
    for (uint32_t i = 0; i < enemies_.count; ++i) {
        const EnemyTypeDef& t = enemyType(enemies_.type[i]);
        float rot = det::atan2(player_.pos.y - enemies_.py[i], player_.pos.x - enemies_.px[i]);
        float f = enemies_.flash[i];
        put(enemies_.px[i], enemies_.py[i], t.radius, rot,
            lerpf(t.r, 1.0f, f), lerpf(t.g, 1.0f, f), lerpf(t.b, 1.0f, f), 1.0f + f * 1.5f, t.shape,
            enemies_.vx[i], enemies_.vy[i], enemies_.age[i], NEON_REMAINING_UNKNOWN, NEON_CLASS_ENEMY);
    }
    // Player
    if (player_.alive) {
        float blink = (player_.invulnTimer > 0.0f && ((tick_ / 4) & 1)) ? 0.35f : 1.0f;
        float f = player_.hitFlash;
        put(player_.pos.x, player_.pos.y, cfg_.playerRadius, player_.heading,
            lerpf(0.35f, 1.0f, f), lerpf(0.95f, 1.0f, f), 1.0f, 1.3f * blink, NEON_SHAPE_CIRCLE,
            player_.vel.x, player_.vel.y, time_, NEON_REMAINING_UNKNOWN, NEON_CLASS_PLAYER);
        Vec2 tip = player_.pos + Vec2::fromAngle(player_.heading, cfg_.playerRadius * 0.55f);
        put(tip.x, tip.y, cfg_.playerRadius * 0.4f, player_.heading, 0.9f, 1.0f, 1.0f, 1.1f * blink, NEON_SHAPE_TRIANGLE,
            player_.vel.x, player_.vel.y, time_, NEON_REMAINING_UNKNOWN, NEON_CLASS_PLAYER);
    }
    return n;
}

NeonStats World::stats() const {
    NeonStats s{};
    s.tick = tick_; s.time = time_;
    s.playerHp = player_.hp; s.playerX = player_.pos.x; s.playerY = player_.pos.y;
    s.playerAlive = player_.alive ? 1u : 0u; s.playerLevel = player_.level; s.playerXp = player_.xp;
    s.kills = player_.kills;
    s.enemiesAlive = enemies_.count; s.enemiesSpawnedTotal = enemiesSpawnedTotal_;
    s.projectilesAlive = projectiles_.count;
    s.particlesAlive = particles_.count(); s.particlesAmbient = particles_.ambientCount();
    s.particlesSpawnedTotal = particles_.spawnedTotal();
    s.particlesDropped = particles_.dropped();
    s.eventCount = events_.count();
    return s;
}

uint64_t World::stateHash() const {
    Hasher h;
    h.u64(tick_);
    h.f32(player_.pos.x); h.f32(player_.pos.y); h.f32(player_.hp); h.f32(player_.heading);
    h.u32(player_.xp); h.u32(player_.level); h.u32(player_.kills); h.u32(player_.alive ? 1u : 0u);
    h.u32(enemies_.count);
    for (uint32_t i = 0; i < enemies_.count; ++i) { h.f32(enemies_.px[i]); h.f32(enemies_.py[i]); h.f32(enemies_.hp[i]); h.u32(enemies_.type[i]); }
    h.u32(projectiles_.count);
    for (uint32_t i = 0; i < projectiles_.count; ++i) { h.f32(projectiles_.px[i]); h.f32(projectiles_.py[i]); }
    h.u32(particles_.count());
    for (uint32_t i = 0; i < particles_.count(); ++i) { h.f32(particles_.px[i]); h.f32(particles_.py[i]); h.f32(particles_.age[i]); }
    h.f32(camera_.x); h.f32(camera_.y);
    return h.h;
}

} // namespace neon
