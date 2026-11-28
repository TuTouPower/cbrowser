"""t113 AC-006: native CDP client replaces the Playwright Node driver."""

import asyncio
import json

from cbrowser.runtime_agent.native_cdp import NativeCdpContext, NativeCdpPage


class FakeWs:
    def __init__(self):
        self.sent = []
        self._replies = asyncio.Queue()

    async def send(self, text):
        msg = json.loads(text)
        self.sent.append(msg)
        method = msg["method"]
        result = {}
        if method == "Target.getTargets":
            result = {"targetInfos": []}
        elif method == "Target.createTarget":
            result = {"targetId": "t1"}
        elif method == "Target.attachToTarget":
            result = {"sessionId": "s1"}
        elif method == "Runtime.evaluate":
            result = {"result": {"type": "boolean", "value": True}}
        elif method == "Browser.getVersion":
            result = {"product": "Chrome/146"}
        elif method == "Target.setAutoAttach":
            result = {}
        elif method == "Fetch.enable":
            result = {}
        elif method in ("Fetch.continueWithAuth", "Fetch.continueRequest", "Target.closeTarget"):
            result = {}
        await self._replies.put(json.dumps({"id": msg["id"], "result": result}))

    async def recv(self):
        return await self._replies.get()

    async def close(self):
        self.closed = True


async def test_native_cdp_context_new_page_and_evaluate():
    ws = FakeWs()
    ctx = NativeCdpContext(ws)
    page = await ctx.new_page()
    assert isinstance(page, NativeCdpPage)
    await page.goto("chrome://settings/searchEngines")
    value = await page.evaluate("() => true")
    assert value is True
    methods = [m["method"] for m in ws.sent]
    assert "Target.createTarget" in methods
    assert "Target.attachToTarget" in methods
    assert "Page.navigate" in methods
    assert "Runtime.evaluate" in methods
    # No subprocess / Node driver is involved.
    assert all(m["method"].startswith(("Target", "Page", "Runtime")) for m in ws.sent)
    await ctx.close()


async def test_native_cdp_browser_version():
    ws = FakeWs()
    ctx = NativeCdpContext(ws)
    info = await ctx.version()
    assert info["product"] == "Chrome/146"
    await ctx.close()


async def test_t113_native_cdp_evaluate_pages_proxy_auth_and_proc_close():
    """t113 AC-006 / f012: cover evaluate(fn, arg), pages lifecycle, Fetch proxy auth, and close."""
    ws = FakeWs()

    class FakeProc:
        def __init__(self):
            self.returncode = None
            self.terminated = False

        def terminate(self):
            self.terminated = True
            self.returncode = -15

        def kill(self):
            self.returncode = -9

        async def wait(self):
            return 0

    proc = FakeProc()
    ctx = NativeCdpContext(ws, chrome_proc=proc, proxy_auth=("alice", "secret"))
    await ctx._initialize()
    assert ctx.pages == []

    page = await ctx.new_page()
    assert len(ctx.pages) == 1
    assert any(m["method"] == "Fetch.enable" for m in ws.sent)

    # Evaluate an arrow function with JSON arg and confirm proper call wrapping.
    await page.evaluate("(n) => n + 1", 41)
    eval_calls = [m for m in ws.sent if m["method"] == "Runtime.evaluate"]
    expr = eval_calls[-1]["params"]["expression"]
    assert "((n) => n + 1)" in expr and "await __target(41)" in expr

    # Simulate Fetch.authRequired event from CDP and confirm Basic credential reply.
    await ws._replies.put(
        json.dumps(
            {
                "method": "Fetch.authRequired",
                "sessionId": "s1",
                "params": {"requestId": "req-1"},
            }
        )
    )
    for _ in range(30):
        if any(m["method"] == "Fetch.continueWithAuth" for m in ws.sent):
            break
        await asyncio.sleep(0.01)
    auth_msgs = [m for m in ws.sent if m["method"] == "Fetch.continueWithAuth"]
    assert len(auth_msgs) == 1
    resp = auth_msgs[0]["params"]["authChallengeResponse"]
    assert resp["response"] == "ProvideCredentials"
    assert resp["username"] == "alice" and resp["password"] == "secret"

    # Simulate Target.targetDestroyed removing the page from ctx.pages.
    await ws._replies.put(
        json.dumps({"method": "Target.targetDestroyed", "params": {"targetId": "t1"}})
    )
    for _ in range(30):
        if ctx.pages == []:
            break
        await asyncio.sleep(0.01)
    assert ctx.pages == []

    await ctx.close()
    assert ws.closed is True
    assert proc.terminated is True


async def test_t113_launch_stealth_native_runs_chrome_binary_without_node(
    monkeypatch, tmp_path
):
    """t113 AC-006 / f012: launch_stealth_native spawns Chrome binary directly
    without Playwright Node driver and passes env + proxy_auth out-of-band."""
    from types import SimpleNamespace
    from cbrowser.runtime_agent import stealth_launch

    spawn_calls = []
    connect_calls = []

    class FakeProc:
        pid = 4321
        returncode = None

    async def fake_exec(*cmd, **kwargs):
        spawn_calls.append((cmd, kwargs))
        return FakeProc()

    async def fake_connect(ws_url, *, chrome_proc=None, denial_path=None, proxy_auth=None):
        connect_calls.append(
            {
                "ws_url": ws_url,
                "chrome_proc": chrome_proc,
                "denial_path": denial_path,
                "proxy_auth": proxy_auth,
            }
        )
        return SimpleNamespace(ws_url=ws_url, pages=[], close=lambda: None)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    monkeypatch.setattr(
        "cbrowser.runtime_agent.native_cdp.connect_native_cdp", fake_connect
    )

    spec = {
        "native_args": ["--proxy-server=http://proxy.internal:8080", "--no-first-run"],
        "proxy_auth": ("alice", "p@ssword"),
        "denial_path": str(tmp_path / "denial"),
        "context_kwargs": {"env": {"CLOAKBROWSER_LICENSE_KEY": "lic-123"}},
    }
    ctx = await stealth_launch.launch_stealth_native(
        wrapper_path="/opt/chrome/chrome",
        user_data_dir=tmp_path / "profile",
        spec=spec,
        env={"DISPLAY": ":99"},
        browser_ws_url_ready=lambda _proc: asyncio.sleep(
            0, result="ws://127.0.0.1:9222/devtools/browser/1"
        ),
    )
    assert ctx.ws_url == "ws://127.0.0.1:9222/devtools/browser/1"
    assert len(spawn_calls) == 1
    cmd, kwargs = spawn_calls[0]
    assert cmd[0] == "/opt/chrome/chrome"
    assert all("playwright" not in part and "node" not in part for part in cmd)
    assert all("p@ssword" not in part for part in cmd)
    assert kwargs["env"]["DISPLAY"] == ":99"
    assert kwargs["env"]["CLOAKBROWSER_LICENSE_KEY"] == "lic-123"
    assert connect_calls[0]["proxy_auth"] == ("alice", "p@ssword")
    assert connect_calls[0]["denial_path"] == str(tmp_path / "denial")


async def test_native_spec_includes_proxy_and_stealth_args(monkeypatch):
    """t113 AC-006: native launch spec preserves proxy/stealth behavior."""
    import cbrowser.runtime_agent.stealth_launch as sl

    def fake_ensure_binary(**_kwargs):
        return "/fake/chrome"

    def fake_geoip(*_args):
        return ("Asia/Shanghai", "zh-CN", None)

    def fake_webrtc(args, proxy):
        return list(args or [])

    monkeypatch.setattr(sl, "ensure_binary", fake_ensure_binary)
    monkeypatch.setattr(sl, "maybe_resolve_geoip", fake_geoip)
    monkeypatch.setattr(sl, "_resolve_webrtc_args", fake_webrtc)
    monkeypatch.setattr(sl, "persistent_seed_args", lambda ud, sa, a: list(a))
    monkeypatch.setattr(sl, "seed_widevine_hint", lambda *a: None)
    monkeypatch.setattr(sl, "mint_denial_file", lambda: None)
    # Do NOT mock _build_launch_args_and_overrides: use the real stealth
    # arg construction so the fingerprint assertion is not an echo.
    spec = await sl.build_stealth_launch_spec(
        user_data_dir="/tmp/ud",
        headless=False,
        proxy="socks5://user:pw@1.2.3.4:1080",
        args=[],
        stealth_args=True,
        user_agent=None,
        viewport=sl._VIEWPORT_UNSET,
        locale=None,
        timezone=None,
        color_scheme=None,
        geoip=False,
        allow_extensions=False,
        extension_paths=None,
        license_key=None,
        browser_version=None,
        release_channel=None,
        kwargs={},
    )
    joined = " ".join(spec["native_args"])
    assert "--proxy-server=" in joined
    assert "1.2.3.4:1080" in joined
    # Real stealth construction adds the platform/fingerprint flags.
    # Real cloakbrowser stealth construction contributes these flags;
    # they come from build_args, not from the test.
    assert any(a.startswith("--fingerprint=") for a in spec["native_args"])
    assert any(
        a.startswith("--fingerprint-platform=") for a in spec["native_args"]
    )


async def test_native_cdp_page_console_wait_until_and_graceful_browser_close():
    """t113 AC-006: console events, goto(wait_until=...), wait_for_timeout, and Browser.close flush."""
    ws = FakeWs()

    class GracefulProc:
        def __init__(self):
            self.returncode = None
            self.terminated = False

        async def wait(self):
            while self.returncode is None:
                await asyncio.sleep(0.01)
            return self.returncode

        def terminate(self):
            self.terminated = True
            self.returncode = -15

        def kill(self):
            self.returncode = -9

    proc = GracefulProc()
    orig_send = ws.send

    async def handle_send(text):
        await orig_send(text)
        msg = json.loads(text)
        if msg["method"] == "Browser.close":
            proc.returncode = 0

    ws.send = handle_send
    ctx = NativeCdpContext(ws, chrome_proc=proc)
    await ctx._initialize()
    page = await ctx.new_page()

    seen = []

    def on_console(msg):
        seen.append(msg.text)

    page.on("console", on_console)

    # Emit console event before goto completes and confirm listener runs.
    await ws._replies.put(
        json.dumps(
            {
                "method": "Runtime.consoleAPICalled",
                "sessionId": "s1",
                "params": {"type": "log", "args": [{"value": "FP: ready"}]},
            }
        )
    )

    nav_task = asyncio.create_task(
        page.goto("https://example.test", wait_until="domcontentloaded", timeout=5000)
    )
    await asyncio.sleep(0.03)
    assert not nav_task.done()
    assert seen == ["FP: ready"]

    await ws._replies.put(
        json.dumps(
            {
                "method": "Page.domContentEventFired",
                "sessionId": "s1",
                "params": {"timestamp": 1.0},
            }
        )
    )
    await nav_task
    await page.wait_for_timeout(10)

    page.remove_listener("console", on_console)
    await ws._replies.put(
        json.dumps(
            {
                "method": "Runtime.consoleAPICalled",
                "sessionId": "s1",
                "params": {"type": "log", "args": [{"value": "ignored"}]},
            }
        )
    )
    await asyncio.sleep(0.02)
    assert seen == ["FP: ready"]

    await ctx.close()
    assert any(m["method"] == "Browser.close" for m in ws.sent)
    assert proc.terminated is False
    assert ws.closed is True


async def test_t113_launch_stealth_native_detaches_process_group_and_kills_pgid_on_timeout(
    monkeypatch, tmp_path
):
    """t113 / t013: isolate Chrome from tini -g SIGTERM via start_new_session=True
    and terminate/kill the detached pgid if Browser.close times out."""
    import os
    import signal
    from types import SimpleNamespace
    from cbrowser.runtime_agent import stealth_launch

    captured_kwargs = {}

    class HungProc:
        pid = 98765
        returncode = None

        async def wait(self):
            while self.returncode is None:
                await asyncio.sleep(0.01)
            return self.returncode

        def terminate(self):
            self.returncode = -15

        def kill(self):
            self.returncode = -9

    proc = HungProc()

    async def fake_exec(*_cmd, **kwargs):
        captured_kwargs.update(kwargs)
        return proc

    async def fake_connect(ws_url, *, chrome_proc=None, denial_path=None, proxy_auth=None):
        return SimpleNamespace(ws_url=ws_url, chrome_proc=chrome_proc)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    monkeypatch.setattr("cbrowser.runtime_agent.native_cdp.connect_native_cdp", fake_connect)

    ctx = await stealth_launch.launch_stealth_native(
        wrapper_path="/opt/chrome/chrome",
        user_data_dir=tmp_path / "profile",
        spec={"native_args": [], "proxy_auth": None, "denial_path": None, "context_kwargs": {}},
        env={"DISPLAY": ":99"},
        browser_ws_url_ready=lambda _proc: asyncio.sleep(
            0, result="ws://127.0.0.1:9222/devtools/browser/1"
        ),
    )
    assert ctx is not None
    assert captured_kwargs.get("start_new_session") is True

    ws = FakeWs()
    pg_signals = []
    monkeypatch.setattr(os, "getpgid", lambda pid: 98765 if pid == 98765 else pid)

    def fake_killpg(pgid, sig):
        pg_signals.append((pgid, sig))
        if sig == signal.SIGKILL:
            proc.returncode = -9

    monkeypatch.setattr(os, "killpg", fake_killpg)
    real_wait_for = asyncio.wait_for

    async def fast_wait_for(aw, timeout):
        return await real_wait_for(aw, timeout=min(timeout, 0.02))

    monkeypatch.setattr(asyncio, "wait_for", fast_wait_for)
    real_ctx = NativeCdpContext(ws, chrome_proc=proc)
    await real_ctx._initialize()
    await real_ctx.close()
    assert (98765, signal.SIGTERM) in pg_signals
    assert (98765, signal.SIGKILL) in pg_signals


async def test_t113_f028_native_cdp_proxy_auth_dispatches_events_once():
    """t113 AC-006 f028: enabling proxy_auth must not double-dispatch page CDP events."""
    ws = FakeWs()
    orig_send = ws.send

    async def handle_send(text):
        msg = json.loads(text)
        ws.sent.append(msg)
        method = msg["method"]
        result = {}
        if method == "Target.getTargets":
            result = {"targetInfos": [{"targetId": "t1", "type": "page"}]}
        elif method == "Target.attachToTarget":
            result = {"sessionId": "s1"}
        elif method in ("Target.setAutoAttach", "Fetch.enable", "Runtime.enable"):
            result = {}
        else:
            return await orig_send(text)
        await ws._replies.put(json.dumps({"id": msg["id"], "result": result}))

    ws.send = handle_send  # type: ignore[method-assign]
    ctx = NativeCdpContext(ws, proxy_auth=("alice", "secret"))
    try:
        await ctx._initialize()
        assert len(ctx.pages) == 1
        seen: list[str] = []
        ctx.pages[0].on("console", lambda msg: seen.append(msg.text))
        await asyncio.sleep(0.01)

        await ws._replies.put(
            json.dumps(
                {
                    "method": "Runtime.consoleAPICalled",
                    "sessionId": "s1",
                    "params": {"type": "log", "args": [{"value": "hello"}]},
                }
            )
        )
        await asyncio.sleep(0.05)
        assert seen == ["hello"]
    finally:
        await ctx.close()
