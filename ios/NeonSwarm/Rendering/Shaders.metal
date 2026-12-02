// Shaders.metal — procedural neon rendering. No textures: every object is an
// SDF evaluated inside an instanced quad, composited additively into an HDR
// offscreen target, then tonemapped in a final blit.
#include <metal_stdlib>
#include "ShaderTypes.h"
using namespace metal;

// Mirrors NeonInstance (neon_core.h): 64 bytes, all 4-byte aligned fields.
struct Instance {
    packed_float2 pos;
    float size;
    float rot;
    packed_float3 color;
    float intensity;
    uint shape;
    packed_float2 vel;
    float age;
    uint cls;
    float remaining;               // seconds until lifetime expiry; -1 = unknown (event-driven end)
    uint pad1, pad2;
};

constant uint SHAPE_CIRCLE   = 0;
constant uint SHAPE_SQUARE   = 1;
constant uint SHAPE_TRIANGLE = 2;
constant uint SHAPE_DIAMOND  = 3;
constant uint SHAPE_GLOW     = 4;
constant uint SHAPE_STREAK   = 5;

// Quad extends this far beyond the unit shape so glow has room.
constant float kQuadPad = 2.2;

// ---------------------------------------------------------------- instances
struct InstanceVSOut {
    float4 position [[position]];
    float2 local;                  // shape-space coords, unit shape ~ radius 1
    float3 color;
    float  intensity;
    uint   shape [[flat]];
    float2 motion [[flat]];        // pixels per rendered frame, image space (+y down)
    float  age [[flat]];
    float  remaining [[flat]];
    uint   cls [[flat]];
};

vertex InstanceVSOut instanceVS(uint vid [[vertex_id]], uint iid [[instance_id]],
                                const device Instance* instances [[buffer(BufferIndexInstances)]],
                                constant FrameUniforms& u [[buffer(BufferIndexUniforms)]]) {
    const float2 corners[6] = { {-1,-1}, {1,-1}, {1,1}, {-1,-1}, {1,1}, {-1,1} };
    Instance it = instances[iid];
    float2 c  = corners[vid];
    float2 lp = c * kQuadPad * it.size;
    float cs = cos(it.rot), sn = sin(it.rot);
    float2 wp = float2(it.pos) + float2(lp.x * cs - lp.y * sn, lp.x * sn + lp.y * cs);
    float2 clip = (wp - u.cameraPos) / u.viewHalfExtent;

    InstanceVSOut o;
    o.position  = float4(clip, 0.0, 1.0);
    o.local     = c * kQuadPad;
    o.color     = float3(it.color);
    o.intensity = it.intensity;
    o.shape     = it.shape;
    // First-order screen-space motion: object displacement over the frame
    // window minus camera displacement, converted to pixels (y flipped).
    float2 dWorld = float2(it.vel) * u.frameDt - u.cameraDelta;
    float2 mv = dWorld / u.viewHalfExtent * 0.5 * u.resolution;
    o.motion    = float2(mv.x, -mv.y);
    o.age       = it.age;
    o.remaining = it.remaining;
    o.cls       = it.cls;
    return o;
}

static float sdCircle(float2 p)  { return length(p) - 1.0; }
static float sdBox(float2 p)     { float2 d = abs(p) - 0.85; return length(max(d, 0.0)) + min(max(d.x, d.y), 0.0); }
static float sdDiamond(float2 p) { return (abs(p.x) + abs(p.y) - 1.0) * 0.7071; }
static float sdTriangle(float2 p) {
    p = float2(-p.y, p.x) * 1.05;            // apex points along +x (heading)
    const float k = sqrt(3.0);
    p.x = abs(p.x) - 1.0;
    p.y = p.y + 1.0 / k;
    if (p.x + k * p.y > 0.0) p = float2(p.x - k * p.y, -k * p.x - p.y) / 2.0;
    p.x -= clamp(p.x, -2.0, 0.0);
    return -length(p) * sign(p.y);
}
static float sdStreak(float2 p)  { p.x -= clamp(p.x, -0.75, 0.75); return length(p) - 0.22; }

// Shades one fragment; `coverage` is 1 inside the shape's hard core (used for
// the auxiliary masks), 0 in the glow halo.
static float3 shadeInstance(InstanceVSOut in, thread float& coverage) {
    float2 p = in.local;
    float3 rgb;
    if (in.shape == SHAPE_GLOW) {
        float d = length(p);
        float core = exp(-d * d * 7.0);
        float halo = exp(-d * 2.4) * 0.35;
        rgb = in.color * in.intensity * (core + halo);
        coverage = d <= 1.0 ? 1.0 : 0.0;
    } else if (in.shape == SHAPE_STREAK) {
        float d  = sdStreak(p);
        float aa = fwidth(d) * 1.2;
        float fill = 1.0 - smoothstep(-aa, aa, d);
        float glow = exp(-max(d, 0.0) * 3.5) * 0.45;
        rgb = in.color * in.intensity * (fill + glow);
        coverage = d <= 0.0 ? 1.0 : 0.0;
    } else {
        float d;
        if      (in.shape == SHAPE_SQUARE)   d = sdBox(p);
        else if (in.shape == SHAPE_TRIANGLE) d = sdTriangle(p);
        else if (in.shape == SHAPE_DIAMOND)  d = sdDiamond(p);
        else                                 d = sdCircle(p);
        float aa   = fwidth(d) * 1.2;
        float edge = 1.0 - smoothstep(0.0, aa + 0.10, abs(d));   // bright vector outline
        float fill = 1.0 - smoothstep(-aa, aa, d);               // dim interior
        float glow = exp(-max(d, 0.0) * 4.0) * 0.40;             // outer bloom
        rgb = in.color * in.intensity * (edge * 1.1 + fill * 0.16 + glow);
        coverage = d <= 0.10 ? 1.0 : 0.0;                          // include the outline ring
    }
    return rgb;
}

fragment float4 instanceFS(InstanceVSOut in [[stage_in]]) {
    float cov;
    return float4(shadeInstance(in, cov), 1.0);   // additive: One + One
}

// Capture variant: also writes the auxiliary targets. Attachments 1/2 use
// source-alpha blending with alpha = coverage, so only core pixels overwrite
// (front-most object wins by draw order); alpha accumulates overlap count.
struct AuxOut {
    float4 color  [[color(0)]];
    float4 motion [[color(1)]];
    float4 cls    [[color(2)]];
};

fragment AuxOut instanceFS_aux(InstanceVSOut in [[stage_in]]) {
    float cov;
    float3 rgb = shadeInstance(in, cov);
    AuxOut o;
    o.color  = float4(rgb, 1.0);
    o.motion = float4(in.motion, in.age, cov);
    o.cls    = float4(float(in.cls), in.remaining, 0.0, cov);
    return o;
}

// ------------------------------------------------------------- fullscreen
struct FSQOut {
    float4 position [[position]];
    float2 world;
    float2 uv;
};

static FSQOut fullscreenVertex(uint vid, constant FrameUniforms& u) {
    float2 pos = float2((vid << 1) & 2, vid & 2) * 2.0 - 1.0;   // covers the screen with one triangle
    FSQOut o;
    o.position = float4(pos, 0.0, 1.0);
    o.world = u.cameraPos + pos * u.viewHalfExtent;
    o.uv = float2(pos.x * 0.5 + 0.5, 1.0 - (pos.y * 0.5 + 0.5));
    return o;
}

vertex FSQOut gridVS(uint vid [[vertex_id]], constant FrameUniforms& u [[buffer(BufferIndexUniforms)]]) {
    return fullscreenVertex(vid, u);
}

static float gridLine(float2 w, float spacing) {
    float2 g = abs(fract(w / spacing + 0.5) - 0.5) / fwidth(w / spacing);
    return 1.0 - min(min(g.x, g.y), 1.0);
}

static float3 shadeGrid(float2 w, constant FrameUniforms& u) {
    bool inside = all(abs(w) <= u.arenaHalf);
    float3 col;
    if (inside) {
        col = float3(0.012, 0.014, 0.032);
        col += float3(0.05, 0.13, 0.24) * gridLine(w, 2.0) * 0.45;
        col += float3(0.08, 0.22, 0.38) * gridLine(w, 10.0) * 0.7;
    } else {
        col = float3(0.004, 0.004, 0.010);
    }
    float2 dEdge = u.arenaHalf - abs(w);
    float bd = min(dEdge.x, dEdge.y);
    col += float3(0.2, 0.65, 1.0) * exp(-abs(bd) * 4.0) * 0.9;
    return col;
}

fragment float4 gridFS(FSQOut in [[stage_in]], constant FrameUniforms& u [[buffer(BufferIndexUniforms)]]) {
    return float4(shadeGrid(in.world, u), 1.0);
}

fragment AuxOut gridFS_aux(FSQOut in [[stage_in]], constant FrameUniforms& u [[buffer(BufferIndexUniforms)]]) {
    AuxOut o;
    o.color  = float4(shadeGrid(in.world, u), 1.0);
    o.motion = float4(0.0);      // alpha 0 → leaves the cleared aux values untouched
    o.cls    = float4(0.0);
    return o;
}

// ------------------------------------------------- render-cost effects (heavy scenes)
// Dynamic lights: the first N render instances light the arena floor. Each light is splatted additively into a
// full-resolution light buffer (the 2D-game form of forward lighting: cost ∝ lights × covered pixels); the grid
// shader then reads it. Bloom: the dual-filter pyramid (Bjørge, SIGGRAPH 2015 "Bandwidth-efficient rendering"),
// added back into the HDR frame so frame generation, presentation and capture all see the bloomed image.
struct LightVSOut {
    float4 position [[position]];
    float2 local;                  // -1..1 across the light's disc
    float3 color;
};

vertex LightVSOut lightVS(uint vid [[vertex_id]], uint iid [[instance_id]],
                          const device Instance* instances [[buffer(BufferIndexInstances)]],
                          constant FrameUniforms& u [[buffer(BufferIndexUniforms)]],
                          constant LightUniforms& l [[buffer(2)]]) {
    const float2 corners[6] = { {-1,-1}, {1,-1}, {1,1}, {-1,-1}, {1,1}, {-1,1} };
    Instance it = instances[iid];
    float2 c = corners[vid];
    float2 wp = float2(it.pos) + c * (it.size * l.radiusScale);
    LightVSOut o;
    o.position = float4((wp - u.cameraPos) / u.viewHalfExtent, 0.0, 1.0);
    o.local = c;
    o.color = float3(it.color) * it.intensity * l.intensity;
    return o;
}

fragment float4 lightFS(LightVSOut in [[stage_in]]) {
    float f = saturate(1.0 - dot(in.local, in.local));
    return float4(in.color * (f * f), 1.0);            // additive; smooth falloff to 0 at the radius
}

// Light reaching the floor at this fragment: lines reflect more than the dark tiles; outside the arena, little.
static float3 floorLight(FSQOut in, constant FrameUniforms& u, texture2d<float, access::read> light) {
    float3 L = light.read(uint2(in.position.xy)).rgb;
    bool inside = all(abs(in.world) <= u.arenaHalf);
    float albedo = inside ? 0.10 + 0.55 * gridLine(in.world, 2.0) + 0.8 * gridLine(in.world, 10.0) : 0.02;
    return L * albedo;
}

// Per-pixel light loop (E4, `lightLoop`): a glossy highlight on the floor from the first loopCount lights, evaluated
// analytically at every pixel with no culling, so its cost is ALU ∝ pixels × loopCount, which tile memory can't
// hide (docs/e4-redesign-plan.md). It is a sharper term than the splatted light, not a second copy of it.
static float3 loopLights(FSQOut in, constant FrameUniforms& u, const device Instance* instances, constant LightUniforms& l) {
    float3 acc = float3(0.0);
    for (uint i = 0; i < l.loopCount; ++i) {
        Instance it = instances[i];
        float2 d = (in.world - float2(it.pos)) / (it.size * l.radiusScale);
        float f = saturate(1.0 - dot(d, d));
        f *= f; f *= f;
        acc += float3(it.color) * (it.intensity * f);
    }
    bool inside = all(abs(in.world) <= u.arenaHalf);
    float gloss = inside ? 0.25 + 0.5 * gridLine(in.world, 10.0) : 0.0;
    return acc * (gloss * l.intensity);
}

fragment float4 gridLitFS(FSQOut in [[stage_in]], constant FrameUniforms& u [[buffer(BufferIndexUniforms)]],
                          texture2d<float, access::read> light [[texture(0)]],
                          const device Instance* instances [[buffer(BufferIndexInstances)]],
                          constant LightUniforms& l [[buffer(2)]]) {
    return float4(shadeGrid(in.world, u) + floorLight(in, u, light) + loopLights(in, u, instances, l), 1.0);
}

fragment AuxOut gridLitFS_aux(FSQOut in [[stage_in]], constant FrameUniforms& u [[buffer(BufferIndexUniforms)]],
                              texture2d<float, access::read> light [[texture(0)]],
                              const device Instance* instances [[buffer(BufferIndexInstances)]],
                              constant LightUniforms& l [[buffer(2)]]) {
    AuxOut o;
    o.color  = float4(shadeGrid(in.world, u) + floorLight(in, u, light) + loopLights(in, u, instances, l), 1.0);
    o.motion = float4(0.0);
    o.cls    = float4(0.0);
    return o;
}

static float3 softThreshold(float3 c, float threshold) {   // the usual soft-knee bright pass (knee = threshold / 2)
    float knee = threshold * 0.5 + 1e-4;
    float br = max(c.r, max(c.g, c.b));
    float rq = clamp(br - threshold + knee, 0.0, 2.0 * knee);
    rq = rq * rq / (4.0 * knee);
    return c * (max(rq, br - threshold) / max(br, 1e-4));
}

fragment float4 bloomDownFS(FSQOut in [[stage_in]], texture2d<float> src [[texture(0)]], constant BloomUniforms& b [[buffer(0)]]) {
    constexpr sampler s(filter::linear, address::clamp_to_edge);
    float2 uv = in.uv, h = b.halfPixel;
    float3 sum = src.sample(s, uv).rgb * 4.0 + src.sample(s, uv - h).rgb + src.sample(s, uv + h).rgb
               + src.sample(s, uv + float2(h.x, -h.y)).rgb + src.sample(s, uv - float2(h.x, -h.y)).rgb;
    float3 c = sum / 8.0;
    if (b.prefilter > 0.5) c = softThreshold(c, b.threshold);
    return float4(c, 1.0);
}

static float3 bloomUp(texture2d<float> src, float2 uv, float2 h) {
    constexpr sampler s(filter::linear, address::clamp_to_edge);
    float3 sum = src.sample(s, uv + float2(-2.0 * h.x, 0.0)).rgb + src.sample(s, uv + float2(-h.x, h.y)).rgb * 2.0
               + src.sample(s, uv + float2(0.0, 2.0 * h.y)).rgb + src.sample(s, uv + float2(h.x, h.y)).rgb * 2.0
               + src.sample(s, uv + float2(2.0 * h.x, 0.0)).rgb + src.sample(s, uv + float2(h.x, -h.y)).rgb * 2.0
               + src.sample(s, uv + float2(0.0, -2.0 * h.y)).rgb + src.sample(s, uv + float2(-h.x, -h.y)).rgb * 2.0;
    return sum / 12.0;
}

fragment float4 bloomUpFS(FSQOut in [[stage_in]], texture2d<float> src [[texture(0)]], constant BloomUniforms& b [[buffer(0)]]) {
    return float4(bloomUp(src, in.uv, b.halfPixel), 1.0);                   // additive onto the next finer level
}

fragment float4 bloomCompositeFS(FSQOut in [[stage_in]], texture2d<float> src [[texture(0)]], constant BloomUniforms& b [[buffer(0)]]) {
    return float4(bloomUp(src, in.uv, b.halfPixel) * b.intensity, 1.0);     // additive onto the HDR frame
}

vertex FSQOut effectVS(uint vid [[vertex_id]]) {                             // fullscreen triangle, uv only
    float2 pos = float2((vid << 1) & 2, vid & 2) * 2.0 - 1.0;
    FSQOut o;
    o.position = float4(pos, 0.0, 1.0);
    o.world = float2(0.0);
    o.uv = float2(pos.x * 0.5 + 0.5, 1.0 - (pos.y * 0.5 + 0.5));
    return o;
}

// ------------------------------------------------------------------ blit
vertex FSQOut blitVS(uint vid [[vertex_id]], constant FrameUniforms& u [[buffer(BufferIndexUniforms)]]) {
    return fullscreenVertex(vid, u);
}

fragment float4 blitFS(FSQOut in [[stage_in]],
                       texture2d<float> src [[texture(0)]],
                       constant BlitUniforms& b [[buffer(0)]]) {
    float2 uv = (in.uv - 0.5) * b.uvScale + 0.5 + b.uvOffset;
    if (any(uv < 0.0) || any(uv > 1.0)) return float4(0.0, 0.0, 0.0, 1.0);
    constexpr sampler s(filter::linear, address::clamp_to_edge);
    float3 c = src.sample(s, uv).rgb;
    if (b.passthrough < 0.5) c = 1.0 - exp(-c * b.exposure);   // soft tonemap keeps hot additive cores from clipping
    return float4(c, 1.0);
}
