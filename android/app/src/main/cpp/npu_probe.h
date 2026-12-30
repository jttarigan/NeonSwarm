// npu_probe.h — NPU feasibility probe (Android NNAPI, no TFLite dependency).
// Builds a small fp16 convolutional network in code, compiles it pinned to each
// NNAPI device (no CPU fallback), and times inference at frame-interpolation
// resolutions. Returns a JSON report; all numbers are measured on-device.
#pragma once
#include <functional>
#include <string>

// The NNAPI devices this phone exposes, for summary.json "device" (the Android analogue of iOS's Neural
// Engine facts): [{"name","type","version","featureLevel"}], enumeration only — nothing is compiled or run.
std::string nnapiDevicesJson();

std::string runNpuProbe(const std::function<void(const std::string&)>& log);
