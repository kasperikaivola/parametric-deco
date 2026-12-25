"""Closed nominal manufacturing contours. Y is flipped only at this SVG boundary."""

from dataclasses import replace
from html import escape
from pathlib import Path

import shapely
from shapely.geometry import box

from ..model import PartDefinition


def number(value):
    return f"{value:.6f}".rstrip("0").rstrip(".") if value else "0"


def _path(ring, dx=0, dy=0):
    points = list(ring)
    return "M" + " L".join(f"{number(x + dx)} {number(-y - dy)}" for x, y in points) + " Z"


def rear_view(part):
    """The same cut seen from behind, so engraved IDs end up on the hidden face."""
    def flip(ring):
        return tuple((-x, y) for x, y in ring)

    return replace(part, outer=flip(part.outer), holes=tuple(flip(r) for r in part.holes))


def _label(part, text, dx, dy):
    """Engraved ID that stays at least 1 mm inside the material, or nothing."""
    polygon = part.polygon
    inside = polygon.buffer(-1)
    pole = shapely.maximum_inscribed_circle(polygon, tolerance=0.5).coords[0]
    centre = polygon.representative_point()
    short = part.revision[:6]
    for lines in ((text,), tuple(text.split("@")), (part.revision,), (short,)):
        for size in (4, 3, 2.5, 2):
            w, h = 0.62 * size * max(map(len, lines)), 1.25 * size * len(lines)
            for x, y in (pole, (centre.x, centre.y)):
                for turned in (False, True):
                    a, b = (h, w) if turned else (w, h)
                    if not inside.covers(box(x - a / 2, y - b / 2, x + a / 2, y + b / 2)):
                        continue
                    px, py = number(x + dx), number(-y - dy)
                    turn = f' transform="rotate(-90 {px} {py})"' if turned else ""
                    first = 0.35 * size - 0.625 * size * (len(lines) - 1)
                    spans = "".join(
                        f'<tspan x="{px}" dy="{number(first if not n else 1.25 * size)}">'
                        f"{escape(line)}</tspan>" for n, line in enumerate(lines))
                    return (f'<text x="{px}" y="{py}" font-size="{number(size)}" '
                            f'font-family="sans-serif" text-anchor="middle"{turn}>{spans}</text>')
    return ""


def svg_document(items, width, height, viewbox):
    cuts, marks = [], []
    for part, dx, dy, label in items:
        for ring in (part.outer, *part.holes):
            cuts.append(f'<path d="{_path(ring, dx, dy)}"/>')
        marks.append(_label(part, label, dx, dy))
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{number(width)}mm" '
        f'height="{number(height)}mm" viewBox="{viewbox}">'
        "<title>Nominal finished contours; kerf compensation in laser software only</title>"
        '<g id="cut" fill="none" stroke="#ff0000" stroke-width="0.1">'
        + "".join(cuts)
        + '</g><g id="engrave" fill="#0000ff">'
        + "".join(marks)
        + "</g></svg>"
    )


def write_part_svg(part: PartDefinition, path: Path):
    minx, miny, maxx, maxy = part.polygon.bounds
    vb = " ".join(number(n) for n in (minx, -maxy, maxx - minx, maxy - miny))
    Path(path).write_text(
        svg_document(
            [(part, 0, 0, f"{part.definition_id}@{part.revision}")], maxx - minx, maxy - miny, vb
        )
    )


def place_sheets(parts_with_quantities, bed):
    """Deterministic shelf placement using conservative bounding rectangles, no rotation.

    Tallest parts go first, so small spacers and wedges fill shelves of their own
    height instead of being scattered across tall ones.
    """
    sheets, current = [], []
    gap = bed.spacing_mm
    x, y, row_height = gap, gap, 0
    for part, quantity in sorted(
        parts_with_quantities, key=lambda row: (
            round(row[0].polygon.bounds[1] - row[0].polygon.bounds[3], 6),
            row[0].definition_id, row[0].revision)
    ):
        minx, miny, maxx, maxy = part.polygon.bounds
        w, h = maxx - minx, maxy - miny
        if w + 2 * gap > bed.width_mm + 1e-8 or h + 2 * gap > bed.height_mm + 1e-8:
            raise ValueError(f"{part.definition_id}: oversized for cutting_bed; never shrink parts")
        for copy in range(quantity):
            if x + w + gap > bed.width_mm:
                x = gap
                y += row_height + gap
                row_height = 0
            if y + h + gap > bed.height_mm:
                sheets.append(current)
                current = []
                x, y, row_height = gap, gap, 0
            current.append((part, x - minx, y - miny, f"{part.definition_id}-{copy + 1}"))
            x += w + gap
            row_height = max(row_height, h)
    if current:
        sheets.append(current)
    return sheets
