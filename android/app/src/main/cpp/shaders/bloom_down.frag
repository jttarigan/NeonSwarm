#version 450
#include "bloom_common.glsl"
// Downsample (bloomDownFS): 4× centre + 4 diagonal half-pixel taps; the first level also applies the soft-knee
// bright pass.
vec3 softThreshold(vec3 c, float threshold) {
    float knee = threshold * 0.5 + 1e-4;
    float br = max(c.r, max(c.g, c.b));
    float rq = clamp(br - threshold + knee, 0.0, 2.0 * knee);
    rq = rq * rq / (4.0 * knee);
    return c * (max(rq, br - threshold) / max(br, 1e-4));
}
void main() {
    vec2 uv = vUv, h = b.halfPixel;
    vec3 sum = texture(src, uv).rgb * 4.0 + texture(src, uv - h).rgb + texture(src, uv + h).rgb
             + texture(src, uv + vec2(h.x, -h.y)).rgb + texture(src, uv - vec2(h.x, -h.y)).rgb;
    vec3 c = sum / 8.0;
    if (b.prefilter > 0.5) c = softThreshold(c, b.threshold);
    outColor = vec4(c, 1.0);
}
