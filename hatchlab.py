#!/usr/bin/env python3
"""hatchlab - hatching and shading for the A20 pen plotter.

    .venv/bin/python hatchlab.py recipes/sphere.json            # -> out/<name>.svg/.png/.gcode
    .venv/bin/python hatchlab.py recipes/sphere.json --image me.jpg --size 120 160

Recipe (JSON):
{
  "name": "sphere",
  "size_mm": [150, 150],          drawing size; SVG is in mm, origin top-left
  "res": 0.25,                    field grid, mm per cell
  "pen_mm": 0.4,                  for the preview and the default spacing sanity checks
  "speed": 2000, "travel_speed": 6000,      mm/min, for the time estimate and G-code
  "fields": {                     named fields, built in order (later may use earlier)
    "tone": {"image": "photo.jpg", "fit": "cover", "gamma": 1.2},
    "swirl": {"expr": "theta + r*0.8"}
  },
  "layers": [                     each layer = one style = one LightBurn layer (colour)
    {"style": "crosshatch", "sep": 0.9, "angle": "swirl"},
    {"style": "wave", "sep": 1.4, "freq": {"expr": "0.3 + 0.5*tone"}}
  ],
  "gcode": {"origin_mm": [20, 20]}          optional direct G-code (Run GCode in LightBurn)
}
Laser output (instead of the pen):
  "machine": "laser",
  "laser": {"s_max": 1000, "mode": "M4", "air": false}     s_max = GRBL $30; M4 = dynamic power
  per layer: "power": "tone" (default: the layer's own adjusted tone) or any field / number,
             "p_min": 0, "p_max": 30 (percent of s_max), "p_off": 0.03 (laser off below this),
             "p_step": 0.5 (mm; how finely the power follows the field), "passes": 1
             "jump_power": 100 (with "continuous": percent of the line's power that the
             connecting jumps between lines get; 0 = the beam is off across them)
  The power ramps along every line; the G-code carries it (the SVG holds the lines only).
Pen height per layer: "pen_z": 0 (mm from the proxy's calibrated pen down; + = higher, the
  lifter holds the pen up: lighter or a hover; - = lower). Written as Z on the travel line
  into each layer; pen_proxy turns Z into the servo's pen-down angle and never sends it on.
Pen per layer (3-pen changer): "pen": 1 | 2 | 3 (black, red, blue; 0 or absent = whatever pen is on
  the head). Written as a T word before the layer; pen_changer.py fetches that pen from the rack.
  Plain pen_proxy / GRBL accept and ignore T. A layer with a pen and no "color" takes the pen's colour.
Field specs and per-style parameters: see fields.py and styles.py.
"""
import argparse
import json
import math
import re
import os
import sys
import time

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fields import FieldSet, Grid           # noqa: E402
import arcs                                                    # noqa: E402
import compose                                                 # noqa: E402
import edits                                                   # noqa: E402
from paths import along, length, optimise, simplify, smooth, stats  # noqa: E402
from fields import Scalar                                          # noqa: E402
from styles import DEFAULT_CLEANUP, DEFAULT_TONE, STYLES          # noqa: E402


def adjusted_tone(F, L):
    """this layer's own copy of its tone: contrast, brightness, gamma, blur"""
    d = DEFAULT_TONE.get(L["style"], {})
    c = float(L.get("t_contrast", d.get("t_contrast", 1.0)))
    b = float(L.get("t_brightness", d.get("t_brightness", 0.0)))
    g = float(L.get("t_gamma", d.get("t_gamma", 1.0)))
    bl = float(L.get("t_blur", d.get("t_blur", 0.0)))
    inv = bool(L.get("t_invert", False))
    if c == 1.0 and b == 0.0 and g == 1.0 and bl == 0.0 and not inv:
        return L
    base = F.scalar(L.get("tone", "tone"))
    t = base.raster().astype(float)
    if inv:
        t = 1.0 - np.clip(t, 0, 1)
    if bl > 0:
        from scipy import ndimage
        t = ndimage.gaussian_filter(t, bl / F.g.res)
    t = np.clip((t - 0.5) * c + 0.5 + b, 0, 1) ** g
    return dict(L, tone=Scalar(F.g, t))

# LightBurn's first layer colours, so each SVG layer lands on its own LightBurn layer
LB_COLOURS = ["#000000", "#0000FF", "#FF0000", "#00E000", "#D0D000", "#FF8000",
              "#00E0E0", "#FF00FF", "#B4B4B4", "#0000A0"]


_LAYER_CACHE = {}          # unchanged layers are reused between renders (the UI re-renders a lot)
PEN_COLOURS = {1: "#000000", 2: "#FF0000", 3: "#0000FF"}   # 3-pen changer: black, red, blue (LightBurn layers 00, 02, 01)


def _pen(L):
    """the layer's changer pen: 1-3, or 0 for 'whatever is on the head'"""
    try:
        p = int(L.get("pen", 0) or 0)
    except (TypeError, ValueError):
        p = 0
    return p if p in PEN_COLOURS else 0


def _layer_colour(L, k):
    return L.get("color") or PEN_COLOURS.get(_pen(L)) or LB_COLOURS[k % len(LB_COLOURS)]


def _layer_key(recipe, L, cur):
    import hashlib
    skip = ("pen_z", "pen") if recipe.get("machine") == "laser" else ("pen_z", "pen", "edits")   # pen: edits come after the cache
    k = {"L": {n: v for n, v in L.items() if n not in skip}, "fields": recipe.get("fields", {}), "size": recipe["size_mm"], "res": recipe.get("res", 0.25),
         "pen": recipe.get("pen_mm", 0.4), "speed": recipe.get("speed", 2000),
         "travel": recipe.get("travel_speed", 6000), "machine": recipe.get("machine", "pen"), "cur": [round(c, 4) for c in cur]}
    return hashlib.sha1(json.dumps(k, sort_keys=True, default=str).encode()).hexdigest()


def _with_edits(layer, ed, travel, speed=2000):
    """a pen layer with its hand edits applied (the cached layer stays unedited)"""
    if not ed or layer.get("power") is not None:
        return layer
    strokes = edits.apply(layer["strokes"], ed)
    sp = layer.get("speed")
    st = stats(strokes, draw_mm_min=sp if isinstance(sp, (int, float)) else speed, travel_mm_min=travel, lift_s=1.3)
    return dict(layer, strokes=strokes, stats=st)


def run(recipe, base_dir, out_dir, log=print, cache=True):
    W, H = recipe["size_mm"]
    grid = Grid(W, H, recipe.get("res", 0.25))
    t0 = time.time()
    F = FieldSet(grid, recipe.get("fields", {}), base_dir)
    F.pen = float(recipe.get("pen_mm", 0.4))
    log(f"fields ready ({time.time() - t0:.1f} s): {', '.join(list(F.scalars) + list(F.orients)) or 'none'}")
    speed = recipe.get("speed", 2000)
    travel = recipe.get("travel_speed", 6000)
    layers = []
    cur = (0.0, 0.0)
    for k, L in enumerate(recipe["layers"]):
        if not L.get("enabled", True):
            continue
        t0 = time.time()
        cur = (0.0, 0.0)          # each layer routes from the origin: layers stay independent (cacheable)
        key = _layer_key(recipe, L, cur) if cache else None
        if key and key in _LAYER_CACHE:
            hit = _LAYER_CACHE[key]
            layers.append(_with_edits(dict(hit["layer"], pen_z=float(L.get("pen_z", 0) or 0), pen=_pen(L), color=_layer_colour(L, k), li=k),
                                      L.get("edits"), travel, speed))
            cur = hit["cur"]
            log(f"layer {hit['layer']['name']}: cached")
            continue
        if L.get("source"):                      # this layer's own placed image
            src = dict(L["source"])
            if L.get("t_invert"):                 # invert the image itself: outside it stays white
                src["invert"] = not src.get("invert", False)
                L = dict(L, t_invert=False)
            L = dict(L, tone=F.scalar(src))
        shapes = L.get("mask") or []
        obj_shapes = [m for m in shapes if m.get("stage", "object") == "object"]
        LT = adjusted_tone(F, L)
        if obj_shapes and not L.get("mask_invert"):
            # only generate where the object mask allows (clipping still makes the edge exact)
            om = compose.build_mask(obj_shapes, F)
            pad = np.ones_like(grid.x, dtype=bool)
            inside_r = om(grid.x, grid.y) if om else pad
            from scipy.ndimage import binary_dilation
            inside_r = binary_dilation(inside_r, iterations=max(1, int(2.0 / grid.res)))
            t = F.scalar(LT.get("tone", "tone")).raster()
            LT = dict(LT, tone=Scalar(grid, np.where(inside_r, t, 0.0)))
        style = STYLES[L["style"]]
        groups = style(F, LT)
        laser = recipe.get("machine") == "laser"
        # a style can give every group one tone level (characters). On the laser each group then
        # burns at one power; anywhere else they are one group, so the path is planned as a whole
        levelled = bool(groups) and all("level" in g for g in groups)
        banded = (levelled and laser and not L.get("continuous") and L.get("power") in (None, "", "tone")
                  and (L.get("dither") or "none") == "none")
        if levelled and not banded and len(groups) > 1:
            whole = next((g["whole"] for g in groups if "whole" in g), None)     # lines that run through several levels, uncut
            groups = [{"lines": whole if whole is not None else [l for g in groups for l in g["lines"]], "join_ok": None, "join_dist": 0.0,
                       "simplified": all(g.get("simplified") for g in groups)}]
        strokes, band = [], []                    # band: the group each stroke came from
        dc = DEFAULT_CLEANUP.get(L["style"], {})
        sm = float(L.get("smooth", dc.get("smooth", 0.0)))
        ml = float(L.get("min_len", dc.get("min_len", 0.0)))
        tol = float(L.get("simplify", dc.get("simplify", 0.03)))
        # composition: array copies, page + mask clipping
        arr = L.get("array")
        if arr and arr.get("type") == "polar" and not arr.get("rotate", True) and not arr.get("ref"):
            allp = [l for g in groups for l in g["lines"] if len(l)]
            if allp:
                c = np.concatenate([np.asarray(l, float) for l in allp]).mean(axis=0)
                arr = dict(arr, ref=[float(c[0]), float(c[1])])
        Ms = compose.transforms(arr)
        # "object" shapes cut the motif before it is copied (they travel with each copy);
        # "page" shapes are a fixed region applied after copying
        obj_mask = compose.build_mask([m for m in shapes if m.get("stage", "object") == "object"], F)
        pg_mask = compose.build_mask([m for m in shapes if m.get("stage", "object") == "page"], F)
        if L.get("mask_invert"):                  # draw everywhere except the masked area
            if obj_mask is not None:
                obj_mask = (lambda xs, ys, m=obj_mask: ~m(xs, ys))
            if pg_mask is not None:
                pg_mask = (lambda xs, ys, m=pg_mask: ~m(xs, ys))
        page = compose.page_inside(W, H)
        if pg_mask is None and len(Ms) == 1:
            inside = None if obj_mask is None else page
        elif pg_mask is None:
            inside = page
        else:
            inside = lambda xs, ys, m=pg_mask: page(xs, ys) & m(xs, ys)
        in_pt = compose.point_ok(inside)
        obj_pt = compose.point_ok(obj_mask)
        if L.get("continuous"):
            # one pen-down path: every gap is drawn (up to max_jump, 0 = any length)
            mj = float(L.get("max_jump", 0) or 0)
            groups = [{"lines": [l for g in groups for l in g["lines"]], "join_ok": None,
                       "join_dist": mj if mj > 0 else 1e9, "smoothed": all(g.get("smoothed") for g in groups)}]
        joins = [] if L.get("continuous") else None        # the gaps a continuous line draws across
        for gk, g in enumerate(groups):
            n0 = len(strokes)
            base = [smooth(np.asarray(l, dtype=float), 0.0 if g.get("smoothed") else sm) for l in g["lines"]]   # a style that smoothed its own lines says so
            base = compose.clip(base, obj_mask)          # once, in the motif's own frame
            if L.get("continuous"):
                jd = g["join_dist"]
            else:
                jd = L.get("join_dist", g["join_dist"]) if L.get("join", True) else -1
            batches = []
            for M in Ms:
                lines = [compose.apply(M, l) for l in base] if len(Ms) > 1 else base
                lines = compose.clip(lines, inside)
                lines = [l if g.get("simplified") else simplify(l, tol) for l in lines if len(l) >= 2 and length(l) >= ml]
                ok = g["join_ok"]
                if obj_pt is not None:                    # joins stay inside the object mask
                    ok = (lambda p, q, t, ok=ok: along(p, q, obj_pt) and (ok is None or ok(p, q, t)))
                if ok is not None and len(Ms) > 1:   # judge joins in the copy's own frame
                    Mi = compose.inverse(M)
                    R = Mi[:, :2]
                    ok = (lambda p, q, t, ok=ok, Mi=Mi, R=R:
                          ok(compose.apply(Mi, p), compose.apply(Mi, q), None if t is None else tuple(R @ np.asarray(t))))
                if in_pt is not None:
                    ok = (lambda p, q, t, ok=ok: along(p, q, in_pt) and (ok is None or ok(p, q, t)))
                batches.append((lines, ok))
            if L.get("continuous"):                  # copies chain into one path too
                allines = [l for lines, _ in batches for l in lines]
                ok = None if in_pt is None else (lambda p, q, t: along(p, q, in_pt))
                if len(Ms) == 1 and obj_pt is not None:
                    ok = (lambda p, q, t, ok=ok: along(p, q, obj_pt) and (ok is None or ok(p, q, t)))
                batches = [(allines, ok)]
            for lines, ok in batches:
                s = optimise(lines, jd, ok, start=cur, joins=joins)
                if s:
                    cur = tuple(s[-1][-1])
                strokes += s
            band += [gk] * (len(strokes) - n0)
        if laser and L.get("edits"):                 # laser: cut before power is laid on (the edits are in the key)
            before = strokes
            strokes = edits.apply(strokes, L["edits"])
            if banded:
                band = _band_after(strokes, before, band)
        power, feed, passes, jump = None, None, 1, None
        lspeed = L.get("speed", speed)
        if laser:
            def field_of(spec):
                return F.scalar(LT.get("tone", "tone")) if spec in (None, "", "tone") else F.scalar(spec)
            fld = field_of(L.get("power", "tone"))
            lo, hi = float(L.get("p_min", 0)) / 100, float(L.get("p_max", 30)) / 100
            off = float(L.get("p_off", 0.03))
            step = float(L.get("p_step", 0.5))
            res = fld.g.res if fld.const is None else 0.0
            dm = L.get("dither", "none") or "none"
            if dm != "none":
                scan_ = L["style"] == "scan"
                dot = float(L.get("dot", L.get("sep", 0.12) if scan_ else 0.15))
                row = float(L.get("sep", dot)) if scan_ else dot
                on = dither_grid(fld, W, H, float(L.get("angle", 0)) if scan_ else 0.0, row, dot, dm, off)
                pfun = lambda P, on=on, hi=hi: np.where(on(P), hi, 0.0)
                step, res = min(step, dot / 2), 0.0
            else:
                pfun = lambda P, fld=fld, lo=lo, hi=hi, off=off: (
                    lambda v: np.where(v < off, 0.0, lo + (hi - lo) * v))(np.clip(fld.at_many(P[:, 0], P[:, 1]), 0, 1))
            ffun = None
            if L.get("vary_speed"):
                sf = field_of(L.get("speed_from", "tone"))
                fd, fl = float(L.get("f_dark", 1000)), float(L.get("f_light", 4000))
                ffun = lambda P, sf=sf, fd=fd, fl=fl: fl + (fd - fl) * np.clip(sf.at_many(P[:, 0], P[:, 1]), 0, 1)
                if sf.const is None:
                    res = max(res, sf.g.res)
            jp = float(L.get("jump_power", 100)) / 100 if L.get("continuous") else 1.0
            jm = jump_mask(strokes, joins) if joins and jp < 1 else None
            if jm is not None:
                jump = []
            if banded:                               # every group at the one power of its tone level
                lv = np.clip([float(g["level"]) for g in groups], 0, 1)
                pv = np.where(lv < off, 0.0, lo + (hi - lo) * lv)
                src, strokes, power, feed, i = strokes, [], [], ([] if ffun else None), 0
                while i < len(src):
                    j = i
                    while j + 1 < len(src) and band[j + 1] == band[i]:
                        j += 1
                    if pv[band[i]] > 0:              # a level with no power is not drawn at all
                        s_, p_, f_ = laser_power(src[i:j + 1], lambda P, v=float(pv[band[i]]): np.full(len(P), v),
                                                 step if ffun else 1e9, res if ffun else 0.0, ffun)
                        strokes += s_
                        power += p_
                        if ffun:
                            feed += f_
                    i = j + 1
            else:
                strokes, power, feed = laser_power(strokes, pfun, step, res, ffun, jumps=jm, jump_scale=max(0.0, jp), out_j=jump)
            passes = max(1, int(L.get("passes", 1)))
        st = stats(strokes, draw_mm_min=lspeed if isinstance(lspeed, (int, float)) else speed,
                   travel_mm_min=travel, lift_s=0.0 if laser else 1.3)
        if laser:
            burn, t, c0 = 0.0, 0.0, np.zeros(2)
            for i, (s_, p_) in enumerate(zip(strokes, power)):
                ln = np.hypot(*np.diff(s_, axis=0).T)
                f_ = feed[i] if feed is not None else np.full(len(ln), float(lspeed))
                burn += float(np.sum(ln[p_ > 0]))
                t += float(np.sum(np.where(p_ > 0, ln / f_, ln / travel))) + math.hypot(*(s_[0] - c0)) / travel
                c0 = s_[-1]
            st["burn_m"] = round(burn / 1000, 2)
            st["passes"] = passes
            # G-code lines per second while running: GRBL over USB falls behind somewhere
            # above ~150, and the head then pauses mid-line (dark blobs)
            st["cmd_rate"] = int(round(sum(len(s_) for s_ in strokes) / max(1e-6, t * 60)))
            st["minutes"] = round(t * passes, 1)
        name = L.get("name", f"{k}_{L['style']}")
        colour = _layer_colour(L, k)
        layers.append({"name": name, "color": colour, "strokes": strokes, "stats": st,
                       "speed": lspeed, "power": power, "feed": feed, "passes": passes, "jump": jump,
                       "jump_scale": (jp if laser and jump is not None else None), "banded": bool(banded),
                       "pen_z": float(L.get("pen_z", 0) or 0), "pen": _pen(L), "li": k})
        if key:
            if len(_LAYER_CACHE) > 48:
                _LAYER_CACHE.pop(next(iter(_LAYER_CACHE)))
            _LAYER_CACHE[key] = {"layer": layers[-1], "cur": cur}
        if not laser:
            layers[-1] = _with_edits(layers[-1], L.get("edits"), travel, speed)
            st = layers[-1]["stats"]
        log(f"layer {name}: {st['strokes']} strokes ({'laser' if laser else 'pen'}), {st['draw_m']} m lines, "
            f"~{st['minutes']} min  [{time.time() - t0:.1f} s]")
    return grid, F, layers


def _band_after(strokes, before, band):
    """the group of each stroke once hand edits have cut and removed strokes: an edited stroke
    keeps vertices of the stroke it came from, so it is found by position"""
    if not strokes or not before:
        return []
    from scipy.spatial import cKDTree
    tree = cKDTree(np.concatenate([np.asarray(b, float) for b in before]))
    lab = np.repeat(np.asarray(band, dtype=int), [len(b) for b in before])
    out = []
    for s in strokes:
        dist, i = tree.query(np.asarray(s, float))
        own = lab[i[dist < 1e-6]] if (dist < 1e-6).any() else lab[i]
        out.append(int(np.bincount(own).argmax()))
    return out


def jump_mask(strokes, joins, eps=1e-6):
    """per stroke, which of its segments are jumps: the straight connections a continuous line
    draws from the end of one line to the start of the next (`joins`, from optimise). Found by
    position, so it still holds after the strokes were cut by hand edits."""
    J = np.array([[a[0], a[1], b[0], b[1]] for a, b in joins], dtype=float).reshape(-1, 4)
    key = lambda P: np.round(P[:, 0] * 1e4).astype(np.int64) * 100000007 + np.round(P[:, 1] * 1e4).astype(np.int64)
    ends = {}
    for n, k in enumerate(np.concatenate([key(J[:, :2]), key(J[:, 2:])])):
        ends.setdefault(int(k), []).append(n % len(J))
    known = np.fromiter(ends.keys(), dtype=np.int64, count=len(ends))

    def on(P, j):                                   # P lies on join j
        a, d = J[j, :2], J[j, 2:] - J[j, :2]
        u = float(np.clip(np.dot(P - a, d) / max(np.dot(d, d), 1e-18), 0, 1))
        return math.hypot(*(P - (a + u * d))) <= eps

    out = []
    for s in strokes:
        s = np.asarray(s, dtype=float)
        m = np.zeros(max(0, len(s) - 1), dtype=bool)
        if len(s) >= 2 and len(J):
            k = key(s)
            hit = np.isin(k, known)
            for i in np.nonzero(hit[:-1] | hit[1:])[0]:
                if math.hypot(*(s[i + 1] - s[i])) <= 1e-9:
                    continue
                for j in set(ends.get(int(k[i]), []) + ends.get(int(k[i + 1]), [])):
                    if on(s[i], j) and on(s[i + 1], j):
                        m[i] = True
                        break
        out.append(m)
    return out


def laser_power(strokes, pfun, step, res=0.0, ffun=None, q=1000, fq=10, jumps=None, jump_scale=1.0, out_j=None):
    """split every stroke into pieces <= step mm; each piece gets a power (pfun, 0..1 of
    s_max, at its middle) and, with ffun, a feed (mm/min, rounded to fq). Neighbouring pieces
    that agree are merged again; where they change, the boundary is moved onto the field's own
    edge by bisection, so a hard edge burns as a hard edge wherever the pieces happen to fall.
    Slivers narrower than `res` (the field's cell, where its edge is blurred) are dropped.
    Returns (strokes, powers, feeds): powers[i][j] belongs to strokes[i][j] -> strokes[i][j+1];
    feeds is None without ffun.
    jumps[i][j] marks segment j of stroke i as a jump: its power is multiplied by jump_scale.
    out_j, a list, receives the same marks for the strokes returned."""
    out_s, out_p, out_f = [], [], []
    step = max(0.02, step)

    def lv(P, m=None):
        v = np.clip(pfun(P), 0, 1)
        pq = np.round((v if m is None else v * m) * q).astype(int)
        f = np.round(ffun(P) / fq).astype(int) * fq if ffun else np.zeros(len(P), int)
        return pq, f

    for n, s in enumerate(strokes):
        s = np.asarray(s, dtype=float)
        if len(s) < 2:
            continue
        seg = np.diff(s, axis=0)
        ln = np.hypot(seg[:, 0], seg[:, 1])
        jm = np.asarray(jumps[n], dtype=bool) if jumps is not None else None        # per segment
        mul = None if jm is None or not jm.any() else np.where(jm, jump_scale, 1.0)
        k = np.maximum(1, np.ceil(ln / step).astype(int))
        idx = np.repeat(np.arange(len(seg)), k)
        j = np.arange(k.sum()) - np.repeat(np.cumsum(k) - k, k)
        kk = k[idx].astype(float)
        pq, fv = lv(s[idx] + seg[idx] * ((j + 0.5) / kk)[:, None], None if mul is None else mul[idx])
        fs = max(1, int(fv.max())) if ffun else 1
        te = (j + 1) / kk                                   # end of each piece along its segment
        change = np.append((pq[1:] != pq[:-1]) | (fv[1:] != fv[:-1]), True)
        segend = j == k[idx] - 1
        ref = np.nonzero(change & ~segend)[0]               # changes inside a straight segment
        if len(ref):
            a, b = (j[ref] + 0.5) / kk[ref], (j[ref] + 1.5) / kk[ref]
            pa, pb, fa, fb = pq[ref], pq[ref + 1], fv[ref], fv[ref + 1]
            S0, D = s[idx[ref]], seg[idx[ref]]
            for _ in range(12):                             # ~step / 4000
                m = (a + b) / 2
                pm, fm = lv(S0 + D * m[:, None], None if mul is None else mul[idx[ref]])
                db = np.abs(pm - pb) / q + np.abs(fm - fb) / fs
                da = np.abs(pm - pa) / q + np.abs(fm - fa) / fs
                nb = db < da
                b = np.where(nb, m, b)
                a = np.where(nb, a, m)
            te[ref] = (a + b) / 2
        keep = segend | change
        ki, kt, kp, kf, kv = idx[keep], te[keep], pq[keep], fv[keep], segend[keep]
        kt = np.maximum.accumulate(ki + kt) - ki            # boundaries never run backwards
        pts = s[ki] + seg[ki] * kt[:, None]
        prev = np.vstack([s[:1], pts[:-1]])
        tiny = (np.hypot(*(pts - prev).T) < min(step / 2, max(0.01, res))) & ~kv
        out_s.append(np.vstack([s[:1], pts[~tiny]]))
        out_p.append(kp[~tiny] / q)
        out_f.append(kf[~tiny].astype(float))
        if out_j is not None:
            out_j.append(jm[ki][~tiny] if jm is not None else np.zeros(int((~tiny).sum()), dtype=bool))
    return out_s, out_p, (out_f if ffun else None)


BAYER8 = (lambda b: (b + 0.5) / 64.0)(np.array([
    [0, 32, 8, 40, 2, 34, 10, 42], [48, 16, 56, 24, 50, 18, 58, 26],
    [12, 44, 4, 36, 14, 46, 6, 38], [60, 28, 52, 20, 62, 30, 54, 22],
    [3, 35, 11, 43, 1, 33, 9, 41], [51, 19, 59, 27, 49, 17, 57, 25],
    [15, 47, 7, 39, 13, 45, 5, 37], [63, 31, 55, 23, 61, 29, 53, 21]], float))
DIFFUSE = {"floyd": [(0, 1, 7), (1, -1, 3), (1, 0, 5), (1, 1, 1)],
           "jarvis": [(0, 1, 7), (0, 2, 5), (1, -2, 3), (1, -1, 5), (1, 0, 7), (1, 1, 5), (1, 2, 3),
                      (2, -2, 1), (2, -1, 3), (2, 0, 5), (2, 1, 3), (2, 2, 1)]}
_DITHER_CACHE = {}


def _diffuse(v, kernel):
    """error diffusion, serpentine; v rows x cols in 0..1 -> bool"""
    tot = float(sum(w for _, _, w in kernel))
    kern = [(dr, dc, w / tot) for dr, dc, w in kernel]
    R, C = v.shape
    depth = max(dr for dr, _, _ in kern) + 1
    pad = 2
    buf = [list(np.pad(v[r], pad)) if r < R else [0.0] * (C + 2 * pad) for r in range(depth)]
    out = np.zeros((R, C), bool)
    for r in range(R):
        row = buf[0]
        ltr = r % 2 == 0
        cols = range(pad, C + pad) if ltr else range(C + pad - 1, pad - 1, -1)
        sgn = 1 if ltr else -1
        orow = out[r]
        for c in cols:
            old = row[c]
            new = 1.0 if old >= 0.5 else 0.0
            if new:
                orow[c - pad] = True
            e = old - new
            if e:
                for dr, dc, w in kern:
                    buf[dr][c + sgn * dc] += e * w
        buf.pop(0)
        nr = r + depth
        buf.append(list(np.pad(v[nr], pad)) if nr < R else [0.0] * (C + 2 * pad))
    return out


def dither_grid(fld, W, H, angle, row_h, col_w, method, off):
    """on/off dots on a grid rotated to `angle` (rows row_h apart, matching scan lines;
    dots col_w long along them). Returns on(P) -> bool per point."""
    a = math.radians(angle)
    ca, sa = math.cos(a), math.sin(a)
    corners = np.array([[0, 0], [W, 0], [0, H], [W, H]], float)
    dd = corners @ np.array([ca, sa])
    nn = corners @ np.array([-sa, ca])
    d0, n0 = dd.min(), nn.min()
    R = int(math.ceil((nn.max() - n0) / row_h))
    C = int(math.ceil((dd.max() - d0) / col_w))
    key = (fld.const, W, H, angle, row_h, col_w, method, off,
           None if fld.const is not None else hash(fld.raster().tobytes()))
    on = _DITHER_CACHE.get(key)
    if on is None:
        D, N = np.meshgrid(d0 + (np.arange(C) + 0.5) * col_w, n0 + (np.arange(R) + 0.5) * row_h)
        X, Y = D * ca - N * sa, D * sa + N * ca
        v = np.clip(fld.at_many(X.ravel(), Y.ravel()).reshape(R, C), 0, 1)
        v = np.where(v < off, 0.0, v)
        v[(X < 0) | (X > W) | (Y < 0) | (Y > H)] = 0.0
        if method == "ordered":
            on = v > BAYER8[np.arange(R)[:, None] % 8, np.arange(C)[None, :] % 8]
        else:
            on = _diffuse(v, DIFFUSE.get(method, DIFFUSE["floyd"]))
        if len(_DITHER_CACHE) > 8:
            _DITHER_CACHE.pop(next(iter(_DITHER_CACHE)))
        _DITHER_CACHE[key] = on

    def lookup(P):
        P = np.asarray(P, float)
        d = P[:, 0] * ca + P[:, 1] * sa
        n = -P[:, 0] * sa + P[:, 1] * ca
        c = np.clip(np.floor((d - d0) / col_w).astype(int), 0, C - 1)
        r = np.clip(np.floor((n - n0) / row_h).astype(int), 0, R - 1)
        return on[r, c]
    return lookup


def write_svg(path, W, H, layers, pen_mm, fit=None):
    with open(path, "w") as f:
        f.write(svg_text(W, H, layers, pen_mm, fit, whole=True))


def fitted(layers, arc_tol):
    """per layer, per stroke: (points, segments); segments None = plain polyline"""
    out = []
    for L in layers:
        on = arc_tol > 0 and L.get("power") is None          # laser lines carry a power per segment
        out.append([(s, arcs.fit(s, arc_tol) if on else None) for s in L["strokes"]])
    return out


def move_count(fit):
    return sum(len(seg) if seg is not None else len(s) - 1 for layer in fit for s, seg in layer)


def pen_width(pen_mm, z):
    """preview line width at pen height z (mm above the calibrated down): a raised pen rests
    lighter on the paper and draws thinner. A guess, preview only: full width at 0, a third
    at +2 mm, a hairline from +2.5 mm. Lower than 0 draws the same (the pen drops by gravity)."""
    return pen_mm * max(0.15, 1.0 - max(0.0, float(z or 0)) / 3.0)


def lb_slots(layers):
    """the LightBurn layer (00-28) each hatchlab layer goes on, None for one with nothing drawn.
    Every layer gets a LightBurn layer of its own: its colour's when no earlier layer has taken
    it, else the next free one. So two hatch layers left on the same colour still arrive as two
    LightBurn layers. Past 29 layers there are none left and a layer shares its colour's."""
    drawn = [any(len(s) >= 2 for s in L["strokes"]) for L in layers]
    cols = [str(L.get("color", "#000000")).upper() for L in layers]
    slots, used, first = [None] * len(layers), set(), {}
    for i, col in enumerate(cols):                       # first, each colour's own layer to the first layer that has it
        if drawn[i] and col in LB_COLOURS and col not in first:
            first[col] = slots[i] = LB_COLOURS.index(col)
            used.add(slots[i])
    for i, col in enumerate(cols):                       # then the rest, in order, on what is free
        if not drawn[i] or slots[i] is not None:
            continue
        free = next((k for k in range(LB_FRAME) if k not in used), None)
        if free is None:
            free = first.get(col, 0)
        first.setdefault(col, free)
        slots[i] = free
        used.add(free)
    return slots


def _bands(L):
    """a layer whose strokes each burn at one power (the characters style): the powers (0..1,
    weakest first) and the band of every stroke, -1 where the beam is off. None for any other
    layer, and for one that has a single power anyway."""
    if not L.get("banded") or L.get("power") is None:
        return None
    pw = [round(float(np.max(p)), 4) if len(p) else 0.0 for p in L["power"]]
    levels = sorted({p for p in pw if p > 0})
    if len(levels) < 2:
        return None
    at = {p: k for k, p in enumerate(levels)}
    return levels, [at.get(p, -1) for p in pw]


def band_colours(layers):
    """for the exported SVG: per layer None, or a colour for each of its power bands (see
    _bands), so LightBurn sorts the bands into layers of their own. The strongest band keeps
    the layer's colour; the others take LightBurn colours no layer uses, while there are any."""
    own = lb_slots(layers)
    used = {s for s in own if s is not None}
    out = []
    for L, s, col in zip(layers, own, export_colours(layers)):
        bd = _bands(L)
        if not bd or s is None:
            out.append(None)
            continue
        cols = [col] * len(bd[0])
        for k in range(len(cols) - 2, -1, -1):
            free = next((i for i in range(len(LB_COLOURS)) if i not in used), None)
            if free is None:
                cols[k] = cols[k + 1]
            else:
                used.add(free)
                cols[k] = LB_COLOURS[free]
        out.append(cols)
    return out


def export_colours(layers):
    """stroke colour per layer for the SVG another program opens: LightBurn sorts an SVG into
    layers by colour, so each layer gets the colour of its own LightBurn layer (see lb_slots)."""
    return [LB_COLOURS[s] if s is not None and s < len(LB_COLOURS) else L["color"]
            for L, s in zip(layers, lb_slots(layers))]


def svg_text(W, H, layers, pen_mm, fit=None, whole=False):
    """whole = the file another program opens: a laser line stays one path, in hatchlab's order, cut
    only where the beam is off, and every layer has a colour of its own. Without it (the preview)
    laser lines are cut up by burn strength and drawn as opacity, which arrives in LightBurn as
    thousands of fragments in a scattered order, and layers keep the colours they were given."""
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}mm" height="{H}mm" '
           f'viewBox="0 0 {W} {H}">']
    fit_of = {id(L): k for k, L in enumerate(layers)}
    bcols = {}
    if whole:
        bcols = {k: c for k, c in enumerate(band_colours(layers)) if c}
        layers = [dict(L, color=c) for L, c in zip(layers, export_colours(layers))]
        fit_of = {id(L): k for k, L in enumerate(layers)}
    for L in layers:
        if L.get("power") is not None and whole and fit_of[id(L)] in bcols:      # one group, and colour, per power
            levels, which = _bands(L)
            for b, col in enumerate(bcols[fit_of[id(L)]]):
                out.append(f'<g id="{L["name"]} {100 * levels[b]:.3g}%" fill="none" stroke="{col}" stroke-width="{pen_mm}" '
                           f'stroke-linecap="butt" stroke-linejoin="round">')
                out += ['<path d="M' + " L".join(f"{x:.2f} {y:.2f}" for x, y in s) + '"/>'
                        for s, w in zip(L["strokes"], which) if w == b and len(s) >= 2]
                out.append("</g>")
            continue
        if L.get("power") is not None and whole:
            out.append(f'<g id="{L["name"]}" fill="none" stroke="{L["color"]}" stroke-width="{pen_mm}" '
                       f'stroke-linecap="butt" stroke-linejoin="round">')
            out += ['<path d="M' + " L".join(f"{x:.2f} {y:.2f}" for x, y in s) + '"/>' for s in _lb_runs(L)]
            out.append("</g>")
            continue
        if L.get("power") is not None:
            out += _svg_laser(L, pen_mm)
            continue
        out.append(f'<g id="{L["name"]}" data-li="{L.get("li", "")}" fill="none" stroke="{L["color"]}" '
                   f'stroke-width="{pen_width(pen_mm, L.get("pen_z", 0)):.3g}" stroke-linecap="round" stroke-linejoin="round">')
        strokes = fit[fit_of[id(L)]] if fit else [(s, None) for s in L["strokes"]]
        for s, seg in strokes:
            if seg is None:
                d = "M" + " L".join(f"{x:.2f} {y:.2f}" for x, y in s)
            else:
                d = arcs.svg_d(s, seg)
            out.append(f'<path d="{d}"/>')
        out.append("</g>")
    out.append("</svg>")
    return "\n".join(out)


def _energy(L):
    """per segment burn strength for the preview: power / feed (slower = darker), 0..1 of
    the layer's strongest"""
    e = L["power"] if L.get("feed") is None else [p / np.maximum(f, 1) for p, f in zip(L["power"], L["feed"])]
    m = max((float(x.max()) for x in e if len(x)), default=0.0) or 1.0
    return [x / m for x in e]


def _svg_laser(L, line_mm, bins=16):
    """burn strength shown as opacity (power, and speed when it varies); segments with the
    laser off are left out"""
    pmax = 1.0
    paths = [[] for _ in range(bins)]
    for s, p in zip(L["strokes"], _energy(L)):
        b = np.where(p > 0, np.minimum(bins - 1, (p / pmax * bins).astype(int)), -1)
        i = 0
        while i < len(b):
            if b[i] < 0:
                i += 1
                continue
            j = i
            while j + 1 < len(b) and b[j + 1] == b[i]:
                j += 1
            pts = s[i:j + 2]
            paths[b[i]].append("M" + " L".join(f"{x:.2f} {y:.2f}" for x, y in pts))
            i = j + 1
    out = [f'<g id="{L["name"]}" fill="none" stroke="{L["color"]}" stroke-width="{line_mm}" '
           f'stroke-linecap="butt" stroke-linejoin="round">']
    for n, d in enumerate(paths):
        if d:
            out.append(f'<path stroke-opacity="{(n + 1) / bins:.3f}" d="{" ".join(d)}"/>')
    out.append("</g>")
    return out


def bounds(layers):
    """(x0, y0, x1, y1) of everything drawn, page mm (y down); None when nothing is drawn.
    A laser stroke counts only where the beam is on."""
    lo, hi = None, None
    for L in layers:
        pw = L.get("power")
        for i, s in enumerate(L["strokes"]):
            s = np.asarray(s, dtype=float)
            if len(s) < 2:
                continue
            if pw is not None:
                on = np.asarray(pw[i]) > 0
                keep = np.zeros(len(s), bool)
                keep[:-1] |= on
                keep[1:] |= on
                s = s[keep]
                if not len(s):
                    continue
            a, b = s.min(axis=0), s.max(axis=0)
            lo = a if lo is None else np.minimum(lo, a)
            hi = b if hi is None else np.maximum(hi, b)
    if lo is None:
        return None
    return float(lo[0]), float(lo[1]), float(hi[0]), float(hi[1])


LB_FRAME = 29            # LightBurn layer the page frame goes on: its output is off, so it is never drawn or burnt


def _lb_runs(L, jumps=False):
    """the layer's strokes as LightBurn takes them, in hatchlab's order: a pen stroke whole,
    a laser stroke cut only where the beam is off. With jumps, a laser stroke is also cut
    where a low-power jump starts and ends, and each run comes as (points, is a jump)."""
    pw = L.get("power")
    jm = L.get("jump") if jumps else None
    for i, s in enumerate(L["strokes"]):
        s = np.asarray(s, dtype=float)
        if len(s) < 2:
            continue
        if pw is None:
            yield (s, False) if jumps else s
            continue
        on = np.asarray(pw[i]) > 0
        jmp = np.asarray(jm[i], dtype=bool) if jm is not None else np.zeros(len(on), dtype=bool)
        j, n = 0, len(on)
        while j < n:
            if not on[j]:
                j += 1
                continue
            k = j
            while k + 1 < n and on[k + 1] and jmp[k + 1] == jmp[j]:
                k += 1
            yield (s[j:k + 2], bool(jmp[j])) if jumps else s[j:k + 2]
            j = k + 1


def lbrn_text(W, H, layers, origin=(0, 0), title=""):
    """a LightBurn project (.lbrn2) of the drawing at its true size, the page's front-left
    corner at `origin` in LightBurn's workspace (mm, Y up).

    What an SVG loses on the way in is kept here: every stroke is one LightBurn path, in the
    order hatchlab planned them, and the project's own optimisation settings are set to cut in
    that order. A rectangle the size of the page comes along on a layer with its output off,
    so the whole thing selects and moves as the page and measures W x H.

    One LightBurn layer per hatchlab layer (lb_slots), with the layer's speed, even when two
    layers have the same colour. A pen layer gets the power that
    pen_proxy reads as its pen height (and its changer pen); a laser layer gets its strongest
    power: LightBurn gives a layer one power, so a power ramp is only in the G-code. A layer
    whose strokes each have one power (characters, see _bands) is the exception: it gets a
    LightBurn layer for every power, the weaker ones on layers nothing else uses. The
    low-power jumps of a continuous laser line go on a layer of their own ("<name> jumps")
    with their power, so LightBurn burns them fainter too."""
    ox, oy = float(origin[0]), float(origin[1])
    esc = lambda s: str(s).replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;")
    slots, cuts, shapes, jumps_note, bands_note = {}, [], [], False, 0
    own = lb_slots(layers)
    used = {s for s in own if s is not None}
    path = lambda s, slot: (f'            <Shape Type="Path" CutIndex="{slot}">\n                <XForm>1 0 0 1 0 0</XForm>\n'
                            f'                <VertList>{"".join(f"V{ox + x:.3f} {oy + H - y:.3f}c0x1c1x1" for x, y in s)}</VertList>\n'
                            f'                <PrimList>{"".join(f"L{i} {i + 1}" for i in range(len(s) - 1))}</PrimList>\n            </Shape>\n')
    for li, (L, want) in enumerate(zip(layers, own)):
        if want is None:
            continue
        bd = _bands(L)
        if want not in slots.values():
            slots[li] = want
            try:
                speed = float(L.get("speed")) / 60.0
            except (TypeError, ValueError):
                speed = 2000 / 60.0
            if L.get("power") is not None:
                power = 100.0 * max((float(np.max(p)) for p in L["power"] if len(p)), default=1.0)
            else:                                   # pen_proxy: 100 % = calibrated pen down, 0 % = up (35 deg, 1.8 deg / mm)
                power = max(0.0, min(100.0, (35 - 1.8 * float(L.get("pen_z", 0) or 0)) / 35 * 100))
                if L.get("pen"):                    # pen_changer reads the digit after the point as the pen
                    power = min(90, int(power)) + int(L["pen"]) / 10.0
            passes = max(1, int(L.get("passes", 1) or 1))
            cuts.append(f'    <CutSetting type="Cut">\n        <index Value="{want}"/>\n        <name Value="{esc(L["name"])}{f" {power:.3g}%" if bd else ""}"/>\n'
                        f'        <minPower Value="{power:.4g}"/>\n        <maxPower Value="{power:.4g}"/>\n        <maxPower2 Value="20"/>\n'
                        f'        <speed Value="{speed:.4g}"/>\n'
                        + (f'        <numPasses Value="{passes}"/>\n' if passes > 1 else "")
                        + f'        <priority Value="{len(cuts)}"/>\n    </CutSetting>\n')
        else:                                           # out of LightBurn layers: shares an earlier layer's
            slots[li] = want
        if bd:                                          # one power per stroke: a LightBurn layer for every power
            levels, which = bd
            try:
                speed = float(L.get("speed")) / 60.0
            except (TypeError, ValueError):
                speed = 2000 / 60.0
            passes = max(1, int(L.get("passes", 1) or 1))
            bslot = {len(levels) - 1: slots[li]}        # the strongest is on the layer's own
            for b in range(len(levels) - 2, -1, -1):
                free = next((i for i in range(LB_FRAME) if i not in used), None)
                if free is None:                        # none left: with the next stronger one
                    bslot[b] = bslot[b + 1]
                    continue
                used.add(free)
                bslot[b] = free
                cuts.append(f'    <CutSetting type="Cut">\n        <index Value="{free}"/>\n        <name Value="{esc(L["name"])} {100 * levels[b]:.3g}%"/>\n'
                            f'        <minPower Value="{100 * levels[b]:.4g}"/>\n        <maxPower Value="{100 * levels[b]:.4g}"/>\n        <maxPower2 Value="20"/>\n'
                            f'        <speed Value="{speed:.4g}"/>\n'
                            + (f'        <numPasses Value="{passes}"/>\n' if passes > 1 else "")
                            + f'        <priority Value="{len(cuts)}"/>\n    </CutSetting>\n')
            bands_note = max(bands_note, len(set(bslot.values())))
            shapes += [path(s, bslot[w]) for s, w in zip(L["strokes"], which) if w >= 0 and len(s) >= 2]
            continue
        runs = list(_lb_runs(L, jumps=True))
        free = next((i for i in range(LB_FRAME) if i not in used), None)
        if any(j for _, j in runs) and free is None:    # no LightBurn layer left for them: with their line
            slots[(li, "jumps")] = slots[li]
        elif any(j for _, j in runs):                   # the jumps: same speed, their own power
            want = free
            used.add(want)
            slots[(li, "jumps")] = want
            jumps_note = True
            # LightBurn burns the whole line layer at one power, so the jumps get their share of that
            jpow = 100.0 * max((float(np.max(p)) for p in L["power"] if len(p)), default=1.0) * float(L.get("jump_scale") or 0.1)
            try:
                jspeed = float(L.get("speed")) / 60.0
            except (TypeError, ValueError):
                jspeed = 2000 / 60.0
            jpass = max(1, int(L.get("passes", 1) or 1))
            cuts.append(f'    <CutSetting type="Cut">\n        <index Value="{want}"/>\n        <name Value="{esc(L["name"])} jumps"/>\n'
                        f'        <minPower Value="{jpow:.4g}"/>\n        <maxPower Value="{jpow:.4g}"/>\n        <maxPower2 Value="20"/>\n'
                        f'        <speed Value="{jspeed:.4g}"/>\n'
                        + (f'        <numPasses Value="{jpass}"/>\n' if jpass > 1 else "")
                        + f'        <priority Value="{len(cuts)}"/>\n    </CutSetting>\n')
        for s, is_jump in runs:
            shapes.append(path(s, slots[(li, "jumps")] if is_jump else slots[li]))
    b = bounds(layers)
    drawn = f"drawing {b[2] - b[0]:.1f} x {b[3] - b[1]:.1f} mm, " if b else ""
    note = f"hatchlab{' ' + title if title else ''}: page {W:g} x {H:g} mm, {drawn}page front-left corner at X{ox:g} Y{oy:g}. " \
           f"The page frame is on layer {LB_FRAME:02d} with its output off. Strokes are in hatchlab's order." \
           + (" The jumps of the continuous line are on their own layer at their lower power." if jumps_note else "") \
           + (f" The characters' tone steps are on {bands_note} layers, one power each." if bands_note else "")
    frame = (f'    <CutSetting type="Cut">\n        <index Value="{LB_FRAME}"/>\n        <name Value="Page {W:g} x {H:g}"/>\n'
             f'        <maxPower Value="0"/>\n        <maxPower2 Value="0"/>\n        <speed Value="100"/>\n'
             f'        <priority Value="{len(cuts)}"/>\n        <doOutput Value="0"/>\n    </CutSetting>\n')
    opt = [("ByLayer", 0), ("ByGroup", -1), ("ByPriority", -1), ("WhichDirection", 0), ("InnerToOuter", 0), ("ByDirection", 0),
           ("ReduceTravel", 0), ("HideBacklash", 0), ("ReduceDirChanges", 0), ("ChooseCorners", 0), ("AllowReverse", 0),
           ("RemoveOverlaps", 0), ("OptimalEntryPoint", 0), ("OverlapDist", 0.025)]
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<LightBurnProject AppVersion="1.7.03" FormatVersion="1" MaterialHeight="0" MirrorX="False" MirrorY="False">\n'
            "    <UIPrefs>\n" + "".join(f'        <Optimize_{k} Value="{v}"/>\n' for k, v in opt) + "    </UIPrefs>\n"
            + "".join(cuts) + frame
            + '    <Shape Type="Group">\n        <XForm>1 0 0 1 0 0</XForm>\n        <Children>\n'
            + f'            <Shape Type="Rect" CutIndex="{LB_FRAME}" W="{W:g}" H="{H:g}" Cr="0">\n'
              f'                <XForm>1 0 0 1 {ox + W / 2:.3f} {oy + H / 2:.3f}</XForm>\n            </Shape>\n'
            + "".join(shapes)
            + "        </Children>\n    </Shape>\n"
            + f'    <Notes ShowOnLoad="0" Notes="{esc(note)}"/>\n</LightBurnProject>\n')


def write_lbrn(path, W, H, layers, origin=(0, 0), title=""):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(lbrn_text(W, H, layers, origin, title))


def write_png(path, W, H, layers, pen_mm, px_per_mm=6, ink=True):
    ss = 2
    k = px_per_mm * ss
    im = Image.new("RGB", (int(W * k), int(H * k)), "white")
    dr = ImageDraw.Draw(im)
    w = max(1, int(round(pen_mm * k)))
    for L in layers:
        col = "#1a1a1a" if ink else L["color"]
        if L.get("power") is not None:                # laser: grey level = power
            pmax = 1.0
            for s, p in zip(L["strokes"], _energy(L)):
                for a, b, pw in zip(s[:-1], s[1:], p):
                    if pw > 0:
                        g = int(255 * (1 - pw / pmax))
                        dr.line([(a[0] * k, a[1] * k), (b[0] * k, b[1] * k)], fill=(g, g, g), width=w)
            continue
        wz = max(1, int(round(pen_width(pen_mm, L.get("pen_z", 0)) * k)))
        for s in L["strokes"]:
            dr.line([(x * k, y * k) for x, y in s], fill=col, width=wz, joint="curve")
    im = im.resize((int(W * px_per_mm), int(H * px_per_mm)), Image.LANCZOS)
    im.save(path)


def underlay_tone(recipe, F, base_dir, px_per_mm):
    """the page's tone as a raster (0 white .. 1 black) to put under a bitmap's lines, or None.
    A picture is read again at the bitmap's own resolution, so it is as sharp as the lines;
    any other tone (formula, noise, 3MF) is the field as it was rendered."""
    W, H = recipe["size_mm"]
    spec = (recipe.get("fields") or {}).get("tone")
    if isinstance(spec, dict) and "image" in spec and "dist" not in spec and "implicit" not in spec:
        try:
            res = max(1.0 / px_per_mm, math.sqrt(W * H / 24e6))           # 24 megapixels at most
            return FieldSet(Grid(W, H, res), {"tone": spec}, base_dir).scalars["tone"].raster()
        except Exception:
            pass
    t = F.scalars.get("tone") if F is not None else None
    return None if t is None or t.const is not None else t.raster()


def bitmap(W, H, layers, pen_mm, width_px=2000, underlay=None, strength=0.3, colours=False, transparent=False):
    """the drawing as a picture (a PIL image) `width_px` wide, lines at their real width.
    underlay    a tone raster (see underlay_tone) shown under the lines at `strength` (0..1)
    colours     lines in their layer colours instead of ink black
    transparent no background at all (and so no underlay): an RGBA picture
    A laser layer's lines are shaded by burn strength, the strongest as dark as a pen line."""
    pw = int(max(16, round(width_px)))
    ph = int(max(1, round(pw * H / W)))
    ss = 2 if max(pw, ph) <= 5000 else 1                  # drawn larger and scaled down: smooth edges
    k = pw * ss / W
    size = (pw * ss, ph * ss)
    if transparent:
        im = Image.new("RGBA", size, (255, 255, 255, 0))
    else:
        im = Image.new("RGB", size, "white")
        if underlay is not None and strength > 0:
            a = np.clip(np.asarray(underlay, dtype=float), 0, 1) * min(1.0, float(strength))
            im = Image.fromarray((255 * (1 - a)).astype(np.uint8)).resize(size, Image.BICUBIC).convert("RGB")
    for L in layers:
        m = Image.new("L", size, 0)                       # where this layer's ink is, and how strong
        dr = ImageDraw.Draw(m)
        if L.get("power") is not None:
            w = max(1, int(round(pen_mm * k)))
            for s, p in zip(L["strokes"], _energy(L)):
                q = np.round(np.clip(p, 0, 1) * 255).astype(int)
                i, n = 0, len(q)
                while i < n:                              # runs of one strength, each drawn as one line
                    j = i
                    while j + 1 < n and q[j + 1] == q[i]:
                        j += 1
                    if q[i] > 0:
                        dr.line([(x * k, y * k) for x, y in s[i:j + 2]], fill=int(q[i]), width=w, joint="curve")
                    i = j + 1
        else:
            w = max(1, int(round(pen_width(pen_mm, L.get("pen_z", 0)) * k)))
            for s in L["strokes"]:
                if len(s) >= 2:
                    dr.line([(x * k, y * k) for x, y in s], fill=255, width=w, joint="curve")
        ink = Image.new("RGB", size, L["color"] if colours else "#1a1a1a")
        if transparent:
            ink.putalpha(m)
            im = Image.alpha_composite(im, ink)
        else:
            im.paste(ink, mask=m)
    return im.resize((pw, ph), Image.LANCZOS) if ss > 1 else im


def write_bitmap(path, W, H, layers, pen_mm, **kw):
    """bitmap() saved as a PNG, or a JPEG when the name ends in .jpg; the file carries the
    resolution that makes it the page's real size. Returns (width, height) in pixels."""
    im = bitmap(W, H, layers, pen_mm, **kw)
    dpi = im.size[0] / W * 25.4
    if os.path.splitext(path)[1].lower() in (".jpg", ".jpeg"):
        if im.mode == "RGBA":                             # JPEG has no transparency: on white
            bg = Image.new("RGB", im.size, "white")
            bg.paste(im, mask=im.getchannel("A"))
            im = bg
        im.save(path, quality=93, dpi=(dpi, dpi))
    else:
        im.save(path, dpi=(dpi, dpi))
    return im.size


def write_tone_png(path, F, name="tone"):
    if name in F.scalars:
        a = np.clip(F.scalars[name].raster(), 0, 1)
        Image.fromarray((255 * (1 - a)).astype(np.uint8)).save(path)


ANCHORS = {"c": (0.5, 0.5), "bl": (0, 0), "tl": (0, 1), "tr": (1, 1), "br": (1, 0)}


def _relative(lines, W, H, anchor):
    """absolute job G-code -> G91 moves starting from wherever the head is, which becomes the
    job's `anchor` point (c / bl / tl / tr / br). Deltas come from the already-rounded absolute
    numbers (in um), so nothing drifts over a long file. Nothing is left set on the machine."""
    fx, fy = ANCHORS.get(anchor, ANCHORS["c"])
    cx, cy = int(round(fx * W * 1000)), int(round(fy * H * 1000))
    num = re.compile(r"([XY])(-?\d+\.?\d*)")
    znum = re.compile(r"\s*Z(-?\d+\.?\d*)")
    cz = 0                                       # pen height (um); the proxy reads G91 Z as relative
    out = []
    for ln in lines:
        if ln == "G21 G90":
            out += ["G21 G91", f"; relative: the head's position at the start = job {anchor} point"]
            continue
        code = ln.split(";")[0]
        if not re.match(r"G[0-3]\b", code) or not num.search(code):
            out.append(ln)
            continue
        vals = {k: int(round(float(v) * 1000)) for k, v in num.findall(code)}
        nx, ny = vals.get("X", cx), vals.get("Y", cy)
        dx, dy = nx - cx, ny - cy
        cx, cy = nx, ny
        zw = ""
        zm = znum.search(code)
        if zm:
            nz = int(round(float(zm.group(1)) * 1000))
            zw, cz = f" Z{(nz - cz) / 1000:.2f}", nz
            code = znum.sub("", code)
        rest = num.sub("", code).split()
        head, tail = rest[0], " ".join(rest[1:])
        out.append(f"{head} X{dx / 1000:.3f} Y{dy / 1000:.3f}{zw}" + (f" {tail}" if tail else ""))
    return out


def _finish(g, path, job, W, H, home):
    """job origin: 'machine' = absolute from origin_mm; 'current' = from the head position"""
    job = job or {}
    if job.get("start") == "current":
        anchor = job.get("anchor", "c")
        fx, fy = ANCHORS.get(anchor, ANCHORS["c"])
        zw = " Z0.00" if " Z0.00" in g[-2] else ""                 # keep the pen-height reset
        g = g[:-2] + [f"G0 X{fx * W:.3f} Y{fy * H:.3f}{zw}", "M2"]   # end back at the start point
        g = _relative(g, W, H, anchor)
        g.insert(len(g) - 1, "G90")
    with open(path, "w") as f:
        f.write("\n".join(g) + "\n")


def write_gcode(path, H, layers, origin=(0, 0), travel=6000, pen_s=1, fit=None, laser=None, job=None, W=None):
    """machine Y is up, so Y is flipped and arc directions swap: +angle in the drawing
    (cross > 0) becomes clockwise on the machine = G2.
    Pen files use S1 for pen down: the proxy only needs S > 0, and if the file ever reached
    the laser directly it would be 0.1 % power, not a burn.
    job = {"start": "machine" | "current", "anchor": "c" | "bl" | "tl" | "tr" | "br"}"""
    if W is None:
        W = max((float(np.max(s[:, 0])) for L in layers for s in L["strokes"] if len(s)), default=0.0)
    rel = (job or {}).get("start") == "current"
    if rel:
        origin = (0, 0)
    if laser is not None or any(L.get("power") is not None for L in layers):
        return write_laser_gcode(path, H, layers, origin, travel, laser or {}, job, W)
    ox, oy = origin
    g = ["; hatchlab PEN file - run through pen_proxy.py (S>0 on G1/G2/G3 = pen down)",
         "; S1 = pen down: practically no power if it ever reaches the laser", "G21 G90", "M4 S0"]
    if any(L.get("pen_z", 0) for L in layers):
        g.insert(2, "; Z = pen height per layer (mm from the calibrated pen down); pen_proxy takes it, GRBL never sees it")
    if any(L.get("pen") for L in layers):
        g.insert(2, "; T1 / T2 / T3 = pen for the layer: pen_changer.py fetches it from the rack (pen_proxy and GRBL ignore T)")
    z_now, pen_now = 0.0, 0
    for k, L in enumerate(layers):
        z = round(float(L.get("pen_z", 0) or 0), 2)
        pen = int(L.get("pen", 0) or 0)
        g.append(f"; layer {L['name']}" + (f" - pen {pen}" if pen else "") + (f" - pen height {z:+g} mm" if z else ""))
        if pen and pen != pen_now and L["strokes"]:
            g.append(f"T{pen}")
            pen_now = pen
        strokes = fit[k] if fit else [(s, None) for s in L["strokes"]]
        for s, seg in strokes:
            x, y = s[0]
            zw = ""
            if z != z_now:                       # on the travel line: the pen is up
                zw, z_now = f" Z{z:.2f}", z
            g.append(f"G0 X{ox + x:.3f} Y{oy + H - y:.3f}{zw} S0")
            if seg is None:
                seg = [("L", tuple(p)) for p in s[1:]]
            cx0, cy0 = x, y
            first = f" S{pen_s} F{L['speed']}"
            for sg in seg:
                ex, ey = sg[1]
                if sg[0] == "L":
                    g.append(f"G1 X{ox + ex:.3f} Y{oy + H - ey:.3f}{first}")
                else:
                    _, _, (ccx, ccy), r, cross, sweep = sg
                    code = "G2" if cross > 0 else "G3"
                    g.append(f"{code} X{ox + ex:.3f} Y{oy + H - ey:.3f} I{ccx - cx0:.3f} J{cy0 - ccy:.3f}{first}")
                first = ""
                cx0, cy0 = ex, ey
    # back to the calibrated pen down, so the next job (LightBurn's own too) isn't left at this height
    g += ["M5 S0", f"G0 X{ox:.2f} Y{oy:.2f}" + (" Z0.00" if z_now else ""), "M2"]
    _finish(g, path, job, W, H, origin)


def write_laser_gcode(path, H, layers, origin=(0, 0), travel=6000, cfg=None, job=None, W=0.0):
    """laser file: power per segment (S only when it changes), feed per segment when the
    speed varies (F only when it changes), beam off = G0"""
    cfg = cfg or {}
    smax = float(cfg.get("s_max", 1000))
    mode = "M3" if str(cfg.get("mode", "M4")).upper() == "M3" else "M4"
    ox, oy = origin
    g = ["; hatchlab LASER file - THIS FIRES THE LASER",
         "; run it on the laser's own LightBurn device (not Plotting Demise / pen_proxy, which blanks it)",
         f"; S max {smax:g} (must match GRBL $30), {mode} {'dynamic' if mode == 'M4' else 'constant'} power",
         "G21 G90", f"{mode} S0"]
    if cfg.get("air"):
        g.append("M8")
    X = lambda x: f"{ox + x:.3f}"
    Y = lambda y: f"{oy + H - y:.3f}"
    for L in layers:
        powers = L.get("power")
        if powers is None:
            powers = [np.ones(len(s) - 1) for s in L["strokes"]]
        feeds = L.get("feed")
        for n in range(max(1, int(L.get("passes", 1)))):
            g.append(f"; layer {L['name']}" + (f" pass {n + 1}" if L.get("passes", 1) > 1 else ""))
            for i, (s, p) in enumerate(zip(L["strokes"], powers)):
                fs = feeds[i] if feeds is not None else None
                g.append(f"G0 X{X(s[0][0])} Y{Y(s[0][1])} S0")
                last_s, last_f = 0, None
                for m, ((x, y), pw) in enumerate(zip(s[1:], p)):
                    sv = int(round(pw * smax))
                    if sv <= 0:
                        g.append(f"G0 X{X(x)} Y{Y(y)}")
                        last_s = 0
                        continue
                    w = f"G1 X{X(x)} Y{Y(y)}"
                    if sv != last_s:
                        w += f" S{sv}"
                        last_s = sv
                    fv = int(round(fs[m])) if fs is not None else int(round(float(L["speed"])))
                    if fv != last_f:
                        w += f" F{fv}"
                        last_f = fv
                    g.append(w)
    g += ["M5 S0"] + (["M9"] if cfg.get("air") else []) + [f"G0 X{ox:.2f} Y{oy:.2f}", "M2"]
    _finish(g, path, job, W, H, origin)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("recipe")
    ap.add_argument("--image", help="replace the 'tone' field's image")
    ap.add_argument("--size", nargs=2, type=float, metavar=("W", "H"), help="drawing size mm")
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "out"))
    ap.add_argument("--name", help="output name (default: recipe name)")
    ap.add_argument("--colour-preview", action="store_true", help="preview in layer colours")
    a = ap.parse_args()

    base_dir = os.path.dirname(os.path.abspath(a.recipe))
    with open(a.recipe) as f:
        recipe = json.load(f)
    if a.size:
        recipe["size_mm"] = a.size
    if a.image:
        spec = recipe.setdefault("fields", {}).setdefault("tone", {})
        if isinstance(spec, dict):
            spec["image"] = os.path.abspath(a.image)
        else:
            recipe["fields"]["tone"] = {"image": os.path.abspath(a.image)}
    name = a.name or recipe.get("name", os.path.splitext(os.path.basename(a.recipe))[0])
    os.makedirs(a.out, exist_ok=True)

    grid, F, layers = run(recipe, base_dir, a.out)
    W, H = recipe["size_mm"]
    pen = recipe.get("pen_mm", 0.4)
    base = os.path.join(a.out, name)
    fit = fitted(layers, float(recipe.get("arc_tol", 0) or 0)) if recipe.get("arc_tol") else None
    write_svg(base + ".svg", W, H, layers, pen, fit)
    write_png(base + "_preview.png", W, H, layers, pen, ink=not a.colour_preview)
    write_tone_png(base + "_tone.png", F)
    if recipe.get("gcode"):
        write_gcode(base + ".gcode", H, layers, recipe["gcode"].get("origin_mm", (0, 0)),
                    recipe.get("travel_speed", 6000), fit=fit,
                    laser=recipe.get("laser", {}) if recipe.get("machine") == "laser" else None,
                    job=recipe["gcode"], W=W)
    tot = {"strokes": sum(L["stats"]["strokes"] for L in layers),
           "draw_m": round(sum(L["stats"]["draw_m"] for L in layers), 2),
           "minutes": round(sum(L["stats"]["minutes"] for L in layers), 1)}
    with open(base + "_stats.json", "w") as f:
        json.dump({"layers": {L["name"]: L["stats"] for L in layers}, "total": tot}, f, indent=1)
    print(f"TOTAL {tot['strokes']} strokes, {tot['draw_m']} m of lines, ~{tot['minutes']} min")
    print("wrote", base + ".svg")


if __name__ == "__main__":
    main()
