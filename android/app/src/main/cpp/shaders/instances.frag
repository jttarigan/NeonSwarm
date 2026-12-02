#version 450
layout(location = 0) in vec2 vLocal;
layout(location = 1) in vec3 vColor;
layout(location = 2) in float vIntensity;
layout(location = 3) flat in uint vShape;
layout(location = 0) out vec4 outColor;
const uint SHAPE_SQUARE = 1u, SHAPE_TRIANGLE = 2u, SHAPE_DIAMOND = 3u, SHAPE_GLOW = 4u, SHAPE_STREAK = 5u;
float sdCircle(vec2 p)  { return length(p) - 1.0; }
float sdBox(vec2 p)     { vec2 d = abs(p) - 0.85; return length(max(d, 0.0)) + min(max(d.x, d.y), 0.0); }
float sdDiamond(vec2 p) { return (abs(p.x) + abs(p.y) - 1.0) * 0.7071; }
float sdTriangle(vec2 p) {
    p = vec2(-p.y, p.x) * 1.05;
    const float k = sqrt(3.0);
    p.x = abs(p.x) - 1.0;
    p.y = p.y + 1.0 / k;
    if (p.x + k * p.y > 0.0) p = vec2(p.x - k * p.y, -k * p.x - p.y) / 2.0;
    p.x -= clamp(p.x, -2.0, 0.0);
    return -length(p) * sign(p.y);
}
float sdStreak(vec2 p)  { p.x -= clamp(p.x, -0.75, 0.75); return length(p) - 0.22; }
void main() {
    vec2 p = vLocal;
    vec3 rgb;
    if (vShape == SHAPE_GLOW) {
        float d = length(p);
        rgb = vColor * vIntensity * (exp(-d * d * 7.0) + exp(-d * 2.4) * 0.35);
    } else if (vShape == SHAPE_STREAK) {
        float d = sdStreak(p);
        float aa = fwidth(d) * 1.2;
        float fill = 1.0 - smoothstep(-aa, aa, d);
        float glow = exp(-max(d, 0.0) * 3.5) * 0.45;
        rgb = vColor * vIntensity * (fill + glow);
    } else {
        float d;
        if      (vShape == SHAPE_SQUARE)   d = sdBox(p);
        else if (vShape == SHAPE_TRIANGLE) d = sdTriangle(p);
        else if (vShape == SHAPE_DIAMOND)  d = sdDiamond(p);
        else                               d = sdCircle(p);
        float aa   = fwidth(d) * 1.2;
        float edge = 1.0 - smoothstep(0.0, aa + 0.10, abs(d));
        float fill = 1.0 - smoothstep(-aa, aa, d);
        float glow = exp(-max(d, 0.0) * 4.0) * 0.40;
        rgb = vColor * vIntensity * (edge * 1.1 + fill * 0.16 + glow);
    }
    outColor = vec4(rgb, 1.0);   // additive
}
