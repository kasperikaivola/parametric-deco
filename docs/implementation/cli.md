# CLI

Install (Python 3.11–3.13, tested here on 3.12):

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.lock
python -m pip install --no-deps -e .
parametric-deco styles
parametric-deco init --style laminar --out my-design.json
parametric-deco validate my-design.json
parametric-deco build examples/single-module.json --out build/single
parametric-deco preview build/single
parametric-deco visuals build/single --out build/single-visuals
parametric-deco build examples/intertwined.json --out build/intertwined
parametric-deco reconfigure examples/reconfigured.json --inventory build/intertwined/inventory.json --out build/reconfigured
parametric-deco visuals build/reconfigured --out build/reconfigured-visuals
```

Projection content without the desktop editor:

```sh
parametric-deco looks
parametric-deco build examples/moth-emperor.json --out build/moth
parametric-deco render build/moth --out build/moth-show.mp4 --seconds 16 --fps 60
parametric-deco render build/moth --out build/moth-show.mov --codec hap --look aurora
parametric-deco render build/moth --out build/preview.mp4 --on-artwork --size 720
```

`render` writes one seamless loop of the projector view, to be played on one corner-pinned
slice. Speeds are rounded to whole cycles of the loop. `--codec` is `h264`, `prores`, `hap`
(all through an installed ffmpeg) or `png` for numbered images. `--on-artwork` simulates the
light on the plywood for sharing; it is not projector content.
See [projection content](projection-content.md).

The preview binds only to 127.0.0.1:8765. Open the printed URL; Ctrl+C stops
it. Drag or use Front/Side/Three-quarter, explode, toggle backing/hardware or
individual parts, and click a part for its instance and definition revision.
It is an orthographic WebGL viewer with contours and a height cue, and a plain canvas
fallback; use GLB in a dedicated viewer for higher-quality rendering.
No CDN or external JavaScript is used. Source lives in package resources;
the preview/ directory mirrors them for easy inspection.

Errors return nonzero and name the relevant field/part. Existing nonempty
outputs require explicit --force. Export stages files before copying them
into the target; --force overwrites generated names and preserves unrelated
notes. Obsolete generated files are removed only when the previous manifest
identifies them and their hashes still match. A modified obsolete file blocks
the rebuild so it can be moved or preserved explicitly. Unsafe manifest paths
and symlink redirects are rejected before changing outputs.


Atlas controls (selection happens before packing):

```sh
parametric-deco visuals build/single --out build/fronts --surfaces broad
parametric-deco visuals build/single --out build/edges --surfaces exterior
parametric-deco visuals build/single --out build/selected --surface m1-rib-0--front
```

The broad-face default omits edge and hole-wall tiles. `--surfaces all` includes
all explicit faces when needed. Tile texel sizes and selected/available counts
are recorded in atlas.json. Existing inventory configuration supports explicit
physical-ID assignments; see reconfiguration.md and examples/reconfigured.json.

Schema-v2 style/parameter controls and all current examples: [design guide](../design.md).
