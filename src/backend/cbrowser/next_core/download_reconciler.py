"""Download reconciliation engine and concurrent-safe artifact deletion."""

from __future__ import annotations

import os
import stat
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .download_sync import (
    DownloadFileState, check_settle_ready, is_safe_regular_dir, is_safe_regular_file,
    is_temporary_download_filename, sanitize_filename, stat_sig,
)
from .storage_cow import utc_now_iso


@dataclass(frozen=True)
class ArtifactMetadata:
    """Catalog metadata entry for an uploaded or browser-downloaded artifact."""
    artifact_id: str
    profile_id: str
    direction: str  # "upload" | "download"
    filename: str
    size_bytes: int
    sha256: str
    created_at: str


@dataclass
class _ReconcileSnapshot:
    purge_epoch: int
    mutation_epoch: int
    existing_dl_keys: set[tuple[str, str]]
    existing_dl_name_sizes: set[tuple[str, int]]
    cached_by_name: dict[str, DownloadFileState]
    used_bytes: int


def is_download_dir_safe(artifacts_root: Path, profile_id: str) -> Path | None:
    """Return `/exchange/downloads` path iff all parent directories exist and are non-symlinks."""
    pdir = artifacts_root / profile_id
    exdir = pdir / "exchange"
    dl_dir = exdir / "downloads"
    if not (is_safe_regular_dir(pdir) and is_safe_regular_dir(exdir) and is_safe_regular_dir(dl_dir)):
        return None
    return dl_dir


def _scan_download_entries(dl_dir: Path) -> tuple[bool, list[os.DirEntry[str]]]:
    try:
        with os.scandir(dl_dir) as it:
            return True, sorted(it, key=lambda e: e.name)
    except OSError:
        return False, []


def _classify_regular_entry(entry: os.DirEntry[str]) -> tuple[str, os.stat_result | None]:
    try:
        if entry.is_symlink():
            return "ignore", None
        st = entry.stat(follow_symlinks=False)
    except OSError:
        return "ignore", None
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        return "ignore", None
    if is_temporary_download_filename(entry.name):
        return "temp", st
    return "regular", st


def _snapshot_reconcile_context(catalog: Any, profile_id: str) -> _ReconcileSnapshot:
    with catalog._items_lock:
        catalog._reconcile_active[profile_id] = True
        existing_downloads = [
            a for a in catalog._items.values() if a.profile_id == profile_id and a.direction == "download"
        ]
        return _ReconcileSnapshot(
            purge_epoch=catalog._purge_epochs.get(profile_id, 0),
            mutation_epoch=catalog._mutation_epochs.get(profile_id, 0),
            existing_dl_keys={(a.filename, a.sha256) for a in existing_downloads},
            existing_dl_name_sizes={(a.filename, a.size_bytes) for a in existing_downloads},
            cached_by_name=dict(catalog._sync_state.get(profile_id, {})),
            used_bytes=catalog._profile_used_bytes_unlocked(profile_id),
        )


def _can_skip_cached_entry(
    catalog: Any,
    cached: DownloadFileState | None,
    sig: tuple[int, int, int, int, int],
    safe_name: str,
    snap: _ReconcileSnapshot,
) -> tuple[bool, DownloadFileState | None]:
    if cached is None or cached.stat_sig != sig:
        return False, None
    if cached.status == "synced":
        return (cached.safe_name, cached.sha256) in snap.existing_dl_keys, None
    if cached.sha256:
        if (cached.safe_name, cached.sha256) in snap.existing_dl_keys:
            return True, DownloadFileState(*sig, sha256=cached.sha256, safe_name=safe_name, status="synced")
        return (snap.used_bytes + sig[0]) > catalog.per_profile_quota_bytes, None
    still_over = (
        (snap.used_bytes + sig[0]) > catalog.per_profile_quota_bytes
        and (safe_name, sig[0]) not in snap.existing_dl_name_sizes
    )
    return still_over, None


def _stage_duplicate_size_candidate(
    catalog: Any,
    entry_path: Path,
    sig: tuple[int, int, int, int, int],
    safe_name: str,
    dl_store_dir: Path,
    snap: _ReconcileSnapshot,
) -> tuple[str, Path | None, int, DownloadFileState | None, bool]:
    verified = catalog._verify_or_stage_file(entry_path, sig)
    if verified is None:
        return "", None, 0, None, True
    digest = verified[0]
    if (safe_name, digest) in snap.existing_dl_keys:
        return digest, None, sig[0], DownloadFileState(*sig, sha256=digest, safe_name=safe_name, status="synced"), False
    if (snap.used_bytes + sig[0]) > catalog.per_profile_quota_bytes:
        st_def = DownloadFileState(*sig, sha256=digest, safe_name=safe_name, status="quota_deferred")
        return digest, None, sig[0], st_def, False
    staged = catalog._verify_or_stage_file(entry_path, sig, stage_dir=dl_store_dir, safe_name=safe_name)
    if staged is None or staged[0] != digest or staged[1] is None:
        if staged is not None and staged[1] is not None:
            staged[1].unlink(missing_ok=True)
        return "", None, 0, None, True
    return staged[0], staged[1], staged[2], None, False


def _prepare_download_stage(
    catalog: Any,
    entry_path: Path,
    sig: tuple[int, int, int, int, int],
    safe_name: str,
    dl_store_dir: Path,
    snap: _ReconcileSnapshot,
) -> tuple[str, Path | None, int, DownloadFileState | None, bool]:
    if (safe_name, sig[0]) in snap.existing_dl_name_sizes:
        return _stage_duplicate_size_candidate(catalog, entry_path, sig, safe_name, dl_store_dir, snap)
    if (snap.used_bytes + sig[0]) > catalog.per_profile_quota_bytes:
        return "", None, sig[0], DownloadFileState(*sig, sha256="", safe_name=safe_name, status="quota_deferred"), False
    staged = catalog._verify_or_stage_file(entry_path, sig, stage_dir=dl_store_dir, safe_name=safe_name)
    if staged is None or staged[1] is None:
        return "", None, 0, None, True
    return staged[0], staged[1], staged[2], None, False


def _commit_staged_download(
    catalog: Any,
    *,
    profile_id: str,
    entry_path: Path,
    sig: tuple[int, int, int, int, int],
    safe_name: str,
    digest: str,
    tmp_path: Path,
    actual_size: int,
    dl_store_dir: Path,
    snap: _ReconcileSnapshot,
) -> tuple[ArtifactMetadata | None, DownloadFileState | None, bool, bool]:
    with catalog._items_lock:
        if catalog._purge_epochs.get(profile_id, 0) != snap.purge_epoch:
            return None, None, True, False
        pending_keys = catalog._pending_deletes.get(profile_id)
        if pending_keys and (safe_name, digest) in pending_keys:
            return None, None, False, True
        if not is_safe_regular_file(entry_path, sig):
            return None, None, False, True

        current_dl_keys = {
            (a.filename, a.sha256)
            for a in catalog._items.values()
            if a.profile_id == profile_id and a.direction == "download"
        }
        if (safe_name, digest) in current_dl_keys:
            snap.existing_dl_keys.add((safe_name, digest))
            snap.existing_dl_name_sizes.add((safe_name, actual_size))
            return None, DownloadFileState(*sig, sha256=digest, safe_name=safe_name, status="synced"), False, False

        current_used = catalog._profile_used_bytes_unlocked(profile_id)
        if current_used + actual_size > catalog.per_profile_quota_bytes:
            snap.used_bytes = current_used
            st_def = DownloadFileState(*sig, sha256=digest, safe_name=safe_name, status="quota_deferred")
            return None, st_def, False, False

        artifact_id = f"art_{uuid.uuid4().hex[:12]}"
        os.replace(tmp_path, dl_store_dir / f"{artifact_id}_{safe_name}")
        meta = ArtifactMetadata(
            artifact_id=artifact_id,
            profile_id=profile_id,
            direction="download",
            filename=safe_name,
            size_bytes=actual_size,
            sha256=digest,
            created_at=utc_now_iso(),
        )
        catalog._items[artifact_id] = meta
        snap.existing_dl_keys.add((safe_name, digest))
        snap.existing_dl_name_sizes.add((safe_name, actual_size))
        snap.used_bytes = current_used + actual_size
        return meta, DownloadFileState(*sig, sha256=digest, safe_name=safe_name, status="synced"), False, False


def _prune_settling_unlocked(
    catalog: Any,
    profile_id: str,
    settling_map: dict[str, tuple[tuple[int, int, int, int, int], float]],
    seen_names: set[str],
    next_deadline: float | None,
) -> None:
    for stale_name in [k for k in settling_map if k not in seen_names]:
        settling_map.pop(stale_name, None)
    if not settling_map:
        catalog._settling_candidates.pop(profile_id, None)
    if next_deadline is not None:
        catalog._settling_deadlines[profile_id] = next_deadline
    else:
        catalog._settling_deadlines.pop(profile_id, None)


def _persist_sync_state_unlocked(
    catalog: Any, profile_id: str, dl_dir: Path, snap: _ReconcileSnapshot,
    seen_names: set[str], state_updates: dict[str, DownloadFileState], newly_added: list[ArtifactMetadata],
) -> None:
    prof_state = {k: v for k, v in catalog._sync_state.get(profile_id, {}).items() if k in seen_names}
    prev_synced = {k: v for k, v in catalog._sync_state.get(profile_id, {}).items() if v.status == "synced"}
    mutated = catalog._mutation_epochs.get(profile_id, 0) != snap.mutation_epoch
    for fname, st_val in state_updates.items():
        if not mutated or is_safe_regular_file(dl_dir / fname, st_val.stat_sig):
            prof_state[fname] = st_val
    next_synced = {k: v for k, v in prof_state.items() if v.status == "synced"}
    if prof_state:
        catalog._sync_state[profile_id] = prof_state
    else:
        catalog._sync_state.pop(profile_id, None)
    if newly_added:
        catalog._save()
    if next_synced != prev_synced:
        catalog._save_sync_state()


def _finalize_reconcile_state(
    catalog: Any, *, profile_id: str, dl_dir: Path, snap: _ReconcileSnapshot,
    settling_map: dict[str, tuple[tuple[int, int, int, int, int], float]],
    seen_names: set[str], next_deadline: float | None,
    state_updates: dict[str, DownloadFileState], newly_added: list[ArtifactMetadata],
) -> None:
    with catalog._items_lock:
        catalog._reconcile_active.pop(profile_id, None)
        if catalog._purge_epochs.get(profile_id, 0) != snap.purge_epoch:
            return
        _prune_settling_unlocked(catalog, profile_id, settling_map, seen_names, next_deadline)
        _persist_sync_state_unlocked(catalog, profile_id, dl_dir, snap, seen_names, state_updates, newly_added)


def _reconcile_entry(
    catalog: Any, *, profile_id: str, entry: os.DirEntry[str], st: os.stat_result, dl_store_dir: Path,
    snap: _ReconcileSnapshot, settling_map: dict[str, tuple[tuple[int, int, int, int, int], float]],
    settle_seconds: float, mono_now: float, wall_now: float,
) -> tuple[ArtifactMetadata | None, DownloadFileState | None, float | None, bool, bool]:
    safe_name = sanitize_filename(entry.name)
    sig = stat_sig(st)
    skip, upgraded = _can_skip_cached_entry(catalog, snap.cached_by_name.get(entry.name), sig, safe_name, snap)
    if skip:
        settling_map.pop(entry.name, None)
        return None, upgraded, None, False, False

    pending_dl = check_settle_ready(
        settling_map, entry.name, st, sig, settle_seconds=settle_seconds, mono_now=mono_now, wall_now=wall_now
    )
    if pending_dl is not None:
        return None, None, pending_dl, True, False

    entry_path = Path(entry.path)
    digest, tmp_path, actual_size, fast_state, should_retry = _prepare_download_stage(
        catalog, entry_path, sig, safe_name, dl_store_dir, snap
    )
    if should_retry:
        if settle_seconds > 0.0:
            settling_map[entry.name] = (sig, mono_now)
        return None, None, mono_now + 0.05, False, False
    if fast_state is not None or tmp_path is None:
        return None, fast_state, None, False, False

    try:
        meta, commit_state, purged, retry_commit = _commit_staged_download(
            catalog, profile_id=profile_id, entry_path=entry_path, sig=sig, safe_name=safe_name,
            digest=digest, tmp_path=tmp_path, actual_size=actual_size, dl_store_dir=dl_store_dir, snap=snap,
        )
        if meta is not None:
            tmp_path = None  # type: ignore[assignment]
        return meta, commit_state, (mono_now + 0.05 if retry_commit else None), False, purged
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


def _clear_missing_dir_state(catalog: Any, profile_id: str) -> None:
    with catalog._items_lock:
        changed = bool(catalog._sync_state.pop(profile_id, None))
        catalog._settling_candidates.pop(profile_id, None)
        catalog._settling_deadlines.pop(profile_id, None)
        if changed:
            catalog._save_sync_state()


def _run_entries_loop(
    catalog: Any, *, profile_id: str, entries: list[os.DirEntry[str]], dl_store_dir: Path, snap: _ReconcileSnapshot,
    settling_map: dict[str, tuple[tuple[int, int, int, int, int], float]], settle_seconds: float,
    seen_names: set[str], state_updates: dict[str, DownloadFileState], newly_added: list[ArtifactMetadata],
) -> tuple[int, float | None]:
    inflight = 0
    next_deadline: float | None = None
    mono_now, wall_now = time.monotonic(), time.time()
    for entry in entries:
        kind, st = _classify_regular_entry(entry)
        if kind == "ignore" or st is None:
            continue
        if kind == "temp":
            inflight += 1
            continue
        seen_names.add(entry.name)
        meta, st_upd, dl_ts, is_settling, purged = _reconcile_entry(
            catalog, profile_id=profile_id, entry=entry, st=st, dl_store_dir=dl_store_dir,
            snap=snap, settling_map=settling_map, settle_seconds=settle_seconds,
            mono_now=mono_now, wall_now=wall_now,
        )
        if purged:
            break
        inflight += int(is_settling)
        if dl_ts is not None and (next_deadline is None or dl_ts < next_deadline):
            next_deadline = dl_ts
        if st_upd is not None:
            state_updates[entry.name] = st_upd
        if meta is not None:
            newly_added.append(meta)
    return inflight, next_deadline


def reconcile_catalog_downloads(
    catalog: Any, profile_id: str, *, settle_seconds: float = 0.0,
) -> tuple[list[ArtifactMetadata], int]:
    """Incrementally reconcile `/exchange/downloads` for `profile_id` with zero reads on cached files."""
    with catalog._profile_reconcile_lock(profile_id):
        dl_dir = is_download_dir_safe(catalog.artifacts_root, profile_id)
        if dl_dir is None:
            _clear_missing_dir_state(catalog, profile_id)
            return [], 0
        scan_ok, entries = _scan_download_entries(dl_dir)
        if not scan_ok:
            return [], 0

        snap = _snapshot_reconcile_context(catalog, profile_id)
        newly_added: list[ArtifactMetadata] = []
        seen_names: set[str] = set()
        state_updates: dict[str, DownloadFileState] = {}
        settling_map = catalog._settling_candidates.setdefault(profile_id, {})
        dl_store_dir = catalog.artifacts_root / profile_id / "downloads"
        next_deadline: float | None = None
        try:
            inflight, next_deadline = _run_entries_loop(
                catalog, profile_id=profile_id, entries=entries, dl_store_dir=dl_store_dir,
                snap=snap, settling_map=settling_map, settle_seconds=settle_seconds,
                seen_names=seen_names, state_updates=state_updates, newly_added=newly_added,
            )
        finally:
            _finalize_reconcile_state(
                catalog, profile_id=profile_id, dl_dir=dl_dir, snap=snap, settling_map=settling_map,
                seen_names=seen_names, next_deadline=next_deadline,
                state_updates=state_updates, newly_added=newly_added,
            )
        return newly_added, inflight
