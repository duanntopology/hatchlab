"""Composition: masks, arrays and clipping, applied to any style's lines.

mask (per layer): a list of shapes; lines are kept inside the union of the "include"
shapes (everywhere if there are none) and outside every "exclude" shape.
Each shape has "stage": "object" (default: cuts the motif before the array copies it, so
it travels with every copy) or "page" (a fixed region applied after copying).
    {"type": "rect",    "x", "y", "w", "h", "rot": 0, "mode": "include" | "exclude"}
    {"type": "ellipse", "x", "y", "w", "h", "rot": 0, "mode": ...}       (x, y = top-left)
    {"type": "polygon", "points": [[x, y], ...], "mode": ...}
    {"type": "image",   "image": "file.png", "place": {...}, "threshold": 0.5,
                        "invert": false, "mode": ...}      inside where darkness > threshold

array (per layer): copies of the layer's lines
    {"type": "grid",  "nx": 3, "ny": 2, "dx": 40, "dy": 40, "stagger": 0}   stagger: 0..1 of dx
                                                                            on odd rows
    {"type": "polar", "n": 8, "cx": 50, "cy": 50, "span": 360, "rotate": true}
"""
import math

import numpy as np


# ------------------------------------------------------------------ shapes
def _rect_local(sh, xs, ys):
    x0, y0 = float(sh.get("x", 0)), float(sh.get("y", 0))
    w, h = max(1e-6, float(sh.get("w", 10))), max(1e-6, float(sh.get("h", 10)))
    cx, cy = x0 + w / 2, y0 + h / 2
    r = math.radians(-float(sh.get("rot", 0)))
    dx, dy = xs - cx, ys - cy
    return dx * math.cos(r) - dy * math.sin(r), dx * math.sin(r) + dy * math.cos(r), w, h


def _inside_shape(sh, xs, ys, F):
    t = sh.get("type", "rect")
    if t == "rect":
        lx, ly, w, h = _rect_local(sh, xs, ys)
        return (np.abs(lx) <= w / 2) & (np.abs(ly) <= h / 2)
    if t == "ellipse":
        lx, ly, w, h = _rect_local(sh, xs, ys)
        return (lx / (w / 2)) ** 2 + (ly / (h / 2)) ** 2 <= 1.0
    if t == "polygon":
        P = np.asarray(sh.get("points", []), dtype=float)
        if len(P) < 3:
            return np.zeros_like(xs, dtype=bool)
        inside = np.zeros_like(xs, dtype=bool)
        j = len(P) - 1
        for i in range(len(P)):                      # even-odd ray casting
            xi, yi = P[i]
            xj, yj = P[j]
            crosses = ((yi > ys) != (yj > ys)) & (xs < (xj - xi) * (ys - yi) / ((yj - yi) + 1e-12) + xi)
            inside ^= crosses
            j = i
        return inside
    if t == "image":
        spec = {k: v for k, v in sh.items() if k in ("image", "place", "gamma", "contrast", "brightness", "invert", "blur")}
        fld = F.scalar(spec)
        r = fld.raster()
        from scipy.ndimage import map_coordinates
        v = map_coordinates(r, [ys / F.g.res, xs / F.g.res], order=1, mode="nearest")
        return v > float(sh.get("threshold", 0.5))
    raise ValueError(f"unknown mask shape {t}")


def build_mask(shapes, F):
    """returns inside(xs, ys) -> bool array, or None when there is no mask"""
    shapes = [s for s in (shapes or []) if s.get("enabled", True)]
    if not shapes:
        return None
    inc = [s for s in shapes if s.get("mode", "include") == "include"]
    exc = [s for s in shapes if s.get("mode", "include") == "exclude"]

    def inside(xs, ys):
        xs = np.asarray(xs, dtype=float)
        ys = np.asarray(ys, dtype=float)
        ok = np.zeros_like(xs, dtype=bool) if inc else np.ones_like(xs, dtype=bool)
        for s in inc:
            ok |= _inside_shape(s, xs, ys, F)
        for s in exc:
            ok &= ~_inside_shape(s, xs, ys, F)
        return ok
    return inside


def point_ok(inside):
    if inside is None:
        return None
    return lambda x, y: bool(inside(np.array([x]), np.array([y]))[0])


# ------------------------------------------------------------------ clipping
def _densify(l, ds):
    seg = np.hypot(*np.diff(l, axis=0).T)
    k = np.maximum(1, np.ceil(seg / ds).astype(int))
    idx = np.repeat(np.arange(len(seg)), k)
    j = np.arange(k.sum()) - np.repeat(np.cumsum(k) - k, k) + 1
    t = (j / k[idx])[:, None]
    return np.vstack([l[:1], l[idx] + (l[idx + 1] - l[idx]) * t])


def clip(lines, inside, ds=0.25, refine=7):
    """cut lines where they leave the region; cut points found by bisection"""
    if inside is None:
        return lines
    out = []
    for l in lines:
        l = np.asarray(l, dtype=float)
        if len(l) < 2:
            continue
        P = _densify(l, ds)                          # a thin region can't slip between vertices
        ins = inside(P[:, 0], P[:, 1])
        if ins.all():
            out.append(P)
            continue
        if not ins.any():
            continue
        ch = np.nonzero(ins[1:] != ins[:-1])[0]      # crossings between i and i+1
        # bisect all crossings together
        A, B = P[ch].copy(), P[ch + 1].copy()
        side = ins[ch]
        for _ in range(refine):
            M = (A + B) / 2
            mi = inside(M[:, 0], M[:, 1]) == side
            A[mi] = M[mi]
            B[~mi] = M[~mi]
        E = (A + B) / 2
        if ins[0]:
            head, s0, open_ = P[0], 1, True
        else:
            head, s0, open_ = None, 0, False
        for n, i in enumerate(ch):
            if ins[i]:                               # leaving between i and i+1
                if open_:
                    pts = np.vstack([head[None], P[s0:i + 1], E[n][None]])
                    if len(pts) >= 2:
                        out.append(pts)
                open_ = False
            else:                                    # entering between i and i+1
                head, s0, open_ = E[n], i + 1, True
        if open_:
            pts = np.vstack([head[None], P[s0:]])
            if len(pts) >= 2:
                out.append(pts)
    return out


def page_inside(W, H):
    return lambda xs, ys: (xs >= 0) & (xs <= W) & (ys >= 0) & (ys <= H)


# ------------------------------------------------------------------ arrays
def transforms(spec):
    """list of 2x3 matrices [[a, b, e], [c, d, f]] (x' = a x + b y + e, y' = c x + d y + f)"""
    I = np.array([[1.0, 0, 0], [0, 1.0, 0]])
    if not spec or spec.get("type", "none") == "none":
        return [I]
    if spec["type"] == "grid":
        nx, ny = max(1, int(spec.get("nx", 2))), max(1, int(spec.get("ny", 1)))
        dx, dy = float(spec.get("dx", 30)), float(spec.get("dy", 30))
        stag = float(spec.get("stagger", 0))
        out = []
        for j in range(ny):
            for i in range(nx):
                M = I.copy()
                M[0, 2] = i * dx + (stag * dx if j % 2 else 0.0)
                M[1, 2] = j * dy
                out.append(M)
        return out
    if spec["type"] == "polar":
        n = max(1, int(spec.get("n", 6)))
        cx, cy = float(spec.get("cx", 50)), float(spec.get("cy", 50))
        span = math.radians(float(spec.get("span", 360)))
        step = span / n if abs(span - 2 * math.pi) < 1e-6 else span / max(1, n - 1)
        rot = spec.get("rotate", True)
        out = []
        for k in range(n):
            a = k * step
            c, s = math.cos(a), math.sin(a)
            if rot:                                       # rotate the copy about the centre
                M = np.array([[c, -s, cx - c * cx + s * cy], [s, c, cy - s * cx - c * cy]])
            else:                                         # move it around, keep orientation
                M = I.copy()
                ref = spec.get("ref")                     # point that travels the circle
                rx, ry = (float(ref[0]), float(ref[1])) if ref else (cx + 1.0, cy)
                nx_ = cx + c * (rx - cx) - s * (ry - cy)
                ny_ = cy + s * (rx - cx) + c * (ry - cy)
                M[0, 2], M[1, 2] = nx_ - rx, ny_ - ry
            out.append(M)
        return out
    raise ValueError(f"unknown array type {spec['type']}")


def apply(M, pts):
    pts = np.asarray(pts, dtype=float)
    return pts @ M[:, :2].T + M[:, 2]


def inverse(M):
    A = M[:, :2]
    Ai = np.linalg.inv(A)
    return np.hstack([Ai, (-Ai @ M[:, 2])[:, None]])
