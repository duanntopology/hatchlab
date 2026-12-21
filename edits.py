"""Hand edits on a layer's finished strokes, stored in the recipe so they survive re-renders.

A layer's "edits" is a list of operations, applied in order to the strokes the style made
(after clipping and ordering, before laser power):

  {"op": "delete",    "at": [x, y], "tol": 2}     remove the stroke nearest that point (within tol mm)
  {"op": "delete_in", "poly": [[x, y], ...]}      remove every stroke that enters the polygon
  {"op": "erase",     "pts": [[x, y], ...], "r": 1.5}
                                                  cut away every part of every stroke within r mm
                                                  of the brush path (strokes split where cut)
  {"op": "add",       "pts": [[x, y], ...]}       a stroke drawn by hand

Everything is geometric (points in page mm), never stroke numbers, so an edit still means the
same place after the layer is re-generated with other settings. Pure numpy.
"""
import numpy as np

_STEP = 0.25           # mm: how finely strokes are sampled for the lasso and the eraser


def _seg_dist(P, A, B):
    """distance from every point P (n,2) to the segments A->B (m,2): (n,m)"""
    AB = B - A
    L2 = np.maximum((AB ** 2).sum(1), 1e-18)
    t = np.clip(((P[:, None, :] - A[None]) * AB[None]).sum(2) / L2[None], 0, 1)
    Q = A[None] + t[..., None] * AB[None]
    return np.hypot(*(P[:, None, :] - Q).transpose(2, 0, 1))


def _dist_to_path(P, path):
    """distance from points P (n,2) to a polyline (or a single point)"""
    path = np.asarray(path, float).reshape(-1, 2)
    if len(path) == 1:
        return np.hypot(*(P - path[0]).T)
    out = np.full(len(P), np.inf)
    for i in range(0, len(P), 4000):                      # bounded memory
        out[i:i + 4000] = _seg_dist(P[i:i + 4000], path[:-1], path[1:]).min(1)
    return out


def _densify(s, step):
    """the stroke's points plus extra ones so no gap exceeds step; returns (points, t) where t is
    the arc position of each, for splitting"""
    s = np.asarray(s, float)
    seg = np.diff(s, axis=0)
    ln = np.hypot(seg[:, 0], seg[:, 1])
    k = np.maximum(1, np.ceil(ln / step).astype(int))
    idx = np.repeat(np.arange(len(seg)), k)
    j = np.arange(k.sum()) - np.repeat(np.cumsum(k) - k, k)
    P = s[idx] + seg[idx] * (j / k[idx])[:, None]
    return np.vstack([P, s[-1:]])


def _inside(P, poly):
    """even-odd point in polygon, vectorised over P"""
    poly = np.asarray(poly, float)
    x, y = P[:, 0], P[:, 1]
    inside = np.zeros(len(P), bool)
    xj, yj = poly[-1]
    for xi, yi in poly:
        c = ((yi > y) != (yj > y)) & (x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-18) + xi)
        inside ^= c
        xj, yj = xi, yi
    return inside


def _bbox(a):
    return a[:, 0].min(), a[:, 1].min(), a[:, 0].max(), a[:, 1].max()


def _near(bb, box, pad):
    return not (bb[2] < box[0] - pad or bb[0] > box[2] + pad or bb[3] < box[1] - pad or bb[1] > box[3] + pad)


def _simplify_run(P, tol=0.02):
    """drop the sampling points again where the run is straight (keeps the ends)"""
    if len(P) <= 2:
        return P
    keep = [0]
    for i in range(1, len(P) - 1):
        a, b, c = P[keep[-1]], P[i], P[i + 1]
        ab, ac = b - a, c - a
        if abs(ab[0] * ac[1] - ab[1] * ac[0]) / max(np.hypot(*ac), 1e-12) > tol:
            keep.append(i)
    keep.append(len(P) - 1)
    return P[keep]


def apply(strokes, edits):
    """strokes: list of (n,2) arrays. Returns the edited list (new arrays where changed)."""
    S = [np.asarray(s, float) for s in strokes if len(s) >= 2]
    for e in edits or []:
        op = e.get("op")
        if op == "delete":
            p = np.asarray(e["at"], float).reshape(1, 2)
            tol = float(e.get("tol", 2.0))
            best, bi = np.inf, -1
            for i, s in enumerate(S):
                bb = _bbox(s)
                if not _near(bb, (p[0, 0], p[0, 1], p[0, 0], p[0, 1]), min(tol, best)):
                    continue
                d = float(_dist_to_path(p, s)[0])
                if d < best:
                    best, bi = d, i
            if bi >= 0 and best <= tol:
                del S[bi]
        elif op == "delete_in":
            poly = np.asarray(e["poly"], float)
            if len(poly) < 3:
                continue
            box = _bbox(poly)
            S = [s for s in S if not (_near(_bbox(s), box, 0) and _inside(_densify(s, _STEP), poly).any())]
        elif op == "erase":
            path = np.asarray(e["pts"], float).reshape(-1, 2)
            r = float(e.get("r", 1.5))
            if not len(path):
                continue
            box = _bbox(path)
            step = min(_STEP, r / 3)
            out = []
            for s in S:
                if not _near(_bbox(s), box, r):
                    out.append(s)
                    continue
                P = _densify(s, step)
                keep = _dist_to_path(P, path) > r
                if keep.all():
                    out.append(s)
                    continue
                # runs of kept points become strokes
                edges = np.flatnonzero(np.diff(np.r_[0, keep.astype(int), 0]))
                for a, b in zip(edges[::2], edges[1::2]):
                    if b - a >= 2:
                        out.append(_simplify_run(P[a:b]))
            S = out
        elif op == "add":
            pts = np.asarray(e.get("pts", []), float).reshape(-1, 2)
            if len(pts) >= 2:
                S.append(pts)
    return S
