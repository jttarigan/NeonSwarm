// config_json.cpp — field table for NeonBenchmarkConfig, flat-JSON I/O and
// reflection. Dependency-free on purpose (no JSON library in the core).
//
// The JSON dialect is deliberately minimal: one flat object, string/number/
// bool/null values. Unknown keys are errors so typos in benchmark files can
// never silently fall back to defaults.
#include "neon/neon_core.h"
#include <cstddef>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cmath>

namespace {

struct EnumNames { const char* const* names; uint32_t count; };
const char* const kParticleNames[]  = { "P0", "P1", "P2", "P3", "P4" };
const char* const kMotionNames[]    = { "SLOW", "MEDIUM", "FAST", "EXTREME" };
const char* const kEnemyNames[]     = { "S0", "S1", "S2", "S3", "S4" };
const char* const kFrameGenNames[]  = { "NONE", "METALFX", "COREML", "NNAPI" };
const char* const kFgModelNames[]   = { "BLEND", "FUSION" };
const char* const kFgPipeNames[]    = { "SERIAL", "ASYNC", "ASYNC2" };
const char* const kAutopilotNames[] = { "OFF", "WAYPOINTS" };
const char* const kEffectsNames[]   = { "E0", "E1", "E2", "E3", "E4" };
const EnumNames kParticleEnum  { kParticleNames,  5 };
const EnumNames kMotionEnum    { kMotionNames,    4 };
const EnumNames kEnemyEnum     { kEnemyNames,     5 };
const EnumNames kFrameGenEnum  { kFrameGenNames,  4 };
const EnumNames kFgModelEnum   { kFgModelNames,   2 };
const EnumNames kFgPipeEnum    { kFgPipeNames,    3 };
const EnumNames kAutopilotEnum { kAutopilotNames, 2 };
const EnumNames kEffectsEnum   { kEffectsNames,   NEON_EFFECTS_PRESET_COUNT };

struct Field {
    const char* name;
    uint32_t kind;          // NeonFieldKind
    size_t offset;          // into NeonBenchmarkConfig
    const EnumNames* en;    // for NEON_FIELD_ENUM
    bool isPreset;          // applied before other fields
    size_t strSize;         // for NEON_FIELD_STRING: the char array's size
};

#define BM(f, k)      { #f, k,               offsetof(NeonBenchmarkConfig, f), nullptr, false, 0 }
#define BMS(f)        { #f, NEON_FIELD_STRING, offsetof(NeonBenchmarkConfig, f), nullptr, false, sizeof(NeonBenchmarkConfig::f) }
#define BME(f, e, p)  { #f, NEON_FIELD_ENUM, offsetof(NeonBenchmarkConfig, f), &e, p, 0 }
#define SIM(f, k)     { #f, k,               offsetof(NeonBenchmarkConfig, sim) + offsetof(NeonConfig, f), nullptr, false, 0 }
#define SIME(f, e)    { #f, NEON_FIELD_ENUM, offsetof(NeonBenchmarkConfig, sim) + offsetof(NeonConfig, f), &e, false, 0 }

const Field kFields[] = {
    BMS(testId),
    BME(particlePreset, kParticleEnum, true),
    BME(motionPreset,   kMotionEnum,   true),
    BME(enemyPreset,    kEnemyEnum,    true),
    BM(warmupSeconds, NEON_FIELD_F32), BM(durationSeconds, NEON_FIELD_F32),
    BM(renderWidth, NEON_FIELD_U32), BM(renderHeight, NEON_FIELD_U32),
    BM(renderRateHz, NEON_FIELD_U32), BM(presentRateHz, NEON_FIELD_U32),
    BME(frameGenMode, kFrameGenEnum, false),
    BME(frameGenModel, kFgModelEnum, false),
    BME(frameGenPipeline, kFgPipeEnum, false),
    BM(captureFrames, NEON_FIELD_U32),
    BM(renderNative, NEON_FIELD_U32),
    BME(effectsPreset, kEffectsEnum, true),
    BM(bloomLevels, NEON_FIELD_U32), BM(bloomIntensity, NEON_FIELD_F32), BM(bloomThreshold, NEON_FIELD_F32),
    BM(lightCount, NEON_FIELD_U32), BM(lightRadius, NEON_FIELD_F32), BM(lightIntensity, NEON_FIELD_F32),
    BM(lightLoop, NEON_FIELD_U32),
    BMS(modeSchedule), BMS(lightLoopSchedule), BM(scheduleRepeatSeconds, NEON_FIELD_F32),

    SIM(seed, NEON_FIELD_U64), SIM(fixedDeltaTime, NEON_FIELD_F32),
    SIM(arenaHalfWidth, NEON_FIELD_F32), SIM(arenaHalfHeight, NEON_FIELD_F32),
    SIM(maxEnemies, NEON_FIELD_U32), SIM(maxProjectiles, NEON_FIELD_U32), SIM(maxParticles, NEON_FIELD_U32),
    SIM(spawnIntervalStart, NEON_FIELD_F32), SIM(spawnIntervalMin, NEON_FIELD_F32), SIM(spawnRampSeconds, NEON_FIELD_F32),
    SIM(maxAliveEnemies, NEON_FIELD_U32), SIM(spawnRadiusMin, NEON_FIELD_F32), SIM(spawnRadiusMax, NEON_FIELD_F32),
    SIM(spawnCount, NEON_FIELD_U32),
    SIM(playerMoveSpeed, NEON_FIELD_F32), SIM(playerMaxHp, NEON_FIELD_F32), SIM(playerRadius, NEON_FIELD_F32),
    SIM(playerInvulnerableSeconds, NEON_FIELD_F32), SIM(playerInvulnerable, NEON_FIELD_U32),
    SIM(weaponFireInterval, NEON_FIELD_F32), SIM(weaponProjectileSpeed, NEON_FIELD_F32), SIM(weaponDamage, NEON_FIELD_F32),
    SIM(weaponProjectileLifetime, NEON_FIELD_F32), SIM(weaponRange, NEON_FIELD_F32), SIM(weaponPierce, NEON_FIELD_U32),
    SIM(particlesPerEnemyDeath, NEON_FIELD_U32), SIM(particlesPerImpact, NEON_FIELD_U32), SIM(particlesPerMuzzle, NEON_FIELD_U32),
    SIM(particleSpeedScale, NEON_FIELD_F32), SIM(particleLifetimeScale, NEON_FIELD_F32), SIM(particleSizeScale, NEON_FIELD_F32),
    SIM(ambientParticleTarget, NEON_FIELD_U32),
    SIM(ambientSpeedMin, NEON_FIELD_F32), SIM(ambientSpeedMax, NEON_FIELD_F32),
    SIM(ambientLifetimeMin, NEON_FIELD_F32), SIM(ambientLifetimeMax, NEON_FIELD_F32),
    SIM(ambientSizeMin, NEON_FIELD_F32), SIM(ambientSizeMax, NEON_FIELD_F32),
    SIM(ambientSpawnHalfWidth, NEON_FIELD_F32), SIM(ambientSpawnHalfHeight, NEON_FIELD_F32),
    SIM(ambientStreakPercent, NEON_FIELD_U32),
    SIME(autopilotMode, kAutopilotEnum),
    SIM(recordEvents, NEON_FIELD_U32),
};
constexpr uint32_t kFieldCount = sizeof(kFields) / sizeof(kFields[0]);

template <typename T> T* at(NeonBenchmarkConfig* c, const Field& f) { return reinterpret_cast<T*>(reinterpret_cast<char*>(c) + f.offset); }
template <typename T> const T* at(const NeonBenchmarkConfig* c, const Field& f) { return reinterpret_cast<const T*>(reinterpret_cast<const char*>(c) + f.offset); }

int findField(const char* name, size_t len) {
    for (uint32_t i = 0; i < kFieldCount; ++i)
        if (std::strlen(kFields[i].name) == len && std::strncmp(kFields[i].name, name, len) == 0) return static_cast<int>(i);
    return -1;
}

int findEnum(const EnumNames& en, const char* s, size_t len) {
    for (uint32_t i = 0; i < en.count; ++i)
        if (std::strlen(en.names[i]) == len && std::strncmp(en.names[i], s, len) == 0) return static_cast<int>(i);
    return -1;
}

void applyPreset(NeonBenchmarkConfig* c, const Field& f, uint32_t value) {
    if (f.offset == offsetof(NeonBenchmarkConfig, particlePreset)) neon_config_apply_particle_preset(&c->sim, value);
    else if (f.offset == offsetof(NeonBenchmarkConfig, motionPreset)) neon_config_apply_motion_preset(&c->sim, value);
    else if (f.offset == offsetof(NeonBenchmarkConfig, enemyPreset)) neon_config_apply_enemy_preset(&c->sim, value);
    else if (f.offset == offsetof(NeonBenchmarkConfig, effectsPreset)) neon_config_apply_effects_preset(c, value);
}

// --- tiny tokenizer -----------------------------------------------------------
enum ValKind { V_STRING, V_NUMBER, V_TRUE, V_FALSE, V_NULL };
struct Pair { const char* key; size_t keyLen; ValKind kind; const char* val; size_t valLen; };
constexpr int kMaxPairs = 192;

struct Parser {
    const char* p; char* err; uint32_t errSize;
    void fail(const char* msg, const char* ctx = nullptr, size_t ctxLen = 0) {
        if (!err || errSize == 0) return;
        if (ctx) std::snprintf(err, errSize, "%s: '%.*s'", msg, static_cast<int>(ctxLen), ctx);
        else std::snprintf(err, errSize, "%s", msg);
    }
    void ws() { while (*p == ' ' || *p == '\t' || *p == '\n' || *p == '\r') ++p; }
    // Returns raw string contents (without quotes); escapes are decoded on copy.
    bool str(const char*& out, size_t& len) {
        if (*p != '"') { fail("expected string"); return false; }
        const char* s = ++p;
        while (*p && *p != '"') { if (*p == '\\' && p[1]) ++p; ++p; }
        if (*p != '"') { fail("unterminated string"); return false; }
        out = s; len = static_cast<size_t>(p - s); ++p; return true;
    }
    bool value(Pair& pr) {
        ws();
        if (*p == '"') { pr.kind = V_STRING; return str(pr.val, pr.valLen); }
        if (*p == '{' || *p == '[') { fail("nested objects/arrays are not supported"); return false; }
        const char* s = p;
        while (*p && *p != ',' && *p != '}' && *p != ' ' && *p != '\n' && *p != '\r' && *p != '\t') ++p;
        size_t len = static_cast<size_t>(p - s);
        if (len == 0) { fail("expected value"); return false; }
        pr.val = s; pr.valLen = len;
        if (len == 4 && std::strncmp(s, "true", 4) == 0) pr.kind = V_TRUE;
        else if (len == 5 && std::strncmp(s, "false", 5) == 0) pr.kind = V_FALSE;
        else if (len == 4 && std::strncmp(s, "null", 4) == 0) pr.kind = V_NULL;
        else pr.kind = V_NUMBER;
        return true;
    }
    int parse(Pair* pairs) {
        ws();
        if (*p != '{') { fail("expected '{'"); return -1; }
        ++p; ws();
        int n = 0;
        if (*p == '}') return 0;
        for (;;) {
            ws();
            if (n >= kMaxPairs) { fail("too many keys"); return -1; }
            Pair& pr = pairs[n];
            if (!str(pr.key, pr.keyLen)) return -1;
            ws();
            if (*p != ':') { fail("expected ':' after key", pr.key, pr.keyLen); return -1; }
            ++p;
            if (!value(pr)) return -1;
            ++n;
            ws();
            if (*p == ',') { ++p; continue; }
            if (*p == '}') { ++p; break; }
            fail("expected ',' or '}'", pr.key, pr.keyLen); return -1;
        }
        ws();
        if (*p != '\0') { fail("trailing characters after object"); return -1; }
        return n;
    }
};

size_t unescape(const char* s, size_t len, char* out, size_t outSize) {
    size_t o = 0;
    for (size_t i = 0; i < len && o + 1 < outSize; ++i) {
        char c = s[i];
        if (c == '\\' && i + 1 < len) {
            char e = s[++i];
            switch (e) { case 'n': c = '\n'; break; case 't': c = '\t'; break; case 'r': c = '\r'; break;
                         case 'u': c = '?'; i += (i + 4 < len) ? 4 : (len - 1 - i); break; default: c = e; }
        }
        out[o++] = c;
    }
    out[o] = '\0';
    return o;
}

bool setFromPair(NeonBenchmarkConfig* c, const Field& f, const Pair& pr, Parser& ps) {
    switch (f.kind) {
    case NEON_FIELD_STRING: {
        if (pr.kind != V_STRING) { ps.fail("expected string for", pr.key, pr.keyLen); return false; }
        if (pr.valLen >= f.strSize) { ps.fail("string too long for", pr.key, pr.keyLen); return false; }
        unescape(pr.val, pr.valLen, at<char>(c, f), f.strSize);
        return true;
    }
    case NEON_FIELD_ENUM: {
        uint32_t v;
        if (pr.kind == V_STRING) {
            int e = findEnum(*f.en, pr.val, pr.valLen);
            if (e < 0) { ps.fail("unknown enum value for", pr.key, pr.keyLen); return false; }
            v = static_cast<uint32_t>(e);
        } else if (pr.kind == V_NUMBER) {
            v = static_cast<uint32_t>(std::strtoul(pr.val, nullptr, 10));
            if (v >= f.en->count) { ps.fail("enum value out of range for", pr.key, pr.keyLen); return false; }
        } else { ps.fail("expected enum name or number for", pr.key, pr.keyLen); return false; }
        *at<uint32_t>(c, f) = v;
        if (f.isPreset) applyPreset(c, f, v);
        return true;
    }
    case NEON_FIELD_F32: case NEON_FIELD_U32: case NEON_FIELD_U64: {
        if (pr.kind == V_TRUE || pr.kind == V_FALSE) {
            double b = pr.kind == V_TRUE ? 1.0 : 0.0;
            if (f.kind == NEON_FIELD_F32) *at<float>(c, f) = static_cast<float>(b);
            else if (f.kind == NEON_FIELD_U32) *at<uint32_t>(c, f) = static_cast<uint32_t>(b);
            else *at<uint64_t>(c, f) = static_cast<uint64_t>(b);
            return true;
        }
        if (pr.kind != V_NUMBER) { ps.fail("expected number for", pr.key, pr.keyLen); return false; }
        char buf[64]; size_t n = pr.valLen < sizeof(buf) - 1 ? pr.valLen : sizeof(buf) - 1;
        std::memcpy(buf, pr.val, n); buf[n] = '\0';
        char* end = nullptr;
        if (f.kind == NEON_FIELD_U64) { *at<uint64_t>(c, f) = std::strtoull(buf, &end, 10); }
        else {
            double d = std::strtod(buf, &end);
            if (f.kind == NEON_FIELD_F32) *at<float>(c, f) = static_cast<float>(d);
            else {
                if (d < 0) { ps.fail("negative value for unsigned field", pr.key, pr.keyLen); return false; }
                *at<uint32_t>(c, f) = static_cast<uint32_t>(d + 0.5);
            }
        }
        if (!end || *end != '\0') { ps.fail("malformed number for", pr.key, pr.keyLen); return false; }
        return true;
    }
    }
    return false;
}

// --- schedules ----------------------------------------------------------------
// "<seconds>:<value>,…" → up to kMaxSteps (time, value) pairs; values are NeonScheduleMode names (modes) or unsigned
// integers. Returns the step count (0 for ""), or -1 with a message in err when malformed.
constexpr int kMaxSteps = 32;
const char* const kModeNames[] = { "FG", "N60", "N30" };
const EnumNames kModeEnum { kModeNames, 3 };

int parseSchedule(const char* s, bool modes, double* times, uint32_t* values, const char*& err) {
    int n = 0;
    while (*s) {
        if (n >= kMaxSteps) { err = "more than 32 steps"; return -1; }
        char* end = nullptr;
        const double t = std::strtod(s, &end);
        if (end == s || *end != ':') { err = "expected <seconds>:<value>"; return -1; }
        if (n == 0 ? t != 0.0 : t <= times[n - 1]) { err = n == 0 ? "the first step must start at 0" : "step times must ascend"; return -1; }
        const char* v = end + 1;
        const char* ve = v; while (*ve && *ve != ',') ++ve;
        if (modes) {
            const int e = findEnum(kModeEnum, v, static_cast<size_t>(ve - v));
            if (e < 0) { err = "mode must be FG, N60 or N30"; return -1; }
            values[n] = static_cast<uint32_t>(e);
        } else {
            char* ie = nullptr;
            const unsigned long k = std::strtoul(v, &ie, 10);
            if (ie == v || ie != ve || *v == '-') { err = "value must be an unsigned integer"; return -1; }
            values[n] = static_cast<uint32_t>(k);
        }
        times[n++] = t;
        s = *ve ? ve + 1 : ve;
    }
    return n;
}

bool scheduleAt(const char* sched, bool modes, float repeat, double jobSeconds, uint32_t& out) {
    double times[kMaxSteps]; uint32_t values[kMaxSteps]; const char* err = nullptr;
    const int n = parseSchedule(sched, modes, times, values, err);
    if (n <= 0) return false;
    double t = jobSeconds < 0 ? 0 : jobSeconds;
    if (repeat > 0) t = std::fmod(t, double(repeat));
    int i = 0;
    while (i + 1 < n && times[i + 1] <= t) ++i;
    out = values[i];
    return true;
}

// --- writer -------------------------------------------------------------------
struct Writer {
    char* out; uint32_t size; uint32_t len = 0;
    void put(const char* s) { while (*s) { if (len + 1 < size) out[len] = *s; ++len; ++s; } }
    void putf(const char* fmt, double v) { char b[64]; std::snprintf(b, sizeof b, fmt, v); put(b); }
    void putStr(const char* s) {
        put("\"");
        for (; *s; ++s) {
            char b[3] = { *s, 0, 0 };
            if (*s == '"' || *s == '\\') { b[0] = '\\'; b[1] = *s; }
            else if (*s == '\n') { b[0] = '\\'; b[1] = 'n'; }
            put(b);
        }
        put("\"");
    }
    void finish() { if (size > 0) out[len < size ? len : size - 1] = '\0'; }
};

} // namespace

extern "C" {

void neon_benchmark_config_default(NeonBenchmarkConfig* out) {
    if (!out) return;
    NeonBenchmarkConfig c{};
    std::snprintf(c.testId, sizeof c.testId, "untitled");
    neon_config_default(&c.sim);
    c.sim.autopilotMode = NEON_AUTOPILOT_WAYPOINTS;
    c.sim.playerInvulnerable = 1;
    c.sim.recordEvents = 1;
    c.particlePreset = NEON_PRESET_NONE; c.motionPreset = NEON_PRESET_NONE; c.enemyPreset = NEON_PRESET_NONE;
    c.warmupSeconds = 5.0f; c.durationSeconds = 60.0f;
    c.renderWidth = 1280; c.renderHeight = 720;
    c.renderRateHz = 60; c.presentRateHz = 60;
    c.frameGenMode = NEON_FRAMEGEN_NONE;
    c.frameGenModel = NEON_FGMODEL_BLEND;
    c.frameGenPipeline = NEON_FGPIPE_SERIAL;
    c.captureFrames = 0;
    c.renderNative = 0;
    c.effectsPreset = NEON_PRESET_NONE;
    c.bloomLevels = 0; c.bloomIntensity = 0.5f; c.bloomThreshold = 1.0f;
    c.lightCount = 0; c.lightRadius = 8.0f; c.lightIntensity = 0.6f; c.lightLoop = 0;
    c.modeSchedule[0] = '\0'; c.lightLoopSchedule[0] = '\0'; c.scheduleRepeatSeconds = 0.0f;
    *out = c;
}

int neon_benchmark_config_from_json(const char* json, NeonBenchmarkConfig* out, char* errBuf, uint32_t errBufSize) {
    if (errBuf && errBufSize) errBuf[0] = '\0';
    if (!json || !out) { if (errBuf && errBufSize) std::snprintf(errBuf, errBufSize, "null argument"); return 1; }
    Pair pairs[kMaxPairs];
    Parser ps{ json, errBuf, errBufSize };
    int n = ps.parse(pairs);
    if (n < 0) return 2;

    NeonBenchmarkConfig cfg; neon_benchmark_config_default(&cfg);
    // Resolve keys first so unknown keys fail before anything is applied.
    int idx[kMaxPairs];
    for (int i = 0; i < n; ++i) {
        idx[i] = findField(pairs[i].key, pairs[i].keyLen);
        if (idx[i] < 0) { ps.fail("unknown key", pairs[i].key, pairs[i].keyLen); return 3; }
    }
    // Pass 1: presets. Pass 2: everything else (explicit fields override presets).
    for (int pass = 0; pass < 2; ++pass)
        for (int i = 0; i < n; ++i) {
            const Field& f = kFields[idx[i]];
            if (f.isPreset != (pass == 0)) continue;
            if (pairs[i].kind == V_NULL) continue;   // null = keep default
            if (!setFromPair(&cfg, f, pairs[i], ps)) return 4;
        }
    if (cfg.renderRateHz == 0 || cfg.presentRateHz == 0 || cfg.presentRateHz % cfg.renderRateHz != 0) {
        ps.fail("renderRateHz must be a non-zero divisor of presentRateHz"); return 5;
    }
    for (int s = 0; s < 2; ++s) {
        const char* sched = s == 0 ? cfg.modeSchedule : cfg.lightLoopSchedule;
        double times[kMaxSteps]; uint32_t values[kMaxSteps]; const char* why = nullptr;
        const int steps = parseSchedule(sched, s == 0, times, values, why);
        if (steps < 0) { ps.fail(why, s == 0 ? "modeSchedule" : "lightLoopSchedule", s == 0 ? 12 : 17); return 6; }
        if (steps > 0 && cfg.scheduleRepeatSeconds > 0 && times[steps - 1] >= cfg.scheduleRepeatSeconds) {
            ps.fail("scheduleRepeatSeconds must exceed the last step of", s == 0 ? "modeSchedule" : "lightLoopSchedule", s == 0 ? 12 : 17); return 6;
        }
    }
    // FUSION only: its inputs are re-prepared after a pause (fgPrepared), BLEND would blend one stale frame on resume.
    if (cfg.modeSchedule[0] && (cfg.frameGenMode == NEON_FRAMEGEN_NONE || cfg.frameGenModel != NEON_FGMODEL_FUSION || cfg.presentRateHz < 2 * cfg.renderRateHz)) {
        ps.fail("modeSchedule needs frameGenMode != NONE, frameGenModel FUSION and presentRateHz >= 2 x renderRateHz"); return 6;
    }
    *out = cfg;
    return 0;
}

uint32_t neon_benchmark_config_to_json(const NeonBenchmarkConfig* c, char* out, uint32_t outSize) {
    Writer w{ out, out ? outSize : 0 };
    w.put("{\n");
    for (uint32_t i = 0; i < kFieldCount; ++i) {
        const Field& f = kFields[i];
        w.put("  "); w.putStr(f.name); w.put(": ");
        switch (f.kind) {
        case NEON_FIELD_STRING: w.putStr(at<char>(c, f)); break;
        case NEON_FIELD_F32:    w.putf("%.9g", *at<float>(c, f)); break;
        case NEON_FIELD_U32:    w.putf("%.0f", static_cast<double>(*at<uint32_t>(c, f))); break;
        case NEON_FIELD_U64: { char b[32]; std::snprintf(b, sizeof b, "%llu", static_cast<unsigned long long>(*at<uint64_t>(c, f))); w.put(b); break; }
        case NEON_FIELD_ENUM: {
            uint32_t v = *at<uint32_t>(c, f);
            if (v < f.en->count) w.putStr(f.en->names[v]); else w.put("null");
            break;
        }
        }
        w.put(i + 1 < kFieldCount ? ",\n" : "\n");
    }
    w.put("}\n");
    w.finish();
    return w.len;
}

uint32_t neon_benchmark_mode_at(const NeonBenchmarkConfig* c, double jobSeconds) {
    uint32_t v = NEON_MODE_FG;
    if (c) scheduleAt(c->modeSchedule, true, c->scheduleRepeatSeconds, jobSeconds, v);
    return v;
}

uint32_t neon_benchmark_light_loop_at(const NeonBenchmarkConfig* c, double jobSeconds) {
    if (!c) return 0;
    uint32_t v = c->lightLoop;
    scheduleAt(c->lightLoopSchedule, false, c->scheduleRepeatSeconds, jobSeconds, v);
    return v;
}

uint32_t    neon_field_count(void) { return kFieldCount; }
const char* neon_field_name(uint32_t i) { return i < kFieldCount ? kFields[i].name : nullptr; }
uint32_t    neon_field_kind(uint32_t i) { return i < kFieldCount ? kFields[i].kind : 0u; }

double neon_field_get(const NeonBenchmarkConfig* c, uint32_t i) {
    if (!c || i >= kFieldCount) return 0.0;
    const Field& f = kFields[i];
    switch (f.kind) {
    case NEON_FIELD_F32:  return *at<float>(c, f);
    case NEON_FIELD_U32: case NEON_FIELD_ENUM: return *at<uint32_t>(c, f);
    case NEON_FIELD_U64:  return static_cast<double>(*at<uint64_t>(c, f));
    default: return 0.0;
    }
}

void neon_field_set(NeonBenchmarkConfig* c, uint32_t i, double v) {
    if (!c || i >= kFieldCount) return;
    const Field& f = kFields[i];
    switch (f.kind) {
    case NEON_FIELD_F32:  *at<float>(c, f) = static_cast<float>(v); break;
    case NEON_FIELD_U32:  *at<uint32_t>(c, f) = v < 0 ? 0u : static_cast<uint32_t>(v + 0.5); break;
    case NEON_FIELD_ENUM: { uint32_t e = v < 0 ? 0u : static_cast<uint32_t>(v + 0.5); if (e >= f.en->count) return;
                            *at<uint32_t>(c, f) = e; if (f.isPreset) applyPreset(c, f, e); break; }
    case NEON_FIELD_U64:  *at<uint64_t>(c, f) = v < 0 ? 0ull : static_cast<uint64_t>(v); break;
    default: break;
    }
}

uint32_t neon_field_enum_count(uint32_t i) { return (i < kFieldCount && kFields[i].en) ? kFields[i].en->count : 0u; }
const char* neon_field_enum_name(uint32_t i, uint32_t v) {
    if (i >= kFieldCount || !kFields[i].en || v >= kFields[i].en->count) return nullptr;
    return kFields[i].en->names[v];
}

} // extern "C"
