"""Install, upgrade and uninstall the macOS desktop app through a symlink.

The built ``.app`` stays where the build produced it; the system
applications directory only holds a symbolic link to it. Replacing the
build output therefore upgrades the app on the next launch, and removing
the link never touches user data under
``~/Library/Application Support/cbrowser``.

Same-name entries are refused by default. ``--replace`` only replaces a
link this tool created (identified by the ``desktop_build.json`` stamp in
its target); ``--force`` is the explicit override for a foreign symlink. A
real application bundle in the way is never deleted, because that would
destroy unrelated software.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

APP_NAME_DEFAULT = "CBrowser"
APP_SUFFIX = ".app"
BUILD_STAMP_NAME = "desktop_build.json"
DATA_ROOT_ENV = "CBROWSER_DESKTOP_DATA_ROOT"
LOG_ROOT_ENV = "CBROWSER_DESKTOP_LOG_DIR"


class InstallError(RuntimeError):
    """A refused or impossible install/uninstall operation."""


def canonical_data_root() -> Path:
    """Default user-level data root ignoring environment overrides."""
    return Path.home() / "Library" / "Application Support" / "cbrowser"


def canonical_log_root() -> Path:
    """Default user-level log directory ignoring environment overrides."""
    return Path.home() / "Library" / "Logs" / "cbrowser"


def default_data_root() -> Path:
    override = os.environ.get(DATA_ROOT_ENV)
    if override:
        return Path(override).expanduser()
    return canonical_data_root()


def log_root_for(data_root: Path | str | None = None, log_root: Path | str | None = None) -> Path:
    """Resolve the log directory paired with a data root.

    A custom data root (via ``data_root`` or ``CBROWSER_DESKTOP_DATA_ROOT``)
    keeps its logs under ``<root>/logs``; only the real user data root
    ``~/Library/Application Support/cbrowser`` maps to
    ``~/Library/Logs/cbrowser``. This keeps a purge of any custom/test
    root away from the developer's real logs.
    """
    if log_root is not None:
        return Path(log_root).expanduser()
    override = os.environ.get(LOG_ROOT_ENV)
    if override:
        return Path(override).expanduser()
    target = default_data_root() if data_root is None else Path(data_root)
    resolved = target.expanduser().resolve()
    if resolved == canonical_data_root().expanduser().resolve():
        return canonical_log_root()
    return resolved / "logs"


def default_log_root() -> Path:
    return log_root_for(None, None)


def default_applications_dir() -> Path:
    """Prefer ``/Applications``; fall back to ``~/Applications`` without admin."""
    preferred = Path("/Applications")
    if os.access(preferred, os.W_OK):
        return preferred
    fallback = Path.home() / "Applications"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def validate_app_bundle(app: Path | str) -> Path:
    path = Path(app).expanduser().resolve()
    if path.suffix != APP_SUFFIX or not path.is_dir():
        raise InstallError(f"not a macOS .app bundle: {path}")
    if not (path / "Contents" / "Info.plist").is_file():
        raise InstallError(f"bundle is missing Contents/Info.plist: {path}")
    return path


def _link_path(applications_dir: Path, name: str) -> Path:
    if not name or "/" in name:
        raise InstallError(f"invalid app name: {name!r}")
    return applications_dir / f"{name}{APP_SUFFIX}"


def is_managed_link(link: Path | str) -> bool:
    """True when ``link`` is a symlink to a bundle this tool built."""
    path = Path(link)
    if not path.is_symlink():
        return False
    target = Path(os.path.realpath(path))
    stamp = target / "Contents" / "Resources" / BUILD_STAMP_NAME
    try:
        payload = json.loads(stamp.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return payload.get("product") == "cbrowser"


def install_link(
    app: Path | str,
    *,
    name: str | None = None,
    applications_dir: Path | str | None = None,
    replace: bool = False,
    force: bool = False,
) -> Path:
    """Create (or atomically replace) the applications-directory symlink."""
    target = validate_app_bundle(app)
    app_name = name or target.stem
    directory = Path(applications_dir) if applications_dir else default_applications_dir()
    directory.mkdir(parents=True, exist_ok=True)
    link = _link_path(directory, app_name)

    if link.is_symlink() or link.exists():
        if not replace:
            raise InstallError(
                f"{link} already exists; pass --replace to replace an existing link"
            )
        if link.is_symlink():
            current = os.path.realpath(link)
            if current == str(target):
                return link
            if not force and not is_managed_link(link):
                raise InstallError(
                    f"{link} points to {current}, which was not created by this "
                    "tool; pass --force to replace a foreign symlink"
                )
        else:
            raise InstallError(
                f"{link} is a real application bundle, not an install link; "
                "remove it manually if you really want to replace it"
            )

    staged = directory / f".{link.name}.{os.getpid()}.tmp"
    staged.unlink(missing_ok=True)
    os.symlink(str(target), staged)
    os.replace(staged, link)
    return link


def link_target(link: Path | str) -> Path:
    """Resolved real target of an install link."""
    path = Path(link)
    if not path.is_symlink():
        raise InstallError(f"{path} is not an install link")
    return Path(os.path.realpath(path))


def installed_version(link: Path | str) -> str | None:
    stamp = link_target(link) / "Contents" / "Resources" / BUILD_STAMP_NAME
    try:
        return str(json.loads(stamp.read_text(encoding="utf-8")).get("version"))
    except (OSError, ValueError):
        return None


@dataclass(frozen=True)
class UninstallReceipt:
    """What uninstall removed and which user paths it deliberately preserved."""

    removed: bool
    data_root: Path
    log_root: Path


def uninstall_link(
    *,
    name: str = APP_NAME_DEFAULT,
    applications_dir: Path | str | None = None,
    data_root: Path | str | None = None,
    log_root: Path | str | None = None,
) -> UninstallReceipt:
    """Remove the install link only; application data is preserved.

    The receipt records the preserved data/log roots so callers and tests
    can assert the actual scope. This function never deletes either path.
    """
    directory = Path(applications_dir) if applications_dir else default_applications_dir()
    link = _link_path(directory, name)
    preserved_data = Path(data_root) if data_root else default_data_root()
    preserved_logs = log_root_for(preserved_data, log_root)
    if not link.is_symlink():
        if link.exists():
            raise InstallError(
                f"{link} is not an install link; refusing to delete a real bundle"
            )
        return UninstallReceipt(False, preserved_data, preserved_logs)
    link.unlink()
    return UninstallReceipt(True, preserved_data, preserved_logs)


def uninstall_guidance(
    data_root: Path | str | None = None,
    log_root: Path | str | None = None,
) -> str:
    root = Path(data_root) if data_root else default_data_root()
    logs = log_root_for(root, log_root)
    cmd = f"  python3 scripts/desktop_app.py purge-data --data-root {shlex.quote(str(root))}"
    if log_root is not None:
        cmd += f" --log-root {shlex.quote(str(logs))}"
    cmd += " --yes"
    return (
        "Removing the install link keeps all application data.\n"
        f"  Data root:   {root}\n"
        f"  Logs:        {logs}\n"
        "To delete the desktop data explicitly, re-run:\n"
        f"{cmd}\n"
        "This deletes environments, cookies, restore points, managed extensions "
        "and the downloaded browser engine cache."
    )


def purge_desktop_data(
    data_root: Path | str | None = None,
    *,
    confirm: bool = False,
    log_root: Path | str | None = None,
) -> list[Path]:
    """Delete a data root and its paired log directory; requires ``confirm``.

    Logs are resolved from ``data_root``/``log_root`` only: a custom root
    cleans ``<root>/logs`` and never the developer's real
    ``~/Library/Logs/cbrowser``.
    """
    root = Path(data_root) if data_root else default_data_root()
    logs = log_root_for(root, log_root)
    if not confirm:
        raise InstallError(
            "refusing to delete desktop data without explicit confirmation\n"
            + uninstall_guidance(root, log_root)
        )
    resolved_root = root.expanduser().resolve()
    resolved_logs = logs.expanduser().resolve()
    home_dir = Path.home().expanduser().resolve()
    if resolved_root == home_dir or resolved_root in home_dir.parents:
        raise InstallError(f"refusing to delete unsafe data root: {root}")
    if (
        resolved_logs in resolved_root.parents
        or resolved_logs == home_dir
        or resolved_logs in home_dir.parents
    ):
        raise InstallError(
            f"refusing to delete log directory {logs} because it is an ancestor of data root {root}"
        )

    removed: list[Path] = []
    seen_resolved: set[Path] = set()
    for path, resolved in ((root, resolved_root), (logs, resolved_logs)):
        if resolved in seen_resolved:
            continue
        if any(parent in resolved.parents for parent in seen_resolved):
            continue
        seen_resolved.add(resolved)
        if path.exists():
            shutil.rmtree(path)
            removed.append(path)
    return removed


def _cmd_install(args: argparse.Namespace) -> int:
    link = install_link(
        args.app,
        name=args.name,
        applications_dir=args.applications_dir,
        replace=args.replace,
        force=args.force,
    )
    payload = {
        "link": str(link),
        "target": str(link_target(link)),
        "version": installed_version(link),
    }
    print(json.dumps(payload, ensure_ascii=False))
    return 0


def _cmd_uninstall(args: argparse.Namespace) -> int:
    receipt = uninstall_link(
        name=args.name,
        applications_dir=args.applications_dir,
        data_root=args.data_root,
        log_root=args.log_root,
    )
    print(
        json.dumps(
            {
                "removed": receipt.removed,
                "link": str(
                    Path(args.applications_dir or default_applications_dir())
                    / (args.name + APP_SUFFIX)
                ),
                "data_root": str(receipt.data_root),
                "log_root": str(receipt.log_root),
            }
        )
    )
    print(uninstall_guidance(args.data_root, args.log_root))
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    directory = Path(args.applications_dir) if args.applications_dir else default_applications_dir()
    link = _link_path(directory, args.name)
    installed = link.is_symlink()
    payload = {
        "link": str(link),
        "installed": installed,
        "target": str(link_target(link)) if installed else None,
        "version": installed_version(link) if installed else None,
    }
    print(json.dumps(payload, ensure_ascii=False))
    return 0 if installed else 1


def _cmd_purge(args: argparse.Namespace) -> int:
    removed = purge_desktop_data(
        args.data_root, confirm=args.yes, log_root=args.log_root
    )
    print(json.dumps({"removed": [str(path) for path in removed]}, ensure_ascii=False))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="desktop_app.py", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_install = sub.add_parser("install", help="Link a built .app into the applications directory")
    p_install.add_argument("--app", type=Path, required=True)
    p_install.add_argument("--name", default=None)
    p_install.add_argument("--applications-dir", type=Path, default=None)
    p_install.add_argument("--replace", action="store_true")
    p_install.add_argument(
        "--force",
        action="store_true",
        help="Allow --replace to overwrite a symlink this tool did not create",
    )
    p_install.set_defaults(func=_cmd_install)

    p_uninstall = sub.add_parser("uninstall", help="Remove the install link, keep application data")
    p_uninstall.add_argument("--name", default=APP_NAME_DEFAULT)
    p_uninstall.add_argument("--applications-dir", type=Path, default=None)
    p_uninstall.add_argument("--data-root", type=Path, default=None)
    p_uninstall.add_argument("--log-root", type=Path, default=None)
    p_uninstall.set_defaults(func=_cmd_uninstall)

    p_status = sub.add_parser("status", help="Report the current install link and version")
    p_status.add_argument("--name", default=APP_NAME_DEFAULT)
    p_status.add_argument("--applications-dir", type=Path, default=None)
    p_status.set_defaults(func=_cmd_status)

    p_purge = sub.add_parser("purge-data", help="Delete desktop data after explicit confirmation")
    p_purge.add_argument("--data-root", type=Path, default=None)
    p_purge.add_argument(
        "--log-root",
        type=Path,
        default=None,
        help="Log directory to delete (defaults to the paired log root)",
    )
    p_purge.add_argument(
        "--yes",
        action="store_true",
        help="Explicitly confirm deleting all desktop data",
    )
    p_purge.set_defaults(func=_cmd_purge)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except InstallError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
