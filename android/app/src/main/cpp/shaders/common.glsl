// Shared GLSL for the Vulkan renderer — port of Shaders.metal.
// Push constants mirror FrameUniforms (48 bytes) from ShaderTypes.h.
layout(push_constant) uniform Frame {
    vec2 cameraPos;
    vec2 viewHalfExtent;
    vec2 arenaHalf;
    vec2 resolution;
    float time;
    float frameDt;
    vec2 cameraDelta;
} u;
