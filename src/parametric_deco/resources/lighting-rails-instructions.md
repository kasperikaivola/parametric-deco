# LED rails

The strips stand on curved plywood rails behind the artwork and shine outward over the board.
Rails use free holes of the board; no artwork part is drilled or changed. Fit everything
below before the artwork goes on the board.

Drawings in `views/`: `lighting-plan.png` (front), `lighting-wiring.png` (back, mirrored),
`lighting-section.png` (cross-section), `lighting-glow.png` (how the light spreads).
`lighting-wiring.svg` is the back view at 1:1. `lighting-bom.json` lists what to buy.

## 1. Glue the rails

The parts of rail 3 are `led-03-base`, `led-03-rail-1` and, on most rails, `led-03-hood`.
Stack them in this order from the board outward, line up the bolt holes and the curved strip
edge, and glue with wood glue. Keep glue out of the small tie slots. The base has open notches
in the strip edge, so a tie can pass under the ply above it. Where only the base has an arm,
the bolt holds the base alone.

## 2. Bolt them to the board

Push each M5 bolt in from the front, with a washer under its head. Fit washer and nut behind
the board. The bolt lengths keep the nut clear of the wall.

## 3. Fit the strips

Cut the strip into runs with the listed LED counts, only at its cut marks. Stick each run to
the curved edge, on edge, with the LEDs facing away from the rail and its arrow pointing as in
the plan. Start 3 mm from the rail end (measured along the lit part). Hold it with a cable tie
at every slot, between two LEDs. It goes down over the strip face, back through the notch in the
base and up through the slot. Runs with no listed tie positions sit under low artwork and
rely on the strip's own adhesive.

## 4. Wire behind the board

Lead the wires from each strip end along the back edge of the rail and through the marked wire
hole. Solder after threading, as plugs do not fit through 6.5 mm.

- Green lines: DOUT of one run to DIN of the next, with ground. Inside one supply group they
  also carry V+. A jumper whose `signals` list only DATA and GND must not carry V+.
- Red lines: a separate fused V+ and ground pair from the input to the first run of each group.
- White bars: cable ties through two neighbouring holes that hold the wires flat.

Routes stay clear of bolt heads, rail nuts and wall standoffs. `minimum_cut_length_mm`
includes the way through the board, the leads on the front and the configured slack.

## 5. Power and data

- Use the voltage of your strip. `power` lists the full-white current; a brightness limit in
  the controller lowers it. Choose fuses below the wire rating and above the group current.
- Connect all grounds, including the controller's, before data.
- With a 3.3 V controller, use a level shifter to 5 V. Put 300 to 500 ohm in series with the
  first DIN and 500 to 1000 uF across the supply input.
- `estimated_voltage_drop_pct` is the drop in the supply wires of each group at full white.

`lighting-pixels.csv` lists every LED in data order with its position in millimetres and the
direction it shines. Import it as a pixel map in your controller or media server.
