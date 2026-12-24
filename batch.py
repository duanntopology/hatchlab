#!/usr/bin/env python3
"""Run every picture in a folder through one recipe and save each result as a bitmap.

    python3 batch.py RECIPE FOLDER [options]

    python3 batch.py recipes/Headshot_spiral.json ~/Pictures/speakers
    python3 batch.py recipes/Headshot_spiral.json ~/Pictures/speakers --both --width 1600
    python3 batch.py my_recipe.json photos --underlay --strength 40 --out done --svg

RECIPE is a recipe saved from the page ("save recipe", or the _recipe.json an export writes).
Each picture in FOLDER takes the place of the recipe's tone picture; everything else in the
recipe (page size, layers, styles, tone adjustments) stays as it is. The results go to
FOLDER/hatchlab/ unless --out names another folder, as <picture name>_hatchlab.png.

  --underlay        the picture, faded, under the lines     (<name>_hatchlab_underlay.png)
  --both            write both: with and without the picture under the lines
  --strength N      how dark the picture under the lines is, 0-100 (default 30)
  --width PX        width of the bitmap in pixels (default 2000); the height follows the page
  --jpg             JPEG instead of PNG
  --transparent     no white behind the lines (PNG only, no underlay)   (<name>_hatchlab_transparent.png)
  --colours         lines in their layer colours instead of black
  --match           give the page each picture's proportions (same area as the recipe's page),
                    so nothing is cropped; without it every result has the recipe's page shape
  --size W H        another page size in mm for every picture
  --svg, --lbrn     also write the SVG / the LightBurn project of each
  --skip-existing   leave out pictures whose bitmap is already there (to carry on a stopped run)
  --recursive       pictures in sub-folders too

Results of an earlier run are never read as pictures, so the same command can be run again.
"""
import argparse
import copy
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from PIL import Image, ImageOps                 # noqa: E402

import hatchlab                                 # noqa: E402

PICTURES = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp", ".gif", ".heic", ".heif", ".avif"}
RESULTS = ("_hatchlab", "_hatchlab_underlay", "_hatchlab_transparent")      # how this script's own files end


def find_pictures(folder, out_dir, recursive):
    """the pictures to work on. An earlier run's results are never taken as pictures: not the output
    folder, not FOLDER/hatchlab, and no file named like a result (so --out may be FOLDER itself)."""
    found = []
    for root, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and os.path.realpath(os.path.join(root, d)) != out_dir
                         and not (root == folder and d == "hatchlab"))
        for f in sorted(files, key=str.lower):
            stem, ext = os.path.splitext(f)
            if not f.startswith(".") and ext.lower() in PICTURES and not stem.endswith(RESULTS):
                found.append(os.path.join(root, f))
        if not recursive:
            break
    return found


def readable(path, tmp):
    """(path of a picture Pillow can open, (width, height) the way up it was taken).
    A format Pillow cannot read (HEIC from a phone) is converted by macOS into `tmp`."""
    try:
        with Image.open(path) as im:
            return path, ImageOps.exif_transpose(im).size
    except Exception:
        if not shutil.which("sips"):
            raise ValueError("not a picture this tool can read")
        png = os.path.join(tmp, f"{abs(hash(path))}.png")
        r = subprocess.run(["sips", "-s", "format", "png", path, "--out", png], capture_output=True, text=True)
        if r.returncode or not os.path.exists(png):
            raise ValueError("not a picture this tool can read")
        with Image.open(png) as im:
            return png, im.size


def with_picture(recipe, picture):
    """the recipe with `picture` as its tone picture; tone adjustments are kept"""
    r = copy.deepcopy(recipe)
    fields = r.setdefault("fields", {})
    tone = fields.get("tone")
    if isinstance(tone, dict) and "image" in tone and "dist" not in tone and "implicit" not in tone:
        tone = dict(tone, image=picture)
        if tone.pop("place", None) is not None:           # placed by hand for one picture: fill the page instead
            tone["fit"] = "cover"
    else:
        tone = {"image": picture, "fit": "cover"}
    # the tone has to be made before any field that is worked out from it
    r["fields"] = {"tone": tone, **{k: v for k, v in fields.items() if k != "tone"}}
    return r


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("recipe")
    ap.add_argument("folder")
    ap.add_argument("--out", help="where the results go (default: FOLDER/hatchlab)")
    ap.add_argument("--width", type=int, default=2000, metavar="PX")
    ap.add_argument("--underlay", action="store_true")
    ap.add_argument("--both", action="store_true")
    ap.add_argument("--strength", type=float, default=30, metavar="N")
    ap.add_argument("--jpg", action="store_true")
    ap.add_argument("--transparent", action="store_true")
    ap.add_argument("--colours", "--colors", action="store_true")
    ap.add_argument("--match", action="store_true")
    ap.add_argument("--size", nargs=2, type=float, metavar=("W", "H"))
    ap.add_argument("--svg", action="store_true")
    ap.add_argument("--lbrn", action="store_true")
    ap.add_argument("--skip-existing", action="store_true")
    ap.add_argument("--recursive", action="store_true")
    a = ap.parse_args()

    folder = os.path.realpath(os.path.expanduser(a.folder))
    recipe_path = os.path.realpath(os.path.expanduser(a.recipe))
    if not os.path.isdir(folder):
        sys.exit(f"not a folder: {folder}")
    try:
        with open(recipe_path) as f:
            recipe = json.load(f)
    except (OSError, ValueError) as e:
        sys.exit(f"cannot read the recipe {recipe_path}: {e}")
    if recipe.get("machine") == "fdm":
        sys.exit("this recipe is for a 3D printer: a batch needs a pen or laser recipe")
    if a.transparent and (a.underlay or a.both):
        sys.exit("--transparent has no background, so it cannot go with --underlay or --both")
    if a.transparent and a.jpg:
        sys.exit("--transparent needs PNG: leave out --jpg")
    if a.size:
        recipe["size_mm"] = a.size
    W0, H0 = recipe["size_mm"]
    out_dir = os.path.realpath(os.path.expanduser(a.out)) if a.out else os.path.join(folder, "hatchlab")
    # files a recipe names without a folder are looked for beside the recipe; the recipes the page
    # exports sit in out/, and theirs are in recipes/
    base_dir = os.path.dirname(recipe_path)
    if base_dir == os.path.join(HERE, "out"):
        base_dir = os.path.join(HERE, "recipes")

    pictures = find_pictures(folder, out_dir, a.recursive)
    if not pictures:
        sys.exit(f"no pictures in {folder}")
    os.makedirs(out_dir, exist_ok=True)
    ext = "jpg" if a.jpg else "png"
    kinds = [False, True] if a.both else [bool(a.underlay)]
    print(f"{len(pictures)} pictures -> {out_dir}")

    done, failed, skipped, t_all = 0, [], 0, time.time()
    with tempfile.TemporaryDirectory() as tmp:
        for n, src in enumerate(pictures, 1):
            rel = os.path.relpath(src, folder)
            stem = os.path.splitext(rel)[0].replace(os.sep, "_")
            targets = [os.path.join(out_dir, f"{stem}_hatchlab{'_underlay' if u else '_transparent' if a.transparent else ''}.{ext}")
                       for u in kinds]
            if a.skip_existing and all(os.path.exists(t) for t in targets):
                skipped += 1
                print(f"[{n}/{len(pictures)}] {rel}: already there")
                continue
            t0 = time.time()
            try:
                pic, (iw, ih) = readable(src, tmp)
                r = with_picture(recipe, pic)
                if a.match:                               # this picture's proportions, the recipe's page area
                    W = math.sqrt(W0 * H0 * iw / ih)
                    r["size_mm"] = [round(W, 2), round(W0 * H0 / W, 2)]
                W, H = r["size_mm"]
                grid, F, layers = hatchlab.run(r, base_dir, out_dir, log=lambda *x: None, cache=False)
                pen = r.get("pen_mm", 0.4)
                under = None
                for u, target in zip(kinds, targets):
                    if u and under is None:
                        under = hatchlab.underlay_tone(r, F, base_dir, a.width / W)
                    hatchlab.write_bitmap(target, W, H, layers, pen, width_px=a.width, underlay=under if u else None,
                                          strength=a.strength / 100, colours=a.colours, transparent=a.transparent)
                if a.svg:
                    arc = float(r.get("arc_tol", 0) or 0)
                    hatchlab.write_svg(os.path.join(out_dir, stem + "_hatchlab.svg"), W, H, layers, pen,
                                       hatchlab.fitted(layers, arc) if arc > 0 else None)
                if a.lbrn:
                    hatchlab.write_lbrn(os.path.join(out_dir, stem + "_hatchlab.lbrn2"), W, H, layers, (0, 0), stem)
                done += 1
                strokes = sum(len(L["strokes"]) for L in layers)
                print(f"[{n}/{len(pictures)}] {rel}: {strokes} lines, {time.time() - t0:.1f} s -> "
                      + ", ".join(os.path.basename(t) for t in targets))
            except KeyboardInterrupt:
                print("\nstopped")
                break
            except Exception as e:                        # one bad picture does not stop the rest
                failed.append((rel, str(e)))
                print(f"[{n}/{len(pictures)}] {rel}: FAILED - {e}")
    print(f"{done} done" + (f", {skipped} already there" if skipped else "") + (f", {len(failed)} failed" if failed else "")
          + f" in {time.time() - t_all:.0f} s: {out_dir}")
    for rel, why in failed:
        print(f"  failed: {rel} - {why}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
