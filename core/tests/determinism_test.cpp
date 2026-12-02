// determinism_test.cpp — host-side checks for the reproducibility contract.
// Build: `make test` in core/.
#include "neon/neon_core.h"
#include <cstdio>
#include <cstdlib>
#include <vector>
#include <cstring>
#include <algorithm>
#include <cmath>

static int g_failures = 0;
#define CHECK(cond, ...) do { if (!(cond)) { ++g_failures; std::printf("  FAIL %s:%d: ", __FILE__, __LINE__); std::printf(__VA_ARGS__); std::printf("\n"); } } while (0)

struct RunResult { std::vector<uint64_t> stateHashes; uint64_t eventHash; NeonStats stats; };

static RunResult run(const NeonConfig& cfg, int ticks, int sampleEvery = 60) {
    RunResult r{};
    NeonWorld* w = neon_world_create(&cfg);
    NeonInput idle{0.0f, 0.0f};
    for (int t = 0; t < ticks; ++t) {
        neon_world_step(w, idle);
        if ((t + 1) % sampleEvery == 0) r.stateHashes.push_back(neon_world_state_hash(w));
    }
    r.eventHash = neon_world_event_hash(w);
    r.stats = neon_world_get_stats(w);
    neon_world_destroy(w);
    return r;
}

int main() {
    const int kTicks = 60 * 45; // 45 simulated seconds
    NeonConfig base; neon_config_default(&base);
    base.autopilotMode = NEON_AUTOPILOT_WAYPOINTS;

    std::printf("neon core %s — determinism tests (%d ticks)\n", neon_core_version(), kTicks);

    // 1. Same config twice -> identical state at every sample and identical events.
    {
        RunResult a = run(base, kTicks), b = run(base, kTicks);
        CHECK(a.stateHashes == b.stateHashes, "state hash diverged between identical runs");
        CHECK(a.eventHash == b.eventHash, "event hash diverged between identical runs");
        CHECK(a.stats.kills == b.stats.kills, "kills differ: %u vs %u", a.stats.kills, b.stats.kills);
        CHECK(a.stats.kills > 0, "expected the auto-fire weapon to kill something (kills=%u)", a.stats.kills);
        CHECK(a.stats.enemiesSpawnedTotal > 20, "expected spawns (got %u)", a.stats.enemiesSpawnedTotal);
        std::printf("  run A: kills=%u spawned=%u alive=%u particles=%u hp=%.1f events=%u state=%016llx events=%016llx\n",
                    a.stats.kills, a.stats.enemiesSpawnedTotal, a.stats.enemiesAlive, a.stats.particlesAlive,
                    a.stats.playerHp, a.stats.eventCount, (unsigned long long)a.stateHashes.back(), (unsigned long long)a.eventHash);
    }
    // 2. Particle workload must not change gameplay events.
    {
        NeonConfig heavy = base; heavy.particlesPerEnemyDeath = 400; heavy.particlesPerImpact = 40; heavy.particleSpeedScale = 3.0f;
        NeonConfig none  = base; none.particlesPerEnemyDeath = 0; none.particlesPerImpact = 0; none.particlesPerMuzzle = 0;
        NeonConfig small = base; small.maxParticles = 64;
        RunResult a = run(base, kTicks), h = run(heavy, kTicks), n = run(none, kTicks), s = run(small, kTicks);
        CHECK(a.eventHash == h.eventHash, "heavy particle workload altered gameplay events");
        CHECK(a.eventHash == n.eventHash, "disabling particles altered gameplay events");
        CHECK(a.eventHash == s.eventHash, "particle cap altered gameplay events");
        CHECK(a.stateHashes != h.stateHashes, "state hash should reflect particle differences");
        CHECK(s.stats.particlesAlive <= 64, "particle cap exceeded: %u", s.stats.particlesAlive);
        CHECK(s.stats.particlesDropped > 0, "expected dropped particles with tiny cap");
        CHECK(n.stats.particlesAlive == 0 && n.stats.particlesSpawnedTotal == 0, "particles spawned with workload disabled");
    }
    // 3. Different seeds must diverge (sanity check that the seed is used).
    {
        NeonConfig other = base; other.seed = 999;
        RunResult a = run(base, kTicks), b = run(other, kTicks);
        CHECK(a.eventHash != b.eventHash, "different seeds produced identical events");
    }
    // 4. Reset reproduces a fresh world.
    {
        NeonWorld* w = neon_world_create(&base);
        NeonInput idle{};
        for (int t = 0; t < 600; ++t) neon_world_step(w, idle);
        uint64_t first = neon_world_state_hash(w);
        neon_world_reset(w, &base);
        for (int t = 0; t < 600; ++t) neon_world_step(w, idle);
        CHECK(first == neon_world_state_hash(w), "reset did not reproduce the initial run");
        neon_world_destroy(w);
    }
    // 5. Manual input path is deterministic and bounded by the arena.
    {
        NeonConfig manual = base; manual.autopilotMode = NEON_AUTOPILOT_OFF;
        NeonWorld* w = neon_world_create(&manual);
        for (int t = 0; t < 1200; ++t) neon_world_step(w, NeonInput{5.0f, 0.0f}); // over-length input is clamped
        NeonStats s = neon_world_get_stats(w);
        CHECK(s.playerX <= manual.arenaHalfWidth + 1e-4f, "player escaped arena: x=%f", s.playerX);
        CHECK(s.playerX > manual.arenaHalfWidth - 0.01f, "player did not reach arena edge: x=%f", s.playerX);
        neon_world_destroy(w);
    }
    // 6b. Instance ABI: 64-byte layout; velocity reconstructs the previous position
    //     exactly for linear movers (ambient particles have no drag).
    {
        CHECK(sizeof(NeonInstance) == 64, "NeonInstance is %zu bytes, renderer expects 64", sizeof(NeonInstance));
        NeonConfig amb = base; neon_config_apply_particle_preset(&amb, NEON_PARTICLES_P1);
        NeonWorld* w = neon_world_create(&amb);
        std::vector<NeonInstance> a(neon_world_instance_capacity(w)), b(a.size());
        uint32_t na = neon_world_fill_instances(w, a.data(), (uint32_t)a.size());
        neon_world_step(w, NeonInput{});
        uint32_t nb = neon_world_fill_instances(w, b.data(), (uint32_t)b.size());
        // Ambient particles keep their slot unless one expired; compare the first 100 that match by lifetime signature.
        int checked = 0, exact = 0;
        for (uint32_t i = 0; i < std::min(na, nb) && checked < 100; ++i) {
            if (a[i].objectClass != NEON_CLASS_PARTICLE || b[i].objectClass != NEON_CLASS_PARTICLE) continue;
            // Same particle only: swap-remove can move another one into the slot.
            if (std::fabs(b[i].age - a[i].age - amb.fixedDeltaTime) > 1e-6f) continue;
            if (b[i].r != a[i].r || b[i].g != a[i].g || b[i].vx != a[i].vx || b[i].vy != a[i].vy) continue;
            ++checked;
            float px = b[i].x - b[i].vx * amb.fixedDeltaTime, py = b[i].y - b[i].vy * amb.fixedDeltaTime;
            if (std::fabs(px - a[i].x) < 1e-5f && std::fabs(py - a[i].y) < 1e-5f) ++exact;
        }
        CHECK(checked > 50 && exact == checked, "velocity does not reconstruct previous position (%d/%d)", exact, checked);
        // `remaining` is the exact despawn countdown of a particle: a particle with remaining <= dt is gone after
        // the next tick, one with more is still there (count check: survivors + newly born = next population).
        int dying = 0, particlesA = 0, particlesB = 0, bornB = 0;
        for (uint32_t i = 0; i < na; ++i) if (a[i].objectClass == NEON_CLASS_PARTICLE) { ++particlesA; if (a[i].remaining <= amb.fixedDeltaTime) ++dying; CHECK(a[i].remaining > 0, "live particle with remaining %g", a[i].remaining); }
        for (uint32_t i = 0; i < nb; ++i) if (b[i].objectClass == NEON_CLASS_PARTICLE) { ++particlesB; if (b[i].age < amb.fixedDeltaTime) ++bornB; }
        CHECK(particlesA - dying == particlesB - bornB, "remaining does not predict despawns: %d - %d dying != %d - %d born", particlesA, dying, particlesB, bornB);
        for (uint32_t i = 0; i < nb; ++i) if (b[i].objectClass == NEON_CLASS_ENEMY || b[i].objectClass == NEON_CLASS_PLAYER)
            CHECK(b[i].remaining == NEON_REMAINING_UNKNOWN, "event-driven objects must report NEON_REMAINING_UNKNOWN");
        neon_world_destroy(w);
    }
    // 6. Instance fill respects capacity.
    {
        NeonWorld* w = neon_world_create(&base);
        for (int t = 0; t < 600; ++t) neon_world_step(w, NeonInput{});
        std::vector<NeonInstance> buf(neon_world_instance_capacity(w));
        uint32_t n = neon_world_fill_instances(w, buf.data(), (uint32_t)buf.size());
        uint32_t m = neon_world_fill_instances(w, buf.data(), 10);
        CHECK(n <= buf.size() && m == 10, "instance fill capacity violated (%u, %u)", n, m);
        neon_world_destroy(w);
    }

    // ---- Milestone 3: parametric workload -------------------------------------
    // 7. Ambient emitter holds its target from tick 0 (pre-warm) and in steady state.
    {
        NeonConfig amb = base; neon_config_apply_particle_preset(&amb, NEON_PARTICLES_P2);
        NeonWorld* w = neon_world_create(&amb);
        NeonStats s0 = neon_world_get_stats(w);
        CHECK(s0.particlesAmbient == 5000, "prewarm did not fill ambient target (got %u)", s0.particlesAmbient);
        uint32_t minSeen = 0xFFFFFFFFu, maxSeen = 0;
        for (int t = 0; t < 600; ++t) {
            neon_world_step(w, NeonInput{});
            NeonStats s = neon_world_get_stats(w);
            minSeen = std::min(minSeen, s.particlesAmbient); maxSeen = std::max(maxSeen, s.particlesAmbient);
        }
        CHECK(minSeen >= 4990 && maxSeen <= 5000, "ambient count drifted: min=%u max=%u", minSeen, maxSeen);
        CHECK(neon_world_get_stats(w).particlesAlive >= 5000, "ambient particles missing from total");
        neon_world_destroy(w);
    }
    // 8. Ambient workload and motion presets never change gameplay events.
    {
        NeonConfig p4 = base; neon_config_apply_particle_preset(&p4, NEON_PARTICLES_P4);
        NeonConfig fast = base; neon_config_apply_particle_preset(&fast, NEON_PARTICLES_P2); neon_config_apply_motion_preset(&fast, NEON_MOTION_EXTREME);
        RunResult a = run(base, 900), b = run(p4, 900), c = run(fast, 900);
        CHECK(a.eventHash == b.eventHash, "P4 ambient workload altered gameplay events");
        CHECK(a.eventHash == c.eventHash, "motion preset altered gameplay events");
        CHECK(b.stats.particlesAlive >= 20000, "P4 did not reach 20k particles (%u)", b.stats.particlesAlive);
    }
    // 9. Preset combinations are reproducible run-to-run.
    {
        const uint32_t enemyPresets[] = { NEON_ENEMIES_S1, NEON_ENEMIES_S3 };
        const uint32_t particlePresets[] = { NEON_PARTICLES_P1, NEON_PARTICLES_P3 };
        for (uint32_t e : enemyPresets) for (uint32_t pp : particlePresets) {
            NeonConfig c = base; c.playerInvulnerable = 1;
            neon_config_apply_enemy_preset(&c, e); neon_config_apply_particle_preset(&c, pp);
            RunResult a = run(c, 600), b = run(c, 600);
            CHECK(a.stateHashes == b.stateHashes && a.eventHash == b.eventHash, "preset S%u/P%u not reproducible", e, pp);
        }
    }
    // 10. S4 reaches its population with an invulnerable player; player never dies.
    {
        NeonConfig s4 = base; s4.playerInvulnerable = 1; neon_config_apply_enemy_preset(&s4, NEON_ENEMIES_S4);
        NeonWorld* w = neon_world_create(&s4);
        for (int t = 0; t < 60 * 20; ++t) neon_world_step(w, NeonInput{});
        NeonStats s = neon_world_get_stats(w);
        CHECK(s.enemiesAlive >= 900, "S4 population too low after 20 s: %u", s.enemiesAlive);
        CHECK(s.playerAlive == 1 && s.playerHp == s4.playerMaxHp, "invulnerable player lost HP (%.1f)", s.playerHp);
        neon_world_destroy(w);
    }
    // 11. Benchmark JSON: presets first, explicit overrides, enums by name, round trip, strictness.
    {
        NeonBenchmarkConfig c; char err[128];
        const char* json = "{ \"testId\": \"S2P2-FAST\", \"ambientParticleTarget\": 1234, \"particlePreset\": \"P2\","
                           " \"motionPreset\": \"FAST\", \"enemyPreset\": 2, \"seed\": 18446744073709551615, \"durationSeconds\": 30.5,"
                           " \"frameGenMode\": \"NONE\", \"autopilotMode\": \"WAYPOINTS\", \"renderRateHz\": 30, \"presentRateHz\": 60 }";
        int rc = neon_benchmark_config_from_json(json, &c, err, sizeof err);
        CHECK(rc == 0, "json parse failed (%d): %s", rc, err);
        CHECK(std::strcmp(c.testId, "S2P2-FAST") == 0, "testId wrong: %s", c.testId);
        CHECK(c.sim.ambientParticleTarget == 1234, "explicit field did not override preset (got %u)", c.sim.ambientParticleTarget);
        CHECK(c.sim.maxParticles >= 10000, "preset side effect missing (maxParticles=%u)", c.sim.maxParticles);
        CHECK(c.sim.particleSpeedScale == 2.0f && c.sim.maxAliveEnemies == 250, "motion/enemy presets not applied");
        CHECK(c.sim.seed == 18446744073709551615ull, "u64 seed lost precision");
        CHECK(c.durationSeconds == 30.5f && c.renderRateHz == 30, "scalar fields wrong");

        char out1[8192], out2[8192];
        uint32_t n1 = neon_benchmark_config_to_json(&c, out1, sizeof out1);
        CHECK(n1 > 0 && n1 < sizeof out1, "to_json size %u", n1);
        NeonBenchmarkConfig c2; rc = neon_benchmark_config_from_json(out1, &c2, err, sizeof err);
        CHECK(rc == 0, "round-trip parse failed: %s", err);
        neon_benchmark_config_to_json(&c2, out2, sizeof out2);
        CHECK(std::strcmp(out1, out2) == 0, "json round trip not stable");
        CHECK(std::memcmp(&c.sim, &c2.sim, sizeof(NeonConfig)) == 0, "sim config changed across round trip");

        CHECK(neon_benchmark_config_from_json("{ \"seedd\": 1 }", &c2, err, sizeof err) != 0, "unknown key accepted");
        CHECK(neon_benchmark_config_from_json("{ \"renderRateHz\": 45 }", &c2, err, sizeof err) != 0, "non-divisor render rate accepted");
        CHECK(neon_benchmark_config_from_json("{ \"motionPreset\": \"WARP\" }", &c2, err, sizeof err) != 0, "bad enum accepted");
        CHECK(neon_benchmark_config_from_json("{}", &c2, err, sizeof err) == 0, "empty object rejected: %s", err);

        // Reflection covers every field and can round-trip numeric values.
        uint32_t nf = neon_field_count();
        CHECK(nf > 40, "field table too small (%u)", nf);
        bool found = false;
        for (uint32_t i = 0; i < nf; ++i) if (std::strcmp(neon_field_name(i), "ambientParticleTarget") == 0) {
            found = true; neon_field_set(&c, i, 777); CHECK(c.sim.ambientParticleTarget == 777 && neon_field_get(&c, i) == 777.0, "reflection set/get failed");
        }
        CHECK(found, "ambientParticleTarget missing from field table");
    }

    // 12. Schedules (§7): piecewise-constant lookups, repeat, strict parsing, round trip.
    {
        NeonBenchmarkConfig c, c2; char err[160];
        const char* json = "{ \"frameGenMode\": \"NNAPI\", \"frameGenModel\": \"FUSION\", \"renderRateHz\": 30, \"presentRateHz\": 60, \"lightLoop\": 7,"
                           " \"modeSchedule\": \"0:FG,10:N60,15:N30\", \"lightLoopSchedule\": \"0:0,5:64,12.5:512\", \"scheduleRepeatSeconds\": 20 }";
        int rc = neon_benchmark_config_from_json(json, &c, err, sizeof err);
        CHECK(rc == 0, "schedule parse failed (%d): %s", rc, err);
        CHECK(neon_benchmark_mode_at(&c, 0) == NEON_MODE_FG && neon_benchmark_mode_at(&c, 9.99) == NEON_MODE_FG, "mode before 10 s");
        CHECK(neon_benchmark_mode_at(&c, 10) == NEON_MODE_N60 && neon_benchmark_mode_at(&c, 16) == NEON_MODE_N30, "mode steps");
        CHECK(neon_benchmark_mode_at(&c, 21) == NEON_MODE_FG && neon_benchmark_mode_at(&c, 31) == NEON_MODE_N60, "mode repeat");
        CHECK(neon_benchmark_light_loop_at(&c, 4) == 0 && neon_benchmark_light_loop_at(&c, 5) == 64 && neon_benchmark_light_loop_at(&c, 13) == 512, "lightLoop steps");
        CHECK(neon_benchmark_light_loop_at(&c, 25) == 64, "lightLoop repeat");
        char out[8192]; neon_benchmark_config_to_json(&c, out, sizeof out);
        rc = neon_benchmark_config_from_json(out, &c2, err, sizeof err);
        CHECK(rc == 0 && std::strcmp(c2.modeSchedule, c.modeSchedule) == 0 && c2.scheduleRepeatSeconds == 20.0f, "schedule round trip: %s", err);

        NeonBenchmarkConfig d; neon_benchmark_config_default(&d);
        CHECK(neon_benchmark_mode_at(&d, 50) == NEON_MODE_FG && neon_benchmark_light_loop_at(&d, 50) == d.lightLoop, "no schedule = config values");
        CHECK(neon_benchmark_config_from_json("{ \"lightLoopSchedule\": \"5:64\" }", &c2, err, sizeof err) != 0, "schedule not starting at 0 accepted");
        CHECK(neon_benchmark_config_from_json("{ \"lightLoopSchedule\": \"0:64,0:32\" }", &c2, err, sizeof err) != 0, "non-ascending schedule accepted");
        CHECK(neon_benchmark_config_from_json("{ \"lightLoopSchedule\": \"0:-1\" }", &c2, err, sizeof err) != 0, "negative lightLoop accepted");
        CHECK(neon_benchmark_config_from_json("{ \"lightLoopSchedule\": \"0:64,30:128\", \"scheduleRepeatSeconds\": 30 }", &c2, err, sizeof err) != 0, "repeat inside the schedule accepted");
        CHECK(neon_benchmark_config_from_json("{ \"modeSchedule\": \"0:FG,10:N60\" }", &c2, err, sizeof err) != 0, "modeSchedule without frame generation accepted");
        CHECK(neon_benchmark_config_from_json("{ \"frameGenMode\": \"NNAPI\", \"renderRateHz\": 30, \"presentRateHz\": 60, \"modeSchedule\": \"0:FG,10:N60\" }", &c2, err, sizeof err) != 0, "modeSchedule with BLEND accepted");
        CHECK(neon_benchmark_config_from_json("{ \"frameGenMode\": \"NNAPI\", \"frameGenModel\": \"FUSION\", \"renderRateHz\": 30, \"presentRateHz\": 60, \"modeSchedule\": \"0:FG,10:N90\" }", &c2, err, sizeof err) != 0, "bad mode accepted");
        CHECK(neon_benchmark_config_from_json("{ \"lightLoopSchedule\": \"0:1,1:2,2:3,3:4,4:5,5:6,6:7,7:8,8:9,9:10,10:11,11:12,12:13,13:14,14:15,15:16,16:17,17:18,18:19,19:20,20:21,21:22,22:23,23:24,24:25,25:26,26:27,27:28,28:29,29:30,30:31,31:32,32:33,33:34,34:35,35:36\" }", &c2, err, sizeof err) != 0, "overlong schedule accepted");
    }

    if (g_failures == 0) { std::printf("ALL TESTS PASSED\n"); return 0; }
    std::printf("%d FAILURE(S)\n", g_failures);
    return 1;
}
