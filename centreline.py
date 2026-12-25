"""Single-line characters: the centre line of a character's strokes, from its outlines.

Any font becomes a single-line font this way. A character's outlines are filled on a fine grid,
thinned to a one-pixel skeleton, and the skeleton is read as a small graph: nodes where strokes
end or meet, edges along the strokes between them. Corner whiskers are pruned, ends are grown
back out to where the outline ended, and the pixel stair-steps are smoothed away.

    g = glyph(loops, pen_em)      g["strokes"]: the centre lines, as few as cover the character
    route(g, enter, tol)          one line that draws the whole character without lifting

loops     the character's outlines, each an (n, 2) array in em, y down from the baseline
pen_em    the pen's width in em: a stroke end stops half a pen short of the outline's end
strokes   the centre lines, carried on through each meeting point (the straightest way first)
route     starts at the point of the character nearest `enter` (where the line comes from; None:
          its lower left) and ends at its lower right. It goes back over a stroke where it has
          to (the least it can); separate parts (the dot of an i) are tied on by the shortest
          line across the gap
"""
import math

import numpy as np

R = 300            # grid cells per em
_CACHE = {}


def glyph(loops, pen_em=0.0):
    loops = [np.asarray(p, float) for p in loops if len(p) >= 3]
    if not loops:
        return {"strokes": []}
    key = (tuple(np.round(np.concatenate([p.ravel() for p in loops]), 4).tolist()), tuple(len(p) for p in loops), round(float(pen_em), 3))
    if key not in _CACHE:
        if len(_CACHE) > 4000:
            _CACHE.clear()
        _CACHE[key] = _glyph(loops, float(pen_em))
    return _CACHE[key]


def _glyph(loops, pen_em):
    from PIL import Image, ImageDraw
    from scipy import ndimage
    from scipy.spatial import cKDTree
    from skimage.morphology import skeletonize
    P = np.vstack(loops)
    pad = 4
    ox, oy = math.floor(P[:, 0].min() * R) - pad, math.floor(P[:, 1].min() * R) - pad
    w, h = math.ceil(P[:, 0].max() * R) - ox + pad + 1, math.ceil(P[:, 1].max() * R) - oy + pad + 1
    if w * h > 4e6:
        return {"strokes": []}
    m = np.zeros((h, w), bool)
    for p in loops:                                       # even-odd: a loop inside a loop is a hole
        im = Image.new("1", (w, h), 0)
        ImageDraw.Draw(im).polygon([(float(x * R - ox), float(y * R - oy)) for x, y in p], fill=1)
        m ^= np.asarray(im, bool)
    if not m.any():
        return {"strokes": []}
    dt = ndimage.distance_transform_edt(m)
    nodes, edges = _graph(skeletonize(m), dt)
    _prune(nodes, edges, dt)
    _finish(nodes, edges, dt, pen_em * R / 2)
    out = {"strokes": [(np.asarray(q, float) + (ox, oy)) / R for q in _strokes(nodes, edges)], "o": (ox, oy), "routes": {}}
    if edges:                                             # for route(): the parts tied together, and where to leave
        _bridge(nodes, edges)
        allp = np.vstack([l for _, _, l in edges.values()])
        x0, x1, base = allp[:, 0].min(), allp[:, 0].max(), -oy
        low = lambda q, x: np.abs(q[:, 0] - x) + 0.3 * np.abs(q[:, 1] - base)     # near this side, and near the baseline
        out["exit"] = _node_at(nodes, edges, allp[int(np.argmin(low(allp, x1)))])
        allp = np.vstack([l for _, _, l in edges.values()])
        out["first"] = allp[int(np.argmin(low(allp, x0)))]
        out["nodes"], out["edges"] = nodes, edges
        ref = [(e, i) for e, (_, _, l) in edges.items() for i in range(len(l))]
        out["tree"], out["ref"] = cKDTree(np.vstack([l for _, _, l in edges.values()])), ref
    return out


def route(g, enter=None, tol=0.0):
    """the character as one line (em), from the point nearest `enter` (em) to its lower right"""
    if "edges" not in g:
        return None
    ox, oy = g["o"]
    q = g["first"] if enter is None else (enter[0] * R - ox, enter[1] * R - oy)
    e, i = g["ref"][int(g["tree"].query(q)[1])]
    key = (e, i // 8, round(float(tol), 5))
    if key not in g["routes"]:
        nodes, edges = dict(g["nodes"]), {k: list(v) for k, v in g["edges"].items()}
        s = _split(nodes, edges, e, i)
        line = _tour(list(nodes), edges, s, g["exit"])
        if line is not None:
            line = (line + (ox, oy)) / R
            if tol > 0:
                from paths import simplify
                line = simplify(line, tol)
        g["routes"][key] = line
    return g["routes"][key]


# ------------------------------------------------------------------ the skeleton as a graph
def _graph(sk, dt):
    """nodes {id: [x, y]} and edges {id: [a, b, polyline]} (pixels, x right, y down)"""
    ys, xs = np.nonzero(sk)
    n = len(ys)
    idx = -np.ones(sk.shape, int)
    idx[ys, xs] = np.arange(n)
    nb = [[] for _ in range(n)]
    for k in range(n):
        y, x = ys[k], xs[k]
        for dy, dx in ((0, 1), (1, 0), (0, -1), (-1, 0)):
            j = int(idx[y + dy, x + dx])
            if j >= 0:
                nb[k].append(j)
        for dy, dx in ((1, 1), (1, -1), (-1, 1), (-1, -1)):   # a diagonal step only where there is no way round the corner
            j = int(idx[y + dy, x + dx])
            if j >= 0 and idx[y + dy, x] < 0 and idx[y, x + dx] < 0:
                nb[k].append(j)
    is_node = np.array([len(v) != 2 for v in nb], bool)
    # node pixels that touch are one node
    par = list(range(n))

    def find(a):
        while par[a] != a:
            par[a] = par[par[a]]
            a = par[a]
        return a
    for k in range(n):
        if is_node[k]:
            for j in nb[k]:
                if is_node[j]:
                    par[find(k)] = find(j)
    px = np.column_stack([xs, ys]).astype(float)
    nodes, of = {}, {}
    for k in range(n):
        if is_node[k]:
            of.setdefault(find(k), []).append(k)
    for r, members in of.items():
        nodes[r] = list(px[members].mean(axis=0))
    edges, used, seen = {}, set(), np.zeros(n, bool)
    for a in range(n):
        if not is_node[a]:
            continue
        seen[a] = True
        for b in nb[a]:
            if (a, b) in used:
                continue
            used.add((a, b)), used.add((b, a))
            if is_node[b]:
                if find(a) != find(b):
                    edges[len(edges)] = [find(a), find(b), np.array([nodes[find(a)], nodes[find(b)]])]
                continue
            path, prev, cur = [a, b], a, b
            while not is_node[cur]:
                seen[cur] = True
                nxt = nb[cur][0] if nb[cur][0] != prev else nb[cur][1]
                used.add((cur, nxt)), used.add((nxt, cur))
                path.append(nxt)
                prev, cur = cur, nxt
            line = px[path].copy()
            line[0], line[-1] = nodes[find(a)], nodes[find(cur)]
            edges[len(edges)] = [find(a), find(cur), line]
    for a in range(n):                                    # what is left is plain rings (the o): one node on each
        if seen[a] or is_node[a]:
            continue
        path, prev, cur = [a], a, nb[a][0]
        seen[a] = True
        while cur != a:
            seen[cur] = True
            path.append(cur)
            nxt = nb[cur][0] if nb[cur][0] != prev else nb[cur][1]
            prev, cur = cur, nxt
        k = int(np.argmax(px[path, 1] - 0.3 * px[path, 0]))            # the ring starts at its bottom left
        path = path[k:] + path[:k] + [path[k]]
        nid = -1 - len(nodes)
        nodes[nid] = list(px[path[0]])
        edges[len(edges)] = [nid, nid, px[path].copy()]
    return nodes, edges


def _len(line):
    return float(np.hypot(*np.diff(line, axis=0).T).sum())


def _deg(nodes, edges):
    d = {v: 0 for v in nodes}
    for a, b, _ in edges.values():
        d[a] += 1
        d[b] += 1
    return d


def _reach(dt, p, t, far):
    """how far it is from p along the unit vector t to the edge of the shape (at most `far`)"""
    s = np.arange(0.0, far, 0.5)
    x, y = np.rint(p[0] + t[0] * s).astype(int), np.rint(p[1] + t[1] * s).astype(int)
    ok = (x >= 0) & (y >= 0) & (x < dt.shape[1]) & (y < dt.shape[0])
    inside = np.zeros(len(s), bool)
    inside[ok] = dt[y[ok], x[ok]] > 0
    out = np.nonzero(~inside)[0]
    return float(s[out[0]]) if len(out) else float(far)


def _prune(nodes, edges, dt):
    """drop the whiskers a skeleton grows into corners, then join what is left end to end"""
    at = lambda p: float(dt[int(np.clip(round(p[1]), 0, dt.shape[0] - 1)), int(np.clip(round(p[0]), 0, dt.shape[1] - 1))])
    for _ in range(4):
        d, cut = _deg(nodes, edges), []
        for e, (a, b, line) in edges.items():
            if a == b:
                continue
            for tip, root in ((a, b), (b, a)):
                if d[tip] != 1 or d[root] < 3:
                    continue
                r = at(nodes[root])
                if _len(line) > 4 * r + 4:
                    continue
                t = np.asarray(nodes[tip], float) - nodes[root]
                # a whisker points at a corner of the stroke it grew from: the outline is close that way.
                # A real branch, however short, sticks out past the stroke
                if np.hypot(*t) < 1e-6 or _reach(dt, nodes[root], t / np.hypot(*t), 4 * r + 8) < 1.75 * r + 1:
                    cut.append((e, tip))
                    break
        if not cut:
            break
        for e, tip in cut:
            if e in edges:
                del edges[e]
                del nodes[tip]
        changed = True
        while changed:                                    # a point with two branches left is no meeting point
            changed = False
            d = _deg(nodes, edges)
            for v in list(nodes):
                if d[v] != 2:
                    continue
                es = [e for e, x in edges.items() if v in x[:2]]
                if len(es) != 2:
                    continue                              # a ring on its own node
                (a1, b1, l1), (a2, b2, l2) = edges[es[0]], edges[es[1]]
                l1 = l1 if b1 == v else l1[::-1]
                l2 = l2 if a2 == v else l2[::-1]
                edges[es[0]] = [a1 if b1 == v else b1, b2 if a2 == v else a2, np.vstack([l1, l2[1:]])]
                del edges[es[1]]
                del nodes[v]
                changed = True
                break


def _finish(nodes, edges, dt, half_pen):
    """smooth the pixel steps out of every edge, ease the kinks where strokes meet, and draw the
    free ends straight out to where the outline ends"""
    from scipy.ndimage import gaussian_filter1d
    at = lambda p: float(dt[int(np.clip(round(p[1]), 0, dt.shape[0] - 1)), int(np.clip(round(p[0]), 0, dt.shape[1] - 1))])
    new = lambda: max([k for k in edges if isinstance(k, int)], default=-1) + 1
    # a part no longer than it is wide is a dot: a short level tick, as wide as the dot allows
    comp = {v: v for v in nodes}

    def find(a):
        while comp[a] != a:
            comp[a] = comp[comp[a]]
            a = comp[a]
        return a
    for a, b, _ in edges.values():
        comp[find(a)] = find(b)
    parts = {}
    for v in nodes:
        parts.setdefault(find(v), [[], []])[0].append(v)
    for e, (a, _, _) in edges.items():
        parts[find(a)][1].append(e)
    for c, (vs, es) in parts.items():
        pts = np.vstack([edges[e][2] for e in es] + [[nodes[v] for v in vs]])
        r = max(at(q) for q in pts[:: max(1, len(pts) // 40)])
        if sum(_len(edges[e][2]) for e in es) > 1.2 * r:
            continue
        x, y = pts.mean(axis=0)
        for e in es:
            del edges[e]
        for v in vs:
            del nodes[v]
        w = max(r - half_pen, 1.0)
        a, b = ("a", c), ("b", c)
        nodes[a], nodes[b] = [x - w, y], [x + w, y]
        edges[new()] = [a, b, np.array([[x - w, y], [x, y], [x + w, y]])]
    d = _deg(nodes, edges)
    sig = 2.0
    for e, (a, b, line) in edges.items():
        if len(line) >= 5:
            if a == b and d[a] == 2:                      # a ring: smooth all the way round
                sm = gaussian_filter1d(line[:-1], sig, axis=0, mode="wrap")
                line = np.vstack([sm, sm[:1]])
                nodes[a] = list(line[0])
            else:
                sm = gaussian_filter1d(line, sig, axis=0, mode="nearest")
                k = np.arange(len(line))
                wgt = np.clip(np.minimum(k, k[::-1]) / (2.5 * sig), 0, 1)[:, None]     # the ends stay where they are
                line = wgt * sm + (1 - wgt) * line
        edges[e][2] = line
    # where a branch meets a stroke the skeleton is pulled towards it: redraw the stroke through
    # the meeting point as one smooth curve, and hang the branch on that
    ends = {v: [] for v in nodes}
    for e, (a, b, line) in edges.items():
        if a != b:
            ends[a].append((e, 0))
            ends[b].append((e, -1))
    for v, es in ends.items():
        if d[v] < 3 or len(es) < 2:
            continue
        r = at(nodes[v])
        best = (0.6, None, None)
        for i in range(len(es)):
            for j in range(i + 1, len(es)):
                if es[i][0] == es[j][0]:
                    continue
                sc = -float(np.dot(_dir(edges[es[i][0]][2], es[i][1], 3 * r), _dir(edges[es[j][0]][2], es[j][1], 3 * r)))
                if sc > best[0]:
                    best = (sc, es[i], es[j])
        if best[1] is None:
            continue
        (e1, n1), (e2, n2) = best[1], best[2]
        l1 = edges[e1][2] if n1 == -1 else edges[e1][2][::-1]         # ends at v
        l2 = edges[e2][2] if n2 == 0 else edges[e2][2][::-1]          # starts at v
        w = int(max(6, 2.5 * r))
        w1, w2 = min(w, len(l1) - 4), min(w, len(l2) - 4)
        if w1 < 4 or w2 < 4:
            continue
        p0, p1 = l1[-1 - w1], l2[w2]
        t0, t1 = p0 - l1[max(0, len(l1) - 1 - w1 - 6)], l2[min(len(l2) - 1, w2 + 6)] - p1
        span = float(np.hypot(*(p1 - p0)))
        if span < 1e-6 or np.hypot(*t0) < 1e-6 or np.hypot(*t1) < 1e-6:
            continue
        t0, t1 = t0 / np.hypot(*t0) * span, t1 / np.hypot(*t1) * span
        u = np.linspace(0, 1, w1 + w2 + 1)[:, None]
        curve = (2 * u**3 - 3 * u**2 + 1) * p0 + (u**3 - 2 * u**2 + u) * t0 + (-2 * u**3 + 3 * u**2) * p1 + (u**3 - u**2) * t1
        l1, l2 = np.vstack([l1[:-1 - w1], curve[:w1 + 1]]), np.vstack([curve[w1:], l2[w2 + 1:]])
        edges[e1][2] = l1 if n1 == -1 else l1[::-1]
        edges[e2][2] = l2 if n2 == 0 else l2[::-1]
        nodes[v] = list(curve[w1])
        for e, n_ in es:                                  # the other branches now end on the curve
            if e not in (e1, e2):
                edges[e][2] = edges[e][2].copy()
                edges[e][2][n_] = nodes[v]
    # free ends: the last stretch of a skeleton drifts into a corner of the stroke's end. Drop
    # that stretch and draw straight on to the outline, stopping half a pen short of it
    for e, (a, b, line) in edges.items():
        if a == b:
            continue
        for end, v in ((0, a), (-1, b)):
            if d[v] != 1 or len(line) < 3:
                continue
            ln = line if end == -1 else line[::-1]        # ends at the tip
            far = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(ln[::-1], axis=0).T))])[::-1]      # along the line, from the tip
            prof = np.array([at(q) for q in ln])
            lim = min(60.0, 0.4 * far[0])
            cut = 0.0
            for k in range(len(ln) - 1, -1, -1):          # back from the tip until the stroke stops getting wider
                if far[k] > lim:
                    break
                j = int(np.argmin(np.abs(far - (far[k] + 4))))
                cut = far[k]
                if prof[j] - prof[k] < 1.0:
                    break
            k = max(2, int(np.sum(far >= cut + 1e-9)) if cut > 0 else len(ln))
            k = min(k, len(ln))
            body = ln[:k]
            r = at(body[-1])
            back = body[int(np.argmin(np.abs(far[:k] - (far[k - 1] + max(8.0, 1.5 * r)))))]
            t = body[-1] - back
            if np.hypot(*t) < 1e-6:
                continue
            t = t / np.hypot(*t)
            grow = _reach(dt, body[-1], t, 6 * r + 12) - half_pen
            if k == len(ln) and grow < 1.0:
                continue
            tip = body[-1] + t * max(grow, 0.0)
            ln = np.vstack([body, tip]) if grow >= 0.5 else body
            line = ln if end == -1 else ln[::-1]
            nodes[v] = list(ln[-1])
        edges[e][2] = line


# ------------------------------------------------------------------ strokes: fewest lifts
def _dir(line, end, span=8):
    """unit vector pointing away from the line's `end` (0 or -1), along the line, measured over `span` points"""
    ln = line if end == 0 else line[::-1]
    k = min(len(ln) - 1, max(2, int(span)))
    t = ln[k] - ln[0]
    return t / (np.hypot(*t) + 1e-9)


def _strokes(nodes, edges):
    """edges carried on through each meeting point, the straightest pairs first: as few strokes as cover them"""
    ends = {v: [] for v in nodes}                         # node -> [(edge, end)]
    for e, (a, b, line) in edges.items():
        ends[a].append((e, 0))
        ends[b].append((e, -1))
    mate = {}
    for v, es in ends.items():
        if len(es) < 2:
            continue
        cand = []
        for i in range(len(es)):
            for j in range(i + 1, len(es)):
                if es[i][0] == es[j][0]:
                    continue                              # a ring does not continue into itself
                s = -float(np.dot(_dir(edges[es[i][0]][2], es[i][1]), _dir(edges[es[j][0]][2], es[j][1])))
                cand.append((s, i, j))
        taken = set()
        for s, i, j in sorted(cand, reverse=True):
            if i in taken or j in taken:
                continue
            taken.update((i, j))
            mate[es[i]], mate[es[j]] = es[j], es[i]
    out, done = [], set()

    def walk(e, end):                                     # start at this end of e and follow the pairings
        pts = []
        while e not in done:
            done.add(e)
            line = edges[e][2] if end == 0 else edges[e][2][::-1]
            pts.append(line if not pts else line[1:])
            nxt = mate.get((e, -1 if end == 0 else 0))
            if nxt is None:
                break
            e, end = nxt
        return np.vstack(pts) if pts else None
    for e in list(edges):                                 # from every loose end first
        for end in (0, -1):
            if e not in done and (e, end) not in mate:
                s = walk(e, end)
                if s is not None and len(s) >= 2:
                    out.append(s)
    for e in list(edges):                                 # then whatever only goes round
        if e not in done:
            s = walk(e, 0)
            if s is not None and len(s) >= 2:
                out.append(s)
    return out


# ------------------------------------------------------------------ route: no lifts at all
def _split(nodes, edges, e, i):
    """the node at vertex i of edge e, cutting the edge in two there unless i is at one of its ends"""
    a, b, line = edges[e]
    if i <= 0 or _len(line[:i + 1]) < 2.5:
        return a
    if i >= len(line) - 1 or _len(line[i:]) < 2.5:
        return b
    v = ("s", e, i)
    nodes[v] = list(line[i])
    edges[e] = [a, v, line[:i + 1]]
    edges[max(k for k in edges if isinstance(k, int)) + 1] = [v, b, line[i:]]
    return v


def _node_at(nodes, edges, pt):
    """the node at the vertex nearest pt, cutting an edge there if need be"""
    best = (math.inf, None, 0)
    for e, (_, _, line) in edges.items():
        dd = np.hypot(line[:, 0] - pt[0], line[:, 1] - pt[1])
        i = int(np.argmin(dd))
        if dd[i] < best[0]:
            best = (float(dd[i]), e, i)
    return _split(nodes, edges, best[1], best[2])


def _bridge(nodes, edges):
    """tie the separate parts of a character together with the shortest lines across the gaps"""
    from scipy.spatial import cKDTree
    while True:
        comp = {v: v for v in nodes}

        def find(a):
            while comp[a] != a:
                comp[a] = comp[comp[a]]
                a = comp[a]
            return a
        for a, b, _ in edges.values():
            comp[find(a)] = find(b)
        parts = {}
        for e, (a, _, line) in edges.items():
            parts.setdefault(find(a), []).append(line)
        if len(parts) < 2:
            return
        pts = {c: np.vstack(ls) for c, ls in parts.items()}
        best = (math.inf, None, None)                     # the two nearest parts, joined first
        ks = list(pts)
        for i in range(len(ks)):
            tree = cKDTree(pts[ks[i]])
            for j in range(i + 1, len(ks)):
                dd, ii = tree.query(pts[ks[j]])
                m = int(np.argmin(dd))
                if dd[m] < best[0]:
                    best = (float(dd[m]), pts[ks[i]][ii[m]].copy(), pts[ks[j]][m].copy())
        a, b = _node_at(nodes, edges, best[1]), _node_at(nodes, edges, best[2])
        edges[max(k for k in edges if isinstance(k, int)) + 1] = [a, b, np.array([nodes[a], nodes[b]], float)]


def _tour(vs, edges, s, t):
    """every edge of one connected part in one line from s to t, going back over the least it can"""
    vs = list(vs)
    k = {v: i for i, v in enumerate(vs)}
    n = len(vs)
    D = np.full((n, n), np.inf)
    nxt = -np.ones((n, n), int)                           # the node the shortest way from i to j goes to first
    short = {}
    np.fill_diagonal(D, 0)
    for e, (a, b, line) in edges.items():
        if a == b:
            continue
        L = _len(line)
        i, j = k[a], k[b]
        if L < D[i, j]:
            D[i, j] = D[j, i] = L
            nxt[i, j], nxt[j, i] = j, i
            short[(i, j)] = short[(j, i)] = e
    for m in range(n):
        alt = D[:, m, None] + D[None, m, :]
        better = alt < D - 1e-12
        D = np.where(better, alt, D)
        nxt = np.where(better, nxt[:, m, None], nxt)
    deg = [0] * n
    for a, b, _ in edges.values():
        deg[k[a]] += 1
        deg[k[b]] += 1
    odd = {i for i in range(n) if deg[i] % 2}
    if s != t:
        odd ^= {k[s], k[t]}
    odd = sorted(odd)
    pairs = _match(odd, D)
    multi = [(e, k[a], k[b]) for e, (a, b, _) in edges.items()]
    for i, j in pairs:                                    # go over the shortest way between each pair twice
        while i != j:
            u = int(nxt[i, j])
            multi.append((short[(i, u)], i, u))
            i = u
    adj = {i: [] for i in range(n)}
    for m, (e, i, j) in enumerate(multi):
        adj[i].append((m, e, j))
        adj[j].append((m, e, i))
    gone, stack, trail = set(), [(k[s], None, None)], []
    while stack:                                          # Hierholzer
        v = stack[-1][0]
        while adj[v] and adj[v][-1][0] in gone:
            adj[v].pop()
        if adj[v]:
            m, e, u = adj[v].pop()
            gone.add(m)
            stack.append((u, e, v))
        else:
            trail.append(stack.pop())
    trail.reverse()                                       # (node arrived at, by edge, from node)
    pts = []
    for u, e, v in trail[1:]:
        a, b, line = edges[e]
        if a == b:
            seg = line
        else:
            seg = line if (k[a] == v and k[b] == u) else line[::-1]
        pts.append(seg if not pts else seg[1:])
    return np.vstack(pts) if pts else None


def _match(odd, D):
    """pair up the odd points so the ways between the pairs are shortest in all"""
    if len(odd) < 2:
        return []
    if len(odd) > 14:                                     # too many to try every pairing: nearest first
        left, out = list(odd), []
        while len(left) > 1:
            i = left.pop(0)
            j = min(left, key=lambda q: D[i, q])
            left.remove(j)
            out.append((i, j))
        return out
    m = len(odd)
    best = {0: (0.0, None)}

    def solve(mask):
        if mask in best:
            return best[mask][0]
        i = (mask & -mask).bit_length() - 1
        res = (math.inf, None)
        for j in range(i + 1, m):
            if mask >> j & 1:
                c = D[odd[i], odd[j]] + solve(mask & ~(1 << i) & ~(1 << j))
                if c < res[0]:
                    res = (c, j)
        best[mask] = res
        return res[0]
    full = (1 << m) - 1
    solve(full)
    out, mask = [], full
    while mask:
        i = (mask & -mask).bit_length() - 1
        j = best[mask][1]
        if j is None:
            break
        out.append((odd[i], odd[j]))
        mask &= ~(1 << i) & ~(1 << j)
    return out
