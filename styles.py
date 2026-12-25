"""The styles. Every numeric parameter accepts a field spec (see fields.py) unless noted.

crosshatch  classic engraving tone: tone levels each add a hatch layer at a new angle
    tone       darkness field (default "tone")
    levels     [{"above": 0.15, "angle": 45}, {"above": 0.4, "angle": -45}, ...]
               angle is added to `angle` (so a flow field + offsets works too)
    angle      base direction: degrees, field or flow (default 0)
    sep        line spacing mm (default 0.8)

spacing     one family of lines whose spacing follows tone
    tone, angle
    sep_min, sep_max   spacing in the darkest / lightest drawn areas (mm)
    gamma      tone response (default 1)
    cutoff     tone below this is left blank (default 0.06)
    sep        overrides the tone mapping with your own spacing field

flow        like spacing, but the direction follows the image's contours by default
    angle      default {"flow": tone, "blur": 3, "mode": "contour"}
    flow_from  field the contours are taken from (default: tone)

wave        engraving-style parallel lines that wiggle more where it is darker
    tone, angle, sep (default 1.2)
    amp        amplitude: how far the line swings to each side, mm, at full tone
               (default 0.45*sep); field allowed
    wave_pitch mm from one wave to the next along the line; field allowed.
               (`freq`, waves per mm, is the older way to say the same thing: pitch = 1/freq.
               Default freq 0.6. wave_pitch wins when both are given.)
    waveform   "sine" (default) | "triangle" | "sawtooth" | "square"
    pulse_width  square only: the share of each wave spent on the high side, 0.05..0.95
               (default 0.5); field allowed, e.g. "tone" for pulse width modulation
    gamma      tone -> amplitude response (default 1)
    cutoff     break the line where tone is below this (default: never)

outline     contour lines on their own layer (numbers only, no fields)
    mode       "levels": outlines where tone crosses each value in `levels`
               "edges":  sketch lines wherever local contrast is strong enough
    levels     [0.5] tone values for "levels" mode (0 white .. 1 black)
    contrast, brightness, gamma   reshape the tone for this layer only
    blur       mm, smooths the tone before tracing (default 0.5)
    detail     mm, edge scale for "edges" mode (default 1.0; bigger = only big forms)
    strength   0..1, how strong an edge must be to draw (default 0.15)
    weight     line weight: what makes a line heavy. Leave out for one plain pen line. One of
               "tone"   heavier where the picture is darker around the line
               "outer"  the outside edge of the object heavy, the lines inside it light
                        (a technical drawing's line weights)
               "nib"    heavy across one direction, thin along it, like a broad pen nib
               "even"   every line heavy (use with taper for brush strokes)
    width      mm, the heaviest line, edge to edge (default 1.2). The lightest is one pen line.
    draw_as    "solid" (default): close parallel passes that fill the width; or "wave": the
               line swings side to side (then wave_pitch, default 0.5, waveform, pulse_width)
    taper      mm: every open line thins to a point over this far at each end (default 0)
    weight_gamma  tone: darkness -> weight response (default 1)
    weight_blur   tone: the darkness is the tone averaged this far around the line (mm, default 2)
    weight_from   tone: another field to take the darkness from
    inner      outer: weight of the inside lines, 0..1 of the heaviest (default 0 = one pen line)
    outer_above   outer: the object is whatever is darker than this (default: the lowest level,
               or 0.1 in edges mode); holes in it count as inside
    outer_reach   outer: mm from the object's edge that still counts as the edge (default 1)
    nib_angle  nib: the direction the nib's edge lies along, degrees (default 45)

intaglio    engraving lines that swell in the darks and taper to hairlines in the lights;
            each line is a ribbon of close passes, joined so a ribbon is one pen-down stroke
    follow     "angle" (use `angle`), "contour" (along the image's forms) or "gradient"
    angle      degrees or field, when follow = angle (default 0)
    flow_blur  mm, for contour/gradient (default 3)
    sep        spacing between engraved lines, mm (default 1.4); field allowed
    w_min      thinnest line mm (default 0 = one pen width)
    w_max      thickest line mm (default 0.8*sep)
    gamma      tone -> width response (default 1)
    cutoff     tone below this: no line (default 0.05)
    cross_above   tone above this gets a second family of lines (default off)
    cross_angle   angle of that family relative to the first (default 60)

hilbert     one continuous space-filling line; finer where darker (adaptive quadtree)
    sep_min, sep_max   finest / coarsest cell size, mm (default 0.6 / 6); steps of x2
    gamma      tone response (default 1)
    cutoff     break the line where tone is below this (default 0 = never lift)

reaction    Gray-Scott reaction-diffusion pattern, steered by tone
    light, dark   pattern names for light / dark areas: spots, mazes, coral, worms,
                  fingerprint, holes, mitosis (default "spots" / "mazes")
    feature    mm, rough pattern feature size (default 5)
    iterations simulation steps (default 6000)
    seed       random seed (default 1)
    level      0..1, contour level of the pattern (default 0.25)
    render     "contours", "hatch" or "both" (default "contours")
    sep, angle hatch spacing / angle inside the pattern (default 0.7 / 45)

voronoi     Voronoi stipples or cells
    render     "tsp" (one line through every point), "dots", "circles" (rings sized by tone),
               "cells" (the walls between cells), "holes" (every cell inset: a web of double lines)
    place      where the points start: "tone" (weighted stippling, default), "random", "hex",
               "radial" (cells grow from the centre), "rings", "spiral" (sunflower), "noise" (a hex
               lattice swirled by noise: swirl, noise_scale)
    dots       number of points (default 3000)
    iterations relaxation passes (default 30 for place "tone", else 0 = keep the pattern)
    gradient   0..1 how far relaxation pulls density towards the dark tone (place other than tone)
    jitter     0..1 random offset of the pattern; cx, cy centre as % of the page
    stretch, stretch_angle   cells this many times longer along the angle (default 1, 0)
    veins      a field with dark lines: cell walls follow them (vein_step mm, vein_bold extra passes)
    holes: web (mm between holes), web_dark (web where the tone is dark; default = web),
           round (corner radius mm), fill (true packs each hole with rings fill_gap apart)
    gamma, cutoff (cells whose centre is lighter are left out), seed
    render     "dots" (tiny pen circle each, one lift each), "circles" (ring sized by tone)
               or "tsp" (one continuous line through all stipples)
    r_min, r_max   circle radius mm in light / dark (circles; default 0.15 / 0.9)

stochastic  random marks whose density follows tone
    mode       "scribble": one wandering line that keeps returning to dark areas
               "dashes":   scattered short strokes
    sep        line spacing that full black should look like, mm (default 0.8)
    loop       scribble loop size, 0 = smooth meander, 1+ = big cursive loops (default 0.6)
    hop        scribble lifts the pen for hops longer than this (and 3x local spacing), mm
               (default 8; 0 = never lift)
    dash_len   mm (dashes, default 2.5); angle (dashes; omit for random)
    gamma, cutoff, seed

flowfield   generative flow field: lines follow a noise-driven direction field
    scale      noise feature size mm (default 35); octaves (default 2); seed
    swirl      how many half-turns the direction sweeps across the noise range (default 1.5)
    angle      base angle deg (default 0); give a field spec instead to replace the noise
    mode       "even": evenly spaced streamlines, spacing from tone (sep_min / sep_max)
               "particles": `count` lines of `length` mm seeded where it is dark
    length     mm, max line length (default 0 = unlimited in even, 25 in particles)
    count      particles (default 1500); overlap: true lets particle lines cross
    gamma, cutoff

truchet     Truchet tiles
    motif      "arcs" (quarter circles, Smith tiles) or "diagonal" (10PRINT)
    tile       tile size mm (default 6)
    by         "lines": tone sets concentric lines per tile (1..lines_max)
               "size":  tone subdivides tiles down to tile_min, `lines` per tile
    lines_max (default 5), lines (default 2), tile_min (default 1.5), gamma, cutoff, seed

spiral      one Archimedean spiral (or concentric rings) from a centre point
    shape      "spiral" (one continuous line) or "rings" (concentric circles)
    mode       "wave": the line wiggles across itself more where darker
               "plain": the line just breaks where tone is below `cutoff`
    pitch      mm between turns (default 1.2)
    amp        amplitude mm (default 0.45*pitch)
    wave_pitch mm from one wave to the next (or the older `freq`, waves per mm, default 0.8)
    waveform, pulse_width   as in the wave style; pulse_width may be a field
    cx, cy     centre as % of the page (default 50, 50); turn: "ccw" | "cw"
    phase_jitter  0..1, smooth random drift in the wiggle rate (and a random start per
               ring) so wiggles stop lining up across turns (radial moire); seed
    gamma, cutoff (wave mode: blank below cutoff only if given)

contours    topographic contour lines of a height field
    height     field spec (default: this layer's tone), e.g. {"noise": 30, "octaves": 4}
    n_levels   number of evenly spaced levels (default 24)
    h_blur     mm, smooths the height first (default 1.0)
    bold_every draw every Nth level twice, offset, like index contours (default 0 = off)
    shade      true: tone decides how many levels show (darker = more lines)
    gamma, cutoff (no lines where tone is below cutoff; default 0)

chars       rows of characters that fill the page; the text repeats until the page is full.
            On the laser each character burns at one power, taken from the tone under it
    text       the characters (the page also sends `glyphs` + `seq`: their outlines, traced
               from the chosen font in the browser, and their order; without them a
               built-in font is used)
    size       character height (em) in mm (default 4)
    leading    row pitch as a multiple of size (default 1)
    tracking   extra gap between characters as a multiple of size (default 0)
    angle      direction of the rows, degrees (default 0)
    mono       true: every character gets the same cell width
    draw       "outline" (default), "both" (outline + fill lines), "fill", or "single": one
               line down the middle of every stroke, so any font is a single-line font
    join       with draw "single": true writes each word as one unbroken line. Every
               character is drawn without lifting (going back over a stroke where it has
               to) and runs straight on into the next one
    fill_sep   mm between the fill lines inside a character (default 0.3)
    steps      number of tone steps on the laser (default 6): each is one power, and one
               LightBurn layer in the exported project
    cutoff     no character where the tone is below this (default 0.05)

every layer, before the style: its own copy of the tone
    t_contrast, t_brightness, t_gamma   (defaults 1, 0, 1)
    t_blur     mm (default 0; outline 0.5)

every layer (applied after the style, in this order)
    smooth     mm, Gaussian smoothing along each line (default 0, outline 0.3)
    min_len    mm, drop lines shorter than this (default 0, outline 2)
    simplify   mm, Douglas-Peucker tolerance (default 0.03)
"""
import math

import numpy as np

from engine import streamlines
from fields import Scalar
from paths import length, simplify, smooth, turnaround


def _joiner(sep, ok, k=1.8):
    """zig-zag joins sized to the local spacing"""
    def j(p, q, tan):
        s = sep.at((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
        return turnaround(p, q, tan, k * s, ok)
    return j


def _feathered(F, tone, thr, feather, scale, seed):
    """tone > thr + feather*noise: ragged, engraving-like region edges"""
    if not feather:
        return _mask_above(tone, thr)
    from fields import noise_field
    n = noise_field(F.g, {"noise": scale, "octaves": 2, "seed": seed})
    base = thr if isinstance(thr, Scalar) else Scalar(F.g, float(thr))
    t = Scalar(F.g, base.raster() + feather * (n.raster() - 0.5) * 2)
    return _mask_above(tone, t)


def _mask_above(f, t):
    if t is None:
        return None
    if isinstance(t, (int, float)):
        thr = float(t)
        return lambda x, y: f.at(x, y) > thr
    return lambda x, y: f.at(x, y) > t.at(x, y)


def crosshatch(F, L):
    tone = F.scalar(L.get("tone", "tone"))
    base = F.orient(L.get("angle", 0))
    sep = F.scalar(L.get("sep", 0.8))
    levels = L.get("levels") or [
        {"above": 0.12, "angle": 45}, {"above": 0.35, "angle": -45},
        {"above": 0.6, "angle": 0}, {"above": 0.8, "angle": 90}]
    feather = L.get("feather", 0.05)
    groups = []
    for n, lv in enumerate(levels):
        o = base.rotated(lv.get("angle", 0))
        above = lv.get("above", 0.0)
        thr = above if isinstance(above, (int, float)) else F.scalar(above)
        s = F.scalar(lv["sep"]) if "sep" in lv else sep
        mask = _feathered(F, tone, thr, lv.get("feather", feather), 4 * _typ(s), seed=17 + n)
        lines = streamlines(F.g.W, F.g.H, o, s, mask=mask,
                            dtest=L.get("dtest", 0.7), margin=L.get("margin", 0.0))
        groups.append({"lines": lines, "join_ok": _joiner(s, mask),
                       "join_dist": 3 * _max(s)})
    return groups


def _sep_lim(F, v):
    """a spacing limit (mm): a plain number stays a number, a field becomes its raster, kept above 0.05 mm"""
    if isinstance(v, (int, float)):
        return max(0.05, float(v))
    return np.maximum(F.scalar(v).raster(), 0.05)


def _sep_num(F, v):
    """a spacing limit where one number is needed: a field counts as its average"""
    if isinstance(v, (int, float)):
        return float(v)
    return max(0.05, float(np.mean(F.scalar(v).raster())))


def spacing(F, L, default_angle=0):
    tone = F.scalar(L.get("tone", "tone"))
    o = F.orient(L.get("angle", default_angle))
    if "sep" in L:
        sep = F.scalar(L["sep"])
    else:
        # ink coverage ~ pen/sep, so make 1/sep (not sep) linear in tone
        smin, smax = _sep_lim(F, L.get("sep_min", 0.5)), _sep_lim(F, L.get("sep_max", 4.0))   # numbers or fields
        g = L.get("gamma", 1.0)
        t = np.clip(tone.raster(), 0, 1) ** g
        sep = Scalar(F.g, 1.0 / (1.0 / smax + (1.0 / smin - 1.0 / smax) * t))
    cutoff = L.get("cutoff", 0.06)
    lines = streamlines(F.g.W, F.g.H, o, sep, mask=_mask_above(tone, cutoff),
                        dtest=L.get("dtest", 0.6), margin=L.get("margin", 0.0))
    mask = _mask_above(tone, cutoff)
    return [{"lines": lines, "join_ok": _joiner(sep, mask), "join_dist": 3 * _max(sep)}]


def flow(F, L):
    if "angle" not in L:
        L = dict(L, angle={"flow": L.get("flow_from", L.get("tone", "tone")), "blur": L.get("flow_blur", 3.0),
                           "smooth": L.get("flow_smooth", 2.0),
                           "mode": L.get("mode", "contour"), "fallback": L.get("fallback", 45)})
    return spacing(F, L)


WAVEFORMS = ("sine", "triangle", "sawtooth", "square")


def _waveform(cyc, shape, duty=0.5):
    """A wave shape sampled along a line, with its corners and steps kept sharp.

    cyc    phase at each sample of the line, in whole waves (never decreasing)
    shape  "triangle" | "sawtooth" | "square"   (sine needs none of this)
    duty   square only: share of each wave on the high side; a number or one value per sample

    Returns (u, w): u = positions along the line as fractional sample indices (every
    sample, plus one extra point at each corner and two at each step), w = the wave, -1..1.
    Everything is worked out by phase, so a sample can never land on the wrong side of a step.
    """
    n = len(cyc)
    idx = np.arange(n, dtype=float)
    if n < 2 or cyc[-1] <= cyc[0]:
        return idx, np.zeros(n)
    k = np.arange(math.floor(cyc[0]) - 1, math.floor(cyc[-1]) + 3, dtype=float)
    if shape == "triangle":            # 0 rising at phase 0, peak at 1/4, trough at 3/4
        ph = np.stack([k + 0.25, k + 0.75], axis=1).ravel()
        left = right = np.tile([1.0, -1.0], len(k))
    elif shape == "sawtooth":          # ramps up through 0 at phase 0, drops at 1/2
        ph, left, right = k + 0.5, np.ones(len(k)), -np.ones(len(k))
    elif shape == "square":            # high from phase 0 for `duty` of the wave, then low
        d = np.asarray(duty, dtype=float)
        if d.ndim:                     # pulse width from a field: read it where each pulse sits
            at = np.interp(k, cyc, idx)
            for _ in range(2):
                dk = np.interp(at, idx, d)
                at = np.interp(k + np.clip(dk, 0.02, 0.98), cyc, idx)
            d = dk
        d = np.clip(d, 0.02, 0.98)
        ph = np.stack([k, k + d], axis=1).ravel()
        left, right = np.tile([-1.0, 1.0], len(k)), np.tile([1.0, -1.0], len(k))
    else:
        raise ValueError(f"waveform {shape!r}: use one of {', '.join(WAVEFORMS)}")
    # each sample: on the straight run between the knot before it and the knot after it
    j = np.clip(np.searchsorted(ph, cyc, side="right"), 1, len(ph) - 1)
    f = (cyc - ph[j - 1]) / (ph[j] - ph[j - 1])
    ws = right[j - 1] + (left[j] - right[j - 1]) * np.clip(f, 0, 1)
    # the knots that fall inside the line become points of their own
    m = (ph > cyc[0]) & (ph < cyc[-1])
    pk, lk, rk = ph[m], left[m], right[m]
    step = lk != rk
    phase = np.concatenate([cyc, pk, pk[step]])
    order = np.concatenate([np.full(n, 2), np.zeros(len(pk)), np.ones(int(step.sum()))])
    w = np.concatenate([ws, lk, rk[step]])
    uk = np.interp(pk, cyc, idx)
    u = np.concatenate([idx, uk, uk[step]])
    o = np.lexsort((order, phase))
    return u[o], w[o]


def _wave_rate(F, L, default):
    """waves per mm along the line, as a field: from wave_pitch (mm per wave) or freq"""
    if L.get("wave_pitch") is not None:
        pitch = F.scalar(L["wave_pitch"])
        return lambda x, y: 1.0 / np.maximum(pitch.at_many(x, y), 0.05)
    return F.scalar(L.get("freq", default)).at_many


def wave(F, L):
    tone = F.scalar(L.get("tone", "tone"))
    o = F.orient(L.get("angle", 0))
    sep = F.scalar(L.get("sep", 1.2))
    amp = F.scalar(L.get("amp", 0.45 * _typ(sep)))
    rate = _wave_rate(F, L, 0.6)
    shape = L.get("waveform", "sine")
    duty = F.scalar(L.get("pulse_width", 0.5)) if shape == "square" else None
    g = L.get("gamma", 1.0)
    cutoff = L.get("cutoff")
    carriers = streamlines(F.g.W, F.g.H, o, sep, mask=None, dtest=L.get("dtest", 0.8),
                           margin=L.get("margin", 0.0))
    out = []
    ds = 0.15
    for c in carriers:
        pts = _resample(c, ds)
        if len(pts) < 3:
            continue
        d = np.gradient(pts, axis=0)
        n = np.stack([-d[:, 1], d[:, 0]], axis=1)
        n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-12
        tv = tone.at_many(pts[:, 0], pts[:, 1]).clip(0, 1) ** g
        av = amp.at_many(pts[:, 0], pts[:, 1])
        fv = rate(pts[:, 0], pts[:, 1])
        if shape == "sine":
            phase = 2 * math.pi * np.cumsum(fv * ds)
            disp = (av * tv * np.sin(phase))[:, None] * n
            wpts = pts + disp
        else:
            dv = duty.at_many(pts[:, 0], pts[:, 1]) if duty is not None else 0.5
            u, w = _waveform(np.cumsum(fv * ds), shape, dv)
            idx = np.arange(len(pts))
            at = lambda a: np.interp(u, idx, a)
            swing = at(av * tv) * w
            wpts = np.stack([at(pts[:, 0]) + swing * at(n[:, 0]), at(pts[:, 1]) + swing * at(n[:, 1])], axis=1)
            tv = at(tv)
        if cutoff is None:
            out.append(wpts)
        else:
            keep = tv > (cutoff ** g)
            out.extend(_runs(wpts, keep))
    # joins between neighbouring carriers are fine anywhere: they are short turnarounds
    return [{"lines": out, "join_ok": _joiner(sep, None, k=2.5), "join_dist": 3 * _max(sep)}]


def _ribbons(F, carriers, tone, wmin, wmax, gamma, cutoff, lo=0.0):
    """swelling-width engraving lines drawn as a few parallel passes per line"""
    pen = getattr(F, "pen", 0.4)
    wmin = max(pen, wmin)
    wmax = max(wmin, wmax)
    n = 1 + int(math.ceil((wmax - pen) / (pen * 0.8))) if wmax > pen * 1.05 else 1
    out = []
    for c in carriers:
        pts = _resample(c, 0.2)
        if len(pts) < 3:
            continue
        d = np.gradient(pts, axis=0)
        nrm = np.stack([-d[:, 1], d[:, 0]], axis=1)
        nrm /= np.linalg.norm(nrm, axis=1, keepdims=True) + 1e-12
        t = tone.at_many(pts[:, 0], pts[:, 1])
        t = np.clip((t - lo) / max(1e-6, 1 - lo), 0, 1)          # cross family: re-normalised
        on = t > cutoff
        tt = np.clip((t - cutoff) / max(1e-6, 1 - cutoff), 0, 1) ** gamma
        w = wmin + (wmax - wmin) * tt
        passes = []
        for k in range(n):
            f = (k / (n - 1) - 0.5) if n > 1 else 0.0
            off = f * np.maximum(w - pen, 0)
            p = pts + nrm * off[:, None]
            keep = on if f == 0 else (on & (np.abs(off) > 0.25 * pen))
            passes.append(_runs(p, keep))
        # centre pass first, then outwards alternately; the joiner zig-zags them together
        order = sorted(range(n), key=lambda k: abs(k - (n - 1) / 2))
        for k in order:
            out.extend(passes[k])
    return out


def intaglio(F, L):
    tone = F.scalar(L.get("tone", "tone"))
    follow = L.get("follow", "angle")
    if follow in ("contour", "gradient"):
        o = F.orient({"flow": L.get("flow_from", L.get("tone", "tone")), "blur": L.get("flow_blur", 3.0),
                      "smooth": L.get("flow_smooth", 2.0), "mode": follow, "fallback": L.get("fallback", 45)})
    else:
        o = F.orient(L.get("angle", 0))
    sep = F.scalar(L.get("sep", 1.4))
    s_typ = _typ(sep)
    wmin = float(L.get("w_min", 0.0))
    wmax = float(L.get("w_max", 0.8 * s_typ))
    gamma = float(L.get("gamma", 1.0))
    cutoff = float(L.get("cutoff", 0.05))
    lines = []
    fams = [(o, 0.0)]
    if L.get("cross_above") is not None:
        fams.append((o.rotated(float(L.get("cross_angle", 60))), float(L["cross_above"])))
    for orient, lo in fams:
        mask = _mask_above(tone, max(lo, 0.0) + (cutoff * (1 - lo) if lo else cutoff))
        carriers = streamlines(F.g.W, F.g.H, orient, sep, mask=mask, dtest=L.get("dtest", 0.8),
                               margin=L.get("margin", 0.0))
        lines += _ribbons(F, carriers, tone, wmin, wmax, gamma, cutoff, lo)
    # joins: only short hops (ends of passes of the same ribbon), never across the page
    return [{"lines": lines, "join_ok": None, "join_dist": max(wmax, getattr(F, "pen", 0.4)) * 1.6}]


def hilbert(F, L):
    tone = np.clip(F.scalar(L.get("tone", "tone")).raster(), 0, 1)
    g = float(L.get("gamma", 1.0))
    smin, smax = _sep_num(F, L.get("sep_min", 0.6)), _sep_num(F, L.get("sep_max", 6.0))
    cutoff = float(L.get("cutoff", 0.0))
    W, H, res = F.g.W, F.g.H, F.g.res
    # integral image for fast mean tone of any rectangle
    I = np.pad(np.cumsum(np.cumsum(tone, 0), 1), ((1, 0), (1, 0)))
    ny, nx = tone.shape

    def mean(x0, y0, x1, y1):
        c0, c1 = sorted((int(x0 / res), int(x1 / res)))
        r0, r1 = sorted((int(y0 / res), int(y1 / res)))
        c0, r0 = max(0, min(c0, nx - 1)), max(0, min(r0, ny - 1))
        c1, r1 = max(c0 + 1, min(c1 + 1, nx)), max(r0 + 1, min(r1 + 1, ny))
        return (I[r1, c1] - I[r0, c1] - I[r1, c0] + I[r0, c0]) / ((r1 - r0) * (c1 - c0))

    def target(t):                         # wanted cell size for this darkness
        t = t ** g
        return 1.0 / (1.0 / smax + (1.0 / smin - 1.0 / smax) * t)

    pts, vals = [], []
    max_depth = 12

    def rec(x0, y0, xi, xj, yi, yj, depth):
        cell = max(abs(xi) + abs(xj), abs(yi) + abs(yj))
        xa, ya = x0, y0
        xb, yb = x0 + xi + yi, y0 + xj + yj
        t = mean(xa, ya, xb, yb)
        if depth < max_depth and (cell > smax or (cell / 2 >= smin * 0.999 and cell > target(t) * 1.4142)):
            rec(x0, y0, yi / 2, yj / 2, xi / 2, xj / 2, depth + 1)
            rec(x0 + xi / 2, y0 + xj / 2, xi / 2, xj / 2, yi / 2, yj / 2, depth + 1)
            rec(x0 + xi / 2 + yi / 2, y0 + xj / 2 + yj / 2, xi / 2, xj / 2, yi / 2, yj / 2, depth + 1)
            rec(x0 + xi / 2 + yi, y0 + xj / 2 + yj, -yi / 2, -yj / 2, -xi / 2, -xj / 2, depth + 1)
        else:
            pts.append((x0 + (xi + yi) / 2, y0 + (xj + yj) / 2))
            vals.append(t)

    import sys
    sys.setrecursionlimit(10000)
    rec(0.0, 0.0, W, 0.0, 0.0, H, 0)
    P = np.array(pts)
    if cutoff > 0:
        lines = _runs(P, np.array(vals) > cutoff)
    else:
        lines = [P]
    return [{"lines": lines, "join_ok": None, "join_dist": -1}]


RD_PRESETS = {"spots": (0.035, 0.065), "mazes": (0.029, 0.057), "coral": (0.0545, 0.062),
              "worms": (0.050, 0.065), "fingerprint": (0.038, 0.061), "holes": (0.039, 0.058),
              "mitosis": (0.0367, 0.0649)}     # tested 24 Nov 2026 at Du 0.21 / Dv 0.105
_RD_CACHE = {}


def _gray_scott(fk, kk, iters, seed):
    key = (fk.tobytes().__hash__(), kk.tobytes().__hash__(), fk.shape, iters, seed)
    if key in _RD_CACHE:
        return _RD_CACHE[key]
    rng = np.random.default_rng(seed)
    ny, nx = fk.shape
    U = np.ones((ny, nx), np.float32)
    V = np.zeros((ny, nx), np.float32)
    # scatter seed squares
    for _ in range(max(8, nx * ny // 900)):
        cy, cx = rng.integers(2, ny - 3), rng.integers(2, nx - 3)
        U[cy - 2:cy + 3, cx - 2:cx + 3] = 0.5
        V[cy - 2:cy + 3, cx - 2:cx + 3] = 0.25
    V += (rng.random((ny, nx)) * 0.02).astype(np.float32)
    f = fk.astype(np.float32)
    fk2 = (fk + kk).astype(np.float32)
    du, dv = np.float32(0.21), np.float32(0.105)
    for _ in range(int(iters)):
        lu = np.roll(U, 1, 0) + np.roll(U, -1, 0) + np.roll(U, 1, 1) + np.roll(U, -1, 1) - 4 * U
        lv = np.roll(V, 1, 0) + np.roll(V, -1, 0) + np.roll(V, 1, 1) + np.roll(V, -1, 1) - 4 * V
        uvv = U * V * V
        U += du * lu - uvv + f * (1 - U)
        V += dv * lv + uvv - fk2 * V
    if len(_RD_CACHE) > 8:
        _RD_CACHE.clear()
    _RD_CACHE[key] = V
    return V


def reaction(F, L):
    from scipy import ndimage
    from skimage.measure import find_contours
    res = F.g.res
    tone = np.clip(F.scalar(L.get("tone", "tone")).raster(), 0, 1)
    feature = float(L.get("feature", 5.0))
    cell = max(0.15, feature / 12.0)                 # Gray-Scott features ~12 cells across
    sy, sx = max(16, int(F.g.H / cell)), max(16, int(F.g.W / cell))
    tsim = ndimage.zoom(tone, (sy / tone.shape[0], sx / tone.shape[1]), order=1)[:sy, :sx]
    if tsim.shape != (sy, sx):
        tsim = np.pad(tsim, ((0, sy - tsim.shape[0]), (0, sx - tsim.shape[1])), mode="edge")
    f0, k0 = RD_PRESETS.get(L.get("light", "spots"), RD_PRESETS["spots"])
    f1, k1 = RD_PRESETS.get(L.get("dark", "mazes"), RD_PRESETS["mazes"])
    t = tsim ** float(L.get("gamma", 1.0))
    V = _gray_scott(f0 + (f1 - f0) * t, k0 + (k1 - k0) * t, int(L.get("iterations", 6000)), int(L.get("seed", 1)))
    # back onto the field grid
    Vg = ndimage.zoom(V, (F.g.ny / sy, F.g.nx / sx), order=1)
    Vg = np.pad(Vg, ((0, max(0, F.g.ny - Vg.shape[0])), (0, max(0, F.g.nx - Vg.shape[1]))), mode="edge")[:F.g.ny, :F.g.nx]
    Vg = ndimage.gaussian_filter(Vg, 0.6 * cell / res)
    level = float(L.get("level", 0.25))
    render = L.get("render", "contours")
    groups = []
    if render in ("contours", "both"):
        lines = [np.stack([c[:, 1] * res, c[:, 0] * res], axis=1) for c in find_contours(Vg, level) if len(c) >= 3]
        groups.append({"lines": lines, "join_ok": None, "join_dist": 0.3})
    if render in ("hatch", "both"):
        Vf = Scalar(F.g, Vg)
        sep = F.scalar(L.get("sep", 0.7))
        mask = _mask_above(Vf, level)
        lines = streamlines(F.g.W, F.g.H, F.orient(L.get("angle", 45)), sep, mask=mask, dtest=0.7)
        groups.append({"lines": lines, "join_ok": _joiner(sep, mask), "join_dist": 3 * _max(sep)})
    return groups


def _weights(F, L):
    t = np.clip(F.scalar(L.get("tone", "tone")).raster(), 0, 1) ** float(L.get("gamma", 1.0))
    t[t < float(L.get("cutoff", 0.02))] = 0.0
    return t


def _relaxed_points(F, L):
    """weighted Lloyd relaxation on a raster (Secord 2002)"""
    from scipy.spatial import cKDTree
    from scipy import ndimage
    w = _weights(F, L)
    res = F.g.res
    k = max(1, int(math.ceil(max(w.shape) / 450)))      # keep the raster <= ~450 px
    if k > 1:
        w = ndimage.zoom(w, 1 / k, order=1)
    r = res * k
    ys, xs = np.nonzero(w > 0)
    if len(xs) == 0:
        return np.zeros((0, 2))
    wv = w[ys, xs]
    pix = np.stack([xs * r, ys * r], axis=1)
    rng = np.random.default_rng(int(L.get("seed", 1)))
    n = int(L.get("dots", 3000))
    p = rng.choice(len(wv), size=n, p=wv / wv.sum())
    pts = pix[p] + rng.uniform(-r / 2, r / 2, (n, 2))
    for _ in range(int(L.get("iterations", 30))):
        _, idx = cKDTree(pts).query(pix, workers=-1)
        ws = np.bincount(idx, weights=wv, minlength=n)
        cx = np.bincount(idx, weights=wv * pix[:, 0], minlength=n)
        cy = np.bincount(idx, weights=wv * pix[:, 1], minlength=n)
        ok = ws > 0
        pts[ok, 0] = cx[ok] / ws[ok]
        pts[ok, 1] = cy[ok] / ws[ok]
    return pts


def _tsp(P, time_limit=4.0):
    """nearest-neighbour tour + neighbour-list 2-opt"""
    import time as _t
    from scipy.spatial import cKDTree
    n = len(P)
    if n < 3:
        return P
    visited = np.zeros(n, bool)
    order = [0]
    visited[0] = True
    alive = np.arange(n)
    tree = cKDTree(P)
    rebuild_at = n // 2
    for step in range(1, n):
        cur = order[-1]
        k = 8
        nxt = None
        while nxt is None:
            d, ii = tree.query(P[cur], k=min(k, len(alive)))
            ii = np.atleast_1d(ii)
            for j in ii:
                g = alive[j]
                if not visited[g]:
                    nxt = g
                    break
            k *= 2
            if k > 64 and nxt is None:
                rest = np.nonzero(~visited)[0]
                nxt = rest[np.argmin(np.hypot(*(P[rest] - P[cur]).T))]
        visited[nxt] = True
        order.append(nxt)
        if n - step - 1 <= rebuild_at and n - step - 1 > 16:     # shrink the tree as we go
            alive = np.nonzero(~visited)[0]
            tree = cKDTree(P[alive])
            rebuild_at = len(alive) // 2
    order = np.array(order)
    # 2-opt over each city's 8 nearest neighbours
    nb = cKDTree(P).query(P, k=min(9, n))[1][:, 1:]
    pos = np.empty(n, int)
    pos[order] = np.arange(n)
    d = lambda a, b: math.hypot(P[a, 0] - P[b, 0], P[a, 1] - P[b, 1])
    t0 = _t.time()
    improved = True
    while improved and _t.time() - t0 < time_limit:
        improved = False
        for i in range(n - 1):
            a, b = order[i], order[i + 1]
            dab = d(a, b)
            for c in nb[a]:
                j = pos[c]
                if j <= i + 1 or j >= n - 1:
                    continue
                e = order[j + 1]
                gain = dab + d(c, e) - d(a, c) - d(b, e)
                if gain > 1e-9:
                    order[i + 1:j + 1] = order[i + 1:j + 1][::-1]
                    pos[order[i + 1:j + 1]] = np.arange(i + 1, j + 1)
                    improved = True
                    break
            if _t.time() - t0 > time_limit:
                break
    return P[order]


def _circle(cx, cy, r, n=None):
    n = n or max(8, int(2 * math.pi * r / 0.15))
    a = np.linspace(0, 2 * math.pi, n + 1)
    return np.stack([cx + r * np.cos(a), cy + r * np.sin(a)], axis=1)


def voronoi(F, L):
    import voronoi_cells
    render = L.get("render", "tsp")
    if render in ("cells", "holes"):
        return voronoi_cells.cells(F, L, _relaxed_points)
    if L.get("place", "tone") == "tone":
        pts = _relaxed_points(F, L)
    else:
        P, drawn, *_ = voronoi_cells.seeds(F, L, _relaxed_points)
        pts = P[drawn]
    pen = getattr(F, "pen", 0.4)
    if render == "tsp":
        return [{"lines": [_tsp(pts)] if len(pts) > 1 else [], "join_ok": None, "join_dist": -1}]
    tone = F.scalar(L.get("tone", "tone"))
    lines = []
    if render == "circles":
        rmin, rmax = float(L.get("r_min", 0.15)), float(L.get("r_max", 0.9))
        g = float(L.get("gamma", 1.0))
        for x, y in pts:
            t = np.clip(tone.at(x, y), 0, 1) ** g
            lines.append(_circle(x, y, max(pen * 0.3, rmin + (rmax - rmin) * t)))
    else:
        for x, y in pts:
            lines.append(_circle(x, y, pen * 0.3, n=8))
    return [{"lines": lines, "join_ok": None, "join_dist": -1}]


def stochastic(F, L):
    rng = np.random.default_rng(int(L.get("seed", 1)))
    w = _weights(F, L)
    res = F.g.res
    W, H = F.g.W, F.g.H
    sep = float(L.get("sep", 0.8))
    wf = Scalar(F.g, w)
    if L.get("mode", "scribble") == "dashes":
        ln = float(L.get("dash_len", 2.5))
        # ink budget: total length = sum(w) * area / sep, split into dashes
        total = float(w.sum()) * res * res / sep
        n = int(total / ln)
        ys, xs = np.nonzero(w > 0)
        if n <= 0 or len(xs) == 0:
            return [{"lines": [], "join_ok": None, "join_dist": -1}]
        p = rng.choice(len(xs), size=n, p=w[ys, xs] / w[ys, xs].sum())
        cx = xs[p] * res + rng.uniform(-res / 2, res / 2, n)
        cy = ys[p] * res + rng.uniform(-res / 2, res / 2, n)
        if "angle" in L:
            o = F.orient(L["angle"])
            dirs = np.array([o.dir(x, y) for x, y in zip(cx, cy)])
            jit = np.radians(float(L.get("jitter", 15))) * rng.standard_normal(n)
            a = np.arctan2(dirs[:, 1], dirs[:, 0]) + jit
        else:
            a = rng.uniform(0, math.pi, n)
        h = ln / 2
        lines = [np.array([[x - h * math.cos(t), y - h * math.sin(t)], [x + h * math.cos(t), y + h * math.sin(t)]])
                 for x, y, t in zip(cx, cy, a)]
        return [{"lines": lines, "join_ok": None, "join_dist": -1}]
    # scribble: weighted random waypoints -> one TSP route -> smooth curve with a loop
    # per waypoint. Route length through points of density rho is ~0.7/sqrt(rho) per point,
    # so rho follows tone^2; a second pass corrects the density from the measured ink.
    loop = float(L.get("loop", 0.6))
    jump = float(L.get("hop", 8.0))
    # lift_light: also lift wherever a hop would cross blank paper (below "Blank below"),
    # however short; blank patches under ~1 mm across (speckle) don't count
    blank = None
    if L.get("lift_light"):
        from scipy.ndimage import binary_erosion
        blank = binary_erosion(w <= 0, iterations=max(1, int(round(0.5 / res))), border_value=1)
    target = float(w.sum()) * res * res / sep            # mm of line the tone asks for
    base_rho = (w / sep) ** 2
    ys, xs = np.nonzero(base_rho > 0)
    if len(xs) == 0:
        return [{"lines": [], "join_ok": None, "join_dist": -1}]

    def gen(scale, seed_off):
        r_ = np.random.default_rng(int(L.get("seed", 1)) + seed_off)
        rho = base_rho * scale
        n = int(min(float(L.get("max_points", 20000)), rho.sum() * res * res))
        if n < 2:
            return [], 0.0
        pr = rho[ys, xs]
        rho_floor = float(pr.min())                     # never sparser than the lightest kept pixel
        p = r_.choice(len(xs), size=n, p=pr / pr.sum())
        P = np.stack([xs[p] * res + r_.uniform(-res / 2, res / 2, n),
                      ys[p] * res + r_.uniform(-res / 2, res / 2, n)], axis=1)
        P = _tsp(P, time_limit=float(L.get("tsp_time", 2.5)))
        # density at each point's own pixel: points were jittered +-res/2 around pixel centres,
        # so round (truncating put half of them on a neighbour, often a blank one, where
        # density ~0 made a loop hundreds of mm wide and switched the hop lift off)
        rl = rho[np.clip(np.round(P[:, 1] / res).astype(int), 0, rho.shape[0] - 1),
                 np.clip(np.round(P[:, 0] / res).astype(int), 0, rho.shape[1] - 1)]
        spacing = 1.0 / np.sqrt(np.maximum(rl, rho_floor))
        radius = loop * 0.35 * spacing
        Q = np.vstack([P[:1], P, P[-1:]])
        out, cur = [], []
        spin = 1 if r_.random() < 0.5 else -1
        crosses = np.zeros(len(P), bool)                  # crosses[i]: leg P[i] -> P[i + 1]
        if blank is not None and len(P) > 1:
            d = np.diff(P, axis=0)
            k = np.maximum(2, np.ceil(np.hypot(d[:, 0], d[:, 1]) / (res * 0.8)).astype(int))
            leg = np.repeat(np.arange(len(d)), k)
            t = (np.arange(k.sum()) - np.repeat(np.cumsum(k) - k, k)) / k[leg]
            S_ = P[leg] + d[leg] * t[:, None]
            bi = blank[np.clip((S_[:, 1] / res).round().astype(int), 0, blank.shape[0] - 1),
                       np.clip((S_[:, 0] / res).round().astype(int), 0, blank.shape[1] - 1)]
            crosses[:-1] = np.bincount(leg, weights=bi, minlength=len(d)) > 0
        for i in range(1, len(Q) - 2):
            p0, p1, p2, p3 = Q[i - 1], Q[i], Q[i + 1], Q[i + 2]
            seg_len = float(np.hypot(*(p2 - p1)))
            if (jump > 0 and seg_len > max(jump, 3 * spacing[i - 1])) or crosses[i - 1]:   # hop: lift
                if len(cur) > 2:
                    out.append(np.array(cur))
                cur = []
                continue
            m = max(6, int((seg_len + 2 * np.pi * radius[i - 1]) / 0.25))
            t = np.linspace(0, 1, m, endpoint=False)
            t2, t3 = t * t, t * t * t
            c = 0.5 * ((2 * p1)[None] + (-p0 + p2)[None] * t[:, None]
                       + (2 * p0 - 5 * p1 + 4 * p2 - p3)[None] * t2[:, None]
                       + (-p0 + 3 * p1 - 3 * p2 + p3)[None] * t3[:, None])
            r = radius[i - 1] + (radius[min(i, len(radius) - 1)] - radius[i - 1]) * t
            ph = spin * 2 * np.pi * (i - 1 + t)
            cur.extend((c + np.stack([r * (np.cos(ph) - 1), r * np.sin(ph)], axis=1)).tolist())
        if len(cur) > 2:
            out.append(np.array(cur))
        ink = sum(float(np.sum(np.hypot(*np.diff(o, axis=0).T))) for o in out)
        return out, ink

    out, ink = gen(1.0, 0)
    if ink > 0:
        scale = float(np.clip((target / ink) ** 2, 0.05, 25))   # ink ~ sqrt(rho)
        out, ink = gen(scale, 1)
    F.debug = {"target_mm": round(target), "ink_mm": round(ink)}
    return [{"lines": out, "join_ok": None, "join_dist": -1}]


def flowfield(F, L):
    from fields import Orient, noise_field
    from engine import _PointGrid
    tone = F.scalar(L.get("tone", "tone"))
    g = float(L.get("gamma", 1.0))
    cutoff = float(L.get("cutoff", 0.05))
    if "angle" in L and not isinstance(L["angle"], (int, float)):
        o = F.orient(L["angle"])
    else:
        nz = noise_field(F.g, {"noise": float(L.get("scale", 35)), "octaves": int(L.get("octaves", 2)),
                               "seed": int(L.get("seed", 1))}).raster()
        deg = float(L.get("angle", 0)) + float(L.get("swirl", 1.5)) * 180.0 * (nz - 0.5) * 2
        o = Orient.from_degrees(F.g, deg)
    mode = L.get("mode", "even")
    smin, smax = _sep_num(F, L.get("sep_min", 0.6)), _sep_num(F, L.get("sep_max", 4.0))
    t = np.clip(tone.raster(), 0, 1) ** g
    if mode == "even":
        lo, hi = _sep_lim(F, L.get("sep_min", 0.6)), _sep_lim(F, L.get("sep_max", 4.0))   # numbers or fields
        sep = Scalar(F.g, 1.0 / (1.0 / hi + (1.0 / lo - 1.0 / hi) * t))
        mask = _mask_above(tone, cutoff)
        ln = float(L.get("length", 0)) or None
        lines = streamlines(F.g.W, F.g.H, o, sep, mask=mask, dtest=L.get("dtest", 0.6), max_len=ln)
        return [{"lines": lines, "join_ok": _joiner(sep, mask), "join_dist": 3 * smax}]
    # particles
    rng = np.random.default_rng(int(L.get("seed", 1)))
    res = F.g.res
    w = t.copy()
    w[np.clip(tone.raster(), 0, 1) < cutoff] = 0
    ys, xs = np.nonzero(w > 0)
    if len(xs) == 0:
        return [{"lines": [], "join_ok": None, "join_dist": -1}]
    n = int(L.get("count", 1500))
    p = rng.choice(len(xs), size=n, p=w[ys, xs] / w[ys, xs].sum())
    seeds = np.stack([xs[p] * res + rng.uniform(0, res, n), ys[p] * res + rng.uniform(0, res, n)], axis=1)
    length = float(L.get("length", 25)) or 25.0
    overlap = bool(L.get("overlap", False))
    gap = float(L.get("gap", smin))
    grid = None if overlap else _PointGrid(F.g.W, F.g.H, cell=max(gap, 0.3))
    step = 0.3
    lines = []
    for k, (sx, sy) in enumerate(seeds):
        if grid is not None and grid.near(sx, sy, gap):
            continue
        halves = []
        for sign in (1, -1):
            x, y = sx, sy
            dx, dy = o.dir(x, y)
            dx, dy = dx * sign, dy * sign
            pts = []
            for _ in range(int(length / 2 / step)):
                ax, ay = o.dir(x, y)
                if ax * dx + ay * dy < 0:
                    ax, ay = -ax, -ay
                nx_, ny_ = x + ax * step, y + ay * step
                if not (0 <= nx_ < F.g.W and 0 <= ny_ < F.g.H) or tone.at(nx_, ny_) < cutoff:
                    break
                if grid is not None and grid.near(nx_, ny_, gap, skip_owner=k):
                    break
                pts.append((nx_, ny_))
                x, y, dx, dy = nx_, ny_, ax, ay
            halves.append(pts)
        line = halves[1][::-1] + [(sx, sy)] + halves[0]
        if len(line) >= 4:
            arr = np.array(line)
            lines.append(arr)
            if grid is not None:
                for px, py in arr:
                    grid.add(px, py, k)
    return [{"lines": lines, "join_ok": None, "join_dist": -1}]


def truchet(F, L):
    tone = np.clip(F.scalar(L.get("tone", "tone")).raster(), 0, 1)
    res, W, H = F.g.res, F.g.W, F.g.H
    g = float(L.get("gamma", 1.0))
    cutoff = float(L.get("cutoff", 0.05))
    rng = np.random.default_rng(int(L.get("seed", 1)))
    size = float(L.get("tile", 6.0))
    motif = L.get("motif", "arcs")
    by = L.get("by", "lines")
    I = np.pad(np.cumsum(np.cumsum(tone, 0), 1), ((1, 0), (1, 0)))
    ny, nx = tone.shape

    def mean(x0, y0, s):
        c0, r0 = int(x0 / res), int(y0 / res)
        c1, r1 = int((x0 + s) / res), int((y0 + s) / res)
        c0, r0 = max(0, min(c0, nx - 1)), max(0, min(r0, ny - 1))
        c1, r1 = max(c0 + 1, min(c1, nx)), max(r0 + 1, min(r1, ny))
        return (I[r1, c1] - I[r0, c1] - I[r1, c0] + I[r0, c0]) / ((r1 - r0) * (c1 - c0))

    tiles = []                                           # (x0, y0, s, lines)
    lmax, lfix = int(L.get("lines_max", 5)), int(L.get("lines", 2))
    smin = float(L.get("tile_min", 1.5))

    def sub(x0, y0, s):
        t = mean(x0, y0, s)
        if t < cutoff:
            return
        tt = ((t - cutoff) / (1 - cutoff)) ** g
        if by == "size":
            want = size / (2 ** (tt * math.log2(max(1.0, size / smin))))   # darker -> smaller
            if s / 2 >= smin * 0.999 and s > want * 1.4142:
                h = s / 2
                for dx, dy in ((0, 0), (h, 0), (0, h), (h, h)):
                    sub(x0 + dx, y0 + dy, h)
                return
            tiles.append((x0, y0, s, lfix))
        else:
            tiles.append((x0, y0, s, max(1, int(round(1 + (lmax - 1) * tt)))))

    for j in range(int(math.ceil(H / size))):
        for i in range(int(math.ceil(W / size))):
            sub(i * size, j * size, size)

    lines = []
    for x0, y0, s, n in tiles:
        flip = rng.random() < 0.5
        if motif == "diagonal":
            for k in range(n):
                c = s * (2 * (k + 0.5) / n - 1) * (n > 1)        # offsets across the tile
                if c >= 0:
                    a, b = (x0 + c, y0), (x0 + s, y0 + s - c)
                else:
                    a, b = (x0, y0 - c), (x0 + s + c, y0 + s)
                if flip:                                          # mirror "\" -> "/"
                    a, b = (2 * x0 + s - a[0], a[1]), (2 * x0 + s - b[0], b[1])
                lines.append(np.array([a, b]))
        else:
            if not flip:
                corners = [((x0, y0), 0.0), ((x0 + s, y0 + s), math.pi)]
            else:
                corners = [((x0 + s, y0), math.pi / 2), ((x0, y0 + s), 1.5 * math.pi)]
            for (cx, cy), a0 in corners:
                # concentric band centred on s/2 (so arcs meet the neighbours' arcs at the
                # tile edges) and kept under ~0.7 s (so the two corners' arcs never cross)
                step = min(0.45 * s / n, 0.4 * s / max(1, n - 1))
                for k in range(n):
                    r = s / 2 + (k - (n - 1) / 2) * step
                    m = max(6, int(r * math.pi / 2 / 0.2))
                    a = np.linspace(a0, a0 + math.pi / 2, m)
                    lines.append(np.stack([cx + r * np.cos(a), cy + r * np.sin(a)], axis=1))
    # clip to the page
    out = []
    for l in lines:
        keep = (l[:, 0] >= 0) & (l[:, 0] <= W) & (l[:, 1] >= 0) & (l[:, 1] <= H)
        out.extend(_runs(l, keep) if not keep.all() else [l])
    # arcs meeting at tile edges join into long curves
    return [{"lines": out, "join_ok": None, "join_dist": float(L.get("join_dist", 0.05))}]


def spiral(F, L):
    tone = F.scalar(L.get("tone", "tone"))
    W, H = F.g.W, F.g.H
    pitch = float(L.get("pitch", 1.2))
    amp = float(L.get("amp", 0.45 * pitch))
    freq = 1.0 / max(float(L["wave_pitch"]), 0.05) if L.get("wave_pitch") is not None else float(L.get("freq", 0.8))
    wshape = L.get("waveform", "sine")
    duty = F.scalar(L.get("pulse_width", 0.5)) if wshape == "square" else None
    g = float(L.get("gamma", 1.0))
    mode = L.get("mode", "wave")
    cutoff = L.get("cutoff")
    cutoff = float(cutoff) if cutoff is not None else (0.05 if mode == "plain" else None)
    cx = float(L.get("cx", 50)) / 100 * W
    cy = float(L.get("cy", 50)) / 100 * H
    sgn = -1.0 if L.get("turn", "ccw") == "cw" else 1.0
    rmax = max(math.hypot(cx - x, cy - y) for x in (0, W) for y in (0, H)) + pitch
    ds = 0.15

    def carriers():
        if L.get("shape", "spiral") == "rings":
            k = 1
            while k * pitch < rmax:
                r = k * pitch
                n = max(16, int(2 * math.pi * r / ds))
                a = np.linspace(0, 2 * math.pi, n + 1)
                yield np.stack([cx + r * np.cos(a), cy + sgn * r * np.sin(a)], axis=1), np.stack([np.cos(a), sgn * np.sin(a)], axis=1)
                k += 1
        else:
            # r = pitch * theta / 2pi, stepped by arc length
            th, out_p, out_n = 0.0, [], []
            r = 0.0
            while r < rmax:
                r = pitch * th / (2 * math.pi)
                out_p.append((cx + r * math.cos(th), cy + sgn * r * math.sin(th)))
                out_n.append((math.cos(th), sgn * math.sin(th)))
                th += min(0.5, ds / max(r, 0.05))
            yield np.array(out_p), np.array(out_n)

    jit = float(L.get("phase_jitter", 0.0))
    rng = np.random.default_rng(int(L.get("seed", 1)))
    lines = []
    for P, N in carriers():
        t = np.clip(tone.at_many(np.clip(P[:, 0], 0, W), np.clip(P[:, 1], 0, H)), 0, 1)
        inside = (P[:, 0] >= 0) & (P[:, 0] <= W) & (P[:, 1] >= 0) & (P[:, 1] <= H)
        if mode == "wave":
            seg = np.r_[0, np.hypot(*np.diff(P, axis=0).T)]
            rate = np.full(len(P), freq)
            start = 0.0
            if jit > 0:
                from scipy.ndimage import gaussian_filter1d
                nz = gaussian_filter1d(rng.standard_normal(len(P)), sigma=max(2.0, 4.0 / ds))   # ~4 mm drift
                nz /= (nz.std() + 1e-12)
                rate = freq * np.clip(1 + 0.45 * jit * nz, 0.25, None)
                start = rng.uniform(0, 2 * math.pi) * jit
            if wshape == "sine":
                phase = start + 2 * math.pi * np.cumsum(rate * seg)
                P = P + N * (amp * t ** g * np.sin(phase))[:, None]
            else:
                cx_, cy_ = np.clip(P[:, 0], 0, W), np.clip(P[:, 1], 0, H)
                dv = duty.at_many(cx_, cy_) if duty is not None else 0.5
                u, w = _waveform(start / (2 * math.pi) + np.cumsum(rate * seg), wshape, dv)
                idx = np.arange(len(P))
                at = lambda a: np.interp(u, idx, a)
                P, N, t = np.stack([at(P[:, 0]), at(P[:, 1])], axis=1), np.stack([at(N[:, 0]), at(N[:, 1])], axis=1), at(t)
                inside = (P[:, 0] >= 0) & (P[:, 0] <= W) & (P[:, 1] >= 0) & (P[:, 1] <= H)
                P = P + N * (amp * t ** g * w)[:, None]
            keep = inside if cutoff is None else inside & (t > cutoff)
        else:
            keep = inside & (t > cutoff)
        lines.extend(_runs(P, keep))
    return [{"lines": lines, "join_ok": None, "join_dist": float(L.get("join_dist", 0.05))}]


def _bitrev_fracs(n):
    """n thresholds in 0..1 spread so any prefix is evenly spaced (for dithering levels)"""
    bits = max(1, int(math.ceil(math.log2(max(n, 2)))))
    vals = []
    for k in range(n):
        r = int(format(k, f"0{bits}b")[::-1], 2)
        vals.append(r / (1 << bits))
    order = np.argsort(np.argsort(vals))
    return (order + 0.5) / n


def contours(F, L):
    from scipy import ndimage
    from skimage.measure import find_contours
    res = F.g.res
    tone = F.scalar(L.get("tone", "tone"))
    hspec = L.get("height")
    h = (F.scalar(hspec) if hspec not in (None, "", "tone") else tone).raster().astype(float)
    hb = float(L.get("h_blur", 1.0))
    if hb > 0:
        h = ndimage.gaussian_filter(h, hb / res)
    n = int(L.get("n_levels", 24))
    lo, hi = float(np.percentile(h, 0.5)), float(np.percentile(h, 99.5))
    if hi - lo < 1e-9:
        return [{"lines": [], "join_ok": None, "join_dist": -1}]
    levels = lo + (hi - lo) * (np.arange(n) + 0.5) / n
    t = np.clip(tone.raster(), 0, 1) ** float(L.get("gamma", 1.0))
    cutoff = float(L.get("cutoff", 0.0))
    shade = bool(L.get("shade", False))
    thr = _bitrev_fracs(n) if shade else np.full(n, -1.0)
    bold = int(L.get("bold_every", 0))
    pen = getattr(F, "pen", 0.4)
    lines = []
    for k, lv in enumerate(levels):
        for c in find_contours(h, lv):
            if len(c) < 3:
                continue
            P = np.stack([c[:, 1] * res, c[:, 0] * res], axis=1)
            ri = np.clip(c[:, 0].round().astype(int), 0, t.shape[0] - 1)
            ci = np.clip(c[:, 1].round().astype(int), 0, t.shape[1] - 1)
            tv = t[ri, ci]
            keep = (tv > cutoff) & (tv > thr[k])
            runs = _runs(P, keep) if not keep.all() else [P]
            lines.extend(runs)
            if bold and (k % bold == bold - 1):
                for r in runs:
                    if len(r) < 3:
                        continue
                    d = np.gradient(r, axis=0)
                    nrm = np.stack([-d[:, 1], d[:, 0]], axis=1)
                    nrm /= np.linalg.norm(nrm, axis=1, keepdims=True) + 1e-12
                    lines.append(r + nrm * pen * 0.8)
    return [{"lines": lines, "join_ok": None, "join_dist": float(L.get("join_dist", 0.3))}]


def outline(F, L):
    from scipy import ndimage
    from skimage.measure import find_contours
    res = F.g.res
    t = np.clip(F.scalar(L.get("tone", "tone")).raster(), 0, 1)
    t = np.clip((t - 0.5) * float(L.get("contrast", 1.0)) + 0.5 + float(L.get("brightness", 0.0)), 0, 1)
    t = t ** float(L.get("gamma", 1.0))
    blur = float(L.get("blur", 0.0))          # the UI's per-layer t_blur does the usual 0.5
    if blur > 0:
        t = ndimage.gaussian_filter(t, blur / res)
    lines = []

    def to_mm(c):                                   # (row, col) -> (x, y) mm
        return np.stack([c[:, 1] * res, c[:, 0] * res], axis=1)

    if L.get("mode", "levels") == "edges":
        sd = max(0.5, float(L.get("detail", 1.0)) / res)
        g1 = ndimage.gaussian_filter(t, sd)
        dog = g1 - ndimage.gaussian_filter(t, sd * 1.6)
        gm = np.hypot(ndimage.sobel(g1, axis=1), ndimage.sobel(g1, axis=0))
        gm /= (np.percentile(gm, 99.5) + 1e-12)
        strength = float(L.get("strength", 0.15))
        for c in find_contours(dog, 0.0):
            ri = np.clip(np.round(c[:, 0]).astype(int), 0, gm.shape[0] - 1)
            ci = np.clip(np.round(c[:, 1]).astype(int), 0, gm.shape[1] - 1)
            lines.extend(_runs(to_mm(c), gm[ri, ci] > strength))
    else:
        levels = L.get("levels", [0.5])
        if isinstance(levels, (int, float)):
            levels = [levels]
        for lv in levels:
            lines.extend(to_mm(c) for c in find_contours(t, float(lv)) if len(c) >= 2)
    kind = L.get("weight")
    if kind:
        # the weight goes on after the smoothing, or the smoothing would round it away
        sm, ml = float(L.get("smooth", 0.3)), float(L.get("min_len", 2.0))
        lines = [smooth(np.asarray(l, dtype=float), sm) for l in lines]
        lines = [l for l in lines if len(l) >= 2 and length(l) >= ml]
        at = lambda grid: (lambda x, y: ndimage.map_coordinates(grid, [np.asarray(y) / res, np.asarray(x) / res], order=1, mode="nearest"))
        if kind == "tone":
            if L.get("weight_from") is not None:
                dark = F.scalar(L["weight_from"]).at_many
            else:
                dark = at(ndimage.gaussian_filter(t, max(0.0, float(L.get("weight_blur", 2.0))) / res))
            g = float(L.get("weight_gamma", 1.0))
            wfun = lambda P, d: np.clip(dark(P[:, 0], P[:, 1]), 0, 1) ** g
        elif kind == "outer":
            lv = L.get("levels", [0.5])
            lv = [lv] if isinstance(lv, (int, float)) else lv
            thr = L.get("outer_above")
            thr = float(thr) if thr is not None else (float(min(lv)) if L.get("mode", "levels") != "edges" and len(lv) else 0.1)
            obj = ndimage.binary_fill_holes(t > thr)
            if obj.any() and not obj.all():
                far = at(np.where(obj, ndimage.distance_transform_edt(obj), ndimage.distance_transform_edt(~obj)) * res)
            else:
                far = lambda x, y: np.full(len(x), 1e9)
            reach, inner = max(0.05, float(L.get("outer_reach", 1.0))), float(np.clip(L.get("inner", 0.0), 0, 1))
            wfun = lambda P, d: inner + (1 - inner) * np.clip((2 * reach - far(P[:, 0], P[:, 1])) / reach, 0, 1)
        elif kind == "nib":
            na = math.radians(float(L.get("nib_angle", 45.0)))
            wfun = lambda P, d: np.abs(np.sin(np.arctan2(d[:, 1], d[:, 0]) - na))
        elif kind == "even":
            wfun = lambda P, d: np.ones(len(P))
        else:
            raise ValueError(f'outline weight {kind!r}: use "tone", "outer", "nib" or "even"')
        pen = getattr(F, "pen", 0.4)
        return [{"lines": _weighted(F, L, lines, wfun), "join_ok": None, "smoothed": True,
                 "join_dist": max(float(L.get("join_dist", 0.3)), 1.2 * pen)}]
    # outlines are not zig-zagged; only ends that practically touch get merged
    return [{"lines": lines, "join_ok": None, "join_dist": float(L.get("join_dist", 0.3))}]


def _weighted(F, L, lines, wfun):
    """Finished lines -> the same lines with a weight that changes along them.

    wfun(points, directions) gives the weight 0..1 at each point: 0 is one pen line, 1 is `width`
    mm edge to edge. Drawn solid (a centre pass, passes every 0.8 pen out from it, and a pass along
    each edge, each only where the line is wide enough for it) or as a wave of that width."""
    from scipy.ndimage import gaussian_filter1d
    pen = getattr(F, "pen", 0.4)
    hmax = max(0.0, (float(L.get("width", 1.2)) - pen) / 2)        # furthest a pen centre goes from the line
    taper = max(0.0, float(L.get("taper", 0.0)))
    as_wave = L.get("draw_as", "solid") == "wave"
    if as_wave:
        rate = _wave_rate(F, dict(L, wave_pitch=L.get("wave_pitch", 0.5)), 2.0)
        shape = L.get("waveform", "sine")
        if shape not in WAVEFORMS:
            raise ValueError(f"waveform {shape!r}: use one of {', '.join(WAVEFORMS)}")
        duty = F.scalar(L.get("pulse_width", 0.5)) if shape == "square" else None
    pitch = 0.8 * pen                                              # between solid passes
    out = []
    for l in lines:
        l = np.asarray(l, dtype=float)
        if len(l) < 2:
            continue
        closed = len(l) > 3 and float(np.hypot(*(l[0] - l[-1]))) < 1e-6
        cum = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(l, axis=0).T))])
        if cum[-1] <= 0:
            continue
        ds = 0.15
        if as_wave:                                  # at least a dozen points to every wave, so a tight sine is still round
            ds = float(np.clip(1.0 / (12.0 * max(float(np.max(rate(l[:, 0], l[:, 1]))), 1e-6)), 0.03, 0.15))
        n = max(2, int(round(cum[-1] / ds)))
        s = np.linspace(0, cum[-1], n + 1)
        step = cum[-1] / n
        pts = np.stack([np.interp(s, cum, l[:, 0]), np.interp(s, cum, l[:, 1])], axis=1)
        if closed:                                   # the direction at the seam looks across it
            d = np.roll(pts[:-1], -1, axis=0) - np.roll(pts[:-1], 1, axis=0)
            d = np.vstack([d, d[:1]])
        else:
            d = np.gradient(pts, axis=0)
        nrm = np.stack([-d[:, 1], d[:, 0]], axis=1)
        nrm /= np.linalg.norm(nrm, axis=1, keepdims=True) + 1e-12
        x, y = pts[:, 0], pts[:, 1]
        w = np.clip(wfun(pts, d), 0, 1)
        if len(w) > 4:                               # no sudden changes of weight
            w = gaussian_filter1d(w[:-1], 0.6 / step, mode="wrap") if closed else gaussian_filter1d(w, 0.6 / step, mode="nearest")
            w = np.append(w, w[0]) if closed else w
        if taper > 0 and not closed:
            e = np.clip(np.minimum(s, cum[-1] - s) / taper, 0, 1)
            w = w * e * e * (3 - 2 * e)
        half = hmax * w
        if not as_wave:
            passes = [(np.zeros(len(pts)), np.ones(len(pts), dtype=bool))]
            for j in range(1, int(max(0.0, hmax - 0.1 * pen) / pitch) + 1):      # fixed distances out from the centre
                for sg in (1.0, -1.0):                                            # (never more than 0.9 pen from the edge pass: no streaks)
                    passes.append((np.full(len(pts), sg * j * pitch), half > j * pitch + 0.1 * pen))
            for sg in (1.0, -1.0):                                                # the two edges follow the width
                passes.append((sg * half, half > 0.25 * pen))
            for off, keep in passes:
                P = pts + nrm * off[:, None]
                if keep.all():
                    if closed:
                        P[-1] = P[0]
                    out.append(P)
                else:
                    out.extend(_runs(P, keep))
            continue
        cyc = np.concatenate([[0], np.cumsum(rate(x, y)[:-1] * step)])
        if closed and cyc[-1] >= 0.75:               # a whole number of waves, so the loop closes on itself
            cyc *= max(1.0, round(cyc[-1])) / cyc[-1]
        if shape == "sine":
            wv = pts + nrm * (half * np.sin(2 * math.pi * cyc))[:, None]
        else:
            dv = duty.at_many(x, y) if duty is not None else 0.5
            u, f = _waveform(cyc, shape, dv)
            idx = np.arange(len(pts))
            at = lambda v: np.interp(u, idx, v)
            sw = at(half) * f
            wv = np.stack([at(x) + sw * at(nrm[:, 0]), at(y) + sw * at(nrm[:, 1])], axis=1)
        if closed:
            wv[-1] = wv[0]
        out.append(wv)
    return out


def perimeters(F, L):
    """walls that follow a section's edge: contours of a signed distance field stepped inwards.
    field   name of the signed-distance field (mm, negative inside); default "sdf", which the UI
            and fdm.py add next to a 3MF tone
    count   number of walls (default 2)
    width   wall spacing = extrusion width, mm (default: the pen / line width)
    offset  extra inset of the outermost wall, mm (default 0: its outer face is on the surface)
    order   "out_in" (default) or "in_out" """
    from skimage.measure import find_contours
    res = F.g.res
    name = L.get("field", "sdf")
    if isinstance(name, str) and name not in F.scalars:
        raise ValueError('the perimeters style needs a signed-distance field named "sdf": use a 3MF as the tone')
    d = F.scalar(name).raster()
    w = float(L.get("width") or getattr(F, "pen", 0.4))
    n = max(1, int(L.get("count", 2)))
    off = float(L.get("offset", 0.0))
    rings = []
    for i in range(n):
        lv = -(off + w / 2 + i * w)
        ring = []
        for c in find_contours(d, lv):
            if len(c) >= 4:
                ring.append(np.stack([c[:, 1] * res, c[:, 0] * res], axis=1))
        rings.append(ring)
    if L.get("order", "out_in") == "in_out":
        rings.reverse()
    # each wall is its own group so the walls keep their order; loops are never zig-zagged
    return [{"lines": r, "join_ok": None, "join_dist": 0.05} for r in rings if r]


def scan(F, L):
    """straight parallel lines over the whole page at a fixed spacing (laser raster lines:
    the shading comes from the laser power, not from the line density)"""
    W, H = F.g.W, F.g.H
    a = math.radians(float(L.get("angle", 0)))
    sep = max(0.02, float(L.get("sep", 0.12)))
    d = np.array([math.cos(a), math.sin(a)])
    n = np.array([-math.sin(a), math.cos(a)])
    corners = np.array([[0, 0], [W, 0], [0, H], [W, H]], float)
    tn, td = corners @ n, corners @ d
    lines = []
    for t in np.arange(tn.min() + sep / 2, tn.max(), sep):
        p0 = t * n + (td.min() - 1) * d
        v = (td.max() - td.min() + 2) * d
        lo, hi = 0.0, 1.0                                # Liang-Barsky clip to the page
        for pk, qk in ((-v[0], p0[0]), (v[0], W - p0[0]), (-v[1], p0[1]), (v[1], H - p0[1])):
            if abs(pk) < 1e-12:
                if qk < 0:
                    lo, hi = 1.0, 0.0
                continue
            r = qk / pk
            if pk < 0:
                lo = max(lo, r)
            else:
                hi = min(hi, r)
        if hi - lo > 1e-9:
            lines.append(np.array([p0 + lo * v, p0 + hi * v]))
    # no joins: the laser travels between lines with the beam off
    return [{"lines": lines, "join_ok": None, "join_dist": 0.0}]


def paths(F, L):
    """fixed polylines given in the recipe ("paths": [[[x, y], ...], ...]), e.g. labels"""
    lines = [np.asarray(pl, dtype=float) for pl in L.get("paths", []) if len(pl) >= 2]
    return [{"lines": lines, "join_ok": None, "join_dist": 0.0}]


def _pil_glyphs(text, px=96):
    """glyph outlines from Pillow's built-in font, for a recipe that carries none (the page
    sends its own, traced from any installed font). Same form as the page's: per character
    {"c", "a": advance, "p": [flat x, y, ...]} in 1/1000 em, y down from the baseline."""
    try:
        from PIL import Image, ImageDraw, ImageFont
        from skimage import measure
        font = ImageFont.load_default(size=px)
    except Exception:
        return [], []
    glyphs, seq, at = [], [], {}
    x0, y0 = 4 + int(px * 0.3), 4 + int(px * 1.1)
    for ch in text.replace("\n", " "):
        if ch not in at:
            at[ch] = len(glyphs)
            im = Image.new("L", (int(px * 1.8) + 8, int(px * 1.6) + 8), 0)
            ImageDraw.Draw(im).text((x0, y0), ch, font=font, fill=255, anchor="ls")
            loops = []
            for c in measure.find_contours(np.asarray(im, float) / 255.0, 0.5):
                c = measure.approximate_polygon(c, 0.12)
                if len(c) >= 4:
                    q = np.column_stack([c[:-1, 1] + 0.5 - x0, c[:-1, 0] + 0.5 - y0]) / px * 1000
                    loops.append([round(float(v)) for v in q.ravel()])
            glyphs.append({"c": ch, "a": round(font.getlength(ch) / px * 1000), "p": loops})
        seq.append(at[ch])
    return glyphs, seq


def _glyph_fill(loops, sp):
    """horizontal lines `sp` apart inside a character's outlines (even-odd), in em"""
    S = np.vstack([np.hstack([p, np.roll(p, -1, axis=0)]) for p in loops])
    x0, y0, x1, y1 = S.T
    out, flip = [], False
    for y in np.arange(min(y0.min(), y1.min()) + sp / 2, max(y0.max(), y1.max()), sp):
        m = (y0 <= y) != (y1 <= y)
        xs = np.sort(x0[m] + (y - y0[m]) * (x1[m] - x0[m]) / (y1[m] - y0[m]))
        row = [np.array([[xs[i], y], [xs[i + 1], y]]) for i in range(0, len(xs) - 1, 2) if xs[i + 1] - xs[i] > 1e-4]
        out += [r[::-1] for r in row[::-1]] if flip else row
        flip = not flip
    return out


def chars(F, L):
    """rows of characters over the whole page, the text repeated until it is full. Each
    character takes the tone under it, rounded to one of `steps` levels; the characters of a
    level come back as one group with that "level", which the laser burns at one power."""
    W, H = F.g.W, F.g.H
    none = [{"lines": [], "join_ok": None, "join_dist": 0.0}]
    raw, seq = L.get("glyphs"), L.get("seq")
    if not raw or not seq:
        raw, seq = _pil_glyphs(str(L.get("text") or "hatchlab "))
    size = max(0.3, float(L.get("size", 4)))
    draw = L.get("draw", "outline")
    fsp = max(0.04, float(L.get("fill_sep", 0.3))) / size
    tol = float(L.get("simplify", DEFAULT_CLEANUP["chars"]["simplify"])) / size
    G = []
    for g in raw:
        loops = [np.asarray(p, float).reshape(-1, 2) / 1000.0 for p in g.get("p", [])]
        loops = [p for p in loops if len(p) >= 3]
        mid = None
        if draw == "single":
            import centreline
            mid = centreline.glyph(loops, getattr(F, "pen", 0.4) / size)
            lines = mid["strokes"]
        else:
            lines = [] if draw == "fill" else [np.vstack([p, p[:1]]) for p in loops]
            if loops and draw in ("fill", "both"):
                lines += _glyph_fill(loops, fsp)
        lines = [simplify(ln, tol) for ln in lines]      # once per character, not once per copy of it on the page
        G.append((float(g.get("a", 0)) / 1000.0, loops, lines, mid))
    seq = np.array([int(i) for i in seq if 0 <= int(i) < len(G)], dtype=int)
    ink = np.array([bool(g[2]) for g in G])
    if not len(seq) or not ink[seq].any():
        return none
    adv = np.array([g[0] for g in G])
    lo = np.array([np.min(np.vstack(g[1]), axis=0) if g[1] else (0.0, 0.0) for g in G])
    hi = np.array([np.max(np.vstack(g[1]), axis=0) if g[1] else (0.0, 0.0) for g in G])
    shift = np.zeros(len(G))
    if L.get("mono"):                                    # one cell width, the character centred in it
        cell = float(adv[ink].max())
        shift, adv = (cell - adv) / 2, np.full(len(G), cell)
    asc = float(-lo[ink, 1].min())                       # the tallest character touches the top of its row
    lead = max(0.2, float(L.get("leading", 1.0))) * size
    step = np.maximum(adv * size + float(L.get("tracking", 0.0)) * size, 0.05 * size)
    a = math.radians(float(L.get("angle", 0)))
    d, n = np.array([math.cos(a), math.sin(a)]), np.array([-math.sin(a), math.cos(a)])
    corners = np.array([[0, 0], [W, 0], [0, H], [W, H]], float)
    tn, td = corners @ n, corners @ d
    span = float(td.max() - td.min())
    GI, U, V, ROW, ptr = [], [], [], [], 0
    m = int(span / float(step[seq].mean())) + 8
    for v in np.arange(tn.min() + asc * size, tn.max() + lead, lead):
        while True:                                      # the next characters of the text, enough to pass the end of the row
            gi = seq[(ptr + np.arange(m)) % len(seq)]
            x = np.concatenate([[0.0], np.cumsum(step[gi])[:-1]])
            end = x + adv[gi] * size
            if end[-1] > span or m > 200000:
                break
            m *= 2
        k = int(np.argmax(end > span + 1e-9)) if end[-1] > span + 1e-9 else len(gi)
        if k == 0:
            break
        gi, x = gi[:k], x[:k]
        if k > 1:                                        # spread the leftover so the row ends on the edge
            x = x + (span - end[k - 1]) * np.arange(k) / (k - 1)
        GI.append(gi)
        U.append(td.min() + x + shift[gi] * size)
        V.append(np.full(k, v))
        ROW.append(np.full(k, len(ROW)))
        ptr = (ptr + k) % len(seq)
    if not GI:
        return none
    GI, U, V, ROW = np.concatenate(GI), np.concatenate(U), np.concatenate(V), np.concatenate(ROW)
    at = lambda gx, gy: (U + size * gx)[:, None] * d + (V + size * gy)[:, None] * n       # em offsets from each character's origin -> page
    keep = ink[GI]
    for cx, cy in ((lo[GI, 0], lo[GI, 1]), (hi[GI, 0], lo[GI, 1]), (lo[GI, 0], hi[GI, 1]), (hi[GI, 0], hi[GI, 1])):
        P = at(cx, cy)                                   # whole characters only: every corner on the page
        keep &= (P[:, 0] >= -1e-6) & (P[:, 0] <= W + 1e-6) & (P[:, 1] >= -1e-6) & (P[:, 1] <= H + 1e-6)
    tone = F.scalar(L.get("tone", "tone"))
    mx, my = (lo[GI, 0] + hi[GI, 0]) / 2, (lo[GI, 1] + hi[GI, 1]) / 2
    qx, qy = (hi[GI, 0] - lo[GI, 0]) / 4, (hi[GI, 1] - lo[GI, 1]) / 4
    t = np.zeros(len(GI))
    for sx, sy in ((0, 0), (-1, -1), (1, -1), (-1, 1), (1, 1)):       # the tone under the character: its middle and four points around
        P = at(mx + sx * qx, my + sy * qy)
        t += np.clip(tone.at_many(np.clip(P[:, 0], 0, W), np.clip(P[:, 1], 0, H)), 0, 1)
    t /= 5
    keep &= t >= float(L.get("cutoff", 0.05))
    steps = max(2, int(L.get("steps", 6)))
    lv = np.rint(t * (steps - 1)).astype(int)
    org = at(np.zeros(len(GI)), np.zeros(len(GI)))
    if draw == "single" and L.get("join"):
        # joined-up writing: a run of characters next to each other on a row is one line. Each
        # character is entered at its point nearest to where the one before it ended. Each group holds
        # its tone level's part of every run, for the laser's one power per character (the way on to
        # the next character goes with the earlier one); "whole" holds the runs uncut, for anything
        # that draws the levels alike
        by, whole, run, part, pen_at = {}, [], [], [], [None]

        def close(nxt=None):
            if part:
                by.setdefault(int(lv[part[0][0]]), []).append(np.vstack([q for _, q in part] + ([nxt[:1]] if nxt is not None else [])))
                part.clear()

        def end():
            close()
            if run:
                whole.append(np.vstack(run))
                run.clear()
            pen_at[0] = None
        for i in range(len(GI)):
            ok = bool(keep[i]) and "edges" in (G[GI[i]][3] or {})
            if not ok or (run and ROW[i] != row):
                end()
            if not ok:
                continue
            come = None if pen_at[0] is None else ((pen_at[0] - org[i]) @ d / size, (pen_at[0] - org[i]) @ n / size)
            r = centreline.route(G[GI[i]][3], come, tol)
            if r is None:
                end()
                continue
            q = org[i] + size * (r[:, 0, None] * d + r[:, 1, None] * n)
            if part and lv[i] != lv[part[0][0]]:
                close(q)
            run.append(q)
            part.append((i, q))
            pen_at[0], row = q[-1], ROW[i]
        end()
        groups = [{"lines": by[k], "join_ok": None, "join_dist": 0.0, "level": k / (steps - 1), "simplified": True} for k in sorted(by)]
        if groups:
            groups[0]["whole"] = whole
        return groups or none
    groups = []
    for k in range(steps):
        lines = []
        for g in np.unique(GI[keep & (lv == k)]):
            O = org[keep & (lv == k) & (GI == g)]
            for ln in G[g][2]:
                lines += list(O[:, None, :] + size * (ln[None, :, 0, None] * d + ln[None, :, 1, None] * n))
        if lines:
            groups.append({"lines": lines, "join_ok": None, "join_dist": 0.0, "level": k / (steps - 1), "simplified": True})
    return groups or none


STYLES = {"crosshatch": crosshatch, "spacing": spacing, "flow": flow, "wave": wave,
          "intaglio": intaglio, "hilbert": hilbert, "reaction": reaction,
          "voronoi": voronoi, "stochastic": stochastic, "flowfield": flowfield, "truchet": truchet,
          "spiral": spiral, "contours": contours, "scan": scan, "paths": paths, "chars": chars,
          "outline": outline, "perimeters": perimeters}

DEFAULT_CLEANUP = {"outline": {"smooth": 0.3, "min_len": 2.0}, "perimeters": {"smooth": 0.2, "min_len": 1.5}, "reaction": {"smooth": 0.3, "min_len": 1.0},
                   "voronoi": {"simplify": 0.0}, "stochastic": {"simplify": 0.02},
                   "contours": {"smooth": 0.3, "min_len": 1.0}, "chars": {"simplify": 0.02}}
DEFAULT_TONE = {"outline": {"t_blur": 0.5}}


# --------------------------------------------------------------------------- helpers
def _max(f):
    return f.const if f.const is not None else float(np.max(f.raster()))


def _typ(f):
    return f.const if f.const is not None else float(np.median(f.raster()))


def _resample(pts, ds):
    d = np.hypot(*np.diff(pts, axis=0).T)
    cum = np.concatenate([[0], np.cumsum(d)])
    if cum[-1] < ds:
        return pts
    t = np.arange(0, cum[-1], ds)
    return np.stack([np.interp(t, cum, pts[:, 0]), np.interp(t, cum, pts[:, 1])], axis=1)


def _runs(pts, keep):
    out, start = [], None
    for i, k in enumerate(keep):
        if k and start is None:
            start = i
        elif not k and start is not None:
            if i - start > 2:
                out.append(pts[start:i])
            start = None
    if start is not None and len(pts) - start > 2:
        out.append(pts[start:])
    return out
