"""Abstract plate styles: strata, shards, vortex and moire, in millimetres on the common grid.

Each generator draws outlines first, then picks real board bores that every layer can
either clamp or clear, and only then cuts openings around those bores.
"""

import math

import numpy as np
from shapely import affinity, covers, distance, line_locate_point, points, polygonize, voronoi_polygons
from shapely.geometry import LineString, MultiPoint, Point, Polygon
from shapely.ops import unary_union

from .figures import (RIB_MM, RIM_MM, _boss_disks, _eared, _levels, _nodes,
                      _pieces, _relief, _round, _tie, _windows)
from .organism import Lobe, ribbon

CLEAR_MM = 11.7  # A clamp disc needs this much air beside a plate it does not hold.
HOLD_MM = 13.5  # ... or this much wood around it in a plate that it does hold.
WEB_MM = 11.0  # Least wood between openings; the neck check asks for 10.
RAIL_ROOM_MM = 38.0  # Clear height behind the lowest plate that LED rails need.
REACH_MM = 230.0  # Plates get further clamps while an edge is farther than this from one.


def _largest(shape):
    return max(_pieces(shape), key=lambda g: g.area)


def _board(c, inset):
    from .backplate import backplate_polygon
    return backplate_polygon(c).buffer(-inset, join_style="mitre")


def _spine(shape, samples=48):
    """Centre line along the longest direction of a compact plate."""
    from ..supports import span_axis
    axis, low, high = span_axis(shape)
    normal = np.array((-axis[1], axis[0]))
    centres = []
    for t in np.linspace(low + 4, high - 4, 25):
        a, b = axis * t - normal * 3000, axis * t + normal * 3000
        cut = shape.intersection(LineString((a, b)))
        parts = [g for g in getattr(cut, "geoms", (cut,)) if g.length > 0]
        if parts:
            centres.append(np.mean(max(parts, key=lambda g: g.length).coords, axis=0))
    centres = np.array(centres)
    # Heavy smoothing keeps the line from jumping between arms of a branched outline.
    for _ in range(6):
        centres[1:-1] = (centres[:-2] + 2 * centres[1:-1] + centres[2:]) / 4
    line = LineString(centres)
    return np.array([line.interpolate(u, normalized=True).coords[0]
                     for u in np.linspace(0, 1, samples)])


def _open(outline, openings, least=180.0):
    """Cut openings largest first and trim whatever would leave less than a full web.

    An opening that falls apart while it is trimmed goes back in line, so its own parts
    keep their distance too. Nothing that would split the plate is cut.
    """
    plate, cut = outline, []
    waiting = sorted(_pieces(openings), key=lambda g: (round(g.area, 3), g.centroid.x, g.centroid.y))
    while waiting:
        opening = waiting.pop()
        close = [o for o in (LineString(outline.exterior.coords), *cut) if opening.distance(o) < WEB_MM]
        if close:
            for other in close:
                opening = opening.difference(other.buffer(WEB_MM + 0.05, quad_segs=8))
            opening = opening.buffer(-3, quad_segs=6).buffer(3, quad_segs=6)
        parts = [g for g in _pieces(opening) if g.area >= least]
        if len(parts) > 1:
            waiting.extend(sorted(parts, key=lambda g: (round(g.area, 3), g.centroid.x, g.centroid.y)))
        elif parts and (trial := plate.difference(parts[0])).geom_type == "Polygon":
            plate = trial
            cut.append(parts[0])
    return plate


def _finished(shape):
    """Drop crumbs of vertices that offsets leave behind; they read as hairline cracks."""
    for tolerance in (0.03, 0.08, 0.15):
        clean = shape.simplify(tolerance)
        if len(_pieces(clean.buffer(-5, quad_segs=8))) == 1:
            return clean
    return shape


def _floating(c, count, spread=1.0):
    """Layer heights that leave room for hidden LED rails under the lowest plate if they can."""
    _, usable = _relief(c)
    need = (count - 1) * (c.material.measured_mm + 9) / usable
    low = min(max(RAIL_ROOM_MM / usable, 0.02), max(0.97 - need, 0.02))
    return _levels(c, count, low, max(low + (0.97 - low) * spread, min(low + need + 0.01, 0.97)))


# ---------------------------------------------------------------- clamps

def _anchors(c, plates, wanted=None):
    """Board bores for each plate: near both ends of its path, then wherever it overhangs.

    ``plates`` are (name, outline, path, z). A bore is clean when every layer either
    surrounds it with wood or stays clear of the hardware. Small plates choose first and
    plates below reuse their bores, so one bolt holds a whole stack. ``wanted`` limits the
    search to one symmetry sector; its bores are checked against all plates.
    """
    nodes = _nodes(c)
    dots = points(nodes)
    gaps = np.column_stack([np.where(covers(o, dots), -distance(o.exterior, dots), distance(o, dots))
                            for _, o, _, _ in plates])
    touched = gaps < CLEAR_MM
    solid = gaps <= -HOLD_MM
    levels = [z for *_, z in plates]
    single = np.array([len({levels[k] for k in np.flatnonzero(row)}) == row.sum()
                       for row in touched])
    clean = single & (solid | ~touched).all(axis=1)
    order = sorted((k for k, row in enumerate(plates) if wanted is None or row[0] in wanted),
                   key=lambda k: plates[k][1].area)
    used, chosen = set(), {}
    for k in order:
        name, outline, path, _ = plates[k]
        line = LineString(path)
        near, along = distance(line, dots), line_locate_point(line, dots, normalized=True)
        picks = []
        for end, goal in enumerate((0.10, 0.90)):
            region = (along <= 0.29) if end == 0 else (along >= 0.71)
            region = region & (near <= 58)
            for allowed in (clean & solid[:, k], single & (gaps[:, k] < 4), single & (gaps[:, k] < 24)):
                rows = np.flatnonzero(region & allowed)
                if len(rows):
                    # Prefer whole stacks, then the end of the path, then its middle line.
                    spoiled = (touched & ~solid)[rows].sum(axis=1)
                    score = (np.abs(along[rows] - goal) + near[rows] / 400
                             - 0.12 * np.array([r in used for r in rows]) + 0.5 * spoiled)
                    picks.append(int(rows[np.argmin(score)]))
                    break
        picks = list(dict.fromkeys(picks))
        held = [r for r in used if solid[r, k] and r not in picks]
        rim = np.asarray(outline.exterior.segmentize(40).coords)
        inside = np.flatnonzero(clean & solid[:, k])
        while picks and len(picks) < 6 and len(inside):
            mine = nodes[[*picks, *held]]
            far = np.linalg.norm(rim[:, None] - mine[None], axis=2).min(axis=1)
            if far.max() <= REACH_MM:
                break
            worst = rim[int(far.argmax())]
            row = int(inside[np.argmin(np.linalg.norm(nodes[inside] - worst, axis=1)
                                       - 25 * np.isin(inside, list(used)))])
            if row in picks or row in held:
                break
            picks.append(row)
        used.update(picks)
        chosen[name] = tuple(tuple(map(float, nodes[r])) for r in picks)
    return chosen


def _missing(chosen):
    return [name for name, row in chosen.items() if len(row) < 2]


def _spoiled(plates, chosen):
    """How many plate edges run through a clamp disc and would need an ear."""
    bores = MultiPoint(sorted({q for row in chosen.values() for q in row})).geoms
    return sum(-HOLD_MM + 0.5 < (-o.exterior.distance(q) if o.covers(q) else o.distance(q)) < CLEAR_MM - 0.2
               for q in bores for _, o, _, _ in plates)


def _grown(plates, bores):
    """Outlines with a round ear wherever a clamp disc would cross their edge."""
    result = []
    for name, outline, path, z in plates:
        mine = [q for q in bores if outline.distance(Point(q)) < CLEAR_MM]
        beside = unary_union([o for n, o, _, other in plates if other == z and n != name])
        result.append((name, _eared(outline, mine, beside), path, z))
    return result


# ---------------------------------------------------------------- strata

def _contour(field, level, xs, ys):
    """Closed regions where a sampled field exceeds ``level``; triangles leave no ambiguity."""
    above = field > level
    grid = np.stack(np.meshgrid(xs, ys), axis=-1)
    ij = np.stack(np.meshgrid(np.arange(len(ys) - 1), np.arange(len(xs) - 1), indexing="ij"),
                  axis=-1).reshape(-1, 2)
    corner = {k: ij + np.array(k) for k in ((0, 0), (0, 1), (1, 0), (1, 1))}
    segments = []
    # Both triangles share the diagonal; every edge is always read in the same order.
    for a, b, d in (((0, 0), (0, 1), (1, 1)), ((0, 0), (1, 0), (1, 1))):
        rows = []
        for p, q in ((a, b), (b, d), (a, d)):
            i, j = corner[p], corner[q]
            fi, fj = field[i[:, 0], i[:, 1]], field[j[:, 0], j[:, 1]]
            crossing = above[i[:, 0], i[:, 1]] != above[j[:, 0], j[:, 1]]
            share = np.where(crossing, (level - fi) / np.where(crossing, fj - fi, 1), 0)[:, None]
            points = grid[i[:, 0], i[:, 1]] * (1 - share) + grid[j[:, 0], j[:, 1]] * share
            rows.append((crossing, points))
        for (ca, pa), (cb, pb) in ((rows[0], rows[1]), (rows[1], rows[2]), (rows[0], rows[2])):
            both = ca & cb
            segments.extend(LineString(s) for s in np.round(np.stack((pa[both], pb[both]), axis=1), 6)
                            if not np.array_equal(s[0], s[1]))
    step = xs[1] - xs[0], ys[1] - ys[0]
    regions = []
    for face in _pieces(polygonize(segments)):
        p = face.representative_point()
        x, y = (p.x - xs[0]) / step[0], (p.y - ys[0]) / step[1]
        i, j = min(int(y), len(ys) - 2), min(int(x), len(xs) - 2)
        u, v = x - j, y - i
        value = ((1 - u) * (1 - v) * field[i, j] + u * (1 - v) * field[i, j + 1]
                 + (1 - u) * v * field[i + 1, j] + u * v * field[i + 1, j + 1])
        if value > level:
            regions.append(face)
    return unary_union(regions)


def _terrain(c):
    """Seeded hills on a warped sheet that sinks to zero at the edge of the board."""
    p = c.parameters
    rng = np.random.default_rng(p.seed)
    w, h = c.envelope.width_mm, c.envelope.height_mm
    xs, ys = np.linspace(-w / 2, w / 2, 126), np.linspace(-h / 2, h / 2, 126)
    x, y = np.meshgrid(xs / w * 2, ys / h * 2)
    ring = np.asarray(_board(c, 6).exterior.coords)
    edge = np.full(x.shape, np.inf)
    for a, b in zip(ring, ring[1:]):
        n = np.array((a[1] - b[1], b[0] - a[0])) / np.linalg.norm(b - a)
        n = n if n @ a < 0 else -n
        edge = np.minimum(edge, (x * w / 2 - a[0]) * n[0] + (y * h / 2 - a[1]) * n[1])
    # A few low waves bend the sheet; ``ruggedness`` sets how far.
    wave = rng.random((5, 4))
    u, v = x.copy(), y.copy()
    for k, (angle, phase, other, size) in enumerate(wave):
        f = 1.6 + 1.1 * k
        a = 2 * math.pi * angle
        s = f * (x * math.cos(a) + y * math.sin(a)) + 2 * math.pi * phase
        u += 0.30 * p.ruggedness * (0.5 + size) / f * np.sin(s)
        v += 0.30 * p.ruggedness * (0.5 + size) / f * np.cos(s + 2 * math.pi * other)
    turn = 2 * math.pi * rng.random()
    field = 0.30 * np.exp(-((u ** 2 + v ** 2) / 0.85) ** 1.5)
    spots = rng.random((p.peaks + p.basins, 4))
    for k, (radius, bend, size, tall) in enumerate(spots):
        peak = k < p.peaks
        count, index = (p.peaks, k) if peak else (max(p.basins, 1), k - p.peaks + 0.5)
        a = turn + 2 * math.pi * (index + 0.35 * (bend - 0.5)) / count
        r = (0.0 if p.peaks == 1 and peak else 0.36 + 0.16 * radius) if peak else 0.30 + 0.25 * radius
        reach = (0.23 + 0.13 * size) * (1.25 if p.peaks == 1 and peak else 1)
        away = (u - r * math.cos(a)) ** 2 + (v - r * math.sin(a)) ** 2
        field += ((0.55 + 0.45 * tall) if peak else -0.75) * np.exp(-away / (2 * reach ** 2) * 1.4)
    # The coast is a bent oval, not an echo of the board; the board only clips it.
    coast = np.clip((0.99 - np.hypot(0.62 * u + 0.38 * x, 0.62 * v + 0.38 * y)) / 0.42, 0, 1)
    fade = coast * coast * (3 - 2 * coast) * np.clip(edge / 45, 0, 1)
    field = (field + 0.16) * fade * (edge > 0)
    return field, xs, ys, edge


def strata(c):
    """Stacked contour plates of a seeded landscape."""
    p = c.parameters
    field, xs, ys, edge = _terrain(c)
    heights = _floating(c, p.layers)
    ranked = np.sort(field[edge > 0])[::-1]
    # Plate areas shrink evenly from the base to the summits; ``slope`` shifts wood up or down.
    share = 0.68 - (0.68 - 0.07) * np.linspace(0, 1, p.layers) ** p.slope
    below = coast = None
    layers = []
    for k in range(p.layers):
        region = _contour(field, float(ranked[int(share[k] * (len(ranked) - 1))]), xs, ys)
        if below is not None:
            region = region.intersection(below.buffer(-9))
        region = region.buffer(-11, quad_segs=8).buffer(20, quad_segs=8).buffer(-9, quad_segs=8)
        solid = []
        for piece in _pieces(region):
            holes = [r for r in piece.interiors if Polygon(r).area > 1400]
            piece = Polygon(piece.exterior, holes).simplify(0.12)
            if piece.area > 6500 and all(piece.distance(o) >= 6 for o in solid):
                solid.append(piece)
        if not solid:
            raise ValueError("strata: the summit is too small to carry two clamps; lower layers "
                             "or slope, or change seed")
        layers.append(sorted(solid, key=lambda g: -g.area))
        below = unary_union(solid)
        coast = coast or below
    # Slide the landscape by part of a grid pitch until clamps sit well inside every level.
    field_edge, best = _board(c, 3), None
    spines = [[_spine(shape) for shape in layer] for layer in layers]
    pitch = np.array((c.grid.pitch_x_mm, c.grid.pitch_y_mm))
    for sx, sy in ((0, 0), (.25, 0), (-.25, 0), (0, .25), (0, -.25), (.25, .25), (-.25, .25),
                   (.25, -.25), (-.25, -.25), (.5, 0), (0, .5), (.5, .25), (.25, .5)):
        shift = pitch * (sx, sy)
        if best and not field_edge.covers(affinity.translate(coast, *shift)):
            continue
        plates = [(f"level{k + 1}-{n}", affinity.translate(shape, *shift), spines[k][n] + shift, heights[k])
                  for k, layer in enumerate(layers) for n, shape in enumerate(layer)]
        # Islands that cannot hold two separate clamps are not part of the landscape.
        chosen, dropped = _anchors(c, plates), 0
        while weak := set(_missing(chosen)):
            dropped += len(weak)
            plates = [row for row in plates if row[0] not in weak]
            chosen = _anchors(c, plates)
        if len({z for *_, z in plates}) < p.layers:
            dropped += 100
        score = dropped, _spoiled(plates, chosen)
        if best is None or score < best[0]:
            best = score, plates, chosen
        if best[0] == (0, 0):
            break
    (dropped, _), plates, chosen = best
    if dropped >= 100:
        raise ValueError("strata: a level has no island that can carry two clamps; change "
                         "seed, or lower layers, peaks, basins or slope")
    bores = sorted({q for row in chosen.values() for q in row})
    plates = _grown(plates, bores)
    bosses = _boss_disks(bores)
    result = []
    for name, outline, path, z in plates:
        level = heights.index(z)
        shape = outline
        if p.hollow and level + 1 < p.layers:
            over = unary_union([o for _, o, _, other in plates if other == heights[level + 1]])
            # Wood that only the plate above can see; 24 mm stay under its edge.
            core = over.buffer(-24).intersection(Polygon(outline.exterior).buffer(-RIM_MM - 12))
            for ring in outline.interiors:
                core = core.difference(Polygon(ring).buffer(RIM_MM + 12))
            frame = outline.difference(core)
            shape = _open(outline, _windows(core, Polygon(), _tie(bosses.intersection(outline),
                                                                  frame), 8))
        result.append(Lobe(name, _finished(shape), z, path, level))
    return result, chosen


# ---------------------------------------------------------------- shards

def _cells(points, field):
    cells = [g for g in _pieces(voronoi_polygons(MultiPoint(points), extend_to=field.buffer(2000)))]
    return [next(g for g in cells if g.covers(Point(q))).intersection(field) for q in points]


def shards(c):
    """A cracked field: sharp cells around an impact point, some opened into facets."""
    p = c.parameters
    rng = np.random.default_rng(p.seed)
    field = _board(c, 4)
    w, h = c.envelope.width_mm / 2, c.envelope.height_mm / 2
    a, r = 2 * math.pi * rng.random(), 0.34 * p.focus * (0.6 + 0.4 * rng.random())
    impact = np.array((r * w * math.cos(a), r * h * math.sin(a)))
    # Sunflower spacing with seeded jitter, then pulled toward the impact.
    k = np.arange(p.shards)
    radius = np.sqrt((k + 0.5) / p.shards)
    angle = k * math.pi * (3 - math.sqrt(5)) + a
    seeds = np.column_stack((radius * np.cos(angle) * w, radius * np.sin(angle) * h)) * 0.95
    seeds += (rng.random((p.shards, 2)) - 0.5) * 300 / math.sqrt(p.shards) * 2 * p.irregularity
    away = np.linalg.norm(seeds / (w, h), axis=1)[:, None]
    seeds = seeds * np.clip(away, 0.05, 1) ** (0.35 * p.focus) + impact * (1 - np.clip(away, 0, 1))
    keep = field.buffer(-30)
    seeds = np.array([q if keep.covers(Point(q)) else
                       keep.exterior.interpolate(keep.exterior.project(Point(q))).coords[0]
                       for q in seeds])
    names = [f"shard-{n}" for n in range(p.shards)]
    base, usable = _relief(c)
    best, extra = None, 5
    for _ in range(40):
        cells = [_largest(g.buffer(-p.gap_mm / 2 - 3, join_style="mitre").buffer(3, quad_segs=6))
                 if g.area > 8000 else g for g in _cells(seeds, field)]
        plates = [(n, g, _spine(g), float(index)) for index, (n, g) in enumerate(zip(names, cells))]
        chosen = _anchors(c, plates)
        weak = _missing(chosen)
        score = len(weak), _spoiled(plates, chosen)
        if best is None or score < best[0]:
            best = score, seeds.copy(), cells, plates, chosen
        # Once every cell holds, a few more steps may spare edges from carrying ears.
        extra -= not weak
        if score == (0, 0) or not extra:
            break
        # One step of relaxation evens out the cells that found no pair of bores.
        centres = np.array([g.centroid.coords[0] for g in _cells(seeds, field)])
        seeds = seeds + 0.25 * (centres - seeds)
    (weak, _), seeds, cells, plates, chosen = best
    if weak:
        raise ValueError("shards: some shards are too small for two clamps; lower shards, "
                         "irregularity, focus or gap_mm, or change seed")
    # Heights: a dome or a crater around the impact, a tilted wave, or a random scatter.
    centres = np.array([g.centroid.coords[0] for g in cells])
    away = np.linalg.norm((centres - impact) / (w, h), axis=1)
    away = away / away.max()
    noise = rng.random(p.shards)
    form = {"burst": 1 - away, "crater": away, "scatter": noise,
            "wave": 0.5 + 0.5 * np.sin(math.pi * (centres @ (math.cos(a), math.sin(a))) / min(w, h) * 1.6)
            }[p.relief]
    lift = np.clip(0.80 * form + 0.20 * noise, 0, 1)
    lift = (lift - lift.min()) / max(np.ptp(lift), 1e-9)
    top = 0.66 if p.cores else 0.95
    zs = [float(base + round(usable * (0.06 + (top - 0.06) * t))) for t in lift]
    plates = [(n, g, path, z) for (n, g, path, _), z in zip(plates, zs)]
    # Smaller shards float above the largest cells.
    count = round(p.cores * p.shards)
    order = sorted(range(p.shards), key=lambda n: -cells[n].area)
    for n in order:
        if count <= 0:
            break
        inner, apex = cells[n], centres[n] + 0.25 * (impact - centres[n]) * min(
            1, 60 / max(np.linalg.norm(impact - centres[n]), 1))
        for size in (0.56, 0.62, 0.68):
            core = affinity.scale(inner, size, size, origin=tuple(apex))
            core = _largest(core.intersection(inner.buffer(-14)))
            trial = [*plates, (f"core-{n}", core, _spine(core),
                               float(zs[n] + round(usable * (0.17 + 0.11 * noise[n]))))]
            found = _anchors(c, trial)
            if not _missing(found):
                plates, chosen = trial, found
                count -= 1
                break
    bores = sorted({q for row in chosen.values() for q in row})
    plates = _grown(plates, bores)
    bosses = _boss_disks(bores)
    opened = set(sorted(range(p.shards), key=lambda n: (_rank(p.seed, n), n))
                 [: round(p.facets * p.shards)])
    result = []
    for name, outline, path, z in plates:
        kind, index = name.split("-")
        shape = outline
        if kind == "shard" and int(index) in opened:
            shape = _faceted(outline, impact, bosses, p.facet_ribs)
        result.append(Lobe(name, _finished(shape), z, path, 0 if kind == "shard" else 1))
    return result, chosen


def _rank(seed, index):
    """A seeded rank that does not change when other parameters draw more numbers."""
    return float(np.random.default_rng((seed, 7, index)).random())


def _faceted(outline, impact, bosses, level):
    """Cut the cell open between ribs that run from an off-centre apex to its corners."""
    centre = np.array(outline.centroid.coords[0])
    toward = impact - centre
    apex = centre + toward / max(np.linalg.norm(toward), 1) * min(np.linalg.norm(toward),
                                                                 0.16 * math.sqrt(outline.area))
    corners = np.asarray(outline.minimum_rotated_rectangle.exterior.coords)[:4]
    ring = np.asarray(outline.simplify(9).exterior.coords)[:-1]
    corners = ring if len(ring) >= 3 else corners
    ribs = [LineString((apex, q)).buffer(RIB_MM / 2) for q in corners]
    if level > 1:
        middle = apex + (corners - apex) * 0.52
        ribs += [LineString((a, b)).buffer(RIB_MM / 2) for a, b in zip(middle, np.roll(middle, -1, 0))]
    ribs = unary_union(ribs)
    inside = outline.buffer(-RIM_MM, join_style="mitre")
    frame = outline.difference(inside).union(ribs)
    return _open(outline, _windows(inside, ribs, _tie(bosses.intersection(outline), frame), 3))


# ---------------------------------------------------------------- vortex

def _blade(inner, outer, sweep, width, taper, samples=90):
    """One spiral blade starting on +X: outline, centre line and half widths."""
    u = np.linspace(0, 1, samples)
    r = inner + (outer - inner) * u
    angle = sweep * np.log(r / inner) / math.log(outer / inner)
    path = np.column_stack((r * np.cos(angle), r * np.sin(angle)))
    # Slim at the hub, full past the middle, and drawn out to a tip.
    body = np.interp(u, (0, 0.15, 0.50, 0.72, 1), (0.50, 0.66, 0.97, 1.0 - 0.10 * taper,
                                                   0.92 - 0.80 * taper))
    half = np.maximum(width / 2 * np.convolve(np.pad(body, 8, mode="edge"), np.ones(17) / 17, "valid"),
                      13.0)
    return _largest(_round(ribbon(path, half).buffer(0), 5)), path, half


def vortex(c):
    """Counter-rotating layers of spiral blades that shear against each other."""
    p = c.parameters
    short = min(c.envelope.width_mm, c.envelope.height_mm)
    limit = min(short / 2, _board(c, 0).exterior.distance(Point(0, 0))) - 3
    levels = _floating(c, p.layers + 1)
    step = 2 * math.pi / p.arms
    sector = p.arms // 3
    nodes, best = _nodes(c), None
    for tuck in (0, 0.02, -0.02, 0.04, -0.03):
        for nudge in (0, 0.12, -0.12, 0.24, -0.24, 0.36, 0.48):
            plates, drawn = [], []
            for layer in range(p.layers):
                share = layer / max(p.layers - 1, 1)
                outer = limit * (1 - (0.30 * share if p.stepped else 0))
                inner = limit * (0.25 + tuck)
                way = -1 if p.counter and layer % 2 else 1
                sweep = way * math.radians(p.sweep_deg) * math.log(outer / inner) / math.log(limit / inner)
                turn = math.radians(p.rotation_deg) + step * (layer / p.layers + nudge)
                spiral = math.log(outer / inner) / max(abs(sweep), 1e-9)
                # Room between neighbours, measured across the blade, not around the ring.
                across = math.sin(math.atan2(1, 1 / max(spiral, 1e-9))) if sweep else 1
                room = inner * 1.55 * step * min(across * 1.15, 1)
                for fill in (1.0, 0.92, 0.84, 0.76, 0.68, 0.60, 0.52):
                    blade, path, half = _blade(inner, outer - 1, sweep,
                                               max(room * p.blade_width * fill, 30), p.taper)
                    reach = np.linalg.norm(np.asarray(blade.exterior.coords), axis=1).max()
                    blade = affinity.scale(blade, outer / reach, outer / reach, origin=(0, 0))
                    path, half = path * outer / reach, half * outer / reach
                    if blade.distance(affinity.rotate(blade, math.degrees(step), origin=(0, 0))) >= 6:
                        break
                for index in range(p.arms):
                    angle = math.degrees(turn + index * step)
                    placed = affinity.rotate(blade, angle, origin=(0, 0))
                    line = np.asarray(affinity.rotate(LineString(path), angle, origin=(0, 0)).coords)
                    plates.append((f"layer{layer + 1}-{index}", placed, line, levels[layer]))
                    drawn.append((line, half))
            hub = _hub(p, limit)
            plates.append(("hub-0", hub, np.column_stack((np.linspace(-62, 62, 25), np.zeros(25))),
                           levels[-1]))
            wanted = {f"layer{n + 1}-{k}" for n in range(p.layers) for k in range(sector)}
            chosen = _anchors(c, plates, wanted)
            blocked, seat = _hub_seat(nodes, hub, plates[:-1])
            score = len(_missing(chosen)) + (blocked >= 100), _spoiled(plates, chosen) + blocked
            if best is None or score < best[0]:
                best = score, plates, drawn, chosen, seat
            if score == (0, 0):
                break
        if best[0] == (0, 0):
            break
    (missing, _), plates, drawn, chosen, seat = best
    if missing:
        raise ValueError("vortex: some blades find no pair of board bores; adjust rotation_deg, "
                         "sweep_deg or blade_width, or raise the envelope size")

    def turned(q, k):
        return tuple(map(float, affinity.rotate(Point(q), 120 * k, origin=(0, 0)).coords[0]))

    # A threefold orbit of bores carries the hub.
    seats = [turned(seat, k) for k in range(3)]
    every = sorted({turned(q, k) for row in chosen.values() for q in row for k in range(3)} | set(seats))
    grown = {row[0]: row[1] for row in _grown(plates, every)}
    bosses = _boss_disks(every)
    result, preferred = [], {"hub-0": tuple(seats)}
    for (name, _, path, z), (line, half) in zip(plates, drawn):
        stem, index = name.rsplit("-", 1)
        if int(index) >= sector:
            continue
        outline, layer = grown[name], int(stem[5:]) - 1
        shape = _finished(_slit(outline, line, half, p.slits, bosses) if p.slits else outline)
        for k in range(3):
            copy = f"{stem}-{int(index) + k * sector}"
            spun = np.asarray(affinity.rotate(LineString(path), 120 * k, origin=(0, 0)).coords)
            result.append(Lobe(copy, affinity.rotate(shape, 120 * k, origin=(0, 0)), z, spun, layer))
            preferred[copy] = tuple(turned(q, k) for q in chosen[name])
    result.append(Lobe("hub-0", _hub_cut(plates[-1][1], p, limit, step, bosses), levels[-1],
                       plates[-1][2], p.layers))
    return result, preferred


def _hub_seat(nodes, hub, blades):
    """Bore for the hub's bolt circle and what it costs the blades below."""
    options = [(100, 0.0, 0.0, 0.0)]
    for node in nodes:
        point, radius = Point(node), math.hypot(*node)
        if not 45 <= radius <= 250 or not hub.buffer(-HOLD_MM).covers(point):
            continue
        near = [(o, z) for _, o, _, z in blades if o.distance(point) < CLEAR_MM]
        crowded = len(near) - len({z for _, z in near})
        cut = sum(not o.buffer(-HOLD_MM).covers(point) for o, _ in near)
        orbit = [affinity.rotate(point, 120 * k, origin=(0, 0)) for k in range(3)]
        if not (any(q.x <= -24.9 and abs(q.y) <= 58 for q in orbit)
                and any(q.x >= 24.9 and abs(q.y) <= 58 for q in orbit)):
            continue  # The hub is judged along its horizontal axis.
        # One bore stands for its whole orbit; the first third of the turn is enough.
        turn = round(math.atan2(node[1], node[0]) % (2 * math.pi / 3), 6)
        options.append((100 * crowded + cut, -round(radius, 3), turn, *map(float, node)))
    best = min(options)
    return best[0], tuple(best[-2:])


def _hub(p, limit):
    """A round blade wheel: its rim leans the way the front layer turns."""
    radius = max(0.23 * limit, 82.0) * p.hub
    theta = np.linspace(0, 2 * math.pi, p.arms * 40, endpoint=False)
    saw = (np.arange(p.arms * 40) % 40) / 40
    way = -1 if p.counter and (p.layers - 1) % 2 else 1
    wave = np.interp(saw if way > 0 else 1 - saw, (0, 0.80, 1), (0, 1, 0))
    # Averaging around the ring rounds the teeth and keeps every third of it identical.
    wave = np.mean([np.roll(wave, k) for k in range(-4, 5)], axis=0)
    ring = radius * (0.86 + 0.14 * wave)
    theta = theta + math.radians(p.rotation_deg)
    return Polygon(np.column_stack((ring * np.cos(theta), ring * np.sin(theta))))


def _hub_cut(hub, p, limit, step, bosses):
    radius = max(0.23 * limit, 82.0) * p.hub
    eye = Point(0, 0).buffer(radius * 0.24, quad_segs=24)
    result = hub.difference(eye)
    way = -1 if p.counter and (p.layers - 1) % 2 else 1
    turns = []
    for k in range(p.arms // 3):
        u = np.linspace(0, 1, 24)
        r = radius * (0.50 + 0.17 * u)
        a = math.radians(p.rotation_deg) + (k + 0.45 * way * u) * step
        slot = ribbon(np.column_stack((r * np.cos(a), r * np.sin(a))),
                      np.interp(u, (0, 0.6, 1), (5.5, max(radius * step * 0.15, 6), 5.5)))
        turns.extend(_pieces(_windows(slot, Polygon(), bosses, 3)))
    ready = [affinity.rotate(g, 120 * k, origin=(0, 0)) for g in turns for k in range(3)]
    close = any(a.distance(b) < WEB_MM for n, a in enumerate(ready) for b in ready[:n])
    edges = any(g.distance(hub.exterior) < WEB_MM or g.distance(eye) < WEB_MM for g in ready)
    return result if close or edges else result.difference(unary_union(ready))


def _slit(outline, path, half, count, bosses):
    """A row of slim openings that follow the blade and part around its clamps."""
    solid = outline.buffer(-RIM_MM)
    marks = np.linspace(0.14, 0.93, count + 1)
    openings = []
    for a, b in zip(marks, marks[1:]):
        rows = slice(int(a * len(path)) + 1, int(b * len(path)))
        spine, wide = path[rows], half[rows]
        if len(spine) < 6:
            continue
        u = np.linspace(0, 1, len(spine))
        slot = np.maximum(np.minimum(wide * 0.42, wide - RIM_MM) * np.sin(math.pi * u) ** 0.5, 3.5)
        trimmed = LineString(spine)
        inset = 6 + RIB_MM / 2
        keep = trimmed.interpolate(0).buffer(inset).union(trimmed.interpolate(trimmed.length).buffer(inset))
        openings.append(ribbon(spine, slot).difference(keep))
    slots = unary_union(openings).intersection(solid)
    held = _tie(bosses.intersection(outline), outline.difference(slots))
    return _open(outline, _windows(slots, Polygon(), held, 3))


# ---------------------------------------------------------------- moire

def _bars(p, radius):
    """Centre lines of one disc's pattern around its own centre, before any shift."""
    lines, pitch = [], p.pitch_mm
    if p.pattern == "rings":
        for r in np.arange(pitch * 1.5, radius * 2, pitch):
            theta = np.linspace(0, 2 * math.pi, max(int(r / 3), 32) + 1)
            lines.append(np.column_stack((r * np.cos(theta), r * np.sin(theta))))
    elif p.pattern == "waves":
        x = np.linspace(-radius * 1.5, radius * 1.5, 160)
        bend = radius * 0.10 * np.sin(x / radius * math.pi * 1.5)
        for y in np.arange(-radius * 1.5, radius * 1.5 + pitch, pitch):
            lines.append(np.column_stack((x, y + bend)))
    else:
        # Rays split in two where the gap between them has doubled.
        twist = 0.9 if p.pattern == "swirl" else 0.0
        first = radius * 0.24
        count = max(3 * round(2 * math.pi * first / pitch / 3), 6)
        start = first
        while start < radius:
            fresh = start > first
            number = count * (2 if fresh else 1)
            for k in range(number):
                if fresh and k % 2 == 0:
                    continue
                r = np.linspace(start, radius * 1.05, 60)
                a = 2 * math.pi * k / number + twist * np.log(r / first)
                lines.append(np.column_stack((r * np.cos(a), r * np.sin(a))))
            count, start = number, start * 2
    return lines


def moire(c):
    """Pierced discs with one pattern, turned or shifted so that they interfere."""
    p = c.parameters
    short = min(c.envelope.width_mm, c.envelope.height_mm)
    limit = min(short / 2, _board(c, 0).exterior.distance(Point(0, 0))) - 3
    levels = _floating(c, p.layers, p.separation)
    discs, lines = [], []
    for n in range(p.layers):
        share = n - (p.layers - 1) / 2
        radius = limit * (1 - p.step * n)
        outline = Point(0, 0).buffer(radius, quad_segs=64)
        mirror = p.pattern == "swirl" and n % 2 == 1
        shift = np.array((share * p.shift_mm, 0.0))
        turn = math.radians(p.turn_deg * share)
        spin = np.array(((math.cos(turn), -math.sin(turn)), (math.sin(turn), math.cos(turn))))
        bars = []
        for bar in _bars(p, limit):
            bar = bar * (1, -1) if mirror else bar
            bars.append(bar @ spin.T + shift)
        axis = np.column_stack((np.linspace(-radius + 8, radius - 8, 49), np.zeros(49)))
        discs.append((f"disc-{n}", outline, axis, levels[n]))
        lines.append((bars, shift, turn))
    chosen = _anchors(c, discs)
    if _missing(chosen):
        raise ValueError("moire: no free pair of board bores; lower step or raise the envelope size")
    bores = sorted({q for row in chosen.values() for q in row})
    bosses = _boss_disks(bores)
    result = []
    for n, (name, outline, axis, z) in enumerate(discs):
        bars, shift, turn = lines[n]
        radius = outline.bounds[2]
        inside = Point(0, 0).buffer(radius - RIM_MM - 2, quad_segs=64)
        ribs = [LineString(bar).buffer(p.bar_mm / 2, cap_style="flat") for bar in bars]
        ties = []
        if p.pattern == "rings":
            # Spokes carry the rings; each disc turns them, so they never line up.
            for k in range(p.spokes):
                a = 2 * math.pi * k / p.spokes + turn + n * math.pi / p.spokes / p.layers
                far = np.array((math.cos(a), math.sin(a))) * radius * 2.2
                ties.append(LineString((shift, shift + far)).buffer(RIB_MM / 2))
            ties.append(Point(shift).buffer(p.pitch_mm * 0.9))
        elif p.pattern == "waves":
            for k in range(p.spokes):
                y = np.linspace(-radius * 1.5, radius * 1.5, 80)
                x = (k + 0.5 - p.spokes / 2) * 2 * radius / p.spokes + radius * 0.06 * np.sin(y / radius * 4)
                spin = np.array(((math.cos(turn), -math.sin(turn)), (math.sin(turn), math.cos(turn))))
                ties.append(LineString(np.column_stack((x, y)) @ spin.T + shift).buffer(RIB_MM / 2))
        else:
            hub = Point(shift).buffer(limit * 0.24 + RIB_MM / 2)
            ties.append(hub.difference(Point(shift).buffer(limit * 0.24 - RIM_MM - 4)))
            for r in (0.48, 0.96):
                ring = Point(shift).buffer(limit * r, quad_segs=48).exterior
                ties.append(LineString(ring.coords).buffer(RIB_MM / 2))
        ribs = unary_union([*ribs, *ties])
        frame = outline.difference(inside).union(ribs)
        area = inside.difference(ribs).difference(_tie(bosses, frame))
        opened = area.buffer(-3.2, quad_segs=6).buffer(3.2, quad_segs=6)
        opened = unary_union([g for g in _pieces(opened) if g.area >= 180])
        result.append(Lobe(name, _finished(_open(outline, opened)), z, axis, n))
    return result, chosen


GENERATORS = {"strata": strata, "shards": shards, "vortex": vortex, "moire": moire}
