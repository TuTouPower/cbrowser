"""Integration tests for t0395 background download auto-sync and profile resolution under ASGI lifespan."""

from __future__ import annotations

import asyncio
import json
import secrets
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any

from cbrowser.next_core import create_asgi_app


class TestT0395DownloadLifecycleIntegration(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.cred = f"adm_{secrets.token_urlsafe(12)}"
        self.origin = "https://127.0.0.1:56661"
        self.static_dir = self.root / "static"
        self.static_dir.mkdir()
        (self.static_dir / "index.html").write_text("<!doctype html><html><body>ok</body></html>", encoding="utf-8")

        self.app = create_asgi_app(
            data_root=self.root / "data",
            admin_credential=self.cred,
            allowed_origin=self.origin,
            static_dir=self.static_dir,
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

        req_headers = list(headers or [])
        if body is not None:
            req_headers.append((b"content-type", b"application/json"))
        await self.app(
            {
                "type": "http",
                "method": method,
                "path": path,
                "query_string": b"",
                "headers": req_headers,
                "server": ("127.0.0.1", 56661),
            },
            receive,
            send,
        )
        start = next(m for m in sent if m["type"] == "http.response.start")
        payload = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
        return int(start["status"]), list(start["headers"]), payload

    def test_t0395_background_download_auto_sync_and_profile_resolution_contract(self) -> None:
        async def _run() -> None:
            in_q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
            out_q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
            await in_q.put({"type": "lifespan.startup"})
            lifespan_task = asyncio.create_task(self.app({"type": "lifespan"}, in_q.get, out_q.put))
            started = await asyncio.wait_for(out_q.get(), timeout=5.0)
            self.assertEqual(started["type"], "lifespan.startup.complete")
            _, sub_q = self.app.hub.subscribe_sse()
            try:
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

                saw_sse = False
                deadline = time.monotonic() + 3.0
                while time.monotonic() < deadline:
                    try:
                        frame = await asyncio.wait_for(sub_q.get(), timeout=0.2)
                        if "event: pending_downloads_changed" in frame and pid in frame:
                            saw_sse = True
                            break
                    except TimeoutError:
                        pass
                self.assertTrue(saw_sse)

                st, _, art_raw = await self._http("GET", f"/api/v1/profiles/{pid}/artifacts", headers=auth_get)
                self.assertEqual(st, 200)
                self.assertEqual(json.loads(art_raw.decode("utf-8")), [])

                st, _, pending_raw = await self._http("GET", "/api/v1/pending-downloads", headers=auth_get)
                self.assertEqual(st, 200)
                items = json.loads(pending_raw.decode("utf-8"))
                names = [item["filename"] for item in items]
                self.assertIn("report.pdf", names)
                self.assertNotIn("partial.bin.crdownload", names)

                did = next(item["id"] for item in items if item["filename"] == "report.pdf")
                st, _, claim_raw = await self._http(
                    "POST", f"/api/v1/pending-downloads/{did}/claim", headers=mut_headers
                )
                self.assertEqual(st, 200)
                token = json.loads(claim_raw.decode("utf-8"))["claim_token"]
                claim_headers = mut_headers + [(b"x-download-claim", token.encode("latin1"))]
                st, _, body = await self._http(
                    "GET", f"/api/v1/pending-downloads/{did}/content", headers=claim_headers
                )
                self.assertEqual(st, 200)
                self.assertEqual(body, b"%PDF-1.7-integration")
                st, _, _ = await self._http(
                    "POST", f"/api/v1/pending-downloads/{did}/ack", headers=claim_headers
                )
                self.assertEqual(st, 200)
                self.assertFalse((dl_dir / "report.pdf").exists())
            finally:
                self.app.hub.unsubscribe_sse(sub_q)
                await in_q.put({"type": "lifespan.shutdown"})
                done = await asyncio.wait_for(out_q.get(), timeout=5.0)
                self.assertEqual(done["type"], "lifespan.shutdown.complete")
                await asyncio.wait_for(lifespan_task, timeout=5.0)

        asyncio.run(_run())
