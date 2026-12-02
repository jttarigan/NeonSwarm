// entities.h — data definitions and SoA pools for player, enemies, projectiles.
#pragma once
#include <cstdint>
#include <vector>
#include "vec2.h"

namespace neon {

// ---- Enemy archetypes (data-driven; add rows, not classes) -----------------
struct EnemyTypeDef {
    const char* name;
    float moveSpeed;
    float maxHp;
    float radius;
    float contactDamage;
    float xpValue;
    uint32_t shape;
    float r, g, b;
    uint32_t spawnWeight;     // relative selection weight, 0 = never spawns
};

enum EnemyTypeId : uint32_t {
    ENEMY_CHASER = 0,
    ENEMY_FAST_CHASER = 1,
    ENEMY_TYPE_COUNT
};

// Milestone 1 spawns only the Chaser (weight 0 disables the others), but the
// table is the extension point for Milestone 4.
inline const EnemyTypeDef& enemyType(uint32_t id) {
    static const EnemyTypeDef kTypes[ENEMY_TYPE_COUNT] = {
        // name          speed  hp    radius dmg   xp   shape         r     g     b     weight
        {"chaser",       3.6f,  3.0f, 0.55f, 10.f, 1.f, 2 /*TRI*/,   1.0f, 0.22f, 0.55f, 1},
        {"fast_chaser",  6.5f,  1.0f, 0.38f,  6.f, 1.f, 3 /*DIA*/,   0.25f, 1.0f, 0.85f, 0},
    };
    return kTypes[id < ENEMY_TYPE_COUNT ? id : 0];
}

struct EnemyPool {
    std::vector<float>    px, py, vx, vy, hp, flash, kbx, kby, age;
    std::vector<uint32_t> type;
    uint32_t count = 0, capacity = 0;

    void reset(uint32_t cap) {
        capacity = cap; count = 0;
        auto rs = [cap](auto& v) { v.assign(cap, {}); };
        rs(px); rs(py); rs(vx); rs(vy); rs(hp); rs(flash); rs(kbx); rs(kby); rs(age); rs(type);
    }
    bool full() const { return count >= capacity; }
    uint32_t spawn(Vec2 pos, uint32_t typeId) {
        uint32_t i = count++;
        px[i] = pos.x; py[i] = pos.y; vx[i] = vy[i] = 0.0f;
        hp[i] = enemyType(typeId).maxHp; flash[i] = 0.0f; kbx[i] = kby[i] = 0.0f; age[i] = 0.0f; type[i] = typeId;
        return i;
    }
    void removeAt(uint32_t i) {
        uint32_t l = --count;
        if (i == l) return;
        px[i] = px[l]; py[i] = py[l]; vx[i] = vx[l]; vy[i] = vy[l]; hp[i] = hp[l];
        flash[i] = flash[l]; kbx[i] = kbx[l]; kby[i] = kby[l]; age[i] = age[l]; type[i] = type[l];
    }
};

// ---- Projectiles -------------------------------------------------------------
struct ProjectilePool {
    std::vector<float>    px, py, vx, vy, age, life, damage, radius;
    std::vector<uint32_t> pierceLeft;
    uint32_t count = 0, capacity = 0;

    void reset(uint32_t cap) {
        capacity = cap; count = 0;
        auto rs = [cap](auto& v) { v.assign(cap, {}); };
        rs(px); rs(py); rs(vx); rs(vy); rs(age); rs(life); rs(damage); rs(radius); rs(pierceLeft);
    }
    bool full() const { return count >= capacity; }
    void spawn(Vec2 pos, Vec2 vel, float lifetime, float dmg, float rad, uint32_t pierce) {
        uint32_t i = count++;
        px[i] = pos.x; py[i] = pos.y; vx[i] = vel.x; vy[i] = vel.y;
        age[i] = 0.0f; life[i] = lifetime; damage[i] = dmg; radius[i] = rad; pierceLeft[i] = pierce;
    }
    void removeAt(uint32_t i) {
        uint32_t l = --count;
        if (i == l) return;
        px[i] = px[l]; py[i] = py[l]; vx[i] = vx[l]; vy[i] = vy[l]; age[i] = age[l];
        life[i] = life[l]; damage[i] = damage[l]; radius[i] = radius[l]; pierceLeft[i] = pierceLeft[l];
    }
};

// ---- Player ------------------------------------------------------------------
struct Player {
    Vec2  pos, vel;
    float heading = 0.0f;       // radians, last non-zero movement direction
    float hp = 100.0f;
    float invulnTimer = 0.0f;
    float hitFlash = 0.0f;
    bool  alive = true;
    uint32_t xp = 0, level = 1, kills = 0;
    // Weapon runtime state (single weapon in Milestone 1)
    float fireCooldown = 0.0f;
};

// ---- Autopilot ----------------------------------------------------------------
struct Autopilot {
    static constexpr int kMaxWaypoints = 8;
    Vec2 waypoints[kMaxWaypoints];
    int  count = 0, current = 0;
};

} // namespace neon
