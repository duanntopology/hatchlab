"""Voronoi seeds and cells for the `voronoi` style: where the points go, and what is drawn from them.

Placement ("place"): tone | random | hex | radial | rings | spiral | noise. Relaxation (weighted
Lloyd) then pulls the points towards the dark parts of the tone by `gradient` (0 = keep the pattern,
1 = density follows tone). `stretch` / `stretch_angle` make the cells long in one direction.
`veins` (a field, dark lines on light) puts a pair of seeds either side of every vein, so cell
walls run along it.

Drawn as ("render"): cells (the shared walls), holes (every cell inset and rounded: a web of
double lines; `fill` packs each hole with rings), or the stipple renders in styles.py.
"""
import math

import numpy as np

GOLDEN = math.pi * (3 - math.sqrt(5))


# ----------------------------------------------------------------------------- small geometry
def _clip_halfplane(poly, a, b, c):
    """keep the part of a convex polygon where a*x + b*y <= c"""
    if len(poly) == 0:
        return poly
    d = poly[:, 0] * a + poly[:, 1] * b - c
    out = []
    n = len(poly)
    for i in range(n):
        j = (i + 1) % n
        if d[i] <= 0:
            out.append(poly[i])
        if (d[i] < 0) != (d[j] < 0) and d[i] != d[j]:
            t = d[i] / (d[i] - d[j])
            out.append(poly[i] + t * (poly[j] - poly[i]))
    return np.array(out) if len(out) >= 3 else np.zeros((0, 2))


def _clip_rect(poly, W, H):
    for a, b, c in ((-1, 0, 0), (1, 0, W), (0, -1, 0), (0, 1, H)):
        poly = _clip_halfplane(poly, a, b, c)
    return poly


def _ccw(poly):
    x, y = poly[:, 0], poly[:, 1]
    return poly if np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y) > 0 else poly[::-1]


def _inset(poly, d):
    """a convex polygon moved inwards by d (empty when it vanishes)"""
    poly = _ccw(poly)
    out = poly
    n = len(poly)
    for i in range(n):
        p, q = poly[i], poly[(i + 1) % n]
        e = q - p
        ln = math.hypot(e[0], e[1])
        if ln < 1e-9:
            continue
        nx, ny = e[1] / ln, -e[0] / ln                     # outward normal of a ccw polygon
        out = _clip_halfplane(out, nx, ny, nx * p[0] + ny * p[1] - d)
        if len(out) == 0:
            break
    return out


def _rounded(poly, r, step=0.25):
    """a convex polygon grown by r with arcs at the corners (use on a polygon inset by r more)"""
    poly = _ccw(poly)
    n = len(poly)
    pts = []
    for i in range(n):
        p0, p1, p2 = poly[i - 1], poly[i], poly[(i + 1) % n]
        a0 = math.atan2((p1 - p0)[1], (p1 - p0)[0]) - math.pi / 2  # outward normals of the two edges
        a1 = math.atan2((p2 - p1)[1], (p2 - p1)[0]) - math.pi / 2
        while a1 < a0:
            a1 += 2 * math.pi
        k = max(1, int(math.ceil((a1 - a0) * r / step)))
        for t in np.linspace(a0, a1, k + 1):
            pts.append((p1[0] + r * math.cos(t), p1[1] + r * math.sin(t)))
    pts.append(pts[0])
    return np.array(pts)


def _area(poly):
    x, y = poly[:, 0], poly[:, 1]
    return 0.5 * abs(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def hole(poly, web, r):
    """the outline of one hole: the cell inset by half the web, corners rounded by r"""
    if r > 0.02:
        core = _inset(poly, web / 2 + r)
        if len(core) >= 3 and _area(core) > 1e-3:
            return _rounded(core, r)
        r = 0
    core = _inset(poly, web / 2)
    if len(core) < 3 or _area(core) < 1e-3:
        return None
    return np.vstack([core, core[:1]])


# ----------------------------------------------------------------------------- placement
def _metric(L):
    """page <-> the space the cells are round in. Cells come out `stretch` times longer along the angle."""
    s = max(0.2, float(L.get("stretch", 1.0) or 1.0))
    a = math.radians(float(L.get("stretch_angle", 0.0) or 0.0))
    c, sn = math.cos(a), math.sin(a)
    R = np.array([[c, sn], [-sn, c]])                       # page -> along / across
    S = np.diag([1 / math.sqrt(s), math.sqrt(s)])           # area-preserving
    T = S @ R
    return T, np.linalg.inv(T)


def _pattern(place, n, lo, hi, centre, L, rng):
    """about n points per page-area, laid over the box lo..hi (metric space) around `centre`"""
    (x0, y0), (x1, y1) = lo, hi
    area = float(L["_area"])
    s = math.sqrt(area / max(n, 1))                         # mean spacing
    jit = float(L.get("jitter", 0.0) or 0.0)
    Rmax = max(math.hypot(x - centre[0], y - centre[1]) for x in (x0, x1) for y in (y0, y1))
    if place == "random":
        m = int(n * (x1 - x0) * (y1 - y0) / area)
        P = np.stack([rng.uniform(x0, x1, m), rng.uniform(y0, y1, m)], axis=1)
    elif place in ("hex", "noise"):
        a = s * math.sqrt(2 / math.sqrt(3))
        rows = np.arange(y0, y1 + a, a * math.sqrt(3) / 2)
        P = np.concatenate([np.stack([np.arange(x0 + (a / 2 if i % 2 else 0), x1 + a, a), np.full(len(np.arange(x0 + (a / 2 if i % 2 else 0), x1 + a, a)), y)], axis=1)
                            for i, y in enumerate(rows)])
    elif place == "rings":
        out = [np.array([centre])]
        for i, r in enumerate(np.arange(s, Rmax + s, s)):
            k = max(3, int(round(2 * math.pi * r / s)))
            t = np.arange(k) * 2 * math.pi / k + (rng.uniform(0, 6.283) if jit > 0 else (math.pi / k if i % 2 else 0))
            out.append(np.stack([centre[0] + r * np.cos(t), centre[1] + r * np.sin(t)], axis=1))
        P = np.concatenate(out)
    elif place == "radial":
        r0 = 0.6 * s * float(L.get("radial_core", 0.5) or 0.5)
        Rp = math.sqrt(area / math.pi)                      # a page-sized disc holds n points
        m = max(6, int(round(math.sqrt(2 * math.pi * n / max(0.5, math.log(Rp / r0))))))
        q = math.exp(2 * math.pi / m)
        out, r, i = [np.array([centre])], r0, 0
        while r < Rmax * q:
            t = np.arange(m) * 2 * math.pi / m + (math.pi / m if i % 2 else 0)
            out.append(np.stack([centre[0] + r * np.cos(t), centre[1] + r * np.sin(t)], axis=1))
            r *= q
            i += 1
        P = np.concatenate(out)
    elif place == "spiral":
        c = math.sqrt(area / (n * math.pi))
        i = np.arange(int((Rmax / c) ** 2) + 1)
        r = c * np.sqrt(i + 0.5)
        P = np.stack([centre[0] + r * np.cos(i * GOLDEN), centre[1] + r * np.sin(i * GOLDEN)], axis=1)
    else:
        raise ValueError(f"voronoi place: {place}")
    if jit > 0 and place != "random":
        P = P + rng.normal(0, jit * s * 0.35, P.shape)
    return P[(P[:, 0] >= x0) & (P[:, 0] <= x1) & (P[:, 1] >= y0) & (P[:, 1] <= y1)]


def _vein_seeds(F, L, s):
    """pairs of seeds either side of the dark lines of the `veins` field; also the skeleton pixels"""
    from scipy.spatial import cKDTree
    from skimage.morphology import skeletonize
    v = F.scalar(L["veins"]).raster()
    sk = skeletonize(v > float(L.get("vein_level", 0.5)))
    ys, xs = np.nonzero(sk)
    if len(xs) < 4:
        return np.zeros((0, 2)), np.zeros((0, 2))
    res = F.g.res
    pix = np.stack([xs * res, ys * res], axis=1)
    step = float(L.get("vein_step", 0) or 0) or 0.7 * s
    tree = cKDTree(pix)
    keep, dead = [], np.zeros(len(pix), bool)
    for i in np.argsort(pix[:, 0] + 1e-3 * pix[:, 1]):
        if dead[i]:
            continue
        keep.append(i)
        dead[tree.query_ball_point(pix[i], step * 0.9)] = True
    seeds = []
    d = step * 0.45
    for i in keep:
        nb = pix[tree.query_ball_point(pix[i], step * 1.6)]
        if len(nb) < 3:
            continue
        q = nb - nb.mean(axis=0)
        w, vec = np.linalg.eigh(q.T @ q)
        t = vec[:, 1]                                       # along the vein
        nrm = np.array([-t[1], t[0]])
        seeds += [pix[i] + nrm * d, pix[i] - nrm * d]
    return np.array(seeds).reshape(-1, 2), pix


def seeds(F, L, tone_points):
    """-> (points in page mm, drawn mask, T, Ti, vein pair index or -1). Points with drawn False only
    bound the drawn cells: they sit outside the page or where the tone is blank."""
    from scipy.spatial import cKDTree
    from scipy import ndimage
    g = F.g
    W, H = g.W, g.H
    L = dict(L, _area=W * H)
    place = L.get("place", "tone")
    n = int(L.get("dots", 3000))
    rng = np.random.default_rng(int(L.get("seed", 1)))
    T, Ti = _metric(L)
    s = math.sqrt(W * H / max(n, 1))
    tone = F.scalar(L.get("tone", "tone"))
    cutoff = float(L.get("cutoff", 0.0) or 0.0)
    gamma = float(L.get("gamma", 1.0))
    centre = np.array([float(L.get("cx", 50)) / 100 * W, float(L.get("cy", 50)) / 100 * H])
    margin = 2.5 * s * max(1.0, float(L.get("stretch", 1.0) or 1.0))
    corners = np.array([[-margin, -margin], [W + margin, -margin], [W + margin, H + margin], [-margin, H + margin]]) @ T.T

    if place == "tone":
        P = tone_points(F, L)                               # weighted stippling, as before (page space)
        w = np.clip(tone.raster(), 0, 1) ** gamma
        blank = w < max(cutoff, 1e-6)
        # ghosts: a coarse lattice over the blank parts and around the page, so edge cells stay finite and tidy
        live = (~blank).sum() * g.res ** 2
        gs = max(2 * g.res, 1.3 * math.sqrt(max(live, 1.0) / max(len(P), 1)))
        far = ndimage.distance_transform_edt(blank) * g.res
        G = _pattern("hex", int((W + 2 * margin) * (H + 2 * margin) / gs ** 2), (-margin, -margin), (W + margin, H + margin),
                     centre, dict(L, _area=(W + 2 * margin) * (H + 2 * margin), jitter=0), rng)
        inside = (G[:, 0] >= 0) & (G[:, 0] <= W) & (G[:, 1] >= 0) & (G[:, 1] <= H)
        fx = np.clip((G[:, 0] / g.res).round().astype(int), 0, g.nx - 1)
        fy = np.clip((G[:, 1] / g.res).round().astype(int), 0, g.ny - 1)
        G = G[~inside | (far[fy, fx] > 0.7 * gs)]
        pts = np.vstack([P, G]) if len(G) else P
        drawn = np.arange(len(pts)) < len(P)
        return pts, drawn, T, Ti, np.full(len(pts), -1)

    lo, hi = corners.min(axis=0), corners.max(axis=0)
    it = int(L.get("iterations", 0) or 0)
    grad = float(np.clip(L.get("gradient", 0.0) or 0.0, 0, 1))
    tw = np.clip(tone.raster(), 0, 1) ** gamma
    keep_mean = (1 - grad) + grad * float(tw.mean())
    Pm = _pattern(place, int(n / max(keep_mean, 0.05)), lo, hi, centre @ T.T, L, rng)   # metric space
    P = Pm @ Ti.T
    if grad > 0:                                            # thin the pattern where the tone is light
        t = np.clip(tone.at_many(np.clip(P[:, 0], 0, W), np.clip(P[:, 1], 0, H)), 0, 1) ** gamma
        P = P[rng.uniform(0, 1, len(P)) < (1 - grad) + grad * t]
    if place == "noise":                                    # swirl the lattice with a smooth noise field
        nz = F.scalar({"noise": float(L.get("noise_scale", 30)), "seed": int(L.get("seed", 1)), "octaves": 2})
        ang = nz.at_many(np.clip(P[:, 0], 0, W), np.clip(P[:, 1], 0, H)) * 4 * math.pi
        amp = float(L.get("swirl", 0.6)) * s
        P = P + amp * np.stack([np.cos(ang), np.sin(ang)], axis=1)
    pair = np.full(len(P), -1)
    fixed = np.zeros(len(P), bool)
    if L.get("veins"):
        V, skel = _vein_seeds(F, L, s)
        if len(V):
            near, _ = cKDTree(skel).query(P)
            P = P[near > 0.75 * s]
            pair = np.concatenate([np.full(len(P), -1), np.repeat(np.arange(len(V) // 2), 2)])
            fixed = np.concatenate([np.zeros(len(P), bool), np.ones(len(V), bool)])
            P = np.vstack([P, V])
    inside = (P[:, 0] >= -1e-6) & (P[:, 0] <= W + 1e-6) & (P[:, 1] >= -1e-6) & (P[:, 1] <= H + 1e-6)

    # weighted Lloyd in the metric space: `gradient` mixes an even page with the tone
    if it > 0:
        k = max(1, int(math.ceil(max(g.ny, g.nx) / 320)))
        wr = (1 - grad) + grad * tw[::k, ::k]
        ys, xs = np.nonzero(wr > 1e-4)
        pix = np.stack([xs * g.res * k, ys * g.res * k], axis=1)
        pixm, wv = pix @ T.T, wr[ys, xs]
        Pm = P @ T.T
        move = inside & ~fixed
        for _ in range(it):
            _, idx = cKDTree(Pm).query(pixm, workers=-1)
            ws = np.bincount(idx, weights=wv, minlength=len(Pm))
            cx = np.bincount(idx, weights=wv * pixm[:, 0], minlength=len(Pm))
            cy = np.bincount(idx, weights=wv * pixm[:, 1], minlength=len(Pm))
            ok = move & (ws > 0)
            Pm[ok, 0] = cx[ok] / ws[ok]
            Pm[ok, 1] = cy[ok] / ws[ok]
        P = Pm @ Ti.T
    drawn = inside.copy()
    if cutoff > 0:
        t = np.clip(tone.at_many(np.clip(P[:, 0], 0, W), np.clip(P[:, 1], 0, H)), 0, 1)
        drawn &= t >= cutoff
    return P, drawn, T, Ti, pair


# ----------------------------------------------------------------------------- drawing
def _trails(segs):
    """join wall segments (pairs of vertex ids) into long pen strokes: at each junction carry on along
    the straightest unused wall. A Voronoi net has three walls per corner, so plain chaining would lift
    the pen at every corner."""
    pos, edges = segs["pos"], segs["edges"]
    adj = {}
    for e, (a, b) in enumerate(edges):
        adj.setdefault(a, []).append(e)
        adj.setdefault(b, []).append(e)
    used = np.zeros(len(edges), bool)
    out = []

    def walk(v):
        path, prev = [v], None
        while True:
            best, bd = None, -2.0
            for e in adj.get(v, ()):
                if used[e]:
                    continue
                a, b = edges[e]
                o = b if a == v else a
                d = pos[o] - pos[v]
                ln = math.hypot(d[0], d[1]) or 1e-9
                sc = 1.0 if prev is None else float((d[0] * prev[0] + d[1] * prev[1]) / ln)
                if sc > bd:
                    best, bd, nxt, nd = e, sc, o, d / ln
            if best is None:
                return path
            used[best] = True
            path.append(nxt)
            v, prev = nxt, nd

    order = sorted(adj, key=lambda v: (len(adj[v]) % 2 == 0, v))       # start at odd corners first
    for v in order:
        while any(not used[e] for e in adj[v]):
            p = walk(v)
            if len(p) > 1:
                out.append(pos[p])
    return out


def cells(F, L, tone_points):
    from scipy.spatial import Voronoi
    g = F.g
    W, H = g.W, g.H
    P, drawn, T, Ti, pair = seeds(F, L, tone_points)
    if drawn.sum() < 1 or len(P) < 4:
        return [{"lines": [], "join_ok": None, "join_dist": -1}]
    vor = Voronoi(P @ T.T)
    V = vor.vertices @ Ti.T
    render = L.get("render", "cells")
    pen = getattr(F, "pen", 0.4)
    if render == "holes":
        tone = F.scalar(L.get("tone", "tone"))
        web0 = float(L.get("web", 0.8))
        web1 = L.get("web_dark")
        web1 = web0 if web1 in (None, "") else float(web1)
        rr = float(L.get("round", 0.0) or 0.0)
        fill = bool(L.get("fill"))
        gap = float(L.get("fill_gap", 0) or 0) or pen * 0.9
        gam = float(L.get("gamma", 1.0))
        lines = []
        for i in np.nonzero(drawn)[0]:
            reg = vor.regions[vor.point_region[i]]
            if not reg or -1 in reg:
                continue
            poly = _clip_rect(V[reg], W, H)
            if len(poly) < 3:
                continue
            web = web0
            if web1 != web0:
                t = float(np.clip(tone.at(float(np.clip(P[i, 0], 0, W)), float(np.clip(P[i, 1], 0, H))), 0, 1)) ** gam
                web = web0 + (web1 - web0) * t
            h = hole(poly, web, rr)
            k = 0
            while h is not None and k < (60 if fill else 1):
                lines.append(h)
                k += 1
                h = hole(poly, web + 2 * gap * k, max(0.0, rr - gap * k)) if fill else None
        return [{"lines": lines, "join_ok": None, "join_dist": -1}]

    # walls: every ridge with a drawn cell on at least one side, clipped to the page
    rp, rv = vor.ridge_points, np.asarray(vor.ridge_vertices)
    ok = (rv[:, 0] >= 0) & (rv[:, 1] >= 0) & (drawn[rp[:, 0]] | drawn[rp[:, 1]])
    pos = {}
    edges, veins = [], []
    extra = []
    for (a, b), (i, j) in zip(rv[ok], rp[ok]):
        p, q = V[a], V[b]
        inp = 0 <= p[0] <= W and 0 <= p[1] <= H
        inq = 0 <= q[0] <= W and 0 <= q[1] <= H
        if not (inp and inq):
            c = _clip_segment(p, q, W, H)
            if c is None:
                continue
            extra.append(np.array(c))
            continue
        pos[a], pos[b] = p, q
        edges.append((int(a), int(b)))
        if pair[i] >= 0 and pair[i] == pair[j]:
            veins.append((int(a), int(b)))
    ids = {v: k for k, v in enumerate(pos)}
    arr = np.array([pos[v] for v in pos]) if pos else np.zeros((0, 2))
    lines = _trails({"pos": arr, "edges": [(ids[a], ids[b]) for a, b in edges]}) + extra
    out = [{"lines": lines, "join_ok": None, "join_dist": pen * 0.5}]
    if veins and float(L.get("vein_bold", 1) or 0) > 0:
        vl = _trails({"pos": arr, "edges": [(ids[a], ids[b]) for a, b in veins]})
        off = pen * 0.6
        bold = []
        for k in range(int(float(L.get("vein_bold", 1)))):
            for ln in vl:
                d = np.gradient(ln, axis=0)
                nrm = np.stack([-d[:, 1], d[:, 0]], axis=1)
                nrm /= np.maximum(np.hypot(nrm[:, 0], nrm[:, 1])[:, None], 1e-9)
                sgn = 1 if k % 2 == 0 else -1
                bold.append(ln + sgn * off * (k // 2 + 1) * nrm)
        out.append({"lines": bold, "join_ok": None, "join_dist": pen * 0.5})
    return out


def _clip_segment(p, q, W, H):
    """Liang-Barsky"""
    d = q - p
    t0, t1 = 0.0, 1.0
    for pp, qq in ((-d[0], p[0]), (d[0], W - p[0]), (-d[1], p[1]), (d[1], H - p[1])):
        if abs(pp) < 1e-12:
            if qq < 0:
                return None
            continue
        t = qq / pp
        if pp < 0:
            t0 = max(t0, t)
        else:
            t1 = min(t1, t)
    if t0 >= t1:
        return None
    return p + t0 * d, p + t1 * d
