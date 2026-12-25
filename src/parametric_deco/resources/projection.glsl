// Shared verbatim by the desktop WebGL renderer and generated ISF; visuals/software.py
// is the same program in numpy. Every motion repeats after one cycle.
#define DECO_TAU 6.28318530718

struct DecoPoint { vec2 local; vec3 world; float path, edge, outline, module, part, mask, valid; };
struct DecoLayer {
    vec4 kind;    // effect, coordinate, wave, blend
    vec4 motion;  // speed, phase, repeats, width
    vec4 look;    // softness, brightness, opacity, layer index
    vec4 bend;    // mirror, warp, warp scale, twist
    vec4 place;   // stagger, scatter, centre x, centre y
    vec4 zone;    // edge style, edge width, low, high
    vec4 tint;    // colour count, colour source, span, speed
    vec4 color, background, color2, color3, color4;
};

float decoHash(vec2 p) {
    vec3 q = fract(vec3(p.x, p.y, p.x) * 0.1031);
    q += dot(q, q.yzx + 33.33);
    return fract((q.x + q.y) * q.z);
}
float decoSlope(vec2 i, vec2 f) {
    float a = DECO_TAU * decoHash(i);
    return dot(vec2(cos(a), sin(a)), f);
}
float decoNoise(vec2 p) {
    vec2 i = floor(p), f = fract(p), s = f * f * (3.0 - 2.0 * f);
    float low = mix(decoSlope(i, f), decoSlope(i + vec2(1.0, 0.0), f - vec2(1.0, 0.0)), s.x);
    float high = mix(decoSlope(i + vec2(0.0, 1.0), f - vec2(0.0, 1.0)),
                     decoSlope(i + vec2(1.0, 1.0), f - vec2(1.0, 1.0)), s.x);
    return clamp(0.5 + 0.8 * mix(low, high, s.y), 0.0, 1.0);
}
// Noise sampled along a circle: it flows, and returns to its start after one cycle.
float decoFlow(vec2 p, float t) {
    vec2 orbit = 0.6 * vec2(cos(DECO_TAU * t), sin(DECO_TAU * t));
    return 0.65 * decoNoise(p + orbit + 40.0) + 0.35 * decoNoise(p * 2.0 - orbit.yx + 80.0);
}
vec3 decoStop(DecoLayer l, float index) {
    if (index < 0.5) return l.color.rgb;
    if (index < 1.5) return l.color2.rgb;
    if (index < 2.5) return l.color3.rgb;
    return l.color4.rgb;
}
vec3 decoTint(DecoLayer l, DecoPoint p, float level, float wave, float radius, float angle, float clock) {
    float count = l.tint.x, source = l.tint.y, s = 0.0;
    if (count < 1.5) return l.color.rgb;
    float at;
    if (source < 0.5) at = clamp(level * l.tint.z, 0.0, 1.0) * (count - 1.0);
    else {
        if (source < 1.5) s = wave;
        else if (source < 2.5) s = p.path;
        else if (source < 3.5) s = radius * 2.0;
        else if (source < 4.5) s = angle;
        else if (source < 5.5) s = p.world.z;
        else if (source < 6.5) s = p.module;
        else if (source < 7.5) s = p.part;
        float span = l.tint.z;
        if (source > 3.5 && source < 4.5) span = floor(span + 0.5);
        at = fract(s * span + clock * l.tint.w) * count;
    }
    float low = min(floor(at), count - 1.0), high = low + 1.0;
    if (high > count - 0.5) high = 0.0;
    return mix(decoStop(l, low), decoStop(l, high), smoothstep(0.0, 1.0, at - low));
}
// Premultiplied colour and coverage of one layer.
vec4 decoLayer(DecoLayer l, DecoPoint p, float clock) {
    float bit = mod(floor(p.mask / pow(2.0, l.look.w) + 0.001), 2.0);
    if (bit < 0.5) return vec4(0.0);
    float effect = l.kind.x, coordinate = l.kind.y, repeats = l.motion.z, width = l.motion.w;
    vec2 q = p.world.xy - 0.5 - 0.5 * l.place.zw;
    float t = clock * l.motion.x + l.motion.y - l.place.x * p.module - l.place.y * p.part;
    if (l.bend.y > 0.0) {
        vec2 flow = vec2(decoFlow(q * l.bend.z * 2.0, t), decoFlow(q * l.bend.z * 2.0 + 17.0, t));
        q += (flow - 0.5) * l.bend.y * 0.5;
    }
    float radius = length(q);
    float angle = radius > 0.00001 ? fract(atan(q.y, q.x) / DECO_TAU) : 0.0;
    float c = p.path;
    if (coordinate > 0.5) c = p.local.x;
    if (coordinate > 1.5) c = p.local.y;
    if (coordinate > 2.5) c = q.x + 0.5;
    if (coordinate > 3.5) c = q.y + 0.5;
    if (coordinate > 4.5) c = p.world.z;
    if (coordinate > 5.5) c = radius;
    if (coordinate > 6.5) c = angle;
    if (coordinate > 7.5) c = p.outline;
    if (coordinate > 8.5) c = p.edge;
    if (coordinate > 9.5) c = p.module;
    if (coordinate > 10.5) c = p.part;
    bool cyclic = coordinate > 6.5 && coordinate < 8.5;
    if (effect > 0.5 && effect < 1.5) { c = radius; cyclic = false; }
    if (l.bend.x > 0.5) c = abs(2.0 * c - 1.0);
    if (cyclic) repeats = max(floor(repeats + 0.5), 1.0);
    if (l.bend.y > 0.0 && (coordinate < 2.5 || coordinate > 7.5) && effect < 0.5)
        c += (decoFlow(p.world.xy * l.bend.z * 2.0 + 5.0, t) - 0.5) * l.bend.y * 0.5;
    float x = c * repeats + l.bend.w * radius - t;
    float feather = max(l.look.x, 0.001), level = 1.0, wave = x;
    if (effect < 1.5) {
        float delta = abs(fract(x + 0.5) - 0.5);
        if (l.kind.z < 0.5) level = 1.0 - smoothstep(width * 0.5, width * 0.5 + feather, delta);
        else if (l.kind.z < 1.5)
            level = pow(max(0.5 + 0.5 * cos(DECO_TAU * delta), 0.0), clamp(0.25 / max(width, 0.02), 0.25, 12.0));
        else if (l.kind.z < 2.5) level = clamp(1.0 - 2.0 * delta / max(width, 0.001), 0.0, 1.0);
        else {
            float tail = l.motion.x < 0.0 ? fract(x) : fract(-x);
            float fade = clamp(1.0 - tail / max(width, 0.001), 0.0, 1.0);
            level = max(fade * fade, 1.0 - smoothstep(0.0, feather, 1.0 - tail));
        }
    } else if (effect < 2.5) {
        vec2 g = coordinate > 2.5 ? p.world.xy : p.local;
        level = mod(floor(g.x * repeats) + floor(g.y * repeats) + floor(t), 2.0);
    } else if (effect < 3.5) level = 1.0;
    else if (effect < 4.5) {
        vec2 g = q * repeats * DECO_TAU;
        float v = sin(g.x + DECO_TAU * t) + sin(g.y * 0.8 - DECO_TAU * t)
                + sin((g.x + g.y) * 0.6 + 2.0 * DECO_TAU * t) + sin(length(g) * 0.9 - DECO_TAU * t);
        wave = 0.5 + v / 8.0;
        level = smoothstep(0.0, 1.0, clamp((wave - 0.5) * (0.6 + 0.5 / max(width, 0.05)) + 0.5, 0.0, 1.0));
    } else if (effect < 5.5) {
        wave = decoFlow(q * repeats * 2.0, t);
        float cut = mix(0.75, 0.25, width);
        level = smoothstep(cut - feather - 0.05, cut + feather + 0.05, wave);
    } else if (effect < 6.5) {
        vec2 g = q * repeats * 4.0 + 64.0, i = floor(g);
        float h = decoHash(i), blink = pow(0.5 + 0.5 * cos(DECO_TAU * (t + h)), 10.0);
        vec2 spot = 0.3 + 0.4 * vec2(decoHash(i + 11.0), decoHash(i + 23.0));
        float size = 0.05 + 0.6 * width;
        level = blink * (1.0 - smoothstep(size * 0.25, size, length(g - i - spot)));
        wave = h;
    } else if (effect < 7.5) {
        vec2 g = q * repeats * 2.0 + 64.0, i = floor(g);
        float f1 = 9.0, f2 = 9.0;
        for (int row = -1; row <= 1; row++) for (int column = -1; column <= 1; column++) {
            vec2 cell = i + vec2(float(column), float(row));
            float h = decoHash(cell);
            vec2 seed = cell + 0.5 + 0.35 * vec2(cos(DECO_TAU * (t + h)), sin(DECO_TAU * (t + h * 1.7)));
            float d = length(g - seed);
            if (d < f1) { f2 = f1; f1 = d; wave = h; } else if (d < f2) f2 = d;
        }
        level = 1.0 - smoothstep(width * 0.5, width * 0.5 + feather + 0.02, f2 - f1);
    } else {
        vec2 g = vec2(q.x - q.y * 0.57735, q.y * 1.1547) * repeats * 2.0 + 64.0;
        vec2 i = floor(g), f = fract(g);
        float h = decoHash(i * 2.0 + (f.x + f.y > 1.0 ? 1.0 : 0.0));
        float glow = 0.5 + 0.5 * cos(DECO_TAU * (t + h));
        level = smoothstep(1.0 - width - feather, 1.0 - width + feather, glow);
        wave = h;
    }
    if (l.zone.x > 0.5) {
        float w = l.zone.y;
        if (l.zone.x < 1.5) level *= 1.0 - smoothstep(w * 0.5, w, p.edge);
        else if (l.zone.x < 2.5) level *= exp(-3.0 * p.edge / w);
        else level *= smoothstep(w * 0.5, w, p.edge);
    }
    if (l.zone.z > 0.0) level *= smoothstep(l.zone.z - 0.01, l.zone.z + 0.01, p.world.z);
    if (l.zone.w < 1.0) level *= 1.0 - smoothstep(l.zone.w - 0.01, l.zone.w + 0.01, p.world.z);
    vec3 tint = decoTint(l, p, level, wave, radius, angle, clock);
    return vec4(mix(l.background.rgb * l.background.a, tint * l.color.a, level) * l.look.y,
                mix(l.background.a, l.color.a, level));
}
vec4 decoBlend(DecoLayer l, vec4 under, vec4 over) {
    float mode = l.kind.w, opacity = l.look.z;
    vec3 c = over.rgb * opacity;
    float a = over.a * opacity;
    if (mode > 2.5 && mode < 3.5) return vec4(under.rgb * mix(vec3(1.0), over.rgb, opacity), under.a);
    vec3 result = c + under.rgb * (1.0 - a);
    if (mode > 0.5) result = under.rgb + c;
    if (mode > 1.5) result = 1.0 - (1.0 - min(under.rgb, 1.0)) * (1.0 - min(c, 1.0));
    if (mode > 3.5) result = max(under.rgb, c);
    if (mode > 4.5) result = abs(under.rgb - c);
    return vec4(result, 1.0 - (1.0 - under.a) * (1.0 - a));
}
// Data images to one surface point. All four carry validity in alpha.
DecoPoint decoPoint(vec4 local, vec4 world, vec4 fine, vec4 edge, vec4 part) {
    DecoPoint p;
    p.local = local.rg;
    p.world = (255.0 * world.rgb + fine.rgb - 0.5) / 255.0;
    p.path = (255.0 * local.b + edge.g - 0.5) / 255.0;
    p.edge = edge.r;
    p.outline = edge.b;
    p.module = part.r;
    p.part = part.g;
    p.mask = floor(part.b * 255.0 + 0.5);
    p.valid = local.a;
    return p;
}
float decoClock(vec4 rhythm, float seconds) {
    return rhythm.x > 0.0 ? seconds * rhythm.x / 60.0 : seconds;
}
// grade: master, gamma, saturation, hue shift. rhythm: bpm, beat flash.
vec4 decoFinish(vec4 result, vec4 grade, vec4 rhythm, float seconds, float valid) {
    vec3 c = max(result.rgb, 0.0);
    if (grade.w > 0.0) {
        float a = DECO_TAU * grade.w;
        vec3 k = vec3(0.57735);
        c = max(c * cos(a) + cross(k, c) * sin(a) + k * dot(k, c) * (1.0 - cos(a)), 0.0);
    }
    c = max(mix(vec3(dot(c, vec3(0.299, 0.587, 0.114))), c, grade.z), 0.0);
    if (grade.y != 1.0) c = pow(c, vec3(grade.y));
    if (rhythm.x > 0.0)
        c *= 1.0 - rhythm.y * (1.0 - exp(-4.0 * fract(seconds * rhythm.x / 60.0)));
    return vec4(c * grade.x, result.a) * step(0.5, valid);
}
