"""t0391 background rendering occlusion gating.

Guest: explicit background_rendering demand iconifies the browser
window; capture demand, CDP open, input, and preview all restore it
first (preview re-occludes after its fresh read). Core: the occlusion
may only engage with zero viewers, zero automation sessions, no
audible audio, and no active transfers; any activity restores.
"""

from __future__ import annotations

import asyncio
import json
import socket
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from cbrowser.next_core.docker_backend import DockerSandboxBackend, DockerSandboxHandle
from cbrowser.next_core.guest_daemon import GuestSandboxDaemon, read_uds_frame
from cbrowser.next_core.sandbox_zygote import ZygoteSandboxCoordinator
from cbrowser.next_core.state_store import AuthoritativeStateStore
from cbrowser.next_core.storage_cow import CowSnapshotStore, SealedAssetVault
from cbrowser.next_core.surface_stream import InputEventFrame, InputKind


class _FakeWindowReader:
    def __init__(self, width: int = 64, height: int = 64) -> None:
        self.width = width
        self.height = height
        self.ops: list[tuple] = []
        self.occluded = False
        self.fail_occlusion = False

    def set_browser_occluded(self, pid: int, occluded: bool) -> bool:
        self.ops.append(("occlude" if occluded else "restore", pid))
        if self.fail_occlusion:
            return False
        self.occluded = occluded
        return True

    def capture_rgba(self) -> bytes:
        self.ops.append(("read",))
        return b"\x11\x22\x33\xff" * (self.width * self.height)

    def close(self) -> None:
        pass


class _RecordingInjector:
    def __init__(self, ops: list) -> None:
        self.ops = ops

    def dispatch(self, kind, **kwargs) -> bool:
        self.ops.append(("inject", kind))
        return True


async def _guest_harness(tmp: Path):
    daemon = GuestSandboxDaemon(width=64, height=64, control_sock=None)
    reader = _FakeWindowReader()
    daemon.reader = reader  # type: ignore[assignment]
    daemon.browser_proc = SimpleNamespace(pid=4242)  # type: ignore[assignment]
    injector = _RecordingInjector(reader.ops)
    daemon.input_injector = injector  # type: ignore[assignment]
    srv_sock, cli_sock = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    srv_reader, srv_writer = await asyncio.open_unix_connection(sock=srv_sock)
    cli_reader, cli_writer = await asyncio.open_unix_connection(sock=cli_sock)
    srv_task = asyncio.create_task(daemon._handle_client(srv_reader, srv_writer))
    hello = await asyncio.wait_for(read_uds_frame(cli_reader), timeout=2.0)
    assert hello is not None
    backend = DockerSandboxBackend(zygote_image="cbrowser-zygote:2.0.0")
    handle = DockerSandboxHandle(
        profile_id="prf_t0391",
        container_name="cb-t0391",
        container_id="cid",
        sock_path=tmp / "guest.sock",
        spec_dir=tmp,
        reader=cli_reader,
        writer=cli_writer,
    )
    handle.pump_task = asyncio.create_task(backend._pump_uds(handle))
    return daemon, reader, backend, handle, srv_task


async def _teardown(daemon, handle, srv_task) -> None:
    daemon._stop_event.set()
    if handle.pump_task is not None:
        handle.pump_task.cancel()
    if handle.writer is not None:
        handle.writer.close()
    srv_task.cancel()
    with suppress(asyncio.CancelledError):
        await srv_task


def test_guest_background_demand_occludes_and_capture_demand_restores(tmp_path: Path) -> None:
    async def _run() -> None:
        daemon, reader, backend, handle, srv_task = await _guest_harness(tmp_path)
        try:
            await backend.set_background_rendering("prf_t0391", handle, True)  # type: ignore[attr-defined]
            assert reader.occluded is True
            assert ("occlude", 4242) in reader.ops

            await backend.set_capture_demand("prf_t0391", handle, True)
            assert reader.occluded is False
            assert reader.ops[-1] == ("restore", 4242)
        finally:
            await _teardown(daemon, handle, srv_task)

    asyncio.run(_run())


def test_guest_preview_while_occluded_restores_reads_reoccludes(tmp_path: Path) -> None:
    async def _run() -> None:
        daemon, reader, backend, handle, srv_task = await _guest_harness(tmp_path)
        try:
            await backend.set_background_rendering("prf_t0391", handle, True)  # type: ignore[attr-defined]
            assert reader.occluded is True
            reader.ops.clear()

            png = await backend.capture_preview("prf_t0391", handle)
            assert png is not None and png.startswith(b"\x89PNG")
            assert reader.ops == [("restore", 4242), ("read",), ("occlude", 4242)]
            assert reader.occluded is True
        finally:
            await _teardown(daemon, handle, srv_task)

    asyncio.run(_run())


def test_guest_preview_while_occluded_prefers_cdp_screenshot(tmp_path: Path) -> None:
    async def _run() -> None:
        daemon, reader, backend, handle, srv_task = await _guest_harness(tmp_path)
        shot_png = b"\x89PNG\r\n\x1a\nfake-screenshot"

        async def _fake_cdp(method: str, params: dict):
            assert method == "Page.captureScreenshot"
            import base64 as _b64

            return {"result": {"data": _b64.b64encode(shot_png).decode()}}

        daemon._cdp_call = _fake_cdp  # type: ignore[method-assign]
        try:
            await backend.set_background_rendering("prf_t0391", handle, True)  # type: ignore[attr-defined]
            assert reader.occluded is True
            reader.ops.clear()

            png = await backend.capture_preview("prf_t0391", handle)
            assert png == shot_png
            assert reader.ops == []  # no restore/read/re-occlude needed
            assert reader.occluded is True
        finally:
            await _teardown(daemon, handle, srv_task)

    asyncio.run(_run())


def test_guest_input_while_occluded_restores_before_dispatch(tmp_path: Path) -> None:
    async def _run() -> None:
        daemon, reader, backend, handle, srv_task = await _guest_harness(tmp_path)
        try:
            await backend.set_background_rendering("prf_t0391", handle, True)  # type: ignore[attr-defined]
            reader.ops.clear()

            await backend.forward_input(
                "prf_t0391",
                handle,
                InputEventFrame(viewer_id="vw1", kind=InputKind.POINTER_DOWN, code="primary", x=10, y=10),
            )
            assert reader.ops[0] == ("restore", 4242)
            assert ("inject", "pointer_down") in reader.ops
            assert reader.occluded is False
        finally:
            await _teardown(daemon, handle, srv_task)

    asyncio.run(_run())


class _RecordingBackend:
    is_container_backend = True

    def __init__(self) -> None:
        self.handles: list[object] = []
        self.demand_calls: list[tuple[int, bool]] = []
        self.background_calls: list[tuple[int, bool]] = []

    async def spawn(self, prof: Any, spec: Any, *, proxy_url: str | None = None) -> object:
        del prof, spec, proxy_url
        handle = object()
        self.handles.append(handle)
        return handle

    async def stop(self, profile_id: str, handle: Any, *, max_wait_sec: float = 15.0) -> None:
        del profile_id, handle, max_wait_sec

    async def capture_preview(self, profile_id: str, handle: Any) -> bytes | None:
        del profile_id, handle
        return b"\x89PNG\r\n\x1a\n"

    async def read_pending_write_bytes(self, profile_id: str, handle: Any) -> int:
        del profile_id, handle
        return 0

    demand_result: Any = True

    async def set_capture_demand(self, profile_id: str, handle: Any, active: bool) -> Any:
        del profile_id
        self.demand_calls.append((id(handle), bool(active)))
        return self.demand_result

    async def set_background_rendering(self, profile_id: str, handle: Any, enabled: bool) -> bool:
        del profile_id
        self.background_calls.append((id(handle), bool(enabled)))
        return True

    @asynccontextmanager
    async def open_cdp_tunnel(self, profile_id: str, handle: Any):
        del profile_id, handle
        yield SimpleNamespace(send_text=None, incoming=None)

    def subscribe_frames(self, profile_id: str):
        del profile_id
        return asyncio.Queue()

    def unsubscribe_frames(self, profile_id: str, queue: Any) -> None:
        del profile_id, queue


def _coordinator(tmp_path: Path):
    store = AuthoritativeStateStore(tmp_path / "state")
    snapshots = CowSnapshotStore(tmp_path / "storage", min_free_headroom_bytes=1024)
    vault = SealedAssetVault(tmp_path / "vault")
    backend = _RecordingBackend()
    coord = ZygoteSandboxCoordinator(
        store,
        snapshots,
        vault,
        backend=backend,  # type: ignore[arg-type]
        container_mode=False,
        capture_reclaim_grace_sec=0.06,
        capture_reclaim_retry_sec=0.02,
    )
    return store, coord, backend


def test_coordinator_background_after_reclaim_and_restore_on_viewer(tmp_path: Path) -> None:
    store, coord, backend = _coordinator(tmp_path)

    async def _run() -> None:
        prof = store.create_profile(name="Bg", fingerprint_platform="macos")
        pid = prof.profile_id
        await coord.start_profile(pid)
        handle_id = id(backend.handles[-1])
        await coord.set_viewer_count(pid, 1)
        assert (handle_id, False) not in backend.background_calls

        await coord.set_viewer_count(pid, 0)
        # Grace expiry: capture off, then background on (poll, not a fixed sleep).
        deadline = asyncio.get_running_loop().time() + 2.0
        while asyncio.get_running_loop().time() < deadline:
            if backend.background_calls.count((handle_id, True)) == 1:
                break
            await asyncio.sleep(0.01)
        assert (handle_id, False) in backend.demand_calls
        assert backend.background_calls.count((handle_id, True)) == 1

        await coord.set_viewer_count(pid, 1)  # viewer returns: restore first
        assert backend.background_calls.count((handle_id, False)) == 1

    try:
        asyncio.run(_run())
    finally:
        store.close()


def test_coordinator_background_blocked_by_automation_audio_download(tmp_path: Path) -> None:
    store, coord, backend = _coordinator(tmp_path / "blocked")

    async def _run() -> None:
        prof = store.create_profile(name="Blocked", fingerprint_platform="macos")
        pid = prof.profile_id
        await coord.start_profile(pid)
        handle_id = id(backend.handles[-1])
        await coord.evaluate_idle_sleep(1000.0)
        assert backend.background_calls.count((handle_id, True)) == 1

        sig = coord.activities[pid]
        for mutate in (
            lambda: sig.__setattr__("automation_sessions", 1),
            lambda: sig.__setattr__("unmuted_audio_playing", True),
            lambda: sig.__setattr__("active_downloads", 1),
            lambda: sig.__setattr__("active_uploads", 1),
        ):
            await coord._sync_background_rendering(pid)  # noqa: SLF001 - restore first
            sig.automation_sessions = 0
            sig.unmuted_audio_playing = False
            sig.active_downloads = 0
            sig.active_uploads = 0
            mutate()
            before = backend.background_calls.count((handle_id, True))
            await coord.evaluate_idle_sleep(1000.0)
            assert backend.background_calls.count((handle_id, True)) == before

    try:
        asyncio.run(_run())
    finally:
        store.close()


def test_coordinator_background_stacked_activities_exit_sequentially(tmp_path: Path) -> None:
    store, coord, backend = _coordinator(tmp_path / "stacked")

    async def _run() -> None:
        prof = store.create_profile(name="Stacked", fingerprint_platform="macos")
        pid = prof.profile_id
        await coord.start_profile(pid)
        handle_id = id(backend.handles[-1])
        instance_before = store.profiles[pid].runtime.runtime_instance_id
        settings_before = (
            store.settings.idle_sleep_enabled,
            store.settings.idle_sleep_minutes,
            store.profiles[pid].disable_idle_sleep,
        )
        sig = coord.activities[pid]

        sig.automation_sessions = 1
        sig.active_downloads = 1
        await coord.evaluate_idle_sleep(1000.0)
        assert (handle_id, True) not in backend.background_calls

        sig.automation_sessions = 0  # one activity exits, the other remains
        await coord.evaluate_idle_sleep(1000.0)
        assert (handle_id, True) not in backend.background_calls

        sig.active_downloads = 0  # last activity exits: engage now
        await coord.evaluate_idle_sleep(1000.0)
        assert backend.background_calls.count((handle_id, True)) == 1

        # Unknown state: handle present but activity record missing.
        calls_before = list(backend.background_calls)
        del coord.activities[pid]
        await coord._sync_background_rendering(pid)  # noqa: SLF001
        assert backend.background_calls == calls_before
        await coord._sync_background_rendering("prf_missing")  # noqa: SLF001
        assert backend.background_calls == calls_before

        # Occlusion cycles never touch instance identity or sleep settings.
        assert store.profiles[pid].runtime.runtime_instance_id == instance_before
        assert (
            store.settings.idle_sleep_enabled,
            store.settings.idle_sleep_minutes,
            store.profiles[pid].disable_idle_sleep,
        ) == settings_before

    try:
        asyncio.run(_run())
    finally:
        store.close()


def test_coordinator_background_dual_profile_isolation(tmp_path: Path) -> None:
    store, coord, backend = _coordinator(tmp_path / "dual")

    async def _run() -> None:
        p1 = store.create_profile(name="Dual-A", fingerprint_platform="macos")
        p2 = store.create_profile(name="Dual-B", fingerprint_platform="windows")
        await coord.start_profile(p1.profile_id)
        h1 = id(backend.handles[-1])
        await coord.start_profile(p2.profile_id)
        h2 = id(backend.handles[-1])
        await coord.set_viewer_count(p2.profile_id, 1)

        await coord.evaluate_idle_sleep(1000.0)
        assert backend.background_calls.count((h1, True)) == 1
        assert (h2, True) not in backend.background_calls

    try:
        asyncio.run(_run())
    finally:
        store.close()


def test_coordinator_cdp_tunnel_entry_restores_background(tmp_path: Path) -> None:
    store, coord, backend = _coordinator(tmp_path / "tunnel")

    async def _run() -> None:
        prof = store.create_profile(name="Tunnel", fingerprint_platform="macos")
        pid = prof.profile_id
        await coord.start_profile(pid)
        handle_id = id(backend.handles[-1])
        await coord.evaluate_idle_sleep(1000.0)
        assert backend.background_calls.count((handle_id, True)) == 1

        sig = coord.activities[pid]
        sig.automation_sessions = 1
        async with coord.open_cdp_tunnel(pid):
            assert backend.background_calls.count((handle_id, False)) == 1

    try:
        asyncio.run(_run())
    finally:
        store.close()


def test_guest_cdp_open_restores_before_bridge_usable(tmp_path: Path, monkeypatch) -> None:
    from cbrowser.next_core import guest_daemon as gd

    class _FakeSock:
        def __aiter__(self):
            return self

        async def __anext__(self):
            raise StopAsyncIteration

        async def close(self) -> None:
            return None

    async def _fake_resolve(self, timeout_sec: float = 8.0) -> str:  # noqa: ARG001
        return "ws://127.0.0.1:9222/devtools/browser/fake"

    async def _fake_open(url: str, **kwargs) -> _FakeSock:  # noqa: ARG001
        return _FakeSock()

    async def _run() -> None:
        daemon, reader, backend, handle, srv_task = await _guest_harness(tmp_path)
        daemon._resolve_browser_cdp_ws_url = _fake_resolve.__get__(daemon, GuestSandboxDaemon)  # type: ignore[method-assign]
        monkeypatch.setattr(gd, "open_cdp_websocket", _fake_open)
        try:
            await backend.set_background_rendering("prf_t0391", handle, True)  # type: ignore[attr-defined]
            assert reader.occluded is True
            reader.ops.clear()

            async with backend.open_cdp_tunnel("prf_t0391", handle):
                assert reader.occluded is False
                assert reader.ops and reader.ops[0] == ("restore", 4242)
        finally:
            await _teardown(daemon, handle, srv_task)

    asyncio.run(_run())


def test_guest_input_restore_failure_refuses_dispatch(tmp_path: Path) -> None:
    async def _run() -> None:
        daemon, reader, backend, handle, srv_task = await _guest_harness(tmp_path)
        try:
            await backend.set_background_rendering("prf_t0391", handle, True)  # type: ignore[attr-defined]
            assert reader.occluded is True
            reader.fail_occlusion = True
            reader.ops.clear()

            resp = await backend._send_cmd(  # noqa: SLF001 - raw reply inspection
                handle,
                {
                    "action": "input",
                    "kind": "pointer_down",
                    "code": "primary",
                    "x": 10,
                    "y": 10,
                },
            )
            assert resp is not None and resp.get("ok") is False
            assert resp.get("error") == "restore_failed"
            assert not any(op[0] == "inject" for op in reader.ops)
            assert reader.occluded is True
        finally:
            await _teardown(daemon, handle, srv_task)

    asyncio.run(_run())


def test_artifact_upload_route_drives_active_uploads_signal(tmp_path: Path) -> None:
    from cbrowser.next_core.asgi_app import create_asgi_app

    backend = _RecordingBackend()

    async def _run() -> None:
        app = create_asgi_app(
            data_root=tmp_path,
            admin_credential="upload-sig-secret",
            allowed_origin="http://127.0.0.1:56661",
            sandbox_backend=backend,  # type: ignore[arg-type]
        )
        try:
            fdir = tmp_path / "fonts"
            fdir.mkdir(parents=True, exist_ok=True)
            (fdir / "font.ttf").write_bytes(b"FONT" * 16)
            sealed = app.hub.vault.import_and_seal_directory(
                asset_kind="font_set", source_dir=fdir, platform="macos"
            )
            prof = app.hub.store.create_profile(
                name="Uploader",
                fingerprint_platform="macos",
                font_set_id=sealed.asset_id,
            )
            await app.hub.coordinator.start_profile(prof.profile_id)
            _code, auth = await app.hub.handle_request(
                "POST", "/api/v1/auth/login", body={"password": "upload-sig-secret"}
            )
            sess, csrf = auth["session_token"], auth["csrf_token"]

            seen_during: list[int] = []
            orig_store = app.artifacts.store_artifact  # type: ignore[attr-defined]

            def _spy_store(**kwargs):
                sig = app.hub.coordinator.activities.get(prof.profile_id)
                seen_during.append(sig.active_uploads if sig is not None else -1)
                return orig_store(**kwargs)

            app.artifacts.store_artifact = _spy_store  # type: ignore[attr-defined,method-assign]
            import base64 as _b64

            body_bytes = json.dumps(
                {
                    "direction": "upload",
                    "filename": "note.txt",
                    "content_b64": _b64.b64encode(b"hello-upload").decode(),
                }
            ).encode()
            scope = {
                "type": "http",
                "method": "POST",
                "path": f"/api/v1/profiles/{prof.profile_id}/artifacts",
                "query_string": b"",
                "headers": [
                    (b"host", b"127.0.0.1:56661"),
                    (b"cookie", f"cbrowser_session={sess}".encode("latin1")),
                    (b"origin", b"http://127.0.0.1:56661"),
                    (b"x-csrf-token", csrf.encode("latin1")),
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body_bytes)).encode()),
                ],
            }
            sent_body = {"done": False}

            async def _receive() -> dict[str, Any]:
                if not sent_body["done"]:
                    sent_body["done"] = True
                    return {"type": "http.request", "body": body_bytes, "more_body": False}
                return {"type": "http.request", "body": b"", "more_body": False}

            status_holder = {"status": 0}

            async def _send(msg: dict[str, Any]) -> None:
                if msg["type"] == "http.response.start":
                    status_holder["status"] = msg["status"]

            await app(scope, _receive, _send)
            code = status_holder["status"]
            assert code == 201
            assert seen_during == [1]
            assert app.hub.coordinator.activities[prof.profile_id].active_uploads == 0
        finally:
            app.hub.store.close()

    asyncio.run(_run())


def test_guest_cdp_open_send_preview_restore_failure_refused(tmp_path: Path, monkeypatch) -> None:
    from cbrowser.next_core import guest_daemon as gd

    class _FakeSock:
        def __aiter__(self):
            return self

        async def __anext__(self):
            raise StopAsyncIteration

        async def close(self) -> None:
            return None

    async def _fake_resolve(self, timeout_sec: float = 8.0) -> str:  # noqa: ARG001
        return "ws://127.0.0.1:9222/devtools/browser/fake"

    async def _fake_open(url: str, **kwargs) -> _FakeSock:  # noqa: ARG001
        return _FakeSock()

    async def _run() -> None:
        daemon, reader, backend, handle, srv_task = await _guest_harness(tmp_path)
        daemon._resolve_browser_cdp_ws_url = _fake_resolve.__get__(daemon, GuestSandboxDaemon)  # type: ignore[method-assign]
        monkeypatch.setattr(gd, "open_cdp_websocket", _fake_open)
        try:
            # Open a tunnel while visible, then occlude with restore broken.
            async with backend.open_cdp_tunnel("prf_t0391", handle) as bridge:
                await backend.set_background_rendering("prf_t0391", handle, True)  # type: ignore[attr-defined]
                assert reader.occluded is True
                reader.fail_occlusion = True
                reader.ops.clear()

                # cdp_send refuses while restore keeps failing.
                with pytest.raises(Exception):
                    await bridge.send_text('{"id": 1, "method": "Runtime.evaluate", "params": {"expression": "1"}}')
                assert reader.ops == [("restore", 4242)]

                reader.fail_occlusion = False
                await backend.set_background_rendering("prf_t0391", handle, True)  # type: ignore[attr-defined]
                assert reader.occluded is True
                reader.fail_occlusion = True
                reader.ops.clear()

                # preview refuses (no read) while restore keeps failing.
                resp = await backend._send_cmd(handle, {"action": "capture_preview"})  # noqa: SLF001
                assert resp is not None and resp.get("ok") is False
                assert reader.ops == [("restore", 4242)]

            # cdp_open itself refuses: tunnel entry must blow up.
            reader.fail_occlusion = True
            with pytest.raises(Exception):
                async with backend.open_cdp_tunnel("prf_t0391", handle):
                    pass
        finally:
            await _teardown(daemon, handle, srv_task)

    asyncio.run(_run())


def test_upload_in_flight_blocks_occlusion_gate(tmp_path: Path) -> None:
    from cbrowser.next_core.asgi_app import create_asgi_app

    backend = _RecordingBackend()

    async def _run() -> None:
        app = create_asgi_app(
            data_root=tmp_path / "gate",
            admin_credential="upload-gate-secret",
            allowed_origin="http://127.0.0.1:56661",
            sandbox_backend=backend,  # type: ignore[arg-type]
        )
        try:
            fdir = tmp_path / "gate" / "fonts"
            fdir.mkdir(parents=True, exist_ok=True)
            (fdir / "font.ttf").write_bytes(b"FONT" * 16)
            sealed = app.hub.vault.import_and_seal_directory(
                asset_kind="font_set", source_dir=fdir, platform="macos"
            )
            prof = app.hub.store.create_profile(
                name="GateUpload",
                fingerprint_platform="macos",
                font_set_id=sealed.asset_id,
            )
            coord = app.hub.coordinator
            await coord.start_profile(prof.profile_id)
            handle_id = id(backend.handles[-1])
            _code, auth = await app.hub.handle_request(
                "POST", "/api/v1/auth/login", body={"password": "upload-gate-secret"}
            )
            sess, csrf = auth["session_token"], auth["csrf_token"]

            import base64 as _b64

            body_bytes = json.dumps(
                {
                    "direction": "upload",
                    "filename": "slow.txt",
                    "content_b64": _b64.b64encode(b"slow-body").decode(),
                }
            ).encode()
            scope = {
                "type": "http",
                "method": "POST",
                "path": f"/api/v1/profiles/{prof.profile_id}/artifacts",
                "query_string": b"",
                "headers": [
                    (b"host", b"127.0.0.1:56661"),
                    (b"cookie", f"cbrowser_session={sess}".encode("latin1")),
                    (b"origin", b"http://127.0.0.1:56661"),
                    (b"x-csrf-token", csrf.encode("latin1")),
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body_bytes)).encode()),
                ],
            }
            started = asyncio.Event()
            release = asyncio.Event()
            sent = {"done": False}

            async def _receive() -> dict[str, Any]:
                if not sent["done"]:
                    sent["done"] = True
                    started.set()
                    await release.wait()
                    return {"type": "http.request", "body": body_bytes, "more_body": False}
                return {"type": "http.request", "body": b"", "more_body": False}

            async def _send(msg: dict[str, Any]) -> None:
                return None

            task = asyncio.create_task(app(scope, _receive, _send))
            await asyncio.wait_for(started.wait(), timeout=2.0)
            sig = coord.activities[prof.profile_id]
            assert sig.active_uploads == 1
            await coord._sync_background_rendering(prof.profile_id)  # noqa: SLF001
            assert (handle_id, True) not in backend.background_calls

            release.set()
            await asyncio.wait_for(task, timeout=3.0)
            assert sig.active_uploads == 0
            await coord._sync_background_rendering(prof.profile_id)  # noqa: SLF001
            assert backend.background_calls.count((handle_id, True)) == 1
        finally:
            app.hub.store.close()

    asyncio.run(_run())


def test_malformed_utf8_upload_releases_counter(tmp_path: Path) -> None:
    from cbrowser.next_core.asgi_app import create_asgi_app

    backend = _RecordingBackend()

    async def _run() -> None:
        app = create_asgi_app(
            data_root=tmp_path / "badutf",
            admin_credential="badutf-secret",
            allowed_origin="http://127.0.0.1:56661",
            sandbox_backend=backend,  # type: ignore[arg-type]
        )
        try:
            fdir = tmp_path / "badutf" / "fonts"
            fdir.mkdir(parents=True, exist_ok=True)
            (fdir / "font.ttf").write_bytes(b"FONT" * 16)
            sealed = app.hub.vault.import_and_seal_directory(
                asset_kind="font_set", source_dir=fdir, platform="macos"
            )
            prof = app.hub.store.create_profile(
                name="BadUtf8",
                fingerprint_platform="macos",
                font_set_id=sealed.asset_id,
            )
            coord = app.hub.coordinator
            await coord.start_profile(prof.profile_id)
            _code, auth = await app.hub.handle_request(
                "POST", "/api/v1/auth/login", body={"password": "badutf-secret"}
            )
            sess, csrf = auth["session_token"], auth["csrf_token"]
            body_bytes = b"\xff\xfe{}"
            scope = {
                "type": "http",
                "method": "POST",
                "path": f"/api/v1/profiles/{prof.profile_id}/artifacts",
                "query_string": b"",
                "headers": [
                    (b"host", b"127.0.0.1:56661"),
                    (b"cookie", f"cbrowser_session={sess}".encode("latin1")),
                    (b"origin", b"http://127.0.0.1:56661"),
                    (b"x-csrf-token", csrf.encode("latin1")),
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body_bytes)).encode()),
                ],
            }
            sent = {"done": False}

            async def _receive() -> dict[str, Any]:
                if not sent["done"]:
                    sent["done"] = True
                    return {"type": "http.request", "body": body_bytes, "more_body": False}
                return {"type": "http.request", "body": b"", "more_body": False}

            status_holder = {"status": 0}

            async def _send(msg: dict[str, Any]) -> None:
                if msg["type"] == "http.response.start":
                    status_holder["status"] = msg["status"]

            await app(scope, _receive, _send)
            assert status_holder["status"] == 400
            assert coord.activities[prof.profile_id].active_uploads == 0
        finally:
            app.hub.store.close()

    asyncio.run(_run())


def test_guest_capture_demand_restore_failure_refused(tmp_path: Path) -> None:
    async def _run() -> None:
        daemon, reader, backend, handle, srv_task = await _guest_harness(tmp_path)
        try:
            await backend.set_background_rendering("prf_t0391", handle, True)  # type: ignore[attr-defined]
            assert reader.occluded is True
            reader.fail_occlusion = True
            reader.ops.clear()

            resp = await backend._send_cmd(  # noqa: SLF001
                handle, {"action": "capture_demand", "enabled": True}
            )
            assert resp is not None and resp.get("ok") is False
            assert reader.ops == [("restore", 4242)]
            assert daemon._capture_enabled is False
            assert reader.occluded is True
        finally:
            await _teardown(daemon, handle, srv_task)

    asyncio.run(_run())


def test_backend_demand_translation_failure_returns_false(tmp_path: Path) -> None:
    """Docker backend must translate guest ok=False to False (t0394)."""

    async def _run() -> None:
        daemon, reader, backend, handle, srv_task = await _guest_harness(tmp_path)
        try:
            # Success path through the real wrapper returns True.
            assert await backend.set_capture_demand("prf_t0391", handle, True) is True
            assert await backend.request_keyframe("prf_t0391", handle) is True
            await backend.set_capture_demand("prf_t0391", handle, False)

            await backend.set_background_rendering("prf_t0391", handle, True)  # type: ignore[attr-defined]
            assert reader.occluded is True
            reader.fail_occlusion = True
            generation_before = daemon._baseline_generation

            assert await backend.set_capture_demand("prf_t0391", handle, True) is False
            assert daemon._capture_enabled is False
            assert await backend.request_keyframe("prf_t0391", handle) is False
            # Failed keyframe must not reset the baseline generation.
            assert daemon._baseline_generation == generation_before
        finally:
            await _teardown(daemon, handle, srv_task)

    asyncio.run(_run())


def test_coordinator_capture_demand_refusal_not_registered(tmp_path: Path) -> None:
    store, coord, backend = _coordinator(tmp_path / "refused")

    async def _run() -> None:
        prof = store.create_profile(name="Refused", fingerprint_platform="macos")
        pid = prof.profile_id
        await coord.start_profile(pid)
        handle_id = id(backend.handles[-1])
        backend.demand_result = False

        await coord.set_viewer_count(pid, 1)
        assert backend.demand_calls.count((handle_id, True)) == 1
        assert coord._capture_demand_handles.get(pid) is None  # noqa: SLF001

        backend.demand_result = True  # retry registers on next viewer push
        await coord.set_viewer_count(pid, 1)
        assert coord._capture_demand_handles.get(pid) is coord.active_handles[pid]

    try:
        asyncio.run(_run())
    finally:
        store.close()
