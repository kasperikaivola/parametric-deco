"""The artwork as the projector sees it, corrected for the depth of every layer.

The surface atlas needs one Arena slice per face. This map instead stores the same
surface data on the board plane, looked up along the real projector rays, so a single
corner-pinned slice aligned to the board outline lands on every layer at once.
"""

import math

import numpy as np
from PIL import Image, ImageDraw, ImageFont
import trimesh
from shapely.geometry import Polygon

from ..cad import mesh_for
from ..validation import instance_bounds

DATA = ("localData", "worldData", "worldFineData", "idData", "edgeData", "partData")


def projector_plane(assembly):
    """Front plane and bounding rectangle of the board (or of the parts without one)."""
    board = [i for i in assembly.instances if i.role == "backplate"]
    bounds = [instance_bounds(assembly.definition_for(i), i.transform)
              for i in (board or assembly.instances)]
    low = np.min([b[0] for b in bounds], axis=0)
    high = np.max([b[1] for b in bounds], axis=0)
    return float(high[2] if board else low[2]), low[:2], high[:2]


def generate_projector_map(assembly, atlas, projector_mm, max_pixels):
    """Images keyed like the atlas inputs, plus the mapping record for the operator."""
    from ..export.views import COLORS, rasterize

    source = np.asarray(projector_mm, dtype=float)
    plane, low, high = projector_plane(assembly)
    top = max(instance_bounds(assembly.definition_for(i), i.transform)[1, 2]
              for i in assembly.instances)
    if source[2] <= top + 1:
        raise ValueError(f"projector must stand in front of the artwork (z > {top:g} mm)")

    def on_board(world):
        reach = (source[2] - plane) / (source[2] - world[:, 2])
        return source[:2] + (world[:, :2] - source[:2]) * reach[:, None], reach

    # Raised layers near the rim land outside the board's own rectangle; keep them whole.
    board = low.copy(), high.copy()
    for i in assembly.instances:
        box = instance_bounds(assembly.definition_for(i), i.transform)
        corners = np.array([(x, y, z) for x in box[:, 0] for y in box[:, 1] for z in box[:, 2]])
        spots, _ = on_board(corners)
        low, high = np.minimum(low, spots.min(axis=0)), np.maximum(high, spots.max(axis=0))
    size_mm = high - low
    scale = max_pixels / max(size_mm)
    width, height = (max(16, int(round(n * scale))) for n in size_mm)

    def project(world):
        xy, reach = on_board(world)
        pixels = (xy - low) * (width, height) / size_mm
        # 1/distance is linear on screen, so it orders rays and corrects perspective.
        return np.column_stack((pixels[:, 0], height - pixels[:, 1])), reach

    faces, depth, uv, tiles, tones, places = [], [], [], [], [], []
    front_tone = {}
    tile_of = {(t["instance_id"], t["surface_id"]): t for t in atlas.manifest["tiles"]}
    for i in assembly.instances:
        part = assembly.definition_for(i)
        pose = np.asarray(i.transform)
        mesh = mesh_for(part)
        # Every solid blocks light, including bolts; only atlas faces carry content.
        world = (mesh.vertices @ pose[:3, :3].T + pose[:3, 3])[mesh.faces].reshape(-1, 3)
        xy, reach = project(world)
        faces.append(xy.reshape(-1, 3, 2))
        depth.append(reach.reshape(-1, 3) - 1e-7)
        uv.append(np.zeros((len(mesh.faces), 3, 2)))
        places.append(world.reshape(-1, 3, 3))
        tiles.append(np.full(len(mesh.faces), -1))
        front = np.abs(mesh.face_normals @ pose[:3, 2]) > 0.9
        cue = 0.72 + 0.28 * (world.reshape(-1, 3, 3)[..., 2].mean(axis=1) - plane) / (top - plane)
        shade = np.clip(cue, 0.6, 1) * np.where(front, 1.0, 0.6)
        tones.append(np.outer(shade, COLORS.get(i.role, COLORS["rib"])))
        front_tone[i.instance_id] = tones[-1][front].max(axis=0) if front.any() else tones[-1][0]
    records = list(tile_of.values())
    lookup = {i.instance_id: np.asarray(i.transform) for i in assembly.instances}
    for number, tile in enumerate(records):
        face = tile["face"]
        vertices, triangles = trimesh.creation.triangulate_polygon(
            Polygon(face["outer"], face["holes"]), engine="earcut")
        local2 = np.asarray(vertices)[np.asarray(triangles).ravel()]
        pose = lookup[tile["instance_id"]]
        normal = pose[:3, :3] @ np.cross(face["u_axis"], face["v_axis"])
        local = (np.asarray(face["origin"]) + local2[:, :1] * face["u_axis"]
                 + local2[:, 1:] * face["v_axis"])
        world = local @ pose[:3, :3].T + pose[:3, 3]
        if np.dot(normal, source - world.mean(axis=0)) <= 0:
            continue
        xy, reach = project(world)
        a, b, c, d = tile["local_bounds"]
        faces.append(xy.reshape(-1, 3, 2))
        depth.append(reach.reshape(-1, 3))
        uv.append(((local2 - (a, b)) / (c - a, d - b)).reshape(-1, 3, 2))
        tiles.append(np.full(len(triangles), number))
        places.append(world.reshape(-1, 3, 3))
        tones.append(np.tile(front_tone[tile["instance_id"]], (len(triangles), 1)))
    faces, depth = np.concatenate(faces), np.concatenate(depth)
    uv, tiles = np.concatenate(uv), np.concatenate(tiles)
    nearest, _ = rasterize((width, height), faces, depth)
    rows, columns = np.nonzero(nearest >= 0)
    hit = nearest[rows, columns]
    keep = tiles[hit] >= 0
    rows, columns, hit = rows[keep], columns[keep], hit[keep]
    corner, w = faces[hit], depth[hit]
    point = np.column_stack((columns + 0.5, rows + 0.5))
    e1, e2, e0 = corner[:, 1] - corner[:, 0], corner[:, 2] - corner[:, 0], point - corner[:, 0]
    area = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]
    s = (e0[:, 0] * e2[:, 1] - e0[:, 1] * e2[:, 0]) / area
    t = (e1[:, 0] * e0[:, 1] - e1[:, 1] * e0[:, 0]) / area
    weights = np.clip(np.column_stack((1 - s - t, s, t)), 0, 1) * w
    weights /= weights.sum(axis=1, keepdims=True)
    unit = np.clip((uv[hit] * weights[..., None]).sum(axis=1), 0, 1)
    rects = np.array([t["pixel_rect"] for t in records])[tiles[hit]]
    x = rects[:, 0] + np.minimum((unit[:, 0] * rects[:, 2]).astype(int), rects[:, 2] - 1)
    y = rects[:, 1] + np.minimum(((1 - unit[:, 1]) * rects[:, 3]).astype(int), rects[:, 3] - 1)
    # Contour pixels can fall on a texel just outside the face; take its nearest inner one.
    valid = np.asarray(atlas.textures["localData"])[..., 3] > 0
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1),
                   (2, 0), (-2, 0), (0, 2), (0, -2)):
        lost = np.flatnonzero(~valid[y, x])
        nx = np.clip(x[lost] + dx, rects[lost, 0], rects[lost, 0] + rects[lost, 2] - 1)
        ny = np.clip(y[lost] + dy, rects[lost, 1], rects[lost, 1] + rects[lost, 3] - 1)
        found = valid[ny, nx]
        x[lost[found]], y[lost[found]] = nx[found], ny[found]
    # Positions come from the geometry, not from atlas texels, so patterns stay crisp.
    low_mm, high_mm = np.asarray(atlas.manifest["world_bounds_mm"])
    position = (np.concatenate(places)[hit] * weights[..., None]).sum(axis=1)
    code = np.clip((position - low_mm) / np.maximum(high_mm - low_mm, 1e-9), 0, 1) * 255
    exact = {"worldData": np.rint(code), "worldFineData": np.rint((code - np.rint(code) + 0.5) * 255)}
    images = {}
    for name in DATA:
        data = np.zeros((height, width, 4), dtype=np.uint8)
        data[rows, columns] = np.asarray(atlas.textures[name])[y, x]
        if name in exact:
            shown = valid[y, x]
            data[rows[shown], columns[shown], :3] = exact[name][shown]
        images[name] = Image.fromarray(data)
    tones = np.concatenate(tones)
    wood = np.zeros((height, width, 3))
    wood[nearest >= 0] = tones[nearest[nearest >= 0]]
    images["artworkImage"] = _artwork(wood, images["idData"])
    images["calibrationImage"] = _alignment(images["idData"], nearest >= 0)
    record = {
        "schema_version": 1,
        "content_space": "board_plane_seen_from_projector",
        "projector_mm": source.tolist(),
        "dimensions": [width, height],
        "board_plane_z_mm": plane,
        "corners_mm": {"top_left": [float(low[0]), float(high[1])],
                       "top_right": high.tolist(), "bottom_left": low.tolist(),
                       "bottom_right": [float(high[0]), float(low[1])]},
        "board_rectangle_px": [
            round(float((board[0][0] - low[0]) * scale), 2),
            round(float((high[1] - board[1][1]) * scale), 2),
            round(float((board[1][0] - low[0]) * scale), 2),
            round(float((high[1] - board[0][1]) * scale), 2)],
        "mapping": "one slice: corner-pin until the calibration contours sit on the board outline",
        "largest_layer_shift_mm": round(_largest_shift(assembly, source, plane), 2),
        "inputs": {name: f"projector/{file}" for name, file in
                   atlas.manifest["inputs"].items() if name in images},
    }
    return images, record


def _largest_shift(assembly, source, plane):
    """How far flat mapping onto the board would miss the outermost raised edge."""
    worst = 0.0
    for i in assembly.instances:
        if i.role in ("backplate", "mounting-hardware"):
            continue
        low, high = instance_bounds(assembly.definition_for(i), i.transform)
        radius = math.hypot(*np.maximum(np.abs(low[:2] - source[:2]), np.abs(high[:2] - source[:2])))
        worst = max(worst, radius * (high[2] - plane) / (source[2] - high[2]))
    return worst


def _artwork(wood, ids):
    """The unlit plywood from the lens, for mock-ups of the content on the real parts."""
    data = np.asarray(ids).astype(np.int64)
    key = data[..., 0] * 65536 + data[..., 1] * 256 + data[..., 2]
    line = np.zeros(key.shape, dtype=bool)
    line[1:] |= key[1:] != key[:-1]
    line[:, 1:] |= key[:, 1:] != key[:, :-1]
    wood = np.where(line[..., None], wood * 0.45, wood)
    return Image.fromarray(np.clip(wood, 0, 255).astype(np.uint8))


def _alignment(ids, solid):
    """White contours of everything visible, a frame and a centre cross to align by."""
    data = np.asarray(ids).astype(np.int64)
    key = data[..., 0] * 65536 + data[..., 1] * 256 + data[..., 2] + solid
    edge = np.zeros(key.shape, dtype=bool)
    edge[:-1] |= key[:-1] != key[1:]
    edge[:, :-1] |= key[:, :-1] != key[:, 1:]
    thick = edge.copy()
    thick[1:] |= edge[:-1]
    thick[:, 1:] |= edge[:, :-1]
    image = np.zeros((*key.shape, 4), dtype=np.uint8)
    image[..., 3] = 255
    image[thick] = 255
    result = Image.fromarray(image)
    draw = ImageDraw.Draw(result)
    width, height = result.size
    draw.rectangle((0, 0, width - 1, height - 1), outline=(255, 90, 60, 255), width=2)
    draw.line((width / 2 - 20, height / 2, width / 2 + 20, height / 2), fill=(90, 255, 120, 255))
    draw.line((width / 2, height / 2 - 20, width / 2, height / 2 + 20), fill=(90, 255, 120, 255))
    draw.text((8, 6), "TOP LEFT", font=ImageFont.load_default(size=max(12, height // 50)),
              fill=(255, 200, 90, 255))
    return result
