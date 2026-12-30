// detmath.h — deterministic transcendental functions for the simulation.
//
// libm results differ between platforms (Apple vs Android/bionic) and even
// between optimisation levels on one platform (clang fuses adjacent sinf/cosf
// into __sincosf_stret, which is not bit-identical to the separate calls). The
// simulation therefore never calls libm sin/cos/exp/atan2; these versions are
// plain IEEE-754 float arithmetic, which is reproducible everywhere as long as
// the core is compiled without -ffast-math and with -ffp-contract=off.
//
// Accuracy (~1e-7 relative on the reduced range) is far beyond gameplay needs.
// Coefficients follow the Cephes single-precision library (public domain).
// sqrt and floor are correctly rounded by IEEE-754 and may be used directly.
#pragma once
#include <cmath>
#include <cstdint>
#include <cstring>

namespace neon {
namespace det {

constexpr float kPi     = 3.14159265358979323846f;
constexpr float kPiO2   = 1.57079632679489661923f;
constexpr float kPiO4   = 0.78539816339744830962f;
constexpr float kTwoOPi = 0.63661977236758134308f;

namespace detail {
// pi/2 split so k * (pi/2) is subtracted in two exact-ish steps.
constexpr float kDP1 = 0.78515625f * 2.0f;
constexpr float kDP2 = 2.4187564849853515625e-4f * 2.0f;
constexpr float kDP3 = 3.77489497744594108e-8f * 2.0f;

inline float sinPoly(float r) {  // |r| <= pi/4
    float z = r * r;
    return ((-1.9515295891e-4f * z + 8.3321608736e-3f) * z - 1.6666654611e-1f) * z * r + r;
}
inline float cosPoly(float r) {  // |r| <= pi/4
    float z = r * r;
    return ((2.443315711809948e-5f * z - 1.388731625493765e-3f) * z + 4.166664568298827e-2f) * z * z - 0.5f * z + 1.0f;
}
// Reduce x to r in [-pi/4, pi/4] and quadrant q in {0,1,2,3}.
inline float reduce(float x, int& q) {
    float k = std::floor(x * kTwoOPi + 0.5f);
    q = static_cast<int>(k) & 3;
    return ((x - k * kDP1) - k * kDP2) - k * kDP3;
}
} // namespace detail

inline float sin(float x) {
    int q; float r = detail::reduce(x, q);
    switch (q) {
        case 0: return  detail::sinPoly(r);
        case 1: return  detail::cosPoly(r);
        case 2: return -detail::sinPoly(r);
        default: return -detail::cosPoly(r);
    }
}

inline float cos(float x) {
    int q; float r = detail::reduce(x, q);
    switch (q) {
        case 0: return  detail::cosPoly(r);
        case 1: return -detail::sinPoly(r);
        case 2: return -detail::cosPoly(r);
        default: return  detail::sinPoly(r);
    }
}

inline float exp(float x) {
    if (x > 88.0f) x = 88.0f;
    if (x < -87.0f) x = -87.0f;
    float n = std::floor(x * 1.44269504088896341f + 0.5f);
    float r = (x - n * 0.693359375f) - n * -2.12194440e-4f;
    float p = ((((( 1.9875691500e-4f * r + 1.3981999507e-3f) * r + 8.3334519073e-3f) * r
                 + 4.1665795894e-2f) * r + 1.6666665459e-1f) * r + 5.0000001201e-1f) * r * r + r + 1.0f;
    // p * 2^n via exponent bits (exact).
    int32_t e = static_cast<int32_t>(n) + 127;
    uint32_t bits = static_cast<uint32_t>(e) << 23;
    float scale; std::memcpy(&scale, &bits, sizeof scale);
    return p * scale;
}

inline float atan(float x) {
    float sign = 1.0f;
    if (x < 0.0f) { x = -x; sign = -1.0f; }
    float y = 0.0f;
    if (x > 2.414213562373095f) { y = kPiO2; x = -1.0f / x; }
    else if (x > 0.4142135623730950f) { y = kPiO4; x = (x - 1.0f) / (x + 1.0f); }
    float z = x * x;
    y += (((8.05374449538e-2f * z - 1.38776856032e-1f) * z + 1.99777106478e-1f) * z - 3.33329491539e-1f) * z * x + x;
    return sign * y;
}

inline float atan2(float y, float x) {
    if (x == 0.0f) {
        if (y > 0.0f) return kPiO2;
        if (y < 0.0f) return -kPiO2;
        return 0.0f;
    }
    float a = atan(y / x);
    if (x < 0.0f) a += (y >= 0.0f) ? kPi : -kPi;
    return a;
}

} // namespace det
} // namespace neon
