"""Shared unit fixtures for clean-slate single-core test suites."""

from pathlib import Path

import pytest

from cbrowser.font_sets import import_font_set


@pytest.fixture
def temp_db_path(tmp_path: Path) -> Path:
    return tmp_path / "test_legacy.db"


@pytest.fixture
def fixture_font_set(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """Create one sealed sample Windows font set on a private root."""
    source = tmp_path / "font-src"
    source.mkdir()
    (source / "arial.ttf").write_bytes(b"FONT:arial")
    (source / "calibri.ttf").write_bytes(b"FONT:calibri")
    root = tmp_path / "fonts"
    result = import_font_set("windows", [str(source)], "v1", root=str(root))
    monkeypatch.setenv("CBROWSER_FONTS_DIR", str(root))
    return result["set_id"]
