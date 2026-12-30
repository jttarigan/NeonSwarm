// vk_renderer.h — Vulkan renderer for Android, functionally mirroring
// ios/NeonSwarm/Rendering/Renderer.swift:
//   offscreen HDR (R16G16B16A16) ping-pong → grid + one instanced SDF draw
//   (additive) → tonemap/aspect-fit blit to the swapchain. Render/present
//   divisor re-presents the last rendered image. GPU time comes from timestamp
//   queries around the frame's command buffer.
// Render-cost effects (heavy scenes, NeonBenchmarkConfig bloom*/light*; port of SceneEffects.swift): dynamic lights
// splatted into a light buffer before the scene pass and read by the lit grid, and a dual-filter bloom pyramid
// composited back into the HDR image after it — both only on frames that render a scene; all off by default.
// Frame generation (NNAPI) fills the in-between present slot. BLEND copies the two HDR frames into the NPU
// buffers; FUSION (the trained interpolator) renders the scene with auxiliary targets (motion / age / class /
// remaining, as the iOS capture does), derives the model's planes (fg_prep), packs the NPU input tensor
// (fg_pack), runs the convolutions on the NPU and recombines (fg_compose) — see docs/ARCHITECTURE.md.
// frameGenPipeline ASYNC (render:present 1:2): the render slot presents the real frame k-1 first, then renders frame k,
// prepares the NPU input, waits for it and runs the NPU; the NEXT slot composes and presents gen(k-1, k). The generated
// frame no longer has to fit scene + FG passes + NPU + compose into one present period — one more period of latency.
// frameGenPipeline ASYNC2 (2026-10-13): the render slot presents gen(k-2, k-1) (composed by the previous in-between slot)
// first, then renders frame k and submits prep + pack(k-1, k) WITHOUT waiting; the in-between slot presents the real frame
// k-1 first, then waits for that submit, runs the NPU and composes gen(k-1, k) into the generated image, which the next
// render slot presents. The NPU + compose get two present periods minus the render slot's GPU time (ASYNC: one period
// minus nothing, but the render thread blocks for GPU + NPU inside the render slot — 23 ms at E3 on the Poco), at one
// more period of latency than ASYNC. Same passes, same arithmetic: output byte-identical to SERIAL/ASYNC.
#pragma once
#include <vulkan/vulkan.h>
#include <android/native_window.h>
#include <atomic>
#include <functional>
#include <memory>
#include <string>
#include <vector>
#include "neon/neon_core.h"
#include "neonrt/fusion_core.h"
#include "frame_interpolator.h"

// Push constants of the frame-generation compute passes (fg_common.glsl FgParams).
struct FgParams { int32_t width, height, useMv, nPlanes; int32_t plane[6]; int32_t cin, block; float exposure, tickS, bornWindow, lifeS; float bgMv[2]; int32_t fuseDown, auxPlanes; };

struct VkFrameResult {
    int    rendererFrameId = 0;
    bool   renderedScene = false;
    bool   generatedScene = false;  // presented image came from the frame generator
    double fgMs = -1;               // NPU inference wall time when generatedScene
    double cpuEncodeMs = 0;
    int    instanceCount = 0;
    int    renderWidth = 0, renderHeight = 0;
};

class VkRenderer {
public:
    struct Settings {
        int renderWidth = 0;        // both > 0 = explicit size; otherwise derived from renderShortSide + aspect
        int renderHeight = 0;
        int renderShortSide = 720;
        float viewHalfWidth = 10.0f; // world units from the view centre to the left/right edge (portrait framing)
        float exposure = 1.0f;
        int presentRateHz = 60;
        int renderRateHz = 60;
        int frameGenMode = NEON_FRAMEGEN_NONE;  // NNAPI replaces "re-present" with "synthesise"
        // Energy-attribution ablation (Android-only research switch, `--es fgAblation copies`):
        // 0 = full frame generation; 1 = "copies": the whole NNAPI hand-off runs (copy-out, split submit,
        // fence wait, copy-in of the output buffer, present of that image) but the NPU compute is skipped —
        // isolates the plumbing's energy from the inference's. Recorded in frameGenBackend.ablation.
        int fgAblation = 0;
        // NNAPI execution preference for the frame generator (energy attribution): 0 LOW_POWER, 1 FAST_SINGLE_ANSWER,
        // 2 SUSTAINED_SPEED (default); fgBurst = use ANeuralNetworksBurst. `--es fgPreference lowpower|fast|sustained`, `--ez fgBurst`.
        int fgPreference = 2;
        bool fgBurst = true;
        // `--es fgDevice <substring>`: pin the NNAPI device by name (any type). Empty = accelerators only, vendor routers
        // such as `qti-default` excluded (frame_interpolator.h).
        std::string fgDevice;
        // Diagnostic (`--ez fgProfile true`): extra timestamps between the FUSION passes of generated frames → per-pass GPU
        // spans in frameGenBackend.gpuProfileMs (iOS -fgProfile 1 splits command buffers instead; same pass names).
        bool fgProfile = false;
        int frameGenModel = NEON_FGMODEL_BLEND;   // BLEND (v1 average) or FUSION (trained interpolator from models/fg)
        int frameGenPipeline = NEON_FGPIPE_SERIAL; // SERIAL, or ASYNC: compose + present the generated frame one slot later
        // Render cost (heavy scenes; NeonBenchmarkConfig): offscreen at the surface's native pixels (rounded down to a
        // multiple of 16), HDR bloom levels, dynamic lights (the first lightCount instances light the arena floor).
        bool renderNative = false;
        int bloomLevels = 0; float bloomIntensity = 0.5f, bloomThreshold = 1.0f;
        int lightCount = 0; float lightRadius = 8.0f, lightIntensity = 0.6f;
        int lightLoop = 0;   // lit floor: per-pixel loop over the first N lights (E4); 0 = off
        int divisor() const { return presentRateHz / (renderRateHz > 0 ? renderRateHz : 1) > 0 ? presentRateHz / renderRateHz : 1; }
        // §7 modeSchedule (NeonScheduleMode, set every frame by the engine): FG = as configured; N60 = render every present
        // slot; N30 = render at renderRateHz and re-present. In N60/N30 the frame generator stays loaded but idle, so a
        // switch costs what a game would pay (no NNAPI recompile); FUSION re-prepares its inputs after a pause (fgPrepared_).
        int scheduleMode = NEON_MODE_FG;
        int renderDivisor() const { return scheduleMode == NEON_MODE_N60 ? 1 : divisor(); }
    };

    ~VkRenderer() { destroy(); }
    /// `--ez vkValidation true` (correctness runs only — the layer costs CPU time): enable VK_LAYER_KHRONOS_validation at
    /// the next init() when the APK bundles it (tools/fetch_vk_validation.sh + -PvkValidation); messages → logcat "VVL".
    void setValidation(bool on) { validationRequested_ = on; }
    void logValidationTotals() const;
    bool init(ANativeWindow* window, std::string& err);
    void destroy();
    bool ready() const { return device_ != VK_NULL_HANDLE && swapchain_ != VK_NULL_HANDLE; }
    void requestRecreate() { needRecreate_ = true; }

    // Returns false when the frame could not be presented (swapchain recreated or lost).
    bool render(NeonWorld* world, VkFrameResult& out);

    Settings settings;
    std::function<void(int, double)> onGpuTime;
    int presentedFrames() const { return presented_; }
    int renderedFrames() const { return rendered_; }
    int offscreenWidth() const { return offW_; }
    int offscreenHeight() const { return offH_; }
    std::string gpuName() const { return gpuName_; }
    std::string fgStatus() const { return fg_ ? fg_->status() : fgStatus_; }
    /// The trained interpolator for frameGenModel FUSION (parsed models/fg export) + its provenance (fusion_core_source.json).
    void setFusionModel(std::shared_ptr<const neonrt::FusionCoreModel> model, const std::string& sourceJson) { fusionModel_ = std::move(model); fusionSource_ = sourceJson; }
    /// A new job restarts the simulation: FUSION must not pair the previous job's last frame with the new job's first.
    void resetFrameGenHistory() { fgPrepared_[0] = fgPrepared_[1] = false; fgPassMs_.clear(); pending_ = PendingGen{}; pendingNpu_ = PendingGen{}; pendingShow_ = PendingShow{}; asyncBlockMs_.clear(); }
    /// FUSION verification dump (debug, blocks the frame): inputs, planes, NPU tensors and output of `count` generated
    /// frames from `fromTick` on into `dir` — same files as iOS, checked by training/nsfg/verify_runtime.py. 0 = off.
    void setFgDump(const std::string& dir, uint64_t fromTick, int count) { dumpDir_ = dir; dumpFrom_ = fromTick; dumpCount_ = count; dumped_ = 0; }
    /// JSON facts about the frame-generation backend for summary.json ("frameGenBackend"): accelerator, versions, compile time.
    std::string fgInfoJson() const {
        if (fg_) {
            std::string j = fg_->infoJson();
            if (settings.fgAblation == 1) j.insert(j.size() - 1, ",\"ablation\":\"copies-only (NPU compute skipped)\"");
            if (fg_->isFusion() && !fusionSource_.empty()) j.insert(j.size() - 1, ",\"modelSource\":" + fusionSource_);
            j.insert(j.size() - 1, ",\"pipeline\":\"" + pipelineName() + "\"");
            if (!fgPassMs_.empty()) j.insert(j.size() - 1, ",\"gpuProfileMs\":" + profileJson() + (asyncActive()
                ? ",\"gpuProfileNote\":\"--ez fgProfile true, ASYNC: render slot = presentReal (the previous real frame, first submit), scene (scene+aux), prep, pack (second submit); composing slot = compose, present; no total (two slots); whole job incl. warm-up\""
                : async2Active()
                ? ",\"gpuProfileNote\":\"--ez fgProfile true, ASYNC2: render slot = present (the generated frame of the previous pair, first submit), scene (scene+aux), prep, pack (second submit, no wait); in-between slot = presentReal (the pair's first real frame, first submit), compose (second submit after the NPU); no total (two slots); whole job incl. warm-up\""
                : ",\"gpuProfileNote\":\"--ez fgProfile true: timestamps between the passes of each generated FUSION frame (scene = scene+aux, prep, pack in the first submit; compose, present in the second; total = their sum, the NPU wait excluded); whole job incl. warm-up\""));
            if (!asyncBlockMs_.empty()) j.insert(j.size() - 1, ",\"asyncBlockMs\":" + statsJson(asyncBlockMs_) + (async2Active()
                ? ",\"asyncBlockNote\":\"ASYNC2: render-thread wait in the IN-BETWEEN slot after the real frame was queued — the wait for the render slot's scene + NPU-input submit, then the NPU run; compose follows; the next render slot presents the result; whole job incl. warm-up\""
                : ",\"asyncBlockNote\":\"ASYNC: render-thread wait in the render slot after the real frame was queued — the scene + NPU-input submit, then the NPU run; the composing slot cannot start before it ends; whole job incl. warm-up\""));
            return j;
        }
        std::string st; for (char c : fgStatus_) st += (c == '"' ? '\'' : c);
        return "{\"backend\":\"NNAPI\",\"available\":false,\"status\":\"" + st + "\"" + (fgCandidates_.empty() ? "" : ",\"candidates\":" + fgCandidates_) + "}";
    }
    static std::string probeGpuName();
    VkDevice vkDevice() const { return device_; }
    VkPhysicalDevice vkPhysicalDevice() const { return phys_; }

private:
    struct Image { VkImage image = VK_NULL_HANDLE; VkDeviceMemory memory = VK_NULL_HANDLE; VkImageView view = VK_NULL_HANDLE; VkFramebuffer fb = VK_NULL_HANDLE; VkDescriptorSet blitSet = VK_NULL_HANDLE;
                   VkFramebuffer loadFb = VK_NULL_HANDLE; };   // loadFb: the same view for loadPass_ (bloom up/composite)
    struct Frame {
        VkCommandPool pool = VK_NULL_HANDLE; VkCommandBuffer cmd = VK_NULL_HANDLE, cmdPre = VK_NULL_HANDLE;
        VkFence fence = VK_NULL_HANDLE; VkSemaphore imageAvailable = VK_NULL_HANDLE;
        VkBuffer ssbo = VK_NULL_HANDLE; VkDeviceMemory ssboMem = VK_NULL_HANDLE; void* ssboMapped = nullptr; size_t ssboBytes = 0;
        VkDescriptorSet ssboSet = VK_NULL_HANDLE; VkQueryPool queries = VK_NULL_HANDLE;
        int frameId = -1; uint8_t tsCount = 0;   // queries to read: 0 = none, 2 = one span, 4 = two spans (fg split submit), 8 = + fgProfile pass marks (ASYNC: 7 / 3)
        uint8_t tsLayout = 0;                   // kTsSerial, kTsAsyncRender (0/1 present real, 2/3 scene+FG inputs, marks 4-6), kTsAsyncCompose (0/1, mark 2)
    };
    static constexpr int kFramesInFlight = 2;
    // Timestamp layouts (8 queries per frame): kTsSerial 0/1 = the frame (+ 2/3 the FG submit, marks 4-7 with fgProfile);
    // kTsAsyncRender 0/1 present real, 2/3 scene + FG inputs (marks 4-6); kTsAsyncCompose 0/1 compose + present (mark 2);
    // kTsAsync2Render 0/1 present generated, 2/3 scene + FG inputs (marks 4-6); kTsAsync2Between 0/1 present real, 2/3 compose.
    enum : uint8_t { kTsSerial = 0, kTsAsyncRender = 1, kTsAsyncCompose = 2, kTsAsync2Render = 3, kTsAsync2Between = 4 };
    // frameGenPipeline ASYNC: the pair the last render slot ran through the NPU — composed and presented by the next slot.
    // ASYNC2: pendingNpu_ = the pair the last render slot packed (fence pending, NPU not run yet) for the in-between slot;
    // pendingShow_ = the generated frame the in-between slot composed, presented by the next render slot.
    struct PendingGen { bool valid = false; int prev = 0, cur = 0; double fgMs = -1; FgParams fp{}; uint64_t genTick = 0; bool dump = false; };
    PendingGen pending_, pendingNpu_;
    struct PendingShow { bool valid = false; double fgMs = -1; };
    PendingShow pendingShow_;
    bool fgFencePending_ = false;           // a pack submit signalled fgFence_ and nobody waited for it yet (ASYNC2)
    std::vector<double> asyncBlockMs_;
    bool asyncActive() const { return settings.frameGenPipeline == NEON_FGPIPE_ASYNC && settings.divisor() == 2; }
    bool async2Active() const { return settings.frameGenPipeline == NEON_FGPIPE_ASYNC2 && settings.divisor() == 2; }
    std::string pipelineName() const {
        if (settings.frameGenPipeline == NEON_FGPIPE_ASYNC) return asyncActive() ? "ASYNC" : "SERIAL (ASYNC needs render:present 1:2)";
        if (settings.frameGenPipeline == NEON_FGPIPE_ASYNC2) return async2Active() ? "ASYNC2" : "SERIAL (ASYNC2 needs render:present 1:2)";
        return "SERIAL";
    }
    static std::string statsJson(const std::vector<double>& v);   // {"count","p50","p95","mean","min","max"}

    bool createInstanceAndDevice(std::string& err);
    bool createSwapchain(std::string& err);
    void destroySwapchain();
    bool createOffscreen(std::string& err);
    void destroyOffscreen();
    bool createPipelines(std::string& err);
    bool createFrames(std::string& err);
    bool allocateBlitSets(std::string& err);
    bool ensureSsbo(Frame& f, size_t bytes, std::string& err);
    uint32_t memoryType(uint32_t bits, VkMemoryPropertyFlags props) const;
    VkShaderModule module(const uint32_t* code, size_t bytes) const;
    bool createImage(Image& img, VkFormat fmt, uint32_t w, uint32_t h, VkImageUsageFlags usage, VkRenderPass pass, std::string& err);
    void destroyImage(Image& img);
    void ensureFrameGen();
    // FUSION frame generation (created on demand with the frame generator, sized to the offscreen images)
    struct DevBuffer { VkBuffer buf = VK_NULL_HANDLE; VkDeviceMemory mem = VK_NULL_HANDLE; };
    bool createFusionResources(std::string& err);
    void destroyFusionResources();
    bool createDeviceBuffer(DevBuffer& b, VkDeviceSize bytes, std::string& err);
    VkPipeline buildAuxPipeline(const uint32_t* vs, size_t vsz, const uint32_t* fs, size_t fsz, VkPipelineLayout layout, bool additiveColor);
    VkPipeline buildComputePipeline(const uint32_t* cs, size_t csz, VkPipelineLayout layout);
    // Render-cost effects: light buffer + bloom pyramid, sized to the offscreen images and the current settings.
    struct Effects { Image light; std::vector<Image> mips; int w = 0, h = 0, levels = 0; bool lights = false; };
    bool ensureEffects(std::string& err);
    bool ensureLoadFb(Image& img, uint32_t w, uint32_t h, std::string& err);
    void destroyEffects();
    bool allocSamplerSet(Image& img, std::string& err);

    ANativeWindow* window_ = nullptr;
    VkInstance instance_ = VK_NULL_HANDLE;
    bool validationRequested_ = false;
    VkDebugUtilsMessengerEXT messenger_ = VK_NULL_HANDLE;
    std::atomic<uint32_t> vvlErrors_{0}, vvlWarnings_{0};
    static VKAPI_ATTR VkBool32 VKAPI_CALL onValidationMessage(VkDebugUtilsMessageSeverityFlagBitsEXT severity, VkDebugUtilsMessageTypeFlagsEXT,
                                                              const VkDebugUtilsMessengerCallbackDataEXT* data, void* user);
    VkSurfaceKHR surface_ = VK_NULL_HANDLE;
    VkPhysicalDevice phys_ = VK_NULL_HANDLE;
    VkPhysicalDeviceMemoryProperties memProps_{};
    float timestampPeriodNs_ = 0; bool timestampsSupported_ = false;
    uint32_t queueFamily_ = 0;
    VkDevice device_ = VK_NULL_HANDLE;
    VkQueue queue_ = VK_NULL_HANDLE;
    std::string gpuName_;

    VkSwapchainKHR swapchain_ = VK_NULL_HANDLE;
    VkFormat swapFormat_ = VK_FORMAT_B8G8R8A8_UNORM;
    VkExtent2D swapExtent_{};       // swapchain images: the panel's native orientation when pre-rotating
    VkExtent2D windowExtent_{};     // the window as the user sees it (portrait): offscreen size, aspect fit
    uint32_t preRotate_ = 0;        // quarter turns (clockwise) the present blit applies: the surface's currentTransform
    std::vector<VkImage> swapImages_; std::vector<VkImageView> swapViews_; std::vector<VkFramebuffer> swapFbs_;
    // Per swapchain image: signalled by the frame's submit, waited by its present. One per frame in flight (before
    // 2026-10-04) could be re-signalled while the swapchain still held it (validation error, 3 images vs 2 frames).
    std::vector<VkSemaphore> presentReady_;
    VkRenderPass presentPass_ = VK_NULL_HANDLE;
    bool needRecreate_ = false;

    VkRenderPass offscreenPass_ = VK_NULL_HANDLE;
    Image offscreen_[2]; int writeIndex_ = 0, lastRendered_ = 1; bool haveRendered_ = false;
    Image generated_;                       // frame-generator output (sampled by the present blit)
    int offW_ = 0, offH_ = 0;
    VkSampler sampler_ = VK_NULL_HANDLE;

    std::unique_ptr<FrameInterpolator> fg_;
    bool ahbExtEnabled_ = false;            // VK_ANDROID_external_memory_android_hardware_buffer + queue_family_foreign
    bool fgInitFailed_ = false;             // don't retry a failed init every frame
    int fgFailedModel_ = -1;                // frameGenModel of that failure (another model may still work)
    bool fgRunFailedLogged_ = false, fgFirstLogged_ = false;
    VkFence fgFence_ = VK_NULL_HANDLE;      // signals "scene + copy-out done", waited before NPU inference
    std::string fgStatus_;
    std::string fgCandidates_;              // the failed init's NNAPI device scan (FrameInterpolator::candidatesJson), "" if it never got there
    bool independentBlend_ = false;         // device feature enabled at creation (the aux MRT pipelines need it)

    std::shared_ptr<const neonrt::FusionCoreModel> fusionModel_;
    std::string fusionSource_;
    VkRenderPass offscreenAuxPass_ = VK_NULL_HANDLE;   // HDR colour + motion (rgba16f) + class (rg16f), all end SHADER_READ_ONLY
    Image auxMotion_, auxClass_;
    VkFramebuffer auxFb_[2] = {VK_NULL_HANDLE, VK_NULL_HANDLE};   // offscreen_[i] + the aux targets
    VkPipeline gridAuxPipe_ = VK_NULL_HANDLE, instAuxPipe_ = VK_NULL_HANDLE;
    DevBuffer ldrBuf_[2], mvBuf_[2], auxBuf_[2];   // per rendered frame (slot = offscreen index): LDR as presented + binary
                                                   // planes in alpha, half2 mv, half2 youth/doom (fg_common.glsl)
    bool fgPrepared_[2] = {false, false};   // the slot's ldr/planes are from its current frame
    VkDescriptorSetLayout prepSetLayout_ = VK_NULL_HANDLE, packSetLayout_ = VK_NULL_HANDLE, composeSetLayout_ = VK_NULL_HANDLE;
    VkPipelineLayout prepLayout_ = VK_NULL_HANDLE, packLayout_ = VK_NULL_HANDLE, composeLayout_ = VK_NULL_HANDLE;
    VkPipeline prepPipe_ = VK_NULL_HANDLE, packPipe_ = VK_NULL_HANDLE, composePipe_ = VK_NULL_HANDLE;
    VkDescriptorPool fgPool_ = VK_NULL_HANDLE;
    VkDescriptorSet prepSet_[2] = {}, packSet_[2] = {}, composeSet_[2] = {};   // index = slot of the frame just rendered
    // Per-tick camera motion for the aux targets: the model's motion vectors are displacements over ONE 60 Hz tick
    // (the generated frame sits one tick after the previous rendered frame), not over the render interval.
    float prevDrawCam_[2] = {0, 0}, tickCamDelta_[2] = {0, 0};
    uint64_t prevDrawTick_ = 0; bool havePrevDraw_ = false;
    uint64_t slotTick_[2] = {0, 0};         // simulation tick of the frame in each slot
    // Verification dump: one host-visible staging buffer holding every dumped array at fixed offsets.
    struct DumpLayout { VkDeviceSize f0, f1, mv0, mv1, aux0, aux1, auxMotion, auxClass, x, y, gen, total; };
    std::string dumpDir_; uint64_t dumpFrom_ = 0; int dumpCount_ = 0, dumped_ = 0;
    std::vector<std::pair<std::string, std::vector<double>>> fgPassMs_;   // fgProfile: per pass, every generated frame of the job
    void recordPassMs(const char* pass, double ms) {
        for (auto& p : fgPassMs_) if (p.first == pass) { p.second.push_back(ms); return; }
        fgPassMs_.push_back({pass, {ms}});
    }
    std::string profileJson() const;
    DevBuffer dumpStaging_; void* dumpMapped_ = nullptr; DumpLayout dumpLayout_{};
    bool ensureDumpStaging(std::string& err);
    void destroyDumpStaging();
    void writeDump(uint64_t generatedTick, int prev, int cur, double fgMs, const float bgMv[2], float tickS, float bornWindow, float lifeS);

    VkDescriptorSetLayout ssboLayout_ = VK_NULL_HANDLE, samplerLayout_ = VK_NULL_HANDLE;
    VkDescriptorPool descPool_ = VK_NULL_HANDLE;
    VkPipelineLayout gridLayout_ = VK_NULL_HANDLE, instLayout_ = VK_NULL_HANDLE, blitLayout_ = VK_NULL_HANDLE;
    VkPipeline gridPipe_ = VK_NULL_HANDLE, instPipe_ = VK_NULL_HANDLE, blitPipe_ = VK_NULL_HANDLE;

    // Render-cost effects. loadPass_ = rgba16f LOAD → SHADER_READ_ONLY (bloom upsamples + the composite into the HDR
    // image), drawn through each image's loadFb — its dependencies make it incompatible with the offscreenPass_
    // framebuffers. The light buffer and the bloom downsamples use offscreenPass_ itself (clear → SHADER_READ_ONLY).
    VkRenderPass loadPass_ = VK_NULL_HANDLE;
    VkPipelineLayout lightLayout_ = VK_NULL_HANDLE, gridLitLayout_ = VK_NULL_HANDLE, bloomLayout_ = VK_NULL_HANDLE;
    VkPipeline lightPipe_ = VK_NULL_HANDLE, gridLitPipe_ = VK_NULL_HANDLE, bloomDownPipe_ = VK_NULL_HANDLE, bloomUpPipe_ = VK_NULL_HANDLE;
    VkPipeline gridLitAuxPipe_ = VK_NULL_HANDLE;   // with the FUSION aux targets (created with them)
    Effects fx_;
    bool fxFailed_ = false;                 // don't retry a failed allocation every frame (cleared when size/settings change)

    Frame frames_[kFramesInFlight]; int frameSlot_ = 0;
    int presented_ = 0, rendered_ = 0;
};
