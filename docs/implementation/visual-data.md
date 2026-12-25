# Surface atlas contract

Each selected face has its own tile with two-pixel
black gutters, identity, local face basis/contour and mapping in atlas.json.
Reverse faces are excluded, and so are purchased clamp hardware, lighting
carriers/strips and concealed joinery (spacers, register webs, retainers) unless
named explicitly with --surface. `--visible-only` samples every remaining part in
every style from `projection.projector_mm`. The board has a content tile only with
`projection.include_board`.

When lighting is enabled, `lighting_targets` lists each LED segment with its host
tile and the atlas UV / normalized world position of the lit edge, so projected
content can be timed or masked against the addressable segments. Projector visibility/occlusion is
not solved: map only faces which can actually receive the light.

PNG origin is top-left; local U points right and V up. Shader UV origin is
bottom-left. The manifest supplies both pixel_rect (top-left) and uv_rect
(bottom-left, minU/minV/maxU/maxV). Red +U and green +V cues and labels are
in calibration.png. Verify the actual host's PNG upload orientation before
mapping; a successful static test is not a guarantee of host conventions.

All data resources are RGBA8 PNG, stored without compression, ICC or gamma
profiles. Disable sRGB conversion, colour correction, resizing, mipmaps and
linear filtering for data. IDs use RGB24 big-endian with zero background;
use **nearest** sampling for IDs. No interpolated categorical identities.
Local RG are normalized face coordinates, B is global path phase, A valid.
World RGB are normalized assembly XYZ with bounds in the manifest. X and Y share one
scale centred on the board, so radial content is round on every envelope. Edges R
is distance to the **actual polygon boundary** including holes, divided by 100 mm;
`edge_width` 0.04 is therefore 4 mm on every part. G is the residual of the path phase:
`phase = (255*local.b + edge.g - 0.5)/255`. B runs from 0 to 1 along the nearest contour, so
light can travel around every outline and window. A is validity.

`parts.png` (`partData`) describes whole parts: R is the module's place in the content order,
G a fixed random value per part, and bit n of B says that layer n selects this part through
its `parts` patterns. Bit 7 is always set. A is validity.

Path phase follows the real medial curve of a lamina, limb or radial arc from root to
tip. All layers and ribs of one module share its interval, and mirrored creature limbs
share theirs, so a pulse travels along the sculpture with explicit intervals across
mechanical modules. Different ribs' path intervals meet at endpoints; this
is content adjacency, not a claim of physical surface continuity everywhere.

An 8-bit 1,000 mm world span has 3.922 mm steps and up to 1.961 mm rounding
error. `world-fine.png` (`worldFineData`) stores the residual of each channel, so
`xyz = (255*world + fine - 0.5)/255` (both sampled 0..1) resolves ~0.015 mm per
1,000 mm. World bounds cover projectable plywood only, not hardware or lighting
carriers. Local per-face coordinates/edge distance remain best for fine patterns;
local and world steps are quantified in atlas.json. Tile raster resolution imposes another
limit independent of encoding. Faces are selected before packing. Broad sheet faces are the default; outer
perimeter edges are opt-in with --surfaces exterior and hole walls with --surfaces
all. Repeated --surface INSTANCE--FACE selects only named faces. The allocator
preserves face aspect ratios and uses a common physical pixels/mm scale, with
four-pixel minimum dimensions and deterministic shelf placement. Each tile records
physical area and texel_size_mm, so users can judge actual surface resolution.
Allocation uses physical size, not an unavailable projector model. The full
surface list remains in assembly.json; selection does not discard geometry.

edge-pulse.fs exposes speed (including negative/zero), phase, color and width.
A floor on width avoids division/smoothstep degeneracy at zero. calibration.fs
shows the generated labels and asymmetric cues, optionally overlaid with a
grid. Both are real ISF 2 fragment sources with explicit image inputs. CPU
reference/static metadata tests pass; offscreen/proprietary host checks are
explicitly skipped without a configured host. This atlas is **unmapped
content**: apply geometric mapping once, in Arena. Calibration is separate.

## Projector view

`projection/projector/` holds the same data images as seen by the projector: every
pixel is looked up along the light ray from `projection.projector_mm` (X, Y from the
board centre, Z from the wall, in mm) through the board plane, including shadows cast
by higher layers and bolts. `projector.json` records the board rectangle in pixels and
how far a flat mapping would miss the outermost raised edge, typically 20–40 mm.
`artwork.png` shows the unlit plywood from the lens. Load the data images with the same
`projection.fs`, or [render a loop](projection-content.md#play-it), and map **one** slice: corner-pin it
until the white contours of `calibration.png` sit on the board outline. Measure the
lens position first; moving the projector needs a new export. `projector_pixels` sets
the longer image side. The per-face atlas remains available for manual slices.
