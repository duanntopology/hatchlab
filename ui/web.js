// hatchlab in the browser: what index.html uses in place of ui_server.py when the page is served as
// plain files (GitHub Pages). api() takes the page's fetch("/api/…") calls and answers them from a web
// worker that runs the same Python (web_worker.js + web_api.py). Nothing leaves the browser.
//
// The worker's file system starts empty on every load, so what the user adds (uploaded images and 3MFs,
// saved recipes) is kept here, in IndexedDB, and put back each time the worker starts.
const ROOT = "/hatchlab";
const USER = new Map();                 // path in the worker -> {blob, url}
let worker = null, ready = null, seq = 0, running = null, bootNote = null;
let quiet = false;                      // a restart after Cancel says nothing: the status line belongs to the page then
const PENDING = new Map();              // id -> {resolve, path}
let PROGRESS = {done: 0, total: 0, note: "", busy: false, cancel: false, t0: 0, file: ""};

const json = (obj, status = 200) => new Response(JSON.stringify(obj), {status, headers: {"Content-Type": "application/json"}});
const statusEl = () => document.getElementById("status");

// ---------------------------------------------------------------- what the user added, kept in this browser
function idb() {
  return new Promise((ok, no) => {
    const q = indexedDB.open("hatchlab", 1);
    q.onupgradeneeded = () => q.result.createObjectStore("files");
    q.onsuccess = () => ok(q.result);
    q.onerror = () => no(q.error);
  });
}
async function idbAll() {
  try {
    const db = await idb();
    return await new Promise((ok, no) => {
      const out = [], q = db.transaction("files").objectStore("files").openCursor();
      q.onsuccess = () => { const c = q.result; if (c) { out.push([c.key, c.value]); c.continue(); } else ok(out); };
      q.onerror = () => no(q.error);
    });
  } catch { return []; }                 // private windows and blocked storage: this visit only
}
async function idbPut(path, blob) {
  try { const db = await idb(); db.transaction("files", "readwrite").objectStore("files").put(blob, path); } catch {}
}
function keep(path, blob, store = true) {
  const old = USER.get(path);
  if (old) URL.revokeObjectURL(old.url);
  USER.set(path, {blob, url: URL.createObjectURL(blob)});
  if (store) idbPut(path, blob);
}
const stored = idbAll().then(rows => rows.forEach(([path, blob]) => keep(path, blob, false)));

// ---------------------------------------------------------------- the worker
let held = null;                         // what the status line said before a note went over it
function note(text) {                    // start-up progress, in the status line and over the preview
  const st = statusEl();
  if (st && text) { if (!held) held = {text: st.textContent, cls: st.className}; st.textContent = text; st.className = ""; }
  // put back what was there: a finished render must not go back to "rendering…" because the 3D view then loaded something
  if (st && !text && /^(starting|loading)/.test(st.textContent)) { st.textContent = (held && held.text) || "rendering…"; st.className = held ? held.cls : ""; }
  if (!text) held = null;
  const stage = document.getElementById("stage");
  if (!stage) return;
  if (!text) { if (bootNote) bootNote.remove(); bootNote = null; return; }
  if (!bootNote) {
    bootNote = document.createElement("div");
    bootNote.style.cssText = "position:absolute;inset:0;display:flex;align-items:center;justify-content:center;text-align:center;" +
      "padding:16px;font:13px/1.5 system-ui,sans-serif;color:#555;background:rgba(255,255,255,.85);z-index:5";
    stage.append(bootNote);
  }
  bootNote.textContent = text;
}

function start() {
  worker = new Worker(new URL("./web_worker.js", import.meta.url), {type: "module"});
  const mine = worker;
  ready = new Promise(ok => {
    mine.onmessage = async ev => {
      const m = ev.data;
      if (m.status !== undefined) {
        if (!quiet) note(m.status);
      } else if (m.progress) {
        PROGRESS = m.progress;
      } else if (m.fatal) {
        note("hatchlab could not start in this browser: " + m.fatal);
        ok();
      } else if (m.ready) {
        await stored;                    // put the user's files back before anything asks for them
        for (const [path, f] of USER)
          mine.postMessage({id: 0, method: "POST", path: "/web/put?p=" + encodeURIComponent(path), body: await f.blob.arrayBuffer()});
        if (!quiet) note("");
        quiet = false;
        ok();
      } else if (m.id) {
        const p = PENDING.get(m.id);
        if (p) { PENDING.delete(m.id); if (running === m.id) running = null; p.resolve(new Response(m.body, {status: m.code, headers: {"Content-Type": m.ctype}})); }
      }
    };
    mine.onerror = e => { note("hatchlab could not start in this browser: " + (e.message || "the worker failed to load")); ok(); };
  });
}

// stop whatever the worker is doing (a preview or a printer export): the only way to interrupt Python in
// a browser is to end the worker, so a fresh one starts behind it
function restart() {
  worker.terminate();
  for (const [, p] of PENDING)
    p.resolve(p.path === "/api/render" ? json({cancelled: true}) : json({error: p.path === "/api/export_fdm" ? "export cancelled; no file was written" : "stopped"}, 400));
  PENDING.clear(); running = null;
  PROGRESS = {...PROGRESS, busy: false, cancel: false, note: "cancelled"};
  quiet = true;
  start();
}

let line = Promise.resolve();            // one request in the worker at a time, in the order asked
function send(method, path, headers, body) {
  const run = async () => {
    await ready;
    const id = ++seq, mine = worker;
    return new Promise(resolve => {
      PENDING.set(id, {resolve, path: path.split("?")[0]});
      running = id;
      mine.postMessage({id, method, path, headers, body}, body instanceof ArrayBuffer ? [body] : []);
    });
  };
  const p = line.then(run);
  line = p.catch(() => {});
  return p;
}

// ---------------------------------------------------------------- the page's calls
async function asPng(file) {             // HEIC and friends: let the browser decode what Python's imaging library can't
  const bmp = await createImageBitmap(file);
  const c = Object.assign(document.createElement("canvas"), {width: bmp.width, height: bmp.height});
  c.getContext("2d").drawImage(bmp, 0, 0);
  return new Promise(ok => c.toBlob(ok, "image/png"));
}

export async function api(url, opt = {}) {
  const method = (opt.method || "GET").toUpperCase(), bare = url.split("?")[0];
  let headers = {...(opt.headers || {})}, body = opt.body ?? null;
  if (bare === "/api/fdm_progress") return json({...PROGRESS, elapsed: PROGRESS.t0 ? +(Date.now() / 1000 - PROGRESS.t0).toFixed(1) : 0});
  if (bare === "/api/plot/state") return json({offline: true});
  if (bare === "/api/render_cancel" || bare === "/api/fdm_cancel") {
    const busy = running !== null && PENDING.has(running);
    if (busy) restart();
    return json({stopped: busy, ok: true, busy});
  }
  let blob = null;
  if (body instanceof Blob) {
    blob = body;
    if (bare === "/api/upload" && !/^image\/(png|jpeg|webp|gif|bmp|tiff)$/.test(blob.type)) {
      try {
        blob = await asPng(blob);
        headers["X-Filename"] = encodeURIComponent(decodeURIComponent(headers["X-Filename"] || "image").replace(/\.[^.]*$/, "") + ".png");
      } catch { return json({error: "not an image this browser can read"}, 400); }
    }
    body = await blob.arrayBuffer();
  }
  const r = await send(method, url, headers, body);
  if (r.ok && method === "POST") {         // remember what the user added, for the next visit and the next worker
    if (bare === "/api/upload" || bare === "/api/upload3mf") {
      const j = await r.clone().json();
      if (j.path && blob) keep(j.path, blob);
    } else if (bare.startsWith("/api/recipe/")) {
      const j = await r.clone().json();
      if (j.saved) keep(`${ROOT}/recipes/${j.saved}.json`, new Blob([JSON.stringify(JSON.parse(opt.body), null, 1)], {type: "application/json"}));
    }
  }
  return r;
}

// an address the page can show an image from: the user's own files are blobs, the examples are plain files
export function fileURL(p) {
  const full = p.startsWith("/") ? p : `${ROOT}/recipes/${p}`;
  const u = USER.get(full);
  if (u) return u.url;
  return new URL("../" + (full.startsWith(ROOT + "/") ? full.slice(ROOT.length + 1) : "recipes/" + p.split("/").pop()), import.meta.url).href;
}

// the bytes of a 3MF the page names: one the user opened, or an example in models/
export async function modelBlob(p) {
  const full = p.startsWith("/") ? p : `${ROOT}/models/${p}`;
  const u = USER.get(full);
  if (u) return u.blob;
  const r = await fetch(new URL("../" + full.slice(ROOT.length + 1), import.meta.url));
  if (!r.ok) throw new Error("could not read " + p.split("/").pop());
  return r.blob();
}

// the text of a file the worker wrote (an export), to hand to another program
export async function fileText(path) {
  const r = await send("GET", "/web/file?p=" + encodeURIComponent(path), {}, null);
  if (!r.ok) throw new Error("could not read " + path);
  return r.text();
}

// save a file the worker wrote (an export) to the user's computer
export async function download(path) {
  const r = await send("GET", "/web/file?p=" + encodeURIComponent(path), {}, null);
  if (!r.ok) throw new Error("could not read " + path);
  const a = Object.assign(document.createElement("a"), {href: URL.createObjectURL(await r.blob()), download: path.split("/").pop()});
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 60000);
}

start();
