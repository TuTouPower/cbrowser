"""Unified persistent intent & batch engine with per-profile single-flight coalescing.

Replaces the 4 fragmented async engines (proxy probe jobs, batch start/stop/move,
staged profile deletion, and client-chained apply-config-and-restart) while
fixing Loopholes #08 (client-interrupted two-step restart) and #10 (rapid-click
state thrashing).
"""

from __future__ import annotations

import asyncio
import enum
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from typing import Any

from .storage_cow import utc_now_iso


class IntentAction(str, enum.Enum):
    PROXY_PROBE = "proxy_probe"
    START = "start"
    STOP = "stop"
    APPLY_CONFIG_AND_RESTART = "apply_config_and_restart"
    MOVE_TO_GROUP = "move_to_group"
    DELETE_PROFILE = "delete_profile"


class IntentState(str, enum.Enum):
    RUNNING = "running"
    DONE = "done"


class MemberState(str, enum.Enum):
    PENDING = "pending"
    SUPERSEDED = "superseded"
    OK = "ok"
    FAILED = "failed"


@dataclass(frozen=True)
class IntentMember:
    target_id: str
    state: MemberState = MemberState.PENDING
    error_code: str | None = None
    updated_at: str = field(default_factory=utc_now_iso)


@dataclass(frozen=True)
class IntentJob:
    job_id: str
    idempotency_key: str
    action: IntentAction
    state: IntentState
    total: int
    completed: int
    failed: int
    superseded: int
    params: dict[str, Any]
    members: tuple[IntentMember, ...]
    created_at: str
    updated_at: str

    @property
    def processed(self) -> int:
        return self.completed + self.failed + self.superseded


ExecutorFn = Callable[[IntentAction, str, dict[str, Any]], Awaitable[None]]


class IntentEngine:
    """Single authoritative async intent scheduler with coalescing and concurrency caps."""

    def __init__(
        self,
        executor: ExecutorFn,
        *,
        concurrency: int = 8,
        on_progress: Callable[[IntentJob], None] | None = None,
    ) -> None:
        if concurrency < 1:
            raise ValueError("concurrency must be >= 1")
        self._executor = executor
        self._concurrency = concurrency
        self._semaphore: asyncio.Semaphore | None = None
        self._on_progress = on_progress
        self._jobs: dict[str, IntentJob] = {}
        self._by_idempotency: dict[str, str] = {}
        self._target_locks: dict[str, asyncio.Lock] = {}
        self._pending_slot: dict[str, tuple[str, IntentAction]] = {}
        self._tasks: set[asyncio.Task[None]] = set()

    def get_job(self, job_id: str) -> IntentJob:
        return self._jobs[job_id]

    def list_incomplete_jobs(self) -> list[IntentJob]:
        return [j for j in self._jobs.values() if j.state == IntentState.RUNNING]

    def submit(
        self,
        *,
        action: IntentAction,
        target_ids: list[str],
        idempotency_key: str | None = None,
        params: dict[str, Any] | None = None,
    ) -> IntentJob:
        idem = idempotency_key or f"idem_{uuid.uuid4().hex[:16]}"
        if idem in self._by_idempotency:
            return self._jobs[self._by_idempotency[idem]]

        frozen_ids = list(dict.fromkeys(target_ids))
        now = utc_now_iso()
        job_id = f"job_{uuid.uuid4().hex[:12]}"

        if not frozen_ids:
            empty_job = IntentJob(
                job_id=job_id,
                idempotency_key=idem,
                action=action,
                state=IntentState.DONE,
                total=0,
                completed=0,
                failed=0,
                superseded=0,
                params=params or {},
                members=(),
                created_at=now,
                updated_at=now,
            )
            self._jobs[job_id] = empty_job
            self._by_idempotency[idem] = job_id
            return empty_job

        if action in {
            IntentAction.START,
            IntentAction.STOP,
            IntentAction.APPLY_CONFIG_AND_RESTART,
            IntentAction.DELETE_PROFILE,
        }:
            for tid in frozen_ids:
                prior = self._pending_slot.get(tid)
                if prior is not None:
                    prior_job_id, _prior_act = prior
                    self._mark_member_terminal(prior_job_id, tid, MemberState.SUPERSEDED, None)
                self._pending_slot[tid] = (job_id, action)

        members = tuple(IntentMember(target_id=tid, updated_at=now) for tid in frozen_ids)
        job = IntentJob(
            job_id=job_id,
            idempotency_key=idem,
            action=action,
            state=IntentState.RUNNING,
            total=len(members),
            completed=0,
            failed=0,
            superseded=0,
            params=params or {},
            members=members,
            created_at=now,
            updated_at=now,
        )
        self._jobs[job_id] = job
        self._by_idempotency[idem] = job_id

        task = asyncio.create_task(self._drive_job(job_id))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return job

    async def wait_all(self) -> None:
        while self._tasks:
            await asyncio.gather(*tuple(self._tasks))

    async def _drive_job(self, job_id: str) -> None:
        job = self._jobs[job_id]
        await asyncio.gather(*(self._drive_member(job_id, m.target_id) for m in job.members))

    async def _drive_member(self, job_id: str, target_id: str) -> None:
        if self._semaphore is None:
            self._semaphore = asyncio.Semaphore(self._concurrency)
        async with self._semaphore:
            lock = self._target_locks.setdefault(target_id, asyncio.Lock())
            async with lock:
                current_job = self._jobs[job_id]
                member = next(m for m in current_job.members if m.target_id == target_id)
                if member.state != MemberState.PENDING:
                    return
                if self._pending_slot.get(target_id) == (job_id, current_job.action):
                    self._pending_slot.pop(target_id, None)

                try:
                    await self._executor(current_job.action, target_id, current_job.params)
                except Exception as exc:  # noqa: BLE001
                    code = str(exc) or type(exc).__name__
                    self._mark_member_terminal(job_id, target_id, MemberState.FAILED, code)
                else:
                    self._mark_member_terminal(job_id, target_id, MemberState.OK, None)

    def _mark_member_terminal(
        self,
        job_id: str,
        target_id: str,
        new_state: MemberState,
        error_code: str | None,
    ) -> None:
        job = self._jobs[job_id]
        updated_members: list[IntentMember] = []
        changed = False
        now = utc_now_iso()
        for m in job.members:
            if m.target_id == target_id and m.state == MemberState.PENDING:
                updated_members.append(replace(m, state=new_state, error_code=error_code, updated_at=now))
                changed = True
            else:
                updated_members.append(m)
        if not changed:
            return

        completed = sum(1 for m in updated_members if m.state == MemberState.OK)
        failed = sum(1 for m in updated_members if m.state == MemberState.FAILED)
        superseded = sum(1 for m in updated_members if m.state == MemberState.SUPERSEDED)
        done = (completed + failed + superseded) == job.total
        next_job = replace(
            job,
            state=IntentState.DONE if done else IntentState.RUNNING,
            completed=completed,
            failed=failed,
            superseded=superseded,
            members=tuple(updated_members),
            updated_at=now,
        )
        self._jobs[job_id] = next_job
        if self._on_progress is not None:
            self._on_progress(next_job)
