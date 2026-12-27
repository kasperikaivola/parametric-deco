"""Separated end clamps, real compression tubes, and immutable machining records.

The source inventory in the layout is a digital pre-machining placement template,
never an alternative set of physical stock. Only the outer inventory is manufactured.
All mounting axes use existing common-board grid bores; only deco contours are machined.
"""
from dataclasses import asdict, replace
import copy
import math
import pickle

import numpy as np
from shapely.geometry import Point, Polygon, box, MultiPoint, LineString
from shapely.ops import nearest_points, unary_union
from shapely import affinity, prepare
from .geometry.creature_hollow import hollow_plate
from .geometry.symmetry import (kind as symmetry_kind, matrices as symmetry_matrices, canonical_id,
                                mapped_id, orbit_count, self_mapped)

from .config import ABSTRACT_STYLES, FIGURE_LIMITS, PLATE_STYLES, mounting_settings
from .hardware import (FRONT_HARDWARE_MM, HEAD_MM, NUT_MM, SHAFT_MM, TUBE_OD_MM, WASHER_MM,
                       bolt_segments, select_bolt)
from .model import Connection, Inventory, Issue, PartDefinition, PartInstance, digest
from .validation import instance_bounds, xy_footprint
from .cad import overlap_volume

REVISION = "triangular-symmetric-mounts-v3"
COMPATIBLE_REVISIONS = (REVISION,)
END_LIMIT = 0.30


def span_axis(shape):
    """Major axis of the minimum-area rectangle, independent of vertex sampling."""
    corners = np.array(shape.minimum_rotated_rectangle.exterior.coords)[:4]
    vectors = np.roll(corners, -1, axis=0) - corners
    vector = vectors[np.argmax(np.linalg.norm(vectors, axis=1))]
    axis = vector / np.linalg.norm(vector)
    if axis[0] < 0 or (abs(axis[0]) < 1e-8 and axis[1] < 0):
        axis = -axis
    values = np.asarray(shape.exterior.coords) @ axis
    return axis, float(values.min()), float(values.max())


def _horizontal(i):
    return abs(i.transform[2][2]) > 1 - 1e-8 and i.role != "backplate"


def _filled(shape):
    return Polygon(shape.exterior)


_disk_cache = {}


def signed_edge_distance(shape, point):
    """Distance from a piece exterior to a point, in millimetres.

    Positive is outside the piece. Negative is inside it. A decorative bore
    does not count as outside: the exterior ring is the edge.
    """
    if shape is None or shape.is_empty:
        return 1e6
    if shape.geom_type == "MultiPolygon":
        shape = max(shape.geoms, key=lambda item: item.area)
    elif shape.geom_type == "GeometryCollection":
        polygons = [item for item in shape.geoms
                    if item.geom_type == "Polygon" and not item.is_empty]
        if not polygons:
            return 1e6
        shape = max(polygons, key=lambda item: item.area)
    if shape.geom_type != "Polygon":
        return float(shape.distance(point))
    filled = Polygon(shape.exterior)
    distance = float(shape.exterior.distance(point))
    if filled.buffer(1e-7).covers(point):
        return -distance
    return distance


def _disk(x, y, r):
    """Circle for a grid bore. The same center and radius are tested many times."""
    key = (float(x), float(y), float(r))
    disk = _disk_cache.get(key)
    if disk is None:
        if len(_disk_cache) > 8192:
            _disk_cache.clear()
        disk = Point(*key[:2]).buffer(key[2], quad_segs=24)
        _disk_cache[key] = disk
    return disk


def physical_paths(a, c):
    """Reconstruct structural paths from family geometry and actual part poses.

    No station/path claims from the saved mounting plan enter this calculation.
    Broad head shells retain a planar spread criterion, not a fictitious limb.
    """
    targets = [i for i in a.instances if _horizontal(i) and i.role in ("armour", "cap", "spine", "closure")]
    local = {}
    if c.style in PLATE_STYLES:
        from .organism_assembly import plates
        lobes = {lobe.name + "-plate": lobe for lobe in plates(c)}
        local = {i.instance_id: (lobes[canonical_id(i.instance_id, c) if symmetry_kind(c) == "C3" else i.instance_id].path, "laminar-medial") for i in targets}
    elif c.style == "layered-creature":
        from .geometry.creature_profiles import limb_recipe, smooth
        local = {i.instance_id: (smooth(limb_recipe(i.module_id, c.parameters)[0]) * c.parameters.scale,
                                 "creature-limb") for i in targets if i.module_id != "head"}
    elif c.style == "radial-weave":
        from .geometry.weave import radius, xy
        from dataclasses import replace as changed
        for i in targets:
            pose = np.array(i.transform)
            yaw = math.degrees(math.atan2(pose[1, 0], pose[0, 0]))
            design = changed(c.parameters, rotation_deg=c.parameters.rotation_deg - yaw)
            center = math.radians(int(i.module_id[1:]) * 60 + design.rotation_deg)
            offset = -26 if i.role == "closure" else 0
            angles = np.linspace(center - math.radians(29.25), center + math.radians(29.25), 193)
            local[i.instance_id] = (np.array([xy(radius(design, i.module_id[0], angle) + offset, angle)
                                              for angle in angles]), "radial-arc")
    else:
        for i in targets:
            spine = next(p for p in a.instances if p.module_id == i.module_id and p.role == "spine")
            x0, _, x1, _ = a.definition_for(spine).polygon.bounds
            local[i.instance_id] = (np.array(((x0, 0), (x1, 0))), "straight-span")
    result = {}
    for i in targets:
        if i.instance_id in local:
            points, kind = local[i.instance_id]
            vertices = np.array([(*p, 0, 1) for p in points]) @ np.array(i.transform).T
            result[i.instance_id] = (LineString(vertices[:, :2]), kind)
        else:
            shape = xy_footprint(a.definition_for(i), i.transform)
            axis, lo, hi = span_axis(shape)
            origin = np.array(shape.centroid.coords[0])
            origin -= np.dot(origin, axis) * axis
            result[i.instance_id] = (LineString((origin + lo * axis, origin + hi * axis)), "broad-head-span")
    return result


def path_limit(kind):
    # A ~1–2 mm angular/grid rounding discrepancy is immaterial on the radial arcs.
    return .315 if kind == "radial-arc" else END_LIMIT


_arc_cache = {}


def path_fraction(path, kind, point):
    if kind == "radial-arc":
        # The entry owns the path, so its id cannot be recycled for another path.
        entry = _arc_cache.get(id(path))
        if entry is None or entry[0] is not path:
            coords = np.asarray(path.coords)
            entry = (path, np.unwrap(np.arctan2(coords[:, 1], coords[:, 0])))
            _arc_cache[id(path)] = entry
        angles = entry[1]
        middle = (angles[0] + angles[-1]) / 2
        angle = middle + (math.atan2(point.y, point.x) - middle + math.pi) % (2 * math.pi) - math.pi
        return float((angle - angles[0]) / (angles[-1] - angles[0]))
    return path.project(point, normalized=True)


def end_covered(path, kind, point, end):
    fraction = path_fraction(path, kind, point)
    close = kind not in ("laminar-medial", "creature-limb") or path.distance(point) <= 60
    return close and (fraction <= path_limit(kind) if end == 0 else fraction >= 1 - path_limit(kind))


def _hint(c):
    """Parameters that move this style's plates relative to the board grid."""
    if c.style == "laminar":
        inner = c.parameters.complexity if c.parameters.secondary_lobes is None else c.parameters.secondary_lobes
        return ("adjust spread, phase_deg or focal_count" + (", or set secondary_lobes to 0" if inner else ""))
    return {"radial-weave": "adjust radius/amplitude or rotation",
            "layered-creature": "adjust limb_reach, limb_width or cavity_count",
            "mandala": "adjust rotation_deg, twist, petal_width or tiers",
            "moth": "adjust wing_lift, tail, eye_size or the envelope size",
            "strata": "change seed, or adjust layers, peaks or slope",
            "shards": "change seed, or lower shards or irregularity",
            "vortex": "adjust rotation_deg, sweep_deg or blade_width",
            "moire": "adjust step or the envelope size",
            }.get(c.style, "move or rotate the module placement")


def _plan(a, c):
    _arc_cache.clear()
    # Keep useful spread/intermediate supports from the original planar layout;
    # then ADD true root/distal supports rather than exchanging one cantilever
    # for another. The final path audit is independent of that initial layout.
    if symmetry_kind(c) != 'none' or c.style in ABSTRACT_STYLES:
        return _orbit_plan(a, c)
    try:
        spread = _select_stations(a, c)
        return _select_stations(a, c, spread["stations"], physical_paths(a, c))
    except ValueError:
        if c.style not in PLATE_STYLES:
            raise
        # The rectangle-first search can use up the only bores a crowded free layout
        # leaves for a real path end. The path search needs no symmetry to work.
        return _orbit_plan(a, c)


def _orbit_plan(a, c):
    """Select complete physical symmetry orbits, with every member feasible."""
    from .geometry.backplate import mounting_holes
    board = next(i for i in a.instances if i.role == 'backplate')
    board_shape = xy_footprint(a.definition_for(board), board.transform)
    filled_board = Polygon(board_shape.exterior)
    base = instance_bounds(a.definition_for(board), board.transform)[1, 2]
    targets = [i for i in a.instances if _horizontal(i) and i.role in ('armour', 'cap', 'spine', 'closure')]
    by_id = {i.instance_id: i for i in a.instances}
    shapes = {i.instance_id: xy_footprint(a.definition_for(i), i.transform) for i in a.instances}
    bounds = {i.instance_id: instance_bounds(a.definition_for(i), i.transform) for i in a.instances}
    holes = {i.instance_id: [Polygon(r) for r in shapes[i.instance_id].interiors] for i in targets}
    paths = physical_paths(a, c)
    nodes = [(h.x_mm, h.y_mm) for h in mounting_holes(c)]
    matrices = symmetry_matrices(c)
    edge = max(c.mounting.washer_radius_mm + 2, c.grid.hole_diameter_mm / 2 + 7)
    selected = []
    preferred = {}
    if c.style in PLATE_STYLES and c.style != 'laminar':
        from .geometry.figures import preferred_bores
        preferred = preferred_bores(c)
    orbit_name = {'C3': 'threefold ', 'mirror-X': 'mirrored '}.get(symmetry_kind(c), '')
    def occupied(point):
        return next((s for s in selected if Point(s['xy']).distance(point) < 1e-6), None)
    def feasible(target, point):
        pid = target.instance_id
        disk = point.buffer(edge, quad_segs=24)
        if not filled_board.buffer(1e-7).covers(disk) or shapes[pid].distance(point) > 60:
            return None
        if any(disk.intersects(h) for h in holes[pid]
               if abs(h.area - math.pi * (c.grid.hole_diameter_mm / 2) ** 2) >= 1):
            return None
        top = max(bounds[i.instance_id][1, 2] for i in targets
                  if c.style in PLATE_STYLES or i.module_id == target.module_id)
        plates = []
        for other in a.instances:
            oid = other.instance_id
            if other.role == 'backplate' or bounds[oid][0, 2] >= top + 12:
                continue
            shape = shapes[oid]
            share_stack = (other.module_id == target.module_id and other in targets
                           and shape.distance(point) <= 60)
            if other != target and not shape.intersects(disk.buffer(.2)) and not share_stack:
                continue
            if other in targets and (other.module_id == target.module_id or c.style in PLATE_STYLES):
                if shape.distance(point) > 60 or any(disk.intersects(h) for h in holes[oid]
                    if abs(h.area - math.pi * (c.grid.hole_diameter_mm / 2) ** 2) >= 1):
                    return None
                plates.append(oid)
            else:
                return None
        if pid not in plates:
            return None
        # Retained original root stacks have physical plywood spacers and their
        # own shaft; an independent support may not collide with those axes.
        if any(module != target.module_id and point.distance(Point(x, y)) < edge + c.mounting.washer_radius_mm + 1
               for module, _, x, y in a.mounting_grid):
            return None
        previous = occupied(point)
        if previous:
            plates = sorted(set(plates) | set(previous['plate_ids']))
        if any(min(bounds[p][1, 2], bounds[q][1, 2]) - max(bounds[p][0, 2], bounds[q][0, 2]) > 1e-6
               for k, p in enumerate(plates) for q in plates[k + 1:]):
            return None
        return plates
    def on_grid(raw):
        # Only accept an existing actual board bore. Rounding an incompatible
        # 120-degree coordinate onto a nearby hole is explicitly forbidden.
        return next((p for p in nodes if np.linalg.norm(np.array(p) - raw) <= 1e-7), None)
    def _orbit_candidates(meets, requirement, target, path, pkind):
        candidates = []
        for p in nodes:
            point = Point(p)
            if not meets(point):
                continue
            if symmetry_kind(c) == 'mirror-X' and self_mapped(target.instance_id, c) and p[0] > 1e-7:
                continue
            members = {}
            valid = True
            for index, matrix in enumerate(matrices):
                q = on_grid(matrix @ np.array(p))
                partner_id = mapped_id(target.instance_id, c, index)
                if q is None or partner_id not in by_id:
                    valid = False
                    break
                plates = feasible(by_id[partner_id], Point(q))
                if plates is None:
                    valid = False
                    break
                key = tuple(round(v, 7) for v in q)
                if key not in members:
                    members[key] = {'xy': q, 'plate_ids': set(), 'reference_id': partner_id}
                members[key]['plate_ids'].update(plates)
            if not valid:
                continue
            # Every clamped partner and source interference is evaluated,
            # not merely an assumed transform of a good canonical marker.
            if any(any(min(bounds[x][1, 2], bounds[y][1, 2]) - max(bounds[x][0, 2], bounds[y][0, 2]) > 1e-6
                       for k, x in enumerate(sorted(m['plate_ids'])) for y in sorted(m['plate_ids'])[k + 1:])
                   for m in members.values()):
                continue
            goal = .10 if requirement == 'root' else .90 if requirement == 'distal' else .5
            fraction_error = abs(path_fraction(path, pkind, point) - goal)
            offset = c.mounting.bolt_edge_offset_mm
            if offset is None:
                # Figure plates are drawn around chosen bores; others only extend a plate.
                drawn = preferred.get(target.module_id)
                rank = drawn is not None and not any(math.dist(p, q) < 1e-6 for q in drawn)
                cost = (rank, fraction_error, shapes[target.instance_id].distance(point), p)
            else:
                edge_error = abs(signed_edge_distance(shapes[target.instance_id], point) - offset)
                cost = (edge_error, fraction_error, p)
            candidates.append((cost, members))
        return candidates
    from types import SimpleNamespace
    memo = {}
    def enough_wood(definition, transform, xy):
        point = Point(xy)
        shape = xy_footprint(definition, transform)
        bores = [Polygon(r) for r in shape.interiors]
        drilled = next((h for h in bores if h.centroid.distance(point) < 1e-5), None)
        return drilled is not None and min([drilled.distance(shape.exterior),
            *(drilled.distance(h) for h in bores if h != drilled)]) >= 7 - 1e-5
    canonical = [i for i in targets if canonical_id(i.instance_id, c) == i.instance_id]
    canonical.sort(key=lambda i: (-shapes[i.instance_id].area, i.instance_id))
    for target in canonical:
        path, pkind = paths[target.instance_id]
        requirements = ('root', 'distal', 'bend') if c.style == 'layered-creature' and target.module_id != 'head' and path.length > 350 else ('root', 'distal')
        if c.style in ABSTRACT_STYLES and c.mounting.bolt_edge_offset_mm is None:
            # Large abstract plates are drawn with further bores against overhang.
            requirements += tuple(preferred.get(target.module_id, ()))
        for requirement in requirements:
            label = 'spread' if isinstance(requirement, tuple) else requirement
            # An intermediate bend support prefers the middle of the limb, but may
            # move outward when channels/cavities leave no mirrored bore there.
            windows = ((.38, .62), (.30, .70), (.24, .76)) if requirement == 'bend' else (None,)
            window = windows[0]
            def meets(point):
                f = path_fraction(path, pkind, point)
                close = pkind not in ('laminar-medial', 'creature-limb') or path.distance(point) <= 60
                if isinstance(requirement, tuple):
                    return math.dist(requirement, point.coords[0]) < 1e-6
                if requirement == 'bend':
                    return window[0] <= f <= window[1] and close
                return end_covered(path, pkind, point, int(requirement == 'distal'))
            if any(target.instance_id in s['plate_ids'] and meets(Point(s['xy'])) for s in selected):
                continue
            candidates = []
            for window in windows:
                candidates = _orbit_candidates(meets, requirement, target, path, pkind)
                if candidates:
                    break
            if not candidates:
                raise ValueError(f'{target.instance_id}: no {orbit_name}board bore for its {label} clamp; {_hint(c)}')
            # Simulate ALL accepted cuts plus the complete candidate orbit. A
            # pair of individually safe pads/bores can otherwise sever a neck.
            def material_ok(members):
                trial = copy.deepcopy(selected)
                for member in members.values():
                    prior = next((s for s in trial if np.linalg.norm(np.array(s['xy']) - member['xy']) < 1e-7), None)
                    if prior:
                        prior['plate_ids'] = sorted(set(prior['plate_ids']) | member['plate_ids'])
                    else:
                        trial.append({'xy': member['xy'], 'plate_ids': sorted(member['plate_ids'])})
                source = SimpleNamespace(assembly=a, inventory=Inventory(a.definitions, a.instances, {}))
                try:
                    stock = _machined_inventory(source, {'stations': trial}, c, record=False, memo=memo)
                except ValueError:
                    return False
                made = {(d.definition_id, d.revision): d for d in stock.definitions}
                parts = {i.instance_id: i for i in stock.instances}
                for station in trial:
                    for pid in station['plate_ids']:
                        part = parts[pid]
                        key = 'wood', pid, part.revision, tuple(station['xy'])
                        if key not in memo:
                            memo[key] = enough_wood(made[part.definition_id, part.revision], part.transform, station['xy'])
                        if not memo[key]:
                            return False
                return True
            members = next((members for _, members in sorted(candidates, key=lambda item: item[0]) if material_ok(members)), None)
            if members is None:
                raise ValueError(f'{target.instance_id}: every {orbit_name}{label} clamp would sever material; {_hint(c)}')
            orbit_id = f'orbit-{len(selected)}'
            for member in members.values():
                point = Point(member['xy'])
                previous = occupied(point)
                if previous:
                    previous['plate_ids'] = sorted(set(previous['plate_ids']) | member['plate_ids'])
                    continue
                ref = by_id[member['reference_id']]
                local = np.linalg.inv(np.array(ref.transform)) @ np.array((*member['xy'], 0, 1))
                selected.append({'id': f'end-clamp-{len(selected)}', 'module_id': ref.module_id,
                    'reference_id': ref.instance_id, 'reference_xy': local[:2].tolist(),
                    'xy': list(member['xy']), 'plate_ids': sorted(member['plate_ids']),
                    'board_top_mm': float(base), 'orbit_id': orbit_id,
                    'purpose': label})
    # No saved claims are used by the validator; these rows are inspection data.
    spans = []
    for target in targets:
        path, pkind = paths[target.instance_id]
        stations = [s['id'] for s in selected if target.instance_id in s['plate_ids']]
        spans.append({'part_id': target.instance_id, 'path_kind': pkind, 'station_ids': stations})
    return {'revision': REVISION, 'symmetry': symmetry_kind(c), 'stations': selected, 'spans': spans}


def _select_stations(a, c, retained=None, paths=None):
    _arc_cache.clear()
    if paths:
        for path, kind in paths.values():
            if kind == "radial-arc":
                coords = np.asarray(path.coords)
                _arc_cache[id(path)] = (path, np.unwrap(np.arctan2(coords[:, 1], coords[:, 0])))
    board = next(i for i in a.instances if i.role == "backplate")
    board_shape = xy_footprint(a.definition_for(board), board.transform)
    base = instance_bounds(a.definition_for(board), board.transform)[1, 2]
    bores = [_disk(*Polygon(h).centroid.coords[0], c.grid.hole_diameter_mm / 2)
             for h in a.definition_for(board).holes
             if abs(Polygon(h).area - math.pi * (c.grid.hole_diameter_mm / 2) ** 2) < 1]
    filled_board = unary_union([board_shape, *bores])
    shapes = {i.instance_id: xy_footprint(a.definition_for(i), i.transform) for i in a.instances}
    cutouts = {i.instance_id: [Polygon(r) for r in shapes[i.instance_id].interiors]
               for i in a.instances if _horizontal(i)}
    bounds = {i.instance_id: instance_bounds(a.definition_for(i), i.transform) for i in a.instances}
    targets = [i for i in a.instances if _horizontal(i) and i.role in ("armour", "cap", "spine", "closure")]
    washer = c.mounting.washer_radius_mm
    edge = max(washer + 2, c.grid.hole_diameter_mm / 2 + 7)
    reach = 105 if c.style == "radial-weave" else 60
    service = {}
    if c.style == "radial-weave":
        for part in targets:
            region = _vertical_sections(a, part)
            if not region.is_empty:
                prepare(region)
            service[part.instance_id] = region
    for geom in shapes.values():
        prepare(geom)
    for holes in cutouts.values():
        for hole in holes:
            prepare(hole)
    for bore in bores:
        prepare(bore)
    board_cover = filled_board.buffer(1e-6)
    prepare(board_cover)

    reach_cover = {}
    for part in targets:
        cover = _filled(shapes[part.instance_id]).buffer(reach)
        prepare(cover)
        reach_cover[part.instance_id] = cover
    points = [(bore.centroid.x, bore.centroid.y, 0) for bore in bores]
    shared_modules = c.style == "radial-weave" or (c.style in PLATE_STYLES and paths is not None)
    selected = copy.deepcopy(retained) if retained else []
    spans = []
    order = sorted(targets, key=lambda i: ((i.role != "spine") if c.style == "radial-weave" else False, -shapes[i.instance_id].area))
    for target in order:
        shape = shapes[target.instance_id]
        axis, low, high = span_axis(shape)
        length = high - low
        stations = []
        path, kind = paths[target.instance_id] if paths else (None, "planar-spread")
        def fraction_at(point):
            return path_fraction(path, kind, point) if path is not None else (np.dot(point.coords[0], axis) - low) / length
        def covered(point, end):
            return end_covered(path, kind, point, end) if path is not None else (
                fraction_at(point) <= END_LIMIT if end == 0 else fraction_at(point) >= 1 - END_LIMIT)
        for end in (0, 1):
            existing = [p for p in selected if (p["module_id"] == target.module_id or shared_modules)
                        and target.instance_id in p["plate_ids"]
                        and covered(Point(p["xy"]), end)]
            if existing:
                chosen = existing[0]
                stations.append(chosen["id"])
                continue
            round_holes = [h for h in cutouts[target.instance_id]
                           if abs(h.area - math.pi * (c.grid.hole_diameter_mm / 2) ** 2) < 1]
            filled_target = unary_union([shape, *round_holes])
            inset = filled_target.buffer(reach)
            if inset.is_empty:
                raise ValueError(
                    f"{target.instance_id}: no end-clamp edge bearing; change dimensions")
            prepare(inset)
            prepare(filled_target)
            solid_cover = _filled(filled_target).buffer(reach)
            prepare(solid_cover)
            top = max(bounds[part.instance_id][1, 2] for part in targets
                      if shared_modules or part.module_id == target.module_id)
            # Existing universal board bores are the only permitted axes.
            def consider(item, end=end):
                x, y, priority = item
                point = Point(x, y)
                fraction = fraction_at(point)
                if path is not None:
                    if not covered(point, end):
                        return None
                elif not ((-0.15 <= fraction <= END_LIMIT) if end == 0 else
                          (1 - END_LIMIT <= fraction <= 1.15)):
                    return None
                if (c.style == "radial-weave" and point.distance(Point(0, 0))
                        < c.parameters.opening_radius_mm + edge + 2):
                    return None
                if not inset.covers(point):
                    return None
                bearing = _disk(x, y, edge)
                if not solid_cover.covers(point):
                    return None
                # Existing circular bores may be reused; decorative channels may not.
                hole_area = math.pi * (c.grid.hole_diameter_mm / 2) ** 2
                for hole in cutouts[target.instance_id]:
                    if abs(hole.area - hole_area) >= 1 and bearing.intersects(hole):
                        return None
                if not board_cover.covers(bearing):
                    return None
                plates = []
                for other in a.instances:
                    if other.role == "backplate" or bounds[other.instance_id][0, 2] >= top + 12:
                        continue
                    obstacle = shapes[other.instance_id]
                    same_module = (other.module_id == target.module_id and _horizontal(other)
                                   and other in targets)
                    # equals/distance run only when the bore disk misses, as before.
                    if (other != target and not obstacle.intersects(_disk(x, y, edge + .2))
                            and not (same_module and (
                                obstacle.equals(shape)
                                if c.style == "radial-weave"
                                else obstacle.distance(point) <= reach))):
                        continue
                    clamped = (_horizontal(other) and other in targets and (
                        other.module_id == target.module_id or shared_modules))
                    if not clamped:
                        return None
                    if not reach_cover[other.instance_id].covers(point):
                        return None
                    # Neither a slot nor an artistic channel may be covered by a washer.
                    annulus = _disk(x, y, edge).difference(
                        _disk(x, y, c.grid.hole_diameter_mm / 2 + .1))
                    for hole in cutouts[other.instance_id]:
                        if (abs(hole.area - hole_area) >= 1
                                and annulus.intersection(hole).area > 1e-5):
                            return None
                    plates.append(other.instance_id)
                if target.instance_id not in plates:
                    return None
                if service and any(bearing.intersects(service[pid]) for pid in plates):
                    return None
                if c.style != "radial-weave" and any(
                        module != target.module_id
                        and point.distance(Point(hx, hy)) < edge + washer + 1
                        for module, _, hx, hy in a.mounting_grid):
                    return None
                occupied = [p for p in selected if Point(p["xy"]).distance(point) < 2 * edge + 3]
                shared = next((p for p in occupied if Point(p["xy"]).distance(point) < 1e-6), None)
                if occupied and not (shared and (
                        shared_modules or shared["module_id"] == target.module_id)):
                    return None
                if shared:
                    plates = sorted(set(plates) | set(shared["plate_ids"]))
                if any(min(bounds[p][1, 2], bounds[q][1, 2]) - max(bounds[p][0, 2], bounds[q][0, 2])
                       > 1e-6 for index, p in enumerate(plates) for q in plates[index + 1:]):
                    return None
                # Avoid a new bore grazing any existing board bore.
                if any(point.distance(h.centroid) > .01 and point.distance(h) < edge for h in bores):
                    return None
                goal = ((.10 if end == 0 else .90) if path is not None
                        else (.21 if end == 0 else .79))
                rank = priority + (0 if filled_target.covers(bearing) else 2)
                fraction_error = abs(fraction - goal)
                offset = c.mounting.bolt_edge_offset_mm
                if offset is None:
                    return (rank, fraction_error, x, y, plates)
                edge_error = abs(signed_edge_distance(shape, Point(x, y)) - offset)
                return (edge_error, rank, fraction_error, x, y, plates)
            candidates = [item for item in map(consider, points) if item is not None]
            if not candidates:
                raise ValueError(f"{target.instance_id}: no clear clamp near "
                                 f"{'start' if end == 0 else 'end'}; {_hint(c)}")
            _, _, x, y, plates = min(candidates)
            previous = next((p for p in selected if Point(p["xy"]).distance(Point(x, y)) < 1e-6), None)
            chosen = {"id": f"end-clamp-{len(selected)}", "module_id": target.module_id,
                      "reference_id": target.instance_id, "xy": [float(x), float(y)],
                      "plate_ids": plates, "board_top_mm": float(base)}
            local = np.linalg.inv(np.array(target.transform)) @ np.array((x, y, 0, 1))
            chosen["reference_xy"] = local[:2].tolist()
            if previous is not None:
                previous["plate_ids"] = sorted(set(previous["plate_ids"]) | set(plates))
                previous["shared_modules"] = sorted({i.module_id for i in targets if i.instance_id in previous["plate_ids"]})
                chosen = previous
            else:
                selected.append(chosen)
            stations.append(chosen["id"])
        spans.append({"part_id": target.instance_id, "path_kind": kind,
                      "axis_xy": axis.tolist(), "extent_mm": [low, high], "station_ids": stations})
    return {"revision": REVISION, "stations": selected, "spans": spans}


def _vertical_sections(a, slab):
    """Exact XY projection of upright material within a horizontal stock slab."""
    result = []
    bottom = slab.transform[2][3]
    top = bottom + a.definition_for(slab).thickness_mm
    for part in a.instances:
        pose = np.array(part.transform)
        if part.role == "backplate" or abs(pose[2, 1] - 1) > 1e-8:
            continue
        profile = a.definition_for(part)
        cut = profile.polygon.intersection(
            box(-10000, bottom - pose[2, 3], 10000, top - pose[2, 3]))
        pieces = getattr(cut, "geoms", (cut,))
        for piece in pieces:
            if piece.is_empty or piece.area < 1e-6:
                continue
            x0, _, x1, _ = piece.bounds
            corners = [pose @ np.array((x, 0, z, 1)) for x in (x0, x1) for z in (0, profile.thickness_mm)]
            sweep = (0, 10, 40, 80) if ((a.composition or {}).get("family") == "radial-weave-v1"
                         and slab.role == "spine" and part.role == "rib"
                         and part.module_id == slab.module_id) else (0,)
            for distance in sweep:
                shifted = [p[:2] - pose[:2, 0] * distance for p in corners]
                world = MultiPoint(shifted).convex_hull
                inverse = np.linalg.inv(np.array(slab.transform))
                vertices = [inverse @ np.array((x, y, 0, 1)) for x, y in world.exterior.coords]
                result.append(Polygon([v[:2] for v in vertices]))
    return unary_union(result)


def _machined_inventory(source, plan, c, *, record=True, memo=None):
    """Each physical cut gets its own new revision; source templates stay digital.

    ``memo`` lets a station search reuse plates between trials on one assembly. A plate
    depends on its own stations and, for figure styles, on which neighbours are cut.
    """
    memo = {} if memo is None else memo
    a = source.assembly
    definitions, instances, mapping = [], [], {}
    finished = {}
    radius = c.grid.hole_diameter_mm / 2
    cut_parts = [i for i in a.instances
                 if any(i.instance_id in s["plate_ids"] for s in plan["stations"])]
    sections = {}
    for part in cut_parts:
        key = "sections", part.instance_id
        if key not in memo:
            memo[key] = _vertical_sections(a, part)
        sections[part.instance_id] = memo[key]
    levels = {}
    if c.style in FIGURE_LIMITS:
        for part in cut_parts:
            levels.setdefault(part.transform[2][3], []).append(part.instance_id)
    above = {}
    if c.style == "layered-creature" and c.parameters.hollow:
        for module in (a.composition or {}).get("modules", ()):
            above.update(zip(module["plate_ids"], module["plate_ids"][1:]))
    by_id = {i.instance_id: i for i in a.instances}
    for i in a.instances:
        d = a.definition_for(i)
        canonical = canonical_id(i.instance_id, c) if symmetry_kind(c) != 'none' and _horizontal(i) and i.role != 'backplate' else i.instance_id
        if canonical != i.instance_id and canonical in finished:
            source_part = finished[canonical]
            if symmetry_kind(c) == 'C3':
                final = source_part
            else:
                key = "mirrored", i.instance_id, source_part.revision
                if key not in memo:
                    shape = affinity.scale(source_part.polygon, xfact=-1, yfact=1, origin=(0, 0))
                    memo[key] = PartDefinition.from_polygon(i.instance_id + '-supported', shape, d.thickness_mm, d.interfaces, d.kind)
                final = memo[key]
            mapping[i.instance_id] = [final.definition_id, final.revision]
            if final not in definitions:
                definitions.append(final)
            instances.append(replace(i, definition_id=final.definition_id, revision=final.revision))
            finished[i.instance_id] = final
            continue
        stations = tuple(tuple(s["xy"]) for s in plan["stations"] if i.instance_id in s["plate_ids"])
        made = "made", i.instance_id, stations, tuple(levels.get(i.transform[2][3], ()))
        if made in memo:
            final = finished[i.instance_id] = memo[made]
            mapping[i.instance_id] = [final.definition_id, final.revision]
            if (final.definition_id, final.revision) not in {(p.definition_id, p.revision) for p in definitions}:
                definitions.append(final)
            instances.append(replace(i, definition_id=final.definition_id, revision=final.revision))
            continue
        cuts = []
        for s in plan["stations"]:
            if i.instance_id in s["plate_ids"]:
                local = np.linalg.inv(np.array(i.transform)) @ np.array((*s["xy"], 0, 1))
                cuts.append(_disk(*local[:2], radius))
        shape = d.polygon
        obstacles = sections[i.instance_id] if cuts else Polygon()
        beside = Polygon()
        if cuts and c.style in FIGURE_LIMITS:
            # Neighbours on the same level keep a gap; a pad may not grow into them.
            inverse = np.linalg.inv(np.array(i.transform))
            beside = unary_union([
                affinity.affine_transform(xy_footprint(a.definition_for(o), o.transform),
                                          [inverse[0, 0], inverse[0, 1], inverse[1, 0], inverse[1, 1],
                                           inverse[0, 3], inverse[1, 3]])
                for o in cut_parts if o is not i and o.transform[2][3] == i.transform[2][3]]).buffer(1.5)
        # A plate that turns onto itself gets one third of its pads, then two turned copies.
        turned = symmetry_kind(c) == 'C3' and _horizontal(i) and i.role != 'backplate' and self_mapped(i.instance_id, c)
        for s in plan["stations"]:
            if i.instance_id in s["plate_ids"]:
                if turned and round(math.degrees(math.atan2(s["xy"][1], s["xy"][0])) % 360, 6) % 360 >= 120:
                    continue
                local = np.linalg.inv(np.array(i.transform)) @ np.array((*s["xy"], 0, 1))
                point = Point(*local[:2])
                safe = shape.difference(obstacles.buffer(max(c.mounting.washer_radius_mm + 2, radius + 7) + .2))
                if symmetry_kind(c) == 'mirror-X' and self_mapped(i.instance_id, c):
                    safe = safe.intersection(box(-10000, -10000, 0, 10000))
                if safe.is_empty:
                    raise ValueError(i.instance_id + ": no material route for end-clamp pad")
                anchor = nearest_points(point, safe)[1]
                from shapely.geometry import LineString
                pad = LineString([point.coords[0], anchor.coords[0]]).buffer(
                    max(c.mounting.washer_radius_mm + 2, radius + 7), quad_segs=16)
                pad = pad.difference(obstacles.buffer(.1)).difference(beside)
                if turned:
                    pad = unary_union([affinity.rotate(pad, 120 * k, origin=(0, 0)) for k in range(3)])
                shape = shape.union(pad).difference(unary_union([Polygon(h) for h in d.holes]))
        shape = shape.difference(unary_union(cuts)) if cuts else shape
        if cuts and c.style == "radial-weave":
            shape = shape.difference(Point(0, 0).buffer(c.parameters.opening_radius_mm + 2, quad_segs=96))
        if i.instance_id in above:
            shape = hollow_plate(shape, a.definition_for(by_id[above[i.instance_id]]).polygon)
        if symmetry_kind(c) == 'mirror-X' and _horizontal(i) and i.role != 'backplate' and self_mapped(i.instance_id, c):
            half = shape.intersection(box(-10000, -10000, 0, 10000))
            shape = half.union(affinity.scale(half, xfact=-1, yfact=1, origin=(0, 0)))
        # Per-instance revisions are required where identical source profiles get
        # different drilled supports. Never overwrite source geometry in place.
        final = PartDefinition.from_polygon(
            i.instance_id + "-supported", shape, d.thickness_mm, d.interfaces, d.kind,
            include_surfaces=record) if cuts or i.instance_id in above else d
        finished[i.instance_id] = memo[made] = final
        mapping[i.instance_id] = [final.definition_id, final.revision]
        if (final.definition_id, final.revision) not in {(p.definition_id, p.revision) for p in definitions}:
            definitions.append(final)
        instances.append(replace(i, definition_id=final.definition_id, revision=final.revision))
    if not record:
        # Station search only needs the drilled contours, not a saved inventory document.
        return Inventory(tuple(definitions), tuple(instances), None)
    layout = {"support_revision": REVISION, "source_template": source.inventory.to_dict(),
              "plan": plan, "part_mapping": mapping,
              "support_settings": {"grid": asdict(c.grid), "mounting": mounting_settings(c.mounting),
                                   "backplate": asdict(c.backplate), "material": asdict(c.material)}}
    layout["fingerprint"] = digest(layout)
    return Inventory(tuple(definitions), tuple(instances), layout)


def _placed_plan(plan, a):
    result = copy.deepcopy(plan)
    by_id = {i.instance_id: i for i in a.instances}
    for station in result["stations"]:
        ref = by_id[station["reference_id"]]
        point = np.array(ref.transform) @ np.array((*station["reference_xy"], 0, 1))
        station["xy"] = point[:2].tolist()
    return result


def _hardware(a, plan, c):
    """Model every clamp: M6 fastener, washers, nut and cut-to-length metal tubes.

    End clamps come from the plan. Original root bores that no end clamp reuses get the
    same real hardware, so no drilled axis is left without a listed fastener. Plywood
    spacer rings already fill the gaps of creature roots; tubes fill all others.
    Threads and preload are not modeled.
    """
    definitions, instances, connections = list(a.definitions), list(a.instances), list(a.connections)
    by_id = {i.instance_id: i for i in a.instances}
    board = next(i for i in a.instances if i.role == "backplate")
    board_bounds = instance_bounds(a.definition_for(board), board.transform)
    known = {(p.definition_id, p.revision) for p in definitions}

    def clamp(s, plates, filled=()):
        x, y = s["xy"]
        z = board_bounds[1, 2]
        segments = []
        for p in plates:
            low, high = instance_bounds(a.definition_for(p), p.transform)[:, 2]
            for start, end in sorted(filled):
                if start >= z - 1e-6 and end <= low + 1e-6:
                    if start > z + 1e-6:
                        segments.append(("tube", z, start, TUBE_OD_MM / 2, c.grid.hole_diameter_mm / 2))
                    z = end
            if low > z + 1e-6:
                segments.append(("tube", z, low, TUBE_OD_MM / 2, c.grid.hole_diameter_mm / 2))
            z = high
            connections.append(Connection(p.instance_id, board.instance_id, "end-clamp-v1", s["id"]))
        s["top_mm"] = float(z)
        s["tube_lengths_mm"] = [float(end - start) for _, start, end, *_ in segments]
        s["bolt"] = select_bolt(float(z - board_bounds[0, 2]), c.mounting.hardware_outward_mm,
                                c.mounting.rear_clearance_mm)
        segments.extend(bolt_segments(s["bolt"], board_bounds[0, 2], z, c.mounting.washer_radius_mm))
        s["hardware_ids"] = []
        for index, (kind, start, end, outer, inner) in enumerate(segments):
            shape = _disk(0, 0, outer)
            if inner:
                shape = shape.difference(_disk(0, 0, inner))
            name = s["id"] + f"-{kind}-{index}"
            candidate = PartDefinition.from_polygon("hardware-shape", shape, end - start, kind="purchased-hardware")
            d = PartDefinition.from_polygon("hardware-" + candidate.fingerprint[:14], shape, end - start, kind="purchased-hardware")
            if (d.definition_id, d.revision) not in known:
                known.add((d.definition_id, d.revision))
                definitions.append(d)
            pose = ((1, 0, 0, x), (0, 1, 0, y), (0, 0, 1, start), (0, 0, 0, 1))
            instances.append(PartInstance(name, d.definition_id, d.revision, pose, s["module_id"], "mounting-hardware"))
            connections.append(Connection(name, plates[-1].instance_id, "end-clamp-v1", s["id"]))
            s["hardware_ids"].append(name)

    def height(part):
        return part.transform[2][3]

    for s in plan["stations"]:
        plates = sorted([by_id[p] for p in s["plate_ids"]], key=height)
        s["shared_modules"] = sorted({p.module_id for p in plates})
        clamp(s, plates)
    roots = []
    for module, _, x, y in a.mounting_grid:
        axis = Point(x, y)
        if any(Point(s["xy"]).distance(axis) < 1e-6 for s in plan["stations"]):
            continue
        own = [i for i in a.instances if i.module_id == module]
        plates = sorted((i for i in own if _horizontal(i) and i.role in ("armour", "cap", "spine", "closure")
                         and xy_footprint(a.definition_for(i), i.transform).distance(axis)
                         <= c.grid.hole_diameter_mm / 2 + .1), key=height)
        rings = [tuple(instance_bounds(a.definition_for(i), i.transform)[:, 2]) for i in own
                 if i.role == "spacer" and math.hypot(i.transform[0][3] - x, i.transform[1][3] - y) < 1e-6]
        root = {"id": f"root-clamp-{len(roots)}", "module_id": module, "xy": [float(x), float(y)],
                "plate_ids": [p.instance_id for p in plates],
                "plywood_spacers": len(rings)}
        clamp(root, plates, rings)
        roots.append(root)
    # Complete the documented original load graph: caps capture webs; lower armour
    # is clamped on columns; closures are held by the original board bolts.
    for m in (a.composition or {}).get("modules", []):
        cap = m.get("cap_id", m.get("closure_id", m.get("plate_id")))
        if cap:
            for pid in (*m.get("plate_ids", []), *m.get("key_ids", []), *m.get("spine_ids", [])):
                if pid != cap:
                    connections.append(Connection(pid, cap, "end-clamp-v1", "captured-load-path"))
    metadata = {**(a.composition or {}), "end_supports": plan, "root_clamps": roots,
                "universal_backplate": {"standard": "universal-triangular-board-v3",
                    "definition_id": a.definition_for(board).definition_id,
                    "fingerprint": a.definition_for(board).fingerprint,
                    "grid": asdict(c.grid), "backplate": asdict(c.backplate),
                    "stock_mm": c.material.measured_mm,
                    "size_mm": [c.envelope.width_mm, c.envelope.height_mm],
                    "grid_hole_count": len(a.definition_for(board).holes)},
                "support_hardware": {"tube_od_mm": TUBE_OD_MM, "tube_id_mm": c.grid.hole_diameter_mm,
                                     "shaft_diameter_mm": SHAFT_MM, "washer_thickness_mm": WASHER_MM,
                                     "washer_radius_mm": c.mounting.washer_radius_mm,
                                     "nut_height_mm": NUT_MM, "head_height_mm": HEAD_MM,
                                     "material": "rigid metal tube; M6 through bolts with nyloc nuts"}}
    if c.style == "radial-weave":
        for station in plan["stations"]:
            station["replaces_root_references"] = [list(m) for m in a.mounting_grid
                if Point(station["xy"]).distance(Point(m[2], m[3])) < 1e-6]
    # Root envelopes are superseded by the modeled fasteners; rib clips keep theirs.
    bounds = tuple(b for b in a.hardware_bounds if not any(
        math.hypot((b[1] + b[4]) / 2 - x, (b[2] + b[5]) / 2 - y) < 1e-6
        for _, _, x, y in a.mounting_grid))
    return replace(a, definitions=tuple(definitions), instances=tuple(instances),
                   connections=tuple(connections), hardware_bounds=bounds, composition=metadata)


def verify_supports(a, config=None):
    """Check manufactured bores, annular bearings, gap-free columns and graph reachability."""
    issues = []
    plan = (a.composition or {}).get("end_supports")
    if not plan:
        return (Issue("error", "end_support", "separated-end support record missing"),)
    by_id = {i.instance_id: i for i in a.instances}
    width, height, depth = a.envelope_mm
    for part in a.instances:
        bounds = instance_bounds(a.definition_for(part), part.transform)
        if np.any(bounds[0] < np.array((-width / 2, -height / 2, 0)) - 1e-6) or np.any(bounds[1] > np.array((width / 2, height / 2, depth)) + 1e-6):
            issues.append(Issue("error", "support_envelope", "finished part or clamp hardware exceeds envelope", (part.instance_id,)))
    board = next(i for i in a.instances if i.role == "backplate")
    standard = (a.composition or {}).get("universal_backplate", {})
    if a.definition_for(board).fingerprint != standard.get("fingerprint"):
        issues.append(Issue("error", "support_grid", "manufactured universal board revision differs"))
    if config is None:
        from .config import config_from_dict
        values = (a.composition or {}).get("support_config")
        config = config_from_dict(values) if values else None
    paths = physical_paths(a, config) if config is not None else {}
    washer = config.mounting.washer_radius_mm if config is not None else 9
    if not paths:
        issues.append(Issue("error", "end_support_path", "configuration required for independent physical path audit"))
    for pid, (path, kind) in paths.items():
        matching = [s for s in plan["stations"] if pid in s["plate_ids"]]
        fractions = sorted(path_fraction(path, kind, Point(s["xy"])) for s in matching)
        if not (any(end_covered(path, kind, Point(s["xy"]), 0) for s in matching)
                and any(end_covered(path, kind, Point(s["xy"]), 1) for s in matching)):
            issues.append(Issue("error", "end_support_path", "supports miss the real root or distal path region", (pid,)))
        for span in plan["spans"]:
            if span["part_id"] == pid:
                span["path_kind"] = kind
                span["path_length_mm"] = path.length
                span["placed_station_fractions"] = [float(f) for f in fractions]
                span["path_endpoints_mm"] = [list(path.coords[0]), list(path.coords[-1])]
    clamps = [*plan["stations"], *(a.composition or {}).get("root_clamps", ())]
    axes = [Point(s["xy"]) for s in clamps]
    for module, _, x, y in a.mounting_grid:
        if not any(axis.distance(Point(x, y)) < 1e-6 for axis in axes):
            issues.append(Issue("error", "root_hardware", "drilled root bore has no modeled fastener", (module,)))
    board_low, board_high = instance_bounds(a.definition_for(board), board.transform)[:, 2]
    for s in clamps:
        x, y = s["xy"]
        for pid in (board.instance_id, *s["plate_ids"]):
            p = by_id.get(pid)
            if p is None:
                issues.append(Issue("error", "support_bore", "missing clamped part", (pid,)))
                continue
            shape = xy_footprint(a.definition_for(p), p.transform)
            bore = _disk(x, y, 3.01)
            bearing = _disk(x, y, washer).difference(_disk(x, y, 3.35))
            if shape.intersection(bore).area > 1e-5 or bearing.difference(shape).area > 1e-4:
                issues.append(Issue("error", "support_bore", "unaligned bore or missing washer bearing", (pid,)))
            point = Point(x, y)
            holes = [Polygon(r) for r in shape.interiors]
            drilled = [h for h in holes if h.centroid.distance(point) < 1e-5]
            if drilled:
                h = drilled[0]
                gaps = [h.distance(shape.exterior), *(h.distance(other) for other in holes if other != h)]
                if min(gaps) < 7 - 1e-5:
                    issues.append(Issue("error", "support_web", "finished bore ligament below 7 mm", (pid,)))
        tubes = []
        for hid in s.get("hardware_ids", []):
            p = by_id.get(hid)
            if p is None:
                issues.append(Issue("error", "support_hardware", "missing support hardware", (hid,)))
                continue
            b = instance_bounds(a.definition_for(p), p.transform)
            if np.linalg.norm(np.array(p.transform)[:2, 3] - (x, y)) > 1e-6:
                issues.append(Issue("error", "support_hardware", "hardware axis misaligned", (hid,)))
            if "-tube-" in hid:
                tubes.append((b[0, 2], b[1, 2]))
            if "-shaft-" in hid:
                if (b[0, 2] > board_low - WASHER_MM + 1e-6
                        or b[1, 2] < s["top_mm"] + FRONT_HARDWARE_MM - 1e-6):
                    issues.append(Issue("error", "support_hardware", "shaft does not span complete clamp stack", (hid,)))
        plates = sorted([by_id[p] for p in s["plate_ids"] if p in by_id], key=lambda p: p.transform[2][3])
        if s.get("plywood_spacers"):
            # Creature roots use cut plywood rings instead of tubes in these gaps.
            tubes.extend(tuple(instance_bounds(a.definition_for(i), i.transform)[:, 2]) for i in a.instances
                         if i.role == "spacer" and i.module_id == s["module_id"]
                         and math.hypot(i.transform[0][3] - x, i.transform[1][3] - y) < 1e-6)
        end = board_high
        for p in plates:
            b = instance_bounds(a.definition_for(p), p.transform)
            for lo, hi in sorted(tubes):
                if abs(lo - end) < 1e-6 and hi <= b[0, 2] + 1e-6:
                    end = hi
            if b[0, 2] > end + 1e-6:
                issues.append(Issue("error", "support_column", "unfilled compression gap", (p.instance_id,)))
            end = b[1, 2]
    wood = [i for i in a.instances if i.role != "mounting-hardware"]
    wood_shapes = {i.instance_id: xy_footprint(a.definition_for(i), i.transform) for i in wood}
    wood_bounds = {i.instance_id: instance_bounds(a.definition_for(i), i.transform) for i in wood}
    for h in (i for i in a.instances if i.role == "mounting-hardware"):
        hb = instance_bounds(a.definition_for(h), h.transform)
        hs = xy_footprint(a.definition_for(h), h.transform)
        for w in wood:
            wb = wood_bounds[w.instance_id]
            if min(hb[1, 2], wb[1, 2]) - max(hb[0, 2], wb[0, 2]) > 1e-6 and hs.intersection(wood_shapes[w.instance_id]).area > 1e-5:
                issues.append(Issue("error", "support_collision", "support hardware crosses manufactured material", (h.instance_id, w.instance_id)))
    # Original source root shafts also need actual universal bores; their
    # presence cannot be excused by correctly aligned added end clamps.
    board_shape = xy_footprint(a.definition_for(board), board.transform)
    for module, _, x, y in a.mounting_grid:
        holes = [Polygon(r) for r in board_shape.interiors]
        if not any(h.centroid.distance(Point(x, y)) < 1e-7 for h in holes):
            issues.append(Issue("error", "support_grid", "original root has no universal board bore", (module,)))
    # Every board station must coincide with the same pre-existing coarse grid.
    for s in plan["stations"]:
        g = standard.get("grid", {})
        if g:
            x, y = s["xy"]
            row = round((y - g["origin_y_mm"]) / g["pitch_y_mm"])
            shift = g["origin_x_mm"] + (row % 2) * g["offset_mm"]
            column = round((x - shift) / g["pitch_x_mm"])
            if abs(x - (shift + column * g["pitch_x_mm"])) > 1e-6 or abs(y - (g["origin_y_mm"] + row * g["pitch_y_mm"])) > 1e-6:
                issues.append(Issue("error", "support_grid", "support axis is off the universal hole grid", (s["id"],)))
        shape = xy_footprint(a.definition_for(board), board.transform)
        if shape.intersection(_disk(*s["xy"], 3.01)).area > 1e-5:
            issues.append(Issue("error", "support_grid", "support has no universal board bore", (s["id"],)))
    graph = {name: set() for name in by_id}
    for connection in a.connections:
        if connection.a in graph and connection.b in graph:
            graph[connection.a].add(connection.b)
            graph[connection.b].add(connection.a)
    reached, todo = set(), [board.instance_id]
    while todo:
        name = todo.pop()
        if name not in reached:
            reached.add(name)
            todo.extend(graph[name] - reached)
    for missing in set(by_id) - reached:
        issues.append(Issue("error", "floating_part", "no connection path to backplate", (missing,)))
    plan["all_parts_reach_backplate"] = not bool(set(by_id) - reached)
    if config is not None:
        from .geometry.symmetry import verify_symmetry
        issues.extend(verify_symmetry(a, config))
    return tuple(issues)


def _new_material_issues(before, after):
    """Only changed construction regions need new solid-kernel collision checks."""
    old = {i.instance_id: i for i in before.instances}
    wooden = [i for i in after.instances if i.role != "mounting-hardware"]
    shapes = {i.instance_id: xy_footprint(after.definition_for(i), i.transform) for i in wooden}
    bounds = {i.instance_id: instance_bounds(after.definition_for(i), i.transform) for i in wooden}
    checked, issues = set(), []
    for part in wooden:
        if not _horizontal(part):
            continue
        previous = old[part.instance_id]
        added = shapes[part.instance_id].difference(xy_footprint(before.definition_for(previous), previous.transform))
        if added.area < 1e-6:
            continue
        pb = bounds[part.instance_id]
        for other in wooden:
            pair = tuple(sorted((part.instance_id, other.instance_id)))
            ob = bounds[other.instance_id]
            if (other == part or pair in checked or
                    min(pb[1, 2], ob[1, 2]) - max(pb[0, 2], ob[0, 2]) <= 1e-6 or
                    added.intersection(shapes[other.instance_id]).area <= 1e-6):
                continue
            checked.add(pair)
            if overlap_volume(after.definition_for(part), part.transform,
                              after.definition_for(other), other.transform) > 1e-5:
                issues.append(Issue("error", "support_pad_collision", "new construction pad crosses another cut", pair))
    return tuple(issues)


def _prepare_source(source, c):
    """Universal stock board; laminar plates use grid clamps instead of unique seats."""
    from .geometry.backplate import generate_backplate
    board = generate_backplate(c).definitions[0]
    definitions = [d for d in source.assembly.definitions if d.kind != "backplate"]
    definitions.append(board)
    instances = [replace(i, definition_id=board.definition_id, revision=board.revision)
                 if i.role == "backplate" else i for i in source.assembly.instances]
    metadata = copy.deepcopy(source.assembly.composition)
    connections = list(source.assembly.connections)
    hardware, mounts = source.assembly.hardware_bounds, source.assembly.mounting_grid
    if c.style == "radial-weave":
        levels = {m["module_id"]: m["level"] for m in metadata["modules"]}
        for index, i in enumerate(instances):
            if i.role != "rib" or levels[i.module_id] != "low":
                continue
            old_part = source.assembly.definition_for(i)
            clipped = old_part.polygon.intersection(box(-1000, -1000, 1000, 70)).union(box(-32, 70, -20, 70 + old_part.thickness_mm))
            part = PartDefinition.from_polygon(i.instance_id + "-captured-profile", clipped,
                                               old_part.thickness_mm, old_part.interfaces, old_part.kind)
            definitions.append(part)
            instances[index] = replace(i, definition_id=part.definition_id, revision=part.revision)
        used = {(i.definition_id, i.revision) for i in instances}
        definitions = [d for d in definitions if (d.definition_id, d.revision) in used]
    if c.style in PLATE_STYLES:
        from .organism_assembly import plates
        lobes = {lobe.name + "-plate": lobe for lobe in plates(c)}
        definitions = [board]
        instances = [i for i in instances if i.role != "register"]
        for index, i in enumerate(instances):
            if i.role == "backplate":
                continue
            canonical = canonical_id(i.instance_id, c) if symmetry_kind(c) == 'C3' else i.instance_id
            d = PartDefinition.from_polygon(canonical + "-grid-clamped", lobes[canonical].shape,
                                            c.material.measured_mm, kind="armour")
            if d not in definitions:
                definitions.append(d)
            pose = np.array(i.transform)
            if symmetry_kind(c) == 'C3' and not self_mapped(i.instance_id, c):
                sector = int(i.module_id.rsplit('-', 1)[1]) // (orbit_count(c) // 3)
                pose[:2, :2] = symmetry_matrices(c)[sector]
            instances[index] = replace(i, definition_id=d.definition_id, revision=d.revision, transform=pose)
        connections, hardware, mounts = [], (), ()
        for m in metadata["modules"]:
            m["roots"], m["web_ids"], m["slot_polygons"] = [], [], []
        metadata["construction"] = {"plywood_parts": len(instances), "spacers": 0, "retainers": 0,
                                    "mounting": "two separated universal-grid tube clamps per plate"}
    a = replace(source.assembly, definitions=tuple(definitions), instances=tuple(instances),
                connections=tuple(connections), hardware_bounds=hardware, mounting_grid=mounts,
                composition=metadata)
    # Remove only source checks whose scope was intentionally the family-specific
    # through-board void, now replaced by universal stock. Deco apertures stay open.
    errors = tuple(i for i in source.report.issues if not (
        i.code in ("central_opening", "eye_channel") and "backplate" in i.message))
    return replace(source, assembly=a, report=replace(source.report, issues=errors))


def supported_build(c, inventory, assemble_source):
    if not 6.2 <= c.grid.hole_diameter_mm <= 7:
        raise ValueError("separated-end M6 clamps require board bores 6.2..7 mm; change hardware design/new cuts")
    if inventory is None:
        source = _prepare_source(assemble_source(c), c)
        plan = _plan(source.assembly, c)
        physical = _machined_inventory(source, plan, c)
    else:
        inventory = Inventory.from_dict(inventory.to_dict())
        layout = pickle.loads(pickle.dumps(inventory.layout))
        if not isinstance(layout, dict) or layout.get("support_revision") not in COMPATIBLE_REVISIONS:
            raise ValueError("inventory predates separated-end support machining; requires new cuts")
        fingerprint = layout.pop("fingerprint", None)
        if digest(layout) != fingerprint:
            raise ValueError("stale support inventory layout fingerprint")
        if layout["support_settings"] != {"grid": asdict(c.grid), "mounting": mounting_settings(c.mounting),
                                           "backplate": asdict(c.backplate), "material": asdict(c.material)}:
            raise ValueError("manufactured support hardware/board settings differ; requires new cuts")
        expected = layout["part_mapping"]
        if {i.instance_id: [i.definition_id, i.revision] for i in inventory.instances} != expected:
            raise ValueError("missing or stale manufactured support inventory")
        source_roles = {i["instance_id"]: (i["role"], i["module_id"], i.get("station_id"))
                        for i in layout["source_template"]["instances"]}
        if any((i.role, i.module_id, i.station_id) != source_roles.get(i.instance_id)
               for i in inventory.instances):
            raise ValueError("stale manufactured inventory role or ownership")
        source = _prepare_source(assemble_source(c, Inventory.from_dict(layout["source_template"])), c)
        physical = inventory
        plan = _placed_plan(layout["plan"], source.assembly)
    mapping = physical.layout["part_mapping"]
    instances = tuple(replace(i, definition_id=mapping[i.instance_id][0], revision=mapping[i.instance_id][1])
                      for i in source.assembly.instances)
    a = replace(source.assembly, definitions=physical.definitions, instances=instances)
    a = _hardware(a, copy.deepcopy(plan), c)
    a = replace(a, composition={**a.composition, "support_config": c.to_dict()})
    evidence_issues = ()
    if c.style == "radial-weave":
        from .weave_assembly import weave_evidence
        metadata, evidence_issues = weave_evidence(a, source.report)
        a = replace(a, composition=metadata)
    support_issues = verify_supports(a)
    if inventory is not None and any(i.code == "end_support_path" for i in support_issues):
        raise ValueError("saved stock lacks real root/distal path supports; requires new cuts")
    issues = (*support_issues, *_new_material_issues(source.assembly, a), *evidence_issues)
    report = replace(source.report, issues=(*source.report.issues, *issues))
    return replace(source, assembly=a, fabrication_parts=physical.definitions, report=report,
                   inventory=physical,
                   warnings=(*source.warnings, "Separated-end M6 clamp tubes are specified geometry."))
