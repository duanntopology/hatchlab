#!/usr/bin/env python3
"""hatchlab UI: a local web page with sliders and live preview.

    .venv/bin/python ui_server.py            # then open http://127.0.0.1:8765

Local only (binds 127.0.0.1). Expressions in recipes are evaluated with numpy, so do
not expose this port to the network.
"""
import argparse
import base64
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import numpy as np                      # noqa: E402
from PIL import Image                   # noqa: E402

import hatchlab                         # noqa: E402

UI = os.path.join(HERE, "ui", "index.html")
RECIPES = os.path.join(HERE, "recipes")
UPLOADS = os.path.join(HERE, "uploads")
MODELS = os.path.join(HERE, "models")
MESH_LOCK = threading.Lock()
OUT = os.path.join(HERE, "out")
LOCK = threading.Lock()
EXPORT_LOCK = threading.Lock()          # one printer export at a time; previews run between its layers
SAFE = re.compile(r"[^A-Za-z0-9_.-]+")


def _clean(name, default="untitled"):
    name = SAFE.sub("_", (name or "").strip())[:60].strip("._")
    return name or default


def recipe_path(rel):
    """'name' or 'folder/name' (URL-quoted) -> the .json inside recipes/, or None. One folder level, no escaping."""
    from urllib.parse import unquote
    parts = [x for x in unquote(rel).split("/") if x]
    if not 1 <= len(parts) <= 2:
        return None
    parts = [SAFE.sub("_", x.strip()).strip(".") for x in parts]
    if not all(parts):
        return None
    return os.path.join(RECIPES, *parts) + ".json"


def recipe_index():
    """Every recipe in recipes/ and its sub-folders (one level), with what the browser sorts by."""
    rows = []
    folders = [""] + sorted(d for d in os.listdir(RECIPES)
                            if os.path.isdir(os.path.join(RECIPES, d)) and not d.startswith((".", "_")))
    for folder in folders:
        base = os.path.join(RECIPES, folder)
        for f in sorted(os.listdir(base)):
            if not f.endswith(".json") or f.startswith("."):
                continue
            full = os.path.join(base, f)
            row = {"path": (folder + "/" if folder else "") + f[:-5], "file": f[:-5], "folder": folder,
                   "mtime": os.path.getmtime(full), "machine": "pen", "layers": 0, "styles": [], "size": None}
            try:
                with open(full) as fh:
                    r = json.load(fh)
                row["machine"] = r.get("machine") or "pen"
                L = r.get("layers") or []
                row["layers"] = len(L)
                row["styles"] = list(dict.fromkeys(str(x.get("style", "")) for x in L if isinstance(x, dict)))[:4]
                row["size"] = r.get("size_mm")
            except Exception as e:                              # a broken file still shows, so it can be found
                row["error"] = str(e)[:80]
            rows.append(row)
    return {"folders": folders[1:], "rows": rows}


RENDER_SEQ = [0]                        # the newest preview asked for; older ones still waiting are dropped
RUNNING = {"tid": None}                 # thread computing the current preview (Cancel stops it)
RUN_LOCK = threading.Lock()


class Cancelled(BaseException):
    """raised inside the preview thread by Cancel (BaseException: no 'except Exception' eats it)"""


def cancel_preview():
    """stop the running preview: drop queued ones and raise Cancelled in the one computing.
    It lands at the next Python line, so a long numpy call finishes first."""
    import ctypes
    RENDER_SEQ[0] += 1
    with RUN_LOCK:
        tid, RUNNING["tid"] = RUNNING["tid"], None          # at most one Cancelled per preview
        if tid is not None:
            ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(tid), ctypes.py_object(Cancelled))
    return tid is not None


LAST = {"key": None, "strokes": {}}          # the last preview's strokes per recipe layer index (for Edit)


def layer_strokes(recipe, li):
    """the finished strokes of recipe layer li, edits applied, as the preview drew them"""
    if LAST["key"] != json.dumps(recipe, sort_keys=True, default=str):
        render(recipe)
    s = LAST["strokes"].get(li)
    if s is None:
        return []
    return [[[round(float(x), 3), round(float(y), 3)] for x, y in st] for st in s]


def render(recipe, ticket=None):
    t0 = time.time()
    msgs = []
    note = None
    with LOCK:
        if ticket is not None and ticket != RENDER_SEQ[0]:
            raise RuntimeError("preview skipped: a newer one was asked for")
        if ticket is not None:
            with RUN_LOCK:
                RUNNING["tid"] = threading.get_ident()
        try:
            if recipe.get("machine") == "fdm":           # show the print layer at the slice height
                import fdm
                grid, F, layers, note = fdm.preview(recipe, RECIPES)
            else:
                grid, F, layers = hatchlab.run(recipe, RECIPES, OUT, log=msgs.append)
        finally:
            if ticket is not None:
                with RUN_LOCK:
                    RUNNING["tid"] = None
    LAST["key"] = json.dumps(recipe, sort_keys=True, default=str)
    LAST["strokes"] = {L.get("li"): L["strokes"] for L in layers}
    W, H = recipe["size_mm"]
    arc_tol = float(recipe.get("arc_tol", 0) or 0)
    fit = hatchlab.fitted(layers, arc_tol) if arc_tol > 0 else None
    svg = hatchlab.svg_text(W, H, layers, recipe.get("pen_mm", 0.4), fit)
    moves_plain = hatchlab.move_count(hatchlab.fitted(layers, 0))
    moves = hatchlab.move_count(fit) if fit else moves_plain
    tone = None
    if "tone" in F.scalars and F.scalars["tone"].const is None:
        a = np.clip(F.scalars["tone"].raster(), 0, 1)
        im = Image.fromarray((255 * (1 - a)).astype(np.uint8))
        im.thumbnail((700, 700))
        buf = io.BytesIO()
        im.save(buf, "PNG")
        tone = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    stats = [{"name": L["name"], "color": L["color"], **L["stats"]} for L in layers]
    total = {"strokes": sum(s["strokes"] for s in stats),
             "draw_m": round(sum(s["draw_m"] for s in stats), 2),
             "minutes": round(sum(s["minutes"] for s in stats), 1)}
    if recipe.get("machine") == "laser":
        total["burn_m"] = round(sum(s.get("burn_m", 0) for s in stats), 2)
        total["laser"] = True
        total["cmd_rate"] = max((s.get("cmd_rate", 0) for s in stats), default=0)
    total["moves"] = moves
    total["moves_plain"] = moves_plain
    b = hatchlab.bounds(layers)                 # what a program that opens the file measures: the drawing, not the page
    total["drawn_mm"] = [round(b[2] - b[0], 1), round(b[3] - b[1], 1)] if b else None
    return {"svg": svg, "tone": tone, "layers": stats, "total": total, "note": note,
            "ms": int((time.time() - t0) * 1000)}, (grid, F, layers, fit)


def _lb_path(base):
    """where the LightBurn project goes: <name>_hatchlab.lbrn2, or the next free _vN when that file
    has been saved from LightBurn since (it then holds the placement and settings made there)"""
    n = 1
    while True:
        path = base + "_hatchlab" + ("" if n == 1 else f"_v{n}") + ".lbrn2"
        if not os.path.exists(path):
            return path
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                head = f.read(4000)
        except OSError:
            head = "DeviceName="
        if "DeviceName=" not in head and "<Thumbnail" not in head and "<VariableText" not in head:
            return path                         # hatchlab's own file, untouched: a new export replaces it
        n += 1


def export(recipe, name, lb_origin=None):
    """lb_origin = where the page's front-left corner goes in the LightBurn project (workspace mm)"""
    name = _clean(name, "hatch")
    res, (grid, F, layers, fit) = render(recipe)
    W, H = recipe["size_mm"]
    pen = recipe.get("pen_mm", 0.4)
    base = os.path.join(OUT, name)
    os.makedirs(OUT, exist_ok=True)
    hatchlab.write_svg(base + ".svg", W, H, layers, pen, fit)
    hatchlab.write_png(base + "_preview.png", W, H, layers, pen)
    origin = (recipe.get("gcode") or {}).get("origin_mm", (0, 0))
    laser = recipe.get("laser", {}) if recipe.get("machine") == "laser" else None
    hatchlab.write_gcode(base + ".gcode", H, layers, origin, recipe.get("travel_speed", 6000), fit=fit, laser=laser,
                         job=recipe.get("gcode") or {}, W=W)
    with open(base + "_recipe.json", "w") as f:
        json.dump(recipe, f, indent=1)
    try:
        lbo = (float(lb_origin[0]), float(lb_origin[1]))
    except (TypeError, ValueError, IndexError):
        lbo = (0.0, 0.0)
    lb = _lb_path(base)
    hatchlab.write_lbrn(lb, W, H, layers, lbo, name)
    return {"svg": base + ".svg", "gcode": base + ".gcode", "png": base + "_preview.png", "lbrn": lb,
            "recipe": base + "_recipe.json", "total": res["total"], "lb_origin": list(lbo)}


def picture_name(recipe):
    """the name of the recipe's tone picture, without its folder, its ending or the time an upload is
    stored under (uploads/<time>_<name>); None when the tone is not a picture"""
    spec = (recipe.get("fields") or {}).get("tone")
    if not isinstance(spec, dict) or not isinstance(spec.get("image"), str) or "dist" in spec or "implicit" in spec:
        return None
    stem = os.path.splitext(os.path.basename(spec["image"]))[0]
    m = re.match(r"\d{9,}_(.+)$", stem)
    return _clean(m.group(1) if m else stem, "") or None


def export_bitmap(recipe, name, opt=None):
    """the drawing as a picture in out/: opt = {width (px), underlay, strength (%), colours, transparent, format}.
    The file is named after the tone picture, then the project: <picture>_<project>_bitmap.png
    (a project still called "untitled", or one already named after the picture, adds nothing)."""
    opt = opt or {}
    name = _clean(name, "hatch")
    pic = picture_name(recipe)
    if pic and pic.lower() not in name.lower():
        name = pic if name in ("untitled", "hatch") else f"{pic}_{name}"
    res, (grid, F, layers, fit) = render(recipe)
    W, H = recipe["size_mm"]
    width = int(min(12000, max(100, float(opt.get("width") or 2000))))
    transparent = bool(opt.get("transparent"))
    under = bool(opt.get("underlay")) and not transparent
    ext = "jpg" if opt.get("format") == "jpg" else "png"
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, f"{name}_bitmap{'_underlay' if under else '_transparent' if transparent else ''}.{ext}")
    px = hatchlab.write_bitmap(path, W, H, layers, recipe.get("pen_mm", 0.4), width_px=width,
                               underlay=hatchlab.underlay_tone(recipe, F, RECIPES, width / W) if under else None,
                               strength=float(opt.get("strength", 30)) / 100, colours=bool(opt.get("colours")),
                               transparent=transparent)
    return {"bitmap": path, "px": list(px)}


ARM = os.environ.get("CLAWDE_URL", "http://127.0.0.1:8099")     # clawded.py, the robot arm's server


def _arm(path, body=None, timeout=60):
    import urllib.request
    req = urllib.request.Request(ARM + path, data=body, method="POST" if body is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def send_arm(recipe, name, only=None):
    """One-pen SVG of the pen layers -> out/<name>_arm.svg, then load it as the 'image' pattern on the
    CLAWDE draw page (POST /api/draw/image) at its true size. It only LOADS: the operator checks the preview
    and presses Draw on the page themself. Laser layers are left out; colours are merged (one pen).
    Layers stay separate groups and the arm draws them in layer-list order (top first), nearest-first
    only inside each. only = layer indices to send (None = all); the page size stays the same, so
    layers sent one at a time land on top of each other."""
    name = _clean(name, "hatch")
    res, (grid, F, layers, fit) = render(recipe)
    W, H = recipe["size_mm"]
    pen = [dict(L, color="#000") for L in layers if L.get("power") is None and L["strokes"]
           and (only is None or L.get("li") in only)]
    if not pen:
        raise ValueError("nothing to send: no pen strokes in the layers picked (laser layers are not sent to the arm)")
    svg = hatchlab.svg_text(W, H, pen, recipe.get("pen_mm", 0.4)).encode()
    os.makedirs(OUT, exist_ok=True)
    every = [L for L in layers if L.get("power") is None and L["strokes"]]
    tag = "" if len(pen) == len(every) else "_" + "+".join(_clean(L["name"], "layer") for L in pen)
    path = os.path.join(OUT, name + "_arm" + tag + ".svg")
    with open(path, "wb") as f:
        f.write(svg)
    out = {"svg": path, "sent": False, "layers": [L["name"] for L in pen],
           "w_mm": W, "h_mm": H, "strokes": sum(len(L["strokes"]) for L in pen)}
    try:
        st = _arm("/api/draw/state", timeout=5)
    except Exception as e:
        out["note"] = f"arm server not reachable at {ARM} ({type(e).__name__}) - file saved; open it on the Draw page"
        return out
    if st.get("busy") or st.get("status") not in (None, "idle", "stopped", "done"):
        out["note"] = f"arm is {st.get('status')} - not sent (it would swap the drawing); file saved"
        return out
    scale = float(st.get("scale") or 1.0)          # the Draw page's placement scale multiplies every pattern
    from urllib.parse import urlencode
    q = urlencode({"size": f"{max(W, H) / scale:.4f}", "frame": "image", "layers": "1",
                   "name": os.path.basename(path)})
    r = _arm("/api/draw/image?" + q, svg)
    if r.get("error"):
        out["note"] = "arm refused it: " + r["error"]
        return out
    out.update(sent=True, arm_strokes=r.get("strokes"), ink_mm=r.get("ink_mm"), travel_mm=r.get("travel_mm"),
               page_scale=scale, arm_layers=r.get("layers"))   # None: an arm server older than layer order
    try:                                            # nothing moves: the same check the page runs before Draw
        d = _arm("/api/draw/dry?p=image&times=1", timeout=30)
        out["fits"] = bool(d.get("ok"))
        out["bad_count"] = d.get("bad_count", 0)
        out["off_sheet"] = d.get("off_sheet", 0)
        out["seconds"] = d.get("seconds")
    except Exception:
        pass
    return out


PLOTTER = ("127.0.0.1", int(os.environ.get("PEN_CTL_PORT", "8024")))   # pen_proxy.py's control port
PLOT_CMDS = ("STOP", "PAUSE", "RESUME", "SPEED=", "UP=", "DOWN=", "FLYUP=", "FLYDOWN=", "FLYLEAD=", "FLYON", "FLYOFF")


def plotter(cmd, timeout=5):
    """one line to pen_proxy's control port -> its reply line"""
    import socket
    with socket.create_connection(PLOTTER, timeout=timeout) as c:
        c.sendall((cmd + "\n").encode())
        r = b""
        while not r.endswith(b"\n"):
            ch = c.recv(65536)
            if not ch:
                break
            r += ch
    return r.decode().strip()


def plot(recipe, name):
    """export, then stream the G-code through pen_proxy (Atomstack pen plotter) - no LightBurn"""
    if recipe.get("machine") in ("laser", "fdm"):
        raise ValueError("Plot is for pen layers: this recipe is set to " + recipe["machine"])
    ex = export(recipe, name)
    r = plotter("RUN " + ex["gcode"])
    if not r.startswith("ok"):
        raise ValueError("plotter: " + r)
    return {"gcode": ex["gcode"], "reply": r, "total": ex["total"]}


# default paper position on the bed (override with HATCH_PAPER or the UI's Paper fields): X 78-278, Y 40-240 mm (200 x 200), machine coordinates
PAPER = tuple(float(v) for v in os.environ.get("HATCH_PAPER", "78,40,278,240").split(","))
_GWORD = re.compile(r"([A-Z])\s*([-+]?[0-9]*\.?[0-9]+)")


def _arc_box(x0, y0, x1, y1, cx, cy, cw):
    """exact bounding box of an arc (G2 = cw), endpoints included"""
    import math
    r = math.hypot(x0 - cx, y0 - cy)
    a0, a1 = math.atan2(y0 - cy, x0 - cx), math.atan2(y1 - cy, x1 - cx)
    sweep = (a0 - a1) % (2 * math.pi) if cw else (a1 - a0) % (2 * math.pi)
    if sweep < 1e-9:
        sweep = 2 * math.pi                     # same start and end: a full circle
    pts = [(x0, y0), (x1, y1)]
    for k in range(4):
        a = k * math.pi / 2
        d = (a0 - a) % (2 * math.pi) if cw else (a - a0) % (2 * math.pi)
        if d <= sweep:
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def gcode_box(path):
    """bounding box of the pen-down moves (G1/G2/G3) of a hatchlab G-code file, in its own coordinates
    -> ([x0, y0, x1, y1] or None, relative?)"""
    x = y = 0.0
    motion, rel, box, first_rel = 0, False, None, None
    with open(path) as f:
        for line in f:
            code = line.split(";", 1)[0].upper()
            if not code.strip():
                continue
            w = _GWORD.findall(code)
            xy, ij, skip = {}, {}, False
            for k, v in w:
                v = float(v)
                if k == "G":
                    if v in (0, 1, 2, 3):
                        motion = int(v)
                    elif v in (90, 91):
                        rel = v == 91
                    elif v in (4, 10, 28, 30, 53, 92):
                        skip = True
                elif k in "XY":
                    xy[k] = v
                elif k in "IJ":
                    ij[k] = v
            if not xy or skip:
                continue
            if first_rel is None:                   # the mode of the first move decides: relative jobs end in G90
                first_rel = rel
            x0, y0 = x, y
            if rel:
                x, y = x0 + xy.get("X", 0.0), y0 + xy.get("Y", 0.0)
            else:
                x, y = xy.get("X", x0), xy.get("Y", y0)
            if motion == 0:
                continue
            pts = [(x0, y0), (x, y)]
            if motion in (2, 3):
                pts = _arc_box(x0, y0, x, y, x0 + ij.get("I", 0.0), y0 + ij.get("J", 0.0), motion == 2)
            for px, py in pts:
                box = [px, py, px, py] if box is None else [min(box[0], px), min(box[1], py), max(box[2], px), max(box[3], py)]
    return box, bool(first_rel)


def _paper(p):
    """the page's paper [X0, Y0, X1, Y1] if it is sane, else the default"""
    try:
        p = [float(v) for v in p]
        if len(p) == 4 and p[2] > p[0] and p[3] > p[1]:
            return tuple(p)
    except (TypeError, ValueError):
        pass
    return PAPER


def frame(recipe, name, paper=None):
    """export (the same file Plot sends), then trace its drawing's bounding box with the pen up"""
    if recipe.get("machine") in ("laser", "fdm"):
        raise ValueError("Frame is for pen layers: this recipe is set to " + recipe["machine"])
    ex = export(recipe, name)
    box, rel = gcode_box(ex["gcode"])
    if not box:
        raise ValueError("nothing to frame: the drawing has no pen-down moves")
    x0, y0, x1, y1 = box
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    g = ["; hatchlab FRAME - the drawing's bounding box, pen up (G0 only, no S)", "G21"]
    if rel:                                     # the job starts where the head is now: so does the frame
        g.append("G91")
        cx = cy = 0.0
        for px, py in corners + [(0.0, 0.0)]:
            g.append(f"G0 X{px - cx:.3f} Y{py - cy:.3f}")
            cx, cy = px, py
        g.append("G90")
    else:
        g.append("G90")
        g += [f"G0 X{px:.3f} Y{py:.3f}" for px, py in corners]
    g.append("M2")
    fpath = os.path.splitext(ex["gcode"])[0] + "_frame.gcode"
    with open(fpath, "w") as f:
        f.write("\n".join(g) + "\n")
    out = {"box": [round(v, 2) for v in box], "relative": rel, "frame": fpath, "gcode": ex["gcode"],
           "size": [round(x1 - x0, 1), round(y1 - y0, 1)]}
    if not rel:                                 # absolute: check it against the paper and the bed
        px0, py0, px1, py1 = paper = _paper(paper)
        over = {"left": px0 - x0, "right": x1 - px1, "front": py0 - y0, "back": y1 - py1}
        out["paper"] = list(paper)
        out["off_paper"] = {k: round(v, 1) for k, v in over.items() if v > 0.05}
        if x0 < 0 or y0 < 0 or x1 > 400 or y1 > 400:
            raise ValueError(f"the drawing reaches past the bed (X{x0:.1f}-{x1:.1f} Y{y0:.1f}-{y1:.1f}, bed 0-400): not framed")
    r = plotter("RUN " + fpath)
    if not r.startswith("ok"):
        raise ValueError("plotter: " + r)
    out["reply"] = r
    return out


class H(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self):
        n = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        p = self.path.split("?")[0]
        if p in ("/", "/index.html"):
            with open(UI, "rb") as f:
                return self._send(200, f.read(), "text/html; charset=utf-8")
        if p == "/api/recipes":
            if "?" in self.path and "detail" in self.path.split("?", 1)[1]:
                return self._send(200, recipe_index())           # the recipe browser: one row per file
            names = sorted(f[:-5] for f in os.listdir(RECIPES) if f.endswith(".json"))
            return self._send(200, names)
        if p.startswith("/api/recipe/"):
            path = recipe_path(p[len("/api/recipe/"):])
            if not path or not os.path.exists(path):
                return self._send(404, {"error": "no such recipe"})
            with open(path) as f:
                return self._send(200, f.read())
        if p == "/api/images":
            imgs = []
            for d in (RECIPES, UPLOADS):
                if os.path.isdir(d):
                    imgs += [os.path.join(d, f) for f in sorted(os.listdir(d))
                             if f.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp"))]
            return self._send(200, imgs)
        if p == "/api/plot/state":
            try:
                return self._send(200, json.loads(plotter("JSON", timeout=2)))
            except (OSError, ValueError) as e:
                return self._send(200, {"offline": True, "why": f"{type(e).__name__}: {e}"})
        if p == "/api/fdm_progress":
            import fdm
            return self._send(200, dict(fdm.PROGRESS, elapsed=round(time.time() - fdm.PROGRESS["t0"], 1)))
        if p == "/api/models":
            out = []
            for d in (MODELS, UPLOADS):
                if os.path.isdir(d):
                    out += [os.path.join(d, f) for f in sorted(os.listdir(d)) if f.lower().endswith(".3mf")]
            return self._send(200, out)
        if p.startswith("/api/file"):
            # thumbnails of images inside this folder only
            from urllib.parse import parse_qs, urlparse
            q = parse_qs(urlparse(self.path).query).get("p", [""])[0]
            full = os.path.realpath(q if os.path.isabs(q) else os.path.join(RECIPES, q))
            if not full.startswith(HERE + os.sep) or not os.path.isfile(full):
                return self._send(404, {"error": "not found"})
            with open(full, "rb") as f:
                return self._send(200, f.read(), "image/png" if full.endswith(".png") else "image/jpeg")
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        p = self.path.split("?")[0]
        try:
            if p == "/api/render":
                b = self._json()
                RENDER_SEQ[0] += 1
                try:
                    return self._send(200, render(b, RENDER_SEQ[0])[0])
                except Cancelled:
                    return self._send(200, {"cancelled": True})
            if p == "/api/render_cancel":
                return self._send(200, {"stopped": cancel_preview()})
            if p == "/api/export":
                b = self._json()
                return self._send(200, export(b["recipe"], b.get("name"), b.get("lb_origin")))
            if p == "/api/bitmap":
                b = self._json()
                return self._send(200, export_bitmap(b["recipe"], b.get("name"), b.get("opt")))
            if p.startswith("/api/recipe/"):
                from urllib.parse import unquote
                name = _clean(unquote(p.rsplit("/", 1)[1]))      # "a b" -> a_b, not a_20b
                body = self._json()
                with open(os.path.join(RECIPES, name + ".json"), "w") as f:
                    json.dump(body, f, indent=1)
                return self._send(200, {"saved": name})
            if p == "/api/testgrid":
                import testgrid
                b = self._json()
                keys = ("power", "speed", "cell", "gap", "sep", "label_power", "label_speed", "s_max", "mode", "air")
                return self._send(200, testgrid.make(**{k: b[k] for k in keys if k in b}))
            if p == "/api/upload":
                os.makedirs(UPLOADS, exist_ok=True)
                # the UI sends the name URL-encoded: macOS screenshot names hold U+202F, which a raw
                # header can't carry (fetch refused it, so nothing ever reached the server)
                from urllib.parse import unquote
                fname = _clean(unquote(self.headers.get("X-Filename") or ""), "image.png")
                n = int(self.headers.get("Content-Length", 0))
                data = self.rfile.read(n)
                path = os.path.join(UPLOADS, f"{int(time.time())}_{fname}")
                try:
                    Image.open(io.BytesIO(data)).verify()      # reject non-images
                    with open(path, "wb") as f:
                        f.write(data)
                except Exception:                              # HEIC etc.: let macOS convert it to PNG
                    raw = path + ".src"
                    with open(raw, "wb") as f:
                        f.write(data)
                    path = os.path.splitext(path)[0] + ".png"
                    r = subprocess.run(["sips", "-s", "format", "png", raw, "--out", path],
                                       capture_output=True, text=True)
                    os.remove(raw)
                    if r.returncode or not os.path.exists(path):
                        raise ValueError(f"not an image this tool can read: {fname}")
                    Image.open(path).verify()
                return self._send(200, {"path": path})
            if p == "/api/upload3mf":
                import implicit3mf
                from urllib.parse import unquote
                os.makedirs(UPLOADS, exist_ok=True)
                fname = _clean(unquote(self.headers.get("X-Filename") or ""), "model.3mf")
                if not fname.lower().endswith(".3mf"):
                    fname += ".3mf"
                data = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                path = os.path.join(UPLOADS, f"{int(time.time())}_{fname}")
                with open(path, "wb") as f:
                    f.write(data)
                try:
                    info = implicit3mf.load(path).info()
                except Exception:
                    os.remove(path)
                    raise
                return self._send(200, {"path": path, "info": info})
            if p == "/api/implicit/info":
                import implicit3mf
                return self._send(200, implicit3mf.load(self._json()["path"], RECIPES).info())
            if p == "/api/implicit/mesh":
                # binary: uint32 nv, nt, 0, 0 | float32 xyz * nv | float32 normals * nv | uint32 * 3 nt
                import implicit3mf
                b = self._json()
                n = int(min(256, max(24, b.get("n", 96))))
                with MESH_LOCK:
                    V, N, T = implicit3mf.preview_mesh(implicit3mf.load(b["path"], RECIPES), n)
                head = np.array([len(V), len(T), 0, 0], dtype="<u4").tobytes()
                return self._send(200, head + V.astype("<f4").tobytes() + N.astype("<f4").tobytes()
                                  + T.astype("<u4").tobytes(), "application/octet-stream")
            if p == "/api/export_fdm":
                import fdm
                b = self._json()
                os.makedirs(OUT, exist_ok=True)
                name = _clean(b.get("name"), "print")
                if not EXPORT_LOCK.acquire(blocking=False):
                    return self._send(400, {"error": "a printer export is already running: wait for it or cancel it"})
                try:
                    st = fdm.build(b["recipe"], RECIPES, os.path.join(OUT, name + "_fdm.gcode"), log=lambda *_: None,
                                   guard=LOCK)
                finally:
                    EXPORT_LOCK.release()
                with open(os.path.join(OUT, name + "_fdm_recipe.json"), "w") as f:
                    json.dump(b["recipe"], f, indent=1)
                return self._send(200, st)
            if p == "/api/fdm_cancel":
                import fdm
                if fdm.PROGRESS["busy"]:
                    fdm.PROGRESS["cancel"] = True
                return self._send(200, {"ok": True, "busy": fdm.PROGRESS["busy"]})
            if p == "/api/reveal":                               # a file in Finder; no path = the recipes folder
                q = self._json().get("path")
                path = os.path.realpath(q) if q else None
                if not path:
                    subprocess.run(["open", RECIPES], check=False)
                elif path.startswith(HERE + os.sep) and os.path.exists(path):
                    subprocess.run(["open", "-R", path], check=False)
                return self._send(200, {"ok": True})
            if p == "/api/strokes":
                b = self._json()
                return self._send(200, {"strokes": layer_strokes(b["recipe"], int(b["li"]))})
            if p == "/api/arm":
                b = self._json()
                only = b.get("layers")
                return self._send(200, send_arm(b["recipe"], b.get("name"),
                                                None if only is None else {int(i) for i in only}))
            if p == "/api/plot":
                b = self._json()
                return self._send(200, plot(b["recipe"], b.get("name")))
            if p == "/api/plot/frame":
                b = self._json()
                return self._send(200, frame(b["recipe"], b.get("name"), b.get("paper")))
            if p == "/api/plot/cmd":
                cmd = str(self._json().get("cmd", "")).strip().upper()
                if not cmd.startswith(PLOT_CMDS):
                    return self._send(400, {"error": "not a plot command: " + cmd})
                r = plotter(cmd)
                return self._send(200 if r.startswith("ok") else 400, {"reply": r} if r.startswith("ok") else {"error": r})
            if p == "/api/lightburn":
                path = os.path.realpath(self._json()["path"])
                if path.startswith(OUT + os.sep) and path.endswith((".svg", ".lbrn2")):
                    subprocess.run(["open", "-a", "LightBurn", path], check=False)
                return self._send(200, {"ok": True})
        except Exception as e:                                   # report, don't die
            return self._send(400, {"error": f"{type(e).__name__}: {e}",
                                    "trace": traceback.format_exc(limit=3)})
        return self._send(404, {"error": "not found"})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), H)
    print(f"hatchlab UI on http://127.0.0.1:{a.port}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
