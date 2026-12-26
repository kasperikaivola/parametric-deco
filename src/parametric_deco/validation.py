"""Solid interference and bounded, explicitly non-exhaustive motion checks."""

from itertools import combinations

import numpy as np
from shapely.geometry import MultiPoint
from shapely import affinity

from .cad import overlap_volume
from .model import Issue, ValidationReport


def _placed(definition, transform, kind, compute):
    """Result for this part in this pose, computed once. Poses are nested tuples."""
    if type(transform) is not tuple:
        return compute(definition, transform)
    key = kind, transform
    found = definition.placements.get(key)
    if found is None:
        found = definition.placements[key] = compute(definition, transform)
    return found


def instance_bounds(definition, transform):
    """Lowest and highest corner, 2 x 3. The array is shared and read-only."""
    return _placed(definition, transform, "bounds", _bounds)


def xy_footprint(definition, transform):
    return _placed(definition, transform, "footprint", _footprint)


def _bounds(definition, transform):
    coordinates = [(*p, z, 1) for z in (0, definition.thickness_mm) for p in definition.outer]
    vertices = (np.asarray(transform) @ np.asarray(coordinates).T).T[:, :3]
    result = np.array((vertices.min(axis=0), vertices.max(axis=0)))
    result.flags.writeable = False
    return result


def _footprint(definition, transform):
    t = np.asarray(transform)
    if abs(t[2, 2]) > 1 - 1e-9:
        return affinity.affine_transform(
            definition.polygon, [t[0, 0], t[0, 1], t[1, 0], t[1, 1], t[0, 3], t[1, 3]]
        )
    vertices = np.array(
        [(*p, z, 1) for p in definition.outer for z in (0, definition.thickness_mm)]
    )
    return MultiPoint((vertices @ t.T)[:, :2]).convex_hull


def boxes_overlap(a, b, tolerance=1e-7):
    a, b = (v.tolist() if isinstance(v, np.ndarray) else v for v in (a, b))
    return all(min(a[1][n], b[1][n]) - max(a[0][n], b[0][n]) > tolerance for n in range(3))


def validate_assembly(assembly):
    issues = []
    ids = [i.instance_id for i in assembly.instances]
    if len(ids) != len(set(ids)):
        issues.append(
            Issue("error", "duplicate_instance", "duplicate physical instance assignment")
        )
    definitions, bounds, footprints = {}, {}, {}
    for inst in assembly.instances:
        try:
            definition = assembly.definition_for(inst)
        except ValueError as e:
            issues.append(Issue("error", "unknown_revision", str(e), (inst.instance_id,)))
            continue
        definitions[inst.instance_id] = definition
        bounds[inst.instance_id] = instance_bounds(definition, inst.transform)
        footprints[inst.instance_id] = xy_footprint(definition, inst.transform)
    w, h, d = assembly.envelope_mm
    for name, b in list(bounds.items()) + [
        (f"hardware-{index}", np.array((v[1:4], v[4:7])))
        for index, v in enumerate(assembly.hardware_bounds)
    ]:
        if np.any(b[0] < np.array((-w / 2, -h / 2, 0)) - 1e-6) or np.any(
            b[1] > np.array((w / 2, h / 2, d)) + 1e-6
        ):
            issues.append(Issue("error", "envelope", f"{name} exceeds total envelope", (name,)))
    for a, b in combinations(assembly.instances, 2):
        if a.instance_id not in bounds or b.instance_id not in bounds:
            continue
        if (
            boxes_overlap(bounds[a.instance_id], bounds[b.instance_id])
            and footprints[a.instance_id].intersection(footprints[b.instance_id]).area > 1e-9
        ):
            volume = overlap_volume(
                definitions[a.instance_id], a.transform, definitions[b.instance_id], b.transform
            )
            if volume > 1e-5:
                issues.append(
                    Issue(
                        "error",
                        "interference",
                        f"{volume:.6g} mm³ unwanted overlap",
                        (a.instance_id, b.instance_id),
                    )
                )
    # Candidate family requires immediate +Z restraint by a real closure, including
    # loaded assemblies whose inventory compatibility checks may have been bypassed.
    for rib in (i for i in assembly.instances if i.role == "rib" and i.instance_id in definitions):
        covers = [
            i
            for i in assembly.instances
            if i.role == "closure" and i.module_id == rib.module_id and i.instance_id in definitions
        ]
        transform = np.array(rib.transform)
        family = (
            definitions[rib.instance_id].interfaces[0].family
            if definitions[rib.instance_id].interfaces
            else ""
        )
        radial = family.startswith("radial-slide-")
        if radial:
            transform[:3, 3] -= np.array(rib.transform)[:3, 0]
        else:
            transform[2, 3] += 1.0
        if (
            len(covers) != 1
            or overlap_volume(
                definitions[rib.instance_id],
                transform,
                definitions[covers[0].instance_id],
                covers[0].transform,
            )
            <= 1e-5
        ):
            issues.append(
                Issue(
                    "error",
                    "closure_retention",
                    "documented 1 mm withdrawal is not blocked by its manufactured closure",
                    (rib.instance_id,),
                )
            )
    # Roots need a known connection endpoint, station and family, even for loaded assemblies.
    by_id = {i.instance_id: i for i in assembly.instances}
    for connection in assembly.connections:
        if connection.a not in by_id or connection.b not in by_id:
            issues.append(Issue("error", "connection", "unknown connection endpoint"))
            continue
        if connection.family not in (
            "upper-closure-v1",
            "radial-capture-v1",
            "creature-root-clamp-v1",
            "end-clamp-v1",
        ):
            station_ids = {s.station_id for s in definitions[connection.b].interfaces}
            if connection.station_id not in station_ids:
                issues.append(Issue("error", "station", "unavailable station", (connection.a,)))
    # Root bolts are removed before these checks. Backing is behind extraction direction.
    for module_id, direction, steps in assembly.extraction_paths:
        blocked = set()
        # End clamps/tubes are removed in the documented service sequence before
        # any wooden module extraction, including shared radial stack hardware.
        movers = [i for i in assembly.instances if i.module_id == module_id
                  and i.role != "mounting-hardware"]
        obstacles = [i for i in assembly.instances if i.module_id not in (module_id, "backing")
                     and i.role != "mounting-hardware"]
        for mover in movers:
            for obstacle in obstacles:
                if obstacle.module_id in blocked:
                    continue
                if direction[0] == direction[1] == 0 and (
                    footprints[mover.instance_id]
                    .intersection(footprints[obstacle.instance_id])
                    .area
                    <= 1e-9
                ):
                    continue
                for distance in steps:
                    transform = np.array(mover.transform)
                    transform[:3, 3] += np.array(direction) * distance
                    bb = bounds[mover.instance_id] + np.array(direction) * distance
                    if (
                        boxes_overlap(bb, bounds[obstacle.instance_id])
                        and overlap_volume(
                            definitions[mover.instance_id],
                            transform,
                            definitions[obstacle.instance_id],
                            obstacle.transform,
                        )
                        > 1e-5
                    ):
                        blocked.add(obstacle.module_id)
                        break
        if blocked:
            issues.append(
                Issue(
                    "warning",
                    "extraction_dependency",
                    f"{module_id}: remove {', '.join(sorted(blocked))} first (sampled +Z path)",
                    (module_id, *sorted(blocked)),
                )
            )
    return ValidationReport(tuple(issues))
