#!/usr/bin/env python3
"""List the files the browser version loads into its Python: writes ui/web_files.json.

    python3 make_web.py

The browser version (ui/web.js, GitHub Pages) has no server to list folders, so it reads this list:
every published Python module, example recipe, image and 3MF, with its modified time. Run it after
adding or removing one of those, then commit ui/web_files.json with them. The list comes from git, so
only files that are published (see .gitignore) can get in.
"""
import json
import os
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
SKIP = {"make_web.py", "make_test_3mf.py", "make_test_image.py", "batch.py"}     # not needed to run the page


def main():
    # tracked files plus new ones that the allow-list in .gitignore lets through
    out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"],
                         cwd=HERE, capture_output=True, text=True, check=True).stdout.split("\n")
    files = []
    for f in sorted(x for x in out if x):
        top = f.split("/")[0]
        if not os.path.isfile(os.path.join(HERE, f)):
            continue
        if ("/" not in f and f.endswith(".py") and f not in SKIP) or top in ("recipes", "models"):
            files.append([f, int(os.path.getmtime(os.path.join(HERE, f)))])
    path = os.path.join(HERE, "ui", "web_files.json")
    with open(path, "w") as fh:
        fh.write('{"files": [\n' + ",\n".join(json.dumps(f) for f in files) + "\n]}\n")
    print(f"{len(files)} files -> {path}")


if __name__ == "__main__":
    main()
