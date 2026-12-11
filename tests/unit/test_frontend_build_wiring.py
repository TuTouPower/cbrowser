"""Mechanical wiring and dist verification for the zero-Selkies native frontend build (t125)."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

import pytest

from scripts.verify_frontend_dist import verify_frontend_dist, write_frontend_build_stamp

REPO_ROOT = Path(__file__).resolve().parents[2]

MODULE_TAG = '<script type="module" crossorigin src="/assets/index-abc123.js"></script>'


def _write_native_dist(
    tmp_path: Path,
    *,
    index_html: str | None = None,
    css_text: str | None = None,
) -> Path:
    dist = tmp_path / "dist"
    assets = dist / "assets"
    assets.mkdir(parents=True)
    if index_html is None:
        index_html = f"<!doctype html><html><head>{MODULE_TAG}</head><body><div id=\"root\"></div></body></html>"
    (dist / "index.html").write_text(index_html, encoding="utf-8")
    (assets / "index-abc123.js").write_text("console.log('app');\n", encoding="utf-8")
    if css_text is None:
        css_text = (
            "@theme{--color-*: initial;--color-accent:#006edc;--color-surface:#f7fbf8}"
            ".bg-accent{background-color:var(--color-accent)}\n"
        )
    (assets / "index-abc123.css").write_text(css_text, encoding="utf-8")
    return dist


# t125 AC-001 contract change: replaces legacy Selkies vendor/verify/vite.selkies.config.ts
# assertions with native single-bundle build + verify:dist wiring assertions.
def test_package_build_eliminates_selkies_vendor_and_runs_dist_verification() -> None:
    package = json.loads(
        (REPO_ROOT / "src" / "frontend" / "package.json").read_text(encoding="utf-8")
    )
    scripts = package["scripts"]
    assert "vendor:selkies" not in scripts
    assert "verify:selkies" not in scripts
    assert "prebuild" not in scripts
    assert "vite.selkies.config.ts" not in scripts["build"]
    assert scripts["build"] == "npm run check:node && tsc -b && vite build"
    assert scripts["verify:dist"] == "python3 ../../scripts/verify_frontend_dist.py --check-freshness"
    assert scripts["postbuild"] == "python3 ../../scripts/write_frontend_build_stamp.py && npm run verify:dist"


def test_frontend_gate_checks_pinned_node_version() -> None:
    package = json.loads(
        (REPO_ROOT / "src" / "frontend" / "package.json").read_text(encoding="utf-8")
    )
    assert package["engines"]["node"] == ">=26.13.0 <27"
    scripts = package["scripts"]
    assert scripts["check:node"] == "node scripts/check_node.mjs"
    assert scripts["pretest"] == "npm run check:node"
    assert scripts["build"].startswith("npm run check:node && ")
    checker = REPO_ROOT / "src" / "frontend" / "scripts" / "check_node.mjs"
    assert checker.is_file()
    body = checker.read_text(encoding="utf-8")
    assert "engines" in body and "process.exit(1)" in body
    assert "process.versions.node" in body


def test_retired_selkies_assets_scripts_and_dependencies_are_absent() -> None:
    retired_paths = (
        "src/frontend/public/selkies",
        "src/frontend/vite.selkies.config.ts",
        "src/frontend/src/features/browser-session/selkies_adapter_entry.ts",
        "src/frontend/src/features/browser-session/selkies_profile_id.ts",
        "src/frontend/src/features/browser-session/adapter.ts",
        "src/frontend/src/features/browser-session/viewer_context.ts",
        "config/selkies",
        "scripts/vendor_selkies_web.py",
        "scripts/build_selkies_controlled.py",
        "scripts/ensure_selkies_wheel_cache.py",
    )
    for rel in retired_paths:
        assert not (REPO_ROOT / rel).exists(), f"retired Selkies path still exists: {rel}"

    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    for group_name, deps in pyproject.get("dependency-groups", {}).items():
        for dep in deps:
            assert "selkies" not in str(dep).lower(), f"selkies still in group {group_name}: {dep}"

    lock = tomllib.loads((REPO_ROOT / "uv.lock").read_text(encoding="utf-8"))
    locked_names = {pkg["name"].lower() for pkg in lock.get("package", [])}
    assert "selkies" not in locked_names


def test_retired_internal_openapi_and_legacy_export_script_are_absent() -> None:
    """t134 / p209: single-core retains only schemas/openapi/cbrowser_v1.json."""
    assert (REPO_ROOT / "schemas" / "openapi" / "cbrowser_v1.json").is_file()
    assert not (REPO_ROOT / "schemas" / "openapi" / "cbrowser_internal.json").exists()
    assert not (REPO_ROOT / "scripts" / "export_openapi.py").exists()


def test_valid_native_dist_passes(tmp_path: Path) -> None:
    dist = _write_native_dist(tmp_path)
    verify_frontend_dist(dist)


def test_missing_index_html_fails(tmp_path: Path) -> None:
    dist = _write_native_dist(tmp_path)
    (dist / "index.html").unlink()
    with pytest.raises(RuntimeError, match="index.html"):
        verify_frontend_dist(dist)


def test_missing_module_script_in_index_fails(tmp_path: Path) -> None:
    dist = _write_native_dist(tmp_path, index_html="<html><head></head><body></body></html>")
    with pytest.raises(RuntimeError, match="module"):
        verify_frontend_dist(dist)


def test_residual_selkies_directory_in_dist_fails(tmp_path: Path) -> None:
    dist = _write_native_dist(tmp_path)
    (dist / "selkies").mkdir()
    with pytest.raises(RuntimeError, match="selkies"):
        verify_frontend_dist(dist)


def test_missing_button_primary_class_fails(tmp_path: Path) -> None:
    dist = _write_native_dist(
        tmp_path,
        css_text="@theme{--color-*: initial;--color-accent:#006edc;--color-surface:#f7fbf8}\n",
    )
    with pytest.raises(RuntimeError, match=r"missing \.bg-accent"):
        verify_frontend_dist(dist)


def test_default_palette_class_fails(tmp_path: Path) -> None:
    dist = _write_native_dist(tmp_path)
    css = (dist / "assets" / "index-abc123.css").read_text(encoding="utf-8")
    (dist / "assets" / "index-abc123.css").write_text(
        css + ".bg-red-500{color:red}\n", encoding="utf-8"
    )
    with pytest.raises(RuntimeError, match="default palette"):
        verify_frontend_dist(dist)


def test_stale_build_stamp_fails_freshness_check(tmp_path: Path) -> None:
    frontend = tmp_path / "frontend"
    (frontend / "src").mkdir(parents=True)
    (frontend / "src" / "main.ts").write_text("export const v = 1;\n", encoding="utf-8")
    (frontend / "index.html").write_text("<html></html>", encoding="utf-8")
    (frontend / "package.json").write_text("{}", encoding="utf-8")
    (frontend / "package-lock.json").write_text("{}", encoding="utf-8")
    dist = _write_native_dist(tmp_path)
    write_frontend_build_stamp(dist, frontend)
    verify_frontend_dist(dist, check_freshness=True, frontend_dir=frontend)

    (frontend / "src" / "main.ts").write_text("export const v = 2;\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="stale"):
        verify_frontend_dist(dist, check_freshness=True, frontend_dir=frontend)
