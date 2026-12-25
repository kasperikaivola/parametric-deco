"""One assembly-order explode model shared by inspection images and the 3D viewer."""

import numpy as np

from ..validation import instance_bounds

STACK_ROLES = ("armour", "cap", "closure", "spine")


def explode_offsets(assembly):
    """Displacement of every instance for a unit slider value; the front layer moves 2.

    Layers separate in the order they are stacked on the board. Ribs, wedges and fins
    move the way they are really withdrawn, tubes float between the plates they hold
    apart, and nuts lead the front layer while bolts stay in the board as a reference axis.
    """
    bottoms = {i.instance_id: instance_bounds(assembly.definition_for(i), i.transform)[:, 2]
               for i in assembly.instances}
    board = [i for i in assembly.instances if i.role == "backplate"]
    floor = max((bottoms[i.instance_id][1] for i in board), default=-np.inf)
    radial = (assembly.composition or {}).get("family") == "radial-weave-v1"
    # Rib-study ribs stand on the spines and are a layer of their own.
    layered = {i.instance_id for i in assembly.instances
               if i.role in STACK_ROLES or (i.role == "rib" and not radial)}
    levels = sorted({round(float(bottoms[name][0]), 3) for name in layered})
    if not levels:
        levels = sorted({round(float(low), 3) for name, (low, _) in bottoms.items()
                         if low >= floor - 1e-6})
    if not levels:
        return {i.instance_id: (0.0, 0.0, 0.0) for i in assembly.instances}
    ranks = np.arange(1, len(levels) + 1, dtype=float)
    unit = 2 / (len(levels) + (1 if any(i.role == "blade" for i in assembly.instances) else 0))

    def rank(z):
        return float(np.interp(z, levels, ranks))

    def tops(module):
        return max((bottoms[i.instance_id][0] for i in assembly.instances
                    if i.module_id == module and i.role in STACK_ROLES), default=levels[0])

    clamps = {}
    for clamp in ((assembly.composition or {}).get("end_supports", {}).get("stations", []),
                  (assembly.composition or {}).get("root_clamps", ())):
        for row in clamp:
            plates = [bottoms[p][0] for p in row["plate_ids"] if p in bottoms]
            for name in row.get("hardware_ids", ()):
                clamps[name] = max(plates, default=levels[-1])
    result = {}
    for i in assembly.instances:
        low, high = bottoms[i.instance_id]
        pose = np.asarray(i.transform)
        lateral = np.zeros(3)
        if i.role == "backplate":
            level = 0.0
        elif i.role == "blade":
            level = rank(tops(i.module_id)) + 0.9
        elif i.role == "retainer":
            level = rank(tops(i.module_id)) - 0.45
            lateral = -pose[:3, 0] * 0.12
        elif i.role == "rib" and radial:
            # Fins slide radially inward out of their spine notches.
            level = rank(tops(i.module_id)) - 0.6
            lateral = -pose[:3, 0] * 0.35
        elif i.role == "mounting-hardware":
            front = clamps.get(i.instance_id, levels[-1])
            if "-tube-" in i.instance_id:
                level = rank((low + high) / 2) if low > levels[0] else 0.5
            elif "-locking-nut-" in i.instance_id or "-washer-front-" in i.instance_id:
                level = rank(front) + (0.45 if "nut" in i.instance_id else 0.3)
            else:
                level = 0.0
        else:
            level = rank(low)
        result[i.instance_id] = tuple(
            round(float(v), 5) for v in lateral + np.array((0, 0, level * unit)))
    _follow_hosts(assembly, result)
    return result


def _follow_hosts(assembly, offsets):
    """Lighting carriers, strips and ties stay on the plate they are clamped to."""
    if not assembly.lighting:
        return
    for clamp in (*assembly.lighting["segments"], assembly.lighting["input"]):
        host = offsets.get(clamp["host_instance"])
        prefix = clamp["segment_id"] + "-"
        for name in offsets:
            if host is not None and name.startswith(prefix):
                offsets[name] = host
