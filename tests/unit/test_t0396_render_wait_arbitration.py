"""t0396 unit tests: render-wait coordinator arbitration, guest wait_mode, and X11 focus restore."""

from __future__ import annotations

import ast
import asyncio
import json
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from cbrowser.next_core.cdp_automation import AutomationController
from cbrowser.next_core.cdp_rpc import (
    WAIT_SAFE_CDP_METHODS,
    cdp_requires_window_restore,
    is_wait_safe_cdp_method,
)
from cbrowser.next_core.docker_backend import DockerSandboxBackend
from cbrowser.next_core.guest_daemon import (
    KIND_JSON,
    GuestSandboxDaemon,
    X11FramebufferReader,
)
from cbrowser.next_core.render_wait_policy import (
    RenderWaitTracker,
    compute_background_render_target,
)
from cbrowser.next_core.sandbox_types import CdpBackendBridge
from cbrowser.next_core.sandbox_zygote import ActiveActivitySignals, ZygoteSandboxCoordinator
from cbrowser.next_core.state_store import AuthoritativeStateStore
from cbrowser.next_core.storage_cow import CowSnapshotStore, SealedAssetVault


class _WaitBackend:
    def __init__(self, *, confirm: bool = True) -> None:
        self.confirm = confirm
        self.bg_calls: list[tuple[str, bool, bool]] = []
        self.tunnels_opened = 0
        self.audible_cb: Any = None

    def set_audible_callback(self, cb: Any) -> None:
        self.audible_cb = cb

    async def spawn(self, prof: Any, spec: Any, *, proxy_url: str | None = None) -> dict[str, Any]:
        del prof, proxy_url
        return {"id": spec.runtime_instance_id}

    async def stop(self, profile_id: str, handle: Any, *, max_wait_sec: float = 15.0) -> None:
        del profile_id, handle, max_wait_sec

    async def read_pending_write_bytes(self, profile_id: str, handle: Any) -> int:
        del profile_id, handle
        return 0

    async def set_capture_demand(self, profile_id: str, handle: Any, active: bool) -> bool:
        del profile_id, handle, active
        return True

    async def set_background_rendering(
        self, profile_id: str, handle: Any, enabled: bool, *, wait_mode: bool = False
    ) -> bool:
        del handle
        self.bg_calls.append((profile_id, bool(enabled), bool(wait_mode)))
        return self.confirm

    def subscribe_frames(self, profile_id: str) -> asyncio.Queue[bytes]:
        del profile_id
        return asyncio.Queue()

    def unsubscribe_frames(self, profile_id: str, q: asyncio.Queue[bytes]) -> None:
        del profile_id, q

    def open_cdp_tunnel(self, profile_id: str, handle: Any) -> Any:
        del profile_id, handle
        outer = self

        class _Ctx:
            async def __aenter__(self) -> CdpBackendBridge:
                outer.tunnels_opened += 1

                async def _send(raw: str) -> None:
                    del raw

                return CdpBackendBridge(send_text=_send, incoming=asyncio.Queue())

            async def __aexit__(self, *args: Any) -> None:
                del args

        return _Ctx()


def _make_coordinator(tmp_path: Path, backend: Any | None = None) -> tuple[AuthoritativeStateStore, ZygoteSandboxCoordinator, list[str]]:
    store = AuthoritativeStateStore(tmp_path / "state")
    pids: list[str] = []
    for name in ("profA", "profB"):
        p = store.create_profile(name=name)
        pids.append(p.profile_id)
    coord = ZygoteSandboxCoordinator(
        store,
        CowSnapshotStore(tmp_path / "storage"),
        SealedAssetVault(tmp_path / "vault"),
        backend=backend,
        container_mode=False,
        capture_reclaim_grace_sec=0.0,
    )
    return store, coord, pids


def test_wait_safe_method_allowlist() -> None:
    for safe in ("Runtime.evaluate", "DOM.getDocument", "Accessibility.getFullAXTree", "Page.getFrameTree"):
        assert safe in WAIT_SAFE_CDP_METHODS
        assert is_wait_safe_cdp_method(safe) is True
        assert cdp_requires_window_restore(json.dumps({"id": 1, "method": safe}), wait_mode=True) is False
        assert cdp_requires_window_restore(json.dumps({"id": 1, "method": safe}), wait_mode=False) is True

    for unsafe in (
        "Input.dispatchMouseEvent",
        "Input.dispatchKeyEvent",
        "Input.insertText",
        "Page.captureScreenshot",
        "Page.navigate",
        "DOM.getContentQuads",
        "DOM.scrollIntoViewIfNeeded",
        "DOM.focus",
        "DOM.setFileInputFiles",
        "Target.createTarget",
        "Page.createIsolatedWorld",
        None,
    ):
        assert is_wait_safe_cdp_method(unsafe) is False
        assert cdp_requires_window_restore(
            json.dumps({"id": 1, "method": unsafe}) if unsafe else "{bad json",
            wait_mode=True,
        ) is True


def test_compute_background_render_target_truth_table() -> None:
    assert compute_background_render_target(None, {}) == (False, False)
    assert compute_background_render_target(ActiveActivitySignals(), {}) == (True, False)
    assert compute_background_render_target(ActiveActivitySignals(), {"t1": False}) == (False, False)
    assert compute_background_render_target(ActiveActivitySignals(automation_sessions=1), {}) == (False, False)
    assert compute_background_render_target(
        ActiveActivitySignals(automation_sessions=1), {"t1": False}
    ) == (False, False)
    assert compute_background_render_target(
        ActiveActivitySignals(automation_sessions=1), {"t1": True}
    ) == (True, True)
    assert compute_background_render_target(
        ActiveActivitySignals(automation_sessions=2), {"t1": True, "t2": False}
    ) == (False, False)
    assert compute_background_render_target(
        ActiveActivitySignals(automation_sessions=2), {"t1": True, "t2": True}
    ) == (True, True)
    assert compute_background_render_target(
        ActiveActivitySignals(automation_sessions=2), {"t1": True}
    ) == (False, False)

    for blocker in (
        ActiveActivitySignals(automation_sessions=1, viewer_count=1),
        ActiveActivitySignals(automation_sessions=1, unmuted_audio_playing=True),
        ActiveActivitySignals(automation_sessions=1, active_downloads=1),
        ActiveActivitySignals(automation_sessions=1, active_uploads=1),
    ):
        assert compute_background_render_target(blocker, {"t1": True}) == (False, False)


@pytest.mark.asyncio
async def test_coordinator_multi_session_and_activity_exit_arbitration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    backend = _WaitBackend()
    _store, coord, (pid_a, pid_b) = _make_coordinator(tmp_path, backend=backend)
    await coord.start_profile(pid_a)
    await coord.start_profile(pid_b)
    ctl = AutomationController(coord, store=coord.store, allowed_origins=frozenset())
    token, _tok_rec = ctl.issue_token()

    # Import tunnel alone (automation_sessions == 0) never occludes.
    async with coord.open_cdp_tunnel(pid_a):
        assert coord._background_rendering.get(pid_a, False) is False

    # Session 1 alone enters wait -> engages wait_mode occlusion.
    async with ctl.open_cdp_session(pid_a, authorization=f"Bearer {token}"):
        async with coord.open_cdp_tunnel(pid_a) as b1:
            assert coord._background_rendering.get(pid_a, False) is False
            res = await coord.set_cdp_tunnel_wait(pid_a, b1.tunnel_id, enabled=True, seq=1, phase="generation")
            assert res["ok"] and res["occluded"] is True and res["waitMode"] is True
            assert backend.bg_calls[-1] == (pid_a, True, True)
            # Bidirectional cross-profile isolation: pid_b enters/viewers/clears wait while pid_a stays unaffected.
            assert pid_b not in coord._background_rendering
            async with ctl.open_cdp_session(pid_b, authorization=f"Bearer {token}"):
                async with coord.open_cdp_tunnel(pid_b) as tb:
                    await coord.set_cdp_tunnel_wait(pid_b, tb.tunnel_id, enabled=True, seq=1)
                    assert coord._background_rendering[pid_b] is True
                    assert coord._background_rendering[pid_a] is True
                    await coord.set_viewer_count(pid_b, 1)
                    assert coord._background_rendering[pid_b] is False
                    assert coord._background_rendering[pid_a] is True
                    await coord.set_viewer_count(pid_b, 0)
                    await asyncio.sleep(0.03)
                    assert coord._background_rendering[pid_b] is True
                    assert coord._background_rendering[pid_a] is True
            assert coord._background_rendering[pid_a] is True

            # Idle sleep stays deferred while waiting in automation session!
            # pid_b now has zero activity so evaluate_idle_sleep only sleeps pid_b, never pid_a.
            slept_1 = await coord.evaluate_idle_sleep(1000.0)
            slept_2 = await coord.evaluate_idle_sleep(5000.0)
            assert pid_a not in slept_1 and pid_a not in slept_2
            assert slept_2 == [pid_b]
            assert pid_a in coord.active_sandboxes

            # Stale/older seq cannot do anything after newer exit; first test viewer preempt.
            await coord.set_viewer_count(pid_a, 1)
            assert backend.bg_calls[-1] == (pid_a, False, False)
            assert coord._background_rendering[pid_a] is False

            # Viewer leaves -> grace reclaim fires and b1 re-engages!
            await coord.set_viewer_count(pid_a, 0)
            await asyncio.sleep(0.03)
            assert backend.bg_calls[-1] == (pid_a, True, True)

            # Second automation session opens -> IMMEDIATELY restores before tunnel even opens!
            async with ctl.open_cdp_session(pid_a, authorization=f"Bearer {token}"):
                assert backend.bg_calls[-1] == (pid_a, False, False)
                async with coord.open_cdp_tunnel(pid_a) as b2:
                    assert coord._background_rendering[pid_a] is False
                    # b2 enters wait too -> both sessions waiting -> re-engages!
                    await coord.set_cdp_tunnel_wait(pid_a, b2.tunnel_id, enabled=True, seq=1)
                    assert backend.bg_calls[-1] == (pid_a, True, True)
                    # Unmuted audio frame from Docker backend exits immediately!
                    backend.audible_cb(pid_a)
                    await asyncio.sleep(0)
                    assert backend.bg_calls[-1] == (pid_a, False, False)
                    coord.activities[pid_a].unmuted_audio_playing = False
                    await coord.sync_background_rendering(pid_a)
                    assert backend.bg_calls[-1] == (pid_a, True, True)

                    # b2 auto-clears on non-wait CDP -> restores!
                    assert await coord.clear_cdp_tunnel_wait_if_active(pid_a, b2.tunnel_id) is True
                    assert backend.bg_calls[-1] == (pid_a, False, False)
                    # Stale wait seq <= 1 for b2 must be rejected!
                    stale = await coord.set_cdp_tunnel_wait(pid_a, b2.tunnel_id, enabled=True, seq=1)
                    assert stale["stale"] is True and stale["applied"] is False
                    assert coord._background_rendering[pid_a] is False

            # Now b2 disconnected and b1 is STILL waiting alone -> re-engages!
            assert backend.bg_calls[-1] == (pid_a, True, True)

            # Active download blocks wait rendering immediately.
            coord.activities[pid_a].active_downloads = 1
            await coord.sync_background_rendering(pid_a)
            assert backend.bg_calls[-1] == (pid_a, False, False)
            coord.activities[pid_a].active_downloads = 0
            await coord.sync_background_rendering(pid_a)
            assert backend.bg_calls[-1] == (pid_a, True, True)

            # Active upload blocks wait rendering immediately.
            coord.activities[pid_a].active_uploads = 1
            await coord.sync_background_rendering(pid_a)
            assert backend.bg_calls[-1] == (pid_a, False, False)
            coord.activities[pid_a].active_uploads = 0
            await coord.set_cdp_tunnel_wait(pid_a, b1.tunnel_id, enabled=False, seq=2)
            assert backend.bg_calls[-1] == (pid_a, False, False)

            # Residual (True, False) occlusion is also cleared by clear_cdp_tunnel_wait_if_active (f0005).
            coord._render_wait.rendered[pid_a] = True
            coord._render_wait.rendered_mode[pid_a] = (True, False)
            assert await coord.clear_cdp_tunnel_wait_if_active(pid_a, b1.tunnel_id) is True
            assert backend.bg_calls[-1] == (pid_a, False, False)

            # Failed backend.open_cdp_tunnel after guest restore cleanly re-syncs occlusion (f0002).
            await coord.set_cdp_tunnel_wait(pid_a, b1.tunnel_id, enabled=True, seq=3)
            assert coord._background_rendering[pid_a] is True

            def _failing_open(pid_arg: str, handle_arg: Any) -> Any:
                del pid_arg, handle_arg

                class _FailCtx:
                    async def __aenter__(self) -> CdpBackendBridge:
                        raise RuntimeError("cdp_ws_handshake_failed")

                    async def __aexit__(self, *args: Any) -> None:
                        del args

                return _FailCtx()

            monkeypatch.setattr(backend, "open_cdp_tunnel", _failing_open)
            with pytest.raises(RuntimeError, match="cdp_ws_handshake_failed"):
                async with coord.open_cdp_tunnel(pid_a):
                    pass
            monkeypatch.undo()
            assert coord._background_rendering[pid_a] is True


@pytest.mark.asyncio
async def test_restore_failure_reports_error_on_exit_wait(tmp_path: Path) -> None:
    backend = _WaitBackend(confirm=True)
    _store, coord, (pid_a, _pid_b) = _make_coordinator(tmp_path, backend=backend)
    await coord.start_profile(pid_a)
    ctl = AutomationController(coord, store=coord.store, allowed_origins=frozenset())
    token, _tok_rec = ctl.issue_token()
    async with ctl.open_cdp_session(pid_a, authorization=f"Bearer {token}"):
        async with coord.open_cdp_tunnel(pid_a) as b1:
            await coord.set_cdp_tunnel_wait(pid_a, b1.tunnel_id, enabled=True, seq=1)
            assert coord._background_rendering[pid_a] is True
            backend.confirm = False
            res = await coord.set_cdp_tunnel_wait(pid_a, b1.tunnel_id, enabled=False, seq=2)
            assert res["ok"] is False and res["error"] == "restore_failed"


def test_docker_backend_audible_callback() -> None:
    backend = DockerSandboxBackend(zygote_image="cbrowser-zygote:test")
    triggered: list[str] = []
    backend.set_audible_callback(triggered.append)
    silent = b"CBAU" + b"\x00" * 12
    audible = bytearray(b"CBAU" + b"\x00" * 12)
    audible[11] = 1
    backend._publish_audio_frame("prf_1", silent)  # noqa: SLF001
    assert triggered == []
    backend._publish_audio_frame("prf_1", bytes(audible))  # noqa: SLF001
    assert triggered == ["prf_1"]


@pytest.mark.asyncio
async def test_guest_daemon_wait_mode_vs_interactive_restore_and_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import tempfile
    import cbrowser.next_core.guest_daemon as gd_mod

    sock_dir = Path(tempfile.mkdtemp(prefix="cb_gd_t0396_", dir="/tmp"))
    sock_path = sock_dir / "g.sock"
    daemon = GuestSandboxDaemon(control_sock=sock_path)
    monkeypatch.setattr(daemon, "browser_proc", SimpleNamespace(pid=4242, poll=lambda: None))
    occlude_calls: list[bool] = []
    restore_succeeds = True

    def _fake_occlude(pid: int, occluded: bool) -> bool:
        assert pid == 4242
        occlude_calls.append(occluded)
        return True if occluded else restore_succeeds

    monkeypatch.setattr(daemon, "reader", SimpleNamespace(set_browser_occluded=_fake_occlude, capture_rgba=lambda: b"\x00\x00\x00\xff"))
    sent_to_chrome: list[str] = []

    class _FakeBrowserWs:
        async def send(self, txt: str) -> None:
            sent_to_chrome.append(txt)

        def __aiter__(self) -> Any:
            return self

        async def __anext__(self) -> str:
            await asyncio.Future()
            raise StopAsyncIteration

        async def close(self) -> None:
            pass

    monkeypatch.setattr(daemon, "_resolve_browser_cdp_ws_url", lambda: asyncio.sleep(0, result="ws://fake"))

    async def _fake_open_ws(url: str) -> Any:
        del url
        return _FakeBrowserWs()

    monkeypatch.setattr(gd_mod, "open_cdp_websocket", _fake_open_ws)

    server = await asyncio.start_unix_server(daemon._handle_client, path=str(sock_path))  # noqa: SLF001
    reader, writer = await asyncio.open_unix_connection(str(sock_path))

    async def _read_frame() -> dict[str, Any]:
        hdr = await reader.readexactly(5)
        assert hdr[0] == KIND_JSON
        body = await reader.readexactly(int.from_bytes(hdr[1:], "big"))
        return json.loads(body.decode("utf-8"))

    hello = await _read_frame()
    assert hello["hello"] == "guest_ready"

    async def _rpc(obj: dict[str, Any]) -> dict[str, Any]:
        payload = json.dumps(obj).encode("utf-8")
        writer.write(b"\x01" + len(payload).to_bytes(4, "big") + payload)
        await writer.drain()
        return await _read_frame()

    try:
        # 1. Open CDP first (normal visible rendering).
        assert (await _rpc({"action": "cdp_open", "conn_id": "c1"}))["ok"] is True

        # 2. Enter wait_mode=True occlusion.
        bg = await _rpc({"action": "background_rendering", "enabled": True, "wait_mode": True})
        assert bg["applied"] is True and bg["occluded"] is True
        assert daemon._background_wait_mode is True  # noqa: SLF001

        # 2b. capture_preview fallback re-occludes preserving _background_wait_mode=True (f0001).
        daemon.width, daemon.height = 1, 1
        monkeypatch.setattr(daemon, "_cdp_call", lambda *a, **kw: asyncio.sleep(0, result={}))
        prev = await _rpc({"action": "capture_preview"})
        assert prev["ok"] is True
        assert daemon._browser_occluded is True  # noqa: SLF001
        assert daemon._background_wait_mode is True  # noqa: SLF001
        occlude_calls.clear()

        # 3. Wait-safe CDP methods MUST run WITHOUT un-occluding!
        for safe in ("Runtime.evaluate", "DOM.getDocument", "Accessibility.getFullAXTree"):
            resp = await _rpc({"action": "cdp_send", "conn_id": "c1", "data": json.dumps({"id": 1, "method": safe})})
            assert resp["ok"] is True
        assert daemon._browser_occluded is True  # noqa: SLF001
        assert occlude_calls == []
        assert len(sent_to_chrome) == 3

        # 4. If restore fails on interactive CDP, guest refuses with restore_failed!
        restore_succeeds = False
        fail_resp = await _rpc(
            {"action": "cdp_send", "conn_id": "c1", "data": json.dumps({"id": 2, "method": "Input.dispatchMouseEvent"})}
        )
        assert fail_resp["ok"] is False and fail_resp["error"] == "restore_failed"
        assert len(sent_to_chrome) == 3

        # 5. Once restore succeeds, Input.* restores window AND clears wait_mode!
        restore_succeeds = True
        ok_resp = await _rpc(
            {"action": "cdp_send", "conn_id": "c1", "data": json.dumps({"id": 3, "method": "Input.dispatchMouseEvent"})}
        )
        assert ok_resp["ok"] is True
        assert daemon._browser_occluded is False  # noqa: SLF001
        assert daemon._background_wait_mode is False  # noqa: SLF001
        assert occlude_calls == [False, False]

        # 6. Idle occlusion (wait_mode=False) still restores on ANY cdp_send (even Runtime.evaluate)!
        assert (await _rpc({"action": "background_rendering", "enabled": True, "wait_mode": False}))["occluded"] is True
        resp2 = await _rpc(
            {"action": "cdp_send", "conn_id": "c1", "data": json.dumps({"id": 4, "method": "Runtime.evaluate"})}
        )
        assert resp2["ok"] is True
        assert daemon._browser_occluded is False  # noqa: SLF001
    finally:
        writer.close()
        await writer.wait_closed()
        server.close()
        await server.wait_closed()
        import shutil

        shutil.rmtree(sock_dir, ignore_errors=True)


def _make_fake_x11_reader(
    monkeypatch: pytest.MonkeyPatch,
    states: list[int],
    *,
    has_target: bool = True,
) -> tuple[X11FramebufferReader, list[tuple[str, Any]]]:
    calls: list[tuple[str, Any]] = []
    state_iter = iter(states)

    class _FakeX11:
        def XMapWindow(self, dpy: Any, win: int) -> None:
            del dpy
            calls.append(("XMapWindow", win))

        def XIconifyWindow(self, dpy: Any, win: int, screen: int) -> None:
            del dpy, screen
            calls.append(("XIconifyWindow", win))

        def XSendEvent(self, *args: Any) -> None:
            del args
            calls.append(("XSendEvent", "active"))

        def XSetInputFocus(self, dpy: Any, win: int, revert: int, time_: int) -> None:
            del dpy, revert, time_
            calls.append(("XSetInputFocus", win))

        def XFlush(self, dpy: Any) -> None:
            del dpy
            calls.append(("XFlush", None))

    reader = X11FramebufferReader.__new__(X11FramebufferReader)
    reader._dpy = 123  # noqa: SLF001
    reader._root = 1  # noqa: SLF001
    reader._x11 = _FakeX11()  # noqa: SLF001
    reader._read_lock = threading.RLock()  # noqa: SLF001
    reader._atom_pid = 10  # noqa: SLF001
    reader._atom_active_window = 20  # noqa: SLF001
    if has_target:
        monkeypatch.setattr(reader, "_window_children", lambda win: [100] if win == 1 else ([200] if win == 100 else []))
        monkeypatch.setattr(reader, "_window_pid", lambda win: 777 if win in (100, 200) else None)
    else:
        monkeypatch.setattr(reader, "_window_children", lambda win: [100] if win == 1 else [])
        monkeypatch.setattr(reader, "_window_pid", lambda win: None)
    monkeypatch.setattr(
        reader,
        "_window_map_state",
        lambda win: (calls.append(("map_state", win)) or next(state_iter, states[-1])),
    )
    return reader, calls


def _mccabe_branches(func_node: ast.FunctionDef) -> int:
    score = 1
    for node in ast.walk(func_node):
        if node is not func_node and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(
            node,
            (ast.If, ast.While, ast.For, ast.AsyncFor, ast.ExceptHandler, ast.With, ast.AsyncWith, ast.IfExp, ast.comprehension),
        ):
            score += 1
        elif isinstance(node, ast.BoolOp):
            score += len(node.values) - 1
    return score


def test_guest_x11_set_input_focus_runs_only_after_viewable(monkeypatch: pytest.MonkeyPatch) -> None:
    reader, calls = _make_fake_x11_reader(monkeypatch, [0, 2])
    assert reader.set_browser_occluded(777, False) is True
    focus_idx = next(i for i, c in enumerate(calls) if c[0] == "XSetInputFocus")
    assert focus_idx > next(i for i, c in enumerate(calls) if c[0] == "map_state")
    assert calls[focus_idx] == ("XSetInputFocus", 200)
    assert [c[0] for c in calls].count("XSetInputFocus") == 1
    assert any(c[0] == "map_state" for c in calls[:focus_idx])
    assert RenderWaitTracker().tunnel_count("missing") == 0


def test_guest_x11_set_browser_occluded_paths_and_complexity(monkeypatch: pytest.MonkeyPatch) -> None:
    from cbrowser.next_core import guest_daemon as gd_mod

    monkeypatch.setattr(gd_mod.time, "sleep", lambda _s: None)

    # 1. Restore re-issues map/activate at 10th poll before succeeding at IsViewable (2).
    reader_retry, calls_retry = _make_fake_x11_reader(monkeypatch, [0] * 11 + [2])
    assert reader_retry.set_browser_occluded(777, False) is True
    assert [c for c in calls_retry if c == ("XMapWindow", 200)] == [("XMapWindow", 200), ("XMapWindow", 200)]
    assert [c[0] for c in calls_retry].count("XSetInputFocus") == 1

    # 2. Restore timeout (never IsViewable) returns False without calling XSetInputFocus.
    mono_restore = iter([0.0, 0.1, 0.2, 2.5])
    monkeypatch.setattr(gd_mod.time, "monotonic", lambda: next(mono_restore))
    reader_to, calls_to = _make_fake_x11_reader(monkeypatch, [0, 1])
    assert reader_to.set_browser_occluded(777, False) is False
    assert not any(c[0] == "XSetInputFocus" for c in calls_to)

    # 3. Engage iconify retry succeeds on IsUnmapped (0), and 0.5s engage timeout returns False.
    mono_ok = iter([0.0 + i * 0.01 for i in range(20)])
    monkeypatch.setattr(gd_mod.time, "monotonic", lambda: next(mono_ok))
    reader_eng, calls_eng = _make_fake_x11_reader(monkeypatch, [2] * 11 + [0])
    assert reader_eng.set_browser_occluded(777, True) is True
    assert calls_eng.count(("XIconifyWindow", 100)) == 2

    mono_eng_to = iter([0.0, 0.1, 0.6])
    monkeypatch.setattr(gd_mod.time, "monotonic", lambda: next(mono_eng_to))
    reader_eng_to, _ = _make_fake_x11_reader(monkeypatch, [2, 2])
    assert reader_eng_to.set_browser_occluded(777, True) is False

    # 4. Missing target window and exception safety return False with _read_lock released.
    reader_missing, _ = _make_fake_x11_reader(monkeypatch, [2], has_target=False)
    assert reader_missing.set_browser_occluded(777, False) is False
    assert reader_missing.set_browser_occluded(777, True) is False

    def _boom(_win: int) -> list[int]:
        raise RuntimeError("x11 error")

    monkeypatch.setattr(reader_missing, "_window_children", _boom)
    assert reader_missing.set_browser_occluded(777, False) is False
    acquired = [False]

    def _probe_lock() -> None:
        got = reader_missing._read_lock.acquire(blocking=False)  # noqa: SLF001
        if got:
            acquired[0] = True
            reader_missing._read_lock.release()  # noqa: SLF001

    t = threading.Thread(target=_probe_lock)
    t.start()
    t.join(timeout=2.0)
    assert acquired[0] is True

    # 5. set_browser_occluded and its extracted helpers all stay strictly under McCabe CC 15.
    tree = ast.parse(Path(gd_mod.__file__).read_text(encoding="utf-8"))
    reader_cls = next(
        n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "X11FramebufferReader"
    )
    occlusion_methods = {
        "_collect_matching_windows_locked",
        "_find_pid_windows_locked",
        "_map_and_activate_locked",
        "_await_window_iconify",
        "_restore_and_focus_window",
        "set_browser_occluded",
    }
    found_ccs = {
        n.name: _mccabe_branches(n)
        for n in reader_cls.body
        if isinstance(n, ast.FunctionDef) and n.name in occlusion_methods
    }
    assert set(found_ccs) == occlusion_methods
    assert all(cc < 15 for cc in found_ccs.values()), found_ccs
