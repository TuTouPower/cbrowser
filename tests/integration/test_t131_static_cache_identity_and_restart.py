"""t131 integration & migration tests:
- AC-001: Single-core static hosting GET/HEAD, immutable /assets/*, no-cache + ETag + 304 on SPA/HTML.
- AC-002: Profile domain/API/checkpoint purification (no geoip, include_cjk_fonts, identity_guard, align-identity),
  lossless AuthoritativeStateStore checkpoint & WAL migration, and locale-driven sandbox CJK fontconfig.
- AC-003: Authoritative inferred_timezone on proxy responses.
- AC-005: Server-owned atomic POST /api/v1/profiles/{id}/restart endpoint (auth/CSRF/Origin guarded,
  running -> stop+start new instance with latest config_version, stopped/sleeping -> start).
"""

from __future__ import annotations

import asyncio
import json
import secrets
import tempfile
import unittest
import zlib
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

from cbrowser.next_core import AuthoritativeStateStore, create_asgi_app
from cbrowser.next_core.docker_backend import DockerSandboxBackend
from cbrowser.next_core.sandbox_zygote import (
    EgressRuleSet,
    SandboxRuntimeSpec,
)


def _wal_line(seq: int, op: str, payload: dict[str, Any]) -> bytes:
    frame = {"seq": seq, "op": op, "payload": payload}
    body = json.dumps(frame, ensure_ascii=False, sort_keys=True).encode("utf-8")
    envelope = {
        "crc32": zlib.crc32(body) & 0xFFFFFFFF,
        "frame": frame,
    }
    return json.dumps(envelope, ensure_ascii=False, sort_keys=True).encode("utf-8") + b"\n"


class T131StaticCacheIdentityAndRestartTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.cred = f"adm_{secrets.token_urlsafe(12)}"
        self.origin = "http://127.0.0.1:56661"
        self.static_dir = self.root / "static"
        (self.static_dir / "assets").mkdir(parents=True)
        (self.static_dir / "index.html").write_text(
            "<!doctype html><html><body>t131-index-v1</body></html>",
            encoding="utf-8",
        )
        (self.static_dir / "assets" / "index-EWNmSXuq.js").write_text(
            "console.info('immutable-bundle');",
            encoding="utf-8",
        )
        (self.static_dir / "theme_boot.js").write_text(
            "void 0;",
            encoding="utf-8",
        )

        async def _stub_fetch(proxy_url: str, _echo_url: str) -> tuple[int, str]:
            if "21001" in proxy_url:
                return 200, "1.1.1.1\n"
            return 200, "93.184.216.34\n"

        def _stub_geo(ip: str) -> tuple[str, str, str | None]:
            if ip == "1.1.1.1":
                return "JP", "Japan", "Tokyo"
            return "US", "United States", "New York"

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
        body: dict[str, Any] | None = None,
        headers: list[tuple[bytes, bytes]] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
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
        raw_hdrs = list(start.get("headers", []))
        resp_headers = {
            k.decode("latin1").lower(): v.decode("latin1")
            for k, v in raw_hdrs
        }
        cookies = "; ".join(
            v.decode("latin1").split(";", 1)[0]
            for k, v in raw_hdrs
            if k.lower() == b"set-cookie"
        )
        if cookies:
            resp_headers["_cookies"] = cookies
        resp_body = b"".join(
            m.get("body", b"") for m in sent if m["type"] == "http.response.body"
        )
        return int(start["status"]), resp_headers, resp_body

    async def _login_headers(self) -> list[tuple[bytes, bytes]]:
        status, hdrs, raw = await self._http(
            "POST",
            "/api/v1/auth/login",
            body={"password": self.cred},
            headers=[(b"origin", self.origin.encode("latin1"))],
        )
        self.assertEqual(status, 200)
        csrf = json.loads(raw.decode("utf-8"))["csrf_token"]
        return [
            (b"cookie", hdrs["_cookies"].encode("latin1")),
            (b"x-csrf-token", csrf.encode("latin1")),
            (b"origin", self.origin.encode("latin1")),
        ]

    def test_ac001_static_hosting_cache_control_head_and_etag_304(self) -> None:
        async def _scenario() -> None:
            # 1. GET / and SPA fallback routes emit no-cache + ETag
            for route in ("/", "/index.html", "/environments", "/session/prf_demo"):
                st, hdrs, raw = await self._http("GET", route)
                self.assertEqual(st, 200, route)
                self.assertEqual(hdrs.get("cache-control"), "no-cache, must-revalidate", route)
                etag = hdrs.get("etag")
                self.assertTrue(etag and etag.startswith('"'), route)
                self.assertIn(b"t131-index-v1", raw)

                # Conditional request with matching ETag returns 304 with empty body
                st_304, hdrs_304, raw_304 = await self._http(
                    "GET",
                    route,
                    headers=[(b"if-none-match", etag.encode("latin1"))],
                )
                self.assertEqual(st_304, 304, route)
                self.assertEqual(raw_304, b"", route)
                self.assertEqual(hdrs_304.get("etag"), etag, route)

            # 2. HEAD / returns 200 (never 401) and empty body with cache headers
            st_head, hdrs_head, raw_head = await self._http("HEAD", "/")
            self.assertEqual(st_head, 200)
            self.assertEqual(raw_head, b"")
            self.assertEqual(hdrs_head.get("cache-control"), "no-cache, must-revalidate")
            self.assertTrue(hdrs_head.get("etag"))

            # 3. Fingerprinted /assets/* returns immutable 1-year Cache-Control on GET and HEAD
            st_asset, hdrs_asset, raw_asset = await self._http("GET", "/assets/index-EWNmSXuq.js")
            self.assertEqual(st_asset, 200)
            self.assertEqual(
                hdrs_asset.get("cache-control"),
                "public, max-age=31536000, immutable",
            )
            self.assertIn(b"immutable-bundle", raw_asset)

            st_asset_head, hdrs_asset_head, raw_asset_head = await self._http(
                "HEAD", "/assets/index-EWNmSXuq.js"
            )
            self.assertEqual(st_asset_head, 200)
            self.assertEqual(raw_asset_head, b"")
            self.assertEqual(
                hdrs_asset_head.get("cache-control"),
                "public, max-age=31536000, immutable",
            )

            # 4. Non-hashed root asset gets no-cache; mismatched ETag returns 200; missing asset returns 404
            st_boot, hdrs_boot, _ = await self._http("GET", "/theme_boot.js")
            self.assertEqual(st_boot, 200)
            self.assertEqual(hdrs_boot.get("cache-control"), "no-cache, must-revalidate")
            st_miss_etag, _, _ = await self._http(
                "GET", "/theme_boot.js", headers=[(b"if-none-match", b'"stale-etag"')]
            )
            self.assertEqual(st_miss_etag, 200)
            st_404_get, _, raw_404_get = await self._http("GET", "/assets/missing-chunk.js")
            self.assertEqual(st_404_get, 404)
            self.assertEqual(raw_404_get, b"Not Found")
            st_404_head, _, raw_404_head = await self._http("HEAD", "/assets/missing-chunk.js")
            self.assertEqual(st_404_head, 404)
            self.assertEqual(raw_404_head, b"")

        asyncio.run(_scenario())

    def test_ac002_legacy_checkpoint_and_wal_lossless_migration_and_api_purity(self) -> None:
        state_dir = self.root / "legacy_state"
        state_dir.mkdir(parents=True)
        legacy_checkpoint = {
            "seq": 2,
            "next_display_number": 10,
            "settings": {
                "theme": "dark",
                "locale": "zh",
                "idle_sleep_enabled": True,
                "idle_sleep_minutes": 15,
                "revision": 1,
            },
            "groups": [
                {
                    "group_id": "grp_1",
                    "name": "Ops",
                    "color": "blue",
                    "sort_order": 0,
                    "created_at": "2026-01-01T00:00:00+00:00",
                    "updated_at": "2026-01-01T00:00:00+00:00",
                }
            ],
            "proxies": [
                {
                    "proxy_id": "prx_1",
                    "name": "JP Line",
                    "scheme": "http",
                    "host": "127.0.0.1",
                    "port": 21001,
                    "username": None,
                    "password_secret": None,
                    "endpoint_fingerprint": "fp1",
                    "credential_revision": 1,
                    "notes": "",
                    "observation": None,
                    "region_label": "Tokyo",
                    "created_at": "2026-01-01T00:00:00+00:00",
                    "updated_at": "2026-01-01T00:00:00+00:00",
                }
            ],
            "profiles": [
                {
                    "profile_id": "prf_legacy_1",
                    "display_number": 9,
                    "name": "Legacy 9",
                    "group_id": "grp_1",
                    "proxy_id": "prx_1",
                    "notes": "important",
                    "sort_order": 0,
                    "fingerprint_seed": 728003,
                    "fingerprint_platform": "windows",
                    "font_set_id": "default_windows",
                    "include_cjk_fonts": False,
                    "color_scheme": "dark",
                    "locale": "zh-CN",
                    "timezone": None,
                    "mute_audio": False,
                    "clipboard_mode": "paste_only",
                    "capture_preview": True,
                    "disable_idle_sleep": True,
                    "allow_extensions": True,
                    "extension_ids": ["ext_abc"],
                    "restore_session": True,
                    "set_google_default": True,
                    "screen_width": 1920,
                    "screen_height": 1080,
                    "geoip": True,
                    "current_config_version": 3,
                    "lineage_root_id": "prf_legacy_1",
                    "created_at": "2026-01-01T00:00:00+00:00",
                    "updated_at": "2026-01-01T00:00:00+00:00",
                    "runtime": {
                        "desired_state": "stopped",
                        "observed_state": "stopped",
                        "bound_config_version": None,
                        "bound_proxy_id": None,
                        "bound_proxy_credential_revision": None,
                        "runtime_instance_id": None,
                        "state_revision": 1,
                        "last_error": None,
                        "sleep_defer_reason": None,
                        "preview_captured_at": "2026-01-01T00:00:00Z",
                        "last_started_at": None,
                        "last_stopped_at": None,
                        "browser_product": None,
                        "browser_user_agent": None,
                        "updated_at": "2026-01-01T00:00:00+00:00",
                    },
                }
            ],
            "automation_tokens": [
                {
                    "token_id": "tok_1",
                    "name": "ci",
                    "token_prefix_hint": "cbat_123",
                    "sha256_digest": "deadbeef",
                    "created_at": "2026-01-01T00:00:00+00:00",
                    "revoked": False,
                }
            ],
        }
        (state_dir / "state_checkpoint.json").write_bytes(
            json.dumps(legacy_checkpoint).encode("utf-8")
        )
        wal_profile = {
            **legacy_checkpoint["profiles"][0],
            "profile_id": "prf_legacy_wal",
            "display_number": 10,
            "name": "Legacy WAL 10",
            "include_cjk_fonts": True,
            "geoip": False,
        }
        (state_dir / "state_wal.jsonl").write_bytes(
            _wal_line(3, "upsert_profile", wal_profile)
        )

        store = AuthoritativeStateStore(state_dir)
        try:
            self.assertEqual(set(store.profiles.keys()), {"prf_legacy_1", "prf_legacy_wal"})
            p1 = store.profiles["prf_legacy_1"]
            self.assertEqual(p1.name, "Legacy 9")
            self.assertEqual(p1.locale, "zh-CN")
            self.assertEqual(p1.group_id, "grp_1")
            self.assertEqual(p1.proxy_id, "prx_1")
            self.assertEqual(p1.extension_ids, ("ext_abc",))
            self.assertEqual(store.groups["grp_1"].name, "Ops")
            self.assertEqual(store.proxies["prx_1"].name, "JP Line")
            self.assertEqual(store.automation_tokens["tok_1"].name, "ci")
            self.assertFalse(hasattr(p1, "geoip"))
            self.assertFalse(hasattr(p1, "include_cjk_fonts"))
            self.assertFalse(hasattr(p1, "capture_preview"))
            self.assertFalse(hasattr(p1.runtime, "preview_captured_at"))

            store.write_checkpoint()
            persisted = json.loads((state_dir / "state_checkpoint.json").read_text(encoding="utf-8"))
            exported = json.loads(store.export_checkpoint_bytes().decode("utf-8"))
            for doc in (persisted, exported):
                for row in doc["profiles"]:
                    self.assertNotIn("geoip", row)
                    self.assertNotIn("include_cjk_fonts", row)
                    self.assertNotIn("capture_preview", row)
                    self.assertNotIn("preview_captured_at", row["runtime"])
        finally:
            store.close()

        # Verify generated profile_field_classification.ts stays in sync and excludes retired fields
        import subprocess
        import sys

        repo_root = Path(__file__).resolve().parents[2]
        gen_path = (
            repo_root
            / "src/frontend/src/shared/api/generated/profile_field_classification.ts"
        )
        gen_text = gen_path.read_text(encoding="utf-8")
        self.assertNotIn("geoip", gen_text)
        self.assertNotIn("include_cjk_fonts", gen_text)
        rendered = subprocess.check_output(
            [
                sys.executable,
                "-c",
                "from scripts.export_profile_field_classification import render_profile_field_classification; print(render_profile_field_classification(), end='')",
            ],
            cwd=repo_root,
            env={"PYTHONPATH": f"{repo_root}:{repo_root}/src/backend"},
            text=True,
        )
        self.assertEqual(gen_text, rendered)

        async def _api_and_fontconfig_scenario() -> None:
            auth = await self._login_headers()
            st, _, raw = await self._http(
                "POST",
                "/api/v1/profiles",
                body={"name": "PureProfile", "locale": "zh-CN"},
                headers=auth,
            )
            self.assertEqual(st, 201)
            created = json.loads(raw.decode("utf-8"))
            pid = created["id"]
            for forbidden in ("geoip", "include_cjk_fonts", "identity_guard"):
                self.assertNotIn(forbidden, created)

            # align-identity endpoint is retired
            st_align, _, _ = await self._http(
                "POST",
                f"/api/v1/profiles/{pid}/align-identity",
                body={},
                headers=auth,
            )
            self.assertEqual(st_align, 404)

            # Sandbox fontconfig derives CJK strictly from locale == "zh-CN"
            sock_root = self.root / "sock"
            backend = DockerSandboxBackend(
                zygote_image="cbrowser-zygote:2.0.0",
                runtime_sock_root=sock_root,
                engine_cache_volume="",
            )
            spec = SandboxRuntimeSpec(
                runtime_instance_id="inst_fonttest01",
                profile_id=pid,
                zygote_generation=1,
                network_bridge="cbrowser-core-net",
                egress_rules=EgressRuleSet(
                    proxy_enforced=False,
                    allowed_endpoints=(),
                    allow_loopback_dns=True,
                    default_policy="ACCEPT_PUBLIC_ONLY",
                ),
                hardware=self.app.hub.store.profiles[pid].hardware_profile,
                readonly_font_mount=Path("/mnt/fonts"),
                readonly_extension_mounts=(),
                user_data_dir=self.root / "ud",
                effective_timezone="Asia/Shanghai",
                timezone_source="host",
            )
            with patch.object(backend, "ensure_bridge", new=AsyncMock()), patch.object(
                backend, "_run_docker", new=AsyncMock(side_effect=RuntimeError("spec_written"))
            ), patch.object(
                backend, "_docker_api", new=AsyncMock(side_effect=RuntimeError("spec_written"))
            ):
                with self.assertRaisesRegex(RuntimeError, "spec_written"):
                    await backend.spawn(self.app.hub.store.profiles[pid], spec)
                zh_fonts_conf = (sock_root / f"{pid}.spec" / "fonts.conf").read_text(encoding="utf-8")
                self.assertNotIn("<rejectfont>", zh_fonts_conf)

                self.app.hub.store.update_profile(pid, locale="en-US")
                with self.assertRaisesRegex(RuntimeError, "spec_written"):
                    await backend.spawn(self.app.hub.store.profiles[pid], spec)
                en_fonts_conf = (sock_root / f"{pid}.spec" / "fonts.conf").read_text(encoding="utf-8")
                self.assertIn("<rejectfont>", en_fonts_conf)

        asyncio.run(_api_and_fontconfig_scenario())

    def test_ac003_proxy_responses_expose_authoritative_inferred_timezone(self) -> None:
        async def _scenario() -> None:
            auth = await self._login_headers()
            st1, _, raw1 = await self._http(
                "POST",
                "/api/v1/proxies",
                body={"name": "🇯🇵 日本专线 1", "proxy_url": "http://127.0.0.1:21001"},
                headers=auth,
            )
            self.assertEqual(st1, 201)
            prx_jp = json.loads(raw1.decode("utf-8"))
            self.assertEqual(prx_jp["inferred_timezone"], "Asia/Tokyo")

            st2, _, raw2 = await self._http(
                "POST",
                "/api/v1/proxies",
                body={"name": "Opaque Node", "proxy_url": "http://127.0.0.1:21002"},
                headers=auth,
            )
            self.assertEqual(st2, 201)
            prx_opaque = json.loads(raw2.decode("utf-8"))
            self.assertIsNone(prx_opaque["inferred_timezone"])

            # Probing updates observation -> inferred_timezone reflects probed US/New York
            st_probe, _, _ = await self._http(
                "POST",
                "/api/v1/intents",
                body={"action": "proxy_probe", "target_ids": [prx_opaque["id"]]},
                headers=auth,
            )
            self.assertEqual(st_probe, 202)
            await self.app.hub.intents.wait_all()

            st_detail, _, raw_detail = await self._http(
                "GET",
                f"/api/v1/proxies/{prx_opaque['id']}",
                headers=auth,
            )
            self.assertEqual(st_detail, 200)
            probed = json.loads(raw_detail.decode("utf-8"))
            self.assertEqual(probed["inferred_timezone"], "America/New_York")

            st_list, _, raw_list = await self._http("GET", "/api/v1/proxies", headers=auth)
            self.assertEqual(st_list, 200)
            by_id = {item["id"]: item for item in json.loads(raw_list.decode("utf-8"))}
            self.assertEqual(by_id[prx_jp["id"]]["inferred_timezone"], "Asia/Tokyo")
            self.assertEqual(by_id[prx_opaque["id"]]["inferred_timezone"], "America/New_York")

            st_coll, _, raw_coll = await self._http("GET", "/api/v1/proxies/collection", headers=auth)
            self.assertEqual(st_coll, 200)
            coll_by_id = {item["id"]: item for item in json.loads(raw_coll.decode("utf-8"))["items"]}
            self.assertEqual(coll_by_id[prx_jp["id"]]["inferred_timezone"], "Asia/Tokyo")
            self.assertEqual(coll_by_id[prx_opaque["id"]]["inferred_timezone"], "America/New_York")

        asyncio.run(_scenario())

    def test_ac005_atomic_profile_restart_endpoint_guards_and_transitions(self) -> None:
        async def _scenario() -> None:
            auth = await self._login_headers()
            st_create, _, raw_create = await self._http(
                "POST",
                "/api/v1/profiles",
                body={"name": "Restartable", "locale": "zh-CN"},
                headers=auth,
            )
            self.assertEqual(st_create, 201)
            pid = json.loads(raw_create.decode("utf-8"))["id"]

            # Unauthenticated -> 401; missing CSRF -> 403; cross-origin Origin -> 403
            st_unauth, _, _ = await self._http("POST", f"/api/v1/profiles/{pid}/restart", body={})
            self.assertEqual(st_unauth, 401)
            cookie_only = [h for h in auth if h[0] != b"x-csrf-token"]
            st_nocsrf, _, _ = await self._http(
                "POST", f"/api/v1/profiles/{pid}/restart", body={}, headers=cookie_only
            )
            self.assertEqual(st_nocsrf, 403)
            bad_origin = [
                (b"origin", b"https://evil.example") if h[0] == b"origin" else h for h in auth
            ]
            st_xorigin, _, _ = await self._http(
                "POST", f"/api/v1/profiles/{pid}/restart", body={}, headers=bad_origin
            )
            self.assertEqual(st_xorigin, 403)

            # Stopped -> restart starts fresh instance
            st_start, _, raw_start = await self._http(
                "POST",
                f"/api/v1/profiles/{pid}/restart",
                body={},
                headers=auth,
            )
            self.assertEqual(st_start, 200)
            rt1 = json.loads(raw_start.decode("utf-8"))
            self.assertEqual(rt1["observed_state"], "running")
            self.assertEqual(rt1["desired_state"], "running")
            self.assertFalse(rt1["config_pending"])
            inst1 = rt1["runtime_instance_id"]
            self.assertTrue(inst1)

            # Mutate runtime config while running -> config_pending becomes True
            st_patch, _, raw_patch = await self._http(
                "PATCH",
                f"/api/v1/profiles/{pid}",
                body={"color_scheme": "dark"},
                headers=auth,
            )
            self.assertEqual(st_patch, 200)
            patched = json.loads(raw_patch.decode("utf-8"))
            self.assertTrue(patched["config_pending"])
            expected_ver = patched["current_config_version"]

            # Single atomic restart replaces instance and binds latest config_version
            st_restart, _, raw_restart = await self._http(
                "POST",
                f"/api/v1/profiles/{pid}/restart",
                body={},
                headers=auth,
            )
            self.assertEqual(st_restart, 200)
            rt2 = json.loads(raw_restart.decode("utf-8"))
            self.assertEqual(rt2["observed_state"], "running")
            self.assertEqual(rt2["desired_state"], "running")
            self.assertFalse(rt2["config_pending"])
            self.assertEqual(rt2["config_version"], expected_ver)
            self.assertNotEqual(rt2["runtime_instance_id"], inst1)

            # Sleeping state projects stopped to public runtime API and wakes cleanly via /restart
            await self.app.hub.coordinator.stop_profile(pid, for_idle_sleep=True)
            self.assertEqual(self.app.hub.store.profiles[pid].runtime.observed_state, "sleeping")
            st_sleep_rt, _, raw_sleep_rt = await self._http(
                "GET", f"/api/v1/profiles/{pid}/runtime", headers=auth
            )
            self.assertEqual(st_sleep_rt, 200)
            self.assertEqual(json.loads(raw_sleep_rt.decode("utf-8"))["observed_state"], "stopped")
            st_wake, _, raw_wake = await self._http(
                "POST", f"/api/v1/profiles/{pid}/restart", body={}, headers=auth
            )
            self.assertEqual(st_wake, 200)
            rt3 = json.loads(raw_wake.decode("utf-8"))
            self.assertEqual(rt3["observed_state"], "running")
            self.assertNotEqual(rt3["runtime_instance_id"], rt2["runtime_instance_id"])

        asyncio.run(_scenario())


if __name__ == "__main__":
    unittest.main()
