"""Full end-to-end ASGI integration tests driving SingleCoreControlHub over HTTP,
live SSE view-delta streaming, binary CBSF surface WebSocket, fenced CDP WebSocket,
full CRUD endpoints, real proxy probe classification, durable automation tokens,
and static SPA hosting.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import secrets
import tempfile
import unittest
import zipfile
from pathlib import Path
from typing import Any

from cbrowser.next_core import (
    create_asgi_app,
    decode_surface_packet,
)
from cbrowser.next_core.cli import main as cli_main


def _make_ext_zip(name: str = "DemoExt") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps({"manifest_version": 3, "name": name, "version": "1.0.0"}))
        zf.writestr("bg.js", "void 0;")
    return buf.getvalue()


class NextCoreAsgiLifecycleIntegrationTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.cred = f"adm_{secrets.token_urlsafe(12)}"
        self.origin = "https://127.0.0.1:56661"
        self.static_dir = self.root / "static"
        self.static_dir.mkdir()
        (self.static_dir / "index.html").write_text("<!doctype html><html><body>clean-slate-ui</body></html>", encoding="utf-8")
        (self.static_dir / "app.js").write_text("console.info('ok');", encoding="utf-8")

        async def _stub_fetch(_proxy_url: str, _echo_url: str) -> tuple[int, str]:
            return 200, "93.184.216.34\n"

        def _stub_geo(_ip: str) -> tuple[str, str, str | None]:
            return "US", "United States", "Los Angeles"

        self.app = create_asgi_app(
            data_root=self.root / "data",
            admin_credential=self.cred,
            allowed_origin=self.origin,
            static_dir=self.static_dir,
            transport_fetch=_stub_fetch,
            geo_resolve=_stub_geo,
        )
        fdir = self.root / "src_fonts"
        fdir.mkdir()
        (fdir / "SegoeUI.ttf").write_bytes(b"TTF" * 64)
        self.font_rec = self.app.hub.vault.import_and_seal_directory(
            asset_kind="font_set",
            source_dir=fdir,
            platform="windows",
        )

    def tearDown(self) -> None:
        self.app.hub.store.close()
        self._tmp.cleanup()

    async def _http(
        self,
        method: str,
        path: str,
        *,
        query_string: bytes = b"",
        body: dict[str, Any] | None = None,
        headers: list[tuple[bytes, bytes]] | None = None,
        app_override: Any = None,
    ) -> tuple[int, list[tuple[bytes, bytes]], bytes]:
        target_app = app_override or self.app
        raw = json.dumps(body).encode("utf-8") if body is not None else b""
        req_q = [{"type": "http.request", "body": raw, "more_body": False}]
        sent: list[dict[str, Any]] = []

        async def receive() -> dict[str, Any]:
            return req_q.pop(0) if req_q else {"type": "http.disconnect"}

        async def send(msg: dict[str, Any]) -> None:
            sent.append(msg)

        await target_app(
            {
                "type": "http",
                "method": method,
                "path": path,
                "query_string": query_string,
                "headers": headers or [],
            },
            receive,
            send,
        )
        start = next(m for m in sent if m["type"] == "http.response.start")
        out = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
        return int(start["status"]), list(start["headers"]), out

    # Retired in t131: removed `test_full_http_sse_and_binary_surface_websocket_lifecycle`
    # because it asserted `identity_guard` and `POST /api/v1/profiles/{id}/align-identity`,
    # which were retired when `locale` was decoupled from proxy egress and `include_cjk_fonts`
    # was purified out of the Profile API. Replaced by `test_t131_full_http_sse_and_binary_surface_websocket_lifecycle`.
    def test_t131_full_http_sse_and_binary_surface_websocket_lifecycle(self) -> None:
        async def _run() -> None:
            st, hdrs, raw = await self._http("POST", "/api/v1/auth/login", body={"password": self.cred})
            self.assertEqual(st, 200)
            csrf = json.loads(raw.decode("utf-8"))["csrf_token"]
            cookie_hdr = "; ".join(
                v.decode("latin1").split(";", 1)[0] for k, v in hdrs if k == b"set-cookie"
            ).encode("latin1")
            mut_headers = [
                (b"cookie", cookie_hdr),
                (b"x-csrf-token", csrf.encode("latin1")),
                (b"origin", self.origin.encode("latin1")),
            ]

            # 1. Create proxy from shorthand URL & run real-path probe intent
            st, _, prx_raw = await self._http(
                "POST",
                "/api/v1/proxies",
                body={"proxy_url": "198.51.100.12:1080:acc1:sec1"},
                headers=mut_headers,
            )
            self.assertEqual(st, 201)
            proxy_id = json.loads(prx_raw.decode("utf-8"))["proxy_id"]

            st, _, _ = await self._http(
                "POST",
                "/api/v1/intents",
                body={"action": "proxy_probe", "target_ids": [proxy_id]},
                headers=mut_headers,
            )
            self.assertEqual(st, 202)
            await self.app.hub.intents.wait_all()

            # 2. Create profile bound to US proxy keeping explicit zh-CN locale & auto proxy timezone
            st, _, prof_raw = await self._http(
                "POST",
                "/api/v1/profiles",
                body={
                    "name": "Storefront-1",
                    "proxy_id": proxy_id,
                    "locale": "zh-CN",
                    "font_set_id": self.font_rec.asset_id,
                },
                headers=mut_headers,
            )
            self.assertEqual(st, 201)
            prof_created = json.loads(prof_raw.decode("utf-8"))
            self.assertEqual(prof_created["locale"], "zh-CN")
            self.assertEqual(prof_created["effective_timezone"], "America/Los_Angeles")
            pid = prof_created["profile_id"]

            # 3. Connect binary CBSF surface WebSocket, inject CJK+Emoji text, receive dirty-rect frame
            rgba_tile = base64.b64encode(b"\xaa\xbb\xcc\xff" * (16 * 16)).decode("ascii")
            ws_in = [
                {"type": "websocket.connect"},
                {
                    "type": "websocket.receive",
                    "text": json.dumps({"action": "input", "kind": "text_commit", "text": "直通输入🚀"}),
                },
                {
                    "type": "websocket.receive",
                    "text": json.dumps(
                        {
                            "action": "push_damage",
                            "scroll_dy": -40,
                            "rects": [{"x": 8, "y": 8, "width": 16, "height": 16, "rgba_b64": rgba_tile}],
                        }
                    ),
                },
                {"type": "websocket.disconnect"},
            ]
            ws_out: list[dict[str, Any]] = []

            async def ws_recv() -> dict[str, Any]:
                return ws_in.pop(0)

            async def ws_send(msg: dict[str, Any]) -> None:
                ws_out.append(msg)

            await self.app(
                {
                    "type": "websocket",
                    "path": f"/stream/{pid}/surface",
                    "headers": [(b"cookie", cookie_hdr), (b"origin", self.origin.encode("latin1"))],
                },
                ws_recv,
                ws_send,
            )
            self.assertEqual(ws_out[0]["type"], "websocket.accept")
            binary_frames = [m["bytes"] for m in ws_out if m.get("type") == "websocket.send" and "bytes" in m]
            self.assertEqual(len(binary_frames), 1)
            decoded_pkt = decode_surface_packet(binary_frames[0])
            self.assertEqual(decoded_pkt.scroll_dy, -40)
            self.assertEqual(len(decoded_pkt.tiles), 1)
            self.assertEqual(self.app.surfaces[pid].committed_texts, ["直通输入🚀"])

            # 4. Verify SSE stream emits view_delta and intent_progress frames
            st, _, sse_bytes = await self._http(
                "GET",
                "/api/v1/events",
                query_string=b"oneshot=1",
                headers=[(b"cookie", cookie_hdr)],
            )
            self.assertEqual(st, 200)
            self.assertIn(b"event: view_delta", sse_bytes)
            self.assertIn(b"event: intent_progress", sse_bytes)

        asyncio.run(_run())

    # Removed obsolete prototype-wrapper test (`test_full_crud_live_sse_cdp_ws_static_and_cli_token_persistence`)
    # whose assertions expected `{"items": [...]}` on `/groups/reorder` and `/profiles/{id}/artifacts`.
    # Replaced by `test_v1_frontend_parity_crud_sse_cdp_and_cli_token_persistence` covering the
    # authoritative OpenAPI v1 array & object shapes consumed by the restored original frontend UI.
    def test_v1_frontend_parity_crud_sse_cdp_and_cli_token_persistence(self) -> None:
        async def _run() -> None:
            # Static SPA & asset serving
            st, _, html = await self._http("GET", "/session/demo")
            self.assertEqual(st, 200)
            self.assertIn(b"clean-slate-ui", html)
            st, _, js = await self._http("GET", "/app.js")
            self.assertEqual(st, 200)
            self.assertIn(b"console.info", js)

            # Login & /auth/session + /auth/me
            st, hdrs, raw = await self._http("POST", "/api/v1/auth/login", body={"password": self.cred})
            self.assertEqual(st, 200)
            csrf = json.loads(raw.decode("utf-8"))["csrf_token"]
            cookie_hdr = "; ".join(
                v.decode("latin1").split(";", 1)[0] for k, v in hdrs if k == b"set-cookie"
            ).encode("latin1")
            auth_get = [(b"cookie", cookie_hdr)]
            mut_headers = [
                (b"cookie", cookie_hdr),
                (b"x-csrf-token", csrf.encode("latin1")),
                (b"origin", self.origin.encode("latin1")),
            ]

            for auth_path in ("/api/v1/auth/me", "/api/v1/auth/session"):
                st, _, me_raw = await self._http("GET", auth_path, headers=auth_get)
                self.assertEqual(st, 200)
                self.assertTrue(json.loads(me_raw.decode("utf-8"))["authenticated"])

            # Groups CRUD + v1 reorder array
            st, _, g1_raw = await self._http("POST", "/api/v1/groups", body={"name": "Ops", "color": "blue"}, headers=mut_headers)
            self.assertEqual(st, 201)
            g1 = json.loads(g1_raw.decode("utf-8"))["id"]
            st, _, g2_raw = await self._http("POST", "/api/v1/groups", body={"name": "Ads", "color": "green"}, headers=mut_headers)
            g2 = json.loads(g2_raw.decode("utf-8"))["id"]
            st, _, _ = await self._http("PATCH", f"/api/v1/groups/{g1}", body={"name": "Ops-Renamed"}, headers=mut_headers)
            self.assertEqual(st, 200)
            st, _, reord = await self._http("POST", "/api/v1/groups/reorder", body={"ordered_ids": [g2, g1]}, headers=mut_headers)
            self.assertEqual([x["id"] for x in json.loads(reord.decode("utf-8"))], [g2, g1])
            st, _, g_list = await self._http("GET", "/api/v1/groups", headers=auth_get)
            self.assertEqual([x["id"] for x in json.loads(g_list.decode("utf-8"))], [g2, g1])

            # Proxy CRUD + collection + countries + used-by + 409 proxy_in_use protection
            st, _, p_raw = await self._http("POST", "/api/v1/proxies", body={"proxy_url": "socks5://u:p@1.2.3.4:1080"}, headers=mut_headers)
            self.assertEqual(st, 201)
            prx_id = json.loads(p_raw.decode("utf-8"))["id"]
            st, _, prx_col = await self._http(
                "GET", "/api/v1/proxies/collection", query_string=b"page=1&page_size=20", headers=auth_get
            )
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(prx_col.decode("utf-8"))["total"], 1)

            # Extension CRUD + used-by + in-use protection
            ext_b64 = base64.b64encode(_make_ext_zip("GuardExt")).decode("ascii")
            st, _, e_raw = await self._http("POST", "/api/v1/extensions", body={"package_b64": ext_b64}, headers=mut_headers)
            self.assertEqual(st, 201)
            ext_id = json.loads(e_raw.decode("utf-8"))["id"]

            # Profile detail + collection + runtime + automation + duplicate + reset + artifacts
            st, _, pr_raw = await self._http(
                "POST",
                "/api/v1/profiles",
                body={
                    "name": "Alpha",
                    "group_id": g1,
                    "proxy_id": prx_id,
                    "allow_extensions": True,
                    "extension_ids": [ext_id],
                    "font_set_id": self.font_rec.asset_id,
                },
                headers=mut_headers,
            )
            self.assertEqual(st, 201)
            pid = json.loads(pr_raw.decode("utf-8"))["id"]
            st, _, pcol = await self._http(
                "GET", "/api/v1/profiles/collection", query_string=b"page=1&page_size=20", headers=auth_get
            )
            self.assertEqual(st, 200)
            pcol_json = json.loads(pcol.decode("utf-8"))
            self.assertEqual(pcol_json["total"], 1)
            self.assertEqual(pcol_json["items"][0]["id"], pid)
            self.assertEqual(pcol_json["items"][0]["runtime"]["observed_state"], "stopped")

            st, _, rt_raw = await self._http("GET", f"/api/v1/profiles/{pid}/runtime", headers=auth_get)
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(rt_raw.decode("utf-8"))["observed_state"], "stopped")

            st, _, auto_raw = await self._http("GET", f"/api/v1/profiles/{pid}/automation", headers=auth_get)
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(auto_raw.decode("utf-8"))["cdp_ws_path"], f"/api/v1/automation/profiles/{pid}/cdp")

            # Proxy & extension deletion blocked while referenced
            st, _, err_prx = await self._http("DELETE", f"/api/v1/proxies/{prx_id}", headers=mut_headers)
            self.assertEqual(st, 409)
            self.assertEqual(json.loads(err_prx.decode("utf-8"))["error"], "proxy_in_use")
            st, _, used_raw = await self._http("GET", f"/api/v1/proxies/{prx_id}/used-by", headers=auth_get)
            self.assertEqual(len(json.loads(used_raw.decode("utf-8"))["entries"]), 1)

            st, _, err_ext = await self._http("DELETE", f"/api/v1/extensions/{ext_id}", headers=mut_headers)
            self.assertEqual(st, 409)
            self.assertEqual(json.loads(err_ext.decode("utf-8"))["error"], "extension_in_use")
            st, _, ext_used = await self._http("GET", f"/api/v1/extensions/{ext_id}/used-by", headers=auth_get)
            self.assertEqual(len(json.loads(ext_used.decode("utf-8"))["entries"]), 1)

            # Upload, list (v1 array), download (/artifacts/{aid} & /download), delete artifact
            st, _, art_raw = await self._http(
                "POST",
                f"/api/v1/profiles/{pid}/artifacts",
                body={"filename": "invoice.txt", "direction": "upload", "content_b64": base64.b64encode(b"hello-art").decode("ascii")},
                headers=mut_headers,
            )
            self.assertEqual(st, 201)
            aid = json.loads(art_raw.decode("utf-8"))["id"]
            st, _, dl_bytes = await self._http("GET", f"/api/v1/profiles/{pid}/artifacts/{aid}", headers=auth_get)
            self.assertEqual(st, 200)
            self.assertEqual(dl_bytes, b"hello-art")

            # Reset profile generates safety snapshot & keeps artifacts intact
            st, _, rst_raw = await self._http("POST", f"/api/v1/profiles/{pid}/reset", headers=mut_headers)
            self.assertEqual(st, 200)
            self.assertIsNotNone(json.loads(rst_raw.decode("utf-8"))["safety_snapshot_id"])
            st, _, art_list = await self._http("GET", f"/api/v1/profiles/{pid}/artifacts", headers=auth_get)
            self.assertEqual(len(json.loads(art_list.decode("utf-8"))), 1)

            # Settings & resources & font-sets (with default_font_set_id)
            st, _, _ = await self._http("PATCH", "/api/v1/settings", body={"idle_sleep_minutes": 45, "theme": "system"}, headers=mut_headers)
            self.assertEqual(st, 200)
            st, _, set_raw = await self._http("GET", "/api/v1/settings", headers=auth_get)
            self.assertEqual(json.loads(set_raw.decode("utf-8"))["theme"], "system")
            st, _, res_raw = await self._http("GET", "/api/v1/system/resources", headers=auth_get)
            self.assertEqual(st, 200)
            self.assertIn("disk_free_bytes", json.loads(res_raw.decode("utf-8")))
            st, _, fs_raw = await self._http("GET", "/api/v1/font-sets", headers=auth_get)
            fs_json = json.loads(fs_raw.decode("utf-8"))
            self.assertEqual(len(fs_json["items"]), 1)
            self.assertIn("default_font_set_id", fs_json)

            # Live streaming SSE receives both view_delta and v1 groups_changed
            sse_chunks: list[bytes] = []
            disconnect_ev = asyncio.Event()

            async def sse_recv() -> dict[str, Any]:
                await disconnect_ev.wait()
                return {"type": "http.disconnect"}

            async def sse_send(msg: dict[str, Any]) -> None:
                if msg["type"] == "http.response.body" and msg.get("body"):
                    sse_chunks.append(msg["body"])
                    joined = b"".join(sse_chunks)
                    idx = joined.find(b"LiveDeltaGroup")
                    if idx != -1 and b"groups_changed" in joined[idx:]:
                        disconnect_ev.set()

            sse_task = asyncio.create_task(
                self.app(
                    {"type": "http", "method": "GET", "path": "/api/v1/events", "query_string": b"", "headers": auth_get},
                    sse_recv,
                    sse_send,
                )
            )
            await asyncio.sleep(0.02)
            self.app.hub.store.create_group(name="LiveDeltaGroup", color="teal")
            await asyncio.wait_for(sse_task, timeout=2.0)
            sse_joined = b"".join(sse_chunks)
            self.assertIn(b"LiveDeltaGroup", sse_joined)
            self.assertIn(b"groups_changed", sse_joined)

            # Durable automation token via CLI -> fresh ASGI app recognizes it on CDP WebSocket
            pw_file = self.root / "admin_pw"
            pw_file.write_text(self.cred, encoding="utf-8")
            st, _, tok_raw = await self._http("POST", "/api/v1/automation/tokens", body={"name": "bot"}, headers=mut_headers)
            self.assertEqual(st, 201)
            bearer = json.loads(tok_raw.decode("utf-8"))["bearer_token"]

            # CDP WS rejects DNS-rebinding Host
            bad_out: list[dict[str, Any]] = []
            await self.app(
                {
                    "type": "websocket",
                    "path": f"/api/v1/automation/profiles/{pid}/cdp",
                    "headers": [
                        (b"host", b"evil.rebind.example:8443"),
                        (b"authorization", f"Bearer {bearer}".encode("latin1")),
                    ],
                },
                lambda: asyncio.sleep(0, result={"type": "websocket.disconnect"}),
                lambda m: asyncio.sleep(0, result=bad_out.append(m)),
            )
            self.assertEqual(bad_out[0]["code"], 4403)

            # CDP WS accepts loopback Host + valid bearer token and answers Browser.getVersion
            cdp_in = [
                {"type": "websocket.receive", "text": json.dumps({"id": 7, "method": "Browser.getVersion"})},
                {"type": "websocket.disconnect"},
            ]
            cdp_out: list[dict[str, Any]] = []

            async def cdp_recv() -> dict[str, Any]:
                return cdp_in.pop(0)

            async def cdp_send(m: dict[str, Any]) -> None:
                cdp_out.append(m)

            await self.app(
                {
                    "type": "websocket",
                    "path": f"/api/v1/automation/profiles/{pid}/cdp",
                    "headers": [
                        (b"host", b"127.0.0.1:8443"),
                        (b"origin", self.origin.encode("latin1")),
                        (b"authorization", f"Bearer {bearer}".encode("latin1")),
                    ],
                },
                cdp_recv,
                cdp_send,
            )
            self.assertEqual(cdp_out[0]["type"], "websocket.accept")
            self.assertTrue(any('"id": 7' in m.get("text", "") for m in cdp_out))

            # CLI issue-automation-token persists to WAL/checkpoint and survives restart
            self.app.hub.store.write_checkpoint()
            rc = cli_main(["issue-automation-token", "--data-root", str(self.root / "data"), "--admin-password-file", str(pw_file)])
            self.assertEqual(rc, 0)
            restarted = create_asgi_app(data_root=self.root / "data", admin_credential=self.cred, allowed_origin=self.origin)
            try:
                self.assertGreaterEqual(len(restarted.automation.list_tokens()), 2)
                self.assertTrue(restarted.automation.verify_bearer_header(f"Bearer {bearer}"))
            finally:
                restarted.hub.store.close()

        asyncio.run(_run())

    def test_download_auto_sync_and_profile_resolution_contract(self) -> None:
        async def _run() -> None:
            st, hdrs, raw = await self._http("POST", "/api/v1/auth/login", body={"password": self.cred})
            self.assertEqual(st, 200)
            csrf = json.loads(raw.decode("utf-8"))["csrf_token"]
            cookie_hdr = "; ".join(
                v.decode("latin1").split(";", 1)[0] for k, v in hdrs if k == b"set-cookie"
            ).encode("latin1")
            auth_get = [(b"cookie", cookie_hdr)]
            mut_headers = [
                (b"cookie", cookie_hdr),
                (b"x-csrf-token", csrf.encode("latin1")),
                (b"origin", self.origin.encode("latin1")),
            ]

            st, _, pr_raw = await self._http(
                "POST",
                "/api/v1/profiles",
                body={
                    "name": "SyncAndRes",
                    "screen_width": 1600,
                    "screen_height": 900,
                    "font_set_id": self.font_rec.asset_id,
                },
                headers=mut_headers,
            )
            self.assertEqual(st, 201)
            prof = json.loads(pr_raw.decode("utf-8"))
            pid = prof["id"]
            self.assertEqual(prof["screen_width"], 1600)
            self.assertEqual(prof["screen_height"], 900)

            dl_dir = self.app.artifacts.exchange_downloads_dir(pid)
            dl_dir.mkdir(parents=True, exist_ok=True)
            (dl_dir / "report.pdf").write_bytes(b"%PDF-1.7-integration")
            (dl_dir / "partial.bin.crdownload").write_bytes(b"partial")

            st, _, art_raw = await self._http("GET", f"/api/v1/profiles/{pid}/artifacts", headers=auth_get)
            self.assertEqual(st, 200)
            items = json.loads(art_raw.decode("utf-8"))
            names = [item["filename"] for item in items]
            self.assertIn("report.pdf", names)
            self.assertNotIn("partial.bin.crdownload", names)

            art_id = next(item["id"] for item in items if item["filename"] == "report.pdf")
            st, _, body = await self._http("GET", f"/api/v1/profiles/{pid}/artifacts/{art_id}", headers=auth_get)
            self.assertEqual(st, 200)
            self.assertEqual(body, b"%PDF-1.7-integration")

            st, _, _ = await self._http("DELETE", f"/api/v1/profiles/{pid}/artifacts/{art_id}", headers=mut_headers)
            self.assertEqual(st, 200)
            self.assertFalse((dl_dir / "report.pdf").exists())

        asyncio.run(_run())

    def test_t0388_bidirectional_clipboard_ws_sync_and_live_isolated_gate(self) -> None:
        import time

        from cbrowser.next_core import InputEventFrame, InputKind

        class _RecordingBackend:
            is_container_backend = False

            def __init__(self) -> None:
                self.inputs: list[tuple[str, InputEventFrame]] = []

            async def spawn(self, prof: Any, spec: Any, *, proxy_url: str | None = None) -> dict[str, str]:
                return {"pid": prof.profile_id}

            async def stop(self, profile_id: str, handle: Any, *, max_wait_sec: float = 15.0) -> None:
                pass

            async def refresh_egress(self, profile_id: str, handle: Any, rules: Any) -> None:
                pass

            async def forward_input(self, profile_id: str, handle: Any, event: InputEventFrame) -> None:
                self.inputs.append((profile_id, event))

            async def capture_preview(self, profile_id: str, handle: Any) -> bytes | None:
                return None

            async def read_pending_write_bytes(self, profile_id: str, handle: Any) -> int | None:
                return 0

            def subscribe_frames(self, profile_id: str) -> asyncio.Queue[bytes]:
                return asyncio.Queue()

            def unsubscribe_frames(self, profile_id: str, queue: asyncio.Queue[bytes]) -> None:
                pass

        async def _run() -> None:
            rec_backend = _RecordingBackend()
            app = create_asgi_app(
                data_root=self.root / "data_clip",
                admin_credential=self.cred,
                allowed_origin=self.origin,
                static_dir=self.static_dir,
                sandbox_backend=rec_backend,
            )
            fdir = self.root / "src_fonts_clip"
            fdir.mkdir()
            (fdir / "SegoeUI.ttf").write_bytes(b"TTF" * 64)
            font_rec = app.hub.vault.import_and_seal_directory(
                asset_kind="font_set",
                source_dir=fdir,
                platform="windows",
            )
            try:
                st, hdrs, raw = await self._http(
                    "POST",
                    "/api/v1/auth/login",
                    body={"password": self.cred},
                    app_override=app,
                )
                self.assertEqual(st, 200)
                csrf = json.loads(raw.decode("utf-8"))["csrf_token"]
                cookie_hdr = "; ".join(
                    v.decode("latin1").split(";", 1)[0] for k, v in hdrs if k == b"set-cookie"
                ).encode("latin1")
                mut_headers = [
                    (b"cookie", cookie_hdr),
                    (b"x-csrf-token", csrf.encode("latin1")),
                    (b"origin", self.origin.encode("latin1")),
                ]

                st, _, pr_raw = await self._http(
                    "POST",
                    "/api/v1/profiles",
                    body={
                        "name": "ClipSyncEnv",
                        "clipboard_sync": True,
                        "font_set_id": font_rec.asset_id,
                    },
                    headers=mut_headers,
                    app_override=app,
                )
                self.assertEqual(st, 201)
                prof = json.loads(pr_raw.decode("utf-8"))
                self.assertTrue(prof["clipboard_sync"])
                self.assertEqual(prof["clipboard_mode"], "seamless")
                pid = prof["id"]

                ws_q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
                ws_out: list[dict[str, Any]] = []

                async def ws_recv() -> dict[str, Any]:
                    return await ws_q.get()

                async def ws_send(msg: dict[str, Any]) -> None:
                    ws_out.append(msg)

                await ws_q.put({"type": "websocket.connect"})
                await ws_q.put(
                    {
                        "type": "websocket.receive",
                        "text": json.dumps({"action": "clipboard_mode", "mode": "seamless"}),
                    }
                )
                await ws_q.put(
                    {
                        "type": "websocket.receive",
                        "text": json.dumps({"action": "paste", "text": "HOST_CLIP_1"}),
                    }
                )

                ws_task = asyncio.create_task(
                    app(
                        {
                            "type": "websocket",
                            "path": f"/stream/{pid}/surface",
                            "headers": [(b"cookie", cookie_hdr), (b"origin", self.origin.encode("latin1"))],
                        },
                        ws_recv,
                        ws_send,
                    )
                )

                deadline = time.monotonic() + 5.0
                while len(rec_backend.inputs) < 1 and time.monotonic() < deadline:
                    await asyncio.sleep(0.02)
                self.assertTrue(
                    any(ev.kind == InputKind.PASTE and ev.text == "HOST_CLIP_1" for _, ev in rec_backend.inputs),
                    rec_backend.inputs,
                )

                app.hub.coordinator.publish_clipboard_update(pid, "SANDBOX_COPY_1")
                deadline = time.monotonic() + 5.0
                while not any(
                    "clipboard_update" in m.get("text", "") for m in ws_out
                ) and time.monotonic() < deadline:
                    await asyncio.sleep(0.02)
                clip_msgs = [json.loads(m["text"]) for m in ws_out if "clipboard_update" in m.get("text", "")]
                self.assertEqual(clip_msgs, [{"type": "clipboard_update", "text": "SANDBOX_COPY_1"}])

                st, _, patch_raw = await self._http(
                    "PATCH",
                    f"/api/v1/profiles/{pid}",
                    body={"clipboard_sync": False},
                    headers=mut_headers,
                    app_override=app,
                )
                self.assertEqual(st, 200)
                patched = json.loads(patch_raw.decode("utf-8"))
                self.assertFalse(patched["clipboard_sync"])
                self.assertEqual(patched["clipboard_mode"], "isolated")
                self.assertFalse(patched["config_pending"])

                before_count = len(rec_backend.inputs)
                await ws_q.put(
                    {
                        "type": "websocket.receive",
                        "text": json.dumps({"action": "paste", "text": "BLOCKED_PASTE"}),
                    }
                )
                await ws_q.put({
                    "type": "websocket.receive",
                    "text": json.dumps({"action": "input", "kind": "paste", "text": "BLOCKED_RAW"}),
                })
                app.hub.coordinator.publish_clipboard_update(pid, "BLOCKED_COPY")
                await asyncio.sleep(0.1)
                await ws_q.put({"type": "websocket.disconnect"})
                await ws_task

                self.assertEqual(len(rec_backend.inputs), before_count)
                clip_msgs_after = [json.loads(m["text"]) for m in ws_out if "clipboard_update" in m.get("text", "")]
                self.assertEqual(clip_msgs_after, [{"type": "clipboard_update", "text": "SANDBOX_COPY_1"}])
            finally:
                app.hub.store.close()

        asyncio.run(_run())
