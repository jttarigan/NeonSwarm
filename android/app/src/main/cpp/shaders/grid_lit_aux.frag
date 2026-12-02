#version 450
// Lit variant of grid_aux.frag (frame generation + render-cost effects) — port of gridLitFS_aux: aux outputs carry
// alpha 0, leaving the cleared aux values (background) untouched under the source-alpha blend.
// Push constants = FrameUniforms (common.glsl order) + the light block (vk_renderer.cpp LightPush); the instances SSBO
// (set 1) feeds the per-pixel light loop. NeonInstance is read as raw words (see instances.vert).
layout(push_constant) uniform Light {
    vec2 cameraPos;
    vec2 viewHalfExtent;
    vec2 arenaHalf;
    vec2 resolution;
    float time;
    float frameDt;
    vec2 cameraDelta;
    float radiusScale;      // light radius = instance size × radiusScale (world units)
    float intensity;        // light colour = instance colour × instance intensity × intensity
    uint loopCount;         // lights evaluated per pixel (min(lightLoop, instances)); 0 = off
    float pad;
} u;
layout(set = 0, binding = 0) uniform sampler2D lightTex;
layout(std430, set = 1, binding = 0) readonly buffer Instances { uint words[]; };
layout(location = 0) in vec2 vWorld;
layout(location = 0) out vec4 outColor;
layout(location = 1) out vec4 outMotion;
layout(location = 2) out vec4 outClass;
float gridLine(vec2 w, float spacing) {
    vec2 g = abs(fract(w / spacing + 0.5) - 0.5) / fwidth(w / spacing);
    return 1.0 - min(min(g.x, g.y), 1.0);
}
vec3 shadeGrid(vec2 w) {
    bool inside = all(lessThanEqual(abs(w), u.arenaHalf));
    vec3 col;
    if (inside) {
        col = vec3(0.012, 0.014, 0.032);
        col += vec3(0.05, 0.13, 0.24) * gridLine(w, 2.0) * 0.45;
        col += vec3(0.08, 0.22, 0.38) * gridLine(w, 10.0) * 0.7;
    } else {
        col = vec3(0.004, 0.004, 0.010);
    }
    vec2 dEdge = u.arenaHalf - abs(w);
    float bd = min(dEdge.x, dEdge.y);
    col += vec3(0.2, 0.65, 1.0) * exp(-abs(bd) * 4.0) * 0.9;
    return col;
}
// Light reaching the floor at this fragment (port of floorLight): lines reflect more than the dark tiles; outside
// the arena, little. The grid lines are evaluated outside the branch so their derivatives stay well defined.
vec3 floorLight(vec2 w) {
    vec3 L = texelFetch(lightTex, ivec2(gl_FragCoord.xy), 0).rgb;
    bool inside = all(lessThanEqual(abs(w), u.arenaHalf));
    float g2 = gridLine(w, 2.0), g10 = gridLine(w, 10.0);
    float albedo = inside ? 0.10 + 0.55 * g2 + 0.8 * g10 : 0.02;
    return L * albedo;
}
// Per-pixel light loop (port of loopLights): a glossy highlight from the first loopCount lights, evaluated at every
// pixel with no culling (ALU ∝ pixels × loopCount). The grid line is evaluated before the branch, as above.
vec3 loopLights(vec2 w) {
    vec3 acc = vec3(0.0);
    for (uint i = 0u; i < u.loopCount; ++i) {
        uint b = i * 16u;
        vec2 pos = vec2(uintBitsToFloat(words[b + 0u]), uintBitsToFloat(words[b + 1u]));
        float size = uintBitsToFloat(words[b + 2u]);
        vec3 color = vec3(uintBitsToFloat(words[b + 4u]), uintBitsToFloat(words[b + 5u]), uintBitsToFloat(words[b + 6u]));
        float inten = uintBitsToFloat(words[b + 7u]);
        vec2 d = (w - pos) / (size * u.radiusScale);
        float f = clamp(1.0 - dot(d, d), 0.0, 1.0);
        f *= f; f *= f;
        acc += color * (inten * f);
    }
    bool inside = all(lessThanEqual(abs(w), u.arenaHalf));
    float g10 = gridLine(w, 10.0);
    float gloss = inside ? 0.25 + 0.5 * g10 : 0.0;
    return acc * (gloss * u.intensity);
}
void main() {
    outColor = vec4(shadeGrid(vWorld) + floorLight(vWorld) + loopLights(vWorld), 1.0);
    outMotion = vec4(0.0);
    outClass = vec4(0.0);
}
