"""Event-driven download directory watcher and bounded-concurrency per-profile scheduler."""

from __future__ import annotations

import asyncio
import logging
import threading
import time
import weakref
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import watchfiles

from .download_sync import DEFAULT_DOWNLOAD_SETTLE_SEC
from .sandbox_zygote import ActiveActivitySignals
from .serializers import format_sse_frame

logger = logging.getLogger("cbrowser.next_core.download_scheduler")

MAX_CONCURRENT_PROFILE_SYNCS = 32


def _extract_watch_profile_id(watch_root: Path, raw_path: str) -> str | None:
    p = Path(raw_path)
    try:
        rel = p.relative_to(watch_root)
    except ValueError:
        try:
            rel = p.resolve().relative_to(watch_root)
        except ValueError:
            return None
    parts = rel.parts
    if len(parts) >= 3 and parts[1] == "exchange" and parts[2] == "downloads":
        return parts[0]
    return None


async def run_download_watch_loop(
    artifacts_root: Path,
    stop_event: asyncio.Event,
    queue_dirty: Callable[[str], None],
) -> None:
    """Watch `<artifacts_root>/*/exchange/downloads` and mark affected profiles dirty."""
    watch_root = artifacts_root.resolve()

    def _watch_filter(_change: watchfiles.Change, raw_path: str) -> bool:
        return _extract_watch_profile_id(watch_root, raw_path) is not None

    while not stop_event.is_set():
        try:
            async for changes in watchfiles.awatch(
                watch_root,
                watch_filter=_watch_filter,
                debounce=150,
                step=50,
                stop_event=stop_event,
                rust_timeout=500,
            ):
                for _change, raw_path in changes:
                    pid = _extract_watch_profile_id(watch_root, raw_path)
                    if pid is not None:
                        queue_dirty(pid)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("download watcher failed; falling back to compensating sync", exc_info=True)
            with suppress(TimeoutError):
                await asyncio.wait_for(stop_event.wait(), timeout=1.0)


def _collect_due_profiles(
    now_mono: float,
    last_compensate: float,
    compensate_interval: float,
    dirty_profiles: set[str],
    get_profile_ids: Callable[[], list[str]],
    get_settling_deadline: Callable[[], tuple[list[str], float | None]],
) -> tuple[set[str], float]:
    pids = set(dirty_profiles)
    dirty_profiles.clear()
    settling_pids, next_settling = get_settling_deadline()
    if next_settling is not None and now_mono >= next_settling:
        pids.update(settling_pids)
    if (now_mono - last_compensate) >= compensate_interval:
        pids.update(get_profile_ids())
        last_compensate = now_mono
    return pids, last_compensate


def _drain_completed_sync_tasks(
    done: set[asyncio.Task[Any]],
    in_flight: dict[str, asyncio.Task[None]],
    pending_rerun: set[str],
    dirty_profiles: set[str],
) -> None:
    task_to_pid = {t: pid for pid, t in in_flight.items()}
    for t in done:
        pid = task_to_pid.get(t)
        if pid is None:
            continue
        in_flight.pop(pid, None)
        if not t.cancelled():
            exc = t.exception()
            if exc is not None:
                logger.warning("download sync failed profile=%s", pid, exc_info=exc)
        if pid in pending_rerun:
            pending_rerun.discard(pid)
            dirty_profiles.add(pid)


async def _await_sync_iteration(
    stop_event: asyncio.Event,
    sync_wake: asyncio.Event,
    in_flight: dict[str, asyncio.Task[None]],
    pending_rerun: set[str],
    dirty_profiles: set[str],
    timeout: float,
) -> None:
    stop_wait = asyncio.create_task(stop_event.wait())
    wake_wait = asyncio.create_task(sync_wake.wait())
    wait_set: set[asyncio.Task[Any]] = {stop_wait, wake_wait, *in_flight.values()}
    try:
        done, _pending = await asyncio.wait(
            wait_set,
            timeout=timeout,
            return_when=asyncio.FIRST_COMPLETED,
        )
    finally:
        for helper in (stop_wait, wake_wait):
            if not helper.done():
                helper.cancel()
                with suppress(asyncio.CancelledError):
                    await helper
    _drain_completed_sync_tasks(done, in_flight, pending_rerun, dirty_profiles)


async def _cancel_in_flight_syncs(in_flight: dict[str, asyncio.Task[None]]) -> None:
    tasks = list(in_flight.values())
    in_flight.clear()
    for t in tasks:
        if not t.done():
            t.cancel()
    for t in tasks:
        try:
            await t
        except asyncio.CancelledError:
            pass
        except Exception:
            logger.warning("in-flight download sync failed during shutdown", exc_info=True)


def _next_sync_wait_sec(
    now_mono: float,
    last_compensate: float,
    compensate_interval: float,
    get_settling_deadline: Callable[[], tuple[list[str], float | None]],
) -> float:
    wait_sec = max(0.02, compensate_interval - (now_mono - last_compensate))
    _, next_settling = get_settling_deadline()
    if next_settling is not None:
        wait_sec = min(wait_sec, max(0.02, next_settling - now_mono))
    return wait_sec


async def run_download_sync_loop(
    *,
    stop_event: asyncio.Event,
    dirty_profiles: set[str],
    sync_wake: asyncio.Event,
    get_profile_ids: Callable[[], list[str]],
    get_settling_deadline: Callable[[], tuple[list[str], float | None]],
    sync_profile: Callable[[str, float], Awaitable[None]],
    supervisor_tick_sec: float,
    settle_seconds: float = DEFAULT_DOWNLOAD_SETTLE_SEC,
) -> None:
    """Coordinate concurrent per-profile watcher syncs, settling retries, and sweeps."""
    compensate_interval = min(1.0, max(0.05, supervisor_tick_sec))
    last_compensate = time.monotonic()
    in_flight: dict[str, asyncio.Task[None]] = {}
    pending_rerun: set[str] = set()
    sem = asyncio.Semaphore(MAX_CONCURRENT_PROFILE_SYNCS)

    async def _run_profile_sync(pid: str) -> None:
        async with sem:
            await sync_profile(pid, settle_seconds)

    try:
        while not stop_event.is_set():
            sync_wake.clear()
            now_mono = time.monotonic()
            due_pids, last_compensate = _collect_due_profiles(
                now_mono,
                last_compensate,
                compensate_interval,
                dirty_profiles,
                get_profile_ids,
                get_settling_deadline,
            )
            for pid in sorted(due_pids):
                if pid in in_flight:
                    pending_rerun.add(pid)
                elif not stop_event.is_set():
                    in_flight[pid] = asyncio.create_task(_run_profile_sync(pid))

            for pid in list(dirty_profiles):
                if pid in in_flight:
                    dirty_profiles.discard(pid)
                    pending_rerun.add(pid)
            if dirty_profiles:
                continue

            wait_sec = _next_sync_wait_sec(
                time.monotonic(),
                last_compensate,
                compensate_interval,
                get_settling_deadline,
            )
            await _await_sync_iteration(
                stop_event,
                sync_wake,
                in_flight,
                pending_rerun,
                dirty_profiles,
                wait_sec,
            )
    finally:
        await _cancel_in_flight_syncs(in_flight)


@dataclass
class DownloadSyncController:
    """ASGI wiring helper binding download sync locks, epoch ordering, and background tasks."""

    sync_profile: Callable[[str, float], Awaitable[None]]
    sync_all_startup: Callable[[], Awaitable[None]]
    start_background_tasks: Callable[[asyncio.Event], list[asyncio.Task[None]]]
    restore_quota_hook: Callable[[], None]


class _DownloadSyncCoordinator:
    """Loop-isolated download sync coordinator binding locks, epoch ordering, and SSE."""

    def __init__(
        self,
        *,
        store: Any,
        coordinator: Any,
        artifacts: Any,
        pending: Any,
        hub: Any,
        supervisor_tick_sec: float,
    ) -> None:
        self._store = store
        self._coordinator = coordinator
        self._artifacts = artifacts
        self._pending = pending
        self._hub = hub
        self._supervisor_tick_sec = supervisor_tick_sec
        self._art_sse_seq = 0
        self._seq_lock = threading.Lock()
        self._applied_seq: dict[str, int] = {}
        self._pending_epoch_seq: dict[str, int] = {}
        self._loop_locks: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, dict[str, asyncio.Lock]] = (
            weakref.WeakKeyDictionary()
        )
        self._prev_quota_cb = artifacts.on_quota_freed

    def _get_profile_loop_lock(self, pid: str) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        with self._seq_lock:
            loop_locks = self._loop_locks.setdefault(loop, {})
            return loop_locks.setdefault(pid, asyncio.Lock())

    def _apply_result(self, pid: str, epoch: int, scan: Any) -> None:
        with self._seq_lock:
            if epoch >= self._applied_seq.get(pid, 0):
                self._applied_seq[pid] = epoch
                if pid in self._coordinator.activities or pid in self._coordinator.active_sandboxes:
                    sig = self._coordinator.activities.setdefault(pid, ActiveActivitySignals())
                    sig.active_downloads = scan.active_count if pid in self._coordinator.active_sandboxes else 0
            if scan.changed:
                self._art_sse_seq += 1
                payload: dict[str, Any] = {
                    "event": "pending_downloads_changed",
                    "profile_id": pid,
                    "count": scan.pending_count,
                }
                if len(scan.added_ids) == 1 and not scan.removed_ids and not scan.claims_released:
                    payload["change"] = "added"
                    payload["download_id"] = scan.added_ids[0]
                elif len(scan.removed_ids) == 1 and not scan.added_ids and not scan.claims_released:
                    payload["change"] = "removed"
                    payload["download_id"] = scan.removed_ids[0]
                elif len(scan.claims_released) == 1 and not scan.added_ids and not scan.removed_ids:
                    payload["change"] = "released"
                    payload["download_id"] = scan.claims_released[0]
                self._hub._emit_sse(
                    format_sse_frame(
                        "pending_downloads_changed",
                        f"{self._hub.epoch}:pend:{pid}:{self._art_sse_seq}",
                        payload,
                    )
                )

    async def sync_profile(self, pid: str, settle_seconds: float = 0.0) -> None:
        if pid not in self._store.profiles:
            return
        async with self._get_profile_loop_lock(pid):
            epoch = self._next_pending_epoch(pid)
            scan = await asyncio.to_thread(
                self._pending.scan_profile,
                pid,
                settle_seconds=settle_seconds,
            )
            self._apply_result(pid, epoch, scan)

    def _next_pending_epoch(self, pid: str) -> int:
        with self._seq_lock:
            epoch = self._pending_epoch_seq.get(pid, 0) + 1
            self._pending_epoch_seq[pid] = epoch
            return epoch

    async def sync_all_startup(self) -> None:
        self._pending.purge_unknown_profiles(set(self._store.profiles))
        pids = list(self._store.profiles)
        if pids:
            await asyncio.gather(*(self.sync_profile(pid, 0.0) for pid in pids))

    def start_background_tasks(self, stop_event: asyncio.Event) -> list[asyncio.Task[None]]:
        loop = asyncio.get_running_loop()
        dirty_profiles: set[str] = set()
        sync_wake = asyncio.Event()

        def _queue_dirty(pid: str) -> None:
            if not stop_event.is_set() and pid in self._store.profiles:
                dirty_profiles.add(pid)
                sync_wake.set()

        def _on_quota_freed(pid: str) -> None:
            if stop_event.is_set() or loop.is_closed():
                return
            with suppress(RuntimeError):
                loop.call_soon_threadsafe(_queue_dirty, pid)

        self._artifacts.on_quota_freed = _on_quota_freed
        return [
            asyncio.create_task(run_download_watch_loop(self._artifacts.artifacts_root, stop_event, _queue_dirty)),
            asyncio.create_task(
                run_download_sync_loop(
                    stop_event=stop_event,
                    dirty_profiles=dirty_profiles,
                    sync_wake=sync_wake,
                    get_profile_ids=lambda: list(self._store.profiles.keys()),
                    get_settling_deadline=self._pending.next_settling_deadline,
                    sync_profile=self.sync_profile,
                    supervisor_tick_sec=self._supervisor_tick_sec,
                    settle_seconds=DEFAULT_DOWNLOAD_SETTLE_SEC,
                )
            ),
        ]

    def restore_quota_hook(self) -> None:
        self._artifacts.on_quota_freed = self._prev_quota_cb


def create_download_sync_controller(
    *,
    store: Any,
    coordinator: Any,
    artifacts: Any,
    pending: Any,
    hub: Any,
    supervisor_tick_sec: float,
) -> DownloadSyncController:
    """Create loop-isolated download sync hooks and SSE notifier for an ASGI app instance."""
    coord = _DownloadSyncCoordinator(
        store=store,
        coordinator=coordinator,
        artifacts=artifacts,
        pending=pending,
        hub=hub,
        supervisor_tick_sec=supervisor_tick_sec,
    )
    return DownloadSyncController(
        sync_profile=coord.sync_profile,
        sync_all_startup=coord.sync_all_startup,
        start_background_tasks=coord.start_background_tasks,
        restore_quota_hook=coord.restore_quota_hook,
    )
