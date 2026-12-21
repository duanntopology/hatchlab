#!/usr/bin/env python3
"""FDM printing straight from a 3MF implicit: every print layer is a hatchlab drawing.

    .venv/bin/python fdm.py recipes/fdm_gyroid.json            # -> out/<name>_fdm.gcode

For each print layer the model is sliced at that height, the recipe's hatchlab layers are run on
the slice (a `perimeters` layer makes walls, any other style is the infill), and the strokes are
written as extrusion moves. Marlin G-code, relative E, for an SD card.

Recipe: the tone must be a 3MF ({"implicit": ...}, sliced along z), plus
  "machine": "fdm",
  "fdm": {                       defaults are for the Anycubic Kobra Max with PLA (Cura's profile)
    "layer_h": 0.2, "first_h": 0.28, "line_w": 0.45, "flow": 1.0, "filament": 1.75,
    "temp": 200, "bed_temp": 60,
    "speed": 50, "wall_speed": 35, "first_speed": 20, "travel": 120,      mm/s
    "retract": 6, "retract_speed": 40, "min_travel": 1.5,
    "fan_from": 2,               layer the part fan starts at (1 = first layer), 0 = never
    "skirt": 2, "skirt_gap": 4,  loops around the first layer, mm away
    "overlap": 0.15,             how far the infill reaches into the innermost wall, in line widths
    "bed": [400, 400, 450],      printable X, Y, Z
    "origin": null,              bed position of the page's bottom-left corner; null = centred
    "z_from": null, "z_to": null model heights to print between (mm); null = the whole model
    "bed_mesh": true             M420 S1 after homing (use the stored bed mesh); false leaves it out
  }
Per hatchlab layer: "speed_mm_s" overrides the speed, "flow" multiplies the extrusion,
"fdm_clip": false prints the strokes exactly as drawn (not trimmed to the inside of the walls).
Named fields `z` (model mm) and `layer` (0, 1, 2 ...) exist in every expression, so a hatch can
change with height: "angle": "45 + 90 * (layer % 2)".

Not here (yet): supports, bridging, solid top / bottom skins, minimum layer time. Print shapes
that carry themselves.
"""
import argparse
import copy
import json
import math
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import bambu                        # noqa: E402
import compose                      # noqa: E402
import hatchlab                     # noqa: E402
import implicit3mf                  # noqa: E402
from paths import length, simplify, stats  # noqa: E402

DEFAULTS = {"layer_h": 0.2, "first_h": 0.28, "line_w": 0.45, "flow": 1.0, "filament": 1.75,
            "temp": 200, "bed_temp": 60, "speed": 50, "wall_speed": 35, "first_speed": 20, "travel": 120,
            "retract": 6, "retract_speed": 40, "min_travel": 1.5, "fan_from": 2, "skirt": 2, "skirt_gap": 4,
            "overlap": 0.15, "bed": [400, 400, 450], "origin": None, "z_from": None, "z_to": None,
            "bed_mesh": True, "printer": "kobra_max", "plate": "Textured PEI Plate", "bambu_filament": None}
# what changes when the printer is a Bambu (the recipe can still override any of it, except the bed)
BAMBU_DEF = {"first_h": 0.2, "temp": 220, "bed_temp": 55, "retract": 0.8, "retract_speed": 30, "min_travel": 1.0}
PROGRESS = {"done": 0, "total": 0, "note": "", "busy": False, "cancel": False, "t0": 0.0, "file": ""}


class Cancelled(Exception):
    pass


def settings(recipe):
    cfg = dict(DEFAULTS)
    user = recipe.get("fdm") or {}
    printer = user.get("printer") or "kobra_max"
    if printer in bambu.PRINTERS:
        cfg.update(BAMBU_DEF)
    cfg.update({k: v for k, v in user.items() if v is not None or k in ("origin", "z_from", "z_to")})
    if printer in bambu.PRINTERS:
        cfg["bed"] = list(bambu.PRINTERS[printer]["bed"])
    elif printer != "kobra_max":
        raise ValueError(f"unknown printer: {printer}")
    return cfg


def _implicit_specs(recipe):
    return [v for v in (recipe.get("fields") or {}).values() if isinstance(v, dict) and "implicit" in v]


def plan(recipe, base_dir):
    """the print's layers: [(k, z_model_mid, z_print_top, height)], the model and its page placement"""
    tone = (recipe.get("fields") or {}).get("tone")
    if not (isinstance(tone, dict) and "implicit" in tone):
        raise ValueError("FDM output needs a 3MF as the tone (Tone > 3MF)")
    if tone.get("axis", "z") != "z":
        raise ValueError("FDM output slices along Z: set 'Slice along' to Z")
    cfg = settings(recipe)
    model = implicit3mf.load(tone["implicit"], base_dir)
    lo, hi = model.bbox()
    scale = float((tone.get("place") or {}).get("scale", 1.0)) or 1.0
    z0 = lo[2] if cfg["z_from"] is None else max(lo[2], float(cfg["z_from"]))
    z1 = hi[2] if cfg["z_to"] is None else min(hi[2], float(cfg["z_to"]))
    if z1 <= z0:
        raise ValueError("nothing to print between z_from and z_to")
    layers, zp, k = [], 0.0, 0
    height = (z1 - z0) * scale                             # the print is scaled like the page
    while zp < height - 1e-6:
        h = cfg["first_h"] if k == 0 else cfg["layer_h"]
        h = min(h, height - zp) if height - zp > 0.5 * h else h
        zmid = z0 + (zp + h / 2) / scale
        zp += h
        if zmid < z1:
            layers.append((k, float(zmid), round(zp, 4), h))
        k += 1
    return cfg, model, layers


def layer_recipe(recipe, cfg, k, z):
    r = copy.deepcopy(recipe)
    fields = {"z": float(z), "layer": float(k)}
    tone = r["fields"]["tone"]
    for name, spec in r["fields"].items():
        if isinstance(spec, dict) and "implicit" in spec:
            spec["z"] = float(z)
            spec["axis"] = "z"
        if name not in ("z", "layer"):
            fields[name] = spec
    if "sdf" not in fields:
        fields["sdf"] = {key: v for key, v in tone.items() if key not in ("mode", "invert", "range")}
        fields["sdf"]["mode"] = "raw"
    r["fields"] = fields
    r["machine"] = "pen"
    r["pen_mm"] = cfg["line_w"]
    r.pop("arc_tol", None)
    for L in r["layers"]:
        L.pop("continuous", None)                          # a pen trick: it would extrude across gaps
    return r


def layer_strokes(recipe, cfg, base_dir, k, z):
    """[{name, wall, strokes [(n, 2) page mm], speed mm/s, flow}] for one print layer"""
    r = layer_recipe(recipe, cfg, k, z)
    grid, F, hl = hatchlab.run(r, base_dir, None, log=lambda *_: None, cache=False)
    sdf = F.scalar("sdf")
    w = cfg["line_w"]
    live = [L for L in r["layers"] if L.get("enabled", True)]
    walls = sum(int(L.get("count", 2)) for L in live if L["style"] == "perimeters")
    inset = (walls - cfg["overlap"]) * w if walls else w / 2
    inside = lambda xs, ys: sdf.at_many(xs, ys) < -inset
    out, shown = [], []
    for L, res in zip(live, hl):
        wall = L["style"] == "perimeters"
        strokes = res["strokes"]
        if not wall and L.get("fdm_clip", True):
            tol = float(L.get("simplify", 0.03)) or 0.01          # clipping re-samples: thin the points again
            strokes = [simplify(s, tol) for s in compose.clip(strokes, inside, ds=min(0.25, w / 2))
                       if len(s) >= 2 and length(s) >= 2 * w]
        sp = L.get("speed_mm_s") or (cfg["wall_speed"] if wall else cfg["speed"])
        out.append({"name": res["name"], "wall": wall, "strokes": strokes, "speed": float(sp),
                    "flow": float(L.get("flow", 1.0))})
        shown.append(dict(res, strokes=strokes, stats=stats(strokes, draw_mm_min=float(sp) * 60,
                                                             travel_mm_min=cfg["travel"] * 60, lift_s=0.0)))
    return out, F, grid, shown


def preview(recipe, base_dir):
    """the print layer nearest the tone's slice height, as hatchlab layers for the page preview"""
    cfg, model, layers = plan(recipe, base_dir)
    zt = recipe["fields"]["tone"].get("z")
    k, zmid, ztop, h = min(layers, key=lambda L: abs(L[1] - zt)) if zt is not None else layers[len(layers) // 2]
    _, F, grid, shown = layer_strokes(recipe, cfg, base_dir, k, zmid)
    return grid, F, shown, f"print layer {k + 1} of {len(layers)}, {ztop:.2f} mm up"


def _skirt(F, cfg):
    from skimage.measure import find_contours
    d = F.scalar("sdf").raster()
    res, w = F.g.res, cfg["line_w"]
    loops = []
    for i in range(int(cfg["skirt"])):
        for c in find_contours(d, cfg["skirt_gap"] + i * w):
            if len(c) >= 8:
                loops.append(np.stack([c[:, 1] * res, c[:, 0] * res], axis=1)[::max(1, int(0.5 / res))])
    return [np.vstack([l, l[:1]]) for l in loops]


def build(recipe, base_dir, out_path, log=print, guard=None):
    """guard: a lock held only while one layer is made, so page previews can run between layers"""
    PROGRESS.update(busy=True, cancel=False, done=0, total=0, note="starting", t0=time.time(), file="")
    try:
        st = _build(recipe, base_dir, out_path, log, guard)
        PROGRESS.update(note="done", file=st["gcode"])
        return st
    except Cancelled:
        PROGRESS.update(note="cancelled")
        raise
    except Exception:
        PROGRESS.update(note="failed")
        raise
    finally:
        PROGRESS.update(busy=False, cancel=False)


def _work(job):
    """one print layer in a worker process: its stroke groups"""
    recipe, cfg, base_dir, k, zmid = job
    return layer_strokes(recipe, cfg, base_dir, k, zmid)[0]


def workers(cfg, n_layers):
    n = cfg.get("workers")
    if n is None:
        n = max(1, (os.cpu_count() or 2) - 2)            # leave room for the page and the rest of the Mac
    return max(1, min(int(n), n_layers - 1))


def _sliced(recipe, cfg, base_dir, layers, guard):
    """yield every layer's stroke groups in print order. The first layer is made here (the skirt needs
    its fields); the rest are made side by side in worker processes, each a full hatchlab drawing."""
    def stop():
        if PROGRESS["cancel"]:
            raise Cancelled(f"export cancelled at layer {PROGRESS['done']} of {len(layers)}; no file was written")

    def here(k, zmid):
        if guard:
            with guard:
                return layer_strokes(recipe, cfg, base_dir, k, zmid)
        return layer_strokes(recipe, cfg, base_dir, k, zmid)

    stop()
    k0, z0 = layers[0][0], layers[0][1]
    groups, F, _, _ = here(k0, z0)
    if cfg["skirt"]:
        groups.insert(0, {"name": "skirt", "wall": True, "strokes": _skirt(F, cfg), "speed": cfg["first_speed"], "flow": 1.0})
    yield groups
    rest = layers[1:]
    n = workers(cfg, len(layers)) if rest else 0
    if n <= 1:
        for k, zmid, _, _ in rest:
            stop()
            yield here(k, zmid)[0]
        return
    import multiprocessing
    from concurrent.futures import ProcessPoolExecutor
    PROGRESS["note"] = f"slicing on {n} cores"
    pool = ProcessPoolExecutor(max_workers=n, mp_context=multiprocessing.get_context("spawn"))
    try:
        futs = [pool.submit(_work, (recipe, cfg, base_dir, k, zmid)) for k, zmid, _, _ in rest]
        for f in futs:
            while True:
                stop()
                try:
                    yield f.result(timeout=0.5)
                    break
                except TimeoutError:
                    continue
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def _build(recipe, base_dir, out_path, log, guard):
    t_start = time.time()
    cfg, model, layers = plan(recipe, base_dir)
    W, H = recipe["size_mm"]
    bx, by, bz = cfg["bed"]
    ox, oy = cfg["origin"] if cfg["origin"] else ((bx - W) / 2, (by - H) / 2)
    w, area = cfg["line_w"], math.pi * (cfg["filament"] / 2) ** 2
    if layers[-1][2] > bz:
        raise ValueError(f"the print is {layers[-1][2]:.1f} mm tall; the printer allows {bz}")
    PROGRESS.update(done=0, total=len(layers), note="slicing")
    bam = cfg["printer"] in bambu.PRINTERS      # Bambu: only the layers are written here, see bambu.py
    lc = bambu.layer_change(cfg["printer"]) if bam else None
    marks, thumb = [], []                       # (line index, seconds so far) of each layer's progress line
    go = "G1" if bam else "G0"
    g = [";FLAVOR:Marlin", f";LAYER_COUNT:{len(layers)}",
         f"; hatchlab FDM  {recipe.get('name', '')}  from {os.path.basename(model.path)}",
         f"; {len(layers)} layers, layer {cfg['layer_h']} mm (first {cfg['first_h']}), line {w} mm, "
         f"nozzle {cfg['temp']} C, bed {cfg['bed_temp']} C",
         "; no supports, bridging or solid skins: for shapes that carry themselves",
         f"M140 S{cfg['bed_temp']}", f"M104 S{cfg['temp']}", f"M190 S{cfg['bed_temp']}", f"M109 S{cfg['temp']}",
         "G90", "M82", "G28 ;Home"]
    if cfg["bed_mesh"]:
        g.append("M420 S1 ;use the stored bed mesh")
    g += ["G1 Z15.0 F1200 ;Move the platform down 15mm", ";Prime the extruder", "G92 E0", "G1 F200 E3", "G92 E0",
          "M83 ;relative extrusion", "M107"]
    z_wait = None
    if bam:
        g = [f"G1 E-{cfg['retract']:.2f} F{cfg['retract_speed'] * 60:.0f}"]     # no ooze on the way to the first point
    pos = None
    retracted = bam                             # Bambu: the body opens with a retract, undone at the first point
    tot_e = tot_draw = tot_travel = secs = 0.0
    xmin = ymin = math.inf
    xmax = ymax = -math.inf
    n_strokes = n_layer = 0
    f_tr = cfg["travel"] * 60

    def bed(p):
        return ox + p[:, 0], oy + (H - p[:, 1])

    for (k, zmid, ztop, h), groups in zip(layers, _sliced(recipe, cfg, base_dir, layers, guard)):
        if not any(len(gp["strokes"]) for gp in groups):
            PROGRESS["done"] += 1
            continue
        if bam:
            g += ["; CHANGE_LAYER", f"; Z_HEIGHT: {ztop:g}", f"; LAYER_HEIGHT: {h:g}"] + lc(n_layer, len(layers))
            marks.append((len(g), secs))
            g.append("M73")                           # filled in once the whole time is known
            if n_layer == 1:
                g += ["; open powerlost recovery", "M1003 S1"]
            g.append(f"M204 S{500 if n_layer == 0 else 5000}")
        else:
            g.append(f";LAYER:{n_layer}")             # exactly this form, counted from 0: Cura splits layers on it
        g.append(f"; z={ztop}  model z={zmid:.3f}  (slice {k})")
        n_layer += 1
        if cfg["fan_from"] and k + 1 == cfg["fan_from"]:
            g.append("M106 S255")
        if n_layer == 1:
            z_wait = f"G1 Z{ztop:.3f} F1200"         # first layer: cross the bed high, come down at the start point
        else:
            g.append(f"G1 Z{ztop:.3f} F1200")
        for gp in groups:
            if not gp["strokes"]:
                continue
            kind = "SKIRT" if gp["name"] == "skirt" else "WALL-OUTER" if gp["wall"] else "FILL"
            if bam:
                g += ["; FEATURE: " + {"SKIRT": "Skirt", "WALL-OUTER": "Outer wall", "FILL": "Sparse infill"}[kind],
                      f"; LINE_WIDTH: {w:g}"]
            else:
                g.append(f";TYPE:{kind}")              # Cura's own names, so its preview colours them
            g.append(f"; {gp['name']}")
            sp = min(gp["speed"], cfg["first_speed"]) if k == layers[0][0] else gp["speed"]
            e_mm = w * h * cfg["flow"] * gp["flow"] / area
            for s in gp["strokes"]:
                X, Y = bed(np.asarray(s, dtype=float))
                xmin, xmax = min(xmin, X.min()), max(xmax, X.max())
                ymin, ymax = min(ymin, Y.min()), max(ymax, Y.max())
                hop = math.hypot(X[0] - pos[0], Y[0] - pos[1]) if pos else 1e9
                if hop > cfg["min_travel"] and not retracted and tot_e > 0:
                    g.append(f"G1 E-{cfg['retract']:.2f} F{cfg['retract_speed'] * 60:.0f}")
                    retracted = True
                    secs += cfg["retract"] / cfg["retract_speed"]
                if hop > 1e-6:
                    g.append(f"{go} X{X[0]:.3f} Y{Y[0]:.3f} F{f_tr:.0f}")
                    if pos:
                        tot_travel += hop
                        secs += hop / cfg["travel"]
                if z_wait:
                    g.append(z_wait)
                    z_wait = None
                if retracted:
                    g.append(f"G1 E{cfg['retract']:.2f} F{cfg['retract_speed'] * 60:.0f}")
                    retracted = False
                    secs += cfg["retract"] / cfg["retract_speed"]
                keep = np.ones(len(X), dtype=bool)          # drop points closer than 0.02 mm to the last kept one
                last = 0
                for i in range(1, len(X) - 1):
                    if math.hypot(X[i] - X[last], Y[i] - Y[last]) < 0.02:
                        keep[i] = False
                    else:
                        last = i
                X, Y = X[keep], Y[keep]
                if n_layer == 1 and len(thumb) < 4000:
                    thumb.append(list(zip(X[::2].tolist(), Y[::2].tolist())) + [(float(X[-1]), float(Y[-1]))])
                seg = np.hypot(np.diff(X), np.diff(Y))
                first = True
                for x, y, d in zip(X[1:], Y[1:], seg):
                    if d < 0.002:
                        continue
                    g.append(f"G1 X{x:.3f} Y{y:.3f} E{d * e_mm:.5f}" + (f" F{sp * 60:.0f}" if first else ""))
                    first = False
                tot_e += float(seg.sum()) * e_mm
                tot_draw += float(seg.sum())
                secs += float(seg.sum()) / sp
                pos = (X[-1], Y[-1])
                n_strokes += 1
        PROGRESS["done"] += 1
        if PROGRESS["done"] % 20 == 0:
            log(f"layer {PROGRESS['done']}/{len(layers)}")
    if n_strokes == 0:
        raise ValueError("no toolpaths were made: is the model on the page, and is a layer enabled?")
    if xmin < 0 or ymin < 0 or xmax > bx or ymax > by:
        raise ValueError(f"toolpaths leave the bed: X {xmin:.1f}..{xmax:.1f}, Y {ymin:.1f}..{ymax:.1f} (bed {bx} x {by})")
    top = layers[-1][2]
    print_s = secs * 1.15
    if bam:
        PROGRESS.update(note="asking Bambu Studio for the printer's start code")
        g += [f"G1 E-{cfg['retract']:.2f} F{cfg['retract_speed'] * 60:.0f}", "M1003 S0"]
        box = (xmin, ymin, xmax, ymax)
        ref = bambu.reference(cfg["printer"], cfg, box, top, os.path.join(HERE, ".cache", "bambu"))
        head, tail, facts = bambu.split_reference(ref)
        total = facts["prepare_s"] + print_s
        for i, at in marks:
            done = facts["prepare_s"] + at * 1.15
            g[i] = f"M73 P{int(100 * done / total)} R{int(round((total - done) / 60))}"
        if out_path.endswith(".gcode"):
            out_path = (out_path[:-10] if out_path.endswith("_fdm.gcode") else out_path[:-6]) + f"_{cfg['printer']}.gcode.3mf"
        pk = bambu.package(ref, head, g, tail, {"prepare_s": facts["prepare_s"], "print_s": print_s, "filament_mm": tot_e,
                                                "area": area, "density": facts["density"], "layers": n_layer, "top": top},
                           out_path, thumb=(thumb, box))
        PROGRESS.update(note="done")
        return {"gcode": out_path, "printer": bambu.PRINTERS[cfg["printer"]]["label"], "layers": n_layer, "height_mm": top,
                "lines": len(head) + len(g) + len(tail), "strokes": n_strokes, "filament_m": round(tot_e / 1000, 2),
                "grams_pla": pk["grams"], "print_min": round(pk["total_s"] / 60, 1),
                "extrude_m": round(tot_draw / 1000, 2), "travel_m": round(tot_travel / 1000, 2),
                "bed_x": [round(xmin, 1), round(xmax, 1)], "bed_y": [round(ymin, 1), round(ymax, 1)],
                "nozzle_c": facts["temp"], "bed_c": facts["bed_temp"], "plate": facts["plate"], "filament": facts["filament"],
                "slice_s": round(time.time() - t_start, 1)}
    g += [f"G1 E-{cfg['retract']:.2f} F{cfg['retract_speed'] * 60:.0f}", f"G1 Z{min(bz, top + 10):.2f} F1200",
          "M104 S0", "M140 S0", "M107", f"G0 X0 Y{by - 5:.0f} F{f_tr:.0f} ;present the print", "M84"]
    with open(out_path, "w") as f:
        f.write("\n".join(g) + "\n")
    PROGRESS.update(note="done")
    grams = tot_e * area / 1000 * 1.24
    return {"gcode": out_path, "printer": "Anycubic Kobra Max", "layers": n_layer, "height_mm": top, "lines": len(g),
            "strokes": n_strokes,
            "filament_m": round(tot_e / 1000, 2), "grams_pla": round(grams, 1), "print_min": round(print_s / 60, 1),
            "extrude_m": round(tot_draw / 1000, 2), "travel_m": round(tot_travel / 1000, 2),
            "bed_x": [round(xmin, 1), round(xmax, 1)], "bed_y": [round(ymin, 1), round(ymax, 1)],
            "slice_s": round(time.time() - t_start, 1)}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("recipe")
    ap.add_argument("--out", default=os.path.join(HERE, "out"))
    a = ap.parse_args()
    with open(a.recipe) as f:
        recipe = json.load(f)
    os.makedirs(a.out, exist_ok=True)
    name = recipe.get("name", os.path.splitext(os.path.basename(a.recipe))[0])
    st = build(recipe, os.path.dirname(os.path.abspath(a.recipe)), os.path.join(a.out, name + "_fdm.gcode"))
    print(json.dumps(st, indent=1))


if __name__ == "__main__":
    main()
