"""Fit polylines with straight lines and circular arcs.

fit(pts, tol) -> list of segments after the first point:
    ("L", (x, y))
    ("A", (x, y), (cx, cy), r, cross, sweep)
        cross > 0: the arc turns in the +angle direction of the input coordinates
                   (SVG sweep-flag 1; after the machine's Y flip that is G2, clockwise)
        sweep: absolute sweep angle in radians

Greedy: from each start point, grow the run of points as far as one circle fits every
point within `tol`, turning one way only and sweeping less than ~340 degrees.
Runs that are too short, too straight (huge radius) or too tight stay as lines.
"""
import math

import numpy as np


def _circle(a, b, c):
    ax, ay = a
    bx, by = b
    cx, cy = c
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-12:
        return None
    a2, b2, c2 = ax * ax + ay * ay, bx * bx + by * by, cx * cx + cy * cy
    ux = (a2 * (by - cy) + b2 * (cy - ay) + c2 * (ay - by)) / d
    uy = (a2 * (cx - bx) + b2 * (ax - cx) + c2 * (bx - ax)) / d
    return ux, uy, math.hypot(ax - ux, ay - uy)


def _arc_ok(P, i, j, tol, rmin, rmax):
    """circle through P[i], P[mid], P[j] fitting all of P[i..j]; returns arc tuple or None"""
    m = (i + j) // 2
    c = _circle(P[i], P[m], P[j])
    if c is None:
        return None
    cx, cy, r = c
    if r < rmin or r > rmax:
        return None
    seg = P[i:j + 1]
    d = np.hypot(seg[:, 0] - cx, seg[:, 1] - cy)
    if np.max(np.abs(d - r)) > tol:
        return None
    ang = np.arctan2(seg[:, 1] - cy, seg[:, 0] - cx)
    step = np.diff(ang)
    step = (step + np.pi) % (2 * np.pi) - np.pi                  # wrap to (-pi, pi]
    if np.all(step > 0):
        cross = 1
    elif np.all(step < 0):
        cross = -1
    else:
        return None                                             # changes direction
    sweep = float(abs(np.sum(step)))
    if sweep > math.radians(340):
        return None
    # chords must also stay within tol of the arc (sparse points could bulge)
    half = np.abs(step) / 2
    if np.max(r * (1 - np.cos(half))) > max(tol, 1e-9) * 4:
        return None
    return (cx, cy, r, cross, sweep)


def _line_ok(P, i, j, tol):
    a, b = P[i], P[j]
    v = b - a
    L = math.hypot(*v)
    seg = P[i:j + 1]
    if L < 1e-9:
        return bool(np.max(np.hypot(*(seg - a).T)) <= tol)
    d = np.abs(v[0] * (seg[:, 1] - a[1]) - v[1] * (seg[:, 0] - a[0])) / L
    if np.max(d) > tol:
        return False
    t = ((seg - a) @ v) / (L * L)                                # no doubling back
    return bool(np.all(np.diff(t) >= -1e-9))


def _grow(ok, i, n, first):
    """largest j >= first with ok(j), assuming ok is (nearly) monotone; None if ok(first) fails"""
    if first > n - 1 or not ok(first):
        return None
    lo, step, hi = first, 2, None
    while True:
        cand = min(n - 1, lo + step)
        if cand == lo:
            return lo
        if ok(cand):
            lo = cand
            if cand == n - 1:
                return lo
            step *= 2
        else:
            hi = cand
            break
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if ok(mid):
            lo = mid
        else:
            hi = mid
    return lo


def fit(pts, tol=0.02, min_pts=4, rmin=0.2, rmax=2000.0):
    """lines where the points are straight, arcs where they lie on a circle"""
    P = np.asarray(pts, dtype=float)
    n = len(P)
    out = []
    i = 0
    while i < n - 1:
        jl = _grow(lambda j: _line_ok(P, i, j, tol), i, n, i + 1)
        ja = _grow(lambda j: _arc_ok(P, i, j, tol, rmin, rmax) is not None, i, n, i + min_pts - 1)
        if ja is not None and ja > (jl or 0):
            cx, cy, r, cross, sweep = _arc_ok(P, i, ja, tol, rmin, rmax)
            out.append(("A", (P[ja, 0], P[ja, 1]), (cx, cy), r, cross, sweep))
            i = ja
        else:
            j = jl or i + 1
            out.append(("L", (P[j, 0], P[j, 1])))
            i = j
    return out


def svg_d(pts, segs):
    """SVG path data for a fitted stroke"""
    x0, y0 = pts[0]
    d = [f"M{x0:.3f} {y0:.3f}"]
    for s in segs:
        x, y = s[1]
        if s[0] == "L":
            d.append(f"L{x:.3f} {y:.3f}")
        else:
            _, _, _, r, cross, sweep = s
            large = 1 if sweep > math.pi else 0
            d.append(f"A{r:.3f} {r:.3f} 0 {large} {1 if cross > 0 else 0} {x:.3f} {y:.3f}")
    return " ".join(d)


def sample(pts, segs, ds=0.2):
    """turn a fitted stroke back into points (for checking the fit)"""
    out = [np.asarray(pts[0], float)]
    cur = out[0]
    for s in segs:
        end = np.asarray(s[1], float)
        if s[0] == "L":
            out.append(end)
        else:
            _, _, (cx, cy), r, cross, sweep = s
            a0 = math.atan2(cur[1] - cy, cur[0] - cx)
            k = max(2, int(r * sweep / ds))
            for t in np.linspace(0, 1, k)[1:]:
                a = a0 + cross * sweep * t
                out.append(np.array([cx + r * math.cos(a), cy + r * math.sin(a)]))
        cur = end
    return np.array(out)
