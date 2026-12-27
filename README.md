# Parametric Deco

Generate varied plywood relief sculptures from one configuration workflow.
Choose **laminar**, **layered-creature**, **radial-weave**, **rib-study**,
**mandala**, **moth**, or one of the abstract styles **strata**, **shards**,
**vortex** and **moire**, then adjust that style's parameters. Each style keeps its useful geometry and joinery;
all share immutable manufactured inventory, laser cuts, preview and projection
assets. Nominal plywood is 6 mm. Width, height and depth are independent requests;
manufacturing dimensions never scale with the artwork.

Python 3.11–3.13 is supported.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.lock
python -m pip install --no-deps -e .
parametric-deco styles
parametric-deco init --style laminar --out my-design.json
parametric-deco build my-design.json --out build/my-design
parametric-deco preview build/my-design
parametric-deco visuals build/my-design --out build/my-visuals --visible-only
parametric-deco render build/my-design --out build/my-show.mp4 --seconds 16
```

On Windows, activate with `.venv\Scripts\activate`. Open the localhost URL printed
by preview, drag to orbit, click to identify, and inspect the exploded assembly.
Edit `style`, its `parameters`, and shared manufacturing settings in JSON. The
[design guide](docs/design.md) covers every parameter, limits, curated examples,
actual CAD gallery, schema-v2 rewrite instructions and inventory reuse.

The optional [desktop editor](docs/implementation/desktop.md) exposes every
parameter, regenerates validated CAD automatically, and keeps an orbitable preview
visible while you tune a design. Install with `python -m pip install -e ".[gui]"`,
then run `parametric-deco gui` (or `parametric-deco-gui`).

From a fresh checkout, `scripts/setup-env.ps1` (Windows PowerShell) or
`scripts/setup-env.sh` (macOS/Linux) creates `.venv`, installs `requirements.lock`,
installs this package with `--no-deps`, and installs the pinned PySide6 extra.
`scripts/run-gui.ps1` and `scripts/run-gui.sh` open the editor. An optional
argument is a schema-v2 configuration, for example
`.\scripts\run-gui.ps1 examples\organism-low.json`.

Optional [hidden addressable lighting](docs/implementation/concealed-led.md) follows the outline of the
artwork: WS2812B-style strips stand on curved plywood rails behind it and throw a halo onto the board. Rails
bolt into free board holes, and all wires run behind the board on planned routes. The export has a front plan,
a wiring drawing seen from behind, cut lists and an LED position map for the controller. Where the artwork sits
too low for rails, small clamps carry the strips instead. Set `lighting.enabled` to `true` in JSON or the desktop
tree; `examples/*-led.json` show it on six styles.

| Rails from the front | Wiring from behind | Glow (sketch) |
| --- | --- | --- |
| ![](docs/implementation/images/led-rails/plan.webp) | ![](docs/implementation/images/led-rails/wiring.webp) | ![](docs/implementation/images/led-rails/glow.webp) |

There are **ten implemented generators** and **27 example configurations**, including geometry presets and supported inventory poses. The [complete matched gallery](docs/implementation/gallery.md) shows every example, its actual mounting hardware, and exact end-support evidence. All nominal-size designs use the **same physical backplate and hole grid**; 800/1400 mm presets require different board stock sizes.

The same orthographic cameras, materials and framing apply below. Front looks onto XY from +Z; three-quarter shows relief. Blue-grey end-clamp hardware is real modeled geometry; [mounting details](docs/implementation/mounting.md) explain the load paths.

| View | Laminar · `organism-low` | Layered creature · `creature-alien-six` | Radial weave · `radial-weave` | Rib study · `single-module` |
| --- | --- | --- | --- | --- |
| Front | ![](docs/implementation/images/gallery/laminar/front.png) | ![](docs/implementation/images/gallery/layered-creature/front.png) | ![](docs/implementation/images/gallery/radial-weave/front.png) | ![](docs/implementation/images/gallery/rib-study/front.png) |
| Three-quarter | ![](docs/implementation/images/gallery/laminar/three-quarter.png) | ![](docs/implementation/images/gallery/layered-creature/three-quarter.png) | ![](docs/implementation/images/gallery/radial-weave/three-quarter.png) | ![](docs/implementation/images/gallery/rib-study/three-quarter.png) |

| View | Mandala · `mandala-lotus` | Moth · `moth-emperor` |
| --- | --- | --- |
| Front | ![](docs/implementation/images/gallery/mandala/front.png) | ![](docs/implementation/images/gallery/moth/front.png) |
| Three-quarter | ![](docs/implementation/images/gallery/mandala/three-quarter.png) | ![](docs/implementation/images/gallery/moth/three-quarter.png) |
| Projected show (simulated) | ![](docs/implementation/images/projection/lotus-bloom.webp) | ![](docs/implementation/images/projection/moth-flight.webp) |

| View | Strata · `strata-basin` | Shards · `shards-burst` | Vortex · `vortex-scythe` | Moire · `moire-swirl` |
| --- | --- | --- | --- | --- |
| Front | ![](docs/implementation/images/gallery/strata/front.png) | ![](docs/implementation/images/gallery/shards/front.png) | ![](docs/implementation/images/gallery/vortex/front.png) | ![](docs/implementation/images/gallery/moire/front.png) |
| Three-quarter | ![](docs/implementation/images/gallery/strata/three-quarter.png) | ![](docs/implementation/images/gallery/shards/three-quarter.png) | ![](docs/implementation/images/gallery/vortex/three-quarter.png) | ![](docs/implementation/images/gallery/moire/three-quarter.png) |

![The four abstract styles under their own projection looks](docs/implementation/images/projection/abstract-looks.webp)

Projection content is built from up to six layers with nine effects, twelve coordinates,
colour ramps, tempo and part selection. Pick one of the named looks or compose your own:
see [projection content](docs/implementation/projection-content.md).

Creature anatomy is centered on equivalent grid rows; radial defaults to a vertical
90° orientation with grid-matched cuts. Both views share the same exported assembly;
[current gallery evidence](docs/implementation/gallery-evidence.json) records provenance
and measured bounds.

Build exports SVG cuts, a hardware shopping list, quantities, fit coupon, scale check, immutable inventory,
identified GLB/JSON, offline viewer, inspection images, assembly instructions and
validation report. `reconfigure CONFIG --inventory SAVED --out DIRECTORY` reuses
manufactured cuts at supported placements. Changing geometry requires new cuts;
old saved parts are never resized. Current stock uses one equilateral triangular grid: 50 mm X pitch, 25√3 mm row pitch and 25 mm alternate-row offset about (0,0). Default laminar artwork, layer heights and all mounts repeat exactly at 120°; creature construction and every support stack reflect exactly left/right. Earlier square-row grid stock requires a new manufacturing revision. Inventories predating the universal-grid separated-end support revision require new cuts; saved old parts are never silently drilled. Curled parts are checked against their actual root/distal paths rather than rectangle extrema; deficient older cuts require a new manufacturing revision. Each long structural panel has separated end clamps, with rigid compression tubes in every actual gap and deco bores directly aligned to the common board grid. No offset adapters are needed. The default laminar style supports identical
inventory replay; creature posture, radial and rib-study arrangements offer
bounded reuse. See the guide before choosing cuts.

This is a CAD and physical-test candidate, not a load-rated installation.
The project exports ISF/PNG resources and [manual host setup](docs/implementation/arena.md).

Technical references: [architecture](docs/software-architecture.md),
[fabrication](docs/implementation/fabrication.md), [joint mechanics](docs/implementation/joint-mechanism.md),
[visual data](docs/implementation/visual-data.md),
[projection content](docs/implementation/projection-content.md), [validation](docs/implementation/validation-status.md).

```sh
python -m pytest -q -rs
python -m ruff check .
python tests/run_examples.py
```

One complete implementation review is required by AGENTS.md. The owner has not
selected a project-wide licence; dependencies retain their upstream licences.
