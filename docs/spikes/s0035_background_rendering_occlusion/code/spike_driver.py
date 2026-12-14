"""Host-side spike driver for s0035: real guest + real Chromium in
container. Measures chrome CPU + page counters mapped vs iconified,
screenshot while iconified, restore + first-click behavior."""
import asyncio
import base64
import json
import subprocess
import sys
import time
import urllib.parse
import zlib
from pathlib import Path

sys.path.insert(0, "src/backend")
sys.path.insert(0, ".")

from cbrowser.next_core.docker_backend import DockerSandboxBackend, DockerSandboxHandle
from cbrowser.next_core.guest_daemon import read_uds_frame

CONTAINER = "cbrowser-t0391-spike"
ROOT = Path("docs/spikes/s0035_background_rendering_occlusion/code")
OUT = Path(".scratch/e2e_t0391/spike_result.json")
result: dict = {}


def docker_exec(script: Path, *args: str) -> dict:
    out = subprocess.run(
        ["docker", "exec", CONTAINER, "python3", f"/tmp/{script.name}", *args],
        capture_output=True, timeout=30,
    )
    text = out.stdout.decode().strip()
    return {"stdout": text, "stderr": out.stderr.decode()[-500:]}


def sample_chrome() -> dict:
    r = docker_exec(ROOT / "chrome_sampler.py")
    return json.loads(r["stdout"].splitlines()[-1])


def cpu_pct(s0: dict, s1: dict, secs: float) -> float:
    return round((s1["cpu_ticks"] - s0["cpu_ticks"]) / 100 / secs * 100, 2)


def decode_png_center(png: bytes) -> list[int]:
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
    color_type = ihdr[9]
    bpp = 4 if color_type == 6 else 3
    raw = zlib.decompress(idat)
    stride = 1 + w * bpp
    cy = h // 2
    cx = w // 2
    # unfilter row cy (filters per row)
    prev = bytearray(w * bpp)
    row = None
    for y in range(cy + 1):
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
    px = row[cx * bpp:(cx + 1) * bpp]
    return {"w": w, "h": h, "center": list(px)}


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
    def __init__(self, bridge):
        self.bridge = bridge
        self.seq = 0
        self.pending: dict[int, asyncio.Future] = {}
        self.task = asyncio.create_task(self._pump())

    async def _pump(self):
        while True:
            ev = await self.bridge.incoming.get()
            if ev is None or ev.get("event") != "cdp_message":
                continue
            try:
                msg = json.loads(ev.get("data") or "{}")
            except json.JSONDecodeError:
                continue
            mid = msg.get("id")
            if isinstance(mid, int) and mid in self.pending:
                fut = self.pending.pop(mid)
                if not fut.done():
                    fut.set_result(msg)

    async def call(self, method: str, params: dict | None = None, timeout: float = 10.0):
        self.seq += 1
        mid = self.seq
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self.pending[mid] = fut
        await self.bridge.send_text(json.dumps({"id": mid, "method": method, "params": params or {}}))
        return await asyncio.wait_for(fut, timeout=timeout)

    async def eval_js(self, expr: str):
        resp = await self.call("Runtime.evaluate", {"expression": expr, "returnByValue": True})
        result_obj = resp.get("result", {}).get("result", {})
        if "exceptionDetails" in resp.get("result", {}):
            raise RuntimeError(f"eval failed: {resp}")
        return result_obj.get("value")

    async def close(self):
        self.task.cancel()


async def main() -> None:
    reader, writer = await asyncio.open_connection("127.0.0.1", 19924)
    hello = await asyncio.wait_for(read_uds_frame(reader), timeout=5)
    print("hello", hello, flush=True)
    backend = DockerSandboxBackend(zygote_image="cbrowser-zygote:2.0.0")
    handle = DockerSandboxHandle(
        profile_id="prf_t0391spike", container_name=CONTAINER, container_id="live",
        sock_path=Path(".scratch/e2e_t0391/guest.sock"), spec_dir=Path(".scratch/e2e_t0391/spec"),
        reader=reader, writer=writer,
    )
    handle.pump_task = asyncio.create_task(backend._pump_uds(handle))
    async with backend.open_cdp_tunnel("prf_t0391spike", handle) as bridge:
        cdp = Cdp(bridge)
        await cdp.call("Page.enable")
        await cdp.call("Runtime.enable")
        url = "data:text/html," + urllib.parse.quote(ANIM_HTML)
        await cdp.call("Page.navigate", {"url": url})
        # Wait for animation loop running.
        for _ in range(50):
            raf = await cdp.eval_js("window.__raf||0")
            if raf and raf > 10:
                break
            await asyncio.sleep(0.2)
        result["initial"] = {
            "raf": raf,
            "visibility": await cdp.eval_js("document.visibilityState"),
        }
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
                "cpu_pct": cpu_pct(s0, s1, elapsed),
                "wchar_per_s": round((s1["wchar"] - s0["wchar"]) / elapsed, 1),
                "raf_delta": c1["raf"] - c0["raf"],
                "timer_delta": c1["timer"] - c0["timer"],
                "visibility": c1["vis"],
                "vis_log": c1["visLog"],
                "chrome_pids": s0.get("pids"),
            }
            result[label] = entry
            print(label, json.dumps(entry), flush=True)
            return entry

        # Capture demand off is the t0391 baseline (only stop capture).
        await backend.set_capture_demand("prf_t0391spike", handle, False)
        await measure("mapped_demand_off", 20)

        icon = docker_exec(ROOT / "win_ctl.py", "iconify")
        result["iconify"] = icon
        print("iconify", icon, flush=True)
        await asyncio.sleep(1.5)
        result["after_iconify_visibility"] = await counters()
        print("after_iconify", result["after_iconify_visibility"], flush=True)
        await measure("iconified", 20)

        shot = await cdp.call("Page.captureScreenshot", {"format": "png"})
        data_b64 = shot.get("result", {}).get("data") or ""
        if data_b64:
            png = base64.b64decode(data_b64)
            result["screenshot_iconified"] = {"bytes": len(png), **decode_png_center(png)}
        else:
            result["screenshot_iconified"] = {"error": shot.get("error")}
        print("screenshot_iconified", result["screenshot_iconified"], flush=True)

        # Automation-style evaluate timing while iconified.
        t_eval = await cdp.eval_js("(function(){const s=performance.now();let x=0;for(let i=0;i<5e6;i++)x+=Math.sqrt(i);return performance.now()-s})()")
        result["busy_eval_iconified_ms"] = t_eval

        rest = docker_exec(ROOT / "win_ctl.py", "restore")
        result["restore"] = rest
        print("restore", rest, flush=True)
        await asyncio.sleep(1.5)
        result["after_restore"] = await counters()
        print("after_restore", result["after_restore"], flush=True)

        # First interaction after restore: CDP mouse click at center.
        await cdp.call("Input.dispatchMouseEvent", {"type": "mousePressed", "x": 960, "y": 540, "button": "left", "clickCount": 1})
        await cdp.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": 960, "y": 540, "button": "left", "clickCount": 1})
        await asyncio.sleep(0.5)
        result["after_click"] = await counters()
        print("after_click", result["after_click"], flush=True)

        shot2 = await cdp.call("Page.captureScreenshot", {"format": "png"})
        data2 = shot2.get("result", {}).get("data") or ""
        if data2:
            png2 = base64.b64decode(data2)
            result["screenshot_restored"] = {"bytes": len(png2), **decode_png_center(png2)}
        else:
            result["screenshot_restored"] = {"error": shot2.get("error")}
        print("screenshot_restored", result["screenshot_restored"], flush=True)

        await measure("restored", 10)
        await cdp.close()
    OUT.write_text(json.dumps(result, indent=2))
    handle.pump_task.cancel()
    writer.close()
    print("DONE", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
