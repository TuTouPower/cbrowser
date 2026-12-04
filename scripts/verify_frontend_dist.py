"""Verify the built native frontend bundle, design-system CSS tokens, and build freshness."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DIST = REPO_ROOT / "src" / "frontend" / "dist"
STAMP_NAME = "build-stamp.json"
MODULE_TAG = re.compile(r'<script[^>]+type="module"[^>]*>')

REQUIRED_INPUTS = ("index.html", "package.json", "package-lock.json")
REQUIRED_DIRS = ("src",)
CONFIG_INPUTS = (
    "vite.config.ts",
    "tsconfig.json",
)
REPO_INPUTS = ("DESIGN.md",)
SOURCE_DIRS = ("src", "public")
ENV_VALUE_ALLOWLIST: tuple[str, ...] = ()
STAMP_VERSION = 2


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def frontend_input_manifest(
    frontend_dir: Path = REPO_ROOT / "src" / "frontend",
) -> dict:
    """Compute the declared build-input set with per-file content hashes."""
    files: dict[str, str] = {}
    for name in REQUIRED_INPUTS:
        path = frontend_dir / name
        if not path.is_file():
            raise RuntimeError(
                f"Required frontend build input missing: {path}; cannot stamp or verify"
            )
        files[name] = _file_sha256(path)
    for name in CONFIG_INPUTS:
        path = frontend_dir / name
        if path.is_file():
            files[name] = _file_sha256(path)
    for name in REPO_INPUTS:
        path = REPO_ROOT / name
        if path.is_file():
            files[f"repo:{name}"] = _file_sha256(path)
    for dirname in REQUIRED_DIRS:
        if not (frontend_dir / dirname).is_dir():
            raise RuntimeError(
                f"Required frontend source directory missing: {frontend_dir / dirname}; "
                "cannot stamp or verify"
            )
    for dirname in SOURCE_DIRS:
        root = frontend_dir / dirname
        if root.is_dir():
            for path in sorted(root.rglob("*")):
                if path.is_file():
                    rel = path.relative_to(frontend_dir).as_posix()
                    files[rel] = _file_sha256(path)
    for path in sorted(frontend_dir.iterdir()):
        if path.is_file() and (path.name == ".env" or path.name.startswith(".env.")):
            files[path.name] = _file_sha256(path)
    env: dict[str, str] = {}
    for name in ENV_VALUE_ALLOWLIST:
        if name in os.environ:
            env[name] = hashlib.sha256(os.environ[name].encode()).hexdigest()
    return {"files": files, "env": env}


def _manifest_digest(manifest: dict) -> str:
    digest = hashlib.sha256()
    for rel in sorted(manifest["files"]):
        digest.update(rel.encode())
        digest.update(b"\0")
        digest.update(manifest["files"][rel].encode())
        digest.update(b"\0")
    for name in sorted(manifest["env"]):
        digest.update(f"env:{name}".encode())
        digest.update(b"\0")
        digest.update(manifest["env"][name].encode())
        digest.update(b"\0")
    return digest.hexdigest()


def frontend_source_hash(frontend_dir: Path = REPO_ROOT / "src" / "frontend") -> str:
    """Hash all source inputs that must be reflected in a fresh dist build."""
    return _manifest_digest(frontend_input_manifest(frontend_dir))


def write_frontend_build_stamp(
    dist_dir: Path, frontend_dir: Path = REPO_ROOT / "src" / "frontend"
) -> Path:
    manifest = frontend_input_manifest(frontend_dir)
    stamp = dist_dir / STAMP_NAME
    stamp.parent.mkdir(parents=True, exist_ok=True)
    stamp.write_text(
        json.dumps(
            {
                "version": STAMP_VERSION,
                "source_sha256": _manifest_digest(manifest),
                "files": manifest["files"],
                "env": manifest["env"],
            },
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    return stamp


def verify_frontend_build_freshness(
    dist_dir: Path, frontend_dir: Path = REPO_ROOT / "src" / "frontend"
) -> None:
    stamp = dist_dir / STAMP_NAME
    if not stamp.is_file():
        raise RuntimeError(
            f"Frontend build stamp missing at {stamp}; rebuild with npm run build"
        )
    try:
        recorded = json.loads(stamp.read_text(encoding="utf-8"))
        recorded_files = recorded["files"]
        recorded_env = recorded["env"]
        recorded_digest = recorded["source_sha256"]
        if (
            recorded["version"] != STAMP_VERSION
            or not isinstance(recorded_files, dict)
            or not isinstance(recorded_env, dict)
        ):
            raise ValueError("stamp shape")
    except (OSError, ValueError, KeyError, TypeError):
        raise RuntimeError("Frontend build stamp is unreadable; rebuild required") from None
    current = frontend_input_manifest(frontend_dir)
    if (
        recorded_files != current["files"]
        or recorded_env != current["env"]
        or recorded_digest != _manifest_digest(current)
    ):
        raise RuntimeError(
            "Frontend dist is stale relative to current source; run npm run build"
        )


def verify_frontend_dist(
    dist_dir: Path = DEFAULT_DIST,
    *,
    check_freshness: bool = False,
    frontend_dir: Path = REPO_ROOT / "src" / "frontend",
) -> None:
    """Fail closed when the production dist is incomplete, leaks legacy selkies, or violates CSS token rules."""
    if (dist_dir / "selkies").exists():
        raise RuntimeError(
            f"Legacy selkies directory must not exist in dist: {dist_dir / 'selkies'}"
        )

    index_path = dist_dir / "index.html"
    if not index_path.is_file():
        raise RuntimeError(f"Frontend entry index.html missing: {index_path}")

    index_html = index_path.read_text(encoding="utf-8")
    if MODULE_TAG.search(index_html) is None:
        raise RuntimeError("Frontend index.html has no type=\"module\" script bundle")

    assets_dir = dist_dir / "assets"
    js_files = list(assets_dir.glob("*.js")) if assets_dir.is_dir() else []
    if not js_files:
        raise RuntimeError(f"Generated JS bundle missing under {assets_dir}")

    css_files = list(assets_dir.glob("*.css")) if assets_dir.is_dir() else []
    css_text = "\n".join(
        path.read_text(encoding="utf-8", errors="ignore") for path in css_files
    )
    if ".bg-accent" not in css_text:
        raise RuntimeError(
            "Generated CSS is missing .bg-accent (Button primary class)"
        )
    if "--color-accent" not in css_text:
        raise RuntimeError("Generated CSS is missing --color-accent design token")
    if "--color-surface" not in css_text:
        raise RuntimeError("Generated CSS is missing --color-surface design token")
    if re.search(
        r"\.bg-(?:slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|"
        r"green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose)"
        r"-\d{2,3}",
        css_text,
    ):
        raise RuntimeError("Generated CSS leaks a default palette class")
    if check_freshness:
        verify_frontend_build_freshness(dist_dir, frontend_dir=frontend_dir)
    print(f"Verified frontend dist: {dist_dir}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Verify native frontend dist bundle, CSS tokens, and build freshness"
    )
    parser.add_argument(
        "--dist",
        type=Path,
        default=DEFAULT_DIST,
        help="Frontend dist directory to verify",
    )
    parser.add_argument("--check-freshness", action="store_true")
    args = parser.parse_args()
    verify_frontend_dist(args.dist, check_freshness=args.check_freshness)


if __name__ == "__main__":
    main()
