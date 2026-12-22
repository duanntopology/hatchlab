"""hatchlab in the browser: the page's /api calls answered by ui_server.py's own code, with no server.

ui/web_worker.js starts Python in a web worker (Pyodide), copies this folder into the worker's file system
and calls handle() once for every request the page makes. Nothing here runs when ui_server.py serves the page.

What cannot work in a browser is refused here by name: driving the plotter or the robot arm, Finder,
LightBurn and the Bambu Studio command line.
"""
import io
import json
import os
from urllib.parse import parse_qs, urlparse

import ui_server as S
import fdm

try:                                    # only there inside Pyodide; the module also imports in plain Python
    from pyodide.ffi import to_js
except ImportError:
    to_js = None

notify = None                           # set by the worker: a function that takes the printer export's progress as JSON

LOCAL_ONLY = ("/api/reveal", "/api/lightburn", "/api/arm", "/api/plot")
LOCAL_MSG = ("this needs hatchlab running on your own computer (plotter, robot arm, Finder and LightBurn "
             "are not reachable from a web page): https://github.com/duanntopology/hatchlab")


class _Progress(dict):
    """fdm.PROGRESS, telling the page about every change: the worker cannot answer a progress
    request while it is busy slicing, so the progress is pushed instead of polled"""
    def _tell(self):
        if notify is not None:
            notify(json.dumps(dict(self)))

    def update(self, *a, **k):
        super().update(*a, **k)
        self._tell()

    def __setitem__(self, k, v):
        super().__setitem__(k, v)
        self._tell()


fdm.PROGRESS = _Progress(fdm.PROGRESS)
fdm.workers = lambda cfg, n_layers: 1   # no worker processes in a browser: layers are sliced one after another


class _Req(S.H):
    """one request, handled by the server's own do_GET / do_POST; the answer is kept instead of sent"""
    def __init__(self, path, headers, body):             # no socket: BaseHTTPRequestHandler.__init__ is not run
        self.path = path
        self.headers = dict(headers or {})
        self.headers["Content-Length"] = str(len(body))
        self.rfile = io.BytesIO(body)
        self.out = (404, b'{"error": "not found"}', "application/json")

    def _send(self, code, body, ctype="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.out = (code, body, ctype)


def _inside(p):
    """p as a path inside this folder, or None"""
    full = os.path.realpath(p if os.path.isabs(p) else os.path.join(S.HERE, p))
    return full if full.startswith(S.HERE + os.sep) else None


def _own(method, path, body):
    """the calls only the browser version has: files in and out of the worker's file system"""
    u = urlparse(path)
    p = _inside(parse_qs(u.query).get("p", [""])[0])
    if p is None:
        return 404, b'{"error": "not found"}', "application/json"
    if u.path == "/web/file" and method == "GET":                  # an exported file, to download
        if not os.path.isfile(p):
            return 404, b'{"error": "not found"}', "application/json"
        with open(p, "rb") as f:
            return 200, f.read(), "application/octet-stream"
    if u.path == "/web/put" and method == "POST":                  # an upload or saved recipe kept by the browser, put back
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(body)
        return 200, b'{"ok": true}', "application/json"
    return 404, b'{"error": "not found"}', "application/json"


def call(method, path, headers=None, body=b""):
    """-> (status, body bytes, content type)"""
    bare = path.split("?")[0]
    if bare.startswith("/web/"):
        return _own(method, path, body)
    if bare == "/api/plot/state":
        return 200, b'{"offline": true}', "application/json"
    if bare.startswith(LOCAL_ONLY):
        return 400, json.dumps({"error": LOCAL_MSG}).encode(), "application/json"
    if bare == "/api/export_fdm":
        try:
            if ((json.loads(body or b"{}").get("recipe") or {}).get("fdm") or {}).get("printer") == "h2s":
                return 400, json.dumps({"error": "the Bambu H2S file takes its start code from Bambu Studio on the same "
                                                 "computer, so it needs hatchlab run locally; the Kobra Max G-code works here"}).encode(), "application/json"
        except ValueError:
            pass
    r = _Req(path, headers, body)
    (r.do_POST if method == "POST" else r.do_GET)()
    return r.out


def handle(method, path, headers_json, body):
    """the worker's entry: body is a JavaScript Uint8Array; returns [status, content type, Uint8Array]"""
    data = bytes(body.to_py()) if hasattr(body, "to_py") else b""
    code, out, ctype = call(method, path, json.loads(headers_json or "{}"), data)
    return to_js([code, ctype, to_js(out)])
