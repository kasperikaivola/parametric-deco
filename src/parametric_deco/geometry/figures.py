"""Plate figures: a lotus mandala and a moth, drawn in millimetres on the common grid.

Both styles return ordinary clamped plates. Openings are cut only where no clamp needs
bearing: every plate reserves solid bosses at real board bores before it is pierced.
"""

from functools import lru_cache
import math

import numpy as np
from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import nearest_points, unary_union

from .organism import Lobe, ribbon

RIB_MM = 11.0  # Finished width of veins and ribs; the cut check requires 10.
RIM_MM = 12.0
BOSS_MM = 15.0
WINDOW_MM2 = 350.0
BRIDGE_MM = 10.4  # Least wood between two openings, or an opening and the outline.


def _smooth(points, closed=True, samples=16):
    from .creature_profiles import smooth
    return smooth(points, closed, samples)


def _pieces(shape):
    return [g for g in getattr(shape, "geoms", (shape,))
            if g.geom_type == "Polygon" and not g.is_empty]


def _round(shape, radius):
    """Round inner and outer corners: no needle points, no stress-raising notches."""
    return (shape.buffer(-radius, quad_segs=8).buffer(2 * radius, quad_segs=8)
            .buffer(-radius, quad_segs=8))


def _windows(area, ribs, bosses, radius=5.0):
    """Openings between ribs, rounded, without slivers and clear of clamp bosses."""
    opened = area.difference(ribs).difference(bosses)
    opened = opened.buffer(-radius, quad_segs=8).buffer(radius, quad_segs=8)
    return unary_union([g for g in _pieces(opened) if g.area >= WINDOW_MM2])


def _pierce(outline, openings):
    """Cut openings one by one, trimming any that would leave a thin bridge.

    An opening that would split the plate, or has nothing left after trimming, stays closed.
    """
    plate, cut = outline, []
    for opening in sorted(_pieces(openings), key=lambda g: (-round(g.area, 3), g.centroid.x, g.centroid.y)):
        keep = [LineString(outline.exterior.coords), *cut]
        for other in keep:
            if opening.distance(other) < BRIDGE_MM:
                opening = opening.difference(other.buffer(BRIDGE_MM + 0.05, quad_segs=6))
        opening = unary_union([g for g in _pieces(opening.buffer(-3, quad_segs=6).buffer(3, quad_segs=6))
                               if g.area >= WINDOW_MM2])
        for part in _pieces(opening):
            trial = plate.difference(part)
            if trial.geom_type == "Polygon":
                plate = trial
                cut.append(part)
    return plate


def _nodes(c):
    from .backplate import mounting_holes
    return np.array([(h.x_mm, h.y_mm) for h in mounting_holes(c)])


def _open_nodes(c, plates):
    """Board bores no clamp would find blocked by two touching neighbours on one level."""
    nodes = [Point(n) for n in _nodes(c)]
    for z in {z for _, z in plates}:
        level = [outline for outline, height in plates if height == z]
        nodes = [n for n in nodes if sum(shape.distance(n) < 11.5 for shape in level) < 2]
    return nodes


def _end_nodes(nodes, outline, path, end, inset):
    """Bores inside ``outline`` by ``inset`` that lie in the first or last part of its path."""
    line, solid = LineString(path), outline.buffer(-inset)
    inside = [n for n in nodes if solid.covers(n) and line.distance(n) <= 58]
    return [n for n in inside if (line.project(n, normalized=True) <= 0.29 if end == 0
                                  else line.project(n, normalized=True) >= 0.71)]


def _clamp_nodes(nodes, plates):
    """Two board bores per plate, near the ends of its path and well inside its outline.

    Small plates choose first. Larger plates below then avoid bores hidden under them,
    unless they can share a bore that already carries the small plate.
    """
    chosen, placed = {}, []
    for name, outline, path, z in sorted(plates, key=lambda row: row[1].area):
        line = LineString(path)
        taken = {n for row in chosen.values() for n in row}
        picks = []
        for end, goal in enumerate((0.10, 0.90)):
            options = []
            # With no bore well inside, a rounded ear grows around the nearest one.
            for node in next(filter(None, (_end_nodes(nodes, outline, path, end, inset)
                                           for inset in (BOSS_MM, 11, 4, -6, -16, -28))), ()):
                fraction = line.project(node, normalized=True)
                key = (node.x, node.y)
                shared = key in taken
                hidden = not shared and any(
                    zo > z and other.buffer(BOSS_MM).covers(node) for other, zo in placed)
                partial = any(zo > z and other.buffer(BOSS_MM).covers(node)
                              and not other.buffer(-BOSS_MM).covers(node) for other, zo in placed)
                options.append((hidden or partial, abs(fraction - goal) - (0.08 if shared else 0),
                                line.distance(node), *key))
            if options:
                picks.append(min(options)[-2:])
        chosen[name] = tuple(dict.fromkeys(picks))
        placed.append((outline, z))
    return chosen


def _eared(outline, points, neighbours=Polygon()):
    """Blend a round ear into the outline where a clamp bore sits at or beyond its edge."""
    ears = [Point(q) for q in points if not outline.buffer(-13).covers(Point(q))]
    if not ears:
        return outline
    parts = [outline]
    for ear in ears:
        nearest = nearest_points(outline.buffer(-12), ear)[0]
        parts.append(LineString([nearest, ear]).buffer(BOSS_MM) if nearest.distance(ear) > 0.01
                     else ear.buffer(BOSS_MM))
    grown = unary_union(parts).buffer(9).buffer(-9)
    grown = grown.difference(neighbours.buffer(2.5)).union(outline)
    return max(_pieces(grown), key=lambda g: g.area)


def _boss_disks(points):
    return unary_union([Point(q).buffer(BOSS_MM, quad_segs=12) for q in points]) if points else Polygon()


def _tie(bosses, frame):
    """Spokes from bosses that would float inside an opening to the nearest rib or rim."""
    parts = [bosses]
    for boss in _pieces(bosses):
        if boss.distance(frame) > -1 and not boss.buffer(-4).intersects(frame):
            a, b = nearest_points(boss.centroid, frame)
            parts.append(LineString([a, b]).buffer(RIB_MM / 2 + 1, cap_style="square"))
    return unary_union(parts)


def _relief(c):
    base = c.mounting.rear_clearance_mm + c.material.measured_mm
    return base, c.envelope.depth_mm - base - c.material.measured_mm - 14


def _levels(c, count, low, high):
    """Whole-millimetre layer heights with room for a nut between neighbouring layers."""
    base, usable = _relief(c)
    first, last = round(usable * low), round(usable * high)
    if count == 1:
        return [base + last]
    gap = (last - first) / (count - 1)
    need = c.material.measured_mm + 9
    if gap < need:
        raise ValueError(f"{count} layers need {need:g} mm each; increase envelope.depth_mm "
                         "or use fewer layers")
    return [float(base + round(first + gap * n)) for n in range(count)]


# ---------------------------------------------------------------- mandala

def _petal(length, width, point, twist, root, samples=72):
    """Petal on +X from ``root``: outline, centreline and half widths along it."""
    u = np.linspace(0, 1, samples)
    # A rounder shoulder for blunt petals, a long ogee for pointed ones.
    peak = 0.42 + 0.10 * (1 - point)
    warped = np.where(u < peak, 0.5 * u / peak, 0.5 + 0.5 * (u - peak) / (1 - peak))
    half = width / 2 * np.sin(math.pi * warped) ** (0.75 + 0.75 * point)
    base = width * 0.16
    half = np.maximum(half, base * (1 - u / 0.35)) + 8.0
    sweep = length * 0.55 * twist
    x = root + u * length
    centre = np.column_stack((x, sweep * (u ** 1.8)))
    tangent = np.gradient(centre, axis=0)
    normal = np.column_stack((-tangent[:, 1], tangent[:, 0]))
    normal /= np.linalg.norm(normal, axis=1)[:, None]
    left, right = centre + normal * half[:, None], centre - normal * half[:, None]
    shape = Polygon(np.vstack((left, right[::-1]))).buffer(0)
    outline = _round(shape.union(Point(centre[-1]).buffer(half[-1])), 7)
    return max(_pieces(outline), key=lambda g: g.area), centre, half


def _petal_ribs(centre, half, openwork):
    """Midrib and paired side veins, leaving leaf-shaped windows."""
    ribs = []
    if openwork >= 2:
        ribs.append(ribbon(centre, np.full(len(centre), RIB_MM / 2)))
    tangent = np.gradient(centre, axis=0)
    tangent /= np.linalg.norm(tangent, axis=1)[:, None]
    normal = np.column_stack((-tangent[:, 1], tangent[:, 0]))
    for k in range({0: 0, 1: 0, 2: 1, 3: 3}[openwork]):
        at = int(len(centre) * (0.24 + 0.17 * k)) if openwork == 3 else int(len(centre) * 0.4)
        for side in (-1, 1):
            start = centre[at]
            reach = half[at] * 1.25
            u = np.linspace(0, 1, 14)[:, None]
            vein = start + normal[at] * side * reach * u + tangent[at] * reach * 0.95 * u ** 1.4
            ribs.append(ribbon(vein, np.full(len(vein), RIB_MM / 2)))
    return unary_union(ribs) if ribs else Polygon()


def _ring(p, outer, inner, step, twist):
    """One petal on +X: as wide as its neighbours in the same ring allow."""
    middle = inner + 0.45 * (outer - inner)
    width = 2 * middle * math.sin(step / 2) * p.petal_width - 16
    for shrink in (1.0, 0.94, 0.88, 0.82, 0.76, 0.70, 0.64):
        outline, centre, half = _petal(outer - inner, width * shrink, p.pointedness, twist, inner)
        reach = np.linalg.norm(np.asarray(outline.exterior.coords), axis=1).max()
        fit = min(1.0, outer / reach)
        outline = affinity.scale(outline, fit, fit, origin=(0, 0))
        centre, half = centre * fit, half * fit
        if outline.distance(affinity.rotate(outline, math.degrees(step), origin=(0, 0))) >= 4:
            break
    return outline, centre, half


def mandala(c):
    """Rings of petals turned against each other around a pierced rosette."""
    p = c.parameters
    short = min(c.envelope.width_mm, c.envelope.height_mm)
    from .backplate import backplate_polygon
    limit = min(short / 2, backplate_polygon(c).exterior.distance(Point(0, 0))) - 3
    step = 2 * math.pi / p.petals
    per_sector = p.petals // 3
    levels = _levels(c, p.tiers + 1, 0.10, 0.95)
    if p.profile == "bowl":
        levels = levels[::-1]
    specs, around = [], []
    nodes = _open_nodes(c, ())
    for tier in range(p.tiers):
        share = tier / max(p.tiers - 1, 1)
        turn = (tier % 2) * step / 2 + math.radians(p.rotation_deg)
        twist = p.twist * (-1 if p.counter_twist and tier % 2 else 1)
        reach, best = limit * (1 - 0.42 * share), None
        # Board bores are 50 mm apart. A ring may shrink a little, or start further in,
        # until every petal has bores inside its own outline for both of its clamps.
        for tuck in (0, 0.03, -0.03, 0.06, -0.06):
            for size in (1.0, 0.97, 0.94, 0.91, 0.88) if tier == 0 else (1.0, 0.96, 1.04, 0.92, 1.08, 1.12, 0.88):
                spec = _ring(p, reach * size, limit * (0.30 - 0.15 * share + tuck), step, twist)
                ring = [(affinity.rotate(spec[0], math.degrees(turn + k * step), origin=(0, 0)),
                         levels[tier]) for k in range(p.petals)]
                nodes = _open_nodes(c, around + ring)
                missing = 0
                for index in range(per_sector):
                    angle = math.degrees(turn + index * step)
                    placed = affinity.rotate(spec[0], angle, origin=(0, 0))
                    path = affinity.rotate(LineString(spec[1]), angle, origin=(0, 0)).coords
                    missing += sum(not _end_nodes(nodes, placed, path, end, 13) for end in (0, 1))
                if best is None or missing < best[0]:
                    best = (missing, spec, ring)
                if not missing:
                    break
            if not best[0]:
                break
        specs.append((*best[1], turn, levels[tier]))
        around = around + best[2]
    nodes = _open_nodes(c, around)
    plates = []
    for tier, (outline, centre, half, turn, z) in enumerate(specs):
        for index in range(per_sector):
            angle = turn + index * step
            matrix = np.array(((math.cos(angle), -math.sin(angle)), (math.sin(angle), math.cos(angle))))
            placed = affinity.affine_transform(
                outline, [matrix[0, 0], matrix[0, 1], matrix[1, 0], matrix[1, 1], 0, 0])
            plates.append((f"tier{tier + 1}-{index}", placed, centre @ matrix.T, half, z, tier))
    core_radius = max(0.245 * limit, 84.0) * p.rosette
    lobes_n = p.petals
    theta = np.linspace(0, 2 * math.pi, lobes_n * 24, endpoint=False)
    wave = 0.5 + 0.5 * np.cos(lobes_n * (theta - math.radians(p.rotation_deg)))
    ring = core_radius * (0.80 + 0.20 * wave ** 1.5)
    core = Polygon(np.column_stack((ring * np.cos(theta), ring * np.sin(theta))))
    axis = np.column_stack((np.linspace(-62, 62, 25), np.zeros(25)))
    inner_nodes = [(n.x, n.y) for n in nodes if 45 <= math.hypot(n.x, n.y) <= core_radius - 22]
    # A threefold orbit of the innermost bores carries the rosette.
    hub = [min(inner_nodes, key=lambda n: (round(math.hypot(*n), 3),
               round(math.atan2(n[1], n[0]) % (2 * math.pi / 3), 6)))] if inner_nodes else []
    hub = [tuple(affinity.rotate(Point(q), 120 * k, origin=(0, 0)).coords[0])
           for q in hub for k in range(3)]
    chosen = _clamp_nodes(nodes, [(n, o, path, z) for n, o, path, _, z, _ in plates])
    marks = [q for row in chosen.values() for q in row]
    bosses = _boss_disks([tuple(affinity.rotate(Point(q), 120 * k, origin=(0, 0)).coords[0])
                          for q in marks for k in range(3)] + hub)
    result = []
    for name, outline, path, half, z, tier in plates:
        inside = outline.buffer(-RIM_MM)
        ribs = _petal_ribs(path, half, p.openwork)
        beside = unary_union([affinity.rotate(outline, side * math.degrees(step), origin=(0, 0))
                              for side in (-1, 1)])
        outline = _eared(outline, chosen[name], beside)
        local = bosses.intersection(outline)
        frame = outline.difference(inside).union(ribs)
        shape = (_pierce(outline, _windows(inside, ribs, _tie(local, frame)))
                 if p.openwork else outline)
        for sector in range(3):
            stem, index = name.rsplit("-", 1)
            number = int(index) + sector * per_sector
            turn = math.radians(120 * sector)
            spin = np.array(((math.cos(turn), -math.sin(turn)), (math.sin(turn), math.cos(turn))))
            result.append(Lobe(f"{stem}-{number}", affinity.rotate(shape, 120 * sector, origin=(0, 0)),
                               z, path @ spin.T, tier))
    # Rosette: a round eye, a ring of drops between the lobes and a rim. One third is drawn
    # and turned twice, so its finished edge repeats exactly.
    circle = np.linspace(0, 2 * math.pi, 96, endpoint=False)
    eye = Polygon(core_radius * 0.23 * np.column_stack((np.cos(circle), np.sin(circle))))
    drops = []
    for k in range(per_sector):
        r0, r1 = core_radius * 0.40, core_radius * 0.86
        wide = max(r1 * math.sin(step / 2) * 0.80 - RIB_MM / 2, 5)
        drop = Polygon(_smooth([(r0, 0), ((r0 + r1) / 2, wide * 0.62), (r1 - wide * 0.55, wide),
                                (r1, 0), (r1 - wide * 0.55, -wide), ((r0 + r1) / 2, -wide * 0.62)]))
        drop = affinity.rotate(drop, p.rotation_deg + 360 * k / lobes_n, origin=(0, 0))
        clear = _windows(drop.intersection(core.buffer(-RIB_MM)).difference(eye.buffer(BRIDGE_MM)),
                         Polygon(), bosses, 3)
        drops.extend(_pieces(clear))
    turned = [affinity.rotate(g, 120 * k, origin=(0, 0)) for g in drops for k in range(3)]
    close = any(a.distance(b) < BRIDGE_MM for n, a in enumerate(turned) for b in turned[:n])
    result.append(Lobe("rosette-0", core.difference(unary_union([eye, *([] if close else turned)])),
                       levels[-1], axis, p.tiers))
    preferred = {"rosette-0": tuple(hub)}
    for name, row in chosen.items():
        stem, index = name.rsplit("-", 1)
        for k in range(3):
            preferred[f"{stem}-{int(index) + k * per_sector}"] = tuple(
                tuple(affinity.rotate(Point(q), 120 * k, origin=(0, 0)).coords[0]) for q in row)
    return result, preferred


# ---------------------------------------------------------------- moth

def _wing_cells(outline, root, ends, cross):
    """Veins fan out from the wing root; cross veins bridge them like stained glass."""
    veins, curves = [], []
    for k, end in enumerate(ends):
        bend = 0.10 * (1 if k < len(ends) / 2 else -1)
        a, b = np.array(root, float), np.array(end, float)
        d = b - a
        n = np.array((-d[1], d[0]))
        u = np.linspace(0, 1, 30)[:, None]
        curve = a + d * u + n * (4 * u * (1 - u)) * bend * 0.35
        curves.append(curve)
        veins.append(ribbon(curve, np.linspace(RIB_MM / 2 + 2, RIB_MM / 2, len(curve))))
    for level in range(cross):
        at = 0.52 + 0.24 * level if cross > 1 else 0.62
        chain = [curve[int((at + 0.05 * (-1) ** k) * (len(curve) - 1))]
                 for k, curve in enumerate(curves)]
        veins.append(ribbon(_smooth(chain, False, 8), np.full((len(chain) - 1) * 8 + 1, RIB_MM / 2)))
    return unary_union(veins)


def _margin_points(outline, root, first, last, count):
    """Points on the outline seen from the root between two directions."""
    points = []
    for angle in np.linspace(first, last, count):
        ray = LineString([root, (root[0] + 2000 * math.cos(angle), root[1] + 2000 * math.sin(angle))])
        hit = outline.intersection(ray)
        far = max((np.asarray(g.coords[-1]) for g in getattr(hit, "geoms", (hit,)) if not g.is_empty),
                  key=lambda q: np.linalg.norm(q - np.asarray(root)))
        points.append(far)
    return points


def _scalloped(outline, root, depth, waves):
    """Wave the outer margin only; the leading edge and the wing root stay smooth."""
    if depth <= 0:
        return outline
    ring = np.asarray(outline.exterior.segmentize(6).coords)[:-1]
    away = np.linalg.norm(ring - root, axis=1)
    angle = np.unwrap(np.arctan2(ring[:, 1] - root[1], ring[:, 0] - root[0]))
    weight = np.clip((away / away.max() - 0.55) / 0.25, 0, 1)
    offset = depth * weight * (0.5 * np.cos(waves * angle * 2.2) - 0.5)
    direction = (ring - root) / np.maximum(away, 1)[:, None]
    return max(_pieces(Polygon(ring + direction * offset[:, None]).buffer(0)), key=lambda g: g.area)


def moth(c):
    """Layered wings with a stained-glass lattice, floating eye spots and a body."""
    p = c.parameters
    # Authored for a 1000 x 1000 board; wings then follow the requested rectangle.
    lift = math.radians(14 * p.wing_lift)
    fore = np.array([(18, 66), (96, 158), (224, 232), (372, 268), (470, 262), (488, 214),
                     (452, 128), (404, 52), (300, 22), (160, 18), (38, 14)], float)
    turn = np.array(((math.cos(lift), -math.sin(lift)), (math.sin(lift), math.cos(lift))))
    pivot = np.array((40.0, 45.0))
    fore = (fore - pivot) @ turn.T + pivot
    tail = 190 * p.tail
    hind = np.array([(16, 28), (150, 46), (296, 40), (378, -26), (386, -126), (322, -214),
                     (246, -262), (214, -300 - tail * 0.55), (206, -322 - tail), (166, -334 - tail),
                     (142, -300 - tail * 0.6), (122, -238), (72, -150), (24, -60)], float)
    root_fore, root_hind = np.array((34.0, 44.0)), np.array((34.0, 6.0))
    shapes = {
        "fore": _scalloped(Polygon(_smooth(fore)).buffer(0), root_fore, 9 * p.scallop, 9),
        "hind": _scalloped(Polygon(_smooth(hind)).buffer(0), root_hind, 11 * p.scallop, 8),
    }
    everything = unary_union([*shapes.values(), Point(150 * p.antennae, 128 + 150 * p.antennae)])
    y0, y1 = everything.bounds[1], everything.bounds[3]
    from .backplate import backplate_polygon
    board = backplate_polygon(c).buffer(-5)
    aspect = min(max(c.envelope.height_mm / c.envelope.width_mm, 0.7), 1.4) ** 0.6
    # Largest wings that stay on the board, sliding the figure up or down to gain room.
    best = (0.0, 0.0)
    for shift in np.linspace(-0.12, 0.12, 13):
        low, high = 0.2, 3.0
        middle = (y0 + y1) / 2 + shift * (y1 - y0)
        for _ in range(18):
            k = (low + high) / 2
            low, high = ((k, high) if board.covers(affinity.affine_transform(
                everything, [k, 0, 0, k * aspect, 0, -middle * k * aspect])) else (low, k))
        best = max(best, (low, middle))
    scale, centre_y = best
    sx, sy = scale, scale * aspect
    matrix = [sx, 0, 0, sy, 0, -centre_y * sy]

    def place(points):
        return np.asarray(points, float) * (sx, sy) + (0, -centre_y * sy)

    wings = {name: _round(affinity.affine_transform(s, matrix), 5) for name, s in shapes.items()}
    roots = {"fore": place([root_fore])[0], "hind": place([root_hind])[0]}
    paths = {
        "fore": _smooth(place([(46, 46), (150, 92), (280, 142), (446, 214 + 90 * p.wing_lift)]), False, 24),
        "hind": _smooth(place([(46, 6), (160, -36), (238, -120), (206, -262)]), False, 24),
    }
    nodes = _nodes(c)
    spots = {"fore": place([(330, 150 + 52 * p.wing_lift)])[0], "hind": place([(262, -112)])[0]}
    levels = _levels(c, 6 if p.lattice else 4, 0.08, 0.95)
    layer = dict(zip(("hind-base", "fore-base", "hind-lattice", "fore-lattice", "spot", "body")
                     if p.lattice else ("hind-base", "fore-base", "spot", "body"), levels))
    plates = [("hindwing", wings["hind"], paths["hind"], layer["hind-base"], 0),
              ("forewing", wings["fore"], paths["fore"], layer["fore-base"], 1)]
    if p.lattice:
        for name in ("hind", "fore"):
            inset = wings[name].buffer(-9 * min(sx, sy))
            inset = _round(max(_pieces(inset), key=lambda g: g.area), 5)
            plates.append((f"{name}lattice", inset, paths[name], layer[f"{name}-lattice"], 2))
    # Two clamps 100 mm apart need a ring of at least 66 mm radius.
    radius = 66 * p.eye_size
    for name in ("fore", "hind")[: p.eye_spots]:
        # An eye centred on a board bore keeps both of its own clamps on its ring axis.
        centre = min((n for n in nodes if wings[name].buffer(-radius - 4).covers(Point(n))
                      and n[0] > radius + 60), key=lambda n: np.linalg.norm(n - spots[name]), default=None)
        if centre is None:
            raise ValueError(f"{name}eye: a {2 * radius:.0f} mm eye does not fit the wing; lower "
                             "eye_size or eye_spots, or raise the envelope size")
        disc = Point(centre).buffer(radius, quad_segs=48)
        line = np.column_stack((np.linspace(-62, 62, 25), np.zeros(25))) + centre
        plates.append((f"{name}eye", disc, line, layer["spot"], 3))
    body = _moth_body(p, place, c.envelope.height_mm)
    top, bottom = body.bounds[3] - 95 * min(p.antennae, 1), body.bounds[1]
    spine = np.column_stack((np.zeros(60), np.linspace(min(top, place([(0, 128)])[0][1]) - 12, bottom + 12, 60)))
    both = [(shape, z) for _, o, _, z, _ in plates
            for shape in (o, affinity.scale(o, -1, 1, origin=(0, 0)))]
    chosen = _clamp_nodes(_open_nodes(c, both), [(n, o, path, z) for n, o, path, z, _ in plates]
                          + [("body-0", body, spine, layer["body"])])
    marks = [q for row in chosen.values() for q in row]
    bosses = _boss_disks(marks + [(-x, y) for x, y in marks])
    result, preferred = [], {}
    for name, outline, path, z, tier in plates:
        shape = outline
        side = "fore" if name.startswith("fore") else "hind"
        if name.endswith("lattice"):
            spread = (0.96, 0.02) if side == "fore" else (0.22, -1.42)
            ends = _margin_points(outline, roots[side], *spread, p.veins + (1 if side == "hind" else 0))
            ribs = _wing_cells(outline, roots[side], ends, p.cross_veins)
            hub = Point(roots[side]).buffer(46)
            inside = outline.buffer(-RIM_MM)
            ribs = ribs.union(hub)
            frame = outline.difference(inside).union(ribs)
            shape = _pierce(outline, _windows(inside, ribs, _tie(bosses.intersection(outline), frame)))
        elif name.endswith("eye"):
            centre = Point(path[len(path) // 2])
            outer = np.linalg.norm(np.asarray(outline.exterior.coords)[0] - centre.coords[0])
            # Iris slots open above and below the horizontal clamp axis.
            band = centre.buffer(outer - 13, quad_segs=48).difference(centre.buffer(outer * 0.53, quad_segs=32))
            bar = box(centre.x - 200, centre.y - 17, centre.x + 200, centre.y + 17)
            post = box(centre.x - RIB_MM / 2, centre.y - 200, centre.x + RIB_MM / 2, centre.y + 200)
            pupil = affinity.scale(centre.buffer(1, quad_segs=24), outer * 0.13, outer * 0.34)
            shape = _pierce(outline, _windows(band, bar.union(post), bosses, 3).union(pupil))
        # Base wings stay closed: they are the projection surface behind the lattice.
        for hand, factor in (("right", 1), ("left", -1)):
            result.append(Lobe(f"{name}-{hand}", affinity.scale(shape, factor, 1, origin=(0, 0)), z,
                               np.asarray(path) * (factor, 1), tier))
            preferred[f"{name}-{hand}"] = tuple((factor * x, y) for x, y in chosen[name])
    result.append(Lobe("body-0", body, layer["body"], spine, 4))
    preferred["body-0"] = tuple(chosen["body-0"])
    return sorted(result, key=lambda lobe: (lobe.tier, lobe.name)), preferred


def _moth_body(p, place, height):
    """One mirrored body plate: head with antennae, thorax and a segmented abdomen."""
    top, bottom = place([(0, 124)])[0][1], place([(0, -70 - 150 * p.abdomen)])[0][1]
    u = np.linspace(0, 1, 220)
    half = np.interp(u, (0, 0.03, 0.10, 0.25, 0.42, 0.56, 0.62, 0.70, 0.78, 0.86, 0.90, 0.95, 0.985, 1),
                     (9, 15, 22, 29, 30, 23, 23, 40, 43, 31, 22, 27, 20, 10))
    half = np.convolve(np.pad(half, 6, mode="edge"), np.ones(13) / 13, mode="valid")
    half = half + 3.2 * np.cos(2 * math.pi * p.segments * u / 0.58) * (u < 0.55) * np.clip(u / 0.06, 0, 1)
    y = bottom + (top - bottom) * u
    body = Polygon(np.vstack((np.column_stack((half, y)), np.column_stack((-half, y))[::-1])))
    if p.antennae > 0:
        length = 180 * p.antennae
        t = np.linspace(0, 1, 48)
        feeler = np.column_stack((8 + length * 0.9 * t ** 0.9,
                                  top - 18 + length * (1.05 * t - 0.35 * t ** 3)))
        feeler[:, 1] = np.minimum(feeler[:, 1], height / 2 - 16)
        feeler = ribbon(feeler, np.interp(t, (0, 0.65, 0.92, 1), (8.5, 6.2, 10, 8)))
        body = unary_union([body, feeler, affinity.scale(feeler, -1, 1, origin=(0, 0))])
    body = max(_pieces(_round(body.buffer(0), 4)), key=lambda g: g.area)
    side = body.intersection(box(0, -5000, 5000, 5000))
    return max(_pieces(side.union(affinity.scale(side, -1, 1, origin=(0, 0)))), key=lambda g: g.area)


@lru_cache(maxsize=16)
def _figure(c):
    from .abstracts import GENERATORS
    lobes, preferred = {"mandala": mandala, "moth": moth, **GENERATORS}[c.style](c)
    return tuple(lobes), preferred


def figure(c):
    """Finished plates before clamp bores are drilled."""
    return list(_figure(c)[0])


def preferred_bores(c):
    """Board bores each plate was designed around, by plate name."""
    return _figure(c)[1]
