"""Explicit per-face content atlas; calibration belongs to the projector host."""

from dataclasses import asdict
from fnmatch import fnmatchcase
from hashlib import sha256
import math

import numpy as np
from PIL import Image, ImageDraw
from shapely import contains_xy, points, distance, line_locate_point
from shapely.geometry import LineString

from ..model import AtlasResult, Surface
from ..validation import instance_bounds
from .settings import EDGE_RANGE_MM, content_layers


def _pack_faces(records, width, height, gutter):
    sizes = []
    for index, (_, _, surface) in enumerate(records):
        a, b, c, d = surface.polygon.bounds
        sizes.append((index, c - a, d - b))
    # Shelf order is deterministic. Uniform pixels/mm preserves physical aspect and
    # gives a larger surface proportionately more pixels than a small edge segment.
    sizes.sort(key=lambda row: (-row[2], -row[1], row[0]))

    def place(scale):
        result = {}
        x, y, row_height = 0, 0, 0
        for index, du, dv in sizes:
            tw, th = max(4, math.ceil(du * scale)), max(4, math.ceil(dv * scale))
            w, h = tw + 2 * gutter, th + 2 * gutter
            if w > width or h > height:
                return None
            if x + w > width:
                x = 0
                y += row_height
                row_height = 0
            if y + h > height:
                return None
            result[index] = (x + gutter, y + gutter, tw, th)
            x += w
            row_height = max(row_height, h)
        return result

    best = place(0.0)
    if best is None:
        raise ValueError(f"atlas too small for {len(records)} selected faces with gutters")
    low, high = 0.0, max(width, height) / min(min(u, v) for _, u, v in sizes)
    for _ in range(40):
        mid = (low + high) / 2
        candidate = place(mid)
        if candidate is None:
            high = mid
        else:
            best, low = candidate, mid
    return best, low


def generate_atlas(assembly, width, height, *, surfaces="broad", surface_ids=None,
                   parts=(), include_board=False):
    if (
        type(width) is not int
        or type(height) is not int
        or min(width, height) < 16
        or max(width, height) > 8192
    ):
        raise ValueError("atlas dimensions must be integers in 16..8192")
    if surfaces not in ("broad", "exterior", "all"):
        raise ValueError("surfaces must be broad, exterior or all")
    from .visibility import projectable

    available = []
    for inst in sorted(assembly.instances, key=lambda i: i.instance_id):
        for surface in assembly.definition_for(inst).surfaces:
            available.append((inst, assembly.definition_for(inst), surface))
    keys = {inst.instance_id + "--" + face.surface_id for inst, _, face in available}
    selected = set(surface_ids) if surface_ids is not None else None
    if selected is not None and not selected <= keys:
        raise ValueError("unknown surface IDs: " + ", ".join(sorted(selected - keys)))
    records = []
    if include_board and selected is None:
        # The board carries no stored faces: it is only a target when asked for.
        for inst in assembly.instances:
            if inst.role == "backplate":
                records.append((inst, assembly.definition_for(inst),
                                _board_front(assembly.definition_for(inst))))
    for inst, definition, face in available:
        include = (
            inst.instance_id + "--" + face.surface_id in selected
            if selected is not None
            else projectable(inst) and (
                face.surface_id == "front"
                or surfaces == "all"
                or (surfaces == "exterior" and face.surface_id.startswith("edge-0-"))
            )
        )
        if include:
            records.append((inst, definition, face))
    if not records:
        raise ValueError("atlas has no selected projecting surfaces")
    gutter = 2
    packed, density = _pack_faces(records, width, height, gutter)
    arrays = {
        name: np.zeros((height, width, 4), dtype=np.uint8)
        for name in ("localData", "worldData", "worldFineData", "idData", "edgeData", "partData")
    }
    instance_ids = {
        i.instance_id: index + 1
        for index, i in enumerate(sorted(assembly.instances, key=lambda i: i.instance_id))
    }
    if len(instance_ids) > 0xFFFFFF:
        raise ValueError("atlas instance IDs exceed RGB24 capacity")
    # Normalize world coordinates over projectable plywood only, so hardware nuts and
    # hidden lighting carriers do not stretch the coordinate range.
    bounds = [
        instance_bounds(assembly.definition_for(i), i.transform)
        for i in assembly.instances
        if assembly.definition_for(i).surfaces and projectable(i)
    ] or [
        instance_bounds(assembly.definition_for(i), i.transform)
        for i in assembly.instances
        if assembly.definition_for(i).surfaces
    ]
    minimum, maximum = _world_box(assembly, bounds)
    span = np.maximum(maximum - minimum, 1e-9)
    curves = {k: line.simplify(0.05) for k, line in _path_curves(assembly).items()}
    round_modules = set((assembly.composition or {}).get("radial_modules", ()))
    module_order = _module_order(assembly)
    paths = {p[0]: p[1:3] for p in assembly.effect_paths}
    tiles, mapping, placements = [], {}, {}
    calibration = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    for index, (inst, definition, surface) in enumerate(records):
        x, y, tw, th = packed[index]
        polygon = surface.polygon
        min_u, min_v, max_u, max_v = polygon.bounds
        du, dv = max_u - min_u, max_v - min_v
        # Pixel centres. PNG rows run down, local V runs up.
        uu, vv = np.meshgrid((np.arange(tw) + 0.5) / tw, 1 - (np.arange(th) + 0.5) / th)
        u, v = min_u + uu * du, min_v + vv * dv
        valid = contains_xy(polygon, u, v)
        local3d = (
            np.array(surface.origin)
            + u[..., None] * np.array(surface.u_axis)
            + v[..., None] * np.array(surface.v_axis)
        )
        transform = np.array(inst.transform)
        world = local3d @ transform[:3, :3].T + transform[:3, 3]
        start, end = paths.get(inst.instance_id, (0.0, 1.0))
        dmin, _, dmax, _ = definition.polygon.bounds
        curve = curves.get(inst.instance_id)
        if inst.role == "backplate":
            away = np.hypot(world[..., 0], world[..., 1])
            along = away / max(away.max(), 1e-9)
        elif inst.module_id in round_modules and curve is not None:
            middle = curve.interpolate(0.5, normalized=True)
            away = np.hypot(world[..., 0] - middle.x, world[..., 1] - middle.y)
            along = np.clip(away / max(away[valid].max(), 1e-9), 0, 1) if valid.any() else away
        elif curve is None:
            along = np.clip((local3d[:, :, 0] - dmin) / (dmax - dmin), 0, 1)
        else:
            along = np.zeros(valid.shape)
            along[valid] = line_locate_point(
                curve, points(world[valid, 0], world[valid, 1]), normalized=True)
        phase = start + (end - start) * along
        local = np.stack((uu, vv, phase, valid), axis=-1)
        coords = np.concatenate(
            (np.clip((world - minimum) / span, 0, 1), valid[:, :, None]), axis=-1
        )
        identity = instance_ids[inst.instance_id]
        ids = np.zeros((th, tw, 4), dtype=np.uint8)
        ids[:, :, :3] = ((identity >> 16) & 255, (identity >> 8) & 255, identity & 255)
        ids[:, :, 3] = valid * 255
        edge, outline = _contour(polygon, u, v, valid, inst.role == "backplate")
        coarse = np.rint(np.clip(phase, 0, 1) * 255)
        edges = np.stack((edge, np.clip(phase, 0, 1) * 255 - coarse + 0.5, outline, valid), axis=-1)
        number = sum(1 << bit for bit, patterns in enumerate(parts)
                     if patterns and selects(patterns, inst)) + 128
        part = np.zeros((th, tw, 4))
        part[:] = (module_order.get(inst.module_id, 0.0),
                   sha256(inst.instance_id.encode()).digest()[0] / 255, number / 255, 1)
        part[..., 3] = valid
        for name, data in (("localData", local), ("worldData", coords), ("edgeData", edges),
                           ("partData", part)):
            encoded = np.rint(np.clip(data, 0, 1) * 255).astype(np.uint8)
            encoded[~valid] = 0
            arrays[name][y : y + th, x : x + tw] = encoded
        # Sub-step residual of the 8-bit world code: v = (coarse + fine/255 - 0.5)/255.
        scaled = np.clip(coords[..., :3], 0, 1) * 255
        fine = np.rint((scaled - np.rint(scaled) + 0.5) * 255).astype(np.uint8)
        fine = np.concatenate((fine, (valid * 255).astype(np.uint8)[..., None]), axis=-1)
        fine[~valid] = 0
        arrays["worldFineData"][y : y + th, x : x + tw] = fine
        ids[~valid] = 0
        arrays["idData"][y : y + th, x : x + tw] = ids
        # Labelled asymmetric visual resource, distinct from numeric textures.
        rgb = np.stack(
            (uu * 180 + 50, vv * 180 + 20, (1 - uu) * 110 + 50, valid * 255), axis=-1
        ).astype(np.uint8)
        rgb[~valid] = 0
        patch = Image.fromarray(rgb)
        draw = ImageDraw.Draw(patch)
        draw.text(
            (3, max(1, th // 2 - 6)), f"{inst.instance_id}\n{surface.surface_id}", fill="white"
        )
        draw.line((3, th - 4, tw - 4, th - 4), fill="red", width=2)
        draw.line((3, th - 4, 3, 3), fill="lime", width=2)
        calibration.paste(patch, (x, y))
        tile_id = inst.instance_id + "--" + surface.surface_id
        tile = {
            "tile_id": tile_id,
            "instance_id": inst.instance_id,
            "definition_id": definition.definition_id,
            "revision": definition.revision,
            "surface_id": surface.surface_id,
            "semantic_id_rgb24": identity,
            "pixel_rect": [x, y, tw, th],
            "uv_rect": [x / width, 1 - (y + th) / height, (x + tw) / width, 1 - y / height],
            "local_bounds": [min_u, min_v, max_u, max_v],
            "face": asdict(surface),
            "local_quantization_mm": [du / 255, dv / 255],
            "texel_size_mm": [du / tw, dv / th],
            "physical_area_mm2": polygon.area,
            "phase_interval": [start, end],
        }
        tiles.append(tile)
        mapping[tile_id] = index
        placements[tile_id] = (x, y, tw, th, min_u, min_v, du, dv, surface, transform)
    lighting_targets = _lighting_targets(assembly, placements, width, height, minimum, span)
    textures = {name: Image.fromarray(array) for name, array in arrays.items()}
    textures["calibrationImage"] = calibration
    manifest = {
        "schema_version": 1,
        "content_space": "surface_atlas_unmapped",
        "geometric_mapping_owner": "Arena only",
        "dimensions": [width, height],
        "gutter_pixels": gutter,
        "packing": {"policy": "physical_bbox_uniform_texel_density", "pixels_per_mm": density},
        "surface_selection": {
            "mode": "explicit" if selected is not None else surfaces,
            "available_count": len(available),
            "selected_count": len(records),
        },
        "png_origin": "top-left",
        "shader_uv_origin": "bottom-left",
        "orientation": "PNG top row corresponds to local +V; verify host upload with calibration",
        "world_bounds_mm": [minimum.tolist(), maximum.tolist()],
        "world_quantization_mm": {
            "step": (span / 255).tolist(),
            "maximum_rounding_error": (span / 510).tolist(),
            "with_fine_step": (span / 65025).tolist(),
        },
        "sampling": {
            "categorical_ids": "nearest, no mipmaps, no sRGB",
            "coordinates": "nearest, no mipmaps, no sRGB; never colour-correct data",
        },
        "encoding": {
            "localData": "RGBA8 local U,V,global path phase,validity",
            "worldData": "RGBA8 normalized assembly X,Y,Z,validity",
            "worldFineData": "RGBA8 residual of worldData, validity; with both sampled 0..1, "
                             "normalized xyz = (255*world + fine - 0.5)/255",
            "idData": "RGBA8 big-endian instance ID RGB24,validity; zero is background",
            "edgeData": f"RGBA8 distance to actual face boundary / {EDGE_RANGE_MM:g} mm, residual "
                        "of the path phase, position along the nearest contour, validity; "
                        "phase = (255*local.b + edge.g - 0.5)/255",
            "partData": "RGBA8 module order 0..1, random value per part, layer selection bits "
                        "(bit n: layer n selects this part by pattern; bit 7 always set), validity",
        },
        "inputs": {
            "localData": "local.png",
            "worldData": "world.png",
            "worldFineData": "world-fine.png",
            "idData": "ids.png",
            "edgeData": "edges.png",
            "partData": "parts.png",
            "calibrationImage": "calibration.png",
        },
        "paths": sorted(assembly.effect_paths, key=lambda p: p[1]),
        "tiles": tiles,
        "lighting_targets": lighting_targets,
        "excluded_surfaces": "unselected faces, back faces, purchased hardware, lighting "
                             "carriers and concealed joinery; projector occlusion not computed",
        "host_validation": "not_run",
    }
    return AtlasResult(manifest, textures, mapping)


def atlas_for(assembly, settings, *, width=None, height=None, surfaces=None, surface_ids=None):
    """Data images for these projection settings; arguments replace single choices."""
    choices = {
        "width": settings.atlas_width if width is None else width,
        "height": settings.atlas_height if height is None else height,
        "surfaces": surfaces or settings.surfaces, "surface_ids": surface_ids,
        "parts": [layer.parts for layer in content_layers(settings)],
        "include_board": settings.include_board}
    # An export needs the same images for the viewer and for the projector view.
    if _latest and _latest[0] is assembly and _latest[1] == choices:
        return _latest[2]
    result = generate_atlas(assembly, **choices)
    _latest[:] = [assembly, choices, result]
    return result


_latest = []


def selects(patterns, instance):
    """Whether a layer's ``parts`` patterns name this part."""
    names = (instance.instance_id, instance.module_id, "role:" + instance.role)
    return any(fnmatchcase(name, pattern) for pattern in patterns for name in names)


def _board_front(definition):
    polygon = definition.polygon
    return Surface("front", (0.0, 0.0, float(definition.thickness_mm)), (1.0, 0.0, 0.0),
                   (0.0, 1.0, 0.0), tuple(polygon.exterior.coords[:-1]),
                   tuple(tuple(r.coords[:-1]) for r in polygon.interiors))


def _module_order(assembly):
    """Modules in content order, 0..1. Partners sharing a path interval share their place."""
    start = {}
    paths = {p[0]: p[1] for p in assembly.effect_paths}
    for i in assembly.instances:
        if i.instance_id in paths:
            value = paths[i.instance_id]
            start[i.module_id] = min(value, start.get(i.module_id, value))
    ranks = sorted(set(start.values()))
    return {name: ranks.index(value) / max(len(ranks) - 1, 1) for name, value in start.items()}


def _contour(polygon, u, v, valid, outer_only):
    """Distance to the nearest contour and the position along that contour, both 0..1."""
    away = np.zeros(u.shape)
    along = np.zeros(u.shape)
    rings = [polygon.exterior] if outer_only else [polygon.exterior, *polygon.interiors]
    spots = points(u[valid], v[valid])
    if not len(spots):
        return away, along
    # 0.05 mm is far below one 8-bit step of either channel and halves the work.
    lines = [LineString(ring.coords).simplify(0.05) for ring in rings]
    reach = np.stack([distance(spots, line) for line in lines])
    nearest = reach.argmin(axis=0)
    position = np.zeros(len(spots))
    for k, line in enumerate(lines):
        chosen = nearest == k
        if chosen.any():
            position[chosen] = line_locate_point(line, spots[chosen], normalized=True)
    away[valid] = np.clip(reach.min(axis=0) / EDGE_RANGE_MM, 0, 1)
    along[valid] = position
    return away, along


def _world_box(assembly, bounds):
    """World range with one XY scale around the board centre.

    Separate X and Y ranges would turn radial content into ellipses on any artwork whose
    outline is not square, and move its centre away from the board's.
    """
    minimum = np.min([b[0] for b in bounds], axis=0)
    maximum = np.max([b[1] for b in bounds], axis=0)
    board = next((instance_bounds(assembly.definition_for(i), i.transform)
                  for i in assembly.instances if i.role == "backplate"), None)
    centre = ((minimum + maximum) if board is None else board.sum(axis=0))[:2] / 2
    half = max(np.abs(minimum[:2] - centre).max(), np.abs(maximum[:2] - centre).max())
    return (np.array((*(centre - half), minimum[2])), np.array((*(centre + half), maximum[2])))


def _path_curves(assembly):
    """Real medial curves that path content travels along, per instance.

    Without them "path" would mean the bounding-box X of each part: pulses would cross
    curled limbs sideways instead of running from root to tip.
    """
    composition = assembly.composition or {}
    if not composition.get("support_config"):
        return {}
    from ..config import config_from_dict
    from ..supports import physical_paths

    curves = {name: line for name, (line, kind) in physical_paths(
        assembly, config_from_dict(composition["support_config"])).items()
        if kind != "broad-head-span"}
    by_module = {}
    for i in assembly.instances:
        if i.instance_id in curves:
            by_module.setdefault(i.module_id, curves[i.instance_id])
    for i in assembly.instances:
        if (i.role in ("rib", "blade", "spine") and i.instance_id not in curves
                and i.module_id in by_module):
            curves[i.instance_id] = by_module[i.module_id]
    return curves


def _lighting_targets(assembly, placements, width, height, minimum, span):
    """Where each LED segment's host face sits in the atlas, for synchronised content."""
    light = assembly.lighting
    if not light:
        return []
    result = []
    for segment in light["segments"]:
        record = {"segment_id": segment["segment_id"], "host_instance": segment["host_instance"],
                  "emission": segment.get("emission"),
                  "world_normalized": np.clip((np.asarray(segment["target_position_mm"])
                                               - minimum) / span, 0, 1).tolist(),
                  "tile_id": None, "atlas_uv": None}
        tile_id = segment["host_instance"] + "--front"
        if tile_id in placements:
            x, y, tw, th, min_u, min_v, du, dv, surface, transform = placements[tile_id]
            local = np.linalg.inv(transform) @ np.array((*segment["target_position_mm"], 1))
            offset = local[:3] - np.asarray(surface.origin)
            u = float(np.dot(offset, surface.u_axis))
            v = float(np.dot(offset, surface.v_axis))
            px = x + (u - min_u) / du * tw
            py = y + (1 - (v - min_v) / dv) * th
            record.update(tile_id=tile_id, atlas_uv=[px / width, 1 - py / height])
        result.append(record)
    return result
