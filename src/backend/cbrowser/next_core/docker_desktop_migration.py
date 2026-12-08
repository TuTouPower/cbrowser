"""Atomic lossless Docker-to-desktop migration orchestrator."""

from __future__ import annotations

import asyncio
import errno
import fcntl
import json
import os
import shutil
import threading
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

from ..network_config import DEFAULT_HTTPS_PORT
from .desktop_runtime import FILE_MODE
from .docker_desktop_source import (
    DockerCmdRunner,
    DockerStackRunningError,
    MigrationCancelled,
    MigrationError,
    MigrationIntegrityError,
    SourceExtractionResult,
    cleanup_migration_source,
    copy_source_dir_to_staging,
    estimate_archive_logical_bytes,
    estimate_docker_volumes_logical_bytes,
    export_docker_volumes_to_archive,
    extract_archive_to_staging,
    raise_if_cancelled,
    stream_docker_volumes_to_staging,
    verify_archive_manifest,
)
from .docker_desktop_staging import (
    check_disk_headroom,
    cleanup_stale_migration_dirs,
    clone_existing_desktop_to_staging,
    enforce_desktop_permissions,
    ensure_desktop_app_not_running,
    load_verified_source_state,
    merge_artifacts,
    merge_restore_points,
    merge_vault_and_extensions,
    normalize_profile_stopped,
    rollback_interrupted_migration,
    switch_staging_atomically,
    validate_profile_id,
    verify_vault_and_artifacts,
)
from .migrated_profile_repair import ProfileSanitizeError, sanitize_migrated_profile_tree
from .state_store import (
    AuthoritativeStateStore,
    GroupRecord,
    ImportSourceBinding,
    ProxyRecord,
)
from .storage_cow import (
    CowSnapshotStore,
    InsufficientDiskHeadroomError,
    SealedAssetVault,
    atomic_write_bytes,
    cow_clone_tree,
    directory_logical_bytes,
    utc_now_iso,
)
from .artifacts_and_extensions import ProfileArtifactCatalog

DEFAULT_MIN_FREE_HEADROOM_BYTES = 64 * 1024 * 1024
DOCKER_ROLLBACK_GUIDANCE = (
    "Source Docker volumes and archives were left untouched. To switch back to Docker:\n"
    "  1. Quit the macOS cbrowser desktop app so its ports and browsers are stopped.\n"
    "  2. Start the Docker single-core stack: docker compose -f compose.core.yaml up -d\n"
    f"  3. Open the Docker deployment endpoint (default http://127.0.0.1:{DEFAULT_HTTPS_PORT})."
)

__all__ = [
    "DEFAULT_MIN_FREE_HEADROOM_BYTES",
    "DOCKER_ROLLBACK_GUIDANCE",
    "DockerStackRunningError",
    "MigrationCancelled",
    "MigrationConflictError",
    "MigrationError",
    "MigrationIntegrityError",
    "MigrationProgress",
    "MigrationReport",
    "cleanup_migration_source",
    "export_docker_volumes_to_archive",
    "migrate_to_desktop",
    "read_migration_status",
    "rollback_interrupted_migration",
    "run_migration_async",
]


class MigrationConflictError(MigrationError):
    """Raised when conflict_policy='fail' detects existing colliding records."""

    def __init__(self, conflicts: list[dict[str, Any]]) -> None:
        self.conflicts = conflicts
        super().__init__(f"migration conflicts detected ({len(conflicts)}): {conflicts[0]}")


@dataclass(frozen=True)
class MigrationProgress:
    phase: str
    bytes_transferred: int = 0
    files_processed: int = 0
    message: str = ""


@dataclass(frozen=True)
class MigrationReport:
    run_id: str
    status: str
    source_kind: str
    source_ref: str
    desktop_data_root: str
    migrated_profiles: int
    skipped_profiles: int
    migrated_groups: int
    migrated_proxies: int
    migrated_restore_points: int
    migrated_extensions: int
    migrated_artifacts: int
    migrated_import_bindings: int
    cleaned_singleton_files: int
    wal_tail_frames_discarded: int
    bytes_transferred: int
    unrunnable_profiles: list[dict[str, Any]] = field(default_factory=list)
    conflicts: list[dict[str, Any]] = field(default_factory=list)
    rollback_guidance: str = DOCKER_ROLLBACK_GUIDANCE
    completed_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _append_provenance(
    state_dir: Path,
    report: MigrationReport,
    migrated_profile_ids: set[str],
) -> None:
    prov_path = state_dir / "migration_provenance.json"
    existing: dict[str, Any] = {"migrated_profiles": {}, "runs": []}
    if prov_path.is_file():
        try:
            loaded = json.loads(prov_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                existing = loaded
        except (OSError, ValueError):
            pass
    profiles_map = dict(existing.get("migrated_profiles") or {})
    for pid in sorted(migrated_profile_ids):
        profiles_map[pid] = {
            "source_kind": report.source_kind,
            "source_ref": report.source_ref,
            "run_id": report.run_id,
            "migrated_at": report.completed_at,
        }
    runs = list(existing.get("runs") or [])
    runs.append(report.to_dict())
    atomic_write_bytes(
        prov_path,
        json.dumps(
            {"migrated_profiles": profiles_map, "runs": runs[-20:]},
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8"),
        mode=FILE_MODE,
    )


def read_migration_status(desktop_data_root: Path) -> dict[str, Any]:
    prov_path = desktop_data_root / "state" / "migration_provenance.json"
    if not prov_path.is_file():
        return {
            "migrated": False,
            "desktop_data_root": str(desktop_data_root),
            "runs": [],
            "rollback_guidance": DOCKER_ROLLBACK_GUIDANCE,
        }
    data = json.loads(prov_path.read_text(encoding="utf-8"))
    return {
        "migrated": True,
        "desktop_data_root": str(desktop_data_root),
        "migrated_profile_count": len(data.get("migrated_profiles", {})),
        "runs": data.get("runs", []),
        "rollback_guidance": DOCKER_ROLLBACK_GUIDANCE,
    }


def _merge_state_and_profiles(
    *,
    source_store: AuthoritativeStateStore,
    target_store: AuthoritativeStateStore,
    staging_raw: Path,
    staging_target: Path,
    conflict_policy: str,
) -> dict[str, Any]:
    conflicts: list[dict[str, Any]] = []
    group_map: dict[str, str] = {}
    migrated_groups = 0
    has_target_entities = bool(
        target_store.profiles
        or target_store.groups
        or target_store.proxies
        or (staging_target / "state" / "migration_provenance.json").is_file()
    )

    for gid, grp in sorted(source_store.groups.items()):
        if gid in target_store.groups:
            conflicts.append({"kind": "group_uuid_exists", "group_id": gid, "action": "skipped_existing"})
            group_map[gid] = gid
            continue
        same_name = next((tg for tg in target_store.groups.values() if tg.name == grp.name), None)
        if same_name is not None:
            conflicts.append(
                {
                    "kind": "group_name_merged",
                    "source_group_id": gid,
                    "target_group_id": same_name.group_id,
                    "name": grp.name,
                    "action": "merged_to_existing",
                }
            )
            group_map[gid] = same_name.group_id
            continue
        target_store.groups[gid] = GroupRecord(**asdict(grp))
        group_map[gid] = gid
        migrated_groups += 1

    migrated_proxies = 0
    for px_id, proxy in sorted(source_store.proxies.items()):
        if px_id in target_store.proxies:
            conflicts.append({"kind": "proxy_uuid_exists", "proxy_id": px_id, "action": "skipped_existing"})
            continue
        target_store.proxies[px_id] = ProxyRecord(**asdict(proxy))
        migrated_proxies += 1

    used_dns = {p.display_number for p in target_store.profiles.values()}
    migrated_profile_ids: set[str] = set()
    skipped_profiles = 0
    unrunnable_profiles: list[dict[str, Any]] = []

    for sp in sorted(source_store.profiles.values(), key=lambda p: (p.display_number, p.profile_id)):
        validate_profile_id(sp.profile_id)
        if sp.profile_id in target_store.profiles:
            conflicts.append(
                {"kind": "profile_uuid_exists", "profile_id": sp.profile_id, "action": "skipped_existing"}
            )
            skipped_profiles += 1
            continue

        dn = sp.display_number
        if dn in used_dns:
            new_dn = max(target_store.next_display_number, max(used_dns, default=0) + 1)
            conflicts.append(
                {
                    "kind": "display_number_remapped",
                    "profile_id": sp.profile_id,
                    "source_display_number": dn,
                    "assigned_display_number": new_dn,
                    "action": "remapped",
                }
            )
            dn = new_dn
        used_dns.add(dn)

        mapped_gid = group_map.get(sp.group_id) if sp.group_id else None
        norm = normalize_profile_stopped(sp, display_number=dn, group_id=mapped_gid)
        validate_profile_id(norm.profile_id)
        target_store.profiles[norm.profile_id] = norm
        migrated_profile_ids.add(norm.profile_id)
        if norm.fingerprint_platform != "macos":
            unrunnable_profiles.append(
                {
                    "profile_id": norm.profile_id,
                    "name": norm.name,
                    "fingerprint_platform": norm.fingerprint_platform,
                    "reason": f"Platform '{norm.fingerprint_platform}' cannot run natively on macOS desktop",
                }
            )

        src_pdir = staging_raw / "storage" / "profiles" / norm.profile_id
        dst_pdir = staging_target / "storage" / "profiles" / norm.profile_id
        if src_pdir.is_dir() and not dst_pdir.exists():
            cow_clone_tree(src_pdir, dst_pdir)
        else:
            dst_pdir.mkdir(parents=True, exist_ok=True)
        try:
            sanitize_migrated_profile_tree(dst_pdir)
        except ProfileSanitizeError as exc:
            raise MigrationIntegrityError(
                f"cannot sanitize migrated profile {norm.profile_id}: {exc}"
            ) from exc

        if norm.profile_id in source_store.import_bindings:
            target_store.import_bindings[norm.profile_id] = ImportSourceBinding(
                **asdict(source_store.import_bindings[norm.profile_id])
            )

    if conflict_policy == "fail" and conflicts:
        raise MigrationConflictError(conflicts)

    if not has_target_entities:
        target_store.settings = replace(source_store.settings)
    elif source_store.settings != target_store.settings:
        conflicts.append(
            {
                "kind": "settings_preserved_target",
                "action": "skipped_source_settings",
                "reason": "target desktop data root already has entities; its global settings win",
            }
        )

    target_store.next_display_number = max(
        target_store.next_display_number,
        source_store.next_display_number,
        max(used_dns, default=0) + 1,
    )
    target_store.seq = max(target_store.seq, source_store.seq) + 1
    target_store.write_checkpoint()

    return {
        "conflicts": conflicts,
        "migrated_groups": migrated_groups,
        "migrated_proxies": migrated_proxies,
        "migrated_profile_ids": migrated_profile_ids,
        "skipped_profiles": skipped_profiles,
        "unrunnable_profiles": unrunnable_profiles,
    }


def migrate_to_desktop(
    *,
    desktop_data_root: Path,
    docker_prefix: str | None = None,
    source_archive: Path | None = None,
    source_dir: Path | None = None,
    helper_image: str | None = None,
    conflict_policy: str = "converge",
    strict_wal: bool = False,
    min_free_headroom_bytes: int = DEFAULT_MIN_FREE_HEADROOM_BYTES,
    docker_cmd_runner: DockerCmdRunner | None = None,
    disk_usage_fn: Callable[[Path], tuple[int, int, int]] | None = None,
    progress_callback: Callable[[MigrationProgress], None] | None = None,
    phase_hook: Callable[[str, dict[str, Any]], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> MigrationReport:
    """Losslessly migrate Docker named volumes or a cold archive into ``desktop_data_root``."""
    sources = [x is not None for x in (docker_prefix, source_archive, source_dir)]
    if sum(sources) != 1:
        raise ValueError("specify exactly one of docker_prefix, source_archive, or source_dir")
    if conflict_policy not in {"converge", "fail"}:
        raise ValueError(f"unsupported conflict_policy: {conflict_policy!r}")

    desktop_root = Path(desktop_data_root).expanduser().resolve()
    desktop_root.parent.mkdir(parents=True, exist_ok=True)
    ensure_desktop_app_not_running(desktop_root)

    lock_path = desktop_root.parent / f".{desktop_root.name}.migration.lock"
    with lock_path.open("a+", encoding="utf-8") as lock_fp:
        fcntl.flock(lock_fp, fcntl.LOCK_EX)
        rollback_interrupted_migration(desktop_root)
        cleanup_stale_migration_dirs(desktop_root)

        run_id = uuid.uuid4().hex[:12]
        staging_raw = desktop_root.parent / f".{desktop_root.name}.mig_raw.{run_id}"
        staging_target = desktop_root.parent / f".{desktop_root.name}.mig_target.{run_id}"
        staging_scratch = desktop_root.parent / f".{desktop_root.name}.mig_scratch.{run_id}"
        staging_raw.mkdir(parents=True, exist_ok=True)
        staging_target.mkdir(parents=True, exist_ok=True)
        staging_scratch.mkdir(parents=True, exist_ok=True)

        def _emit(phase: str, b: int = 0, f: int = 0, msg: str = "") -> None:
            if progress_callback is not None:
                progress_callback(MigrationProgress(phase=phase, bytes_transferred=b, files_processed=f, message=msg))

        try:
            raise_if_cancelled(cancel_event)
            if docker_prefix is not None:
                source_logical_bytes = estimate_docker_volumes_logical_bytes(
                    docker_prefix,
                    helper_image=helper_image,
                    docker_runner=docker_cmd_runner,
                )
            elif source_archive is not None:
                source_logical_bytes = estimate_archive_logical_bytes(Path(source_archive))
            else:
                assert source_dir is not None
                source_logical_bytes = directory_logical_bytes(Path(source_dir))
            existing_bytes = directory_logical_bytes(desktop_root)
            check_disk_headroom(
                desktop_root,
                source_logical_bytes + existing_bytes,
                min_free_headroom_bytes=min_free_headroom_bytes,
                disk_usage_fn=disk_usage_fn,
            )
            _emit("extracting", msg="Extracting source data into isolated staging")

            def _on_extract(bytes_done: int, files_done: int) -> None:
                _emit("extracting", bytes_done, files_done, "Streaming source data")

            try:
                if docker_prefix is not None:
                    source_kind, source_ref = "docker_volumes", docker_prefix
                    extract_res: SourceExtractionResult = stream_docker_volumes_to_staging(
                        docker_prefix,
                        staging_raw,
                        helper_image=helper_image,
                        docker_runner=docker_cmd_runner,
                        progress_hook=_on_extract,
                        cancel_event=cancel_event,
                    )
                elif source_archive is not None:
                    source_kind, source_ref = "archive", str(source_archive)
                    extract_res = extract_archive_to_staging(
                        Path(source_archive), staging_raw, progress_hook=_on_extract, cancel_event=cancel_event
                    )
                else:
                    assert source_dir is not None
                    source_kind, source_ref = "directory", str(source_dir)
                    extract_res = copy_source_dir_to_staging(
                        Path(source_dir), staging_raw, progress_hook=_on_extract, cancel_event=cancel_event
                    )
            except OSError as exc:
                if exc.errno == errno.ENOSPC:
                    raise InsufficientDiskHeadroomError(
                        required_bytes=0,
                        available_bytes=0,
                        detail=f"no space left while extracting migration source: {exc}",
                    ) from exc
                raise

            raise_if_cancelled(cancel_event)
            if phase_hook is not None:
                phase_hook("after_extract", {"run_id": run_id})

            _emit("verifying", extract_res.bytes_transferred, extract_res.files_processed, "Verifying source integrity")
            verify_archive_manifest(staging_raw)
            raise_if_cancelled(cancel_event)
            source_store, wal_discarded = load_verified_source_state(
                staging_raw / "state", staging_scratch / "src_state", strict_wal=strict_wal
            )
            try:
                verify_vault_and_artifacts(staging_raw)
                raise_if_cancelled(cancel_event)
                source_bytes = directory_logical_bytes(staging_raw)
                check_disk_headroom(
                    desktop_root,
                    source_bytes,
                    min_free_headroom_bytes=min_free_headroom_bytes,
                    disk_usage_fn=disk_usage_fn,
                )

                _emit("staging", extract_res.bytes_transferred, extract_res.files_processed, "Staging merged state")
                clone_existing_desktop_to_staging(desktop_root, staging_target)
                target_store = AuthoritativeStateStore(staging_target / "state")
                try:
                    merged = _merge_state_and_profiles(
                        source_store=source_store,
                        target_store=target_store,
                        staging_raw=staging_raw,
                        staging_target=staging_target,
                        conflict_policy=conflict_policy,
                    )
                finally:
                    target_store.close()

                migrated_profile_ids = merged["migrated_profile_ids"]
                migrated_exts = merge_vault_and_extensions(staging_raw / "vault", staging_target / "vault")
                migrated_arts = merge_artifacts(
                    staging_raw / "artifacts", staging_target / "artifacts", migrated_profile_ids
                )
                migrated_rps = merge_restore_points(staging_raw / "storage", staging_target / "storage")
                raise_if_cancelled(cancel_event)

                # Pre-switch staging integrity verification
                verify_store = AuthoritativeStateStore(staging_target / "state")
                verify_store.close()
                SealedAssetVault(staging_target / "vault")
                ProfileArtifactCatalog(staging_target / "artifacts")
                CowSnapshotStore(staging_target / "storage")

                report = MigrationReport(
                    run_id=run_id,
                    status="completed",
                    source_kind=source_kind,
                    source_ref=source_ref,
                    desktop_data_root=str(desktop_root),
                    migrated_profiles=len(migrated_profile_ids),
                    skipped_profiles=merged["skipped_profiles"],
                    migrated_groups=merged["migrated_groups"],
                    migrated_proxies=merged["migrated_proxies"],
                    migrated_restore_points=migrated_rps,
                    migrated_extensions=migrated_exts,
                    migrated_artifacts=migrated_arts,
                    migrated_import_bindings=sum(
                        1 for pid in migrated_profile_ids if pid in source_store.import_bindings
                    ),
                    cleaned_singleton_files=extract_res.cleaned_singleton_files,
                    wal_tail_frames_discarded=wal_discarded,
                    bytes_transferred=extract_res.bytes_transferred,
                    unrunnable_profiles=merged["unrunnable_profiles"],
                    conflicts=merged["conflicts"],
                )
                _append_provenance(staging_target / "state", report, migrated_profile_ids)
                if phase_hook is not None:
                    phase_hook("before_switch", {"run_id": run_id})
                raise_if_cancelled(cancel_event)
                ensure_desktop_app_not_running(desktop_root)

                _emit("switching", extract_res.bytes_transferred, extract_res.files_processed, "Switching staged data atomically")
                switch_staging_atomically(
                    desktop_root,
                    staging_target,
                    run_id=run_id,
                    phase_hook=phase_hook,
                    cancel_event=cancel_event,
                    runtime_guard=lambda: ensure_desktop_app_not_running(desktop_root),
                )
                enforce_desktop_permissions(desktop_root)
                _emit("completed", extract_res.bytes_transferred, extract_res.files_processed, "Migration completed")
                return report
            finally:
                source_store.close()
        finally:
            shutil.rmtree(staging_raw, ignore_errors=True)
            shutil.rmtree(staging_target, ignore_errors=True)
            shutil.rmtree(staging_scratch, ignore_errors=True)


async def run_migration_async(**kwargs: Any) -> MigrationReport:
    """Run ``migrate_to_desktop`` in a worker thread without blocking the asyncio loop."""
    return await asyncio.to_thread(migrate_to_desktop, **kwargs)
