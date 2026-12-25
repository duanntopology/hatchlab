# hatchlab

Shading and hatching for pen plotters, with laser and FDM toolpath output.

A recipe (JSON) turns an image, a formula or a 3MF model into lines: crosshatch, flow lines,
stipples, spirals, reaction-diffusion, Voronoi cells and more. Every setting can vary across the
page from a field. Output is an SVG (one colour per layer, ready for LightBurn), a preview PNG,
G-code and stats: pen lifts, metres of ink and estimated minutes.

![hatchlab sampler](docs/sampler.png)

## Try it in your browser
**https://duanntopology.github.io/hatchlab/** runs the whole tool in the page: nothing to install, and
your images never leave your computer. It is the same UI and the same Python as below, run by
[Pyodide](https://pyodide.org) in a web worker (`ui/web.js`, `ui/web_worker.js`, `web_api.py`).

- The first visit downloads about 30 MB (Python, numpy, scipy, pillow), then it starts from the browser's cache.
- Export gives download buttons for the LightBurn project, SVG, G-code, preview PNG and recipe.
- **Send to LightBurn** opens the project in LightBurn through a small helper on your own computer:
  `python3 kirigami_helper.py` from [duanntopology/kirigami](https://github.com/duanntopology/kirigami)
  (it listens on 127.0.0.1:8112 only). Without it, download the LightBurn project and double-click it.
- Uploaded images and 3MFs, and saved recipes, are kept in that browser only.
- A web page cannot reach a plotter, a robot arm, Finder or Bambu Studio: for those, and for
  the Bambu H2S print file, install it as below.
- `python3 make_web.py` rewrites `ui/web_files.json`, the list of modules, example recipes, images and
  3MFs the page loads. Run it after adding or removing one of them.

## Install
Python 3.11 or newer.

```bash
git clone https://github.com/duanntopology/hatchlab.git
cd hatchlab
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## Run
```bash
.venv/bin/python hatchlab.py recipes/sampler.json                 # -> out/sampler.svg, _preview.png, .gcode
.venv/bin/python hatchlab.py recipes/flow.json --image ~/me.jpg --size 120 160
.venv/bin/python hatchlab.py recipes/sampler.json --colour-preview   # preview in layer colours
```

## UI (sliders + live preview)
```bash
.venv/bin/python ui_server.py
```
Open http://127.0.0.1:8765.
- Tone from an image (upload), a formula or noise; named fields; stack layers of any style.
- Panels and layers fold open and closed by clicking their header. Panel state is remembered across reloads.
- Each layer has **Image adjust (this layer only)**: Contrast, Brightness, Gamma, Blur (`t_contrast`, `t_brightness`, `t_gamma`, `t_blur`). This lets the hatch and the outline read the image differently. The Tone panel at the top feeds all layers.
- Every setting has a slider and an **ƒ** button that switches it to a field (expression, field name or JSON spec).
- The preview updates as you drag. Stats show pen lifts, metres of ink and minutes. Toggles for the tone underlay and layer colours.
- **Export** writes `out/<name>.svg/.gcode/_preview.png/_recipe.json`. **Save recipe** puts it in `recipes/` for the load list.
- Renders take ~0.5 s at 100 mm and 3-7 s at 200x280 mm, so tune small, then set the final size.
- Local only (127.0.0.1); expressions run as numpy code.

## Composition: objects, masks, arrays (`compose.py`)
- **Image objects:** a layer's `source` is its own image at an exact place: `{"image": "...", "place": {"x", "y", "w", "h", "rot"}}` (mm, top-left, rotation about the centre). Outside it the layer sees white. Several layers make several objects, and ⧉ duplicates a layer.
- **Masks:** each layer has a list of `rect` / `ellipse` / `polygon` / `image` shapes, each `include` or `exclude`. `stage: "object"` cuts the motif before the array copies it, so it travels with the copies; `stage: "page"` is a fixed region applied after copying. `mask_invert` draws everywhere except the masked area. Lines are cut exactly at the edge, and zig-zags and continuous connectors don't cross masked-out areas.
- **Arrays:** `{"type": "grid", "nx", "ny", "dx", "dy", "stagger"}` or `{"type": "polar", "n", "cx", "cy", "span", "rotate"}`.
- **Invert:** `t_invert` swaps light and dark for one layer. On an image object it inverts the image itself, so outside stays white.
- **UI canvas:**
  - Select a layer by clicking its panel. Drag an object by its blue border, and resize from the corners (aspect lock).
  - Drag masks and polygon points, and draw masks with ▭ ◯ ⬠ (polygon: double-click to finish, Esc cancels). Drag the red ✛ to move a polar centre.
  - Grey ghosts show the array copies. Optional grid and snapping (0.5–10 mm), with a live mm readout.
  - Zoom: pinch, ⌘/Ctrl + wheel, or + / − / 0. Pan: two-finger scroll, drag on empty canvas, or Space-drag.
- **Speed:** unchanged layers are cached, so moving one object re-renders only that layer (~1 s). Styles only generate inside an object mask.

## Styles (`styles.py`)
| style | what it does | key settings |
|---|---|---|
| `crosshatch` | tone levels each add a hatch layer at a new angle; ragged "feathered" edges | `levels` [{above, angle, sep}], `sep`, `angle`, `feather` |
| `spacing` | one family of lines; spacing follows tone (ink coverage linear in tone) | `sep_min`, `sep_max`, `gamma`, `cutoff`, `angle` |
| `flow` | like spacing, lines follow the image's contours | `flow_from`, `flow_blur`, `flow_smooth`, `mode` (contour/gradient) |
| `wave` | parallel lines that wiggle more where darker; usually one continuous stroke | `sep`, `amp` (amplitude, mm), `wave_pitch` (mm per wave), `waveform` (`sine`, `triangle`, `sawtooth`, `square`), `pulse_width` (square only, 0.05 to 0.95, may be a field such as `tone`), `gamma`, `cutoff` |
| `intaglio` | engraving lines that swell in the darks and taper to hairlines; each line is a joined ribbon of close passes; optional cross-lines in the darks | `follow` (angle/contour/gradient), `sep`, `w_min`, `w_max`, `gamma`, `cutoff`, `cross_above`, `cross_angle` |
| `hilbert` | one continuous space-filling line that subdivides finer where darker (spacing steps x2) | `sep_min`, `sep_max`, `gamma`, `cutoff` |
| `reaction` | Gray-Scott reaction-diffusion grown across the page; one pattern in the lights, another in the darks; outlines and/or hatch inside | `light`, `dark` (spots, mazes, coral, worms, fingerprint, holes, mitosis), `feature`, `iterations`, `seed`, `level`, `render`, `sep`, `angle` |
| `voronoi` | weighted Voronoi stippling (Lloyd relaxation); drawn as one TSP line (no lifts), dots, or rings sized by tone | `dots`, `iterations`, `gamma`, `cutoff`, `seed`, `render`, `r_min`, `r_max` |
| `stochastic` | `scribble`: weighted waypoints, one TSP route, smooth curve with a loop per waypoint, ink calibrated to tone; `dashes`: scattered short strokes | `mode`, `sep`, `loop`, `hop`, `dash_len`, `angle`, `jitter`, `gamma`, `cutoff`, `seed` |
| `flowfield` | generative noise flow field (or any angle field); `even` streamlines with spacing from tone, or `particles` seeded where dark | `mode`, `scale`, `octaves`, `swirl`, `angle`, `sep_min`, `sep_max`, `length`, `count`, `overlap`, `gap`, `seed` |
| `truchet` | Truchet tiles: quarter arcs (Smith) or diagonals (10PRINT); tone sets lines per tile or tile size (multi-scale) | `motif`, `by`, `tile`, `lines_max`, `lines`, `tile_min`, `seed` |
| `spiral` | one Archimedean spiral or concentric rings from any centre; tone as wiggle size, or as breaks in light areas | `shape`, `mode`, `pitch`, `amp`, `wave_pitch`, `waveform`, `pulse_width`, `phase_jitter` (breaks radial moire; ~0.5), `cx`, `cy`, `turn`, `gamma`, `cutoff`, `seed` |
| `contours` | topographic contour lines of a height field (the image itself, noise terrain, any field); optional index contours; `shade` lets tone pick how many levels show | `height`, `n_levels`, `h_blur`, `bold_every`, `shade`, `gamma`, `cutoff` |
| `outline` | contour lines on their own layer: `levels` mode traces where tone crosses each level; `edges` mode draws sketch lines at local contrast; `weight` gives lines a weight that changes along them: heavier where darker (`tone`), outer edge heavy and inner lines light as in a technical drawing (`outer`), thick and thin like a pen nib (`nib`), or heavy everywhere (`even`), drawn as solid side-by-side passes or as a wave | `mode`, `levels`, `contrast`, `brightness`, `gamma`, `blur`, `detail`, `strength`, `weight`, `width`, `draw_as`, `taper`, `weight_gamma`, `inner`, `outer_above`, `nib_angle`, `wave_pitch`, `waveform`, `pulse_width` |
| `chars` | rows of characters that fill the picture, in any font on the computer; the text starts again when it runs out. On the laser each character burns at one power, from the tone under it | `text`, `font`, `bold`, `italic`, `size`, `leading`, `tracking`, `angle`, `mono`, `draw` (outline/both/fill/single: one line down the middle of every stroke), `join` (with single: each word one unbroken line), `fill_sep`, `steps`, `cutoff` |

**Clean-up, on every layer:** `smooth` (mm, Gaussian along each line; closed loops stay closed), `min_len` (mm, drops short fragments) and `simplify` (mm, Douglas-Peucker). Outline defaults are smooth 0.3 and min_len 2. Typical setup: outline on red layer 02 and hatch on black layer 00, with `recipes/outline_hatch.json` as the example.

## Fields: any setting can vary across the page (`fields.py`)
Every numeric setting (and `angle`, `tone`) accepts:
- a number;
- a named field from the recipe's `"fields"`;
- `{"image": "photo.jpg", "fit": "cover", "gamma": 1.2, "contrast": 1.3, "blur": 0.5, "invert": false}` (darkness 0..1);
- an expression, `"0.4 + 0.3*sin(x/15)"` or `{"expr": ...}`, where `x, y` (mm), `u, v` (0..1), `r` (mm from centre), `theta` (deg), `W, H` and every earlier named field are in scope, with numpy functions plus `smoothstep(a, b, t)`;
- `{"noise": 20, "octaves": 3, "seed": 1}`: smooth value noise 0..1 with ~20 mm features;
- `{"flow": "tone", "blur": 3, "mode": "contour"}`: a direction field from a field's edges (for `angle`).
- `{"dist": <field or shapes>, "mode": "glow", "range": 20}`: the distance from an object's outline (see below).

Examples: `"angle": {"expr": "theta + 90"}` gives concentric circles, `"angle": "swirl"` a named swirl field, `"sep": {"expr": "0.6 + 2*u"}` spacing that opens across the page, and `"tone": {"expr": "img * (u < 0.5)"}` confines a layer to the left half.

## Distance from an object
A field that is the distance from an object's outline: 1 at the outline, falling to 0 over **Fade over (mm)**. As the tone of a **Spacing** layer it packs the lines close at the object and opens them up further away.

- **A 3MF:** Tone → 3MF → *Tone from* Wall / Depth / Glow.
- **An image:** Tone → Image → **Tone from** anything but *The picture itself*. The object is the part of the picture darker than **Dark above** (Invert swaps it). An image field object has the same choice (**Field is**).
- **A shape you draw:** Fields → **▭ draw / ◯ draw / ⬠ draw**, then drag on the preview (polygon: click points, click the first point or double-click to finish). Move it, resize it or drag its corners; **→ tone** or **→ selected layer** puts it to use, or type its name in any ƒ setting.
- **Which way it fades:** away outside it, the object dark too, inward from the outline, darker deeper inside, or both ways.
- **In millimetres:** *Distance in mm (for formulas)* gives the plain signed distance, negative inside. With a 3MF or image tone the same thing is the field `sdf`. So `0.6 + clip(d, 0, 60)/12` typed into **Densest** and **Sparsest** (ƒ) of a Spacing layer makes the line gap grow 1 mm for every 12 mm from the object.
- Recipe: `{"dist": {"image": "photo.jpg"}, "threshold": 0.5, "mode": "glow", "range": 20}` or `{"dist": {"shapes": [{"type": "ellipse", "x": 60, "y": 25, "w": 60, "h": 40}]}, "mode": "raw"}`; `dist` also takes a field name or an expression (the object is where it is above `threshold`). Modes: `glow`, `halo`, `wall`, `depth`, `edge`, `solid`, `shell`, `raw`.
- The distance is measured on the field grid, so it is good to about half a grid cell (0.12 mm at normal quality).

## Pen economy
- Line ends are joined into zig-zag turnarounds (pen stays down) when the gap is under ~1.8x the local spacing, roughly square to the line, and inside the inked region. `"join": false` turns this off per layer.
- Strokes are ordered nearest-end-first, reversing where shorter.

## Arc fitting and continuous lines
- **Arc fitting** (`"arc_tol": 0.02` in the recipe, or Export → Arc fitting in the UI): curved runs become true circular arcs, `G2`/`G3` in the G-code and `A` commands in the SVG, while straight runs stay lines. Tested: exported G-code is within 0.09 mm of the drawing, and the flow example drops from 2704 to 962 moves. `pen_proxy.py` treats G2/G3 as pen-down, like G1.
- **Continuous line** (`"continuous": true` per layer): the pen never lifts. Each stroke is joined to the nearest next one with a drawn connector. `"max_jump": 20` still lifts for gaps longer than 20 mm. Works for hatching and outlines, e.g. a one-line outline drawing.
  In laser mode, **Jump power (%)** (`"jump_power": 10`) burns those connectors at that share of the line's own power: 100 = same as the lines, 0 = beam off. In the LightBurn project the jumps go on a layer of their own (`<name> jumps`) at that share of the line layer's power.

## Into LightBurn
- **LightBurn project:** `out/<name>_hatchlab.lbrn2` (the **Open in LightBurn** button). The drawing at its true size, every stroke one path in the order hatchlab planned them, the project's optimisation set to keep that order, and each layer's speed and power filled in. The page comes along as a rectangle on layer 29 with its output off, so the group measures the page size and can be dragged into place; its front-left corner starts at the paper X / Y (Canvas → Paper). LightBurn gives a layer one power, so a laser power ramp is only in the G-code. If you save the project from LightBurn, the next export writes `_v2` beside it instead of replacing it.
- **SVG:** File → Import `out/<name>.svg`. Each layer has its own LightBurn colour (00 black, 01 blue, ...), so every hatch layer arrives on a LightBurn layer of its own: two layers left on the same colour are split on export, the later one moving to the next free colour. The LightBurn project does the same. Set each LightBurn layer to **Line** mode (not Fill), power > 0, speed ~2000 mm/min.
- **G-code:** Laser panel → **Run GCode** with `out/<name>.gcode`. Absolute machine coordinates, with `gcode.origin_mm` as the drawing's bottom-left corner. After a proxy restart, 0,0 is wherever the head was.

## As a picture (bitmap), and a whole folder at once (`batch.py`)
**Export → Export bitmap** saves the drawing as a picture, `out/<picture>_<name>_bitmap.png`, with the lines at their real width. The file is named after the tone picture, then the project (`portrait.jpg` in a project called `spiral` gives `portrait_spiral_bitmap.png`; a project still called `untitled` adds nothing, and without a tone picture it is the project name alone).
- **Bitmap width (px):** the height follows the page. The file carries the resolution that makes it the page's real size.
- **Picture under the lines (underlay):** the tone picture, faded, behind the lines (`…_bitmap_underlay.png`). **Underlay strength** sets how dark it is. A photo is read again at the bitmap's own resolution, so it is as sharp as the lines; it has the tone adjustments (gamma, contrast, brightness, blur) the lines were made from.
- **Layer colours:** lines in their layer colours instead of black.
- **Transparent background:** no white behind the lines, to put over anything (`…_bitmap_transparent.png`; PNG only, no underlay).
- **Format:** PNG or JPEG.
- On the laser, each line is as dark as it burns: the strongest burn is as dark as a pen line.

`batch.py` runs every picture in a folder through one recipe, for a set of portraits in one look:

```
.venv/bin/python batch.py recipes/my_look.json ~/Pictures/speakers                 # -> ~/Pictures/speakers/hatchlab/<picture>_hatchlab.png
.venv/bin/python batch.py recipes/my_look.json ~/Pictures/speakers --both           # with and without the picture under the lines
.venv/bin/python batch.py recipes/my_look.json ~/Pictures/speakers --underlay --strength 40 --width 1600 --jpg --out ~/Desktop/done
```

1. Set up the look on the page with one of the pictures, then **save recipe** (it goes to `recipes/<name>.json`).
2. Run `batch.py` with that recipe and the folder. Each picture takes the place of the recipe's tone picture; page size, layers and tone adjustments stay.
3. The results are in `FOLDER/hatchlab/` (or `--out`): `<picture>_hatchlab.png`, and `<picture>_hatchlab_underlay.png` with `--underlay` or `--both`.

| option | what it does |
|---|---|
| `--underlay`, `--both`, `--strength N` | the picture under the lines; both versions; how dark it is (0-100, default 30) |
| `--width PX`, `--jpg`, `--transparent`, `--colours` | as on the page (default 2000 px, PNG, white background, black lines) |
| `--match` | the page takes each picture's proportions (same area as the recipe's page), so nothing is cropped. Without it every result has the recipe's page shape, and the tone's **Fit** (cover / contain) decides what a picture of another shape loses or leaves empty |
| `--size W H` | another page size in mm for every picture |
| `--svg`, `--lbrn` | also the SVG / the LightBurn project of each, to plot or burn them |
| `--skip-existing` | leaves out pictures already done, to carry on a stopped run |
| `--recursive` | pictures in sub-folders too |

A picture that cannot be read is reported and the rest carry on. Phone photos stand the right way up, and HEIC is read on a Mac. Results of an earlier run are never taken as pictures, so the same command can be run again. A recipe whose picture was placed by hand fills the page instead (`cover`).

Recipes live in `recipes/`. `make_test_image.py` makes `recipes/test_forms.png`, the test image the example recipes use.

The page opens on `recipes/hatchlab_wordmark.png`, and Tone → 3MF starts on `models/Hatchlab_wordmark_261221_v3.3mf`,
the same wordmark as a 3D model with a gyroid inside. Both are set by constants at the top of the script in
`ui/index.html` (`DEFAULT_IMG`, `DEFAULT_3MF`, `DEFAULT_PAGE`).

## Laser mode (power from a field)
Export → Output → **Laser**. Every line then carries its own power, sampled from a field
along its length (`hatchlab.laser_power`), so any style can burn: darker tone = more power.

- Per layer (**Laser power** group): *Power from* (empty = the layer's own tone after Image
  adjust / Invert; or any field name, expression or number), *Lights power %* and *Darks power %*
  (of S max), *Laser off below* (beam off, head moves at G0), *Power detail* (mm per power step;
  bigger = fewer G-code lines), *Passes*. *Burn speed* is the layer's speed.
- **Scan lines** style: straight parallel lines at a fixed spacing (0.08 to 0.15 mm), no joins.
  With power from tone this is greyscale engraving; with any other style the line pattern and
  the power ramp combine.
- Export: S max (= GRBL `$30`, 1000 on the Atomstack), M4 dynamic (default) or M3, air assist
  (M8/M9). Preview shade = power (opacity, relative to the layer's strongest).
- The **G-code** carries the ramp: S changes only when the power does, beam-off runs are G0.
  The SVG holds the lines only (LightBurn gives a layer one power).
- **Characters** style (`chars`): type any characters and they fill the picture in rows, starting
  again from the first when they run out. Each character burns at one power: the tone under it,
  rounded to *Tone steps* levels from *Lights power* to *Darks power*. Because a character has a
  single power, this is the one style whose tone survives in the **LightBurn project**: every step
  is a LightBurn layer of its own ("chars 20%", "chars 30%", ...). The SVG colours the steps too
  (ten colours at most). With a pen, a character is drawn wherever the tone is above *Blank below*.
  - **Font:** type or pick the name of any font installed on the computer. *List my fonts* asks
    the browser for all of them (Chrome and Edge; it asks permission first), including single
    faces such as a condensed bold. *Font file…* loads a .ttf / .otf / .woff instead, for a font
    that is not installed or a browser that hides installed fonts (Safari).
  - The page traces each character's outline from the browser's own drawing of it and puts the
    outlines in the recipe (`glyphs`, `seq`), so a saved recipe draws the same on a computer
    without the font. A recipe written by hand needs only `text`: a built-in font is used.
  - *Draw*: outlines, outlines + fill lines, fill lines only (*Fill line spacing*), or
    **single line**: one line down the middle of every stroke, which turns any font into a
    single-line font (the engine thins each character to its centre line). Plain, even fonts
    come out cleanest. *Fixed width* gives every character the same cell.
  - *Joined up* (with single line): each word is one unbroken line. Every character is drawn
    without lifting, going back over a stroke where it has to, and is entered at the point
    nearest to where the one before it ended. With a script font this is joined-up handwriting;
    with a plain font it is a continuous-line drawing of the text. A space ends the line.
- Run it on the laser's own LightBurn device ("GRBL"), laser module fitted, with LightBurn's
  Run GCode. Through pen_proxy every S becomes S0, so nothing burns there.
- Test on scrap first: `recipes/laser_ramp.json` (100 × 20 mm, ten power steps).
  `recipes/laser_photo.json` is a greyscale scan of the test image.
- Pen G-code now uses **S1** for pen down (the proxy only needs S > 0), so a pen file that
  reaches the laser by mistake is 0.1 % power, not 100 %.

### Material test grid (`testgrid.py`)
Export (Laser) → **Material test grid**: power across in columns, speed down in rows, each
square filled with scan lines, labels burned as lines (own power and speed). It builds an ordinary
recipe (one masked scan layer per speed, power from a column field), so it previews, exports
and saves like any other. Square, gap and margin snap to 0.5 mm. CLI:
`.venv/bin/python testgrid.py --power 10 80 8 --speed 1000 6000 6 -o recipes/test_grid.json`.
Power edges are placed on the field's own edge by bisection (`laser_power`), so squares start
and stop within ~0.09 mm; checked by replaying the G-code (one S and F per square, no burn
outside the squares).

### Dithering, speed from a field, job origin
- **Dither** (Laser power group): ordered (Bayer 8×8), Floyd–Steinberg or Jarvis. On/off dots at
  *Dot power %*; on Scan lines the dot rows are the line spacing and *Dot size* is the dot length.
  Error diffusion runs serpentine in pure Python: ~1 s per 0.7 M dots (100 × 100 mm at 0.12).
- **Vary speed**: feed from a field (empty = the layer's tone): *Speed in lights* → *Speed in
  darks*, rounded to 10 mm/min, F written only when it changes. Works with or without the power
  ramp or dithering. Preview shade = power / speed.
- **Start from** (Export): *machine 0,0 (+ offset)* as before, or *current head position* with the
  head at the job's centre or a corner. That file uses G91 relative moves computed from the
  rounded absolute numbers (no drift), ends where it started, and sets no offsets (no G92/G10).
  Verified: replayed relative files burn exactly the same segments as the absolute file.
- Stats show **G-code lines/s**; above ~150 a warning appears (GRBL over USB can fall behind and
  pause mid-line). Dithering at fine dots is the usual cause: slow down or use bigger dots.
  `recipes/laser_dither.json` runs at 1200 mm/min, 0.15 mm dots, starting at the head (centre).

### Scribble: lift over blank areas (and a fixed bug)
- `lift_light` (UI: Stochastic → scribble → **Lift over blank areas**, on for new layers): a hop
  is lifted (pen up / beam off) wherever it would cross blank paper (below *Blank below*),
  however short; blank patches under ~1 mm across are ignored. *Lift for hops over* still
  lifts any hop longer than it.
- Fixed 24 Nov: scribble points looked up their density on a neighbouring pixel half the time
  (truncation after a ±res/2 jitter). On a blank neighbour the density read ~0, which drew a
  loop hundreds of mm wide (the long arcs) and switched that point's hop lift off. Lookups now
  round to the point's own pixel and never read sparser than the lightest kept pixel. Saved
  scribble recipes come out with less ink than before (the junk arcs were counted as ink).

## Pen height per layer

Each pen layer has a **Pen height (mm)** setting, just under Draw speed. Recipe key: `pen_z`.

- `0` is the proxy's calibrated pen down.
- `+` is higher: the lifter holds the pen up, for a lighter touch, brush pens, or a hover.
- `−` is lower: it only matters if the normal pen down doesn't reach the paper, because the pen drops by gravity.

**In the G-code:** the height goes in as `Z` on the travel line into each layer whose height changes, and the file ends with `Z0`. `pen_proxy.py` turns Z into the servo's pen-down angle and never sends it to GRBL. "Start from current position" files carry Z as relative (G91) steps, which the proxy follows.

**Only the G-code carries it:** an SVG taken into LightBurn has no heights. There, set the layer's power instead: the proxy reads power as pen height (100 % = calibrated down, 0 % = up), and each hatchlab layer shows the power that matches its height. Changing the height doesn't re-render the layer.

**Preview:** a raised pen is drawn thinner (full width at 0, a third at +2 mm, a hairline from +2.5 mm). That curve is a guess; check it against a real pen.


## Pen per layer (3-pen changer)

Each pen layer has a **Pen** choice under Pen height: on the head, 1 black, 2 red, 3 blue. Recipe key: `pen` (1–3; absent = no pen change).

- **In the G-code:** `T1` / `T2` / `T3` on its own line before the layer. `pen_changer.py` (the plotter's 3-pen add-on) parks the pen it holds and fetches that one from the rack. `pen_proxy.py` and GRBL accept and ignore T, so the file still runs on the single-pen set-up.
- **Colour:** choosing a pen sets the layer colour to the pen's (black, red, blue = LightBurn layers 00, 02, 01), so the SVG arrives in LightBurn already split by pen. A second layer on the same pen goes to the next free LightBurn layer; the LightBurn project sets its power to that pen for you, in an SVG you set it yourself.
- **In LightBurn:** give each of those layers a power ending in the pen number: 90.1 %, 90.2 %, 90.3 %. The layer shows the hint.
- Order the layers by pen to keep the number of changes down; a change takes roughly 10–15 s.


## Field objects: fields you place by hand

Things on the preview that *are* fields. Each has a name; use it in any ƒ setting, in a formula, or as the tone.

- **Image:** drop an image file from Finder onto the preview. It lands where you drop it, at its own proportions. Hold Shift while dropping to make it the selected layer's own image instead. Fields panel: **+ image…** does the same from a file picker.
- **Spot:** 1 at its centre, 0 at its edge (an ellipse). Fields panel: **+ spot**.
- **Ramp:** 0 at one edge, 1 at the other, along the arrow. Fields panel: **+ ramp**.
- **On the preview** they are purple: drag one to move it, a corner to resize, the round knob above it to turn it (Shift = 15° steps; 5° with snap on). The layer's own masks and image sit on top and keep their clicks.
- **In the Fields panel:** exact X / Y / W / H / rotation, strength (contrast for an image), invert, and two shortcuts: **→ tone** makes it the tone for every layer, **→ selected layer** makes it that layer's tone.
- **Combine them in a formula,** e.g. tone `maximum(spot1, 0.8*ramp1)`, or a layer's Spacing ƒ `0.6 + 2*spot1`.
- **In the recipe** each one is an ordinary entry in `fields` (an expression, or an image with `place`), written before `tone` so the tone can use them. The UI keeps its own copy in `field_objects` to rebuild the handles; `hatchlab.py` ignores that key.


## Tone image placed by hand

Tone > Image > **Fit: by hand**. The picture becomes an orange box on the preview, fitted inside the page to start with.

- Drag its border to move it, a corner to resize (aspect locked unless you untick it), the round knob to turn it.
- Exact X / Y / W / H / rotation, **Fit to page** and **Centre** are under the Fit menu.
- Outside the box the tone is white. Picking another image fits it to the page again.
- Recipe: `fields.tone.place` = `{x, y, w, h, rot}`, the same key a layer's own image uses.

**Round knobs everywhere.** A layer's own image and its rectangle / ellipse masks now have the same turn knob.

## Cancel

While a preview renders, a **Cancel** button sits next to the status. It stops the render on the server (at the next Python line, so a long numpy step finishes first). Then it turns into **Render**; your next change also renders again.

## 3MF implicit import, 3D view and slicer (`implicit3mf.py`)

Tone → **3MF** → *Open 3MF…* (or pick a sample from `models/`). The page shows a slice through the model; the
**3D view** button opens a viewer with the slice plane (drag = orbit, scroll = zoom, *cut* hides what is above the slice).
The Z slider in the sidebar and the one under the 3D view are the same value.

- Reads the 3MF Volumetric + Implicit extensions: `implicitfunction` node graphs (all native nodes), `functionfromimage3d`
  PNG stacks, `levelset` objects with their bounding mesh, components, build transforms, units. A plain mesh 3MF works too
  (cut directly, triangle by plane).
- Slice along Z, Y or X. *Tone from*: solid, depth (darker deeper in), wall, shell (band at the surface), glow (outside).
  Scale / rotate / centre place the section on the page; *fit page* and *1 : 1* are shortcuts.
- The slice is the `tone` field, so every style works on it: an Outline layer at level 0.5 draws the section edge, any
  hatch fills it, and in laser mode the power follows it.
- In a recipe: `"tone": {"implicit": "part.3mf", "axis": "z", "z": 12, "mode": "depth", "range": 4,
  "place": {"scale": 1, "rot": 0, "cx": 60, "cy": 80}}`. `"mode": "raw"` gives signed mm (negative inside) for expressions:
  `"sdf": {"implicit": "part.3mf", "z": 12, "mode": "raw"}` then `"sep": "0.6 + clip(-sdf, 0, 6) * 0.2"`.
- Command line: `.venv/bin/python implicit3mf.py part.3mf --z 12 --png slice.png` prints what is in the file.
- `make_test_3mf.py` rewrites the samples in `models/`; recipe `implicit_gyroid` uses one.
- Limits: mesh-distance nodes are exact near the surface, approximate far away, and need a closed mesh; beam lattices are
  plain capsules; `PrivateExtensionFunction` is not read; the 3D preview of an implicit is a marching-cubes mesh (pick
  *fine* for thin lattices), the page slice is evaluated directly and does not depend on it.

## FDM printing from a 3MF implicit (`fdm.py`)

Export → Output → **FDM printer (Anycubic Kobra Max)**, with a 3MF as the tone. Every print layer is the hatchlab
drawing re-made at that height:

- a **Perimeters (walls)** layer draws walls from the distance field (count, inset); it also works on the pen and laser;
- every other layer is infill, trimmed to the inside of the walls, so any style can be the toolpath;
- fields `z` (model mm) and `layer` (0, 1, 2 …) exist in every expression: `45 + 90 * (layer % 2)` alternates a hatch;
- the page preview shows the real print layer at the Slice Z slider (the status line says which one).

*Export printer G-code* writes `out/<name>_fdm.gcode` (Marlin, relative E, Cura's Kobra Max start code plus heating)
for the SD card, and reports layers, filament and where it sits on the bed (the page is centred on the 400 × 400 bed).
Command line: `.venv/bin/python fdm.py recipes/fdm_dome.json`. Settings and defaults are listed at the top of `fdm.py`.

Not there yet: supports, bridging, solid top/bottom skins, minimum layer time, field-driven flow. The print starts at
*Print Z from* as its first layer, so pick a height where the section is wide enough to stick.

### Bambu Lab H2S

Export → Output "FDM printer" → Printer "Bambu Lab H2S" writes `out/<name>_h2s.gcode.3mf` (recipe:
`"fdm": {"printer": "h2s", "plate": "Textured PEI Plate"}`; example `recipes/dome_bambu.json`).
Open it in Bambu Studio, pick the AMS slot in the Print dialog, send. Bambu Studio shows the layers
but does not re-slice, so the hatches print as drawn.

How it is made (`bambu.py`): Bambu's start code is long and depends on the print, so it is not
written here. Bambu Studio's command line (its own process and settings folder, open windows are
untouched) slices a plain box with the print's footprint and height using the H2S 0.4 / PLA Basic
presets on this Mac; hatchlab's layers replace the box's layers, and the totals, checksum and
pictures in the package are rewritten. Nozzle and bed temperature in the panel go into that preset.
The page is centred on the 340 x 320 bed. Printer defaults: first layer 0.2, 220 / 55 C, retraction
0.8 mm. Needs /Applications/BambuStudio.app. Never printed yet.

Printer exports slice their layers side by side in worker processes (cores minus two; `"fdm":
{"workers": 1}` turns that off). The output is byte-identical to the one-core result. The Export panel
shows the layer count and time left, has a Cancel button, and previews keep working meanwhile.

## Voronoi cells

The `voronoi` style now draws cells as well as stipples (`voronoi_cells.py`, example
`recipes/voronoi_cells.json`).

- Placement: follow the tone (the old stippling), random, hex, radial, rings, spiral, swirling noise.
- Follow tone 0-1 thins any pattern where the tone is light; relaxation passes even the cells out.
- Stretch and angle make the cells long in one direction.
- Draw as: cells (walls, joined into long strokes), holes (each cell inset and rounded, so the gaps
  form a web; the web can thicken with the tone; "Fill the holes" packs them with rings), or the
  stipple renders (one line, dots, rings).
- Veins: name a field with dark lines (an image field) and cell walls run along them.
Works as FDM infill too: a Voronoi layer under a Perimeters layer.

## Recipes: where they live and how to open them

- **save recipe** writes `recipes/<name>.json` (spaces in the name become `_`).
- **Export** writes `out/<name>.svg`, `.gcode` and a copy of the recipe as `out/<name>_recipe.json`. It does not save into `recipes/`.
- **open recipe…** opens a browser of everything in `recipes/`: one row per recipe with name, date modified, machine and
  size, and layers. Click a column to sort (the choice is remembered), type to search, click a row to open.
- Sub-folders of `recipes/` (one level) show up as tabs. Make and fill them in Finder: **show folder in Finder**.
- **open a file…** picks any recipe `.json` with the normal file dialog; a `.json` dropped on the preview also opens.

## The machines it was built around

hatchlab was written for one workshop, and some defaults still show it:

- **Pen plotter:** an Atomstack A20 laser frame (GRBL) with a servo pen lifter. A small proxy script,
  `pen_proxy.py`, sits between the sender and GRBL and turns `S > 0` into pen down; `pen_changer.py`
  adds a three-pen rack. Neither is in this repository. SVG and G-code export work without them;
  the **Plot** and **Frame** buttons need a proxy listening on `PEN_CTL_PORT` (default 8024).
  The 1.3 s per pen lift in the time estimate, and the default paper box (`HATCH_PAPER`), are that
  machine's numbers.
- **Laser:** the same frame with its laser module, S max 1000.
- **FDM:** an Anycubic Kobra Max (Marlin) and a Bambu Lab H2S. The Bambu output needs Bambu Studio
  installed in /Applications.
- **Robot arm:** *Send to robot arm* posts to a drawing arm's own server (`CLAWDE_URL`), also not
  in this repository.
- macOS is assumed in a few places: *show in Finder*, *open in LightBurn*, and HEIC uploads
  (converted with `sips`). Everything else is plain Python.

The UI server binds to 127.0.0.1 only. Recipe expressions run as Python/numpy code, so do not
expose the port to a network, and do not open recipes from people you do not trust.

## Licence

MIT, see [LICENSE](LICENSE). Copyright (c) 2026 Duann Scott, Bits to Atoms.

The hatchlab wordmark (`recipes/hatchlab_wordmark.png` and `models/Hatchlab_wordmark_261221_v3.3mf`) is the project's
logo: (c) 2026 Duann Scott, all rights reserved, as its own 3MF metadata says. It is here so the page has something to
open on, and is not covered by the MIT licence.
