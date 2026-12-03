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
)
from cbrowser.next_core import create_offline_legacy_seal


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
