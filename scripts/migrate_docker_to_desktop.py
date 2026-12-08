#!/usr/bin/env python3
"""Migrate Docker single-core named volumes or cold-backup archive to macOS desktop data root."""

from __future__ import annotations

import argparse
import asyncio
import errno
import fcntl
import json
import signal
import sys
import threading
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src" / "backend") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src" / "backend"))

from cbrowser.next_core.desktop_runtime import desktop_data_root  # noqa: E402
from cbrowser.next_core.docker_desktop_migration import (  # noqa: E402
    DOCKER_ROLLBACK_GUIDANCE,
    DockerStackRunningError,
    MigrationCancelled,
    MigrationConflictError,
    MigrationError,
    MigrationProgress,
    cleanup_migration_source,
    export_docker_volumes_to_archive,
    read_migration_status,
    rollback_interrupted_migration,
    run_migration_async,
)
from cbrowser.next_core.docker_desktop_staging import (  # noqa: E402
    cleanup_stale_migration_dirs,
    ensure_desktop_app_not_running,
)
from cbrowser.next_core.storage_cow import InsufficientDiskHeadroomError  # noqa: E402


def _install_signal_handlers() -> None:
    def _handle_sig(_signum: int, _frame: object) -> None:
        raise KeyboardInterrupt("migration interrupted by signal")

    signal.signal(signal.SIGTERM, _handle_sig)


def _install_cancel_handlers(cancel_event: threading.Event) -> None:
    def _request_cancel(_signum: int, _frame: object) -> None:
        cancel_event.set()

    signal.signal(signal.SIGTERM, _request_cancel)
    signal.signal(signal.SIGINT, _request_cancel)


def _cmd_migrate(args: argparse.Namespace) -> int:
    cancel_event = threading.Event()
    _install_cancel_handlers(cancel_event)
    root = Path(args.desktop_data_root).expanduser() if args.desktop_data_root else desktop_data_root()

    def _progress(ev: MigrationProgress) -> None:
        if not args.progress:
            return
        print(
            json.dumps(
                {
                    "phase": ev.phase,
                    "bytes_transferred": ev.bytes_transferred,
                    "files_processed": ev.files_processed,
                    "message": ev.message,
                },
                ensure_ascii=False,
            ),
            file=sys.stderr,
            flush=True,
        )

    report = asyncio.run(
        run_migration_async(
            desktop_data_root=root,
            docker_prefix=args.docker_prefix,
            source_archive=Path(args.source_archive) if args.source_archive else None,
            source_dir=Path(args.source_dir) if args.source_dir else None,
            helper_image=args.helper_image,
            conflict_policy=args.conflict_policy,
            strict_wal=args.strict_wal,
            progress_callback=_progress if args.progress else None,
            cancel_event=cancel_event,
        )
    )
    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(
            f"Migration {report.status}: profiles={report.migrated_profiles} "
            f"(skipped={report.skipped_profiles}, unrunnable={len(report.unrunnable_profiles)}), "
            f"groups={report.migrated_groups}, proxies={report.migrated_proxies}, "
            f"restore_points={report.migrated_restore_points}, extensions={report.migrated_extensions}, "
            f"artifacts={report.migrated_artifacts}, singletons_cleaned={report.cleaned_singleton_files}"
        )
        if report.unrunnable_profiles:
            print("Unrunnable profiles on macOS host (preserved intact):")
            for item in report.unrunnable_profiles:
                print(f"  - {item['profile_id']} ({item['name']}): {item['reason']}")
        print(report.rollback_guidance)
    return 0


def _cmd_export_archive(args: argparse.Namespace) -> int:
    _install_signal_handlers()
    result = export_docker_volumes_to_archive(
        docker_prefix=args.docker_prefix,
        output_archive=Path(args.output),
        helper_image=args.helper_image,
    )
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"Exported {result['docker_prefix']} -> {result['archive']} ({result['files_hashed']} files)")
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    root = Path(args.desktop_data_root).expanduser() if args.desktop_data_root else desktop_data_root()
    payload = read_migration_status(root)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"Desktop data root: {payload['desktop_data_root']} (migrated={payload['migrated']})")
        print(payload["rollback_guidance"])
    return 0


def _cmd_rollback(args: argparse.Namespace) -> int:
    root = Path(args.desktop_data_root).expanduser() if args.desktop_data_root else desktop_data_root()
    lock_path = root.parent / f".{root.name}.migration.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+", encoding="utf-8") as lock_fp:
        fcntl.flock(lock_fp, fcntl.LOCK_EX)
        ensure_desktop_app_not_running(root)
        recovered = rollback_interrupted_migration(root)
        cleanup_stale_migration_dirs(root)
    if args.json:
        print(
            json.dumps(
                {
                    "recovered_interrupted_switch": recovered,
                    "desktop_data_root": str(root),
                    "rollback_guidance": DOCKER_ROLLBACK_GUIDANCE,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(f"Recovered interrupted switch: {recovered}")
        print(DOCKER_ROLLBACK_GUIDANCE)
    return 0


def _cmd_cleanup_source(args: argparse.Namespace) -> int:
    if not args.yes:
        target = f"Docker volumes {args.docker_prefix}-{{state,storage,vault,artifacts}}" if args.docker_prefix else str(args.source_archive)
        print(
            f"error: refusing to remove migration source ({target}) without --yes",
            file=sys.stderr,
        )
        return 2
    removed = cleanup_migration_source(
        docker_prefix=args.docker_prefix,
        source_archive=Path(args.source_archive) if args.source_archive else None,
        confirm=True,
    )
    print(json.dumps({"removed": removed}, ensure_ascii=False))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="migrate_docker_to_desktop.py", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_mig = sub.add_parser("migrate", help="Migrate Docker volumes or cold-backup archive to desktop data root")
    src = p_mig.add_mutually_exclusive_group(required=True)
    src.add_argument("--docker-prefix", default=None)
    src.add_argument("--source-archive", default=None)
    src.add_argument("--source-dir", default=None)
    p_mig.add_argument("--desktop-data-root", default=None)
    p_mig.add_argument("--helper-image", default=None)
    p_mig.add_argument("--conflict-policy", choices=("converge", "fail"), default="converge")
    p_mig.add_argument("--strict-wal", action="store_true")
    p_mig.add_argument("--progress", action="store_true")
    p_mig.add_argument("--json", action="store_true")
    p_mig.set_defaults(func=_cmd_migrate)

    p_exp = sub.add_parser("export-archive", help="Export Docker named volumes to a cold-backup archive")
    p_exp.add_argument("--docker-prefix", default="cbrowser-core")
    p_exp.add_argument("--output", required=True)
    p_exp.add_argument("--helper-image", default=None)
    p_exp.add_argument("--json", action="store_true")
    p_exp.set_defaults(func=_cmd_export_archive)

    p_st = sub.add_parser("status", help="Show desktop migration provenance and Docker rollback guidance")
    p_st.add_argument("--desktop-data-root", default=None)
    p_st.add_argument("--json", action="store_true")
    p_st.set_defaults(func=_cmd_status)

    p_rb = sub.add_parser("rollback", help="Recover an interrupted migration switch and print Docker rollback steps")
    p_rb.add_argument("--desktop-data-root", default=None)
    p_rb.add_argument("--json", action="store_true")
    p_rb.set_defaults(func=_cmd_rollback)

    p_cl = sub.add_parser("cleanup-source", help="Explicitly delete source Docker volumes or archive (requires --yes)")
    cl_src = p_cl.add_mutually_exclusive_group(required=True)
    cl_src.add_argument("--docker-prefix", default=None)
    cl_src.add_argument("--source-archive", default=None)
    p_cl.add_argument("--yes", action="store_true")
    p_cl.set_defaults(func=_cmd_cleanup_source)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (MigrationConflictError, DockerStackRunningError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except MigrationCancelled as exc:
        print(f"interrupted: {exc}", file=sys.stderr)
        return 130
    except (MigrationError, InsufficientDiskHeadroomError, FileNotFoundError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        if exc.errno == errno.ENOSPC:
            print(f"error: insufficient disk space: {exc}", file=sys.stderr)
            return 1
        raise
    except KeyboardInterrupt as exc:
        print(f"interrupted: {exc}", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
