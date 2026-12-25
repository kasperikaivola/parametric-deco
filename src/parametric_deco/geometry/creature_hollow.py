"""Material-saving layers for layered-creature modules.

Every plate below another one keeps its visible terrace plus a hidden rim; only plywood
that no viewer can see and no bolt, slot or spacer needs is removed. Silhouette, layer
heights and clamp positions are exactly those of the solid stack.
"""

from shapely.geometry import LineString, Polygon
from shapely.ops import nearest_points

# Hidden rim along every edge of the plate above, and around every own bore and slot. It
# leaves the 17 mm spacer rings and the clamp washers on solid material.
RIM_MM = 16.0
BRIDGE_MM = 16.0
MIN_OPENING_MM2 = 600.0


def _pieces(shape):
    return [g for g in getattr(shape, "geoms", (shape,)) if g.geom_type == "Polygon" and not g.is_empty]


def hollow_plate(plate, above):
    """``plate`` without the core hidden below ``above``; always one connected polygon."""
    core = plate.intersection(above).buffer(-RIM_MM - 4, quad_segs=8).buffer(4, quad_segs=8)
    result = plate
    for part in _pieces(core):
        if part.area < MIN_OPENING_MM2:
            continue
        opening = part
        # Rims around cavities and bores inside an opening stay tied to the outer rim.
        for ring in part.interiors:
            a, b = nearest_points(Polygon(ring), part.exterior)
            if a.distance(b) < 1e-9:
                continue
            reach = 1 + 2 / a.distance(b)
            line = LineString([(b.x + (a.x - b.x) * reach, b.y + (a.y - b.y) * reach),
                               (a.x + (b.x - a.x) * reach, a.y + (b.y - a.y) * reach)])
            opening = opening.difference(line.buffer(BRIDGE_MM / 2, cap_style="flat"))
        for hole in _pieces(opening.buffer(-3, quad_segs=6).buffer(3, quad_segs=6)):
            trial = result.difference(hole)
            if hole.area >= MIN_OPENING_MM2 and trial.geom_type == "Polygon":
                result = trial
    return result
