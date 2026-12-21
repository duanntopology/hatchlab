#!/usr/bin/env python3
"""Laser material test: a grid of filled squares, power across (columns) x speed down (rows),
with burned labels. Builds an ordinary hatchlab recipe, so it previews, exports and saves
like any other.

    .venv/bin/python testgrid.py --power 10 80 8 --speed 1000 6000 6 -o recipes/test_grid.json

How it is made: one "scan" layer per speed row (masked to that row), its power from a field
that is the column's power inside each square and 0 in the gaps; one "paths" layer of labels.
Squares, gaps and the label margin are whole multiples of the power step (0.5 mm), so every
power change lands exactly on a square's edge.
"""
import argparse
import json
import math

STEP = 0.5          # power step along the lines, mm; all cell geometry snaps to it

# single-stroke font on a 4 x 6 box, y down; advance 6
_R = [(0, 0), (4, 0), (4, 6), (0, 6), (0, 0)]
FONT = {
    "0": [_R, [(4, 0), (0, 6)]],
    "1": [[(1, 1), (2, 0), (2, 6)], [(1, 6), (3, 6)]],
    "2": [[(0, 0), (4, 0), (4, 3), (0, 3), (0, 6), (4, 6)]],
    "3": [[(0, 0), (4, 0), (4, 6), (0, 6)], [(1, 3), (4, 3)]],
    "4": [[(0, 0), (0, 3), (4, 3)], [(3, 0), (3, 6)]],
    "5": [[(4, 0), (0, 0), (0, 3), (4, 3), (4, 6), (0, 6)]],
    "6": [[(4, 0), (0, 0), (0, 6), (4, 6), (4, 3), (0, 3)]],
    "7": [[(0, 0), (4, 0), (1.5, 6)]],
    "8": [_R, [(0, 3), (4, 3)]],
    "9": [[(4, 3), (0, 3), (0, 0), (4, 0), (4, 6), (0, 6)]],
    ".": [[(1.5, 5.4), (1.5, 6)]],
    "%": [[(0, 6), (4, 0)], [(0, 0), (1, 0), (1, 1), (0, 1), (0, 0)], [(3, 5), (4, 5), (4, 6), (3, 6), (3, 5)]],
    "/": [[(0, 6), (4, 0)]],
    "-": [[(0.5, 3), (3.5, 3)]],
    " ": [],
    "D": [[(0, 0), (3, 0), (4, 1.5), (4, 4.5), (3, 6), (0, 6), (0, 0)]],
    "E": [[(4, 0), (0, 0), (0, 6), (4, 6)], [(0, 3), (3, 3)]],
    "F": [[(4, 0), (0, 0), (0, 6)], [(0, 3), (3, 3)]],
    "I": [[(2, 0), (2, 6)], [(1, 0), (3, 0)], [(1, 6), (3, 6)]],
    "M": [[(0, 6), (0, 0), (2, 3), (4, 0), (4, 6)]],
    "N": [[(0, 6), (0, 0), (4, 6), (4, 0)]],
    "O": [_R],
    "P": [[(0, 6), (0, 0), (4, 0), (4, 3), (0, 3)]],
    "R": [[(0, 6), (0, 0), (4, 0), (4, 3), (0, 3), (4, 6)]],
    "S": [[(4, 0), (0, 0), (0, 3), (4, 3), (4, 6), (0, 6)]],
    "W": [[(0, 0), (1, 6), (2, 3), (3, 6), (4, 0)]],
}


def text_width(s, h):
    return (len(s) * 6 - 2) * h / 6 if s else 0.0


def text(s, x, y, h):
    """polylines for s with its top-left at (x, y), cap height h mm"""
    k = h / 6
    out = []
    for i, ch in enumerate(s.upper()):
        for pl in FONT.get(ch, []):
            out.append([[round(x + (i * 6 + px) * k, 3), round(y + py * k, 3)] for px, py in pl])
    return out


def _snap(v):
    return max(STEP, round(float(v) / STEP) * STEP)


def _series(a, b, n):
    n = max(1, int(n))
    if n == 1:
        return [float(a)]
    return [float(a) + (float(b) - float(a)) * i / (n - 1) for i in range(n)]


def _fmt(v):
    return f"{v:.0f}" if abs(v - round(v)) < 0.05 else f"{v:.1f}"


def make(power=(10, 80, 8), speed=(1000, 6000, 6), cell=8, gap=2, sep=0.1, angle=0,
         label_h=2.5, label_power=20, label_speed=1500, s_max=1000, mode="M4", air=False,
         name="test_grid"):
    cell, gap = _snap(cell), _snap(gap)
    powers = [round(p, 1) for p in _series(*power)]
    speeds = [int(round(s)) for s in _series(*speed)]
    pitch = cell + gap
    rows_txt = [str(s) for s in speeds]
    x0 = _snap(max(max(text_width(t, label_h) for t in rows_txt), text_width("MM/MIN", label_h)) + 2.0)
    y0 = _snap(2 * label_h + 3.5)
    nc, nr = len(powers), len(speeds)
    W = x0 + nc * pitch - gap + 1.0
    H = y0 + nr * pitch - gap + 1.0

    # power field: column power inside the squares, 0 in the gaps (the beam is off there)
    lut = "[" + ", ".join(f"{p / 100:.4f}" for p in powers) + "]"
    col = f"clip(floor((x - {x0}) / {pitch}), 0, {nc - 1}).astype(np.int64)"
    inside = f"(x >= {x0}) & (x <= {x0 + nc * pitch - gap}) & (mod(x - {x0}, {pitch}) <= {cell})"
    expr = f"where({inside}, np.array({lut})[{col}], 0)"

    layers = []
    for r, s in enumerate(speeds):
        y = y0 + r * pitch
        layers.append({
            "style": "scan", "name": f"{s} mm/min", "sep": sep, "angle": angle, "speed": s,
            "p_min": 0, "p_max": 100, "p_off": 0.0005, "p_step": STEP, "passes": 1,
            "mask": [{"type": "rect", "x": x0, "y": y, "w": nc * pitch - gap, "h": cell,
                      "rot": 0, "mode": "include", "stage": "page"}],
        })
    paths = []
    paths += text("POWER %", x0, 0.5, label_h)
    paths += text("MM/MIN", 0.5, label_h + 2.0, label_h)          # beside the power numbers
    for c, p in enumerate(powers):
        t = _fmt(p)
        paths += text(t, x0 + c * pitch + (cell - text_width(t, label_h)) / 2, label_h + 2.0, label_h)
    for r, t in enumerate(rows_txt):
        paths += text(t, x0 - 2.0 - text_width(t, label_h), y0 + r * pitch + (cell - label_h) / 2, label_h)
    layers.append({"style": "paths", "name": "labels", "color": "#FF0000", "paths": paths,
                   "speed": int(label_speed), "power": 1, "p_min": 0, "p_max": float(label_power),
                   "p_off": 0, "p_step": 5, "passes": 1, "join": False})
    return {
        "name": name, "size_mm": [round(W, 2), round(H, 2)], "res": 0.1, "pen_mm": sep,
        "speed": speeds[0], "travel_speed": 6000, "machine": "laser",
        "laser": {"s_max": s_max, "mode": mode, "air": bool(air)},
        "fields": {"tone": {"expr": expr}},
        "layers": layers,
        "gcode": {"origin_mm": [0, 0]},
        "testgrid": {"power": list(power), "speed": list(speed), "cell": cell, "gap": gap, "sep": sep,
                     "angle": angle, "label_h": label_h, "label_power": label_power,
                     "label_speed": label_speed},
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--power", nargs=3, type=float, default=[10, 80, 8], metavar=("FROM", "TO", "STEPS"))
    ap.add_argument("--speed", nargs=3, type=float, default=[1000, 6000, 6], metavar=("FROM", "TO", "STEPS"))
    ap.add_argument("--cell", type=float, default=8)
    ap.add_argument("--gap", type=float, default=2)
    ap.add_argument("--sep", type=float, default=0.1, help="line spacing in the squares, mm")
    ap.add_argument("--label-power", type=float, default=20)
    ap.add_argument("--label-speed", type=float, default=1500)
    ap.add_argument("-o", "--out", default="recipes/test_grid.json")
    a = ap.parse_args()
    r = make(a.power, a.speed, a.cell, a.gap, a.sep, label_power=a.label_power, label_speed=a.label_speed)
    with open(a.out, "w") as f:
        json.dump(r, f, indent=1)
    print(f"wrote {a.out}: {r['size_mm'][0]} x {r['size_mm'][1]} mm, "
          f"{len(r['layers']) - 1} speeds x {int(a.power[2])} powers")


if __name__ == "__main__":
    main()
