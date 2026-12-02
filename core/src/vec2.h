// vec2.h — minimal 2D vector math for the simulation core.
// Deliberately tiny and dependency-free; compile without -ffast-math so results
// stay reproducible across builds.
#pragma once
#include <cmath>
#include <algorithm>
#include "detmath.h"

namespace neon {

constexpr float kPi  = 3.14159265358979323846f;
constexpr float kTau = 6.28318530717958647692f;

struct Vec2 {
    float x = 0.0f, y = 0.0f;
    constexpr Vec2() = default;
    constexpr Vec2(float x_, float y_) : x(x_), y(y_) {}

    constexpr Vec2 operator+(Vec2 o) const { return {x + o.x, y + o.y}; }
    constexpr Vec2 operator-(Vec2 o) const { return {x - o.x, y - o.y}; }
    constexpr Vec2 operator*(float s) const { return {x * s, y * s}; }
    constexpr Vec2 operator-() const { return {-x, -y}; }
    Vec2& operator+=(Vec2 o) { x += o.x; y += o.y; return *this; }
    Vec2& operator-=(Vec2 o) { x -= o.x; y -= o.y; return *this; }
    Vec2& operator*=(float s) { x *= s; y *= s; return *this; }

    constexpr float dot(Vec2 o) const { return x * o.x + y * o.y; }
    constexpr float lengthSq() const { return x * x + y * y; }
    float length() const { return std::sqrt(lengthSq()); }

    // Returns zero vector when length is ~0 (never NaN).
    Vec2 normalizedOrZero() const {
        float l2 = lengthSq();
        if (l2 <= 1e-12f) return {0.0f, 0.0f};
        float inv = 1.0f / std::sqrt(l2);
        return {x * inv, y * inv};
    }
    // Clamp magnitude to at most `maxLen`.
    Vec2 clampedLength(float maxLen) const {
        float l2 = lengthSq();
        if (l2 <= maxLen * maxLen) return *this;
        float inv = maxLen / std::sqrt(l2);
        return {x * inv, y * inv};
    }
    float angle() const { return det::atan2(y, x); }
    static Vec2 fromAngle(float a, float len = 1.0f) { return {det::cos(a) * len, det::sin(a) * len}; }
};

inline float clampf(float v, float lo, float hi) { return v < lo ? lo : (v > hi ? hi : v); }
inline float lerpf(float a, float b, float t) { return a + (b - a) * t; }

// Axis-aligned rectangle centred on the origin.
struct Bounds {
    float halfW = 1.0f, halfH = 1.0f;
    Vec2 clamp(Vec2 p) const { return {clampf(p.x, -halfW, halfW), clampf(p.y, -halfH, halfH)}; }
    bool contains(Vec2 p) const { return p.x >= -halfW && p.x <= halfW && p.y >= -halfH && p.y <= halfH; }
};

} // namespace neon
