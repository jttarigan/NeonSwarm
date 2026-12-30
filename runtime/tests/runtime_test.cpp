// runtime_test.cpp — drives the shared runner with a fake 60 Hz frame loop on
// the host and checks the outputs match the iOS schema.
#include "neonrt/benchmark_runner.h"
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <sstream>
#include <string>

static int fails = 0;
#define CHECK(c, msg) do { if (!(c)) { ++fails; std::printf("  FAIL %s:%d: %s\n", __FILE__, __LINE__, msg); } } while (0)

int main(int argc, char** argv) {
    std::string root = argc > 1 ? argv[1] : "build/runtime_results";
    std::filesystem::remove_all(root);
    neonrt::PlatformHooks hooks;
    double clock = 1000.0;
    hooks.nowSeconds = [&] { return clock; };
    hooks.thermalState = [] { return 0; };
    hooks.memoryMB = [] { return 42.0f; };
    hooks.batteryLevel = [] { return -1.0f; };
    hooks.log = [](const std::string& s) { std::printf("  [runner] %s\n", s.c_str()); };
    hooks.deviceInfoJson = "{\"modelIdentifier\":\"host-test\",\"isSimulator\":true}";
    hooks.resultsRoot = root;

    neonrt::BenchmarkRunner runner(hooks, false);
    CHECK(runner.addJobJson("a", "{\"testId\":\"RT-A\",\"warmupSeconds\":1,\"durationSeconds\":2,\"enemyPreset\":\"S1\",\"particlePreset\":\"P1\"}"), "job a rejected");
    CHECK(runner.addJobJson("b", "{\"testId\":\"RT-B\",\"warmupSeconds\":0.5,\"durationSeconds\":1,\"renderRateHz\":30,\"presentRateHz\":60}"), "job b rejected");
    CHECK(runner.addJobJson("c", "{\"testId\":\"RT-C\",\"warmupSeconds\":0.5,\"durationSeconds\":1.5,\"renderRateHz\":30,\"presentRateHz\":60,"
                                 "\"frameGenMode\":\"NNAPI\",\"frameGenModel\":\"FUSION\",\"modeSchedule\":\"0:FG,0.5:N60,1:N30\",\"lightLoopSchedule\":\"0:0,1:64\"}"), "job c rejected");
    CHECK(!runner.addJobJson("bad", "{\"nope\":1}"), "bad job accepted");
    CHECK(runner.loadErrors().size() == 1, "load error not recorded");

    int frameId = 0;
    CHECK(runner.startNextJob(frameId), "no job started");
    int guard = 0;
    while (!runner.finished() && guard++ < 10000) {
        clock += 1.0 / 60.0;
        auto* s = runner.session();
        s->advance(clock);
        neonrt::FrameSample fs;
        fs.rendererFrameId = frameId;
        int divisor = std::max(1, (int)(runner.currentJob()->config.presentRateHz / runner.currentJob()->config.renderRateHz));
        fs.renderedScene = (frameId % divisor) == 0;
        fs.cpuEncodeMs = 0.5; fs.instanceCount = 123; fs.renderWidth = 1280; fs.renderHeight = 720;
        fs.renderRateHz = runner.currentJob()->config.renderRateHz; fs.presentRateHz = runner.currentJob()->config.presentRateHz;
        if (runner.currentJob()->config.frameGenMode != NEON_FRAMEGEN_NONE) fs.scheduleMode = (int)runner.scheduledMode();
        fs.lightLoop = (int)runner.scheduledLightLoop();
        if (frameId == 5 && runner.jobIndex() == 0) runner.noteInterruption("inactive");   // job A only; job B must stay clean
        runner.recordFrame(clock, fs);
        runner.reportGpuTime(frameId - 1, 1.25);
        ++frameId;
    }
    CHECK(runner.finished(), "runner did not finish");

    std::string dirA = runner.rootDir() + "/00-RT-A", dirB = runner.rootDir() + "/01-RT-B";
    CHECK(std::filesystem::exists(dirA + "/frames.csv") && std::filesystem::exists(dirA + "/summary.json") && std::filesystem::exists(dirA + "/config.json"), "job A outputs missing");
    CHECK(std::filesystem::exists(dirB + "/frames.csv"), "job B outputs missing");

    std::ifstream f(dirA + "/frames.csv"); std::string line; std::getline(f, line);
    CHECK(line == neonrt::FrameLog::csvHeader(), "csv header mismatch");
    const char* iosHeader = "frame,phase,wall_s,tick,sim_s,present_interval_ms,cpu_encode_ms,gpu_ms,rendered,sim_steps,long_frame,enemies,projectiles,particles,particles_ambient,particles_dropped,instances,player_x,player_y,kills,events,thermal_state,memory_mb,battery_current_ma,battery_voltage_mv,power_w,battery_temp_c,thermal_headroom,generated,fg_ms,presented_interval_ms,mode,light_loop";
    CHECK(std::strcmp(neonrt::FrameLog::csvHeader(), iosHeader) == 0, "csv header differs from the iOS FrameLog schema");
    int rows = 0, measure = 0, warm = 0; while (std::getline(f, line)) { ++rows; if (line.find(",measure,") != std::string::npos) ++measure; else ++warm; }
    // Lockstep: every draw advances exactly one tick, so the row after draw k carries tick k+1;
    // warm-up (ticks < 60) is 59 rows, measure runs from tick 60 to the freeze at tick 180 (122 rows).
    CHECK(rows == 181, "job A should have 181 frames (180 ticks + the freeze frame)");
    CHECK(measure == 122, "job A should have 122 measure frames");
    CHECK(warm == 59, "job A warmup should be 59 frames (rows with tick < 60)");
    { std::ifstream g(dirA + "/frames.csv"); std::string l; std::getline(g, l); int bad = 0, n = 0;
      while (std::getline(g, l)) { ++n; size_t c = 0; int col = 0; std::string v;
        for (size_t i = 0; i <= l.size(); ++i) { if (i == l.size() || l[i] == ',') { if (col == 9) v = l.substr(c, i - c); ++col; c = i + 1; } }
        if (v != "1" && v != "0") ++bad; if (v == "0" && n != 181) ++bad; }   // only the freeze frame (last row) steps 0
      CHECK(bad == 0, "lockstep: every row must have sim_steps == 1 except the freeze frame"); }

    std::stringstream ss; ss << std::ifstream(dirA + "/summary.json").rdbuf(); std::string sum = ss.str();
    CHECK(sum.find("\"eventHash\":\"") != std::string::npos, "summary missing eventHash");
    CHECK(sum.find("\"p99\"") != std::string::npos, "summary missing percentiles");
    for (const char* k : {"\"build\":", "\"stateStart\":", "\"stateEnd\":", "\"frameGenBackend\":", "\"hudEnabled\":", "\"presentedIntervalMs\":", "\"longPresentedFrames\":"})
        CHECK(sum.find(k) != std::string::npos, (std::string("summary missing key ") + k).c_str());
    CHECK(sum.find("\"finalTick\": 180") != std::string::npos, "summary finalTick should be 180");
    CHECK(sum.find("host-test") != std::string::npos, "device info not embedded");

    CHECK(sum.find("\"interruptions\": [{\"kind\":\"inactive\",\"wallS\":") != std::string::npos, "job A should list its interruption");
    std::stringstream sb; sb << std::ifstream(dirB + "/summary.json").rdbuf(); std::string sumB = sb.str();
    CHECK(sumB.find("\"renderedFrames\": 30") != std::string::npos || sumB.find("\"renderedFrames\": 31") != std::string::npos,
          "job B should have rendered about half of its ~61 measure frames");

    CHECK(sumB.find("\"interruptions\": [],") != std::string::npos, "job B must have an empty interruptions list (cleared per job)");

    // Job C (§7 schedules): mode + light_loop columns follow the simulation time (0.5 s steps = 30 ticks at 60 Hz).
    { std::ifstream g(runner.rootDir() + "/02-RT-C/frames.csv"); std::string l; std::getline(g, l);
      int fg = 0, n60 = 0, n30 = 0, k0 = 0, k64 = 0, other = 0;
      while (std::getline(g, l)) {
        std::vector<std::string> v; size_t c = 0;
        for (size_t i = 0; i <= l.size(); ++i) if (i == l.size() || l[i] == ',') { v.push_back(l.substr(c, i - c)); c = i + 1; }
        const std::string& m = v[v.size() - 2], & k = v.back();
        if (m == "FG") ++fg; else if (m == "N60") ++n60; else if (m == "N30") ++n30; else ++other;
        if (k == "0") ++k0; else if (k == "64") ++k64; else ++other;
      }
      char msg[160]; std::snprintf(msg, sizeof msg, "job C: FG %d N60 %d N30 %d, lightLoop 0: %d 64: %d, other %d", fg, n60, n30, k0, k64, other);
      CHECK(other == 0 && fg >= 29 && fg <= 31 && n60 >= 29 && n60 <= 31 && n30 >= 59 && k0 >= 59 && k0 <= 61 && k64 >= 59, msg); }
    { std::ifstream g(dirA + "/frames.csv"); std::string l; std::getline(g, l); std::getline(g, l);
      CHECK(l.size() > 3 && l.compare(l.size() - 3, 3, ",,0") == 0, ("job A: expected an empty mode and light_loop 0, got " + l).c_str()); }
    std::printf(fails ? "%d FAILURE(S)\n" : "ALL RUNTIME TESTS PASSED\n", fails);
    return fails ? 1 : 0;
}
