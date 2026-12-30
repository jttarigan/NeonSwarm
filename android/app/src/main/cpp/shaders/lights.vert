#version 450
// Dynamic lights (render-cost effects, heavy scenes): the first N render instances as additive discs into the
// light buffer — port of lightVS in Shaders.metal. NeonInstance is read as raw words (see instances.vert).
// Push constants = FrameUniforms (48 bytes, common.glsl order) + the light block (vk_renderer.cpp LightPush).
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
    vec2 pad;
} u;
layout(std430, set = 0, binding = 0) readonly buffer Instances { uint words[]; };
layout(location = 0) out vec2 vLocal;
layout(location = 1) out vec3 vColor;
void main() {
    uint b = gl_InstanceIndex * 16u;
    vec2 pos = vec2(uintBitsToFloat(words[b + 0]), uintBitsToFloat(words[b + 1]));
    float size = uintBitsToFloat(words[b + 2]);
    vec3 color = vec3(uintBitsToFloat(words[b + 4]), uintBitsToFloat(words[b + 5]), uintBitsToFloat(words[b + 6]));
    float intensity = uintBitsToFloat(words[b + 7]);
    const vec2 corners[6] = vec2[6](vec2(-1,-1), vec2(1,-1), vec2(1,1), vec2(-1,-1), vec2(1,1), vec2(-1,1));
    vec2 c = corners[gl_VertexIndex];
    vec2 wp = pos + c * (size * u.radiusScale);
    vec2 clip = (wp - u.cameraPos) / u.viewHalfExtent;
    gl_Position = vec4(clip.x, -clip.y, 0.0, 1.0);   // flip for Vulkan's y-down NDC
    vLocal = c;
    vColor = color * intensity * u.intensity;
}
