"""Program text around the shared ``projection.glsl``: WebGL uniforms or ISF inputs."""
from importlib import resources
import json

from .settings import (BLENDS, BOOLEANS, COLOR_SOURCES, COORDINATES, EDGE_STYLES, EFFECTS,
                       LAYER_VECTORS, MAX_OVERLAYS, OPTIONS, RANGES, WAVES, content_layers,
                       layer_vectors)

DATA_IMAGES = ('localData', 'worldData', 'worldFineData', 'edgeData', 'partData')


def shared_source():
    return resources.files('parametric_deco.resources').joinpath('projection.glsl').read_text()


def _compose(layers, grade, rhythm, *, guard=None):
    """``decoEffect``: the base layer, overlays blended in order, then the finish."""
    lines = ['vec4 decoEffect(DecoPoint p, float seconds) {',
             f'    vec4 grade = {grade}, rhythm = {rhythm};',
             '    float clock = decoClock(rhythm, seconds);',
             f'    DecoLayer l = {layers[0]};',
             '    vec4 result = decoLayer(l, p, clock);']
    for index, layer in enumerate(layers[1:], 1):
        step = f'l = {layer}; result = decoBlend(l, result, decoLayer(l, p, clock));'
        lines.append(f'    if ({guard} > {index}.5) {{ {step} }}' if guard else '    ' + step)
    lines += ['    return decoFinish(result, grade, rhythm, seconds, p.valid);', '}']
    return '\n'.join(lines) + '\n'


def webgl_source():
    """Fragment functions for the viewer; every setting is a live uniform."""
    count = 1 + MAX_OVERLAYS
    layers = ['DecoLayer(' + ', '.join(f'uLayers[{n * LAYER_VECTORS + k}]'
                                       for k in range(LAYER_VECTORS)) + ')'
              for n in range(count)]
    return (f'uniform vec4 uLayers[{count * LAYER_VECTORS}];\n'
            'uniform vec4 uGrade, uRhythm;\nuniform float uLayerCount;\n'
            + shared_source() + _compose(layers, 'uGrade', 'uRhythm', guard='uLayerCount'))


def viewer_enums():
    return {'effect': EFFECTS, 'coordinate': COORDINATES, 'wave': WAVES, 'blend': BLENDS,
            'edge_style': EDGE_STYLES, 'color_by': COLOR_SOURCES, 'vectors': LAYER_VECTORS}


def _camel(name):
    head, *rest = name.split('_')
    return head + ''.join(word.capitalize() for word in rest)


# Live inputs of the base layer and of each overlay; the rest is fixed in the shader text.
BASE_INPUTS = ('effect', 'coordinate', 'wave', 'speed', 'phase', 'repeats', 'width', 'softness',
               'mirror', 'warp', 'warp_scale', 'twist', 'stagger', 'scatter', 'edge_only',
               'edge_width', 'brightness', 'color_span', 'color_speed', 'color', 'background',
               'color2', 'color3', 'color4')
OVERLAY_INPUTS = ('speed', 'phase', 'repeats', 'width', 'brightness', 'opacity', 'color')
GLOBAL_INPUTS = ('master', 'gamma', 'saturation', 'hue_shift', 'bpm', 'beat_flash')


def _input(name, key, value):
    if key in OPTIONS:
        options = OPTIONS[key]
        return {'NAME': name, 'TYPE': 'long', 'VALUES': list(range(len(options))),
                'LABELS': list(options), 'DEFAULT': options.index(value)}
    if key in BOOLEANS:
        return {'NAME': name, 'TYPE': 'bool', 'DEFAULT': value}
    if key.startswith(('color', 'background')) and key not in RANGES:
        return {'NAME': name, 'TYPE': 'color', 'DEFAULT': list(value)}
    lo, hi = RANGES[key]
    return {'NAME': name, 'TYPE': 'float', 'MIN': lo, 'MAX': hi, 'DEFAULT': value}


def _number(value):
    return f'{float(value):.6g}' if '.' in f'{float(value):.6g}' or 'e' in f'{float(value):.6g}' \
        else f'{float(value):.6g}.0'


def _layer_expression(content, index, live):
    """GLSL constructor of one layer. ``live`` maps setting names to ISF input names."""
    vectors = [[_number(v) for v in row] for row in layer_vectors(content, index)]

    def put(row, column, key, text='{}'):
        if key in live:
            vectors[row][column] = text.format(live[key])

    for column, key in enumerate(('effect', 'coordinate', 'wave')):
        put(0, column, key, 'float({})')
    for row, column, key in (
            (1, 0, 'speed'), (1, 1, 'phase'), (1, 2, 'repeats'), (1, 3, 'width'),
            (2, 0, 'softness'), (2, 1, 'brightness'), (2, 2, 'opacity'),
            (3, 1, 'warp'), (3, 2, 'warp_scale'), (3, 3, 'twist'), (4, 0, 'stagger'),
            (4, 1, 'scatter'), (5, 1, 'edge_width'), (6, 2, 'color_span'), (6, 3, 'color_speed')):
        put(row, column, key)
    put(3, 0, 'mirror', '({} ? 1.0 : 0.0)')
    put(5, 0, 'edge_only', '({} ? ' + _number(1 + EDGE_STYLES.index(content.edge_style)) + ' : 0.0)')
    text = [f'vec4({", ".join(row)})' for row in vectors]
    for row, key in ((7, 'color'), (8, 'background'), (9, 'color2'), (10, 'color3'), (11, 'color4')):
        if key in live:
            text[row] = live[key]
    return 'DecoLayer(' + ', '.join(text) + ')'


def isf_source(projection, description='Parametric Deco configurable surface content'):
    """A self-contained ISF generator with this projection as its defaults."""
    entries = [{'NAME': name, 'TYPE': 'image'} for name in DATA_IMAGES]
    expressions = []
    for index, content in enumerate(content_layers(projection)):
        stops = {f'color{n}': c for n, c in enumerate(content.palette, 2)}
        names = [key for key in (BASE_INPUTS if index == 0 else OVERLAY_INPUTS)
                 if key not in ('color2', 'color3', 'color4') or key in stops]
        if not content.palette:
            names = [n for n in names if n not in ('color_span', 'color_speed')]
        live = {key: _camel(key) if index == 0 else f'layer{index + 1}{_camel("x_" + key)[1:]}'
                for key in names}
        for key, name in live.items():
            entries.append(_input(name, key, stops[key] if key in stops else getattr(content, key)))
        expressions.append(_layer_expression(content, index, live))
    for key in GLOBAL_INPUTS:
        entries.append(_input(_camel(key), key, getattr(projection, key)))
    header = {'ISFVSN': '2', 'DESCRIPTION': description, 'CATEGORIES': ['Generator'],
              'INPUTS': entries}
    body = _compose(expressions, 'vec4(master, gamma, saturation, hueShift)',
                    'vec4(bpm, beatFlash, 0.0, 0.0)')
    reads = ',\n'.join(f'        IMG_NORM_PIXEL({name}, isf_FragNormCoord)' for name in DATA_IMAGES)
    return ('/*' + json.dumps(header, indent=2) + '*/\n' + shared_source() + body
            + 'void main() {\n    gl_FragColor = decoEffect(decoPoint(\n' + reads + '), TIME);\n}\n')
