// bloom_common.glsl — dual-filter bloom (Bjørge, SIGGRAPH 2015 "Bandwidth-efficient rendering"), port of the
// bloom*FS functions in Shaders.metal. Fullscreen triangle from blit.vert (vUv: image y down, like Metal's effectVS).
// Push constants mirror BloomUniforms (vk_renderer.cpp BloomPush, 32 bytes).
layout(push_constant) uniform Bloom {
    vec2 halfPixel;         // 0.5 / destination size (tap offsets, in uv)
    float threshold;        // prefilter: HDR luminance where bloom starts (soft knee = threshold / 2)
    float prefilter;        // > 0.5: the first downsample applies the threshold
    float intensity;        // upsample: 1 between pyramid levels, bloomIntensity for the composite into the HDR frame
    float pad0, pad1, pad2;
} b;
layout(set = 0, binding = 0) uniform sampler2D src;
layout(location = 0) in vec2 vUv;
layout(location = 0) out vec4 outColor;
