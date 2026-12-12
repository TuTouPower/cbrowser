"""t041 AC-008 repository-side font hygiene guards (static, no Docker).

Platform font binaries stay out of Git and runtime mounts are read-only.
Deployment uses the Browser image's locked archive.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FONT_SUFFIXES = {".ttf", ".ttc", ".otf", ".otc", ".fon"}
EXCLUDED_PREFIXES = (".repo_template/", "docs/archive/")
DOCKER_DIR = ROOT / "config" / "docker"
ZYGOTE_DOCKERFILE = DOCKER_DIR / "single_core" / "Dockerfile.zygote"
BASE_FONTS_DIR = "/opt/cbrowser-base-fonts"
FONT_DIR_MARKERS = ("CBROWSER_FONTS_DIR", "/data/fonts", "data/fonts")
FONT_EXT_RE = re.compile(r"\.(ttf|ttc|otf|otc|fon)\b", re.IGNORECASE)


def _tracked_files() -> list[str]:
    """Return NUL-safe list of git-tracked paths relative to the repo root."""
    output = subprocess.check_output(
        ["git", "ls-files", "-z"], cwd=ROOT, text=False
    ).decode("utf-8")
    return [name for name in output.split("\0") if name]


def _dockerfiles() -> list[Path]:
    """Every active config/docker/single_core/Dockerfile.* in sorted order."""
    return sorted(
        p
        for p in (DOCKER_DIR / "single_core").glob("Dockerfile.*")
        if not p.name.endswith(".dockerignore")
    )


def test_no_tracked_font_binaries() -> None:
    """AC-008: no platform font binary is committed to the repository."""
    hits = [
        name
        for name in _tracked_files()
        if Path(name).suffix.lower() in FONT_SUFFIXES
        and not name.startswith(EXCLUDED_PREFIXES)
    ]
    assert not hits, "Tracked font binaries found:\n" + "\n".join(hits)


def test_dockerfiles_do_not_copy_font_sets() -> None:
    """AC-008: no Dockerfile COPY bakes platform font files or the font dir into an image."""
    offenders: list[str] = []
    for dockerfile in _dockerfiles():
        for lineno, line in enumerate(
            dockerfile.read_text(encoding="utf-8").splitlines(), 1
        ):
            stripped = line.strip()
            if not stripped.upper().startswith("COPY"):
                continue
            if any(marker in line for marker in FONT_DIR_MARKERS) or FONT_EXT_RE.search(line):
                offenders.append(f"{dockerfile.relative_to(ROOT)}:{lineno}: {stripped}")
    assert not offenders, "Dockerfile COPY of font data:\n" + "\n".join(offenders)


def test_zygote_base_fonts_dir_is_outside_default_scan_paths() -> None:
    """AC-008: the Zygote image stages base fonts under /opt/cbrowser-base-fonts."""
    text = ZYGOTE_DOCKERFILE.read_text(encoding="utf-8")
    assert BASE_FONTS_DIR in text
    assert BASE_FONTS_DIR.startswith("/opt/")


# t0370: removed `test_compose_font_directory_mounts_are_read_only` because legacy
# `compose.yaml` was retired; production single-core delivers fonts via SealedAssetVault
# (`/data/vault`) rather than host directory mounts, while `.worktreeinclude` retains
# `data/fonts` for local test assets.


def test_worktreeinclude_registers_shared_font_dir() -> None:
    """AC-008: task worktrees share the same font directory via .worktreeinclude."""
    path = ROOT / ".worktreeinclude"
    assert path.is_file()
    entries = [
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert any("data/fonts" in entry for entry in entries), (
        f".worktreeinclude does not register the font directory: {entries!r}"
    )


def test_font_sets_module_has_no_font_binaries() -> None:
    """AC-008: src/backend/cbrowser/font_sets ships only Python source, never font binaries."""
    module = ROOT / "src" / "backend" / "cbrowser" / "font_sets"
    assert module.is_dir(), f"missing font_sets module: {module}"
    files = [p for p in module.rglob("*") if p.is_file()]
    font_binaries = [
        str(p.relative_to(ROOT))
        for p in files
        if p.suffix.lower() in FONT_SUFFIXES
    ]
    assert not font_binaries, (
        "font binaries inside font_sets module:\n" + "\n".join(font_binaries)
    )
    non_python = [
        str(p.relative_to(ROOT))
        for p in files
        if "__pycache__" not in p.parts and p.suffix.lower() != ".py"
    ]
    assert not non_python, (
        "font_sets module contains non-Python files:\n" + "\n".join(non_python)
    )
    python_sources = [
        p for p in files
        if "__pycache__" not in p.parts and p.suffix == ".py"
    ]
    assert python_sources, "font_sets module has no Python sources"
