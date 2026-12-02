#include "npu_probe.h"
#include <android/NeuralNetworks.h>
#include <android/hardware_buffer.h>
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <string>
#include <vector>

namespace {

double nowMs() { return std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now().time_since_epoch()).count(); }

// IEEE half conversion (round-to-nearest) — enough for weights/inputs.
uint16_t f2h(float f) {
    uint32_t x; std::memcpy(&x, &f, 4);
    uint32_t sign = (x >> 16) & 0x8000; int32_t exp = int32_t((x >> 23) & 0xFF) - 127 + 15; uint32_t mant = x & 0x7FFFFF;
    if (exp <= 0) return uint16_t(sign);
    if (exp >= 31) return uint16_t(sign | 0x7C00);
    return uint16_t(sign | (uint32_t(exp) << 10) | (mant >> 13));
}

struct Net {
    // input [1,H,W,Cin] (two RGBA frames stacked → Cin = 8), `layers` 3x3 convs, output [1,H,W,4].
    // fp16 by default; `quant` = TENSOR_QUANT8_ASYMM activations/weights with INT32 bias (the int8 NPU path).
    int H, W, Cin = 8, Cmid, Cout = 4, layers = 3;
    bool quant = false;
    std::vector<std::vector<uint16_t>> weights, biases;   // kept alive: NNAPI references buffers > 128 bytes
    std::vector<std::vector<uint8_t>> qweights; std::vector<std::vector<int32_t>> qbiases;
    ANeuralNetworksModel* model = nullptr;
    int bytesPerElem() const { return quant ? 1 : 2; }
    uint32_t inputBytes() const { return uint32_t(H) * W * Cin * bytesPerElem(); }
    uint32_t outputBytes() const { return uint32_t(H) * W * Cout * bytesPerElem(); }
    double gmacs() const {
        double m = 0; int cin = Cin;
        for (int l = 0; l < layers; ++l) { int cout = (l == layers - 1) ? Cout : Cmid; m += 9.0 * cin * cout; cin = cout; }
        return double(H) * W * m / 1e9;
    }
};

uint32_t addQuantTensor(ANeuralNetworksModel* m, std::vector<uint32_t> dims, float scale, int32_t zp, uint32_t& next, int32_t type = ANEURALNETWORKS_TENSOR_QUANT8_ASYMM) {
    ANeuralNetworksOperandType t{}; t.type = type; t.dimensionCount = uint32_t(dims.size()); t.dimensions = dims.data(); t.scale = scale; t.zeroPoint = zp;
    ANeuralNetworksModel_addOperand(m, &t); return next++;
}

uint32_t addTensor(ANeuralNetworksModel* m, std::vector<uint32_t> dims, uint32_t& next, int32_t type = ANEURALNETWORKS_TENSOR_FLOAT16) {
    ANeuralNetworksOperandType t{}; t.type = type; t.dimensionCount = uint32_t(dims.size()); t.dimensions = dims.data();
    ANeuralNetworksModel_addOperand(m, &t); return next++;
}
uint32_t addScalarI32(ANeuralNetworksModel* m, int32_t v, uint32_t& next) {
    ANeuralNetworksOperandType t{}; t.type = ANEURALNETWORKS_INT32;
    ANeuralNetworksModel_addOperand(m, &t); ANeuralNetworksModel_setOperandValue(m, next, &v, sizeof v); return next++;
}

bool buildNet(Net& n, std::string& err) {
    if (ANeuralNetworksModel_create(&n.model) != ANEURALNETWORKS_NO_ERROR) { err = "model create"; return false; }
    uint32_t next = 0;
    const float inScale0 = 1.0f / 255.0f, actScale = 1.0f / 64.0f;    // quant: input 0..1, activations 0..4
    uint32_t input = n.quant ? addQuantTensor(n.model, {1, uint32_t(n.H), uint32_t(n.W), uint32_t(n.Cin)}, inScale0, 0, next)
                             : addTensor(n.model, {1, uint32_t(n.H), uint32_t(n.W), uint32_t(n.Cin)}, next);
    uint32_t cur = input; int cin = n.Cin; float curScale = inScale0;
    uint32_t seed = 12345;
    for (int layer = 0; layer < n.layers; ++layer) {
        bool last = layer == n.layers - 1;
        int cout = last ? n.Cout : n.Cmid;
        float scale = std::sqrt(2.0f / float(9 * cin));     // He-ish weight magnitude, deterministic pseudo-random
        uint32_t wOp, bOp;
        if (n.quant) {
            float wScale = scale / 127.0f;                     // symmetric around zero point 128
            std::vector<uint8_t> w(size_t(cout) * 9 * cin); std::vector<int32_t> b((size_t)cout, 0);
            for (auto& v : w) { seed = seed * 1664525u + 1013904223u; v = uint8_t(128 + int((((seed >> 8) / 16777216.0f) - 0.5f) * 254.0f)); }
            n.qweights.push_back(std::move(w)); n.qbiases.push_back(std::move(b));
            wOp = addQuantTensor(n.model, {uint32_t(cout), 3, 3, uint32_t(cin)}, wScale, 128, next);
            ANeuralNetworksModel_setOperandValue(n.model, wOp, n.qweights.back().data(), n.qweights.back().size());
            bOp = addQuantTensor(n.model, {uint32_t(cout)}, curScale * wScale, 0, next, ANEURALNETWORKS_TENSOR_INT32);
            ANeuralNetworksModel_setOperandValue(n.model, bOp, n.qbiases.back().data(), n.qbiases.back().size() * 4);
        } else {
            std::vector<uint16_t> w(size_t(cout) * 9 * cin), b((size_t)cout, uint16_t(0));
            for (auto& v : w) { seed = seed * 1664525u + 1013904223u; v = f2h(((seed >> 8) / 16777216.0f - 0.5f) * 2.0f * scale); }
            n.weights.push_back(std::move(w)); n.biases.push_back(std::move(b));
            wOp = addTensor(n.model, {uint32_t(cout), 3, 3, uint32_t(cin)}, next);
            ANeuralNetworksModel_setOperandValue(n.model, wOp, n.weights.back().data(), n.weights.back().size() * 2);
            bOp = addTensor(n.model, {uint32_t(cout)}, next);
            ANeuralNetworksModel_setOperandValue(n.model, bOp, n.biases.back().data(), n.biases.back().size() * 2);
        }
        uint32_t padL = addScalarI32(n.model, 1, next), padR = addScalarI32(n.model, 1, next), padT = addScalarI32(n.model, 1, next), padB = addScalarI32(n.model, 1, next);
        uint32_t sW = addScalarI32(n.model, 1, next), sH = addScalarI32(n.model, 1, next);
        uint32_t act = addScalarI32(n.model, !last ? ANEURALNETWORKS_FUSED_RELU : ANEURALNETWORKS_FUSED_NONE, next);
        uint32_t out = n.quant ? addQuantTensor(n.model, {1, uint32_t(n.H), uint32_t(n.W), uint32_t(cout)}, actScale, last ? 128 : 0, next)
                               : addTensor(n.model, {1, uint32_t(n.H), uint32_t(n.W), uint32_t(cout)}, next);
        uint32_t ins[] = { cur, wOp, bOp, padL, padR, padT, padB, sW, sH, act };
        if (ANeuralNetworksModel_addOperation(n.model, ANEURALNETWORKS_CONV_2D, 10, ins, 1, &out) != ANEURALNETWORKS_NO_ERROR) { err = "addOperation conv" + std::to_string(layer); return false; }
        cur = out; cin = cout; curScale = actScale;
    }
    ANeuralNetworksModel_identifyInputsAndOutputs(n.model, 1, &input, 1, &cur);
    if (!n.quant) ANeuralNetworksModel_relaxComputationFloat32toFloat16(n.model, true);
    if (ANeuralNetworksModel_finish(n.model) != ANEURALNETWORKS_NO_ERROR) { err = "model finish"; return false; }
    return true;
}

struct DeviceResult {
    std::string name, version; int type = 0; int64_t featureLevel = 0;
    bool allOpsSupported = false; std::string error;
    double compileMs = -1, minMs = -1, medianMs = -1, p90Ms = -1, meanMs = -1; int runs = 0;
};

const char* typeName(int t) {
    switch (t) { case ANEURALNETWORKS_DEVICE_CPU: return "CPU"; case ANEURALNETWORKS_DEVICE_GPU: return "GPU";
                 case ANEURALNETWORKS_DEVICE_ACCELERATOR: return "ACCELERATOR"; case ANEURALNETWORKS_DEVICE_OTHER: return "OTHER"; default: return "UNKNOWN"; }
}

struct RunOpts { bool ahb = false; bool burst = false; };

DeviceResult runOnDevice(Net& n, ANeuralNetworksDevice* dev, int iterations, RunOpts opts) {
    DeviceResult r;
    const char* name = nullptr; ANeuralNetworksDevice_getName(dev, &name); r.name = name ? name : "?";
    const char* ver = nullptr; ANeuralNetworksDevice_getVersion(dev, &ver); r.version = ver ? ver : "?";
    ANeuralNetworksDevice_getType(dev, &r.type);
    ANeuralNetworksDevice_getFeatureLevel(dev, &r.featureLevel);

    bool supported[8] = {false};
    if (ANeuralNetworksModel_getSupportedOperationsForDevices(n.model, &dev, 1, supported) != ANEURALNETWORKS_NO_ERROR) { r.error = "getSupportedOperations failed"; return r; }
    r.allOpsSupported = true; for (int i = 0; i < n.layers; ++i) r.allOpsSupported = r.allOpsSupported && supported[i];
    if (!r.allOpsSupported) { r.error = "device does not support all ops (no fallback allowed)"; return r; }

    ANeuralNetworksCompilation* comp = nullptr;
    double t0 = nowMs();
    // createForDevices = this device only; the runtime must not fall back to the CPU.
    if (ANeuralNetworksCompilation_createForDevices(n.model, &dev, 1, &comp) != ANEURALNETWORKS_NO_ERROR) { r.error = "compilation create"; return r; }
    ANeuralNetworksCompilation_setPreference(comp, ANEURALNETWORKS_PREFER_SUSTAINED_SPEED);
    int rc = ANeuralNetworksCompilation_finish(comp);
    r.compileMs = nowMs() - t0;
    if (rc != ANEURALNETWORKS_NO_ERROR) { r.error = "compilation finish rc=" + std::to_string(rc); ANeuralNetworksCompilation_free(comp); return r; }

    // Input/output storage: plain CPU vectors (copied by the runtime) or AHardwareBuffer blobs
    // wrapped as ANeuralNetworksMemory (the zero-copy path a GPU→NPU pipeline would use).
    std::vector<uint8_t> input(n.inputBytes()), output(n.outputBytes());
    { uint32_t s = 7; for (auto& v : input) { s = s * 1664525u + 1013904223u; v = uint8_t(s >> 24); } }
    AHardwareBuffer* inBuf = nullptr; AHardwareBuffer* outBuf = nullptr;
    ANeuralNetworksMemory* inMem = nullptr; ANeuralNetworksMemory* outMem = nullptr;
    if (opts.ahb) {
        auto makeBlob = [](uint32_t bytes, AHardwareBuffer** buf, ANeuralNetworksMemory** mem) -> bool {
            AHardwareBuffer_Desc d{}; d.width = bytes; d.height = 1; d.layers = 1; d.format = AHARDWAREBUFFER_FORMAT_BLOB;
            d.usage = AHARDWAREBUFFER_USAGE_CPU_READ_OFTEN | AHARDWAREBUFFER_USAGE_CPU_WRITE_OFTEN | AHARDWAREBUFFER_USAGE_GPU_DATA_BUFFER;
            if (AHardwareBuffer_allocate(&d, buf) != 0) return false;
            return ANeuralNetworksMemory_createFromAHardwareBuffer(*buf, mem) == ANEURALNETWORKS_NO_ERROR;
        };
        if (!makeBlob(n.inputBytes(), &inBuf, &inMem) || !makeBlob(n.outputBytes(), &outBuf, &outMem)) { r.error = "AHardwareBuffer/NNAPI memory setup failed"; ANeuralNetworksCompilation_free(comp); return r; }
        void* p = nullptr;
        if (AHardwareBuffer_lock(inBuf, AHARDWAREBUFFER_USAGE_CPU_WRITE_OFTEN, -1, nullptr, &p) == 0) { std::memcpy(p, input.data(), input.size()); AHardwareBuffer_unlock(inBuf, nullptr); }
    }
    ANeuralNetworksBurst* burst = nullptr;
    if (opts.burst && ANeuralNetworksBurst_create(comp, &burst) != ANEURALNETWORKS_NO_ERROR) burst = nullptr;

    std::vector<double> times;
    for (int i = 0; i < iterations + 5; ++i) {
        ANeuralNetworksExecution* ex = nullptr;
        if (ANeuralNetworksExecution_create(comp, &ex) != ANEURALNETWORKS_NO_ERROR) { r.error = "execution create"; break; }
        if (opts.ahb) {
            ANeuralNetworksExecution_setInputFromMemory(ex, 0, nullptr, inMem, 0, n.inputBytes());
            ANeuralNetworksExecution_setOutputFromMemory(ex, 0, nullptr, outMem, 0, n.outputBytes());
        } else {
            ANeuralNetworksExecution_setInput(ex, 0, nullptr, input.data(), n.inputBytes());
            ANeuralNetworksExecution_setOutput(ex, 0, nullptr, output.data(), n.outputBytes());
        }
        double a = nowMs();
        int erc = burst ? ANeuralNetworksExecution_burstCompute(ex, burst) : ANeuralNetworksExecution_compute(ex);
        double b = nowMs();
        ANeuralNetworksExecution_free(ex);
        if (erc != ANEURALNETWORKS_NO_ERROR) { r.error = "compute rc=" + std::to_string(erc); break; }
        if (i >= 5) times.push_back(b - a);   // 5 warm-up runs discarded
    }
    if (burst) ANeuralNetworksBurst_free(burst);
    if (inMem) ANeuralNetworksMemory_free(inMem);
    if (outMem) ANeuralNetworksMemory_free(outMem);
    if (inBuf) AHardwareBuffer_release(inBuf);
    if (outBuf) AHardwareBuffer_release(outBuf);
    ANeuralNetworksCompilation_free(comp);
    if (!times.empty()) {
        std::sort(times.begin(), times.end());
        r.runs = int(times.size()); r.minMs = times.front(); r.medianMs = times[times.size() / 2]; r.p90Ms = times[size_t(times.size() * 0.9)];
        double sum = 0; for (double t : times) sum += t; r.meanMs = sum / double(times.size());
    }
    return r;
}

std::string jsonStr(const std::string& s) { std::string o = "\""; for (char c : s) { if (c == '"' || c == '\\') o += '\\'; o += c; } return o + "\""; }

} // namespace

std::string nnapiDevicesJson() {
    uint32_t count = 0;
    ANeuralNetworks_getDeviceCount(&count);
    std::string j = "[";
    for (uint32_t i = 0; i < count; ++i) {
        ANeuralNetworksDevice* d = nullptr;
        if (ANeuralNetworks_getDevice(i, &d) != ANEURALNETWORKS_NO_ERROR || !d) continue;
        const char* name = nullptr; ANeuralNetworksDevice_getName(d, &name);
        const char* ver = nullptr; ANeuralNetworksDevice_getVersion(d, &ver);
        int type = 0; ANeuralNetworksDevice_getType(d, &type);
        int64_t level = 0; ANeuralNetworksDevice_getFeatureLevel(d, &level);
        if (j.size() > 1) j += ",";
        j += "{\"name\":" + jsonStr(name ? name : "?") + ",\"type\":\"" + typeName(type) + "\",\"version\":" + jsonStr(ver ? ver : "?") +
             ",\"featureLevel\":" + std::to_string((long long)level) + "}";
    }
    return j + "]";
}

std::string runNpuProbe(const std::function<void(const std::string&)>& log) {
    uint32_t deviceCount = 0;
    ANeuralNetworks_getDeviceCount(&deviceCount);
    std::vector<ANeuralNetworksDevice*> devices(deviceCount);
    for (uint32_t i = 0; i < deviceCount; ++i) ANeuralNetworks_getDevice(i, &devices[i]);
    log("npu probe: " + std::to_string(deviceCount) + " NNAPI devices");   // runtime feature level API needs minSdk 31

    struct Cfg { int H, W, Cmid, layers; bool quant; RunOpts opts; bool includeCpu; const char* label; };
    const Cfg cfgs[] = {
        {1280, 720, 16, 3, false, {false, false}, true,  "720x1280 c16 fp16 copy"},
        {1280, 720, 16, 3, false, {true,  true }, false, "720x1280 c16 fp16 ahb+burst"},
        {1280, 720, 16, 1, false, {true,  true }, false, "720x1280 io-floor 1conv fp16 ahb+burst"},
        {1280, 720, 16, 3, true,  {true,  true }, false, "720x1280 c16 q8 ahb+burst"},
        {1280, 720, 32, 3, true,  {true,  true }, false, "720x1280 c32 q8 ahb+burst"},
        {640,  360, 16, 3, false, {true,  true }, false, "360x640 c16 fp16 ahb+burst"},
        {640,  360, 16, 3, true,  {true,  true }, false, "360x640 c16 q8 ahb+burst"},
        {640,  360, 32, 3, true,  {true,  true }, false, "360x640 c32 q8 ahb+burst"},
    };

    std::string j = "{\n  \"nnapi_device_count\": " + std::to_string(deviceCount) + ",\n";
    j += "  \"model\": \"conv3x3 stack (8→Cmid…→4) NHWC, random constant weights; fp16 (relaxed) or QUANT8_ASYMM with INT32 bias\",\n";
    j += "  \"method\": \"ANeuralNetworksCompilation_createForDevices (single device, no CPU fallback), PREFER_SUSTAINED_SPEED, 5 warm-up + 30 timed executions; 'copy' = CPU-side buffers, 'ahb' = AHardwareBuffer-backed ANeuralNetworksMemory, 'burst' = ANeuralNetworksBurst\",\n";
    j += "  \"configs\": [\n";
    bool firstCfg = true;
    for (const Cfg& c : cfgs) {
        Net n; n.H = c.H; n.W = c.W; n.Cmid = c.Cmid; n.layers = c.layers; n.quant = c.quant;
        std::string err;
        if (!buildNet(n, err)) { log(std::string("npu probe: build failed: ") + err); continue; }
        if (!firstCfg) j += ",\n"; firstCfg = false;
        char hdr[256]; std::snprintf(hdr, sizeof hdr, "    {\"label\": \"%s\", \"input_bytes\": %u, \"gmac_per_inference\": %.3f, \"devices\": [\n", c.label, n.inputBytes(), n.gmacs()); j += hdr;
        bool firstDev = true;
        for (auto* d : devices) {
            { int t = 0; ANeuralNetworksDevice_getType(d, &t); if (t == ANEURALNETWORKS_DEVICE_CPU && !c.includeCpu) continue; }
            DeviceResult r = runOnDevice(n, d, 30, c.opts);
            char line[512];
            std::snprintf(line, sizeof line, "      {\"name\": %s, \"type\": \"%s\", \"version\": %s, \"feature_level\": %lld, \"all_ops_supported\": %s, \"compile_ms\": %.1f, \"runs\": %d, \"min_ms\": %.2f, \"median_ms\": %.2f, \"p90_ms\": %.2f, \"mean_ms\": %.2f, \"error\": %s}",
                          jsonStr(r.name).c_str(), typeName(r.type), jsonStr(r.version).c_str(), (long long)r.featureLevel, r.allOpsSupported ? "true" : "false",
                          r.compileMs, r.runs, r.minMs, r.medianMs, r.p90Ms, r.meanMs, jsonStr(r.error).c_str());
            if (!firstDev) j += ",\n"; firstDev = false; j += line;
            char msg[256]; std::snprintf(msg, sizeof msg, "npu probe: %s on %s (%s): median %.2f ms, min %.2f ms, compile %.0f ms %s", c.label, r.name.c_str(), typeName(r.type), r.medianMs, r.minMs, r.compileMs, r.error.c_str());
            log(msg);
        }
        j += "\n    ]}";
        ANeuralNetworksModel_free(n.model);
    }
    j += "\n  ]\n}\n";
    return j;
}
