// FrameGen.metal — the compute passes around the Core ML frame interpolator (frameGenMode COREML, model FUSION).
// Twin of the Android passes (android/app/src/main/cpp/shaders/fg_*.comp, same arithmetic order); both reproduce
// training/nsfg: data.planes() for the planes, model.warp() for w0/w1/m0/m1, FusionNet.forward() for the output.
#include <metal_stdlib>
#include "ShaderTypes.h"
using namespace metal;

static inline int pix(int2 q, constant FgParams& p) { return q.y * p.width + q.x; }

// grid_sample(bilinear, padding "border", align_corners=False) with pixel centres at integer coordinates ==
// clamp the coordinate to [0, size-1], then bilinear between the 4 neighbours.
struct Taps { int i00, i10, i01, i11; float w00, w10, w01, w11; };

static inline Taps taps(float2 s, constant FgParams& p) {
    s = clamp(s, float2(0.0), float2(p.width - 1, p.height - 1));
    float2 f = floor(s);
    int2 i0 = int2(f), i1 = min(i0 + 1, int2(p.width - 1, p.height - 1));
    float2 a = s - f;
    Taps t;
    t.i00 = pix(i0, p); t.i10 = pix(int2(i1.x, i0.y), p); t.i01 = pix(int2(i0.x, i1.y), p); t.i11 = pix(i1, p);
    t.w00 = (1.0 - a.x) * (1.0 - a.y); t.w10 = a.x * (1.0 - a.y); t.w01 = (1.0 - a.x) * a.y; t.w11 = a.x * a.y;
    return t;
}

static inline float3 rgbOf(uint v) { return unpack_unorm4x8_to_float(v).rgb; }
static inline float3 ldrAt(device const uint* b, int i) { return rgbOf(b[i]); }

static inline float3 sampleLdr(device const uint* b, Taps t) {
    return ldrAt(b, t.i00) * t.w00 + ldrAt(b, t.i10) * t.w10 + ldrAt(b, t.i01) * t.w01 + ldrAt(b, t.i11) * t.w11;
}

// born, dying | particle, solid, youth, doom. Vectors + selects, never an array indexed at run time: that spills to
// memory on Apple GPUs. The binary four ride in the alpha byte of the pixel's ldr word (bits 24..27), so the warp's
// four ldr loads bring them along; youth/doom live in the aux buffer, read only when the contract uses them.
struct Masks { float2 a; float4 b; };

static inline Masks masksOf(uint v, device const half2* aux, int i, bool useAux) {
    Masks m;
    m.a = float2(float((v >> 24) & 1u), float((v >> 25) & 1u));
    m.b = float4(float((v >> 26) & 1u), float((v >> 27) & 1u), useAux ? float2(aux[i]) : float2(0.0));
    return m;
}

// Bilinear warp of one frame: colour and masks from the same four ldr words.
static inline void sampleFrame(device const uint* ldr, device const half2* aux, Taps t, bool useAux, thread float3& rgb, thread Masks& m) {
    uint v00 = ldr[t.i00], v10 = ldr[t.i10], v01 = ldr[t.i01], v11 = ldr[t.i11];
    rgb = rgbOf(v00) * t.w00 + rgbOf(v10) * t.w10 + rgbOf(v01) * t.w01 + rgbOf(v11) * t.w11;
    Masks m00 = masksOf(v00, aux, t.i00, useAux), m10 = masksOf(v10, aux, t.i10, useAux);
    Masks m01 = masksOf(v01, aux, t.i01, useAux), m11 = masksOf(v11, aux, t.i11, useAux);
    m.a = m00.a * t.w00 + m10.a * t.w10 + m01.a * t.w01 + m11.a * t.w11;
    m.b = m00.b * t.w00 + m10.b * t.w10 + m01.b * t.w01 + m11.b * t.w11;
}

static inline float maskPlane(Masks m, int k) {   // k indexes (born, dying, particle, solid, youth, doom)
    float r = m.a.x;
    r = k == 1 ? m.a.y : r; r = k == 2 ? m.b.x : r; r = k == 3 ? m.b.y : r; r = k == 4 ? m.b.z : r; r = k == 5 ? m.b.w : r;
    return r;
}

// Core ML tensor element of core pixel q: x/y are [1, C*b*b, Hc/b, Wc/b] — space-to-depth with block b = p.block in
// PyTorch's CRD order (channel c*b*b + dy*b + dx, as on Android) — with rows padded to rowStride halfs; Hc, Wc = the
// frame size / p.fuseDown. b = 1 is the plain [1, C, Hc, Wc] of a model that does space-to-depth itself. Channel c of
// core pixel q is at base + c * step.
struct TensorAt { uint base, step; };

static inline TensorAt tensorAt(int2 q, int rowStride, constant FgParams& p) {
    uint b = uint(p.block), plane = uint(p.height / p.fuseDown) / b * uint(rowStride);
    uint2 u = uint2(q);
    TensorAt t;
    t.base = ((u.y % b) * b + u.x % b) * plane + (u.y / b) * uint(rowStride) + u.x / b;
    t.step = b * b * plane;
    return t;
}

// Pass 1 (after every scene render): the frame as presented + the engine-side planes (data.planes()).
kernel void fgPrep(texture2d<float, access::read> hdr [[texture(0)]],
                   texture2d<float, access::read> auxMotion [[texture(1)]],
                   texture2d<float, access::read> auxClass [[texture(2)]],
                   device uint* ldr [[buffer(0)]],
                   device half2* mvOut [[buffer(1)]],
                   constant FgParams& p [[buffer(2)]],
                   device half2* aux [[buffer(3)]],
                   uint2 gid [[thread_position_in_grid]]) {
    int2 q = int2(gid);
    if (q.x >= p.width || q.y >= p.height) return;
    int i = pix(q, p);
    float3 c = hdr.read(gid).rgb;
    float4 m = auxMotion.read(gid);                  // mv_x, mv_y (px per tick), age_s, overlap
    float2 k = auxClass.read(gid).rg;                // class, remaining_s
    float cls = floor(k.x + 0.5);
    bool fg = cls > 0.5;
    float age = m.z, rem = k.y;
    float2 mv = fg ? m.xy : p.bgMv;                  // the aux plane only covers object cores
    float born = (fg && age < p.bornWindow * p.tickS) ? 1.0 : 0.0;
    float dying = (fg && rem > 0.0 && rem <= 2.0 * p.tickS) ? 1.0 : 0.0;
    float particle = (cls > 0.5 && cls < 1.5) ? 1.0 : 0.0;
    float solid = cls > 1.5 ? 1.0 : 0.0;
    float youth = fg ? 1.0 - clamp(age / p.lifeS, 0.0, 1.0) : 0.0;
    float doom = (fg && rem >= 0.0) ? 1.0 - clamp(rem / p.lifeS, 0.0, 1.0) : 0.0;
    uint bits = uint(born) | uint(dying) << 1 | uint(particle) << 2 | uint(solid) << 3;
    // RGB == blitFS into BGRA8; the alpha byte carries the binary planes.
    ldr[i] = (pack_float_to_unorm4x8(float4(clamp(1.0 - exp(-c * p.exposure), 0.0, 1.0), 0.0)) & 0x00FFFFFFu) | (bits << 24);
    mvOut[i] = half2(mv);
    if (p.auxPlanes != 0) aux[i] = half2(half(youth), half(doom));
}

// One full-resolution pixel's inputs: frames t-1/t+1, their warps to the generated tick, their masks warped alike.
struct Inputs { float3 f0, f1, w0, w1; Masks m0, m1; };

static inline Inputs inputsAt(int2 q, device const uint* ldr0, device const uint* ldr1, device const half2* mv0b, device const half2* mv1b,
                              device const half2* aux0, device const half2* aux1, constant FgParams& p) {
    int i = pix(q, p);
    const bool useAux = p.auxPlanes != 0;
    Inputs v;
    uint c0 = ldr0[i], c1 = ldr1[i];
    v.f0 = rgbOf(c0); v.f1 = rgbOf(c1);
    if (p.useMv != 0) {
        float2 mv0 = float2(mv0b[i]), mv1 = float2(mv1b[i]);
        Taps t0 = taps(float2(q) - mv0, p), t1 = taps(float2(q) + mv1, p);   // w0 = f0 warped by -mv0, w1 = f1 by +mv1
        sampleFrame(ldr0, aux0, t0, useAux, v.w0, v.m0); sampleFrame(ldr1, aux1, t1, useAux, v.w1, v.m1);
    } else {
        v.w0 = v.f0; v.w1 = v.f1;
        v.m0 = masksOf(c0, aux0, i, useAux); v.m1 = masksOf(c1, aux1, i, useAux);
    }
    return v;
}

// Pass 2: the Core ML input from frames t-1 (0) and t+1 (1), channel order from the contract: f0, f1, [w0, w1,] m0, m1.
// One thread per core pixel; fuseDown > 1 averages the fuseDown² full-resolution pixels (avg_pool2d: row by row, then
// divided), else the pixel itself — bit-identical to the full-resolution path. The grid is (W/b, H, b) with
// gid = (cell column, core row, dx): neighbouring lanes are neighbouring cells of one space-to-depth plane row, so a
// SIMD group's stores of one channel form one contiguous run (tools/fg_pack_bench.sh: −10 % on the M5).
kernel void fgPack(device const uint* ldr0 [[buffer(0)]], device const uint* ldr1 [[buffer(1)]],
                   device const half2* mv0 [[buffer(2)]], device const half2* mv1 [[buffer(3)]],
                   device half* x [[buffer(4)]],
                   constant FgParams& p [[buffer(5)]],
                   device const half2* aux0 [[buffer(6)]], device const half2* aux1 [[buffer(7)]],
                   uint3 gid [[thread_position_in_grid]]) {
    int2 c = int2(int(gid.x) * p.block + int(gid.z), int(gid.y));
    const int fd = p.fuseDown;
    if (c.x * fd >= p.width || c.y * fd >= p.height) return;
    Inputs v = inputsAt(c * fd, ldr0, ldr1, mv0, mv1, aux0, aux1, p);
    if (fd > 1) {
        for (int dy = 0; dy < fd; ++dy)
            for (int dx = 0; dx < fd; ++dx) {
                if (dx == 0 && dy == 0) continue;
                Inputs u = inputsAt(c * fd + int2(dx, dy), ldr0, ldr1, mv0, mv1, aux0, aux1, p);
                v.f0 += u.f0; v.f1 += u.f1; v.w0 += u.w0; v.w1 += u.w1;
                v.m0.a += u.m0.a; v.m0.b += u.m0.b; v.m1.a += u.m1.a; v.m1.b += u.m1.b;
            }
        const float n = float(fd * fd);
        v.f0 /= n; v.f1 /= n; v.w0 /= n; v.w1 /= n;
        v.m0.a /= n; v.m0.b /= n; v.m1.a /= n; v.m1.b /= n;
    }
    TensorAt t = tensorAt(c, p.xRowStride, p);
    uint o = t.base;
    x[o] = half(v.f0.r); o += t.step; x[o] = half(v.f0.g); o += t.step; x[o] = half(v.f0.b); o += t.step;
    x[o] = half(v.f1.r); o += t.step; x[o] = half(v.f1.g); o += t.step; x[o] = half(v.f1.b); o += t.step;
    if (p.useMv != 0) {
        x[o] = half(v.w0.r); o += t.step; x[o] = half(v.w0.g); o += t.step; x[o] = half(v.w0.b); o += t.step;
        x[o] = half(v.w1.r); o += t.step; x[o] = half(v.w1.g); o += t.step; x[o] = half(v.w1.b); o += t.step;
    }
    for (int k = 0; k < p.nPlanes; ++k) { x[o] = half(maskPlane(v.m0, p.plane[k])); o += t.step; }
    for (int k = 0; k < p.nPlanes; ++k) { x[o] = half(maskPlane(v.m1, p.plane[k])); o += t.step; }
}

static inline float4 yAt(device const half* y, int2 c, constant FgParams& p) {   // (mask logit, residual rgb) of core pixel c
    TensorAt t = tensorAt(c, p.yRowStride, p);
    return float4(y[t.base], y[t.base + t.step], y[t.base + 2 * t.step], y[t.base + 3 * t.step]);
}

// Pass 3 (after Core ML): frame = clamp(sigmoid(m)*w0 + (1-sigmoid(m))*w1 + residual, 0, 1) → the presented image.
// fuseDown > 1: y is upsampled first, exactly like interpolate(bilinear, align_corners=False) in PyTorch.
kernel void fgCompose(device const uint* ldr0 [[buffer(0)]], device const uint* ldr1 [[buffer(1)]],
                      device const half2* mv0b [[buffer(2)]], device const half2* mv1b [[buffer(3)]],
                      device const half* y [[buffer(4)]],
                      constant FgParams& p [[buffer(5)]],
                      texture2d<float, access::write> out [[texture(0)]],
                      uint2 gid [[thread_position_in_grid]]) {
    int2 q = int2(gid);
    if (q.x >= p.width || q.y >= p.height) return;
    int i = pix(q, p);
    float3 b0, b1;
    if (p.useMv != 0) {
        float2 mv0 = float2(mv0b[i]), mv1 = float2(mv1b[i]);
        b0 = sampleLdr(ldr0, taps(float2(q) - mv0, p)); b1 = sampleLdr(ldr1, taps(float2(q) + mv1, p));
    } else {
        b0 = ldrAt(ldr0, i); b1 = ldrAt(ldr1, i);
    }
    float4 yv;
    if (p.fuseDown == 1) {
        yv = yAt(y, q, p);
    } else {
        const int fd = p.fuseDown;
        int2 cs = int2(p.width / fd, p.height / fd);
        float2 s = max((float2(q) + 0.5) / float(fd) - 0.5, float2(0.0));
        int2 i0 = int2(s), i1 = min(i0 + 1, cs - 1);
        float2 a = s - float2(i0);
        yv = (1.0 - a.y) * ((1.0 - a.x) * yAt(y, i0, p) + a.x * yAt(y, int2(i1.x, i0.y), p))
           + a.y * ((1.0 - a.x) * yAt(y, int2(i0.x, i1.y), p) + a.x * yAt(y, i1, p));
    }
    float mask = 1.0 / (1.0 + exp(-yv.x));
    out.write(float4(clamp(mask * b0 + (1.0 - mask) * b1 + yv.yzw, 0.0, 1.0), 1.0), gid);
}

// MetalFX baseline (MetalFXFrameGen.swift): the engine motion of every pixel — object mv from the aux target (px per
// tick, cores only), the camera motion on the background (same rule as fgPrep) — for MTLFXFrameInterpolator.
kernel void fxMotion(texture2d<float, access::read> auxMotion [[texture(0)]],
                     texture2d<float, access::read> auxClass [[texture(1)]],
                     texture2d<float, access::write> motion [[texture(2)]],
                     constant float2& bgMv [[buffer(0)]],
                     uint2 gid [[thread_position_in_grid]]) {
    if (gid.x >= motion.get_width() || gid.y >= motion.get_height()) return;
    bool fg = floor(auxClass.read(gid).r + 0.5) > 0.5;
    motion.write(float4(fg ? auxMotion.read(gid).xy : bgMv, 0.0, 0.0), gid);
}
