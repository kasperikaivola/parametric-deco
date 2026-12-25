"""Mandala and moth generators: finished cuts, symmetry, clamps and parameter coverage."""
from dataclasses import replace
import json

import pytest
from shapely import affinity
from shapely.geometry import Point

from parametric_deco.assembly import assemble
from parametric_deco.config import FIGURE_LIMITS, config_from_dict
from parametric_deco.geometry.figures import figure, preferred_bores
from parametric_deco.model import Inventory


def _config(style, **parameters):
    return config_from_dict({'style': style, 'parameters': parameters})


VARIANTS = [
    ('mandala', {'petals': 9, 'tiers': 2, 'openwork': 1}),
    ('mandala', {'petals': 12, 'tiers': 3, 'twist': 0.0, 'profile': 'bowl'}),
    ('moth', {'wing_lift': -0.4, 'tail': 0.0, 'lattice': False, 'eye_spots': 1}),
    ('moth', {'wing_lift': 1.0, 'tail': 1.0, 'veins': 8, 'cross_veins': 2, 'eye_size': 1.4}),
]


@pytest.mark.parametrize('style,parameters', VARIANTS)
def test_variants_build_valid_and_counted(style, parameters):
    build = assemble(_config(style, **parameters))
    assert build.report.digital_valid, build.report.to_dict()
    modules = {i.module_id for i in build.assembly.instances
               if i.role not in ('backplate', 'mounting-hardware')}
    p = _config(style, **parameters).parameters
    expected = (p.petals * p.tiers + 1 if style == 'mandala'
                else 5 + 4 * p.lattice + 2 * p.eye_spots)
    assert len(modules) == expected


@pytest.mark.parametrize('style', ['mandala', 'moth'])
def test_saved_parts_are_reused_without_new_cuts(style):
    config = _config(style)
    first = assemble(config)
    frozen = json.dumps(first.inventory.to_dict(), sort_keys=True)
    other = replace(config, projection=config_from_dict(
        {'projection': {'preset': 'ember'}}).projection)
    replay = assemble(other, Inventory.from_dict(json.loads(frozen)))
    assert replay.report.digital_valid
    assert json.dumps(replay.inventory.to_dict(), sort_keys=True) == frozen


def test_outlines_repeat_under_their_symmetry():
    plates = {lobe.name: lobe.shape for lobe in figure(_config('mandala', petals=9, tiers=2))}
    for name, shape in plates.items():
        stem, index = name.rsplit('-', 1)
        partner = name if stem == 'rosette' else f'{stem}-{(int(index) + 3) % 9}'
        turned = affinity.rotate(shape, 120, origin=(0, 0))
        assert turned.symmetric_difference(plates[partner]).area < 1e-3
    wings = {lobe.name: lobe.shape for lobe in figure(_config('moth'))}
    for name, shape in wings.items():
        partner = name.replace('left', 'right') if 'left' in name else name.replace('right', 'left')
        flipped = affinity.scale(shape, -1, 1, origin=(0, 0))
        assert flipped.symmetric_difference(wings[partner]).area < 1e-3


@pytest.mark.parametrize('style', ['mandala', 'moth'])
def test_plates_reserve_wood_for_their_clamps(style):
    config = _config(style)
    plates = {lobe.name: lobe.shape for lobe in figure(config)}
    for name, bores in preferred_bores(config).items():
        assert len(bores) >= 2, name
        for bore in bores:
            assert not any(Point(bore).buffer(10).intersects(hole) for hole in
                           [affinity.scale(type(plates[name])(r), 0.999, 0.999)
                            for r in plates[name].interiors]), (name, bore)


def test_every_parameter_changes_the_artwork():
    changed = {'mandala': {'petals': 9, 'tiers': 2, 'petal_width': 0.8, 'pointedness': 0.1,
                           'twist': -0.3, 'counter_twist': True, 'openwork': 0, 'rosette': 1.2,
                           'rotation_deg': 10.0, 'profile': 'bowl'},
               'moth': {'wing_lift': -0.3, 'tail': 0.1, 'scallop': 0.0, 'lattice': False,
                        'veins': 4, 'cross_veins': 2, 'eye_spots': 1, 'eye_size': 1.4,
                        'abdomen': 0.7, 'segments': 4, 'antennae': 0.5}}
    for style, values in changed.items():
        assert set(values) == set(FIGURE_LIMITS[style])
        base = [(p.name, p.z, p.shape.wkb) for p in figure(_config(style))]
        for key, value in values.items():
            other = [(p.name, p.z, p.shape.wkb) for p in figure(_config(style, **{key: value}))]
            assert other != base, f'{style}.{key} has no effect'


@pytest.mark.parametrize('style,values', [
    ('mandala', {'petals': 7}), ('mandala', {'tiers': 5}), ('mandala', {'twist': 0.9}),
    ('mandala', {'counter_twist': 1}), ('mandala', {'profile': 'cone'}), ('mandala', {'tiers': 3.0}),
    ('moth', {'veins': 2}), ('moth', {'tail': 1.5}), ('moth', {'lattice': 'yes'}),
    ('moth', {'wing_lift': float('nan')})])
def test_out_of_range_parameters_are_named(style, values):
    with pytest.raises(ValueError, match='parameters.' + next(iter(values))):
        _config(style, **values)


def test_eyes_scale_and_never_vanish_silently():
    widths = [next(lobe.shape.bounds for lobe in figure(_config('moth', eye_size=size))
                   if lobe.name == 'foreeye-right') for size in (1.0, 1.2)]
    assert widths[1][2] - widths[1][0] > widths[0][2] - widths[0][0] + 20
    with pytest.raises(ValueError, match='eye does not fit'):
        figure(config_from_dict({'style': 'moth', 'parameters': {'eye_size': 1.4},
                                 'envelope': {'width_mm': 800, 'height_mm': 800}}))


def test_editing_the_whole_parameter_object_keeps_the_style_fields():
    from parametric_deco.parameter_edit import apply_parameter_edit
    data = config_from_dict({'style': 'mandala'}).to_dict()
    edited = apply_parameter_edit(data, ('parameters',),
                                  json.dumps({**data['parameters'], 'petals': 9}))
    assert edited['parameters'] == {**data['parameters'], 'petals': 9}


def test_editor_offers_and_enforces_the_same_limits():
    from parametric_deco.parameter_edit import allowed_text, apply_parameter_edit
    for style, limits in FIGURE_LIMITS.items():
        data = config_from_dict({'style': style}).to_dict()
        for key, limit in limits.items():
            assert allowed_text(data, ('parameters', key)), key
            if isinstance(limit, tuple) and type(limit[0]) is float:
                edited = apply_parameter_edit(data, ('parameters', key), str(limit[1] + 5))
                assert edited['parameters'][key] == limit[1]
                config_from_dict(edited)
