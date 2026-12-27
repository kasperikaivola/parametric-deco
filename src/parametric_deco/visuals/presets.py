"""Named projection looks. Each is a plain, partial ``projection`` object.

Looks without part names suit every style. The two shows at the end name the parts of
their own design, so each layer lands on its own plates.
"""
from copy import deepcopy

WHITE = [1.0, 1.0, 1.0, 1.0]

PRESETS = {
    'pulse': {'effect': 'pulse', 'coordinate': 'path'},
    'ripple': {
        'effect': 'rings', 'wave': 'sine', 'repeats': 4, 'speed': 0.2, 'width': 0.12,
        'color': [0.05, 0.35, 1.0, 1.0], 'palette': [[0.1, 1.0, 0.85, 1.0]], 'color_by': 'radial',
        'layers': [{'effect': 'solid', 'edge_only': True, 'edge_style': 'glow', 'edge_width': 0.12,
                    'color': [0.2, 0.5, 1.0, 1.0], 'brightness': 0.35}]},
    'neon-outline': {
        'effect': 'solid', 'edge_only': True, 'edge_style': 'glow', 'edge_width': 0.2,
        'color': [1.0, 0.1, 0.6, 1.0], 'palette': [[0.2, 0.5, 1.0, 1.0]], 'color_by': 'part',
        'layers': [{'effect': 'pulse', 'coordinate': 'outline', 'wave': 'comet', 'repeats': 2,
                    'speed': 0.25, 'width': 0.45, 'scatter': 1, 'edge_only': True,
                    'edge_width': 0.1, 'color': [0.8, 0.95, 1.0, 1.0]}]},
    'ember': {
        'effect': 'noise', 'repeats': 5, 'speed': 0.08, 'width': 0.55, 'softness': 0.2,
        'warp': 0.5, 'warp_scale': 3, 'color': [0.35, 0.02, 0.0, 1.0],
        'palette': [[1.0, 0.25, 0.02, 1.0], [1.0, 0.8, 0.25, 1.0]], 'color_by': 'level',
        'layers': [{'effect': 'sparkle', 'repeats': 7, 'speed': 0.35, 'width': 0.25,
                    'color': [1.0, 0.75, 0.3, 1.0]}]},
    'aurora': {
        'effect': 'plasma', 'repeats': 1.2, 'speed': 0.06, 'width': 0.6, 'warp': 0.8,
        'warp_scale': 1.5, 'color': [0.02, 0.25, 0.35, 1.0],
        'palette': [[0.05, 0.95, 0.55, 1.0], [0.45, 0.15, 0.95, 1.0]], 'color_by': 'wave',
        'layers': [{'effect': 'pulse', 'coordinate': 'world_x', 'wave': 'sine', 'repeats': 5,
                    'speed': 0.1, 'width': 0.08, 'warp': 1, 'warp_scale': 2, 'blend': 'screen',
                    'color': [0.3, 1.0, 0.7, 1.0], 'opacity': 0.5}]},
    'starlight': {
        'effect': 'solid', 'coordinate': 'radial', 'color': [0.03, 0.10, 0.42, 1.0],
        'palette': [[0.30, 0.06, 0.48, 1.0]], 'color_by': 'radial', 'color_speed': 0.05,
        'layers': [{'effect': 'sparkle', 'repeats': 4, 'speed': 0.2, 'width': 0.4, 'color': WHITE},
                   {'effect': 'sparkle', 'repeats': 9, 'speed': 0.3, 'width': 0.22,
                    'color': [0.5, 0.75, 1.0, 1.0], 'brightness': 0.7}]},
    'kaleidoscope': {
        'effect': 'pulse', 'coordinate': 'angle', 'wave': 'sine', 'repeats': 6, 'twist': 4,
        'speed': 0.15, 'width': 0.25, 'color': [1.0, 0.15, 0.45, 1.0],
        'palette': [[1.0, 0.75, 0.1, 1.0], [0.1, 0.6, 1.0, 1.0]], 'color_by': 'radial',
        'color_speed': 0.1,
        'layers': [{'effect': 'pulse', 'coordinate': 'angle', 'wave': 'sine', 'repeats': 6,
                    'twist': -4, 'speed': 0.15, 'width': 0.25, 'blend': 'screen',
                    'color': [0.45, 0.1, 1.0, 1.0]}]},
    'stained-glass': {
        'effect': 'cells', 'repeats': 3, 'speed': 0.05, 'width': 0.04, 'color': [0.0, 0.0, 0.0, 1.0],
        'background': WHITE,
        'layers': [{'effect': 'solid', 'color': [0.9, 0.1, 0.15, 1.0], 'blend': 'multiply',
                    'palette': [[0.1, 0.3, 0.95, 1.0], [1.0, 0.7, 0.05, 1.0], [0.05, 0.7, 0.4, 1.0]],
                    'color_by': 'part', 'color_span': 1, 'color_speed': 0.05}]},
    'circuit': {
        'effect': 'pulse', 'coordinate': 'path', 'wave': 'comet', 'repeats': 3, 'speed': 0.35,
        'width': 0.35, 'scatter': 0.6, 'color': [0.1, 1.0, 0.45, 1.0],
        'layers': [{'effect': 'pulse', 'coordinate': 'edge', 'repeats': 8, 'speed': 0,
                    'width': 0.12, 'color': [0.0, 0.35, 0.2, 1.0]},
                   {'effect': 'sparkle', 'repeats': 8, 'speed': 0.5, 'width': 0.15, 'color': WHITE}]},
    'facets': {
        'effect': 'triangles', 'repeats': 5, 'speed': 0.12, 'width': 0.55, 'softness': 0.3,
        'color': [0.05, 0.2, 0.7, 1.0], 'palette': [[0.2, 0.9, 1.0, 1.0], [1.0, 0.3, 0.6, 1.0]],
        'color_by': 'wave',
        'layers': [{'effect': 'solid', 'edge_only': True, 'edge_width': 0.04, 'color': WHITE,
                    'brightness': 0.5}]},
    'relief-scan': {
        'effect': 'pulse', 'coordinate': 'world_z', 'wave': 'sine', 'repeats': 1, 'speed': 0.2,
        'width': 0.15, 'color': [1.0, 0.3, 0.1, 1.0], 'palette': [[0.3, 0.3, 1.0, 1.0]],
        'color_by': 'height',
        'layers': [{'effect': 'pulse', 'coordinate': 'edge', 'wave': 'comet', 'repeats': 2,
                    'speed': 0.2, 'width': 0.2, 'color': [1.0, 0.85, 0.6, 1.0],
                    'brightness': 0.6}]},
    'heartbeat': {
        'effect': 'rings', 'wave': 'comet', 'repeats': 2, 'speed': 0.5, 'width': 0.5, 'bpm': 72,
        'beat_flash': 0.35, 'color': [1.0, 0.03, 0.12, 1.0], 'palette': [[1.0, 0.45, 0.3, 1.0]],
        'color_by': 'level',
        'layers': [{'effect': 'solid', 'edge_only': True, 'edge_style': 'glow', 'edge_width': 0.1,
                    'color': [0.6, 0.0, 0.1, 1.0], 'brightness': 0.6}]},
    # Height bands that rise like a tide over stacked contours, with foam on every shore.
    'contour-tide': {
        'effect': 'pulse', 'coordinate': 'world_z', 'wave': 'sine', 'repeats': 2, 'speed': 0.125,
        'width': 0.45, 'softness': 0.3, 'color': [0.02, 0.16, 0.42, 1.0],
        'palette': [[0.05, 0.75, 0.70, 1.0], [1.0, 0.62, 0.25, 1.0]], 'color_by': 'height',
        'background': [0.01, 0.03, 0.14, 1.0],
        'layers': [{'effect': 'solid', 'edge_only': True, 'edge_style': 'glow', 'edge_width': 0.14,
                    'color': [0.45, 0.95, 1.0, 1.0], 'brightness': 0.55},
                   {'effect': 'noise', 'repeats': 4, 'speed': 0.125, 'width': 0.25, 'softness': 0.3,
                    'warp': 0.7, 'warp_scale': 3, 'blend': 'screen', 'opacity': 0.4,
                    'color': [0.85, 1.0, 0.9, 1.0]}]},
    # Shards light up one by one while cracks glow between them.
    'fracture': {
        'effect': 'pulse', 'coordinate': 'part', 'wave': 'comet', 'repeats': 1, 'speed': 0.25,
        'width': 1.0, 'scatter': 1, 'color': [0.45, 0.10, 1.0, 1.0],
        'palette': [[0.05, 0.75, 1.0, 1.0], [1.0, 0.15, 0.45, 1.0]], 'color_by': 'part',
        'background': [0.06, 0.03, 0.26, 1.0],
        'layers': [{'effect': 'solid', 'edge_only': True, 'edge_width': 0.05,
                    'color': [0.35, 0.85, 1.0, 1.0], 'brightness': 0.8},
                   {'effect': 'triangles', 'repeats': 7, 'speed': 0.125, 'width': 0.35,
                    'softness': 0.2, 'opacity': 0.5, 'color': [0.10, 0.12, 0.55, 1.0]}]},
    # Two spirals of light that turn against each other.
    'whirl': {
        'effect': 'pulse', 'coordinate': 'angle', 'wave': 'comet', 'repeats': 3, 'twist': 5,
        'speed': 0.25, 'width': 0.6, 'color': [1.0, 0.30, 0.05, 1.0],
        'palette': [[1.0, 0.80, 0.25, 1.0], [0.85, 0.05, 0.40, 1.0]], 'color_by': 'radial',
        'background': [0.10, 0.01, 0.06, 1.0],
        'layers': [{'effect': 'pulse', 'coordinate': 'angle', 'wave': 'comet', 'repeats': 3,
                    'twist': -5, 'speed': -0.25, 'width': 0.45, 'blend': 'screen',
                    'color': [0.10, 0.55, 1.0, 1.0]},
                   {'effect': 'pulse', 'coordinate': 'path', 'wave': 'sine', 'repeats': 2,
                    'speed': 0.25, 'width': 0.12, 'edge_only': True, 'edge_width': 0.08,
                    'color': [1.0, 0.95, 0.8, 1.0]}]},
    # Rings from two shifted centres: the light draws its own interference pattern.
    'interference': {
        'effect': 'rings', 'wave': 'sine', 'repeats': 9, 'speed': 0.25, 'width': 0.4,
        'center': [-0.28, 0.0], 'color': [0.0, 0.85, 1.0, 1.0],
        'layers': [{'effect': 'rings', 'wave': 'sine', 'repeats': 9, 'speed': 0.25, 'width': 0.4,
                    'center': [0.28, 0.0], 'blend': 'difference', 'color': [1.0, 0.1, 0.75, 1.0]}]},
    # A bloom that opens from the rosette through every ring of the mandala.
    'lotus-bloom': {
        'effect': 'pulse', 'coordinate': 'path', 'wave': 'sine', 'repeats': 2, 'speed': 0.125,
        'width': 0.45, 'parts': ['tier*'], 'color': [1.0, 0.12, 0.5, 1.0],
        'palette': [[1.0, 0.55, 0.12, 1.0], [0.45, 0.12, 1.0, 1.0]], 'color_by': 'path',
        'color_speed': 0.0625, 'background': [0.20, 0.0, 0.22, 1.0], 'include_board': True,
        'atlas_width': 2048, 'atlas_height': 2048,
        'layers': [
            {'effect': 'pulse', 'coordinate': 'edge', 'wave': 'sine', 'repeats': 4,
             'speed': -0.125, 'width': 0.1, 'parts': ['tier*'], 'color': [1.0, 0.7, 0.85, 1.0],
             'brightness': 0.35},
            {'effect': 'pulse', 'coordinate': 'outline', 'wave': 'comet', 'repeats': 1,
             'speed': 0.25, 'width': 0.35, 'scatter': 1, 'edge_only': True, 'edge_width': 0.05,
             'parts': ['tier*'], 'color': [0.7, 1.0, 0.95, 1.0]},
            {'effect': 'pulse', 'coordinate': 'path', 'wave': 'sine', 'repeats': 6, 'speed': 0.25,
             'width': 0.2, 'parts': ['rosette*'], 'color': [1.0, 0.8, 0.25, 1.0],
             'palette': [[1.0, 0.35, 0.1, 1.0]], 'color_by': 'level',
             'background': [0.35, 0.12, 0.0, 1.0]},
            {'effect': 'pulse', 'coordinate': 'angle', 'wave': 'sine', 'repeats': 12, 'twist': 3,
             'speed': 0.125, 'width': 0.12, 'parts': ['role:backplate'],
             'color': [0.03, 0.30, 0.42, 1.0], 'palette': [[0.16, 0.05, 0.45, 1.0]],
             'color_by': 'radial', 'color_span': 1},
            {'effect': 'sparkle', 'repeats': 6, 'speed': 0.25, 'width': 0.2,
             'parts': ['role:backplate'], 'color': [0.6, 0.85, 1.0, 1.0]}]},
    # Light behind the lattice, waves down the veins, and eyes that wake up.
    'moth-flight': {
        'effect': 'noise', 'repeats': 2, 'speed': 0.125, 'width': 0.6, 'softness': 0.3,
        'warp': 0.6, 'warp_scale': 2, 'parts': ['forewing*', 'hindwing*'],
        'color': [0.02, 0.10, 0.40, 1.0],
        'palette': [[0.0, 0.75, 0.75, 1.0], [0.95, 0.35, 0.05, 1.0]], 'color_by': 'level',
        'background': [0.0, 0.03, 0.12, 1.0], 'include_board': True,
        'atlas_width': 2048, 'atlas_height': 2048,
        'layers': [
            {'effect': 'pulse', 'coordinate': 'path', 'wave': 'sine', 'repeats': 5, 'speed': 0.25,
             'width': 0.16, 'parts': ['*lattice*'], 'color': [1.0, 0.45, 0.08, 1.0],
             'palette': [[1.0, 0.85, 0.35, 1.0]], 'color_by': 'level',
             'background': [0.22, 0.05, 0.02, 1.0]},
            {'effect': 'pulse', 'coordinate': 'outline', 'wave': 'comet', 'repeats': 1,
             'speed': 0.125, 'width': 0.3, 'edge_only': True, 'edge_width': 0.05,
             'parts': ['*lattice*', 'body*'], 'color': [1.0, 0.95, 0.75, 1.0]},
            {'effect': 'pulse', 'coordinate': 'path', 'wave': 'comet', 'repeats': 4,
             'speed': 0.25, 'width': 0.8, 'parts': ['*eye*'], 'color': [0.1, 0.95, 1.0, 1.0],
             'palette': [[0.7, 0.1, 1.0, 1.0], [1.0, 1.0, 1.0, 1.0]], 'color_by': 'level'},
            {'effect': 'pulse', 'coordinate': 'path', 'wave': 'sine', 'repeats': 9,
             'speed': 0.25, 'width': 0.2, 'parts': ['body*'], 'color': [1.0, 0.6, 0.2, 1.0],
             'background': [0.25, 0.08, 0.03, 1.0]},
            {'effect': 'sparkle', 'repeats': 5, 'speed': 0.25, 'width': 0.25,
             'parts': ['role:backplate'], 'color': [0.75, 0.85, 1.0, 1.0],
             'background': [0.01, 0.015, 0.06, 1.0]}]},
}


def preset_settings(name):
    """A fresh partial ``projection`` object with content switched on."""
    if name not in PRESETS:
        raise ValueError(f'projection.preset: unknown {name!r}; use ' + ', '.join(PRESETS))
    return {'enabled': True, **deepcopy(PRESETS[name])}


def names_parts(name):
    data = preset_settings(name)
    return any(layer.get('parts') for layer in (data, *data.get('layers', ())))


def viewer_presets():
    """Complete settings of every look that needs no new data images."""
    from dataclasses import asdict
    from .settings import PACKED, projection_from_dict
    result = {}
    for name in PRESETS:
        if names_parts(name):
            continue
        data = asdict(projection_from_dict(preset_settings(name)))
        result[name] = {k: v for k, v in data.items()
                        if k not in PACKED and not k.startswith('projector')}
    return result
