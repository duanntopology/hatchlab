// hatchlab in the browser: Python (Pyodide) in a web worker, running the same engine as the local server.
// web.js posts one message per /api call; web_api.py answers it with ui_server.py's own code.
// Requests are handled one at a time, in order.
const PYODIDE = "314.0.8";
const CDN = `https://cdn.jsdelivr.net/pyodide/v${PYODIDE}/full/`;
// scikit-image is fetched only when a style needs it (outline, contours, perimeters, Voronoi cells, the 3D view),
// and by file name, so its optional dependencies (networkx, matplotlib...) stay out
const SKIMAGE = ["lazy-loader", "packaging", CDN + "scikit_image-0.26.0-cp314-cp314-pyemscripten_2026_0_wasm32.whl"];
const ROOT = "/hatchlab";

let py = null, api = null, skimage = false;
const say = text => postMessage({status: text});

async function boot() {
  say("starting Python in your browser…");
  const {loadPyodide} = await import(CDN + "pyodide.mjs");
  py = await loadPyodide({indexURL: CDN});
  say("loading numpy, scipy and pillow… (the first visit downloads about 30 MB)");
  await py.loadPackage(["numpy", "scipy", "pillow"]);
  say("loading hatchlab…");
  const man = await (await fetch("web_files.json", {cache: "no-cache"})).json();
  for (const d of ["", "/recipes", "/models", "/uploads", "/out"]) py.FS.mkdirTree(ROOT + d);
  await Promise.all(man.files.map(async ([path, mtime]) => {
    const r = await fetch("../" + path, {cache: "no-cache"});
    if (!r.ok) throw new Error(`could not load ${path} (${r.status})`);
    py.FS.writeFile(`${ROOT}/${path}`, new Uint8Array(await r.arrayBuffer()));
    if (mtime) py.FS.utime(`${ROOT}/${path}`, mtime * 1000, mtime * 1000);
  }));
  py.runPython(`import sys, os\nsys.path.insert(0, "${ROOT}")\nos.chdir("${ROOT}")\nimport web_api`);
  api = py.pyimport("web_api");
  api.notify = text => postMessage({progress: JSON.parse(text)});
}

async function handle(m) {
  const body = m.body == null ? new Uint8Array(0) : typeof m.body === "string" ? new TextEncoder().encode(m.body) : new Uint8Array(m.body);
  const run = () => {
    const out = api.handle(m.method, m.path, JSON.stringify(m.headers || {}), body);
    return {code: out[0], ctype: out[1], body: out[2]};
  };
  let r = run();
  if (!skimage && r.code === 400 && r.ctype.includes("json") && new TextDecoder().decode(r.body).includes("No module named 'skimage'")) {
    say("loading scikit-image… (once, about 10 MB)");
    await py.loadPackage(SKIMAGE);
    skimage = true;
    say("");
    r = run();
  }
  return r;
}

let failed = null;
let chain = boot().then(() => postMessage({ready: true}), e => { failed = String(e && e.message || e); postMessage({fatal: failed}); });
onmessage = ev => {
  const m = ev.data;
  chain = chain.then(async () => {
    try {
      if (failed) throw new Error("hatchlab could not start in this browser: " + failed);
      const r = await handle(m);
      const buf = r.body.buffer.slice(r.body.byteOffset, r.body.byteOffset + r.body.byteLength);
      postMessage({id: m.id, code: r.code, ctype: r.ctype, body: buf}, [buf]);
    } catch (e) {
      postMessage({id: m.id, code: 400, ctype: "application/json",
                   body: new TextEncoder().encode(JSON.stringify({error: String(e && e.message || e).split("\n").slice(-2).join(" ")})).buffer});
    }
  });
};
