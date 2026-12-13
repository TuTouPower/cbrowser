"""Real Chromium surface, ASGI core and X11 sandbox clipboard round trips."""
import asyncio
import json
import os
import secrets
import subprocess
import threading
from pathlib import Path

import pytest
import uvicorn

from cbrowser.next_core import create_asgi_app
from cbrowser.next_core.docker_backend import DockerSandboxBackend
from tests.e2e.test_p192_real_browser_ui_e2e import FRONTEND_DIST, _free_tcp_port, _launch_real_browser


class _EngineBackend(DockerSandboxBackend):
    def build_docker_run_args(self, *args, **kwargs):
        self.container = kwargs["container_name"]
        command = super().build_docker_run_args(*args, **kwargs)
        command[1:1] = ["--cap-add=SETUID", "--cap-add=SETGID", "--cap-add=CHOWN", "--cap-add=DAC_OVERRIDE", "-v", f"{self.engine_cache_volume}:/data/engine-cache:ro"]
        return command

    async def evaluate(self, expression):
        script = """
import asyncio, json, sys, urllib.request, websockets
from cbrowser.next_core.cdp_rpc import ws_cdp_call
async def main():
    pages = json.load(urllib.request.urlopen("http://127.0.0.1:9222/json/list"))
    url = next(p["webSocketDebuggerUrl"] for p in pages if p["type"] == "page")
    async with websockets.connect(url) as ws:
        if sys.argv[1] == "navigate":
            await ws_cdp_call(ws, 2, "Page.navigate", {"url": "about:blank"})
            print("true")
            return
        reply = await ws_cdp_call(ws, 1, "Runtime.evaluate", {"expression": sys.argv[1], "returnByValue": True, "userGesture": True}, timeout=10)
        assert "value" in reply["result"]["result"], reply
        print(json.dumps(reply["result"]["result"]["value"]))
asyncio.run(main())
"""
        output = await asyncio.to_thread(
            subprocess.check_output, ["docker", "exec", self.container, "python", "-c", script, expression], timeout=18
        )
        return json.loads(output)


@pytest.mark.serial
@pytest.mark.asyncio
@pytest.mark.e2e_images("CBROWSER_ZYGOTE_IMAGE", "CBROWSER_CORE_IMAGE")
async def test_clipboard_round_trip(tmp_path: Path):
    port = _free_tcp_port()
    origin = f"http://127.0.0.1:{port}"
    password = secrets.token_hex(16)
    prefix = "cbrowser-e2e-" + secrets.token_hex(5)
    backend = _EngineBackend(
        zygote_image=os.environ["CBROWSER_ZYGOTE_IMAGE"], engine_cache_volume=os.environ["CBROWSER_RUNTIME_ENGINE_CACHE"],
        bridge_name=prefix, container_prefix=prefix, runtime_sock_root=tmp_path / "socks",
    )
    app = create_asgi_app(data_root=tmp_path / "data", admin_credential=password, allowed_origin=origin,
                          static_dir=FRONTEND_DIST, sandbox_backend=backend)
    fonts = tmp_path / "fonts"
    fonts.mkdir()
    arial = next((Path(__file__).resolve().parents[2] / "data/fonts/windows").glob("*/arial.ttf"))
    (fonts / "Arial.ttf").write_bytes(arial.read_bytes())
    font = app.hub.vault.import_and_seal_directory(asset_kind="font_set", source_dir=fonts, platform="windows")
    pid = app.hub.store.create_profile(name="clipboard", font_set_id=font.asset_id).profile_id
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    async with asyncio.timeout(15):
        while not server.started:
            await asyncio.sleep(0.05)
    pw, browser, context = await _launch_real_browser()
    try:
        await context.grant_permissions(["clipboard-read", "clipboard-write"], origin=origin)
        page = await context.new_page()
        await page.goto(f"{origin}/session/{pid}")
        await page.get_by_test_id("login-password").fill(password)
        await page.get_by_test_id("login-submit").click()
        await page.get_by_test_id("sess-stage-action-launch").click()
        await page.locator('[data-stage="connected"] canvas').click(timeout=60000)
        await asyncio.sleep(1)
        remote = backend.evaluate
        press = page.keyboard.press
        async def write(value):
            await page.evaluate("v => navigator.clipboard.writeText(v)", value)

        async def expect(value):
            await page.wait_for_function("async v => await navigator.clipboard.readText() === v", arg=value, timeout=5000)

        await remote("navigate")
        await asyncio.sleep(1)
        await page.locator("canvas").first.click()
        for modifier in ("Meta", "Control"):
            assert await remote("""document.body.replaceChildren(document.createElement('input'));window.field=document.body.firstChild;field.focus();document.hasFocus()""")
            value = modifier + "中文"
            await write(value)
            await press(modifier + "+v")
            await asyncio.sleep(0.4)
            assert await remote("field.value") == value
            await remote("field.select();true")
            await write("before")
            await press(modifier + "+c")
            await expect(value)
            assert await remote("field.value") == value
            await write("cut")
            await press("Meta+x")
            await expect(value)
            assert await remote("field.value") == ""
            assert await remote("field.value='button'; field.select(); document.execCommand('copy')")
            await expect("button")
            await press("Control+l")
            await write(modifier + "address")
            await press(modifier + "+v")
            await asyncio.sleep(0.4)
            await write("sentinel")
            await press("Control+a")
            await press("Control+c")
            await expect(modifier + "address")
            await press("Escape")
            await page.locator("canvas").first.click()
        result = await page.evaluate("""async id => {
            const csrf = document.cookie.split('; ').find(c => c.startsWith('cbrowser_csrf=')).split('=')[1];
            const r = await fetch('/api/v1/profiles/' + id, {method:'PATCH',
                headers:{'Content-Type':'application/json', 'X-CSRF-Token': csrf},
                body:JSON.stringify({clipboard_sync:false})});
            return r.json();
        }""", pid)
        assert result["clipboard_mode"] == "isolated" and not result["config_pending"]
        await page.reload()
        await page.locator('[data-stage="connected"] canvas').click()
        await write("host")
        assert await remote("field.focus(); field.value='local'; field.select(); document.execCommand('copy')")
        await remote("field.value='';true")
        await press("Meta+v")
        assert await remote("field.value") == "local"
        await expect("host")
    finally:
        await browser.close()
        await pw.stop()
        server.should_exit = True
        thread.join(timeout=10)
        subprocess.run(["docker", "network", "rm", prefix], capture_output=True)
