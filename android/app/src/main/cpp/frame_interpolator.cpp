#include "frame_interpolator.h"
#include <android/log.h>
#include <chrono>
#include <cstring>
#include <vector>

#define LOGI(...) __android_log_print(ANDROID_LOG_INFO, "NeonSwarmFG", __VA_ARGS__)

namespace {
double nowMs() { return std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now().time_since_epoch()).count(); }

uint32_t addFp16Tensor(ANeuralNetworksModel* m, std::vector<uint32_t> dims, uint32_t& next) {
    ANeuralNetworksOperandType t{};
    t.type = ANEURALNETWORKS_TENSOR_FLOAT16; t.dimensionCount = uint32_t(dims.size()); t.dimensions = dims.data();
    ANeuralNetworksModel_addOperand(m, &t);
    return next++;
}
uint32_t addScalarI32(ANeuralNetworksModel* m, int32_t v, uint32_t& next) {
    ANeuralNetworksOperandType t{}; t.type = ANEURALNETWORKS_INT32;
    ANeuralNetworksModel_addOperand(m, &t);
    ANeuralNetworksModel_setOperandValue(m, next, &v, sizeof v);
    return next++;
}
} // namespace

// out = MUL(ADD(a, b), 0.5): elementwise, so the accelerator requirements are
// minimal and the latency is close to the pure buffer-I/O floor.
bool FrameInterpolator::buildBlendModel(std::string& err) {
    if (ANeuralNetworksModel_create(&model_) != ANEURALNETWORKS_NO_ERROR) { err = "model create"; return false; }
    uint32_t next = 0;
    const std::vector<uint32_t> frameDims = {1, uint32_t(H_), uint32_t(W_), 4};
    uint32_t inA = addFp16Tensor(model_, frameDims, next);
    uint32_t inB = addFp16Tensor(model_, frameDims, next);
    uint32_t half = addFp16Tensor(model_, {1}, next);
    ANeuralNetworksModel_setOperandValue(model_, half, half_, sizeof half_);
    uint32_t actAdd = addScalarI32(model_, ANEURALNETWORKS_FUSED_NONE, next);
    uint32_t sum = addFp16Tensor(model_, frameDims, next);
    uint32_t actMul = addScalarI32(model_, ANEURALNETWORKS_FUSED_NONE, next);
    uint32_t outT = addFp16Tensor(model_, frameDims, next);
    uint32_t addIns[] = {inA, inB, actAdd};
    if (ANeuralNetworksModel_addOperation(model_, ANEURALNETWORKS_ADD, 3, addIns, 1, &sum) != ANEURALNETWORKS_NO_ERROR) { err = "add op"; return false; }
    uint32_t mulIns[] = {sum, half, actMul};
    if (ANeuralNetworksModel_addOperation(model_, ANEURALNETWORKS_MUL, 3, mulIns, 1, &outT) != ANEURALNETWORKS_NO_ERROR) { err = "mul op"; return false; }
    uint32_t ins[] = {inA, inB};
    ANeuralNetworksModel_identifyInputsAndOutputs(model_, 2, ins, 1, &outT);
    if (ANeuralNetworksModel_finish(model_) != ANEURALNETWORKS_NO_ERROR) { err = "model finish"; return false; }
    opCount_ = 2;
    return true;
}

// The trained fusion core without its space-to-depth / depth-to-space ends (the renderer's fg_pack / fg_compose
// passes do those in CRD order; NNAPI's own ops are DCR). Per manifest conv: CONV_2D (implicit SAME/VALID padding,
// stride 1, fused ReLU or none); a residual layer adds ADD(conv, input). Weights stay owned by fusion_.
bool FrameInterpolator::buildFusionModel(std::string& err) {
    const neonrt::FusionCoreModel& m = *fusion_;
    if (ANeuralNetworksModel_create(&model_) != ANEURALNETWORKS_NO_ERROR) { err = "model create"; return false; }
    uint32_t next = 0;
    const uint32_t hb = uint32_t(H_ / m.block), wb = uint32_t(W_ / m.block);
    uint32_t input = addFp16Tensor(model_, {1, hb, wb, uint32_t(m.s2dChannels())}, next);
    uint32_t cur = input;
    opCount_ = 0;
    for (const auto& cv : m.convs) {
        uint32_t w = addFp16Tensor(model_, {uint32_t(cv.cout), uint32_t(cv.kh), uint32_t(cv.kw), uint32_t(cv.cin)}, next);
        if (ANeuralNetworksModel_setOperandValue(model_, w, cv.weight.data(), cv.weight.size() * 2) != ANEURALNETWORKS_NO_ERROR) { err = cv.name + " weights"; return false; }
        uint32_t b = addFp16Tensor(model_, {uint32_t(cv.cout)}, next);
        if (ANeuralNetworksModel_setOperandValue(model_, b, cv.bias.data(), cv.bias.size() * 2) != ANEURALNETWORKS_NO_ERROR) { err = cv.name + " bias"; return false; }
        uint32_t pad = addScalarI32(model_, cv.samePadding ? ANEURALNETWORKS_PADDING_SAME : ANEURALNETWORKS_PADDING_VALID, next);
        uint32_t sw = addScalarI32(model_, 1, next), sh = addScalarI32(model_, 1, next);
        uint32_t act = addScalarI32(model_, cv.relu ? ANEURALNETWORKS_FUSED_RELU : ANEURALNETWORKS_FUSED_NONE, next);
        uint32_t out = addFp16Tensor(model_, {1, hb, wb, uint32_t(cv.cout)}, next);
        uint32_t ins[] = {cur, w, b, pad, sw, sh, act};
        if (ANeuralNetworksModel_addOperation(model_, ANEURALNETWORKS_CONV_2D, 7, ins, 1, &out) != ANEURALNETWORKS_NO_ERROR) { err = "addOperation CONV_2D " + cv.name; return false; }
        ++opCount_;
        if (cv.residual) {
            uint32_t addAct = addScalarI32(model_, ANEURALNETWORKS_FUSED_NONE, next);
            uint32_t sum = addFp16Tensor(model_, {1, hb, wb, uint32_t(cv.cout)}, next);
            uint32_t addIns[] = {out, cur, addAct};
            if (ANeuralNetworksModel_addOperation(model_, ANEURALNETWORKS_ADD, 3, addIns, 1, &sum) != ANEURALNETWORKS_NO_ERROR) { err = "addOperation ADD " + cv.name; return false; }
            ++opCount_;
            out = sum;
        }
        cur = out;
    }
    ANeuralNetworksModel_identifyInputsAndOutputs(model_, 1, &input, 1, &cur);
    if (ANeuralNetworksModel_finish(model_) != ANEURALNETWORKS_NO_ERROR) { err = "model finish"; return false; }
    return true;
}

namespace {
const char* nnapiTypeName(int t) {
    switch (t) { case ANEURALNETWORKS_DEVICE_CPU: return "CPU"; case ANEURALNETWORKS_DEVICE_GPU: return "GPU";
                 case ANEURALNETWORKS_DEVICE_ACCELERATOR: return "ACCELERATOR"; case ANEURALNETWORKS_DEVICE_OTHER: return "OTHER"; default: return "UNKNOWN"; }
}
// A "router" is an NNAPI device that stands for a vendor's dispatcher rather than one accelerator: Qualcomm's `qti-default`
// reports ACCELERATOR but hands fp16 graphs to the GPU (Tab S7+, 2026-10-02: FUSION 97 ms per frame, qti-gpu-like), so a
// frame-generation run on it would be a GPU run labelled NPU. Skipped unless pinned by name (--es fgDevice).
bool nnapiRouter(const std::string& name) { return name.find("default") != std::string::npos; }
std::string jsonEscape(const std::string& s) { std::string o; for (char c : s) { if (c == '"' || c == '\\') o += '\\'; o += c; } return o; }
}

bool FrameInterpolator::pickDeviceAndCompile(std::string& err) {
    uint32_t count = 0;
    ANeuralNetworks_getDeviceCount(&count);
    ANeuralNetworksDevice* best = nullptr;
    std::string bestName; int bestType = 0; bool bestRouter = false;
    int bestScore = -1;
    std::string candidates;        // every NNAPI device with its support of this model (summary.json frameGenBackend.candidates)
    std::string routersSkipped;    // routers that would have run the whole model
    for (uint32_t i = 0; i < count; ++i) {
        ANeuralNetworksDevice* d = nullptr;
        ANeuralNetworks_getDevice(i, &d);
        int type = 0; ANeuralNetworksDevice_getType(d, &type);
        const char* name = nullptr; ANeuralNetworksDevice_getName(d, &name);
        const std::string n = name ? name : "";
        std::vector<uint8_t> sup(opCount_, 0);   // bool[] for NNAPI; vector<bool> has no data()
        uint32_t nSup = 0;
        const bool queried = ANeuralNetworksModel_getSupportedOperationsForDevices(model_, &d, 1, reinterpret_cast<bool*>(sup.data())) == ANEURALNETWORKS_NO_ERROR;
        if (queried) for (uint8_t v : sup) nSup += v ? 1u : 0u;
        const bool router = nnapiRouter(n);
        const bool pinned = !devicePin_.empty() && n.find(devicePin_) != std::string::npos;
        candidates += std::string(candidates.empty() ? "" : ",") + "{\"name\":\"" + jsonEscape(n) + "\",\"type\":\"" + nnapiTypeName(type) + "\",\"supportedOps\":" +
                      (queried ? std::to_string(nSup) : std::string("null")) + ",\"ops\":" + std::to_string(opCount_) + ",\"router\":" + (router ? "true" : "false") + "}";
        if (!queried) continue;
        if (nSup != opCount_) {
            LOGI("fg: %s (%s) supports %u/%u ops of the %s model — skipped (no CPU fallback allowed)", n.c_str(), nnapiTypeName(type), nSup, opCount_, fusion_ ? "fusion" : "blend");
            continue;
        }
        int score;
        if (!devicePin_.empty()) {
            if (!pinned) continue;                       // --es fgDevice <substring>: that device, whatever its type
            score = 10;
        } else {
            if (type != ANEURALNETWORKS_DEVICE_ACCELERATOR) continue;
            if (router) { routersSkipped += (routersSkipped.empty() ? "" : ", ") + n; continue; }
            // Same APU behind two front-ends on MediaTek; the spike measured on mtk-neuron.
            score = n.find("neuron") != std::string::npos ? 3 : n.find("mdla") != std::string::npos ? 2 : 1;
        }
        if (score > bestScore) { bestScore = score; best = d; bestName = n; bestType = type; bestRouter = router; }
    }
    candidates_ = "[" + candidates + "]";   // kept when no device fits: summary.json's unavailable frameGenBackend reports it too
    if (!best) {
        err = devicePin_.empty()
            ? std::string(fusion_ ? "no NNAPI accelerator supports every fp16 CONV_2D/ADD of the fusion model" : "no NNAPI accelerator supports ADD/MUL fp16")
              + (routersSkipped.empty() ? "" : " (router device(s) skipped: " + routersSkipped + " — they report ACCELERATOR but route fp16 to the GPU; --es fgDevice <name> forces one)")
            : "no NNAPI device matching fgDevice '" + devicePin_ + "' supports every op of the model";
        return false;
    }
    double t0 = nowMs();
    if (ANeuralNetworksCompilation_createForDevices(model_, &best, 1, &compilation_) != ANEURALNETWORKS_NO_ERROR) { err = "compilation create"; return false; }
    ANeuralNetworksCompilation_setPreference(compilation_, preference_);
    int rc = ANeuralNetworksCompilation_finish(compilation_);
    if (rc != ANEURALNETWORKS_NO_ERROR) {
        err = "compilation finish rc=" + std::to_string(rc);
        ANeuralNetworksCompilation_free(compilation_); compilation_ = nullptr;
        return false;
    }
    if (!useBurst_ || ANeuralNetworksBurst_create(compilation_, &burst_) != ANEURALNETWORKS_NO_ERROR) burst_ = nullptr;
    double compileMs = nowMs() - t0;
    char b[200];
    std::snprintf(b, sizeof b, "FG %s on %s [%s%s] (compile %.0f ms)", fusion_ ? "fusion" : "blend", bestName.c_str(), nnapiTypeName(bestType), bestRouter ? ", router" : "", compileMs);
    status_ = b;
    LOGI("%s", status_.c_str());
    const char* ver = nullptr; ANeuralNetworksDevice_getVersion(best, &ver);
    int64_t devLevel = -1; ANeuralNetworksDevice_getFeatureLevel(best, &devLevel);
    int64_t rtLevel = -1;
#if __ANDROID_API__ >= 31
    rtLevel = ANeuralNetworks_getRuntimeFeatureLevel();
#endif
    char model[256];
    if (fusion_) {
        const auto& m = *fusion_;
        std::snprintf(model, sizeof model, "fusion core: %zu CONV_2D (+%u ADD) fp16, NHWC [1,%d,%d,%d] -> [1,%d,%d,%d], %.2f GMAC; space-to-depth in fg_pack/fg_compose",
                      m.convs.size(), opCount_ - uint32_t(m.convs.size()), H_ / m.block, W_ / m.block, m.s2dChannels(), H_ / m.block, W_ / m.block, m.s2dOutChannels(), m.gmac(H_, W_));
    } else std::snprintf(model, sizeof model, "fp16 (a+b)*0.5, NHWC [1,%d,%d,4]", H_, W_);
    const std::string policy = devicePin_.empty() ? "ACCELERATOR devices that support every op, routers (*default*) excluded; neuron > mdla > other"
                                                  : "pinned by --es fgDevice '" + jsonEscape(devicePin_) + "'";
    char j[1024];
    std::snprintf(j, sizeof j,
        "{\"backend\":\"NNAPI\",\"available\":true,\"accelerator\":\"%s\",\"acceleratorType\":\"%s\",\"acceleratorRouter\":%s,\"acceleratorVersion\":\"%s\",\"acceleratorFeatureLevel\":%lld,"
        "\"runtimeFeatureLevel\":%lld,\"devicePolicy\":\"%s\",\"preference\":\"%s\",\"burst\":%s,\"compileMs\":%.1f,\"frameGenModel\":\"%s\",\"model\":\"%s\"}",
        jsonEscape(bestName).c_str(), nnapiTypeName(bestType), bestRouter ? "true" : "false", ver ? ver : "", (long long)devLevel, (long long)rtLevel,
        policy.c_str(),
        preference_ == ANEURALNETWORKS_PREFER_LOW_POWER ? "PREFER_LOW_POWER" : preference_ == ANEURALNETWORKS_PREFER_FAST_SINGLE_ANSWER ? "PREFER_FAST_SINGLE_ANSWER" : "PREFER_SUSTAINED_SPEED",
        burst_ ? "true" : "false", compileMs, fusion_ ? "FUSION" : "BLEND", model);
    infoJson_ = j;
    infoJson_.insert(infoJson_.size() - 1, ",\"candidates\":" + candidates_);   // every NNAPI device and how much of the model it takes
    return true;
}

bool FrameInterpolator::makeBuffer(uint32_t bytes, AHardwareBuffer** ahb, ANeuralNetworksMemory** mem, VkBuffer* buf, VkDeviceMemory* devMem, std::string& err) {
    AHardwareBuffer_Desc d{};
    d.width = bytes; d.height = 1; d.layers = 1;
    d.format = AHARDWAREBUFFER_FORMAT_BLOB;
    d.usage = AHARDWAREBUFFER_USAGE_GPU_DATA_BUFFER;
    if (AHardwareBuffer_allocate(&d, ahb) != 0) { err = "AHardwareBuffer_allocate"; return false; }
    if (ANeuralNetworksMemory_createFromAHardwareBuffer(*ahb, mem) != ANEURALNETWORKS_NO_ERROR) { err = "NNAPI memory from AHB"; return false; }

    VkExternalMemoryBufferCreateInfo ext{VK_STRUCTURE_TYPE_EXTERNAL_MEMORY_BUFFER_CREATE_INFO};
    ext.handleTypes = VK_EXTERNAL_MEMORY_HANDLE_TYPE_ANDROID_HARDWARE_BUFFER_BIT_ANDROID;
    VkBufferCreateInfo bi{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO}; bi.pNext = &ext;
    // FUSION's compute passes bind the buffers as storage buffers; BLEND keeps the transfer-only usage it was measured with.
    bi.size = bytes; bi.usage = VK_BUFFER_USAGE_TRANSFER_SRC_BIT | VK_BUFFER_USAGE_TRANSFER_DST_BIT | (fusion_ ? VK_BUFFER_USAGE_STORAGE_BUFFER_BIT : 0u);
    bi.sharingMode = VK_SHARING_MODE_EXCLUSIVE;
    if (vkCreateBuffer(device_, &bi, nullptr, buf) != VK_SUCCESS) { err = "fg vkCreateBuffer"; return false; }

    VkAndroidHardwareBufferPropertiesANDROID props{VK_STRUCTURE_TYPE_ANDROID_HARDWARE_BUFFER_PROPERTIES_ANDROID};
    if (getAhbProps_(device_, *ahb, &props) != VK_SUCCESS) { err = "vkGetAndroidHardwareBufferProperties"; return false; }
    uint32_t typeIndex = 0;
    for (uint32_t i = 0; i < 32; ++i) if (props.memoryTypeBits & (1u << i)) { typeIndex = i; break; }
    VkImportAndroidHardwareBufferInfoANDROID imp{VK_STRUCTURE_TYPE_IMPORT_ANDROID_HARDWARE_BUFFER_INFO_ANDROID};
    imp.buffer = *ahb;
    VkMemoryDedicatedAllocateInfo ded{VK_STRUCTURE_TYPE_MEMORY_DEDICATED_ALLOCATE_INFO}; ded.pNext = &imp; ded.buffer = *buf;
    VkMemoryAllocateInfo ai{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO}; ai.pNext = &ded;
    ai.allocationSize = props.allocationSize; ai.memoryTypeIndex = typeIndex;
    if (vkAllocateMemory(device_, &ai, nullptr, devMem) != VK_SUCCESS) { err = "fg import vkAllocateMemory"; return false; }
    if (vkBindBufferMemory(device_, *buf, *devMem, 0) != VK_SUCCESS) { err = "fg vkBindBufferMemory"; return false; }
    return true;
}

bool FrameInterpolator::init(VkDevice device, VkPhysicalDevice phys, int width, int height, std::string& err, int preference, bool useBurst,
                             std::shared_ptr<const neonrt::FusionCoreModel> fusion) {
    destroy();
    candidates_.clear();
    preference_ = preference; useBurst_ = useBurst;
    device_ = device; phys_ = phys; W_ = width; H_ = height; fusion_ = std::move(fusion);
    if (fusion_) {
        // The convolutions are resolution-independent: the graph is built for this size (W_ x H_ = the core's, i.e.
        // render size / fuse_down) from the same weights; the manifest's own size only has to tile into blocks.
        if (W_ % fusion_->block || H_ % fusion_->block) {
            err = "core size " + std::to_string(W_) + "x" + std::to_string(H_) + " not divisible by the space-to-depth block " + std::to_string(fusion_->block);
            status_ = "FG unavailable: " + err; LOGI("%s", status_.c_str()); fusion_.reset(); return false;
        }
        inBytes_ = uint32_t(W_) * uint32_t(H_) * uint32_t(fusion_->cin) * 2u;
        outBytes_ = uint32_t(W_) * uint32_t(H_) * uint32_t(fusion_->outChannels) * 2u;
    } else inBytes_ = outBytes_ = frameBytes();
    getAhbProps_ = reinterpret_cast<PFN_vkGetAndroidHardwareBufferPropertiesANDROID>(
        vkGetDeviceProcAddr(device_, "vkGetAndroidHardwareBufferPropertiesANDROID"));
    if (!getAhbProps_) {
        err = "vkGetAndroidHardwareBufferPropertiesANDROID unavailable";
        status_ = "FG unavailable: " + err;
        LOGI("%s", status_.c_str());
        return false;
    }
    LOGI("fg init (%s): %dx%d, %u input / %u output bytes", fusion_ ? "fusion" : "blend", W_, H_, inBytes_, outBytes_);
    if (!(fusion_ ? buildFusionModel(err) : buildBlendModel(err))
        || !makeBuffer(inBytes_, &inAhb_[0], &inMem_[0], &inVk_[0], &inVkMem_[0], err)
        || (!fusion_ && !makeBuffer(inBytes_, &inAhb_[1], &inMem_[1], &inVk_[1], &inVkMem_[1], err))
        || !makeBuffer(outBytes_, &outAhb_, &outMem_, &outVk_, &outVkMem_, err)
        || !pickDeviceAndCompile(err)) {
        status_ = "FG unavailable: " + err;
        LOGI("%s", status_.c_str());
        destroy();
        return false;
    }
    return true;
}

double FrameInterpolator::run(int slotA, int slotB) {
    if (!compilation_) return -1;
    ANeuralNetworksExecution* ex = nullptr;
    if (ANeuralNetworksExecution_create(compilation_, &ex) != ANEURALNETWORKS_NO_ERROR) return -1;
    if (fusion_) {
        ANeuralNetworksExecution_setInputFromMemory(ex, 0, nullptr, inMem_[0], 0, inBytes_);
    } else {
        ANeuralNetworksExecution_setInputFromMemory(ex, 0, nullptr, inMem_[slotA & 1], 0, inBytes_);
        ANeuralNetworksExecution_setInputFromMemory(ex, 1, nullptr, inMem_[slotB & 1], 0, inBytes_);
    }
    ANeuralNetworksExecution_setOutputFromMemory(ex, 0, nullptr, outMem_, 0, outBytes_);
    double t0 = nowMs();
    int rc = burst_ ? ANeuralNetworksExecution_burstCompute(ex, burst_) : ANeuralNetworksExecution_compute(ex);
    double ms = nowMs() - t0;
    ANeuralNetworksExecution_free(ex);
    return rc == ANEURALNETWORKS_NO_ERROR ? ms : -1;
}

void FrameInterpolator::destroy() {
    if (burst_) { ANeuralNetworksBurst_free(burst_); burst_ = nullptr; }
    if (compilation_) { ANeuralNetworksCompilation_free(compilation_); compilation_ = nullptr; }
    if (model_) { ANeuralNetworksModel_free(model_); model_ = nullptr; }
    for (int i = 0; i < 3; ++i) {
        VkBuffer& buf = i < 2 ? inVk_[i] : outVk_;
        VkDeviceMemory& mem = i < 2 ? inVkMem_[i] : outVkMem_;
        ANeuralNetworksMemory*& nnMem = i < 2 ? inMem_[i] : outMem_;
        AHardwareBuffer*& ahb = i < 2 ? inAhb_[i] : outAhb_;
        if (buf) { vkDestroyBuffer(device_, buf, nullptr); buf = VK_NULL_HANDLE; }
        if (mem) { vkFreeMemory(device_, mem, nullptr); mem = VK_NULL_HANDLE; }
        if (nnMem) { ANeuralNetworksMemory_free(nnMem); nnMem = nullptr; }
        if (ahb) { AHardwareBuffer_release(ahb); ahb = nullptr; }
    }
    fusion_.reset(); opCount_ = 0; inBytes_ = outBytes_ = 0;
}
