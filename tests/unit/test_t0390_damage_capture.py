"""t0390 damage-driven region capture.

While a viewer is watching, a static screen must cause zero pixel reads;
a small change must read only the tile-aligned region it intersects and
reconstruct pixel-identically; damage arriving during a read must be
picked up by the next tick; without the DAMAGE extension the legacy
full-read diff path remains correct.
"""

from __future__ import annotations

import zlib

from cbrowser.next_core.guest_daemon import GuestSandboxDaemon
from cbrowser.next_core.surface_stream import decode_surface_packet

W = H = 512
DARK = b"\x10\x10\x10\xff"


class _FakeDamageReader:
    """Framebuffer + DAMAGE stub: rect queue, counted full/region reads."""

    damage_available = True

    def __init__(self, width: int = W, height: int = H) -> None:
        self.width = width
        self.height = height
        self.frame = bytearray(DARK * (width * height))
        self._damage: list[tuple[int, int, int, int]] = []
        self.full_reads = 0
        self.region_reads: list[tuple[int, int, int, int]] = []
        self.region_bytes = 0
        self.subtract_calls = 0
        self.on_region_read = None  # optional hook(x, y, w, h)
        self.on_capture = None  # optional hook() fired mid full-read

    def paint(self, x: int, y: int, w: int, h: int, color: bytes) -> None:
        for row in range(y, y + h):
            off = (row * self.width + x) * 4
            self.frame[off : off + w * 4] = color * w
        self._damage.append((x, y, w, h))

    def poll_damage_rects(self, timeout_sec: float = 0.0):
        if not self.damage_available:
            return None
        rects, self._damage = self._damage, []
        return rects

    def subtract_damage(self) -> None:
        self.subtract_calls += 1

    def capture_rgba(self) -> bytes:
        self.full_reads += 1
        if self.on_capture is not None:
            self.on_capture()
        return bytes(self.frame)

    def capture_rgba_region(self, x: int, y: int, w: int, h: int) -> bytes:
        self.region_reads.append((x, y, w, h))
        self.region_bytes += w * h * 4
        out = bytearray(w * h * 4)
        for row in range(h):
            src = ((y + row) * self.width + x) * 4
            out[row * w * 4 : (row + 1) * w * 4] = self.frame[src : src + w * 4]
        if self.on_region_read is not None:
            self.on_region_read(x, y, w, h)
        return bytes(out)

    def close(self) -> None:
        pass


def _daemon(reader: _FakeDamageReader) -> GuestSandboxDaemon:
    daemon = GuestSandboxDaemon(width=W, height=H, control_sock=None)
    daemon.reader = reader  # type: ignore[assignment]
    daemon.set_capture_demand(True)
    return daemon


def _apply(screen: bytearray, packet_bytes: bytes) -> None:
    pkt = decode_surface_packet(packet_bytes)
    for x, y, w, h, payload in pkt.tiles:
        raw = zlib.decompress(payload)
        for row in range(h):
            dst = ((y + row) * W + x) * 4
            screen[dst : dst + w * 4] = raw[row * w * 4 : (row + 1) * w * 4]


def _baseline(reader: _FakeDamageReader, daemon: GuestSandboxDaemon) -> bytearray:
    """First tick after enable is a full keyframe establishing baseline."""
    screen = bytearray(W * H * 4)
    pkt = daemon._capture_tick()  # noqa: SLF001 - production step under test
    assert pkt is not None
    _apply(screen, pkt)
    assert bytes(screen) == bytes(reader.frame)
    return screen


def test_static_screen_zero_reads() -> None:
    reader = _FakeDamageReader()
    daemon = _daemon(reader)
    _baseline(reader, daemon)
    full0, region0 = reader.full_reads, reader.region_bytes

    subs0 = reader.subtract_calls
    for _ in range(5):
        assert daemon._capture_tick() is None  # noqa: SLF001

    assert reader.full_reads == full0
    assert reader.region_bytes == region0
    assert reader.subtract_calls == subs0
    # Damage path pacing: poll bounds cadence when DAMAGE is live.
    assert daemon._capture_loop_pacing_sleep() == 0.0  # noqa: SLF001


def test_small_change_reads_only_intersecting_tiles_and_pixels_match() -> None:
    reader = _FakeDamageReader()
    daemon = _daemon(reader)
    screen = _baseline(reader, daemon)
    reader.region_reads.clear()
    reader.region_bytes = 0

    # 64x64 at (130,130) crosses into tile (128,128) only (tile size 128).
    subs0 = reader.subtract_calls
    reader.paint(130, 130, 64, 64, b"\xff\x00\x00\xff")
    pkt = daemon._capture_tick()  # noqa: SLF001
    assert pkt is not None
    _apply(screen, pkt)
    assert bytes(screen) == bytes(reader.frame)
    assert reader.region_reads == [(128, 128, 128, 128)]
    assert reader.region_bytes == 128 * 128 * 4
    assert reader.subtract_calls == subs0 + 1  # subtract-before-read, once per non-empty tick


def test_edge_and_multi_rect_changes_match_reference() -> None:
    reader = _FakeDamageReader()
    daemon = _daemon(reader)
    screen = _baseline(reader, daemon)

    reader.paint(480, 470, 32, 42, b"\x00\xff\x00\xff")  # right/bottom edge, clipped paint area inside
    reader.paint(0, 256, 20, 20, b"\x00\x00\xff\xff")  # left edge
    reader.paint(300, 10, 45, 45, b"\xff\xff\x00\xff")  # top area, spans tiles x=256..383
    pkt = daemon._capture_tick()  # noqa: SLF001
    assert pkt is not None
    _apply(screen, pkt)
    assert bytes(screen) == bytes(reader.frame)
    # Scattered rects read back as separate tile runs, not one bbox.
    assert reader.region_reads == [
        (256, 0, 128, 128),
        (0, 256, 128, 128),
        (384, 384, 128, 128),
    ]

    # After painted state settles, static again: zero reads.
    reader.region_reads.clear()
    assert daemon._capture_tick() is None  # noqa: SLF001
    assert reader.region_reads == []


def test_redirty_during_read_is_picked_up_next_tick() -> None:
    reader = _FakeDamageReader()
    daemon = _daemon(reader)
    screen = _baseline(reader, daemon)

    reader.paint(64, 64, 32, 32, b"\xff\x00\x00\xff")

    def _redirty(x: int, y: int, w: int, h: int) -> None:
        reader.on_region_read = None
        reader.paint(200, 200, 40, 40, b"\x00\xff\x00\xff")

    reader.on_region_read = _redirty
    pkt1 = daemon._capture_tick()  # noqa: SLF001
    assert pkt1 is not None
    _apply(screen, pkt1)

    pkt2 = daemon._capture_tick()  # noqa: SLF001
    assert pkt2 is not None
    _apply(screen, pkt2)
    assert bytes(screen) == bytes(reader.frame)

    assert daemon._capture_tick() is None  # noqa: SLF001


def test_keyframe_after_off_period_full_frame() -> None:
    reader = _FakeDamageReader()
    daemon = _daemon(reader)
    screen = _baseline(reader, daemon)

    daemon.set_capture_demand(False)
    reader.paint(10, 10, 500, 500, b"\x20\x30\x40\xff")
    daemon.set_capture_demand(True)  # off->on resets baseline

    pkt = daemon._capture_tick()  # noqa: SLF001
    assert pkt is not None
    decoded = decode_surface_packet(pkt)
    assert sum(w * h for _x, _y, w, h, _d in decoded.tiles) == W * H
    _apply(screen, pkt)
    assert bytes(screen) == bytes(reader.frame)


def test_damage_unavailable_falls_back_to_full_reads() -> None:
    reader = _FakeDamageReader()
    reader.damage_available = False
    daemon = _daemon(reader)
    screen = bytearray(W * H * 4)
    pkt = daemon._capture_tick()  # noqa: SLF001
    assert pkt is not None
    _apply(screen, pkt)
    assert bytes(screen) == bytes(reader.frame)
    assert reader.full_reads == 1

    reader.paint(100, 100, 50, 50, b"\xff\x00\x00\xff")
    pkt = daemon._capture_tick()  # noqa: SLF001
    assert pkt is not None
    _apply(screen, pkt)
    assert bytes(screen) == bytes(reader.frame)
    assert reader.full_reads == 2
    # Fallback keeps the legacy 1/25s pacing and never marks a damage
    # baseline (regression: poll-unavailable must not spin full reads).
    assert daemon._damage_baseline_valid is False
    assert daemon._capture_loop_pacing_sleep() == 1.0 / 25.0  # noqa: SLF001


def test_cross_tile_boundary_change_reads_exact_runs() -> None:
    reader = _FakeDamageReader()
    daemon = _daemon(reader)
    screen = _baseline(reader, daemon)
    reader.region_reads.clear()

    # 64x64 at (100,100) spans tiles (0,0),(128,0),(0,128),(128,128):
    # two contiguous row runs of 256x128 each.
    reader.paint(100, 100, 64, 64, b"\xff\x00\x00\xff")
    pkt = daemon._capture_tick()  # noqa: SLF001
    assert pkt is not None
    _apply(screen, pkt)
    assert bytes(screen) == bytes(reader.frame)
    assert reader.region_reads == [(0, 0, 256, 128), (0, 128, 256, 128)]


def test_keyframe_while_enabled_static_emits_full_frame() -> None:
    reader = _FakeDamageReader()
    daemon = _daemon(reader)
    screen = _baseline(reader, daemon)
    assert daemon._damage_baseline_valid is True
    full0 = reader.full_reads

    # Handler keyframe path while already enabled (no demand transition):
    # _reset_baseline is the line request_keyframe executes after enabling.
    daemon._reset_baseline()  # noqa: SLF001
    pkt = daemon._capture_tick()  # noqa: SLF001
    assert pkt is not None
    decoded = decode_surface_packet(pkt)
    assert sum(w * h for _x, _y, w, h, _d in decoded.tiles) == W * H
    assert reader.full_reads == full0 + 1
    _apply(screen, pkt)
    assert bytes(screen) == bytes(reader.frame)


def test_reset_during_full_tick_never_marks_baseline_valid() -> None:
    reader = _FakeDamageReader()
    daemon = _daemon(reader)
    _baseline(reader, daemon)
    assert daemon._damage_baseline_valid is True

    # Simulate the loop-thread reset landing while a full tick is in
    # flight (inside capture): generation moves, so the completing tick
    # must not mark the (cleared) baseline valid.
    daemon._reset_baseline()  # noqa: SLF001

    def _reset_mid_read() -> None:
        reader.on_capture = None
        daemon._reset_baseline()  # noqa: SLF001

    reader.on_capture = _reset_mid_read
    full0 = reader.full_reads
    pkt = daemon._capture_tick()  # noqa: SLF001
    assert pkt is not None
    decoded_inflight = decode_surface_packet(pkt)
    assert sum(w * h for _x, _y, w, h, _d in decoded_inflight.tiles) == W * H
    inflight_screen = bytearray(W * H * 4)
    _apply(inflight_screen, pkt)
    assert bytes(inflight_screen) == bytes(reader.frame)
    assert reader.full_reads == full0 + 1
    assert daemon._damage_baseline_valid is False

    # Next tick re-reads fully (static screen: CRCs already match, so no
    # frame is emitted) and only then becomes valid.
    next_pkt = daemon._capture_tick()  # noqa: SLF001
    assert next_pkt is None
    assert reader.full_reads == full0 + 2
    assert daemon._damage_baseline_valid is True


def test_handler_request_keyframe_while_enabled_emits_full_frame(tmp_path) -> None:
    """End-to-end handler path: backend request_keyframe over the real
    control channel while enabled+static yields a full-coverage frame."""
    import asyncio
    import socket
    from contextlib import suppress
    from pathlib import Path

    from cbrowser.next_core.docker_backend import DockerSandboxBackend, DockerSandboxHandle
    from cbrowser.next_core.guest_daemon import read_uds_frame

    async def _run() -> None:
        daemon = GuestSandboxDaemon(width=W, height=H, control_sock=None)
        reader = _FakeDamageReader()
        daemon.reader = reader  # type: ignore[assignment]
        srv_sock, cli_sock = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        srv_reader, srv_writer = await asyncio.open_unix_connection(sock=srv_sock)
        cli_reader, cli_writer = await asyncio.open_unix_connection(sock=cli_sock)
        srv_task = asyncio.create_task(daemon._handle_client(srv_reader, srv_writer))
        cap_task = asyncio.create_task(daemon._capture_loop())
        hello = await asyncio.wait_for(read_uds_frame(cli_reader), timeout=2.0)
        assert hello is not None
        backend = DockerSandboxBackend(zygote_image="cbrowser-zygote:2.0.0")
        handle = DockerSandboxHandle(
            profile_id="prf_t0392hk",
            container_name="cb-t0392",
            container_id="cid",
            sock_path=Path(tmp_path) / "guest.sock",
            spec_dir=Path(tmp_path),
            reader=cli_reader,
            writer=cli_writer,
        )
        handle.pump_task = asyncio.create_task(backend._pump_uds(handle))
        frame_q = backend.subscribe_frames("prf_t0392hk")
        try:
            await backend.set_capture_demand("prf_t0392hk", handle, True)
            first = await asyncio.wait_for(frame_q.get(), timeout=3.0)
            assert first.startswith(b"CBSF")
            assert daemon._damage_baseline_valid is True
            # Drain queued frames, let the static screen settle.
            while not frame_q.empty():
                frame_q.get_nowait()
            await asyncio.sleep(0.3)
            while not frame_q.empty():
                frame_q.get_nowait()

            assert await backend.request_keyframe("prf_t0392hk", handle) is True
            frame = await asyncio.wait_for(frame_q.get(), timeout=3.0)
            decoded = decode_surface_packet(frame)
            assert sum(w * h for _x, _y, w, h, _d in decoded.tiles) == W * H
            screen = bytearray(W * H * 4)
            _apply(screen, frame)
            assert bytes(screen) == bytes(reader.frame)
        finally:
            backend.unsubscribe_frames("prf_t0392hk", frame_q)
            daemon._stop_event.set()
            cap_task.cancel()
            if handle.pump_task is not None:
                handle.pump_task.cancel()
            if handle.writer is not None:
                handle.writer.close()
            srv_task.cancel()
            with suppress(asyncio.CancelledError):
                await srv_task

    asyncio.run(_run())
