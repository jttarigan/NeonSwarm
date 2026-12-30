// neon_core.h — public C ABI for the Neon Swarm simulation core.
//
// The core is platform-independent C++ exposed through this plain-C interface so
// it can be consumed from Swift (iOS/macOS), Kotlin/JNI (Android) and host-side
// test tools without any engine dependency.
//
// Determinism contract: given identical NeonConfig, identical input sequence and
// the same binary, neon_world_step() produces identical state (see
// neon_world_state_hash / neon_world_event_hash). Gameplay never reads wall-clock
// time or unseeded random sources.
#ifndef NEON_CORE_H
#define NEON_CORE_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define NEON_CORE_VERSION_STRING "0.2.0"

// Shape ids understood by the renderer (see Shaders.metal).
enum NeonShape {
    NEON_SHAPE_CIRCLE   = 0, // outline style
    NEON_SHAPE_SQUARE   = 1, // outline style
    NEON_SHAPE_TRIANGLE = 2, // outline style, apex points along +rotation
    NEON_SHAPE_DIAMOND  = 3, // outline style
    NEON_SHAPE_GLOW     = 4, // soft additive dot (particles)
    NEON_SHAPE_STREAK   = 5  // capsule along +rotation (sparks / projectiles)
};

enum NeonAutopilotMode {
    NEON_AUTOPILOT_OFF       = 0, // use NeonInput supplied by the host
    NEON_AUTOPILOT_WAYPOINTS = 1  // deterministic seeded waypoint loop
};

// Workload presets (see config_presets.cpp for the numbers). They only write
// fields of NeonConfig; explicit fields in a benchmark file override them.
enum NeonParticlePreset { NEON_PARTICLES_P0 = 0, NEON_PARTICLES_P1, NEON_PARTICLES_P2, NEON_PARTICLES_P3, NEON_PARTICLES_P4, NEON_PARTICLES_PRESET_COUNT };
enum NeonMotionPreset   { NEON_MOTION_SLOW = 0, NEON_MOTION_MEDIUM, NEON_MOTION_FAST, NEON_MOTION_EXTREME, NEON_MOTION_PRESET_COUNT };
enum NeonEnemyPreset    { NEON_ENEMIES_S0 = 0, NEON_ENEMIES_S1, NEON_ENEMIES_S2, NEON_ENEMIES_S3, NEON_ENEMIES_S4, NEON_ENEMIES_PRESET_COUNT };
#define NEON_PRESET_NONE 0xFFFFFFFFu

// Frame-generation backends. NONE re-presents the last rendered frame on
// in-between present slots; NNAPI synthesises it on the Android NPU (v1: trivial
// two-frame blend). METALFX/COREML are reserved for the iOS backends.
enum NeonFrameGenMode { NEON_FRAMEGEN_NONE = 0, NEON_FRAMEGEN_METALFX = 1, NEON_FRAMEGEN_COREML = 2, NEON_FRAMEGEN_NNAPI = 3 };
// What the frame generator runs: BLEND = the v1 two-frame average (NNAPI only; pipeline/energy baseline),
// FUSION = the trained sim-aware interpolator (training/ → models/fg/: engine-mv warp + NPU fusion core).
enum NeonFrameGenModel { NEON_FGMODEL_BLEND = 0, NEON_FGMODEL_FUSION = 1 };
// How a generated frame's work is scheduled (NNAPI and COREML backends, divisor 2 only). SERIAL = the render slot runs
// scene → FG passes → wait → NPU → compose and presents the generated frame, the real one on the next slot (every older
// config). ASYNC = the render slot presents the PREVIOUS real frame and hands the pair to the NPU without waiting; the
// in-between slot composes and presents the generated frame — the NPU overlaps the slot boundary, at one more present
// period of latency. ASYNC2 (2026-10-13, "deeper pipelining"): the render slot presents the generated frame of the
// PREVIOUS pair and packs the new one without waiting; the in-between slot presents the previous real frame, waits for
// the NPU and composes — the generated frame is presented two slots after its pack, so the NPU has up to two present
// periods minus the render slot's GPU time (the Poco's E3 render slot alone takes ~23 ms, over one period), at one
// more period of latency than ASYNC.
enum NeonFrameGenPipeline { NEON_FGPIPE_SERIAL = 0, NEON_FGPIPE_ASYNC = 1, NEON_FGPIPE_ASYNC2 = 2 };
// Display mode of a frame-generation job at a moment of its modeSchedule (§7 policy runs): FG = the configured frame
// generation; N60 = render every present slot with FG paused (model kept loaded); N30 = render at renderRateHz with FG
// paused (the re-present control).
enum NeonScheduleMode { NEON_MODE_FG = 0, NEON_MODE_N60 = 1, NEON_MODE_N30 = 2 };
// Render-cost presets (heavy scenes, 2026-10-02): real effects that make native rendering cost what a shipped mobile
// game's does, so 30 Hz + frame generation can be compared with native 60 where it matters. Renderer-only: the
// simulation, the event hash and the aux targets are unchanged. E0 = off (every older config). E4 (2026-10-13) extends the
// axis past E3, which still holds native 60 Hz on the iPhone 12 (15.0 ms) and the Poco (14.2-14.9 ms): more and larger lights.
enum NeonEffectsPreset  { NEON_EFFECTS_E0 = 0, NEON_EFFECTS_E1, NEON_EFFECTS_E2, NEON_EFFECTS_E3, NEON_EFFECTS_E4, NEON_EFFECTS_PRESET_COUNT };

// All tunables live here. Keep this POD and versioned; benchmark configs are
// serialized from it.
typedef struct NeonConfig {
    uint64_t seed;
    float    fixedDeltaTime;        // seconds per simulation tick (default 1/60)

    // Arena (axis-aligned rectangle centred on the origin, world units)
    float arenaHalfWidth;
    float arenaHalfHeight;

    // Pool capacities (fixed at reset; no allocations during stepping)
    uint32_t maxEnemies;
    uint32_t maxProjectiles;
    uint32_t maxParticles;          // hard cap on simultaneously active particles

    // Enemy spawning
    float    spawnIntervalStart;    // seconds between spawns at t = 0
    float    spawnIntervalMin;      // floor reached after spawnRampSeconds
    float    spawnRampSeconds;
    uint32_t maxAliveEnemies;       // spawner pauses at this population
    float    spawnRadiusMin;        // spawn ring around the player
    float    spawnRadiusMax;
    uint32_t spawnCount;            // enemies per spawn event

    // Player
    float playerMoveSpeed;
    float playerMaxHp;
    float playerRadius;
    float playerInvulnerableSeconds;
    uint32_t playerInvulnerable;    // 1 = never takes damage (benchmark runs)

    // Weapon A — rapid projectile (auto-fire at nearest enemy)
    float    weaponFireInterval;
    float    weaponProjectileSpeed;
    float    weaponDamage;
    float    weaponProjectileLifetime;
    float    weaponRange;
    uint32_t weaponPierce;          // number of extra enemies a projectile may pass through

    // Particle workload (purely visual; must not influence gameplay)
    uint32_t particlesPerEnemyDeath;
    uint32_t particlesPerImpact;
    uint32_t particlesPerMuzzle;
    float    particleSpeedScale;    // motion presets scale every particle source
    float    particleLifetimeScale;
    float    particleSizeScale;

    // Sustained ("ambient") particle workload: the emitter keeps the active
    // count at ambientParticleTarget regardless of gameplay, so density is a
    // controlled variable. Particles drift in straight lines (no drag) inside a
    // box around the player. Own RNG stream; never touches gameplay.
    uint32_t ambientParticleTarget; // 0 = off
    float    ambientSpeedMin;
    float    ambientSpeedMax;
    float    ambientLifetimeMin;
    float    ambientLifetimeMax;
    float    ambientSizeMin;
    float    ambientSizeMax;
    float    ambientSpawnHalfWidth; // spawn box around the player (world units)
    float    ambientSpawnHalfHeight;
    uint32_t ambientStreakPercent;  // share of streak-shaped particles (rest are glow dots)

    // Control / research
    uint32_t autopilotMode;         // NeonAutopilotMode
    uint32_t recordEvents;          // 1 = maintain event hash + counters
} NeonConfig;

typedef struct NeonInput {
    float moveX;                    // desired movement, magnitude <= 1
    float moveY;
} NeonInput;

// Object classes written to the auxiliary (research) render target.
enum NeonObjectClass {
    NEON_CLASS_BACKGROUND = 0,
    NEON_CLASS_PARTICLE   = 1,
    NEON_CLASS_PROJECTILE = 2,
    NEON_CLASS_ENEMY      = 3,
    NEON_CLASS_PLAYER     = 4
};

// One renderable quad. Layout is mirrored in Shaders.metal (packed, 64 bytes).
typedef struct NeonInstance {
    float    x, y;                  // world position (end of tick)
    float    size;                  // half-extent of the shape in world units
    float    rotation;              // radians
    float    r, g, b;               // emissive colour
    float    intensity;             // brightness multiplier (0..n)
    uint32_t shape;                 // NeonShape
    float    vx, vy;                // velocity applied during this tick (world units / s);
                                    // x - vx*dt is the previous-tick position for linear movers
    float    age;                   // seconds since the object was spawned
    uint32_t objectClass;           // NeonObjectClass
    float    remaining;             // seconds until the object expires by lifetime: exact for particles, an upper
                                    // bound for projectiles (a hit ends them earlier), NEON_REMAINING_UNKNOWN for
                                    // enemies and the player, whose end is a gameplay event nobody can know ahead
    uint32_t pad1, pad2;
} NeonInstance;

#define NEON_REMAINING_UNKNOWN (-1.0f)

typedef struct NeonCamera {
    float x, y;                     // world-space centre
} NeonCamera;

typedef struct NeonStats {
    uint64_t tick;
    float    time;                  // simulated seconds
    float    playerHp;
    float    playerX, playerY;
    uint32_t playerAlive;
    uint32_t playerLevel;
    uint32_t playerXp;
    uint32_t kills;
    uint32_t enemiesAlive;
    uint32_t enemiesSpawnedTotal;
    uint32_t projectilesAlive;
    uint32_t particlesAlive;        // all sources (ambient + bursts)
    uint32_t particlesAmbient;      // subset spawned by the ambient emitter
    uint32_t particlesSpawnedTotal;
    uint32_t particlesDropped;      // requested but rejected because the pool was full
    uint32_t eventCount;
} NeonStats;

typedef struct NeonWorld NeonWorld;

// Fills *out with the default (Milestone-1) configuration.
void        neon_config_default(NeonConfig* out);

NeonWorld*  neon_world_create(const NeonConfig* cfg);
void        neon_world_destroy(NeonWorld* world);
// Re-initialises the world from cfg (pools are re-sized if capacities changed).
void        neon_world_reset(NeonWorld* world, const NeonConfig* cfg);

// Advances the simulation by exactly one fixed tick. `input` is ignored when
// the autopilot is enabled.
void        neon_world_step(NeonWorld* world, NeonInput input);

// Writes renderable instances (back to front) into `out`, returns count.
// Upper bound for `capacity` is neon_world_instance_capacity().
uint32_t    neon_world_fill_instances(const NeonWorld* world, NeonInstance* out, uint32_t capacity);
uint32_t    neon_world_instance_capacity(const NeonWorld* world);

NeonStats   neon_world_get_stats(const NeonWorld* world);
NeonCamera  neon_world_get_camera(const NeonWorld* world);
NeonConfig  neon_world_get_config(const NeonWorld* world);

// Hash of the full simulation state (gameplay + particles). Two runs with the
// same config/input must match tick for tick.
uint64_t    neon_world_state_hash(const NeonWorld* world);
// Hash of gameplay events only (spawns, hits, deaths, shots, damage). Must be
// independent of the particle workload settings.
uint64_t    neon_world_event_hash(const NeonWorld* world);

const char* neon_core_version(void);
/* Compile-time facts about the core library actually linked into this binary, as a JSON object:
   {"compiler","optimized","fastMath","ndebug","fmaContracted","gitSha","gitBranch","gitDirty","buildTimeUtc"}.
   fmaContracted is a runtime canary (true if a*b+c was fused, i.e. -ffp-contract=off was not honoured);
   the git/build-time fields come from -DNEON_GIT_SHA=... etc. (empty / null when not passed). */
const char* neon_core_build_info(void);

// ---------------------------------------------------------------------------
// Presets & benchmark configuration
// ---------------------------------------------------------------------------
void neon_config_apply_particle_preset(NeonConfig* cfg, uint32_t preset);
void neon_config_apply_motion_preset(NeonConfig* cfg, uint32_t preset);
void neon_config_apply_enemy_preset(NeonConfig* cfg, uint32_t preset);
struct NeonBenchmarkConfig;
void neon_config_apply_effects_preset(struct NeonBenchmarkConfig* cfg, uint32_t preset);

// One benchmark run, fully described. Serialised as a flat JSON object whose
// keys are the field names below plus every NeonConfig field name.
typedef struct NeonBenchmarkConfig {
    char       testId[64];
    NeonConfig sim;
    uint32_t   particlePreset;      // NeonParticlePreset or NEON_PRESET_NONE (applied before explicit sim fields)
    uint32_t   motionPreset;        // NeonMotionPreset  or NEON_PRESET_NONE
    uint32_t   enemyPreset;         // NeonEnemyPreset   or NEON_PRESET_NONE
    float      warmupSeconds;
    float      durationSeconds;
    uint32_t   renderWidth;         // 0 = derive from display
    uint32_t   renderHeight;        // 0 = derive from display
    uint32_t   renderRateHz;        // rendered frames per second (must divide presentRateHz)
    uint32_t   presentRateHz;       // display refresh target
    uint32_t   frameGenMode;        // NeonFrameGenMode: NNAPI (Android) and COREML (iOS) are implemented
    uint32_t   frameGenModel;       // NeonFrameGenModel (default BLEND; COREML supports FUSION only)
    uint32_t   frameGenPipeline;    // NeonFrameGenPipeline (default SERIAL)
    uint32_t   captureFrames;       // reserved for ground-truth capture (Milestone 8)
    // Render cost (renderer-only; defaults = off, so older configs keep their meaning):
    uint32_t   renderNative;        // 1 = offscreen at the display's native pixels (rounded down to a multiple of 16); overrides renderWidth/Height
    uint32_t   effectsPreset;       // NeonEffectsPreset or NEON_PRESET_NONE (applied before the explicit fields below)
    uint32_t   bloomLevels;         // HDR bloom pyramid depth (dual-filter down/up chain); 0 = off
    float      bloomIntensity;      // bloom added to the HDR frame
    float      bloomThreshold;      // HDR luminance where bloom starts (soft knee)
    uint32_t   lightCount;          // dynamic point lights (the first N render instances) lighting the arena floor; 0 = off
    float      lightRadius;         // light radius = instance size × this (world units)
    float      lightIntensity;      // light colour = instance colour × intensity × this
    uint32_t   lightLoop;           // per-pixel light loop: the lit floor also evaluates the first N lights analytically
                                    // (brute force, no culling: ALU ∝ pixels × N, which tile memory can't hide); 0 = off
    // Schedules (§7 policy traces; "" = off, so older configs keep their meaning): piecewise constant over the time since
    // the job started (warm-up included), "<seconds>:<value>[,<seconds>:<value>…]", ascending, the first at 0.
    char       modeSchedule[128];       // values FG | N60 | N30 (NeonScheduleMode); needs frameGenMode != NONE, FUSION and presentRateHz >= 2 × renderRateHz
    char       lightLoopSchedule[128];  // lightLoop values over time (replaces lightLoop while set)
    float      scheduleRepeatSeconds;   // both schedules restart every this many seconds; 0 = the last value holds
} NeonBenchmarkConfig;

void neon_benchmark_config_default(NeonBenchmarkConfig* out);
// Schedule lookups at `jobSeconds` since the job started (validated by the parser): the NeonScheduleMode (NEON_MODE_FG
// without a modeSchedule) and the lightLoop (cfg->lightLoop without a lightLoopSchedule).
uint32_t neon_benchmark_mode_at(const NeonBenchmarkConfig* cfg, double jobSeconds);
uint32_t neon_benchmark_light_loop_at(const NeonBenchmarkConfig* cfg, double jobSeconds);
// Parses a flat JSON object. Preset keys are applied first, then explicit
// fields. Enum-valued keys accept names ("P2", "FAST", "S3", "NONE", "WAYPOINTS")
// or numbers. Returns 0 on success, otherwise writes a message to errBuf.
int      neon_benchmark_config_from_json(const char* json, NeonBenchmarkConfig* out, char* errBuf, uint32_t errBufSize);
// Writes JSON into out (NUL-terminated if it fits). Returns the required length
// excluding the terminator, so a too-small buffer can be detected.
uint32_t neon_benchmark_config_to_json(const NeonBenchmarkConfig* cfg, char* out, uint32_t outSize);

// Field reflection (drives the Research UI and generic tooling).
enum NeonFieldKind { NEON_FIELD_F32 = 0, NEON_FIELD_U32 = 1, NEON_FIELD_U64 = 2, NEON_FIELD_STRING = 3, NEON_FIELD_ENUM = 4 };
uint32_t    neon_field_count(void);
const char* neon_field_name(uint32_t index);
uint32_t    neon_field_kind(uint32_t index);
// Numeric access (not for NEON_FIELD_STRING). Enums are read/written as numbers.
double      neon_field_get(const NeonBenchmarkConfig* cfg, uint32_t index);
void        neon_field_set(NeonBenchmarkConfig* cfg, uint32_t index, double value);
// For ENUM fields: number of named values and the name of each (NULL if out of range).
uint32_t    neon_field_enum_count(uint32_t index);
const char* neon_field_enum_name(uint32_t index, uint32_t value);

#ifdef __cplusplus
} // extern "C"
#endif

#endif // NEON_CORE_H
