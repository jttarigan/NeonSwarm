// fg_common.glsl — shared by the frame-generation compute passes (fg_prep / fg_pack / fg_compose).
// Per rendered frame the prep pass writes three buffers (one uint per pixel, row-major, full resolution):
//   ldr  = packUnorm4x8(RGB): the frame exactly as presented (tonemapped, 8-bit) — the model's f0/f1 — with the binary
//          planes as bits of the alpha byte (24 born, 25 dying, 26 particle, 27 solid): the warp's ldr loads bring them
//   mv   = packHalf2x16(mv_x, mv_y)
//   aux  = packHalf2x16(youth, doom), only when pc.auxPlanes (a contract plane needs them, or a verification dump)
// Plane rules and motion-vector units follow "contract" in models/fg/fusion_core.json (training/nsfg/data.py).
// Mirrors FrameGen.metal on iOS; keep the two in step.
layout(push_constant) uniform FgParams {
    int width, height, useMv, nPlanes;          // full-res size; contract flags
    int plane0, plane1, plane2, plane3;         // contract plane i → index into (born, dying, particle, solid, youth, doom)
    int plane4, plane5, cin, block;             // total input channels; space-to-depth block (CRD order)
    float exposure, tickS, bornWindow, lifeS;   // prep only
    vec2 bgMv; int fuseDown, auxPlanes;         // prep: background motion (camera delta over one tick) in px; core at 1/fuseDown;
                                                // auxPlanes != 0: prep writes youth/doom, pack reads them
} pc;

int planeSel(int i) { return i == 0 ? pc.plane0 : i == 1 ? pc.plane1 : i == 2 ? pc.plane2 : i == 3 ? pc.plane3 : i == 4 ? pc.plane4 : pc.plane5; }

// Backward-warp sample position helpers: grid_sample(bilinear, padding "border", align_corners=False) with pixel
// centres at integer coordinates == clamp the coordinate to [0, size-1], then bilinear between the 4 neighbours.
void bilinearTaps(vec2 s, out ivec2 i0, out ivec2 i1, out vec2 a) {
    s = clamp(s, vec2(0.0), vec2(pc.width - 1, pc.height - 1));
    vec2 f = floor(s);
    i0 = ivec2(f);
    i1 = min(i0 + 1, ivec2(pc.width - 1, pc.height - 1));
    a = s - f;
}
int pix(ivec2 q) { return q.y * pc.width + q.x; }

// Buffer blocks cannot be function arguments in GLSL: these macros stamp out one sampler per bound buffer.
#define DEFINE_LDR_SAMPLER(NAME, BUF) \
    vec3 NAME(vec2 s) { \
        ivec2 i0, i1; vec2 a; bilinearTaps(s, i0, i1, a); \
        vec3 v00 = unpackUnorm4x8(BUF[pix(i0)]).rgb, v10 = unpackUnorm4x8(BUF[pix(ivec2(i1.x, i0.y))]).rgb; \
        vec3 v01 = unpackUnorm4x8(BUF[pix(ivec2(i0.x, i1.y))]).rgb, v11 = unpackUnorm4x8(BUF[pix(i1)]).rgb; \
        return v00 * ((1.0 - a.x) * (1.0 - a.y)) + v10 * (a.x * (1.0 - a.y)) + v01 * ((1.0 - a.x) * a.y) + v11 * (a.x * a.y); \
    }
// The six mask planes of one pixel as vectors: a = (born, dying), b = (particle, solid, youth, doom). Vectors + selects,
// never an array indexed at run time — that spills to memory on mobile GPUs (FrameGen.metal, 2026-10-02).
struct Masks { vec2 a; vec4 b; };
Masks masksOf(uint v, vec2 youthDoom) {
    return Masks(vec2(float((v >> 24) & 1u), float((v >> 25) & 1u)), vec4(float((v >> 26) & 1u), float((v >> 27) & 1u), youthDoom));
}
#define AUX_AT(AUX, P) (pc.auxPlanes != 0 ? unpackHalf2x16(AUX[P]) : vec2(0.0))
// Bilinear warp of one frame: colour and masks from the same four ldr words (+ youth/doom from aux when used).
#define DEFINE_FRAME_SAMPLER(NAME, BUF, AUX) \
    void NAME(vec2 s, out vec3 rgb, out Masks m) { \
        ivec2 i0, i1; vec2 a; bilinearTaps(s, i0, i1, a); \
        int p00 = pix(i0), p10 = pix(ivec2(i1.x, i0.y)), p01 = pix(ivec2(i0.x, i1.y)), p11 = pix(i1); \
        uint u00 = BUF[p00], u10 = BUF[p10], u01 = BUF[p01], u11 = BUF[p11]; \
        vec3 v00 = unpackUnorm4x8(u00).rgb, v10 = unpackUnorm4x8(u10).rgb, v01 = unpackUnorm4x8(u01).rgb, v11 = unpackUnorm4x8(u11).rgb; \
        rgb = v00 * ((1.0 - a.x) * (1.0 - a.y)) + v10 * (a.x * (1.0 - a.y)) + v01 * ((1.0 - a.x) * a.y) + v11 * (a.x * a.y); \
        Masks m00 = masksOf(u00, AUX_AT(AUX, p00)), m10 = masksOf(u10, AUX_AT(AUX, p10)); \
        Masks m01 = masksOf(u01, AUX_AT(AUX, p01)), m11 = masksOf(u11, AUX_AT(AUX, p11)); \
        float w00 = (1.0 - a.x) * (1.0 - a.y), w10 = a.x * (1.0 - a.y), w01 = (1.0 - a.x) * a.y, w11 = a.x * a.y; \
        m = Masks(m00.a * w00 + m10.a * w10 + m01.a * w01 + m11.a * w11, m00.b * w00 + m10.b * w10 + m01.b * w01 + m11.b * w11); \
    }
// Plane k of (born, dying, particle, solid, youth, doom).
float maskPlane(Masks m, int k) {
    float r = m.a.x;
    r = k == 1 ? m.a.y : r; r = k == 2 ? m.b.x : r; r = k == 3 ? m.b.y : r; r = k == 4 ? m.b.z : r; r = k == 5 ? m.b.w : r;
    return r;
}
