"""The build as someone would really cut, buy, bolt and project it."""
from dataclasses import replace
from functools import lru_cache
import json
import math
import re
import xml.etree.ElementTree as ET

import numpy as np
import pytest
from shapely.geometry import LineString, Point, Polygon, box

from parametric_deco.assembly import assemble
from parametric_deco.config import config_from_dict
from parametric_deco.hardware import (
    FRONT_HARDWARE_MM, M6_LENGTHS_MM, MAX_CUT_MM, bolt_segments, select_bolt, shopping_list,
)
from parametric_deco.validation import instance_bounds, xy_footprint


@lru_cache(maxsize=8)
def _build(text):
    return assemble(config_from_dict(json.loads(text)))


def build(**data):
    return _build(json.dumps(data, sort_keys=True))


def test_every_rib_is_drawn_tight_onto_its_cap():
    from parametric_deco.cad import overlap_volume
    from parametric_deco.creature_assembly import verify_creature

    a = build(style="layered-creature", parameters={"limb_count": 2, "ribs_per_limb": 3}).assembly
    by_id = {i.instance_id: i for i in a.instances}
    joints = [(m, j) for m in a.composition["modules"] for j in m["blade_joints"]]
    assert joints
    for module, joint in joints:
        rib, wedge, cap = (by_id[n] for n in (joint["blade_id"], joint["retainer_id"], module["cap_id"]))
        low = instance_bounds(a.definition_for(cap), cap.transform)[0, 2]
        assert instance_bounds(a.definition_for(wedge), wedge.transform)[1, 2] == pytest.approx(low)
        # Half a millimetre of lift is already blocked, first by the wedge, then by the cap.
        for moving, blocker in ((rib, wedge), (wedge, cap)):
            pose = np.array(moving.transform)
            pose[2, 3] += 0.5
            assert overlap_volume(a.definition_for(moving), pose,
                                  a.definition_for(blocker), blocker.transform) > 1
    # The former flat key one plate below the cap must no longer pass.
    wedge = by_id[joints[0][1]["retainer_id"]]
    pose = np.array(wedge.transform)
    pose[2, 3] -= 6
    loose = replace(a, instances=tuple(replace(i, transform=pose) if i == wedge else i
                                       for i in a.instances))
    assert {"blade_capture"} <= {i.code for i in verify_creature(loose).issues}


@pytest.mark.parametrize("stack", [18, 71.6, 94, 97.3, 156, 168, 177.9, 230])
def test_fasteners_have_buyable_lengths_and_engage_the_nut(stack):
    bolt = select_bolt(stack, 12, 10)
    top = 10 + stack
    parts = {kind: (z0, z1) for kind, z0, z1, *_ in bolt_segments(bolt, 10, top, 9)}
    assert parts["shaft"][1] >= top + FRONT_HARDWARE_MM - 1e-9
    assert parts["shaft"][1] <= top + 12 + 1e-9
    assert min(z for z, _ in parts.values()) >= 0  # Nothing touches the wall.
    if bolt["type"].startswith("hex"):
        assert bolt["buy_length_mm"] in M6_LENGTHS_MM
        assert 0 <= bolt["buy_length_mm"] - bolt["length_mm"] <= MAX_CUT_MM


@pytest.mark.parametrize("data", [
    {"style": "laminar"}, {"style": "rib-study"}, {"style": "radial-weave"},
    {"style": "layered-creature", "parameters": {"limb_count": 2, "ribs_per_limb": 3}},
])
def test_every_drilled_bore_has_a_fastener_on_the_shopping_list(data):
    a = build(**data).assembly
    clamps = [*a.composition["end_supports"]["stations"], *a.composition["root_clamps"]]
    axes = [Point(c["xy"]) for c in clamps]
    radius = a.composition["universal_backplate"]["grid"]["hole_diameter_mm"] / 2
    for i in a.instances:
        if i.role not in ("armour", "cap", "spine", "closure") or abs(i.transform[2][2]) < 0.9:
            continue
        for ring in xy_footprint(a.definition_for(i), i.transform).interiors:
            hole = box(*ring.bounds)
            if abs(hole.bounds[2] - hole.bounds[0] - 2 * radius) < 1e-3 and hole.area < 50:
                assert min(hole.centroid.distance(p) for p in axes) < 1e-3, i.instance_id
    rows = shopping_list(a.composition)["rows"]
    count = {row["item"]: 0 for row in rows}
    for row in rows:
        count[row["item"]] += row["quantity"]
    fasteners = sum(n for item, n in count.items() if item.startswith(("M6 hex", "M6 threaded")))
    assert fasteners == len(clamps) == count["M6 nyloc nut (DIN 985)"]
    shafts = [i for i in a.instances if "-shaft-" in i.instance_id]
    assert len(shafts) == len(clamps)
    assert sum(n for item, n in count.items() if "washer" in item) == 2 * len(clamps)


def test_laminar_tubes_have_whole_millimetre_lengths_and_front_layer_uses_the_depth():
    for parameters in ({}, {"focal_count": 3}, {"complexity": 1}):
        a = build(parameters=parameters).assembly
        plates = [i for i in a.instances if i.role == "armour"]
        assert all(abs(i.transform[2][3] - round(i.transform[2][3])) < 1e-9 for i in plates)
        front = max(instance_bounds(a.definition_for(i), i.transform)[1, 2] for i in plates)
        assert front > 0.85 * a.envelope_mm[2]


def test_hollow_layers_build_look_identical_and_save_material():
    from shapely.ops import unary_union
    p = {"limb_count": 2, "ribs_per_limb": 3, "shell_layers": 4}
    solid = build(style="layered-creature", parameters=p)
    hollow = build(style="layered-creature", parameters={**p, "hollow": True})
    assert hollow.report.digital_valid, hollow.report.to_dict()

    def plates(result):
        a = result.assembly
        return {i.instance_id: (i.transform[2][3], xy_footprint(a.definition_for(i), i.transform))
                for i in a.instances if i.role in ("armour", "cap")}

    before, after = plates(solid), plates(hollow)
    assert before.keys() == after.keys()
    for name, (z, shape) in after.items():
        # Everything cut away lies underneath a higher plate of the same stack.
        cover = unary_union([s for other, (zo, s) in before.items()
                             if zo > z and other.rsplit("-", 1)[0] == name.rsplit("-", 1)[0]])
        assert before[name][1].difference(shape).difference(cover).area < 1e-3, name
        assert shape.geom_type == "Polygon" and shape.buffer(-3).geom_type == "Polygon"
    area = [sum(s.area for _, s in rows.values()) for rows in (before, after)]
    assert area[1] < 0.92 * area[0]


@pytest.mark.parametrize("width,height", [(1400, 1000), (900, 1200)])
@pytest.mark.parametrize("symmetry", ["bilateral", "none"])
def test_width_and_height_are_independent(width, height, symmetry):
    a = build(parameters={"symmetry": symmetry, "arrangement": "bilateral"},
              envelope={"width_mm": width, "height_mm": height})
    assert a.report.digital_valid, a.report.to_dict()
    a = a.assembly
    board = next(i for i in a.instances if i.role == "backplate")
    outline = xy_footprint(a.definition_for(board), board.transform)
    assert outline.bounds == pytest.approx((-width / 2, -height / 2, width / 2, height / 2))
    art = [xy_footprint(a.definition_for(i), i.transform).bounds
           for i in a.instances if i.role == "armour"]
    spread = (max(b[2] for b in art) - min(b[0] for b in art),
              max(b[3] for b in art) - min(b[1] for b in art))
    assert (spread[0] > spread[1]) == (width > height)


def test_rotational_layout_says_when_it_cannot_fill_a_rectangle():
    result = build(envelope={"width_mm": 1400, "height_mm": 1000})
    assert result.report.digital_valid
    assert any("shorter side" in w for w in result.warnings)


def test_square_boards_keep_their_established_outline():
    from parametric_deco.geometry.backplate import backplate_polygon, outline_revision
    c = config_from_dict({})
    ring = np.array(backplate_polygon(c).exterior.coords)[:-1]
    assert np.allclose(np.linalg.norm(ring, axis=1), 500 / math.cos(math.pi / 8))
    assert outline_revision(c) == {}
    wide = replace(c, envelope=replace(c.envelope, width_mm=1200))
    assert outline_revision(wide)


@pytest.mark.parametrize("parameters,envelope", [
    ({"symmetry": "none", "arrangement": "bilateral", "focal_count": 8}, {}),
    ({"symmetry": "none", "arrangement": "bilateral", "focal_count": 5, "branching": 2,
      "phase_deg": -38.56, "anatomy_phase_deg": 179.57, "spread": 1.03}, {"width_mm": 1200}),
    # Shallow relief: nine crossing layers do not fit in lobe order.
    ({"symmetry": "none", "focal_count": 6, "complexity": 1, "phase_deg": 90.76,
      "curvature": 0.92, "angularity": 0.47}, {"width_mm": 800, "depth_mm": 120}),
])
def test_free_laminar_layouts_that_used_to_fail(parameters, envelope):
    result = build(parameters=parameters, envelope=envelope)
    assert result.report.digital_valid, result.report.to_dict()
    a = result.assembly
    board = next(i for i in a.instances if i.role == "backplate")
    outline = Polygon(xy_footprint(a.definition_for(board), board.transform).exterior)
    from parametric_deco.supports import physical_paths
    for line, _ in physical_paths(a, config_from_dict(a.composition["support_config"])).values():
        assert line.difference(outline).length < 0.12 * line.length


def test_crowded_feelers_keep_spacer_rings_clear_of_rib_wedges():
    result = build(style="layered-creature", parameters={
        "limb_count": 6, "cavity_count": 4, "ribs_per_limb": 3, "shell_layers": 4,
        "limb_reach": 0.87, "limb_width": 1.04, "asymmetry": 0.09, "scale": 0.95})
    assert result.report.digital_valid, result.report.to_dict()


def test_cut_files_are_mirrored_and_labels_stay_inside_the_material(tmp_path):
    from parametric_deco.export.svg import rear_view, write_part_svg
    a = build(style="layered-creature", parameters={"limb_count": 2, "ribs_per_limb": 3}).assembly
    seen = set()
    for part in a.definitions:
        if part.kind == "purchased-hardware":
            continue
        cut = rear_view(part)
        assert cut.polygon.area == pytest.approx(part.polygon.area)
        assert cut.polygon.bounds[0] == pytest.approx(-part.polygon.bounds[2])
        path = tmp_path / "part.svg"
        write_part_svg(cut, path)
        label = ET.parse(path).getroot().find("{*}g[@id='engrave']/{*}text")
        if label is None:
            continue
        seen.add(part.kind)
        size = float(label.attrib["font-size"])
        lines = [span.text for span in label.iter() if span.text]
        w, h = 0.55 * size * max(map(len, lines)), size * len(lines)
        if "rotate" in label.attrib.get("transform", ""):
            w, h = h, w
        x, y = float(label.attrib["x"]), -float(label.attrib["y"])
        assert cut.polygon.covers(box(x - w / 2, y - h / 2, x + w / 2, y + h / 2)), part.definition_id
        assert re.search(part.revision[:6], "".join(lines))
    assert {"armour", "blade", "retainer", "spacer", "backplate"} <= seen


@pytest.mark.parametrize("data", [
    {"style": "laminar", "parameters": {"complexity": 1}}, {"style": "rib-study"},
    {"style": "radial-weave"},
    {"style": "layered-creature", "parameters": {"limb_count": 2, "ribs_per_limb": 3}},
])
def test_exploded_layers_open_up_in_stacking_order(data):
    from parametric_deco.export.explode import explode_offsets
    a = build(**data).assembly
    offsets = explode_offsets(a)
    assert offsets.keys() == {i.instance_id for i in a.instances}
    assert offsets["backplate"] == (0, 0, 0)
    assert max(v[2] for v in offsets.values()) <= 2.5
    stack = sorted((i.transform[2][3], offsets[i.instance_id][2]) for i in a.instances
                   if i.role in ("armour", "cap", "closure"))
    for (z0, d0), (z1, d1) in zip(stack, stack[1:]):
        assert d1 > d0 if z1 > z0 + 1e-6 else d1 == pytest.approx(d0)
    clamp = a.composition["end_supports"]["stations"][0]
    nut = next(n for n in clamp["hardware_ids"] if "locking-nut" in n)
    assert offsets[nut][2] > max(offsets[p][2] for p in clamp["plate_ids"])


def test_viewer_scene_carries_outlines_and_offsets_and_mirror_folder_is_current(tmp_path):
    from pathlib import Path
    from parametric_deco.export.scene import write_scene
    a = build(style="rib-study").assembly
    write_scene(a, tmp_path)
    scene = json.loads((tmp_path / "scene.json").read_text())
    assert all(len(i["explode"]) == 3 for i in scene["instances"])
    assert all(m["rings"] and m["thickness"] > 0 for m in scene["meshes"].values())
    root = Path(__file__).resolve().parents[1]
    for name in ("index.html", "viewer.js", "projection.js", "NOTICE.txt"):
        assert ((root / "preview" / name).read_text()
                == (root / "src/parametric_deco/resources" / name).read_text()), name


def test_radial_content_is_round_and_centred_on_the_board():
    from parametric_deco.visuals.atlas import generate_atlas
    a = build(parameters={"symmetry": "bilateral", "arrangement": "bilateral"},
              envelope={"width_mm": 1400, "height_mm": 1000}).assembly
    low, high = np.array(generate_atlas(a, 256, 256).manifest["world_bounds_mm"])
    assert high[0] - low[0] == pytest.approx(high[1] - low[1])
    assert (low + high)[:2] == pytest.approx((0, 0), abs=1e-6)


def test_path_content_runs_from_root_to_tip_of_curled_limbs():
    from parametric_deco.supports import physical_paths
    from parametric_deco.visuals.atlas import generate_atlas
    a = build(style="layered-creature", parameters={"limb_count": 2, "ribs_per_limb": 3}).assembly
    atlas = generate_atlas(a, 1024, 1024, surface_ids=("crown-left-armour-0--front",
                                                       "crown-right-armour-0--front"))
    config = config_from_dict(a.composition["support_config"])
    phases = []
    for side in ("left", "right"):
        name = f"crown-{side}-armour-0"
        tile = next(t for t in atlas.manifest["tiles"] if t["instance_id"] == name)
        x, y, w, h = tile["pixel_rect"]
        data = np.asarray(atlas.textures["localData"])[y:y + h, x:x + w].astype(float) / 255
        start, end = tile["phase_interval"]
        low_u, low_v, high_u, high_v = tile["local_bounds"]
        pose = np.asarray(next(i for i in a.instances if i.instance_id == name).transform)
        line, _ = physical_paths(a, config)[name]
        found = []
        for fraction in (0.2, 0.4, 0.6, 0.8):
            spot = line.interpolate(fraction, normalized=True)
            u, v = spot.x - pose[0, 3], spot.y - pose[1, 3]
            column = int((u - low_u) / (high_u - low_u) * w)
            row = int((1 - (v - low_v) / (high_v - low_v)) * h)
            block = data[max(row - 9, 0):row + 10, max(column - 9, 0):column + 10].reshape(-1, 4)
            block = block[block[:, 3] > 0]
            if len(block):
                found.append((fraction, (np.median(block[:, 2]) - start) / (end - start)))
        assert len(found) >= 3
        assert all(abs(got - want) < 0.12 for want, got in found), found
        phases.append((start, end))
    assert phases[0] == phases[1]  # Mirrored limbs pulse together.


def test_edge_width_is_the_same_on_large_and_small_parts():
    from parametric_deco.model import Assembly, PartDefinition, PartInstance
    from parametric_deco.visuals.atlas import generate_atlas
    parts = [PartDefinition.from_polygon(n, box(0, 0, s, s), 6) for n, s in (("a", 40), ("b", 160))]
    a = Assembly(tuple(parts), tuple(PartInstance(p.definition_id, p.definition_id, p.revision)
                                     for p in parts))
    atlas = generate_atlas(a, 1024, 1024)
    for tile in atlas.manifest["tiles"]:
        x, y, w, h = tile["pixel_rect"]
        row = np.asarray(atlas.textures["edgeData"])[y + h // 2, x:x + w, 0] / 255 * 100
        at = int(10 / tile["texel_size_mm"][0])
        assert row[at] == pytest.approx(10, abs=0.8)


def test_projector_map_puts_content_where_the_light_really_lands():
    from parametric_deco.visuals.atlas import generate_atlas
    from parametric_deco.visuals.projector import generate_projector_map
    a = build().assembly
    source = np.array((120.0, -80.0, 2600.0))
    images, record = generate_projector_map(a, generate_atlas(a, 1024, 1024), source, 900)
    ids = np.asarray(images["idData"])
    order = {name: n + 1 for n, name in enumerate(sorted(i.instance_id for i in a.instances))}
    low, top = record["corners_mm"]["bottom_left"], record["corners_mm"]["top_right"]
    height, width = ids.shape[:2]
    plane = record["board_plane_z_mm"]
    front = max((i for i in a.instances if i.role == "armour"), key=lambda i: i.transform[2][3])
    part = a.definition_for(front)
    shape = xy_footprint(part, front.transform)
    z = front.transform[2][3] + part.thickness_mm
    hits = 0
    line = LineString([shape.representative_point(), *shape.buffer(-14).exterior.coords[::25]])
    for x, y in line.coords:
        reach = (source[2] - plane) / (source[2] - z)
        px, py = source[:2] + (np.array((x, y)) - source[:2]) * reach
        column = int((px - low[0]) / (top[0] - low[0]) * width)
        row = int((top[1] - py) / (top[1] - low[1]) * height)
        value = ids[row, column]
        hits += int(value[0]) * 65536 + int(value[1]) * 256 + int(value[2]) == order[front.instance_id]
    assert hits >= 0.9 * len(line.coords)
    assert record["largest_layer_shift_mm"] > 10
    with pytest.raises(ValueError, match="in front of the artwork"):
        generate_projector_map(a, generate_atlas(a, 256, 256), (0, 0, 100), 300)


def test_projector_settings_validate():
    c = config_from_dict({"projection": {"projector_mm": [10, 20, 3000], "projector_pixels": 1024}})
    assert c.projection.projector_mm == (10, 20, 3000)
    assert config_from_dict(c.to_dict()) == c
    for value in ([0, 0], [0, 0, 100], [0, 0, float("inf")], [0, 0, True]):
        with pytest.raises(ValueError, match="projector_mm"):
            config_from_dict({"projection": {"projector_mm": value}})
