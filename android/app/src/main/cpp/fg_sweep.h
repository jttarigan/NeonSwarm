// fg_sweep.h — `--ez fgLatencySweep true`: NNAPI latency of the candidate fusion cores in <external files>/fg_sweep
// (training/nsfg/cost_sweep.py manifests + fp16 weights, random values — latency does not depend on them), each
// compiled and run exactly like the FUSION path (FrameInterpolator: one accelerator, no CPU fallback, AHardwareBuffer
// tensors imported into Vulkan). Runs on the render thread before the suite; returns the fg_sweep.json text.
#pragma once
#include <vulkan/vulkan.h>
#include <functional>
#include <string>

std::string runFgSweep(VkDevice device, VkPhysicalDevice phys, const std::string& dir, int preference, bool burst,
                       const std::function<void(const std::string&)>& log);
