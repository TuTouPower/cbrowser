"""Cross-profile artifact copy/move semantics with atomic staging and renaming."""

from __future__ import annotations

import logging
import os
import shutil
import uuid
from pathlib import Path
from typing import Any

from .artifact_batch_common import (
    artifact_meta,
    exchange_dir,
    exchange_subdir,
    failed_item,
    managed_path,
    result_item,
    safe_regular_sig,
    summarize,
)
from .download_reconciler import ArtifactMetadata
from .download_sync import is_safe_regular_dir, is_safe_regular_file, stream_verify_and_copy
from .storage_cow import utc_now_iso

logger = logging.getLogger("cbrowser.next_core.artifact_transfer")


def _unique_artifact_name(filename: str, used: set[str]) -> str:
    if filename not in used:
        return filename
    stem, ext = os.path.splitext(filename)
    if not stem:
        stem, ext = filename, ""
    index = 1
    while True:
        suffix = f"_{index}"
        max_stem = max(1, 180 - len(suffix) - len(ext))
        candidate = f"{stem[:max_stem]}{suffix}{ext}"
        if candidate not in used:
            return candidate
        index += 1


def _collect_used_names_unlocked(artifacts: Any, target_profile_id: str) -> set[str]:
    used = {
        art.filename
        for art in artifacts._items.values()
        if art.profile_id == target_profile_id
    }
    for directory in (
        artifacts.exchange_uploads_dir(target_profile_id),
        artifacts.exchange_downloads_dir(target_profile_id),
    ):
        if not is_safe_regular_dir(directory):
            continue
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    if not entry.name.startswith(".stage_"):
                        used.add(entry.name)
        except OSError:
            continue
    return used


def _stage_exchange_copy(staged_managed: Path, exchange_dir_path: Path) -> Path:
    exchange_dir_path.mkdir(parents=True, exist_ok=True)
    if not is_safe_regular_dir(exchange_dir_path):
        raise OSError("target exchange directory is unsafe")
    temp_exchange = exchange_dir_path / f".stage_{uuid.uuid4().hex[:12]}"
    try:
        shutil.copyfile(staged_managed, temp_exchange)
        os.chmod(temp_exchange, 0o644)
    except OSError:
        temp_exchange.unlink(missing_ok=True)
        raise
    return temp_exchange


def _commit_target_artifact(
    artifacts: Any,
    *,
    target_profile_id: str,
    meta: ArtifactMetadata,
    staged_managed: Path,
    staged_exchange: Path,
) -> tuple[ArtifactMetadata | None, str | None, str | None]:
    subdir = exchange_subdir(meta.direction)
    managed_dir = artifacts.artifacts_root / target_profile_id / subdir
    target_exchange_dir = exchange_dir(artifacts, target_profile_id, meta.direction)
    with artifacts._items_lock:
        current_used = artifacts._profile_used_bytes_unlocked(target_profile_id)
        if current_used + meta.size_bytes > artifacts.per_profile_quota_bytes:
            return None, "artifact_quota_exceeded", "目标环境文件配额不足"
        used_names = _collect_used_names_unlocked(artifacts, target_profile_id)
        target_name = _unique_artifact_name(meta.filename, used_names)
        new_artifact_id = f"art_{uuid.uuid4().hex[:12]}"
        managed_dest = managed_dir / f"{new_artifact_id}_{target_name}"
        exchange_dest = target_exchange_dir / target_name
        try:
            os.replace(staged_managed, managed_dest)
            try:
                os.replace(staged_exchange, exchange_dest)
            except OSError:
                managed_dest.unlink(missing_ok=True)
                raise
            new_meta = ArtifactMetadata(
                artifact_id=new_artifact_id,
                profile_id=target_profile_id,
                direction=meta.direction,
                filename=target_name,
                size_bytes=meta.size_bytes,
                sha256=meta.sha256,
                created_at=utc_now_iso(),
            )
            artifacts._items[new_artifact_id] = new_meta
            artifacts._mutation_epochs[target_profile_id] = (
                artifacts._mutation_epochs.get(target_profile_id, 0) + 1
            )
            try:
                artifacts._save()
            except BaseException:
                artifacts._items.pop(new_artifact_id, None)
                managed_dest.unlink(missing_ok=True)
                exchange_dest.unlink(missing_ok=True)
                raise
            return new_meta, None, None
        except OSError as exc:
            return None, "target_write_failed", str(exc) or "目标环境写入失败"


def _rollback_target(artifacts: Any, target_profile_id: str, artifact_id: str) -> bool:
    try:
        artifacts.delete_artifact(target_profile_id, artifact_id)
    except KeyError:
        return True
    except (OSError, RuntimeError) as exc:
        logger.error(
            "artifact move rollback failed target_profile=%s artifact=%s: %s",
            target_profile_id,
            artifact_id,
            exc,
        )
        return False
    return True


def _ensure_target_managed_dirs(
    artifacts: Any,
    target_profile_id: str,
    direction: str,
) -> tuple[Path, Path]:
    profile_root = artifacts.artifacts_root / target_profile_id
    if profile_root.is_symlink():
        raise OSError("target profile directory is unsafe")
    if profile_root.exists() and not is_safe_regular_dir(profile_root):
        raise OSError("target profile directory is unsafe")
    profile_root.mkdir(parents=True, exist_ok=True)
    if not is_safe_regular_dir(profile_root):
        raise OSError("target profile directory is unsafe")
    exchange_root = profile_root / "exchange"
    if exchange_root.is_symlink():
        raise OSError("target exchange directory is unsafe")
    artifacts.ensure_exchange_dirs(target_profile_id)
    for directory in (
        exchange_root,
        exchange_root / "uploads",
        exchange_root / "downloads",
    ):
        if not is_safe_regular_dir(directory):
            raise OSError("target exchange directory is unsafe")
    managed_dir = profile_root / exchange_subdir(direction)
    if managed_dir.is_symlink() or (managed_dir.exists() and not is_safe_regular_dir(managed_dir)):
        raise OSError("target managed directory is unsafe")
    managed_dir.mkdir(exist_ok=True)
    if not is_safe_regular_dir(managed_dir):
        raise OSError("target managed directory is unsafe")
    target_exchange_dir = exchange_root / exchange_subdir(direction)
    if not is_safe_regular_dir(target_exchange_dir):
        raise OSError("target exchange directory is unsafe")
    return managed_dir, target_exchange_dir


def _stage_transfer_files(
    artifacts: Any,
    meta: ArtifactMetadata,
    target_profile_id: str,
) -> tuple[Path | None, Path | None, dict[str, Any] | None]:
    artifact_id = meta.artifact_id
    source_profile_id = meta.profile_id
    source_path = managed_path(artifacts, meta)
    sig = safe_regular_sig(source_path)
    if sig is None:
        return None, None, failed_item(
            artifact_id,
            source_profile_id,
            "artifact_unavailable",
            "源文件不可用",
            target_profile_id=target_profile_id,
        )

    try:
        managed_dir, target_exchange_dir = _ensure_target_managed_dirs(
            artifacts,
            target_profile_id,
            meta.direction,
        )
    except OSError as exc:
        return None, None, failed_item(
            artifact_id,
            source_profile_id,
            "target_unavailable",
            str(exc) or "目标环境目录不可用",
            target_profile_id=target_profile_id,
            retryable=True,
        )

    verified = stream_verify_and_copy(
        source_path,
        sig,
        stage_dir=managed_dir,
        safe_name=meta.filename,
    )
    if verified is None or verified[1] is None:
        return None, None, failed_item(
            artifact_id,
            source_profile_id,
            "source_unavailable",
            "源文件读取失败或已变化",
            target_profile_id=target_profile_id,
            retryable=True,
        )
    digest, staged_managed, actual_size = verified
    if digest != meta.sha256 or actual_size != meta.size_bytes:
        staged_managed.unlink(missing_ok=True)
        return None, None, failed_item(
            artifact_id,
            source_profile_id,
            "source_changed",
            "源文件内容与索引不一致",
            target_profile_id=target_profile_id,
        )
    try:
        staged_exchange = _stage_exchange_copy(staged_managed, target_exchange_dir)
    except OSError as exc:
        staged_managed.unlink(missing_ok=True)
        return None, None, failed_item(
            artifact_id,
            source_profile_id,
            "target_write_failed",
            str(exc) or "目标环境写入失败",
            target_profile_id=target_profile_id,
            retryable=True,
        )
    return staged_managed, staged_exchange, None


def _source_still_present(artifacts: Any, source_meta: ArtifactMetadata) -> bool:
    with artifacts._items_lock:
        if source_meta.artifact_id not in artifacts._items:
            return False
    return is_safe_regular_file(managed_path(artifacts, source_meta))


def _best_effort_persist_after_cleanup(artifacts: Any) -> None:
    try:
        artifacts._save()
        artifacts._save_sync_state()
    except (OSError, RuntimeError) as exc:
        logger.error("artifact move source persistence repair failed: %s", exc)


def _remove_moved_source(
    artifacts: Any,
    source_meta: ArtifactMetadata,
    target_profile_id: str,
    target_meta: ArtifactMetadata,
) -> tuple[dict[str, Any] | None, dict[str, int]]:
    try:
        artifacts.delete_artifact(source_meta.profile_id, source_meta.artifact_id)
    except KeyError:
        return None, {}
    except (OSError, RuntimeError) as exc:
        if not _source_still_present(artifacts, source_meta):
            logger.warning(
                "artifact move source cleanup partially failed after removal; keeping target=%s: %s",
                target_meta.artifact_id,
                exc,
            )
            _best_effort_persist_after_cleanup(artifacts)
            return None, {}
        rolled_back = _rollback_target(artifacts, target_profile_id, target_meta.artifact_id)
        if rolled_back:
            message = str(exc) or "源文件移除失败"
        else:
            message = "源文件移除失败，且目标副本回滚失败"
        error_item = failed_item(
            source_meta.artifact_id,
            source_meta.profile_id,
            "source_remove_failed",
            message,
            target_profile_id=target_profile_id,
            target_artifact_id=None if rolled_back else target_meta.artifact_id,
            target_name=None if rolled_back else target_meta.filename,
            retryable=True,
        )
        return error_item, {} if rolled_back else {target_profile_id: 1}
    return None, {}


def _prepare_transfer_item(
    artifacts: Any,
    source_meta: ArtifactMetadata,
    target_profile_id: str,
    move: bool,
) -> tuple[dict[str, Any], dict[str, int]]:
    artifact_id = source_meta.artifact_id
    source_profile_id = source_meta.profile_id
    if source_profile_id == target_profile_id:
        return (
            result_item(
                artifact_id,
                source_profile_id,
                "skipped",
                target_profile_id=target_profile_id,
                reason="same_profile",
            ),
            {},
        )

    staged_managed, staged_exchange, stage_error = _stage_transfer_files(
        artifacts,
        source_meta,
        target_profile_id,
    )
    if stage_error is not None or staged_managed is None or staged_exchange is None:
        return stage_error or failed_item(
            artifact_id,
            source_profile_id,
            "target_write_failed",
            "目标环境写入失败",
            target_profile_id=target_profile_id,
        ), {}
    try:
        new_meta, error_code, error_message = _commit_target_artifact(
            artifacts,
            target_profile_id=target_profile_id,
            meta=source_meta,
            staged_managed=staged_managed,
            staged_exchange=staged_exchange,
        )
    finally:
        staged_managed.unlink(missing_ok=True)
        staged_exchange.unlink(missing_ok=True)
    if new_meta is None:
        return failed_item(
            artifact_id,
            source_profile_id,
            error_code or "target_write_failed",
            error_message or "目标环境写入失败",
            target_profile_id=target_profile_id,
            retryable=error_code == "target_write_failed",
        ), {}

    if move:
        remove_error, remove_affected = _remove_moved_source(
            artifacts,
            source_meta,
            target_profile_id,
            new_meta,
        )
        if remove_error is not None:
            return remove_error, remove_affected
    affected = {target_profile_id: 1}
    if move:
        affected[source_profile_id] = 1
    return (
        result_item(
            artifact_id,
            source_profile_id,
            "succeeded",
            target_profile_id=target_profile_id,
            target_artifact_id=new_meta.artifact_id,
            target_name=new_meta.filename,
        ),
        affected,
    )


def batch_transfer_artifacts(
    artifacts: Any,
    artifact_ids: list[str],
    target_profile_id: str,
    *,
    move: bool,
) -> tuple[dict[str, Any], dict[str, int]]:
    items: list[dict[str, Any]] = []
    affected: dict[str, int] = {}
    with artifacts._batch_lock:
        for artifact_id in artifact_ids:
            meta = artifact_meta(artifacts, artifact_id)
            if meta is None:
                items.append(
                    failed_item(
                        artifact_id,
                        None,
                        "artifact_not_found",
                        "未找到文件",
                        target_profile_id=target_profile_id,
                    )
                )
                continue
            item, item_affected = _prepare_transfer_item(
                artifacts,
                meta,
                target_profile_id,
                move,
            )
            items.append(item)
            for pid, count in item_affected.items():
                affected[pid] = affected.get(pid, 0) + count
    return summarize(items), affected
