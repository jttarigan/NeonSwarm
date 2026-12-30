#version 450
// Port of lightFS: smooth falloff to 0 at the radius, added (One + One) into the light buffer.
layout(location = 0) in vec2 vLocal;
layout(location = 1) in vec3 vColor;
layout(location = 0) out vec4 outColor;
void main() {
    float f = clamp(1.0 - dot(vLocal, vLocal), 0.0, 1.0);
    outColor = vec4(vColor * (f * f), 1.0);
}
