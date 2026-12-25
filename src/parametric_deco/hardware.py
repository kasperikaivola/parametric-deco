"""Purchased clamp hardware: real M6 dimensions, buyable lengths and one shopping list."""

from collections import Counter
import math

# Millimetres. Washer DIN 9021 / ISO 7093, nyloc nut DIN 985, hexagon head DIN 933.
WASHER_MM = 1.6
WASHER_BORE_MM = 6.4
NUT_MM = 6.0
HEAD_MM = 4.0
HEX_RADIUS_MM = 5.55  # across corners
ROD_NUT_MM = 5.0
MIN_THREAD_MM = 1.0  # visible thread beyond the nyloc insert
TUBE_OD_MM = 12.0
SHAFT_MM = 6.0

REAR_HARDWARE_MM = WASHER_MM + HEAD_MM
FRONT_HARDWARE_MM = WASHER_MM + NUT_MM + MIN_THREAD_MM
ROD_REAR_MM = WASHER_MM + ROD_NUT_MM + MIN_THREAD_MM

M6_LENGTHS_MM = (*range(16, 21, 4), *range(25, 101, 5), *range(110, 161, 10), 180, 200)
# Cutting a bolt removes threaded end; more than this and the nut would run onto the shank.
MAX_CUT_MM = 10


def select_bolt(stack_mm, front_allowance_mm, rear_allowance_mm):
    """Fastener for one clamp. ``stack_mm`` runs from board rear face to top plate face.

    A stock bolt is used when its thread end stays inside the front allowance. Otherwise
    the next length is cut down, or M6 rod with a second nut is used for long stacks.
    """
    needed = stack_mm + 2 * WASHER_MM + NUT_MM + MIN_THREAD_MM
    longest = stack_mm + WASHER_MM + front_allowance_mm
    stock = next((n for n in M6_LENGTHS_MM if n >= needed - 1e-9), None)
    if stock is not None and stock <= longest + 1e-9:
        return {"type": "hex bolt", "buy_length_mm": stock, "length_mm": float(stock)}
    finished = math.ceil(needed - 1e-9)
    if finished > longest:
        finished = needed
    if stock is not None and (stock - finished <= MAX_CUT_MM or rear_allowance_mm < ROD_REAR_MM):
        return {"type": "hex bolt, cut to length", "buy_length_mm": stock,
                "length_mm": float(finished)}
    # Rod also passes the rear washer and nut; length is measured over everything.
    extra = ROD_NUT_MM + MIN_THREAD_MM
    return {"type": "threaded rod, cut to length", "buy_length_mm": None,
            "length_mm": float(finished + extra)}


def bolt_segments(bolt, board_bottom, top, washer_radius):
    """(kind, z0, z1, outer radius, bore radius) for everything outside the clamped stack."""
    rear = board_bottom - WASHER_MM
    rod = bolt["type"].startswith("threaded rod")
    shaft0 = rear - (ROD_NUT_MM + MIN_THREAD_MM if rod else 0)
    head = (("rear-nut", rear - ROD_NUT_MM, rear, HEX_RADIUS_MM, SHAFT_MM / 2) if rod else
            ("head", rear - HEAD_MM, rear, HEX_RADIUS_MM, 0))
    return (
        ("washer-front", top, top + WASHER_MM, washer_radius, WASHER_BORE_MM / 2),
        ("washer-rear", rear, board_bottom, washer_radius, WASHER_BORE_MM / 2),
        ("shaft", shaft0, shaft0 + bolt["length_mm"], SHAFT_MM / 2, 0),
        head,
        ("locking-nut", top + WASHER_MM, top + WASHER_MM + NUT_MM, HEX_RADIUS_MM, SHAFT_MM / 2),
    )


def shopping_list(composition):
    """Grouped purchase and cut quantities for every clamp and rib clip in an assembly."""
    clamps = [*composition["end_supports"]["stations"], *composition.get("root_clamps", ())]
    spec = composition["support_hardware"]
    bolts = Counter((c["bolt"]["type"], c["bolt"]["buy_length_mm"], c["bolt"]["length_mm"])
                    for c in clamps)
    tubes = Counter(round(length, 3) for c in clamps for length in c["tube_lengths_mm"])
    rods = sum(n for (kind, _, _), n in bolts.items() if kind.startswith("threaded rod"))
    rows = [{"item": "M6 " + kind, "buy_length_mm": stock, "finished_length_mm": length,
             "quantity": n}
            for (kind, stock, length), n in sorted(bolts.items(), key=lambda r: (r[0][0], r[0][2]))]
    rows.append({"item": "M6 nyloc nut (DIN 985)", "quantity": len(clamps)})
    if rods:
        rows.append({"item": "M6 plain nut for the rear of threaded rod (DIN 934)",
                     "quantity": rods})
    rows.append({"item": f"M6 washer, {2 * spec['washer_radius_mm']:g} mm outside diameter "
                 "(DIN 9021 at 18 mm)", "quantity": 2 * len(clamps)})
    rows.extend({"item": f"rigid metal tube, {spec['tube_od_mm']:g} mm OD, bore "
                 f"{spec['tube_id_mm']:g} mm", "cut_length_mm": length, "quantity": n}
                for length, n in sorted(tubes.items()))
    clips = (composition.get("retainer_clip_requirement") or {}).get("quantity", 0)
    if clips:
        rows.append({"item": "2 mm split pin or cable tie for each rib wedge", "quantity": clips})
    return {"clamps": len(clamps), "tube_total_mm": round(sum(k * n for k, n in tubes.items()), 1),
            "rows": rows}
