#!/usr/bin/env python3
"""3MF Volumetric + Implicit extension: reader, evaluator, slicer and preview mesher.

    .venv/bin/python implicit3mf.py model.3mf                 # what is in the file
    .venv/bin/python implicit3mf.py model.3mf --z 12 --png slice.png

Reads (spec: github.com/3MFConsortium/spec_volumetric)
  <i:implicitfunction>     function node graphs, every native node of the spec
  <v:functionfromimage3d>  PNG image stacks (filter, tile styles, value scale/offset)
  <v:levelset>             objects whose shape is a function's zero level, bounded by a mesh
  plain mesh objects       sliced through a signed distance to the mesh
  components, build item transforms, production-extension paths, model units

Everything is evaluated with numpy on whole arrays of points at once:
  scalar = (N,)   vector = (N, 3)   matrix = (N, 4, 4)   (constants broadcast)
Model.field(P) takes points in mm (build coordinates) and returns the level-set value there:
negative inside, positive outside, in mm where the function is a distance.

Conventions the spec leaves open, as implemented here:
  * 4x4 matrices are row-major and act on column vectors (the spec's matrixfromcolumns puts the
    translation in the 4th column), so matvecmultiplication = M[:3,:3] @ v + M[:3,3].
  * mesh distance is exact near the surface and within one sample spacing elsewhere; the sign
    comes from angle-weighted pseudonormals, so the mesh should be closed.
  * beam lattices are capsules with linearly blended radii (cap modes are not modelled).
"""
import io
import math
import os
import posixpath
import sys
import xml.etree.ElementTree as ET
import zipfile

import numpy as np

UNITS = {"micron": 0.001, "millimeter": 1.0, "centimeter": 10.0, "inch": 25.4, "foot": 304.8, "meter": 1000.0}
MAX_PART_BYTES = 400 * 1024 * 1024       # a model part larger than this is refused
CHUNK = 200_000                          # points evaluated per batch


class ImplicitError(ValueError):
    pass


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _attr(el, name, default=None):
    """attribute by local name (files in the wild qualify some attributes, some not)"""
    v = el.get(name)
    if v is not None:
        return v
    for k, val in el.attrib.items():
        if _local(k) == name:
            return val
    return default


def _kids(el, name=None):
    return [c for c in el if name is None or _local(c.tag) == name]


def _kid(el, name):
    for c in el:
        if _local(c.tag) == name:
            return c
    return None


def _mat3d(text):
    """3MF ST_Matrix3D (12 numbers, row vectors) -> 4x4 acting on column vectors"""
    M = np.eye(4)
    if not text:
        return M
    v = [float(t) for t in text.split()]
    if len(v) != 12:
        raise ImplicitError(f"transform needs 12 numbers, got {len(v)}")
    R = np.array(v[:9]).reshape(3, 3)
    M[:3, :3] = R.T
    M[:3, 3] = v[9:]
    return M


def _scale_of(M):
    """uniform scale factor of an affine matrix (cube root of the determinant)"""
    d = abs(float(np.linalg.det(M[:3, :3])))
    return d ** (1.0 / 3.0) if d > 0 else 1.0


def _apply(M, P):
    return P @ M[:3, :3].T + M[:3, 3]


# ----------------------------------------------------------------------------- mesh distance
class MeshSDF:
    """signed distance to a triangle mesh.

    A KD-tree over points sampled on the surface proposes candidate triangles, the exact
    closest point on each candidate is computed, and the sign comes from the pseudonormal of
    the closest feature (face, edge or vertex), which is correct for closed meshes."""

    def __init__(self, V, T):
        from scipy.spatial import cKDTree
        V = np.asarray(V, dtype=np.float64)
        T = np.asarray(T, dtype=np.int64)
        if len(V) == 0 or len(T) == 0:
            raise ImplicitError("mesh has no triangles")
        self.lo, self.hi = V.min(0), V.max(0)
        diag = float(np.linalg.norm(self.hi - self.lo)) or 1.0
        # weld duplicate vertices so edges and vertices know all their faces
        key = np.round((V - self.lo) / (diag * 1e-7)).astype(np.int64)
        _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
        V = V[first]
        T = inv.reshape(-1)[T]
        A, B, C = V[T[:, 0]], V[T[:, 1]], V[T[:, 2]]
        n = np.cross(B - A, C - A)
        area2 = np.linalg.norm(n, axis=1)
        ok = area2 > 1e-14 * diag * diag
        T, A, B, C, n, area2 = T[ok], A[ok], B[ok], C[ok], n[ok], area2[ok]
        if len(T) == 0:
            raise ImplicitError("mesh has only degenerate triangles")
        Fn = n / area2[:, None]
        self.V, self.T, self.A, self.B, self.C, self.Fn = V, T, A, B, C, Fn
        self.box = self._is_box(V, T)
        # angle-weighted vertex pseudonormals
        Vn = np.zeros_like(V)
        for i, (P0, P1, P2) in enumerate(((A, B, C), (B, C, A), (C, A, B))):
            e1, e2 = P1 - P0, P2 - P0
            cosang = np.einsum("ij,ij->i", e1, e2) / (np.linalg.norm(e1, axis=1) * np.linalg.norm(e2, axis=1) + 1e-300)
            np.add.at(Vn, T[:, i], Fn * np.arccos(np.clip(cosang, -1, 1))[:, None])
        self.Vn = Vn
        # edge pseudonormals: sum of the normals of the faces sharing the edge
        E = np.stack([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]], axis=1)      # (m, 3, 2): AB, BC, CA
        Es = np.sort(E.reshape(-1, 2), axis=1)
        _, einv, counts = np.unique(Es, axis=0, return_inverse=True, return_counts=True)
        einv = einv.reshape(-1)
        En = np.zeros((counts.size, 3))
        np.add.at(En, einv, np.repeat(Fn, 3, axis=0))
        self.En = En[einv].reshape(-1, 3, 3)
        self.closed = bool(np.all(counts == 2))
        self.brute = len(T) <= 48                # few triangles: test them all, exactly
        if self.brute:
            return
        # surface samples for the candidate search
        area = area2.sum() / 2
        h = max(math.sqrt(area / 60_000.0), diag / 1500.0)
        self.h = h
        pts, fid = [], []
        longest = np.sqrt(np.maximum.reduce([((B - A) ** 2).sum(1), ((C - B) ** 2).sum(1), ((A - C) ** 2).sum(1)]))
        while True:                                  # long thin triangles must not blow the budget
            nsub = np.clip(np.ceil(longest / h).astype(np.int64), 1, 400)
            if ((nsub + 1) * (nsub + 2) // 2).sum() <= 400_000:
                break
            h *= 1.3
        self.h = h
        for k in np.unique(nsub):
            idx = np.nonzero(nsub == k)[0]
            # barycentric lattice with k subdivisions, cell centres plus corners
            ij = [(i, j) for i in range(k + 1) for j in range(k + 1 - i)]
            w = np.array([(i / k, j / k, 1 - i / k - j / k) for i, j in ij]) if k > 1 else \
                np.array([(1, 0, 0), (0, 1, 0), (0, 0, 1), (1 / 3, 1 / 3, 1 / 3)])
            p = (w[None, :, 0, None] * A[idx, None, :] + w[None, :, 1, None] * B[idx, None, :]
                 + w[None, :, 2, None] * C[idx, None, :])
            pts.append(p.reshape(-1, 3))
            fid.append(np.repeat(idx, len(w)))
        self.sfid = np.concatenate(fid)
        self.tree = cKDTree(np.concatenate(pts))

    @staticmethod
    def _is_box(V, T):
        """an axis-aligned box (the usual level-set domain) gets the exact analytic distance"""
        if len(T) != 12 or len(V) != 8:
            return False
        lo, hi = V.min(0), V.max(0)
        if np.any(hi - lo <= 0):
            return False
        return bool(np.all(np.isclose(V, lo, atol=1e-9 * (1 + np.abs(lo))) | np.isclose(V, hi, atol=1e-9 * (1 + np.abs(hi)))))

    def query(self, P, signed=True, k=8):
        P = np.asarray(P, dtype=np.float64).reshape(-1, 3)
        if self.box and signed:
            return box_sdf(P, self.lo, self.hi)
        out = np.empty(len(P))
        step = max(2_000, 600_000 // len(self.T)) if self.brute else 60_000
        k = 0 if self.brute else min(k, len(self.sfid))
        for s in range(0, len(P), step):
            out[s:s + step] = self._query(P[s:s + step], signed, k)
        return out

    def _query(self, P, signed, k):
        if self.brute:
            f = np.broadcast_to(np.arange(len(self.T)), (len(P), len(self.T)))
        else:
            _, si = self.tree.query(P, k=k, workers=-1)
            if k == 1:
                si = si[:, None]
            f = self.sfid[si]                               # (n, k) candidate faces
        A, B, C = self.A[f], self.B[f], self.C[f]
        Pk = P[:, None, :]
        ab, ac, ap = B - A, C - A, Pk - A
        d1 = (ab * ap).sum(-1); d2 = (ac * ap).sum(-1)
        bp = Pk - B
        d3 = (ab * bp).sum(-1); d4 = (ac * bp).sum(-1)
        cp = Pk - C
        d5 = (ab * cp).sum(-1); d6 = (ac * cp).sum(-1)
        vc = d1 * d4 - d3 * d2
        vb = d5 * d2 - d1 * d6
        va = d3 * d6 - d5 * d4
        with np.errstate(divide="ignore", invalid="ignore"):
            den = va + vb + vc
            conds = [(d1 <= 0) & (d2 <= 0), (d3 >= 0) & (d4 <= d3), (vc <= 0) & (d1 >= 0) & (d3 <= 0),
                     (d6 >= 0) & (d5 <= d6), (vb <= 0) & (d2 >= 0) & (d6 <= 0),
                     (va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0)]
            wbc = (d4 - d3) / ((d4 - d3) + (d5 - d6))
            v = np.select(conds, [0.0, 1.0, d1 / (d1 - d3), 0.0, 0.0, 1 - wbc], vb / den)
            w = np.select(conds, [0.0, 0.0, 0.0, 1.0, d2 / (d2 - d6), wbc], vc / den)
        feat = np.select(conds, [0, 1, 2, 3, 4, 5], 6)      # A, B, AB, C, CA, BC, face
        v = np.nan_to_num(v); w = np.nan_to_num(w)
        Q = A + ab * v[..., None] + ac * w[..., None]
        diff = Pk - Q
        d2min = (diff * diff).sum(-1)
        best = np.argmin(d2min, axis=1)
        rows = np.arange(len(P))
        dist = np.sqrt(d2min[rows, best])
        if not signed:
            return dist
        fb, ft, df = f[rows, best], feat[rows, best], diff[rows, best]
        T = self.T[fb]
        pn = self.Fn[fb].copy()
        for code, vi in ((0, 0), (1, 1), (3, 2)):
            m = ft == code
            pn[m] = self.Vn[T[m, vi]]
        for code, ei in ((2, 0), (5, 1), (4, 2)):
            m = ft == code
            pn[m] = self.En[fb[m], ei]
        s = np.sign((df * pn).sum(-1))
        s[s == 0] = 1.0
        return dist * s


def box_sdf(P, lo, hi):
    c, hlf = (lo + hi) / 2, (hi - lo) / 2
    q = np.abs(P - c) - hlf
    return np.linalg.norm(np.maximum(q, 0), axis=-1) + np.minimum(q.max(-1), 0)


class BeamSDF:
    def __init__(self, V, beams, balls):
        from scipy.spatial import cKDTree
        self.A = V[beams[:, 0].astype(int)]
        self.B = V[beams[:, 1].astype(int)]
        self.r1, self.r2 = beams[:, 2], beams[:, 3]
        self.balls = balls                                   # (n, 4): x y z r
        self.rmax = float(max(self.r1.max(initial=0), self.r2.max(initial=0),
                              balls[:, 3].max(initial=0) if len(balls) else 0))
        pts = np.concatenate([self.A, self.B] + ([balls[:, :3]] if len(balls) else []))
        self.tree = cKDTree(pts)
        self.diag = float(np.linalg.norm(pts.max(0) - pts.min(0))) or 1.0

    def query(self, P, accurate=0.0):
        P = np.asarray(P, dtype=np.float64).reshape(-1, 3)
        reach = max(float(accurate), 4 * self.rmax, 0.02 * self.diag)
        out = self.tree.query(P)[0] - self.rmax              # coarse value far from every beam
        blo = np.minimum(self.A, self.B) - np.maximum(self.r1, self.r2)[:, None]
        bhi = np.maximum(self.A, self.B) + np.maximum(self.r1, self.r2)[:, None]
        for s in range(0, len(P), 20_000):
            p = P[s:s + 20_000]
            lo, hi = p.min(0) - reach, p.max(0) + reach
            near = np.nonzero(np.all(bhi >= lo, axis=1) & np.all(blo <= hi, axis=1))[0]
            d = np.full(len(p), np.inf)
            for i in near:
                ab = self.B[i] - self.A[i]
                t = np.clip(((p - self.A[i]) @ ab) / (ab @ ab + 1e-300), 0, 1)
                q = self.A[i] + t[:, None] * ab
                d = np.minimum(d, np.linalg.norm(p - q, axis=1) - (self.r1[i] + (self.r2[i] - self.r1[i]) * t))
            for b in self.balls:
                if np.all(b[:3] + b[3] >= lo) and np.all(b[:3] - b[3] <= hi):
                    d = np.minimum(d, np.linalg.norm(p - b[:3], axis=1) - b[3])
            o = out[s:s + 20_000]
            out[s:s + 20_000] = np.where(np.isfinite(d), np.minimum(d, np.maximum(o, reach)), o)
        return out


# ----------------------------------------------------------------------------- resources
class Mesh:
    def __init__(self, V, T, beams=None, balls=None):
        self.V, self.T = V, T
        self.beams, self.balls = beams, balls
        self._sdf = self._beam = None

    def sdf(self):
        if self._sdf is None:
            self._sdf = MeshSDF(self.V, self.T)
        return self._sdf

    def beam_sdf(self):
        if self._beam is None:
            if self.beams is None or not len(self.beams):
                raise ImplicitError("beamlattice node points at an object without beams")
            balls = self.balls if self.balls is not None else np.zeros((0, 4))
            self._beam = BeamSDF(self.V, self.beams, balls)
        return self._beam


class Obj:
    def __init__(self, oid):
        self.id = oid
        self.name = ""
        self.mesh = None
        self.levelset = None          # dict
        self.components = []          # [(part, objectid, M)]


class Node:
    __slots__ = ("op", "id", "attrs", "ins", "outs")

    def __init__(self, op, nid, attrs, ins, outs):
        self.op, self.id, self.attrs, self.ins, self.outs = op, nid, attrs, ins, outs


class Func:
    kind = "implicit"

    def __init__(self, fid, name):
        self.id, self.name = fid, name
        self.inputs = {}              # ident -> kind ('s','v','m','r')
        self.nodes = {}               # ident -> Node
        self.outputs = {}             # ident -> (kind, ref)
        self._order = {}


class ImageFunc:
    kind = "image3d"

    def __init__(self, fid, name, image_id, attrs):
        self.id, self.name, self.image_id = fid, name, image_id
        self.offset = float(attrs.get("valueoffset", 0.0))
        self.scale = float(attrs.get("valuescale", 1.0))
        self.filter = attrs.get("filter", "linear")
        self.tiles = [attrs.get("tilestyle" + a, "wrap") for a in "uvw"]
        self.inputs = {"pos": "v"}
        self.outputs = {"color": ("v", None), "red": ("s", None), "green": ("s", None),
                        "blue": ("s", None), "alpha": ("s", None)}


KIND = {"scalar": "s", "vector": "v", "matrix": "m", "resourceid": "r",
        "scalarref": "s", "vectorref": "v", "matrixref": "m", "resourceref": "r"}

UNARY = {
    "sin": np.sin, "cos": np.cos, "tan": np.tan, "asin": np.arcsin, "acos": np.arccos, "atan": np.arctan,
    "abs": np.abs, "sqrt": np.sqrt, "log": np.log, "log2": np.log2, "log10": np.log10, "exp": np.exp,
    "cosh": np.cosh, "sinh": np.sinh, "tanh": np.tanh, "ceil": np.ceil, "floor": np.floor, "sign": np.sign,
    "round": lambda a: np.sign(a) * np.floor(np.abs(a) + 0.5),      # C round: halves away from zero
    "fract": lambda a: a - np.floor(a),
}
BINARY = {
    "addition": np.add, "subtraction": np.subtract, "multiplication": np.multiply, "division": np.divide,
    "min": np.minimum, "max": np.maximum, "pow": np.power, "fmod": np.fmod, "atan2": np.arctan2,
    "mod": lambda a, b: a - b * np.floor(a / b),
}
NATIVE = set(UNARY) | set(BINARY) | {
    "constant", "constvec", "constmat", "constresourceid", "composevector", "vectorfromscalar",
    "decomposevector", "composematrix", "matrixfromcolumns", "matrixfromrows", "dot", "cross",
    "matvecmultiplication", "matrixvectormultiplication", "transpose", "inverse", "length", "clamp",
    "select", "mesh", "unsignedmesh", "beamlattice", "functioncall", "functiongradient", "normalizedistance"}


def _lift(val, kind, to):
    """broadcast helper: a scalar meeting a vector or matrix gains trailing axes"""
    if kind == "s" and to == "v":
        return np.asarray(val)[..., None]
    if kind == "s" and to == "m":
        return np.asarray(val)[..., None, None]
    return val


# ----------------------------------------------------------------------------- the model
class Model:
    def __init__(self, path):
        self.path = path
        self.zf = zipfile.ZipFile(path)
        self.names = {n.lstrip("/").lower(): n for n in self.zf.namelist()}
        self.parts = {}               # part path -> {"objects": {}, "functions": {}, "images": {}}
        self.images = {}              # (part, id) -> ndarray (sheets, rows, cols, 4)
        self.warnings = []
        self.root = self._root_part()
        root = self._part(self.root)
        self.unit_name = root["unit"]
        self.unit = UNITS.get(self.unit_name, 1.0)
        self.shapes = []              # flattened build: dicts
        for it in root["build"]:
            part = it["path"] or self.root
            self._flatten(part, it["objectid"], it["M"], 0)
        if not self.shapes and not any(p["functions"] for p in self.parts.values()):
            raise ImplicitError("no build items, level sets or functions found in this 3MF")
        self._bbox = None

    # ---- package
    def _read(self, part):
        key = part.lstrip("/").lower()
        if key not in self.names:
            raise ImplicitError(f"part missing from the package: {part}")
        info = self.zf.getinfo(self.names[key])
        if info.file_size > MAX_PART_BYTES:
            raise ImplicitError(f"{part} is {info.file_size >> 20} MB, too large to read")
        return self.zf.read(info)

    def _root_part(self):
        try:
            rels = ET.fromstring(self._read("_rels/.rels"))
            for r in rels:
                if str(r.get("Type", "")).endswith("/3dmodel"):
                    return "/" + r.get("Target").lstrip("/")
        except (ImplicitError, ET.ParseError):
            pass
        for key, name in self.names.items():
            if key.endswith(".model"):
                return "/" + name.lstrip("/")
        raise ImplicitError("not a 3MF: no model part in the package")

    def _part(self, part):
        part = "/" + part.lstrip("/")
        if part in self.parts:
            return self.parts[part]
        try:
            model = ET.fromstring(self._read(part))
        except ET.ParseError as e:
            raise ImplicitError(f"{part}: XML error: {e}") from None
        P = {"objects": {}, "functions": {}, "images": {}, "build": [], "unit": model.get("unit", "millimeter")}
        self.parts[part] = P
        res = _kid(model, "resources")
        for el in (res if res is not None else []):
            tag = _local(el.tag)
            if tag == "object":
                self._object(part, P, el)
            elif tag == "implicitfunction":
                self._function(P, el)
            elif tag == "functionfromimage3d":
                P["functions"][_attr(el, "id")] = ImageFunc(_attr(el, "id"), _attr(el, "displayname", ""),
                                                            _attr(el, "image3did"), {_local(k): v for k, v in el.attrib.items()})
            elif tag == "image3d":
                st = _kid(el, "imagestack")
                if st is not None:
                    P["images"][_attr(el, "id")] = {
                        "rows": int(_attr(st, "rowcount")), "cols": int(_attr(st, "columncount")),
                        "sheets": [posixpath.normpath(posixpath.join(posixpath.dirname(part), _attr(s, "path")))
                                   for s in _kids(st, "imagesheet")]}
            elif tag == "function":                      # container form: <function><implicitfunction/></function>
                for sub in el:
                    if _local(sub.tag) == "implicitfunction":
                        sub.attrib.setdefault("id", _attr(el, "id"))
                        self._function(P, sub)
            elif tag == "levelset" and _attr(el, "id"):  # stand-alone level-set resource
                o = Obj(_attr(el, "id"))
                o.levelset = self._levelset(el)
                P["objects"][o.id] = o
        build = _kid(model, "build")
        for it in (build if build is not None else []):
            if _local(it.tag) == "item":
                P["build"].append({"objectid": _attr(it, "objectid"), "M": _mat3d(_attr(it, "transform")),
                                   "path": _attr(it, "path")})
        return P

    def _levelset(self, el):
        return {"functionid": _attr(el, "functionid"), "channel": (_attr(el, "channel") or "").split(":")[-1],
                "M": _mat3d(_attr(el, "transform")), "meshid": _attr(el, "meshid"),
                "bboxonly": str(_attr(el, "meshbboxonly", "false")).lower() in ("true", "1"),
                "fallback": float(_attr(el, "fallbackvalue", 0.0) or 0.0)}

    def _object(self, part, P, el):
        o = Obj(_attr(el, "id"))
        o.name = _attr(el, "name", "") or ""
        P["objects"][o.id] = o
        for c in el:
            tag = _local(c.tag)
            if tag == "mesh":
                vs = _kid(c, "vertices")
                ts = _kid(c, "triangles")
                V = np.array([[float(v.get("x")), float(v.get("y")), float(v.get("z"))] for v in (vs if vs is not None else [])],
                             dtype=np.float64).reshape(-1, 3)
                T = np.array([[int(t.get("v1")), int(t.get("v2")), int(t.get("v3"))] for t in (ts if ts is not None else [])],
                             dtype=np.int64).reshape(-1, 3)
                beams = balls = None
                bl = _kid(c, "beamlattice")
                if bl is not None:
                    r0 = float(_attr(bl, "radius", 1.0))
                    bs = _kid(bl, "beams")
                    rows = []
                    for b in (bs if bs is not None else []):
                        r1 = float(b.get("r1", r0))
                        rows.append((int(b.get("v1")), int(b.get("v2")), r1, float(b.get("r2", r1))))
                    beams = np.array(rows, dtype=np.float64).reshape(-1, 4)
                    bb = _kid(bl, "balls")
                    br = float(_attr(bl, "ballradius", r0))
                    balls = np.array([[*V[int(b.get("vindex"))], float(b.get("r", br))] for b in (bb if bb is not None else [])],
                                     dtype=np.float64).reshape(-1, 4)
                o.mesh = Mesh(V, T, beams, balls)
            elif tag == "levelset":
                o.levelset = self._levelset(c)
            elif tag == "components":
                for k in _kids(c, "component"):
                    o.components.append((_attr(k, "path") or part, _attr(k, "objectid"), _mat3d(_attr(k, "transform"))))

    def _function(self, P, el):
        f = Func(_attr(el, "id"), _attr(el, "displayname", "") or "")
        for c in el:
            tag = _local(c.tag)
            if tag == "in":
                for a in c:
                    f.inputs[_attr(a, "identifier")] = KIND.get(_local(a.tag), "s")
            elif tag == "out":
                for a in c:
                    f.outputs[_attr(a, "identifier")] = (KIND.get(_local(a.tag), "s"), _attr(a, "ref"))
            else:
                ins, outs = {}, {}
                for io_ in c:
                    if _local(io_.tag) == "in":
                        for a in io_:
                            ins[_attr(a, "identifier")] = (KIND.get(_local(a.tag), "s"), _attr(a, "ref"))
                    elif _local(io_.tag) == "out":
                        for a in io_:
                            outs[_attr(a, "identifier")] = KIND.get(_local(a.tag), "s")
                nid = _attr(c, "identifier")
                f.nodes[nid] = Node(tag.lower(), nid, {_local(k): v for k, v in c.attrib.items()}, ins, outs)
                if tag.lower() not in NATIVE:
                    self.warnings.append(f"function {f.id}: node type '{tag}' is not supported")
        P["functions"][f.id] = f

    def _flatten(self, part, oid, M, depth):
        if depth > 32:
            raise ImplicitError("components nest too deeply (a cycle?)")
        P = self._part(part)
        o = P["objects"].get(oid)
        if o is None:
            self.warnings.append(f"build references missing object {oid}")
            return
        if o.levelset is not None:
            self.shapes.append({"kind": "levelset", "part": "/" + part.lstrip("/"), "obj": o, "M": M,
                                "Minv": np.linalg.inv(M), "s": _scale_of(M)})
        elif o.mesh is not None and len(o.mesh.T):
            self.shapes.append({"kind": "mesh", "part": "/" + part.lstrip("/"), "obj": o, "M": M,
                                "Minv": np.linalg.inv(M), "s": _scale_of(M)})
        elif o.mesh is not None and o.mesh.beams is not None and len(o.mesh.beams):
            self.shapes.append({"kind": "beams", "part": "/" + part.lstrip("/"), "obj": o, "M": M,
                                "Minv": np.linalg.inv(M), "s": _scale_of(M)})
        for cpart, cid, CM in o.components:
            self._flatten(cpart, cid, M @ CM, depth + 1)

    # ---- image stacks
    def _stack(self, part, image_id):
        key = (part, image_id)
        if key not in self.images:
            from PIL import Image
            meta = self._part(part)["images"].get(image_id)
            if meta is None:
                raise ImplicitError(f"image3d {image_id} is not defined")
            sheets = []
            for sp in meta["sheets"]:
                im = Image.open(io.BytesIO(self._read(sp)))
                a = np.asarray(im)
                if im.mode in ("I;16", "I;16B", "I;16L", "I"):
                    a = a.astype(np.float32) / 65535.0
                    a = np.stack([a, a, a, np.ones_like(a)], -1)
                elif im.mode == "1":
                    a = a.astype(np.float32)
                    a = np.stack([a, a, a, np.ones_like(a)], -1)
                else:
                    scale = 65535.0 if a.dtype == np.uint16 else 255.0
                    if im.mode == "P":
                        im = im.convert("RGBA"); a = np.asarray(im); scale = 255.0
                    a = a.astype(np.float32) / scale
                    if a.ndim == 2:
                        a = np.stack([a, a, a, np.ones_like(a)], -1)
                    elif a.shape[2] == 2:
                        a = np.stack([a[..., 0], a[..., 0], a[..., 0], a[..., 1]], -1)
                    elif a.shape[2] == 3:
                        a = np.concatenate([a, np.ones_like(a[..., :1])], -1)
                sheets.append(a)
            self.images[key] = np.stack(sheets)           # (sheet, row, col, 4)
        return self.images[key]

    def _sample_image(self, part, fn, pos):
        vol = self._stack(part, fn.image_id)
        ns, nr, nc = vol.shape[:3]
        pos = np.asarray(pos, dtype=np.float64)
        shape = pos.shape[:-1]
        uvw = pos.reshape(-1, 3)
        idx = []
        # column <- u, row <- v (v = 0 is the last row: 3MF textures start bottom-left), sheet <- w
        for s, n, style, flip in ((uvw[:, 0], nc, fn.tiles[0], False), (uvw[:, 1], nr, fn.tiles[1], True),
                                  (uvw[:, 2], ns, fn.tiles[2], False)):
            if style == "mirror":
                s = 1 - np.abs(s - 2 * np.floor(s / 2) - 1)
            elif style == "clamp":
                s = np.clip(s, 0, 1)
            else:
                s = s - np.floor(s)
            f = (1 - s if flip else s) * n - 0.5          # continuous voxel index, centres at integers
            idx.append((f, n, style == "wrap"))
        if fn.filter == "nearest":
            ii = []
            for f, n, wrap in idx:
                i = np.ceil(f - 0.5).astype(np.int64)      # ties go to the lower index
                ii.append(np.mod(i, n) if wrap else np.clip(i, 0, n - 1))
            val = vol[ii[2], ii[1], ii[0]]
        else:
            lo, hi, t = [], [], []
            for f, n, wrap in idx:
                i0 = np.floor(f).astype(np.int64)
                t.append((f - i0).astype(np.float32))
                if wrap:
                    lo.append(np.mod(i0, n)); hi.append(np.mod(i0 + 1, n))
                else:
                    lo.append(np.clip(i0, 0, n - 1)); hi.append(np.clip(i0 + 1, 0, n - 1))
            tx, ty, tz = (a[:, None] for a in t)
            val = 0
            for kz, wz in ((lo[2], 1 - tz), (hi[2], tz)):
                for ky, wy in ((lo[1], 1 - ty), (hi[1], ty)):
                    val = val + wz * wy * (vol[kz, ky, lo[0]] * (1 - tx) + vol[kz, ky, hi[0]] * tx)
        val = val.astype(np.float64) * fn.scale + fn.offset
        val = val.reshape(shape + (4,))
        return {"color": val[..., :3], "red": val[..., 0], "green": val[..., 1], "blue": val[..., 2], "alpha": val[..., 3]}

    # ---- function evaluation
    def function(self, part, fid):
        f = self._part(part)["functions"].get(str(fid))
        if f is None:
            raise ImplicitError(f"function {fid} is not defined")
        return f

    def call(self, part, fid, inputs, want=None, depth=0):
        """evaluate function `fid` of model part `part`; inputs: ident -> array"""
        if depth > 48:
            raise ImplicitError("functions call each other too deeply (a cycle?)")
        fn = self.function(part, fid)
        if fn.kind == "image3d":
            if "pos" not in inputs:
                raise ImplicitError(f"function {fid} needs the input 'pos'")
            return self._sample_image(part, fn, inputs["pos"])
        want = tuple(sorted(fn.outputs)) if want is None else tuple(sorted(want))
        for w in want:
            if w not in fn.outputs:
                raise ImplicitError(f"function {fid} ({fn.name}) has no output '{w}'; it has: {', '.join(fn.outputs)}")
        order = fn._order.get(want)
        if order is None:
            order = fn._order[want] = self._toposort(fn, want)
        vals = {}

        def get(ref):
            n, _, o = (ref or "").partition(".")
            if n == "inputs":
                if o not in inputs:
                    raise ImplicitError(f"function {fid} ({fn.name}): input '{o}' was not supplied")
                return inputs[o]
            try:
                return vals[n][o]
            except KeyError:
                raise ImplicitError(f"function {fid}: reference '{ref}' does not resolve") from None

        with np.errstate(all="ignore"):
            for nid in order:
                node = fn.nodes[nid]
                res = self._node(part, fn, node, get, depth)
                if len(res) == 1 and len(node.outs) == 1:        # tolerate a differently named single output
                    res[next(iter(node.outs))] = next(iter(res.values()))
                vals[nid] = res
            return {w: get(fn.outputs[w][1]) for w in want}

    @staticmethod
    def _toposort(fn, want):
        order, state = [], {}
        stack = []
        for w in want:
            n = (fn.outputs[w][1] or "").partition(".")[0]
            if n and n != "inputs":
                stack.append((n, False))
        while stack:
            n, done = stack.pop()
            if done:
                state[n] = 2
                order.append(n)
                continue
            if state.get(n) == 2:
                continue
            if state.get(n) == 1:
                raise ImplicitError(f"function {fn.id}: the node graph has a cycle at '{n}'")
            if n not in fn.nodes:
                raise ImplicitError(f"function {fn.id}: node '{n}' is referenced but not defined")
            state[n] = 1
            stack.append((n, True))
            for _, ref in fn.nodes[n].ins.values():
                d = (ref or "").partition(".")[0]
                if d and d != "inputs" and state.get(d) != 2:
                    stack.append((d, False))
        return order

    def _node(self, part, fn, node, get, depth):
        op, a = node.op, node.attrs

        def arg(name):
            if name not in node.ins:
                raise ImplicitError(f"function {fn.id}: node '{node.id}' ({op}) is missing input '{name}'")
            return get(node.ins[name][1])

        def kind(name):
            return node.ins[name][0]

        if op in UNARY:
            return {"result": UNARY[op](arg("A"))}
        if op in BINARY:
            A, B, ka, kb = arg("A"), arg("B"), kind("A"), kind("B")
            if ka != kb:
                A, B = _lift(A, ka, kb), _lift(B, kb, ka)
            return {"result": BINARY[op](A, B)}
        if op == "constant":
            return {"value": np.float64(a.get("value", 0.0))}
        if op == "constvec":
            return {"vector": np.array([float(a.get(k, 0.0)) for k in "xyz"])}
        if op == "constmat":
            m = np.array([float(t) for t in a.get("matrix", "").split()])
            if m.size != 16:
                raise ImplicitError(f"constmat '{node.id}' needs 16 numbers")
            return {"matrix": m.reshape(4, 4)}
        if op == "constresourceid":
            return {"value": str(a.get("value", a.get("resourceid", "")))}
        if op == "composevector":
            x, y, z = np.broadcast_arrays(arg("x"), arg("y"), arg("z"))
            return {"result": np.stack([x, y, z], -1)}
        if op == "vectorfromscalar":
            s = np.asarray(arg("A"))
            return {"result": np.stack([s, s, s], -1)}
        if op == "decomposevector":
            v = np.asarray(arg("A"))
            return {"x": v[..., 0], "y": v[..., 1], "z": v[..., 2]}
        if op == "composematrix":
            el = np.broadcast_arrays(*[arg(f"m{r}{c}") for r in range(4) for c in range(4)])
            return {"result": np.stack(el, -1).reshape(el[0].shape + (4, 4))}
        if op in ("matrixfromcolumns", "matrixfromrows"):
            cols = np.broadcast_arrays(*[np.asarray(arg(k)) for k in "ABCD"])
            M = np.zeros(cols[0].shape[:-1] + (4, 4))
            for i, c in enumerate(cols):
                if op == "matrixfromcolumns":
                    M[..., :3, i] = c
                else:
                    M[..., i, :3] = c
            M[..., 3, 3] = 1.0
            return {"matrix": M, "result": M}
        if op == "dot":
            return {"result": (np.asarray(arg("A")) * np.asarray(arg("B"))).sum(-1)}
        if op == "cross":
            return {"result": np.cross(arg("A"), arg("B"))}
        if op == "length":
            return {"result": np.linalg.norm(np.asarray(arg("A")), axis=-1)}
        if op in ("matvecmultiplication", "matrixvectormultiplication"):
            M, v = np.asarray(arg("A")), np.asarray(arg("B"))
            return {"result": np.einsum("...ij,...j->...i", M[..., :3, :3], v) + M[..., :3, 3]}
        if op == "transpose":
            return {"result": np.swapaxes(np.asarray(arg("A")), -1, -2)}
        if op == "inverse":
            M = np.asarray(arg("A"))
            try:
                return {"result": np.linalg.inv(M)}
            except np.linalg.LinAlgError:
                return {"result": np.full(M.shape, np.nan)}
        if op == "clamp":
            A, lo, hi = arg("A"), arg("min"), arg("max")
            lo, hi = _lift(lo, kind("min"), kind("A")), _lift(hi, kind("max"), kind("A"))
            return {"result": np.maximum(lo, np.minimum(A, hi))}
        if op == "select":
            A, B, C, D = (arg(k) for k in "ABCD")
            return {"result": np.where(np.asarray(A) < np.asarray(B), C, D)}
        if op in ("mesh", "unsignedmesh", "beamlattice"):
            pos = np.asarray(arg("pos"), dtype=np.float64)
            rid = arg("mesh" if op != "beamlattice" else "beamlattice") if (op != "beamlattice" and "mesh" in node.ins) or \
                (op == "beamlattice" and "beamlattice" in node.ins) else a.get("objectid")
            o = self._part(part)["objects"].get(str(rid))
            if o is None or o.mesh is None:
                raise ImplicitError(f"node '{node.id}' ({op}): object {rid} has no mesh")
            P = np.broadcast_to(pos, pos.shape if pos.ndim > 1 else (1, 3)).reshape(-1, 3)
            if op == "beamlattice":
                d = o.mesh.beam_sdf().query(P, float(a.get("accuraterange", 0.0) or 0.0))
            else:
                d = o.mesh.sdf().query(P, signed=(op == "mesh"))
            return {"distance": d.reshape(pos.shape[:-1])}
        if op in ("functioncall", "functiongradient", "normalizedistance"):
            if "functionID" not in node.ins:
                raise ImplicitError(f"node '{node.id}' ({op}) has no functionID input")
            fid = get(node.ins["functionID"][1])
            sub = {k: get(ref) for k, (_, ref) in node.ins.items() if k not in ("functionID", "step")}
            if op == "functioncall":
                return self.call(part, fid, sub, depth=depth + 1)
            out, vin = a.get("scalaroutput"), a.get("vectorinput")
            if not out or not vin or vin not in sub:
                raise ImplicitError(f"node '{node.id}' ({op}) needs scalaroutput and vectorinput")
            step = np.asarray(arg("step"), dtype=np.float64)
            p = np.asarray(sub[vin], dtype=np.float64)
            g = []
            for c in range(3):
                e = np.zeros(3); e[c] = 1.0
                d = step[..., None] * e
                hi = self.call(part, fid, dict(sub, **{vin: p + d}), (out,), depth + 1)[out]
                lo = self.call(part, fid, dict(sub, **{vin: p - d}), (out,), depth + 1)[out]
                g.append((hi - lo) / (2 * step))
            grad = np.stack(np.broadcast_arrays(*g), -1)
            mag = np.linalg.norm(grad, axis=-1)
            if op == "functiongradient":
                return {"gradient": grad, "magnitude": mag, "vector": grad / np.maximum(mag, 1e-30)[..., None]}
            f0 = self.call(part, fid, sub, (out,), depth + 1)[out]
            return {"result": f0 / np.maximum(mag, 1e-8)}
        raise ImplicitError(f"function {fn.id}: node type '{op}' is not supported")

    # ---- shapes
    def _mesh_of(self, part, oid):
        o = self._part(part)["objects"].get(str(oid))
        return o.mesh if o is not None else None

    def _shape_value(self, sh, Pw):
        """value of one build shape at points in model units (build coordinates)"""
        Po = _apply(sh["Minv"], Pw)
        o = sh["obj"]
        if sh["kind"] == "mesh":
            return o.mesh.sdf().query(Po) * sh["s"]
        if sh["kind"] == "beams":
            return o.mesh.beam_sdf().query(Po) * sh["s"]
        ls = o.levelset
        fn = self.function(sh["part"], ls["functionid"])
        vin = "pos" if "pos" in fn.inputs else next((k for k, t in fn.inputs.items() if t == "v"), "pos")
        ch = ls["channel"] or next(iter(fn.outputs))
        inputs = {vin: _apply(ls["M"], Po)}
        for k, t in fn.inputs.items():                      # other inputs are not bound by a level set
            if k not in inputs:
                inputs[k] = np.zeros(3) if t == "v" else (np.eye(4) if t == "m" else np.float64(0.0))
        f = np.asarray(self.call(sh["part"], ls["functionid"], inputs, (ch,))[ch], dtype=np.float64)
        f = np.broadcast_to(f, Po.shape[:1]).copy()
        f[~np.isfinite(f)] = ls["fallback"]          # the value is used as it comes, in object units
        mesh = self._mesh_of(sh["part"], ls["meshid"])
        if mesh is not None and len(mesh.V):
            if ls["bboxonly"] or not len(mesh.T):
                dom = box_sdf(Po, mesh.V.min(0), mesh.V.max(0))
            else:
                dom = mesh.sdf().query(Po)
            f = np.maximum(f, dom)                          # the shape only exists inside its domain
        return f * sh["s"]

    def field(self, P_mm, shapes=None):
        """level-set value at points in mm (build coordinates): union of the build's shapes"""
        P = np.asarray(P_mm, dtype=np.float64).reshape(-1, 3)
        out = np.full(len(P), np.inf)
        use = self.shapes if shapes is None else [self.shapes[i] for i in shapes]
        if not use:
            raise ImplicitError("this 3MF has functions but nothing in its build; pick a function to evaluate")
        for s in range(0, len(P), CHUNK):
            pw = P[s:s + CHUNK] / self.unit
            for sh in use:
                out[s:s + CHUNK] = np.minimum(out[s:s + CHUNK], self._shape_value(sh, pw) * self.unit)
        return out

    def function_field(self, P_mm, fid, channel=None, part=None):
        """a function's raw output at points in mm (no domain clipping, no build transform)"""
        part = part or self.root
        fn = self.function(part, fid)
        ch = channel or next(iter(fn.outputs))
        P = np.asarray(P_mm, dtype=np.float64).reshape(-1, 3)
        out = np.empty(len(P))
        vin = "pos" if "pos" in fn.inputs else next((k for k, t in fn.inputs.items() if t == "v"), "pos")
        for s in range(0, len(P), CHUNK):
            inputs = {vin: P[s:s + CHUNK] / self.unit}
            for k, t in fn.inputs.items():
                if k not in inputs:
                    inputs[k] = np.zeros(3) if t == "v" else (np.eye(4) if t == "m" else np.float64(0.0))
            v = np.asarray(self.call(part, fid, inputs, (ch,))[ch], dtype=np.float64)
            if v.ndim > 1 and v.shape[-1] == 3:
                v = np.linalg.norm(v, axis=-1)
            out[s:s + CHUNK] = np.broadcast_to(v, (len(inputs[vin]),))
        return out

    def bbox(self):
        """(lo, hi) in mm of everything in the build"""
        if self._bbox is None:
            lo, hi = np.full(3, np.inf), np.full(3, -np.inf)
            for sh in self.shapes:
                o = sh["obj"]
                mesh = o.mesh if sh["kind"] != "levelset" else self._mesh_of(sh["part"], o.levelset["meshid"])
                if mesh is None or not len(mesh.V):
                    continue
                c = np.array([[x, y, z] for x in (0, 1) for y in (0, 1) for z in (0, 1)], dtype=float)
                vlo, vhi = mesh.V.min(0), mesh.V.max(0)
                if sh["kind"] == "beams":
                    r = mesh.beam_sdf().rmax
                    vlo, vhi = vlo - r, vhi + r
                corners = _apply(sh["M"], vlo + c * (vhi - vlo)) * self.unit
                lo, hi = np.minimum(lo, corners.min(0)), np.maximum(hi, corners.max(0))
            if not np.all(np.isfinite(lo)):
                lo, hi = np.full(3, -50.0), np.full(3, 50.0)
                self.warnings.append("no bounding mesh found; using a 100 mm cube around the origin")
            self._bbox = (lo, hi)
        return self._bbox

    def info(self):
        lo, hi = self.bbox()
        funcs = []
        for part, P in self.parts.items():
            for f in P["functions"].values():
                d = {"id": f.id, "name": f.name, "type": f.kind, "outputs": list(f.outputs), "part": part}
                if f.kind == "implicit":
                    d["nodes"] = len(f.nodes)
                    d["inputs"] = dict(f.inputs)
                funcs.append(d)
        shapes = []
        for sh in self.shapes:
            o = sh["obj"]
            d = {"kind": sh["kind"], "object": o.id, "name": o.name}
            if sh["kind"] == "levelset":
                d.update(function=o.levelset["functionid"], channel=o.levelset["channel"],
                         bbox_only=o.levelset["bboxonly"])
            else:
                d["triangles"] = int(len(o.mesh.T))
            shapes.append(d)
        return {"file": os.path.basename(self.path), "unit": self.unit_name,
                "bbox": [[round(float(v), 4) for v in lo], [round(float(v), 4) for v in hi]],
                "size": [round(float(v), 4) for v in (hi - lo)],
                "shapes": shapes, "functions": funcs, "warnings": list(dict.fromkeys(self.warnings))}


# ----------------------------------------------------------------------------- cache + slicing
_MODELS = {}


def resolve(path, base_dir=None):
    """a bare file name is looked up next to the recipe, then in models/ and uploads/"""
    if os.path.isabs(path):
        return path
    here = os.path.dirname(os.path.abspath(__file__))
    for d in ([base_dir] if base_dir else []) + [os.path.join(here, "models"), os.path.join(here, "uploads"), here]:
        if os.path.exists(os.path.join(d, path)):
            return os.path.join(d, path)
    raise ImplicitError(f"3MF file not found: {path}")


def load(path, base_dir=None):
    path = os.path.abspath(resolve(path, base_dir))
    st = os.stat(path)
    key = (path, st.st_mtime_ns, st.st_size)
    m = _MODELS.get(key)
    if m is None:
        try:
            m = Model(path)
        except zipfile.BadZipFile:
            raise ImplicitError(f"{os.path.basename(path)} is not a 3MF (zip) file") from None
        for k in [k for k in _MODELS if k[0] == path]:
            del _MODELS[k]
        _MODELS[key] = m
    return m


AXES = {"z": (0, 1, 2), "y": (0, 2, 1), "x": (1, 2, 0)}     # (across, up, normal) model axes


def plane_points(model, axis, pos, a, b):
    """model points (mm) for in-plane coordinates a (across) and b (up) at height `pos`"""
    ia, ib, ic = AXES[axis]
    P = np.empty(a.shape + (3,))
    P[..., ia], P[..., ib], P[..., ic] = a, b, pos
    return P


def _values(model, P, function=None, channel=None):
    if function:
        return model.function_field(P, function, channel)
    return model.field(P)


def slice_grid(model, axis="z", pos=None, res=0.5, pad=0.0, function=None, channel=None):
    """the section through the model's bounding box: (values[rows, cols], a0, b0, res).
    Row 0 is the lowest b (model up axis), so flip for an image."""
    lo, hi = model.bbox()
    ia, ib, ic = AXES[axis]
    if pos is None:
        pos = (lo[ic] + hi[ic]) / 2
    na = max(2, int(math.ceil((hi[ia] - lo[ia] + 2 * pad) / res)) + 1)
    nb = max(2, int(math.ceil((hi[ib] - lo[ib] + 2 * pad) / res)) + 1)
    a = lo[ia] - pad + np.arange(na) * res
    b = lo[ib] - pad + np.arange(nb) * res
    A, B = np.meshgrid(a, b)
    v = _values(model, plane_points(model, axis, pos, A, B).reshape(-1, 3), function, channel)
    return v.reshape(nb, na), a[0], b[0], res


def _world_tris(model):
    """every mesh shape's triangles in mm, build coordinates: [(n, 3, 3) per shape]"""
    out = []
    for sh in model.shapes:
        m = sh["obj"].mesh
        V = _apply(sh["M"], m.V) * model.unit
        T = m.T if np.linalg.det(sh["M"][:3, :3]) >= 0 else m.T[:, ::-1]      # a mirror flips the winding
        out.append(V[T])
    return out


def mesh_only(model):
    return bool(model.shapes) and all(sh["kind"] == "mesh" for sh in model.shapes)


def _section_segments(tri, ic, pos):
    """segments where triangles (n, 3, 3) cross the plane coordinate[ic] = pos: (m, 2, 3)"""
    d = tri[:, :, ic] - pos
    d = np.where(d == 0, 1e-9, d)                      # a vertex exactly on the plane counts as above
    side = d > 0
    cut = (side.any(1)) & (~side.all(1))
    tri, d, side = tri[cut], d[cut], side[cut]
    pts = []
    for i, j in ((0, 1), (1, 2), (2, 0)):
        x = side[:, i] != side[:, j]
        t = d[:, i] / (d[:, i] - d[:, j] + np.where(x, 0, 1.0))
        pts.append((x, tri[:, i] + (tri[:, j] - tri[:, i]) * t[:, None]))
    seg = np.empty((len(tri), 2, 3))
    k = np.zeros(len(tri), dtype=int)
    for x, p in pts:                                   # each cut triangle has exactly two crossing edges
        idx = np.nonzero(x)[0]
        seg[idx, k[idx]] = p[idx]
        k[idx] += 1
    return seg


def _fill_even_odd(seg, nx, ny):
    """even-odd fill of closed outlines given as segments in pixel coordinates (m, 2, 2) -> bool"""
    acc = np.zeros((ny, nx + 1), dtype=np.int32)
    x0, y0, x1, y1 = seg[:, 0, 0], seg[:, 0, 1], seg[:, 1, 0], seg[:, 1, 1]
    sw = y0 > y1
    x0, x1 = np.where(sw, x1, x0), np.where(sw, x0, x1)
    y0, y1 = np.where(sw, y1, y0), np.where(sw, y0, y1)
    r0 = np.maximum(np.ceil(y0 - 0.5).astype(np.int64), 0)           # pixel centres at integers + 0.5
    r1 = np.minimum(np.ceil(y1 - 0.5).astype(np.int64), ny)          # rows r0 .. r1-1
    n = np.maximum(r1 - r0, 0).astype(np.intp)                       # np.repeat takes counts in the platform's own size (32-bit in a browser)
    if n.sum() == 0:
        return np.zeros((ny, nx), dtype=bool)
    si = np.repeat(np.arange(len(seg)), n)
    rows = np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n) + r0[si]
    yc = rows + 0.5
    xs = x0[si] + (x1[si] - x0[si]) * (yc - y0[si]) / (y1[si] - y0[si])
    cols = np.clip(np.ceil(xs - 0.5).astype(np.int64), 0, nx)
    np.add.at(acc, (rows, cols), 1)
    return (np.cumsum(acc, axis=1)[:, :nx] & 1).astype(bool)


def _mesh_page_slice(model, ic, pos, to_page, nx, ny, er, ss=4):
    """signed in-plane distance (page mm) of a mesh section on the page raster.
    Outlines are filled at `ss` x resolution, so edges are placed to a fraction of a cell."""
    from scipy.ndimage import distance_transform_edt
    inside = np.zeros((ny * ss, nx * ss), dtype=bool)
    for tri in _world_tris(model):
        seg = _section_segments(tri, ic, pos)
        if len(seg):
            px, py = to_page(seg)
            # cell j covers page [(j - 0.5) er, (j + 0.5) er]: shift so that raster pixels tile it
            pix = np.stack([(px / er + 0.5) * ss, (py / er + 0.5) * ss], -1)
            inside |= _fill_even_odd(pix, nx * ss, ny * ss)
    cov = inside.reshape(ny, ss, nx, ss).mean((1, 3))
    full, empty = cov >= 1, cov <= 0
    v = (0.5 - cov) * er
    if full.any():
        v = np.where(full, -(distance_transform_edt(full) - 0.5) * er, v)
    if empty.any():
        v = np.where(empty, (distance_transform_edt(empty) - 0.5) * er, v)
    return v


_SLICE_CACHE = {}


def page_slice(model, W, H, res, spec):
    """raw level-set values (page mm) on a page raster, y down.

    spec: axis ("z"), z (slice height in model mm; default = middle), place {cx, cy, scale, rot}
    (page position of the model's bounding-box centre, default the page centre), eval_res,
    normalize (divide by the gradient length so any function reads as a distance),
    function / channel (evaluate one function instead of the build)."""
    import json
    key = (model.path, id(model), round(W, 4), round(H, 4), round(res, 5),
           json.dumps({k: v for k, v in spec.items() if k not in ("mode", "range", "invert", "implicit")}, sort_keys=True))
    if key in _SLICE_CACHE:
        return _SLICE_CACHE[key]
    axis = spec.get("axis", "z")
    if axis not in AXES:
        raise ImplicitError(f"axis must be x, y or z, not {axis!r}")
    lo, hi = model.bbox()
    ia, ib, ic = AXES[axis]
    pos = float(spec["z"]) if spec.get("z") is not None else float((lo[ic] + hi[ic]) / 2)
    pl = spec.get("place") or {}
    scale = float(pl.get("scale", 1.0)) or 1.0
    rot = math.radians(float(pl.get("rot", 0.0)))
    cx, cy = float(pl.get("cx", W / 2)), float(pl.get("cy", H / 2))
    ca, cb = (lo[ia] + hi[ia]) / 2, (lo[ib] + hi[ib]) / 2
    er = float(spec.get("eval_res") or max(res, 0.2))
    while (W / er + 1) * (H / er + 1) > 2.5e6:             # keep one slice under ~2.5 M samples
        er *= 1.25
    nx, ny = int(math.ceil(W / er)) + 1, int(math.ceil(H / er)) + 1
    px, py = np.meshgrid(np.arange(nx) * er, np.arange(ny) * er)
    dx, dy = (px - cx) / scale, -(py - cy) / scale          # page y runs down, model up
    c, s = math.cos(-rot), math.sin(-rot)
    a = ca + dx * c - dy * s
    b = cb + dx * s + dy * c
    fn, ch = spec.get("function"), spec.get("channel")
    if not fn and mesh_only(model):
        # plain meshes: cut the triangles with the plane (fast, and the outline is exact)
        def to_page(seg):
            da, db = seg[..., ia] - ca, seg[..., ib] - cb
            cr, sr = math.cos(rot), math.sin(rot)
            return cx + (da * cr - db * sr) * scale, cy - (da * sr + db * cr) * scale
        v = _mesh_page_slice(model, ic, pos, to_page, nx, ny, er)
        return _finish_slice(key, v, W, H, res, er, ny, nx)
    P = plane_points(model, axis, pos, a, b).reshape(-1, 3)
    # only evaluate near the model: far outside, the distance to the bounding box is enough
    out_d = box_sdf(P, lo, hi)
    v = np.where(out_d > 0, out_d + 1e-6, 0.0)
    # (30 page mm is the widest fade the tone modes use)
    near = out_d <= max(30.0 / scale, 2 * er / scale) if not fn else np.ones(len(P), bool)
    if near.any():
        v[near] = _values(model, P[near], fn, ch)
        if spec.get("normalize"):
            hstep = er / scale
            g = np.zeros(int(near.sum()))
            for k in range(3):
                e = np.zeros(3); e[k] = hstep
                g += ((_values(model, P[near] + e, fn, ch) - _values(model, P[near] - e, fn, ch)) / (2 * hstep)) ** 2
            v[near] = v[near] / np.maximum(np.sqrt(g), 1e-6)
    return _finish_slice(key, v.reshape(ny, nx) * scale, W, H, res, er, ny, nx)


def _finish_slice(key, v, W, H, res, er, ny, nx):
    gx, gy = int(math.ceil(W / res)) + 1, int(math.ceil(H / res)) + 1
    if (ny, nx) != (gy, gx):
        from scipy.ndimage import map_coordinates
        yy, xx = np.meshgrid(np.arange(gy) * res / er, np.arange(gx) * res / er, indexing="ij")
        v = map_coordinates(v, [yy, xx], order=1, mode="nearest")
    if len(_SLICE_CACHE) > 12:
        _SLICE_CACHE.pop(next(iter(_SLICE_CACHE)))
    _SLICE_CACHE[key] = v
    return v


def tone_from(v, spec, res):
    """darkness 0..1 from raw level-set values (negative inside)"""
    mode = spec.get("mode", "solid")
    rng = max(1e-6, float(spec.get("range", 5.0)))
    if mode == "raw":
        return v
    if mode == "solid":
        t = np.clip(0.5 - v / max(res, 1e-6), 0, 1)
    elif mode == "depth":                                  # darker the deeper inside
        t = np.clip(-v / rng, 0, 1)
    elif mode == "wall":                                   # dark at the wall, fading inwards
        t = np.where(v <= 0, np.clip(1 + v / rng, 0, 1), 0.0)
    elif mode == "shell":                                  # a band either side of the surface
        t = np.clip((rng - np.abs(v)) / max(res, 1e-6) + 0.5, 0, 1)
    elif mode == "glow":                                   # outside, fading away from the surface
        t = np.where(v > 0, np.clip(1 - v / rng, 0, 1), 0.0)
    elif mode == "value":                                  # the raw value mapped lo..hi -> 0..1
        lo, hi = spec.get("lo", -rng), spec.get("hi", rng)
        t = np.clip((v - lo) / ((hi - lo) or 1e-6), 0, 1)
    else:
        raise ImplicitError(f"unknown implicit mode {mode!r}")
    return 1.0 - t if spec.get("invert") else t


# ----------------------------------------------------------------------------- preview mesh
_MESH_CACHE = {}


def preview_mesh(model, n=96, function=None, channel=None):
    """marching-cubes surface of the zero level: (vertices mm, normals, triangles)"""
    from skimage.measure import marching_cubes
    key = (model.path, id(model), n, function, channel)
    if key in _MESH_CACHE:
        return _MESH_CACHE[key]
    if not function and mesh_only(model):                # a plain mesh is shown as it is, flat shaded
        tri = np.concatenate(_world_tris(model))
        fn_ = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        fn_ /= np.maximum(np.linalg.norm(fn_, axis=1, keepdims=True), 1e-30)
        res = (tri.reshape(-1, 3).astype(np.float32), np.repeat(fn_, 3, axis=0).astype(np.float32),
               np.arange(len(tri) * 3, dtype=np.uint32).reshape(-1, 3))
        _MESH_CACHE[key] = res
        return res
    lo, hi = model.bbox()
    size = hi - lo
    h = float(size.max()) / n
    dims = np.maximum(3, np.ceil(size / h).astype(int) + 3)       # one cell of margin all round
    axes = [lo[i] - h + np.arange(dims[i]) * h for i in range(3)]
    X, Y, Z = np.meshgrid(*axes, indexing="ij")
    vol = _values(model, np.stack([X, Y, Z], -1).reshape(-1, 3), function, channel).reshape(X.shape)
    if not (np.nanmin(vol) < 0 < np.nanmax(vol)):
        res = (np.zeros((0, 3), np.float32), np.zeros((0, 3), np.float32), np.zeros((0, 3), np.uint32))
    else:
        vol = np.nan_to_num(vol, nan=1.0, posinf=1e6, neginf=-1e6)
        # "descent" winds the triangles counter-clockwise seen from outside; skimage's normals point in
        V, T, N, _ = marching_cubes(vol, level=0.0, spacing=(h, h, h), gradient_direction="descent")
        V = V + np.array([a[0] for a in axes])
        res = (V.astype(np.float32), (-N).astype(np.float32), T.astype(np.uint32))
    if len(_MESH_CACHE) > 6:
        _MESH_CACHE.pop(next(iter(_MESH_CACHE)))
    _MESH_CACHE[key] = res
    return res


# ----------------------------------------------------------------------------- command line
def main():
    import argparse
    import json
    ap = argparse.ArgumentParser(description="inspect or slice a 3MF implicit / volumetric file")
    ap.add_argument("file")
    ap.add_argument("--z", type=float, help="slice height in mm (default: the middle)")
    ap.add_argument("--axis", default="z", choices=list(AXES))
    ap.add_argument("--res", type=float, default=0.25, help="mm per pixel")
    ap.add_argument("--png", help="write the slice here (black = inside)")
    a = ap.parse_args()
    m = load(a.file)
    print(json.dumps(m.info(), indent=1))
    if a.png:
        from PIL import Image
        v, a0, b0, res = slice_grid(m, a.axis, a.z, a.res, pad=2 * a.res)
        im = (255 * (1 - np.clip(0.5 - v / res, 0, 1))).astype(np.uint8)[::-1]
        Image.fromarray(im).save(a.png)
        print(f"slice {im.shape[1]} x {im.shape[0]} px -> {a.png}; inside fraction {float((v < 0).mean()):.3f}")


if __name__ == "__main__":
    sys.exit(main())
