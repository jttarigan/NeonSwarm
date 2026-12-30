#version 450
#include "common.glsl"
// Frame-generation variant of instances.vert (kept separate so the plain pipeline's SPIR-V is unchanged):
// also passes the first-order screen-space motion, age, remaining lifetime and object class to the aux targets.
// Port of instanceVS in Shaders.metal.
layout(std430, set = 0, binding = 0) readonly buffer Instances { uint words[]; };
layout(location = 0) out vec2 vLocal;
layout(location = 1) out vec3 vColor;
layout(location = 2) out float vIntensity;
layout(location = 3) flat out uint vShape;
layout(location = 4) flat out vec2 vMotion;      // px per u.frameDt, image space (+y down)
layout(location = 5) flat out float vAge;
layout(location = 6) flat out float vRemaining;
layout(location = 7) flat out uint vCls;
const float kQuadPad = 2.2;
void main() {
    uint b = gl_InstanceIndex * 16u;
    vec2 pos = vec2(uintBitsToFloat(words[b + 0]), uintBitsToFloat(words[b + 1]));
    float size = uintBitsToFloat(words[b + 2]);
    float rot = uintBitsToFloat(words[b + 3]);
    vec3 color = vec3(uintBitsToFloat(words[b + 4]), uintBitsToFloat(words[b + 5]), uintBitsToFloat(words[b + 6]));
    float intensity = uintBitsToFloat(words[b + 7]);
    uint shape = words[b + 8];
    vec2 vel = vec2(uintBitsToFloat(words[b + 9]), uintBitsToFloat(words[b + 10]));

    const vec2 corners[6] = vec2[6](vec2(-1,-1), vec2(1,-1), vec2(1,1), vec2(-1,-1), vec2(1,1), vec2(-1,1));
    vec2 c = corners[gl_VertexIndex];
    vec2 lp = c * kQuadPad * size;
    float cs = cos(rot), sn = sin(rot);
    vec2 wp = pos + vec2(lp.x * cs - lp.y * sn, lp.x * sn + lp.y * cs);
    vec2 clip = (wp - u.cameraPos) / u.viewHalfExtent;
    gl_Position = vec4(clip.x, -clip.y, 0.0, 1.0);
    vLocal = c * kQuadPad;
    vColor = color;
    vIntensity = intensity;
    vShape = shape;
    vec2 dWorld = vel * u.frameDt - u.cameraDelta;
    vec2 mv = dWorld / u.viewHalfExtent * 0.5 * u.resolution;
    vMotion = vec2(mv.x, -mv.y);
    vAge = uintBitsToFloat(words[b + 11]);
    vCls = words[b + 12];
    vRemaining = uintBitsToFloat(words[b + 13]);
}
