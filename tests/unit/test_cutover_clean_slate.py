"""Unit tests for the clean-slate LOC reduction auditor, seal-fenced pruner,
and full production-schema offline seal + lossless migration pipeline.
"""

from __future__ import annotations

import asyncio
import hashlib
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
    ManagedExtensionCatalog,
    ProfileArtifactCatalog,
    SealedAssetVault,
    ZygoteSandboxCoordinator,
    create_offline_legacy_seal,
)


def _create_production_legacy_sqlite(db_path: Path) -> str:
    """Create a SQLite DB matching the exact pre-cutover production Alembic schema."""
    raw_token = "cbat_legacy_verified_token_123456"
    tok_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            """
            CREATE TABLE profile_groups (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                color TEXT NOT NULL,
                sort_order INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE proxies (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                scheme TEXT NOT NULL,
                host TEXT NOT NULL,
                port INTEGER NOT NULL,
                username TEXT,
                password TEXT,
                credential_revision INTEGER NOT NULL DEFAULT 1,
                endpoint_fingerprint TEXT NOT NULL DEFAULT '',
                notes TEXT
            );
            CREATE TABLE proxy_egress_observations (
                id TEXT PRIMARY KEY,
                proxy_id TEXT NOT NULL,
                endpoint_fingerprint TEXT NOT NULL,
                credential_revision INTEGER NOT NULL,
                egress_ip TEXT,
                country_code TEXT,
                country_name TEXT,
                city TEXT,
                latency_ms INTEGER,
                status TEXT NOT NULL,
                error_code TEXT,
                observed_at TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE profiles (
                id TEXT PRIMARY KEY,
                display_number INTEGER NOT NULL,
                name TEXT NOT NULL,
                fingerprint_seed INTEGER NOT NULL,
                group_id TEXT,
                proxy_id TEXT,
                timezone TEXT,
                locale TEXT,
                clipboard_sync INTEGER NOT NULL DEFAULT 1,
                color_scheme TEXT NOT NULL DEFAULT 'light',
                fingerprint_platform TEXT NOT NULL DEFAULT 'windows',
                font_set_id TEXT,
                include_cjk_fonts INTEGER NOT NULL DEFAULT 1,
                allow_extensions INTEGER NOT NULL DEFAULT 0,
                extension_ids TEXT NOT NULL DEFAULT '[]',
                set_google_default INTEGER NOT NULL DEFAULT 1,
                capture_preview INTEGER NOT NULL DEFAULT 1,
                disable_idle_sleep INTEGER NOT NULL DEFAULT 0,
                restore_session INTEGER NOT NULL DEFAULT 1,
                mute_audio INTEGER NOT NULL DEFAULT 0,
                notes TEXT,
                user_data_dir TEXT NOT NULL,
                sort_order INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE extension_assets (
                id TEXT PRIMARY KEY,
                chromium_id TEXT NOT NULL,
                name TEXT NOT NULL,
                version TEXT NOT NULL,
                manifest_version INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE artifacts (
                id TEXT PRIMARY KEY,
                profile_id TEXT NOT NULL,
                name TEXT NOT NULL,
                kind TEXT NOT NULL,
                storage_path TEXT
            );
            CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE automation_tokens (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                token_hash TEXT NOT NULL,
                revoked INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            """
        )
        conn.execute("INSERT INTO profile_groups VALUES ('grp_prod', 'Production', 'violet', 2)")
        conn.execute(
            "INSERT INTO proxies VALUES ('prx_prod', 'JP-Resi', 'socks5', '198.51.100.77', 1080, 'u_jp', 'p_jp', 2, 'fp_old', 'primary jp')"
        )
        conn.execute(
            "INSERT INTO proxy_egress_observations VALUES ('obs_1', 'prx_prod', 'fp_old', 2, '93.184.216.34', 'JP', 'Japan', 'Tokyo', 42, 'ok', NULL, '2026-12-03T10:00:00Z', '2026-12-03T10:00:00Z')"
        )
        conn.execute(
            "INSERT INTO profiles VALUES ('prf_0095', 95, 'Live-95', 778899, 'grp_prod', 'prx_prod', 'Asia/Tokyo', 'en-US', 0, 'dark', 'macos', 'legacy_mac_hash', 0, 1, '[\"ext_bitwarden\"]', 0, 0, 1, 0, 1, 'critical live account', '/data/profiles/prf_0095/profile', 7)"
        )
        conn.execute(
            "INSERT INTO extension_assets VALUES ('ext_bitwarden', 'nngceckbapebfimnlniiiahkandclblb', 'Bitwarden', '2026.11.0', 3, '2026-12-03T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO artifacts VALUES ('art_1', 'prf_0095', 'doc.md', 'upload', '/data/artifacts/prf_0095/uploads/art_1/doc.md')"
        )
        conn.execute("INSERT INTO settings VALUES ('runtime.idle_sleep_minutes', '25')")
        conn.execute("INSERT INTO settings VALUES ('ui.theme', '\"dark\"')")
        conn.execute(
            "INSERT INTO automation_tokens VALUES ('tok_legacy_1', 'ci-bot', ?, 0, '2026-12-03T00:00:00Z')",
            (tok_hash,),
        )
        conn.commit()
    finally:
        conn.close()
    return tok_hash


class CutoverCleanSlateScriptTest(unittest.TestCase):
    # Removed obsolete `< 50_000 total lines` test because the full original frontend UI
    # (`src/frontend/src/app` & `src/frontend/src/features`) was restored per user decision,
    # while all retired multi-daemon backend & legacy Docker trees remain pruned.
    def test_retired_backend_and_docker_trees_are_pruned(self) -> None:
        report = compute_loc_audit(REPO_ROOT)
        self.assertEqual(report.retired_lines, 0)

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

            with self.assertRaises(FileNotFoundError):
                execute_prune_legacy(fake_repo, verified_seal_dir=root / "nonexistent_seal")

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

    def test_full_production_schema_lossless_seal_and_cli_migration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legacy_db = root / "cbrowser.db"
            tok_hash = _create_production_legacy_sqlite(legacy_db)

            legacy_profiles = root / "legacy_profiles"
            (legacy_profiles / "prf_0095" / "profile" / "Default").mkdir(parents=True)
            (legacy_profiles / "prf_0095" / "profile" / "Default" / "Cookies").write_bytes(b"real-sqlite-cookie-bytes")

            legacy_fonts = root / "legacy_fonts"
            (legacy_fonts / "macos" / "legacy_mac_hash").mkdir(parents=True)
            (legacy_fonts / "macos" / "legacy_mac_hash" / "SFPro.ttf").write_bytes(b"MAC_FONT_BYTES")

            legacy_exts = root / "legacy_exts"
            (legacy_exts / "ext_bitwarden").mkdir(parents=True)
            (legacy_exts / "ext_bitwarden" / "manifest.json").write_text('{"manifest_version":3,"name":"Bitwarden","version":"2026.11.0"}', encoding="utf-8")

            legacy_arts = root / "legacy_arts"
            (legacy_arts / "prf_0095" / "uploads" / "art_1").mkdir(parents=True)
            (legacy_arts / "prf_0095" / "uploads" / "art_1" / "doc.md").write_bytes(b"hello-doc")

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
                    "--legacy-extensions",
                    str(legacy_exts),
                    "--legacy-artifacts",
                    str(legacy_arts),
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
            exts = ManagedExtensionCatalog(target_root / "vault" / "extensions", vault)
            arts = ProfileArtifactCatalog(target_root / "artifacts")
            try:
                prof = store.profiles["prf_0095"]
                self.assertEqual(prof.display_number, 95)
                self.assertEqual(prof.color_scheme, "dark")
                self.assertTrue(prof.mute_audio)
                self.assertTrue(prof.allow_extensions)
                self.assertEqual(prof.extension_ids, ("ext_bitwarden",))
                self.assertEqual(prof.notes, "critical live account")
                self.assertEqual(prof.sort_order, 7)
                self.assertTrue(prof.disable_idle_sleep)
                self.assertEqual(prof.clipboard_mode, "isolated")

                prx = store.proxies["prx_prod"]
                assert prx.observation is not None
                self.assertEqual((prx.observation.country_code, prx.observation.city, prx.observation.latency_ms), ("JP", "Tokyo", 42))
                self.assertEqual((snaps.profile_dir("prf_0095") / "Default" / "Cookies").read_bytes(), b"real-sqlite-cookie-bytes")
                self.assertEqual(store.automation_tokens["tok_legacy_1"].sha256_digest, tok_hash)
                self.assertIn("ext_bitwarden", exts.extensions)
                self.assertEqual(len(arts.list_for_profile("prf_0095")), 1)

                coord = ZygoteSandboxCoordinator(store, snaps, vault)
                spec = asyncio.run(coord.start_profile("prf_0095"))
                self.assertTrue(spec.readonly_font_mount.is_dir())
                self.assertEqual(len(spec.readonly_extension_mounts), 1)
            finally:
                store.close()
