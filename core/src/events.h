// events.h — gameplay event fingerprinting.
//
// Milestone 1 keeps only a rolling hash + counter (cheap enough for release
// builds). Milestone 7 will add optional structured CSV export behind the same
// interface.
#pragma once
#include <cstdint>
#include "hash.h"

namespace neon {

enum EventType : uint32_t {
    EV_ENEMY_SPAWN   = 1,
    EV_ENEMY_HIT     = 2,
    EV_ENEMY_DEATH   = 3,
    EV_SHOT_FIRED    = 4,
    EV_PLAYER_DAMAGE = 5,
    EV_PLAYER_DEATH  = 6,
    EV_LEVEL_UP      = 7
};

class EventLog {
public:
    void reset(bool enabled) { enabled_ = enabled; hasher_.reset(); count_ = 0; }
    void record(uint64_t tick, EventType type, uint32_t a, float x, float y) {
        if (!enabled_) return;
        hasher_.u64(tick); hasher_.u32(type); hasher_.u32(a); hasher_.f32(x); hasher_.f32(y);
        ++count_;
    }
    uint64_t hash() const { return hasher_.h; }
    uint32_t count() const { return count_; }
    bool enabled() const { return enabled_; }

private:
    bool     enabled_ = true;
    Hasher   hasher_;
    uint32_t count_ = 0;
};

} // namespace neon
