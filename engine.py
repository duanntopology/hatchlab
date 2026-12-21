"""Evenly spaced streamlines (Jobard & Lefer 1997) with a spatially varying separation.

One engine under every style: a constant direction gives straight parallel hatching,
a direction field bends the lines, a separation field changes the density, and a mask
(e.g. tone > threshold) confines the lines to a region.
"""
import math
from collections import deque

import numpy as np


class _PointGrid:
    def __init__(self, W, H, cell):
        self.cell = cell
        self.cells = {}

    def add(self, x, y, owner):
        k = (int(x // self.cell), int(y // self.cell))
        self.cells.setdefault(k, []).append((x, y, owner))

    def near(self, x, y, r, skip_owner=None):
        """True if a point of another owner lies within r"""
        c = self.cell
        n = int(r // c) + 1
        cx, cy = int(x // c), int(y // c)
        r2 = r * r
        cells = self.cells
        for i in range(cx - n, cx + n + 1):
            for j in range(cy - n, cy + n + 1):
                pts = cells.get((i, j))
                if not pts:
                    continue
                for px, py, o in pts:
                    if o == skip_owner:
                        continue
                    dx, dy = px - x, py - y
                    if dx * dx + dy * dy < r2:
                        return True
        return False


def streamlines(W, H, orient, sep, mask=None, step=None, dtest=0.6, min_len=None,
                max_len=None, margin=0.0, seed_xy=None, max_lines=200000):
    """Return a list of (N,2) arrays in mm.

    orient : fields.Orient       line direction
    sep    : fields.Scalar        target spacing between neighbouring lines, mm
    mask   : callable(x, y)->bool  lines only exist where True (None = everywhere)
    dtest  : lines stop when closer than dtest*sep to another line
    """
    sep_min = max(0.05, float(np.min(sep.raster())) if sep.const is None else sep.const)
    step = step or max(0.1, min(0.4, sep_min * 0.4))
    min_len = min_len if min_len is not None else 2.5 * sep_min
    max_steps = int((max_len or 4 * (W + H)) / step)
    grid = _PointGrid(W, H, cell=max(sep_min * dtest, 0.2))
    x0, y0, x1, y1 = margin, margin, W - margin, H - margin

    def inside(x, y):
        if x < x0 or y < y0 or x > x1 or y > y1:
            return False
        return mask is None or mask(x, y)

    def trace(sx, sy, sign, owner, own):
        """integrate from a seed in one direction; returns points (excluding seed)"""
        pts = []
        dx, dy = orient.dir(sx, sy)
        dx, dy = dx * sign, dy * sign
        x, y = sx, sy
        h = step
        for n in range(max_steps):
            # RK2 midpoint, keeping the direction consistent (orientation is mod 180)
            ax, ay = orient.dir(x, y)
            if ax * dx + ay * dy < 0:
                ax, ay = -ax, -ay
            mx, my = x + ax * h * 0.5, y + ay * h * 0.5
            bx, by = orient.dir(mx, my)
            if bx * ax + by * ay < 0:
                bx, by = -bx, -by
            nx_, ny_ = x + bx * h, y + by * h
            if not inside(nx_, ny_):
                break
            s = sep.at(nx_, ny_)
            if grid.near(nx_, ny_, dtest * s, skip_owner=owner):
                break
            # own-line loop check: compare against own points far back along the line
            if n > 8 and own.near(nx_, ny_, dtest * s * 0.8, skip_owner=None):
                break
            if len(pts) > int(3 * s / h) + 2:
                old = pts[-int(3 * s / h) - 2]
                own.add(old[0], old[1], owner)
            pts.append((nx_, ny_))
            dx, dy = bx, by
            x, y = nx_, ny_
        return pts

    lines = []
    queue = deque()

    def try_seed(sx, sy):
        if not inside(sx, sy):
            return None
        s = sep.at(sx, sy)
        if grid.near(sx, sy, s * 0.95):
            return None
        owner = len(lines)
        own = _PointGrid(W, H, cell=grid.cell)
        fwd = trace(sx, sy, +1, owner, own)
        own = _PointGrid(W, H, cell=grid.cell)
        bwd = trace(sx, sy, -1, owner, own)
        pts = bwd[::-1] + [(sx, sy)] + fwd
        if len(pts) < 2:
            return None
        arr = np.asarray(pts)
        length = float(np.sum(np.hypot(*np.diff(arr, axis=0).T)))
        if length < min_len:
            return None
        for px, py in pts:
            grid.add(px, py, owner)
        lines.append(arr)
        queue.append(arr)
        return arr

    def drain():
        while queue and len(lines) < max_lines:
            arr = queue.popleft()
            if len(arr) < 2:
                continue
            # seed candidates one separation to either side, every ~sep along the line
            d = np.diff(arr, axis=0)
            seglen = np.hypot(d[:, 0], d[:, 1])
            cum = np.concatenate([[0], np.cumsum(seglen)])
            px = arr[:, 0]
            py = arr[:, 1]
            s0 = sep.at(px[0], py[0])
            t = 0.0
            while t <= cum[-1]:
                i = min(int(np.searchsorted(cum, t)), len(arr) - 1)
                x, y = px[i], py[i]
                j = min(i, len(d) - 1)
                tx, ty = d[j] / (seglen[j] + 1e-12)
                s = sep.at(x, y)
                for sgn in (1, -1):
                    try_seed(x - ty * s * sgn, y + tx * s * sgn)
                t += max(s, s0) * 0.5

    if seed_xy is None:
        seed_xy = (W / 2, H / 2)
    try_seed(*seed_xy)
    drain()
    # sweep for regions the propagation never reached (islands of the mask)
    sweep = max(sep_min * 2, 1.0)
    for yy in np.arange(y0 + sweep / 2, y1, sweep):
        for xx in np.arange(x0 + sweep / 2, x1, sweep):
            if try_seed(float(xx), float(yy)) is not None:
                drain()
    return lines
