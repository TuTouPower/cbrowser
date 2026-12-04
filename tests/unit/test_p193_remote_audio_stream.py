"""Unit & ASGI WebSocket integration tests for p193:
1. Binary `CBAU` audio frame codec (`encode_audio_packet` / `decode_audio_packet`),
   s16le audible energy detection (silence vs active sine/tone), and zlib DTX compression.
2. `GuestSandboxDaemon` audio capture loop streaming `KIND_CBAU` over UDS to
   `DockerSandboxBackend._pump_uds` and updating `unmuted_audio_playing` for idle-sleep guard (#09).
3. ASGI `/stream/{id}/surface` per-viewer `audio_control` gating (`enabled=False` mutes
   outbound `CBAU` frames for that viewer tab without muting other tabs — t074 AC-002).
"""

from __future__ import annotations

import asyncio
import base64
import json
import math
import socket
import struct
import tempfile
import unittest
from pathlib import Path
from typing import Any

from cbrowser.next_core import (
    AuthoritativeStateStore,
    CowSnapshotStore,
    DockerSandboxBackend,
    DockerSandboxHandle,
    GuestSandboxDaemon,
    SealedAssetVault,
    ZygoteSandboxCoordinator,
    create_asgi_app,
)
from cbrowser.next_core.control_server import (
    AUDIO_MAGIC,
    decode_audio_packet,
    encode_audio_packet,
)


def _make_sine_pcm_s16le(samples: int = 960, sample_rate: int = 24000, freq_hz: float = 440.0, amp: int = 12000) -> bytes:
    vals = [
        int(amp * math.sin(2.0 * math.pi * freq_hz * i / sample_rate))
        for i in range(samples)
    ]
    return struct.pack(f"<{samples}h", *vals)


class _StubAudioReader:
    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = list(chunks)

    def read_pcm_chunk(self) -> bytes | None:
        if self._chunks:
            return self._chunks.pop(0)
        return None

    def close(self) -> None:
        pass


class P193RemoteAudioStreamTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_cbau_codec_audible_energy_and_silence_compression(self) -> None:
        silence = b"\x00\x00" * 960  # 40ms @ 24kHz mono (1920 bytes)
        wire_silent, audible_silent = encode_audio_packet(
            seq=1,
            pcm_s16le=silence,
            sample_rate=24000,
            channels=1,
        )
        self.assertTrue(wire_silent.startswith(AUDIO_MAGIC))
        self.assertFalse(audible_silent)
        # Compressed silence shrinks 1920 bytes to < 64 bytes
        self.assertLess(len(wire_silent), 64)

        decoded_silent = decode_audio_packet(wire_silent)
        self.assertEqual(decoded_silent.seq, 1)
        self.assertEqual(decoded_silent.sample_rate, 24000)
        self.assertEqual(decoded_silent.channels, 1)
        self.assertFalse(decoded_silent.is_audible)
        self.assertEqual(decoded_silent.pcm_s16le, silence)

        tone = _make_sine_pcm_s16le(960)
        wire_tone, audible_tone = encode_audio_packet(
            seq=2,
            pcm_s16le=tone,
            sample_rate=24000,
            channels=1,
        )
        self.assertTrue(audible_tone)
        decoded_tone = decode_audio_packet(wire_tone)
        self.assertEqual(decoded_tone.seq, 2)
        self.assertTrue(decoded_tone.is_audible)
        self.assertEqual(decoded_tone.pcm_s16le, tone)

    def test_guest_daemon_uds_cbau_stream_and_active_audio_sleep_deferral(self) -> None:
        store = AuthoritativeStateStore(self.root / "state")
        snaps = CowSnapshotStore(self.root / "storage", min_free_headroom_bytes=1024)
        vault = SealedAssetVault(self.root / "vault")
        fdir = self.root / "fonts"
        fdir.mkdir()
        (fdir / "Arial.ttf").write_bytes(b"TTF" * 32)
        f_rec = vault.import_and_seal_directory(asset_kind="font_set", source_dir=fdir, platform="windows")
        try:
            store.update_settings(idle_sleep_enabled=True, idle_sleep_minutes=1)
            prof = store.create_profile(name="AudioPlayer", mute_audio=False, font_set_id=f_rec.asset_id)

            async def _run() -> None:
                tone = _make_sine_pcm_s16le(960)
                daemon = GuestSandboxDaemon(width=64, height=64, control_sock=None)
                daemon.audio_reader = _StubAudioReader([tone, tone])  # type: ignore[attr-defined]

                srv_sock, cli_sock = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
                srv_reader, srv_writer = await asyncio.open_unix_connection(sock=srv_sock)
                cli_reader, cli_writer = await asyncio.open_unix_connection(sock=cli_sock)

                srv_task = asyncio.create_task(daemon._handle_client(srv_reader, srv_writer))
                aud_task = asyncio.create_task(daemon._audio_capture_loop())

                backend = DockerSandboxBackend(zygote_image="cbrowser-zygote:clean-slate")
                coord = ZygoteSandboxCoordinator(store, snaps, vault)
                # Simulate active sandbox registration without invoking external docker CLI
                await coord.start_profile(prof.profile_id)
                coord.backend = backend
                audio_q = coord.subscribe_audio_frames(prof.profile_id)

                from cbrowser.next_core.guest_daemon import read_uds_frame

                hello = await read_uds_frame(cli_reader)
                self.assertIsNotNone(hello)
                handle = DockerSandboxHandle(
                    profile_id=prof.profile_id,
                    container_name="cb-aud",
                    container_id="cid",
                    sock_path=self.root / "guest.sock",
                    spec_dir=self.root,
                    reader=cli_reader,
                    writer=cli_writer,
                )
                handle.pump_task = asyncio.create_task(backend._pump_uds(handle))
                try:
                    cbau = await asyncio.wait_for(audio_q.get(), timeout=2.0)
                    pkt = decode_audio_packet(cbau)
                    self.assertTrue(pkt.is_audible)
                    self.assertEqual(pkt.pcm_s16le, tone)

                    # Sync activity from backend audio state -> defers auto-sleep with active_audio
                    coord.sync_backend_audio_activity(prof.profile_id)
                    self.assertTrue(coord.activities[prof.profile_id].unmuted_audio_playing)
                    await coord.evaluate_idle_sleep(100.0)
                    slept = await coord.evaluate_idle_sleep(200.0)
                    self.assertEqual(slept, [])
                    self.assertEqual(store.profiles[prof.profile_id].runtime.sleep_defer_reason, "active_audio")
                finally:
                    daemon._stop_event.set()
                    aud_task.cancel()
                    handle.pump_task.cancel()
                    cli_writer.close()
                    srv_task.cancel()

            asyncio.run(_run())
        finally:
            store.close()

    def test_asgi_surface_ws_per_viewer_audio_control_isolation(self) -> None:
        app = create_asgi_app(
            data_root=self.root / "asgi_aud",
            admin_credential="admin-audio-123",
            allowed_origin="https://127.0.0.1:56661",
        )
        try:
            fdir = self.root / "fonts_a"
            fdir.mkdir()
            (fdir / "Arial.ttf").write_bytes(b"TTF" * 32)
            f_rec = app.hub.vault.import_and_seal_directory(asset_kind="font_set", source_dir=fdir, platform="windows")
            prof = app.hub.store.create_profile(name="MultiTabAudio", font_set_id=f_rec.asset_id)
            code, auth = asyncio.run(
                app.hub.handle_request("POST", "/api/v1/auth/login", body={"password": "admin-audio-123"})
            )
            self.assertEqual(code, 200)
            sess = auth["session_token"]

            async def _ws_two_tabs() -> None:
                in_a: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
                in_b: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
                out_a: list[dict[str, Any]] = []
                out_b: list[dict[str, Any]] = []
                ready_a = asyncio.Event()
                ready_b = asyncio.Event()

                async def send_a(msg: dict[str, Any]) -> None:
                    out_a.append(msg)
                    if msg.get("type") == "websocket.send" and msg.get("text"):
                        ready_a.set()

                async def send_b(msg: dict[str, Any]) -> None:
                    out_b.append(msg)
                    if msg.get("type") == "websocket.send" and msg.get("text"):
                        ready_b.set()

                scope_base = {
                    "type": "websocket",
                    "path": f"/stream/{prof.profile_id}/surface",
                    "headers": [
                        (b"cookie", f"cbrowser_session={sess}".encode("latin1")),
                        (b"origin", b"https://127.0.0.1:56661"),
                    ],
                }
                task_a = asyncio.create_task(app(dict(scope_base), in_a.get, send_a))
                task_b = asyncio.create_task(app(dict(scope_base), in_b.get, send_b))

                await asyncio.wait_for(ready_a.wait(), timeout=2.0)
                await asyncio.wait_for(ready_b.wait(), timeout=2.0)

                # Mute Tab A ONLY; Tab B remains unmuted (t074 AC-002 per-tab isolation)
                await in_a.put(
                    {"type": "websocket.receive", "text": json.dumps({"action": "audio_control", "enabled": False})}
                )
                await asyncio.sleep(0.03)

                tone = _make_sine_pcm_s16le(480)
                wire_cbau, _ = encode_audio_packet(seq=9, pcm_s16le=tone, sample_rate=24000, channels=1)
                app.hub.coordinator.publish_audio_frame(prof.profile_id, wire_cbau)
                await asyncio.sleep(0.05)

                await in_a.put({"type": "websocket.disconnect", "code": 1000})
                await in_b.put({"type": "websocket.disconnect", "code": 1000})
                await asyncio.gather(task_a, task_b)

                cbau_a = [m["bytes"] for m in out_a if m.get("bytes", b"").startswith(AUDIO_MAGIC)]
                cbau_b = [m["bytes"] for m in out_b if m.get("bytes", b"").startswith(AUDIO_MAGIC)]
                self.assertEqual(cbau_a, [])
                self.assertEqual(len(cbau_b), 1)
                self.assertEqual(decode_audio_packet(cbau_b[0]).pcm_s16le, tone)

            asyncio.run(_ws_two_tabs())
        finally:
            app.hub.store.close()
