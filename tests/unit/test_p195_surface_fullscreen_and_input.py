"""Unit & async UDS concurrency tests for p195:
1. Single source of truth across ProfileRecord.screen_width/height, HardwareProfile,
   Xvfb/Docker args, Chromium window flags, Openbox config (preserving p175 popups),
   and ASGI surface_info handshake.
2. Desktop-level X11 XTest button/keysym/Unicode mapping & accurate CDP button/key mapping.
3. Concurrent UDS req_id multiplexing & per-writer lock under simultaneous pointer_move,
   capture_preview, write_bytes, and live CBSF frame streaming.
"""

from __future__ import annotations

import asyncio
import json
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
    InputEventFrame,
    InputKind,
    SealedAssetVault,
    ZygoteSandboxCoordinator,
    build_cloakbrowser_launch_argv,
    create_asgi_app,
    sync_chromium_theme_preferences,
    translate_structured_input_to_cdp,
)
from cbrowser.next_core.linux_sandbox_driver import (
    dom_button_to_x11_button,
    dom_code_to_x11_keysym,
    render_openbox_rc_xml,
    unicode_char_to_x11_keysym,
)


class _StubFramebufferReader:
    def __init__(self, width: int, height: int) -> None:
        self.width = width
        self.height = height
        self._tick = 0

    def capture_rgba(self) -> bytes:
        self._tick += 1
        px = bytes([self._tick & 0xFF, 0x40, 0x80, 0xFF])
        return px * (self.width * self.height)

    def close(self) -> None:
        pass


class _RecordingInputInjector:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def dispatch(
        self,
        kind: str,
        *,
        code: str = "",
        key: str = "",
        text: str = "",
        x: int = 0,
        y: int = 0,
        delta_x: float = 0.0,
        delta_y: float = 0.0,
    ) -> bool:
        self.events.append(
            (
                kind,
                {
                    "code": code,
                    "key": key,
                    "text": text,
                    "x": x,
                    "y": y,
                    "delta_x": delta_x,
                    "delta_y": delta_y,
                },
            )
        )
        return True


class P195SurfaceFullscreenAndInputTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.store = AuthoritativeStateStore(self.root / "state")
        self.snapshots = CowSnapshotStore(self.root / "storage", min_free_headroom_bytes=1024)
        self.vault = SealedAssetVault(self.root / "vault")

        fdir = self.root / "fonts"
        fdir.mkdir()
        (fdir / "SegoeUI.ttf").write_bytes(b"TTF" * 64)
        self.font_rec = self.vault.import_and_seal_directory(
            asset_kind="font_set",
            source_dir=fdir,
            platform="windows",
        )

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_resolution_single_source_of_truth_and_startup_window_geometry(self) -> None:
        # Profile #94 seed=843226 previously derived 1366x768 while ProfileRecord reported 1920x1080
        prof = self.store.create_profile(
            name="188",
            display_number=94,
            fingerprint_seed=843226,
            fingerprint_platform="windows",
            screen_width=1920,
            screen_height=1080,
            font_set_id=self.font_rec.asset_id,
        )
        self.assertEqual((prof.hardware_profile.screen_width, prof.hardware_profile.screen_height), (1920, 1080))

        total, items = self.store.query_profiles()
        self.assertEqual(total, 1)
        self.assertEqual((items[0]["screen_width"], items[0]["screen_height"]), (1920, 1080))

        coord = ZygoteSandboxCoordinator(self.store, self.snapshots, self.vault)
        spec = asyncio.run(coord.start_profile(prof.profile_id))
        self.assertEqual((spec.hardware.screen_width, spec.hardware.screen_height), (1920, 1080))

        backend = DockerSandboxBackend(
            zygote_image="cbrowser-zygote:2.0.0",
            storage_volume="cb-storage",
            vault_volume="cb-vault",
            runtime_volume="cb-runtime",
        )
        cli_args = backend.build_docker_run_args(
            prof,
            spec,
            container_name="cb-0094",
            spec_dir=self.root / "spec",
            sock_dir=self.root / "sock",
        )
        w_idx = cli_args.index("--width")
        h_idx = cli_args.index("--height")
        self.assertEqual((cli_args[w_idx + 1], cli_args[h_idx + 1]), ("1920", "1080"))

        engine_payload = backend._build_engine_container_payload(prof, spec)
        cmd = engine_payload["Cmd"]
        self.assertEqual(cmd[cmd.index("--width") + 1], "1920")
        self.assertEqual(cmd[cmd.index("--height") + 1], "1080")

        argv = build_cloakbrowser_launch_argv(prof, spec, chrome_binary=Path("/opt/chrome"))
        self.assertIn("--start-maximized", argv)

        sync_chromium_theme_preferences(
            spec.user_data_dir,
            "dark",
            screen_width=1920,
            screen_height=1080,
        )
        prefs = json.loads((spec.user_data_dir / "Default" / "Preferences").read_text(encoding="utf-8"))
        wp = prefs["browser"]["window_placement"]
        self.assertTrue(wp["maximized"])
        self.assertEqual((wp["left"], wp["top"], wp["right"], wp["bottom"]), (0, 0, 1920, 1080))

        # Openbox config keeps 0 margins without wildcard <maximized>yes</maximized> (protecting p175 popups)
        rc_xml = render_openbox_rc_xml()
        self.assertIn("<top>0</top>", rc_xml)
        self.assertNotIn("<maximized>yes</maximized>", rc_xml)

    def test_launch_argv_omits_window_size_override_to_preserve_p175_popups(self) -> None:
        # Passing --window-size/--window-position forces Chromium 146 window.open popups to full desktop size.
        prof = self.store.create_profile(
            name="PopupGuard",
            fingerprint_seed=100001,
            fingerprint_platform="windows",
            screen_width=1440,
            screen_height=900,
            font_set_id=self.font_rec.asset_id,
        )
        coord = ZygoteSandboxCoordinator(self.store, self.snapshots, self.vault)
        spec = asyncio.run(coord.start_profile(prof.profile_id))
        argv = build_cloakbrowser_launch_argv(prof, spec, chrome_binary=Path("/opt/chrome"))
        self.assertIn("--start-maximized", argv)
        self.assertFalse(any(a.startswith("--window-size=") for a in argv))
        self.assertFalse(any(a.startswith("--window-position=") for a in argv))

    def test_x11_button_keysym_unicode_and_cdp_fallback_mapping(self) -> None:
        self.assertEqual(dom_button_to_x11_button("0"), 1)
        self.assertEqual(dom_button_to_x11_button("1"), 2)
        self.assertEqual(dom_button_to_x11_button("2"), 3)
        self.assertEqual(dom_button_to_x11_button("3"), 8)
        self.assertEqual(dom_button_to_x11_button("4"), 9)

        self.assertEqual(dom_code_to_x11_keysym("Enter"), 0xFF0D)
        self.assertEqual(dom_code_to_x11_keysym("Backspace"), 0xFF08)
        self.assertEqual(dom_code_to_x11_keysym("Tab"), 0xFF09)
        self.assertEqual(dom_code_to_x11_keysym("ArrowDown"), 0xFF54)
        self.assertEqual(dom_code_to_x11_keysym("KeyA", "a"), ord("a"))
        self.assertEqual(dom_code_to_x11_keysym("KeyA", "A"), ord("A"))
        self.assertEqual(unicode_char_to_x11_keysym("你"), 0x01000000 | ord("你"))

        right_down = translate_structured_input_to_cdp("pointer_down", code="2", x=300, y=200)
        self.assertEqual(right_down.params["button"], "right")
        mid_up = translate_structured_input_to_cdp("pointer_up", code="1", x=300, y=200)
        self.assertEqual(mid_up.params["button"], "middle")
        enter_kd = translate_structured_input_to_cdp("key_down", code="Enter", key="Enter")
        self.assertEqual(enter_kd.params["key"], "Enter")
        self.assertEqual(enter_kd.params["windowsVirtualKeyCode"], 13)

    def test_uds_concurrent_multiplexing_zero_crosstalk_under_frame_stream(self) -> None:
        import socket

        async def _run() -> None:
            daemon = GuestSandboxDaemon(
                width=64,
                height=64,
                control_sock=None,
            )
            daemon.reader = _StubFramebufferReader(64, 64)  # type: ignore[assignment]
            injector = _RecordingInputInjector()
            daemon.input_injector = injector  # type: ignore[attr-defined]

            srv_sock, cli_sock = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
            srv_reader, srv_writer = await asyncio.open_unix_connection(sock=srv_sock)
            cli_reader, cli_writer = await asyncio.open_unix_connection(sock=cli_sock)

            srv_task = asyncio.create_task(daemon._handle_client(srv_reader, srv_writer))
            cap_task = asyncio.create_task(daemon._capture_loop())
            backend = DockerSandboxBackend(zygote_image="cbrowser-zygote:2.0.0")
            frame_q = backend.subscribe_frames("prf_0094")

            from cbrowser.next_core.guest_daemon import read_uds_frame

            hello = await read_uds_frame(cli_reader)
            self.assertIsNotNone(hello)
            handle = DockerSandboxHandle(
                profile_id="prf_0094",
                container_name="cb-test",
                container_id="cid",
                sock_path=self.root / "guest.sock",
                spec_dir=self.root,
                reader=cli_reader,
                writer=cli_writer,
            )
            handle.pump_task = asyncio.create_task(backend._pump_uds(handle))
            try:
                # t0389: continuous capture needs explicit watching demand;
                # a keyframe request is that demand (assertions below unchanged).
                await backend.request_keyframe("prf_0094", handle)
                tasks: list[asyncio.Task[Any]] = []
                for i in range(40):
                    tasks.append(
                        asyncio.create_task(
                            backend.forward_input(
                                "prf_0094",
                                handle,
                                InputEventFrame(
                                    viewer_id="vw1",
                                    kind=InputKind.POINTER_MOVE,
                                    x=i * 10,
                                    y=i * 5,
                                ),
                            )
                        )
                    )
                preview_tasks = [
                    asyncio.create_task(backend.capture_preview("prf_0094", handle))
                    for _ in range(5)
                ]
                wb_tasks = [
                    asyncio.create_task(backend.read_pending_write_bytes("prf_0094", handle))
                    for _ in range(5)
                ]
                await backend.forward_input(
                    "prf_0094",
                    handle,
                    InputEventFrame(viewer_id="vw1", kind=InputKind.POINTER_DOWN, code="2", x=120, y=80),
                )
                await backend.forward_input(
                    "prf_0094",
                    handle,
                    InputEventFrame(viewer_id="vw1", kind=InputKind.TEXT_COMMIT, text="你好世界"),
                )

                await asyncio.gather(*tasks)
                previews = await asyncio.gather(*preview_tasks)
                wbs = await asyncio.gather(*wb_tasks)

                for png in previews:
                    self.assertIsNotNone(png)
                    assert png is not None
                    self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
                for wb in wbs:
                    self.assertIsInstance(wb, int)
                self.assertGreaterEqual(len(injector.events), 42)
                cbsf = await asyncio.wait_for(frame_q.get(), timeout=2.0)
                self.assertTrue(cbsf.startswith(b"CBSF"))
            finally:
                daemon._stop_event.set()
                cap_task.cancel()
                handle.pump_task.cancel()
                cli_writer.close()
                srv_task.cancel()

        asyncio.run(_run())

    def test_asgi_surface_ws_emits_authoritative_surface_info_dimensions(self) -> None:
        app = create_asgi_app(
            data_root=self.root / "asgi_data",
            admin_credential="admin-pass-12345",
            allowed_origin="https://127.0.0.1:56661",
        )
        try:
            f_rec = app.hub.vault.import_and_seal_directory(
                asset_kind="font_set",
                source_dir=self.root / "fonts",
                platform="windows",
            )
            prof = app.hub.store.create_profile(
                name="CustomRes",
                fingerprint_seed=843226,
                screen_width=1600,
                screen_height=900,
                font_set_id=f_rec.asset_id,
            )
            code, auth = asyncio.run(
                app.hub.handle_request("POST", "/api/v1/auth/login", body={"password": "admin-pass-12345"})
            )
            self.assertEqual(code, 200)
            sess = auth["session_token"]

            sent_frames: list[dict[str, Any]] = []
            in_q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

            async def _ws_run() -> None:
                await in_q.put({"type": "websocket.connect"})
                await in_q.put({"type": "websocket.disconnect", "code": 1000})

                async def receive() -> dict[str, Any]:
                    return await in_q.get()

                async def send(msg: dict[str, Any]) -> None:
                    sent_frames.append(msg)

                scope = {
                    "type": "websocket",
                    "path": f"/stream/{prof.profile_id}/surface",
                    "headers": [
                        (b"cookie", f"cbrowser_session={sess}".encode("latin1")),
                        (b"origin", b"https://127.0.0.1:56661"),
                    ],
                }
                await app(scope, receive, send)

            asyncio.run(_ws_run())
            text_msgs = [json.loads(m["text"]) for m in sent_frames if m.get("type") == "websocket.send" and m.get("text")]
            self.assertTrue(any(m.get("type") == "surface_info" and m.get("width") == 1600 and m.get("height") == 900 for m in text_msgs))
        finally:
            app.hub.store.close()

    def test_text_commit_and_ime_preedit_prefer_cdp_over_x11_when_cdp_available(self) -> None:
        import socket

        async def _run() -> None:
            daemon = GuestSandboxDaemon(width=64, height=64, control_sock=None)
            daemon.reader = _StubFramebufferReader(64, 64)  # type: ignore[assignment]
            injector = _RecordingInputInjector()
            daemon.input_injector = injector  # type: ignore[attr-defined]
            daemon._cdp_port = 9222

            cdp_calls: list[tuple[str, dict[str, Any]]] = []

            async def _fake_cdp(method: str, params: dict[str, Any]) -> bool:
                cdp_calls.append((method, params))
                return True

            async def _page_focused() -> bool:
                return True

            daemon._dispatch_cdp_input = _fake_cdp  # type: ignore[method-assign]
            daemon._cdp_page_has_focus = _page_focused  # type: ignore[method-assign]

            srv_sock, cli_sock = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
            srv_reader, srv_writer = await asyncio.open_unix_connection(sock=srv_sock)
            cli_reader, cli_writer = await asyncio.open_unix_connection(sock=cli_sock)
            srv_task = asyncio.create_task(daemon._handle_client(srv_reader, srv_writer))

            from cbrowser.next_core.guest_daemon import KIND_JSON, read_uds_frame, write_uds_frame

            try:
                hello = await read_uds_frame(cli_reader)
                self.assertIsNotNone(hello)

                await write_uds_frame(
                    cli_writer,
                    KIND_JSON,
                    json.dumps({"req_id": 1, "action": "input", "kind": "ime_preedit", "text": "zhongwen"}).encode(),
                )
                r1 = await read_uds_frame(cli_reader)
                assert r1 is not None
                b1 = json.loads(r1[1].decode())
                self.assertEqual(b1["driver"], "cdp_ime")
                self.assertTrue(b1["dispatched"])

                await write_uds_frame(
                    cli_writer,
                    KIND_JSON,
                    json.dumps({"req_id": 2, "action": "input", "kind": "text_commit", "text": "中文测试"}).encode(),
                )
                r2 = await read_uds_frame(cli_reader)
                assert r2 is not None
                b2 = json.loads(r2[1].decode())
                self.assertEqual(b2["driver"], "cdp_ime")
                self.assertTrue(b2["dispatched"])

                self.assertEqual(
                    cdp_calls,
                    [
                        ("Input.imeSetComposition", {"text": "zhongwen", "selectionStart": 8, "selectionEnd": 8}),
                        ("Input.insertText", {"text": "中文测试"}),
                    ],
                )
                self.assertEqual(injector.events, [])
            finally:
                daemon._stop_event.set()
                cli_writer.close()
                srv_task.cancel()

        asyncio.run(_run())

    def test_cleanup_stale_chromium_singleton_locks_removes_broken_symlinks(self) -> None:
        from cbrowser.next_core.guest_daemon import cleanup_stale_chromium_singleton_locks

        udir = self.root / "profile_with_stale_locks"
        udir.mkdir()
        (udir / "Local State").write_text("{}", encoding="utf-8")
        (udir / "SingletonLock").symlink_to("deadcontainer123-42")
        (udir / "SingletonCookie").symlink_to("1234567890")
        (udir / "SingletonSocket").symlink_to("/tmp/nonexistent/SingletonSocket")

        removed = cleanup_stale_chromium_singleton_locks(udir)
        self.assertEqual(set(removed), {"SingletonLock", "SingletonCookie", "SingletonSocket"})
        self.assertFalse((udir / "SingletonLock").is_symlink())
        self.assertFalse((udir / "SingletonCookie").is_symlink())
        self.assertFalse((udir / "SingletonSocket").is_symlink())
        self.assertTrue((udir / "Local State").is_file())

    def test_text_commit_routes_to_x11_clipboard_paste_when_omnibox_focused(self) -> None:
        import socket

        class _PasteRecordingInjector(_RecordingInputInjector):
            def __init__(self) -> None:
                super().__init__()
                self.pasted: list[str] = []

            def paste_utf8_text(self, text: str) -> bool:
                self.pasted.append(text)
                return True

        async def _run() -> None:
            daemon = GuestSandboxDaemon(width=64, height=64, control_sock=None)
            daemon.reader = _StubFramebufferReader(64, 64)  # type: ignore[assignment]
            injector = _PasteRecordingInjector()
            daemon.input_injector = injector  # type: ignore[attr-defined]
            daemon._cdp_port = 9222

            async def _omnibox_focused() -> bool:
                return False

            daemon._cdp_page_has_focus = _omnibox_focused  # type: ignore[method-assign]

            srv_sock, cli_sock = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
            srv_reader, srv_writer = await asyncio.open_unix_connection(sock=srv_sock)
            cli_reader, cli_writer = await asyncio.open_unix_connection(sock=cli_sock)
            srv_task = asyncio.create_task(daemon._handle_client(srv_reader, srv_writer))

            from cbrowser.next_core.guest_daemon import KIND_JSON, read_uds_frame, write_uds_frame

            try:
                self.assertIsNotNone(await read_uds_frame(cli_reader))
                await write_uds_frame(
                    cli_writer,
                    KIND_JSON,
                    json.dumps({"req_id": 1, "action": "input", "kind": "ime_preedit", "text": "douyin"}).encode(),
                )
                r1 = await read_uds_frame(cli_reader)
                assert r1 is not None
                self.assertEqual(json.loads(r1[1].decode())["driver"], "ime_preedit_noop")

                await write_uds_frame(
                    cli_writer,
                    KIND_JSON,
                    json.dumps({"req_id": 2, "action": "input", "kind": "text_commit", "text": "抖音"}).encode(),
                )
                r2 = await read_uds_frame(cli_reader)
                assert r2 is not None
                b2 = json.loads(r2[1].decode())
                self.assertEqual(b2["driver"], "x11_clipboard_paste")
                self.assertTrue(b2["dispatched"])
                self.assertEqual(injector.pasted, ["抖音"])
            finally:
                daemon._stop_event.set()
                cli_writer.close()
                srv_task.cancel()

        asyncio.run(_run())

    def test_t0388_explicit_paste_kind_and_clipboard_update_uds_broadcast(self) -> None:
        import socket

        class _PasteRecordingInjector(_RecordingInputInjector):
            def __init__(self) -> None:
                super().__init__()
                self.pasted: list[str] = []

            def paste_utf8_text(self, text: str) -> bool:
                self.pasted.append(text)
                return True

        async def _run() -> None:
            daemon = GuestSandboxDaemon(width=64, height=64, control_sock=None)
            daemon.reader = _StubFramebufferReader(64, 64)  # type: ignore[assignment]
            injector = _PasteRecordingInjector()
            daemon.input_injector = injector  # type: ignore[attr-defined]
            daemon._cdp_port = 9222

            async def _page_focused() -> bool:
                # Even when a web page DOM has focus, explicit InputKind.PASTE uses X11 Ctrl+V paste
                return True

            daemon._cdp_page_has_focus = _page_focused  # type: ignore[method-assign]

            srv_sock, cli_sock = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
            srv_reader, srv_writer = await asyncio.open_unix_connection(sock=srv_sock)
            cli_reader, cli_writer = await asyncio.open_unix_connection(sock=cli_sock)
            srv_task = asyncio.create_task(daemon._handle_client(srv_reader, srv_writer))
            clip_task = asyncio.create_task(daemon._clipboard_broadcast_loop())

            backend = DockerSandboxBackend(zygote_image="cbrowser-zygote:2.0.0")
            clip_q = backend.subscribe_clipboard("prf_clip")

            from cbrowser.next_core.guest_daemon import KIND_JSON, read_uds_frame, write_uds_frame

            try:
                self.assertIsNotNone(await read_uds_frame(cli_reader))
                handle = DockerSandboxHandle(
                    profile_id="prf_clip",
                    container_name="cb-clip",
                    container_id="cid",
                    sock_path=self.root / "guest.sock",
                    spec_dir=self.root,
                    reader=cli_reader,
                    writer=cli_writer,
                )
                handle.pump_task = asyncio.create_task(backend._pump_uds(handle))

                await backend.forward_input(
                    "prf_clip",
                    handle,
                    InputEventFrame(viewer_id="vw1", kind=InputKind.PASTE, text="OMNIBOX_AND_PAGE_PASTE"),
                )
                self.assertEqual(injector.pasted, ["OMNIBOX_AND_PAGE_PASTE"])

                daemon._emit_clipboard_update_sync("REMOTE_COPIED_UTF8_你好")
                got = await asyncio.wait_for(clip_q.get(), timeout=2.0)
                self.assertEqual(got, "REMOTE_COPIED_UTF8_你好")
            finally:
                backend.unsubscribe_clipboard("prf_clip", clip_q)
                daemon._stop_event.set()
                clip_task.cancel()
                if handle.pump_task is not None:
                    handle.pump_task.cancel()
                cli_writer.close()
                srv_task.cancel()

        asyncio.run(_run())
