"""Unit and protocol tests for t129 (closes p202):
1. Scoped `table inet cbrowser_egress` nftables ruleset preserving Docker `table ip nat` DNS
2. Deterministic `effective_timezone` + `timezone_source` ("manual" | "proxy" | "host") resolution
3. Mandatory `--timezone=<effective_timezone>` and `TZ=<effective_timezone>` launch injection
4. Read-only `effective_timezone` & `timezone_source` exposure in Profile API endpoints
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cbrowser.next_core import (
    AuthoritativeStateStore,
    CowSnapshotStore,
    DockerSandboxBackend,
    EgressRuleSet,
    ProxyObservation,
    SealedAssetVault,
    SingleCoreControlHub,
    ZygoteSandboxCoordinator,
    build_cloakbrowser_launch_argv,
    render_nftables_atomic_ruleset,
)


class T129DirectDnsAndEffectiveTimezoneTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.store = AuthoritativeStateStore(self.root / "state")
        self.snapshots = CowSnapshotStore(self.root / "cow", min_free_headroom_bytes=1024)
        self.vault = SealedAssetVault(self.root / "vault")

        fdir = self.root / "fonts"
        fdir.mkdir()
        (fdir / "Arial.ttf").write_bytes(b"TTF_PAYLOAD" * 64)
        self.font_rec = self.vault.import_and_seal_directory(
            asset_kind="font_set",
            source_dir=fdir,
            platform="windows",
        )

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_ac001_nftables_ruleset_never_flushes_global_nat_and_replaces_only_own_table(self) -> None:
        direct_rules = EgressRuleSet(
            proxy_enforced=False,
            allowed_endpoints=(),
            allow_loopback_dns=True,
            default_policy="ACCEPT_PUBLIC_ONLY",
        )
        direct_nft = render_nftables_atomic_ruleset(direct_rules)
        self.assertNotIn("flush ruleset", direct_nft)
        lines = [ln.strip() for ln in direct_nft.strip().splitlines() if ln.strip()]
        self.assertEqual(lines[0], "table inet cbrowser_egress")
        self.assertEqual(lines[1], "delete table inet cbrowser_egress")
        self.assertEqual(lines[2], "table inet cbrowser_egress {")
        # Direct mode explicitly permits Docker embedded DNS (127.0.0.11) across DNAT port translation
        self.assertIn("127.0.0.11", direct_nft)
        self.assertIn("meta l4proto { tcp, udp } accept", direct_nft)

        proxy_rules = EgressRuleSet(
            proxy_enforced=True,
            allowed_endpoints=(("198.51.100.25", 1080), ("2001:db8::9", 1080)),
            allow_loopback_dns=False,
            default_policy="DROP",
        )
        proxy_nft = render_nftables_atomic_ruleset(proxy_rules)
        self.assertNotIn("flush ruleset", proxy_nft)
        p_lines = [ln.strip() for ln in proxy_nft.strip().splitlines() if ln.strip()]
        self.assertEqual(p_lines[0], "table inet cbrowser_egress")
        self.assertEqual(p_lines[1], "delete table inet cbrowser_egress")
        self.assertIn("policy drop;", proxy_nft)
        self.assertIn("198.51.100.25 . 1080", proxy_nft)
        self.assertIn("2001:db8::9 . 1080", proxy_nft)
        self.assertNotIn("127.0.0.11", proxy_nft)

    def test_ac002_effective_timezone_resolution_and_launch_argv_env_injection(self) -> None:
        prx_jp = self.store.upsert_proxy(
            name="JP-Line",
            scheme="socks5",
            host="198.51.100.10",
            port=1080,
        )
        self.store.record_proxy_observation(
            prx_jp.proxy_id,
            ProxyObservation(
                status="ok",
                endpoint_fingerprint=prx_jp.endpoint_fingerprint,
                credential_revision=prx_jp.credential_revision,
                egress_ip="203.0.113.8",
                country_code="JP",
                country_name="Japan",
                city="Tokyo",
                latency_ms=35,
            ),
        )
        prx_unprobed_region = self.store.upsert_proxy(
            name="Frankfurt Relay",
            scheme="http",
            host="198.51.100.11",
            port=8080,
            region_label="Germany",
        )
        prx_bare = self.store.upsert_proxy(
            name="Node-01",
            scheme="http",
            host="198.51.100.12",
            port=8080,
        )

        p_manual = self.store.create_profile(
            name="ManualTz",
            timezone="Europe/London",
            proxy_id=prx_jp.proxy_id,
            font_set_id=self.font_rec.asset_id,
        )
        p_proxy_obs = self.store.create_profile(
            name="ProxyObsTz",
            timezone=None,
            proxy_id=prx_jp.proxy_id,
            font_set_id=self.font_rec.asset_id,
        )
        p_proxy_label = self.store.create_profile(
            name="ProxyLabelTz",
            timezone=None,
            proxy_id=prx_unprobed_region.proxy_id,
            font_set_id=self.font_rec.asset_id,
        )
        p_proxy_bare = self.store.create_profile(
            name="ProxyBareFallbackHost",
            timezone=None,
            proxy_id=prx_bare.proxy_id,
            font_set_id=self.font_rec.asset_id,
        )
        p_direct = self.store.create_profile(
            name="DirectHostTz",
            timezone=None,
            proxy_id=None,
            font_set_id=self.font_rec.asset_id,
        )

        with mock.patch.dict(os.environ, {"CBROWSER_HOST_TIMEZONE": "Asia/Shanghai"}, clear=False):
            self.assertEqual(
                self.store.resolve_profile_effective_timezone(p_manual.profile_id),
                ("Europe/London", "manual"),
            )
            self.assertEqual(
                self.store.resolve_profile_effective_timezone(p_proxy_obs.profile_id),
                ("Asia/Tokyo", "proxy"),
            )
            self.assertEqual(
                self.store.resolve_profile_effective_timezone(p_proxy_label.profile_id),
                ("Europe/Berlin", "proxy"),
            )
            self.assertEqual(
                self.store.resolve_profile_effective_timezone(p_proxy_bare.profile_id),
                ("Asia/Shanghai", "host"),
            )
            self.assertEqual(
                self.store.resolve_profile_effective_timezone(p_direct.profile_id),
                ("Asia/Shanghai", "host"),
            )

            coord = ZygoteSandboxCoordinator(self.store, self.snapshots, self.vault)
            spec_direct = asyncio.run(coord.start_profile(p_direct.profile_id))
            self.assertEqual(spec_direct.effective_timezone, "Asia/Shanghai")
            self.assertEqual(spec_direct.timezone_source, "host")

            argv_direct = build_cloakbrowser_launch_argv(
                self.store.profiles[p_direct.profile_id],
                spec_direct,
                chrome_binary=Path("/opt/cloak/chrome"),
            )
            self.assertIn("--timezone=Asia/Shanghai", argv_direct)

            backend = DockerSandboxBackend(
                zygote_image="cbrowser-zygote:2.0.0",
                bridge_name="cbrowser-test-br0",
                storage_volume="cb-storage",
                vault_volume="cb-vault",
                runtime_volume="cb-runtime",
            )
            run_args = backend.build_docker_run_args(
                self.store.profiles[p_direct.profile_id],
                spec_direct,
                container_name="cbrowser-sandbox-0005-tztest",
                spec_dir=self.root / "spec",
                sock_dir=self.root / "sock",
            )
            self.assertIn("TZ=Asia/Shanghai", run_args)
            engine_payload = backend._build_engine_container_payload(
                self.store.profiles[p_direct.profile_id],
                spec_direct,
            )
            self.assertIn("TZ=Asia/Shanghai", engine_payload["Env"])

    def test_ac002_api_exposes_effective_timezone_and_localtime_symlink_detection(self) -> None:
        from cbrowser.next_core.identity_guard import detect_host_timezone

        fake_zone = self.root / "usr" / "share" / "zoneinfo" / "America" / "Chicago"
        fake_zone.parent.mkdir(parents=True)
        fake_zone.write_bytes(b"TZif2")
        fake_localtime = self.root / "localtime"
        fake_localtime.symlink_to(fake_zone)

        resolved_tz = detect_host_timezone(
            env={},
            localtime_path=fake_localtime,
            timezone_file=self.root / "no_etc_timezone",
        )
        self.assertEqual(resolved_tz, "America/Chicago")

        coord = ZygoteSandboxCoordinator(self.store, self.snapshots, self.vault)
        adm_secret = f"adm_{secrets.token_urlsafe(12)}"
        origin = "https://localhost:56661"
        hub = SingleCoreControlHub(
            store=self.store,
            snapshots=self.snapshots,
            vault=self.vault,
            coordinator=coord,
            admin_password=adm_secret,
            allowed_origin=origin,
        )
        st_login, login_body = hub.login(adm_secret)
        self.assertEqual(st_login, 200)
        sess = login_body["session_token"]
        csrf = login_body["csrf_token"]

        async def _check_api() -> None:
            with mock.patch.dict(os.environ, {"CBROWSER_HOST_TIMEZONE": "Asia/Shanghai"}, clear=False):
                st_c, created = await hub.handle_request(
                    "POST",
                    "/api/v1/profiles",
                    session_token=sess,
                    csrf_token=csrf,
                    origin=origin,
                    body={"name": "AutoDirectEnv", "timezone": None},
                )
                self.assertEqual(st_c, 201)
                self.assertIsNone(created["timezone"])
                self.assertEqual(created["effective_timezone"], "Asia/Shanghai")
                self.assertEqual(created["timezone_source"], "host")

                st_col, col = await hub.handle_request(
                    "GET",
                    "/api/v1/profiles/collection",
                    session_token=sess,
                )
                self.assertEqual(st_col, 200)
                row = col["items"][0]
                self.assertIsNone(row["timezone"])
                self.assertEqual(row["effective_timezone"], "Asia/Shanghai")
                self.assertEqual(row["timezone_source"], "host")

        asyncio.run(_check_api())


if __name__ == "__main__":
    unittest.main()
