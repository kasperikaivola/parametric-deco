# Unified design workflow

Choose a style, vary its parameters, then generate or place saved inventory.
Laminar is the default artwork; layered creature, radial weave, rib study, mandala,
moth and the abstract strata, shards, vortex and moire have different geometry and joinery behind the same public workflow.

## Generate and explore

```sh
parametric-deco styles
parametric-deco init --style laminar --out my-design.json
parametric-deco validate my-design.json
parametric-deco build my-design.json --out build/my-design
parametric-deco preview build/my-design
parametric-deco visuals build/my-design --out build/my-visuals --visible-only
```

`styles` prints each style and its complete default parameter object. `init`
writes a complete, editable configuration and refuses to overwrite an existing
file. Build and visuals refuse overwrite unless `--force` is explicit. All styles
use the same commands and export pipeline. `validate` constructs and checks CAD;
it is more than a JSON syntax check. A build writes nominal SVG cuts and quantity
manifest, fit coupon, scale check, inventory/assembly JSON, named GLB (metres),
offline preview, inspection PNGs, assembly/removal instructions and validation.

Minimal v2 configuration (also the meaning of `{}`):

```json
{"schema_version": 2, "style": "laminar", "parameters": {}}
```

Only the chosen style's parameters are accepted. Unknown fields and mixed style
controls fail. Counts require integers, not booleans or `4.0`. Numeric geometry
controls must be finite. Documented ranges bound exploration; not every combination
passes manufacturing geometry, clearances, root bearing, collisions and removal.
A failure is reported rather than deleting requested limbs, clipping contours or
scaling joints to fit. Change several independent controls to explore different
anatomy; changing only a complexity number is not the full design space.

| Style | Geometry and useful variation | Curated examples |
| --- | --- | --- |
| `laminar` (default) | Divergent laminae, eccentric chambers, daughter branches and varied relief; composition, local anatomy, complexity and millimetre size are separate controls | `organism-low`, `organism-medium`, `organism-high`, `organism-bilateral`, `organism-small`, `organism-large` |
| `layered-creature` | Layered shell and ribbed lateral/folded limbs; mask, armour or horn associations are valid alternate aesthetics. Counts, cavities, asymmetry, curl and rib/layer density change actual parts | `creature-alien-two`, `creature-mask`, `creature-alien-six`; `creature-mask-raised` reuses cuts |
| `radial-weave` | Two annular strands, six alternating crossings and a central aperture. Radius/amplitude/opening vary the braid; topology is deliberately bounded | `radial-weave`; `radial-weave-reconfigured` reuses cuts |
| `mandala` | Rings of pierced petals turned against each other around a rosette, as a dome or a bowl. Petal count, rings, twist, points and openwork change the flower | `mandala-lotus`, `mandala-sunflower` |
| `moth` | Solid wings behind a stained-glass lattice, floating eye spots and a segmented body with antennae | `moth-emperor`, `moth-luna` |
| `strata` | Contour plates of a seeded landscape: summits, valleys and open basins stacked like a relief map | `strata-basin`, `strata-summits` |
| `shards` | A cracked field of sharp cells at different heights, some opened into facet frames, some carrying a smaller shard | `shards-burst`, `shards-lattice` |
| `vortex` | Layers of spiral blades that turn against each other around a hub | `vortex-scythe`, `vortex-turbine` |
| `moire` | Two or three pierced discs whose patterns interfere and move as you walk past | `moire-swirl`, `moire-rings` |
| `rib-study` | Straight paired-spine modules with selectable rib profiles, station spacing and explicit placements. Useful mechanical study, with fewer integrated composition controls | `single-module`, `intertwined`; `reconfigured` reuses cuts |

Examples are `.json` files under `examples/`. They are current supported requests,
not compatibility aliases. The former rejected curl/loop generator, concept-only
studies and superseded design/review ledgers have been removed; Git retains history.
Current geometry algorithms remain distinct adapters because they produce useful
different topologies and joinery. This change does not claim new topology or
certify artistic success from a numeric complexity score.

For automatic CAD regeneration while editing all shared and style-specific controls,
use the optional [Python desktop editor](implementation/desktop.md).

## Shared settings and dimensions

All lengths use millimetres. Envelope defaults to 1000 × 1000 × 200 including
backing, rear clearance and hardware. Width, height and depth are independent
requests; style feasibility still applies. Nominal plywood defaults to 6 mm,
`material.measured_mm` to 6, `clearance_mm` to 0.2. Measure stock and prototype fit;
resizing artwork never rescales holes, stock, clearance or washers. Kerf is applied
once by laser software. Grade and finish are optional; no white paint is required.

| Setting | Meaning and style boundary |
| --- | --- |
| `envelope` | The polygon board fills the requested width and height; a rectangle stretches the regular outline. Bilateral and free (`none`) laminar layouts stretch with it, rotational symmetry stays round inside the shorter side and says so. Laminar sculpture fits XY with 2 mm boundary allowance and generates actual relief for depth; XY 800–1400, aspect ratio 0.7–1.4, depth 120–240. Other sculpture geometry retains explicit dimensions: creature scale/reach controls, radial millimetre radii, rib-study recipe. The envelope contains those parts rather than rescaling them; too small fails. |
| `material` | Nominal/measured thickness, measurement status (`assumed_unmeasured` or `measured`), fit clearance and optional grade/finish. Measured stock must remain within 1 mm of nominal. |
| `grid` | Pitch X 50, row pitch 25√3 ≈43.301270, alternate row offset 25, origins 0, bore diameter 6.5 and edge margin 15 by default. Every style locates its deco mounting bores directly on this same predefined grid, including laminar. |
| `backplate` | Identical physical polygon and full bore pattern for every style at matching stock size/settings; sides 8 and rotation 22.5° by default. No family-specific apertures, seats or extra drilling. |
| `mounting` | Rear clearance 10 (≥5.6: M6 head 4 + washer 1.6), hardware outward allowance 12 (≥8.6: washer 1.6, nyloc nut 6, one visible thread), washer radius 9 (9–15, DIN 9021 M6); root half-span 25√3 (40–55) controls rib-study wings. Grid bores must be 6.2–7 mm for the M6 clamps. Other styles derive root spacing. `bolt_edge_offset_mm` is null by default and keeps the present grid-hole choice. A number places the bolt centre that far from the piece edge: positive outside, negative inside, within −60 to 60 mm. The bore stays on the common grid and uses the nearest legal hole. Every clamp, including root bolts, is modeled with DIN dimensions and a buyable bolt length; rib clips are clearance envelopes. Every build also plans the wall hanging (`wall-mount.json`, see [mounting](implementation/mounting.md)). |
| `cutting_bed` | Optional width/height and spacing (default 5). Conservative rectangular shelf placement; oversized parts fail rather than shrink. Null gives individual cuts. |

## Laminar parameters

All rows below are inside `parameters` (except the explicit envelope rows).
| Group | JSON field | Default / range | Actual geometry effect |
| --- | --- | --- | --- |
| Composition | `parameters.arrangement` | `whorl`, `bilateral` | Orbiting focal field or staggered paired rows |
| Composition | `focal_count` | 6 / integers 3–9; exact C3 requires3,6,9; bilateral requires paired counts | Number of primary focal/appendage modules |
| Composition | `branching` | 2 / integers 1–3 | Maximum daughter branches per region; the field varies actual counts |
| Composition | `anatomy_phase_deg` | 0 / −180–180 | Shifts regional open/closed cavity and branch relationships |
| Composition | `phase_deg` | 17 / −180–180 | Whorl orientation and relative phase of regional anatomy |
| Composition | `spread` | 1 / 0.85–1.15 | Relative focal spacing before fitting the silhouette |
| Composition | `symmetry` | `rotational`, `bilateral`, `none` | Exact repeated 120° material/layer/mount orbits (whorl, focal_count 3/6/9), exact reflected pairs (bilateral arrangement, focal_count 4/6/8), or individually tilted forms |
| Complexity | `complexity` | 0 / integers 0–2 | Coordinated secondary lobes, segmentation and channels |
| Override | `secondary_lobes` | null / integers 0–1 | Null follows complexity; 1 adds an inner lobe per primary region |
| Override | `segmentation` | null / integers 0–5 | Integral curved divisions in each appendage, 1/2/3 by complexity |
| Override | `channels` | null / integers 0–3 | Longitudinal cut channels, 1/2/3 by complexity |
| Size | `envelope.width_mm`, `height_mm` | 1000 / 800–1400 | Generated composition size, with a 2 mm XY boundary allowance |
| Size | `envelope.depth_mm` | 200 / 120–240 | Actual relief and support heights; retains rear/hardware allowance |
| Style | `curvature` | 1 / 0.7–1.3 | Curvature over main paths, branches and divisions |
| Style | `taper` | 1 / 0.7–1.3 | Width distribution along paths |
| Style | `swelling` | 1 / 0.8–1.2 | Broadening and anatomical weight |
| Style | `angularity` | 0 / 0–0.6 | Continuous modulation of sweep radius along the path |
| Style | `asymmetry` | 0.12 / 0–0.2 | Controlled differences within the canonical motif, repeated exactly in symmetry modes |

Complexity 0/1/2 selects 1/2/3 internal divisions and channels, and optional inner
lobes; explicit overrides replace those defaults.

Artwork is drawn in normalized units and fitted to the envelope, but the 10 mm
neck and 7 mm ligament minimums are physical. Where a lamina would fall below them
(strong curvature, low swelling, small envelopes or dense bilateral rows), that
lamina's details adapt in steps: the open cleft shortens, septa thicken to 12 mm
and finally channels are reduced. Silhouettes never change, rotated/mirrored copies adapt together, and every adaptation is listed in
the build warnings. Compact C3 motifs whose rotated copies would collide at a
shared layer height are moved radially until they clear. In a shallow relief, crossing
plates that would touch move to the nearest free height. Free layouts shrink slightly
when a tip would otherwise hang past a cut corner of the board. Layers sit a whole
number of millimetres above the board, so tubes can be cut to size. Subdivision accumulates material
without changing the primary paths/layout; channels intentionally remove material.
Low uses 7 plywood pieces including the common board; medium/high use 13. Metal end-clamp hardware is counted separately. Complexity describes anatomical detail,
not assembly effort. Whorl/bilateral and anatomy phase give different focal layouts.
Each plate has separated end clamps directly on universal board grid bores, with rigid tube standoffs filling the complete gap. No trestles, special board seats or offset adapters are needed. Detached plates need a cradle.

## Mandala parameters

Every petal is one plate on its own tube clamps, and the whole figure repeats exactly at
120°. Bores are 50 mm apart, so a ring may shrink or grow by up to 12 % until each petal has
bores inside its own outline. Where none fits, a round ear grows around the nearest bore.
All clamp positions stay solid; openings are cut around them with at least 10.4 mm of wood
between neighbours. Shares its envelope limits with laminar and stays round inside the
shorter side of a rectangle.

| Parameter | Default | Range | Effect |
| --- | --- | --- | --- |
| `petals` | 6 | 6, 9 or 12 | Petals in every ring |
| `tiers` | 3 | 2–4 | Rings of petals; alternate rings turn by half a petal |
| `petal_width` | 1.0 | 0.75–1.1 | Width relative to the space between neighbours |
| `pointedness` | 0.7 | 0–1 | From rounded petals to long points |
| `twist` | 0.35 | −0.6–0.6 | Sideways sweep of every petal |
| `counter_twist` | false | true or false | Alternate rings sweep the other way |
| `openwork` | 2 | 0–3 | Closed petals, frames, midribs, or fine side veins |
| `rosette` | 1.0 | 0.8–1.25 | Size of the centre plate |
| `rotation_deg` | 0 | −30–30 | Turns the whole flower on the board |
| `profile` | `dome` | `dome`, `bowl` | Centre highest or outer ring highest |

Twelve petals on an 800 mm board
crowd the centre; some combinations then report that no bore is free.

## Moth parameters

Left and right are exact mirror images around one body plate. The solid wings sit low and
catch the projection behind the raised lattice. The wings grow to the largest size that
fits the board and follow its proportions. With all layers it needs `envelope.depth_mm` of at least 130.

| Parameter | Default | Range | Effect |
| --- | --- | --- | --- |
| `wing_lift` | 0.35 | −0.5–1 | Drooping to raised forewings |
| `tail` | 0.75 | 0–1 | Round hindwings to long swallow tails |
| `scallop` | 0.5 | 0–1 | Waves along the outer wing edge |
| `lattice` | true | true or false | Raised veined plates over the solid wings |
| `veins` | 6 | 3–8 | Main veins per wing |
| `cross_veins` | 1 | 0–2 | Rows of bridges between the veins |
| `eye_spots` | 2 | 0–2 | None, forewings only, or all four wings |
| `eye_size` | 1.0 | 1–1.4 | Diameter of the eye rings; 1.0 is 132 mm |
| `abdomen` | 1.0 | 0.6–1.2 | Body length |
| `segments` | 7 | 3–10 | Waves along the abdomen |
| `antennae` | 1.0 | 0–1.1 | Antenna length; 0 removes them |

## Abstract styles

Strata, shards, vortex and moire share the laminar envelope limits and its plate pipeline.
Every generator picks its board bores before it cuts openings. A bore counts only where each
layer either surrounds the bolt with wood or stays clear of it, so one bolt often holds a whole
stack. Plates that would overhang more than about 230 mm get further clamps besides the two at
their ends. Openings keep 11 mm of wood between them. Where depth allows, the lowest layer sits
38 mm above the board, which leaves room for hidden LED rails; moire discs are too open to hide
rails and take clamps instead. `seed` picks another composition of the same character and always
gives the same cuts again.

### Strata parameters

| Parameter | Default | Range | Effect |
| --- | --- | --- | --- |
| `seed` | 7 | 0–999 | Another landscape |
| `peaks` | 3 | 1–5 | Summits; close ones can merge into a ridge |
| `basins` | 1 | 0–3 | Hollows between them; deep ones open down to the board |
| `layers` | 7 | 4–8 | Contour plates, 15 mm apart or more |
| `ruggedness` | 0.5 | 0–1 | Bends in the coast and the contours |
| `slope` | 0.9 | 0.6–1.5 | Below 1 wide plains with steep summits, above 1 broad high plateaus |
| `hollow` | true | true or false | Cuts away wood hidden under the next plate; looks the same |

Islands too small for two clamps are left out. Eight layers need `envelope.depth_mm` of about 145.

### Shards parameters

| Parameter | Default | Range | Effect |
| --- | --- | --- | --- |
| `seed` | 4 | 0–999 | Another fracture |
| `shards` | 15 | 6–22 | Number of cells |
| `irregularity` | 0.5 | 0–1 | From even cells to a wild mix of sizes |
| `focus` | 0.6 | 0–1 | Pulls small cells toward an impact point |
| `gap_mm` | 10 | 6–30 | Width of the cracks |
| `relief` | `burst` | `burst`, `crater`, `wave`, `scatter` | Highest at the impact, highest at the rim, a tilted wave, or random heights |
| `facets` | 0.5 | 0–1 | Share of cells opened into frames |
| `facet_ribs` | 1 | 1 or 2 | Ribs to the corners, or also a ring between them |
| `cores` | 0.35 | 0–1 | Share of cells that carry a smaller floating shard, largest first |

Cells that find no pair of bores are evened out step by step until all of them do. A floating
shard is skipped where its cell has no room for two more clamps.

### Vortex parameters

The figure repeats exactly at 120°, like a mandala, and stays round on a rectangle.

| Parameter | Default | Range | Effect |
| --- | --- | --- | --- |
| `arms` | 9 | 3, 6 or 9 | Blades in every layer |
| `layers` | 2 | 1–3 | Layers of blades below the hub |
| `sweep_deg` | 120 | 30–150 | How far a blade turns from hub to tip |
| `blade_width` | 0.8 | 0.5–1 | Width relative to the room between neighbours |
| `taper` | 0.6 | 0–1 | From blunt to drawn-out tips |
| `counter` | true | true or false | Alternate layers turn the other way |
| `stepped` | true | true or false | Upper layers are shorter |
| `slits` | 0 | 0–5 | Slim openings along every blade |
| `hub` | 1.0 | 0.8–1.3 | Size of the centre wheel |
| `rotation_deg` | 0 | −30–30 | Turns the figure; it may slip by part of a blade to meet the bores |

### Moire parameters

| Parameter | Default | Range | Effect |
| --- | --- | --- | --- |
| `pattern` | `swirl` | `rings`, `waves`, `rays`, `swirl` | Pattern of every disc; alternate swirls are mirrored |
| `layers` | 2 | 2–3 | Discs |
| `pitch_mm` | 30 | 26–48 | Distance between bars |
| `bar_mm` | 12 | 11–18 | Width of the bars |
| `turn_deg` | 6 | 0–30 | Turn from disc to disc; small angles give the largest fringes |
| `shift_mm` | 0 | 0–80 | Sideways shift from disc to disc, best with `rings` |
| `spokes` | 5 | 3–9 | Cross ties of `rings` and `waves`; no effect on the other patterns |
| `step` | 0.08 | 0–0.2 | Each disc in front is smaller by this share |
| `separation` | 0.6 | 0.2–1 | Distance between discs; more makes the fringes move faster as you walk |

## Layered-creature parameters

All fields are inside `parameters`.
| Parameter | Default | Range | Effect |
| --- | --- | --- | --- |
| `limb_count` |4| paired counts 2, 4, 6 | Active complete appendage modules |
| `cavity_count` |6| integer3–8 | Primary recesses selected from the anatomical cavity palette |
| `ribs_per_limb` |6| integer3–7 | Transverse ribs, cap slots, keys and required clips on EVERY limb |
| `shell_layers` |6| integer3–6 | Central shell plates, root column height and web height |
| `limb_layers` |4| integer3–5 | Shell/rail plates per limb, spacer quantities and cap elevation |
| `limb_reach` |1.0|0.85–1.05| Path reach about fixed mounting roots |
| `limb_width` |1.0|0.9–1.1| Swelling shell/rail widths and rib widths |
| `rib_height_mm` |65|45–80 mm| Peak transverse-rib height, modulated along the limb |
| `asymmetry` |0.08|0–0.15| Variation within one canonical limb, reflected exactly to its paired limb |
| `scale` |1.0|0.9–1.0| XY profile AND transverse rib-height scale; roots/stock/joinery retain physical sizes |
| `curl` |1.0|0.8–1.2| Terminal fold position |
| `posture` |`rest`|`rest`, `raised_crown`| Placement of an unchanged manufactured inventory |
| `hollow` | false | true or false | Cut away plywood hidden behind the next layer; same look, heights and clamps with about 15–20 % less material and weight |

`hollow` false is the solid stack, and the manufacturing request omits the field.
`hollow` true keeps the cap, every visible terrace and a 16 mm rim under the plate
above, around each bore, slot and cavity. Only the core that no viewer can see is
removed, so silhouettes, layer heights and clamp positions match the solid stack.

Rib slots and wedges are physical (wedges are 30 mm along the limb), so short
limbs limit `ribs_per_limb`: six limbs (with the short feelers) fit at most five
ribs at default reach. Validation reports the largest count that fits. When
crowded limbs or large cavities would push the head's compression columns through
limb plates, the head roots move to the nearest clear grid bores.

`scale` affects XY profiles and transverse rib height, with fixed roots and
joinery. It is not independent Z sizing; `rib_height_mm` is the local relief
control and envelope depth remains a budget. Layer counts also affect actual Z.
Examples vary two/four/six limbs and four/six/eight cavities. The finite cavity
palette and six root/path recipes are bounded style choices. Denser combinations
can fail slot ligaments or collisions. There is no artificial "laminar-only"
artistic restriction on this style.

This style has substantial assembly effort: default 179 plywood pieces, 98 spacer
rings and 24 rib wedges. Each cap/rib/wedge subassembly is serviced upside down in a
padded cradle. A 1:10 tapered wedge below the cap pulls each rib shoulder tight onto
it; a split pin or cable tie keeps the wedge from falling out. It is retained for its distinctive
layered relief, not presented as the simplest build.

## Radial-weave parameters

| Parameter | Default / range | Effect |
| --- | --- | --- |
| `radius_mm` | 300 / 250–340 | Mean strand radius |
| `amplitude_mm` | 65 / 50–80 | Alternating radial excursion; paths follow R ± A sin(3θ). Below 50 mm the strands crowd each other's root pads off the grid |
| `opening_radius_mm` | 180 / positive, ≤ radius − amplitude − 52 | Artwork opening clearing manufactured inner fins/root pads; universal board remains behind it |
| `lobes` | 3 only | Fixed six-crossing topology; other counts fail |
| `ribs_per_module` | 9 only | Fixed stations/joint topology; other counts fail |
| `rotation_deg` | 90 / multiples of 30 | New cuts choose roots at this orientation; root pads and end clamps align with the triangular grid only at 30° steps (any finite value on non-equilateral grids). Saved arrangements require compatible grid holes |
| `rib_permutation` | [0,1,2,3,4,5,6,7,8] | Integer permutation of central stations 2–6 only; 0,1,7,8 stay fixed |

Twelve curved modules contain 108 fins, 24 spines and twelve capture rails. Default
hardware-inclusive depth is 186 mm. Capture rails block inward fin withdrawal;
remove rails before sliding fins inward. Sampled dependencies require high
modules before the corresponding low modules. Larger requested envelope depth
does not inflate the manufactured relief.

## Rib-study parameters

`parameters.recipe` contains `length_mm` 300, `spine_separation_mm` 60,
`spine_height_mm` 80, `joint_datum_mm` 45, `rib_top_mm` 116,
`rib_bottom_mm` 10, `stations_mm` [70,130,190,250] and
`rib_widths_mm` [130,160,190,160]. Require bottom < datum < spine height < rib top;
stations are ascending and unique with root/end margins (55 mm from root,
15 mm from end) and stock+clearance+10 mm between stations. Rib widths require
one per station, at least separation+30 mm; paired slots require separation of
at least four times stock+clearance. Actual CAD checks still apply.

Changing the number of `stations_mm` without giving `rib_widths_mm` resamples the
default rib profile to the new count, and placements without `rib_order` /
`station_indices` use every station in order.

`parameters.placements` is a list with `module_id`, `x_mm`, `y_mm`, `angle_deg`,
`rib_order`, `station_indices`; see `intertwined.json` and `reconfigured.json`.
At least three unique ribs/stations per module are required. Optional
`spine_instance_ids` (two), `closure_instance_id` and `rib_instance_ids` explicitly
assign physical inventory parts; these require `reconfigure`. The full upper
closure blocks sampled upward rib withdrawals and has separated near-root/distal universal-grid clamps with rigid tubes.
See [joint mechanics](implementation/joint-mechanism.md).

## Manufacturing and saved inventory

`build` generates new cuts. `reconfigure` requires a manufactured inventory:

```sh
parametric-deco build examples/creature-mask.json --out build/creature
parametric-deco reconfigure examples/creature-mask-raised.json --inventory build/creature/inventory.json --out build/raised
parametric-deco visuals build/raised --out build/raised-visuals --visible-only
```

Changing style requires new cuts. For laminar, changing anatomy, complexity, size,
stock or mounting requires new cuts; saved inventory supports identical replay.
Creature permits `posture` changes on unchanged cuts; all manufacturing controls
must match. Radial permits compatible rotation/fin permutation; radius, amplitude,
stock/backing/mounting changes require new cuts. The universal-grid separated-end support revision requires new cuts relative to all earlier root-only manufacturing inventories; no saved part is converted, drilled or resized. Backplate sides and rotation participate in the manufacturing request for both styles. Rib study places actual saved
interfaces and profiles: its current recipe does not resize inventory, so use
placements/physical assignments to rearrange manufactured parts.

Public generation schema is now **2**; schema-1 requests and old top-level
`organism`, `creature`, `composition`, `module` and `placements` fail with a rewrite
instruction. To rewrite a request, select `laminar`, `layered-creature`, or
`radial-weave` respectively, then move that object's fields into `parameters`;
for rib study move `module` into
`parameters.recipe` and `placements` into `parameters.placements`. Then validate
as a new request. No automatic historical generation migration is promised.

Inventory serialization retains the style family identifiers, but wraps the final
physical cuts in the signed `triangular-symmetric-mounts-v3` machining record. Its
separately signed source placement template is historical digital input, not
another physical inventory. All final part IDs/revisions and the exact common
board remain authoritative on replay. Family names alone do not establish
compatibility. Root-only/family-board stock and rectangle-only stock that misses
actual curved endpoints require new cuts. All earlier square-row-grid revisions
require new manufacturing; their physical definitions remain immutable.
`examples/inventory.json` is retained unchanged as a historical fixture and is
not a current universal-support inventory.

## Actual CAD gallery

There are **ten generators**. The [complete matched gallery](implementation/gallery.md)
covers all 27 current example configurations (six laminar, four creature, two radial,
three rib-study and two of every other style); `examples/inventory.json` is a historical
inventory fixture, not another design. Geometry presets and saved-inventory pose/permutation examples
are labeled separately.

Every example has actual CAD front and three-quarter views plus mounting
views showing actual deco contours transparently over the common grid and
actual clamp columns, with station and module labels. Front
looks straight down −Z onto XY; the common three-quarter camera uses yaw −0.48
and pitch 0.30 radians, with the same palette, canvas and fit-to-frame policy.
Blue-grey end clamps are modeled metal geometry; original root/clip fasteners
remain simplified. Deco panels can be hidden in the support views without
changing hardware positions or geometry.

All 1000 × 1000 mm examples share the exact same board cut fingerprint, including
pitch, origin, stagger, parity and edge clipping. The common triangular lattice permits exact 120° mounting orbits; the old 50×50 staggered grid cannot. The 800/1400 mm laminar presets
use separate stock sizes with the same grid standard. Artwork channels and voids
remain in the deco; the universal board stays behind them. No family-specific
board aperture or laminar seat pattern is needed.

Creature artwork is initially centred by its measured anatomy bounds using an
actual placement transform. Original bores are inverse-placed from the fixed
world grid, so initial centering need not be a lattice translation. Only later
saved-stock pose changes are restricted to lattice-compatible deltas.
Raised-crown placement, radial 90°→270°/rib permutation, and the rib-study replay
reuse their source physical inventory without adding bores. Unsupported placements
fail instead of changing the saved stock. Radial low fin crests are trimmed at
the capture rail to remove the previous long unsupported tip projection.

[Mounting details](implementation/mounting.md) explain actual medial-path root/distal checks, radial arcs, straight spans, bore
and hardware alignment, compression tubes, construction-pad clearances and
all-parts load paths. [Gallery evidence](implementation/gallery-evidence.json)
records assembly/image hashes, exact stations, normalized panel locations,
upright contact schemes and validation for every example.

Run `python scripts/design_gallery.py` once to generate all gallery CAD, scene,
matched views and evidence. `--reuse` renders already exported `result.json`
assemblies without regenerating them. Images and GLB share cached tessellations.
Older family-specific evidence and `images/flow-organism` are historical
snapshots of earlier construction revisions, not current manufacturing guidance.

For manufacturing inspection, each build exports front, side, oblique,
three-quarter, exploded and joint-section views. The offline viewer supports
orbit, identify, visibility and explode controls using the same assembly.

## Validation boundary

Digital checks cover connected planar cuts, style-specific ligaments and bearing,
static interference, hardware corridors, envelope and sampled withdrawal paths.
They do not establish strength, continuous motion or aesthetic success.
Resources are ISF/PNG plus [manual host setup](implementation/arena.md),
not a fabricated Wire patch or Arena preset. Apply mapping once in Arena.
