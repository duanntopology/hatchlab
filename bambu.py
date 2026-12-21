"""Bambu Lab output for fdm.py: a .gcode.3mf the printer accepts, with Bambu's own start and end code.

The start code of a Bambu printer is long, changes with firmware, and depends on the print (levelling
area, height, filament). It is not written here. Instead Bambu Studio's command line slices a plain
box with the print's footprint and height, using the presets installed on this Mac, and the box's
toolpaths are swapped for hatchlab's. Everything before the first layer and after the last one, and
every other file in the package, is Bambu Studio's own.

Needs /Applications/BambuStudio.app. Its command line runs as its own process with its own settings
folder, so open Bambu Studio windows are left alone.
"""
import glob
import hashlib
import io
import json
import os
import re
import subprocess
import zipfile

APP = "/Applications/BambuStudio.app/Contents/MacOS/BambuStudio"
PRESETS = os.path.expanduser("~/Library/Application Support/BambuStudio/system/BBL")
PRINTERS = {
    "h2s": {"label": "Bambu Lab H2S", "machine": "Bambu Lab H2S 0.4 nozzle", "process": "0.20mm Standard @BBL H2S",
            "filament": "Bambu PLA Basic @BBL H2S", "bed": [340, 320, 340]},
}
PLATES = ["Textured PEI Plate", "Cool Plate", "Engineering Plate", "High Temp Plate", "Supertack Plate"]
_PLATE_KEYS = ["cool_plate_temp", "eng_plate_temp", "hot_plate_temp", "textured_plate_temp", "supertack_plate_temp"]


def _find(kind, name):
    p = os.path.join(PRESETS, kind, name + ".json")
    if os.path.exists(p):
        return p
    for q in glob.glob(os.path.join(PRESETS, kind, "*.json")):
        try:
            with open(q) as f:
                if json.load(f).get("name") == name:
                    return q
        except (OSError, ValueError):
            pass
    raise FileNotFoundError(f"Bambu Studio preset not found: {name}")


def flat(kind, name):
    """a system preset with its parents and included templates merged in (the command line wants it whole)"""
    with open(_find(kind, name)) as f:
        d = json.load(f)
    out = {}
    if d.get("inherits"):
        out.update(flat(kind, d["inherits"]))
    for inc in d.get("include", []):
        t = flat(kind, inc)
        t.pop("name", None)
        t.pop("instantiation", None)
        out.update(t)
    out.update(d)
    return out


def _box3mf(path, x0, y0, x1, y1, h):
    v = [(x0, y0, 0), (x1, y0, 0), (x1, y1, 0), (x0, y1, 0), (x0, y0, h), (x1, y0, h), (x1, y1, h), (x0, y1, h)]
    t = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6),
         (3, 0, 4), (3, 4, 7)]
    m = ('<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" '
         'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"><resources><object id="1" type="model">'
         '<mesh><vertices>' + "".join(f'<vertex x="{a:.3f}" y="{b:.3f}" z="{c:.3f}"/>' for a, b, c in v)
         + "</vertices><triangles>" + "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in t)
         + '</triangles></mesh></object></resources><build><item objectid="1"/></build></model>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/'
                   'package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
                   'relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-'
                   '3dmodel+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/'
                   'package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft'
                   '.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
        z.writestr("3D/3dmodel.model", m)


def layer_change(printer):
    """the printer's own layer change code, as a function of (layer index, layer count)"""
    tpl = flat("machine", PRINTERS[printer]["machine"]).get("layer_change_gcode", "")

    def f(i, n):
        return (tpl.replace("{layer_num+1}", str(i + 1)).replace("[total_layer_count]", str(n))
                .replace("{layer_num}", str(i)).replace("[layer_num]", str(i)).rstrip("\n").split("\n"))
    return f


def reference(printer, cfg, bbox, height, work):
    """slice a box of the print's footprint and height; returns the path of Bambu Studio's .gcode.3mf"""
    if not os.path.exists(APP):
        raise RuntimeError("Bambu Studio is not installed in /Applications: it is needed to write the printer's start code")
    P = PRINTERS[printer]
    os.makedirs(os.path.join(work, "data"), exist_ok=True)
    out = os.path.join(work, "out")
    os.makedirs(out, exist_ok=True)
    for f in glob.glob(os.path.join(out, "*")):
        os.remove(f)
    files = {}
    for kind, name in (("machine", P["machine"]), ("process", P["process"]), ("filament", cfg.get("bambu_filament") or P["filament"])):
        d = flat(kind, name)
        d.pop("include", None)
        d["inherits"], d["from"] = "", "system"
        if kind == "filament":
            for k in ("nozzle_temperature", "nozzle_temperature_initial_layer"):
                d[k] = [str(int(cfg["temp"]))] * max(1, len(d.get(k, [1])))
            for k in _PLATE_KEYS:
                for kk in (k, k + "_initial_layer"):
                    d[kk] = [str(int(cfg["bed_temp"]))] * max(1, len(d.get(kk, [1])))
        if kind == "process":
            d["curr_bed_type"] = cfg.get("plate") or PLATES[0]
            d["skirt_loops"] = "0"
            d["brim_type"] = "no_brim"
        files[kind] = os.path.join(work, kind + ".json")
        with open(files[kind], "w") as f:
            json.dump(d, f, indent=1)
    box = os.path.join(work, "box.3mf")
    _box3mf(box, bbox[0], bbox[1], bbox[2], bbox[3], height)
    cmd = [APP, "--datadir", os.path.join(work, "data"), "--debug", "1", "--orient", "0", "--arrange", "0",
           "--load-settings", files["machine"] + ";" + files["process"], "--load-filaments", files["filament"],
           "--slice", "0", "--outputdir", out, "--export-3mf", "ref.gcode.3mf", box]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    ref = os.path.join(out, "ref.gcode.3mf")
    if not os.path.exists(ref):
        why = ""
        try:
            with open(os.path.join(out, "result.json")) as f:
                why = json.load(f).get("error_string", "")
        except (OSError, ValueError):
            pass
        raise RuntimeError("Bambu Studio could not make the reference slice: " + (why or (r.stderr or r.stdout)[-300:]))
    return ref


def _secs(text):
    s = 0
    for n, u in re.findall(r"(\d+)\s*([dhms])", text):
        s += int(n) * {"d": 86400, "h": 3600, "m": 60, "s": 1}[u]
    return s


def _hms(s):
    s = int(round(s))
    h, m, sec = s // 3600, s % 3600 // 60, s % 60
    return (f"{h}h " if h else "") + (f"{m}m " if h or m else "") + f"{sec}s"


def split_reference(ref):
    """(lines before the first layer, lines of the ending, facts read from the file)"""
    with zipfile.ZipFile(ref) as z:
        lines = z.read("Metadata/plate_1.gcode").decode("utf-8", "replace").split("\n")
    first = next(i for i, l in enumerate(lines) if l.startswith("; CHANGE_LAYER"))
    end = next(i for i, l in enumerate(lines) if l.startswith("; MACHINE_END_GCODE_START"))
    cut = end
    for i in range(end - 1, max(first, end - 8), -1):          # keep Bambu's fan-off / detector-off lines
        if lines[i].startswith(("M106", "M981", "; FEATURE")):
            cut = i
        else:
            break
    head, tail = lines[:first], lines[cut:]
    facts = {"density": 1.24, "prepare_s": 0, "temp": None, "bed_temp": None, "plate": None, "filament": None}
    for l in lines[:first]:
        m = re.match(r"; model printing time: (.*?); total estimated time: (.*)", l)
        if m:
            facts["prepare_s"] = max(0, _secs(m.group(2)) - _secs(m.group(1)))
        m = re.match(r"; filament_density: ([\d.]+)", l)
        if m:
            facts["density"] = float(m.group(1).split(",")[0])
        m = re.match(r"; (curr_bed_type|filament_settings_id|nozzle_temperature_initial_layer) = (.*)", l)
        if m:
            key = {"curr_bed_type": "plate", "filament_settings_id": "filament", "nozzle_temperature_initial_layer": "temp"}[m.group(1)]
            facts[key] = m.group(2).strip().strip('"').split(",")[0]
    for l in lines[first - 400:first]:                          # the last bed wait before printing
        m = re.match(r"M190 S(\d+)", l)
        if m:
            facts["bed_temp"] = int(m.group(1))
    return head, tail, facts


def _thumb(strokes, bbox, size, bg=(38, 40, 44, 255), fg=(0, 174, 66, 255)):
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (size, size), bg)
    d = ImageDraw.Draw(im)
    x0, y0, x1, y1 = bbox
    s = 0.86 * size / max(x1 - x0, y1 - y0, 1e-6)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    for p in strokes:
        pts = [(size / 2 + (x - cx) * s, size / 2 - (y - cy) * s) for x, y in p]
        if len(pts) > 1:
            d.line(pts, fill=fg, width=max(1, size // 256))
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


def package(ref, head, body, tail, st, out_path, thumb=None):
    """write the .gcode.3mf: Bambu's package with the toolpaths, totals and pictures replaced"""
    total = st["prepare_s"] + st["print_s"]
    vol = st["filament_mm"] * st["area"]
    grams = vol / 1000 * st["density"]
    fix = [(r"; model printing time: .*", f"; model printing time: {_hms(st['print_s'])}; total estimated time: {_hms(total)}"),
           (r"; total layer number: .*", f"; total layer number: {st['layers']}"),
           (r"; total filament length \[mm\] : .*", f"; total filament length [mm] : {st['filament_mm']:.2f}"),
           (r"; total filament volume \[cm\^3\] : .*", f"; total filament volume [cm^3] : {vol:.2f}"),
           (r"; total filament weight \[g\] : .*", f"; total filament weight [g] : {grams:.2f}"),
           (r"; max_z_height: .*", f"; max_z_height: {st['top']:.2f}"),
           ]
    head = list(head)
    seen = False
    for i, l in enumerate(head):
        if i < 700:
            for pat, rep in fix:
                if re.fullmatch(pat, l.strip()):
                    head[i] = rep
        if re.fullmatch(r"M73 P\d+ R\d+", l.strip()):           # Bambu's progress lines, with this print's times
            head[i] = (f"M73 P{int(100 * st['prepare_s'] / total)} R{int(round(st['print_s'] / 60))}" if seen
                       else f"M73 P0 R{int(round(total / 60))}")
            seen = True
    gcode = ("\n".join(head + body + tail)).encode("utf-8")
    md5 = hashlib.md5(gcode).hexdigest().upper()
    with zipfile.ZipFile(ref) as zin, zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            name = item.filename
            if name == "Metadata/plate_1.gcode":
                data = gcode
            elif name == "Metadata/plate_1.gcode.md5":
                data = md5.encode()
            elif name == "Metadata/slice_info.config":
                t = data.decode()
                t = re.sub(r'(key="prediction" value=")[^"]*', rf"\g<1>{int(round(total))}", t)
                t = re.sub(r'(key="weight" value=")[^"]*', rf"\g<1>{grams:.2f}", t)
                t = re.sub(r'(used_m=")[^"]*', rf"\g<1>{st['filament_mm'] / 1000:.2f}", t)
                t = re.sub(r'(used_g=")[^"]*', rf"\g<1>{grams:.2f}", t)
                t = re.sub(r'(layer_ranges=")[^"]*', rf"\g<1>0 {st['layers'] - 1}", t)
                data = t.encode()
            elif thumb and name in ("Metadata/plate_1.png", "Metadata/plate_no_light_1.png", "Metadata/plate_1_small.png",
                                    "Metadata/top_1.png"):
                try:
                    data = _thumb(thumb[0], thumb[1], 128 if "small" in name else 512)
                except Exception:                                   # a picture is never worth failing the export
                    pass
            # The reference box must not come along: with a model inside, Bambu Studio opens the file as a
            # project showing the box, and Slice would replace the hatchlab toolpaths with a solid block.
            # Without one it opens as a sliced file, preview only.
            if name.startswith("3D/Objects/") or name in ("3D/_rels/3dmodel.model.rels", "Metadata/cut_information.xml"):
                continue
            if name == "3D/3dmodel.model":
                t = data.decode()
                t = re.sub(r"<resources>.*?</resources>", "<resources>\n </resources>", t, flags=re.S)
                t = re.sub(r"<build[^>]*>.*?</build>", "<build/>", t, flags=re.S)
                t = t.replace(' requiredextensions="p"', "")
                data = t.encode()
            elif name == "Metadata/model_settings.config":
                t = re.sub(r"\s*<object\b.*?</object>", "", data.decode(), flags=re.S)
                data = re.sub(r"\s*<assemble>.*?</assemble>", "", t, flags=re.S).encode()
            zout.writestr(name, data)
    return {"grams": round(grams, 1), "total_s": total}
