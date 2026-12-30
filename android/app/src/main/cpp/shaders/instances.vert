#version 450
#include "common.glsl"
// NeonInstance is 64 bytes of 4-byte fields; read as raw floats/uints so the
// layout matches the C struct exactly (std430 would realign vec2/vec3).
layout(std430, set = 0, binding = 0) readonly buffer Instances { uint words[]; };
layout(location = 0) out vec2 vLocal;
layout(location = 1) out vec3 vColor;
layout(location = 2) out float vIntensity;
layout(location = 3) flat out uint vShape;
const float kQuadPad = 2.2;
void main() {
    uint b = gl_InstanceIndex * 16u;
    vec2 pos = vec2(uintBitsToFloat(words[b + 0]), uintBitsToFloat(words[b + 1]));
    float size = uintBitsToFloat(words[b + 2]);
    float rot = uintBitsToFloat(words[b + 3]);
    vec3 color = vec3(uintBitsToFloat(words[b + 4]), uintBitsToFloat(words[b + 5]), uintBitsToFloat(words[b + 6]));
    float intensity = uintBitsToFloat(words[b + 7]);
    uint shape = words[b + 8];

    const vec2 corners[6] = vec2[6](vec2(-1,-1), vec2(1,-1), vec2(1,1), vec2(-1,-1), vec2(1,1), vec2(-1,1));
    vec2 c = corners[gl_VertexIndex];
    vec2 lp = c * kQuadPad * size;
    float cs = cos(rot), sn = sin(rot);
    vec2 wp = pos + vec2(lp.x * cs - lp.y * sn, lp.x * sn + lp.y * cs);
    vec2 clip = (wp - u.cameraPos) / u.viewHalfExtent;
    gl_Position = vec4(clip.x, -clip.y, 0.0, 1.0);   // flip for Vulkan's y-down NDC
    vLocal = c * kQuadPad;
    vColor = color;
    vIntensity = intensity;
    vShape = shape;
}
