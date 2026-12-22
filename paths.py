"""Path clean-up for a pen plotter whose every lift costs ~1 s (0.5 s up + 0.5 s down).

simplify   Ramer-Douglas-Peucker, so the G-code stays small
optimise   greedy nearest-end ordering with reversal; joins the next line onto the
           current stroke (pen stays down) when the gap is short and the joining
           segment stays where ink is allowed -> zig-zag hatching
"""
import math

import numpy as np


def simplify(pts, tol):
    if len(pts) < 3 or tol <= 0:
        return pts
    keep = np.zeros(len(pts), dtype=bool)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        if b <= a + 1:
            continue
        p, q = pts[a], pts[b]
        seg = q - p
        L = math.hypot(*seg)
        mid = pts[a + 1:b]
        if L < 1e-12:
            d = np.hypot(*(mid - p).T)
        else:
            d = np.abs(seg[0] * (mid[:, 1] - p[1]) - seg[1] * (mid[:, 0] - p[0])) / L
        i = int(np.argmax(d))
        if d[i] > tol:
            k = a + 1 + i
            keep[k] = True
            stack.append((a, k))
            stack.append((k, b))
    return pts[keep]


def smooth(pts, sigma_mm, ds=0.2):
    """Gaussian smoothing along the line; closed loops stay closed, open ends stay put"""
    from scipy.ndimage import gaussian_filter1d
    if sigma_mm <= 0 or len(pts) < 4:
        return pts
    closed = np.hypot(*(pts[0] - pts[-1])) < 1e-6
    d = np.hypot(*np.diff(pts, axis=0).T)
    cum = np.concatenate([[0], np.cumsum(d)])
    if cum[-1] < 3 * ds:
        return pts
    t = np.arange(0, cum[-1], ds)
    if not closed:
        t = np.append(t, cum[-1])
    r = np.stack([np.interp(t, cum, pts[:, 0]), np.interp(t, cum, pts[:, 1])], axis=1)
    sig = sigma_mm / ds
    if closed:
        r = gaussian_filter1d(r, sig, axis=0, mode="wrap")
        return np.vstack([r, r[:1]])
    e0, e1 = r[0].copy(), r[-1].copy()
    r = gaussian_filter1d(r, sig, axis=0, mode="nearest")
    r[0], r[-1] = e0, e1
    return r


def length(pts):
    return float(np.sum(np.hypot(*np.diff(pts, axis=0).T))) if len(pts) > 1 else 0.0


def along(p, q, ok, step=0.25):
    """ok(x, y) holds at every sample along p->q"""
    if ok is None:
        return True
    n = max(2, int(math.hypot(q[0] - p[0], q[1] - p[1]) / step))
    for t in np.linspace(0, 1, n):
        if not ok(p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t):
            return False
    return True


def turnaround(p, q, tangent, max_gap, ok=None, max_cos=0.6):
    """a zig-zag join: short (<= max_gap at that spot), roughly square to the line it
    leaves (so it does not cut back across the hatching) and inside the ink region"""
    gx, gy = q[0] - p[0], q[1] - p[1]
    g = math.hypot(gx, gy)
    if g > max_gap:
        return False
    if g > 1e-6 and tangent is not None:
        if abs(gx * tangent[0] + gy * tangent[1]) / g > max_cos:
            return False
    return along(p, q, ok)


def optimise(lines, join_dist, join_ok=None, start=(0.0, 0.0), joins=None):
    """returns strokes (each an (N,2) array drawn with the pen down).
    join_dist: upper bound for any join (mm); join_ok(p, q, tangent) -> bool decides.
    joins: a list that receives every gap drawn across, as (from, to) points"""
    lines = [l for l in lines if len(l) >= 2]
    if not lines:
        return []
    n = len(lines)
    starts = np.array([l[0] for l in lines])
    ends = np.array([l[-1] for l in lines])
    used = np.zeros(n, dtype=bool)
    cur = np.asarray(start, dtype=float)
    strokes, stroke = [], None
    big = n > 400                   # many lines: find the nearest free end with a KD-tree, not a full scan
    if big:
        from scipy.spatial import cKDTree
        both = np.vstack([starts, ends])            # point j < n is a start, j >= n the end of line j - n
        live = np.arange(2 * n)
        tree, dead = cKDTree(both), 0

    def nearest():
        """(line, reversed, gap) of the closest unused end: starts win ties, then the lowest line"""
        nonlocal tree, live, dead
        if dead > 0.5 * len(live) and len(live) > 64:           # drop used ends from the tree now and then
            live = live[~used[live % n]]
            tree, dead = cKDTree(both[live]), 0
        k = 8
        while True:
            k = min(k, len(live))
            d, j = tree.query(cur, k=k)
            d, j = np.atleast_1d(d), live[np.atleast_1d(j)]
            free = ~used[j % n]
            if free.any() and (k == len(live) or d[free][0] < d[-1]):   # nothing beyond k can tie the winner
                d, j = d[free], j[free]
                tie = j[d <= d[0] + 1e-12]
                st = tie[tie < n]
                w = int(st.min()) if len(st) else int(tie.min())
                return w % n, w >= n, float(d[0])
            if k == len(live):
                raise RuntimeError("optimise: no free line left")
            k *= 4

    for _ in range(n):
        if big:
            i, rev, gap = nearest()
            dead += 2
        else:
            ds = np.hypot(*(starts - cur).T)
            de = np.hypot(*(ends - cur).T)
            ds[used] = np.inf
            de[used] = np.inf
            i_s, i_e = int(np.argmin(ds)), int(np.argmin(de))
            if ds[i_s] <= de[i_e]:
                i, rev, gap = i_s, False, ds[i_s]
            else:
                i, rev, gap = i_e, True, de[i_e]
        used[i] = True
        seg = lines[i][::-1] if rev else lines[i]
        tan = None
        if stroke is not None:
            last = stroke[-1]
            if len(last) >= 2:
                tx, ty = last[-1] - last[-2]
                tl = math.hypot(tx, ty) or 1.0
                tan = (tx / tl, ty / tl)
        if stroke is not None and gap <= join_dist and (join_ok is None or join_ok(cur, seg[0], tan)):
            if joins is not None and gap > 1e-9:
                joins.append((np.array(cur, dtype=float), np.array(seg[0], dtype=float)))
            stroke.append(seg)                      # pen stays down across the gap
        else:
            if stroke is not None:
                strokes.append(np.concatenate(stroke))
            stroke = [seg]
        cur = seg[-1]
    strokes.append(np.concatenate(stroke))
    return strokes


def stats(strokes, start=(0.0, 0.0), draw_mm_min=2000, travel_mm_min=6000, lift_s=1.3):
    draw = sum(float(np.sum(np.hypot(*np.diff(s, axis=0).T))) for s in strokes)
    travel, cur = 0.0, np.asarray(start, float)
    for s in strokes:
        travel += math.hypot(*(s[0] - cur))
        cur = s[-1]
    t = draw / draw_mm_min * 60 + travel / travel_mm_min * 60 + len(strokes) * lift_s
    return {"strokes": len(strokes), "draw_m": round(draw / 1000, 2),
            "travel_m": round(travel / 1000, 2), "minutes": round(t / 60, 1)}
