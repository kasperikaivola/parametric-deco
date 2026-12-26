"""Hidden LED rails: hold, hide, wire and replay; drawings and pixel map."""
import csv
from dataclasses import replace
import json
import math
from pathlib import Path

import numpy as np
import pytest
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

from parametric_deco.assembly import assemble
from parametric_deco.config import config_from_dict, load_config
from parametric_deco.geometry.symmetry import verify_symmetry
from parametric_deco.lighting import placement_fingerprint, preview_assembly
from parametric_deco.lighting_rails import pixels, route_order
from parametric_deco.model import Inventory
from parametric_deco.validation import instance_bounds, xy_footprint


@pytest.fixture(scope='module', params=['moth-emperor', 'organism-bilateral'])
def built(request):
    c = load_config(Path('examples') / f'{request.param}.json')
    c = config_from_dict({**c.to_dict(), 'lighting': {'enabled': True}})
    return c, assemble(c)


def _shapes(build, test):
    a = build.assembly
    return [(i, xy_footprint(a.definition_for(i), i.transform),
             instance_bounds(a.definition_for(i), i.transform)[:, 2])
            for i in a.instances if test(i)]


def test_auto_prefers_rails_and_keeps_the_design_valid(built):
    c, b = built
    light = b.assembly.lighting
    assert b.report.digital_valid, b.report.issues
    assert light['layout'] == 'rails'
    counts = [s['led_count'] for s in light['segments']]
    assert sum(counts) == light['density']['led_count'] <= c.lighting.max_leds
    assert min(counts) >= c.lighting.min_run_leds
    assert max(counts) <= c.lighting.max_run_leds
    assert light['bom'][0]['led_count'] == sum(counts)
    # Far more light than one LED per clamp gave.
    assert sum(counts) >= 40
    lamps = replace(b.assembly, instances=tuple(
        i for i in b.assembly.instances if i.role in ('backplate', 'led-rail')))
    assert not verify_symmetry(lamps, c)


def test_rails_are_bolted_through_free_board_holes(built):
    _, b = built
    light = b.assembly.lighting
    board = next(i for i in b.assembly.instances if i.role == 'backplate')
    outline = xy_footprint(b.assembly.definition_for(board), board.transform)
    holes = [Polygon(r).centroid for r in outline.interiors]
    hardware = unary_union([s for i, s, _ in _shapes(b, lambda i: i.role == 'mounting-hardware')])
    rails = {i.instance_id: s for i, s, _ in _shapes(b, lambda i: i.role == 'led-rail')}
    used = []
    for s in light['segments']:
        assert len(s['bolts']) >= 2
        base = rails[s['part_instances'][0]]
        for bolt in s['bolts']:
            spot = Point(bolt['xy_mm'])
            assert min(spot.distance(h) for h in holes) < 0.01
            assert spot.distance(hardware) > 5
            assert not base.contains(spot) and base.buffer(4).contains(spot)
            used.append(tuple(bolt['xy_mm']))
        used += {tuple(v) for v in s['wire_bores_mm'].values()}
    for x, y in used:
        assert min(Point(x, y).distance(h) for h in holes) < 0.01
        assert Point(x, y).distance(hardware) > 3
    assert len(used) == len(set(used))


def test_leds_face_away_from_their_rail_and_stay_hidden(built):
    c, b = built
    light = b.assembly.lighting
    rows = pixels(light)
    assert [r['index'] for r in rows] == list(range(light['density']['led_count']))
    rails = {i.instance_id: s for i, s, _ in _shapes(b, lambda i: i.role == 'led-rail')}
    base = {s['segment_id']: rails[s['part_instances'][0]] for s in light['segments']}
    cover = [(low, s) for i, s, (low, _) in _shapes(
        b, lambda i: i.role not in ('backplate', 'mounting-hardware'))
        if abs(i.transform[2][2]) > 0.999]
    slope = math.tan(math.radians(c.lighting.min_hidden_deg))
    for r in rows:
        at, out = np.array(r['xyz_mm'][:2]), np.array(r['normal'])
        assert np.linalg.norm(out) == pytest.approx(1, abs=1e-3)
        wood = base[r['segment_id']]
        assert wood.contains(Point(at - out * 3)) and not wood.contains(Point(at + out * 3))
        # Seen from straight ahead, and from the lit side at the promised angle.
        for tilt in (0, slope):
            assert any(low > r['xyz_mm'][2] and shape.buffer(0.5).contains(
                Point(at + out * (low - r['xyz_mm'][2]) * tilt)) for low, shape in cover)
    for s in light['segments']:
        assert s['concealment']['strip_body_hidden_below_deg'] >= c.lighting.min_hidden_deg
        own = [r['xyz_mm'][:2] for r in rows if r['segment_id'] == s['segment_id']]
        gaps = [math.dist(p, q) for p, q in zip(own, own[1:])]
        assert max(gaps) <= c.lighting.led_pitch_mm + 0.05


def test_wires_run_behind_the_board_around_everything(built):
    _, b = built
    light = b.assembly.lighting
    board = next(i for i in b.assembly.instances if i.role == 'backplate')
    rear = instance_bounds(b.assembly.definition_for(board), board.transform)[0, 2]
    behind = [s for i, s, (low, _) in _shapes(b, lambda i: i.role == 'mounting-hardware')
              if low < rear]
    behind += [Point(k['xy_mm']).buffer(5) for s in light['segments'] for k in s['bolts']]
    blocked = unary_union(behind)
    spots = {'input': light['input']['position_mm'][:2]}
    source = 'input'
    for s, jumper in zip(light['segments'], light['jumpers']):
        assert (jumper['from'], jumper['to']) == (source, s['segment_id'])
        path = LineString([p[:2] for p in jumper['waypoints_mm']])
        assert path.coords[0] == pytest.approx(spots[source], abs=0.01)
        assert path.coords[-1] == pytest.approx(s['wire_bores_mm']['in'], abs=0.01)
        assert jumper['minimum_cut_length_mm'] > path.length
        assert path.distance(blocked) > 1
        source = s['segment_id']
        spots[source] = s['wire_bores_mm']['out']
    heads = {g[0] for g in light['power']['injection_groups']}
    assert {f['to'] for f in light['power']['feeds']} == heads
    for feed in light['power']['feeds']:
        assert LineString([p[:2] for p in feed['waypoints_mm']]).distance(blocked) > 1
    for jumper in light['jumpers']:
        assert ('V+' in jumper['signals']) == (jumper['to'] not in heads)
    holes = {tuple(k['xy_mm']) for s in light['segments'] for k in s['bolts']}
    assert not holes & {tuple(p) for t in light['rear_ties'] for p in t['bores_mm']}


def test_saved_rails_reopen_unchanged(built):
    c, b = built
    saved = Inventory.from_dict(json.loads(json.dumps(b.inventory.to_dict())))
    again = assemble(c, saved)
    assert again.assembly.lighting == b.assembly.lighting
    assert placement_fingerprint(again.assembly) == placement_fingerprint(b.assembly)
    off = assemble(replace(c, lighting=replace(c.lighting, enabled=False)), saved)
    assert not any(i.role == 'led-rail' for i in off.assembly.instances)
    with pytest.raises(ValueError, match='lighting inventory placement/config changed'):
        assemble(replace(c, lighting=replace(c.lighting, max_leds=60)), saved)


def test_rail_export_has_drawings_guide_and_pixel_map(built, tmp_path):
    from parametric_deco.export.manifest import export_build
    _, b = built
    preview = preview_assembly(b.assembly)
    strips = [i for i in preview.instances if i.role == 'led-strip']
    assert len(strips) == len(b.assembly.lighting['segments'])
    export_build(b, tmp_path / 'out')
    out = tmp_path / 'out'
    files = json.loads((out / 'manifest.json').read_text())['files']
    for name in ('lighting-pixels.json', 'lighting-pixels.csv', 'lighting-wiring.svg',
                 'lighting-routing.json', 'lighting-bom.json', 'views/lighting-plan.png',
                 'views/lighting-wiring.png', 'views/lighting-section.png',
                 'views/lighting-glow.png'):
        assert name in files and (out / name).stat().st_size
    guide = (out / 'lighting-instructions.md').read_text()
    assert 'Glue the rails' in guide and 'Cut list for this design' in guide
    rows = list(csv.reader((out / 'lighting-pixels.csv').open()))
    assert len(rows) == 1 + b.assembly.lighting['density']['led_count']
    assert len(json.loads((out / 'lighting-pixels.json').read_text())) == len(rows) - 1
    assert list((out / 'cuts').rglob('led-01-base*'))


def test_layout_choice_and_fallback():
    c = load_config(Path('examples/single-module.json'))
    auto = assemble(replace(c, lighting=replace(c.lighting, enabled=True))).assembly.lighting
    assert auto['layout'] == 'clamps'
    assert max(s['led_count'] for s in auto['segments']) > 1
    with pytest.raises(ValueError, match='lighting.*rail'):
        assemble(replace(c, lighting=replace(c.lighting, enabled=True, layout='rails')))


@pytest.mark.parametrize('field,value', [
    ('layout', 'glue'), ('max_leds', 0), ('min_run_leds', 0), ('max_run_leds', 2),
    ('min_hidden_deg', 90)])
def test_invalid_rail_settings(field, value):
    with pytest.raises(ValueError, match='lighting'):
        config_from_dict({'lighting': {'enabled': True, field: value}})


def test_route_order_beats_nearest_neighbour_and_turns_strips():
    def spot(x, y):
        return x, y, 0.0

    pairs = [(spot(100, 0), spot(10, 0)), (spot(110, 0), spot(200, 0)), (spot(-15, 0), spot(-90, 0))]
    order, flips, length = route_order(
        spot(0, 0), pairs, lambda a, b: math.dist(a[:2], b[:2]))
    ends = [p[::-1] if f else p for p, f in zip((pairs[i] for i in order), flips)]
    walked, at = 0, spot(0, 0)
    for start, stop in ends:
        walked, at = walked + math.dist(at[:2], start[:2]), stop
    assert walked == pytest.approx(length)
    assert sorted(order) == [0, 1, 2]
    assert walked <= 125
