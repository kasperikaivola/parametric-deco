# Ambiguous organism — candidate assembly, family v3

Prototype one complete rib/tab/wedge joint and one root stack first.
The generic fit coupon checks stock slot width only, not these whole joints.

All wood uses one measured thickness t (6 mm initially). The central shell and configured limb modules use armour
plates, two alignment webs, cut-plywood root spacer rings and two root bolts each.
Levels in assembly.json are multiples of t above the backing front. Root spacers
fill every unoccupied level, making continuous compression columns to the cap.
The cap has no root-web slots and blocks outward web withdrawal. Webs register
alignment; they are not structural ratings. mounting-hardware.json lists every root
bolt and end clamp with its real length.

## Transverse ribs and wedges

The number of shaped transverse ribs is limb_count × ribs_per_limb. Read the
actual blade_joints and IDs in assembly.json; no fixed pair or fin count is added.
Each rib has a 28 mm wide foot through a closed cap slot (clearance added
only to the slot). Its shoulders bear on the cap front. Behind the cap, a plywood
wedge standing on edge passes through the window in the foot. Its straight edge
bears on the cap underside; its lower edge tapers 1:10. Push the wedge in, thin end
first, until the rib no longer moves: this takes up stock and laser tolerance.

The window reaches into the cap thickness, so the wedge can only press on the cap.
The foot ends 1 mm above the plate below. The thin end has a 2.5 mm hole for a split
pin or cable tie, which keeps a loosened wedge from falling out. Fit one per wedge;
the quantity is on the shopping list in mounting-hardware.json.

The cap is four t above the preceding plate, leaving a three-t clear gap for the
feet and wedges. At the two root columns, extra spacer rings fill that separation.

Build the cap/rib subassembly upside down on a padded support. Insert each foot
through its labelled cap slot. Drive its wedge from the accessible underside until
both shoulders sit on the cap, then fit the split pin or tie. Do this BEFORE placing the cap on the lower module stack.
Fins and wedges are not intended to be serviced blindly between mounted layers.

## Complete modules and removal

Build the lower plate/spacer stack in a flat supported tray using actual IDs and
levels. Insert alignment webs through their closed slots. Put the supported cap,
ribs, wedges and clips on top. Use two temporary root alignment rods while stacking;
maintain compression during transfer. Install lower hooks and crowns before the
central shell, whose layers overlap their roots. Secure two root bolts per module
through all plate/spacer bores and the specified backing-grid holes.

For removal, support the central shell, release its two bolts and lift outward
first. Follow composition.removal_order for complete appendages. Maintain tray
support and compression: these stacks are NOT self-locking after unbolting. To
service ribs, take the complete module to the workbench, support the lower stack
and lift off the entire cap/rib subassembly. Turn it over in a cradle to access
wedges and clips. Do not suspend or carry a module by its ribs, hooks or wedges.

Digital checks cover static solids, window engagement, shoulder/wedge bearing and
sampled whole-module +Z extraction every 12 mm through 240 mm. They do not certify
continuous assembly paths, real tool/finger access or safe detached handling.
The rib-joint image is an actual local mesh section; exploded offsets are only
identification aids. No physical load, wear or handling tests have been performed.

## Inventory and projection

Family creature-organism-v3 requires NEW CUTS compared with all v1/v2 inventories.
Do not reuse the old inventory merely because filenames or module IDs match.
Within v3, rest and raised_crown use the SAME manufactured inventory: move each
complete crown by its prescribed grid offset. All ribs, wedges and clips move with
that module. Unique plates and ribs do not interchange across stations or sides.
Only identical definitions/revisions, including wedges/spacer rings and
matching webs, interchange. Changed scale, curl, thickness or clearances needs
NEW CUTS. Use existing-inventory reconfigure to verify a proposed arrangement.

Projection-visibility.json samples broad shell faces from the configured projector using
actual extruded contours/holes. Thin rib edges can self-shadow and are not treated
as broad frontal projection targets. Use --visible-only for recommended atlas IDs.
Wire/Arena compilation, projector calibration and real illumination still need a host pass.
