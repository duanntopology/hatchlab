"""Synthetic test image: a lit sphere and a torus on a soft gradient, so every style has
smooth tone ramps, hard edges and curved forms to follow."""
import os

import numpy as np
from PIL import Image

N = 800
y, x = np.mgrid[0:N, 0:N] / N
img = 0.92 - 0.25 * y                                        # background gradient
light = np.array([-0.5, -0.6, 0.65]); light /= np.linalg.norm(light)

# sphere
cx, cy, r = 0.38, 0.42, 0.26
dx, dy = (x - cx) / r, (y - cy) / r
d2 = dx * dx + dy * dy
inside = d2 < 1
nz = np.sqrt(np.clip(1 - d2, 0, 1))
lam = np.clip(dx * light[0] + dy * light[1] + nz * light[2], 0, 1)
img = np.where(inside, 0.08 + 0.9 * lam ** 1.2, img)

# torus seen from above-ish: ring with tube shading
tx, ty, R, rt = 0.72, 0.74, 0.17, 0.06
rr = np.hypot(x - tx, y - ty)
tube = np.abs(rr - R) / rt
ring = tube < 1
ang = np.arctan2(y - ty, x - tx)
nx = np.cos(ang) * (rr - R) / rt
ny = np.sin(ang) * (rr - R) / rt
nzt = np.sqrt(np.clip(1 - tube ** 2, 0, 1))
lt = np.clip(nx * light[0] + ny * light[1] + nzt * light[2], 0, 1)
img = np.where(ring, 0.1 + 0.85 * lt, img)

# cast shadow of the sphere
sh = ((x - cx - 0.12) / (r * 1.1)) ** 2 + ((y - cy - 0.2) / (r * 0.45)) ** 2 < 1
img = np.where(sh & ~inside & ~ring, img * 0.55, img)

out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "recipes", "test_forms.png")
os.makedirs(os.path.dirname(out), exist_ok=True)
Image.fromarray((np.clip(img, 0, 1) * 255).astype(np.uint8)).save(out)
print(out)
