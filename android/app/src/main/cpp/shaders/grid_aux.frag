#version 450
#include "common.glsl"
// Frame-generation variant of grid.frag: aux outputs carry alpha 0, which leaves the cleared aux values (background)
// untouched under the source-alpha blend — port of gridFS_aux in Shaders.metal.
layout(location = 0) in vec2 vWorld;
layout(location = 0) out vec4 outColor;
layout(location = 1) out vec4 outMotion;
layout(location = 2) out vec4 outClass;
float gridLine(vec2 w, float spacing) {
    vec2 g = abs(fract(w / spacing + 0.5) - 0.5) / fwidth(w / spacing);
    return 1.0 - min(min(g.x, g.y), 1.0);
}
void main() {
    vec2 w = vWorld;
    bool inside = all(lessThanEqual(abs(w), u.arenaHalf));
    vec3 col;
    if (inside) {
        col = vec3(0.012, 0.014, 0.032);
        col += vec3(0.05, 0.13, 0.24) * gridLine(w, 2.0) * 0.45;
        col += vec3(0.08, 0.22, 0.38) * gridLine(w, 10.0) * 0.7;
    } else {
        col = vec3(0.004, 0.004, 0.010);
    }
    vec2 dEdge = u.arenaHalf - abs(w);
    float bd = min(dEdge.x, dEdge.y);
    col += vec3(0.2, 0.65, 1.0) * exp(-abs(bd) * 4.0) * 0.9;
    outColor = vec4(col, 1.0);
    outMotion = vec4(0.0);
    outClass = vec4(0.0);
}
