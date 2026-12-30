// ShaderTypes.h — structs shared between Swift (via bridging header) and Metal.
// Keep every field 16-byte-friendly; both sides read these byte-for-byte.
#ifndef ShaderTypes_h
#define ShaderTypes_h

#include <simd/simd.h>

typedef enum {
    BufferIndexInstances = 0,
    BufferIndexUniforms  = 1
} BufferIndex;

typedef struct {
    vector_float2 cameraPos;        // world-space view centre
    vector_float2 viewHalfExtent;   // world units from centre to edge (x, y)
    vector_float2 arenaHalf;        // arena half extents
    vector_float2 resolution;       // offscreen target size in pixels
    float time;                     // simulated seconds (for shader effects)
    float frameDt;                  // simulated seconds since the previous *rendered* frame
    vector_float2 cameraDelta;      // cameraPos - previous rendered frame's cameraPos
} FrameUniforms;

typedef struct {
    vector_float2 uvScale;          // aspect-fit mapping from drawable uv to source uv
    vector_float2 uvOffset;
    float exposure;                 // tonemap exposure for the additive HDR target
    float passthrough;              // > 0.5: copy source without tonemapping (already LDR)
    float pad1, pad2;
} BlitUniforms;

// Render-cost effects (SceneEffects.swift; NeonBenchmarkConfig bloom*/light*): renderer-only, heavy-scene axis.
typedef struct {
    float radiusScale;              // light radius = instance size × radiusScale (world units)
    float intensity;                // light colour = instance colour × instance intensity × intensity
    uint32_t loopCount;             // lit floor: lights evaluated per pixel (min(lightLoop, instances)); 0 = off
    float pad1;
} LightUniforms;

typedef struct {
    vector_float2 halfPixel;        // 0.5 / destination size (dual-filter tap offsets, in uv)
    float threshold;                // prefilter: HDR luminance where bloom starts (soft knee = threshold / 2)
    float prefilter;                // > 0.5: first downsample applies the threshold
    float intensity;                // composite: bloom added to the HDR frame
    float pad0, pad1, pad2;
} BloomUniforms;

// Auxiliary (research) targets, written only inside each shape's SDF core:
//   attachment 1 (rgba16Float): motion vector x, y in pixels per rendered frame
//                               (image space, +y down), object age in seconds,
//                               and overlap count (additive coverage)
//   attachment 2 (rg16Float):   NeonObjectClass of the front-most object, and its remaining lifetime in
//                               seconds (-1 = unknown: enemies/player end by gameplay events; 0 on background).
//                               age < frame_dt = born in this frame window, 0 < remaining <= frame_dt = gone in the next
typedef enum {
    AuxAttachmentMotion = 1,
    AuxAttachmentClass  = 2
} AuxAttachment;

// Frame generation (FrameGen.metal; the Vulkan twin is fg_common.glsl on Android). Per rendered frame fgPrep writes
//   ldr  uint per pixel  = RGB8 unorm: the frame exactly as presented (tonemapped, 8-bit) — the model's f0/f1 — and in
//                          the alpha byte the binary planes as bits (24 born, 25 dying, 26 particle, 27 solid)
//   mv   half2 per pixel = engine motion (px per tick, +y down)
//   aux  half2 per pixel = (youth, doom), only when auxPlanes (a contract plane needs them, or a verification dump)
// following "contract" in models/fg/fusion_core.json; fgPack builds the Core ML input x [1, cin*b*b, H/b, W/b] (fp16,
// space-to-depth block b, rows padded to xRowStride halfs by the IOSurface) and fgCompose recombines the output
// y [1, 4*b*b, H/b, W/b]; b = 1 for a model that does space-to-depth itself. With fuseDown f > 1 (contract fuse_down)
// H, W here are the core's H/f, W/f: x = avg_pool2d(inputs, f), y is upsampled bilinearly back to full resolution.
typedef struct {
    int32_t width, height, useMv, nPlanes;      // full-res size; contract flags
    int32_t plane[6];                           // contract plane i → index into (born, dying, particle, solid, youth, doom)
    int32_t cin, block;                         // total input channels; space-to-depth block of the NPU tensors (1 = none)
    float exposure, tickS, bornWindow, lifeS;   // prep: tonemap exposure, one sim tick, born window, youth/doom scale
    vector_float2 bgMv;                         // prep: background motion (camera delta over one tick) in px, +y down
    int32_t xRowStride, yRowStride;             // Core ML tensors: row stride in halfs
    int32_t fuseDown, auxPlanes;                // core at 1/fuseDown resolution: pack averages fuseDown² pixels, compose upsamples y;
                                                // auxPlanes != 0: prep writes youth/doom, pack reads them
} FgParams;

#endif /* ShaderTypes_h */
