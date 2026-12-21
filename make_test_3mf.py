#!/usr/bin/env python3
"""Write small 3MF implicit / volumetric sample files into models/ (test fixtures).

    .venv/bin/python make_test_3mf.py

  sphere_graph.3mf     sphere as a function graph (length - radius), level set in a box
  gyroid_sphere.3mf    gyroid shell cut by a sphere: functioncall, matrices, trig, min/max
  sphere_stack.3mf     the same sphere baked into a 16-bit PNG image stack (functionfromimage3d)
  mesh_shell.3mf       hollow shell around a mesh (the `mesh` distance node), inch units
  mesh_only.3mf        a plain mesh (an L-shaped prism), no volumetric data at all
"""
import io
import os
import zipfile

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "models")

CT = ('<?xml version="1.0" encoding="UTF-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
      '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
      '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
      '<Default Extension="png" ContentType="image/png"/></Types>')
RELS = ('<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>'
        '</Relationships>')
HEAD = ('<?xml version="1.0" encoding="UTF-8"?>\n<model unit="{unit}" xml:lang="en-US" '
        'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
        'xmlns:v="http://schemas.3mf.io/3dmanufacturing/volumetric/2022/01" '
        'xmlns:i="http://schemas.3mf.io/3dmanufacturing/implicit/2023/12" requiredextensions="v i">\n')


def box_mesh(lo, hi):
    x0, y0, z0 = lo
    x1, y1, z1 = hi
    V = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0), (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    T = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]
    return V, T


def mesh_xml(V, T):
    return ("<mesh><vertices>" + "".join(f'<vertex x="{x:g}" y="{y:g}" z="{z:g}"/>' for x, y, z in V) + "</vertices><triangles>"
            + "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in T) + "</triangles></mesh>")


def node(op, nid, ins=(), outs=(("scalar", "result"),), **attrs):
    a = "".join(f' {k}="{v}"' for k, v in attrs.items())
    s = f'<i:{op} identifier="{nid}" displayname="{nid}"{a}>'
    if ins:
        s += "<i:in>" + "".join(f'<i:{t}ref identifier="{k}" ref="{r}"/>' for t, k, r in ins) + "</i:in>"
    s += "<i:out>" + "".join(f'<i:{t} identifier="{k}"/>' for t, k in outs) + "</i:out>"
    return s + f"</i:{op}>\n"


def const(nid, v):
    return node("constant", nid, outs=(("scalar", "value"),), value=v)


SPHERE_FN = ('<i:implicitfunction id="{id}" displayname="sphere">\n<i:in><i:vector identifier="pos"/><i:scalar identifier="radius"/></i:in>\n'
             + node("length", "len", [("vector", "A", "inputs.pos")])
             + node("subtraction", "sub", [("scalar", "A", "len.result"), ("scalar", "B", "inputs.radius")])
             + '<i:out><i:scalarref identifier="shape" ref="sub.result"/></i:out>\n</i:implicitfunction>\n')


def write(name, model_xml, extra=None):
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, name)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CT)
        z.writestr("_rels/.rels", RELS)
        z.writestr("3D/3dmodel.model", model_xml)
        for k, v in (extra or {}).items():
            z.writestr(k, v)
    print(path)


def sphere_graph():
    V, T = box_mesh((-25, -25, -25), (25, 25, 25))
    fn = ('<i:implicitfunction id="3" displayname="sphere r20">\n<i:in><i:vector identifier="pos"/></i:in>\n'
          + const("r", 20)
          + node("length", "len", [("vector", "A", "inputs.pos")])
          + node("subtraction", "sub", [("scalar", "A", "len.result"), ("scalar", "B", "r.value")])
          + '<i:out><i:scalarref identifier="shape" ref="sub.result"/></i:out>\n</i:implicitfunction>\n')
    xml = (HEAD.format(unit="millimeter") + "<resources>\n" + f'<object id="1" type="model">{mesh_xml(V, T)}</object>\n' + fn
           + '<object id="4" type="model"><v:levelset functionid="3" channel="shape" meshid="1" meshbboxonly="true"/></object>\n'
           + '</resources>\n<build><item objectid="4" transform="1 0 0 0 1 0 0 0 1 30 30 25"/></build>\n</model>\n')
    write("sphere_graph.3mf", xml)


def gyroid_sphere():
    """|gyroid| - t, intersected with a sphere called through functioncall; the position is first
    scaled by a constant matrix so the gyroid cell is 12 mm."""
    V, T = box_mesh((-32, -32, -32), (32, 32, 32))
    k = 2 * np.pi / 12.0
    mat = f"{k} 0 0 0 0 {k} 0 0 0 0 {k} 0 0 0 0 1"
    g = ('<i:implicitfunction id="5" displayname="gyroid in sphere">\n<i:in><i:vector identifier="pos"/></i:in>\n'
         + node("constmat", "scale", outs=(("matrix", "matrix"),), matrix=mat)
         + node("matvecmultiplication", "p", [("matrix", "A", "scale.matrix"), ("vector", "B", "inputs.pos")], (("vector", "result"),))
         + node("sin", "s", [("vector", "A", "p.result")], (("vector", "result"),))
         + node("cos", "c", [("vector", "A", "p.result")], (("vector", "result"),))
         + node("decomposevector", "sd", [("vector", "A", "s.result")], (("scalar", "x"), ("scalar", "y"), ("scalar", "z")))
         + node("decomposevector", "cd", [("vector", "A", "c.result")], (("scalar", "x"), ("scalar", "y"), ("scalar", "z")))
         + node("composevector", "cyzx", [("scalar", "x", "cd.y"), ("scalar", "y", "cd.z"), ("scalar", "z", "cd.x")], (("vector", "result"),))
         + node("dot", "gy", [("vector", "A", "s.result"), ("vector", "B", "cyzx.result")])
         + node("abs", "ab", [("scalar", "A", "gy.result")])
         + const("t", 0.35) + const("kinv", 1 / k)
         + node("subtraction", "wall", [("scalar", "A", "ab.result"), ("scalar", "B", "t.value")])
         + node("multiplication", "walld", [("scalar", "A", "wall.result"), ("scalar", "B", "kinv.value")])
         + const("R", 28)
         + node("constresourceid", "sid", outs=(("resourceid", "value"),), value=2)
         + node("functioncall", "sph", [("resource", "functionID", "sid.value"), ("vector", "pos", "inputs.pos"),
                                        ("scalar", "radius", "R.value")], (("scalar", "shape"),))
         + node("max", "both", [("scalar", "A", "walld.result"), ("scalar", "B", "sph.shape")])
         + '<i:out><i:scalarref identifier="shape" ref="both.result"/></i:out>\n</i:implicitfunction>\n')
    xml = (HEAD.format(unit="millimeter") + "<resources>\n" + f'<object id="1" type="model">{mesh_xml(V, T)}</object>\n'
           + SPHERE_FN.format(id=2) + g
           + '<object id="6" type="model"><v:levelset functionid="5" channel="shape" meshid="1" meshbboxonly="true"/></object>\n'
           + '</resources>\n<build><item objectid="6"/></build>\n</model>\n')
    write("gyroid_sphere.3mf", xml)


def sphere_stack(n=48, R=20.0, half=25.0, band=10.0):
    """signed distance of a sphere, clamped to +-band, in 16-bit greyscale sheets.
    value = (png * 2 - 1) * band  via valuescale / valueoffset; uvw = (p + half) / (2 half)."""
    c = (np.arange(n) + 0.5) / n * 2 * half - half
    extra, sheets = {}, ""
    for k in range(n):                                   # sheet k <- w (z)
        # row 0 is the top of the image = the largest v (y)
        Y, X = np.meshgrid(c[::-1], c, indexing="ij")
        d = np.sqrt(X ** 2 + Y ** 2 + c[k] ** 2) - R
        png = np.round((np.clip(d / band, -1, 1) * 0.5 + 0.5) * 65535).astype(np.uint16)
        buf = io.BytesIO()
        Image.fromarray(png).save(buf, "PNG")
        p = f"3D/volumetric/sphere/sheet{k:04d}.png"
        extra[p] = buf.getvalue()
        sheets += f'<v:imagesheet path="/{p}"/>'
    V, T = box_mesh((-half, -half, -half), (half, half, half))
    s = 1 / (2 * half)
    xml = (HEAD.format(unit="millimeter") + "<resources>\n" + f'<object id="1" type="model">{mesh_xml(V, T)}</object>\n'
           + f'<v:image3d id="2" name="sphere"><v:imagestack rowcount="{n}" columncount="{n}" sheetcount="{n}">{sheets}</v:imagestack></v:image3d>\n'
           + f'<v:functionfromimage3d id="3" displayname="sphere sdf" image3did="2" valuescale="{2 * band}" valueoffset="{-band}" '
             'filter="linear" tilestyleu="clamp" tilestylev="clamp" tilestylew="clamp"/>\n'
           + f'<object id="4" type="model"><v:levelset functionid="3" channel="red" meshid="1" meshbboxonly="true" '
             f'transform="{s} 0 0 0 {s} 0 0 0 {s} 0.5 0.5 0.5"/></object>\n'
           + '</resources>\n<build><item objectid="4"/></build>\n</model>\n')
    write("sphere_stack.3mf", xml, extra)


def l_prism():
    """L-shaped prism 2 x 2 x 1 with a 1 x 1 notch (not convex: tests the distance sign)"""
    poly = [(0, 0), (2, 0), (2, 1), (1, 1), (1, 2), (0, 2)]
    V = [(x, y, 0) for x, y in poly] + [(x, y, 1) for x, y in poly]
    cap = [(0, 1, 2), (0, 2, 3), (0, 3, 5), (3, 4, 5)]
    T = [(a, c, b) for a, b, c in cap] + [(a + 6, b + 6, c + 6) for a, b, c in cap]
    for i in range(6):
        j = (i + 1) % 6
        T += [(i, j, j + 6), (i, j + 6, i + 6)]
    return V, T


def mesh_shell():
    """abs(distance to an L prism) - 0.05 inch: a hollow skin; units are inches"""
    V, T = l_prism()
    Vb, Tb = box_mesh((-0.3, -0.3, -0.3), (2.3, 2.3, 1.3))
    fn = ('<i:implicitfunction id="3" displayname="skin">\n<i:in><i:vector identifier="pos"/></i:in>\n'
          + node("constresourceid", "mid", outs=(("resourceid", "value"),), value=1)
          + node("mesh", "d", [("vector", "pos", "inputs.pos"), ("resource", "mesh", "mid.value")], (("scalar", "distance"),))
          + node("abs", "ab", [("scalar", "A", "d.distance")])
          + const("t", 0.05)
          + node("subtraction", "sub", [("scalar", "A", "ab.result"), ("scalar", "B", "t.value")])
          + '<i:out><i:scalarref identifier="shape" ref="sub.result"/><i:scalarref identifier="solid" ref="d.distance"/></i:out>\n'
          + '</i:implicitfunction>\n')
    xml = (HEAD.format(unit="inch") + "<resources>\n" + f'<object id="1" type="model">{mesh_xml(V, T)}</object>\n'
           + f'<object id="2" type="model">{mesh_xml(Vb, Tb)}</object>\n' + fn
           + '<object id="4" type="model"><v:levelset functionid="3" channel="shape" meshid="2"/></object>\n'
           + '</resources>\n<build><item objectid="4"/></build>\n</model>\n')
    write("mesh_shell.3mf", xml)


def mesh_only():
    V, T = l_prism()
    V = [(x * 20, y * 20, z * 15) for x, y, z in V]
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" '
           'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">\n<resources>\n'
           + f'<object id="1" type="model">{mesh_xml(V, T)}</object>\n</resources>\n'
           + '<build><item objectid="1" transform="0 1 0 -1 0 0 0 0 1 40 0 0"/></build>\n</model>\n')
    write("mesh_only.3mf", xml)


if __name__ == "__main__":
    sphere_graph(); gyroid_sphere(); sphere_stack(); mesh_shell(); mesh_only()
