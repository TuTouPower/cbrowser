"""In-container spike driver for s0035. Connects to guest TCP control
(loopback) for capture_demand and directly to the page CDP websocket
(loopback) for evaluation/screenshot/input. Measures chrome CPU via
/proc ticks and page counters in mapped vs iconified states."""
import asyncio
import base64
import json
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import zlib
from pathlib import Path

import websockets

sys.path.insert(0, "/app/src/backend")

from cbrowser.next_core.docker_backend import DockerSandboxBackend, DockerSandboxHandle
from cbrowser.next_core.guest_daemon import read_uds_frame

OUT = Path("/tmp/spike_result.json")
result: dict = {}


def run_script(name: str, *args: str) -> dict:
    out = subprocess.run([sys.executable, f"/tmp/{name}", *args], capture_output=True, timeout=30)
    text = out.stdout.decode().strip()
    return {"stdout": text, "stderr": out.stderr.decode()[-400:]}


def sample_chrome() -> dict:
    r = run_script("chrome_sampler.py")
    return json.loads(r["stdout"].splitlines()[-1])


def decode_png_center(png: bytes) -> dict:
    pos = 8
    idat = b""
    ihdr = None
    while pos < len(png):
        length = int.from_bytes(png[pos:pos + 4], "big")
        ctype = png[pos + 4:pos + 8]
        data = png[pos + 8:pos + 8 + length]
        if ctype == b"IHDR":
            ihdr = data
        elif ctype == b"IDAT":
            idat += data
        pos += 12 + length
    w = int.from_bytes(ihdr[0:4], "big")
    h = int.from_bytes(ihdr[4:8], "big")
    bpp = 4 if ihdr[9] == 6 else 3
    raw = zlib.decompress(idat)
    stride = 1 + w * bpp
    prev = bytearray(w * bpp)
    row = bytearray(w * bpp)
    for y in range(h // 2 + 1):
        f = raw[y * stride]
        cur = bytearray(raw[y * stride + 1:(y + 1) * stride])
        if f == 1:
            for i in range(bpp, len(cur)):
                cur[i] = (cur[i] + cur[i - bpp]) & 0xFF
        elif f == 2:
            for i in range(len(cur)):
                cur[i] = (cur[i] + prev[i]) & 0xFF
        elif f == 3:
            for i in range(len(cur)):
                left = cur[i - bpp] if i >= bpp else 0
                cur[i] = (cur[i] + (left + prev[i]) // 2) & 0xFF
        elif f == 4:
            for i in range(len(cur)):
                a = cur[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pred = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                cur[i] = (cur[i] + pred) & 0xFF
        row = cur
        prev = cur
    cx = w // 2
    return {"w": w, "h": h, "center": list(row[cx * bpp:(cx + 1) * bpp])}


ANIM_HTML = """<!doctype html><html><body style="margin:0">
<canvas id="c" width="1920" height="1080"></canvas><script>
window.__raf=0;window.__timer=0;window.__clicks=0;window.__vis=[];
document.addEventListener('visibilitychange',()=>window.__vis.push(document.visibilityState));
addEventListener('click',()=>{window.__clicks++});
const ctx=document.getElementById('c').getContext('2d');
function loop(t){window.__raf++;ctx.fillStyle=(window.__raf%2)?'#f00':'#0c0';ctx.fillRect(0,0,1920,1080);requestAnimationFrame(loop)}
requestAnimationFrame(loop);
setInterval(()=>{window.__timer++},50);
</script></body></html>"""


class Cdp:
    def __init__(self, ws):
        self.ws = ws
        self.seq = 0
        self.pending: dict[int, asyncio.Future] = {}
        self.task = asyncio.create_task(self._pump())

    async def _pump(self):
        async for raw in self.ws:
            try:
                msg = json.loads(raw)
            except (ValueError, TypeError):
                continue
            mid = msg.get("id")
            if isinstance(mid, int) and mid in self.pending:
                fut = self.pending.pop(mid)
                if not fut.done():
                    fut.set_result(msg)

    async def call(self, method: str, params: dict | None = None, timeout: float = 15.0):
        self.seq += 1
        mid = self.seq
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self.pending[mid] = fut
        await self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        return await asyncio.wait_for(fut, timeout=timeout)

    async def eval_js(self, expr: str):
        resp = await self.call("Runtime.evaluate", {"expression": expr, "returnByValue": True})
        if "exceptionDetails" in resp.get("result", {}):
            raise RuntimeError(f"eval failed: {resp}")
        return resp.get("result", {}).get("result", {}).get("value")


async def main() -> None:
    # Guest control connection for capture_demand.
    reader, writer = await asyncio.open_connection("127.0.0.1", 9922)
    hello = await asyncio.wait_for(read_uds_frame(reader), timeout=5)
    print("hello", hello, flush=True)
    backend = DockerSandboxBackend(zygote_image="cbrowser-zygote:2.0.0")
    handle = DockerSandboxHandle(
        profile_id="prf_t0391spike", container_name="spike", container_id="live",
        sock_path=Path("/tmp/guest.sock"), spec_dir=Path("/tmp"),
        reader=reader, writer=writer,
    )
    handle.pump_task = asyncio.create_task(backend._pump_uds(handle))

    targets = json.loads(urllib.request.urlopen("http://127.0.0.1:9222/json/list", timeout=5).read())
    page = next(t for t in targets if t.get("type") == "page")
    ws_url = page["webSocketDebuggerUrl"]
    async with websockets.connect(ws_url, max_size=64 * 1024 * 1024) as ws:
        cdp = Cdp(ws)
        await cdp.call("Page.enable")
        await cdp.call("Runtime.enable")
        await cdp.call("Page.navigate", {"url": "data:text/html," + urllib.parse.quote(ANIM_HTML)})
        raf = 0
        for _ in range(50):
            raf = await cdp.eval_js("window.__raf||0")
            if raf and raf > 10:
                break
            await asyncio.sleep(0.2)
        result["initial"] = {"raf": raf, "visibility": await cdp.eval_js("document.visibilityState")}
        print("initial", result["initial"], flush=True)

        async def counters():
            return await cdp.eval_js(
                "({raf:window.__raf,timer:window.__timer,clicks:window.__clicks,"
                "vis:document.visibilityState,visLog:window.__vis})"
            )

        async def measure(label: str, secs: float = 20.0):
            s0 = sample_chrome()
            c0 = await counters()
            t0 = time.monotonic()
            await asyncio.sleep(secs)
            s1 = sample_chrome()
            c1 = await counters()
            elapsed = time.monotonic() - t0
            entry = {
                "cpu_pct": round((s1["cpu_ticks"] - s0["cpu_ticks"]) / 100 / elapsed * 100, 2),
                "raf_delta": c1["raf"] - c0["raf"],
                "timer_delta": c1["timer"] - c0["timer"],
                "visibility": c1["vis"],
                "vis_log": c1["visLog"],
                "chrome_pids": s0.get("pids"),
            }
            result[label] = entry
            print(label, json.dumps(entry), flush=True)
            return entry

        await backend.set_capture_demand("prf_t0391spike", handle, False)
        await measure("mapped_demand_off", 20)

        result["iconify"] = run_script("win_ctl.py", "iconify")
        print("iconify", result["iconify"], flush=True)
        await asyncio.sleep(1.5)
        result["after_iconify"] = await counters()
        print("after_iconify", result["after_iconify"], flush=True)
        await measure("iconified", 20)

        shot = await cdp.call("Page.captureScreenshot", {"format": "png"})
        data_b64 = shot.get("result", {}).get("data") or ""
        result["screenshot_iconified"] = (
            {"bytes": len(base64.b64decode(data_b64)), **decode_png_center(base64.b64decode(data_b64))}
            if data_b64 else {"error": shot.get("error")}
        )
        print("screenshot_iconified", result["screenshot_iconified"], flush=True)
        result["busy_eval_iconified_ms"] = await cdp.eval_js(
            "(function(){const s=performance.now();let x=0;for(let i=0;i<5e6;i++)x+=Math.sqrt(i);return performance.now()-s})()"
        )

        result["restore"] = run_script("win_ctl.py", "restore")
        print("restore", result["restore"], flush=True)
        await asyncio.sleep(1.5)
        result["after_restore"] = await counters()
        print("after_restore", result["after_restore"], flush=True)

        await cdp.call("Input.dispatchMouseEvent", {"type": "mousePressed", "x": 960, "y": 540, "button": "left", "clickCount": 1})
        await cdp.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": 960, "y": 540, "button": "left", "clickCount": 1})
        await asyncio.sleep(0.5)
        result["after_click"] = await counters()
        print("after_click", result["after_click"], flush=True)

        shot2 = await cdp.call("Page.captureScreenshot", {"format": "png"})
        data2 = shot2.get("result", {}).get("data") or ""
        result["screenshot_restored"] = (
            {"bytes": len(base64.b64decode(data2)), **decode_png_center(base64.b64decode(data2))}
            if data2 else {"error": shot2.get("error")}
        )
        print("screenshot_restored", result["screenshot_restored"], flush=True)
        await measure("restored", 10)
        cdp.task.cancel()
    OUT.write_text(json.dumps(result, indent=2))
    handle.pump_task.cancel()
    writer.close()
    print("DONE", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
