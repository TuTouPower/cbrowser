"""A30: the frontend build-wiring checks must run in the regular unit suite.

The file only uses a temporary dist plus pure-Python verification, so the
gate's E2E skip would otherwise hide every negative case (D: A30).
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
UNIT_FILE = REPO_ROOT / "tests" / "unit" / "test_frontend_build_wiring.py"
E2E_FILE = REPO_ROOT / "tests" / "e2e" / "test_frontend_build_wiring.py"

EXPECTED_NATIVE_CASES = {
    "test_package_build_eliminates_selkies_vendor_and_runs_dist_verification",
    "test_frontend_gate_checks_pinned_node_version",
    "test_retired_selkies_assets_scripts_and_dependencies_are_absent",
    "test_retired_internal_openapi_and_legacy_export_script_are_absent",
    "test_valid_native_dist_passes",
    "test_missing_index_html_fails",
    "test_missing_module_script_in_index_fails",
    "test_residual_selkies_directory_in_dist_fails",
    "test_missing_button_primary_class_fails",
    "test_default_palette_class_fails",
    "test_stale_build_stamp_fails_freshness_check",
}


def test_build_wiring_lives_in_unit_suite() -> None:
    assert UNIT_FILE.is_file()
    assert not E2E_FILE.exists()


# Retired in t134 (following p209 removal of cbrowser_internal.json / export_openapi.py):
# removed `test_t131_native_build_wiring_cases_and_negatives_preserved` which asserted the
# 10-case pre-t134 set, replaced by `test_t134_native_build_wiring_cases_and_negatives_preserved`.
def test_t134_native_build_wiring_cases_and_negatives_preserved() -> None:
    source = UNIT_FILE.read_text(encoding="utf-8")
    found = set(re.findall(r"^def (test_\w+)\(", source, re.MULTILINE))
    assert found == EXPECTED_NATIVE_CASES
    assert source.count("pytest.raises(RuntimeError") == 6


def test_no_e2e_prerequisites() -> None:
    source = UNIT_FILE.read_text(encoding="utf-8")
    for marker in ("require_e2e_env", "docker.from_env", "CBROWSER_", "HOST_CHROME"):
        assert marker not in source
