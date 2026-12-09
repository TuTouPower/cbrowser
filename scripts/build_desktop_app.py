"""Build the macOS desktop ``.app`` bundle.

The bundle is a thin native host plus the single-core control hub:

- ``Contents/MacOS/<executable>``: a Swift ``AppKit + WKWebView`` window
  shell compiled with ``/usr/bin/swiftc``;
- ``Contents/Resources/python``: a relocatable copy of the Python runtime
  with the API dependency group installed;
- ``Contents/Resources/backend``: the ``cbrowser`` Python package;
- ``Contents/Resources/static``: the built ``src/frontend/dist``.
- ``Contents/Resources/desktop_build.json``: version identity.

The CloakBrowser engine is deliberately *not* bundled; the existing
``engine_artifacts`` flow downloads and verifies it on first launch.

The output is a normal directory tree and can be regenerated at any time
from the same commit. It does not depend on Docker.
"""

from __future__ import annotations

import argparse
import json
import logging
import platform
import shutil
import subprocess
import sys
import tomllib
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger("build_desktop_app")

ROOT = Path(__file__).resolve().parents[1]
EXECUTABLE_NAME = "CbrowserDesktop"
DEFAULT_BUNDLE_NAME = "CBrowser"
DEFAULT_OUTPUT = ROOT / "dist_native"
DEFAULT_STATIC_DIR = ROOT / "src" / "frontend" / "dist"
DEFAULT_BACKEND_DIR = ROOT / "src" / "backend" / "cbrowser"
DEFAULT_REQUIREMENTS = ROOT / "config" / "docker" / "api_runtime" / "requirements.txt"
SHELL_SOURCE = ROOT / "src" / "desktop" / "shell" / "main.swift"
MENUBAR_ICONS = (
    ROOT / "src" / "desktop" / "resources" / "menubar-template.png",
    ROOT / "src" / "desktop" / "resources" / "menubar-template@2x.png",
)
INFO_TEMPLATE = ROOT / "src" / "desktop" / "Info.plist.template"
BUILD_STAMP = "desktop_build.json"
_IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store")


class BuildError(RuntimeError):
    """The desktop bundle cannot be assembled."""


def read_version(root: Path = ROOT) -> str:
    with (root / "pyproject.toml").open("rb") as handle:
        return str(tomllib.load(handle)["project"]["version"])


def _run(command: list[str], *, cwd: Path = ROOT, capture: bool = False) -> subprocess.CompletedProcess[str]:
    logger.info("run: %s", " ".join(command))
    return subprocess.run(
        command,
        cwd=cwd,
        check=True,
        text=True,
        capture_output=capture,
    )


def git_commit(root: Path = ROOT) -> str:
    try:
        return _run(["git", "rev-parse", "HEAD"], cwd=root, capture=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def git_dirty(root: Path = ROOT) -> bool:
    try:
        status = _run(["git", "status", "--porcelain"], cwd=root, capture=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return False
    return bool(status.strip())


def git_build_number(root: Path = ROOT) -> str:
    try:
        return _run(["git", "rev-list", "--count", "HEAD"], cwd=root, capture=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "0"


def _copytree(source: Path, destination: Path) -> None:
    if not source.is_dir():
        raise BuildError(f"missing source directory: {source}")
    shutil.copytree(source, destination, symlinks=True, ignore=_IGNORE)


def copy_frontend(static_dir: Path, destination: Path) -> None:
    index = static_dir / "index.html"
    if not index.is_file():
        raise BuildError(
            f"frontend build missing at {static_dir}; run `npm --prefix src/frontend run build` first"
        )
    _copytree(static_dir, destination)


def copy_backend(backend_dir: Path, destination: Path) -> None:
    if not (backend_dir / "__init__.py").is_file():
        raise BuildError(f"backend package missing at {backend_dir}")
    _copytree(backend_dir, destination)


def provision_python(
    destination: Path,
    *,
    python_base: Path | None = None,
    requirements: Path = DEFAULT_REQUIREMENTS,
) -> str:
    """Copy a relocatable CPython prefix and install the API dependency group."""
    base = Path(python_base) if python_base else Path(sys.base_prefix)
    if not (base / "bin" / "python3").exists():
        raise BuildError(f"python base prefix has no bin/python3: {base}")
    _copytree(base, destination)
    python = destination / "bin" / "python3"
    if shutil.which("uv"):
        _run(
            [
                "uv", "pip", "install",
                "--python", str(python),
                "--no-progress",
                "-r", str(requirements),
            ]
        )
    else:
        _run([str(python), "-m", "pip", "install", "--no-input", "-r", str(requirements)])
    version = _run([str(python), "-c", "import sys; print(sys.version.split()[0])"], capture=True).stdout.strip()
    return version


def compile_shell(
    executable: Path,
    *,
    swiftc: Path = Path("/usr/bin/swiftc"),
) -> None:
    if not Path(swiftc).exists():
        raise BuildError(f"swiftc not found: {swiftc}")
    if not SHELL_SOURCE.is_file():
        raise BuildError(f"window shell source missing: {SHELL_SOURCE}")
    executable.parent.mkdir(parents=True, exist_ok=True)
    _run(
        [
            str(swiftc), "-O",
            "-framework", "AppKit",
            "-framework", "WebKit",
            "-o", str(executable),
            str(SHELL_SOURCE),
        ]
    )


def write_info_plist(path: Path, *, version: str, build_number: str, executable: str) -> None:
    text = INFO_TEMPLATE.read_text(encoding="utf-8")
    text = text.replace("{{VERSION}}", version).replace("{{BUILD}}", build_number)
    text = text.replace("{{EXECUTABLE}}", executable)
    path.write_text(text, encoding="utf-8")


def write_build_stamp(
    path: Path,
    *,
    version: str,
    build_number: str,
    git_sha: str,
    dirty: bool,
    built_at: str,
    python_version: str,
) -> None:
    stamp = {
        "product": "cbrowser",
        "version": version,
        "build_number": build_number,
        "git_commit": git_sha,
        "git_dirty": dirty,
        "built_at": built_at,
        "architecture": platform.machine(),
        "python_version": python_version,
        "engine_bundled": False,
        "components": {
            "control_hub": "cbrowser.next_core",
            "frontend": "src/frontend/dist",
            "window_shell": "AppKit+WKWebView",
            "launcher": "cbrowser.next_core.cli serve --desktop",
        },
    }
    path.write_text(json.dumps(stamp, indent=2) + "\n", encoding="utf-8")


def adhoc_sign(app: Path) -> bool:
    codesign = shutil.which("codesign")
    if not codesign:
        return False
    try:
        _run([codesign, "--force", "--deep", "--sign", "-", str(app)])
        return True
    except subprocess.CalledProcessError:
        logger.warning("adhoc codesign failed; the bundle is still runnable locally")
        return False


def build_desktop_app(
    *,
    output_dir: Path | str = DEFAULT_OUTPUT,
    version: str | None = None,
    build_number: str | None = None,
    bundle_name: str = DEFAULT_BUNDLE_NAME,
    static_dir: Path | str = DEFAULT_STATIC_DIR,
    backend_dir: Path | str = DEFAULT_BACKEND_DIR,
    python_base: Path | str | None = None,
    requirements: Path | str = DEFAULT_REQUIREMENTS,
    install_python: bool = True,
    compile_window_shell: bool = True,
    shell_binary: Path | str | None = None,
    codesign: bool = True,
    built_at: str | None = None,
    root: Path = ROOT,
) -> Path:
    """Assemble ``<output_dir>/<bundle_name>.app`` and return its path."""
    resolved_version = version or read_version(root)
    resolved_build = build_number or git_build_number(root)
    output = Path(output_dir)
    if not output.is_absolute():
        output = root / output
    app = output / f"{bundle_name}.app"
    if app.exists():
        shutil.rmtree(app)

    contents = app / "Contents"
    macos_dir = contents / "MacOS"
    resources = contents / "Resources"
    macos_dir.mkdir(parents=True)
    resources.mkdir(parents=True)

    executable = macos_dir / EXECUTABLE_NAME
    if shell_binary is not None:
        shutil.copy2(Path(shell_binary), executable)
        executable.chmod(0o755)
    elif compile_window_shell:
        compile_shell(executable)
    else:
        raise BuildError("compile_window_shell=False requires shell_binary")

    for icon in MENUBAR_ICONS:
        if not icon.is_file():
            raise BuildError(f"menubar template icon missing: {icon}")
        shutil.copy2(icon, resources / icon.name)
    copy_frontend(Path(static_dir), resources / "static")
    copy_backend(Path(backend_dir), resources / "backend" / "cbrowser")

    python_version = "not-bundled"
    if install_python:
        python_version = provision_python(
            resources / "python",
            python_base=Path(python_base) if python_base else None,
            requirements=Path(requirements),
        )

    write_info_plist(
        contents / "Info.plist",
        version=resolved_version,
        build_number=resolved_build,
        executable=EXECUTABLE_NAME,
    )
    write_build_stamp(
        resources / BUILD_STAMP,
        version=resolved_version,
        build_number=resolved_build,
        git_sha=git_commit(root),
        dirty=git_dirty(root),
        built_at=built_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        python_version=python_version,
    )
    (contents / "PkgInfo").write_bytes(b"APPL????")

    if codesign:
        adhoc_sign(app)
    return app


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(prog="build_desktop_app.py", description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--version", default=None)
    parser.add_argument("--build-number", default=None)
    parser.add_argument("--bundle-name", default=DEFAULT_BUNDLE_NAME)
    parser.add_argument("--static-dir", type=Path, default=DEFAULT_STATIC_DIR)
    parser.add_argument("--backend-dir", type=Path, default=DEFAULT_BACKEND_DIR)
    parser.add_argument("--python-base", type=Path, default=None)
    parser.add_argument("--requirements", type=Path, default=DEFAULT_REQUIREMENTS)
    parser.add_argument("--skip-python", action="store_true", help="Assemble without the bundled runtime")
    parser.add_argument("--skip-compile", action="store_true", help="Reuse a prebuilt shell binary")
    parser.add_argument("--shell-binary", type=Path, default=None)
    parser.add_argument("--skip-frontend-build", action="store_true")
    parser.add_argument("--no-codesign", action="store_true")
    args = parser.parse_args(argv)

    if not args.skip_frontend_build:
        _run(["npm", "--prefix", str(ROOT / "src" / "frontend"), "run", "build"])

    try:
        app = build_desktop_app(
            output_dir=args.output,
            version=args.version,
            build_number=args.build_number,
            bundle_name=args.bundle_name,
            static_dir=args.static_dir,
            backend_dir=args.backend_dir,
            python_base=args.python_base,
            requirements=args.requirements,
            install_python=not args.skip_python,
            compile_window_shell=not args.skip_compile,
            shell_binary=args.shell_binary,
            codesign=not args.no_codesign,
        )
    except (BuildError, subprocess.CalledProcessError) as exc:
        logger.error("desktop build failed: %s", exc)
        return 1
    print(app)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
