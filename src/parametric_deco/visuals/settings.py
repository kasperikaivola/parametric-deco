"""Projection content settings, independent of manufactured geometry.

One base content plus up to five overlay layers. Every animation repeats after one
cycle of its speed, so shows can be rendered as seamless loops.
"""
from dataclasses import asdict, dataclass, fields
import math

EFFECTS = ('pulse', 'rings', 'checker', 'solid', 'plasma', 'noise', 'sparkle', 'cells',
           'triangles')
COORDINATES = ('path', 'local_u', 'local_v', 'world_x', 'world_y', 'world_z', 'radial',
               'angle', 'outline', 'edge', 'module', 'part')
WAVES = ('pulse', 'sine', 'triangle', 'comet')
BLENDS = ('normal', 'add', 'screen', 'multiply', 'lighten', 'difference')
EDGE_STYLES = ('line', 'glow', 'inside')
COLOR_SOURCES = ('level', 'wave', 'path', 'radial', 'angle', 'height', 'module', 'part', 'time')
SURFACES = ('broad', 'exterior', 'all')
OPTIONS = {'effect': EFFECTS, 'coordinate': COORDINATES, 'wave': WAVES, 'blend': BLENDS,
           'edge_style': EDGE_STYLES, 'color_by': COLOR_SOURCES, 'surfaces': SURFACES}
RANGES = {
    'speed': (-2, 2), 'phase': (0, 1), 'repeats': (0.1, 32), 'width': (0, 1),
    'softness': (0.001, 0.5), 'edge_width': (0.001, 1), 'brightness': (0, 2),
    'warp': (0, 1), 'warp_scale': (0.5, 16), 'twist': (-8, 8),
    'stagger': (-4, 4), 'scatter': (0, 1),
    'color_span': (0, 8), 'color_speed': (-2, 2), 'opacity': (0, 1),
    'master': (0, 2), 'gamma': (0.3, 3), 'saturation': (0, 2), 'hue_shift': (0, 1),
    'bpm': (0, 180), 'beat_flash': (0, 1),
    'atlas_width': (16, 8192), 'atlas_height': (16, 8192),
    'projector_pixels': (256, 8192),
}
# edge_width is a share of this distance, so an outline is equally wide on every part.
EDGE_RANGE_MM = 100.0
MAX_OVERLAYS = 5
MAX_PALETTE = 3
INTEGERS = ('atlas_width', 'atlas_height', 'projector_pixels')
BOOLEANS = ('enabled', 'edge_only', 'mirror', 'include_board')
# Changing one of these needs new data images; everything else updates live.
PACKED = ('atlas_width', 'atlas_height', 'surfaces', 'include_board')


@dataclass(frozen=True)
class Content:
    """What one layer draws, where, and in which colours."""
    effect: str = 'pulse'
    coordinate: str = 'path'
    wave: str = 'pulse'
    speed: float = 0.1
    phase: float = 0
    repeats: float = 1
    width: float = 0.12
    softness: float = 0.02
    mirror: bool = False
    # Organic bending of the pattern, and turns added from the centre outward.
    warp: float = 0
    warp_scale: float = 4
    twist: float = 0
    # Pattern centre in half board widths from the board centre.
    center: tuple = (0.0, 0.0)
    # Delay in cycles from the first to the last module, and at random per part.
    stagger: float = 0
    scatter: float = 0
    edge_only: bool = False
    edge_style: str = 'line'
    edge_width: float = 0.04
    # Share of the relief depth that receives this content.
    z_range: tuple = (0.0, 1.0)
    # Glob patterns on instance or module names, or "role:NAME"; empty selects every part.
    parts: tuple = ()
    brightness: float = 1
    color: tuple = (0.2, 0.7, 1.0, 1.0)
    background: tuple = (0.0, 0.0, 0.0, 0.0)
    # Further colour stops after ``color``; empty keeps one plain colour.
    palette: tuple = ()
    color_by: str = 'level'
    color_span: float = 1
    color_speed: float = 0


@dataclass(frozen=True)
class Layer(Content):
    blend: str = 'add'
    opacity: float = 1


@dataclass(frozen=True)
class Projection(Content):
    background: tuple = (0.0, 0.0, 0.0, 1.0)
    enabled: bool = False
    layers: tuple = ()
    master: float = 1
    gamma: float = 1
    saturation: float = 1
    hue_shift: float = 0
    # Above zero, every speed counts cycles per beat instead of cycles per second.
    bpm: float = 0
    beat_flash: float = 0
    atlas_width: int = 1024
    atlas_height: int = 1024
    surfaces: str = 'broad'
    include_board: bool = False
    # Lens position relative to the board centre; Z is measured from the wall.
    projector_mm: tuple = (0.0, 0.0, 2000.0)
    projector_pixels: int = 1440


def _tuples(value):
    return tuple(_tuples(v) for v in value) if isinstance(value, (list, tuple)) else value


def projection_from_dict(data):
    """Projection from JSON; ``preset`` fills every field the request leaves out."""
    if isinstance(data, Projection):
        return data
    if not isinstance(data, dict):
        raise ValueError('projection must be a JSON object')
    values = dict(data)
    if 'preset' in values:
        from .presets import preset_settings
        values = {**preset_settings(values.pop('preset')), **values}
    layers = values.get('layers', ())
    if not isinstance(layers, (list, tuple)):
        raise ValueError('projection.layers must be a JSON list')
    known = {f.name for f in fields(Layer)}
    built = []
    for index, layer in enumerate(layers):
        if isinstance(layer, Layer):
            built.append(layer)
            continue
        if not isinstance(layer, dict):
            raise ValueError(f'projection.layers[{index}] must be a JSON object')
        if set(layer) - known:
            raise ValueError(f'projection.layers[{index}]: unknown '
                             + ', '.join(sorted(set(layer) - known)))
        built.append(Layer(**{k: _tuples(v) for k, v in layer.items()}))
    unknown = set(values) - {f.name for f in fields(Projection)}
    if unknown:
        raise ValueError('projection: unknown ' + ', '.join(sorted(unknown)))
    return Projection(**{**{k: _tuples(v) for k, v in values.items()}, 'layers': tuple(built)})


def content_layers(settings):
    """Base content and overlays, in drawing order."""
    return (settings, *settings.layers)


def packed_settings(settings):
    """The part of the settings that the data images depend on."""
    data = settings if isinstance(settings, dict) else asdict(settings)
    return {**{k: data[k] for k in PACKED},
            'parts': [list(layer['parts']) for layer in (data, *data['layers'])]}


def _numbers(value, size):
    return (isinstance(value, (tuple, list)) and len(value) == size
            and all(type(v) in (int, float) and math.isfinite(v) for v in value))


def _content_errors(content, prefix):
    for field in fields(content):
        name, value = field.name, getattr(content, field.name)
        message = None
        if name in BOOLEANS:
            if type(value) is not bool:
                message = 'must be boolean'
        elif name in OPTIONS:
            if value not in OPTIONS[name]:
                message = 'use ' + ', '.join(OPTIONS[name])
        elif name in RANGES:
            lo, hi = RANGES[name]
            if (type(value) not in (int, float) or not math.isfinite(value)
                    or not lo <= value <= hi
                    or (name in INTEGERS and type(value) is not int)):
                message = f'must be finite {lo}..{hi}' + (
                    ' integer' if name in INTEGERS else '')
        elif name in ('color', 'background'):
            if not _numbers(value, 4) or not all(0 <= v <= 1 for v in value):
                message = 'requires four RGBA numbers in 0..1'
        elif name == 'palette':
            if (not isinstance(value, (tuple, list)) or len(value) > MAX_PALETTE
                    or not all(_numbers(c, 4) and all(0 <= v <= 1 for v in c) for c in value)):
                message = f'requires up to {MAX_PALETTE} RGBA colours, each four numbers in 0..1'
        elif name == 'center':
            if not _numbers(value, 2) or not all(-1 <= v <= 1 for v in value):
                message = 'requires two numbers in -1..1'
        elif name == 'z_range':
            if not _numbers(value, 2) or not 0 <= value[0] < value[1] <= 1:
                message = 'requires low and high in 0..1'
        elif name == 'parts':
            if (not isinstance(value, (tuple, list))
                    or not all(isinstance(v, str) and v for v in value)):
                message = 'requires a list of part name patterns'
        elif name == 'projector_mm':
            if not _numbers(value, 3) or value[2] < 300:
                message = 'requires finite X, Y, Z in mm with Z at least 300 from the wall'
        elif name == 'layers':
            if len(value) > MAX_OVERLAYS:
                message = f'allows up to {MAX_OVERLAYS} overlays'
        if message:
            yield f'{prefix}.{name}: {message}'


def projection_errors(settings):
    yield from _content_errors(settings, 'projection')
    for index, layer in enumerate(settings.layers):
        yield from _content_errors(layer, f'projection.layers[{index}]')


LAYER_VECTORS = 12


def layer_vectors(content, index):
    """Twelve RGBA-sized vectors per layer; the order matches ``DecoLayer`` in the shader."""
    c = content
    palette = [tuple(c.color), *(tuple(p) for p in c.palette)]
    stops = [*palette[1:], *[(0.0, 0.0, 0.0, 0.0)] * (3 - len(c.palette))]
    edge = 1 + EDGE_STYLES.index(c.edge_style) if c.edge_only else 0
    return [
        (EFFECTS.index(c.effect), COORDINATES.index(c.coordinate), WAVES.index(c.wave),
         BLENDS.index(getattr(c, 'blend', 'normal'))),
        (c.speed, c.phase, c.repeats, c.width),
        (c.softness, c.brightness, getattr(c, "opacity", 1), index if c.parts else 7),
        (int(c.mirror), c.warp, c.warp_scale, c.twist),
        (c.stagger, c.scatter, *c.center),
        (edge, c.edge_width, *c.z_range),
        (len(palette), COLOR_SOURCES.index(c.color_by), c.color_span, c.color_speed),
        tuple(c.color), tuple(c.background), *stops]


def global_vectors(settings):
    return [(settings.master, settings.gamma, settings.saturation, settings.hue_shift),
            (settings.bpm, settings.beat_flash, 0, 0)]
