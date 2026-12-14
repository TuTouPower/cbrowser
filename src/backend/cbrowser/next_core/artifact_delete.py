"""Concurrent-safe download artifact deletion with lock-free hashing and resurrection guard."""

from __future__ import annotations

import stat
from pathlib import Path
from typing import Any

from .download_reconciler import ArtifactMetadata
from .download_sync import is_safe_regular_dir, is_safe_regular_file, sanitize_filename, stat_sig


def _iter_safe_download_candidates(
    dl_dir: Path, filename: str, size_bytes: int
) -> list[tuple[Path, tuple[int, int, int, int, int]]]:
    matches: list[tuple[Path, tuple[int, int, int, int, int]]] = []
    for candidate in list(dl_dir.iterdir()):
        if candidate.is_symlink():
            continue
        try:
            st = candidate.stat(follow_symlinks=False)
        except OSError:
            continue
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
            continue
        if sanitize_filename(candidate.name) == filename and st.st_size == size_bytes:
            matches.append((candidate, stat_sig(st)))
    return matches


def _collect_download_delete_candidates(
    catalog: Any, profile_id: str, meta: ArtifactMetadata
) -> tuple[list[tuple[Path, tuple[int, int, int, int, int]]], list[tuple[Path, tuple[int, int, int, int, int]]]]:
    dl_dir = catalog.exchange_downloads_dir(profile_id)
    if not is_safe_regular_dir(dl_dir):
        return [], []
    cached_map = catalog._sync_state.get(profile_id, {})
    cached_hits: list[tuple[Path, tuple[int, int, int, int, int]]] = []
    to_hash: list[tuple[Path, tuple[int, int, int, int, int]]] = []
    for candidate, sig in _iter_safe_download_candidates(dl_dir, meta.filename, meta.size_bytes):
        cached = cached_map.get(candidate.name)
        if cached is not None and cached.stat_sig == sig and cached.sha256:
            if cached.sha256 == meta.sha256:
                cached_hits.append((candidate, sig))
        else:
            to_hash.append((candidate, sig))
    return cached_hits, to_hash


def _unlink_matched_downloads(
    catalog: Any,
    profile_id: str,
    matched: list[tuple[Path, tuple[int, int, int, int, int]]],
) -> bool:
    sync_state_changed = False
    prof_state = catalog._sync_state.get(profile_id)
    settling = catalog._settling_candidates.get(profile_id)
    for candidate, sig in matched:
        if not is_safe_regular_file(candidate, sig):
            continue
        candidate.unlink(missing_ok=True)
        if prof_state and candidate.name in prof_state:
            removed = prof_state.pop(candidate.name)
            if removed.status == "synced":
                sync_state_changed = True
            if not prof_state:
                catalog._sync_state.pop(profile_id, None)
        if settling:
            settling.pop(candidate.name, None)
    return sync_state_changed


def _begin_delete_unlocked(
    catalog: Any, profile_id: str, artifact_id: str
) -> tuple[ArtifactMetadata, list[tuple[Path, tuple[int, int, int, int, int]]]]:
    meta = catalog._items.get(artifact_id)
    if meta is None or meta.profile_id != profile_id:
        raise KeyError(f"artifact not found: {artifact_id}")
    subdir = "uploads" if meta.direction == "upload" else "downloads"
    (catalog.artifacts_root / profile_id / subdir / f"{meta.artifact_id}_{meta.filename}").unlink(missing_ok=True)
    catalog._items.pop(artifact_id, None)
    catalog._mutation_epochs[profile_id] = catalog._mutation_epochs.get(profile_id, 0) + 1

    to_hash: list[tuple[Path, tuple[int, int, int, int, int]]] = []
    sync_changed = False
    if meta.direction == "upload":
        still_has = any(
            a.profile_id == profile_id and a.direction == "upload" and a.filename == meta.filename
            for a in catalog._items.values()
        )
        if not still_has:
            (catalog.exchange_uploads_dir(profile_id) / meta.filename).unlink(missing_ok=True)
    else:
        cached_hits, to_hash = _collect_download_delete_candidates(catalog, profile_id, meta)
        if cached_hits:
            sync_changed = _unlink_matched_downloads(catalog, profile_id, cached_hits)
        if to_hash:
            del_key = (meta.filename, meta.sha256)
            pdel = catalog._pending_deletes.setdefault(profile_id, {})
            pdel[del_key] = pdel.get(del_key, 0) + 1
    catalog._save()
    if sync_changed:
        catalog._save_sync_state()
    return meta, to_hash


def _finish_delete_unlocked(
    catalog: Any,
    profile_id: str,
    meta: ArtifactMetadata,
    pending_key: tuple[str, str] | None,
    verified_hits: list[tuple[Path, tuple[int, int, int, int, int]]],
) -> bool:
    if verified_hits and _unlink_matched_downloads(catalog, profile_id, verified_hits):
        catalog._save_sync_state()
    if pending_key is not None:
        pdel = catalog._pending_deletes.get(profile_id)
        if pdel is not None:
            rem = pdel.get(pending_key, 0) - 1
            if rem <= 0:
                pdel.pop(pending_key, None)
            else:
                pdel[pending_key] = rem
            if not pdel:
                catalog._pending_deletes.pop(profile_id, None)
    return meta.size_bytes > 0 and (
        catalog._has_quota_deferred_unlocked(profile_id) or catalog._reconcile_active.get(profile_id, False)
    )


def delete_catalog_artifact(catalog: Any, profile_id: str, artifact_id: str) -> None:
    """Delete an artifact without holding `_items_lock` during disk hashing or resurrecting deleted downloads."""
    with catalog._items_lock:
        meta, to_hash = _begin_delete_unlocked(catalog, profile_id, artifact_id)

    del_key = (meta.filename, meta.sha256)
    has_pending = bool(to_hash) and meta.direction == "download"
    verified_hits: list[tuple[Path, tuple[int, int, int, int, int]]] = []
    try:
        for candidate, sig in to_hash:
            verified = catalog._verify_or_stage_file(candidate, sig)
            if verified is not None and verified[0] == meta.sha256:
                verified_hits.append((candidate, sig))
    finally:
        with catalog._items_lock:
            notify_quota = _finish_delete_unlocked(
                catalog,
                profile_id,
                meta,
                del_key if has_pending else None,
                verified_hits,
            )

    if notify_quota and catalog.on_quota_freed is not None:
        catalog.on_quota_freed(profile_id)
