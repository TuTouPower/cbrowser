"""t0177 integration tests: loopback-fenced, token-authenticated streamed import API."""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from cbrowser.next_core import create_asgi_app
from cbrowser.next_core.chrome_import import TypeOutcome, encode_bundle

HEADER = {
    "format": "cbrowser.chrome-import",
    "version": 1,
    "source": {
        "browser": "chrome",
        "profile_identifier": "Default",
        "platform": "macos",
        "chrome_version": "158.0.8127.108",
    },
}


class FakeInjector:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    async def apply(self, profile_id: str, record_type: str, records):
        outcome = TypeOutcome()
        for record in records:
            self.calls.append((record_type, record))
            outcome.ok()
        return outcome


class ChromeImportApiIntegrationTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.cred = "admin_pass_t0177"
        self.origin = "http://127.0.0.1:56661"
        self.injector = FakeInjector()
        self.app = create_asgi_app(
            data_root=self.root / "data",
            admin_credential=self.cred,
            allowed_origin=self.origin,
            container_mode=True,
            import_port=56662,
            import_injector=self.injector,
        )
        fonts = self.root / "fonts"
        fonts.mkdir()
        (fonts / "Mac.ttf").write_bytes(b"TTF" * 4)
        self.font = self.app.hub.vault.import_and_seal_directory(
            asset_kind="font_set", source_dir=fonts, platform="macos"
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
        raw_body: bytes | None = None,
        chunks: list[bytes] | None = None,
        headers: list[tuple[bytes, bytes]] | None = None,
        client: tuple[str, int] | None = ("127.0.0.1", 54321),
        server: tuple[str, int] | None = ("127.0.0.1", 56662),
        app_override: Any = None,
    ) -> tuple[int, dict[bytes, list[bytes]], bytes]:
        if chunks is None:
            raw = raw_body if raw_body is not None else (
                json.dumps(body).encode("utf-8") if body is not None else b""
            )
            queue = [{"type": "http.request", "body": raw, "more_body": False}]
        else:
            queue = [
                {"type": "http.request", "body": chunk, "more_body": idx < len(chunks) - 1}
                for idx, chunk in enumerate(chunks)
            ]
        sent: list[dict[str, Any]] = []

        async def receive() -> dict[str, Any]:
            return queue.pop(0) if queue else {"type": "http.disconnect"}

        async def send(msg: dict[str, Any]) -> None:
            sent.append(msg)

        scope: dict[str, Any] = {
            "type": "http",
            "method": method,
            "path": path,
            "query_string": query_string,
            "headers": headers or [],
        }
        if client is not None:
            scope["client"] = client
        if server is not None:
            scope["server"] = server
        await (app_override or self.app)(scope, receive, send)
        start = next(m for m in sent if m["type"] == "http.response.start")
        hdrs: dict[bytes, list[bytes]] = {}
        for k, v in start["headers"]:
            hdrs.setdefault(k, []).append(v)
        out = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
        return int(start["status"]), hdrs, out

    async def _login(self) -> tuple[str, str]:
        status, headers, raw = await self._http("POST", "/api/v1/auth/login", body={"password": self.cred})
        self.assertEqual(status, 200)
        csrf = json.loads(raw.decode("utf-8"))["csrf_token"]
        cookie = "; ".join(v.decode("latin1").split(";", 1)[0] for v in headers[b"set-cookie"])
        return cookie, csrf

    def _admin_headers(self, cookie: str, csrf: str) -> list[tuple[bytes, bytes]]:
        return [
            (b"cookie", cookie.encode("latin1")),
            (b"x-csrf-token", csrf.encode("latin1")),
            (b"origin", self.origin.encode("latin1")),
            (b"host", b"127.0.0.1:56661"),
        ]

    def test_streamed_token_import_and_one_time_replay_rejection(self) -> None:
        async def _run() -> None:
            cookie, csrf = await self._login()
            headers = self._admin_headers(cookie, csrf)
            status, _, raw = await self._http("POST", "/api/v1/import-tokens", headers=headers)
            self.assertEqual(status, 201)
            token = json.loads(raw.decode("utf-8"))["token"]

            records = [
                {"type": "cookies", "data": {"host_key": ".example.test", "name": "sid", "value": "cookie-secret"}},
                {"type": "bookmarks", "data": {"url": "https://example.test/a", "title": "A"}},
                {"type": "local_storage", "data": {"origin": "https://example.test", "key": "k", "value": "v"}},
                {"type": "indexed_db", "data": {"origin": "https://example.test", "name": "db", "store": "s", "records": [{"id": 1}]}},
            ]
            bundle = encode_bundle(HEADER, records)
            status, _, raw = await self._http(
                "POST",
                "/api/v1/import-jobs",
                query_string=b"target=new&direct_egress_confirmed=1",
                raw_body=bundle,
                headers=[(b"x-import-token", token.encode("latin1")), (b"host", b"127.0.0.1:56661")],
            )
            self.assertEqual(status, 201, raw)
            job = json.loads(raw.decode("utf-8"))
            self.assertEqual(job["status"], "complete")
            self.assertEqual(job["profile_id"], self.app.hub.store.profiles[job["profile_id"]].profile_id)
            self.assertEqual({k for k, v in job["report"]["types"].items() if v["imported"]}, {"cookies", "bookmarks", "local_storage", "indexed_db"})
            self.assertTrue(self.app.hub.store.get_import_binding(job["profile_id"]))
            self.assertEqual([], self.app.artifacts.list_for_profile(job["profile_id"]))

            # One-time token cannot be replayed.
            status2, _, _ = await self._http(
                "POST",
                "/api/v1/import-jobs",
                query_string=b"target=new&direct_egress_confirmed=1",
                raw_body=bundle,
                headers=[(b"x-import-token", token.encode("latin1")), (b"host", b"127.0.0.1:56661")],
            )
            self.assertEqual(status2, 403)

            # Binding endpoint works and unbind keeps the profile.
            status3, _, binding_raw = await self._http(
                "GET", f"/api/v1/profiles/{job['profile_id']}/import-binding", headers=headers
            )
            self.assertEqual(status3, 200)
            self.assertEqual(json.loads(binding_raw.decode("utf-8"))["profile_identifier"], "Default")
            status4, _, _ = await self._http(
                "DELETE", f"/api/v1/profiles/{job['profile_id']}/import-binding", headers=headers
            )
            self.assertEqual(status4, 200)
            self.assertIsNone(self.app.hub.store.get_import_binding(job["profile_id"]))
            self.assertIn(job["profile_id"], self.app.hub.store.profiles)

        asyncio.run(_run())

    def test_container_topology_loopback_host_contract(self) -> None:
        async def _run() -> None:
            cookie, csrf = await self._login()
            headers = self._admin_headers(cookie, csrf)
            bundle = encode_bundle(HEADER, [{"type": "bookmarks", "data": {"url": "https://a.test"}}])

            # Published-port topology: the container peer is the bridge gateway
            # even for host-loopback clients, so peer IP must not decide import
            # reachability (f0021). Loopback Host + import port + admin is enough.
            status, _, raw = await self._http(
                "POST",
                "/api/v1/import-jobs",
                query_string=b"target=new&direct_egress_confirmed=1",
                raw_body=bundle,
                client=("172.17.0.1", 5000),
                headers=headers,
            )
            self.assertEqual(status, 201, raw)

            # LAN Host is rejected even though the request is authenticated.
            status_lan, _, _ = await self._http(
                "POST",
                "/api/v1/import-jobs",
                query_string=b"target=new&direct_egress_confirmed=1",
                raw_body=bundle,
                client=("172.17.0.1", 5000),
                headers=[
                    (b"cookie", headers[0][1]),
                    (b"x-csrf-token", headers[1][1]),
                    (b"origin", self.origin.encode("latin1")),
                    (b"host", b"192.168.1.10:56662"),
                ],
            )
            self.assertEqual(status_lan, 403)

            # The main admin listener never accepts bundle submissions.
            status_main, _, _ = await self._http(
                "POST",
                "/api/v1/import-jobs",
                query_string=b"target=new&direct_egress_confirmed=1",
                raw_body=bundle,
                headers=headers,
                server=("127.0.0.1", 56661),
            )
            self.assertEqual(status_main, 403)
        asyncio.run(_run())

    def test_import_listener_port_and_missing_host_rejected(self) -> None:
        async def _run() -> None:
            cookie, csrf = await self._login()
            headers = self._admin_headers(cookie, csrf)
            bundle = encode_bundle(
                HEADER, [{"type": "bookmarks", "data": {"url": "https://a.test"}}]
            )

            # (a) The main listener port must not expose the import surface.
            status_main, _, _ = await self._http(
                "POST",
                "/api/v1/import-jobs",
                query_string=b"target=new&direct_egress_confirmed=1",
                raw_body=bundle,
                headers=headers,
                server=("127.0.0.1", 56661),
            )
            self.assertEqual(status_main, 403)

            # (b) A missing Host is rejected rather than silently allowed.
            status_nohost, _, _ = await self._http(
                "POST",
                "/api/v1/import-jobs",
                query_string=b"target=new&direct_egress_confirmed=1",
                raw_body=bundle,
                headers=[
                    (b"cookie", headers[0][1]),
                    (b"x-csrf-token", headers[1][1]),
                    (b"origin", self.origin.encode("latin1")),
                ],
            )
            self.assertEqual(status_nohost, 403)

            # (c) A LAN Host is rejected.
            status_lan, _, _ = await self._http(
                "POST",
                "/api/v1/import-jobs",
                query_string=b"target=new&direct_egress_confirmed=1",
                raw_body=bundle,
                headers=[
                    (b"cookie", headers[0][1]),
                    (b"x-csrf-token", headers[1][1]),
                    (b"origin", self.origin.encode("latin1")),
                    (b"host", b"192.168.1.10:56662"),
                ],
            )
            self.assertEqual(status_lan, 403)

            # Import port + loopback Host is accepted (peer IP is irrelevant).

            status_ok, _, raw = await self._http(
                "POST",
                "/api/v1/import-jobs",
                query_string=b"target=new&direct_egress_confirmed=1",
                raw_body=bundle,
                headers=headers,
            )
            self.assertEqual(status_ok, 201, raw)

        asyncio.run(_run())

    def test_admin_import_control_plane_lives_on_main_origin(self) -> None:
        """Token mint + job/binding views are same-origin admin API (f0020).

        The web UI never posts the bundle itself: it mints a one-time command
        on the main origin, and the native host exporter submits it on the
        loopback-only import port.
        """

        async def _run() -> None:
            main = ("127.0.0.1", 56661)

            # Unauthenticated token mint is rejected on the main origin.
            status, _, _ = await self._http(
                "POST", "/api/v1/import-tokens", server=main
            )
            self.assertIn(status, {401, 403})

            cookie, csrf = await self._login()
            headers = self._admin_headers(cookie, csrf)

            status, _, token_raw = await self._http(
                "POST", "/api/v1/import-tokens", headers=headers, server=main
            )
            self.assertEqual(status, 201)
            token = json.loads(token_raw.decode("utf-8"))["token"]

            # Job and binding views are same-origin admin reads.
            status_jobs, _, jobs_raw = await self._http(
                "GET", "/api/v1/import-jobs", headers=headers, server=main
            )
            self.assertEqual(status_jobs, 200)
            self.assertEqual(json.loads(jobs_raw.decode("utf-8")), {"items": []})
            status_bindings, _, binding_raw = await self._http(
                "GET", "/api/v1/import-bindings", headers=headers, server=main
            )
            self.assertEqual(status_bindings, 200)
            self.assertEqual(json.loads(binding_raw.decode("utf-8")), {"items": []})

            # The one-time token is submit-only and cannot read the admin views.
            status_token_read, _, _ = await self._http(
                "GET",
                "/api/v1/import-jobs",
                headers=[(b"x-import-token", token.encode("latin1"))],
                server=main,
            )
            self.assertIn(status_token_read, {401, 403})

        asyncio.run(_run())

    def test_csrf_negative_and_token_scope(self) -> None:
        async def _run() -> None:
            cookie, csrf = await self._login()
            bundle = encode_bundle(HEADER, [{"type": "bookmarks", "data": {"url": "https://a.test"}}])
            # Valid session cookie but missing CSRF must be rejected.
            status, _, _ = await self._http(
                "POST",
                "/api/v1/import-jobs",
                query_string=b"target=new&direct_egress_confirmed=1",
                raw_body=bundle,
                headers=[
                    (b"cookie", cookie.encode("latin1")),
                    (b"origin", self.origin.encode("latin1")),
                    (b"host", b"localhost:56661"),
                ],
            )
            self.assertEqual(status, 403)

            admin_headers = self._admin_headers(cookie, csrf)
            _, _, token_raw = await self._http("POST", "/api/v1/import-tokens", headers=admin_headers)
            token = json.loads(token_raw.decode("utf-8"))["token"]
            token_headers = [(b"x-import-token", token.encode("latin1")), (b"host", b"localhost:56661")]

            # Token is submit-only: read/list endpoints reject it.
            status_get, _, _ = await self._http(
                "GET", "/api/v1/import-jobs", headers=token_headers
            )
            self.assertIn(status_get, {401, 403})

            # Token is consumed before bundle validation, so a failed attempt burns it.
            bad = encode_bundle({**HEADER, "version": 99}, [])
            status_bad, _, _ = await self._http(
                "POST",
                "/api/v1/import-jobs",
                query_string=b"target=new&direct_egress_confirmed=1",
                raw_body=bad,
                headers=token_headers,
            )
            self.assertEqual(status_bad, 422)
            status_reuse, _, _ = await self._http(
                "POST",
                "/api/v1/import-jobs",
                query_string=b"target=new&direct_egress_confirmed=1",
                raw_body=bundle,
                headers=token_headers,
            )
            self.assertEqual(status_reuse, 403)

            # Concurrent replay of a fresh token admits at most one submission.
            _, _, token2_raw = await self._http("POST", "/api/v1/import-tokens", headers=admin_headers)
            token2 = json.loads(token2_raw.decode("utf-8"))["token"]
            h2 = [(b"x-import-token", token2.encode("latin1")), (b"host", b"localhost:56661")]
            responses = await asyncio.gather(
                self._http(
                    "POST", "/api/v1/import-jobs",
                    query_string=b"target=new&direct_egress_confirmed=1",
                    raw_body=bundle, headers=h2,
                ),
                self._http(
                    "POST", "/api/v1/import-jobs",
                    query_string=b"target=new&direct_egress_confirmed=1",
                    raw_body=bundle, headers=h2,
                ),
            )
            self.assertEqual(sorted(status for status, _, _ in responses), [201, 403])
        asyncio.run(_run())

    def test_large_bundle_is_streamed_in_chunks(self) -> None:
        async def _run() -> None:
            cookie, csrf = await self._login()
            headers = self._admin_headers(cookie, csrf)
            records = [
                {"type": "local_storage", "data": {"origin": "https://bulk.test", "key": f"k{i}", "value": "v" * 64}}
                for i in range(4000)
            ]
            bundle = encode_bundle(HEADER, records)
            self.assertGreater(len(bundle), 400_000)
            chunks = [bundle[i : i + 4096] for i in range(0, len(bundle), 4096)]
            status, _, raw = await self._http(
                "POST",
                "/api/v1/import-jobs",
                query_string=b"target=new&direct_egress_confirmed=1",
                chunks=chunks,
                headers=headers,
            )
            self.assertEqual(status, 201, raw)
            job = json.loads(raw.decode("utf-8"))
            self.assertEqual(job["status"], "complete")
            self.assertEqual(job["report"]["types"]["local_storage"]["imported"], 4000)
            self.assertEqual(len(self.injector.calls), 4000)
            uploads = self.root / "data" / "imports" / "uploads"
            self.assertEqual(list(uploads.iterdir()), [])

        asyncio.run(_run())

    def test_cancel_endpoint_releases_fence_and_staging(self) -> None:
        async def _run() -> None:
            cookie, csrf = await self._login()
            headers = self._admin_headers(cookie, csrf)
            profile = self.app.hub.store.create_profile(
                name="CancelApi", fingerprint_platform="macos", font_set_id=self.font.asset_id
            )
            block = asyncio.Event()
            started = asyncio.Event()

            class BlockingInjector:
                async def apply(self, profile_id, record_type, records):
                    started.set()
                    await block.wait()
                    return TypeOutcome()

            self.app.hub.import_engine.injector = BlockingInjector()
            bundle = encode_bundle(
                HEADER,
                [{"type": "local_storage", "data": {"origin": "https://a.test", "key": "k", "value": "v"}}],
            )
            submit = asyncio.create_task(
                self._http(
                    "POST",
                    "/api/v1/import-jobs",
                    query_string=f"target=existing&profile_id={profile.profile_id}".encode(),
                    raw_body=bundle,
                    headers=headers,
                )
            )
            await asyncio.wait_for(started.wait(), timeout=2)
            job_id = next(iter(self.app.hub.import_engine._jobs))
            status, _, _ = await self._http(
                "POST", f"/api/v1/import-jobs/{job_id}/cancel", headers=headers
            )
            self.assertEqual(status, 200)
            block.set()
            submit_status, _, raw = await asyncio.wait_for(submit, timeout=5)
            self.assertEqual(submit_status, 201)
            job = json.loads(raw.decode("utf-8"))
            self.assertEqual(job["status"], "cancelled")
            self.assertIsNone(self.app.hub.store.get_import_binding(profile.profile_id))
            self.assertEqual(list(self.app.hub.import_engine.workspace_root.iterdir()), [])

        asyncio.run(_run())

    def test_delete_and_reset_rejected_while_import_fenced(self) -> None:
        async def _run() -> None:
            cookie, csrf = await self._login()
            headers = self._admin_headers(cookie, csrf)
            profile = self.app.hub.store.create_profile(
                name="FencedCrud", fingerprint_platform="macos", font_set_id=self.font.asset_id
            )
            block = asyncio.Event()
            started = asyncio.Event()

            class BlockingInjector:
                async def apply(self, profile_id, record_type, records):
                    started.set()
                    await block.wait()
                    return TypeOutcome()

            self.app.hub.import_engine.injector = BlockingInjector()
            submit = asyncio.create_task(
                self._http(
                    "POST",
                    "/api/v1/import-jobs",
                    query_string=f"target=existing&profile_id={profile.profile_id}".encode(),
                    raw_body=encode_bundle(
                        HEADER,
                        [{"type": "local_storage", "data": {"origin": "https://a.test", "key": "k", "value": "v"}}],
                    ),
                    headers=headers,
                )
            )
            await asyncio.wait_for(started.wait(), timeout=2)
            reset_status, _, _ = await self._http(
                "POST", f"/api/v1/profiles/{profile.profile_id}/reset", headers=headers
            )
            self.assertEqual(reset_status, 409)
            delete_status, _, _ = await self._http(
                "DELETE", f"/api/v1/profiles/{profile.profile_id}", headers=headers
            )
            self.assertEqual(delete_status, 409)
            batch_status, _, _ = await self._http(
                "POST",
                "/api/v1/profile-deletions",
                body={"profile_ids": [profile.profile_id]},
                headers=headers,
            )
            self.assertEqual(batch_status, 409)
            block.set()
            await asyncio.wait_for(submit, timeout=5)
            self.assertIn(profile.profile_id, self.app.hub.store.profiles)

        asyncio.run(_run())

    def test_existing_target_and_font_set_missing_rejection(self) -> None:
        async def _run() -> None:
            cookie, csrf = await self._login()
            headers = self._admin_headers(cookie, csrf)
            status, _, raw = await self._http(
                "POST",
                "/api/v1/profiles",
                body={"name": "Existing", "font_set_id": self.font.asset_id},
                headers=headers,
            )
            self.assertEqual(status, 201)
            pid = json.loads(raw.decode("utf-8"))["profile_id"]
            bundle = encode_bundle(
                HEADER,
                [
                    {"type": "cookies", "data": {"host_key": "a.test", "name": "n", "value": "v"}},
                    {"type": "bookmarks", "data": {"url": "https://a.test"}},
                ],
            )
            status2, _, raw2 = await self._http(
                "POST",
                "/api/v1/import-jobs",
                query_string=f"target=existing&profile_id={pid}&idempotency_key=api-idem".encode(),
                raw_body=bundle,
                headers=headers,
            )
            self.assertEqual(status2, 201, raw2)
            job = json.loads(raw2.decode("utf-8"))
            self.assertEqual(job["status"], "complete")
            self.assertEqual(job["report"]["restore_point_id"] is not None, True)
            self.assertIn("cookies", {call[0] for call in self.injector.calls})

            # Same idempotency key returns the same job and does not duplicate the binding.
            status3, _, raw3 = await self._http(
                "POST",
                "/api/v1/import-jobs",
                query_string=f"target=existing&profile_id={pid}&idempotency_key=api-idem".encode(),
                raw_body=bundle,
                headers=headers,
            )
            self.assertEqual(status3, 201)
            self.assertEqual(json.loads(raw3.decode("utf-8"))["job_id"], job["job_id"])
            self.assertEqual(len(self.app.hub.store.import_bindings), 1)

            # A fresh app without sealed fonts must reject a container new-profile import.
            app2 = create_asgi_app(
                data_root=self.root / "data2",
                admin_credential=self.cred,
                allowed_origin=self.origin,
                container_mode=True,
                import_port=56662,
                import_injector=FakeInjector(),
            )
            try:
                _, rec = app2.hub.login(self.cred)
                h2 = [
                    (b"cookie", f"cbrowser_session={rec['session_token']}".encode("latin1")),
                    (b"x-csrf-token", rec["csrf_token"].encode("latin1")),
                    (b"origin", self.origin.encode("latin1")),
                    (b"host", b"127.0.0.1:56661"),
                ]
                status4, _, raw4 = await self._http(
                    "POST",
                    "/api/v1/import-jobs",
                    query_string=b"target=new&direct_egress_confirmed=1",
                    raw_body=encode_bundle(HEADER, [{"type": "bookmarks", "data": {"url": "https://a.test"}}]),
                    headers=h2,
                    app_override=app2,
                )
                self.assertEqual(status4, 201)
                body = json.loads(raw4.decode("utf-8"))
                self.assertEqual(body["status"], "failed")
                self.assertEqual(body["error"], "font_set_unavailable")
            finally:
                app2.hub.store.close()

        asyncio.run(_run())

    def test_compose_publishes_import_port_on_host_loopback_only(self) -> None:
        compose = (Path(__file__).resolve().parents[2] / "compose.core.yaml").read_text(
            encoding="utf-8"
        )
        # Reachability is the loopback-only publish, not a peer-IP gate.
        self.assertIn(
            '"127.0.0.1:${CBROWSER_IMPORT_PORT:-56662}:${CBROWSER_IMPORT_PORT:-56662}"',
            compose,
        )
        self.assertNotIn('CBROWSER_BIND_ADDR: "${CBROWSER_BIND_ADDR:-0.0.0.0}"', compose)


if __name__ == "__main__":
    unittest.main()
