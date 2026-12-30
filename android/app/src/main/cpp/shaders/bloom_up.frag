#version 450
#include "bloom_common.glsl"
// Upsample (bloomUpFS / bloomCompositeFS): 8-tap tent, × intensity (1 into the next finer pyramid level,
// bloomIntensity for the composite into the HDR frame); the pipeline blends it additively (One + One).
void main() {
    vec2 uv = vUv, h = b.halfPixel;
    vec3 sum = texture(src, uv + vec2(-2.0 * h.x, 0.0)).rgb + texture(src, uv + vec2(-h.x, h.y)).rgb * 2.0
             + texture(src, uv + vec2(0.0, 2.0 * h.y)).rgb + texture(src, uv + vec2(h.x, h.y)).rgb * 2.0
             + texture(src, uv + vec2(2.0 * h.x, 0.0)).rgb + texture(src, uv + vec2(h.x, -h.y)).rgb * 2.0
             + texture(src, uv + vec2(0.0, -2.0 * h.y)).rgb + texture(src, uv + vec2(-h.x, -h.y)).rgb * 2.0;
    outColor = vec4(sum / 12.0 * b.intensity, 1.0);
}
