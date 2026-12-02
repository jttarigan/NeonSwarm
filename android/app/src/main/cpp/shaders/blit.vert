#version 450
layout(location = 0) out vec2 vUv;
void main() {
    vec2 ndc = vec2((gl_VertexIndex << 1) & 2, gl_VertexIndex & 2) * 2.0 - 1.0;
    gl_Position = vec4(ndc, 0.0, 1.0);
    vUv = ndc * 0.5 + 0.5;          // Vulkan: NDC y down == image y down, no flip
}
