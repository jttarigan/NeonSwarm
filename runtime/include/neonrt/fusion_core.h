// fusion_core.h — the NPU part of the trained frame interpolator, loaded from the export
// (models/fg/fusion_core.json + .bin, written by training/nsfg/export.py).
//
// The manifest is a list of layers: SPACE_TO_DEPTH (CRD order) → CONV_2D … → DEPTH_TO_SPACE (CRD order), fp16
// weights with filters in NNAPI order [out, kh, kw, in]. PyTorch's pixel_unshuffle/pixel_shuffle use CRD channel
// order (s2d channel = c*b*b + dy*b + dx); NNAPI's SPACE_TO_DEPTH/DEPTH_TO_SPACE use TensorFlow's DCR order, so a
// runtime must not map those two layers 1:1 onto NNAPI ops. The Android runtime does both rearrangements in its
// shaders and builds the NNAPI graph from `convs` only. `reference()` is an fp32 CPU executor of the whole manifest
// (host test + debugging); `contract` is the input layout the shaders must produce.
#pragma once
#include <cstdint>
#include <string>
#include <vector>

namespace neonrt {

struct FusionConv {
    std::string name;
    int kh = 1, kw = 1, cin = 0, cout = 0;
    bool samePadding = false;        // SAME (3x3: pad 1) or VALID (1x1)
    bool relu = false;               // fused ReLU on the conv output
    bool residual = false;           // output = act(conv(x)) + x
    std::vector<uint16_t> weight;    // fp16, [cout, kh, kw, cin]
    std::vector<uint16_t> bias;      // fp16, [cout]
};

struct FusionContract {
    struct Group { std::string name; int offset = 0, channels = 0; };
    bool useMv = true, useMasks = true, useAux = false, useFwd = false;
    int fuseDown = 1;                 // > 1: the core runs at 1/fuseDown resolution (training --fuse-down); shapes are the core's
    std::vector<std::string> planes;  // plane names inside m0/m1, in channel order (born, dying, particle, solid, youth, doom)
    std::vector<Group> groups;        // f0, f1, w0, w1, m0, m1 [, fw0, fw1] with channel offsets
    float bornWindow = 1.0f;          // born = class>0 && age < bornWindow * tickS
    float lifeS = 3.0f;               // youth/doom scale
    float tickS = 1.0f / 60.0f;       // one simulation tick; the generated frame sits one tick after f0
    const Group* group(const std::string& name) const;
};

struct FusionCoreModel {
    int height = 0, width = 0;        // frame size the manifest was exported for
    int cin = 0;                      // full-resolution input channels
    int block = 1;                    // space-to-depth block
    int outChannels = 0;              // full-resolution output channels (4: mask logit + RGB residual)
    std::vector<FusionConv> convs;
    FusionContract contract;
    std::string format;

    // Parses the manifest text and the weights blob; false + err on any inconsistency.
    bool load(const std::string& manifestJson, const std::vector<uint8_t>& weights, std::string& err);
    // True when the runtime shaders can build this contract (engine mv + masks [+ aux planes]; not the
    // forward-warp inputs, which need a scatter pass).
    bool runtimeSupported(std::string& why) const;
    // fp32 reference of the whole manifest: x NCHW [1, cin, h, w] → y NCHW [1, outChannels, h, w];
    // h, w multiples of block (convolutions are size-agnostic).
    void reference(const float* x, int h, int w, float* y) const;
    double gmac(int h, int w) const;  // multiply-accumulates per frame of the convolutions, 1e9
    int s2dChannels() const { return cin * block * block; }
    int s2dOutChannels() const { return outChannels * block * block; }
};

float halfToFloat(uint16_t h);
uint16_t floatToHalf(float f);   // round-to-nearest-even

} // namespace neonrt
