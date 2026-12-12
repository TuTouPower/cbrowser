"""t051 Area E: active container-side font set audit helper (check_font_sets).

t0370: removed db_inspect / db_backup / db_restore test cases along with the
retired SQLite database deploy scripts, keeping live check_font_sets coverage.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"


def _run(script: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPTS / script), *args],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,  # callers assert on returncode/output
    )


# ---------------------------------------------------------------- check_font_sets

def _valid_font_set(root: Path) -> Path:
    font = b"fake font bytes"
    set_dir = root / "windows" / "set-1"
    set_dir.mkdir(parents=True)
    (set_dir / "Arial.ttf").write_bytes(font)
    manifest = {
        "files": [
            {"name": "Arial.ttf", "sha256": hashlib.sha256(font).hexdigest()}
        ]
    }
    (set_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return set_dir


def test_check_font_sets_missing_dir_warns_without_blocking(tmp_path: Path):
    result = _run("check_font_sets.py", "--fonts-dir", str(tmp_path / "fonts"))
    assert result.returncode == 0
    assert "WARNING" in result.stdout
    assert "fonts" in result.stdout.lower()


def test_check_font_sets_valid_set_reports_ok(tmp_path: Path):
    fonts = tmp_path / "fonts"
    _valid_font_set(fonts)
    result = _run("check_font_sets.py", "--fonts-dir", str(fonts))
    assert result.returncode == 0, result.stderr
    assert "WARNING" not in result.stdout
    assert "ok" in result.stdout.lower()
    assert "windows/set-1" in result.stdout


def test_check_font_sets_invalid_set_warns_without_blocking(tmp_path: Path):
    fonts = tmp_path / "fonts"
    set_dir = fonts / "macos" / "broken"
    set_dir.mkdir(parents=True)
    (set_dir / "manifest.json").write_text(
        json.dumps({"files": [{"name": "Missing.ttf", "sha256": "0" * 64}]}),
        encoding="utf-8",
    )
    result = _run("check_font_sets.py", "--fonts-dir", str(fonts))
    assert result.returncode == 0
    assert "WARNING" in result.stdout
    assert "macos/broken" in result.stdout
