#include "fg_sweep.h"
#include "frame_interpolator.h"
#include "neonrt/fusion_core.h"
#include <algorithm>
#include <chrono>
#include <dirent.h>
#include <fstream>
#include <iterator>
#include <memory>
#include <sstream>
#include <vector>

namespace {
double nowMs() { return std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now().time_since_epoch()).count(); }
bool readFile(const std::string& p, std::string& out) {
    std::ifstream f(p, std::ios::binary); if (!f) return false;
    out.assign(std::istreambuf_iterator<char>(f), std::istreambuf_iterator<char>()); return true;
}
std::string esc(const std::string& s) { std::string o; for (char c : s) { if (c == '"' || c == '\\') o += '\\'; o += (c == '\n' ? ' ' : c); } return o; }
}

std::string runFgSweep(VkDevice device, VkPhysicalDevice phys, const std::string& dir, int preference, bool burst,
                       const std::function<void(const std::string&)>& log) {
    std::vector<std::string> names;
    if (DIR* d = opendir(dir.c_str())) {
        while (dirent* e = readdir(d)) {
            std::string n = e->d_name;
            if (n.size() > 5 && n.compare(n.size() - 5, 5, ".json") == 0 && n != "sweep.json") names.push_back(n.substr(0, n.size() - 5));
        }
        closedir(d);
    }
    std::sort(names.begin(), names.end());
    log("FG sweep: " + std::to_string(names.size()) + " cores in " + dir);
    std::ostringstream rows;
    bool first = true;
    for (const std::string& name : names) {
        std::string manifest, bin, err;
        std::ostringstream r;
        r << "{\"name\":\"" << esc(name) << "\"";
        auto model = std::make_shared<neonrt::FusionCoreModel>();
        if (!readFile(dir + "/" + name + ".json", manifest) || !readFile(dir + "/" + name + ".bin", bin)) err = "missing .json/.bin";
        else if (!model->load(manifest, std::vector<uint8_t>(bin.begin(), bin.end()), err)) {}
        if (err.empty()) {
            // The manifest's shapes are the core's (frame / fuse_down): build the NNAPI graph for exactly those.
            FrameInterpolator fi;
            double t0 = nowMs();
            if (!fi.init(device, phys, model->width, model->height, err, preference, burst, model)) {
                r << ",\"error\":\"" << esc(err.empty() ? fi.status() : err) << "\"";
            } else {
                double initMs = nowMs() - t0;
                double firstMs = fi.run(0, 0);
                for (int i = 0; i < 10; ++i) fi.run(0, 0);
                std::vector<double> ts;
                double tEnd = nowMs() + 10000;       // 100 runs, or fewer if they take > 10 s
                while (ts.size() < 100 && (ts.size() < 5 || nowMs() < tEnd)) { double ms = fi.run(0, 0); if (ms < 0) break; ts.push_back(ms); }
                std::sort(ts.begin(), ts.end());
                double mean = 0; for (double v : ts) mean += v; if (!ts.empty()) mean /= double(ts.size());
                char b[512];
                std::snprintf(b, sizeof b, ",\"core\":[%d,%d],\"block\":%d,\"gmac\":%.4f,\"initMs\":%.1f,\"firstMs\":%.3f,\"n\":%zu,\"p50\":%.3f,\"p95\":%.3f,\"min\":%.3f,\"mean\":%.3f,\"backend\":",
                              model->width, model->height, model->block, model->gmac(model->height, model->width), initMs, firstMs, ts.size(),
                              ts.empty() ? -1.0 : ts[ts.size() / 2], ts.empty() ? -1.0 : ts[std::min(ts.size() - 1, ts.size() * 95 / 100)],
                              ts.empty() ? -1.0 : ts[0], mean);
                r << b << fi.infoJson();
                log("FG sweep: " + name + " p50 " + (ts.empty() ? std::string("-") : std::to_string(ts[ts.size() / 2])) + " ms on " + fi.status());
            }
            fi.destroy();
        } else r << ",\"error\":\"" << esc(err) << "\"";
        r << "}";
        rows << (first ? "" : ",\n") << r.str();
        first = false;
    }
    std::string sweep;
    readFile(dir + "/sweep.json", sweep);
    std::ostringstream out;
    out << "{\"format\":\"neonswarm-fg-sweep-result-v1\",\"backend\":\"NNAPI\",\"preference\":" << preference << ",\"burst\":" << (burst ? "true" : "false")
        << ",\"note\":\"NNAPI execution wall time per core (ms), AHardwareBuffer tensors as in FrameInterpolator; init (graph build + compile) and the first run excluded from the stats\""
        << ",\"results\":[\n" << rows.str() << "\n]" << (sweep.empty() ? "" : ",\"sweep\":" + sweep) << "}\n";
    return out.str();
}
