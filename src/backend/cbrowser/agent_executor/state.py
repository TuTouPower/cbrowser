"""Persistent executor session state (t030).

One CLI invocation is one process, but one agent session spans many
invocations: an agent snapshots in one call and acts on a ref in the next.
Refs and page ownership therefore persist in a JSON state file keyed by
(profile, runtime-instance).  The file holds no tokens, cookies or
credentials -- only ref mappings and ledger metadata -- and is written
atomically with 0600 permissions.  Missing, corrupt or wrong-version state
resets to empty rather than failing the call; live validation (runtime,
target, frame, loader, signature) still rejects every stale ref.
"""

from __future__ import annotations

import fcntl
import json
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from cbrowser.shared.atomic_write import atomic_write_text

from .ledger import PageRecord
from .refs import RefEntry

STATE_VERSION = 1


def _safe(value: str) -> str:
    return "".join(c if c.isalnum() or c in "._-" else "_" for c in value)


def default_state_path(profile_id: str, runtime_instance_id: str) -> Path:
    """Default state file under the user's cache directory."""
    cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return (
        cache
        / "cbrowser"
        / "agent-executor"
        / f"{_safe(profile_id)}_{_safe(runtime_instance_id)}.json"
    )


def load_state(path: Path) -> dict:
    """Load a state file; missing/corrupt/wrong-version state is empty.

    The payload carries the (profile, runtime) binding it was written
    for; callers must check that binding against the live invocation
    before trusting snapshots/ledger (see :func:`bound_state`).
    """
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"snapshots": {}, "ledger": {}}
    if not isinstance(data, dict) or data.get("version") != STATE_VERSION:
        return {"snapshots": {}, "ledger": {}}
    snapshots = data.get("snapshots", {})
    ledger = data.get("ledger", {})
    if not isinstance(snapshots, dict) or not isinstance(ledger, dict):
        return {"snapshots": {}, "ledger": {}}
    out_state: dict = {
        "profile": data.get("profile"),
        "runtime_instance_id": data.get("runtime_instance_id"),
        "snapshots": snapshots,
        "ledger": ledger,
    }
    active_tid = data.get("active_target_id")
    if isinstance(active_tid, str) and active_tid:
        out_state["active_target_id"] = active_tid
    return out_state


def bound_state(
    state: dict, *, profile_id: str, runtime_instance_id: str
) -> tuple[dict, dict]:
    """Return (snapshots, ledger) only when the state binding matches.

    A state file written for another profile/runtime -- or an old file
    with no binding at all -- yields empty state.  Trusting it would let
    a copied state file smuggle another runtime's refs and cleanable
    page grants into this invocation.
    """
    if (
        state.get("profile") != profile_id
        or state.get("runtime_instance_id") != runtime_instance_id
    ):
        return {}, {}
    return state.get("snapshots", {}), state.get("ledger", {})


def bound_active_target(
    state: dict, *, profile_id: str, runtime_instance_id: str
) -> str | None:
    """Return persisted active_target_id only when state binding matches."""
    if (
        state.get("profile") != profile_id
        or state.get("runtime_instance_id") != runtime_instance_id
    ):
        return None
    val = state.get("active_target_id")
    return val if isinstance(val, str) and val else None


def save_state(
    path: Path,
    snapshots: dict[str, dict[str, dict]],
    ledger: dict[str, dict],
    *,
    profile_id: str,
    runtime_instance_id: str,
    active_target_id: str | None = None,
) -> None:
    """Atomically write state (tmp file + rename) with 0600 permissions."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict = {
        "version": STATE_VERSION,
        "profile": profile_id,
        "runtime_instance_id": runtime_instance_id,
        "snapshots": snapshots,
        "ledger": ledger,
    }
    if active_target_id:
        payload["active_target_id"] = active_target_id
    atomic_write_text(path, json.dumps(payload), mode=0o600)


@contextmanager
def _state_file_lock(path: Path) -> Iterator[None]:
    lock_path = Path(f"{path}.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def _merge_ledger_entry(prev_entry: object, incoming: dict) -> dict:
    """Merge a target ledger record without downgrading existing agent ownership."""
    if isinstance(prev_entry, dict) and prev_entry.get("origin") == "agent" and incoming.get("origin") != "agent":
        return {
            **prev_entry,
            "manageable": bool(prev_entry.get("manageable")) or bool(incoming.get("manageable")),
        }
    return dict(incoming)


def _apply_target_updates(
    merged_snaps: dict[str, dict[str, dict]],
    merged_ledger: dict[str, dict],
    snapshots: dict[str, dict[str, dict]],
    ledger: dict[str, dict],
    touched_target_ids: set[str] | None,
) -> None:
    targets = touched_target_ids if touched_target_ids is not None else (set(snapshots) | set(ledger))
    for tid in targets:
        if tid in snapshots:
            merged_snaps[tid] = snapshots[tid]
        if tid in ledger:
            merged_ledger[tid] = _merge_ledger_entry(merged_ledger.get(tid), ledger[tid])


def _prune_dead_targets(
    merged_snaps: dict[str, dict[str, dict]],
    merged_ledger: dict[str, dict],
    live_target_ids: set[str] | None,
    closed_target_ids: set[str] | None,
) -> None:
    dead = set(closed_target_ids or ())
    if live_target_ids is not None:
        dead |= {tid for tid in merged_snaps if tid not in live_target_ids}
        dead |= {tid for tid in merged_ledger if tid not in live_target_ids}
    for tid in dead:
        merged_snaps.pop(tid, None)
        merged_ledger.pop(tid, None)


def _resolve_next_active(
    prev_active: str | None,
    active_target_id: str | None,
    update_active_target: bool,
    live_target_ids: set[str] | None,
    closed_target_ids: set[str] | None,
) -> str | None:
    next_active = active_target_id if update_active_target else (prev_active or active_target_id)
    if next_active and closed_target_ids and next_active in closed_target_ids:
        next_active = None
    if next_active and live_target_ids is not None and next_active not in live_target_ids:
        if (
            active_target_id
            and active_target_id in live_target_ids
            and not (closed_target_ids and active_target_id in closed_target_ids)
        ):
            return active_target_id
        return None
    return next_active


def merge_save_state(
    path: Path,
    snapshots: dict[str, dict[str, dict]],
    ledger: dict[str, dict],
    *,
    profile_id: str,
    runtime_instance_id: str,
    active_target_id: str | None = None,
    update_active_target: bool = True,
    touched_target_ids: set[str] | None = None,
    live_target_ids: set[str] | None = None,
    closed_target_ids: set[str] | None = None,
) -> None:
    """Merge per-target state under a brief file lock so concurrent workers don't clobber sibling tabs."""
    path = Path(path)
    with _state_file_lock(path):
        existing = load_state(path)
        prev_snaps, prev_ledger = bound_state(
            existing,
            profile_id=profile_id,
            runtime_instance_id=runtime_instance_id,
        )
        merged_snaps: dict[str, dict[str, dict]] = dict(prev_snaps)
        merged_ledger: dict[str, dict] = dict(prev_ledger)

        _apply_target_updates(merged_snaps, merged_ledger, snapshots, ledger, touched_target_ids)
        _prune_dead_targets(merged_snaps, merged_ledger, live_target_ids, closed_target_ids)

        prev_active = bound_active_target(
            existing,
            profile_id=profile_id,
            runtime_instance_id=runtime_instance_id,
        )
        next_active = _resolve_next_active(
            prev_active,
            active_target_id,
            update_active_target,
            live_target_ids,
            closed_target_ids,
        )

        save_state(
            path,
            merged_snaps,
            merged_ledger,
            profile_id=profile_id,
            runtime_instance_id=runtime_instance_id,
            active_target_id=next_active,
        )


def decode_snapshots(raw: dict) -> dict[str, dict[str, RefEntry]]:
    """Decode persisted snapshots, skipping malformed entries."""
    out: dict[str, dict[str, RefEntry]] = {}
    for target_id, refs in raw.items():
        if not isinstance(refs, dict):
            continue
        entries: dict[str, RefEntry] = {}
        for ref, data in refs.items():
            try:
                entry = RefEntry.from_dict(data)
            except (KeyError, TypeError, ValueError):
                continue
            entries[ref] = entry
        if entries:
            out[str(target_id)] = entries
    return out


def decode_ledger(raw: dict) -> dict[str, PageRecord]:
    """Decode persisted ledger records, skipping malformed entries."""
    out: dict[str, PageRecord] = {}
    for target_id, data in raw.items():
        if not isinstance(data, dict):
            continue
        try:
            origin = str(data["origin"])
            if origin not in ("agent", "user", "unknown"):
                continue
            out[str(target_id)] = PageRecord(
                target_id=str(target_id),
                origin=origin,
                manageable=bool(data["manageable"]),
                cleanable=bool(data["cleanable"]),
                opener_id=data.get("opener_id"),
            )
        except (KeyError, TypeError, ValueError):
            continue
    return out
