"""Generate new parts or place immutable saved inventory; never conflate the modes."""

import math

import numpy as np

from .config import PLATE_STYLES, STYLE_PARAMETERS, validate_config
from .geometry.backplate import generate_backplate
from .geometry.module import generate_module
from .geometry.joints import rib_slot_centres
from .model import Assembly, BuildResult, Connection, Inventory, PartInstance, digest


def placement_matrix(p, z):
    theta = math.radians(p.angle_deg)
    co, si = math.cos(theta), math.sin(theta)
    return np.array(((co, -si, 0, p.x_mm), (si, co, 0, p.y_mm), (0, 0, 1, z), (0, 0, 0, 1)))


def _tuple_matrix(matrix):
    return tuple(tuple(float(x) for x in row) for row in matrix)


def assemble(config, inventory=None):
    from .lighting import prepare_inventory, add_lighting
    from .supports import supported_build

    from dataclasses import replace
    from .wall_mount import plan_wall_mount, wall_mount_warnings

    template = ((inventory.layout or {}).get("source_template") if inventory is not None
                and isinstance(inventory.layout or {}, dict) else None)
    if isinstance(template, dict) and config.style in STYLE_PARAMETERS:
        # Say so before the long check of every saved part.
        _require_family(config, template.get("layout"))
    base_inventory, saved = prepare_inventory(config, inventory)
    build = supported_build(config, base_inventory, _assemble)
    build = add_lighting(config, build, inventory, saved)
    # Derived hanging plan only: no cut or inventory change.
    plan = plan_wall_mount(build.assembly, config)
    assembly = replace(build.assembly,
                       composition={**(build.assembly.composition or {}), "wall_mount": plan})
    return replace(build, assembly=assembly,
                   warnings=(*build.warnings, *wall_mount_warnings(plan)))


def _require_family(config, layout):
    expected = {
        "laminar": "laminar-organism-v2",
        "layered-creature": "creature-organism-v3",
        "radial-weave": "radial-weave-v1",
        "rib-study": None,
        "mandala": "lotus-mandala-v1",
        "moth": "layered-moth-v1",
        "strata": "contour-strata-v1",
        "shards": "fractured-shards-v1",
        "vortex": "blade-vortex-v1",
        "moire": "moire-discs-v1",
    }[config.style]
    if (layout.get("family") if isinstance(layout, dict) else None) != expected:
        raise ValueError("inventory style/family differs from request; generate new cuts")


def _assemble(config, inventory=None):
    report = validate_config(config)
    if not report.digital_valid:
        raise ValueError("; ".join(i.message for i in report.issues))
    if inventory is not None:
        _require_family(config, inventory.layout)
    if config.style in PLATE_STYLES:
        from .organism_assembly import assemble_organism

        return assemble_organism(config, inventory)
    if config.style == "layered-creature":
        from .creature_assembly import assemble_creature

        return assemble_creature(config, inventory)
    if config.style == "radial-weave":
        from .weave_assembly import assemble_weave

        return assemble_weave(config, inventory)
    report = validate_config(config)
    if not report.digital_valid:
        raise ValueError("; ".join(i.message for i in report.issues))
    if inventory is None:
        if any(
            p.spine_instance_ids or p.closure_instance_id or p.rib_instance_ids
            for p in config.placements
        ):
            raise ValueError("explicit physical assignments require an inventory")
        backing = generate_backplate(config).definitions[0]
        bundle = generate_module(config)
        definitions = (backing, *bundle.definitions)
        source = {}
        for p in config.placements:
            source[p.module_id] = bundle.instances
        backing_instance = PartInstance(
            "backplate",
            backing.definition_id,
            backing.revision,
            (
                (1, 0, 0, 0),
                (0, 1, 0, 0),
                (0, 0, 1, config.mounting.rear_clearance_mm),
                (0, 0, 0, 1),
            ),
            role="backplate",
        )
    else:
        # Revalidate even directly constructed inventories; do not call either generator here.
        inventory = Inventory.from_dict(inventory.to_dict())
        definitions = inventory.definitions
        backings = [i for i in inventory.instances if i.role == "backplate"]
        if len(backings) != 1:
            raise ValueError("inventory requires exactly one backing instance")
        backing_instance = backings[0]
        backing = next(
            d
            for d in definitions
            if (d.definition_id, d.revision)
            == (backing_instance.definition_id, backing_instance.revision)
        )
        source = {
            p.module_id: tuple(i for i in inventory.instances if i.module_id == p.module_id)
            for p in config.placements
        }
    physical_pool = {i.instance_id: i for i in inventory.instances} if inventory else {}

    def assigned(identifiers, role):
        result = []
        for identifier in identifiers:
            if identifier not in physical_pool:
                raise ValueError(f"{identifier}: missing physical inventory instance")
            instance = physical_pool[identifier]
            if instance.role != role:
                raise ValueError(f"{identifier}: incompatible role; expected {role}")
            result.append(instance)
        return result

    lookup = {(d.definition_id, d.revision): d for d in definitions}
    placed = [backing_instance]
    connections, mount_refs, hardware, extraction = [], [], [], []
    paths = []
    base_z = backing_instance.transform[2][3] + backing.thickness_mm
    for p in config.placements:
        template = source.get(p.module_id, ())
        source_ribs = sorted(
            (i for i in template if i.role == "rib"),
            key=lambda i: (i.definition_id, i.revision, i.instance_id),
        )
        spines = (
            assigned(p.spine_instance_ids, "spine")
            if p.spine_instance_ids
            else [i for i in template if i.role == "spine"]
        )
        covers = (
            assigned((p.closure_instance_id,), "closure")
            if p.closure_instance_id
            else [i for i in template if i.role == "closure"]
        )
        if p.rib_instance_ids:
            ribs = assigned(p.rib_instance_ids, "rib")
        else:
            if any(index >= len(source_ribs) for index in p.rib_order):
                raise ValueError(f"{p.module_id}: missing or insufficient rib inventory")
            ribs = [source_ribs[index] for index in p.rib_order]
        if len(spines) != 2 or len(covers) != 1:
            raise ValueError(f"{p.module_id}: missing or insufficient spine/rib/closure inventory")
        cover = covers[0]
        spine_def = lookup[spines[0].definition_id, spines[0].revision]
        cover_def = lookup[cover.definition_id, cover.revision]
        if lookup[spines[1].definition_id, spines[1].revision].fingerprint != spine_def.fingerprint:
            raise ValueError(f"{p.module_id}: incompatible paired spine revisions")
        stations = spine_def.interfaces
        if any(s >= len(stations) for s in p.station_indices):
            raise ValueError(f"{p.module_id}: unavailable station in manufactured spine")
        cover_z = spine_def.polygon.bounds[3] - cover_def.thickness_mm
        new_base = placement_matrix(p, base_z)
        centres = rib_slot_centres(lookup[ribs[0].definition_id, ribs[0].revision])
        local_instances = []
        # The interface defines local axes; old module ownership and reference poses do not.
        for inst, y in zip(spines, centres):
            t = lookup[inst.definition_id, inst.revision].thickness_mm
            local = ((1, 0, 0, 0), (0, 0, -1, y + t / 2), (0, 1, 0, 0), (0, 0, 0, 1))
            local_instances.append((inst, np.array(local), None))
        local_instances.append(
            (cover, np.array(((1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 1, cover_z), (0, 0, 0, 1))), None)
        )
        for inst, station_index in zip(ribs, p.station_indices):
            definition = lookup[inst.definition_id, inst.revision]
            station = stations[station_index]
            if (
                not definition.interfaces
                or definition.interfaces[0].family != station.family
                or abs(definition.interfaces[0].slot_width_mm - station.slot_width_mm) > 1e-6
                or abs(definition.interfaces[0].datum_mm - station.datum_mm) > 1e-6
                or not np.allclose(rib_slot_centres(definition), centres, atol=1e-6, rtol=0)
            ):
                raise ValueError(
                    f"{inst.instance_id}: mismatched interface family/fit/datum/spacing"
                )
            if abs(definition.polygon.bounds[3] - cover_z) > 1e-6:
                raise ValueError(
                    f"{inst.instance_id}: incompatible interface closure contact height"
                )
            local = np.array(
                (
                    (0, 0, 1, station.x_mm - definition.thickness_mm / 2),
                    (1, 0, 0, 0),
                    (0, 1, 0, 0),
                    (0, 0, 0, 1),
                )
            )
            local_instances.append((inst, local, station.station_id))
        module_placed = []
        for inst, local, station_id in local_instances:
            instance_id = (
                f"{p.module_id}-{inst.instance_id}" if inventory is None else inst.instance_id
            )
            new = PartInstance(
                instance_id,
                inst.definition_id,
                inst.revision,
                _tuple_matrix(new_base @ local),
                p.module_id,
                inst.role,
                station_id,
            )
            module_placed.append(new)
        placed.extend(module_placed)
        for rib in (i for i in module_placed if i.role == "rib"):
            for spine in (i for i in module_placed if i.role == "spine"):
                connections.append(
                    Connection(
                        rib.instance_id, spine.instance_id, stations[0].family, rib.station_id
                    )
                )
        paths.append([i.instance_id for i in module_placed])
        closure_placed = next(i for i in module_placed if i.role == "closure")
        for inst in module_placed:
            if inst.role != "closure":
                connections.append(
                    Connection(
                        inst.instance_id, closure_placed.instance_id, "upper-closure-v1", "closure"
                    )
                )
        # The horizontal closure is clamped near both ends by the final common-
        # grid support stage. Source joint templates contain no root-only bores.
        extraction.append(
            (
                p.module_id,
                (0.0, 0.0, 1.0),
                tuple(range(0, math.ceil(config.envelope.depth_mm) + 51, 10)),
            )
        )
    ids = [i.instance_id for i in placed]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate physical instance assignment")
    count = len(paths)
    effect_paths = tuple(
        (name, index / count, (index + 1) / count)
        for index, names in enumerate(paths) for name in names
    )
    env = config.envelope
    assembly = Assembly(
        tuple(definitions),
        tuple(placed),
        tuple(connections),
        tuple(mount_refs),
        effect_paths,
        (env.width_mm, env.height_mm, env.depth_mm),
        tuple(hardware),
        tuple(extraction),
    )
    from .validation import validate_assembly

    result = validate_assembly(assembly)
    warnings = (
        "Motion checks cover sampled +Z translations only; support tray required.",
        "Stock thickness is " + config.material.measurement_status + ".",
        "No valid nested sheet layout: cutting bed unknown."
        if config.cutting_bed is None
        else "Sheet placement uses conservative rectangular bounds; verify laser setup.",
    )
    return BuildResult(
        assembly,
        tuple(definitions),
        warnings,
        {
            "generator": "parametric-deco/0.1.0",
            "mode": "existing_inventory" if inventory else "generate_new",
            "config": config.to_dict(),
            "config_hash": digest(config.to_dict()),
            "kerf_compensation": "laser_software_only",
            "units": "mm",
        },
        result,
        Inventory(
            tuple(definitions),
            tuple(
                {
                    **({i.instance_id: i for i in inventory.instances} if inventory else {}),
                    **{i.instance_id: i for i in placed},
                }.values()
            ),
        ),
    )
