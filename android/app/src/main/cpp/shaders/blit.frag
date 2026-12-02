#version 450
layout(push_constant) uniform Blit { vec2 uvScale; vec2 uvOffset; float exposure; float passthrough; vec2 pad; } b;
layout(set = 0, binding = 0) uniform sampler2D src;
layout(location = 0) in vec2 vUv;
layout(location = 0) out vec4 outColor;
void main() {
    // Pre-rotation (vk_renderer.cpp createSwapchain): pad.x = quarter turns clockwise from the window to the swapchain
    // image (the panel's orientation); vUv is a swapchain position, w the window position it shows. 0 = no rotation.
    vec2 w = vUv;
    int turns = int(b.pad.x + 0.5);
    if (turns == 1) w = vec2(vUv.y, 1.0 - vUv.x);
    else if (turns == 2) w = 1.0 - vUv;
    else if (turns == 3) w = vec2(1.0 - vUv.y, vUv.x);
    vec2 uv = (w - 0.5) * b.uvScale + 0.5 + b.uvOffset;
    if (any(lessThan(uv, vec2(0.0))) || any(greaterThan(uv, vec2(1.0)))) { outColor = vec4(0, 0, 0, 1); return; }
    vec3 c = texture(src, uv).rgb;
    if (b.passthrough < 0.5) c = 1.0 - exp(-c * b.exposure);
    outColor = vec4(c, 1.0);
}
