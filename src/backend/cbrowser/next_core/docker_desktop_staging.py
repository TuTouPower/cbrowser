"""Staging verification, journaled atomic switch, rollback, and merge helpers."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import threading
import zlib
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .artifacts_and_extensions import (
    ArtifactMetadata,
    ManagedExtensionAsset,
    ManagedExtensionCatalog,
    ProfileArtifactCatalog,
)
from .desktop_runtime import DIR_MODE, FILE_MODE, ensure_desktop_layout, ensure_private_dir
from .docker_desktop_source import MigrationError, MigrationIntegrityError, raise_if_cancelled
from .state_store import AuthoritativeStateStore, ProfileRecord, RuntimeProjection
from .storage_cow import (
    InsufficientDiskHeadroomError,
    SealedAssetRecord,
    SealedAssetVault,
    atomic_write_bytes,
    cow_clone_tree,
    physical_copy_tree,
)
from .migrated_profile_repair import (
    ProfileSanitizeError,
    validate_profile_id as _validate_migrated_profile_id,
)
from dataclasses import replace

SWITCH_DIRS: tuple[str, ...] = ("state", "storage", "vault", "artifacts")
ALLOWED_ASSET_KINDS: frozenset[str] = frozenset({"font_set", "extension"})
_SAFE_COMPONENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
logger = logging.getLogger(__name__)


def validate_path_component(value: str, *, label: str) -> str:
    """Reject anything that is not a single safe path segment."""
    if not isinstance(value, str) or ".." in value or not _SAFE_COMPONENT_RE.fullmatch(value):
        raise MigrationIntegrityError(f"invalid {label} in migration source: {value!r}")
    return value


def validate_profile_id(profile_id: str) -> str:
    try:
        return _validate_migrated_profile_id(profile_id)
    except ProfileSanitizeError as exc:
        raise MigrationIntegrityError(
            f"invalid profile_id in migration source: {profile_id!r}"
        ) from exc


def validate_flat_name(value: str, *, label: str) -> str:
    """Reject path separators while allowing Unicode filenames."""
    if not isinstance(value, str) or not value or value in {".", ".."}:
        raise MigrationIntegrityError(f"invalid {label} in migration source: {value!r}")
    if "/" in value or "\\" in value:
        raise MigrationIntegrityError(f"invalid {label} in migration source: {value!r}")
    return value


def validate_sealed_asset_ref(vault_root: Path, asset_kind: str, asset_id: str) -> tuple[str, str]:
    if asset_kind not in ALLOWED_ASSET_KINDS:
        raise MigrationIntegrityError(f"invalid sealed asset_kind: {asset_kind!r}")
    validate_path_component(asset_id, label="sealed asset_id")
    asset_dir = (vault_root / asset_kind / asset_id).resolve()
    if not asset_dir.is_relative_to(vault_root.resolve()):
        raise MigrationIntegrityError(f"sealed asset escapes vault: {asset_kind}/{asset_id}")
    return asset_kind, asset_id


def ensure_desktop_app_not_running(desktop_root: Path) -> None:
    """Refuse migration/rollback while the desktop app owns this data root."""
    desc = desktop_root / "runtime.json"
    if not desc.is_file():
        return
    try:
        pid = int(json.loads(desc.read_text(encoding="utf-8")).get("pid") or 0)
    except (OSError, ValueError, TypeError):
        return
    if pid > 0 and pid != os.getpid():
        try:
            os.kill(pid, 0)
        except OSError:
            return
        raise MigrationError(
            f"desktop app process pid={pid} is running against {desktop_root}; quit it before migrating"
        )


def _rmtree_logged(directory: Path) -> None:
    if not directory.exists() and not directory.is_symlink():
        return
    try:
        if directory.is_dir() and not directory.is_symlink():
            shutil.rmtree(directory)
        else:
            directory.unlink()
    except OSError as exc:
        logger.warning("failed to remove migration leftover %s: %s", directory, exc)


def _fsync_dir(directory: Path) -> None:
    fd = os.open(str(directory), os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def load_verified_source_state(
    source_state_dir: Path,
    scratch_state_dir: Path,
    *,
    strict_wal: bool = False,
) -> tuple[AuthoritativeStateStore, int]:
    """Verify `state_checkpoint.json` + CRC32 `state_wal.jsonl` and load into memory."""
    ckpt_path = source_state_dir / "state_checkpoint.json"
    wal_path = source_state_dir / "state_wal.jsonl"
    sqlite_path = source_state_dir / "authoritative_state.sqlite3"

    if not ckpt_path.is_file() and not wal_path.is_file():
        if sqlite_path.is_file() and sqlite_path.stat().st_size > 0:
            raise MigrationIntegrityError(
                "legacy non-empty SQLite database found without state_checkpoint.json/state_wal.jsonl; "
                "run scripts/cutover_clean_slate.py first"
            )
        raise MigrationIntegrityError(
            "missing authoritative state (no state_checkpoint.json or state_wal.jsonl)"
        )

    ckpt_bytes: bytes | None = None
    if ckpt_path.is_file():
        ckpt_bytes = ckpt_path.read_bytes()
        try:
            ckpt_obj = json.loads(ckpt_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise MigrationIntegrityError(f"corrupt state_checkpoint.json: {exc}") from exc
        required = {"seq", "next_display_number", "profiles", "groups", "proxies", "settings"}
        if not isinstance(ckpt_obj, dict) or not required.issubset(ckpt_obj.keys()):
            raise MigrationIntegrityError("corrupt state_checkpoint.json: missing required state keys")

    valid_frames: list[dict[str, Any]] = []
    discarded_tail = 0
    if wal_path.is_file():
        lines = [line for line in wal_path.read_bytes().splitlines() if line.strip()]
        for idx, raw_line in enumerate(lines):
            is_last = idx == len(lines) - 1
            try:
                envelope = json.loads(raw_line.decode("utf-8"))
                frame = envelope["frame"]
                body = json.dumps(frame, ensure_ascii=False, sort_keys=True).encode("utf-8")
                expected_crc = zlib.crc32(body) & 0xFFFFFFFF
                if expected_crc != envelope["crc32"]:
                    raise ValueError("crc32 mismatch")
                if not isinstance(frame, dict) or "seq" not in frame or "op" not in frame or "payload" not in frame:
                    raise ValueError("missing frame keys")
                valid_frames.append(frame)
            except (KeyError, TypeError, ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                if is_last and not strict_wal:
                    discarded_tail += 1
                    break
                raise MigrationIntegrityError(f"corrupt state_wal.jsonl frame at line {idx + 1}: {exc}") from exc

    scratch_state_dir.mkdir(parents=True, exist_ok=True)
    store = AuthoritativeStateStore(scratch_state_dir)
    try:
        if ckpt_bytes is not None:
            store.load_checkpoint_bytes_in_memory(ckpt_bytes)
        for frame in valid_frames:
            if int(frame["seq"]) > store.seq:
                store._apply_mutation_frame(frame)
        return store, discarded_tail
    except Exception as exc:
        store.close()
        if isinstance(exc, MigrationIntegrityError):
            raise
        raise MigrationIntegrityError(f"failed loading authoritative state: {exc}") from exc


def verify_vault_and_artifacts(staging_raw: Path) -> None:
    """Validate vault sealed hashes, extension catalog, artifacts files, and restore points."""
    vault_dir = staging_raw / "vault"
    index_path = vault_dir / "sealed_index.json"
    if index_path.is_file():
        try:
            raw = json.loads(index_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or not isinstance(raw.get("assets", []), list):
                raise ValueError("sealed_index.json must be an object with an assets list")
        except (OSError, ValueError) as exc:
            raise MigrationIntegrityError(f"corrupt vault/sealed_index.json: {exc}") from exc
        required_fields = {
            "asset_kind",
            "asset_id",
            "platform",
            "file_count",
            "total_bytes",
            "content_sha256",
            "sealed_at",
        }
        for entry in raw.get("assets", []):
            if not isinstance(entry, dict):
                raise MigrationIntegrityError("corrupt vault/sealed_index.json: asset entries must be objects")
            missing = required_fields - entry.keys()
            if missing:
                raise MigrationIntegrityError(
                    f"corrupt vault/sealed_index.json: asset entry missing fields {sorted(missing)}"
                )
            unknown = set(entry) - required_fields
            if unknown:
                raise MigrationIntegrityError(
                    f"corrupt vault/sealed_index.json: asset entry has unknown fields {sorted(unknown)}"
                )
            if (
                not isinstance(entry["platform"], (str, type(None)))
                or not isinstance(entry["file_count"], int)
                or isinstance(entry["file_count"], bool)
                or entry["file_count"] < 0
                or not isinstance(entry["total_bytes"], int)
                or isinstance(entry["total_bytes"], bool)
                or entry["total_bytes"] < 0
                or not isinstance(entry["sealed_at"], str)
                or not isinstance(entry["content_sha256"], str)
            ):
                raise MigrationIntegrityError("corrupt vault/sealed_index.json: asset entry has invalid field types")
            kind = str(entry.get("asset_kind") or "")
            asset_id = str(entry.get("asset_id") or "")
            kind, asset_id = validate_sealed_asset_ref(vault_dir, kind, asset_id)
            expected_hash = entry.get("content_sha256")
            if not isinstance(expected_hash, str) or not expected_hash:
                raise MigrationIntegrityError(
                    f"sealed vault asset missing content_sha256: {kind}/{asset_id}"
                )
            asset_dir = (vault_dir / kind / asset_id).resolve()
            if not asset_dir.is_dir():
                raise MigrationIntegrityError(f"missing sealed vault asset directory: {kind}/{asset_id}")
            files = sorted(p for p in asset_dir.rglob("*") if p.is_file() and not p.is_symlink())
            overall = hashlib.sha256()
            for fpath in files:
                rel = fpath.relative_to(asset_dir).as_posix()
                fhash = hashlib.sha256(fpath.read_bytes()).hexdigest()
                overall.update(f"{rel}:{fhash}\n".encode("utf-8"))
            if overall.hexdigest() != expected_hash:
                raise MigrationIntegrityError(f"vault asset hash mismatch: {kind}/{asset_id}")

    ext_cat = vault_dir / "extensions" / "extensions_catalog.json"
    if ext_cat.is_file():
        try:
            data = json.loads(ext_cat.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not isinstance(data.get("items", []), list):
                raise ValueError("invalid schema")
            required_ext = {
                "asset_id",
                "chromium_extension_id",
                "name",
                "version",
                "manifest_version",
                "content_sha256",
                "created_at",
            }
            for item in data.get("items", []):
                if not isinstance(item, dict):
                    raise ValueError("extension items must be objects")
                missing = required_ext - item.keys()
                if missing:
                    raise ValueError(f"extension item missing fields {sorted(missing)}")
        except (OSError, ValueError) as exc:
            raise MigrationIntegrityError(f"corrupt extensions_catalog.json: {exc}") from exc

    art_idx = staging_raw / "artifacts" / "artifacts_index.json"
    if art_idx.is_file():
        try:
            data = json.loads(art_idx.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("artifacts_index.json must be an object")
            items = data.get("items", [])
            if not isinstance(items, list):
                raise ValueError("items must be list")
            required_art = {
                "artifact_id",
                "profile_id",
                "direction",
                "filename",
                "size_bytes",
                "sha256",
                "created_at",
            }
            for item in items:
                if not isinstance(item, dict):
                    raise ValueError("artifact items must be objects")
                missing = required_art - item.keys()
                if missing:
                    raise ValueError(f"artifact item missing fields {sorted(missing)}")
                unknown = set(item) - required_art
                if unknown:
                    raise ValueError(f"artifact item has unknown fields {sorted(unknown)}")
                if (
                    not isinstance(item["direction"], str)
                    or item["direction"] not in {"upload", "download"}
                    or not isinstance(item["size_bytes"], int)
                    or isinstance(item["size_bytes"], bool)
                    or item["size_bytes"] < 0
                    or not isinstance(item["sha256"], str)
                    or not isinstance(item["created_at"], str)
                    or not isinstance(item["filename"], str)
                ):
                    raise ValueError("artifact item has invalid field types")
                validate_profile_id(str(item["profile_id"]))
                validate_flat_name(str(item["artifact_id"]), label="artifact_id")
                validate_flat_name(str(item["filename"]), label="artifact filename")
                subdir = "uploads" if item["direction"] == "upload" else "downloads"
                fpath = (
                    staging_raw
                    / "artifacts"
                    / str(item["profile_id"])
                    / subdir
                    / f"{item['artifact_id']}_{item['filename']}"
                )
                if not fpath.is_file():
                    raise MigrationIntegrityError(f"missing artifact file: {fpath.name}")
        except (OSError, KeyError, TypeError, ValueError) as exc:
            if isinstance(exc, MigrationIntegrityError):
                raise
            raise MigrationIntegrityError(f"corrupt artifacts_index.json: {exc}") from exc

    snaps_dir = staging_raw / "storage" / "snapshots"
    if snaps_dir.is_dir():
        for snap in sorted(snaps_dir.iterdir()):
            if not snap.is_dir():
                continue
            manifest_path = snap / "manifest.json"
            if not manifest_path.is_file():
                # Safety snapshots such as `pre-reset-*` are opaque profile trees
                # produced by the product; they are migrated verbatim, not as
                # schema-versioned restore points.
                logger.info("migrating opaque snapshot tree without manifest: %s", snap.name)
                continue
            for req in ("manifest.json", "state_checkpoint.json"):
                req_path = snap / req
                if not req_path.is_file():
                    raise MigrationIntegrityError(f"restore point {snap.name} missing {req}")
                try:
                    json.loads(req_path.read_text(encoding="utf-8"))
                except (OSError, ValueError) as exc:
                    raise MigrationIntegrityError(f"corrupt restore point {snap.name}/{req}: {exc}") from exc


def normalize_profile_stopped(
    prof: ProfileRecord,
    *,
    display_number: int,
    group_id: str | None,
) -> ProfileRecord:
    """Reset runtime projection to stopped while keeping all config/seed/platform fields intact."""
    rt = prof.runtime
    stopped_rt = RuntimeProjection(
        desired_state="stopped",
        observed_state="stopped",
        bound_config_version=None,
        bound_proxy_id=None,
        bound_proxy_credential_revision=None,
        runtime_instance_id=None,
        state_revision=max(1, rt.state_revision),
        last_error=None,
        sleep_defer_reason=None,
        preview_captured_at=rt.preview_captured_at,
        last_started_at=rt.last_started_at,
        last_stopped_at=rt.last_stopped_at,
        browser_product=None,
        browser_user_agent=rt.browser_user_agent,
        updated_at=rt.updated_at,
    )
    return replace(prof, display_number=display_number, group_id=group_id, runtime=stopped_rt)


def check_disk_headroom(
    target_root: Path,
    required_additional_bytes: int,
    *,
    min_free_headroom_bytes: int,
    disk_usage_fn: Callable[[Path], tuple[int, int, int]] | None = None,
) -> None:
    probe_path = target_root if target_root.exists() else target_root.parent
    while not probe_path.exists() and probe_path.parent != probe_path:
        probe_path = probe_path.parent
    if disk_usage_fn is not None:
        _total, _used, free = disk_usage_fn(probe_path)
    else:
        free = shutil.disk_usage(probe_path).free
    required = required_additional_bytes + min_free_headroom_bytes
    if free < required:
        raise InsufficientDiskHeadroomError(required_bytes=required, available_bytes=free)


def clone_existing_desktop_to_staging(desktop_root: Path, staging_target: Path) -> None:
    for name in SWITCH_DIRS:
        src = desktop_root / name
        dst = staging_target / name
        if src.is_dir():
            if name == "state":
                physical_copy_tree(src, dst)
            else:
                cow_clone_tree(src, dst)
        else:
            dst.mkdir(parents=True, exist_ok=True)


def merge_vault_and_extensions(src_vault_dir: Path, dst_vault_dir: Path) -> int:
    migrated_exts = 0
    if not src_vault_dir.is_dir():
        return 0
    src_vault = SealedAssetVault(src_vault_dir)
    dst_vault = SealedAssetVault(dst_vault_dir)
    for rec in src_vault.list_sealed_assets():
        kind, asset_id = validate_sealed_asset_ref(dst_vault.vault_root, rec.asset_kind, rec.asset_id)
        key = (kind, asset_id)
        dest_asset = (dst_vault.vault_root / kind / asset_id).resolve()
        if not dest_asset.is_relative_to(dst_vault.vault_root.resolve()):
            raise MigrationIntegrityError(f"sealed asset escapes target vault: {kind}/{asset_id}")
        if key not in dst_vault._records or not dest_asset.is_dir():
            src_asset = src_vault.resolve_mount_path(kind, asset_id)
            if dest_asset.exists():
                shutil.rmtree(dest_asset)
            cow_clone_tree(src_asset, dest_asset)
            dst_vault._records[key] = SealedAssetRecord(**asdict(rec))
    dst_vault._persist_index()

    src_cat_path = src_vault_dir / "extensions" / "extensions_catalog.json"
    if src_cat_path.is_file():
        dst_cat = ManagedExtensionCatalog(dst_vault_dir / "extensions", dst_vault)
        src_cat = ManagedExtensionCatalog(src_vault_dir / "extensions", src_vault)
        for eid, asset in src_cat.extensions.items():
            if eid not in dst_cat.extensions:
                dst_cat.extensions[eid] = ManagedExtensionAsset(**asdict(asset))
                migrated_exts += 1
        dst_cat._save()
    return migrated_exts


def merge_artifacts(
    src_artifacts_dir: Path,
    dst_artifacts_dir: Path,
    migrated_profile_ids: set[str],
) -> int:
    if not src_artifacts_dir.is_dir():
        return 0
    src_cat = ProfileArtifactCatalog(src_artifacts_dir)
    dst_cat = ProfileArtifactCatalog(dst_artifacts_dir)
    added = 0
    for pid in sorted(migrated_profile_ids):
        src_pdir = src_artifacts_dir / pid
        dst_pdir = dst_artifacts_dir / pid
        if src_pdir.is_dir() and not dst_pdir.exists():
            cow_clone_tree(src_pdir, dst_pdir)
            for root_dir, _dirs, files in os.walk(dst_pdir):
                os.chmod(root_dir, DIR_MODE)
                for fname in files:
                    fpath = Path(root_dir) / fname
                    if not fpath.is_symlink():
                        os.chmod(fpath, FILE_MODE)
        for item in src_cat.list_for_profile(pid):
            if item.artifact_id not in dst_cat._items:
                dst_cat._items[item.artifact_id] = ArtifactMetadata(**asdict(item))
                added += 1
    dst_cat._save()
    return added


def merge_restore_points(src_storage_dir: Path, dst_storage_dir: Path) -> int:
    src_snaps = src_storage_dir / "snapshots"
    dst_snaps = dst_storage_dir / "snapshots"
    dst_snaps.mkdir(parents=True, exist_ok=True)
    if not src_snaps.is_dir():
        return 0
    added = 0
    for snap in sorted(src_snaps.iterdir()):
        if not snap.is_dir():
            continue
        dst_snap = dst_snaps / snap.name
        if not dst_snap.exists():
            cow_clone_tree(snap, dst_snap)
            if (snap / "manifest.json").is_file():
                added += 1
    return added


def _journal_path_for(desktop_data_root: Path) -> Path:
    return desktop_data_root.parent / f".{desktop_data_root.name}.migration.journal.json"


def rollback_interrupted_migration(desktop_data_root: Path) -> bool:
    """Recover an interrupted atomic switch using the migration journal if present."""
    journal_path = _journal_path_for(desktop_data_root)
    if not journal_path.is_file():
        legacy_journal = desktop_data_root / ".migration.journal.json"
        if not legacy_journal.is_file():
            return False
        journal_path = legacy_journal
    ensure_desktop_app_not_running(desktop_data_root)
    journal = json.loads(journal_path.read_text(encoding="utf-8"))
    backup_raw = journal.get("backup_dir")
    staging_raw = journal.get("staging_dir")
    backup_dir = Path(backup_raw) if backup_raw else None
    staging_dir = Path(staging_raw) if staging_raw else None
    if journal.get("phase") == "committed":
        # A previous run committed but crashed before removing its backup; reclaim
        # the leftovers instead of leaving gigabytes behind forever.
        if backup_dir is not None:
            _rmtree_logged(backup_dir)
        if staging_dir is not None:
            _rmtree_logged(staging_dir)
        journal_path.unlink(missing_ok=True)
        return False
    if backup_dir is None:
        raise MigrationIntegrityError(f"migration journal missing backup_dir: {journal_path}")
    swapped = set(journal.get("swapped", []))
    for name in reversed(SWITCH_DIRS):
        live = desktop_data_root / name
        bak = backup_dir / name
        if bak.exists() or name in swapped:
            if live.exists():
                shutil.rmtree(live)
            if bak.exists():
                os.replace(bak, live)
    _rmtree_logged(backup_dir)
    if staging_dir is not None:
        _rmtree_logged(staging_dir)
    journal_path.unlink(missing_ok=True)
    return True


def cleanup_stale_migration_dirs(desktop_data_root: Path) -> list[str]:
    """Remove staging/backup directories left by a SIGKILLed run.

    Must only be called while holding the migration lock: any leftover with the
    migration prefix then belongs to a dead run.
    """
    parent = desktop_data_root.parent
    prefix = f".{desktop_data_root.name}.mig_"
    removed: list[str] = []
    if not parent.is_dir():
        return removed
    for path in sorted(parent.iterdir()):
        if not path.name.startswith(prefix):
            continue
        _rmtree_logged(path)
        removed.append(path.name)
    return removed


def switch_staging_atomically(
    desktop_root: Path,
    staging_target: Path,
    *,
    run_id: str,
    phase_hook: Callable[[str, dict[str, Any]], None] | None = None,
    cancel_event: threading.Event | None = None,
    runtime_guard: Callable[[], None] | None = None,
) -> None:
    desktop_root.mkdir(parents=True, exist_ok=True)
    os.chmod(desktop_root, DIR_MODE)
    backup_dir = desktop_root.parent / f".{desktop_root.name}.mig_backup.{run_id}"
    journal_path = _journal_path_for(desktop_root)
    backup_dir.mkdir(parents=True, exist_ok=True)
    swapped: list[str] = []

    def _write_journal(phase: str) -> None:
        atomic_write_bytes(
            journal_path,
            json.dumps(
                {
                    "run_id": run_id,
                    "phase": phase,
                    "swapped": swapped,
                    "backup_dir": str(backup_dir),
                    "staging_dir": str(staging_target),
                },
                sort_keys=True,
            ).encode("utf-8"),
            mode=FILE_MODE,
        )

    _write_journal("switching")
    try:
        for name in SWITCH_DIRS:
            raise_if_cancelled(cancel_event)
            if runtime_guard is not None:
                runtime_guard()
            live = desktop_root / name
            bak = backup_dir / name
            staged = staging_target / name
            if live.exists():
                os.replace(live, bak)
            os.replace(staged, live)
            swapped.append(name)
            _write_journal("switching")
            _fsync_dir(desktop_root)
            if phase_hook is not None:
                phase_hook(f"switch_after_{name}", {"run_id": run_id, "swapped": list(swapped)})
        raise_if_cancelled(cancel_event)
        if runtime_guard is not None:
            runtime_guard()
    except BaseException:
        swapped_set = set(swapped)
        for name in reversed(SWITCH_DIRS):
            live = desktop_root / name
            bak = backup_dir / name
            staged = staging_target / name
            if bak.exists() or name in swapped_set:
                if live.exists():
                    os.replace(live, staged)
                if bak.exists():
                    os.replace(bak, live)
        _fsync_dir(desktop_root)
        shutil.rmtree(backup_dir, ignore_errors=True)
        shutil.rmtree(staging_target, ignore_errors=True)
        journal_path.unlink(missing_ok=True)
        raise

    _write_journal("committed")
    _rmtree_logged(backup_dir)
    _rmtree_logged(staging_target)
    journal_path.unlink(missing_ok=True)


def enforce_desktop_permissions(desktop_root: Path) -> None:
    ensure_desktop_layout(desktop_root)
    for name in SWITCH_DIRS:
        ensure_private_dir(desktop_root / name, mode=DIR_MODE)
    for fname in ("state_checkpoint.json", "state_wal.jsonl", "migration_provenance.json"):
        fpath = desktop_root / "state" / fname
        if fpath.is_file():
            os.chmod(fpath, FILE_MODE)
