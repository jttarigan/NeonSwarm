// fusion_core_test.cpp — loads the deployed frame-interpolator export (models/fg) and checks the fp32 reference
// executor against the numpy replay written by training/nsfg/export.py (fusion_core_testvec.bin). This pins the
// manifest reader, the weight layout [out,kh,kw,in], padding, residuals and the CRD space-to-depth order that the
// Android shaders and the NNAPI graph builder rely on.
//   build/fusion_core_test [model_dir]      (default ../models/fg)
#include "neonrt/fusion_core.h"
#include <cmath>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>

static int g_fail = 0;
#define CHECK(c, ...) do { if (!(c)) { std::printf("FAIL %s:%d: ", __FILE__, __LINE__); std::printf(__VA_ARGS__); std::printf("\n"); ++g_fail; } } while (0)

static bool readFile(const std::string& p, std::vector<uint8_t>& out) {
    std::ifstream f(p, std::ios::binary); if (!f) return false;
    out.assign(std::istreambuf_iterator<char>(f), {}); return true;
}

int main(int argc, char** argv) {
    std::string dir = argc > 1 ? argv[1] : "../models/fg";
    // fp16 conversions: every finite half survives a round trip; rounding is to nearest even.
    for (uint32_t h = 0; h < 0x10000; ++h) {
        if ((h & 0x7C00) == 0x7C00) continue;
        uint16_t back = neonrt::floatToHalf(neonrt::halfToFloat(uint16_t(h)));
        if (back != h) { CHECK(false, "half round trip 0x%04x → 0x%04x", h, back); break; }
    }
    CHECK(neonrt::floatToHalf(1.0f + 1.0f / 2048.0f) == 0x3C00, "tie must round to even");
    CHECK(neonrt::floatToHalf(65520.0f) == 0x7C00 && neonrt::floatToHalf(65504.0f) == 0x7BFF, "overflow boundary");

    std::vector<uint8_t> json, blob, tv;
    CHECK(readFile(dir + "/fusion_core.json", json) && readFile(dir + "/fusion_core.bin", blob) && readFile(dir + "/fusion_core_testvec.bin", tv),
          "cannot read %s/fusion_core.{json,bin,_testvec.bin}", dir.c_str());
    if (g_fail) return 1;
    neonrt::FusionCoreModel m; std::string err;
    CHECK(m.load(std::string(json.begin(), json.end()), blob, err), "load: %s", err.c_str());
    if (g_fail) return 1;
    std::string why;
    CHECK(m.runtimeSupported(why), "runtimeSupported: %s", why.c_str());
    std::printf("model %dx%d cin %d block %d convs %zu → %d out, %.2f GMAC, born window %.1f, planes %zu\n",
                m.width, m.height, m.cin, m.block, m.convs.size(), m.outChannels, m.gmac(m.height, m.width), m.contract.bornWindow, m.contract.planes.size());

    CHECK(tv.size() > 20 && std::memcmp(tv.data(), "NSFGTV01", 8) == 0, "test vector header");
    uint32_t hdr[3]; std::memcpy(hdr, tv.data() + 8, 12);
    const int C = int(hdr[0]), H = int(hdr[1]), W = int(hdr[2]);
    CHECK(C == m.cin, "test vector has %d channels, model %d", C, m.cin);
    const size_t nx = size_t(C) * H * W, ny = size_t(4) * H * W;
    CHECK(tv.size() == 20 + 4 * (nx + ny), "test vector size");
    if (g_fail) return 1;
    std::vector<float> x(nx), yRef(ny), y(ny);
    std::memcpy(x.data(), tv.data() + 20, nx * 4); std::memcpy(yRef.data(), tv.data() + 20 + nx * 4, ny * 4);
    m.reference(x.data(), H, W, y.data());
    double maxDiff = 0, maxAbs = 0;
    for (size_t i = 0; i < ny; ++i) { maxDiff = std::fmax(maxDiff, std::fabs(double(y[i]) - yRef[i])); maxAbs = std::fmax(maxAbs, std::fabs(double(yRef[i]))); }
    std::printf("reference vs numpy replay: max |diff| %.3g (max |y| %.3g) on [1,%d,%d,%d]\n", maxDiff, maxAbs, C, H, W);
    CHECK(maxDiff < 1e-4, "reference executor disagrees with the export's numpy replay (%.3g)", maxDiff);

    // The DCR order NNAPI uses must NOT reproduce the result: guards against a silently symmetric test.
    {
        std::vector<float> xd(nx);
        const int b = m.block;
        for (int c = 0; c < C; ++c) for (int yy = 0; yy < H; ++yy) for (int xx = 0; xx < W; ++xx) {
            // Permute pixels inside each block so a CRD reader sees what a DCR writer would have produced.
            int dy = yy % b, dx = xx % b, k = dy * b + dx, crd = c * b * b + k, dcrC = crd % C, dcrK = crd / C;
            xd[(size_t(dcrC) * H + (yy / b) * b + dcrK / b) * W + (xx / b) * b + dcrK % b] = x[(size_t(c) * H + yy) * W + xx];
        }
        std::vector<float> yd(ny); m.reference(xd.data(), H, W, yd.data());
        double d = 0; for (size_t i = 0; i < ny; ++i) d = std::fmax(d, std::fabs(double(yd[i]) - yRef[i]));
        CHECK(d > 1e-2, "channel-order permutation did not change the output (test would not catch a DCR/CRD mix-up)");
    }
    if (g_fail == 0) { std::printf("FUSION CORE TESTS PASSED\n"); return 0; }
    std::printf("%d FAILURE(S)\n", g_fail);
    return 1;
}
