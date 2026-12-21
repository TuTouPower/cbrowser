"""Unit tests for 4-format proxy parser, CRX3/ZIP extensions, artifacts,
CDP DNS-rebinding/Origin guards, and Linux sandbox nftables/fontconfig/argv builders.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import struct
import tempfile
import unittest
import zipfile
from unittest import mock
from pathlib import Path
from typing import Any

from cbrowser.next_core import (
    AuthoritativeStateStore,
    AutomationController,
    CowSnapshotStore,
    DockerSandboxBackend,
    ManagedExtensionCatalog,
    ProfileArtifactCatalog,
    ProxyFailureKind,
    SealedAssetVault,
    TileDiffTracker,
    XShmDamageRegion,
    ZygoteSandboxCoordinator,
    build_cloakbrowser_launch_argv,
    coalesce_damage_regions,
    derive_chromium_extension_id,
    encode_rgba_to_png,
    execute_proxy_probe,
    is_loopback_host_header,
    parse_proxy_url,
    render_nftables_atomic_ruleset,
    render_profile_fontconfig_xml,
    sync_chromium_theme_preferences,
    translate_structured_input_to_cdp,
    validate_public_egress_ip,
    write_gtk3_upload_bookmark,
)


def _build_extension_zip(name: str = "PrivacyHelper", key_der: bytes | None = None) -> bytes:
    buf = io.BytesIO()
    manifest: dict[str, Any] = {
        "manifest_version": 3,
        "name": name,
        "version": "1.2.0",
    }
    if key_der is not None:
        manifest["key"] = base64.b64encode(key_der).decode("ascii")
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("background.js", "void 0;")
    return buf.getvalue()


class NextCoreSubsystemsTest(unittest.TestCase):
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

    def test_four_format_proxy_parser_ipv6_and_probe_ssrf_guard(self) -> None:
        ep1 = parse_proxy_url("socks5://acct%401:secret_val@proxy.example:1080")
        self.assertEqual((ep1.scheme, ep1.host, ep1.port, ep1.username), ("socks5", "proxy.example", 1080, "acct@1"))
        self.assertNotIn("secret_val", ep1.redacted_url())

        ep2 = parse_proxy_url("198.51.100.2:8080")
        self.assertEqual((ep2.scheme, ep2.host, ep2.port), ("http", "198.51.100.2", 8080))

        ep3 = parse_proxy_url("gate.resi.example:9000:usr1:val9")
        self.assertEqual((ep3.scheme, ep3.host, ep3.port, ep3.username), ("http", "gate.resi.example", 9000, "usr1"))

        ep4 = parse_proxy_url("u2:v2@[2001:db8::1]:3128")
        self.assertEqual((ep4.scheme, ep4.host, ep4.port), ("http", "2001:db8::1", 3128))
        self.assertEqual(ep4.redacted_url(), "http://u2@[2001:db8::1]:3128")

        with self.assertRaises(ValueError):
            parse_proxy_url("2001:db8::1:3128")
        with self.assertRaises(ValueError):
            validate_public_egress_ip("127.0.0.1")
        with self.assertRaises(ValueError):
            validate_public_egress_ip("10.0.0.8")
        with self.assertRaises(ValueError):
            validate_public_egress_ip("203.0.113.55")
        self.assertEqual(validate_public_egress_ip("93.184.216.34"), "93.184.216.34")

        async def _probe_run() -> None:
            async def ok_fetch(_proxy: str, _url: str) -> tuple[int, str]:
                return 200, "93.184.216.34\n"

            res = await execute_proxy_probe(
                ep1,
                transport_fetch=ok_fetch,
                geo_resolve=lambda _ip: ("US", "United States", "Chicago"),
            )
            self.assertTrue(res.ok)
            self.assertEqual((res.country_code, res.city), ("US", "Chicago"))

            def missing_geo(_ip: str) -> tuple[str, str, str | None]:
                raise FileNotFoundError("GeoLite2-City.mmdb")

            res_geo = await execute_proxy_probe(ep1, transport_fetch=ok_fetch, geo_resolve=missing_geo)
            self.assertFalse(res_geo.ok)
            self.assertEqual(res_geo.diagnostic.kind, ProxyFailureKind.LOCAL_GEOIP_MISSING)

        asyncio.run(_probe_run())

    def test_crx3_and_zip_extensions_chromium_id_and_in_use_protection(self) -> None:
        ext_cat = ManagedExtensionCatalog(self.root / "exts", self.vault)
        key_bytes = b"PUBLIC_KEY_DER_TEST_BYTES_012345"
        raw_zip = _build_extension_zip("VaultExt", key_der=key_bytes)
        fake_crx_header = b"CRX3_PROTO_HEADER"
        crx3_pkg = b"Cr24" + struct.pack("<II", 3, len(fake_crx_header)) + fake_crx_header + raw_zip

        asset = ext_cat.import_package(crx3_pkg)
        self.assertEqual(asset.chromium_extension_id, derive_chromium_extension_id(key_bytes))
        self.assertEqual(len(asset.chromium_extension_id), 32)
        self.assertTrue(all("a" <= ch <= "p" for ch in asset.chromium_extension_id))

        prof = self.store.create_profile(name="ExtUser", font_set_id=self.font_rec.asset_id)
        self.store.update_profile(prof.profile_id, allow_extensions=True, extension_ids=[asset.asset_id])

        with self.assertRaisesRegex(RuntimeError, "extension_in_use:1"):
            ext_cat.delete_extension(asset.asset_id, self.store)

        self.store.update_profile(prof.profile_id, allow_extensions=False, extension_ids=[])
        ext_cat.delete_extension(asset.asset_id, self.store)
        self.assertNotIn(asset.asset_id, ext_cat.extensions)

    def test_profile_artifacts_quota_and_isolation(self) -> None:
        art_cat = ProfileArtifactCatalog(self.root / "artifacts", per_profile_quota_bytes=1024)
        a1 = art_cat.store_artifact(
            profile_id="prf_a",
            direction="upload",
            filename="../unsafe/report 2026.pdf",
            content=b"PDF_DATA_500" * 40,
        )
        self.assertNotIn("..", a1.filename)
        meta, read_back = art_cat.read_artifact_bytes("prf_a", a1.artifact_id)
        self.assertEqual(meta.sha256, a1.sha256)
        self.assertEqual(len(read_back), a1.size_bytes)
        with self.assertRaisesRegex(RuntimeError, "artifact_quota_exceeded"):
            art_cat.store_artifact(profile_id="prf_a", direction="download", filename="big.iso", content=b"X" * 800)
        art_cat.purge_profile_artifacts("prf_a")
        self.assertEqual(art_cat.list_for_profile("prf_a"), [])

    def test_cdp_automation_dns_rebinding_origin_and_rearm_downloads(self) -> None:
        self.assertTrue(is_loopback_host_header("127.0.0.1:56661"))
        self.assertTrue(is_loopback_host_header("[::1]:9222"))
        self.assertFalse(is_loopback_host_header("rebind.example.com:9222"))

        rearmed: list[str] = []

        async def _rearm(pid: str) -> None:
            rearmed.append(pid)

        coord = ZygoteSandboxCoordinator(self.store, self.snapshots, self.vault)
        auto = AutomationController(
            coord,
            allowed_origins=frozenset({"https://127.0.0.1:56661"}),
            rearm_downloads_cb=_rearm,
        )
        token_plain, _rec = auto.issue_token()
        prof = self.store.create_profile(name="AutoBot", font_set_id=self.font_rec.asset_id)

        async def _run() -> None:
            with self.assertRaisesRegex(PermissionError, "dns_rebinding_host_rejected"):
                async with auto.open_cdp_session(
                    prof.profile_id,
                    authorization=f"Bearer {token_plain}",
                    host_header="rebind.example.com",
                ):
                    pass

            async with auto.open_cdp_session(
                prof.profile_id,
                authorization=f"Bearer {token_plain}",
                host_header="127.0.0.1",
                origin_header="https://127.0.0.1:56661",
            ) as ws_endpoint:
                self.assertIn(prof.profile_id, ws_endpoint)
                self.assertEqual(coord.activities[prof.profile_id].automation_sessions, 1)

            self.assertEqual(coord.activities[prof.profile_id].automation_sessions, 0)
            self.assertEqual(rearmed, [prof.profile_id])

        asyncio.run(_run())

    def test_linux_sandbox_nftables_fontconfig_damage_coalesce_and_cdp_input(self) -> None:
        merged = coalesce_damage_regions(
            [XShmDamageRegion(x=-10, y=5, width=30, height=20) for _ in range(25)],
            screen_width=1920,
            screen_height=1080,
            max_rects=8,
        )
        self.assertEqual(len(merged), 1)
        self.assertEqual((merged[0].x, merged[0].width), (0, 20))

        prx = self.store.upsert_proxy(scheme="socks5", host="203.0.113.88", port=1080)
        prof = self.store.create_profile(
            name="StealthMac",
            proxy_id=prx.proxy_id,
            fingerprint_platform="macos",
            locale="en-US",
            font_set_id=self.font_rec.asset_id,
        )
        prof = self.store.update_profile(prof.profile_id, color_scheme="dark", mute_audio=True)
        coord = ZygoteSandboxCoordinator(self.store, self.snapshots, self.vault)

        async def _run() -> None:
            spec = await coord.start_profile(prof.profile_id)
            nft = render_nftables_atomic_ruleset(spec.egress_rules)
            self.assertIn("policy drop;", nft)
            self.assertIn("203.0.113.88 . 1080", nft)

            fc_xml = render_profile_fontconfig_xml(spec.readonly_font_mount, include_cjk_fonts=False)
            self.assertIn("<rejectfont>", fc_xml)
            self.assertIn("zh-cn", fc_xml)

            sync_chromium_theme_preferences(spec.user_data_dir, "dark")
            prefs = json.loads((spec.user_data_dir / "Default" / "Preferences").read_text(encoding="utf-8"))
            self.assertEqual(prefs["browser"]["theme"]["color_scheme2"], 2)

            argv = build_cloakbrowser_launch_argv(
                self.store.profiles[prof.profile_id],
                spec,
                chrome_binary=Path("/opt/cloak/chrome"),
                proxy_url="socks5://203.0.113.88:1080",
            )
            self.assertIn("--disable-quic", argv)
            self.assertIn("--force-dark-mode", argv)
            self.assertIn("--mute-audio", argv)
            self.assertIn("--disable-extensions", argv)

            cdp_cmd = translate_structured_input_to_cdp("text_commit", text="中文直通🚀")
            self.assertEqual(cdp_cmd.method, "Input.insertText")
            self.assertEqual(cdp_cmd.params["text"], "中文直通🚀")

        asyncio.run(_run())

    def test_gtk3_upload_bookmark_respects_xdg_config_home_and_explicit_config_dir(self) -> None:
        fake_home = self.root / "fake_home_xdg"
        xdg_config = self.root / "xdg_config"
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(xdg_config)}):
            bm = write_gtk3_upload_bookmark(fake_home)
        self.assertEqual(bm, xdg_config / "gtk-3.0" / "bookmarks")
        self.assertIn("file:///exchange/uploads Uploads", bm.read_text(encoding="utf-8"))
        self.assertFalse((fake_home / ".config" / "gtk-3.0" / "bookmarks").exists())

        explicit_config = self.root / "explicit_config"
        bm_explicit = write_gtk3_upload_bookmark(fake_home, config_home=explicit_config)
        self.assertEqual(bm_explicit, explicit_config / "gtk-3.0" / "bookmarks")
        self.assertIn("file:///exchange/downloads Downloads", bm_explicit.read_text(encoding="utf-8"))

    def test_guest_tile_diff_zero_static_png_bookmark_and_docker_run_args(self) -> None:
        tracker = TileDiffTracker(256, 128, tile_size=128)
        frame_a = bytearray(b"\x10\x20\x30\xff" * (256 * 128))
        first = tracker.diff_rgba(bytes(frame_a))
        self.assertEqual(len(first), 2)
        # Identical static frame emits strictly 0 dirty tiles
        self.assertEqual(tracker.diff_rgba(bytes(frame_a)), [])
        # Mutate 1 pixel in right tile -> emits only 1 tile (x=128)
        frame_a[128 * 4] = 0xEE
        partial = tracker.diff_rgba(bytes(frame_a))
        self.assertEqual(len(partial), 1)
        self.assertEqual((partial[0].x, partial[0].y, partial[0].width, partial[0].height), (128, 0, 128, 128))

        png = encode_rgba_to_png(bytes(frame_a), 256, 128)
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertIn(b"IHDR", png)
        self.assertIn(b"IEND", png)

        bm = write_gtk3_upload_bookmark(self.root / "fake_home")
        self.assertIn("file:///exchange/uploads Uploads", bm.read_text(encoding="utf-8"))

        prof = self.store.create_profile(name="DockerSpec", font_set_id=self.font_rec.asset_id)
        coord = ZygoteSandboxCoordinator(self.store, self.snapshots, self.vault)
        spec = asyncio.run(coord.start_profile(prof.profile_id))
        backend = DockerSandboxBackend(zygote_image="cbrowser-zygote:2.0.0", bridge_name="cbrowser-test-br0")
        args = backend.build_docker_run_args(
            prof,
            spec,
            container_name="cbrowser-sandbox-0001-abcdef",
            spec_dir=self.root / "spec",
            sock_dir=self.root / "sock",
        )
        self.assertIn("--read-only", args)
        self.assertIn("--cap-drop=ALL", args)
        self.assertIn("--cap-add=NET_ADMIN", args)
        self.assertIn("cbrowser-test-br0", args)
        self.assertIn("cbrowser.next_core.guest_daemon", args)
