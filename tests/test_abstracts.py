"""Strata, shards, vortex and moire: valid builds, clamps, symmetry and parameter coverage."""
from dataclasses import replace
import json

import pytest
from shapely import affinity
from shapely.geometry import Point, Polygon, box
from shapely.ops import unary_union

from parametric_deco.assembly import assemble
from parametric_deco.config import ABSTRACT_STYLES, FIGURE_LIMITS, config_from_dict
from parametric_deco.geometry.abstracts import WEB_MM, _contour, _open
from parametric_deco.geometry.figures import figure, preferred_bores
from parametric_deco.model import Inventory
from parametric_deco.organism_assembly import cut_ligaments, neck_check


def _config(style, envelope=None, **parameters):
    return config_from_dict({'style': style, 'parameters': parameters, 'envelope': envelope or {}})


VARIANTS = [
    ('strata', {'seed': 40, 'peaks': 4, 'basins': 3, 'slope': 0.6}, {}),
    ('strata', {'peaks': 1, 'basins': 0, 'layers': 4, 'hollow': False}, {'depth_mm': 120}),
    ('shards', {'relief': 'crater', 'facets': 1.0, 'facet_ribs': 2, 'cores': 0.0, 'shards': 10}, {}),
    # Two parts of one trimmed opening used to end up 0.1 mm apart here.
    ('shards', {'seed': 446, 'shards': 18, 'irregularity': 0.21, 'focus': 0.4, 'gap_mm': 8.96,
                'relief': 'wave', 'facets': 0.81, 'facet_ribs': 2, 'cores': 0.92}, {}),
    ('vortex', {'arms': 6, 'layers': 3, 'sweep_deg': 130.0, 'blade_width': 1.0, 'slits': 4}, {}),
    # The hub's bolt circle has to reach both ends of its own axis.
    ('vortex', {'arms': 6, 'layers': 1, 'sweep_deg': 84.38, 'blade_width': 1.0, 'taper': 0.85,
                'slits': 5, 'hub': 1.16, 'rotation_deg': -1.26}, {}),
    ('moire', {'pattern': 'rings', 'shift_mm': 40.0}, {'width_mm': 800, 'height_mm': 800}),
    ('moire', {'pattern': 'waves', 'layers': 3}, {'width_mm': 1400, 'height_mm': 1000}),
    ('moire', {'pattern': 'rays', 'separation': 1.0}, {}),
]


@pytest.mark.parametrize('style,parameters,envelope',
                         [*((style, {}, {}) for style in ABSTRACT_STYLES), *VARIANTS])
def test_builds_are_valid_and_use_the_drawn_bores(style, parameters, envelope):
    config = _config(style, envelope, **parameters)
    build = assemble(config)
    assert build.report.digital_valid, build.report.to_dict()
    clamped = {}
    for station in build.assembly.composition['end_supports']['stations']:
        for plate in station['plate_ids']:
            clamped.setdefault(plate, set()).add(tuple(round(v, 6) for v in station['xy']))
    drawn = preferred_bores(config)
    assert set(clamped) == {f'{name}-plate' for name in drawn}
    for name, bores in drawn.items():
        assert len(bores) >= 2, name
        # Clamps against overhang are really built, not only drawn.
        assert {tuple(round(v, 6) for v in q) for q in bores[2:]} <= clamped[f'{name}-plate'], name


@pytest.mark.parametrize('style', ABSTRACT_STYLES)
def test_plates_hold_or_clear_every_clamp(style):
    config = _config(style)
    plates = {lobe.name: lobe.shape for lobe in figure(config)}
    bores = {q for row in preferred_bores(config).values() for q in row}
    for name, shape in plates.items():
        neck_check(shape, 10)
        cut_ligaments(shape, 7)
        for bore in bores:
            disc = Point(bore).buffer(11)
            assert shape.covers(disc) or not shape.intersects(disc), (name, bore)


@pytest.mark.parametrize('style', ABSTRACT_STYLES)
def test_saved_parts_are_reused_without_new_cuts(style):
    config = _config(style)
    frozen = json.dumps(assemble(config).inventory.to_dict(), sort_keys=True)
    other = replace(config, projection=config_from_dict(
        {'projection': {'preset': 'ember'}}).projection)
    replay = assemble(other, Inventory.from_dict(json.loads(frozen)))
    assert replay.report.digital_valid
    assert json.dumps(replay.inventory.to_dict(), sort_keys=True) == frozen


def test_vortex_repeats_every_third_of_a_turn():
    plates = {lobe.name: lobe.shape for lobe in figure(_config('vortex', arms=6))}
    for name, shape in plates.items():
        stem, index = name.rsplit('-', 1)
        partner = name if stem == 'hub' else f'{stem}-{(int(index) + 2) % 6}'
        turned = affinity.rotate(shape, 120, origin=(0, 0))
        assert turned.symmetric_difference(plates[partner]).area < 1e-3


def test_strata_rest_on_the_level_below():
    lobes = figure(_config('strata', hollow=False))
    levels = sorted({lobe.z for lobe in lobes})
    assert len(levels) == 7
    for lobe in lobes:
        if lobe.z > levels[0]:
            below = [o.shape for o in lobes if o.z == levels[levels.index(lobe.z) - 1]]
            assert any(o.buffer(1).covers(lobe.shape) for o in below), lobe.name


def test_hollow_strata_look_the_same_from_the_front():
    hollow = {lobe.name: lobe for lobe in figure(_config('strata'))}
    solid = {lobe.name: lobe for lobe in figure(_config('strata', hollow=False))}
    assert hollow.keys() == solid.keys()
    assert sum(o.shape.area for o in hollow.values()) < 0.85 * sum(o.shape.area for o in solid.values())
    for name, lobe in hollow.items():
        removed = solid[name].shape.difference(lobe.shape)
        for other in solid.values():
            if other.z > lobe.z:
                removed = removed.difference(other.shape)
        assert removed.area < 1, name


def test_shards_never_overlap_and_seeds_differ():
    plates = [lobe.shape for lobe in figure(_config('shards')) if lobe.name.startswith('shard')]
    assert len(plates) == 15
    assert all(a.distance(b) >= 5 for n, a in enumerate(plates) for b in plates[:n])
    for style in ('shards', 'strata'):
        first, again, other = (figure(_config(style, seed=seed)) for seed in (1, 1, 2))
        assert [p.shape.wkb for p in first] == [p.shape.wkb for p in again]
        assert [p.shape.wkb for p in first] != [p.shape.wkb for p in other]


CHANGED = {
    'strata': {'seed': 8, 'peaks': 2, 'basins': 0, 'layers': 5, 'ruggedness': 0.1, 'slope': 1.3,
               'hollow': False},
    'shards': {'seed': 5, 'shards': 9, 'irregularity': 0.1, 'focus': 0.0, 'gap_mm': 25.0,
               'relief': 'wave', 'facets': 0.0, 'facet_ribs': 2, 'cores': 0.0},
    'vortex': {'arms': 6, 'layers': 3, 'sweep_deg': 60.0, 'blade_width': 0.6, 'taper': 0.0,
               'counter': False, 'stepped': False, 'slits': 2, 'hub': 1.2, 'rotation_deg': 10.0},
    'moire': {'pattern': 'rays', 'layers': 3, 'pitch_mm': 40.0, 'bar_mm': 15.0, 'turn_deg': 15.0,
              'shift_mm': 30.0, 'spokes': 7, 'step': 0.0, 'separation': 1.0},
}


@pytest.mark.parametrize('style', ABSTRACT_STYLES)
def test_every_parameter_changes_the_artwork(style):
    assert set(CHANGED[style]) == set(FIGURE_LIMITS[style])

    def drawn(**parameters):
        # Spokes tie rings and waves only.
        fixed = {'pattern': 'rings'} if 'spokes' in parameters or parameters == {'pattern': 'rings'} else {}
        return [(p.name, p.z, p.shape.wkb) for p in figure(_config(style, **{**fixed, **parameters}))]

    base = drawn()
    for key, value in CHANGED[style].items():
        reference = drawn(pattern='rings') if key == 'spokes' else base
        assert drawn(**{key: value}) != reference, f'{style}.{key} has no effect'


@pytest.mark.parametrize('style,values', [
    ('strata', {'seed': 1000}), ('strata', {'layers': 9}), ('strata', {'hollow': 1}),
    ('shards', {'relief': 'cone'}), ('shards', {'shards': 5}), ('shards', {'facets': 1.2}),
    ('vortex', {'arms': 4}), ('vortex', {'counter': 'yes'}), ('vortex', {'sweep_deg': float('nan')}),
    ('moire', {'pattern': 'dots'}), ('moire', {'bar_mm': 8.0}), ('moire', {'layers': 2.0})])
def test_out_of_range_parameters_are_named(style, values):
    with pytest.raises(ValueError, match='parameters.' + next(iter(values))):
        _config(style, **values)


def test_too_shallow_relief_is_explained():
    with pytest.raises(ValueError, match='increase envelope.depth_mm'):
        figure(_config('strata', {'depth_mm': 120}, layers=8))


@pytest.mark.parametrize('style', ['strata', 'shards', 'vortex'])
def test_hidden_led_rails_fit_behind_the_artwork(style):
    build = assemble(config_from_dict({'style': style, 'lighting': {'enabled': True}}))
    assert build.report.digital_valid, build.report.to_dict()
    assert build.assembly.lighting['layout'] == 'rails'


def test_openings_keep_a_full_web_between_all_their_parts():
    plate = box(0, 0, 300, 200)
    # The slim middle cannot be cut, so this opening falls into two parts.
    wanted = unary_union([box(20, 60, 100, 140), box(100, 97, 106, 103), box(106, 60, 280, 140),
                          box(285, 20, 299, 180)])
    holes = [Polygon(r) for r in _open(plate, wanted).interiors]
    assert holes
    assert all(a.distance(b) >= WEB_MM - 0.1 for n, a in enumerate(holes) for b in holes[:n])
    assert all(h.distance(plate.exterior) >= WEB_MM - 0.1 for h in holes)


def test_contours_of_a_known_field():
    import numpy as np
    xs = np.linspace(-100, 100, 81)
    x, y = np.meshgrid(xs, xs)
    disc = _contour(-np.hypot(x, y), -60, xs, xs)
    assert disc.geom_type == 'Polygon' and abs(disc.area / (np.pi * 3600) - 1) < 0.01
    ring = _contour(-abs(np.hypot(x, y) - 50), -20, xs, xs)
    assert len(ring.interiors) == 1
