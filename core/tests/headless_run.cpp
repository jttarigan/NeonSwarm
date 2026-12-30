// headless_run.cpp — runs a benchmark configuration without rendering and prints
// per-second stats plus the final hashes. The same JSON files drive the app, so
// host and device runs of one config must agree on event_hash.
//
// Usage:
//   neon_headless [--config file.json] [--seed N] [--seconds N] [--print-config] [--hash-every TICKS]
// Note: host_ms_per_tick is CPU time on this machine, not a device metric.
#include "neon/neon_core.h"
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <fstream>
#include <sstream>

int main(int argc, char** argv) {
    NeonBenchmarkConfig bc; neon_benchmark_config_default(&bc);
    bool printConfig = false; float secondsOverride = -1.0f; bool haveSeedOverride = false; uint64_t seedOverride = 0;
    int hashEvery = 0;   // >0: print the state hash every N ticks (bisecting divergence between builds)

    for (int i = 1; i < argc; ++i) {
        if (!std::strcmp(argv[i], "--config") && i + 1 < argc) {
            std::ifstream f(argv[++i]);
            if (!f) { std::fprintf(stderr, "cannot open %s\n", argv[i]); return 2; }
            std::stringstream ss; ss << f.rdbuf();
            char err[256];
            int rc = neon_benchmark_config_from_json(ss.str().c_str(), &bc, err, sizeof err);
            if (rc != 0) { std::fprintf(stderr, "config error (%d): %s\n", rc, err); return 2; }
        } else if (!std::strcmp(argv[i], "--seed") && i + 1 < argc) { seedOverride = std::strtoull(argv[++i], nullptr, 10); haveSeedOverride = true; }
        else if (!std::strcmp(argv[i], "--seconds") && i + 1 < argc) { secondsOverride = std::strtof(argv[++i], nullptr); }
        else if (!std::strcmp(argv[i], "--print-config")) { printConfig = true; }
        else if (!std::strcmp(argv[i], "--hash-every") && i + 1 < argc) { hashEvery = std::atoi(argv[++i]); }
        else { std::fprintf(stderr, "unknown argument %s\n", argv[i]); return 2; }
    }
    if (haveSeedOverride) bc.sim.seed = seedOverride;
    if (secondsOverride >= 0) bc.durationSeconds = secondsOverride;
    if (printConfig) {
        std::string buf(neon_benchmark_config_to_json(&bc, nullptr, 0) + 1, '\0');
        neon_benchmark_config_to_json(&bc, &buf[0], (uint32_t)buf.size());
        std::fputs(buf.c_str(), stdout);
        return 0;
    }

    NeonWorld* w = neon_world_create(&bc.sim);
    int tps = (int)(1.0f / bc.sim.fixedDeltaTime + 0.5f);
    int totalSeconds = (int)(bc.warmupSeconds + bc.durationSeconds + 0.5f);
    std::printf("# core %s test_id=%s seed=%llu warmup=%.1f duration=%.1f\n", neon_core_version(), bc.testId,
                (unsigned long long)bc.sim.seed, bc.warmupSeconds, bc.durationSeconds);
    std::printf("second,phase,enemies_alive,spawned,kills,projectiles,particles,particles_ambient,dropped,hp,host_ms_per_tick\n");
    for (int s = 0; s < totalSeconds; ++s) {
        auto t0 = std::chrono::steady_clock::now();
        for (int t = 0; t < tps; ++t) {
            neon_world_step(w, NeonInput{});
            if (hashEvery > 0) {
                NeonStats st = neon_world_get_stats(w);
                if (st.tick % (uint64_t)hashEvery == 0)
                    std::printf("tick %llu state=%016llx event=%016llx px=%a py=%a enemies=%u particles=%u\n", (unsigned long long)st.tick,
                                (unsigned long long)neon_world_state_hash(w), (unsigned long long)neon_world_event_hash(w),
                                st.playerX, st.playerY, st.enemiesAlive, st.particlesAlive);
            }
        }
        auto t1 = std::chrono::steady_clock::now();
        double ms = std::chrono::duration<double, std::milli>(t1 - t0).count() / tps;
        NeonStats st = neon_world_get_stats(w);
        std::printf("%d,%s,%u,%u,%u,%u,%u,%u,%u,%.1f,%.4f\n", s + 1, (float)(s + 1) <= bc.warmupSeconds ? "warmup" : "measure",
                    st.enemiesAlive, st.enemiesSpawnedTotal, st.kills, st.projectilesAlive, st.particlesAlive, st.particlesAmbient,
                    st.particlesDropped, st.playerHp, ms);
    }
    std::printf("state_hash=%016llx event_hash=%016llx\n", (unsigned long long)neon_world_state_hash(w), (unsigned long long)neon_world_event_hash(w));
    neon_world_destroy(w);
    return 0;
}
