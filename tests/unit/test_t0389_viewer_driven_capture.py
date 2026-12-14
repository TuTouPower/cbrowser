"""t0389 viewer-driven screen capture lifecycle.

Guest daemon must not continuously read/diff/encode the screen while nobody
is watching (core control connection alone is not watching demand), must
resume on explicit capture demand with a full first frame, must stop after
the core reclaim signal, and must serve preview as a fresh one-shot read
without starting continuous capture. The coordinator owns the 30s grace
(缩短注入测试） between last-viewer detach and the reclaim signal.
"""

from __future__ import annotations

import asyncio
import json
import socket
import zlib
from contextlib import suppress
from pathlib import Path
from typing import Any

from cbrowser.next_core.asgi_app import create_asgi_app
from cbrowser.next_core.docker_backend import DockerSandboxBackend, DockerSandboxHandle
from cbrowser.next_core.guest_daemon import (
    GuestSandboxDaemon,
    encode_rgba_to_png,
    read_uds_frame,
)
from cbrowser.next_core.sandbox_zygote import ZygoteSandboxCoordinator
from cbrowser.next_core.state_store import AuthoritativeStateStore
from cbrowser.next_core.storage_cow import CowSnapshotStore, SealedAssetVault
from cbrowser.next_core.surface_stream import decode_surface_packet


class _CountingReader:
    """Framebuffer stub counting reads; solid color settable mid-test."""

    def __init__(self, width: int, height: int, color: bytes = b"\x10\x20\x30\xff") -> None:
        self.width = width
        self.height = height
        self.color = color
        self.reads = 0

    def set_color(self, color: bytes) -> None:
        self.color = color

    def capture_rgba(self) -> bytes:
        self.reads += 1
        return self.color * (self.width * self.height)

    def close(self) -> None:
        pass


async def _guest_harness(tmp: Path, width: int = 64, height: int = 64):
    daemon = GuestSandboxDaemon(width=width, height=height, control_sock=None)
    reader = _CountingReader(width, height)
    daemon.reader = reader  # type: ignore[assignment]
    srv_sock, cli_sock = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    srv_reader, srv_writer = await asyncio.open_unix_connection(sock=srv_sock)
    cli_reader, cli_writer = await asyncio.open_unix_connection(sock=cli_sock)
    srv_task = asyncio.create_task(daemon._handle_client(srv_reader, srv_writer))
    cap_task = asyncio.create_task(daemon._capture_loop())
    # Read the hello before the backend pump starts reading the same stream
    # (concurrent readers on one StreamReader would corrupt frame framing).
    hello = await asyncio.wait_for(read_uds_frame(cli_reader), timeout=2.0)
    assert hello is not None
    backend = DockerSandboxBackend(zygote_image="cbrowser-zygote:2.0.0")
    handle = DockerSandboxHandle(
        profile_id="prf_t0389",
        container_name="cb-t0389",
        container_id="cid",
        sock_path=tmp / "guest.sock",
        spec_dir=tmp,
        reader=cli_reader,
        writer=cli_writer,
    )
    handle.pump_task = asyncio.create_task(backend._pump_uds(handle))
    return daemon, reader, backend, handle, srv_task, cap_task


async def _guest_teardown(daemon, handle, srv_task, cap_task) -> None:
    daemon._stop_event.set()
    cap_task.cancel()
    if handle.pump_task is not None:
        handle.pump_task.cancel()
    with suppress(asyncio.CancelledError):
        await cap_task
    if handle.writer is not None:
        handle.writer.close()
    srv_task.cancel()
    with suppress(asyncio.CancelledError):
        await srv_task


async def _drain_frames(frame_q: asyncio.Queue[bytes], settle: float = 0.15) -> None:
    while True:
        try:
            await asyncio.wait_for(frame_q.get(), timeout=settle)
        except TimeoutError:
            return


def test_guest_no_capture_without_demand_then_demand_starts_and_stops(tmp_path: Path) -> None:
    async def _run() -> None:
        daemon, reader, backend, handle, srv_task, cap_task = await _guest_harness(tmp_path)
        frame_q = backend.subscribe_frames("prf_t0389")
        try:
            # Core control connection exists but no watching demand: zero reads.
            await asyncio.sleep(0.3)
            assert reader.reads == 0
            assert frame_q.empty()

            await backend.set_capture_demand("prf_t0389", handle, True)
            frame = await asyncio.wait_for(frame_q.get(), timeout=2.0)
            assert frame.startswith(b"CBSF")
            assert reader.reads > 0

            await backend.set_capture_demand("prf_t0389", handle, False)
            await asyncio.sleep(0.2)  # settle in-flight capture
            settled = reader.reads
            await asyncio.sleep(0.3)
            assert reader.reads == settled
        finally:
            backend.unsubscribe_frames("prf_t0389", frame_q)
            await _guest_teardown(daemon, handle, srv_task, cap_task)

    asyncio.run(_run())


def test_guest_preview_is_fresh_one_shot_and_does_not_start_loop(tmp_path: Path) -> None:
    async def _run() -> None:
        daemon, reader, backend, handle, srv_task, cap_task = await _guest_harness(tmp_path)
        try:
            await asyncio.sleep(0.15)
            assert reader.reads == 0

            png_red = await backend.capture_preview("prf_t0389", handle)
            assert png_red == encode_rgba_to_png(reader.color * (64 * 64), 64, 64)
            assert reader.reads == 1

            # Page changes while capture is off; preview must reflect current screen.
            reader.set_color(b"\xaa\xbb\xcc\xff")
            png_blue = await backend.capture_preview("prf_t0389", handle)
            assert png_blue == encode_rgba_to_png(reader.color * (64 * 64), 64, 64)
            assert png_blue != png_red
            assert reader.reads == 2

            await asyncio.sleep(0.3)
            assert reader.reads == 2  # preview did not start continuous capture
        finally:
            await _guest_teardown(daemon, handle, srv_task, cap_task)

    asyncio.run(_run())


def test_guest_keyframe_after_off_period_emits_full_frame(tmp_path: Path) -> None:
    async def _run() -> None:
        daemon, reader, backend, handle, srv_task, cap_task = await _guest_harness(tmp_path)
        frame_q = backend.subscribe_frames("prf_t0389")
        try:
            await backend.set_capture_demand("prf_t0389", handle, True)
            await asyncio.wait_for(frame_q.get(), timeout=2.0)
            await backend.set_capture_demand("prf_t0389", handle, False)
            await asyncio.sleep(0.2)
            await _drain_frames(frame_q)

            # Static new screen while off; a new viewer must still get a
            # complete, independently restorable first frame.
            reader.set_color(b"\x01\x02\x03\xff")
            await backend.request_keyframe("prf_t0389", handle)
            frame = await asyncio.wait_for(frame_q.get(), timeout=2.0)
            pkt = decode_surface_packet(frame)
            covered = sum(w * h for _x, _y, w, h, _d in pkt.tiles)
            assert covered == 64 * 64
            # Pixel-level: reconstructing the tiles yields the new screen,
            # not merely full-frame geometry.
            screen = bytearray(64 * 64 * 4)
            for x, y, w, h, payload in pkt.tiles:
                raw = zlib.decompress(payload)
                for row in range(h):
                    dst = ((y + row) * 64 + x) * 4
                    screen[dst : dst + w * 4] = raw[row * w * 4 : (row + 1) * w * 4]
            center = (32 * 64 + 32) * 4
            assert bytes(screen[center : center + 4]) == b"\x01\x02\x03\xff"
        finally:
            backend.unsubscribe_frames("prf_t0389", frame_q)
            await _guest_teardown(daemon, handle, srv_task, cap_task)

    asyncio.run(_run())


class _RecordingBackend:
    is_container_backend = True

    def __init__(self) -> None:
        self.handles: list[object] = []
        self.demand_calls: list[tuple[int, bool]] = []
        self.keyframe_calls: list[int] = []
        self._frame_queues: dict[str, set[asyncio.Queue[bytes]]] = {}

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

    async def set_capture_demand(self, profile_id: str, handle: Any, active: bool) -> None:
        del profile_id
        self.demand_calls.append((id(handle), bool(active)))

    async def request_keyframe(self, profile_id: str, handle: Any) -> None:
        del profile_id
        self.keyframe_calls.append(id(handle))

    def subscribe_frames(self, profile_id: str) -> asyncio.Queue[bytes]:
        q: asyncio.Queue[bytes] = asyncio.Queue()
        self._frame_queues.setdefault(profile_id, set()).add(q)
        return q

    def unsubscribe_frames(self, profile_id: str, queue: asyncio.Queue[bytes]) -> None:
        subs = self._frame_queues.get(profile_id)
        if subs is not None:
            subs.discard(queue)


class _FlakyDemandBackend(_RecordingBackend):
    """Fails the first `fail_false_times` stop signals with an exception."""

    def __init__(self, fail_false_times: int) -> None:
        super().__init__()
        self.fail_false_times = fail_false_times
        self.false_attempts = 0

    async def set_capture_demand(self, profile_id: str, handle: Any, active: bool) -> None:
        if not active:
            self.false_attempts += 1
            if self.false_attempts <= self.fail_false_times:
                raise RuntimeError("control channel timeout (simulated)")
        await super().set_capture_demand(profile_id, handle, active)


def _coordinator(tmp_path: Path, grace: float = 0.06, backend: _RecordingBackend | None = None):
    store = AuthoritativeStateStore(tmp_path / "state")
    snapshots = CowSnapshotStore(tmp_path / "storage", min_free_headroom_bytes=1024)
    vault = SealedAssetVault(tmp_path / "vault")
    backend = backend or _RecordingBackend()
    coord = ZygoteSandboxCoordinator(
        store,
        snapshots,
        vault,
        backend=backend,  # type: ignore[arg-type]
        container_mode=False,
        capture_reclaim_grace_sec=grace,
        capture_reclaim_retry_sec=0.02,
    )
    return store, coord, backend


def test_coordinator_grace_reconnect_cancels_and_expiry_stops_once(tmp_path: Path) -> None:
    store, coord, backend = _coordinator(tmp_path)

    async def _run() -> None:
        prof = store.create_profile(name="Grace", fingerprint_platform="macos")
        pid = prof.profile_id
        await coord.start_profile(pid)
        handle_id = id(backend.handles[-1])
        # Resident start / automation-only: no demand was ever turned on.
        assert backend.demand_calls == []

        await coord.set_viewer_count(pid, 1)
        assert coord.activities[pid].viewer_count == 1
        assert (handle_id, True) in backend.demand_calls

        await coord.set_viewer_count(pid, 0)
        await asyncio.sleep(0.02)  # inside grace
        assert (handle_id, False) not in backend.demand_calls

        await coord.set_viewer_count(pid, 1)  # reconnect inside grace cancels reclaim
        await asyncio.sleep(0.25)
        assert (handle_id, False) not in backend.demand_calls

        await coord.set_viewer_count(pid, 0)
        await asyncio.sleep(0.3)
        assert backend.demand_calls.count((handle_id, False)) == 1

    try:
        asyncio.run(_run())
    finally:
        store.close()


def test_coordinator_multi_viewer_no_reclaim_and_new_instance_immune(tmp_path: Path) -> None:
    store, coord, backend = _coordinator(tmp_path / "multi")

    async def _run() -> None:
        prof = store.create_profile(name="Multi", fingerprint_platform="macos")
        pid = prof.profile_id
        spec1 = await coord.start_profile(pid)
        h1 = id(backend.handles[-1])

        await coord.set_viewer_count(pid, 2)
        await coord.set_viewer_count(pid, 1)  # one viewer remains
        await asyncio.sleep(0.25)
        assert (h1, False) not in backend.demand_calls

        # Schedule reclaim, then replace the instance before it fires:
        # the expired callback must not touch the new instance.
        await coord.set_viewer_count(pid, 0)
        await coord.stop_profile(pid, for_idle_sleep=False)
        spec2 = await coord.start_profile(pid)
        h2 = id(backend.handles[-1])
        assert h2 != h1
        assert spec2.runtime_instance_id != spec1.runtime_instance_id
        await coord.set_viewer_count(pid, 1)
        await asyncio.sleep(0.25)
        assert (h2, False) not in backend.demand_calls
        assert backend.demand_calls.count((h1, False)) == 0

    try:
        asyncio.run(_run())
    finally:
        store.close()


def test_coordinator_disable_idle_sleep_instance_survives_viewer_loss(tmp_path: Path) -> None:
    store, coord, backend = _coordinator(tmp_path / "resident")
    store.update_settings(idle_sleep_enabled=True, idle_sleep_minutes=1)

    async def _run() -> None:
        prof = store.create_profile(
            name="Resident", fingerprint_platform="macos", disable_idle_sleep=True
        )
        pid = prof.profile_id
        spec = await coord.start_profile(pid)
        await coord.set_viewer_count(pid, 1)
        await coord.set_viewer_count(pid, 0)

        await coord.evaluate_idle_sleep(1000.0)
        slept = await coord.evaluate_idle_sleep(1000.0 + 3600.0)
        assert slept == []
        assert coord.active_sandboxes[pid].runtime_instance_id == spec.runtime_instance_id
        assert store.profiles[pid].runtime.runtime_instance_id == spec.runtime_instance_id

    try:
        asyncio.run(_run())
    finally:
        store.close()


def test_surface_ws_attach_enables_and_detach_reclaims_capture(tmp_path: Path) -> None:
    backend = _RecordingBackend()

    async def _run() -> None:
        app = create_asgi_app(
            data_root=tmp_path,
            admin_credential="ws-capture-secret",
            allowed_origin="https://127.0.0.1:56661",
            sandbox_backend=backend,  # type: ignore[arg-type]
        )
        app.hub.coordinator._capture_reclaim_grace_sec = 0.06
        try:
            fdir = tmp_path / "fonts"
            fdir.mkdir(parents=True, exist_ok=True)
            (fdir / "font.ttf").write_bytes(b"FONT" * 16)
            sealed = app.hub.vault.import_and_seal_directory(
                asset_kind="font_set", source_dir=fdir, platform="macos"
            )
            prof = app.hub.store.create_profile(
                name="WS-Capture",
                fingerprint_platform="macos",
                font_set_id=sealed.asset_id,
                screen_width=64,
                screen_height=64,
            )
            _code, auth = await app.hub.handle_request(
                "POST", "/api/v1/auth/login", body={"password": "ws-capture-secret"}
            )
            sess = auth["session_token"]

            sent: list[dict[str, Any]] = []
            in_q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

            async def receive() -> dict[str, Any]:
                return await in_q.get()

            async def send(msg: dict[str, Any]) -> None:
                sent.append(msg)

            await in_q.put({"type": "websocket.connect"})
            scope = {
                "type": "websocket",
                "path": f"/stream/{prof.profile_id}/surface",
                "headers": [
                    (b"cookie", f"cbrowser_session={sess}".encode("latin1")),
                    (b"origin", b"https://127.0.0.1:56661"),
                ],
            }
            ws_task = asyncio.create_task(app(scope, receive, send))
            # Wait until surface_info was sent (viewer attached).
            for _ in range(100):
                if any(m.get("text") and "surface_info" in m["text"] for m in sent):
                    break
                await asyncio.sleep(0.02)
            assert any(
                json.loads(m["text"]).get("type") == "surface_info"
                for m in sent
                if m.get("text")
            )
            handle_id = id(backend.handles[-1])
            assert (handle_id, True) in backend.demand_calls

            await in_q.put({"type": "websocket.disconnect", "code": 1000})
            await asyncio.sleep(0.3)  # grace inside create_asgi_app loop below
            await asyncio.wait_for(ws_task, timeout=2.0)
            assert backend.demand_calls.count((handle_id, False)) == 1
        finally:
            app.hub.store.close()

    asyncio.run(_run())


def test_guest_preview_while_capturing_returns_fresh_png_and_frames_continue(tmp_path: Path) -> None:
    async def _run() -> None:
        daemon, reader, backend, handle, srv_task, cap_task = await _guest_harness(tmp_path)
        frame_q = backend.subscribe_frames("prf_t0389")
        try:
            await backend.set_capture_demand("prf_t0389", handle, True)
            await asyncio.wait_for(frame_q.get(), timeout=2.0)
            reader.set_color(b"\x0a\x0b\x0c\xff")
            # NOTE: the stub reader bypasses X11FramebufferReader's read
            # lock; that lock's regression evidence is the real-container
            # concurrent-preview run (supp2), this case covers the guest
            # preview protocol path while capturing.
            png = await backend.capture_preview("prf_t0389", handle)
            assert png == encode_rgba_to_png(reader.color * (64 * 64), 64, 64)
            # Capture loop still delivers after the concurrent preview:
            # empty queued frames first so the next frame proves liveness.
            while not frame_q.empty():
                frame_q.get_nowait()
            frame = await asyncio.wait_for(frame_q.get(), timeout=2.0)
            assert frame.startswith(b"CBSF")
        finally:
            backend.unsubscribe_frames("prf_t0389", frame_q)
            await _guest_teardown(daemon, handle, srv_task, cap_task)

    asyncio.run(_run())


def test_coordinator_reclaim_retries_then_delivers_and_exhaustion_keeps_state(tmp_path: Path) -> None:
    backend = _FlakyDemandBackend(fail_false_times=2)
    store, coord, coord_backend = _coordinator(tmp_path / "retry", backend=backend)
    assert coord_backend is backend

    async def _run() -> None:
        prof = store.create_profile(name="Retry", fingerprint_platform="macos")
        pid = prof.profile_id
        await coord.start_profile(pid)
        handle_id = id(backend.handles[-1])
        await coord.set_viewer_count(pid, 1)
        await coord.set_viewer_count(pid, 0)
        await asyncio.sleep(0.4)
        assert backend.false_attempts == 3  # 2 failures + 1 success
        assert backend.demand_calls.count((handle_id, False)) == 1
        assert coord._capture_demand_handles.get(pid) is None

        # Permanent failure: bounded attempts, demand state stays "on".
        backend.fail_false_times = 10**9
        backend.false_attempts = 0
        await coord.set_viewer_count(pid, 1)
        await coord.set_viewer_count(pid, 0)
        await asyncio.sleep(0.4)
        assert backend.false_attempts == coord._capture_reclaim_max_attempts
        assert coord._capture_demand_handles.get(pid) is coord.active_handles[pid]

    try:
        asyncio.run(_run())
    finally:
        store.close()


def test_coordinator_reclaim_isolated_per_profile(tmp_path: Path) -> None:
    store, coord, backend = _coordinator(tmp_path / "dual")

    async def _run() -> None:
        p1 = store.create_profile(name="Dual-A", fingerprint_platform="macos")
        p2 = store.create_profile(name="Dual-B", fingerprint_platform="windows")
        await coord.start_profile(p1.profile_id)
        h1 = id(backend.handles[-1])
        await coord.start_profile(p2.profile_id)
        h2 = id(backend.handles[-1])
        await coord.set_viewer_count(p1.profile_id, 1)
        await coord.set_viewer_count(p2.profile_id, 1)

        await coord.set_viewer_count(p1.profile_id, 0)
        await asyncio.sleep(0.3)
        assert backend.demand_calls.count((h1, False)) == 1
        assert (h2, False) not in backend.demand_calls
        assert coord.activities[p2.profile_id].viewer_count == 1

    try:
        asyncio.run(_run())
    finally:
        store.close()


def _make_ws_harness(tmp_path: Path, backend: _RecordingBackend):
    """create_asgi_app + profile + login session for surface WS tests."""

    async def _setup():
        app = create_asgi_app(
            data_root=tmp_path,
            admin_credential="ws-exc-secret",
            allowed_origin="https://127.0.0.1:56661",
            sandbox_backend=backend,  # type: ignore[arg-type]
        )
        app.hub.coordinator._capture_reclaim_grace_sec = 0.06
        app.hub.coordinator._capture_reclaim_retry_sec = 0.02
        fdir = tmp_path / "fonts"
        fdir.mkdir(parents=True, exist_ok=True)
        (fdir / "font.ttf").write_bytes(b"FONT" * 16)
        sealed = app.hub.vault.import_and_seal_directory(
            asset_kind="font_set", source_dir=fdir, platform="macos"
        )
        prof = app.hub.store.create_profile(
            name="WS-Exc",
            fingerprint_platform="macos",
            font_set_id=sealed.asset_id,
            screen_width=64,
            screen_height=64,
        )
        _code, auth = await app.hub.handle_request(
            "POST", "/api/v1/auth/login", body={"password": "ws-exc-secret"}
        )
        return app, prof, auth["session_token"]

    return _setup


def _ws_scope(profile_id: str, sess: str, origin: str = "https://127.0.0.1:56661") -> dict[str, Any]:
    return {
        "type": "websocket",
        "path": f"/stream/{profile_id}/surface",
        "headers": [
            (b"cookie", f"cbrowser_session={sess}".encode("latin1")),
            (b"origin", origin.encode("latin1")),
        ],
    }


async def _wait_surface_info(sent: list[dict[str, Any]]) -> None:
    for _ in range(100):
        if any(m.get("text") and "surface_info" in m["text"] for m in sent):
            return
        await asyncio.sleep(0.02)
    raise AssertionError("surface_info never sent")


def test_surface_ws_receive_exception_still_reclaims_once(tmp_path: Path) -> None:
    backend = _RecordingBackend()

    async def _run() -> None:
        app, prof, sess = await _make_ws_harness(tmp_path, backend)()
        try:
            sent: list[dict[str, Any]] = []
            in_q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
            state = {"explode": False}

            async def receive() -> dict[str, Any]:
                while True:
                    if state["explode"]:
                        raise RuntimeError("connection dropped mid-stream")
                    try:
                        return await asyncio.wait_for(in_q.get(), timeout=0.05)
                    except TimeoutError:
                        continue

            async def send(msg: dict[str, Any]) -> None:
                sent.append(msg)

            await in_q.put({"type": "websocket.connect"})
            ws_task = asyncio.create_task(app(_ws_scope(prof.profile_id, sess), receive, send))
            await _wait_surface_info(sent)
            handle_id = id(backend.handles[-1])
            assert backend.demand_calls.count((handle_id, True)) == 1

            state["explode"] = True
            with suppress(RuntimeError):
                await asyncio.wait_for(ws_task, timeout=2.0)
            await asyncio.sleep(0.3)
            assert backend.demand_calls.count((handle_id, False)) == 1
            assert app.hub.coordinator.activities[prof.profile_id].viewer_count == 0
        finally:
            app.hub.store.close()

    asyncio.run(_run())


def test_surface_ws_handshake_send_failure_detaches_viewer(tmp_path: Path) -> None:
    backend = _RecordingBackend()

    async def _run() -> None:
        app, prof, sess = await _make_ws_harness(tmp_path, backend)()
        try:
            sent: list[dict[str, Any]] = []

            async def receive() -> dict[str, Any]:
                return {"type": "websocket.connect"}

            async def send(msg: dict[str, Any]) -> None:
                sent.append(msg)
                if msg.get("text") and "surface_info" in msg["text"]:
                    raise RuntimeError("client vanished during handshake")

            with suppress(RuntimeError):
                await asyncio.wait_for(
                    app(_ws_scope(prof.profile_id, sess), receive, send), timeout=2.0
                )
            handle_id = id(backend.handles[-1])
            await asyncio.sleep(0.3)
            assert backend.demand_calls.count((handle_id, True)) == 1
            assert backend.demand_calls.count((handle_id, False)) == 1
            assert app.hub.coordinator.activities[prof.profile_id].viewer_count == 0
        finally:
            app.hub.store.close()

    asyncio.run(_run())


def test_surface_ws_duplicate_disconnect_reclaims_once(tmp_path: Path) -> None:
    backend = _RecordingBackend()

    async def _run() -> None:
        app, prof, sess = await _make_ws_harness(tmp_path, backend)()
        try:
            sent: list[dict[str, Any]] = []
            in_q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

            async def receive() -> dict[str, Any]:
                return await in_q.get()

            async def send(msg: dict[str, Any]) -> None:
                sent.append(msg)

            await in_q.put({"type": "websocket.connect"})
            ws_task = asyncio.create_task(app(_ws_scope(prof.profile_id, sess), receive, send))
            await _wait_surface_info(sent)
            handle_id = id(backend.handles[-1])

            await in_q.put({"type": "websocket.disconnect", "code": 1000})
            await in_q.put({"type": "websocket.disconnect", "code": 1000})
            await asyncio.wait_for(ws_task, timeout=2.0)
            await asyncio.sleep(0.3)
            assert backend.demand_calls.count((handle_id, False)) == 1
        finally:
            app.hub.store.close()

    asyncio.run(_run())


def test_surface_ws_bad_origin_never_starts_or_demands(tmp_path: Path) -> None:
    backend = _RecordingBackend()

    async def _run() -> None:
        app, prof, sess = await _make_ws_harness(tmp_path, backend)()
        try:
            sent: list[dict[str, Any]] = []

            async def receive() -> dict[str, Any]:
                return {"type": "websocket.connect"}

            async def send(msg: dict[str, Any]) -> None:
                sent.append(msg)

            await app(
                _ws_scope(prof.profile_id, sess, origin="https://evil.example"),
                receive,
                send,
            )
            assert any(m.get("type") == "websocket.close" for m in sent)
            assert backend.handles == []
            assert backend.demand_calls == []
        finally:
            app.hub.store.close()

    asyncio.run(_run())


def test_surface_ws_pump_send_exception_still_detaches_and_reclaims(tmp_path: Path) -> None:
    backend = _RecordingBackend()

    async def _run() -> None:
        app, prof, sess = await _make_ws_harness(tmp_path, backend)()
        try:
            sent: list[dict[str, Any]] = []
            in_q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

            async def receive() -> dict[str, Any]:
                return await in_q.get()

            async def send(msg: dict[str, Any]) -> None:
                sent.append(msg)
                if msg.get("bytes") is not None:
                    raise RuntimeError("client vanished mid-stream")

            await in_q.put({"type": "websocket.connect"})
            ws_task = asyncio.create_task(app(_ws_scope(prof.profile_id, sess), receive, send))
            await _wait_surface_info(sent)
            handle_id = id(backend.handles[-1])
            assert backend.demand_calls.count((handle_id, True)) == 1

            # Push a frame into the backend queue so the frame pump's send
            # dies with RuntimeError before the disconnect cleanup runs.
            frame_queues = backend._frame_queues[prof.profile_id]  # noqa: SLF001 - test boundary
            frame_q = next(iter(frame_queues))
            await frame_q.put(b"CBSF-synthetic")
            await asyncio.sleep(0.2)  # let the pump die on send

            await in_q.put({"type": "websocket.disconnect", "code": 1000})
            await asyncio.wait_for(ws_task, timeout=2.0)
            assert app.hub.coordinator.activities[prof.profile_id].viewer_count == 0
            await asyncio.sleep(0.3)
            assert backend.demand_calls.count((handle_id, False)) == 1
        finally:
            app.hub.store.close()

    asyncio.run(_run())
