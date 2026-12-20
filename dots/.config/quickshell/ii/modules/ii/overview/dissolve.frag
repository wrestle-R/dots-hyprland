#version 440
layout(location=0) in vec2 qt_TexCoord0;
layout(location=0) out vec4 fragColor;
layout(std140, binding=0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    float progress;
    vec2 extent;
};
layout(binding=1) uniform sampler2D source;

float noise(vec2 p) {
    vec3 h = fract(p.xyx * vec3(.1031, .1030, .0973));
    h += dot(h, h.yzx + 33.33);
    return fract((h.x + h.y) * h.z);
}
void main() {
    vec2 uv = qt_TexCoord0;
    // A diagonal front breaks the frozen surface into small, uneven tiles.
    vec2 cells = extent / 10.;
    vec2 tile = floor(uv * cells);
    float seed = noise(tile);
    float phase = progress * 1.72 - .63 * (1. - uv.x) - .27 * uv.y - .32 * seed;
    float t = smoothstep(0., .5, phase);
    vec2 drift = vec2(.36 + seed, -.7 - noise(tile.yx + 9.)) * 56. * t * t;
    vec2 sampleAt = uv - drift / extent;
    float edge = max(abs(fract(uv.x*cells.x)-.5), abs(fract(uv.y*cells.y)-.5));
    float alpha = (1. - smoothstep(.44, .5, edge + t * .49)) * (1. - t);
    vec4 pixel = texture(source, sampleAt);
    pixel.rgb = mix(pixel.rgb, vec3(1., .82, .57), .48 * sin(t * 3.14159));
    fragColor = pixel * qt_Opacity * mix(1., alpha, smoothstep(0., .055, phase));
}
