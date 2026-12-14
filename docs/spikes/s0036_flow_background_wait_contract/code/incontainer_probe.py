"""In-container real Chromium CDP + X11 occlusion probe for s0036 (t0396).

Measures Flow-like wait-page rendering CPU (total Chrome + software renderer
threads), CDP polling behavior while iconified, long-wait (>70s) async DOM
updates vs rAF-gated updates, download completion while occluded, and restore +
first-click / screenshot fidelity.
"""

from __future__ import annotations

import asyncio
import base64
import ctypes
import ctypes.util
import http.server
import json
import os
import socketserver
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

import websockets

OUT_PATH = Path("/tmp/s0036_result.json")
DL_DIR = Path("/exchange/downloads")


# ---------------------------------------------------------------------------
# X11 window iconify / restore (mirrors win_ctl / guest_daemon semantics)
# ---------------------------------------------------------------------------


class _XWindowAttributes(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_int),
        ("y", ctypes.c_int),
        ("width", ctypes.c_int),
        ("height", ctypes.c_int),
        ("border_width", ctypes.c_int),
        ("depth", ctypes.c_int),
        ("visual", ctypes.c_void_p),
        ("root", ctypes.c_ulong),
        ("c_class", ctypes.c_int),
        ("bit_gravity", ctypes.c_int),
        ("win_gravity", ctypes.c_int),
        ("backing_store", ctypes.c_int),
        ("backing_planes", ctypes.c_ulong),
        ("backing_pixel", ctypes.c_ulong),
        ("save_under", ctypes.c_int),
        ("colormap", ctypes.c_ulong),
        ("map_installed", ctypes.c_int),
        ("map_state", ctypes.c_int),
        ("all_event_masks", ctypes.c_long),
        ("your_event_mask", ctypes.c_long),
        ("do_not_propagate_mask", ctypes.c_long),
        ("override_redirect", ctypes.c_int),
        ("screen", ctypes.c_void_p),
    ]


class _XClientMessageEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("window", ctypes.c_ulong),
        ("message_type", ctypes.c_ulong),
        ("format", ctypes.c_int),
        ("data", ctypes.c_long * 5),
    ]


class _X11WinCtl:
    def __init__(self, display: str = ":99") -> None:
        lib = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
        self.lib = lib
        lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
        lib.XOpenDisplay.restype = ctypes.c_void_p
        lib.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        lib.XDefaultRootWindow.restype = ctypes.c_ulong
        lib.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        lib.XInternAtom.restype = ctypes.c_ulong
        lib.XQueryTree.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.POINTER(ctypes.c_ulong)),
            ctypes.POINTER(ctypes.c_uint),
        ]
        lib.XQueryTree.restype = ctypes.c_int
        lib.XGetWindowProperty.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_long, ctypes.c_long,
            ctypes.c_int, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.POINTER(ctypes.c_ubyte)),
        ]
        lib.XGetWindowProperty.restype = ctypes.c_int
        lib.XGetWindowAttributes.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(_XWindowAttributes)]
        lib.XGetWindowAttributes.restype = ctypes.c_int
        lib.XFree.argtypes = [ctypes.c_void_p]
        lib.XIconifyWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int]
        lib.XMapWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        lib.XSetInputFocus.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        lib.XSendEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long, ctypes.c_void_p]
        lib.XFlush.argtypes = [ctypes.c_void_p]

        self.dpy = lib.XOpenDisplay(display.encode("ascii"))
        assert self.dpy, "failed to open X11 display"
        self.root = lib.XDefaultRootWindow(self.dpy)
        self.atom_pid = lib.XInternAtom(self.dpy, b"_NET_WM_PID", 1)
        self.atom_active = lib.XInternAtom(self.dpy, b"_NET_ACTIVE_WINDOW", 0)

    def _children(self, win: int) -> list[int]:
        r, p = ctypes.c_ulong(), ctypes.c_ulong()
        ch, n = ctypes.POINTER(ctypes.c_ulong)(), ctypes.c_uint()
        if not self.lib.XQueryTree(self.dpy, win, ctypes.byref(r), ctypes.byref(p), ctypes.byref(ch), ctypes.byref(n)):
            return []
        try:
            return [int(ch[i]) for i in range(n.value)]
        finally:
            if ch:
                self.lib.XFree(ch)

    def _win_pid(self, win: int) -> int | None:
        if not self.atom_pid:
            return None
        at, fmt, ni, ba = ctypes.c_ulong(), ctypes.c_int(), ctypes.c_ulong(), ctypes.c_ulong()
        prop = ctypes.POINTER(ctypes.c_ubyte)()
        rc = self.lib.XGetWindowProperty(
            self.dpy, win, self.atom_pid, 0, 1, 0, 0,
            ctypes.byref(at), ctypes.byref(fmt), ctypes.byref(ni), ctypes.byref(ba), ctypes.byref(prop),
        )
        try:
            if rc != 0 or ni.value == 0 or not prop or fmt.value != 32:
                return None
            return int(ctypes.cast(prop, ctypes.POINTER(ctypes.c_uint32))[0])
        finally:
            if prop:
                self.lib.XFree(prop)

    def _find_chrome_top_and_windows(self) -> tuple[int, list[int]]:
        chrome_pids = _chrome_pids()
        for top in self._children(self.root):
            found: list[int] = []

            def _walk(w: int, depth: int) -> None:
                if (self._win_pid(w) or -1) in chrome_pids:
                    found.append(w)
                if depth < 3:
                    for c in self._children(w):
                        _walk(c, depth + 1)

            _walk(top, 0)
            if found:
                return top, found
        raise RuntimeError("no chrome window found on X11 display")

    def map_state(self, win: int) -> int:
        attrs = _XWindowAttributes()
        return int(attrs.map_state) if self.lib.XGetWindowAttributes(self.dpy, win, ctypes.byref(attrs)) else -1

    def iconify(self) -> dict[str, Any]:
        top, found = self._find_chrome_top_and_windows()
        self.lib.XIconifyWindow(self.dpy, top, 0)
        self.lib.XFlush(self.dpy)
        for _ in range(50):
            if self.map_state(found[-1]) in (0, 1):
                break
            time.sleep(0.01)
        return {"top": top, "client": found[-1], "map_state": self.map_state(found[-1])}

    def restore(self) -> dict[str, Any]:
        top, found = self._find_chrome_top_and_windows()
        self.lib.XMapWindow(self.dpy, top)
        for w in found:
            self.lib.XMapWindow(self.dpy, w)
        ev = _XClientMessageEvent()
        ev.type = 33
        ev.display = self.dpy
        ev.window = found[-1]
        ev.message_type = self.atom_active
        ev.format = 32
        ev.data[0] = 1
        ev.data[2] = found[-1]
        self.lib.XSendEvent(self.dpy, self.root, False, (1 << 20) | (1 << 22), ctypes.byref(ev))
        self.lib.XFlush(self.dpy)
        for _ in range(150):
            if self.map_state(found[-1]) == 2:
                break
            time.sleep(0.01)
        if self.map_state(found[-1]) == 2:
            self.lib.XSetInputFocus(self.dpy, found[-1], 2, 0)
            self.lib.XFlush(self.dpy)
        return {"top": top, "client": found[-1], "map_state": self.map_state(found[-1])}


# ---------------------------------------------------------------------------
# Proc sampler (Chrome total CPU + llvmpipe / software renderer threads)
# ---------------------------------------------------------------------------


def _chrome_pids() -> set[int]:
    pids: set[int] = set()
    for ent in os.listdir("/proc"):
        if not ent.isdigit():
            continue
        try:
            cmd = Path(f"/proc/{ent}/cmdline").read_bytes()
        except OSError:
            continue
        if b"chrome" in cmd.lower() or b"cloakbrowser" in cmd.lower():
            pids.add(int(ent))
    return pids


def sample_chrome_cpu() -> dict[str, Any]:
    pids = sorted(_chrome_pids())
    total_ticks = 0
    swrast_ticks = 0
    wchar = 0
    for pid in pids:
        try:
            stat_txt = Path(f"/proc/{pid}/stat").read_text()
            rparen = stat_txt.rfind(")")
            fields = stat_txt[rparen + 2 :].split()
            total_ticks += int(fields[11]) + int(fields[12])
        except OSError:
            pass
        try:
            for line in Path(f"/proc/{pid}/io").read_text().splitlines():
                if line.startswith("wchar:"):
                    wchar += int(line.split(":")[1])
        except OSError:
            pass
        tdir = Path(f"/proc/{pid}/task")
        try:
            for tid_ent in tdir.iterdir():
                try:
                    comm = (tid_ent / "comm").read_text().strip()
                    if any(k in comm.lower() for k in ("llvmpipe", "swrast", "vizcompositor", "crrenderermain")):
                        st_txt = (tid_ent / "stat").read_text()
                        rp = st_txt.rfind(")")
                        flds = st_txt[rp + 2 :].split()
                        swrast_ticks += int(flds[11]) + int(flds[12])
                except OSError:
                    pass
        except OSError:
            pass
    return {"pids": pids, "total_ticks": total_ticks, "swrast_ticks": swrast_ticks, "wchar": wchar}


def cpu_delta(s0: dict[str, Any], s1: dict[str, Any], secs: float) -> dict[str, Any]:
    hz = os.sysconf(os.sysconf_names["SC_CLK_TCK"])
    tot = ((s1["total_ticks"] - s0["total_ticks"]) / hz) / secs * 100.0
    sw = ((s1["swrast_ticks"] - s0["swrast_ticks"]) / hz) / secs * 100.0
    return {
        "secs": round(secs, 3),
        "chrome_cpu_pct": round(tot, 2),
        "renderer_sw_cpu_pct": round(sw, 2),
        "wchar_per_s": round((s1["wchar"] - s0["wchar"]) / secs, 1),
    }


# ---------------------------------------------------------------------------
# In-container mock Flow-like animated site + async asset state + download
# ---------------------------------------------------------------------------

TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAQAAAAECAYAAACp8Z5+AAAAD0lEQVR4nGP4z8Dw/z8DEwAN"
    "AAQFAQEAAACXAAAAAElFTkSuQmCC"
)
DOWNLOAD_PAYLOAD = b"FLOW_WAIT_DOWNLOAD_OK_" * 1024

SERVER_STATE: dict[str, Any] = {
    "assets": [],
    "raf_assets": [],
}

FLOW_HTML = """<!doctype html>
<html>
<head><meta charset="utf-8"><title>Flow Wait Spike</title></head>
<body style="margin:0;background:#111;color:#fff;font-family:sans-serif">
<canvas id="c" width="1920" height="1080" style="position:fixed;inset:0;width:100vw;height:100vh"></canvas>
<div style="position:relative;z-index:2;padding:24px">
  <button id="dl-btn" type="button" onclick="window.__btn_clicks++">ActionButton</button>
  <a id="dl-link" href="/api/download.bin" download="flow_wait_test.bin">DownloadResult</a>
  <div id="tiles"></div>
</div>
<script>
window.__raf = 0;
window.__interval_ticks = 0;
window.__btn_clicks = 0;
window.__vis = [];
document.addEventListener('visibilitychange', () => window.__vis.push(document.visibilityState));
const canvas = document.getElementById('c');
const glCtx = canvas.getContext('2d');
function renderLoop(t) {
  window.__raf++;
  const c1 = (window.__raf % 2) ? '#c2185b' : '#00897b';
  glCtx.fillStyle = c1;
  glCtx.fillRect(0, 0, 1920, 1080);
  glCtx.fillStyle = '#ffffff22';
  for (let i = 0; i < 40; i++) {
    glCtx.fillRect((t * 0.3 + i * 48) % 1920, (i * 27) % 1080, 120, 120);
  }
  requestAnimationFrame(renderLoop);
}
requestAnimationFrame(renderLoop);

function upsertTile(asset) {
  const sel = 'flow-image-tile[data-id="' + asset.id + '"]';
  if (document.querySelector(sel)) return;
  const el = document.createElement('flow-image-tile');
  el.setAttribute('data-id', asset.id);
  const img = document.createElement('img');
  img.src = asset.src;
  el.appendChild(img);
  const txt = document.createElement('span');
  txt.textContent = asset.label || asset.id;
  el.appendChild(txt);
  document.getElementById('tiles').prepend(el);
}

setInterval(async () => {
  window.__interval_ticks++;
  try {
    const r = await fetch('/api/status');
    const st = await r.json();
    for (const a of (st.assets || [])) {
      upsertTile(a);
    }
    for (const ra of (st.raf_assets || [])) {
      requestAnimationFrame(() => upsertTile(ra));
    }
  } catch (e) {}
}, 1000);
</script>
</body>
</html>
"""


class _FlowSpikeHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    def do_GET(self) -> None:
        if self.path == "/":
            data = FLOW_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif self.path == "/api/status":
            data = json.dumps(SERVER_STATE).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif self.path == "/api/thumb.png":
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(TINY_PNG)))
            self.end_headers()
            self.wfile.write(TINY_PNG)
        elif self.path == "/api/download.bin":
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Disposition", 'attachment; filename="flow_wait_test.bin"')
            self.send_header("Content-Length", str(len(DOWNLOAD_PAYLOAD)))
            self.end_headers()
            self.wfile.write(DOWNLOAD_PAYLOAD)
        else:
            self.send_response(404)
            self.end_headers()


class _ThreadedHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


class _DirectCdp:
    def __init__(self, ws: Any) -> None:
        self.ws = ws
        self.seq = 0
        self.pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self.task = asyncio.create_task(self._pump())

    async def _pump(self) -> None:
        async for raw in self.ws:
            msg = json.loads(raw)
            mid = msg.get("id")
            if isinstance(mid, int) and mid in self.pending:
                fut = self.pending.pop(mid)
                if not fut.done():
                    fut.set_result(msg)

    async def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self.seq += 1
        mid = self.seq
        fut: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self.pending[mid] = fut
        await self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        return await asyncio.wait_for(fut, timeout=15.0)

    async def eval_js(self, expr: str) -> Any:
        resp = await self.call("Runtime.evaluate", {"expression": expr, "returnByValue": True})
        return (resp.get("result", {}).get("result") or {}).get("value")

    async def close(self) -> None:
        self.task.cancel()


async def _poll_flow_like_step(cdp: _DirectCdp, *, with_ax: bool = True) -> dict[str, Any]:
    tiles = await cdp.eval_js(
        "Array.from(document.querySelectorAll('flow-image-tile')).map(t => ({"
        "id: t.getAttribute('data-id'), src: t.querySelector('img')?.src || '', text: t.innerText"
        "}))"
    )
    _body = await cdp.eval_js("document.body ? document.body.innerText : ''")
    ax_nodes = 0
    if with_ax:
        await cdp.call("Page.getFrameTree")
        await cdp.call("DOM.getDocument", {"depth": -1, "pierce": True})
        ax = await cdp.call("Accessibility.getFullAXTree")
        ax_nodes = len(ax.get("result", {}).get("nodes") or [])
    counters = await cdp.eval_js(
        "({raf: window.__raf, ticks: window.__interval_ticks, clicks: window.__btn_clicks, vis: document.visibilityState})"
    )
    return {"tiles": tiles or [], "ax_nodes": ax_nodes, "counters": counters or {}}


async def run_probe() -> None:
    srv = _ThreadedHTTPServer(("127.0.0.1", 0), _FlowSpikeHandler)
    port = srv.server_address[1]
    t_srv = threading.Thread(target=srv.serve_forever, daemon=True)
    t_srv.start()

    page = None
    for _ in range(150):
        try:
            targets = json.loads(urllib.request.urlopen("http://127.0.0.1:9222/json/list", timeout=2).read())
            page = next((t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")), None)
            if page is not None:
                break
        except Exception:
            pass
        await asyncio.sleep(0.1)
    if page is None:
        raise RuntimeError("chrome CDP /json/list page target did not become ready within 15s")
    ws_url = page["webSocketDebuggerUrl"]

    win = _X11WinCtl(":99")
    out: dict[str, Any] = {"url": f"http://127.0.0.1:{port}/"}

    async with websockets.connect(ws_url, max_size=20 * 1024 * 1024) as ws:
        cdp = _DirectCdp(ws)
        try:
            await cdp.call("Page.enable")
            await cdp.call("Runtime.enable")
            await cdp.call("DOM.enable")
            await cdp.call("Accessibility.enable")
            await cdp.call("Page.navigate", {"url": f"http://127.0.0.1:{port}/"})
            for _ in range(40):
                st = await _poll_flow_like_step(cdp, with_ax=False)
                if st["counters"].get("raf", 0) > 10:
                    break
                await asyncio.sleep(0.2)

            # Phase 1: Mapped baseline (20s) with 2s CDP polling (Runtime + DOM + AX)
            s0 = sample_chrome_cpu()
            c0 = (await _poll_flow_like_step(cdp, with_ax=False))["counters"]
            t0 = time.monotonic()
            for i in range(10):
                await asyncio.sleep(2.0)
                await _poll_flow_like_step(cdp, with_ax=True)
            t1 = time.monotonic()
            s1 = sample_chrome_cpu()
            c1 = (await _poll_flow_like_step(cdp, with_ax=False))["counters"]
            out["phase1_mapped_poll"] = {
                **cpu_delta(s0, s1, t1 - t0),
                "raf_delta": c1["raf"] - c0["raf"],
                "interval_delta": c1["ticks"] - c0["ticks"],
                "vis": c1["vis"],
            }

            # Phase 2: Occluded (20s) with active CDP polling + direct async fetch result at t=4s
            out["iconify"] = win.iconify()
            await asyncio.sleep(1.0)
            s2 = sample_chrome_cpu()
            c2 = (await _poll_flow_like_step(cdp, with_ax=False))["counters"]
            t2 = time.monotonic()
            t_early_ready = None
            t_early_found = None
            for idx in range(10):
                await asyncio.sleep(2.0)
                if idx == 2 and t_early_ready is None:
                    t_early_ready = time.monotonic()
                    SERVER_STATE["assets"].append({"id": "asset_early_fetch", "src": "/api/thumb.png", "label": "EarlyAsset"})
                snap = await _poll_flow_like_step(cdp, with_ax=True)
                if t_early_ready and t_early_found is None:
                    if any(t["id"] == "asset_early_fetch" for t in snap["tiles"]):
                        t_early_found = time.monotonic()
            t3 = time.monotonic()
            s3 = sample_chrome_cpu()
            c3 = (await _poll_flow_like_step(cdp, with_ax=False))["counters"]
            out["phase2_occluded_poll"] = {
                **cpu_delta(s2, s3, t3 - t2),
                "raf_delta": c3["raf"] - c2["raf"],
                "interval_delta": c3["ticks"] - c2["ticks"],
                "vis": c3["vis"],
                "early_discovery_sec": round((t_early_found - t_early_ready), 3) if t_early_found and t_early_ready else None,
            }

            # Phase 3: Long wait (>70s continuously occluded!) + fetch update vs rAF update + occluded download
            s4 = sample_chrome_cpu()
            c4 = (await _poll_flow_like_step(cdp, with_ax=False))["counters"]
            t4 = time.monotonic()
            # Sleep 62s without closing page, polling every 2s like _wait_new_tile
            for _ in range(25):
                await asyncio.sleep(2.0)
                await _poll_flow_like_step(cdp, with_ax=False)
            t_long_ready = time.monotonic()
            SERVER_STATE["assets"].append({"id": "asset_long_fetch", "src": "/api/thumb.png", "label": "LongAsset"})
            SERVER_STATE["raf_assets"].append({"id": "asset_raf_only", "src": "/api/thumb.png", "label": "RafAsset"})
            t_long_found = None
            raf_seen_while_hidden = False
            for _ in range(10):
                await asyncio.sleep(1.0)
                snap_long = await _poll_flow_like_step(cdp, with_ax=True)
                ids = {t["id"] for t in snap_long["tiles"]}
                if "asset_long_fetch" in ids and t_long_found is None:
                    t_long_found = time.monotonic()
                if "asset_raf_only" in ids:
                    raf_seen_while_hidden = True
            t5 = time.monotonic()
            s5 = sample_chrome_cpu()
            c5 = (await _poll_flow_like_step(cdp, with_ax=False))["counters"]

            # Test download completion while occluded
            for f in DL_DIR.glob("*"):
                f.unlink(missing_ok=True)
            await cdp.eval_js("document.getElementById('dl-link').click()")
            dl_landed = False
            dl_sec = None
            t_dl_start = time.monotonic()
            for _ in range(40):
                await asyncio.sleep(0.1)
                if (DL_DIR / "flow_wait_test.bin").is_file() and (DL_DIR / "flow_wait_test.bin").read_bytes() == DOWNLOAD_PAYLOAD:
                    dl_landed = True
                    dl_sec = round(time.monotonic() - t_dl_start, 3)
                    break

            out["phase3_occluded_long_wait"] = {
                **cpu_delta(s4, s5, t5 - t4),
                "raf_delta": c5["raf"] - c4["raf"],
                "interval_delta": c5["ticks"] - c4["ticks"],
                "vis": c5["vis"],
                "long_fetch_discovery_sec": round((t_long_found - t_long_ready), 3) if t_long_found else None,
                "raf_only_committed_while_hidden": raf_seen_while_hidden,
                "occluded_download_landed": dl_landed,
                "occluded_download_sec": dl_sec,
            }

            # Phase 4: occluded getContentQuads + screenshot vs restore + click + screenshot
            doc_root = await cdp.call("DOM.getDocument", {"depth": -1})
            btn_node = await cdp.call(
                "DOM.querySelector",
                {"nodeId": doc_root["result"]["root"]["nodeId"], "selector": "#dl-btn"},
            )
            btn_nid = btn_node["result"]["nodeId"]
            occluded_quads = await cdp.call("DOM.getContentQuads", {"nodeId": btn_nid})
            shot_hidden = await cdp.call("Page.captureScreenshot", {"format": "png"})

            rest_res = win.restore()
            await asyncio.sleep(0.35)
            snap_restored = await _poll_flow_like_step(cdp, with_ax=True)
            raf_committed_after_restore = any(t["id"] == "asset_raf_only" for t in snap_restored["tiles"])
            doc_root2 = await cdp.call("DOM.getDocument", {"depth": -1})
            btn_node2 = await cdp.call(
                "DOM.querySelector",
                {"nodeId": doc_root2["result"]["root"]["nodeId"], "selector": "#dl-btn"},
            )
            btn_nid2 = btn_node2["result"]["nodeId"]
            restored_quads = await cdp.call("DOM.getContentQuads", {"nodeId": btn_nid2})
            q = (restored_quads.get("result", {}).get("quads") or [[]])[0]
            cx = sum(q[0::2]) / 4 if q else 50
            cy = sum(q[1::2]) / 4 if q else 30
            await cdp.call("Input.dispatchMouseEvent", {"type": "mousePressed", "x": cx, "y": cy, "button": "left", "clickCount": 1})
            await cdp.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": cx, "y": cy, "button": "left", "clickCount": 1})
            await asyncio.sleep(0.15)
            after_click = await _poll_flow_like_step(cdp, with_ax=False)
            shot_restored = await cdp.call("Page.captureScreenshot", {"format": "png"})

            out["phase4_restore_and_interaction"] = {
                "restore": rest_res,
                "occluded_quads_count": len(occluded_quads.get("result", {}).get("quads") or []),
                "hidden_screenshot_bytes": len(shot_hidden.get("result", {}).get("data") or ""),
                "restored_vis": snap_restored["counters"].get("vis"),
                "raf_committed_after_restore": raf_committed_after_restore,
                "restored_quads_count": len(restored_quads.get("result", {}).get("quads") or []),
                "first_click_count": after_click["counters"].get("clicks"),
                "restored_screenshot_bytes": len(shot_restored.get("result", {}).get("data") or ""),
            }
        finally:
            await cdp.close()
            srv.shutdown()

    OUT_PATH.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    asyncio.run(run_probe())
