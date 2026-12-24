"""Fields: every hatch parameter can vary across the page.

A field is rasterised once onto the canvas grid (mm, y down, `res` mm per cell) and
sampled bilinearly. Two kinds:
  Scalar  - tone, spacing, amplitude, thresholds ... (any units)
  Orient  - line direction mod 180, stored as (cos 2a, sin 2a) so it interpolates
            without wrap-around jumps.

Specs (anything a recipe parameter can be):
  0.6                                 constant
  "tone"                              a named field from the recipe's "fields"
  {"image": "photo.jpg", ...}         darkness 0..1 (1 = black); see image_field
  {"expr": "0.4 + 0.3*sin(x/15)"}     numpy expression; x, y (mm), u, v (0..1),
                                      r (mm from centre), theta (deg), W, H and every
                                      named field are in scope
  {"noise": 20, "octaves": 3, "seed": 1}   fractal value noise 0..1, feature size mm
  {"flow": "tone", "blur": 2, "mode": "contour"}   orientation from a field's edges
                                      (contour = along edges, gradient = across)
  {"implicit": "part.3mf", "z": 12}   a slice through a 3MF implicit model; see implicit_field
  {"dist": <field or shapes>, "range": 20}   distance from an object's outline; see dist_field
"""
import math

import numpy as np
from PIL import Image, ImageFilter, ImageOps
from scipy import ndimage


class Grid:
    def __init__(self, W, H, res):
        self.W, self.H, self.res = float(W), float(H), float(res)
        self.nx = int(math.ceil(W / res)) + 1
        self.ny = int(math.ceil(H / res)) + 1
        xs = np.arange(self.nx) * res
        ys = np.arange(self.ny) * res
        self.x, self.y = np.meshgrid(xs, ys)          # shape (ny, nx)


class Scalar:
    kind = "scalar"

    def __init__(self, grid, raster):
        self.g = grid
        self.a = np.asarray(raster, dtype=np.float64)
        if self.a.ndim == 0:
            self.const = float(self.a)
            self.a = None
        else:
            self.const = None

    def at(self, x, y):
        """bilinear sample at one point (fast path for the streamline loop)"""
        if self.const is not None:
            return self.const
        return _bilinear(self.a, x / self.g.res, y / self.g.res)

    def raster(self):
        if self.const is not None:
            return np.full((self.g.ny, self.g.nx), self.const)
        return self.a

    def at_many(self, xs, ys):
        """bilinear samples at many points at once"""
        xs = np.asarray(xs, dtype=float)
        if self.const is not None:
            return np.full(xs.shape, self.const)
        from scipy.ndimage import map_coordinates
        return map_coordinates(self.a, [np.asarray(ys, float) / self.g.res, xs / self.g.res], order=1, mode="nearest")


class Orient:
    kind = "orient"

    def __init__(self, grid, c2, s2):
        self.g = grid
        self.c2 = np.asarray(c2, dtype=np.float64)
        self.s2 = np.asarray(s2, dtype=np.float64)
        self.const = None
        if self.c2.ndim == 0:
            a = 0.5 * math.atan2(float(self.s2), float(self.c2))
            self.const = (math.cos(a), math.sin(a))

    @classmethod
    def from_degrees(cls, grid, deg):
        r = np.radians(np.asarray(deg, dtype=np.float64)) * 2
        return cls(grid, np.cos(r), np.sin(r))

    def rotated(self, deg):
        o = math.radians(deg) * 2
        c, s = math.cos(o), math.sin(o)
        return Orient(self.g, self.c2 * c - self.s2 * s, self.c2 * s + self.s2 * c)

    def dir(self, x, y):
        """unit direction (sign arbitrary) at a point"""
        if self.const is not None:
            return self.const
        fx, fy = x / self.g.res, y / self.g.res
        a = 0.5 * math.atan2(_bilinear(self.s2, fx, fy), _bilinear(self.c2, fx, fy))
        return math.cos(a), math.sin(a)


def _bilinear(a, fx, fy):
    ny, nx = a.shape
    if fx < 0: fx = 0.0
    if fy < 0: fy = 0.0
    if fx > nx - 1.001: fx = nx - 1.001
    if fy > ny - 1.001: fy = ny - 1.001
    i, j = int(fy), int(fx)
    ty, tx = fy - i, fx - j
    r0 = a[i]
    r1 = a[i + 1]
    top = r0[j] + (r0[j + 1] - r0[j]) * tx
    bot = r1[j] + (r1[j + 1] - r1[j]) * tx
    return float(top + (bot - top) * ty)


# --------------------------------------------------------------------------- builders
_IMAGE_CACHE = {}         # finished image rasters, reused between renders (the UI re-renders a lot)
_IMAGE_CACHE_MAX = 6


def image_field(grid, spec, base_dir="."):
    """darkness 0..1 from an image.
    keys: image (path), fit ("cover" | "contain" | "stretch"), invert, gamma,
          contrast, brightness (-1..1), blur (mm), white_cut (tone below -> 0)
    The raster is cached on (file, its mtime and size, spec, grid); callers get their own copy."""
    import json
    import os
    path = spec["image"]
    if not os.path.isabs(path):
        path = os.path.join(base_dir, path)
    st = os.stat(path)
    key = (os.path.realpath(path), st.st_mtime_ns, st.st_size,
           json.dumps(spec, sort_keys=True, default=str), grid.W, grid.H, grid.res)
    a = _IMAGE_CACHE.pop(key, None)
    if a is None:
        a = _image_field(grid, spec, path).a
        while len(_IMAGE_CACHE) >= _IMAGE_CACHE_MAX:
            _IMAGE_CACHE.pop(next(iter(_IMAGE_CACHE)))
    _IMAGE_CACHE[key] = a                         # re-inserted last = most recently used
    return Scalar(grid, a.copy())


def _image_field(grid, spec, path):
    im = ImageOps.exif_transpose(Image.open(path)).convert("L")     # a phone photo the way up it was taken
    if spec.get("place"):
        return _placed_image(grid, spec, im)
    tw, th = grid.nx, grid.ny
    fit = spec.get("fit", "cover")
    if fit == "stretch":
        im = im.resize((tw, th), Image.LANCZOS)
    else:
        sw, sh = im.size
        scale = (max if fit == "cover" else min)(tw / sw, th / sh)
        im = im.resize((max(1, round(sw * scale)), max(1, round(sh * scale))), Image.LANCZOS)
        canvas = Image.new("L", (tw, th), 255)
        canvas.paste(im, ((tw - im.size[0]) // 2, (th - im.size[1]) // 2))
        im = canvas
    if spec.get("blur"):
        im = im.filter(ImageFilter.GaussianBlur(spec["blur"] / grid.res))
    t = 1.0 - np.asarray(im, dtype=np.float64) / 255.0
    if spec.get("invert"):
        t = 1.0 - t
    t = np.clip(t + spec.get("brightness", 0.0), 0, 1)
    c = spec.get("contrast", 1.0)
    t = np.clip((t - 0.5) * c + 0.5, 0, 1)
    t = t ** spec.get("gamma", 1.0)
    if spec.get("white_cut"):
        t[t < spec["white_cut"]] = 0.0
    return Scalar(grid, t)


def _tone_adjust(t, spec):
    if spec.get("invert"):
        t = 1.0 - t
    t = np.clip(t + spec.get("brightness", 0.0), 0, 1)
    t = np.clip((t - 0.5) * spec.get("contrast", 1.0) + 0.5, 0, 1)
    t = t ** spec.get("gamma", 1.0)
    if spec.get("white_cut"):
        t[t < spec["white_cut"]] = 0.0
    return t


def _placed_image(grid, spec, im):
    """image mapped onto an exact rectangle of the page.
    place: {"x", "y" (mm, top-left of the unrotated rectangle), "w", "h" (mm), "rot" (deg,
    about the rectangle centre)}; the image is stretched to the rectangle (the UI keeps the
    aspect). Outside the rectangle the tone is `outside` (default 0 = white)."""
    from scipy.ndimage import map_coordinates
    pl = spec["place"]
    x0, y0 = float(pl.get("x", 0)), float(pl.get("y", 0))
    w, h = max(0.1, float(pl.get("w", 50))), max(0.1, float(pl.get("h", 50)))
    rot = math.radians(float(pl.get("rot", 0)))
    # keep enough source pixels for the rectangle at the grid resolution, no more
    sw, sh = im.size
    need = (max(2, int(w / grid.res * 1.5)), max(2, int(h / grid.res * 1.5)))
    if sw > need[0] * 2 or sh > need[1] * 2:
        im = im.resize(need, Image.LANCZOS)
    A = _tone_adjust(1.0 - np.asarray(im, dtype=np.float64) / 255.0, spec)
    ih, iw = A.shape
    cx, cy = x0 + w / 2, y0 + h / 2
    dx, dy = grid.x - cx, grid.y - cy
    c, s_ = math.cos(-rot), math.sin(-rot)
    lx = dx * c - dy * s_                       # into the rectangle's own axes
    ly = dx * s_ + dy * c
    u = (lx / w + 0.5) * (iw - 1)
    v = (ly / h + 0.5) * (ih - 1)
    out = map_coordinates(A, [v.ravel(), u.ravel()], order=1, cval=float(spec.get("outside", 0.0)),
                          mode="constant").reshape(grid.x.shape)
    inside = (np.abs(lx) <= w / 2) & (np.abs(ly) <= h / 2)
    out = np.where(inside, out, float(spec.get("outside", 0.0)))
    if spec.get("blur"):
        from scipy import ndimage
        out = ndimage.gaussian_filter(out, spec["blur"] / grid.res)
    return Scalar(grid, np.clip(out, 0, 1))


def noise_field(grid, spec):
    """fractal value noise 0..1, feature size spec['noise'] mm"""
    size = float(spec["noise"])
    rng = np.random.default_rng(spec.get("seed", 0))
    out = np.zeros((grid.ny, grid.nx))
    amp, total = 1.0, 0.0
    for _ in range(int(spec.get("octaves", 3))):
        cells_x = max(2, int(grid.W / size) + 3)
        cells_y = max(2, int(grid.H / size) + 3)
        coarse = rng.random((cells_y, cells_x))
        zy = grid.ny / (cells_y - 2)
        zx = grid.nx / (cells_x - 2)
        fine = ndimage.zoom(coarse, (zy, zx), order=3)[: grid.ny, : grid.nx]
        if fine.shape != out.shape:
            fine = np.pad(fine, ((0, grid.ny - fine.shape[0]), (0, grid.nx - fine.shape[1])), mode="edge")
        out += amp * fine
        total += amp
        amp *= 0.5
        size /= 2
    out /= total
    lo, hi = out.min(), out.max()
    return Scalar(grid, (out - lo) / (hi - lo + 1e-12))


def flow_field(grid, spec, src_field):
    """orientation from the edges of a scalar field (structure tensor).
    mode 'contour' runs along edges (wraps around forms), 'gradient' across them.
    Where there is no structure it falls back to `fallback` degrees."""
    src = src_field.raster()
    sig = max(0.5, spec.get("blur", 2.0) / grid.res)
    sm = ndimage.gaussian_filter(src, sig * 0.5)
    gx = ndimage.sobel(sm, axis=1)
    gy = ndimage.sobel(sm, axis=0)
    j11 = ndimage.gaussian_filter(gx * gx, sig)
    j22 = ndimage.gaussian_filter(gy * gy, sig)
    j12 = ndimage.gaussian_filter(gx * gy, sig)
    # doubled-angle vector of the gradient direction
    c2, s2 = j11 - j22, 2 * j12
    mag = np.hypot(c2, s2)
    if spec.get("mode", "contour") == "contour":
        c2, s2 = -c2, -s2                        # +90 deg = doubled +180
    ref = np.percentile(mag, 90) + 1e-12
    w = np.clip(mag / ref, 0, 1) ** spec.get("sharpness", 0.5)
    fb = math.radians(spec.get("fallback", 45.0)) * 2
    with np.errstate(invalid="ignore", divide="ignore"):
        uc = np.where(mag > 0, c2 / mag, 0)
        us = np.where(mag > 0, s2 / mag, 0)
    c2 = w * uc + (1 - w) * math.cos(fb)
    s2 = w * us + (1 - w) * math.sin(fb)
    # smooth once more in doubled space so the streamlines don't kink
    smooth = spec.get("smooth", 1.0) / grid.res
    if smooth > 0:
        c2 = ndimage.gaussian_filter(c2, smooth)
        s2 = ndimage.gaussian_filter(s2, smooth)
    return Orient(grid, c2, s2)


def implicit_field(grid, spec, base_dir="."):
    """a slice through a 3MF implicit / volumetric model (or a plain mesh 3MF).
    keys: implicit (path), axis ("z" | "x" | "y"), z (slice height, model mm; default the middle),
          mode: "solid" (1 inside) | "depth" (darker deeper in) | "wall" (dark at the wall, fading
                in) | "shell" (band around the surface) | "glow" (outside, fading away) |
                "value" (lo..hi -> 0..1) | "raw" (signed mm, negative inside: for expressions),
          range (mm, for depth / wall / shell / glow), invert, normalize (treat any function as a
          distance), place {"cx", "cy" (page mm of the model's centre), "scale", "rot" (deg)},
          function / channel (one function's output instead of the built shapes)"""
    import implicit3mf
    model = implicit3mf.load(spec["implicit"], base_dir)
    v = implicit3mf.page_slice(model, grid.W, grid.H, grid.res, spec)
    if v.shape != (grid.ny, grid.nx):
        v = np.pad(v, ((0, max(0, grid.ny - v.shape[0])), (0, max(0, grid.nx - v.shape[1]))), mode="edge")[:grid.ny, :grid.nx]
    return Scalar(grid, implicit3mf.tone_from(v, spec, grid.res))


def dist_tone(v, mode, rng, res):
    """darkness 0..1 from a signed distance in mm (negative inside the object)"""
    rng = max(1e-6, float(rng))
    res = max(1e-6, float(res))
    if mode == "raw":                                      # signed mm, for expressions
        return v
    if mode == "glow":                                     # dark at the outline, fading away outside
        return np.where(v > 0, np.clip(1 - v / rng, 0, 1), 0.0)
    if mode == "halo":                                     # the object dark, fading away outside
        return np.clip(1 - v / rng, 0, 1)
    if mode == "wall":                                     # dark at the outline, fading inwards
        return np.where(v <= 0, np.clip(1 + v / rng, 0, 1), 0.0)
    if mode == "depth":                                    # darker the deeper inside
        return np.clip(-v / rng, 0, 1)
    if mode == "edge":                                     # dark at the outline, fading both ways
        return np.clip(1 - np.abs(v) / rng, 0, 1)
    if mode == "solid":
        return np.clip(0.5 - v / res, 0, 1)
    if mode == "shell":                                    # a band either side of the outline
        return np.clip((rng - np.abs(v)) / res + 0.5, 0, 1)
    raise ValueError(f"unknown distance mode {mode!r}")


def dist_field(grid, spec, F):
    """distance from an object's outline, in mm, as a field: shade by it, or space lines by it.
    keys: dist: what the object is. Either any scalar field spec (an image, an expression, a field
                name): the object is where that field is above `threshold` (default 0.5); or
                {"shapes": [...]}: shapes as a layer mask takes them (rect / ellipse / polygon,
                each "include" or "exclude").
          mode: "glow" (1 at the outline, fading to 0 outside; default) | "halo" (the object itself 1
                too) | "wall" (fading inwards) | "depth" (darker deeper in) | "edge" (fading both
                ways) | "solid" | "shell" (a band) | "raw" (signed mm, negative inside: for expressions)
          range (mm the fade takes, default 20), invert (1 - value), gain (multiplies it)"""
    src = spec["dist"]
    if isinstance(src, dict) and "shapes" in src:
        import compose
        ins = compose.build_mask(src["shapes"], F)
        inside = ins(grid.x, grid.y) if ins else np.zeros((grid.ny, grid.nx), dtype=bool)
    else:
        inside = F.scalar(src).raster() > float(spec.get("threshold", 0.5))
    far = 4.0 * math.hypot(grid.W, grid.H)                 # no object at all: far away everywhere
    if not inside.any():
        v = np.full(inside.shape, far)
    elif inside.all():
        v = np.full(inside.shape, -far)
    else:                                                  # cell centres sit half a cell from the outline
        v = (np.where(inside, 0.0, ndimage.distance_transform_edt(~inside) - 0.5)
             - np.where(inside, ndimage.distance_transform_edt(inside) - 0.5, 0.0)) * grid.res
    mode = spec.get("mode", "glow")
    t = dist_tone(v, mode, spec.get("range", 20.0), grid.res)
    if mode != "raw":
        if spec.get("invert"):
            t = 1.0 - t
        t = t * float(spec.get("gain", 1.0))
    return Scalar(grid, t)


EXPR_NS = {k: getattr(np, k) for k in (
    "sin", "cos", "tan", "arctan2", "exp", "log", "sqrt", "abs", "clip", "minimum",
    "maximum", "where", "floor", "ceil", "mod", "radians", "degrees", "hypot", "tanh")}
EXPR_NS.update(pi=math.pi, np=np)


def expr_field(grid, spec, scalars):
    ns = dict(EXPR_NS)
    cx, cy = grid.W / 2, grid.H / 2
    ns.update(x=grid.x, y=grid.y, u=grid.x / grid.W, v=grid.y / grid.H, W=grid.W, H=grid.H,
              r=np.hypot(grid.x - cx, grid.y - cy),
              theta=np.degrees(np.arctan2(grid.y - cy, grid.x - cx)),
              smoothstep=lambda a, b, t: np.clip((t - a) / (b - a), 0, 1) ** 2 * (3 - 2 * np.clip((t - a) / (b - a), 0, 1)))
    for k, f in scalars.items():
        ns[k] = f.raster()
    val = eval(spec["expr"], {"__builtins__": {}}, ns)      # recipe is the user's own file
    val = np.broadcast_to(np.asarray(val, dtype=np.float64), (grid.ny, grid.nx)).copy()
    return Scalar(grid, val)


class FieldSet:
    """named fields from a recipe, plus resolution of inline specs"""

    def __init__(self, grid, specs, base_dir="."):
        self.g = grid
        self.base_dir = base_dir
        self.scalars = {}
        self.orients = {}
        for name, spec in (specs or {}).items():     # in order: later fields may use earlier
            f = self._build(spec)
            (self.orients if f.kind == "orient" else self.scalars)[name] = f

    def _build(self, spec):
        g = self.g
        if isinstance(spec, (Scalar, Orient)):
            return spec
        if isinstance(spec, (int, float)):
            return Scalar(g, float(spec))
        if isinstance(spec, str):
            if spec in self.scalars:
                return self.scalars[spec]
            if spec in self.orients:
                return self.orients[spec]
            return expr_field(g, {"expr": spec}, self.scalars)   # bare string = expression
        if "implicit" in spec:
            return implicit_field(g, spec, self.base_dir)
        if "dist" in spec:
            return dist_field(g, spec, self)
        if "image" in spec:
            return image_field(g, spec, self.base_dir)
        if "noise" in spec:
            return noise_field(g, spec)
        if "flow" in spec:
            return flow_field(g, spec, self.scalar(spec["flow"]))
        if "expr" in spec:
            return expr_field(g, spec, self.scalars)
        raise ValueError(f"unknown field spec: {spec}")

    def scalar(self, spec):
        f = self._build(spec)
        if f.kind != "scalar":
            raise ValueError(f"{spec} is a direction field, a number was expected")
        return f

    def orient(self, spec):
        """angle in degrees (number / scalar field / expression) or a flow field"""
        f = self._build(spec)
        if f.kind == "orient":
            return f
        if f.const is not None:
            return Orient.from_degrees(self.g, f.const)
        return Orient.from_degrees(self.g, f.raster())
