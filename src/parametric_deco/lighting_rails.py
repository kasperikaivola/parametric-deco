"""Continuous LED runs on curved plywood rails, bolted to free bores of the backplate.

A rail follows the hidden side of the artwork's outline. The strip stands on the rail's
outer edge, so it bends the way strips can bend, and shines outward over the board: a halo
around every contour. Its wires pass through one free bore at each end and run behind the
board, where only bolt heads are in the way.

Everything here is planar work in board coordinates. ``Z`` heights are measured from the
front face of the board.
"""
from dataclasses import asdict, dataclass, field
import heapq
import math

import numpy as np
import shapely
from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

from .geometry.symmetry import kind as symmetry_kind, matrices
from .model import PartDefinition, PartInstance
from .validation import instance_bounds, xy_footprint

INSETS_MM = (15.0, 19.0, 23.0, 28.0, 34.0)  # rail edge behind the visible outline
RAIL_MM = 14.0  # width of the glued body
BEND_MM = 20.0  # tightest bend offered to the strip
HOOD_MM = 12.0  # top ply beyond the rail edge
EDGE_MM = 1.5  # any rail part stays this far inside the outline
GAP_MM = 1.2  # between a rail and anything else on the board
STEP_MM = 2.0
END_MM = 3.0  # rail beyond the last LED unit
JOINT_MM = 16.0  # between two runs on one contour, for the soldered leads
THROW_MM = 13.0  # free path past the outline
EAR_MM = 9.0
REACH_MM = 90.0  # farthest bore from the rail edge
TAIL_MM = 70.0  # unlit rail beyond a strip end, to reach a bolt
LEAD_MM = 45.0  # a wire bore is at most this far from the rail
LEAD_ALONG_MM = 420.0  # longest lead along the back of the rail
TIE_MM = 1.0
HALO_MM = 90.0

# M5, millimetres: DIN 125 washer, DIN 933 head, DIN 934 nut.
WASHER = 1.0
WASHER_RADIUS = 5.0
HEAD = 3.5
NUT = 4.7
THREAD = 0.8
LENGTHS = (*range(10, 21, 2), *range(25, 61, 5))
WIRE_MM = 2.0  # 22 AWG silicone wire with insulation, rounded up


@dataclass
class Site:
    """The board and everything on it, reduced to planar regions."""
    top: float
    rear: float
    board: Polygon
    bores: list
    plates: list  # (footprint, low, high) of flat artwork, heights above the board
    solids: list  # the same for everything that stands on the board
    behind: list  # footprints of hardware behind the board
    hidden: object
    keepouts: dict = field(default_factory=dict)

    def __post_init__(self):
        self.inside = self.hidden.buffer(-EDGE_MM)
        shapely.prepare(self.inside)

    def keepout(self, height):
        """Everything on the board lower than ``height``, with the working gap."""
        height = round(height, 3)
        if height not in self.keepouts:
            shape = unary_union([s for s, low, high in self.solids
                                 if low < height and high > 0]).buffer(GAP_MM)
            shapely.prepare(shape)
            self.keepouts[height] = shape
        return self.keepouts[height]

    def headroom(self, shape):
        """Lowest thing above this region."""
        return min((low for s, low, high in self.solids if high > 0 and s.intersects(shape)),
                   default=math.inf)


def survey(assembly, config):
    board = next(i for i in assembly.instances if i.role == 'backplate')
    outline = xy_footprint(assembly.definition_for(board), board.transform)
    rear, top = instance_bounds(assembly.definition_for(board), board.transform)[:, 2]
    area = math.pi * (config.grid.hole_diameter_mm / 2) ** 2
    bores = [Polygon(r).centroid for r in outline.interiors if abs(Polygon(r).area - area) < 1]
    plates, solids, behind = [], [], []
    for i in assembly.instances:
        if i.instance_id == board.instance_id:
            continue
        part = assembly.definition_for(i)
        low, high = instance_bounds(part, i.transform)[:, 2]
        shape = xy_footprint(part, i.transform)
        solids.append((shape, low - top, high - top))
        if low < rear:
            behind.append(shape)
        if i.role != 'mounting-hardware' and abs(i.transform[2][2]) > 0.999:
            plates.append((shape, low - top, high - top))
    for _, x0, y0, z0, x1, y1, z1 in assembly.hardware_bounds:
        solids.append((box(x0, y0, x1, y1), z0 - top, z1 - top))
        if z0 < rear:
            behind.append(box(x0, y0, x1, y1))
    hidden = unary_union([p[0] for p in plates]).buffer(0.01).buffer(-0.01)
    return Site(float(top), float(rear), Polygon(outline.exterior), bores, plates, solids, behind,
                hidden.intersection(Polygon(outline.exterior)))


def _polygons(shape):
    if shape.is_empty:
        return []
    return [p for p in getattr(shape, 'geoms', [shape]) if p.geom_type == 'Polygon']


def rail_lines(site, inset):
    """Closed contours inside the outline, material on their left, inner bends eased.

    Tips and corners stay as they are; ``_bendable`` keeps strips from turning around them.
    """
    shape = site.hidden.buffer(-inset, quad_segs=24)
    shape = shape.buffer(BEND_MM, quad_segs=24).buffer(-BEND_MM, quad_segs=24)
    rings = []
    for polygon in _polygons(shape.intersection(site.hidden.buffer(-EDGE_MM - 1))):
        polygon = orient(polygon.simplify(0.05), 1)
        rings += [r for r in (polygon.exterior, *polygon.interiors) if r.length > 60]
    return rings


def _bendable(points, tangent):
    """Samples of a closed contour where the strip bends no tighter than it may."""
    heading = np.arctan2(tangent[:, 1], tangent[:, 0])
    turn = np.abs(np.angle(np.exp(1j * (np.roll(heading, -3) - np.roll(heading, 3)))))
    tight = turn > 6 * STEP_MM / BEND_MM * 1.15
    for shift in range(-3, 4):
        tight = tight | np.roll(tight, shift) if shift else tight
    return ~tight


def _sector(config):
    """Half-planes that hold one member of every symmetry orbit, with a gap at the seams."""
    group = symmetry_kind(config)
    if group == 'mirror-X':
        return [box(5, -5000, 5000, 5000)]
    if group == 'C3':
        result = []
        for start in range(0, 120, 15):
            a, b = math.radians(start), math.radians(start + 120)
            wedge = Polygon([(0, 0), (9000 * math.cos(a), 9000 * math.sin(a)),
                             (9000 * math.cos((a + b) / 2), 9000 * math.sin((a + b) / 2)),
                             (9000 * math.cos(b), 9000 * math.sin(b))])
            result.append(wedge.buffer(-5))
        return result
    return [None]


@dataclass(eq=False)
class Run:
    """One strip. ``path`` is the rail edge from data input to output."""
    path: np.ndarray
    leds: int
    hood: bool
    ears: list  # (x, y, through)
    ends: list  # wire bores at input and output
    plies: list = field(default_factory=list)
    hidden_deg: float = 90.0
    tied: bool = True
    master: object = None  # (run, matrix) this one is an exact symmetric copy of

    @property
    def line(self):
        return LineString(self.path)


def _along(line, low, high, step=STEP_MM):
    low, high = max(low, 0), min(high, line.length)
    at = np.linspace(low, high, max(2, int(round((high - low) / step)) + 1))
    points = shapely.get_coordinates(shapely.line_interpolate_point(line, at))
    ahead = shapely.get_coordinates(shapely.line_interpolate_point(line, np.minimum(at + 0.5, line.length)))
    back = shapely.get_coordinates(shapely.line_interpolate_point(line, np.maximum(at - 0.5, 0)))
    tangent = ahead - back
    tangent /= np.maximum(np.linalg.norm(tangent, axis=1), 1e-9)[:, None]
    return at, points, tangent


def _side(path, distance):
    """Band beside a path; positive is the rail side, negative the light side."""
    return LineString(path).buffer(distance, single_sided=True, join_style='round', quad_segs=8)


def concealment(site, points, outward, height):
    """Angle from the board normal up to which the artwork hides a light at ``height``."""
    best = np.zeros(len(points))
    reach = np.arange(1.0, 200.0, 3.0)
    for shape, low, _ in site.plates:
        if low <= height or not shape.intersects(LineString(points) if len(points) > 1 else Point(points[0])):
            continue
        shapely.prepare(shape)
        grid = points[:, None] + outward[:, None] * reach[None, :, None]
        inside = shapely.contains_xy(shape, grid[..., 0], grid[..., 1])
        first = np.where(inside.all(axis=1), reach[-1], reach[np.argmin(inside, axis=1)] - 1.0)
        best = np.maximum(best, np.degrees(np.arctan2(first, low - height)))
    return best


def _spans(good, least):
    """Index ranges of consecutive true samples at least ``least`` long."""
    edges = np.flatnonzero(np.diff(np.concatenate(([0], good.astype(int), [0]))))
    return [(a, b - 1) for a, b in zip(edges[::2], edges[1::2]) if b - 1 - a >= least]


def _plies(site, light, stock, path, hood):
    """Body and top-ply outline for one strip position, or None where wood is in the way."""
    height = (math.ceil(light.strip_width_mm / stock - 1e-9) + hood) * stock
    inside = site.inside
    body = _side(path, RAIL_MM)
    if body.geom_type != 'Polygon' or not inside.covers(body) or body.intersects(site.keepout(height)):
        return None
    if not hood:
        return body, body
    cover = body.union(_side(path, -HOOD_MM)).intersection(inside).difference(site.keepout(height))
    cover = max(_polygons(cover.buffer(-1).buffer(1)), key=lambda g: g.area, default=Polygon())
    return (body, cover) if cover.buffer(0.7).covers(body) else None


def _fixings(site, light, stock, line, hood, low, high):
    """Free bores for a rail between two contour positions.

    Rows are ``(position, distance, bore, through, ear)``. A bore is matched to this stretch
    alone, as one in the middle of a petal can serve the contour on either side.
    """
    whole = line
    line = LineString(_along(whole, low, high)[1])
    height = (math.ceil(light.strip_width_mm / stock - 1e-9) + hood) * stock
    result = []
    for bore in site.bores:
        away = line.distance(bore)
        if not 6.5 <= away <= REACH_MM:
            continue
        at = line.project(bore)
        if at < 1 or at > line.length - 1:
            continue
        foot = line.interpolate(at)
        ahead, back = line.interpolate(min(at + 1, line.length)), line.interpolate(max(at - 1, 0))
        # Only bores on the rail side; the other side belongs to the light.
        if ((ahead.x - back.x) * (bore.y - foot.y) - (ahead.y - back.y) * (bore.x - foot.x)) <= 0:
            continue
        unit = np.array((bore.x - foot.x, bore.y - foot.y)) / away
        root = np.array((foot.x, foot.y)) + unit * 7
        ear = unary_union([bore.buffer(EAR_MM, quad_segs=16),
                           LineString([root, (bore.x, bore.y)]).buffer(7.5)])
        ear = ear.difference(line.buffer(0.01)) if away > EAR_MM else ear
        if away <= EAR_MM:
            # The ear may not reach past the strip.
            near = _along(line, max(at - 20, 0), min(at + 20, line.length))[1]
            ear = ear.difference(_side(near, -20))
        ear = max(_polygons(ear), key=lambda g: g.area)
        if not site.inside.covers(ear):
            continue
        tool = bore.buffer(WASHER_RADIUS + 1.5)
        for through in (True, False):
            if not through and away < RAIL_MM + WASHER_RADIUS + 1.5:
                continue
            deck = height if through else stock
            if (ear.intersects(site.keepout(deck))
                    or tool.intersects(site.keepout(deck + WASHER + HEAD + 0.5))):
                continue
            result.append((at, away, bore, through, ear))
            break
    return sorted(((f[0] + max(low, 0), *f[1:]) for f in result), key=lambda f: (f[0], f[1]))


def _choose_ears(fixings, low, high):
    """Two or three well spread bolts between two positions on the contour."""
    length = high - low
    usable = [f for f in fixings if low - TAIL_MM + 8 <= f[0] <= high + TAIL_MM - 8]
    goals = (0.2, 0.8) if length < 380 else (0.12, 0.5, 0.88)
    ears = []
    for goal in goals:
        rest = [f for f in usable if all(f[2] is not e[2] for e in ears)]
        if rest:
            ears.append(min(rest, key=lambda f: (abs((f[0] - low) / length - goal) + 0.002 * f[1]
                                                 + 0.1 * (not f[3]), f[2].x, f[2].y)))
    ears.sort(key=lambda f: f[0])
    if len(ears) < 2 or ears[-1][0] - ears[0][0] < max(30, 0.4 * length):
        return None
    return ears


def _wire_bores(site, line, body, ears):
    """Bores beside a rail where leads can pass through the board.

    Leads leave a strip end, follow the back edge of the rail and reach the bore square to
    it. Returns ``(position along the rail, distance, x, y)``.
    """
    used = {(e[2].x, e[2].y) for e in ears}
    wood = unary_union([body, *(e[4] for e in ears)])
    result = []
    for bore in site.bores:
        if (bore.x, bore.y) in used or wood.distance(bore) > LEAD_MM or wood.distance(bore) < 4.5:
            continue
        spot = bore.buffer(3.5)
        if not site.inside.covers(spot) or spot.intersects(site.keepout(6)):
            continue
        at = line.project(bore)
        foot = line.interpolate(at)
        lead = LineString([foot, (bore.x, bore.y)]).buffer(1.5).difference(wood.buffer(0.5))
        if lead.intersects(site.keepout(5)) or not site.inside.covers(lead):
            continue
        if any(lead.intersects(e[4]) for e in ears):
            continue
        result.append((at, line.distance(bore), bore.x, bore.y))
    return result


def _lead(line, spot, end):
    """Length of the leads from a strip end to a wire bore."""
    along = abs(spot[0] - (0 if end == 0 else line.length))
    return along + spot[1]


def candidates(site, light, stock, config):
    """All strips that fit in one symmetry sector."""
    plies = math.ceil(light.strip_width_mm / stock - 1e-9)
    most = max(1, int(light.injection_limit_a * 1000 / light.current_per_led_ma + 1e-9))
    most = min(most, light.max_run_leds)
    pitch, least = light.led_pitch_mm, light.min_run_leds
    shortest = (least * pitch + 2 * END_MM) / STEP_MM
    emitter = light.strip_width_mm / 2
    contours = []
    for inset in INSETS_MM:
        for ring in rail_lines(site, inset):
            line = LineString(ring.coords)
            at, points, tangent = _along(line, 0, line.length)
            inward = np.column_stack((-tangent[:, 1], tangent[:, 0]))
            back = shapely.linestrings(np.stack((points, points + inward * RAIL_MM), axis=1))
            front = shapely.linestrings(
                np.stack((points, points - inward * (inset + THROW_MM)), axis=1))
            held = (shapely.covers(site.inside, back) & _bendable(points, tangent)
                    & ~shapely.intersects(site.keepout(light.strip_width_mm + 1), front))
            deep = concealment(site, points, -inward, emitter)
            clear = [held & ~shapely.intersects(site.keepout((plies + hood) * stock + 0.3), back)
                     for hood in (0, 1)]
            clear[0] &= deep >= light.min_hidden_deg
            contours.append((line, at, points, deep, clear))

    def stretches(sector):
        for line, at, points, deep, clear in contours:
            here = (shapely.contains_xy(sector, points[:, 0], points[:, 1])
                    if sector is not None else np.ones(len(points), bool))
            plain = clear[0] & here
            # A hooded rail only goes where the artwork alone would not hide the strip.
            hooded = clear[1] & here & ~_grown(plain, int(least * pitch / STEP_MM))
            for hood, good in enumerate((plain, hooded)):
                seam = JOINT_MM if good.all() else 0
                for a, b in _spans(good, shortest):
                    yield line, at, deep, hood, at[a], at[b] - seam

    sector = max(_sector(config), key=lambda s: sum(row[5] - row[4] for row in stretches(s)))
    result = []
    for line, at, deep, hood, low, high in stretches(sector):
        fixings = _fixings(site, light, stock, line, hood, low - TAIL_MM, high + TAIL_MM)
        for run in _fit(site, light, stock, line, fixings, low, high, hood, most, least):
            begin, stop = (line.project(Point(run.path[n])) for n in (0, -1))
            run.hidden_deg = float(np.min(deep[(at >= begin - 1) & (at <= stop + 1)]))
            result.append(run)
    return result


def _grown(mask, least):
    """The runs a plain rail will use, so a hooded one does not repeat them."""
    result = np.zeros(len(mask), bool)
    for a, b in _spans(mask, least):
        result[a:b + 1] = True
    return result


def _fit(site, light, stock, line, fixings, low, high, hood, most, least):
    """Strips along one clear stretch of contour, each as long as bolts and wires allow."""
    pitch, runs = light.led_pitch_mm, []
    marks = np.arange(low, high - (least * pitch + 2 * END_MM) + 0.01, 4.0)

    def attempt(start, leds):
        stop = start + leds * pitch + 2 * END_MM
        ears = _choose_ears(fixings, start, stop)
        if ears is None:
            return None
        path = _along(line, start, stop)[1]
        # The rail goes on without LEDs where a bolt sits beyond a strip end.
        first, last = min(start, ears[0][0] - 9), max(stop, ears[-1][0] + 9)
        if first < 0 or last > line.length:
            return None
        plies = _plies(site, light, stock, _along(line, first, last)[1], hood)
        if plies is None:
            return None
        rail = LineString(path)
        spots = _wire_bores(site, rail, plies[0], ears)
        if not spots:
            return None
        wires = [min(spots, key=lambda q, end=end: (_lead(rail, q, end), q)) for end in (0, 1)]
        if max(_lead(rail, q, end) for end, q in enumerate(wires)) > LEAD_ALONG_MM:
            return None
        return Run(path, leds, bool(hood), [(e[2].x, e[2].y, e[3], e[4]) for e in ears],
                   [(q[2], q[3], _lead(rail, q, end)) for end, q in enumerate(wires)], list(plies))

    def search(low, high):
        room = high - low
        top = min(most, int((room - 2 * END_MM) / pitch + 1e-6))
        for leds in range(top, least - 1, -1):
            length = leds * pitch + 2 * END_MM
            starts = [m for m in marks if low - 0.01 <= m and m + length <= high + 0.01]
            middle = (low + high - length) / 2
            for start in sorted(starts, key=lambda m: (abs(m - middle) if room < 1.6 * length
                                                       else m)):
                run = attempt(float(start), leds)
                if run:
                    runs.append(run)
                    search(low, start - JOINT_MM)
                    search(start + length + JOINT_MM, high)
                    return

    search(low, high)
    return runs


def footprint(run):
    return shapely.union_all([*run.plies, *(e[3] for e in run.ears)], grid_size=1e-6)


def _moved(run, matrix):
    """The same rail under one symmetry action; a mirrored strip runs the other way."""
    turn = [matrix[0][0], matrix[0][1], matrix[1][0], matrix[1][1], 0, 0]

    def point(x, y):
        return matrix[0][0] * x + matrix[0][1] * y, matrix[1][0] * x + matrix[1][1] * y

    path, ends = run.path @ np.asarray(matrix).T, [(*point(x, y), lead) for x, y, lead in run.ends]
    if np.linalg.det(matrix) < 0:
        # Reversed, so that the rail stays on the left of its path.
        path, ends = path[::-1], ends[::-1]
    return Run(path, run.leds, run.hood,
               [(*point(x, y), through, affinity.affine_transform(ear, turn))
                for x, y, through, ear in run.ears], ends,
               [affinity.affine_transform(p, turn) for p in run.plies], run.hidden_deg,
               master=(run, turn))


def _allowed(site, run, light, stock):
    """Exact check of a moved copy against its own surroundings."""
    height = (math.ceil(light.strip_width_mm / stock - 1e-9) + run.hood) * stock
    bores = shapely.points([(b.x, b.y) for b in site.bores])
    spots = [(e[0], e[1]) for e in run.ears] + [(e[0], e[1]) for e in run.ends]
    return (all(shapely.distance(bores, Point(q)).min() < 1e-6 for q in spots)
            and all(site.inside.buffer(0.01).covers(p) for p in run.plies)
            and not any(p.buffer(-0.01).intersects(site.keepout(height)) for p in run.plies))


def select(site, light, stock, config, runs):
    """Complete symmetry orbits that light the most visible board per LED."""
    groups = matrices(config)
    visible = site.board.difference(site.hidden)
    orbits = []
    for run in runs:
        orbit = [run, *(_moved(run, m) for m in groups[1:])]
        if len(orbit) > 1 and not all(_allowed(site, r, light, stock) for r in orbit[1:]):
            continue
        shapes = [footprint(r) for r in orbit]
        if any(a.distance(b) < GAP_MM for n, a in enumerate(shapes) for b in shapes[:n]):
            continue
        halo = unary_union([_side(r.path, -HALO_MM - 30) for r in orbit]).buffer(0)
        orbits.append((orbit, unary_union(shapes), halo.intersection(visible)))
    # Light per LED matters while the budget is tight, total light when it is not.
    plans = [_greedy(orbits, light.max_leds, per_led) for per_led in (True, False)]
    return max(plans, key=lambda plan: plan[1])[0]


def _greedy(orbits, budget, per_led):
    """Runs picked one orbit at a time, and the visible board area that they light."""
    chosen, taken, lit, bolts, wires = [], Polygon(), Polygon(), set(), {}
    leds = 0

    def gain(row):
        fresh, count = row[2].difference(lit).area, sum(r.leds for r in row[0]) + 3 * len(row[0])
        if fresh < 40 * count:
            return 0
        return fresh / count if per_led else fresh

    while orbits:
        orbits = [row for row in orbits
                  if leds + sum(r.leds for r in row[0]) <= budget
                  and (taken.is_empty or row[1].distance(taken) >= GAP_MM + 0.8)]
        best = max(orbits, key=gain, default=None)
        if best is None or not gain(best):
            break
        orbits = [row for row in orbits if row is not best]
        new_bolts = {_key(e) for r in best[0] for e in r.ears}
        new_wires = [_key(e) for r in best[0] for e in r.ends]
        crowd = dict(wires)
        for spot in new_wires:
            crowd[spot] = crowd.get(spot, 0) + 1
        if (new_bolts & bolts or new_bolts & set(crowd) or bolts & set(crowd)
                or max(crowd.values()) > 2
                or any(best[1].distance(Point(s)) < 3.5 for s in wires)
                or any(taken.distance(Point(s)) < 3.5 for s in new_wires)):
            continue
        chosen += best[0]
        taken, lit = taken.union(best[1]), lit.union(best[2])
        bolts |= new_bolts
        wires, leds = crowd, leds + sum(r.leds for r in best[0])
    return chosen, lit.area


def _key(spot):
    return round(spot[0], 4), round(spot[1], 4)


# Cut parts ---------------------------------------------------------------------------------
def _frame(run, at):
    """Point, tangent and rail-side normal at a distance from the strip's first end."""
    line = run.line
    p, a, b = (np.array(line.interpolate(np.clip(at + d, 0, line.length)).coords[0])
               for d in (0, -0.5, 0.5))
    u = (b - a) / np.linalg.norm(b - a)
    return p, u, np.array((-u[1], u[0]))


def _patch(frame, x0, y0, x1, y1):
    p, u, v = frame
    return Polygon([p + u * x + v * y for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))])


def tie_stations(run, light):
    """Distances along the path where a cable tie fits between two LED units."""
    if run.master:
        source, turn = run.master
        marks = tie_stations(source, light)
        reversed_path = turn[0] * turn[3] - turn[1] * turn[2] < 0
        return sorted(source.line.length - m for m in marks) if reversed_path else marks
    pitch, line = light.led_pitch_mm, run.line
    every = max(1, round(100 / pitch))
    marks = sorted({1, *range(1, run.leds, every), run.leds - 1})
    result = []
    for k in marks:
        at = END_MM + k * pitch
        spot = Point(_frame(run, at)[0])
        if all(line.distance(Point(e[:2])) > RAIL_MM or spot.distance(Point(e[:2])) > 14
               for e in run.ears):
            result.append(at)
    return result


def cut_shapes(run, light, stock):
    """[(suffix, polygon, ply number)] from the board outward, in board coordinates."""
    if run.master:
        source, turn = run.master
        return [(name, affinity.affine_transform(shape, turn), ply)
                for name, shape, ply in cut_shapes(source, light, stock)]
    count = math.ceil(light.strip_width_mm / stock - 1e-9)
    thick = light.strip_thickness_mm
    body, cover = run.plies
    holes = [Point(e[:2]).buffer(2.75, quad_segs=12) for e in run.ears]
    every = [e[3] for e in run.ears]
    through = [e[3] for e in run.ears if e[2]]
    frames = [_frame(run, at) for at in tie_stations(run, light)] if run.tied else []
    notches = [_patch(f, -1.8, -6, 1.8, 6.0) for f in frames]
    slots = [_patch(f, -1.6, 3.8, 1.6, 6.0) for f in frames]
    front = [_patch(f, -1.6, -thick - 2.4, 1.6, -thick) for f in frames]
    rows = []
    for ply in range(count + run.hood):
        hood = ply == count
        shape = shapely.union_all([cover if hood else body, *(every if ply == 0 else through)],
                                  grid_size=1e-6)
        away = holes + (notches if ply == 0 else slots) + (front if hood else [])
        shape = shape.difference(unary_union(away)) if away else shape
        shape = max(_polygons(shape.buffer(-0.4).buffer(0.4)), key=lambda g: g.area)
        shape = shapely.set_precision(shape.simplify(0.01), 1e-5)
        rows.append(('base' if ply == 0 else 'hood' if hood else f'rail-{ply}', shape, ply))
    return rows


def bolt_for(site, deck):
    """M5 bolt from the rail into a nut behind the board, inside the gap to the wall."""
    grip = site.top - site.rear + deck
    needed = grip + 2 * WASHER + NUT + THREAD
    stock = next((n for n in LENGTHS if n >= needed - 1e-9), None)
    if stock is None or site.rear < WASHER + NUT + THREAD + 0.4:
        return None
    longest = grip + WASHER + site.rear - 0.4
    length = float(stock) if stock <= longest + 1e-9 else math.ceil(needed * 10) / 10
    return {'type': 'M5 hex bolt' if length == stock else 'M5 hex bolt, cut to length',
            'buy_length_mm': stock, 'length_mm': length, 'insertion': 'front_to_rear',
            'behind_board_mm': length - grip - WASHER}


# Wires behind the board --------------------------------------------------------------------
class Back:
    """Shortest clear wire paths behind the board, around bolt heads and wall standoffs."""
    CELL = 10.0

    def __init__(self, site, blocked):
        self.area = site.board.buffer(-10)
        walls = unary_union([s.buffer(WIRE_MM * 1.5 + 1) for s in blocked]) if blocked else Polygon()
        shapely.prepare(walls)
        shapely.prepare(self.area)
        self.walls = walls
        x0, y0, x1, y1 = site.board.bounds
        self.nx = int((x1 - x0) / self.CELL) + 1
        self.ny = int((y1 - y0) / self.CELL) + 1
        self.x = np.linspace(x0, x1, self.nx)
        self.y = np.linspace(y0, y1, self.ny)
        gx, gy = np.meshgrid(self.x, self.y)
        self.open = (shapely.contains_xy(self.area, gx, gy)
                     & ~shapely.contains_xy(walls, gx, gy)).ravel()
        self.points = np.column_stack((gx.ravel(), gy.ravel()))
        self.fields, self.entries, self.lengths = {}, {}, {}

    def _clear(self, a, b):
        return not LineString([a, b]).intersects(self.walls)

    def _entry(self, spot):
        """Open cells that a wire can reach straight from its bore."""
        if _key(spot) not in self.entries:
            self.entries[_key(spot)] = self._find_entry(spot)
        return self.entries[_key(spot)]

    def _find_entry(self, spot):
        away = np.linalg.norm(self.points - spot, axis=1)
        near = np.flatnonzero(self.open & (away < 45))
        rows = [(float(away[k]), int(k)) for k in near if self._clear(spot, self.points[k])]
        if not rows:
            raise ValueError('lighting: no wire path behind the board; widen '
                             'mounting.rear_clearance_mm or use fewer runs')
        return sorted(rows)[:12]

    def field(self, spot):
        """Distance and predecessor of every cell from one bore."""
        key = _key(spot)
        if key in self.fields:
            return self.fields[key]
        best = np.full(len(self.points), np.inf)
        previous = np.full(len(self.points), -1)
        queue = []
        for away, k in self._entry(np.asarray(spot[:2])):
            best[k] = away
            heapq.heappush(queue, (away, k))
        dx, dy = self.x[1] - self.x[0], self.y[1] - self.y[0]
        steps = [(i, j, math.hypot(i * dx, j * dy)) for i in (-1, 0, 1) for j in (-1, 0, 1) if i or j]
        free = self.open.tolist()
        while queue:
            away, k = heapq.heappop(queue)
            if away > best[k]:
                continue
            row, column = divmod(k, self.nx)
            for i, j, cost in steps:
                c, r = column + i, row + j
                if 0 <= c < self.nx and 0 <= r < self.ny:
                    n = r * self.nx + c
                    if free[n] and away + cost < best[n] - 1e-9:
                        best[n] = away + cost
                        previous[n] = k
                        heapq.heappush(queue, (away + cost, n))
        self.fields[key] = best, previous
        return self.fields[key]

    def distance(self, a, b):
        key = _key(a), _key(b)
        if key not in self.lengths:
            best, _ = self.field(a)
            self.lengths[key] = self.lengths[key[::-1]] = float(
                min(best[k] + away for away, k in self._entry(np.asarray(b[:2]))))
        return self.lengths[key]

    def path(self, a, b):
        """Waypoints from ``a`` to ``b``, pulled straight wherever nothing is in between."""
        best, previous = self.field(a)
        away, k = min((best[k] + away, k) for away, k in self._entry(np.asarray(b[:2])))
        if not math.isfinite(away):
            raise ValueError('lighting: bolt heads separate two parts of the board back')
        points = [np.asarray(b[:2], float)]
        while k >= 0:
            points.append(self.points[k])
            k = previous[k]
        points.append(np.asarray(a[:2], float))
        points.reverse()
        result, at = [points[0]], 0
        while at < len(points) - 1:
            ahead = next((n for n in range(len(points) - 1, at + 1, -1)
                          if self._clear(points[at], points[n])
                          and self.area.covers(LineString([points[at], points[n]]))), at + 1)
            result.append(points[ahead])
            at = ahead
        return [tuple(round(float(v), 3) for v in p) for p in result]


def route_order(start, runs, distance):
    """Order and direction of the strips with the shortest data wiring.

    ``runs`` holds (input bore, output bore) pairs. For one order the best directions follow
    exactly by dynamic programming; the order itself improves by moving and reversing groups.
    """
    count = len(runs)

    def solve(order):
        # State: total wire so far with the last run taken forwards or backwards.
        cost, trace = None, []
        for place, n in enumerate(order):
            row, back = [], []
            for flip in (0, 1):
                entry = runs[n][flip]
                own = entry[2]
                if place == 0:
                    row.append(distance(start, entry) + own)
                    back.append(None)
                    continue
                last = runs[order[place - 1]]
                options = [cost[f] + last[1 - f][2] + distance(last[1 - f], entry) + own
                           for f in (0, 1)]
                pick = int(options[1] < options[0])
                row.append(options[pick])
                back.append(pick)
            cost = row
            trace.append(back)
        flip = int(cost[1] < cost[0])
        total, flips = cost[flip], []
        for back in reversed(trace):
            flips.append(flip)
            flip = back[flip]
        return total, flips[::-1]

    order, left, spot = [], set(range(count)), start
    while left:
        n = min(left, key=lambda k: (min(distance(spot, e) for e in runs[k][:2]), k))
        left.remove(n)
        order.append(n)
        spot = max(runs[n][:2], key=lambda e: distance(spot, e))
    best, flips = solve(order)
    improved = True
    while improved:
        improved = False
        for i in range(count):
            for j in range(i + 1, count + 1):
                piece, rest = order[i:j], order[:i] + order[j:]
                trials = [order[:i] + piece[::-1] + order[j:]] if j - i > 1 else []
                if j - i <= 3:
                    trials += [rest[:k] + piece + rest[k:] for k in range(len(rest) + 1) if k != i]
                for trial in trials:
                    total, turned = solve(trial)
                    if total < best - 0.5:
                        order, best, flips, improved = trial, total, turned, True
                        break
                if improved:
                    break
            if improved:
                break
    return order, flips, best


def tie_points(site, routes, taken):
    """Pairs of neighbouring free bores that let a cable tie hold the wires behind the board."""
    free = [b for b in site.bores if _key((b.x, b.y)) not in taken
            and not any(s.distance(b) < 6 for s in site.behind)]
    pairs = [(a, b) for n, a in enumerate(free) for b in free[:n] if a.distance(b) < 51]
    rows = []
    for a, b in pairs:
        bar = LineString([a, b])
        rows.append((not site.hidden.covers(bar), (a.x + b.x) / 2, (a.y + b.y) / 2, a, b, bar))
    rows.sort(key=lambda r: r[:3])
    chosen = {}
    for route in routes:
        line = LineString(route)
        spots = []
        for row in rows:
            crossing = row[5].intersection(line)
            if not crossing.is_empty and crossing.distance(Point(row[1], row[2])) < 14:
                spots.append((line.project(crossing.centroid), row))
        at = 0.0
        while at + 150 < line.length:
            window = [s for s in spots if at + 40 <= s[0] <= at + 190]
            if not window:
                at += 150
                continue
            # Reuse a tie another wire already needs; then prefer hidden ones, far along.
            pick = min(window, key=lambda s: (s[1][1:3] not in chosen, s[1][0], -s[0]))
            chosen[pick[1][1:3]] = pick[1]
            at = pick[0]
    return [{'bores_mm': [[round(r[3].x, 3), round(r[3].y, 3)], [round(r[4].x, 3), round(r[4].y, 3)]],
             'hidden_from_front': not r[0]} for _, r in sorted(chosen.items())]


def generate(config, assembly):
    """Rails, wiring and shopping list, or None when too little of the design hides a strip."""
    from .lighting import RETENTION_REVISION, power_plan
    from .wall_mount import plan_wall_mount

    light, stock = config.lighting, config.material.measured_mm
    site = survey(assembly, config)
    if site.hidden.is_empty:
        return None
    runs = select(site, light, stock, config, candidates(site, light, stock, config))
    if len(runs) < 2:
        return None
    plies = math.ceil(light.strip_width_mm / stock - 1e-9)
    for run in runs:
        height = (plies + run.hood) * stock
        band = LineString(run.path).buffer(8)
        run.tied = site.headroom(band.intersection(site.inside)) >= height + TIE_MM + 0.3
    for run in runs:
        if run.master:
            run.tied = run.master[0].tied = run.tied and run.master[0].tied
    for run in runs:
        run.tied = run.master[0].tied if run.master else run.tied
        if run.hood:
            # The top ply itself hides the strip, whatever is above it.
            reach = HOOD_MM - light.strip_thickness_mm
            drop = plies * stock - light.strip_width_mm / 2
            run.hidden_deg = max(run.hidden_deg, math.degrees(math.atan2(reach, drop)))
    bolts = {}
    for run in runs:
        for x, y, through, _ in run.ears:
            deck = (plies + run.hood) * stock if through else stock
            bolts[_key((x, y))] = bolt_for(site, deck), deck
    if any(b is None for b, _ in bolts.values()):
        return None

    anchors = plan_wall_mount(assembly, config)['anchors']
    blocked = [*site.behind, *(Point(k).buffer(WASHER_RADIUS + 0.5) for k in bolts),
               *(Point(a['xy_mm']).buffer(6.5) for a in anchors)]
    back = Back(site, blocked)
    low = back.points[back.open]
    entry = min(low.tolist(), key=lambda p: (round(p[1] / 60), abs(p[0]), p[1]))
    entry = (entry[0], entry[1], 0.0)
    pairs = [(r.ends[0], r.ends[1]) for r in runs]
    order, flips, _ = route_order(entry, pairs, back.distance)

    definitions, instances, segments, jumpers, routes = [], [], [], [], []
    board = next(i for i in assembly.instances if i.role == 'backplate')
    modules = [(xy_footprint(assembly.definition_for(i), i.transform), i.module_id)
               for i in assembly.instances
               if i.role not in ('backplate', 'mounting-hardware') and abs(i.transform[2][2]) > 0.999]
    source, exit_bore = 'input', entry
    for number, (index, flip) in enumerate(zip(order, flips), 1):
        run = runs[index]
        name = f'led-{number:02d}'
        middle = np.round(run.line.interpolate(0.5, normalized=True).coords[0], 3)
        parts = []
        for suffix, shape, ply in cut_shapes(run, light, stock):
            local = affinity.translate(shape, -middle[0], -middle[1])
            d = PartDefinition.from_polygon(f'{name}-{suffix}', local, stock, kind='led-rail')
            pose = ((1, 0, 0, middle[0]), (0, 1, 0, middle[1]), (0, 0, 1, site.top + ply * stock),
                    (0, 0, 0, 1))
            definitions.append(d)
            instances.append(PartInstance(d.definition_id, d.definition_id, d.revision, pose,
                                          'backing', 'led-rail'))
            parts.append(d.definition_id)
        path = run.path[::-1] if flip else run.path
        ends = run.ends[::-1] if flip else run.ends
        length = run.leds * light.led_pitch_mm
        point, _, inward = _frame(run, run.line.length / 2)
        z = site.top + 1 + light.strip_width_mm / 2
        envelopes, fixings = [], []
        for x, y, through, _ in run.ears:
            bolt, deck = bolts[_key((x, y))]
            behind = site.rear - bolt['behind_board_mm']
            envelopes.append({'position_mm': [x, y, behind], 'diameter_mm': 2 * WASHER_RADIUS,
                              'height_mm': site.top + deck + WASHER + HEAD - behind,
                              'length_mm': bolt['length_mm'], 'insertion': 'front_to_rear'})
            fixings.append({**bolt, 'xy_mm': [round(x, 3), round(y, 3)],
                            'through_all_plies': bool(through)})
        jumper = back.path(exit_bore, ends[0])
        leads = exit_bore[2] + ends[0][2]
        own = min(((shape.distance(Point(point)), module) for shape, module in modules))[1]
        segment = {
            'segment_id': name, 'layout': 'rail', 'host_instance': board.instance_id,
            'target_instance': board.instance_id, 'module_id': own, 'part_instances': parts,
            'strip_length_mm': length, 'led_count': run.leds, 'emission': 'outward',
            'path_mm': [[round(float(v), 3) for v in p] for p in path],
            'emitter_position_mm': [*map(float, point), z],
            'target_position_mm': [*map(float, point - inward * 40), site.top],
            'emission_direction': [*map(float, -inward), 0.0],
            'strip_start_mm': [*map(float, path[0]), z], 'strip_end_mm': [*map(float, path[-1]), z],
            'wire_bores_mm': {'in': [round(v, 3) for v in ends[0][:2]],
                              'out': [round(v, 3) for v in ends[1][:2]]},
            'front_leads_mm': {'in': math.ceil(ends[0][2]), 'out': math.ceil(ends[1][2])},
            'bolts': fixings, 'bolt_envelopes': envelopes, 'hood': run.hood,
            'tie_positions_mm': sorted(
                round(run.line.length - v if flip else v, 3)
                for v in tie_stations(run, light)) if run.tied else [],
            'retention': None,
            'concealment': {'emitter_facing': 'sideways, away from the hidden rail',
                            'direct_emitter_view_from_front': False,
                            'strip_body_hidden_below_deg': round(run.hidden_deg, 1)},
        }
        segments.append(segment)
        jumpers.append({'from': source, 'to': name, 'signals': ['V+', 'DATA', 'GND'],
                        'data_from_pin': 'DATA' if source == 'input' else 'DOUT',
                        'data_to_pin': 'DIN',
                        'waypoints_mm': [[x, y, site.rear] for x, y in jumper],
                        'minimum_cut_length_mm': math.ceil(
                            LineString(jumper).length + leads + 2 * (site.top - site.rear)
                            + light.wire_slack_mm),
                        'routing_status': 'behind_board_clear_of_bolts'})
        routes.append(jumper)
        source, exit_bore = name, ends[1]

    by_id = {s['segment_id']: s for s in segments}

    def feed(name):
        spot = by_id[name]['wire_bores_mm']['in']
        path = back.path(entry, spot)
        routes.append(path)
        length = (LineString(path).length + by_id[name]['front_leads_mm']['in']
                  + site.top - site.rear + light.wire_slack_mm)
        return math.ceil(length), [[x, y, site.rear] for x, y in path]

    # Check the finished plywood against the real solids once more, not against outlines.
    from .lighting import _clear
    existing = [(i, assembly.definition_for(i)) for i in assembly.instances]
    lookup = {d.definition_id: d for d in definitions}
    for n, inst in enumerate(instances):
        others = existing + [(i, lookup[i.definition_id]) for i in instances[:n]]
        if not _clear(assembly, lookup, [inst], others):
            raise ValueError(f'lighting: {inst.instance_id} touches another part')

    power, jumpers = power_plan(light, segments, jumpers, feed)
    taken = {*bolts, *(_key(e) for r in runs for e in r.ends),
             *(_key(a['xy_mm']) for a in anchors)}
    ties = tie_points(site, routes, taken)
    leds = sum(r.leds for r in runs)
    outline = sum(r.length for r in rail_lines(site, INSETS_MM[0]))
    strip_ties = sum(len(s['tie_positions_mm']) for s in segments)
    kinds = sorted({(b['type'], b['buy_length_mm'], b['length_mm']) for b, _ in bolts.values()},
                   key=lambda b: (b[2], b[0]))
    data = sum(j['minimum_cut_length_mm'] for j in jumpers)
    powered = sum(j['minimum_cut_length_mm'] for j in jumpers if 'V+' in j['signals'])
    fed = sum(f['minimum_cut_length_mm'] for f in power['feeds'])
    metadata = {
        'schema_version': 1, 'units': 'mm', 'layout': 'rails', 'config': asdict(light),
        'retention_revision': RETENTION_REVISION,
        'segments': segments, 'density': {
            'led_count': leds, 'requested_max_leds': light.max_leds,
            'achieved_segments': len(segments), 'uncovered_modules': [],
            'outline_lit_share': round(sum(s['strip_length_mm'] for s in segments)
                                       / max(outline, 1), 3)},
        'emission': {'requested': 'outward', 'backwash_segments': 0,
                     'per_segment': {s['segment_id']: 'outward' for s in segments}},
        'symmetry': {'policy': 'complete physical symmetry orbits; wiring exempt',
                     'group': symmetry_kind(config), 'exact_symmetry_guaranteed': True},
        'data_route': [s['segment_id'] for s in segments], 'jumpers': jumpers,
        'input': {'position_mm': [entry[0], entry[1], site.rear], 'signals': ['V+', 'DATA', 'GND'],
                  'part_instances': [], 'host_instance': board.instance_id,
                  'segment_id': 'led-input', 'retention': None, 'bolt_envelopes': [],
                  'strain_relief': 'first two cable ties behind the board',
                  'port_semantics': 'controller serial pixel data input; NOT firmware programming'},
        'rear_ties': ties, 'power': power,
        'bom': [
            {'item': 'addressable LED strip, cut into the listed runs', 'led_count': leds,
             'length_mm': sum(s['strip_length_mm'] for s in segments),
             'variants': [{'led_count': n, 'quantity': sum(r.leds == n for r in runs)}
                          for n in sorted({r.leds for r in runs}, reverse=True)]},
            *({'item': kind, 'buy_length_mm': buy, 'finished_length_mm': length,
               'quantity': sum((b['type'], b['buy_length_mm'], b['length_mm']) == (kind, buy, length)
                               for b, _ in bolts.values())} for kind, buy, length in kinds),
            {'item': 'M5 nut (DIN 934)', 'quantity': len(bolts)},
            {'item': 'M5 washer, 10 mm outside diameter (DIN 125)', 'quantity': 2 * len(bolts)},
            {'item': 'cable tie 2.5 x 100 mm', 'quantity': strip_ties + len(ties),
             'on_strips': strip_ties, 'behind_board': len(ties)},
            {'item': 'wood glue for the plies of each rail', 'quantity': 1},
            {'item': 'data wire, 22 AWG silicone', 'length_mm': data},
            {'item': 'ground wire, 22 AWG silicone', 'length_mm': data + fed},
            {'item': 'supply wire, 22 AWG silicone', 'length_mm': powered + fed},
            {'item': 'fuse and holder, one per feed', 'quantity': len(power['feeds'])},
            {'item': 'regulated supply, controller and level shifter', 'quantity': 1,
             'minimum_supply_a': round(power['input_connector_required_continuous_a'], 1)},
        ],
        'validation': {name: 'NOT RUN' for name in ('physical_fit', 'optical', 'electrical',
                                                    'thermal', 'Wire_Arena')},
    }
    return definitions, instances, metadata


def pixels(metadata):
    """Every LED unit in data order: index, segment, centre and outward direction."""
    pitch, rows = metadata['config']['led_pitch_mm'], []
    for s in metadata['segments']:
        line = LineString(s['path_mm'])
        side = np.asarray(s['emission_direction'][:2])
        for k in range(s['led_count']):
            at = END_MM + (k + 0.5) * pitch
            p, a, b = (np.array(line.interpolate(at + d).coords[0]) for d in (0, -1, 1))
            u = (b - a) / max(np.linalg.norm(b - a), 1e-9)
            normal = np.array((u[1], -u[0]))
            rows.append({'index': len(rows), 'segment_id': s['segment_id'],
                         'xyz_mm': [round(float(p[0]), 2), round(float(p[1]), 2),
                                    round(s['strip_start_mm'][2], 2)],
                         'normal': normal})
        # One sign holds for a whole strip: compare at its middle.
        own = rows[-s['led_count']:]
        middle = own[len(own) // 2]
        sign = 1 if float(middle['normal'] @ side) > 0 else -1
        for row in own:
            row['normal'] = [round(float(v) * sign, 4) for v in row['normal']]
    return rows
