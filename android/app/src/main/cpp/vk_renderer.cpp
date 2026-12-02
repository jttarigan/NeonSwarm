#include "vk_renderer.h"
#include <android/log.h>
#include <chrono>
#include <cstring>
#include <algorithm>
#include <filesystem>
#include <fstream>
#include "spv/grid_vert.h"
#include "spv/grid_frag.h"
#include "spv/instances_vert.h"
#include "spv/instances_frag.h"
#include "spv/blit_vert.h"
#include "spv/blit_frag.h"
#include "spv/instances_aux_vert.h"
#include "spv/instances_aux_frag.h"
#include "spv/grid_aux_frag.h"
#include "spv/fg_prep_comp.h"
#include "spv/fg_pack_comp.h"
#include "spv/fg_compose_comp.h"
#include "spv/lights_vert.h"
#include "spv/lights_frag.h"
#include "spv/grid_lit_frag.h"
#include "spv/grid_lit_aux_frag.h"
#include "spv/bloom_down_frag.h"
#include "spv/bloom_up_frag.h"

#define LOGE(...) __android_log_print(ANDROID_LOG_ERROR, "NeonSwarmVk", __VA_ARGS__)
#define VK_TRY(expr, msg) do { VkResult r_ = (expr); if (r_ != VK_SUCCESS) { err = std::string(msg) + " (" + std::to_string((int)r_) + ")"; LOGE("%s", err.c_str()); return false; } } while (0)

namespace {
struct FrameUniforms { float cameraPos[2], viewHalfExtent[2], arenaHalf[2], resolution[2], time, frameDt, cameraDelta[2]; };
struct BlitUniforms  { float uvScale[2], uvOffset[2], exposure, passthrough, pad[2]; };
// Render-cost effects (lights.vert, bloom_common.glsl): ShaderTypes.h LightUniforms / BloomUniforms on iOS.
struct LightPush { FrameUniforms u; float radiusScale, intensity; uint32_t loopCount; float pad; };
struct BloomPush { float halfPixel[2], threshold, prefilter, intensity, pad[3]; };
static_assert(sizeof(FrameUniforms) == 48 && sizeof(BlitUniforms) == 32 && sizeof(FgParams) == 80, "push constant layout");
static_assert(sizeof(LightPush) == 64 && sizeof(BloomPush) == 32, "effects push constant layout");
double nowMs() { return std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now().time_since_epoch()).count(); }
}

// ---------------------------------------------------------------------------
std::string VkRenderer::probeGpuName() {
    VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO}; app.apiVersion = VK_API_VERSION_1_1; app.pApplicationName = "NeonSwarm";
    VkInstanceCreateInfo ci{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO}; ci.pApplicationInfo = &app;
    VkInstance inst; if (vkCreateInstance(&ci, nullptr, &inst) != VK_SUCCESS) return "";
    uint32_t n = 0; vkEnumeratePhysicalDevices(inst, &n, nullptr);
    std::vector<VkPhysicalDevice> devs(n); vkEnumeratePhysicalDevices(inst, &n, devs.data());
    std::string name;
    if (n > 0) { VkPhysicalDeviceProperties p; vkGetPhysicalDeviceProperties(devs[0], &p); name = p.deviceName; name += " (driver " + std::to_string(p.driverVersion) + ", api " + std::to_string(VK_VERSION_MAJOR(p.apiVersion)) + "." + std::to_string(VK_VERSION_MINOR(p.apiVersion)) + ")"; }
    vkDestroyInstance(inst, nullptr);
    return name;
}

bool VkRenderer::init(ANativeWindow* window, std::string& err) {
    destroy();
    window_ = window;
    if (!createInstanceAndDevice(err)) return false;
    if (!createSwapchain(err)) return false;
    if (!createOffscreen(err)) return false;
    if (!createPipelines(err)) return false;
    if (!createFrames(err)) return false;
    return allocateBlitSets(err);
}

// Descriptor sets that sample the offscreen images; must be redone whenever the
// offscreen images are recreated (resolution change from a benchmark config).
bool VkRenderer::allocateBlitSets(std::string& err) {
    if (!descPool_) return true;   // called again once the pool exists
    Image* images[] = { &offscreen_[0], &offscreen_[1], &generated_ };
    for (auto* imgP : images) {
        Image& img = *imgP;
        if (!img.view) continue;   // generated image only exists when frame generation is on
        if (img.blitSet) { vkFreeDescriptorSets(device_, descPool_, 1, &img.blitSet); img.blitSet = VK_NULL_HANDLE; }
        VkDescriptorSetAllocateInfo ai{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO}; ai.descriptorPool = descPool_; ai.descriptorSetCount = 1; ai.pSetLayouts = &samplerLayout_;
        VK_TRY(vkAllocateDescriptorSets(device_, &ai, &img.blitSet), "alloc blit set");
        VkDescriptorImageInfo ii{sampler_, img.view, VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL};
        VkWriteDescriptorSet w{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET}; w.dstSet = img.blitSet; w.descriptorCount = 1; w.descriptorType = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER; w.pImageInfo = &ii;
        vkUpdateDescriptorSets(device_, 1, &w, 0, nullptr);
    }
    return true;
}

VKAPI_ATTR VkBool32 VKAPI_CALL VkRenderer::onValidationMessage(VkDebugUtilsMessageSeverityFlagBitsEXT severity, VkDebugUtilsMessageTypeFlagsEXT,
                                                                const VkDebugUtilsMessengerCallbackDataEXT* data, void* user) {
    auto* self = static_cast<VkRenderer*>(user);
    const bool error = (severity & VK_DEBUG_UTILS_MESSAGE_SEVERITY_ERROR_BIT_EXT) != 0;
    const uint32_t n = (error ? self->vvlErrors_ : self->vvlWarnings_).fetch_add(1) + 1;
    // A per-frame hazard repeats every frame: log the first 100 of each severity, then only a running count.
    if (n <= 100) LOGE("VVL %s: %s", error ? "ERROR" : "warning", data && data->pMessage ? data->pMessage : "?");
    else if (n % 1000 == 0) LOGE("VVL %s #%u (messages after the first 100 not logged)", error ? "ERROR" : "warning", n);
    return VK_FALSE;
}

void VkRenderer::logValidationTotals() const {
    if (messenger_) LOGE("VVL totals so far: %u errors, %u warnings", vvlErrors_.load(), vvlWarnings_.load());
}

bool VkRenderer::createInstanceAndDevice(std::string& err) {
    VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO}; app.pApplicationName = "NeonSwarm"; app.apiVersion = VK_API_VERSION_1_1;
    std::vector<const char*> exts = { VK_KHR_SURFACE_EXTENSION_NAME, VK_KHR_ANDROID_SURFACE_EXTENSION_NAME };
    std::vector<const char*> layers;
    bool debugUtils = false;
    if (validationRequested_) {   // the layer is only there in a -PvkValidation APK (tools/fetch_vk_validation.sh)
        const char* kLayer = "VK_LAYER_KHRONOS_validation";
        uint32_t ln = 0; vkEnumerateInstanceLayerProperties(&ln, nullptr);
        std::vector<VkLayerProperties> lp(ln); vkEnumerateInstanceLayerProperties(&ln, lp.data());
        if (std::any_of(lp.begin(), lp.end(), [&](const VkLayerProperties& l) { return std::strcmp(l.layerName, kLayer) == 0; })) {
            layers.push_back(kLayer);
            uint32_t en = 0; vkEnumerateInstanceExtensionProperties(kLayer, &en, nullptr);
            std::vector<VkExtensionProperties> ep(en); vkEnumerateInstanceExtensionProperties(kLayer, &en, ep.data());
            debugUtils = std::any_of(ep.begin(), ep.end(), [](const VkExtensionProperties& e) { return std::strcmp(e.extensionName, VK_EXT_DEBUG_UTILS_EXTENSION_NAME) == 0; });
            if (debugUtils) exts.push_back(VK_EXT_DEBUG_UTILS_EXTENSION_NAME);
            LOGE("VVL: validation layer enabled (debug utils %s)", debugUtils ? "on" : "unavailable — the layer logs on its own");
        } else {
            LOGE("VVL: --ez vkValidation true but the APK has no %s (build with -PvkValidation after tools/fetch_vk_validation.sh)", kLayer);
        }
    }
    VkInstanceCreateInfo ci{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO}; ci.pApplicationInfo = &app;
    ci.enabledExtensionCount = uint32_t(exts.size()); ci.ppEnabledExtensionNames = exts.data();
    ci.enabledLayerCount = uint32_t(layers.size()); ci.ppEnabledLayerNames = layers.empty() ? nullptr : layers.data();
    VK_TRY(vkCreateInstance(&ci, nullptr, &instance_), "vkCreateInstance");
    if (debugUtils) {
        auto create = reinterpret_cast<PFN_vkCreateDebugUtilsMessengerEXT>(vkGetInstanceProcAddr(instance_, "vkCreateDebugUtilsMessengerEXT"));
        VkDebugUtilsMessengerCreateInfoEXT mi{VK_STRUCTURE_TYPE_DEBUG_UTILS_MESSENGER_CREATE_INFO_EXT};
        mi.messageSeverity = VK_DEBUG_UTILS_MESSAGE_SEVERITY_WARNING_BIT_EXT | VK_DEBUG_UTILS_MESSAGE_SEVERITY_ERROR_BIT_EXT;
        mi.messageType = VK_DEBUG_UTILS_MESSAGE_TYPE_GENERAL_BIT_EXT | VK_DEBUG_UTILS_MESSAGE_TYPE_VALIDATION_BIT_EXT | VK_DEBUG_UTILS_MESSAGE_TYPE_PERFORMANCE_BIT_EXT;
        mi.pfnUserCallback = &VkRenderer::onValidationMessage; mi.pUserData = this;
        if (!create || create(instance_, &mi, nullptr, &messenger_) != VK_SUCCESS) { messenger_ = VK_NULL_HANDLE; LOGE("VVL: no debug messenger"); }
    }
    VkAndroidSurfaceCreateInfoKHR sci{VK_STRUCTURE_TYPE_ANDROID_SURFACE_CREATE_INFO_KHR}; sci.window = window_;
    VK_TRY(vkCreateAndroidSurfaceKHR(instance_, &sci, nullptr, &surface_), "vkCreateAndroidSurfaceKHR");

    uint32_t n = 0; vkEnumeratePhysicalDevices(instance_, &n, nullptr);
    if (n == 0) { err = "no Vulkan devices"; return false; }
    std::vector<VkPhysicalDevice> devs(n); vkEnumeratePhysicalDevices(instance_, &n, devs.data());
    for (auto d : devs) {
        uint32_t qn = 0; vkGetPhysicalDeviceQueueFamilyProperties(d, &qn, nullptr);
        std::vector<VkQueueFamilyProperties> qs(qn); vkGetPhysicalDeviceQueueFamilyProperties(d, &qn, qs.data());
        for (uint32_t i = 0; i < qn; ++i) {
            VkBool32 present = VK_FALSE; vkGetPhysicalDeviceSurfaceSupportKHR(d, i, surface_, &present);
            if ((qs[i].queueFlags & VK_QUEUE_GRAPHICS_BIT) && present) {
                phys_ = d; queueFamily_ = i; timestampsSupported_ = qs[i].timestampValidBits > 0; break;
            }
        }
        if (phys_) break;
    }
    if (!phys_) { err = "no graphics+present queue"; return false; }
    VkPhysicalDeviceProperties props; vkGetPhysicalDeviceProperties(phys_, &props);
    gpuName_ = props.deviceName; timestampPeriodNs_ = props.limits.timestampPeriod;
    vkGetPhysicalDeviceMemoryProperties(phys_, &memProps_);

    float prio = 1.0f;
    VkDeviceQueueCreateInfo qci{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO}; qci.queueFamilyIndex = queueFamily_; qci.queueCount = 1; qci.pQueuePriorities = &prio;
    // AHardwareBuffer import (frame generator hand-off to the NPU) when the driver has it.
    uint32_t extCount = 0; vkEnumerateDeviceExtensionProperties(phys_, nullptr, &extCount, nullptr);
    std::vector<VkExtensionProperties> avail(extCount); vkEnumerateDeviceExtensionProperties(phys_, nullptr, &extCount, avail.data());
    auto hasExt = [&](const char* n) { for (auto& e : avail) if (!std::strcmp(e.extensionName, n)) return true; return false; };
    std::vector<const char*> dexts = { VK_KHR_SWAPCHAIN_EXTENSION_NAME };
    ahbExtEnabled_ = hasExt(VK_ANDROID_EXTERNAL_MEMORY_ANDROID_HARDWARE_BUFFER_EXTENSION_NAME) && hasExt(VK_EXT_QUEUE_FAMILY_FOREIGN_EXTENSION_NAME);
    if (ahbExtEnabled_) {
        dexts.push_back(VK_ANDROID_EXTERNAL_MEMORY_ANDROID_HARDWARE_BUFFER_EXTENSION_NAME);
        dexts.push_back(VK_EXT_QUEUE_FAMILY_FOREIGN_EXTENSION_NAME);
    }
    // independentBlend: the FUSION frame generator's aux pipelines blend attachment 0 additively and the aux
    // targets with source alpha (a no-op for everything else, so it is enabled whenever the GPU has it).
    VkPhysicalDeviceFeatures supportedFeatures{}; vkGetPhysicalDeviceFeatures(phys_, &supportedFeatures);
    VkPhysicalDeviceFeatures features{}; features.independentBlend = supportedFeatures.independentBlend;
    independentBlend_ = supportedFeatures.independentBlend == VK_TRUE;
    VkDeviceCreateInfo dci{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO}; dci.queueCreateInfoCount = 1; dci.pQueueCreateInfos = &qci;
    dci.enabledExtensionCount = (uint32_t)dexts.size(); dci.ppEnabledExtensionNames = dexts.data(); dci.pEnabledFeatures = &features;
    VK_TRY(vkCreateDevice(phys_, &dci, nullptr, &device_), "vkCreateDevice");
    vkGetDeviceQueue(device_, queueFamily_, 0, &queue_);
    return true;
}

bool VkRenderer::createSwapchain(std::string& err) {
    VkSurfaceCapabilitiesKHR caps; VK_TRY(vkGetPhysicalDeviceSurfaceCapabilitiesKHR(phys_, surface_, &caps), "surface caps");
    uint32_t fn = 0; vkGetPhysicalDeviceSurfaceFormatsKHR(phys_, surface_, &fn, nullptr);
    std::vector<VkSurfaceFormatKHR> fmts(fn); vkGetPhysicalDeviceSurfaceFormatsKHR(phys_, surface_, &fn, fmts.data());
    VkSurfaceFormatKHR chosen = fmts[0];
    for (auto& f : fmts) if (f.format == VK_FORMAT_R8G8B8A8_UNORM || f.format == VK_FORMAT_B8G8R8A8_UNORM) { chosen = f; break; }
    swapFormat_ = chosen.format;
    windowExtent_ = caps.currentExtent;
    if (windowExtent_.width == 0xFFFFFFFF) { windowExtent_.width = (uint32_t)ANativeWindow_getWidth(window_); windowExtent_.height = (uint32_t)ANativeWindow_getHeight(window_); }
    // Pre-rotation: when the panel's native orientation differs from the window's (Tab S7+: landscape panel, portrait
    // app → ROTATE_270), present in the panel's orientation (preTransform = currentTransform) and let the present blit
    // rotate. With an IDENTITY swapchain the compositor rotated every frame itself, on the GPU (SurfaceFlinger CLIENT
    // composition: no 120 Hz on the Tab, 2026-10-04). Phones whose panel is portrait report IDENTITY: unchanged.
    const VkSurfaceTransformFlagBitsKHR cur = caps.currentTransform;
    preRotate_ = !(caps.supportedTransforms & cur) ? 0 : cur == VK_SURFACE_TRANSFORM_ROTATE_90_BIT_KHR ? 1
               : cur == VK_SURFACE_TRANSFORM_ROTATE_180_BIT_KHR ? 2 : cur == VK_SURFACE_TRANSFORM_ROTATE_270_BIT_KHR ? 3 : 0;
    swapExtent_ = windowExtent_;
    if (preRotate_ == 1 || preRotate_ == 3) std::swap(swapExtent_.width, swapExtent_.height);
    uint32_t count = std::max(caps.minImageCount, 3u); if (caps.maxImageCount) count = std::min(count, caps.maxImageCount);

    VkSwapchainCreateInfoKHR sci{VK_STRUCTURE_TYPE_SWAPCHAIN_CREATE_INFO_KHR};
    sci.surface = surface_; sci.minImageCount = count; sci.imageFormat = swapFormat_; sci.imageColorSpace = chosen.colorSpace;
    sci.imageExtent = swapExtent_; sci.imageArrayLayers = 1; sci.imageUsage = VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT;
    sci.imageSharingMode = VK_SHARING_MODE_EXCLUSIVE;
    sci.preTransform = preRotate_ ? cur : (caps.supportedTransforms & VK_SURFACE_TRANSFORM_IDENTITY_BIT_KHR) ? VK_SURFACE_TRANSFORM_IDENTITY_BIT_KHR : cur;
    sci.compositeAlpha = (caps.supportedCompositeAlpha & VK_COMPOSITE_ALPHA_OPAQUE_BIT_KHR) ? VK_COMPOSITE_ALPHA_OPAQUE_BIT_KHR : VK_COMPOSITE_ALPHA_INHERIT_BIT_KHR;
    sci.presentMode = VK_PRESENT_MODE_FIFO_KHR;      // vsync-paced: present interval == display period
    sci.clipped = VK_TRUE;
    VK_TRY(vkCreateSwapchainKHR(device_, &sci, nullptr, &swapchain_), "vkCreateSwapchainKHR");

    uint32_t in = 0; vkGetSwapchainImagesKHR(device_, swapchain_, &in, nullptr);
    swapImages_.resize(in); vkGetSwapchainImagesKHR(device_, swapchain_, &in, swapImages_.data());

    if (presentPass_ == VK_NULL_HANDLE) {
        VkAttachmentDescription att{}; att.format = swapFormat_; att.samples = VK_SAMPLE_COUNT_1_BIT;
        att.loadOp = VK_ATTACHMENT_LOAD_OP_CLEAR; att.storeOp = VK_ATTACHMENT_STORE_OP_STORE;
        att.stencilLoadOp = VK_ATTACHMENT_LOAD_OP_DONT_CARE; att.stencilStoreOp = VK_ATTACHMENT_STORE_OP_DONT_CARE;
        att.initialLayout = VK_IMAGE_LAYOUT_UNDEFINED; att.finalLayout = VK_IMAGE_LAYOUT_PRESENT_SRC_KHR;
        VkAttachmentReference ref{0, VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL};
        VkSubpassDescription sub{}; sub.pipelineBindPoint = VK_PIPELINE_BIND_POINT_GRAPHICS; sub.colorAttachmentCount = 1; sub.pColorAttachments = &ref;
        VkSubpassDependency dep{}; dep.srcSubpass = VK_SUBPASS_EXTERNAL; dep.dstSubpass = 0;
        dep.srcStageMask = VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT; dep.dstStageMask = VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT;
        dep.srcAccessMask = 0; dep.dstAccessMask = VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT;
        VkRenderPassCreateInfo rp{VK_STRUCTURE_TYPE_RENDER_PASS_CREATE_INFO}; rp.attachmentCount = 1; rp.pAttachments = &att; rp.subpassCount = 1; rp.pSubpasses = &sub; rp.dependencyCount = 1; rp.pDependencies = &dep;
        VK_TRY(vkCreateRenderPass(device_, &rp, nullptr, &presentPass_), "present render pass");
    }
    swapViews_.resize(in); swapFbs_.resize(in);
    for (uint32_t i = 0; i < in; ++i) {
        VkImageViewCreateInfo vi{VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO}; vi.image = swapImages_[i]; vi.viewType = VK_IMAGE_VIEW_TYPE_2D; vi.format = swapFormat_;
        vi.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
        VK_TRY(vkCreateImageView(device_, &vi, nullptr, &swapViews_[i]), "swap image view");
        VkFramebufferCreateInfo fi{VK_STRUCTURE_TYPE_FRAMEBUFFER_CREATE_INFO}; fi.renderPass = presentPass_; fi.attachmentCount = 1; fi.pAttachments = &swapViews_[i];
        fi.width = swapExtent_.width; fi.height = swapExtent_.height; fi.layers = 1;
        VK_TRY(vkCreateFramebuffer(device_, &fi, nullptr, &swapFbs_[i]), "swap framebuffer");
    }
    presentReady_.assign(in, VK_NULL_HANDLE);
    VkSemaphoreCreateInfo semInfo{VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO};
    for (auto& sem : presentReady_) VK_TRY(vkCreateSemaphore(device_, &semInfo, nullptr, &sem), "present semaphore");
    needRecreate_ = false;
    return true;
}

void VkRenderer::destroySwapchain() {
    if (!device_) return;
    vkDeviceWaitIdle(device_);
    for (auto fb : swapFbs_) vkDestroyFramebuffer(device_, fb, nullptr);
    for (auto v : swapViews_) vkDestroyImageView(device_, v, nullptr);
    for (auto sem : presentReady_) if (sem) vkDestroySemaphore(device_, sem, nullptr);
    swapFbs_.clear(); swapViews_.clear(); swapImages_.clear(); presentReady_.clear();
    if (swapchain_) { vkDestroySwapchainKHR(device_, swapchain_, nullptr); swapchain_ = VK_NULL_HANDLE; }
}

uint32_t VkRenderer::memoryType(uint32_t bits, VkMemoryPropertyFlags props) const {
    for (uint32_t i = 0; i < memProps_.memoryTypeCount; ++i)
        if ((bits & (1u << i)) && (memProps_.memoryTypes[i].propertyFlags & props) == props) return i;
    return 0;
}

bool VkRenderer::createImage(Image& img, VkFormat fmt, uint32_t w, uint32_t h, VkImageUsageFlags usage, VkRenderPass pass, std::string& err) {
    VkImageCreateInfo ii{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO}; ii.imageType = VK_IMAGE_TYPE_2D; ii.format = fmt; ii.extent = {w, h, 1};
    ii.mipLevels = 1; ii.arrayLayers = 1; ii.samples = VK_SAMPLE_COUNT_1_BIT; ii.tiling = VK_IMAGE_TILING_OPTIMAL; ii.usage = usage; ii.initialLayout = VK_IMAGE_LAYOUT_UNDEFINED;
    VK_TRY(vkCreateImage(device_, &ii, nullptr, &img.image), "offscreen image");
    VkMemoryRequirements mr; vkGetImageMemoryRequirements(device_, img.image, &mr);
    VkMemoryAllocateInfo ai{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO}; ai.allocationSize = mr.size; ai.memoryTypeIndex = memoryType(mr.memoryTypeBits, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT);
    VK_TRY(vkAllocateMemory(device_, &ai, nullptr, &img.memory), "offscreen memory");
    vkBindImageMemory(device_, img.image, img.memory, 0);
    VkImageViewCreateInfo vi{VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO}; vi.image = img.image; vi.viewType = VK_IMAGE_VIEW_TYPE_2D; vi.format = fmt; vi.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
    VK_TRY(vkCreateImageView(device_, &vi, nullptr, &img.view), "offscreen view");
    if (pass != VK_NULL_HANDLE) {   // transfer-only targets (frame-generator output) have no framebuffer
        VkFramebufferCreateInfo fi{VK_STRUCTURE_TYPE_FRAMEBUFFER_CREATE_INFO}; fi.renderPass = pass; fi.attachmentCount = 1; fi.pAttachments = &img.view; fi.width = w; fi.height = h; fi.layers = 1;
        VK_TRY(vkCreateFramebuffer(device_, &fi, nullptr, &img.fb), "offscreen framebuffer");
    }
    return true;
}

void VkRenderer::destroyImage(Image& img) {
    if (img.fb) vkDestroyFramebuffer(device_, img.fb, nullptr);
    if (img.loadFb) vkDestroyFramebuffer(device_, img.loadFb, nullptr);
    if (img.view) vkDestroyImageView(device_, img.view, nullptr);
    if (img.image) vkDestroyImage(device_, img.image, nullptr);
    if (img.memory) vkFreeMemory(device_, img.memory, nullptr);
    img = Image{};
}

bool VkRenderer::createOffscreen(std::string& err) {
    if (offscreenPass_ == VK_NULL_HANDLE) {
        VkAttachmentDescription att{}; att.format = VK_FORMAT_R16G16B16A16_SFLOAT; att.samples = VK_SAMPLE_COUNT_1_BIT;
        att.loadOp = VK_ATTACHMENT_LOAD_OP_CLEAR; att.storeOp = VK_ATTACHMENT_STORE_OP_STORE;
        att.stencilLoadOp = VK_ATTACHMENT_LOAD_OP_DONT_CARE; att.stencilStoreOp = VK_ATTACHMENT_STORE_OP_DONT_CARE;
        att.initialLayout = VK_IMAGE_LAYOUT_UNDEFINED; att.finalLayout = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL;
        VkAttachmentReference ref{0, VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL};
        VkSubpassDescription sub{}; sub.pipelineBindPoint = VK_PIPELINE_BIND_POINT_GRAPHICS; sub.colorAttachmentCount = 1; sub.pColorAttachments = &ref;
        VkSubpassDependency deps[2]{};
        deps[0].srcSubpass = VK_SUBPASS_EXTERNAL; deps[0].dstSubpass = 0;
        deps[0].srcStageMask = VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT; deps[0].srcAccessMask = VK_ACCESS_SHADER_READ_BIT;
        deps[0].dstStageMask = VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT; deps[0].dstAccessMask = VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT;
        deps[1].srcSubpass = 0; deps[1].dstSubpass = VK_SUBPASS_EXTERNAL;
        deps[1].srcStageMask = VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT; deps[1].srcAccessMask = VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT;
        deps[1].dstStageMask = VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT; deps[1].dstAccessMask = VK_ACCESS_SHADER_READ_BIT;
        VkRenderPassCreateInfo rp{VK_STRUCTURE_TYPE_RENDER_PASS_CREATE_INFO}; rp.attachmentCount = 1; rp.pAttachments = &att; rp.subpassCount = 1; rp.pSubpasses = &sub; rp.dependencyCount = 2; rp.pDependencies = deps;
        VK_TRY(vkCreateRenderPass(device_, &rp, nullptr, &offscreenPass_), "offscreen render pass");
    }
    if (loadPass_ == VK_NULL_HANDLE) {
        // Same attachment as offscreenPass_ but LOAD from SHADER_READ_ONLY: the bloom upsamples and the composite add
        // onto an image a previous pass wrote (and maybe sampled). Its dependencies differ from offscreenPass_'s, which
        // makes the two incompatible: it draws into each image's own loadFb (ensureLoadFb), not the offscreenPass_ fb.
        VkAttachmentDescription att{}; att.format = VK_FORMAT_R16G16B16A16_SFLOAT; att.samples = VK_SAMPLE_COUNT_1_BIT;
        att.loadOp = VK_ATTACHMENT_LOAD_OP_LOAD; att.storeOp = VK_ATTACHMENT_STORE_OP_STORE;
        att.stencilLoadOp = VK_ATTACHMENT_LOAD_OP_DONT_CARE; att.stencilStoreOp = VK_ATTACHMENT_STORE_OP_DONT_CARE;
        att.initialLayout = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL; att.finalLayout = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL;
        VkAttachmentReference ref{0, VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL};
        VkSubpassDescription sub{}; sub.pipelineBindPoint = VK_PIPELINE_BIND_POINT_GRAPHICS; sub.colorAttachmentCount = 1; sub.pColorAttachments = &ref;
        VkSubpassDependency deps[2]{};
        deps[0].srcSubpass = VK_SUBPASS_EXTERNAL; deps[0].dstSubpass = 0;   // the earlier pass's writes (RAW) and samples (WAR)
        deps[0].srcStageMask = VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT | VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT;
        deps[0].srcAccessMask = VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT | VK_ACCESS_SHADER_READ_BIT;
        deps[0].dstStageMask = VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT; deps[0].dstAccessMask = VK_ACCESS_COLOR_ATTACHMENT_READ_BIT | VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT;
        deps[1].srcSubpass = 0; deps[1].dstSubpass = VK_SUBPASS_EXTERNAL;   // next: bloom samples, present blit, FG prep (compute)
        deps[1].srcStageMask = VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT; deps[1].srcAccessMask = VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT;
        deps[1].dstStageMask = VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT | VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT; deps[1].dstAccessMask = VK_ACCESS_SHADER_READ_BIT;
        VkRenderPassCreateInfo rp{VK_STRUCTURE_TYPE_RENDER_PASS_CREATE_INFO}; rp.attachmentCount = 1; rp.pAttachments = &att; rp.subpassCount = 1; rp.pSubpasses = &sub; rp.dependencyCount = 2; rp.pDependencies = deps;
        VK_TRY(vkCreateRenderPass(device_, &rp, nullptr, &loadPass_), "load render pass");
    }
    if (sampler_ == VK_NULL_HANDLE) {
        VkSamplerCreateInfo si{VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO}; si.magFilter = si.minFilter = VK_FILTER_LINEAR;
        si.addressModeU = si.addressModeV = si.addressModeW = VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE; si.maxLod = 0;
        VK_TRY(vkCreateSampler(device_, &si, nullptr, &sampler_), "sampler");
    }
    // Explicit size when both are given; otherwise the short side is renderShortSide
    // and the long side follows the surface aspect (portrait or landscape).
    int w, h;
    if (settings.renderNative) { w = std::max(16, int(windowExtent_.width) / 16 * 16); h = std::max(16, int(windowExtent_.height) / 16 * 16); }   // heavy scenes
    else if (settings.renderWidth > 0 && settings.renderHeight > 0) { w = settings.renderWidth; h = settings.renderHeight; }
    else {
        double aspect = double(windowExtent_.width) / double(std::max(1u, windowExtent_.height));
        int s = std::max(16, settings.renderShortSide);
        if (aspect >= 1.0) { h = s; w = std::max(16, (int)std::lround(s * aspect)); } else { w = s; h = std::max(16, (int)std::lround(s / aspect)); }
    }
    if (offW_ == w && offH_ == h && offscreen_[0].image) return true;
    destroyOffscreen();
    for (auto& img : offscreen_)
        if (!createImage(img, VK_FORMAT_R16G16B16A16_SFLOAT, (uint32_t)w, (uint32_t)h,
                         VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT | VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT, offscreenPass_, err)) return false;
    offW_ = w; offH_ = h; writeIndex_ = 0; lastRendered_ = 1; haveRendered_ = false;
    return allocateBlitSets(err);
}

// Lazily brings the NNAPI frame generator up (or down) to match settings +
// offscreen size. Failure is sticky until the mode, model or size changes.
void VkRenderer::ensureFrameGen() {
    const bool wantFusion = settings.frameGenModel == NEON_FGMODEL_FUSION;
    const bool want = settings.frameGenMode == NEON_FRAMEGEN_NNAPI && settings.divisor() >= 2 && ahbExtEnabled_ && offW_ > 0;
    if (!want) {
        if (fg_) { vkDeviceWaitIdle(device_); destroyFusionResources(); fg_.reset(); }
        if (settings.frameGenMode == NEON_FRAMEGEN_NNAPI && !ahbExtEnabled_ && fgStatus_.empty()) {
            fgStatus_ = "FG unavailable: no AHardwareBuffer import extension";
            LOGE("%s", fgStatus_.c_str());
        }
        fgInitFailed_ = false;
        return;
    }
    // FUSION with contract fuse_down f: the NPU tensors are at the core's resolution (offW/f, offH/f).
    const int fd = (wantFusion && fusionModel_) ? std::max(1, fusionModel_->contract.fuseDown) : 1;
    if (fg_ && fg_->ready() && fg_->width() == offW_ / fd && fg_->height() == offH_ / fd && fg_->isFusion() == wantFusion) return;
    if (fgInitFailed_ && fgFailedModel_ == settings.frameGenModel) return;
    fgInitFailed_ = false; fgCandidates_.clear();
    vkDeviceWaitIdle(device_);
    destroyFusionResources();
    fg_.reset();
    if (generated_.image) { if (generated_.blitSet && descPool_) vkFreeDescriptorSets(device_, descPool_, 1, &generated_.blitSet); destroyImage(generated_); }
    auto fail = [&](const std::string& why) { fgStatus_ = "FG unavailable: " + why; LOGE("%s", fgStatus_.c_str()); destroyFusionResources(); fg_.reset(); fgInitFailed_ = true; fgFailedModel_ = settings.frameGenModel; };
    std::string err;
    if (wantFusion) {
        std::string why;
        if (!fusionModel_) return fail("frameGenModel FUSION but no model in the APK (models/fg → assets fg/)");
        if (!fusionModel_->runtimeSupported(why)) return fail("fusion model: " + why);
        if (!independentBlend_) return fail("GPU lacks independentBlend (the aux render targets need it)");
        if (offW_ % (fd * 2 * fusionModel_->block) || offH_ % (fd * fusionModel_->block))
            return fail("render size " + std::to_string(offW_) + "x" + std::to_string(offH_) + " not divisible by fuse_down*block");
    }
    fg_ = std::make_unique<FrameInterpolator>();
    fg_->setDevicePin(settings.fgDevice);
    if (!fg_->init(device_, phys_, offW_ / fd, offH_ / fd, err, settings.fgPreference, settings.fgBurst, wantFusion ? fusionModel_ : nullptr)) {
        fgStatus_ = fg_->status(); fgCandidates_ = fg_->candidatesJson(); fg_.reset(); fgInitFailed_ = true; fgFailedModel_ = settings.frameGenModel; return;
    }
    // BLEND presents the NPU's HDR average (copied in); FUSION's compose pass writes the LDR frame directly.
    bool ok = wantFusion
        ? createImage(generated_, VK_FORMAT_R8G8B8A8_UNORM, (uint32_t)offW_, (uint32_t)offH_, VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_SAMPLED_BIT |
                      ((dumpCount_ > 0 && !dumpDir_.empty()) ? VK_IMAGE_USAGE_TRANSFER_SRC_BIT : 0), VK_NULL_HANDLE, err)   // dump copies it out
        : createImage(generated_, VK_FORMAT_R16G16B16A16_SFLOAT, (uint32_t)offW_, (uint32_t)offH_, VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT, VK_NULL_HANDLE, err);
    if (!ok || !allocateBlitSets(err) || (wantFusion && !createFusionResources(err))) return fail(err);
    fgPrepared_[0] = fgPrepared_[1] = false;
}

bool VkRenderer::createDeviceBuffer(DevBuffer& b, VkDeviceSize bytes, std::string& err) {
    VkBufferCreateInfo bi{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO}; bi.size = bytes; bi.sharingMode = VK_SHARING_MODE_EXCLUSIVE;
    bi.usage = VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_TRANSFER_SRC_BIT;   // transfer: verification dump
    VK_TRY(vkCreateBuffer(device_, &bi, nullptr, &b.buf), "fg buffer");
    VkMemoryRequirements mr; vkGetBufferMemoryRequirements(device_, b.buf, &mr);
    VkMemoryAllocateInfo ai{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO}; ai.allocationSize = mr.size; ai.memoryTypeIndex = memoryType(mr.memoryTypeBits, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT);
    VK_TRY(vkAllocateMemory(device_, &ai, nullptr, &b.mem), "fg buffer memory");
    VK_TRY(vkBindBufferMemory(device_, b.buf, b.mem, 0), "fg buffer bind");
    return true;
}

// Scene pipelines with the two auxiliary attachments (port of the Metal capture pipelines): attachment 0 as the
// plain pipeline (additive for instances, opaque for the grid); attachments 1/2 blend with source alpha = SDF core
// coverage (front-most core overwrites) while alpha accumulates the overlap count.
VkPipeline VkRenderer::buildAuxPipeline(const uint32_t* vs, size_t vsz, const uint32_t* fs, size_t fsz, VkPipelineLayout layout, bool additiveColor) {
    VkShaderModule vm = module(vs, vsz), fm = module(fs, fsz);
    VkPipeline out = VK_NULL_HANDLE;
    if (vm && fm) {
        VkPipelineShaderStageCreateInfo st[2]{};
        st[0] = {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, nullptr, 0, VK_SHADER_STAGE_VERTEX_BIT, vm, "main", nullptr};
        st[1] = {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, nullptr, 0, VK_SHADER_STAGE_FRAGMENT_BIT, fm, "main", nullptr};
        VkPipelineVertexInputStateCreateInfo vi{VK_STRUCTURE_TYPE_PIPELINE_VERTEX_INPUT_STATE_CREATE_INFO};
        VkPipelineInputAssemblyStateCreateInfo ia{VK_STRUCTURE_TYPE_PIPELINE_INPUT_ASSEMBLY_STATE_CREATE_INFO}; ia.topology = VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST;
        VkPipelineViewportStateCreateInfo vp{VK_STRUCTURE_TYPE_PIPELINE_VIEWPORT_STATE_CREATE_INFO}; vp.viewportCount = 1; vp.scissorCount = 1;
        VkPipelineRasterizationStateCreateInfo rs{VK_STRUCTURE_TYPE_PIPELINE_RASTERIZATION_STATE_CREATE_INFO}; rs.polygonMode = VK_POLYGON_MODE_FILL; rs.cullMode = VK_CULL_MODE_NONE; rs.lineWidth = 1.0f;
        VkPipelineMultisampleStateCreateInfo ms{VK_STRUCTURE_TYPE_PIPELINE_MULTISAMPLE_STATE_CREATE_INFO}; ms.rasterizationSamples = VK_SAMPLE_COUNT_1_BIT;
        VkPipelineColorBlendAttachmentState ba[3]{};
        ba[0].colorWriteMask = 0xF; ba[0].blendEnable = additiveColor ? VK_TRUE : VK_FALSE;
        ba[0].srcColorBlendFactor = ba[0].dstColorBlendFactor = ba[0].srcAlphaBlendFactor = ba[0].dstAlphaBlendFactor = VK_BLEND_FACTOR_ONE;
        ba[0].colorBlendOp = ba[0].alphaBlendOp = VK_BLEND_OP_ADD;
        for (int i = 1; i < 3; ++i) {
            ba[i].colorWriteMask = 0xF; ba[i].blendEnable = VK_TRUE;
            ba[i].srcColorBlendFactor = VK_BLEND_FACTOR_SRC_ALPHA; ba[i].dstColorBlendFactor = VK_BLEND_FACTOR_ONE_MINUS_SRC_ALPHA;
            ba[i].srcAlphaBlendFactor = VK_BLEND_FACTOR_ONE; ba[i].dstAlphaBlendFactor = VK_BLEND_FACTOR_ONE;
            ba[i].colorBlendOp = ba[i].alphaBlendOp = VK_BLEND_OP_ADD;
        }
        VkPipelineColorBlendStateCreateInfo cb{VK_STRUCTURE_TYPE_PIPELINE_COLOR_BLEND_STATE_CREATE_INFO}; cb.attachmentCount = 3; cb.pAttachments = ba;
        VkDynamicState dyn[2] = {VK_DYNAMIC_STATE_VIEWPORT, VK_DYNAMIC_STATE_SCISSOR};
        VkPipelineDynamicStateCreateInfo ds{VK_STRUCTURE_TYPE_PIPELINE_DYNAMIC_STATE_CREATE_INFO}; ds.dynamicStateCount = 2; ds.pDynamicStates = dyn;
        VkGraphicsPipelineCreateInfo gp{VK_STRUCTURE_TYPE_GRAPHICS_PIPELINE_CREATE_INFO}; gp.stageCount = 2; gp.pStages = st; gp.pVertexInputState = &vi; gp.pInputAssemblyState = &ia;
        gp.pViewportState = &vp; gp.pRasterizationState = &rs; gp.pMultisampleState = &ms; gp.pColorBlendState = &cb; gp.pDynamicState = &ds; gp.layout = layout; gp.renderPass = offscreenAuxPass_;
        if (vkCreateGraphicsPipelines(device_, VK_NULL_HANDLE, 1, &gp, nullptr, &out) != VK_SUCCESS) out = VK_NULL_HANDLE;
    }
    if (vm) vkDestroyShaderModule(device_, vm, nullptr);
    if (fm) vkDestroyShaderModule(device_, fm, nullptr);
    return out;
}

VkPipeline VkRenderer::buildComputePipeline(const uint32_t* cs, size_t csz, VkPipelineLayout layout) {
    VkShaderModule m = module(cs, csz);
    if (!m) return VK_NULL_HANDLE;
    VkComputePipelineCreateInfo ci{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
    ci.stage = {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, nullptr, 0, VK_SHADER_STAGE_COMPUTE_BIT, m, "main", nullptr};
    ci.layout = layout;
    VkPipeline out = VK_NULL_HANDLE;
    if (vkCreateComputePipelines(device_, VK_NULL_HANDLE, 1, &ci, nullptr, &out) != VK_SUCCESS) out = VK_NULL_HANDLE;
    vkDestroyShaderModule(device_, m, nullptr);
    return out;
}

// Everything the FUSION generator needs besides the NNAPI buffers: aux targets + render pass + framebuffers +
// pipelines, the per-frame LDR/plane buffers, and the compute descriptor sets for both ping-pong slots.
bool VkRenderer::createFusionResources(std::string& err) {
    const uint32_t w = (uint32_t)offW_, h = (uint32_t)offH_;
    {
        VkAttachmentDescription att[3]{};
        const VkFormat fmts[3] = {VK_FORMAT_R16G16B16A16_SFLOAT, VK_FORMAT_R16G16B16A16_SFLOAT, VK_FORMAT_R16G16_SFLOAT};
        for (int i = 0; i < 3; ++i) {
            att[i].format = fmts[i]; att[i].samples = VK_SAMPLE_COUNT_1_BIT;
            att[i].loadOp = VK_ATTACHMENT_LOAD_OP_CLEAR; att[i].storeOp = VK_ATTACHMENT_STORE_OP_STORE;
            att[i].stencilLoadOp = VK_ATTACHMENT_LOAD_OP_DONT_CARE; att[i].stencilStoreOp = VK_ATTACHMENT_STORE_OP_DONT_CARE;
            att[i].initialLayout = VK_IMAGE_LAYOUT_UNDEFINED; att[i].finalLayout = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL;
        }
        VkAttachmentReference refs[3] = {{0, VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL}, {1, VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL}, {2, VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL}};
        VkSubpassDescription sub{}; sub.pipelineBindPoint = VK_PIPELINE_BIND_POINT_GRAPHICS; sub.colorAttachmentCount = 3; sub.pColorAttachments = refs;
        VkSubpassDependency deps[2]{};
        deps[0].srcSubpass = VK_SUBPASS_EXTERNAL; deps[0].dstSubpass = 0;
        deps[0].srcStageMask = VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT | VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT; deps[0].srcAccessMask = VK_ACCESS_SHADER_READ_BIT;
        deps[0].dstStageMask = VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT; deps[0].dstAccessMask = VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT;
        deps[1].srcSubpass = 0; deps[1].dstSubpass = VK_SUBPASS_EXTERNAL;
        deps[1].srcStageMask = VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT; deps[1].srcAccessMask = VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT;
        deps[1].dstStageMask = VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT | VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT; deps[1].dstAccessMask = VK_ACCESS_SHADER_READ_BIT;
        VkRenderPassCreateInfo rp{VK_STRUCTURE_TYPE_RENDER_PASS_CREATE_INFO}; rp.attachmentCount = 3; rp.pAttachments = att; rp.subpassCount = 1; rp.pSubpasses = &sub; rp.dependencyCount = 2; rp.pDependencies = deps;
        VK_TRY(vkCreateRenderPass(device_, &rp, nullptr, &offscreenAuxPass_), "aux render pass");
    }
    // The verification dump copies the aux targets out (recordDumpPre): transfer-source usage only while a dump is
    // armed, so benchmark runs keep the images exactly as before.
    const VkImageUsageFlags dumpUsage = (dumpCount_ > 0 && !dumpDir_.empty()) ? VK_IMAGE_USAGE_TRANSFER_SRC_BIT : 0;
    if (!createImage(auxMotion_, VK_FORMAT_R16G16B16A16_SFLOAT, w, h, VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT | VK_IMAGE_USAGE_SAMPLED_BIT | dumpUsage, VK_NULL_HANDLE, err) ||
        !createImage(auxClass_, VK_FORMAT_R16G16_SFLOAT, w, h, VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT | VK_IMAGE_USAGE_SAMPLED_BIT | dumpUsage, VK_NULL_HANDLE, err)) return false;
    for (int i = 0; i < 2; ++i) {
        VkImageView views[3] = {offscreen_[i].view, auxMotion_.view, auxClass_.view};
        VkFramebufferCreateInfo fi{VK_STRUCTURE_TYPE_FRAMEBUFFER_CREATE_INFO}; fi.renderPass = offscreenAuxPass_; fi.attachmentCount = 3; fi.pAttachments = views; fi.width = w; fi.height = h; fi.layers = 1;
        VK_TRY(vkCreateFramebuffer(device_, &fi, nullptr, &auxFb_[i]), "aux framebuffer");
    }
    gridAuxPipe_ = buildAuxPipeline(grid_vert_spv, grid_vert_spv_size, grid_aux_frag_spv, grid_aux_frag_spv_size, gridLayout_, false);
    instAuxPipe_ = buildAuxPipeline(instances_aux_vert_spv, instances_aux_vert_spv_size, instances_aux_frag_spv, instances_aux_frag_spv_size, instLayout_, true);
    if (!gridAuxPipe_ || !instAuxPipe_) { err = "aux pipelines"; return false; }
    gridLitAuxPipe_ = buildAuxPipeline(grid_vert_spv, grid_vert_spv_size, grid_lit_aux_frag_spv, grid_lit_aux_frag_spv_size, gridLitLayout_, false);
    if (!gridLitAuxPipe_) { err = "lit aux pipeline"; return false; }

    // Compute: set layouts (prep: 3 samplers + ldr/mv/aux; pack: ldr ×2, mv ×2, x, aux ×2; compose: ldr ×2, mv ×2, y + storage image).
    auto layout = [&](std::vector<VkDescriptorType> types, VkDescriptorSetLayout& out) -> bool {
        std::vector<VkDescriptorSetLayoutBinding> b(types.size());
        for (size_t i = 0; i < types.size(); ++i) b[i] = {uint32_t(i), types[i], 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr};
        VkDescriptorSetLayoutCreateInfo li{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO}; li.bindingCount = uint32_t(b.size()); li.pBindings = b.data();
        return vkCreateDescriptorSetLayout(device_, &li, nullptr, &out) == VK_SUCCESS;
    };
    const VkDescriptorType SMP = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, BUF = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, IMG = VK_DESCRIPTOR_TYPE_STORAGE_IMAGE;
    if (!layout({SMP, SMP, SMP, BUF, BUF, BUF}, prepSetLayout_) || !layout({BUF, BUF, BUF, BUF, BUF, BUF, BUF}, packSetLayout_) || !layout({BUF, BUF, BUF, BUF, BUF, IMG}, composeSetLayout_)) { err = "fg set layouts"; return false; }
    VkPushConstantRange pcr{VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof(FgParams)};
    auto plLayout = [&](VkDescriptorSetLayout sl, VkPipelineLayout& out) -> bool {
        VkPipelineLayoutCreateInfo pl{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO}; pl.setLayoutCount = 1; pl.pSetLayouts = &sl; pl.pushConstantRangeCount = 1; pl.pPushConstantRanges = &pcr;
        return vkCreatePipelineLayout(device_, &pl, nullptr, &out) == VK_SUCCESS;
    };
    if (!plLayout(prepSetLayout_, prepLayout_) || !plLayout(packSetLayout_, packLayout_) || !plLayout(composeSetLayout_, composeLayout_)) { err = "fg pipeline layouts"; return false; }
    prepPipe_ = buildComputePipeline(fg_prep_comp_spv, fg_prep_comp_spv_size, prepLayout_);
    packPipe_ = buildComputePipeline(fg_pack_comp_spv, fg_pack_comp_spv_size, packLayout_);
    composePipe_ = buildComputePipeline(fg_compose_comp_spv, fg_compose_comp_spv_size, composeLayout_);
    if (!prepPipe_ || !packPipe_ || !composePipe_) { err = "fg compute pipelines"; return false; }

    for (int i = 0; i < 2; ++i)
        for (DevBuffer* b : {&ldrBuf_[i], &mvBuf_[i], &auxBuf_[i]}) if (!createDeviceBuffer(*b, VkDeviceSize(w) * h * 4, err)) return false;

    VkDescriptorPoolSize sizes[3] = {{SMP, 6}, {BUF, 2 * (3 + 7 + 5)}, {IMG, 2}};
    VkDescriptorPoolCreateInfo pi{VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO}; pi.maxSets = 6; pi.poolSizeCount = 3; pi.pPoolSizes = sizes;
    VK_TRY(vkCreateDescriptorPool(device_, &pi, nullptr, &fgPool_), "fg descriptor pool");
    for (int s = 0; s < 2; ++s) {
        VkDescriptorSetLayout sls[3] = {prepSetLayout_, packSetLayout_, composeSetLayout_};
        VkDescriptorSet sets[3];
        VkDescriptorSetAllocateInfo ai{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO}; ai.descriptorPool = fgPool_; ai.descriptorSetCount = 3; ai.pSetLayouts = sls;
        VK_TRY(vkAllocateDescriptorSets(device_, &ai, sets), "fg descriptor sets");
        prepSet_[s] = sets[0]; packSet_[s] = sets[1]; composeSet_[s] = sets[2];
        const int prev = 1 - s;   // strict ping-pong: the frame before slot s's frame lives in the other slot
        VkDescriptorImageInfo imgs[3] = {{sampler_, offscreen_[s].view, VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL},
                                         {sampler_, auxMotion_.view, VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL},
                                         {sampler_, auxClass_.view, VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL}};
        VkDescriptorImageInfo outImg{VK_NULL_HANDLE, generated_.view, VK_IMAGE_LAYOUT_GENERAL};
        VkDescriptorBufferInfo prepBufs[3] = {{ldrBuf_[s].buf, 0, VK_WHOLE_SIZE}, {mvBuf_[s].buf, 0, VK_WHOLE_SIZE}, {auxBuf_[s].buf, 0, VK_WHOLE_SIZE}};
        VkDescriptorBufferInfo inBufs[4] = {{ldrBuf_[prev].buf, 0, VK_WHOLE_SIZE}, {ldrBuf_[s].buf, 0, VK_WHOLE_SIZE}, {mvBuf_[prev].buf, 0, VK_WHOLE_SIZE}, {mvBuf_[s].buf, 0, VK_WHOLE_SIZE}};
        VkDescriptorBufferInfo auxBufs[2] = {{auxBuf_[prev].buf, 0, VK_WHOLE_SIZE}, {auxBuf_[s].buf, 0, VK_WHOLE_SIZE}};
        VkDescriptorBufferInfo xBuf{fg_->inputBuffer(0), 0, fg_->inputBytes()}, yBuf{fg_->outputBuffer(), 0, fg_->outputBytes()};
        std::vector<VkWriteDescriptorSet> wr;
        auto wImg = [&](VkDescriptorSet set, uint32_t b, VkDescriptorType t, const VkDescriptorImageInfo* ii) { VkWriteDescriptorSet x{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET}; x.dstSet = set; x.dstBinding = b; x.descriptorCount = 1; x.descriptorType = t; x.pImageInfo = ii; wr.push_back(x); };
        auto wBuf = [&](VkDescriptorSet set, uint32_t b, const VkDescriptorBufferInfo* bi) { VkWriteDescriptorSet x{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET}; x.dstSet = set; x.dstBinding = b; x.descriptorCount = 1; x.descriptorType = BUF; x.pBufferInfo = bi; wr.push_back(x); };
        for (uint32_t b = 0; b < 3; ++b) wImg(prepSet_[s], b, SMP, &imgs[b]);
        for (uint32_t b = 0; b < 3; ++b) wBuf(prepSet_[s], 3 + b, &prepBufs[b]);
        for (uint32_t b = 0; b < 4; ++b) { wBuf(packSet_[s], b, &inBufs[b]); wBuf(composeSet_[s], b, &inBufs[b]); }
        wBuf(packSet_[s], 4, &xBuf); wBuf(packSet_[s], 5, &auxBufs[0]); wBuf(packSet_[s], 6, &auxBufs[1]);
        wBuf(composeSet_[s], 4, &yBuf);
        wImg(composeSet_[s], 5, IMG, &outImg);
        vkUpdateDescriptorSets(device_, uint32_t(wr.size()), wr.data(), 0, nullptr);
    }
    return true;
}

bool VkRenderer::ensureDumpStaging(std::string& err) {
    if (dumpMapped_) return true;
    const VkDeviceSize px = VkDeviceSize(offW_) * VkDeviceSize(offH_);
    DumpLayout& L = dumpLayout_;
    VkDeviceSize o = 0;
    auto take = [&](VkDeviceSize bytes) { VkDeviceSize at = o; o += (bytes + 255) & ~VkDeviceSize(255); return at; };
    L.f0 = take(px * 4); L.f1 = take(px * 4); L.mv0 = take(px * 4); L.mv1 = take(px * 4); L.aux0 = take(px * 4); L.aux1 = take(px * 4);
    L.auxMotion = take(px * 8); L.auxClass = take(px * 4);
    L.x = take(fg_->inputBytes()); L.y = take(fg_->outputBytes()); L.gen = take(px * 4); L.total = o;
    VkBufferCreateInfo bi{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO}; bi.size = L.total; bi.usage = VK_BUFFER_USAGE_TRANSFER_DST_BIT; bi.sharingMode = VK_SHARING_MODE_EXCLUSIVE;
    VK_TRY(vkCreateBuffer(device_, &bi, nullptr, &dumpStaging_.buf), "dump staging");
    VkMemoryRequirements mr; vkGetBufferMemoryRequirements(device_, dumpStaging_.buf, &mr);
    VkMemoryAllocateInfo ai{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO}; ai.allocationSize = mr.size;
    ai.memoryTypeIndex = memoryType(mr.memoryTypeBits, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);
    VK_TRY(vkAllocateMemory(device_, &ai, nullptr, &dumpStaging_.mem), "dump staging memory");
    VK_TRY(vkBindBufferMemory(device_, dumpStaging_.buf, dumpStaging_.mem, 0), "dump staging bind");
    VK_TRY(vkMapMemory(device_, dumpStaging_.mem, 0, VK_WHOLE_SIZE, 0, &dumpMapped_), "dump staging map");
    return true;
}

void VkRenderer::destroyDumpStaging() {
    if (!device_) return;
    if (dumpMapped_) { vkUnmapMemory(device_, dumpStaging_.mem); dumpMapped_ = nullptr; }
    if (dumpStaging_.buf) vkDestroyBuffer(device_, dumpStaging_.buf, nullptr);
    if (dumpStaging_.mem) vkFreeMemory(device_, dumpStaging_.mem, nullptr);
    dumpStaging_ = DevBuffer{};
}

// Same files and meta keys as FrameGenerator.writeDump on iOS; x/y are NHWC space-to-depth (CRD) here.
void VkRenderer::writeDump(uint64_t generatedTick, int prev, int cur, double fgMs, const float bgMv[2], float tickS, float bornWindow, float lifeS) {
    char name[32]; std::snprintf(name, sizeof name, "gen-%06llu", (unsigned long long)generatedTick);
    const std::string dir = dumpDir_ + "/" + name;
    std::error_code ec; std::filesystem::create_directories(dir, ec);
    const DumpLayout& L = dumpLayout_;
    const VkDeviceSize px = VkDeviceSize(offW_) * VkDeviceSize(offH_);
    bool ok = !ec;
    auto put = [&](const char* file, VkDeviceSize off, VkDeviceSize bytes) {
        std::ofstream o(dir + "/" + file, std::ios::binary);
        o.write(static_cast<const char*>(dumpMapped_) + off, std::streamsize(bytes));
        ok = ok && bool(o);
    };
    // p*.f16 keep the dump's (and the pre-2026-10-03 runtime's) 8 halfs per pixel, rebuilt from mv, the ldr alpha bits and
    // aux (prep writes aux whenever a dump is armed).
    auto putPlanes = [&](const char* file, VkDeviceSize ldrOff, VkDeviceSize mvOff, VkDeviceSize auxOff) {
        const uint8_t* base = static_cast<const uint8_t*>(dumpMapped_);
        const uint32_t* l = reinterpret_cast<const uint32_t*>(base + ldrOff);
        const uint16_t* mv = reinterpret_cast<const uint16_t*>(base + mvOff);
        const uint16_t* ax = reinterpret_cast<const uint16_t*>(base + auxOff);
        std::vector<uint16_t> out(size_t(px) * 8);
        for (size_t i = 0; i < size_t(px); ++i) {
            out[8 * i] = mv[2 * i]; out[8 * i + 1] = mv[2 * i + 1];
            for (int k = 0; k < 4; ++k) out[8 * i + 2 + k] = ((l[i] >> (24 + k)) & 1u) ? 0x3C00 : 0;   // fp16 1.0 / 0.0
            out[8 * i + 6] = ax[2 * i]; out[8 * i + 7] = ax[2 * i + 1];
        }
        std::ofstream o(dir + "/" + file, std::ios::binary);
        o.write(reinterpret_cast<const char*>(out.data()), std::streamsize(out.size() * 2));
        ok = ok && bool(o);
    };
    put("f0.rgba8", L.f0, px * 4); put("f1.rgba8", L.f1, px * 4);
    putPlanes("p0.f16", L.f0, L.mv0, L.aux0); putPlanes("p1.f16", L.f1, L.mv1, L.aux1);
    put("aux1_motion.f16", L.auxMotion, px * 8); put("aux1_class.f16", L.auxClass, px * 4);
    put("x.f16", L.x, fg_->inputBytes()); put("y.f16", L.y, fg_->outputBytes()); put("gen.rgba8", L.gen, px * 4);
    const neonrt::FusionCoreModel& m = *fg_->fusion();
    char meta[1536];
    std::snprintf(meta, sizeof meta,
        "{\"generatedTick\": %llu, \"tick0\": %llu, \"tick1\": %llu, \"width\": %d, \"height\": %d, \"cin\": %d, \"block\": %d, \"fuseDown\": %d,\n"
        " \"xLayout\": \"nhwc_s2d_crd\", \"xRowStride\": %d, \"yRowStride\": %d, \"exposure\": %.9g, \"bgMv\": [%.9g, %.9g],\n"
        " \"tickS\": %.9g, \"bornWindow\": %.9g, \"lifeS\": %.9g, \"fgMs\": %.4f,\n"
        " \"layout\": \"f*.rgba8 = RGBA8 per pixel as presented (alpha = the binary planes as bits 0..3: born, dying, particle, solid); p*.f16 = 8 halfs per pixel (mv_x, mv_y, born, dying, particle, solid, youth, doom); aux1_* = frame t+1 aux targets (motion rgba16f, class rg16f); x/y = NNAPI tensors NHWC [1, H/(fuseDown*block), W/(fuseDown*block), C*block*block] fp16, channel c*block*block + dy*block + dx; gen.rgba8 = presented generated frame\",\n"
        " \"frameGenBackend\": ",
        (unsigned long long)generatedTick, (unsigned long long)slotTick_[prev], (unsigned long long)slotTick_[cur], offW_, offH_, m.cin, m.block, std::max(1, m.contract.fuseDown),
        offW_, offW_, settings.exposure, bgMv[0], bgMv[1], tickS, bornWindow, lifeS, fgMs);
    std::ofstream mo(dir + "/meta.json");
    mo << meta << fgInfoJson() << "}\n";
    ok = ok && bool(mo);
    ++dumped_;
    __android_log_print(ANDROID_LOG_INFO, "NeonSwarmFG", "fg dump %s: %s (ticks %llu -> %llu <- %llu)", ok ? "written" : "FAILED", dir.c_str(),
                        (unsigned long long)slotTick_[prev], (unsigned long long)generatedTick, (unsigned long long)slotTick_[cur]);
    if (!ok) dumped_ = dumpCount_;
}

std::string VkRenderer::statsJson(const std::vector<double>& v) {   // like iOS FrameGenerator.infoJSON stats
    std::vector<double> s = v; std::sort(s.begin(), s.end());
    double mean = 0; for (double x : s) mean += x; mean /= double(s.size());
    char b[192];
    std::snprintf(b, sizeof b, "{\"count\":%zu,\"p50\":%.3f,\"p95\":%.3f,\"mean\":%.3f,\"min\":%.3f,\"max\":%.3f}",
                  s.size(), s[s.size() / 2], s[std::min(s.size() - 1, s.size() * 95 / 100)], mean, s[0], s[s.size() - 1]);
    return b;
}

std::string VkRenderer::profileJson() const {   // {"pack": {"count","p50","p95","mean","min","max"}, …} like iOS gpuProfileMs
    std::string j = "{";
    for (const auto& [name, v] : fgPassMs_) j += (j.size() > 1 ? ",\"" : "\"") + name + "\":" + statsJson(v);
    return j + "}";
}

void VkRenderer::destroyFusionResources() {
    if (!device_) return;
    destroyDumpStaging();
    if (fgPool_) { vkDestroyDescriptorPool(device_, fgPool_, nullptr); fgPool_ = VK_NULL_HANDLE; }
    for (int i = 0; i < 2; ++i) { prepSet_[i] = packSet_[i] = composeSet_[i] = VK_NULL_HANDLE; }
    for (DevBuffer* b : {&ldrBuf_[0], &ldrBuf_[1], &mvBuf_[0], &mvBuf_[1], &auxBuf_[0], &auxBuf_[1]}) {
        if (b->buf) vkDestroyBuffer(device_, b->buf, nullptr);
        if (b->mem) vkFreeMemory(device_, b->mem, nullptr);
        *b = DevBuffer{};
    }
    for (VkPipeline* p : {&prepPipe_, &packPipe_, &composePipe_, &gridAuxPipe_, &instAuxPipe_, &gridLitAuxPipe_}) { if (*p) vkDestroyPipeline(device_, *p, nullptr); *p = VK_NULL_HANDLE; }
    for (VkPipelineLayout* l : {&prepLayout_, &packLayout_, &composeLayout_}) { if (*l) vkDestroyPipelineLayout(device_, *l, nullptr); *l = VK_NULL_HANDLE; }
    for (VkDescriptorSetLayout* l : {&prepSetLayout_, &packSetLayout_, &composeSetLayout_}) { if (*l) vkDestroyDescriptorSetLayout(device_, *l, nullptr); *l = VK_NULL_HANDLE; }
    for (auto& fb : auxFb_) { if (fb) vkDestroyFramebuffer(device_, fb, nullptr); fb = VK_NULL_HANDLE; }
    destroyImage(auxMotion_); destroyImage(auxClass_);
    if (offscreenAuxPass_) { vkDestroyRenderPass(device_, offscreenAuxPass_, nullptr); offscreenAuxPass_ = VK_NULL_HANDLE; }
    fgPrepared_[0] = fgPrepared_[1] = false;
}

void VkRenderer::destroyOffscreen() {
    if (!device_) return;
    vkDeviceWaitIdle(device_);
    for (auto& img : offscreen_) { if (img.blitSet && descPool_) { vkFreeDescriptorSets(device_, descPool_, 1, &img.blitSet); } destroyImage(img); }
    if (generated_.blitSet && descPool_) vkFreeDescriptorSets(device_, descPool_, 1, &generated_.blitSet);
    destroyImage(generated_);
    destroyFusionResources();            // framebuffers/descriptor sets reference the offscreen images
    destroyEffects();                    // sized to the offscreen images
    fg_.reset(); fgInitFailed_ = false;   // buffers are sized to the offscreen images
    offW_ = offH_ = 0;
}

VkShaderModule VkRenderer::module(const uint32_t* code, size_t bytes) const {
    VkShaderModuleCreateInfo ci{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO}; ci.codeSize = bytes; ci.pCode = code;
    VkShaderModule m = VK_NULL_HANDLE; vkCreateShaderModule(device_, &ci, nullptr, &m); return m;
}

bool VkRenderer::createPipelines(std::string& err) {
    // Descriptor set layouts + pool
    VkDescriptorSetLayoutBinding ssboB{0, VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 1, VK_SHADER_STAGE_VERTEX_BIT | VK_SHADER_STAGE_FRAGMENT_BIT, nullptr};   // + the lit grid's light loop
    VkDescriptorSetLayoutCreateInfo li{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO}; li.bindingCount = 1; li.pBindings = &ssboB;
    VK_TRY(vkCreateDescriptorSetLayout(device_, &li, nullptr, &ssboLayout_), "ssbo layout");
    VkDescriptorSetLayoutBinding sampB{0, VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, 1, VK_SHADER_STAGE_FRAGMENT_BIT, nullptr};
    li.pBindings = &sampB;
    VK_TRY(vkCreateDescriptorSetLayout(device_, &li, nullptr, &samplerLayout_), "sampler layout");
    // Sampler sets: 2 offscreen + generated (+1 spare) + the effects' light buffer and up to 8 bloom levels.
    VkDescriptorPoolSize sizes[2] = { {VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, kFramesInFlight}, {VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, 4 + 1 + 8} };
    VkDescriptorPoolCreateInfo pi{VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO}; pi.flags = VK_DESCRIPTOR_POOL_CREATE_FREE_DESCRIPTOR_SET_BIT; pi.maxSets = kFramesInFlight + 4 + 1 + 8; pi.poolSizeCount = 2; pi.pPoolSizes = sizes;
    VK_TRY(vkCreateDescriptorPool(device_, &pi, nullptr, &descPool_), "descriptor pool");

    // Pipeline layouts (push constants carry the uniforms)
    VkPushConstantRange frameRange{VK_SHADER_STAGE_VERTEX_BIT | VK_SHADER_STAGE_FRAGMENT_BIT, 0, sizeof(FrameUniforms)};
    VkPushConstantRange blitRange{VK_SHADER_STAGE_FRAGMENT_BIT, 0, sizeof(BlitUniforms)};
    VkPipelineLayoutCreateInfo pl{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
    pl.pushConstantRangeCount = 1; pl.pPushConstantRanges = &frameRange;
    VK_TRY(vkCreatePipelineLayout(device_, &pl, nullptr, &gridLayout_), "grid layout");
    pl.setLayoutCount = 1; pl.pSetLayouts = &ssboLayout_;
    VK_TRY(vkCreatePipelineLayout(device_, &pl, nullptr, &instLayout_), "instances layout");
    pl.pSetLayouts = &samplerLayout_; pl.pPushConstantRanges = &blitRange;
    VK_TRY(vkCreatePipelineLayout(device_, &pl, nullptr, &blitLayout_), "blit layout");

    auto build = [&](const uint32_t* vs, size_t vsz, const uint32_t* fs, size_t fsz, VkPipelineLayout layout, VkRenderPass pass, bool additive, VkPipeline& out) -> bool {
        VkShaderModule vm = module(vs, vsz), fm = module(fs, fsz);
        if (!vm || !fm) { err = "shader module"; return false; }
        VkPipelineShaderStageCreateInfo st[2]{};
        st[0] = {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, nullptr, 0, VK_SHADER_STAGE_VERTEX_BIT, vm, "main", nullptr};
        st[1] = {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, nullptr, 0, VK_SHADER_STAGE_FRAGMENT_BIT, fm, "main", nullptr};
        VkPipelineVertexInputStateCreateInfo vi{VK_STRUCTURE_TYPE_PIPELINE_VERTEX_INPUT_STATE_CREATE_INFO};
        VkPipelineInputAssemblyStateCreateInfo ia{VK_STRUCTURE_TYPE_PIPELINE_INPUT_ASSEMBLY_STATE_CREATE_INFO}; ia.topology = VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST;
        VkPipelineViewportStateCreateInfo vp{VK_STRUCTURE_TYPE_PIPELINE_VIEWPORT_STATE_CREATE_INFO}; vp.viewportCount = 1; vp.scissorCount = 1;
        VkPipelineRasterizationStateCreateInfo rs{VK_STRUCTURE_TYPE_PIPELINE_RASTERIZATION_STATE_CREATE_INFO}; rs.polygonMode = VK_POLYGON_MODE_FILL; rs.cullMode = VK_CULL_MODE_NONE; rs.lineWidth = 1.0f;
        VkPipelineMultisampleStateCreateInfo ms{VK_STRUCTURE_TYPE_PIPELINE_MULTISAMPLE_STATE_CREATE_INFO}; ms.rasterizationSamples = VK_SAMPLE_COUNT_1_BIT;
        VkPipelineColorBlendAttachmentState ba{}; ba.colorWriteMask = 0xF; ba.blendEnable = additive ? VK_TRUE : VK_FALSE;
        ba.srcColorBlendFactor = ba.dstColorBlendFactor = ba.srcAlphaBlendFactor = ba.dstAlphaBlendFactor = VK_BLEND_FACTOR_ONE;
        ba.colorBlendOp = ba.alphaBlendOp = VK_BLEND_OP_ADD;
        VkPipelineColorBlendStateCreateInfo cb{VK_STRUCTURE_TYPE_PIPELINE_COLOR_BLEND_STATE_CREATE_INFO}; cb.attachmentCount = 1; cb.pAttachments = &ba;
        VkDynamicState dyn[2] = {VK_DYNAMIC_STATE_VIEWPORT, VK_DYNAMIC_STATE_SCISSOR};
        VkPipelineDynamicStateCreateInfo ds{VK_STRUCTURE_TYPE_PIPELINE_DYNAMIC_STATE_CREATE_INFO}; ds.dynamicStateCount = 2; ds.pDynamicStates = dyn;
        VkGraphicsPipelineCreateInfo gp{VK_STRUCTURE_TYPE_GRAPHICS_PIPELINE_CREATE_INFO}; gp.stageCount = 2; gp.pStages = st; gp.pVertexInputState = &vi; gp.pInputAssemblyState = &ia;
        gp.pViewportState = &vp; gp.pRasterizationState = &rs; gp.pMultisampleState = &ms; gp.pColorBlendState = &cb; gp.pDynamicState = &ds; gp.layout = layout; gp.renderPass = pass;
        VkResult r = vkCreateGraphicsPipelines(device_, VK_NULL_HANDLE, 1, &gp, nullptr, &out);
        vkDestroyShaderModule(device_, vm, nullptr); vkDestroyShaderModule(device_, fm, nullptr);
        if (r != VK_SUCCESS) { err = "pipeline " + std::to_string((int)r); return false; }
        return true;
    };
    if (!build(grid_vert_spv, grid_vert_spv_size, grid_frag_spv, grid_frag_spv_size, gridLayout_, offscreenPass_, false, gridPipe_)) return false;
    if (!build(instances_vert_spv, instances_vert_spv_size, instances_frag_spv, instances_frag_spv_size, instLayout_, offscreenPass_, true, instPipe_)) return false;
    if (!build(blit_vert_spv, blit_vert_spv_size, blit_frag_spv, blit_frag_spv_size, blitLayout_, presentPass_, false, blitPipe_)) return false;

    // Render-cost effects (cheap to build, used only when a config turns them on). Lights: instances SSBO + FrameUniforms
    // and the light block; lit grid: the light buffer as a sampler (set 0), the instances (set 1, per-pixel light loop)
    // + FrameUniforms and the light block; bloom: a sampler + BloomPush.
    VkPushConstantRange lightRange{VK_SHADER_STAGE_VERTEX_BIT, 0, sizeof(LightPush)};
    VkPushConstantRange litRange{VK_SHADER_STAGE_VERTEX_BIT | VK_SHADER_STAGE_FRAGMENT_BIT, 0, sizeof(LightPush)};
    const VkDescriptorSetLayout litSets[2] = {samplerLayout_, ssboLayout_};
    VkPushConstantRange bloomRange{VK_SHADER_STAGE_FRAGMENT_BIT, 0, sizeof(BloomPush)};
    pl.setLayoutCount = 1; pl.pSetLayouts = &ssboLayout_; pl.pPushConstantRanges = &lightRange;
    VK_TRY(vkCreatePipelineLayout(device_, &pl, nullptr, &lightLayout_), "lights layout");
    pl.setLayoutCount = 2; pl.pSetLayouts = litSets; pl.pPushConstantRanges = &litRange;
    VK_TRY(vkCreatePipelineLayout(device_, &pl, nullptr, &gridLitLayout_), "lit grid layout");
    pl.setLayoutCount = 1; pl.pSetLayouts = &samplerLayout_; pl.pPushConstantRanges = &bloomRange;
    VK_TRY(vkCreatePipelineLayout(device_, &pl, nullptr, &bloomLayout_), "bloom layout");
    if (!build(lights_vert_spv, lights_vert_spv_size, lights_frag_spv, lights_frag_spv_size, lightLayout_, offscreenPass_, true, lightPipe_)) return false;
    if (!build(grid_vert_spv, grid_vert_spv_size, grid_lit_frag_spv, grid_lit_frag_spv_size, gridLitLayout_, offscreenPass_, false, gridLitPipe_)) return false;
    if (!build(blit_vert_spv, blit_vert_spv_size, bloom_down_frag_spv, bloom_down_frag_spv_size, bloomLayout_, offscreenPass_, false, bloomDownPipe_)) return false;
    if (!build(blit_vert_spv, blit_vert_spv_size, bloom_up_frag_spv, bloom_up_frag_spv_size, bloomLayout_, loadPass_, true, bloomUpPipe_)) return false;
    return true;
}

// One combined-image-sampler set (the shared linear/clamp sampler) for an effects image.
bool VkRenderer::allocSamplerSet(Image& img, std::string& err) {
    VkDescriptorSetAllocateInfo ai{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO}; ai.descriptorPool = descPool_; ai.descriptorSetCount = 1; ai.pSetLayouts = &samplerLayout_;
    VK_TRY(vkAllocateDescriptorSets(device_, &ai, &img.blitSet), "effects sampler set");
    VkDescriptorImageInfo ii{sampler_, img.view, VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL};
    VkWriteDescriptorSet w{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET}; w.dstSet = img.blitSet; w.descriptorCount = 1; w.descriptorType = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER; w.pImageInfo = &ii;
    vkUpdateDescriptorSets(device_, 1, &w, 0, nullptr);
    return true;
}

// Light buffer (offscreen size) and bloom pyramid (level i = offscreen >> (i + 1)) for the current settings; a no-op
// while effects stay off and nothing was allocated. Reallocation waits for the GPU (one-off, outside the timed span).
// A framebuffer may only be used with a render pass compatible with the one it was created for, and render passes that
// differ in their dependencies are not compatible (validation, 2026-10-04): loadPass_ gets its own framebuffers.
bool VkRenderer::ensureLoadFb(Image& img, uint32_t w, uint32_t h, std::string& err) {
    if (img.loadFb) return true;
    VkFramebufferCreateInfo fi{VK_STRUCTURE_TYPE_FRAMEBUFFER_CREATE_INFO}; fi.renderPass = loadPass_; fi.attachmentCount = 1; fi.pAttachments = &img.view; fi.width = w; fi.height = h; fi.layers = 1;
    VK_TRY(vkCreateFramebuffer(device_, &fi, nullptr, &img.loadFb), "load framebuffer");
    return true;
}

bool VkRenderer::ensureEffects(std::string& err) {
    const int levels = std::min(std::max(settings.bloomLevels, 0), 8);
    const bool lights = settings.lightCount > 0;
    if (levels == 0 && !lights && fx_.mips.empty() && !fx_.light.image) return true;
    if (levels > 0)   // the bloom composite loads the HDR image (offscreen images can be recreated without fx_ changing)
        for (auto& img : offscreen_) if (img.image && !ensureLoadFb(img, (uint32_t)offW_, (uint32_t)offH_, err)) return false;
    if (fx_.w == offW_ && fx_.h == offH_ && fx_.levels == levels && fx_.lights == lights) return !fxFailed_;
    vkDeviceWaitIdle(device_);   // frames in flight may still sample the old images
    destroyEffects();
    fx_.w = offW_; fx_.h = offH_; fx_.levels = levels; fx_.lights = lights;
    fxFailed_ = true;            // until everything below exists
    const VkImageUsageFlags usage = VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT | VK_IMAGE_USAGE_SAMPLED_BIT;
    if (lights && (!createImage(fx_.light, VK_FORMAT_R16G16B16A16_SFLOAT, (uint32_t)offW_, (uint32_t)offH_, usage, offscreenPass_, err) || !allocSamplerSet(fx_.light, err))) return false;
    fx_.mips.resize(size_t(levels));
    for (int i = 0; i < levels; ++i) {
        const uint32_t mw = (uint32_t)std::max(1, offW_ >> (i + 1)), mh = (uint32_t)std::max(1, offH_ >> (i + 1));
        if (!createImage(fx_.mips[size_t(i)], VK_FORMAT_R16G16B16A16_SFLOAT, mw, mh, usage, offscreenPass_, err) || !allocSamplerSet(fx_.mips[size_t(i)], err) ||
            !ensureLoadFb(fx_.mips[size_t(i)], mw, mh, err)) return false;
    }
    fxFailed_ = false;
    return true;
}

void VkRenderer::destroyEffects() {
    if (!device_) return;
    auto drop = [&](Image& img) { if (img.blitSet && descPool_) vkFreeDescriptorSets(device_, descPool_, 1, &img.blitSet); destroyImage(img); };
    drop(fx_.light);
    for (auto& m : fx_.mips) drop(m);
    fx_ = Effects{};
}

bool VkRenderer::ensureSsbo(Frame& f, size_t bytes, std::string& err) {
    if (f.ssbo && f.ssboBytes >= bytes) return true;
    if (f.ssbo) { vkUnmapMemory(device_, f.ssboMem); vkDestroyBuffer(device_, f.ssbo, nullptr); vkFreeMemory(device_, f.ssboMem, nullptr); f.ssbo = VK_NULL_HANDLE; }
    VkBufferCreateInfo bi{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO}; bi.size = bytes; bi.usage = VK_BUFFER_USAGE_STORAGE_BUFFER_BIT; bi.sharingMode = VK_SHARING_MODE_EXCLUSIVE;
    VK_TRY(vkCreateBuffer(device_, &bi, nullptr, &f.ssbo), "ssbo");
    VkMemoryRequirements mr; vkGetBufferMemoryRequirements(device_, f.ssbo, &mr);
    VkMemoryAllocateInfo ai{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO}; ai.allocationSize = mr.size;
    ai.memoryTypeIndex = memoryType(mr.memoryTypeBits, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);
    VK_TRY(vkAllocateMemory(device_, &ai, nullptr, &f.ssboMem), "ssbo memory");
    vkBindBufferMemory(device_, f.ssbo, f.ssboMem, 0);
    VK_TRY(vkMapMemory(device_, f.ssboMem, 0, bytes, 0, &f.ssboMapped), "ssbo map");
    f.ssboBytes = bytes;
    VkDescriptorBufferInfo di{f.ssbo, 0, VK_WHOLE_SIZE};
    VkWriteDescriptorSet w{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET}; w.dstSet = f.ssboSet; w.descriptorCount = 1; w.descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER; w.pBufferInfo = &di;
    vkUpdateDescriptorSets(device_, 1, &w, 0, nullptr);
    return true;
}

bool VkRenderer::createFrames(std::string& err) {
    for (auto& f : frames_) {
        VkCommandPoolCreateInfo pi{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO}; pi.flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT; pi.queueFamilyIndex = queueFamily_;
        VK_TRY(vkCreateCommandPool(device_, &pi, nullptr, &f.pool), "command pool");
        VkCommandBufferAllocateInfo ai{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO}; ai.commandPool = f.pool; ai.level = VK_COMMAND_BUFFER_LEVEL_PRIMARY; ai.commandBufferCount = 1;
        VK_TRY(vkAllocateCommandBuffers(device_, &ai, &f.cmd), "command buffer");
        VK_TRY(vkAllocateCommandBuffers(device_, &ai, &f.cmdPre), "pre command buffer");
        VkFenceCreateInfo fi{VK_STRUCTURE_TYPE_FENCE_CREATE_INFO}; fi.flags = VK_FENCE_CREATE_SIGNALED_BIT;
        VK_TRY(vkCreateFence(device_, &fi, nullptr, &f.fence), "fence");
        VkSemaphoreCreateInfo si{VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO};
        VK_TRY(vkCreateSemaphore(device_, &si, nullptr, &f.imageAvailable), "semaphore");
        VkDescriptorSetAllocateInfo dai{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO}; dai.descriptorPool = descPool_; dai.descriptorSetCount = 1; dai.pSetLayouts = &ssboLayout_;
        VK_TRY(vkAllocateDescriptorSets(device_, &dai, &f.ssboSet), "ssbo set");
        if (timestampsSupported_) {
            VkQueryPoolCreateInfo qi{VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO}; qi.queryType = VK_QUERY_TYPE_TIMESTAMP; qi.queryCount = 8;
            VK_TRY(vkCreateQueryPool(device_, &qi, nullptr, &f.queries), "query pool");
        }
    }
    if (!fgFence_) {
        VkFenceCreateInfo fi{VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
        VK_TRY(vkCreateFence(device_, &fi, nullptr, &fgFence_), "fg fence");
    }
    return true;
}

void VkRenderer::destroy() {
    if (device_) {
        vkDeviceWaitIdle(device_);
        destroyFusionResources();
        destroyEffects();
        fg_.reset(); fgInitFailed_ = false;
        destroyImage(generated_);
        if (fgFence_) { vkDestroyFence(device_, fgFence_, nullptr); fgFence_ = VK_NULL_HANDLE; }
        fgFencePending_ = false; pendingNpu_ = PendingGen{}; pendingShow_ = PendingShow{};
        for (auto& f : frames_) {
            if (f.ssbo) { vkUnmapMemory(device_, f.ssboMem); vkDestroyBuffer(device_, f.ssbo, nullptr); vkFreeMemory(device_, f.ssboMem, nullptr); }
            if (f.queries) vkDestroyQueryPool(device_, f.queries, nullptr);
            if (f.fence) vkDestroyFence(device_, f.fence, nullptr);
            if (f.imageAvailable) vkDestroySemaphore(device_, f.imageAvailable, nullptr);
            if (f.pool) vkDestroyCommandPool(device_, f.pool, nullptr);
            f = Frame{};
        }
        for (auto& img : offscreen_) destroyImage(img);
        offW_ = offH_ = 0;
        for (auto p : {gridPipe_, instPipe_, blitPipe_, lightPipe_, gridLitPipe_, bloomDownPipe_, bloomUpPipe_}) if (p) vkDestroyPipeline(device_, p, nullptr);
        for (auto l : {gridLayout_, instLayout_, blitLayout_, lightLayout_, gridLitLayout_, bloomLayout_}) if (l) vkDestroyPipelineLayout(device_, l, nullptr);
        if (descPool_) vkDestroyDescriptorPool(device_, descPool_, nullptr);
        if (ssboLayout_) vkDestroyDescriptorSetLayout(device_, ssboLayout_, nullptr);
        if (samplerLayout_) vkDestroyDescriptorSetLayout(device_, samplerLayout_, nullptr);
        if (sampler_) vkDestroySampler(device_, sampler_, nullptr);
        destroySwapchain();
        if (presentPass_) vkDestroyRenderPass(device_, presentPass_, nullptr);
        if (offscreenPass_) vkDestroyRenderPass(device_, offscreenPass_, nullptr);
        if (loadPass_) vkDestroyRenderPass(device_, loadPass_, nullptr);
        vkDestroyDevice(device_, nullptr);
    }
    if (surface_) vkDestroySurfaceKHR(instance_, surface_, nullptr);
    if (messenger_) {
        logValidationTotals();
        if (auto destroyMessenger = reinterpret_cast<PFN_vkDestroyDebugUtilsMessengerEXT>(vkGetInstanceProcAddr(instance_, "vkDestroyDebugUtilsMessengerEXT")))
            destroyMessenger(instance_, messenger_, nullptr);
        messenger_ = VK_NULL_HANDLE;
    }
    if (instance_) vkDestroyInstance(instance_, nullptr);
    gridPipe_ = instPipe_ = blitPipe_ = VK_NULL_HANDLE; gridLayout_ = instLayout_ = blitLayout_ = VK_NULL_HANDLE;
    lightPipe_ = gridLitPipe_ = bloomDownPipe_ = bloomUpPipe_ = VK_NULL_HANDLE; lightLayout_ = gridLitLayout_ = bloomLayout_ = VK_NULL_HANDLE;
    loadPass_ = VK_NULL_HANDLE; fx_ = Effects{}; fxFailed_ = false;
    descPool_ = VK_NULL_HANDLE; ssboLayout_ = samplerLayout_ = VK_NULL_HANDLE; sampler_ = VK_NULL_HANDLE;
    presentPass_ = offscreenPass_ = VK_NULL_HANDLE; device_ = VK_NULL_HANDLE; surface_ = VK_NULL_HANDLE; instance_ = VK_NULL_HANDLE; phys_ = VK_NULL_HANDLE;
    window_ = nullptr; haveRendered_ = false; havePrevDraw_ = false;
}

// ---------------------------------------------------------------------------
bool VkRenderer::render(NeonWorld* world, VkFrameResult& out) {
    if (!ready()) return false;
    std::string err;
    if (needRecreate_) { destroySwapchain(); if (!createSwapchain(err)) return false; }
    if (!createOffscreen(err)) return false;   // no-op unless settings/size changed

    Frame& f = frames_[frameSlot_];
    vkWaitForFences(device_, 1, &f.fence, VK_TRUE, UINT64_MAX);
    if (f.tsCount > 0 && onGpuTime) {
        uint64_t ts[8] = {0, 0, 0, 0, 0, 0, 0, 0};
        if (vkGetQueryPoolResults(device_, f.queries, 0, f.tsCount, sizeof(uint64_t) * f.tsCount, ts, sizeof(uint64_t), VK_QUERY_RESULT_64_BIT) == VK_SUCCESS && ts[1] >= ts[0]) {
            const double k = double(timestampPeriodNs_) / 1e6;
            double ms = double(ts[1] - ts[0]) * k;
            // Split fg submit: sum the two spans so the CPU-side NPU wait between them is excluded.
            if (f.tsCount >= 4 && ts[3] >= ts[2]) ms += double(ts[3] - ts[2]) * k;
            onGpuTime(f.frameId, ms);
            // fgProfile: marks 4/5/6 after scene/prep/pack (first submit), 7 after compose (second submit).
            if (f.tsLayout == kTsSerial && f.tsCount == 8 && ts[0] <= ts[4] && ts[4] <= ts[5] && ts[5] <= ts[6] && ts[6] <= ts[1] && ts[2] <= ts[7] && ts[7] <= ts[3]) {
                const double sc = double(ts[4] - ts[0]) * k, pr = double(ts[5] - ts[4]) * k, pk = double(ts[6] - ts[5]) * k;
                const double co = double(ts[7] - ts[2]) * k, pe = double(ts[3] - ts[7]) * k;
                recordPassMs("scene", sc); recordPassMs("prep", pr); recordPassMs("pack", pk);
                recordPassMs("compose", co); recordPassMs("present", pe); recordPassMs("total", sc + pr + pk + co + pe);
            }
            // ASYNC render slot: 0/1 around the real frame's present, 2/3 around scene + FG inputs with marks 4/5/6.
            if (f.tsLayout == kTsAsyncRender && f.tsCount == 7 && ts[2] <= ts[4] && ts[4] <= ts[5] && ts[5] <= ts[6] && ts[6] <= ts[3]) {
                recordPassMs("presentReal", double(ts[1] - ts[0]) * k);
                recordPassMs("scene", double(ts[4] - ts[2]) * k); recordPassMs("prep", double(ts[5] - ts[4]) * k); recordPassMs("pack", double(ts[6] - ts[5]) * k);
            }
            // ASYNC composing slot: mark 2 after compose.
            if (f.tsLayout == kTsAsyncCompose && f.tsCount == 3 && ts[0] <= ts[2] && ts[2] <= ts[1]) {
                recordPassMs("compose", double(ts[2] - ts[0]) * k); recordPassMs("present", double(ts[1] - ts[2]) * k);
            }
            // ASYNC2 render slot: 0/1 around the generated frame's present, 2/3 around scene + FG inputs with marks 4/5/6.
            if (f.tsLayout == kTsAsync2Render && f.tsCount == 7 && ts[2] <= ts[4] && ts[4] <= ts[5] && ts[5] <= ts[6] && ts[6] <= ts[3]) {
                recordPassMs("present", double(ts[1] - ts[0]) * k);
                recordPassMs("scene", double(ts[4] - ts[2]) * k); recordPassMs("prep", double(ts[5] - ts[4]) * k); recordPassMs("pack", double(ts[6] - ts[5]) * k);
            }
            // ASYNC2 in-between slot: 0/1 around the real frame's present, 2/3 around compose (own submit after the NPU).
            if (f.tsLayout == kTsAsync2Between && f.tsCount == 4 && settings.fgProfile && ts[3] >= ts[2]) {
                recordPassMs("presentReal", double(ts[1] - ts[0]) * k); recordPassMs("compose", double(ts[3] - ts[2]) * k);
            }
        }
        f.tsCount = 0;
    }

    uint32_t imageIndex = 0;
    VkResult ar = vkAcquireNextImageKHR(device_, swapchain_, UINT64_MAX, f.imageAvailable, VK_NULL_HANDLE, &imageIndex);
    if (ar == VK_ERROR_OUT_OF_DATE_KHR) { needRecreate_ = true; return false; }
    if (ar != VK_SUCCESS && ar != VK_SUBOPTIMAL_KHR) return false;
    vkResetFences(device_, 1, &f.fence);

    const bool renderNew = (presented_ % std::max(1, settings.renderDivisor()) == 0) || !haveRendered_;
    ensureFrameGen();   // one-off (NNAPI compile, vkDeviceWaitIdle): kept outside the timed span
    // Render-cost effects (heavy scenes): (re)allocated on a size/settings change — one-off, also outside the timed span.
    const bool fxReady = renderNew && ensureEffects(err);
    if (!err.empty()) { LOGE("render-cost effects unavailable: %s", err.c_str()); err.clear(); }
    size_t cap = renderNew ? neon_world_instance_capacity(world) : 0;
    if (renderNew && !ensureSsbo(f, std::max<size_t>(1, cap) * sizeof(NeonInstance), err)) return false;   // one-off reallocation
    // cpu_encode_ms = CPU time to fill + record + submit this frame's command buffers. It starts after
    // the fence wait + swapchain acquire (vsync blocking excluded) and, on generated frames, excludes
    // the fg fence wait + NPU inference (reported as gpu_ms / fg_ms) — the same span as iOS.
    double cpuStart = nowMs();
    double blockedMs = 0;
    // Frame generation (NNAPI): on a render slot, frame k is rendered and copied
    // into an NPU input buffer, the NPU blends (k-1, k), and the *generated*
    // frame is presented; the real frame k follows on the next present slot.
    // Temporal order stays correct at the cost of one present period of latency
    // (the same structure MetalFX frame interpolation has). Non-render slots
    // present the newest rendered frame — with fg off that is the old
    // "re-present" path, unchanged.
    const bool fgLive = fg_ && fg_->ready() && settings.scheduleMode == NEON_MODE_FG;   // paused (N60/N30): loaded, unused
    const bool fusion = fgLive && fg_->isFusion();   // FUSION: aux targets + prep on every rendered frame
    const bool fgCopy = fgLive && renderNew;   // every rendered frame feeds an NPU input slot
    const bool fgFrame = fgCopy && haveRendered_ && (!fusion || fgPrepared_[lastRendered_]);   // generation needs a previous (prepared) frame
    // frameGenPipeline ASYNC (see header): a render slot that generates presents k-1 first and leaves compose + present of
    // gen(k-1, k) to the next slot, which takes the pending pair.
    const bool asyncFg = fgLive && asyncActive();
    const bool asyncPack = asyncFg && fgFrame;
    PendingGen comp;
    if (!renderNew && asyncFg && pending_.valid) comp = pending_;
    pending_.valid = false;
    const bool composing = comp.valid;
    // frameGenPipeline ASYNC2 (see header): the render slot presents the previous pair's generated frame and packs the new
    // pair without waiting; the in-between slot presents the real frame k-1, waits for the pack, runs the NPU and composes.
    const bool async2 = fgLive && async2Active();
    const bool async2Pack = async2 && fgFrame;
    PendingGen npu;
    if (!renderNew && async2 && pendingNpu_.valid) npu = pendingNpu_;
    pendingNpu_.valid = false;
    const bool between2 = npu.valid;
    if (!async2) pendingShow_.valid = false;
    int count = 0;
    if (renderNew) count = (int)neon_world_fill_instances(world, static_cast<NeonInstance*>(f.ssboMapped), (uint32_t)cap);

    NeonCamera cam = neon_world_get_camera(world);
    NeonConfig cfg = neon_world_get_config(world);
    NeonStats st = neon_world_get_stats(world);
    // Camera displacement over the last simulation tick (exact in lockstep, where every draw advances one tick;
    // an average over the draw otherwise). A new job restarts the tick count: keep the last delta for that draw.
    if (havePrevDraw_ && st.tick > prevDrawTick_) {
        const float n = float(st.tick - prevDrawTick_);
        tickCamDelta_[0] = (cam.x - prevDrawCam_[0]) / n; tickCamDelta_[1] = (cam.y - prevDrawCam_[1]) / n;
    }
    prevDrawCam_[0] = cam.x; prevDrawCam_[1] = cam.y; prevDrawTick_ = st.tick; havePrevDraw_ = true;
    float aspect = float(offW_) / float(offH_);
    FrameUniforms u{};
    u.cameraPos[0] = cam.x; u.cameraPos[1] = cam.y;
    u.viewHalfExtent[0] = settings.viewHalfWidth; u.viewHalfExtent[1] = settings.viewHalfWidth / aspect;
    u.arenaHalf[0] = cfg.arenaHalfWidth; u.arenaHalf[1] = cfg.arenaHalfHeight;
    u.resolution[0] = float(offW_); u.resolution[1] = float(offH_);
    u.time = st.time;
    if (fusion) {   // aux motion vectors: displacement over ONE tick (the model's unit), see FusionContract
        u.frameDt = cfg.fixedDeltaTime; u.cameraDelta[0] = tickCamDelta_[0]; u.cameraDelta[1] = tickCamDelta_[1];
    }
    FgParams fp{};
    fp.fuseDown = 1;
    if (fusion) {
        const neonrt::FusionCoreModel& m = *fg_->fusion();
        static const char* kPlanes[6] = {"born", "dying", "particle", "solid", "youth", "doom"};
        fp.width = offW_; fp.height = offH_; fp.useMv = m.contract.useMv ? 1 : 0; fp.nPlanes = int(m.contract.planes.size());
        for (int i = 0; i < fp.nPlanes && i < 6; ++i)
            for (int k = 0; k < 6; ++k) if (m.contract.planes[i] == kPlanes[k]) fp.plane[i] = k;
        fp.cin = m.cin; fp.block = m.block; fp.fuseDown = std::max(1, m.contract.fuseDown);
        fp.exposure = settings.exposure; fp.tickS = m.contract.tickS; fp.bornWindow = m.contract.bornWindow; fp.lifeS = m.contract.lifeS;
        const float pxPerUnit = 0.5f * float(offW_) / settings.viewHalfWidth;   // same scale on both axes
        fp.bgMv[0] = -tickCamDelta_[0] * pxPerUnit; fp.bgMv[1] = tickCamDelta_[1] * pxPerUnit;   // image y points down
        // youth/doom only when the contract reads them — or a verification dump wants all six planes
        for (int i = 0; i < fp.nPlanes && i < 6; ++i) if (fp.plane[i] >= 4) fp.auxPlanes = 1;
        if (dumpCount_ > 0 && !dumpDir_.empty()) fp.auxPlanes = 1;
    }

    // Verification dump of this generated frame (debug): staging copies ride in the frame's own command buffers.
    const uint64_t genTick = (slotTick_[lastRendered_] + st.tick) / 2;
    std::string dumpErr;
    const bool dumpThis = fusion && fgFrame && dumped_ < dumpCount_ && !dumpDir_.empty() && genTick >= dumpFrom_ && ensureDumpStaging(dumpErr);
    // What compose works on: the pair just packed (SERIAL) or the pending one (ASYNC composing slot, ASYNC2 in-between slot).
    const PendingGen* pend = composing ? &comp : between2 ? &npu : nullptr;
    const bool dumpCompose = pend ? pend->dump : dumpThis;
    const int composeCur = pend ? pend->cur : writeIndex_;
    const FgParams cfp = pend ? pend->fp : fp;
    if (renderNew) slotTick_[writeIndex_] = st.tick;
    auto hostBarrier = [](VkCommandBuffer cb) {   // staging writes → visible to the host after the fence
        VkMemoryBarrier mb{VK_STRUCTURE_TYPE_MEMORY_BARRIER}; mb.srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT; mb.dstAccessMask = VK_ACCESS_HOST_READ_BIT;
        vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_HOST_BIT, 0, 1, &mb, 0, nullptr, 0, nullptr);
    };
    auto recordDumpPre = [&](VkCommandBuffer cb) {   // after prep + pack: both frames' LDR/planes + frame t+1's aux targets
        const int prev = lastRendered_, cur = writeIndex_;
        const VkDeviceSize px = VkDeviceSize(offW_) * VkDeviceSize(offH_);
        VkMemoryBarrier mb{VK_STRUCTURE_TYPE_MEMORY_BARRIER}; mb.srcAccessMask = VK_ACCESS_SHADER_WRITE_BIT; mb.dstAccessMask = VK_ACCESS_TRANSFER_READ_BIT;
        VkImageMemoryBarrier toSrc[2]{};
        Image* aux[2] = {&auxMotion_, &auxClass_};
        for (int i = 0; i < 2; ++i) {
            toSrc[i] = {VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER};
            toSrc[i].srcAccessMask = VK_ACCESS_SHADER_READ_BIT; toSrc[i].dstAccessMask = VK_ACCESS_TRANSFER_READ_BIT;
            toSrc[i].oldLayout = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL; toSrc[i].newLayout = VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL;
            toSrc[i].srcQueueFamilyIndex = toSrc[i].dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
            toSrc[i].image = aux[i]->image; toSrc[i].subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
        }
        vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT, 0, 1, &mb, 0, nullptr, 2, toSrc);
        VkBufferCopy c{};
        c.size = px * 4;  c.dstOffset = dumpLayout_.f0; vkCmdCopyBuffer(cb, ldrBuf_[prev].buf, dumpStaging_.buf, 1, &c);
        c.dstOffset = dumpLayout_.f1; vkCmdCopyBuffer(cb, ldrBuf_[cur].buf, dumpStaging_.buf, 1, &c);
        c.dstOffset = dumpLayout_.mv0; vkCmdCopyBuffer(cb, mvBuf_[prev].buf, dumpStaging_.buf, 1, &c);
        c.dstOffset = dumpLayout_.mv1; vkCmdCopyBuffer(cb, mvBuf_[cur].buf, dumpStaging_.buf, 1, &c);
        c.dstOffset = dumpLayout_.aux0; vkCmdCopyBuffer(cb, auxBuf_[prev].buf, dumpStaging_.buf, 1, &c);
        c.dstOffset = dumpLayout_.aux1; vkCmdCopyBuffer(cb, auxBuf_[cur].buf, dumpStaging_.buf, 1, &c);
        VkBufferImageCopy r{}; r.imageSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}; r.imageExtent = {(uint32_t)offW_, (uint32_t)offH_, 1};
        r.bufferOffset = dumpLayout_.auxMotion; vkCmdCopyImageToBuffer(cb, auxMotion_.image, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, dumpStaging_.buf, 1, &r);
        r.bufferOffset = dumpLayout_.auxClass; vkCmdCopyImageToBuffer(cb, auxClass_.image, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, dumpStaging_.buf, 1, &r);
        for (auto& b : toSrc) { std::swap(b.oldLayout, b.newLayout); b.srcAccessMask = VK_ACCESS_TRANSFER_READ_BIT; b.dstAccessMask = VK_ACCESS_SHADER_READ_BIT; }
        vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT | VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, 0, 0, nullptr, 0, nullptr, 2, toSrc);
        hostBarrier(cb);
    };

    // Render-cost effects (port of SceneEffects.swift). Lights: the first min(count, lightCount) instances as additive
    // discs into the light buffer (cleared even with none), read by the lit grid inside the scene pass. Bloom after the
    // scene pass: bright-pass downsample chain, additive upsample chain, composite × bloomIntensity into the HDR image —
    // so FG prep, the present blit and BLEND's copy-out all see the bloomed frame.
    const bool lit = fxReady && settings.lightCount > 0 && fx_.light.fb && (fusion ? gridLitAuxPipe_ != VK_NULL_HANDLE : gridLitPipe_ != VK_NULL_HANDLE);
    const bool bloom = fxReady && !fx_.mips.empty();
    const int nLights = std::min(count, std::max(settings.lightCount, 0));
    auto beginPass = [&](VkCommandBuffer cb, VkRenderPass pass, VkFramebuffer fb, uint32_t w, uint32_t h, bool clear) {
        VkClearValue c{}; c.color = {{0, 0, 0, 0}};
        VkRenderPassBeginInfo rp{VK_STRUCTURE_TYPE_RENDER_PASS_BEGIN_INFO}; rp.renderPass = pass; rp.framebuffer = fb;
        rp.renderArea = {{0, 0}, {w, h}}; rp.clearValueCount = clear ? 1 : 0; rp.pClearValues = clear ? &c : nullptr;
        vkCmdBeginRenderPass(cb, &rp, VK_SUBPASS_CONTENTS_INLINE);
        VkViewport vp{0, 0, float(w), float(h), 0, 1}; VkRect2D sc{{0, 0}, {w, h}};
        vkCmdSetViewport(cb, 0, 1, &vp); vkCmdSetScissor(cb, 0, 1, &sc);
    };
    auto recordLights = [&](VkCommandBuffer cb) {
        beginPass(cb, offscreenPass_, fx_.light.fb, (uint32_t)offW_, (uint32_t)offH_, true);
        if (nLights > 0) {
            LightPush lp{}; lp.u = u; lp.radiusScale = settings.lightRadius; lp.intensity = settings.lightIntensity;
            vkCmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_GRAPHICS, lightPipe_);
            vkCmdBindDescriptorSets(cb, VK_PIPELINE_BIND_POINT_GRAPHICS, lightLayout_, 0, 1, &f.ssboSet, 0, nullptr);
            vkCmdPushConstants(cb, lightLayout_, VK_SHADER_STAGE_VERTEX_BIT, 0, sizeof lp, &lp);
            vkCmdDraw(cb, 6, (uint32_t)nLights, 0, 0);
        }
        vkCmdEndRenderPass(cb);
    };
    auto recordBloom = [&](VkCommandBuffer cb, Image& hdr) {
        auto pass = [&](VkRenderPass rpass, VkFramebuffer fb, uint32_t w, uint32_t h, VkPipeline pso, VkDescriptorSet src, bool prefilter, float intensity) {
            beginPass(cb, rpass, fb, w, h, rpass == offscreenPass_);
            BloomPush bp{}; bp.halfPixel[0] = 0.5f / float(w); bp.halfPixel[1] = 0.5f / float(h);   // 0.5 / destination size
            bp.threshold = settings.bloomThreshold; bp.prefilter = prefilter ? 1.0f : 0.0f; bp.intensity = intensity;
            vkCmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_GRAPHICS, pso);
            vkCmdBindDescriptorSets(cb, VK_PIPELINE_BIND_POINT_GRAPHICS, bloomLayout_, 0, 1, &src, 0, nullptr);
            vkCmdPushConstants(cb, bloomLayout_, VK_SHADER_STAGE_FRAGMENT_BIT, 0, sizeof bp, &bp);
            vkCmdDraw(cb, 3, 1, 0, 0);
            vkCmdEndRenderPass(cb);
        };
        auto mw = [&](size_t i) { return (uint32_t)std::max(1, offW_ >> int(i + 1)); };
        auto mh = [&](size_t i) { return (uint32_t)std::max(1, offH_ >> int(i + 1)); };
        const size_t n = fx_.mips.size();
        for (size_t i = 0; i < n; ++i)   // down: HDR → level 0 (bright pass) → level 1 → …
            pass(offscreenPass_, fx_.mips[i].fb, mw(i), mh(i), bloomDownPipe_, i == 0 ? hdr.blitSet : fx_.mips[i - 1].blitSet, i == 0, 1.0f);
        for (size_t i = n - 1; i > 0; --i)   // up: each level added onto the next finer one
            pass(loadPass_, fx_.mips[i - 1].loadFb, mw(i - 1), mh(i - 1), bloomUpPipe_, fx_.mips[i].blitSet, false, 1.0f);
        pass(loadPass_, hdr.loadFb, (uint32_t)offW_, (uint32_t)offH_, bloomUpPipe_, fx_.mips[0].blitSet, false, settings.bloomIntensity);   // composite
    };

    auto recordScene = [&](VkCommandBuffer cb) {
        Image& target = offscreen_[writeIndex_];
        if (lit) recordLights(cb);
        VkClearValue clears[3]{}; clears[0].color = {{0, 0, 0, 1}};   // aux targets clear to 0 (background, alpha 0)
        VkRenderPassBeginInfo rp{VK_STRUCTURE_TYPE_RENDER_PASS_BEGIN_INFO};
        rp.renderPass = fusion ? offscreenAuxPass_ : offscreenPass_; rp.framebuffer = fusion ? auxFb_[writeIndex_] : target.fb;
        rp.renderArea = {{0, 0}, {(uint32_t)offW_, (uint32_t)offH_}}; rp.clearValueCount = fusion ? 3 : 1; rp.pClearValues = clears;
        vkCmdBeginRenderPass(cb, &rp, VK_SUBPASS_CONTENTS_INLINE);
        VkViewport vp{0, 0, float(offW_), float(offH_), 0, 1}; VkRect2D sc{{0, 0}, {(uint32_t)offW_, (uint32_t)offH_}};
        vkCmdSetViewport(cb, 0, 1, &vp); vkCmdSetScissor(cb, 0, 1, &sc);
        if (lit) {
            vkCmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_GRAPHICS, fusion ? gridLitAuxPipe_ : gridLitPipe_);
            const VkDescriptorSet sets[2] = {fx_.light.blitSet, f.ssboSet};
            vkCmdBindDescriptorSets(cb, VK_PIPELINE_BIND_POINT_GRAPHICS, gridLitLayout_, 0, 2, sets, 0, nullptr);
            LightPush lp{}; lp.u = u; lp.radiusScale = settings.lightRadius; lp.intensity = settings.lightIntensity;
            lp.loopCount = (uint32_t)std::min(count, std::max(settings.lightLoop, 0));
            vkCmdPushConstants(cb, gridLitLayout_, VK_SHADER_STAGE_VERTEX_BIT | VK_SHADER_STAGE_FRAGMENT_BIT, 0, sizeof lp, &lp);
        } else {
            vkCmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_GRAPHICS, fusion ? gridAuxPipe_ : gridPipe_);
            vkCmdPushConstants(cb, gridLayout_, VK_SHADER_STAGE_VERTEX_BIT | VK_SHADER_STAGE_FRAGMENT_BIT, 0, sizeof u, &u);
        }
        vkCmdDraw(cb, 3, 1, 0, 0);
        if (count > 0) {
            vkCmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_GRAPHICS, fusion ? instAuxPipe_ : instPipe_);
            vkCmdBindDescriptorSets(cb, VK_PIPELINE_BIND_POINT_GRAPHICS, instLayout_, 0, 1, &f.ssboSet, 0, nullptr);
            vkCmdPushConstants(cb, instLayout_, VK_SHADER_STAGE_VERTEX_BIT | VK_SHADER_STAGE_FRAGMENT_BIT, 0, sizeof u, &u);
            vkCmdDraw(cb, 6, (uint32_t)count, 0, 0);
        }
        vkCmdEndRenderPass(cb);
        if (bloom) recordBloom(cb, target);
    };
    const VkImageSubresourceRange colorRange{VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
    VkBufferImageCopy fgRegion{};
    fgRegion.imageSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
    fgRegion.imageExtent = {(uint32_t)offW_, (uint32_t)offH_, 1};
    // Copies the just-rendered offscreen image into its NPU input buffer
    // (tightly packed rgba16f rows == NHWC [1,H,W,4] fp16), with queue-family
    // release to the NNAPI driver, and returns the image to the sampled layout.
    auto recordCopyOut = [&](VkCommandBuffer cb) {
        Image& target = offscreen_[writeIndex_];
        VkImageMemoryBarrier toSrc{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER};
        toSrc.srcAccessMask = VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT; toSrc.dstAccessMask = VK_ACCESS_TRANSFER_READ_BIT;
        toSrc.oldLayout = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL; toSrc.newLayout = VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL;
        toSrc.srcQueueFamilyIndex = toSrc.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
        toSrc.image = target.image; toSrc.subresourceRange = colorRange;
        VkBufferMemoryBarrier acqIn{VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER};
        acqIn.srcAccessMask = 0; acqIn.dstAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;
        acqIn.srcQueueFamilyIndex = VK_QUEUE_FAMILY_FOREIGN_EXT; acqIn.dstQueueFamilyIndex = queueFamily_;
        acqIn.buffer = fg_->inputBuffer(writeIndex_); acqIn.offset = 0; acqIn.size = VK_WHOLE_SIZE;
        vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT, 0, 0, nullptr, 1, &acqIn, 1, &toSrc);
        vkCmdCopyImageToBuffer(cb, target.image, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, fg_->inputBuffer(writeIndex_), 1, &fgRegion);
        VkBufferMemoryBarrier relIn = acqIn;
        relIn.srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT; relIn.dstAccessMask = 0;
        relIn.srcQueueFamilyIndex = queueFamily_; relIn.dstQueueFamilyIndex = VK_QUEUE_FAMILY_FOREIGN_EXT;
        VkImageMemoryBarrier toRead = toSrc;
        toRead.srcAccessMask = VK_ACCESS_TRANSFER_READ_BIT; toRead.dstAccessMask = VK_ACCESS_SHADER_READ_BIT;
        toRead.oldLayout = VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL; toRead.newLayout = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL;
        vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT | VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, 0, 0, nullptr, 1, &relIn, 1, &toRead);
    };

    // FUSION passes (fg_common.glsl). Prep: LDR + planes of the frame just rendered into its slot's buffers.
    auto computeBarrier = [](VkCommandBuffer cb, VkAccessFlags src, VkAccessFlags dst) {
        VkMemoryBarrier mb{VK_STRUCTURE_TYPE_MEMORY_BARRIER}; mb.srcAccessMask = src; mb.dstAccessMask = dst;
        vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, 0, 1, &mb, 0, nullptr, 0, nullptr);
    };
    auto recordPrep = [&](VkCommandBuffer cb) {
        computeBarrier(cb, VK_ACCESS_SHADER_READ_BIT, VK_ACCESS_SHADER_WRITE_BIT);   // earlier pack/compose reads of this slot
        vkCmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_COMPUTE, prepPipe_);
        vkCmdBindDescriptorSets(cb, VK_PIPELINE_BIND_POINT_COMPUTE, prepLayout_, 0, 1, &prepSet_[writeIndex_], 0, nullptr);
        vkCmdPushConstants(cb, prepLayout_, VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof fp, &fp);
        vkCmdDispatch(cb, uint32_t(offW_ + 7) / 8, uint32_t(offH_ + 7) / 8, 1);
        computeBarrier(cb, VK_ACCESS_SHADER_WRITE_BIT, VK_ACCESS_SHADER_READ_BIT);
    };
    // Pack: frames (k-1, k) → the NPU input tensor (queue-family acquire from / release to the NNAPI driver).
    auto recordPack = [&](VkCommandBuffer cb) {
        VkBufferMemoryBarrier acq{VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER};
        acq.srcAccessMask = 0; acq.dstAccessMask = VK_ACCESS_SHADER_WRITE_BIT;
        acq.srcQueueFamilyIndex = VK_QUEUE_FAMILY_FOREIGN_EXT; acq.dstQueueFamilyIndex = queueFamily_;
        acq.buffer = fg_->inputBuffer(0); acq.offset = 0; acq.size = VK_WHOLE_SIZE;
        vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, 0, 0, nullptr, 1, &acq, 0, nullptr);
        vkCmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_COMPUTE, packPipe_);
        vkCmdBindDescriptorSets(cb, VK_PIPELINE_BIND_POINT_COMPUTE, packLayout_, 0, 1, &packSet_[writeIndex_], 0, nullptr);
        vkCmdPushConstants(cb, packLayout_, VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof fp, &fp);
        vkCmdDispatch(cb, uint32_t(offW_ / fp.fuseDown / 2 + 7) / 8, uint32_t(offH_ / fp.fuseDown + 7) / 8, 1);   // one invocation = 2 core pixels
        VkPipelineStageFlags relStage = VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT;
        if (dumpThis) {   // the NPU input exactly as handed over
            VkBufferMemoryBarrier toCopy = acq; toCopy.srcAccessMask = VK_ACCESS_SHADER_WRITE_BIT; toCopy.dstAccessMask = VK_ACCESS_TRANSFER_READ_BIT;
            toCopy.srcQueueFamilyIndex = toCopy.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
            vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT, 0, 0, nullptr, 1, &toCopy, 0, nullptr);
            VkBufferCopy c{0, dumpLayout_.x, fg_->inputBytes()};
            vkCmdCopyBuffer(cb, fg_->inputBuffer(0), dumpStaging_.buf, 1, &c);
            relStage |= VK_PIPELINE_STAGE_TRANSFER_BIT;
        }
        VkBufferMemoryBarrier rel = acq;
        rel.srcAccessMask = VK_ACCESS_SHADER_WRITE_BIT; rel.dstAccessMask = 0;
        rel.srcQueueFamilyIndex = queueFamily_; rel.dstQueueFamilyIndex = VK_QUEUE_FAMILY_FOREIGN_EXT;
        vkCmdPipelineBarrier(cb, relStage, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, 0, 0, nullptr, 1, &rel, 0, nullptr);
    };
    // Compose: NPU output + warped frames → the generated image, sampled by the present blit.
    auto recordCompose = [&](VkCommandBuffer cb) {
        VkBufferMemoryBarrier acq{VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER};
        acq.srcAccessMask = 0; acq.dstAccessMask = VK_ACCESS_SHADER_READ_BIT;
        acq.srcQueueFamilyIndex = VK_QUEUE_FAMILY_FOREIGN_EXT; acq.dstQueueFamilyIndex = queueFamily_;
        acq.buffer = fg_->outputBuffer(); acq.offset = 0; acq.size = VK_WHOLE_SIZE;
        VkImageMemoryBarrier toGeneral{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER};
        toGeneral.srcAccessMask = 0; toGeneral.dstAccessMask = VK_ACCESS_SHADER_WRITE_BIT;
        toGeneral.oldLayout = VK_IMAGE_LAYOUT_UNDEFINED; toGeneral.newLayout = VK_IMAGE_LAYOUT_GENERAL;
        toGeneral.srcQueueFamilyIndex = toGeneral.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
        toGeneral.image = generated_.image; toGeneral.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
        VkPipelineStageFlags useStage = VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT | (dumpCompose ? VK_PIPELINE_STAGE_TRANSFER_BIT : 0);
        if (dumpCompose) acq.dstAccessMask |= VK_ACCESS_TRANSFER_READ_BIT;
        vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT | VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT, useStage, 0, 0, nullptr, 1, &acq, 1, &toGeneral);
        vkCmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_COMPUTE, composePipe_);
        vkCmdBindDescriptorSets(cb, VK_PIPELINE_BIND_POINT_COMPUTE, composeLayout_, 0, 1, &composeSet_[composeCur], 0, nullptr);
        vkCmdPushConstants(cb, composeLayout_, VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof cfp, &cfp);
        vkCmdDispatch(cb, uint32_t(offW_ + 7) / 8, uint32_t(offH_ + 7) / 8, 1);
        if (dumpCompose) {   // the NPU output as received + the composed frame
            VkBufferCopy c{0, dumpLayout_.y, fg_->outputBytes()};
            vkCmdCopyBuffer(cb, fg_->outputBuffer(), dumpStaging_.buf, 1, &c);
            VkImageMemoryBarrier toCopy = toGeneral;
            toCopy.srcAccessMask = VK_ACCESS_SHADER_WRITE_BIT; toCopy.dstAccessMask = VK_ACCESS_TRANSFER_READ_BIT;
            toCopy.oldLayout = toCopy.newLayout = VK_IMAGE_LAYOUT_GENERAL;
            vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT, 0, 0, nullptr, 0, nullptr, 1, &toCopy);
            VkBufferImageCopy r{}; r.bufferOffset = dumpLayout_.gen; r.imageSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}; r.imageExtent = {(uint32_t)offW_, (uint32_t)offH_, 1};
            vkCmdCopyImageToBuffer(cb, generated_.image, VK_IMAGE_LAYOUT_GENERAL, dumpStaging_.buf, 1, &r);
            hostBarrier(cb);
        }
        VkBufferMemoryBarrier rel = acq;
        rel.srcAccessMask = VK_ACCESS_SHADER_READ_BIT; rel.dstAccessMask = 0;
        rel.srcQueueFamilyIndex = queueFamily_; rel.dstQueueFamilyIndex = VK_QUEUE_FAMILY_FOREIGN_EXT;
        VkImageMemoryBarrier toRead = toGeneral;
        toRead.srcAccessMask = VK_ACCESS_SHADER_WRITE_BIT; toRead.dstAccessMask = VK_ACCESS_SHADER_READ_BIT;
        toRead.oldLayout = VK_IMAGE_LAYOUT_GENERAL; toRead.newLayout = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL;
        vkCmdPipelineBarrier(cb, useStage, VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT | VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, 0, 0, nullptr, 1, &rel, 1, &toRead);
    };

    // BLEND: pull the NPU result into the generated image for the present blit (FUSION's compose writes it directly).
    auto recordBlendPull = [&](VkCommandBuffer cb) {
        // Pull the NPU result into the generated image for the present blit.
        VkBufferMemoryBarrier acqOut{VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER};
        acqOut.srcAccessMask = 0; acqOut.dstAccessMask = VK_ACCESS_TRANSFER_READ_BIT;
        acqOut.srcQueueFamilyIndex = VK_QUEUE_FAMILY_FOREIGN_EXT; acqOut.dstQueueFamilyIndex = queueFamily_;
        acqOut.buffer = fg_->outputBuffer(); acqOut.offset = 0; acqOut.size = VK_WHOLE_SIZE;
        VkImageMemoryBarrier toDst{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER};
        toDst.srcAccessMask = 0; toDst.dstAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;
        toDst.oldLayout = VK_IMAGE_LAYOUT_UNDEFINED; toDst.newLayout = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL;
        toDst.srcQueueFamilyIndex = toDst.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
        toDst.image = generated_.image; toDst.subresourceRange = colorRange;
        vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT, 0, 0, nullptr, 1, &acqOut, 1, &toDst);
        vkCmdCopyBufferToImage(cb, fg_->outputBuffer(), generated_.image, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 1, &fgRegion);
        VkBufferMemoryBarrier relOut = acqOut;
        relOut.srcAccessMask = VK_ACCESS_TRANSFER_READ_BIT; relOut.dstAccessMask = 0;
        relOut.srcQueueFamilyIndex = queueFamily_; relOut.dstQueueFamilyIndex = VK_QUEUE_FAMILY_FOREIGN_EXT;
        VkImageMemoryBarrier toSample = toDst;
        toSample.srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT; toSample.dstAccessMask = VK_ACCESS_SHADER_READ_BIT;
        toSample.oldLayout = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL; toSample.newLayout = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL;
        vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT | VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, 0, 0, nullptr, 1, &relOut, 1, &toSample);
    };

    double fgMs = -1;
    const bool profilePasses = settings.fgProfile && fusion && (fgFrame || composing || between2) && f.queries != VK_NULL_HANDLE;
    VkCommandBufferBeginInfo bi{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO}; bi.flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
    // The pre-submit of a generating render slot: scene render + the NPU input — BLEND: copy of the fresh frame into its
    // input buffer (tightly packed rgba16f rows == NHWC [1,H,W,4] fp16); FUSION: prep of the fresh frame + pack of
    // (k-1, k) — between timestamps t0/t1 (fgProfile marks 4/5/6), then the fence wait and the NPU run (fgMs).
    // The pack submit signals fgFence_; whoever runs the NPU waits for it. ASYNC2 leaves it pending across the slot
    // boundary, so wait for a stale one before the command buffer or the fence is reused.
    auto waitFgFence = [&]() {
        if (!fgFencePending_) return;
        if (vkWaitForFences(device_, 1, &fgFence_, VK_TRUE, 2000000000ull) == VK_TIMEOUT) {
            LOGE("fg fence timeout: scene+copy submit did not complete in 2 s");
            vkWaitForFences(device_, 1, &fgFence_, VK_TRUE, UINT64_MAX);
        }
        vkResetFences(device_, 1, &fgFence_);
        fgFencePending_ = false;
    };
    // The NPU run on a pair whose pack submit is (or was) pending: fence wait + inference, both outside cpu_encode.
    auto inferPair = [&](int prevSlot, int curSlot, bool recordBlock) {
        double blockStart = nowMs();   // GPU wait + NPU inference: not CPU encode work (see cpuStart comment)
        waitFgFence();
        if (settings.fgAblation == 1) fgMs = -2;       // ablation: skip the NPU compute, keep everything else
        else fgMs = fg_->run(prevSlot, curSlot);       // blend(k-1, k) / fusion core → output buffer
        const double blocked = nowMs() - blockStart;
        blockedMs += blocked;
        if (recordBlock) asyncBlockMs_.push_back(blocked);
        if (fgMs < 0 && !fgRunFailedLogged_) { LOGE("fg NNAPI execution failed; presenting rendered frames"); fgRunFailedLogged_ = true; }
        if (fgMs >= 0 && !fgFirstLogged_) { LOGE("fg first generated frame ok: inference %.2f ms", fgMs); fgFirstLogged_ = true; }
    };
    auto submitInputs = [&](uint32_t t0, uint32_t t1, bool resetQueries) -> bool {
        VkCommandBuffer pre = f.cmdPre;
        waitFgFence();                 // a pending pack submit (ASYNC2 after a failed slot) may still use this fence / buffer
        vkResetCommandBuffer(pre, 0);
        vkBeginCommandBuffer(pre, &bi);
        if (f.queries) { if (resetQueries) vkCmdResetQueryPool(pre, f.queries, 0, 8); vkCmdWriteTimestamp(pre, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, f.queries, t0); }
        auto mark = [&](uint32_t q) { if (profilePasses) vkCmdWriteTimestamp(pre, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, f.queries, q); };
        recordScene(pre); mark(4);
        if (fusion) { recordPrep(pre); mark(5); recordPack(pre); mark(6); if (dumpThis) recordDumpPre(pre); }
        else recordCopyOut(pre);
        if (f.queries) vkCmdWriteTimestamp(pre, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, f.queries, t1);
        vkEndCommandBuffer(pre);
        VkSubmitInfo psi{VK_STRUCTURE_TYPE_SUBMIT_INFO}; psi.commandBufferCount = 1; psi.pCommandBuffers = &pre;
        VkResult sr = vkQueueSubmit(queue_, 1, &psi, fgFence_);
        if (sr != VK_SUCCESS) { LOGE("fg pre-submit failed (%d)", (int)sr); return false; }
        fgFencePending_ = true;
        return true;
    };
    // SERIAL / ASYNC: the pack submit, then the NPU in the same render() call.
    auto submitInputsAndInfer = [&](uint32_t t0, uint32_t t1, bool resetQueries) -> bool {
        if (!submitInputs(t0, t1, resetQueries)) return false;
        inferPair(lastRendered_, writeIndex_, asyncPack);
        return true;
    };
    // Present pass: aspect-fit + tonemap from `src` (passthrough: the FUSION frame is already LDR, as presented).
    auto recordPresent = [&](VkCommandBuffer cb, Image& src, bool passthrough) {
        VkClearValue clear{}; clear.color = {{0, 0, 0, 1}};
        VkRenderPassBeginInfo rp{VK_STRUCTURE_TYPE_RENDER_PASS_BEGIN_INFO}; rp.renderPass = presentPass_; rp.framebuffer = swapFbs_[imageIndex];
        rp.renderArea = {{0, 0}, swapExtent_}; rp.clearValueCount = 1; rp.pClearValues = &clear;
        vkCmdBeginRenderPass(cb, &rp, VK_SUBPASS_CONTENTS_INLINE);
        VkViewport vp{0, 0, float(swapExtent_.width), float(swapExtent_.height), 0, 1}; VkRect2D sc{{0, 0}, swapExtent_};
        vkCmdSetViewport(cb, 0, 1, &vp); vkCmdSetScissor(cb, 0, 1, &sc);
        BlitUniforms b{}; b.uvScale[0] = b.uvScale[1] = 1.0f; b.exposure = settings.exposure;
        b.passthrough = passthrough ? 1.0f : 0.0f;
        b.pad[0] = float(preRotate_);   // blit.frag: swapchain position → window position
        double srcA = double(offW_) / double(offH_), dstA = double(windowExtent_.width) / double(std::max(1u, windowExtent_.height));
        if (srcA > dstA) b.uvScale[1] = float(srcA / dstA); else b.uvScale[0] = float(dstA / srcA);
        vkCmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_GRAPHICS, blitPipe_);
        vkCmdBindDescriptorSets(cb, VK_PIPELINE_BIND_POINT_GRAPHICS, blitLayout_, 0, 1, &src.blitSet, 0, nullptr);
        vkCmdPushConstants(cb, blitLayout_, VK_SHADER_STAGE_FRAGMENT_BIT, 0, sizeof b, &b);
        vkCmdDraw(cb, 3, 1, 0, 0);
        vkCmdEndRenderPass(cb);
    };
    // The frame's swapchain submit: waits for the acquired image, signals the present semaphore and f.fence.
    // `fence`: f.fence unless a later submit of this slot carries it (ASYNC2 in-between slot: the compose submit; a fence
    // signal covers everything submitted earlier on the queue, so the frame's wait still covers the present too).
    auto submitFrame = [&](VkCommandBuffer cb, VkFence fence) -> bool {
        VkPipelineStageFlags waitStage = VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT;
        VkSubmitInfo si{VK_STRUCTURE_TYPE_SUBMIT_INFO}; si.waitSemaphoreCount = 1; si.pWaitSemaphores = &f.imageAvailable; si.pWaitDstStageMask = &waitStage;
        si.commandBufferCount = 1; si.pCommandBuffers = &cb; si.signalSemaphoreCount = 1; si.pSignalSemaphores = &presentReady_[imageIndex];
        return vkQueueSubmit(queue_, 1, &si, fence) == VK_SUCCESS;
    };
    auto submitPlain = [&](VkCommandBuffer cb, VkFence fence) -> bool {
        VkSubmitInfo si{VK_STRUCTURE_TYPE_SUBMIT_INFO}; si.commandBufferCount = 1; si.pCommandBuffers = &cb;
        return vkQueueSubmit(queue_, 1, &si, fence) == VK_SUCCESS;
    };
    auto queuePresent = [&] {
        VkPresentInfoKHR pi{VK_STRUCTURE_TYPE_PRESENT_INFO_KHR}; pi.waitSemaphoreCount = 1; pi.pWaitSemaphores = &presentReady_[imageIndex]; pi.swapchainCount = 1; pi.pSwapchains = &swapchain_; pi.pImageIndices = &imageIndex;
        VkResult pr = vkQueuePresentKHR(queue_, &pi);
        if (pr == VK_ERROR_OUT_OF_DATE_KHR || pr == VK_SUBOPTIMAL_KHR) needRecreate_ = true;
    };

    if (asyncPack) {
        // ASYNC render slot: 1. the real frame k-1 goes to the display first (timestamps 0/1).
        VkCommandBuffer cmd = f.cmd;
        vkResetCommandBuffer(cmd, 0);
        vkBeginCommandBuffer(cmd, &bi);
        if (f.queries) { vkCmdResetQueryPool(cmd, f.queries, 0, 8); vkCmdWriteTimestamp(cmd, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, f.queries, 0); }
        recordPresent(cmd, offscreen_[lastRendered_], false);
        if (f.queries) vkCmdWriteTimestamp(cmd, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, f.queries, 1);
        vkEndCommandBuffer(cmd);
        if (!submitFrame(cmd, f.fence)) return false;
        queuePresent();
        // 2. scene k + the NPU input (timestamps 2/3), fence wait, NPU — the next slot composes and presents gen(k-1, k).
        const bool ok = submitInputsAndInfer(2, 3, false);
        if (ok) pending_ = PendingGen{true, lastRendered_, writeIndex_, fgMs, fp, genTick, dumpThis};
        if (f.queries) { f.tsLayout = kTsAsyncRender; f.tsCount = ok ? (profilePasses ? 7 : 4) : 2; }   // query 7 stays unwritten
        f.frameId = presented_;
        out.rendererFrameId = presented_;
        out.renderedScene = true;
        out.generatedScene = false;
        out.fgMs = -1;
        out.instanceCount = count;
        out.renderWidth = offW_; out.renderHeight = offH_;
        out.cpuEncodeMs = nowMs() - cpuStart - blockedMs;
        fgPrepared_[writeIndex_] = fusion && ok;
        lastRendered_ = writeIndex_; writeIndex_ = (writeIndex_ + 1) % 2; ++rendered_; haveRendered_ = true;
        ++presented_;
        frameSlot_ = (frameSlot_ + 1) % kFramesInFlight;
        return true;
    }

    if (async2Pack) {
        // ASYNC2 render slot: 1. the generated frame of the previous pair (composed by the last in-between slot) goes to the
        // display first (timestamps 0/1); before the first pair, or after a failed NPU run, the latest real frame instead.
        const bool showGen = pendingShow_.valid;
        const bool ablatedGen = showGen && pendingShow_.fgMs == -2;
        const double shownFgMs = pendingShow_.fgMs;
        pendingShow_.valid = false;
        VkCommandBuffer cmd = f.cmd;
        vkResetCommandBuffer(cmd, 0);
        vkBeginCommandBuffer(cmd, &bi);
        if (f.queries) { vkCmdResetQueryPool(cmd, f.queries, 0, 8); vkCmdWriteTimestamp(cmd, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, f.queries, 0); }
        recordPresent(cmd, showGen ? generated_ : offscreen_[lastRendered_], showGen && fusion);
        if (f.queries) vkCmdWriteTimestamp(cmd, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, f.queries, 1);
        vkEndCommandBuffer(cmd);
        if (!submitFrame(cmd, f.fence)) return false;
        queuePresent();
        // 2. scene k + the NPU input (timestamps 2/3), no wait — the in-between slot waits, runs the NPU and composes.
        const bool ok = submitInputs(2, 3, false);
        if (ok) pendingNpu_ = PendingGen{true, lastRendered_, writeIndex_, -1, fp, genTick, dumpThis};
        if (f.queries) { f.tsLayout = kTsAsync2Render; f.tsCount = ok ? (profilePasses ? 7 : 4) : 2; }   // query 7 stays unwritten
        f.frameId = presented_;
        out.rendererFrameId = presented_;
        out.renderedScene = true;
        out.generatedScene = showGen && !ablatedGen;
        out.fgMs = out.generatedScene ? shownFgMs : -1;
        out.instanceCount = count;
        out.renderWidth = offW_; out.renderHeight = offH_;
        out.cpuEncodeMs = nowMs() - cpuStart - blockedMs;
        fgPrepared_[writeIndex_] = fusion && ok;
        lastRendered_ = writeIndex_; writeIndex_ = (writeIndex_ + 1) % 2; ++rendered_; haveRendered_ = true;
        ++presented_;
        frameSlot_ = (frameSlot_ + 1) % kFramesInFlight;
        return true;
    }
    if (between2) {
        // ASYNC2 in-between slot: 1. the pair's first real frame k-1 goes to the display first (timestamps 0/1; its own submit,
        // no fence — the compose submit below carries this frame's fence and covers it).
        VkCommandBuffer cmd = f.cmd;
        vkResetCommandBuffer(cmd, 0);
        vkBeginCommandBuffer(cmd, &bi);
        if (f.queries) { vkCmdResetQueryPool(cmd, f.queries, 0, 8); vkCmdWriteTimestamp(cmd, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, f.queries, 0); }
        recordPresent(cmd, offscreen_[npu.prev], false);
        if (f.queries) vkCmdWriteTimestamp(cmd, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, f.queries, 1);
        vkEndCommandBuffer(cmd);
        if (!submitFrame(cmd, VK_NULL_HANDLE)) return false;
        queuePresent();
        // 2. wait for the render slot's scene + NPU-input submit, run the NPU (asyncBlockMs), then compose gen(k-1, k) into
        // the generated image in a second submit (timestamps 2/3, this frame's fence); the next render slot presents it.
        inferPair(npu.prev, npu.cur, true);
        const bool ok = fgMs >= 0 || fgMs == -2;   // -2 = copies-only ablation: compose the stale output, count as not generated
        VkCommandBuffer cmdB = f.cmdPre;             // free during an in-between slot (only render slots use it for the pack)
        vkResetCommandBuffer(cmdB, 0);
        vkBeginCommandBuffer(cmdB, &bi);
        if (f.queries) vkCmdWriteTimestamp(cmdB, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, f.queries, 2);
        if (ok) { if (fusion) recordCompose(cmdB); else recordBlendPull(cmdB); }
        if (f.queries) vkCmdWriteTimestamp(cmdB, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, f.queries, 3);
        vkEndCommandBuffer(cmdB);
        if (!submitPlain(cmdB, f.fence)) return false;
        if (f.queries) { f.tsLayout = kTsAsync2Between; f.tsCount = 4; }
        pendingShow_ = PendingShow{ok, fgMs};
        f.frameId = presented_;
        out.rendererFrameId = presented_;
        out.renderedScene = false;
        out.generatedScene = false;                  // a real frame was presented; the generated one shows on the next render slot
        out.fgMs = -1;
        out.instanceCount = 0;
        out.renderWidth = offW_; out.renderHeight = offH_;
        out.cpuEncodeMs = nowMs() - cpuStart - blockedMs;
        if (npu.dump && fgMs >= 0) {   // debug only: wait for the compose, then write the staged arrays
            vkWaitForFences(device_, 1, &f.fence, VK_TRUE, UINT64_MAX);
            writeDump(npu.genTick, npu.prev, npu.cur, fgMs, cfp.bgMv, cfp.tickS, cfp.bornWindow, cfp.lifeS);
        }
        ++presented_;
        frameSlot_ = (frameSlot_ + 1) % kFramesInFlight;
        return true;
    }

    if (fgFrame && !submitInputsAndInfer(0, 1, true)) return false;   // SERIAL: submit 1 of the generating render slot
    if (composing) fgMs = comp.fgMs;                       // ASYNC composing slot: the NPU ran on the render slot
    const bool ablated = (fgFrame || composing) && fgMs == -2;   // copies-only: present the (stale) output buffer, count as not generated
    const bool showGenerated = (fgFrame || composing) && (fgMs >= 0 || ablated);

    VkCommandBuffer cmd = f.cmd;
    vkResetCommandBuffer(cmd, 0);
    vkBeginCommandBuffer(cmd, &bi);
    if (f.queries) {
        if (!fgFrame) vkCmdResetQueryPool(cmd, f.queries, 0, 8);
        vkCmdWriteTimestamp(cmd, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, f.queries, fgFrame ? 2 : 0);
    }
    if (renderNew && !fgFrame) {
        recordScene(cmd);
        if (fusion) recordPrep(cmd);           // first render slot: prepare frame k so (k, k+1) can be generated
        else if (fgCopy) recordCopyOut(cmd);   // first render slot: seed the input buffer so blend(k-1, k) never reads garbage
    }
    if (showGenerated && fusion) { recordCompose(cmd); if (profilePasses) vkCmdWriteTimestamp(cmd, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, f.queries, composing ? 2 : 7); }
    else if (showGenerated) recordBlendPull(cmd);

    // Present pass: the generated or last rendered image.
    recordPresent(cmd, showGenerated ? generated_ : offscreen_[renderNew ? writeIndex_ : lastRendered_], showGenerated && fusion);
    if (f.queries) {
        vkCmdWriteTimestamp(cmd, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, f.queries, fgFrame ? 3 : 1);
        f.tsLayout = composing ? kTsAsyncCompose : kTsSerial;
        f.tsCount = composing ? (profilePasses && showGenerated ? 3 : 2) : profilePasses && showGenerated ? 8 : fgFrame ? 4 : 2;
    }
    vkEndCommandBuffer(cmd);

    if (!submitFrame(cmd, f.fence)) return false;
    f.frameId = presented_;
    out.rendererFrameId = presented_;
    out.renderedScene = renderNew;
    out.generatedScene = showGenerated && !ablated;
    out.fgMs = (showGenerated && !ablated) ? fgMs : -1;
    out.instanceCount = count;
    out.renderWidth = offW_; out.renderHeight = offH_;
    out.cpuEncodeMs = nowMs() - cpuStart - blockedMs;
    queuePresent();

    if (dumpCompose && showGenerated) {   // debug only: wait for this frame, then write the staged arrays
        vkWaitForFences(device_, 1, &f.fence, VK_TRUE, UINT64_MAX);
        writeDump(composing ? comp.genTick : genTick, composing ? comp.prev : lastRendered_, composeCur, fgMs, cfp.bgMv, cfp.tickS, cfp.bornWindow, cfp.lifeS);
    }
    if (renderNew) {
        fgPrepared_[writeIndex_] = fusion;
        lastRendered_ = writeIndex_; writeIndex_ = (writeIndex_ + 1) % 2; ++rendered_; haveRendered_ = true;
    }
    ++presented_;
    frameSlot_ = (frameSlot_ + 1) % kFramesInFlight;
    return true;
}
