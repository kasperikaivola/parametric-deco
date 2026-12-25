"""Drawings and pixel map for LED rails: front plan, rear wiring, cross-section and glow."""
import colorsys
import csv
import json
import math

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
import shapely
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

from ..lighting_rails import HOOD_MM, RAIL_MM, pixels
from ..validation import instance_bounds, xy_footprint

BACK, INK, SOFT = '#12151b', '#ece1cd', '#a7acb5'
BOARD, WOOD, RAIL, HOOD, STRIP = '#4a4035', '#8d7350', '#3fa0b8', '#2f7488', '#f0d23c'
DATA, FEED = '#6fd37a', '#ff7a5c'


def export_rails(assembly, out):
    light, views = assembly.lighting, out / 'views'
    views.mkdir(exist_ok=True)
    rows = pixels(light)
    (out / 'lighting-pixels.json').write_text(json.dumps(rows, indent=1) + '\n')
    with open(out / 'lighting-pixels.csv', 'w', newline='') as file:
        table = csv.writer(file)
        table.writerow(['index', 'segment', 'x_mm', 'y_mm', 'z_mm', 'direction_x', 'direction_y'])
        for r in rows:
            table.writerow([r['index'], r['segment_id'], *r['xyz_mm'], *r['normal']])
    with open(out / 'lighting-instructions.md', 'a') as file:
        file.write(_cut_list(light))
    drawing = _Board(assembly)
    drawing.plan(rows).save(views / 'lighting-plan.png')
    drawing.wiring().save(views / 'lighting-wiring.png')
    (out / 'lighting-wiring.svg').write_text(drawing.wiring_svg())
    _section(assembly).save(views / 'lighting-section.png')
    _glow(assembly, rows).save(views / 'lighting-glow.png')


def _cut_list(light):
    """Strip runs and wires of this design, in data order."""
    pitch = light['config']['led_pitch_mm']
    rows = ['', '## Cut list for this design', '',
            '| Run | LEDs | Strip | Bolts |', '| ---: | ---: | ---: | --- |']
    for s in light['segments']:
        bolts = ', '.join(f"{b['type']} {b['length_mm']:g} mm" for b in s['bolts'])
        rows.append(f"| {int(s['segment_id'][4:])} | {s['led_count']} | "
                    f"{s['led_count'] * pitch:.0f} mm | {bolts} |")

    def end(name):
        return name if name == 'input' else f'{int(name[4:])}'
    rows += ['', '| Wire | Carries | Length |', '| --- | --- | ---: |']
    for j in light['jumpers']:
        rows.append(f"| {end(j['from'])} to {end(j['to'])} | {', '.join(j['signals'])} | "
                    f"{j['minimum_cut_length_mm']} mm |")
    for f in light['power']['feeds']:
        rows.append(f"| input to {end(f['to'])}, fused | V+, GND | {f['minimum_cut_length_mm']} mm |")
    return '\n'.join(rows) + '\n'


def _font(size):
    return ImageFont.load_default(size=size)


class _Board:
    """Shared geometry and scale of the front and the rear drawing."""
    SIZE, HEAD, SS = 1100, 90, 2

    def __init__(self, assembly):
        self.assembly, self.light = assembly, assembly.lighting
        board = next(i for i in assembly.instances if i.role == 'backplate')
        self.board = xy_footprint(assembly.definition_for(board), board.transform)
        self.rear = instance_bounds(assembly.definition_for(board), board.transform)[0, 2]
        self.reach = max(abs(v) for v in self.board.bounds)
        self.scale = (self.SIZE / 2 - 34) / self.reach
        self.art, self.rails, self.behind = [], [], []
        for i in assembly.instances:
            part = assembly.definition_for(i)
            low = instance_bounds(part, i.transform)[0, 2]
            if i.role == 'led-rail':
                self.rails.append((low, i.instance_id, xy_footprint(part, i.transform)))
            elif i.role != 'backplate' and i.role != 'mounting-hardware':
                self.art.append(xy_footprint(part, i.transform))
            if low < self.rear and i.role != 'backplate':
                self.behind.append(xy_footprint(part, i.transform))
        self.rails.sort(key=lambda r: r[:2])

    def canvas(self, title, note, mirror=False):
        ss = self.SS
        image = Image.new('RGB', (self.SIZE * ss, (self.SIZE + self.HEAD) * ss), BACK)
        self.draw, self.mirror = ImageDraw.Draw(image), mirror
        self.draw.text((28 * ss, 18 * ss), title, font=_font(24 * ss), fill=INK)
        self.draw.text((28 * ss, 52 * ss), note, font=_font(16 * ss), fill=SOFT)
        return image

    def xy(self, points):
        sign = -1 if self.mirror else 1
        return [((self.SIZE / 2 + sign * p[0] * self.scale) * self.SS,
                 (self.HEAD + self.SIZE / 2 - p[1] * self.scale) * self.SS) for p in points]

    def fill(self, shape, color, holes=None):
        for p in getattr(shape, 'geoms', [shape]):
            if p.is_empty or p.geom_type != 'Polygon':
                continue
            self.draw.polygon(self.xy(p.exterior.coords), fill=color)
            for ring in p.interiors if holes else ():
                self.draw.polygon(self.xy(ring.coords), fill=holes)

    def dot(self, spot, radius, **style):
        x, y = self.xy([spot])[0]
        r = radius * self.scale * self.SS
        self.draw.ellipse((x - r, y - r, x + r, y + r), **style)

    def label(self, spot, text, size=17, fill='white'):
        x, y = self.xy([spot])[0]
        self.draw.text((x, y), text, font=_font(size * self.SS), fill=fill, anchor='mm',
                       stroke_width=3 * self.SS, stroke_fill=BACK)

    def done(self, image):
        return image.resize((image.width // self.SS, image.height // self.SS), Image.LANCZOS)

    def plan(self, rows):
        light = self.light
        image = self.canvas(
            'LED RAILS, FROM THE FRONT',
            f"{len(rows)} LEDs on {len(light['segments'])} rails. Numbers follow the data line; "
            'the arrow is the strip direction.')
        self.fill(self.board, BOARD, '#2b2620')
        self.fill(unary_union(self.art), WOOD, BOARD)
        for _, name, shape in self.rails:
            self.fill(shape, HOOD if name.endswith('hood') else RAIL, WOOD)
        for s in light['segments']:
            path = s['path_mm']
            self.draw.line(self.xy(path), fill=STRIP, width=int(5 * self.SS), joint='curve')
            for bolt in s['bolts']:
                self.dot(bolt['xy_mm'], 4.5, fill='#e8edf2', outline='#20262e')
            for bore in s['wire_bores_mm'].values():
                self.dot(bore, 4.5, outline='#ff5a4d', width=2 * self.SS)
            self.arrow(path)
        for r in rows:
            self.dot(r['xyz_mm'], 1.7, fill='#fffbe0')
        for s in light['segments']:
            middle = LineString(s['path_mm']).interpolate(0.5, normalized=True)
            inward = -np.asarray(s['emission_direction'][:2])
            self.label((middle.x + inward[0] * 24, middle.y + inward[1] * 24),
                       f"{int(s['segment_id'][4:])}", 20)
        self.legend(((STRIP, 'LED strip'), (RAIL, 'rail'), (HOOD, 'top ply'), ('#e8edf2', 'M5 bolt'),
                     ('#ff5a4d', 'wire hole')))
        return self.done(image)

    def arrow(self, path):
        line = LineString(path)
        tip, tail = line.interpolate(line.length), line.interpolate(max(line.length - 13, 0))
        d = np.array((tip.x - tail.x, tip.y - tail.y))
        d /= max(np.linalg.norm(d), 1e-9)
        n = np.array((-d[1], d[0]))
        p = np.array((tip.x, tip.y))
        self.draw.polygon(self.xy([p + d * 5, p - d * 7 + n * 6, p - d * 7 - n * 6]), fill='#ff5a4d')

    def legend(self, rows):
        x, y = 28 * self.SS, (self.HEAD + self.SIZE - 26 * len(rows) - 6) * self.SS
        for color, text in rows:
            self.draw.rectangle((x, y, x + 16 * self.SS, y + 16 * self.SS), fill=color)
            self.draw.text((x + 26 * self.SS, y - 1), text, font=_font(16 * self.SS), fill=INK)
            y += 26 * self.SS

    def wiring(self):
        light = self.light
        image = self.canvas(
            'WIRING, FROM BEHIND THE BOARD',
            'Mirrored: this is what you see at the back. Wire lengths are listed in the instructions.', True)
        self.fill(self.board, BOARD, '#2b2620')
        for shape in self.behind:
            self.fill(shape, '#7b8791')
        for s in light['segments']:
            for bolt in s['bolts']:
                self.dot(bolt['xy_mm'], 5.5, fill='#9fc3d1')
        for f in light['power']['feeds']:
            self.draw.line(self.xy(f['waypoints_mm']), fill=FEED, width=int(4.5 * self.SS), joint='curve')
        for j in light['jumpers']:
            self.draw.line(self.xy(j['waypoints_mm']), fill=DATA, width=int(2 * self.SS), joint='curve')
        for tie in light['rear_ties']:
            self.draw.line(self.xy(tie['bores_mm']), fill='#f4f4f4', width=int(2.5 * self.SS))
        for s in light['segments']:
            number = int(s['segment_id'][4:])
            for name, bore in s['wire_bores_mm'].items():
                self.dot(bore, 5, fill='#ff5a4d')
            same = s['wire_bores_mm']['in'] == s['wire_bores_mm']['out']
            for name, bore in s['wire_bores_mm'].items():
                if same and name == 'out':
                    continue
                text = f'{number} in/out' if same else f'{number} {name}'
                self.label((bore[0], bore[1] + 15), text, 15)
        spot = light['input']['position_mm']
        self.dot(spot, 8, fill='white')
        self.label((spot[0], spot[1] + 20), 'INPUT', 17)
        self.legend(((DATA, 'data and ground, with supply inside a group'),
                     (FEED, 'fused supply and ground from the input'),
                     ('#f4f4f4', 'cable tie through two holes'), ('#7b8791', 'bolt heads and washers')))
        return self.done(image)

    def wiring_svg(self):
        """The rear drawing at 1:1, to print or lay beside the board."""
        light, r = self.light, self.reach + 10
        rows = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{2 * r:g}mm" height="{2 * r:g}mm" '
                f'viewBox="{-r:g} {-r:g} {2 * r:g} {2 * r:g}">',
                '<title>LED wiring seen from behind, 1:1 in millimetres</title>']

        def line(points, color, width):
            path = ' '.join(f'{-p[0]:.2f},{-p[1]:.2f}' for p in points)
            rows.append(f'<polyline points="{path}" fill="none" stroke="{color}" '
                        f'stroke-width="{width}" stroke-linejoin="round"/>')

        def ring(coords):
            return 'M' + ' L'.join(f'{-x:.2f} {-y:.2f}' for x, y in coords) + ' Z'
        rows.append('<path d="' + ' '.join(ring(g.coords) for g in
                    (self.board.exterior, *self.board.interiors))
                    + '" fill="none" stroke="#888" stroke-width="0.4"/>')
        for shape in self.behind:
            for p in getattr(shape, 'geoms', [shape]):
                rows.append(f'<path d="{ring(p.exterior.coords)}" fill="#ccc"/>')
        for f in light['power']['feeds']:
            line(f['waypoints_mm'], '#d43', 2.4)
        for j in light['jumpers']:
            line(j['waypoints_mm'], '#283', 1.2)
        for tie in light['rear_ties']:
            line(tie['bores_mm'], '#222', 1)
        for s in light['segments']:
            for name, (x, y) in s['wire_bores_mm'].items():
                rows.append(f'<circle cx="{-x:.2f}" cy="{-y:.2f}" r="3.2" fill="#d43"/>'
                            f'<text x="{-x + 5:.2f}" y="{-y - (5 if name == "in" else -10):.2f}" '
                            f'font-size="8">{int(s["segment_id"][4:])} {name}</text>')
        x, y = light['input']['position_mm'][:2]
        rows.append(f'<text x="{-x:.2f}" y="{-y - 8:.2f}" font-size="10" text-anchor="middle">INPUT'
                    '</text></svg>')
        return '\n'.join(rows) + '\n'


def _section(assembly):
    """Cut across the longest rail, to scale, with the ply above it."""
    light = assembly.lighting
    s = max(light['segments'], key=lambda s: (s['hood'], s['led_count']))
    config = light['config']
    by_id = {i.instance_id: i for i in assembly.instances}
    parts = [by_id[n] for n in s['part_instances']]
    stock = assembly.definition_for(parts[0]).thickness_mm
    board = next(i for i in assembly.instances if i.role == 'backplate')
    thick = assembly.definition_for(board).thickness_mm
    middle = LineString(s['path_mm']).interpolate(0.5, normalized=True)
    out = np.asarray(s['emission_direction'][:2])
    ray = LineString([(middle.x, middle.y), tuple(np.array((middle.x, middle.y)) + out * 80)])
    top = instance_bounds(assembly.definition_for(board), board.transform)[1, 2]
    above = []
    for i in assembly.instances:
        if i.role in ('backplate', 'mounting-hardware') or i.role.startswith('led-'):
            continue
        shape = xy_footprint(assembly.definition_for(i), i.transform)
        if shape.contains(Point(middle)) and abs(i.transform[2][2]) > 0.999:
            hit = ray.intersection(shape.exterior if shape.geom_type == 'Polygon' else shape.boundary)
            reach = min(ray.project(Point(q)) for q in shapely.get_coordinates(hit)) \
                if not hit.is_empty else 80
            low = instance_bounds(assembly.definition_for(i), i.transform)[0, 2] - top
            above.append((low, reach))
    low, reach = min(above) if above else (60, 20)
    gap = min(low, 46)
    image = Image.new('RGB', (1100, 760), BACK)
    draw = ImageDraw.Draw(image)
    scale = min(9.0, 470 / (gap + stock + thick + 12))
    ox, oy = 560, 640 - (thick + 10) * scale

    def rect(x0, z0, x1, z1, color, outline='#0c0e12'):
        draw.rectangle((ox + x0 * scale, oy - z1 * scale, ox + x1 * scale, oy - z0 * scale),
                       fill=color, outline=outline, width=2)

    def note(x, z, text, anchor='lm'):
        draw.text((ox + x * scale, oy - z * scale), text, font=_font(17), fill=INK, anchor=anchor)

    draw.text((30, 22), f"RAIL {int(s['segment_id'][4:])}, CROSS-SECTION TO SCALE", font=_font(24),
              fill=INK)
    draw.text((30, 58), 'The strip stands on the rail edge and shines outward over the board. '
              f"It stays hidden up to {s['concealment']['strip_body_hidden_below_deg']:.0f} degrees "
              'from straight ahead.', font=_font(16), fill=SOFT)
    rect(-55, -thick, 56, 0, BOARD)
    count = len(parts) - s['hood']
    for ply in range(count):
        rect(-RAIL_MM, ply * stock, 0, (ply + 1) * stock, RAIL)
    height = count * stock
    if s['hood']:
        rect(-RAIL_MM, height, HOOD_MM, height + stock, HOOD)
        note(-RAIL_MM - 2, height + stock / 2, 'top ply hides the strip', 'rm')
    rect(0, 1, config['strip_thickness_mm'], 1 + config['strip_width_mm'], STRIP)
    for angle in range(-30, 45, 12):
        a, start = math.radians(angle), (config['strip_thickness_mm'], 1 + config['strip_width_mm'] / 2)
        length = 26
        if angle < 0:
            length = min(length, start[1] / math.sin(-a))
        draw.line((ox + start[0] * scale, oy - start[1] * scale,
                   ox + (start[0] + length * math.cos(a)) * scale,
                   oy - (start[1] + length * math.sin(a)) * scale), fill='#f7e9a0', width=2)
    rect(-55, gap, reach, gap + stock, WOOD)
    note(-54, gap + stock + 3, f'artwork, {low:.0f} mm above the board')
    note(-RAIL_MM - 2, height / 2, f'{count} glued plies', 'rm')
    note(-54, -thick / 2, 'board')
    note(31, 1 + config['strip_width_mm'] / 2, 'LED light')
    draw.line((ox + reach * scale, oy - (gap - 1) * scale, ox + reach * scale, oy), fill='#667', width=1)
    note(reach + 1, gap - 4, 'visible outline')
    draw.text((30, 712), 'M5 bolts hold the rail to free holes of the board: head on the rail, nut and '
              'washer behind. Cable ties hold the strip.', font=_font(16), fill=SOFT)
    return image


def _glow(assembly, rows, step=2.5):
    """How the light spreads over the board: LEDs as wide emitters just above its surface."""
    drawing = _Board(assembly)
    reach = drawing.reach
    n = int(2 * reach / step) + 1
    axis = np.linspace(-reach, reach, n)
    light = np.zeros((n, n, 3), np.float32)
    height = 6.0
    radius = 260.0
    for r in rows:
        x, y = r['xyz_mm'][:2]
        i0, i1 = np.searchsorted(axis, (x - radius, x + radius))
        j0, j1 = np.searchsorted(axis, (y - radius, y + radius))
        dx, dy = axis[i0:i1][None, :] - x, axis[j0:j1][:, None] - y
        square = dx * dx + dy * dy + height * height
        ahead = np.maximum(dx * r['normal'][0] + dy * r['normal'][1], 0)
        # Direct light at a grazing angle plus light scattered between board and plywood.
        level = 60 * ahead * height / square ** 1.5 + 90 * np.sqrt(ahead) / (square + 900)
        level *= np.clip(1 - square / radius ** 2, 0, 1)
        hue = (0.50 + 0.45 * r['index'] / max(len(rows), 1)) % 1
        color = np.array(colorsys.hsv_to_rgb(hue, 0.62, 1))
        color *= 0.62 / float(color @ (0.3, 0.5, 0.2))
        light[j0:j1, i0:i1] += level[..., None].astype(np.float32) * color.astype(np.float32)
    gx, gy = np.meshgrid(axis, axis)
    solid = unary_union(drawing.art)
    shapely.prepare(solid)
    outline = Polygon(drawing.board.exterior)
    front = shapely.contains_xy(solid, gx, gy)
    board = shapely.contains_xy(outline, gx, gy)
    tone = np.array((0.62, 0.52, 0.42), np.float32)
    picture = np.zeros((n, n, 3), np.float32) + 0.03
    picture[board] = 0.055 * tone + light[board] * (0.45 + 0.55 * tone) * 0.55
    picture[front] = np.array((0.16, 0.125, 0.09), np.float32)
    rim = front & (np.asarray(Image.fromarray((front * 255).astype(np.uint8)).filter(
        ImageFilter.MinFilter(3))) < 128)
    picture[rim] *= 1.7
    picture = 1 - np.exp(-1.7 * picture)
    image = Image.fromarray((np.clip(picture[::-1], 0, 1) * 255).astype(np.uint8))
    image = image.resize((1100, 1100), Image.LANCZOS)
    bloom = image.filter(ImageFilter.GaussianBlur(14))
    return Image.blend(image, Image.fromarray(np.maximum(np.asarray(image), np.asarray(bloom))), 0.6)
