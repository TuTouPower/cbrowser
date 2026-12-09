"""t0349 AC-0001 unit tests: desktop bundle assembly and version identity."""

from __future__ import annotations

import json
import re
import shutil
import struct
import subprocess
import tomllib
from pathlib import Path

import pytest

from scripts import build_desktop_app


def _fake_shell(tmp_path: Path) -> Path:
    shell = tmp_path / "CbrowserDesktop"
    shell.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    shell.chmod(0o755)
    return shell


def _fake_static(tmp_path: Path) -> Path:
    static = tmp_path / "dist"
    static.mkdir()
    (static / "index.html").write_text("<html></html>", encoding="utf-8")
    (static / "assets").mkdir()
    (static / "assets" / "app.js").write_text("console.log('x')", encoding="utf-8")
    return static


def _fake_backend(tmp_path: Path) -> Path:
    backend = tmp_path / "cbrowser"
    (backend / "next_core").mkdir(parents=True)
    (backend / "__init__.py").write_text("", encoding="utf-8")
    (backend / "next_core" / "__init__.py").write_text("", encoding="utf-8")
    return backend


def _assemble(tmp_path: Path, *, bundle_name: str = "CBrowser", version: str = "9.9.9") -> Path:
    return build_desktop_app.build_desktop_app(
        output_dir=tmp_path / "out",
        version=version,
        build_number="42",
        bundle_name=bundle_name,
        static_dir=_fake_static(tmp_path),
        backend_dir=_fake_backend(tmp_path),
        install_python=False,
        compile_window_shell=False,
        shell_binary=_fake_shell(tmp_path),
        codesign=False,
        built_at="2026-12-08T00:00:00+00:00",
    )


def test_build_assembles_bundle_layout_and_version_stamp(tmp_path: Path) -> None:
    app = _assemble(tmp_path)

    assert app.name == "CBrowser.app"
    assert (app / "Contents" / "MacOS" / "CbrowserDesktop").is_file()
    assert (app / "Contents" / "Info.plist").is_file()
    assert (app / "Contents" / "Resources" / "static" / "index.html").is_file()
    assert (app / "Contents" / "Resources" / "backend" / "cbrowser" / "__init__.py").is_file()
    assert (app / "Contents" / "Resources" / "menubar-template.png").is_file()
    assert (app / "Contents" / "Resources" / "menubar-template@2x.png").is_file()

    info = (app / "Contents" / "Info.plist").read_text(encoding="utf-8")
    assert "<string>9.9.9</string>" in info
    assert "<string>42</string>" in info
    assert "com.cbrowser.desktop" in info
    assert info.count("<string>CBrowser</string>") == 2

    stamp = json.loads((app / "Contents" / "Resources" / "desktop_build.json").read_text(encoding="utf-8"))
    assert stamp["version"] == "9.9.9"
    assert stamp["build_number"] == "42"
    assert stamp["engine_bundled"] is False
    assert stamp["components"]["control_hub"] == "cbrowser.next_core"
    commit = stamp["git_commit"]
    if commit != "unknown":
        assert re.fullmatch(r"[0-9a-f]{40}", commit), commit
    assert stamp["built_at"] == "2026-12-08T00:00:00+00:00"


def test_build_does_not_bundle_the_cloakbrowser_engine(tmp_path: Path) -> None:
    app = _assemble(tmp_path)
    resources = app / "Contents" / "Resources"
    assert not (resources / "engine-cache").exists()
    assert not any(path.name == "Chromium.app" for path in resources.rglob("*"))


def test_build_rejects_missing_frontend_build(tmp_path: Path) -> None:
    empty = tmp_path / "empty-dist"
    empty.mkdir()
    with pytest.raises(build_desktop_app.BuildError):
        build_desktop_app.build_desktop_app(
            output_dir=tmp_path / "out",
            version="1.0.0",
            static_dir=empty,
            backend_dir=_fake_backend(tmp_path),
            install_python=False,
            compile_window_shell=False,
            shell_binary=_fake_shell(tmp_path),
            codesign=False,
        )


def test_build_compiles_swift_shell_and_signs_bundle(tmp_path: Path) -> None:
    if shutil.which("swiftc") is None or shutil.which("codesign") is None:
        pytest.skip("swiftc/codesign toolchain is not available")
    app = build_desktop_app.build_desktop_app(
        output_dir=tmp_path / "out",
        version="1.2.3",
        build_number="7",
        bundle_name="CBrowser",
        static_dir=_fake_static(tmp_path),
        backend_dir=_fake_backend(tmp_path),
        install_python=False,
        compile_window_shell=True,
        codesign=True,
        built_at="2026-12-08T00:00:00+00:00",
    )
    executable = app / "Contents" / "MacOS" / "CbrowserDesktop"
    magic = struct.unpack(">I", executable.read_bytes()[:4])[0]
    assert magic in {0xCFFAEDFE, 0xCEFAEDFE, 0xCAFEBABE}, hex(magic)
    verify = subprocess.run(
        ["codesign", "--verify", "--deep", "--strict", str(app)],
        capture_output=True,
        text=True,
    )
    assert verify.returncode == 0, verify.stderr


def test_read_version_matches_pyproject() -> None:
    with (build_desktop_app.ROOT / "pyproject.toml").open("rb") as handle:
        expected = tomllib.load(handle)["project"]["version"]
    assert build_desktop_app.read_version() == expected


def test_default_bundle_name_is_cbrowser_capitalized() -> None:
    assert build_desktop_app.DEFAULT_BUNDLE_NAME == "CBrowser"
