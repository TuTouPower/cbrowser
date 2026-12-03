"""Full end-to-end ASGI integration test driving SingleCoreControlHub over HTTP,
SSE view-delta streaming, and binary CBSF surface WebSocket frames.
"""

from __future__ import annotations

import asyncio
import base64
import json
import secrets
import tempfile
import unittest
from pathlib import Path
from typing import Any

from cbrowser.next_core import (
    create_asgi_app,
    decode_surface_packet,
)


class NextCoreAsgiLifecycleIntegrationTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.cred = f"adm_{secrets.token_urlsafe(12)}"
        self.origin = "https://127.0.0.1:56661"
        self.app = create_asgi_app(
            data_root=self.root / "data",
            admin_credential=self.cred,
            allowed_origin=self.origin,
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
        body: dict[str, Any] | None = None,
        headers: list[tuple[bytes, bytes]] | None = None,
    ) -> tuple[int, list[tuple[bytes, bytes]], bytes]:
        raw = json.dumps(body).encode("utf-8") if body is not None else b""
        req_q = [{"type": "http.request", "body": raw, "more_body": False}]
        sent: list[dict[str, Any]] = []

        async def receive() -> dict[str, Any]:
            return req_q.pop(0) if req_q else {"type": "http.disconnect"}

        async def send(msg: dict[str, Any]) -> None:
            sent.append(msg)

        await self.app(
            {
                "type": "http",
                "method": method,
                "path": path,
                "query_string": b"",
                "headers": headers or [],
            },
            receive,
            send,
        )
        start = next(m for m in sent if m["type"] == "http.response.start")
        out = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
        return int(start["status"]), list(start["headers"]), out

    def test_full_http_sse_and_binary_surface_websocket_lifecycle(self) -> None:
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

            # 1. Create proxy from shorthand URL & run probe intent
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

            # 2. Create profile with mismatched zh-CN locale on US proxy -> align in 1 click
            st, _, prof_raw = await self._http(
                "POST",
                "/api/v1/profiles",
                body={
                    "name": "Storefront-1",
                    "proxy_id": proxy_id,
                    "locale": "zh-CN",
                    "include_cjk_fonts": True,
                    "font_set_id": self.font_rec.asset_id,
                },
                headers=mut_headers,
            )
            self.assertEqual(st, 201)
            prof_created = json.loads(prof_raw.decode("utf-8"))
            self.assertFalse(prof_created["identity_guard"]["consistent"])
            pid = prof_created["profile_id"]

            st, _, aligned_raw = await self._http(
                "POST",
                f"/api/v1/profiles/{pid}/align-identity",
                headers=mut_headers,
            )
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(aligned_raw.decode("utf-8"))["locale"], "en-US")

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
                headers=[(b"cookie", cookie_hdr)],
            )
            self.assertEqual(st, 200)
            self.assertIn(b"event: view_delta", sse_bytes)
            self.assertIn(b"event: intent_progress", sse_bytes)

        asyncio.run(_run())
