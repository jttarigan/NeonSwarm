// frame_interpolator.h — NNAPI frame-generation backend (NEON_FRAMEGEN_NNAPI).
// Two models share the slot (NeonBenchmarkConfig.frameGenModel):
//  - BLEND (v1): out = (a + b) * 0.5 in fp16 NHWC [1,H,W,4] on the two rendered frames. Validates the
//    Vulkan → AHardwareBuffer → NPU → Vulkan hand-off and the fg_ms column; the energy baseline.
//  - FUSION: the trained interpolator's convolutions (neonrt::FusionCoreModel from models/fg): CONV_2D + ADD on the
//    space-to-depth tensor the renderer's fg_pack pass writes, input [1,H/b,W/b,cin*b*b], output [1,H/b,W/b,4*b*b],
//    fp16. The warp and the final recombination run in the renderer's compute passes.
// All buffers are AHardwareBuffer BLOBs wrapped as ANeuralNetworksMemory and imported into Vulkan as VkBuffers, so
// a rendered frame reaches the NPU without a CPU copy (the copy path costs ~22 ms at 720×1280 —
// docs/spike-npu-poco-2026-09-01.md). Compiled with createForDevices for a single device that supports EVERY op (no
// CPU fallback): by default an ACCELERATOR that is not a vendor "router" (`qti-default` reports ACCELERATOR but runs
// fp16 on the GPU — 2026-10-13, see pickDeviceAndCompile), MediaTek neuron > mdla > other; `--es fgDevice <substring>`
// pins any device by name (GPU/CPU included, for explicit comparisons). frameGenBackend records the device's NNAPI
// type, whether it is a router, the policy, and every device's op support (`candidates`).
#pragma once
#include <android/NeuralNetworks.h>
#include <android/hardware_buffer.h>
#include <vulkan/vulkan.h>
#include <memory>
#include <string>
#include "neonrt/fusion_core.h"

class FrameInterpolator {
public:
    ~FrameInterpolator() { destroy(); }
    // width/height = offscreen render size in pixels. `fusion` null = BLEND model (inputs are the rgba16f frames,
    // tightly packed rows — exactly the NHWC [1,H,W,4] fp16 layout NNAPI expects).
    /// preference: ANEURALNETWORKS_PREFER_* (energy-attribution ablation; default SUSTAINED_SPEED); useBurst: burst execution
    bool init(VkDevice device, VkPhysicalDevice phys, int width, int height, std::string& err,
              int preference = 2 /* ANEURALNETWORKS_PREFER_SUSTAINED_SPEED */, bool useBurst = true,
              std::shared_ptr<const neonrt::FusionCoreModel> fusion = nullptr);
    /// `--es fgDevice <substring>`: pin the NNAPI device by name (set before init; empty = the default policy above).
    void setDevicePin(const std::string& pin) { devicePin_ = pin; }
    void destroy();
    bool ready() const { return compilation_ != nullptr; }
    bool isFusion() const { return fusion_ != nullptr; }

    // BLEND: two input slots mirror the renderer's offscreen ping-pong (slot = image index).
    // FUSION: inputBuffer(0) is the space-to-depth input tensor (storage buffer for fg_pack).
    VkBuffer inputBuffer(int slot) const { return inVk_[isFusion() ? 0 : (slot & 1)]; }
    VkBuffer outputBuffer() const { return outVk_; }
    uint32_t frameBytes() const { return uint32_t(W_) * uint32_t(H_) * 4u * 2u; }   // BLEND frame: rgba16f
    uint32_t inputBytes() const { return inBytes_; }
    uint32_t outputBytes() const { return outBytes_; }
    int width() const { return W_; }
    int height() const { return H_; }
    const neonrt::FusionCoreModel* fusion() const { return fusion_.get(); }

    // BLEND: blend(slotA, slotB) → output buffer. FUSION: slots ignored, input tensor → output tensor.
    // Returns the NNAPI execution wall time in ms, or -1 on failure. The caller owns GPU-side sync: the input
    // writes must have completed (fence) before, the output is consumed after.
    double run(int slotA, int slotB);

    const std::string& status() const { return status_; }   // accelerator name or failure reason
    const std::string& infoJson() const { return infoJson_; } // {"backend","available","accelerator",…,"model"}
    const std::string& candidatesJson() const { return candidates_; } // [{name,type,supportedOps,ops,router}…] once the device scan ran, also when no device fits; "" before

private:
    bool buildBlendModel(std::string& err);
    bool buildFusionModel(std::string& err);
    bool pickDeviceAndCompile(std::string& err);
    bool makeBuffer(uint32_t bytes, AHardwareBuffer** ahb, ANeuralNetworksMemory** mem, VkBuffer* buf, VkDeviceMemory* devMem, std::string& err);

    int W_ = 0, H_ = 0;
    uint32_t inBytes_ = 0, outBytes_ = 0;
    uint32_t opCount_ = 0;          // operations in the NNAPI model (all must run on the accelerator)
    VkDevice device_ = VK_NULL_HANDLE;
    VkPhysicalDevice phys_ = VK_NULL_HANDLE;
    PFN_vkGetAndroidHardwareBufferPropertiesANDROID getAhbProps_ = nullptr;
    std::shared_ptr<const neonrt::FusionCoreModel> fusion_;   // owns the weight arrays NNAPI references (> 128 B operands)

    uint16_t half_[1] = {0x3800};   // fp16 0.5, referenced by the BLEND model

    AHardwareBuffer* inAhb_[2] = {nullptr, nullptr};
    AHardwareBuffer* outAhb_ = nullptr;
    ANeuralNetworksMemory* inMem_[2] = {nullptr, nullptr};
    ANeuralNetworksMemory* outMem_ = nullptr;
    VkBuffer inVk_[2] = {VK_NULL_HANDLE, VK_NULL_HANDLE};
    VkBuffer outVk_ = VK_NULL_HANDLE;
    VkDeviceMemory inVkMem_[2] = {VK_NULL_HANDLE, VK_NULL_HANDLE};
    VkDeviceMemory outVkMem_ = VK_NULL_HANDLE;

    ANeuralNetworksModel* model_ = nullptr;
    ANeuralNetworksCompilation* compilation_ = nullptr;
    ANeuralNetworksBurst* burst_ = nullptr;
    int preference_ = 2; bool useBurst_ = true;
    std::string devicePin_;
    std::string status_;
    std::string infoJson_ = "{\"backend\":\"NNAPI\",\"available\":false}";
    std::string candidates_;
};
