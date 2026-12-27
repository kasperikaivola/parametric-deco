# Projection content

The optional `projection` object describes what the projector shows. It never changes the
manufactured parts. Content is a base layer plus up to five overlays:

```json
{
  "style": "moth",
  "projection": {
    "enabled": true,
    "effect": "noise", "repeats": 2, "width": 0.6,
    "color": [0.02, 0.1, 0.4, 1], "palette": [[0, 0.75, 0.75, 1], [0.95, 0.35, 0.05, 1]],
    "layers": [
      {"effect": "pulse", "coordinate": "outline", "wave": "comet", "speed": 0.25,
       "edge_only": true, "edge_width": 0.05, "parts": ["*lattice*"], "blend": "add"}
    ]
  }
}
```

## Looks

`"projection": {"preset": "aurora"}` starts from a named look. Any other field next to
`preset` replaces that field of the look. `parametric-deco looks` lists them.

![Looks on the moth and the mandala](images/projection/looks.jpg)

`lotus-bloom` and `moth-flight` are made for the mandala and the moth: they name the parts of
those designs and also light the board. All other looks suit every style. `contour-tide`,
`fracture`, `whirl` and `interference` were tuned on strata, shards, vortex and moire:

![Four looks on the abstract styles](images/projection/abstract-looks.webp)

## Layer settings

| Setting | Values | Effect |
| --- | --- | --- |
| `effect` | `pulse`, `rings`, `checker`, `solid`, `plasma`, `noise`, `sparkle`, `cells`, `triangles` | What is drawn |
| `coordinate` | see below | What a pulse travels along |
| `wave` | `pulse`, `sine`, `triangle`, `comet` | Cross-section of pulses and rings; a comet has a bright head and a tail |
| `speed` | −2–2 | Cycles per second, or per beat with `bpm`. Negative reverses |
| `phase`, `repeats` | 0–1, 0.1–32 | Start and number of repetitions |
| `width`, `softness` | 0–1, 0.001–0.5 | Bright share of a cycle (or size, coverage), and its blur |
| `mirror` | true or false | Runs from the middle to both ends |
| `warp`, `warp_scale` | 0–1, 0.5–16 | Organic bending and its fineness |
| `twist` | −8–8 | Turns the pattern with distance from the centre; with `angle` this gives spirals |
| `center` | X, Y in −1–1 | Pattern centre in half board widths from the board centre |
| `stagger`, `scatter` | −4–4, 0–1 | Delay in cycles from the first to the last module, or random per part |
| `parts` | list of patterns | Only parts whose instance or module name matches, or `role:NAME` |
| `edge_only`, `edge_style`, `edge_width` | `line`, `glow`, `inside`; 0.001–1 | Restrict to contours, fade away from them, or keep clear of them. 0.05 is 5 mm |
| `z_range` | low, high in 0–1 | Only this share of the relief depth |
| `color`, `background` | RGBA in 0–1 | Bright and dark colour of the pattern |
| `palette` | up to 3 RGBA | Further colour stops after `color` |
| `color_by` | `level`, `wave`, `path`, `radial`, `angle`, `height`, `module`, `part`, `time` | What chooses the colour stop |
| `color_span`, `color_speed` | 0–8, −2–2 | Repetitions and cycling of the colours |
| `brightness` | 0–2 | Of this layer |
| `blend`, `opacity` | `normal`, `add`, `screen`, `multiply`, `lighten`, `difference`; 0–1 | Overlays only |

Coordinates: `path` follows the real centre line of each part from root to tip, and continues
across modules. In the mandala it runs from the rosette outward, in strata, vortex and moire
from the board to the front, and in shards from one shard to the next. Inside eyes, the rosette,
hubs and moire discs it runs from their own centre. `local_u`, `local_v` span one face; `world_x`, `world_y`,
`world_z` and `radial` span the artwork; `angle` turns around the centre; `outline` runs along
each contour and window; `edge` counts 100 mm inward from the contour; `module` and `part`
light whole parts one after another.

## Settings for the whole picture

`master`, `gamma`, `saturation` and `hue_shift` grade the sum of all layers. `bpm` (up to 180)
turns every speed into cycles per beat, and `beat_flash` dips the light between beats.
`include_board` also puts content on the backplate; select it with `role:backplate`.
Use an atlas of 2048 × 2048 then, because the board takes a large tile.
`projector_mm` and `projector_pixels` set the [projector view](visual-data.md#projector-view).

## Play it

Every motion repeats after one cycle, so loops have no seam.

1. **As a clip.** `parametric-deco render BUILD --out show.mov --codec hap --seconds 16`
   renders the projector view. Play it on one slice, corner-pinned with
   `projection/projector/calibration.png`.
2. **Live.** Load `projection.fs` and the five data images in Wire. The base layer exposes
   every number and colour; overlays expose speed, phase, repeats, width, brightness, opacity
   and colour as `layer2Speed` and so on. Part patterns, blend modes and effects of overlays
   are fixed in the export.
3. **In the viewer.** Switch looks and layers, and set the room light, on the 3D model.

The viewer, the ISF shader and the clips use the same program: `resources/projection.glsl`
for the first two, and `visuals/software.py` as its numpy counterpart.
