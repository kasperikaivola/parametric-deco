"""The shared projection shader in numpy, and seamless loops rendered with it.

A media server can play the result directly on the one projector-view slice, without
building a Wire patch. ``projection.glsl`` is the reference; tests compare both.
"""
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
import json
import math
import multiprocessing
from pathlib import Path
import shutil
import subprocess

import numpy as np
from PIL import Image

from .settings import (BLENDS, COLOR_SOURCES, COORDINATES, EFFECTS, EDGE_STYLES, WAVES,
                       content_layers, projection_from_dict)
from .shader import DATA_IMAGES

TAU = np.float32(2 * math.pi)
F = np.float32


def _step(low, high, x):
    t = np.clip((x - F(low)) / F(high - low), 0, 1)
    return t * t * (3 - 2 * t)


def _fract(x):
    return x - np.floor(x)


def _hash(x, y):
    a, b = _fract(x * F(0.1031)), _fract(y * F(0.1031))
    d = a * (b + F(33.33)) + b * (a + F(33.33)) + a * (a + F(33.33))
    a2, b2 = a + d, b + d
    return _fract((a2 + b2) * a2)


def _slope(i, j, f, g):
    a = TAU * _hash(i, j)
    return np.cos(a) * f + np.sin(a) * g


def _noise(x, y):
    i, j = np.floor(x), np.floor(y)
    f, g = x - i, y - j
    s, r = f * f * (3 - 2 * f), g * g * (3 - 2 * g)
    low = _slope(i, j, f, g) * (1 - s) + _slope(i + 1, j, f - 1, g) * s
    high = _slope(i, j + 1, f, g - 1) * (1 - s) + _slope(i + 1, j + 1, f - 1, g - 1) * s
    return np.clip(F(0.5) + F(0.8) * (low * (1 - r) + high * r), 0, 1)


def _flow(x, y, t):
    ox, oy = F(0.6) * np.cos(TAU * t), F(0.6) * np.sin(TAU * t)
    return (F(0.65) * _noise(x + ox + 40, y + oy + 40)
            + F(0.35) * _noise(x * 2 - oy + 80, y * 2 - ox + 80))


class Renderer:
    """Frames of one set of data images; only pixels a layer covers are computed."""

    def __init__(self, images, settings):
        data = {k: np.asarray(v, dtype=np.float32) / 255 for k, v in images.items()
                if k in DATA_IMAGES}
        self.settings = settings
        self.size = data["localData"].shape[:2]
        self.index = np.flatnonzero(data["localData"][..., 3].ravel() > 0.5)
        flat = {k: v.reshape(-1, 4)[self.index] for k, v in data.items()}
        local, edge, part = flat["localData"], flat["edgeData"], flat["partData"]
        world = (255 * flat["worldData"][:, :3] + flat["worldFineData"][:, :3] - F(0.5)) / 255
        self.points = {
            "u": local[:, 0], "v": local[:, 1], "x": world[:, 0], "y": world[:, 1],
            "z": world[:, 2], "path": (255 * local[:, 2] + edge[:, 1] - F(0.5)) / 255,
            "edge": edge[:, 0], "outline": edge[:, 2], "module": part[:, 0], "part": part[:, 1]}
        mask = np.rint(part[:, 2] * 255).astype(int)
        self.layers = []
        for number, content in enumerate(content_layers(settings)):
            chosen = np.flatnonzero((mask >> number) & 1) if content.parts else None
            points = self.points if chosen is None else {
                k: v[chosen] for k, v in self.points.items()}
            self.layers.append((content, chosen, points))

    def _layer(self, c, p, clock):
        effect, coordinate = EFFECTS.index(c.effect), COORDINATES.index(c.coordinate)
        repeats, width = F(c.repeats), F(c.width)
        qx = p["x"] - F(0.5 + 0.5 * c.center[0])
        qy = p["y"] - F(0.5 + 0.5 * c.center[1])
        t = F(clock * c.speed + c.phase) - F(c.stagger) * p["module"] - F(c.scatter) * p["part"]
        if c.warp > 0:
            k = F(c.warp_scale * 2)
            fx, fy = _flow(qx * k, qy * k, t), _flow(qx * k + 17, qy * k + 17, t)
            qx, qy = qx + (fx - F(0.5)) * F(c.warp * 0.5), qy + (fy - F(0.5)) * F(c.warp * 0.5)
        radius = np.hypot(qx, qy)
        angle = _fract(np.arctan2(qy, qx) / TAU)
        value = [p["path"], p["u"], p["v"], qx + F(0.5), qy + F(0.5), p["z"], radius, angle,
                 p["outline"], p["edge"], p["module"], p["part"]][coordinate]
        cyclic = coordinate in (7, 8)
        if effect == 1:
            value, cyclic = radius, False
        if c.mirror:
            value = np.abs(2 * value - 1)
        if cyclic:
            repeats = max(np.floor(repeats + F(0.5)), F(1))
        if c.warp > 0 and (coordinate < 3 or coordinate > 7) and effect == 0:
            k = F(c.warp_scale * 2)
            value = value + (_flow(p["x"] * k + 5, p["y"] * k + 5, t) - F(0.5)) * F(c.warp * 0.5)
        x = value * repeats + F(c.twist) * radius - t
        feather = max(c.softness, 0.001)
        wave = x
        if effect < 2:
            delta = np.abs(_fract(x + F(0.5)) - F(0.5))
            shape = WAVES.index(c.wave)
            if shape == 0:
                level = 1 - _step(c.width * 0.5, c.width * 0.5 + feather, delta)
            elif shape == 1:
                level = np.maximum(F(0.5) + F(0.5) * np.cos(TAU * delta), 0) ** F(
                    min(max(0.25 / max(c.width, 0.02), 0.25), 12))
            elif shape == 2:
                level = np.clip(1 - 2 * delta / max(width, F(0.001)), 0, 1)
            else:
                tail = _fract(x) if c.speed < 0 else _fract(-x)
                fade = np.clip(1 - tail / max(width, F(0.001)), 0, 1)
                level = np.maximum(fade * fade, 1 - _step(0, feather, 1 - tail))
        elif effect == 2:
            gx, gy = (p["x"], p["y"]) if coordinate > 2 else (p["u"], p["v"])
            level = np.mod(np.floor(gx * repeats) + np.floor(gy * repeats) + np.floor(t), 2)
        elif effect == 3:
            level = np.ones_like(radius)
        elif effect == 4:
            gx, gy = qx * repeats * TAU, qy * repeats * TAU
            v = (np.sin(gx + TAU * t) + np.sin(gy * F(0.8) - TAU * t)
                 + np.sin((gx + gy) * F(0.6) + 2 * TAU * t)
                 + np.sin(np.hypot(gx, gy) * F(0.9) - TAU * t))
            wave = F(0.5) + v / 8
            level = _step(0, 1, (wave - F(0.5)) * F(0.6 + 0.5 / max(c.width, 0.05)) + F(0.5))
        elif effect == 5:
            wave = _flow(qx * repeats * 2, qy * repeats * 2, t)
            cut = 0.75 - 0.5 * c.width
            level = _step(cut - feather - 0.05, cut + feather + 0.05, wave)
        elif effect == 6:
            gx, gy = qx * repeats * 4 + 64, qy * repeats * 4 + 64
            i, j = np.floor(gx), np.floor(gy)
            wave = _hash(i, j)
            blink = (F(0.5) + F(0.5) * np.cos(TAU * (t + wave))) ** 10
            sx = gx - i - F(0.3) - F(0.4) * _hash(i + 11, j + 11)
            sy = gy - j - F(0.3) - F(0.4) * _hash(i + 23, j + 23)
            size = 0.05 + 0.6 * c.width
            level = blink * (1 - _step(size * 0.25, size, np.hypot(sx, sy)))
        elif effect == 7:
            gx, gy = qx * repeats * 2 + 64, qy * repeats * 2 + 64
            i, j = np.floor(gx), np.floor(gy)
            f1, f2 = np.full_like(gx, 9), np.full_like(gx, 9)
            wave = np.zeros_like(gx)
            for row in (-1, 0, 1):
                for column in (-1, 0, 1):
                    h = _hash(i + column, j + row)
                    d = np.hypot(
                        gx - (i + column + F(0.5) + F(0.35) * np.cos(TAU * (t + h))),
                        gy - (j + row + F(0.5) + F(0.35) * np.sin(TAU * (t + h * F(1.7)))))
                    near = d < f1
                    f2 = np.where(near, f1, np.minimum(f2, d))
                    wave, f1 = np.where(near, h, wave), np.where(near, d, f1)
            level = 1 - _step(c.width * 0.5, c.width * 0.5 + feather + 0.02, f2 - f1)
        else:
            gx = (qx - qy * F(0.57735)) * repeats * 2 + 64
            gy = qy * F(1.1547) * repeats * 2 + 64
            i, j = np.floor(gx), np.floor(gy)
            upper = ((gx - i) + (gy - j) > 1).astype(np.float32)
            wave = _hash(i * 2 + upper, j * 2 + upper)
            glow = F(0.5) + F(0.5) * np.cos(TAU * (t + wave))
            level = _step(1 - c.width - feather, 1 - c.width + feather, glow)
        if c.edge_only:
            w, style = c.edge_width, EDGE_STYLES.index(c.edge_style)
            if style == 1:
                level = level * np.exp(-3 * p["edge"] / F(w))
            else:
                ramp = _step(w * 0.5, w, p["edge"])
                level = level * (1 - ramp if style == 0 else ramp)
        low, high = c.z_range
        if low > 0:
            level = level * _step(low - 0.01, low + 0.01, p["z"])
        if high < 1:
            level = level * (1 - _step(high - 0.01, high + 0.01, p["z"]))
        tint = self._tint(c, p, level, wave, radius, angle, clock)
        back, alpha = np.array(c.background, F), F(c.color[3])
        level = np.asarray(level, F)[:, None]
        rgb = back[:3] * back[3] * (1 - level) + tint * alpha * level
        return rgb * F(c.brightness), back[3] * (1 - level[:, 0]) + alpha * level[:, 0]

    def _tint(self, c, p, level, wave, radius, angle, clock):
        stops = np.array([c.color[:3], *(s[:3] for s in c.palette)], F)
        count = len(stops)
        if count == 1:
            return stops[0]
        source, span = COLOR_SOURCES.index(c.color_by), c.color_span
        if source == 0:
            at = np.clip(level * F(span), 0, 1) * (count - 1)
        else:
            s = [None, wave, p["path"], radius * 2, angle, p["z"], p["module"], p["part"],
                 np.zeros_like(radius)][source]
            at = _fract(s * F(math.floor(span + 0.5) if source == 4 else span)
                        + F(clock * c.color_speed)) * count
        low = np.minimum(np.floor(at), count - 1)
        mix = _step(0, 1, at - low)[:, None]
        first = low.astype(int)
        return stops[first] * (1 - mix) + stops[(first + 1) % count] * mix

    def frame(self, seconds):
        """RGB light at this moment, height x width x 3, uint8."""
        s = self.settings
        clock = seconds * s.bpm / 60 if s.bpm > 0 else seconds
        total = np.zeros((len(self.index), 3), F)
        for number, (content, chosen, points) in enumerate(self.layers):
            if not len(points["x"]):
                continue
            rgb, alpha = self._layer(content, points, clock)
            where = slice(None) if chosen is None else chosen
            if number == 0:
                total[where] = rgb
                continue
            under, opacity = total[where], F(content.opacity)
            mode, light = BLENDS.index(content.blend), rgb * opacity
            total[where] = (
                under * (1 - alpha[:, None] * opacity) + light if mode == 0 else
                under + light if mode == 1 else
                1 - (1 - np.minimum(under, 1)) * (1 - np.minimum(light, 1)) if mode == 2 else
                under * (1 - opacity + rgb * opacity) if mode == 3 else
                np.maximum(under, light) if mode == 4 else np.abs(under - light))
        total = np.maximum(total, 0)
        if s.hue_shift > 0:
            a, k = 2 * math.pi * s.hue_shift, 0.57735
            turned = total[:, [1, 2, 0]], total[:, [2, 0, 1]]
            total = np.maximum(total * F(math.cos(a)) + F(k * math.sin(a)) * (turned[1] - turned[0])
                               + F(k * k * (1 - math.cos(a))) * total.sum(axis=1, keepdims=True), 0)
        if s.saturation != 1:
            grey = (total @ np.array((0.299, 0.587, 0.114), F))[:, None]
            total = np.maximum(grey + (total - grey) * F(s.saturation), 0)
        if s.gamma != 1:
            total = total ** F(s.gamma)
        gain = s.master
        if s.bpm > 0:
            gain *= 1 - s.beat_flash * (1 - math.exp(-4 * _fract(seconds * s.bpm / 60)))
        image = np.zeros((self.size[0] * self.size[1], 3), np.uint8)
        image[self.index] = np.clip(total * F(gain) * 255 + F(0.5), 0, 255).astype(np.uint8)
        return image.reshape(*self.size, 3)


def loop_settings(settings, seconds):
    """Nearest speeds that finish whole cycles, so the last frame leads into the first.

    With a tempo the loop length is rounded to whole beats instead of changing the tempo.
    """
    if settings.bpm > 0:
        beats = max(1, round(seconds * settings.bpm / 60))
        seconds, clock = beats * 60 / settings.bpm, beats
    else:
        clock = seconds

    def whole(speed, step=1):
        if speed == 0:
            return 0.0
        cycles = max(step, step * round(abs(speed) * clock / step))
        return math.copysign(cycles / clock, speed)

    def content(c):
        return replace(c, speed=whole(c.speed, 2 if c.effect == 'checker' else 1),
                       color_speed=whole(c.color_speed))

    return replace(content(settings), layers=tuple(content(c) for c in settings.layers)), seconds


def load_projector_view(directory):
    """Data images, artwork and settings of an exported build (or its projector folder)."""
    root = Path(directory)
    for folder in (root / "projection/projector", root / "projector", root):
        if (folder / "local.png").is_file() and (folder / "projector.json").is_file():
            break
    else:
        raise ValueError(f"{root}: no projector view; build the design first")
    record = json.loads((folder / "projector.json").read_text())
    if set(DATA_IMAGES) - set(record["inputs"]):
        raise ValueError(f"{root}: made before layered content; build the design again")
    images = {name: Image.open(folder / Path(record["inputs"][name]).name).convert("RGBA")
              for name in DATA_IMAGES}
    artwork = folder / "artwork.png"
    images["artworkImage"] = Image.open(artwork).convert("RGB") if artwork.is_file() else None
    settings = projection_from_dict(json.loads((folder / "projection.json").read_text()))
    return images, settings


def mock_up(light, artwork, room=0.16):
    """Projected light on the unlit plywood in a dim room."""
    wood = np.asarray(artwork, np.float32) / 255
    # Paint or pale birch returns most of the light; its own colour tints the rest.
    result = wood * room + (np.asarray(light, np.float32) / 255) * (0.35 + 0.65 * wood)
    return np.clip(result * 255 + 0.5, 0, 255).astype(np.uint8)


_worker = {}


def _start(images, settings, artwork, room):
    _worker.update(renderer=Renderer(images, settings), artwork=artwork, room=room)


def _render(seconds):
    frame = _worker["renderer"].frame(seconds)
    if _worker["artwork"] is not None:
        frame = mock_up(frame, _worker["artwork"], _worker["room"])
    return frame.tobytes()


CODECS = {
    # suffix, ffmpeg options, multiple that both sides must have
    'h264': ('.mp4', ['-c:v', 'libx264', '-crf', '14', '-preset', 'medium', '-pix_fmt', 'yuv420p',
                      '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709',
                      '-movflags', '+faststart'], 2),
    'prores': ('.mov', ['-c:v', 'prores_ks', '-profile:v', '3', '-pix_fmt', 'yuv422p10le'], 2),
    'hap': ('.mov', ['-c:v', 'hap', '-format', 'hap_q', '-chunks', '4'], 4),
    'png': ('', [], 1),
}


def _sized(images, longest, multiple):
    """Nearest-neighbour scaling: data must never be blended between surfaces."""
    width, height = images["localData"].size
    scale = min(longest / max(width, height), 1) if longest else 1
    size = tuple(max(multiple, int(round(n * scale / multiple)) * multiple) for n in (width, height))
    result = {}
    for name, image in images.items():
        if image is None:
            continue
        smooth = name == "artworkImage"
        result[name] = image if image.size == size else image.resize(
            size, Image.Resampling.LANCZOS if smooth else Image.Resampling.NEAREST)
    return result, size


def render_loop(directory, out, *, seconds=8.0, fps=30, longest=None, codec='h264',
                settings=None, on_artwork=False, workers=None, force=False):
    """Write one seamless loop of the projector view; returns what was rendered."""
    if codec not in CODECS:
        raise ValueError('codec: use ' + ', '.join(CODECS))
    if not 0.2 <= seconds <= 600 or type(fps) is not int or not 1 <= fps <= 120:
        raise ValueError('loop length requires 0.2..600 seconds and fps 1..120')
    images, saved = load_projector_view(directory)
    settings, seconds = loop_settings(settings or saved, seconds)
    suffix, options, multiple = CODECS[codec]
    images, size = _sized(images, longest, multiple)
    artwork = images.pop("artworkImage", None)
    if on_artwork and artwork is None:
        raise ValueError('this build has no artwork image; build it again for a mock-up')
    out = Path(out)
    if codec != 'png' and out.suffix != suffix:
        out = out.with_name(out.name + suffix)
    if out.exists() and not force:
        raise FileExistsError(f'{out}: output exists; use --force')
    count = max(1, round(seconds * fps))
    times = [seconds * n / count for n in range(count)]
    encoder = None
    if codec == 'png':
        out.mkdir(parents=True, exist_ok=True)
    else:
        program = shutil.which('ffmpeg')
        if program is None:
            raise ValueError('ffmpeg is not installed; use --codec png for numbered images')
        out.parent.mkdir(parents=True, exist_ok=True)
        encoder = subprocess.Popen(
            [program, '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24',
             '-s', f'{size[0]}x{size[1]}', '-r', f'{count / seconds:.6f}', '-i', '-',
             *(['-vf', 'scale=out_color_matrix=bt709'] if codec == 'h264' else []),
             *options, str(out)], stdin=subprocess.PIPE)
    with ProcessPoolExecutor(workers, multiprocessing.get_context('spawn'), initializer=_start, initargs=(
            images, settings, artwork if on_artwork else None, 0.16)) as pool:
        # Short batches keep a long loop out of memory.
        for start in range(0, count, 48):
            batch = pool.map(_render, times[start:start + 48], chunksize=4)
            for number, data in enumerate(batch, start):
                if encoder is None:
                    Image.frombytes('RGB', size, data).save(out / f'frame-{number:05d}.png',
                                                            compress_level=1)
                else:
                    encoder.stdin.write(data)
    if encoder is not None:
        encoder.stdin.close()
        if encoder.wait():
            raise ValueError('ffmpeg could not encode the loop')
    return {'out': str(out), 'frames': count, 'seconds': round(seconds, 4),
            'fps': round(count / seconds, 4), 'size': list(size), 'codec': codec}
