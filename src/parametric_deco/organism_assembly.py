"""Canonical layered lobes and immutable inventory for direct grid tube clamps."""

from dataclasses import asdict
import json
import math
import numpy as np
from shapely import affinity, bounds as geometry_bounds, distance as geometry_distance
from shapely.geometry import Point, Polygon, box
from shapely.ops import unary_union
from .config import ABSTRACT_STYLES, mounting_settings, validate_config
from .cad import overlap_volume
from .geometry.backplate import envelope_stretch, outline_revision
from .geometry.organism import anatomy, anatomy_adjustments
from .model import (
    Assembly,
    BuildResult,
    Connection,
    Inventory,
    PartDefinition,
    PartInstance,
    ValidationReport,
    Issue,
    digest,
)
from .validation import validate_assembly, instance_bounds, xy_footprint

FAMILY = "laminar-organism-v2"
FAMILIES = {"laminar": FAMILY, "mandala": "lotus-mandala-v1", "moth": "layered-moth-v1",
            "strata": "contour-strata-v1", "shards": "fractured-shards-v1",
            "vortex": "blade-vortex-v1", "moire": "moire-discs-v1"}


def plates(c):
    """Uncut plates of any plate style, in assembly order."""
    if c.style == "laminar":
        return anatomy(c)
    from .geometry.figures import figure
    return figure(c)


def _content_intervals(c, modules):
    """Path interval of every plate; symmetric partners pulse together."""
    names = [m["module_id"] for m in modules]
    if c.style == "laminar":
        return {name: (n / len(names), (n + 1) / len(names)) for n, name in enumerate(names)}
    if c.style == "shards":
        # One shard after another, outward from the impact as they are numbered; a core
        # lights up together with the shard below it.
        order = sorted({name.rsplit("-", 1)[1] for name in names}, key=int)
        stem = {name: name.rsplit("-", 1)[1] for name in names}
    elif c.style in ABSTRACT_STYLES:
        # Layer by layer from the board to the front.
        height = {m["module_id"].rsplit("-", 1)[0] if c.style != "moire" else m["module_id"]:
                  m["z_mm"] for m in modules}
        order = sorted(height, key=lambda key: (height[key], key))
        stem = {name: name if name in height else name.rsplit("-", 1)[0] for name in names}
    elif c.style == "mandala":
        # From the rosette outward through the rings.
        order = ["rosette", *(f"tier{n}" for n in range(c.parameters.tiers, 0, -1))]
        stem = {name: name.rsplit("-", 1)[0] for name in names}
    else:
        order = ["body", "fore", "hind"]
        stem = {name: "body" if name.startswith("body") else name[:4] for name in names}
    return {name: (order.index(stem[name]) / len(order), (order.index(stem[name]) + 1) / len(order))
            for name in names}


def signature(c):
    return digest(
        {
            "family": FAMILIES[c.style],
            "backing_design": "common-polygon-v1",
            "backplate": asdict(c.backplate),
            "organism": asdict(c.parameters),
            "size": asdict(c.envelope),
            "stock_mm": c.material.measured_mm,
            "clearance_mm": c.material.clearance_mm,
            "bore_mm": c.grid.hole_diameter_mm,
            "mounting": mounting_settings(c.mounting),
            **outline_revision(c),
            # Free layouts are now fitted to the board outline, so earlier cuts differ.
            **({"layout_fit": "board-outline-v1"} if getattr(c.parameters, "symmetry", "") == "none" else {}),
        }
    )


def pose2(center, angle, z):
    co, si = math.cos(angle), math.sin(angle)
    return (
        (co, -si, 0, float(center[0])),
        (si, co, 0, float(center[1])),
        (0, 0, 1, float(z)),
        (0, 0, 0, 1),
    )


def map_shape(shape, pose):
    p = np.asarray(pose)
    return affinity.affine_transform(shape, [p[0, 0], p[0, 1], p[1, 0], p[1, 1], p[0, 3], p[1, 3]])


def guard_slots(shape, slots, holes=(), margin=7):
    """Actual outline, other holes and neighboring slot edge-to-edge margins."""
    for k, slot in enumerate(slots):
        if not shape.buffer(1e-7).covers(slot.buffer(margin)):
            raise ValueError(f"slot {k}: requires {margin} mm outline bearing")
        for other in (*slots[k + 1 :], *holes):
            if slot.distance(other) < margin - 1e-7:
                raise ValueError(f"slot {k}: neighboring slot/hole margin below {margin} mm")


def neck_check(shape, width=8):
    """Conservative morphological neck test, independent of CAD validity.

    Erosion must leave one core; opening loss is limited to rounded tips and corners.
    Closed slot/hole ligaments are checked separately with exact distances.
    """
    core = shape.buffer(-width / 2, quad_segs=8)
    if core.is_empty or core.geom_type != "Polygon":
        raise ValueError(f"material neck below {width} mm or disconnected eroded core")
    if shape.difference(core.buffer(width / 2 + 0.3)).area > max(20, shape.area * 0.015):
        raise ValueError(f"excess material in features below {width} mm")


def _min_pair_gap(holes):
    """Exact closest hole pair. A pair farther than the best gap in bounding-box
    distance cannot beat that gap, so the search stops once the boxes are wider."""
    count = len(holes)
    if count < 2:
        return None
    minx, miny, maxx, maxy = np.asarray(geometry_bounds(np.asarray(holes, dtype=object))).T
    dx = np.maximum(0, np.maximum(minx[:, None] - maxx[None, :], minx[None, :] - maxx[:, None]))
    dy = np.maximum(0, np.maximum(miny[:, None] - maxy[None, :], miny[None, :] - maxy[:, None]))
    bbox = np.hypot(dx, dy)
    np.fill_diagonal(bbox, np.inf)
    left, right = np.triu_indices(count, 1)
    best = np.inf
    for index in np.argsort(bbox[left, right], kind="stable"):
        i, j = int(left[index]), int(right[index])
        if bbox[i, j] >= best:
            break
        gap = holes[i].distance(holes[j])
        if gap < best:
            best = gap
    return float(best)


def cut_ligaments(shape, minimum):
    """Exact hole-to-outline and hole-to-hole material distances in finished cuts."""
    holes = [Polygon(ring) for ring in shape.interiors]
    if not holes:
        return None
    outline = float(np.min(geometry_distance(np.asarray(holes, dtype=object), shape.exterior)))
    pair = _min_pair_gap(holes)
    value = outline if pair is None else min(outline, pair)
    if value < minimum - 1e-6:
        raise ValueError(f"finished-cut ligament {value:.3f} mm below {minimum:g} mm")
    return value


def support_layout(lobe, lobes, c, used):
    t, fit = c.material.measured_mm, c.material.clearance_mm
    local_slots = [
        box(x - (t + fit) / 2, -7 - fit / 2, x + (t + fit) / 2, 7 + fit / 2) for x in (-12, 12)
    ]
    local_holes = [Point(0, y).buffer(c.grid.hole_diameter_mm / 2, quad_segs=16) for y in (-14, 14)]
    # Candidate positions derive from the actual material, not a coordinate palette.
    x0, y0, x1, y1 = lobe.shape.bounds
    points = [Point(x, y) for x in np.linspace(x0, x1, 32) for y in np.linspace(y0, y1, 32)]
    points.extend(Point(p) for p in lobe.path)
    points = sorted(
        (p for p in points if lobe.shape.contains(p)),
        key=lambda p: (-p.distance(lobe.shape.boundary), p.x, p.y),
    )
    for point in points:
        distances = np.linalg.norm(lobe.path - (point.x, point.y), axis=1)
        index = int(distances.argmin())
        direction = lobe.path[min(index + 1, len(lobe.path) - 1)] - lobe.path[max(index - 1, 0)]
        for angle in (math.atan2(direction[1], direction[0]), 0, math.pi / 2):
            pose = pose2((point.x, point.y), angle, lobe.z)
            slots = [map_shape(s, pose) for s in local_slots]
            holes = [map_shape(h, pose) for h in local_holes]
            try:
                guard_slots(lobe.shape, slots, holes)
            except ValueError:
                continue
            bearings = [
                map_shape(Point(0, y).buffer(c.mounting.washer_radius_mm), pose) for y in (-14, 14)
            ]
            if not all(lobe.shape.covers(b) for b in bearings):
                continue
            feet = [map_shape(box(x - t / 2, -15, x + t / 2, 15), pose) for x in (-12, 12)]
            corridor = unary_union([*feet, *bearings])
            if any(
                corridor.intersects(other.shape)
                for other in lobes
                if other.name != lobe.name
                and other.z < lobe.z + t + c.mounting.hardware_outward_mm + 2
            ):
                continue
            if any(corridor.buffer(2).intersects(region) for region in used):
                continue
            return pose, slots, holes, feet, bearings, corridor
    raise ValueError(
        f"{lobe.name}: no substantial unobstructed trestle mounting patch; "
        "increase size, reduce secondary lobes, or change composition/style"
    )


def manufacture(c):
    from .geometry.backplate import generate_backplate
    lobes = plates(c)
    t = c.material.measured_mm
    board = generate_backplate(c).definitions[0]
    definitions, instances, modules = [board], [], []
    for lobe in lobes:
        try:
            neck_check(lobe.shape, 10)
            cut_ligaments(lobe.shape, 7)
        except ValueError as error:
            hint = {"mandala": "raise petal_width or the envelope size, or lower openwork",
                    "moth": "raise the envelope size, or lower veins or cross_veins",
                    "strata": "change seed, or lower ruggedness or peaks",
                    "shards": "lower shards, facet_ribs or irregularity",
                    "vortex": "raise blade_width or the envelope size, or lower slits or arms",
                    "moire": "raise bar_mm or pitch_mm"}.get(
                        c.style, "raise swelling or the envelope size, or lower focal_count, "
                                 "channels or curvature")
            raise ValueError(f"{lobe.name}: {error}; {hint}") from None
        pid = lobe.name + "-plate"
        part = PartDefinition.from_polygon("flow-" + pid, lobe.shape, t, kind="armour")
        definitions.append(part)
        instances.append(PartInstance(pid, part.definition_id, part.revision, pose2((0, 0), 0, lobe.z), lobe.name, "armour"))
        modules.append({"module_id": lobe.name, "plate_id": pid, "roots": [], "web_ids": [], "slot_polygons": [],
                        "z_mm": lobe.z, "height_mm": lobe.z - c.mounting.rear_clearance_mm - t,
                        "tier": lobe.tier, "minimum_cut_ligament_mm": None})
    instances.append(PartInstance("backplate", board.definition_id, board.revision, pose2((0, 0), 0, c.mounting.rear_clearance_mm), "backing", "backplate"))
    layout = {"family": FAMILIES[c.style], "manufacturing_request": signature(c), "modules": modules,
              "removal_order": [lobe.name for lobe in sorted(lobes, key=lambda lobe: -lobe.z)],
              "templates": [asdict(i) for i in instances]}
    layout["fingerprint"] = digest(layout)
    return tuple(definitions), tuple(instances), layout


def verify_organism(a):
    if (a.composition or {}).get("end_supports"):
        from .supports import verify_supports
        return ValidationReport(verify_supports(a))
    """Recheck actual manufactured bearing/slots/supports, including loaded geometry."""
    issues = []
    try:
        metadata = a.composition
        if metadata.get("family") not in FAMILIES.values():
            raise ValueError("flow family metadata required")
        by_id = {i.instance_id: i for i in a.instances}
        backing = by_id["backplate"]
        washer = metadata["washer_radius_mm"]
        hole = metadata["hole_radius_mm"]
        for module in metadata["modules"]:
            cap = by_id[module["plate_id"]]
            for x, y in module["roots"]:
                ring = (
                    Point(x, y)
                    .buffer(washer, quad_segs=24)
                    .difference(Point(x, y).buffer(hole + 0.04, quad_segs=24))
                )
                bore = Point(x, y).buffer(hole - 0.02, quad_segs=24)
                for inst in (cap, backing):
                    footprint = xy_footprint(a.definition_for(inst), inst.transform)
                    if (
                        ring.difference(footprint).area > 1e-5
                        or bore.intersection(footprint).area > 1e-5
                    ):
                        issues.append(
                            Issue(
                                "error",
                                "root_bearing",
                                inst.instance_id + ": missing bolt bore/washer bearing",
                            )
                        )
                corridor = Point(x, y).buffer(washer, quad_segs=24)
                for other in a.instances:
                    if other.module_id in (module["module_id"], "backing"):
                        continue
                    bounds = instance_bounds(a.definition_for(other), other.transform)
                    if (
                        bounds[0, 2]
                        < module["z_mm"]
                        + a.definition_for(cap).thickness_mm
                        + metadata["hardware_outward_mm"]
                    ):
                        if (
                            corridor.intersection(
                                xy_footprint(a.definition_for(other), other.transform)
                            ).area
                            > 1e-5
                        ):
                            issues.append(
                                Issue(
                                    "error",
                                    "bolt_corridor",
                                    other.instance_id + ": hardware access blocked",
                                )
                            )
            slots = [Polygon(p) for p in module["slot_polygons"]]
            for inst in (cap, backing):
                cut_ligaments(a.definition_for(inst).polygon, 7)
                footprint = xy_footprint(a.definition_for(inst), inst.transform)
                guard_slots(unary_union([footprint, *slots]), slots)
                if any(footprint.intersection(slot).area > 1e-5 for slot in slots):
                    issues.append(
                        Issue(
                            "error",
                            "trestle_slot",
                            inst.instance_id + ": missing manufactured slot",
                        )
                    )
            for wid in module["web_ids"]:
                web = by_id[wid]
                for support, dz in ((cap, 1), (backing, -1)):
                    pose = np.array(web.transform)
                    pose[2, 3] += dz
                    if (
                        overlap_volume(
                            a.definition_for(web),
                            pose,
                            a.definition_for(support),
                            support.transform,
                        )
                        <= 1e-5
                    ):
                        issues.append(
                            Issue("error", "trestle_bearing", wid + ": missing shoulder bearing")
                        )
    except (KeyError, ValueError, AttributeError) as error:
        issues.append(Issue("error", "organism_geometry", str(error)))
    return ValidationReport(tuple(issues))


def assemble_organism(c, inventory=None):
    report = validate_config(c)
    if not report.digital_valid:
        raise ValueError("; ".join(i.message for i in report.issues))
    if inventory is None:
        definitions, instances, layout = manufacture(c)
    else:
        inventory = Inventory.from_dict(inventory.to_dict())
        layout = json.loads(json.dumps(inventory.layout))
        if not layout or layout.get("family") != FAMILIES[c.style]:
            raise ValueError(
                f"{FAMILIES[c.style]} inventory required; other geometry requires new cuts"
            )
        saved = layout.pop("fingerprint", None)
        if digest(layout) != saved:
            raise ValueError("stale inventory layout fingerprint")
        layout["fingerprint"] = saved
        if layout["manufacturing_request"] != signature(c):
            raise ValueError("manufacturing request differs; requires new cuts")
        definitions = inventory.definitions
        instances = tuple(PartInstance(**i) for i in layout["templates"])
        expected = {
            (i.instance_id, i.definition_id, i.revision, i.role, i.module_id) for i in instances
        }
        actual = {
            (i.instance_id, i.definition_id, i.revision, i.role, i.module_id)
            for i in inventory.instances
        }
        if actual != expected:
            raise ValueError("missing, extra or changed physical inventory")
    hardware, mounts, connections = [], [], []
    for m in layout["modules"]:
        for j, (x, y) in enumerate(m["roots"]):
            r = c.mounting.washer_radius_mm
            hardware.append(
                (
                    m["module_id"],
                    x - r,
                    y - r,
                    0,
                    x + r,
                    y + r,
                    m["z_mm"] + c.material.measured_mm + c.mounting.hardware_outward_mm,
                )
            )
            mounts.append((m["module_id"], f"root-{j}", x, y))
        connections.append(
            Connection(m["plate_id"], "backplate", "creature-root-clamp-v1", "bolts")
        )
        connections.extend(
            Connection(w, m["plate_id"], "flow-trestle-v1", f"seat-{j}")
            for j, w in enumerate(m["web_ids"])
        )
    count = len(layout["modules"])
    intervals = _content_intervals(c, layout["modules"])
    metadata = {
        # Round plates send path content outward in rings instead of across.
        "radial_modules": [m["module_id"] for m in layout["modules"]
                           if c.style != "laminar" and ("rosette" in m["module_id"]
                                                        or "eye" in m["module_id"]
                                                        or m["module_id"].startswith(("disc-", "hub-")))],
        **layout,
        "washer_radius_mm": c.mounting.washer_radius_mm,
        "hole_radius_mm": c.grid.hole_diameter_mm / 2,
        "hardware_outward_mm": c.mounting.hardware_outward_mm,
        "construction": {
            "plywood_parts": len(instances),
            "spacers": 0,
            "retainers": 0,
            "bolts": 2 * count,
            "nuts": 2 * count,
            "washers": 4 * count,
            "assembly_operations_estimate": 7 * count,
            "operation_basis": "2 trestle insertions + plate placement + 2 bolt insertions + 2 nut tightenings/module",
        },
    }
    a = Assembly(
        tuple(definitions),
        tuple(instances),
        tuple(connections),
        tuple(mounts),
        tuple((m["plate_id"], *intervals[m["module_id"]]) for m in layout["modules"]),
        (c.envelope.width_mm, c.envelope.height_mm, c.envelope.depth_mm),
        tuple(hardware),
        tuple(
            (m["module_id"], (0, 0, 1), tuple(range(0, math.ceil(c.envelope.depth_mm) + 25, 8)))
            for m in layout["modules"]
        ),
        metadata,
    )
    report = validate_assembly(a)
    dependencies = {
        i.part_ids[0]: set(i.part_ids[1:])
        for i in report.issues
        if i.code == "extraction_dependency"
    }
    removed, issues = set(), [*report.issues, *verify_organism(a).issues]
    for name in layout["removal_order"]:
        if dependencies.get(name, set()) - removed:
            issues.append(Issue("error", "removal_order", name + ": sampled removal order blocked"))
        removed.add(name)
    bounds = np.array([instance_bounds(a.definition_for(i), i.transform) for i in a.instances])
    metadata["actual_bounds_mm"] = [
        bounds[:, 0].min(axis=0).tolist(),
        bounds[:, 1].max(axis=0).tolist(),
    ]
    metadata["sampled_extraction_dependencies"] = {k: sorted(v) for k, v in dependencies.items()}
    return BuildResult(
        a,
        tuple(definitions),
        (
            "Support modules in a cradle; remove upper overlapping modules before lower ones.",
            "Sampled motions are not continuous certification.",
            *(f"Laminar detail adapted to 10 mm necks / 7 mm ligaments at this size: {note}"
              for note in (anatomy_adjustments(c) if c.style == "laminar" else ())),
            *(("Rotational symmetry fills only the shorter side; use bilateral or none to fill "
               f"{c.envelope.width_mm:g} x {c.envelope.height_mm:g} mm.",)
              if c.style == "laminar" and c.parameters.symmetry == "rotational"
              and envelope_stretch(c) != (1, 1) else ()),
            *((f"A {c.style} stays round and fills only the shorter side of the board.",)
              if c.style in ("mandala", "vortex", "moire") and envelope_stretch(c) != (1, 1) else ()),
        ),
        {
            "generator": FAMILIES[c.style],
            "mode": "existing_inventory" if inventory else "generate_new",
            "config": c.to_dict(),
            "config_hash": digest(c.to_dict()),
        },
        ValidationReport(tuple(issues)),
        Inventory(tuple(definitions), tuple(instances), layout),
    )
