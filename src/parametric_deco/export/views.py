"""Reproducible orthographic inspection images, with no display/GPU dependency."""

from pathlib import Path
import math

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from ..cad import mesh_for
from ..validation import instance_bounds
from .explode import explode_offsets

SIZE = (1100, 900)
BACKGROUND = (18, 21, 27)
SUPERSAMPLE = 2
EXPLODE_MM = 150
# Raking light from the upper left, in front of the artwork: shadow length shows height.
LIGHT = np.array((-0.42, 0.55, 0.72)) / np.linalg.norm((-0.42, 0.55, 0.72))
# Views from below see faces that light never reaches; they are lit from their own side.
LOW_LIGHT = np.array((-0.45, -0.50, 0.74)) / np.linalg.norm((-0.45, -0.50, 0.74))
SHADOW_PIXELS = 1400
COLORS = {
    "led-strip": (240, 210, 60),
    "led-tie": (210, 213, 216),
    "led-cable": (70, 80, 90),
    "led-tray": (80, 145, 160),
    "led-pad": (70, 120, 145),
    "led-jaw": (80, 145, 160),
    "led-input": (80, 145, 160),
    "led-rail": (80, 145, 160),
    "rib": (224, 178, 118),
    "spine": (176, 122, 70),
    "closure": (201, 155, 98),
    "armour": (211, 166, 109),
    "cap": (221, 177, 119),
    "register": (151, 108, 64),
    "blade": (228, 186, 124),
    "retainer": (190, 96, 62),
    "spacer": (163, 116, 70),
    "part": (200, 150, 95),
    "mounting-hardware": (138, 172, 192),
    "backplate": (74, 64, 53),
}
SECTION = {role: tuple(min(255, int(c * 1.12)) for c in color) for role, color in COLORS.items()}


def _fragments(xy, depth, width, height, limit):
    """Pixel centres covered by many triangles at once: (flat index, depth, triangle).

    Fragments come in triangle order. Each row runs between the long edge, from lowest to
    highest corner, and whichever short edge is at that height.
    """
    order = np.argsort(xy[:, :, 1], axis=1, kind="stable")
    each = np.arange(len(xy))
    (x0, y0), (x1, y1), (x2, y2) = (xy[each, order[:, k]].T for k in range(3))
    area = (x1 - x0) * (y2 - y0) - (y1 - y0) * (x2 - x0)
    low = np.maximum(np.ceil(y0 - 0.5 - 1e-9), 0).astype(np.int64)
    high = np.minimum(np.floor(y2 - 0.5 + 1e-9), height - 1).astype(np.int64)
    rows = np.where(np.abs(area) < 1e-12, 0, np.maximum(high - low + 1, 0))
    tri = np.repeat(each, rows)
    empty = np.empty(0, np.int64), np.empty(0), np.empty(0, np.int64)
    if not len(tri):
        return empty

    def slope(xa, ya, xb, yb):
        rise = yb - ya
        return np.where(rise > 1e-12, (xb - xa) / np.maximum(rise, 1e-12), 0)

    long, first, second = slope(x0, y0, x2, y2), slope(x0, y0, x1, y1), slope(x1, y1, x2, y2)
    y = low[tri] + np.arange(len(tri)) - np.repeat(np.cumsum(rows) - rows, rows)
    centre = np.clip(y + 0.5, y0[tri], y2[tri])
    side_a = x0[tri] + long[tri] * (centre - y0[tri])
    middle = y1[tri]
    side_b = np.where(centre < middle, x0[tri] + first[tri] * (centre - y0[tri]),
                      x1[tri] + second[tri] * (centre - middle))
    left = np.maximum(np.ceil(np.minimum(side_a, side_b) - 0.5 - 1e-9), 0).astype(np.int64)
    right = np.minimum(np.floor(np.maximum(side_a, side_b) - 0.5 + 1e-9), width - 1).astype(np.int64)
    count = np.maximum(right - left + 1, 0)
    used = count > 0
    if not used.any():
        return empty
    tri, y, left, count = tri[used], y[used], left[used], count[used]
    # Plane equation; clamping keeps nearly edge-on faces inside their own depth range.
    a, b, c = xy[:, 0], xy[:, 1], xy[:, 2]
    turn = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    turn = np.where(turn == 0, 1, turn)
    d1, d2 = depth[:, 1] - depth[:, 0], depth[:, 2] - depth[:, 0]
    dx = (d1 * (c[:, 1] - a[:, 1]) - d2 * (b[:, 1] - a[:, 1])) / turn
    dy = (d2 * (b[:, 0] - a[:, 0]) - d1 * (c[:, 0] - a[:, 0])) / turn
    base = depth[tri, 0] + dy[tri] * (y + 0.5 - a[tri, 1]) + dx[tri] * (left + 0.5 - a[tri, 0])
    step = np.arange(int(count.sum())) - np.repeat(np.cumsum(count) - count, count)
    z = np.repeat(base, count) + np.repeat(dx[tri], count) * step
    np.clip(z, np.repeat(depth.min(axis=1)[tri], count), np.repeat(depth.max(axis=1)[tri], count),
            out=z)
    index = np.repeat(y * width + left, count) + step
    tri = np.repeat(tri, count)
    if limit is not None:
        keep = z <= limit
        return index[keep], z[keep], tri[keep]
    return index, z, tri


def rasterize(size, xy, depth, limit=None):
    """Exact per-pixel visibility: (nearest triangle or -1, its depth); larger is nearer.

    Sorting whole faces by average depth fails when their footprints overlap: a face may
    be in front at one end and behind at the other. ``limit`` clips everything nearer.
    """
    width, height = size
    nearest = np.full(width * height, -1, dtype=np.int64)
    buffer = np.full(width * height, -np.inf)
    for start in range(0, len(xy), 20000):
        part = slice(start, start + 20000)
        index, z, tri = _fragments(xy[part], depth[part], width, height, limit)
        closer = z > buffer[index]
        index, z, tri = index[closer], z[closer], tri[closer]
        np.maximum.at(buffer, index, z)
        # Of equally near faces the last one wins, as fragments keep triangle order.
        front = z == buffer[index]
        nearest[index[front]] = tri[front] + start
    return nearest.reshape(height, width), buffer.reshape(height, width)


def rasterize_triangles(size, triangles):
    """Flat-coloured raster of ``(xy, depth, color)`` triangles."""
    triangles = list(triangles)
    width, height = size
    pixels = np.full((height, width, 3), BACKGROUND, dtype=np.uint8)
    if triangles:
        nearest, _ = rasterize(size, np.array([t[0] for t in triangles], dtype=float),
                               np.array([t[1] for t in triangles], dtype=float))
        colors = np.array([t[2] for t in triangles], dtype=np.uint8)
        pixels[nearest >= 0] = colors[nearest[nearest >= 0]]
    return pixels


def project_vertices(vertices, view):
    """Orthographic coordinates; front is XY, viewed from +Z toward the board.

    The third coordinate is depth toward the viewer: larger values render in front. In a
    true front view, changing Z alone must never move a point on the image.
    """
    if view == "front":
        return vertices[:, [0, 1, 2]]
    if view == "three-quarter":
        x, y, z = vertices.T
        yaw, pitch = -0.48, 0.30
        xx = math.cos(yaw) * x + math.sin(yaw) * z
        zz = -math.sin(yaw) * x + math.cos(yaw) * z
        return np.column_stack(
            (
                xx,
                math.cos(pitch) * y - math.sin(pitch) * zz,
                math.sin(pitch) * y + math.cos(pitch) * zz,
            )
        )
    if view in ("side", "joint-section"):
        return vertices[:, [0, 2, 1]] * np.array((1, 1, -1))
    co, si = math.cos(0.5), math.sin(0.5)
    x, y, z = vertices.T
    return np.column_stack(
        (co * x - si * y, 0.35 * (si * x + co * y) + 0.94 * z, 0.35 * z - 0.94 * (si * x + co * y))
    )


class _Scene:
    """World triangles of an assembly with per-face role, instance and normal."""

    def __init__(self, assembly, instances, offsets=None):
        faces, normals, owner, roles = [], [], [], []
        for number, i in enumerate(instances):
            mesh = mesh_for(assembly.definition_for(i))
            pose = np.asarray(i.transform, dtype=float)
            vertices = mesh.vertices @ pose[:3, :3].T + pose[:3, 3]
            if offsets:
                vertices = vertices + np.asarray(offsets[i.instance_id]) * EXPLODE_MM
            corners = vertices[mesh.faces]
            normal = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
            faces.append(corners)
            normals.append(normal / np.maximum(np.linalg.norm(normal, axis=1), 1e-12)[:, None])
            owner.append(np.full(len(corners), number))
            roles.append(np.tile(COLORS.get(i.role, COLORS["part"]), (len(corners), 1)))
        self.faces = np.concatenate(faces)
        self.normals = np.concatenate(normals)
        self.owner = np.concatenate(owner)
        self.colors = np.concatenate(roles).astype(float)
        self.shadows = {}

    def shadow_map(self, light):
        if tuple(light) not in self.shadows:
            right = np.cross((0, 1, 0), light)
            right /= np.linalg.norm(right)
            basis = np.stack((right, np.cross(light, right), light))
            points = self.faces @ basis.T
            facing = self.normals @ light > -1e-9
            low = points[..., :2].min(axis=(0, 1))
            scale = (SHADOW_PIXELS - 4) / max(np.ptp(points[..., :2], axis=(0, 1)).max(), 1e-9)
            _, buffer = rasterize((SHADOW_PIXELS, SHADOW_PIXELS),
                                  (points[facing][..., :2] - low) * scale + 2,
                                  points[facing][..., 2])
            self.shadows[tuple(light)] = basis, low, scale, buffer
        return self.shadows[tuple(light)]

    def lit(self, world, normals, light):
        """Fraction of light reaching each point, softened over a 3 x 3 texel tent."""
        basis, low, scale, buffer = self.shadow_map(light)
        # Leave the surface along its normal so a face never shadows itself.
        points = (world + normals * 1.2) @ basis.T
        texel = np.floor((points[:, :2] - low) * scale + 2).astype(int)
        total = np.zeros(len(points), dtype=np.int8)
        height = points[:, 2] + 1.5 / scale + 0.4
        columns = [np.clip(texel[:, 0] + n, 0, SHADOW_PIXELS - 1) for n in (-1, 0, 1)]
        flat = buffer.ravel()
        for n in (-1, 0, 1):
            row = np.clip(texel[:, 1] + n, 0, SHADOW_PIXELS - 1) * SHADOW_PIXELS
            for column in columns:
                total += height >= flat[row + column]
        return total / 9


def _render(scene, project, frame=None, clip=None, section_colors=None):
    """Shaded, shadowed and outlined RGB image. ``project`` is a linear world-to-view map.

    ``clip`` removes everything nearer than that view depth; closed solids that are cut
    open there show their back faces, which are painted as solid section material.
    """
    basis = project(np.eye(3))  # Rows: view coordinates of each world axis.
    view = scene.faces @ basis
    points = view[..., :2] if frame is None else frame
    low, high = points.reshape(-1, 2).min(axis=0), points.reshape(-1, 2).max(axis=0)
    extent, centre = np.maximum(high - low, 1), (low + high) / 2
    scale = min(980 / extent[0], 710 / extent[1])
    ss = SUPERSAMPLE
    size = (SIZE[0] * ss, SIZE[1] * ss)
    pixels = ((view[..., :2] - centre) * scale * (1, -1) + (550, 465)) * ss
    if clip is None:
        # Parts are closed solids: a face that looks away is always behind another one.
        shown = np.flatnonzero(scene.normals @ basis[:, 2] > -1e-9)
        nearest, depth = rasterize(size, pixels[shown], view[shown][..., 2])
        nearest[nearest >= 0] = shown[nearest[nearest >= 0]]
    else:
        nearest, depth = rasterize(size, pixels, view[..., 2], clip)
    image = np.empty((size[1], size[0], 3))
    image[:] = BACKGROUND
    hit = nearest >= 0
    tri = nearest[hit]
    rows, columns = np.nonzero(hit)
    flat = np.column_stack((((columns + 0.5) / ss - 550) / scale + centre[0],
                            -((rows + 0.5) / ss - 465) / scale + centre[1], depth[hit]))
    toward = basis[:, 2]
    # Everything that is constant over a face is worked out per face, then looked up.
    facing = scene.normals @ toward
    normals = np.where(facing[:, None] < 0, -scene.normals, scene.normals)
    cut = facing[tri] < -1e-6 if clip is not None else np.zeros(len(tri), dtype=bool)
    if clip is None:
        source = LOW_LIGHT if toward[1] < -0.1 else LIGHT
        lambert = np.clip(normals @ source, 0, 1)
        light = lambert[tri]
        reached = np.flatnonzero(light > 0)
        light[reached] *= scene.lit(flat[reached] @ np.linalg.inv(basis), normals[tri[reached]],
                                    source)
        shade = 0.62 * light + (0.42 + 0.06 * np.clip(normals @ toward, 0, 1))[tri]
        colors = scene.colors[tri]
    else:
        shade = np.where(cut, 1.0, 0.36)
        colors = scene.colors[tri]
        if section_colors is not None:
            colors = np.where(cut[:, None], section_colors[tri], colors)
    image[hit] = np.clip(colors * shade[:, None], 0, 255)
    # Dark outlines wherever the visible part, or its face class, changes.
    face = np.abs(scene.normals[:, 2]) > 0.5
    key = np.full(nearest.shape, -1, dtype=np.int64)
    key[hit] = scene.owner[tri] * 4 + np.where(cut, 2, face[tri])
    near = np.where(hit, depth, -1e9)
    for axis in (0, 1):
        here = (slice(None, -1), slice(None)) if axis == 0 else (slice(None), slice(None, -1))
        there = (slice(1, None), slice(None)) if axis == 0 else (slice(None), slice(1, None))
        edge = key[here] != key[there]
        # Draw on the nearer side so a contour belongs to the part in front.
        first = near[here] >= near[there]
        for part, side in ((here, edge & first), (there, edge & ~first)):
            target = image[part]
            target[side] *= 0.45
    small = image.reshape(SIZE[1], ss, SIZE[0], ss, 3).mean(axis=(1, 3))
    return Image.fromarray(np.rint(small).astype(np.uint8)), scale


def _annotate(image, label, note, scale=None):
    draw = ImageDraw.Draw(image)
    draw.text((36, 24), "PARAMETRIC DECO / " + label, font=ImageFont.load_default(size=22),
              fill="#ece1cd", stroke_width=4, stroke_fill=BACKGROUND)
    draw.text((36, 852), note, font=ImageFont.load_default(size=16), fill="#a7acb5",
              stroke_width=4, stroke_fill=BACKGROUND)
    if scale:
        length = 100 * scale
        draw.line((1064 - length, 858, 1064, 858), fill="#ece1cd", width=2)
        for x in (1064 - length, 1064):
            draw.line((x, 852, x, 864), fill="#ece1cd", width=2)
        draw.text((1064 - length / 2, 848), "100 mm", font=ImageFont.load_default(size=16),
                  fill="#ece1cd", anchor="ms")


NOTES = {
    "front": "Seen from the projector. Light from the upper left; longer shadows mean higher layers.",
    "three-quarter": "Nominal geometry with every M6 clamp, tube and washer at real size.",
    "oblique": "Nominal geometry with every M6 clamp, tube and washer at real size.",
    "side": "Seen from below the artwork, wall at the bottom.",
    "exploded": "Layers separate in stacking order; bolts stay in the board as reference axes.",
}


def render_views(assembly, out_dir, views=None):
    from ..lighting import preview_assembly

    assembly = preview_assembly(assembly)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    if views is None:
        views = ("front", "three-quarter", "oblique", "side", "exploded", "joint-section")
    placed = _Scene(assembly, assembly.instances) if assembly.instances else None
    for view in views:
        if placed is None:
            image = Image.new("RGB", SIZE, BACKGROUND)
            _annotate(image, view.upper(), "No surfaces for " + view)
            image.save(out / f"{view}.png")
            continue
        if view == "joint-section":
            image = _joint_section(assembly)
        else:
            scene = (_Scene(assembly, assembly.instances, explode_offsets(assembly))
                     if view == "exploded" else placed)
            image, scale = _render(scene, lambda v, view=view: project_vertices(v, view))
            label = "FRONT (XY / +Z TOWARD VIEWER)" if view == "front" else view.upper()
            _annotate(image, label, NOTES[view], scale if view in ("front", "side") else None)
        image.save(out / f"{view}.png")
    if "joint-section" in views and any(
            m.get("blade_joints") for m in (assembly.composition or {}).get("modules", ())):
        render_blade_section(assembly, out)


def _section(assembly, instances, project, depth, frame_ids=None, pad=1.0):
    """Cut solids at one view depth and look at the cut from the viewer's side."""
    scene = _Scene(assembly, instances)
    colors = np.concatenate([
        np.tile(SECTION.get(i.role, SECTION["part"]),
                (len(mesh_for(assembly.definition_for(i)).faces), 1)) for i in instances])
    frame = None
    if frame_ids is not None:
        chosen = np.isin(scene.owner, [n for n, i in enumerate(instances)
                                       if i.instance_id in frame_ids])
        points = (scene.faces[chosen] @ project(np.eye(3)))[..., :2].reshape(-1, 2)
        low, high = points.min(axis=0), points.max(axis=0)
        frame = np.array((low - (high - low) * (pad - 1) / 2, high + (high - low) * (pad - 1) / 2))
    return _render(scene, project, frame, depth, colors)


def _joint_section(assembly):
    """XZ cut through a real clamp axis, or through a rib-study spine / radial rib."""
    composition = assembly.composition or {}
    family = composition.get("family")
    creature = family == "creature-organism-v3"
    stations = (composition.get("end_supports") or {}).get("stations", [])
    wooden = [i for i in assembly.instances if i.role not in ("backplate", "mounting-hardware")
              and not i.role.startswith("led-")] or list(assembly.instances)
    modules = sorted({i.module_id for i in wooden})
    module = "head" if creature else modules[0]
    own = [i for i in wooden if i.module_id == module]
    note = "Cut through one clamp: bolt, tubes, clamped plates and board."
    upright = next((i for i in own if i.role == "spine" and abs(i.transform[2][2]) < 0.5), None)
    if upright is not None:
        note = "Cut through one spine: rib notches at the common datum and closure contact."
    elif family == "radial-weave-v1":
        upright = next(i for i in own if i.role == "rib" and i.station_id == "s4")
        note = "Cut through the central radial rib: spine notches and capture tongue."
    if upright is not None:
        # Look square onto the real joint plane, whatever the module's rotation.
        pose = np.asarray(upright.transform)
        basis = np.stack((pose[:3, 0], pose[:3, 1], pose[:3, 2]), axis=1)
        middle = pose[:3, 3] + basis[:, 2] * assembly.definition_for(upright).thickness_mm / 2
    else:
        basis = project_vertices(np.eye(3), "joint-section")
        middle = np.array((0, next((s["xy"][1] for s in stations if s["module_id"] == module),
                                   instance_bounds(assembly.definition_for(own[0]),
                                                   own[0].transform)[:, 1].mean()), 0))
    related = {module, "backing", *(m for s in stations if s["module_id"] == module
                                     for m in s.get("shared_modules", ()))}
    shown = [i for i in assembly.instances if i.module_id in related]
    # Frame the module, not the metre-wide board it stands on.
    image, scale = _section(assembly, shown, lambda v: v @ basis,
                            float(middle @ basis[:, 2]) + 1e-4, {i.instance_id for i in own}, pad=1.12)
    _annotate(image, "JOINT SECTION", note, scale if 100 * scale < 500 else None)
    return image


def render_blade_section(assembly, out):
    """Local section through one fin, its cap slot and the wedge that draws it tight."""
    module = next(m for m in assembly.composition["modules"] if m.get("blade_joints"))
    joint = module["blade_joints"][0]
    by_id = {i.instance_id: i for i in assembly.instances}
    pose = np.asarray(by_id[joint["blade_id"]].transform)
    names = [joint["blade_id"], joint["retainer_id"], module["cap_id"], module["plate_ids"][-2]]
    shown = [by_id[name] for name in names]
    # Look along the rib width at a plane through its middle: the wedge taper is visible.
    right, up, toward = -pose[:3, 2], pose[:3, 1], pose[:3, 0]
    basis = np.stack((right, up, toward), axis=1)
    depth = float(pose[:3, 3] @ toward)
    cap = module["cap_z_mm"]
    x = float((pose[:3, 3] + pose[:3, 2] * assembly.definition_for(shown[0]).thickness_mm / 2) @ right)
    scene = _Scene(assembly, shown)
    colors = np.concatenate([
        np.tile(SECTION.get(i.role, SECTION["part"]),
                (len(mesh_for(assembly.definition_for(i)).faces), 1)) for i in shown])
    frame = np.array(((x - 34, cap - 26), (x + 34, cap + 24)))
    image, _ = _render(scene, lambda v: v @ basis, frame, depth, colors)
    note = ("Tapered wedge bears on the cap underside and pulls the rib shoulder down."
            if joint.get("seat") else "Horizontal key passes through the rib tab below the cap.")
    _annotate(image, "RIB AND WEDGE SECTION", note)
    image.save(out / "rib-joint.png")
