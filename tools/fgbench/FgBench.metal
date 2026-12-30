// FgBench.metal — Mac-side timing + bit-exactness harness for the frame-generation passes (tools/fg_pack_bench.sh).
// Includes the app's FrameGen.metal unchanged and adds the passes of 93278f7 frozen as the reference (fgPrepRef /
// fgPackRef / fgComposeRef: planes = 2 x half4 per pixel) that every rewrite must reproduce bit for bit, plus
// diagnostics that split a pack's read cost from its write cost.
#include "FrameGen.metal"

// --- reference helpers (93278f7): planes 2 x half4 per pixel = (mv_x, mv_y, born, dying) (particle, solid, youth, doom)
static inline Masks refMasksAt(device const half4* pl, int i) {
    Masks m; m.a = float2(pl[2 * i].zw); m.b = float4(pl[2 * i + 1]); return m;
}

static inline Masks refSampleMasks(device const half4* pl, Taps t) {
    Masks m00 = refMasksAt(pl, t.i00), m10 = refMasksAt(pl, t.i10), m01 = refMasksAt(pl, t.i01), m11 = refMasksAt(pl, t.i11);
    Masks o;
    o.a = m00.a * t.w00 + m10.a * t.w10 + m01.a * t.w01 + m11.a * t.w11;
    o.b = m00.b * t.w00 + m10.b * t.w10 + m01.b * t.w01 + m11.b * t.w11;
    return o;
}

static inline Inputs refInputsAt(int2 q, device const uint* ldr0, device const uint* ldr1,
                                 device const half4* pl0, device const half4* pl1, constant FgParams& p) {
    int i = pix(q, p);
    Inputs v;
    v.f0 = ldrAt(ldr0, i); v.f1 = ldrAt(ldr1, i);
    if (p.useMv != 0) {
        float2 mv0 = float2(pl0[2 * i].xy), mv1 = float2(pl1[2 * i].xy);
        Taps t0 = taps(float2(q) - mv0, p), t1 = taps(float2(q) + mv1, p);
        v.w0 = sampleLdr(ldr0, t0); v.w1 = sampleLdr(ldr1, t1);
        v.m0 = refSampleMasks(pl0, t0); v.m1 = refSampleMasks(pl1, t1);
    } else {
        v.w0 = v.f0; v.w1 = v.f1;
        v.m0 = refMasksAt(pl0, i); v.m1 = refMasksAt(pl1, i);
    }
    return v;
}

kernel void fgPrepRef(texture2d<float, access::read> hdr [[texture(0)]],
                      texture2d<float, access::read> auxMotion [[texture(1)]],
                      texture2d<float, access::read> auxClass [[texture(2)]],
                      device uint* ldr [[buffer(0)]],
                      device half4* planes [[buffer(1)]],
                      constant FgParams& p [[buffer(2)]],
                      uint2 gid [[thread_position_in_grid]]) {
    int2 q = int2(gid);
    if (q.x >= p.width || q.y >= p.height) return;
    int i = pix(q, p);
    float3 c = hdr.read(gid).rgb;
    ldr[i] = pack_float_to_unorm4x8(float4(clamp(1.0 - exp(-c * p.exposure), 0.0, 1.0), 1.0));
    float4 m = auxMotion.read(gid);
    float2 k = auxClass.read(gid).rg;
    float cls = floor(k.x + 0.5);
    bool fg = cls > 0.5;
    float age = m.z, rem = k.y;
    float2 mv = fg ? m.xy : p.bgMv;
    float born = (fg && age < p.bornWindow * p.tickS) ? 1.0 : 0.0;
    float dying = (fg && rem > 0.0 && rem <= 2.0 * p.tickS) ? 1.0 : 0.0;
    float particle = (cls > 0.5 && cls < 1.5) ? 1.0 : 0.0;
    float solid = cls > 1.5 ? 1.0 : 0.0;
    float youth = fg ? 1.0 - clamp(age / p.lifeS, 0.0, 1.0) : 0.0;
    float doom = (fg && rem >= 0.0) ? 1.0 - clamp(rem / p.lifeS, 0.0, 1.0) : 0.0;
    planes[2 * i] = half4(half2(mv), half(born), half(dying));
    planes[2 * i + 1] = half4(half(particle), half(solid), half(youth), half(doom));
}

kernel void fgPackRef(device const uint* ldr0 [[buffer(0)]], device const uint* ldr1 [[buffer(1)]],
                      device const half4* pl0 [[buffer(2)]], device const half4* pl1 [[buffer(3)]],
                      device half* x [[buffer(4)]],
                      constant FgParams& p [[buffer(5)]],
                      uint2 gid [[thread_position_in_grid]]) {
    int2 c = int2(gid);
    const int fd = p.fuseDown;
    if (c.x * fd >= p.width || c.y * fd >= p.height) return;
    Inputs v = refInputsAt(c * fd, ldr0, ldr1, pl0, pl1, p);
    if (fd > 1) {
        for (int dy = 0; dy < fd; ++dy)
            for (int dx = 0; dx < fd; ++dx) {
                if (dx == 0 && dy == 0) continue;
                Inputs u = refInputsAt(c * fd + int2(dx, dy), ldr0, ldr1, pl0, pl1, p);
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

kernel void fgComposeRef(device const uint* ldr0 [[buffer(0)]], device const uint* ldr1 [[buffer(1)]],
                         device const half4* pl0 [[buffer(2)]], device const half4* pl1 [[buffer(3)]],
                         device const half* y [[buffer(4)]],
                         constant FgParams& p [[buffer(5)]],
                         texture2d<float, access::write> out [[texture(0)]],
                         uint2 gid [[thread_position_in_grid]]) {
    int2 q = int2(gid);
    if (q.x >= p.width || q.y >= p.height) return;
    int i = pix(q, p);
    float3 b0, b1;
    if (p.useMv != 0) {
        float2 mv0 = float2(pl0[2 * i].xy), mv1 = float2(pl1[2 * i].xy);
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

// --- diagnostics (not exact): the pack's write pattern alone, and its reads alone (old and new plane layout) ---
kernel void diagWriteOnly(device half* x [[buffer(4)]], constant FgParams& p [[buffer(5)]], uint2 gid [[thread_position_in_grid]]) {
    int2 c = int2(gid);
    if (c.x * p.fuseDown >= p.width || c.y * p.fuseDown >= p.height) return;
    TensorAt t = tensorAt(c, p.xRowStride, p);
    uint o = t.base;
    for (int k = 0; k < p.cin; ++k) { x[o] = half(k + c.x); o += t.step; }
}

static inline float inputsSum(Inputs u) {
    return dot(u.f0 + u.f1 + u.w0 + u.w1, float3(1.0)) + dot(u.m0.b + u.m1.b, float4(1.0)) + dot(u.m0.a + u.m1.a, float2(1.0));
}

kernel void diagReadOnlyRef(device const uint* ldr0 [[buffer(0)]], device const uint* ldr1 [[buffer(1)]],
                            device const half4* pl0 [[buffer(2)]], device const half4* pl1 [[buffer(3)]],
                            device half* x [[buffer(4)]], constant FgParams& p [[buffer(5)]], uint2 gid [[thread_position_in_grid]]) {
    int2 c = int2(gid);
    const int fd = p.fuseDown;
    if (c.x * fd >= p.width || c.y * fd >= p.height) return;
    float s = 0.0;
    for (int dy = 0; dy < fd; ++dy) for (int dx = 0; dx < fd; ++dx) s += inputsSum(refInputsAt(c * fd + int2(dx, dy), ldr0, ldr1, pl0, pl1, p));
    x[c.y * (p.width / fd) + c.x] = half(s);   // one dense, coalesced store per core pixel
}

kernel void diagReadOnly(device const uint* ldr0 [[buffer(0)]], device const uint* ldr1 [[buffer(1)]],
                         device const half2* mv0 [[buffer(2)]], device const half2* mv1 [[buffer(3)]],
                         device half* x [[buffer(4)]], constant FgParams& p [[buffer(5)]],
                         device const half2* aux0 [[buffer(6)]], device const half2* aux1 [[buffer(7)]], uint2 gid [[thread_position_in_grid]]) {
    int2 c = int2(gid);
    const int fd = p.fuseDown;
    if (c.x * fd >= p.width || c.y * fd >= p.height) return;
    float s = 0.0;
    for (int dy = 0; dy < fd; ++dy) for (int dx = 0; dx < fd; ++dx) s += inputsSum(inputsAt(c * fd + int2(dx, dy), ldr0, ldr1, mv0, mv1, aux0, aux1, p));
    x[c.y * (p.width / fd) + c.x] = half(s);
}

