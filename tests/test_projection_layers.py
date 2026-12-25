"""Layered projection content: settings, data channels, looks and rendered loops."""
from dataclasses import asdict
import json
import shutil
import subprocess

import numpy as np
from PIL import Image
import pytest

from parametric_deco.config import config_from_dict
from parametric_deco.visuals.presets import PRESETS, names_parts, preset_settings, viewer_presets
from parametric_deco.visuals.settings import (
    COORDINATES, EFFECTS, LAYER_VECTORS, content_layers, layer_vectors, packed_settings,
    projection_errors, projection_from_dict)
from parametric_deco.visuals.shader import DATA_IMAGES, isf_source, viewer_enums, webgl_source
from parametric_deco.visuals.software import Renderer, loop_settings


@pytest.fixture(scope='module')
def view():
    """A synthetic disc with every data channel filled."""
    size = 96
    y, x = np.mgrid[0:size, 0:size]
    u, v = (x + 0.5) / size, 1 - (y + 0.5) / size
    radius, angle = np.hypot(u - 0.5, v - 0.5), np.arctan2(v - 0.5, u - 0.5) / (2 * np.pi) % 1
    inside = radius < 0.48
    neutral = np.full_like(u, 128 / 255)

    def image(*channels):
        data = np.rint(np.stack([*channels, inside], -1) * 255).astype(np.uint8)
        data[~inside] = 0
        return Image.fromarray(data)
    return {
        'localData': image(u, v, u), 'worldData': image(u, v, np.where(u < 0.5, 0.1, 0.9)),
        'worldFineData': image(neutral, neutral, neutral),
        'edgeData': image(np.clip((0.48 - radius) * 2, 0, 1), neutral, angle),
        'partData': image((u > 0.5) * 1.0, (v > 0.5) * 0.4, np.where(u < 0.5, 129 / 255, 130 / 255))}


def _frame(view, seconds=0.0, **settings):
    projection = projection_from_dict({'enabled': True, **settings})
    assert not list(projection_errors(projection))
    return Renderer(view, projection).frame(seconds).astype(int)


def test_layers_roundtrip_and_bad_layers_are_named():
    config = config_from_dict({'projection': {'effect': 'noise', 'layers': [
        {'effect': 'cells', 'blend': 'screen', 'parts': ['rib*'], 'palette': [[1, 0, 0, 1]]}]}})
    assert config.projection.layers[0].blend == 'screen'
    assert config_from_dict(json.loads(json.dumps(config.to_dict()))) == config
    hash(config)
    for layers, match in (([{'effect': 'fire'}], r'layers\[0\].effect'),
                          ([{'glow': 1}], 'unknown glow'), ('pulse', 'JSON list'),
                          ([{}] * 6, 'up to 5'), ([{'opacity': 2}], r'layers\[0\].opacity'),
                          ([{'z_range': [0.8, 0.2]}], 'z_range'), ([{'parts': 'rib'}], 'parts'),
                          ([{'palette': [[1, 0, 0, 1]] * 4}], 'palette')):
        with pytest.raises(ValueError, match=match):
            config_from_dict({'projection': {'layers': layers}})


def test_presets_expand_and_keep_explicit_choices():
    projection = config_from_dict({'projection': {'preset': 'ember', 'speed': 0.5}}).projection
    assert projection.enabled and projection.effect == 'noise' and projection.speed == 0.5
    with pytest.raises(ValueError, match='unknown .*use pulse'):
        config_from_dict({'projection': {'preset': 'nope'}})
    for name in PRESETS:
        assert not list(projection_errors(projection_from_dict(preset_settings(name)))), name
    assert {n for n in PRESETS if names_parts(n)} == {'lotus-bloom', 'moth-flight'}
    assert set(viewer_presets()) == {n for n in PRESETS if not names_parts(n)}


@pytest.mark.parametrize('effect', EFFECTS)
def test_every_effect_draws_and_repeats_after_whole_cycles(view, effect):
    settings = dict(effect=effect, repeats=3, speed=0.5, width=0.4, warp=0.3, scatter=0.2)
    first, middle = _frame(view, 0, **settings), _frame(view, 0.7, **settings)
    assert first.max() > 60
    if effect != 'solid':
        assert np.abs(first - middle).max() > 40
    period = 4 if effect == 'checker' else 2
    assert (np.abs(first - _frame(view, period, **settings)).max(axis=2) > 8).mean() < 0.01


@pytest.mark.parametrize('coordinate', COORDINATES)
def test_every_coordinate_gives_its_own_pattern(view, coordinate):
    mine = _frame(view, coordinate=coordinate, repeats=3, width=0.7)
    assert mine.max() > 100
    if coordinate not in ('path', 'local_u', 'world_x'):
        assert np.abs(mine - _frame(view, coordinate='path', repeats=3, width=0.7)).mean() > 3


def test_live_controls_change_the_picture(view):
    base = dict(effect='pulse', coordinate='radial', repeats=4, width=0.4, edge_only=False,
                palette=[[1, 0, 0, 1]], color_by='angle')
    reference = _frame(view, 0.3, **base)
    for change in ({'wave': 'comet'}, {'phase': 0.3}, {'mirror': True}, {'warp': 0.8},
                   {'twist': 3}, {'center': [0.4, 0]}, {'stagger': 0.5}, {'scatter': 1},
                   {'edge_only': True}, {'edge_only': True, 'edge_style': 'glow'},
                   {'edge_only': True, 'edge_style': 'inside', 'edge_width': 0.3},
                   {'z_range': [0.5, 1]}, {'brightness': 0.4}, {'color_span': 3},
                   {'color_speed': 1}, {'master': 0.5}, {'gamma': 2}, {'saturation': 0},
                   {'hue_shift': 0.3}, {'bpm': 120, 'beat_flash': 0.8}, {'softness': 0.4},
                   {'background': [0, 0.2, 0, 1]}, {'color_by': 'part'}):
        assert np.abs(_frame(view, 0.3, **{**base, **change}) - reference).max() > 30, change


def test_blending_opacity_and_part_selection(view):
    base = dict(effect='solid', color=[0.4, 0.0, 0.0, 1.0])
    over = dict(effect='solid', color=[0.0, 0.8, 0.0, 1.0])
    centre = {b: _frame(view, **base, layers=[{**over, 'blend': b}])[48, 40] for b in
              ('normal', 'add', 'screen', 'multiply', 'lighten', 'difference')}
    assert list(centre['normal']) == [0, 204, 0]
    assert list(centre['add']) == list(centre['screen']) == list(centre['lighten']) == [102, 204, 0]
    assert list(centre['multiply']) == [0, 0, 0]
    assert list(_frame(view, **base, layers=[{**over, 'blend': 'normal', 'opacity': 0.5}])[48, 40]
                ) == [51, 102, 0]
    # The synthetic data selects the left half for the base and the right half for layer 1.
    split = _frame(view, **base, parts=['a'], layers=[{**over, 'parts': ['b']}])
    assert list(split[48, 30]) == [102, 0, 0] and list(split[48, 66]) == [0, 204, 0]
    assert split[0, 0].max() == 0


def test_loops_finish_whole_cycles_and_whole_beats():
    settings = projection_from_dict({'speed': 0.13, 'layers': [
        {'effect': 'checker', 'speed': -0.4}, {'speed': 0, 'color_speed': 0.01}]})
    loop, seconds = loop_settings(settings, 8)
    assert seconds == 8 and loop.speed * 8 == pytest.approx(1)
    assert loop.layers[0].speed * 8 == pytest.approx(-4) and loop.layers[1].speed == 0
    assert loop.layers[1].color_speed * 8 == pytest.approx(1)
    loop, seconds = loop_settings(projection_from_dict({'bpm': 100, 'speed': 0.5}), 8)
    assert seconds == pytest.approx(13 * 0.6)
    assert (loop.speed * 13) % 1 == pytest.approx(0, abs=1e-9)


def test_data_images_carry_order_selection_and_contours():
    from parametric_deco.visuals.atlas import atlas_for
    from test_atlas import fixture
    assembly = fixture()
    name = assembly.instances[0].instance_id
    settings = projection_from_dict({'atlas_width': 256, 'atlas_height': 256,
                                     'layers': [{'parts': [name]}, {'parts': ['role:nothing']}]})
    atlas = atlas_for(assembly, settings)
    assert set(DATA_IMAGES) <= set(atlas.manifest['inputs'])
    parts, edges = (np.asarray(atlas.textures[k]) for k in ('partData', 'edgeData'))
    for tile in atlas.manifest['tiles']:
        x, y, w, h = tile['pixel_rect']
        bits = {int(b) for b in parts[y:y + h, x:x + w, 2][parts[y:y + h, x:x + w, 3] > 0]}
        assert bits == {128 + 2 * (tile['instance_id'] == name)}
        ring = edges[y:y + h, x:x + w][parts[y:y + h, x:x + w, 3] > 0]
        assert np.ptp(ring[:, 2].astype(int)) > 200
    assert packed_settings(settings) == packed_settings(json.loads(json.dumps(asdict(settings))))
    assert packed_settings(settings) != packed_settings(projection_from_dict({}))


def test_board_receives_content_only_on_request():
    from parametric_deco.assembly import assemble
    from parametric_deco.visuals.atlas import atlas_for
    assembly = assemble(config_from_dict({'style': 'rib-study'})).assembly
    board = next(i.instance_id for i in assembly.instances if i.role == 'backplate')
    size = {'atlas_width': 256, 'atlas_height': 256}
    for wanted in (False, True):
        atlas = atlas_for(assembly, projection_from_dict({**size, 'include_board': wanted}))
        assert (board in {t['instance_id'] for t in atlas.manifest['tiles']}) is wanted


def test_isf_and_viewer_share_one_program_and_every_layer():
    projection = projection_from_dict(preset_settings('moth-flight'))
    source = isf_source(projection)
    header = json.loads(source[2:source.index('*/')])
    names = [entry['NAME'] for entry in header['INPUTS']]
    assert len(names) == len(set(names)) and set(DATA_IMAGES) <= set(names)
    for name in ('speed', 'color2', 'master', 'bpm', 'layer2Speed', 'layer6Opacity'):
        assert name in names
    assert source.count('decoBlend(l, result') == 5
    body = source[source.index('*/') + 2:]
    assert all(name in body for name in names)
    from importlib import resources
    shared = resources.files('parametric_deco.resources').joinpath('projection.glsl').read_text()
    assert shared in source and shared in webgl_source()


@pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')
def test_viewer_packs_layers_exactly_like_python(tmp_path):
    from importlib import resources
    source = resources.files('parametric_deco.resources').joinpath('projection.js').read_text()
    start = source.index('  function layerVectors(')
    function = source[start:source.index('  const moves', start)]
    settings = [projection_from_dict(preset_settings(name)) for name in PRESETS]
    script = tmp_path / 'pack.js'
    script.write_text(
        f'const enums = {json.dumps(viewer_enums())};\n{function}\n'
        f'const all = {json.dumps([asdict(s) for s in settings])};\n'
        'console.log(JSON.stringify(all.map(s => [s, ...s.layers].map(layerVectors))));')
    packed = json.loads(subprocess.run(['node', script], capture_output=True, text=True,
                                       check=True).stdout)
    for projection, layers in zip(settings, packed):
        for index, content in enumerate(content_layers(projection)):
            mine = layer_vectors(content, index)
            assert len(mine) == LAYER_VECTORS
            assert np.allclose(np.array(mine, float), np.array(layers[index], float))


def test_render_command_writes_a_seamless_loop(tmp_path, capsys):
    from parametric_deco.cli import main
    source = tmp_path / 'design.json'
    source.write_text(json.dumps({'style': 'rib-study', 'projection': {
        'preset': 'ripple', 'atlas_width': 512, 'atlas_height': 512, 'projector_pixels': 256}}))
    build = tmp_path / 'build'
    assert main(['build', str(source), '--out', str(build)]) == 0, capsys.readouterr()
    capsys.readouterr()
    frames = tmp_path / 'frames'
    assert main(['render', str(build), '--out', str(frames), '--codec', 'png', '--fps', '4',
                 '--seconds', '2', '--size', '128']) == 0, capsys.readouterr()
    record = json.loads(capsys.readouterr().out)
    images = sorted(frames.glob('*.png'))
    assert record['frames'] == len(images) == 8 and max(record['size']) == 128
    assert np.asarray(Image.open(images[0])).max() > 60
    assert images[0].read_bytes() != images[3].read_bytes()
    assert main(['render', str(build), '--out', str(frames), '--codec', 'png']) == 2
    assert main(['render', str(build), '--out', str(tmp_path / 'x'), '--look', 'lotus-bloom']) == 2
    assert main(['render', str(build), '--out', str(tmp_path / 'art'), '--codec', 'png',
                 '--look', 'heartbeat', '--on-artwork', '--fps', '2', '--seconds', '1']) == 0
    if shutil.which('ffmpeg'):
        assert main(['render', str(build), '--out', str(tmp_path / 'loop'), '--fps', '5',
                     '--seconds', '1', '--size', '128']) == 0
        assert (tmp_path / 'loop.mp4').stat().st_size > 1000
    assert main(['looks']) == 0 and 'aurora' in capsys.readouterr().out
