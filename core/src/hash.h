// hash.h — FNV-1a 64 rolling hash used for state/event fingerprints.
#pragma once
#include <cstdint>
#include <cstring>

namespace neon {

struct Hasher {
    static constexpr uint64_t kOffset = 1469598103934665603ULL;
    static constexpr uint64_t kPrime  = 1099511628211ULL;
    uint64_t h = kOffset;

    void reset() { h = kOffset; }
    void bytes(const void* data, size_t n) {
        const unsigned char* p = static_cast<const unsigned char*>(data);
        for (size_t i = 0; i < n; ++i) { h ^= p[i]; h *= kPrime; }
    }
    void u32(uint32_t v) { bytes(&v, sizeof v); }
    void u64(uint64_t v) { bytes(&v, sizeof v); }
    void f32(float v) {
        // Hash the exact bit pattern; normalise -0 to +0 so both compare equal.
        if (v == 0.0f) v = 0.0f;
        uint32_t bits; std::memcpy(&bits, &v, sizeof bits); u32(bits);
    }
};

} // namespace neon
