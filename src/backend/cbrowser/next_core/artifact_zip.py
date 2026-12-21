"""Batch ZIP archive construction for selected cross-profile artifacts."""

from __future__ import annotations

import os
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from .artifact_batch_common import ArtifactBatchError, managed_path
from .download_sync import is_safe_regular_file, sanitize_filename

ZIP_STREAM_CHUNK_BYTES = 262_144


def _zip_env_dir(store: Any, profile_id: str) -> str:
    prof = store.profiles.get(profile_id)
    if prof is None:
        return f"env_{sanitize_filename(profile_id)}"
    return f"{prof.display_number:04d}_{sanitize_filename(prof.name)}"


def _unique_zip_arcname(arcname: str, used: set[str]) -> str:
    if arcname.casefold() not in used:
        used.add(arcname.casefold())
        return arcname
    path = PurePosixPath(arcname)
    stem = path.stem or path.name
    suffix = path.suffix
    parent = str(path.parent)
    index = 1
    while True:
        name = f"{stem}_{index}{suffix}"
        candidate = f"{parent}/{name}" if parent != "." else name
        if candidate.casefold() not in used:
            used.add(candidate.casefold())
            return candidate
        index += 1


def _zip_entries(
    artifacts: Any,
    store: Any,
    artifact_ids: list[str],
) -> list[tuple[Path, str]]:
    with artifacts._items_lock:
        metas = []
        for artifact_id in artifact_ids:
            meta = artifacts._items.get(artifact_id)
            if meta is None:
                raise ArtifactBatchError(
                    404,
                    "artifact_not_found",
                    f"未找到文件 {artifact_id}",
                    details={"artifact_id": artifact_id},
                )
            metas.append(meta)
    multi_profile = len({meta.profile_id for meta in metas}) > 1
    used: set[str] = set()
    entries: list[tuple[Path, str]] = []
    for meta in metas:
        source_path = managed_path(artifacts, meta)
        if not is_safe_regular_file(source_path):
            raise ArtifactBatchError(
                409,
                "artifact_unavailable",
                f"文件不可读取 {meta.filename}",
                details={"artifact_id": meta.artifact_id, "profile_id": meta.profile_id},
            )
        name = meta.filename
        if multi_profile:
            name = f"{_zip_env_dir(store, meta.profile_id)}/{name}"
        entries.append((source_path, _unique_zip_arcname(name, used)))
    return entries


def build_batch_zip(
    artifacts: Any,
    store: Any,
    artifact_ids: list[str],
) -> tuple[Path, str]:
    with artifacts._batch_lock:
        entries = _zip_entries(artifacts, store, artifact_ids)
        fd, temp_name = tempfile.mkstemp(
            prefix=".batch_zip_",
            suffix=".zip",
            dir=str(artifacts.artifacts_root),
        )
        os.close(fd)
        tmp_path = Path(temp_name)
        try:
            with zipfile.ZipFile(
                tmp_path,
                "w",
                compression=zipfile.ZIP_DEFLATED,
                allowZip64=True,
            ) as archive:
                for source_path, arcname in entries:
                    archive.write(source_path, arcname=arcname)
        except (OSError, zipfile.BadZipFile) as exc:
            tmp_path.unlink(missing_ok=True)
            raise ArtifactBatchError(
                409,
                "artifact_zip_failed",
                "无法生成批量下载归档",
                details={"reason": str(exc)},
            ) from exc
        except BaseException:
            tmp_path.unlink(missing_ok=True)
            raise
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return tmp_path, f"cbrowser-files-{stamp}.zip"
