"""Unit tests for the clean-slate LOC reduction auditor and seal-fenced pruner."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from scripts.cutover_clean_slate import (
    REPO_ROOT,
    compute_loc_audit,
    execute_prune_legacy,
    main as cutover_main,
)
from cbrowser.next_core import (
    AuthoritativeStateStore,
    CowSnapshotStore,
    SealedAssetVault,
    ZygoteSandboxCoordinator,
    create_offline_legacy_seal,
)


class CutoverCleanSlateScriptTest(unittest.TestCase):
    def test_real_repo_loc_audit_exceeds_fifty_percent_reduction(self) -> None:
        report = compute_loc_audit(REPO_ROOT)
        self.assertGreater(report.current_total_lines, 50_000)
        self.assertGreaterEqual(
            report.reduction_ratio,
            0.55,
            f"expected >=55% LOC reduction once retired trees are pruned, got {report}",
        )

    def test_prune_legacy_refuses_without_valid_seal_and_succeeds_with_verified_seal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_repo = root / "repo"
            (fake_repo / "src" / "backend" / "cbrowser" / "supervisor").mkdir(parents=True)
            (fake_repo / "src" / "backend" / "cbrowser" / "supervisor" / "old.py").write_text(
                "x = 1\n" * 100,
                encoding="utf-8",
            )
            (fake_repo / "src" / "backend" / "cbrowser" / "next_core").mkdir(parents=True)
            (fake_repo / "src" / "backend" / "cbrowser" / "next_core" / "keep.py").write_text(
                "y = 2\n" * 20,
                encoding="utf-8",
            )

            # Without a verified seal, pruning fails closed immediately!
            with self.assertRaises(FileNotFoundError):
                execute_prune_legacy(fake_repo, verified_seal_dir=root / "nonexistent_seal")

            # Create a real verified offline seal first
            legacy_db = root / "legacy.db"
            conn = sqlite3.connect(str(legacy_db))
            conn.execute("CREATE TABLE settings (key TEXT, value TEXT)")
            conn.commit()
            conn.close()
            legacy_profiles = root / "legacy_profiles"
            legacy_profiles.mkdir()

            seal_dir = root / "verified_seal"
            create_offline_legacy_seal(
                legacy_db_path=legacy_db,
                legacy_profiles_root=legacy_profiles,
                seal_output_dir=seal_dir,
            )

            removed = execute_prune_legacy(fake_repo, verified_seal_dir=seal_dir)
            self.assertIn("src/backend/cbrowser/supervisor", removed)
            self.assertFalse((fake_repo / "src" / "backend" / "cbrowser" / "supervisor").exists())
            self.assertTrue((fake_repo / "src" / "backend" / "cbrowser" / "next_core" / "keep.py").is_file())

    def test_full_orm_schema_lossless_seal_and_cli_migration_with_fonts_and_observations(self) -> None:
        import asyncio
        import hashlib
        from sqlalchemy import create_engine
        from sqlalchemy.orm import Session
        from cbrowser.adapters.database.models import (
            AutomationTokenModel,
            Base,
            ProfileGroupModel,
            ProfileModel,
            ProxyEgressObservationModel,
            ProxyModel,
            SettingModel,
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legacy_db = root / "cbrowser.db"
            engine = create_engine(f"sqlite:///{legacy_db}")
            Base.metadata.create_all(engine)

            raw_token = "cbat_legacy_verified_token_123456"
            tok_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
            with Session(engine) as session:
                session.add(ProfileGroupModel(id="grp_prod", name="Production", color="violet", sort_order=2))
                session.add(
                    ProxyModel(
                        id="prx_prod",
                        name="JP-Resi",
                        scheme="socks5",
                        host="198.51.100.77",
                        port=1080,
                        username="u_jp",
                        password="p_jp",
                        credential_revision=2,
                        endpoint_fingerprint="fp_old",
                        notes="primary jp",
                    )
                )
                session.add(
                    ProxyEgressObservationModel(
                        id="obs_1",
                        proxy_id="prx_prod",
                        endpoint_fingerprint="fp_old",
                        credential_revision=2,
                        egress_ip="93.184.216.34",
                        country_code="JP",
                        country_name="Japan",
                        city="Tokyo",
                        latency_ms=42,
                        status="ok",
                        observed_at="2026-12-03T10:00:00Z",
                    )
                )
                session.add(
                    ProfileModel(
                        id="prf_0095",
                        display_number=95,
                        name="Live-95",
                        fingerprint_seed=778899,
                        group_id="grp_prod",
                        proxy_id="prx_prod",
                        timezone="Asia/Tokyo",
                        locale="en-US",
                        clipboard_sync=False,
                        color_scheme="dark",
                        fingerprint_platform="macos",
                        font_set_id="legacy_mac_v1",
                        include_cjk_fonts=False,
                        allow_extensions=True,
                        extension_ids='["ext_alpha","ext_beta"]',
                        set_google_default=False,
                        capture_preview=False,
                        disable_idle_sleep=True,
                        restore_session=False,
                        mute_audio=True,
                        notes="critical live account",
                        user_data_dir="/data/profiles/custom_dir_95",
                        sort_order=7,
                    )
                )
                session.add(SettingModel(key="runtime.idle_sleep_minutes", value="25"))
                session.add(SettingModel(key="ui.theme", value='"dark"'))
                session.add(
                    AutomationTokenModel(
                        id="tok_legacy_1",
                        name="ci-bot",
                        token_hash=tok_hash,
                        revoked=False,
                    )
                )
                session.commit()
            engine.dispose()

            legacy_profiles = root / "legacy_profiles"
            (legacy_profiles / "custom_dir_95" / "Default").mkdir(parents=True)
            (legacy_profiles / "custom_dir_95" / "Default" / "Cookies").write_bytes(b"real-sqlite-cookie-bytes")

            legacy_fonts = root / "legacy_fonts"
            (legacy_fonts / "macos").mkdir(parents=True)
            (legacy_fonts / "macos" / "SFPro.ttf").write_bytes(b"MAC_FONT_BYTES")
            (legacy_fonts / "windows").mkdir(parents=True)
            (legacy_fonts / "windows" / "SegoeUI.ttf").write_bytes(b"WIN_FONT_BYTES")

            seal_dir = root / "seal_out"
            rc_seal = cutover_main(
                [
                    "seal-legacy",
                    "--legacy-db",
                    str(legacy_db),
                    "--legacy-profiles",
                    str(legacy_profiles),
                    "--legacy-fonts",
                    str(legacy_fonts),
                    "--output",
                    str(seal_dir),
                ]
            )
            self.assertEqual(rc_seal, 0)

            target_root = root / "next_data"
            rc_mig = cutover_main(
                [
                    "migrate-seal",
                    "--seal-dir",
                    str(seal_dir),
                    "--target-data-root",
                    str(target_root),
                ]
            )
            self.assertEqual(rc_mig, 0)

            store = AuthoritativeStateStore(target_root / "state")
            snaps = CowSnapshotStore(target_root / "storage")
            vault = SealedAssetVault(target_root / "vault")
            try:
                prof = store.profiles["prf_0095"]
                self.assertEqual(prof.display_number, 95)
                self.assertEqual(prof.color_scheme, "dark")
                self.assertTrue(prof.mute_audio)
                self.assertTrue(prof.allow_extensions)
                self.assertEqual(prof.extension_ids, ("ext_alpha", "ext_beta"))
                self.assertEqual(prof.notes, "critical live account")
                self.assertEqual(prof.sort_order, 7)
                self.assertTrue(prof.disable_idle_sleep)
                self.assertFalse(prof.capture_preview)
                self.assertFalse(prof.restore_session)
                self.assertFalse(prof.set_google_default)
                self.assertEqual(prof.clipboard_mode, "isolated")

                # Proxy observation migrated from proxy_egress_observations table
                prx = store.proxies["prx_prod"]
                self.assertIsNotNone(prx.observation)
                assert prx.observation is not None
                self.assertEqual((prx.observation.country_code, prx.observation.city, prx.observation.latency_ms), ("JP", "Tokyo", 42))

                # Custom user_data_dir cookies preserved identically
                self.assertEqual(
                    (snaps.profile_dir("prf_0095") / "Default" / "Cookies").read_bytes(),
                    b"real-sqlite-cookie-bytes",
                )
                # Automation token hash preserved
                self.assertIn("tok_legacy_1", store.automation_tokens)
                self.assertEqual(store.automation_tokens["tok_legacy_1"].sha256_digest, tok_hash)

                # Vault has sealed macOS fonts and migrated profile starts cleanly with 0 KeyError
                coord = ZygoteSandboxCoordinator(store, snaps, vault)
                # Remove non-existent extensions before start test since extensions weren't bundled in this minimal fixture
                store.update_profile("prf_0095", allow_extensions=False, extension_ids=[])
                spec = asyncio.run(coord.start_profile("prf_0095"))
                self.assertTrue(spec.readonly_font_mount.is_dir())
            finally:
                store.close()
