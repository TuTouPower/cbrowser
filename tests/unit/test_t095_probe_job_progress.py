"""t095: 进度=已处理数、受配额并发、统一状态管道与观测表职责。"""

from __future__ import annotations

import asyncio
import datetime
from pathlib import Path

import pytest
import pytest_asyncio

from cbrowser.adapters.database.repository import ProfileRepository
from cbrowser.domain.egress_observation import EgressObservation
from cbrowser.services.profile_service import ProfileService


class _StubProbe:
    """可注入的成员探测桩：记录并发峰值，按配置成功/失败。"""

    def __init__(self, *, delay: float = 0.0, fail: bool = False) -> None:
        self.delay = delay
        self.fail = fail
        self.active = 0
        self.peak = 0

    async def __call__(self, job_id: str, proxy_id: str) -> tuple[str, str | None]:
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
            return ("failed", "probe_unreachable") if self.fail else ("ok", None)
        finally:
            self.active -= 1


class _GatedProbe:
    """受控阻塞探针：成员进入后停在门控上，由测试按波次释放。

    进入次数和峰值并发是真实调度结果，不是耗时推断：串行驱动永远
    凑不齐同一波次的多名成员，无信号量的驱动会突破峰值。
    """

    def __init__(self) -> None:
        self._entered: asyncio.Queue[str] = asyncio.Queue()
        self._gate = asyncio.Event()
        self.active = 0
        self.peak = 0
        self.entered = 0

    async def __call__(self, job_id: str, proxy_id: str) -> tuple[str, str | None]:
        self.entered += 1
        self.active += 1
        self.peak = max(self.peak, self.active)
        self._entered.put_nowait(proxy_id)
        gate = self._gate
        try:
            await gate.wait()
            return ("ok", None)
        finally:
            self.active -= 1

    async def wait_entered(self, total: int) -> None:
        """等待累计进入次数达到 total；超时只用于避免死等，不用于性能判断。"""
        while total > 0:
            await asyncio.wait_for(self._entered.get(), timeout=5.0)
            total -= 1

    def release_wave(self) -> None:
        previous = self._gate
        self._gate = asyncio.Event()
        previous.set()


async def _settle_probe(probe: _GatedProbe, expected: int) -> None:
    """让所有可运行的驱动任务推进到各自的阻塞点，再断言进入数。"""
    for _ in range(20):
        await asyncio.sleep(0)
    assert probe.entered == expected, (probe.entered, expected)


@pytest_asyncio.fixture
async def repo(db_context):
    return ProfileRepository(db_context[1])


def _service(
    repo: ProfileRepository,
    tmp_path: Path,
    *,
    concurrency: int | None = None,
    on_progress=None,
) -> ProfileService:
    service = ProfileService(
        repo,
        data_root=tmp_path / "data",
        probe_concurrency=concurrency,
    )
    if on_progress is not None:
        service.set_probe_job_progress(on_progress)
    return service


@pytest.mark.asyncio
async def test_all_failed_members_advance_progress_to_total(repo, tmp_path):
    """全部失败时进度从 0 推进到 N，不再长期停在 0/N（AC-001）。"""
    snapshots: list[tuple[int, int, int]] = []

    async def capture(job_id: str) -> None:
        job = await repo.get_probe_job(job_id)
        snapshots.append((job.processed, job.completed, job.failed))

    probe = _StubProbe(fail=True)
    service = _service(repo, tmp_path, on_progress=capture)
    service._probe_one_member = probe  # type: ignore[assignment]

    accepted = await service.request_probe_jobs([f"p{i}" for i in range(4)])
    await service.await_probe_jobs()

    job = await repo.get_probe_job(accepted.job_id)
    assert job.completed == 0 and job.failed == 4
    assert job.processed == 4
    assert snapshots[-1][0] == 4
    assert all(processed >= 1 for processed, _, _ in snapshots), snapshots
    assert all(failed >= completed for _, completed, failed in snapshots)


@pytest.mark.asyncio
async def test_progress_is_read_model_authority_without_observations(repo, tmp_path):
    """进度只取作业读模型；观测表无行也不影响进度（AC-004）。"""
    await repo.create_probe_job(job_id="j-no-obs", proxy_ids=["p1", "p2"])
    await repo.update_probe_job_member(
        job_id="j-no-obs", proxy_id="p1", state="ok", error_code=None,
        observation_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        completed=1, failed=0, done=False,
    )
    await repo.update_probe_job_member(
        job_id="j-no-obs", proxy_id="p2", state="failed", error_code="x",
        observation_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        completed=1, failed=1, done=True,
    )
    job = await repo.get_probe_job("j-no-obs")
    assert job.processed == 2
    assert job.completed == 1 and job.failed == 1
    assert await repo.get_egress_observations("p1") == []
    assert await repo.get_egress_observations("p2") == []


@pytest.mark.asyncio
async def test_observation_history_kept_without_expiry(repo, tmp_path):
    """观测表只存单次结果：多行历史永久保留，无 TTL 字段（t105 AC-004）。"""
    created = await repo.create_proxy({
        "name": "obs-proxy",
        "scheme": "http",
        "host": "proxy.example",
        "port": 8080,
        "credential_revision": 1,
    })
    proxy_id = created.id
    now = datetime.datetime.now(datetime.timezone.utc)
    for i in range(3):
        await repo.record_egress_observation(
            proxy_id,
            EgressObservation(
                proxy_id=proxy_id,
                endpoint_fingerprint="fp",
                credential_revision=1,
                status="ok",
                observed_at=now + datetime.timedelta(seconds=i),
            ),
        )
    history = await repo.get_egress_observations(proxy_id)
    assert len(history) == 3
    assert all(item.observed_at is not None for item in history)


# NOTE (t118 AC-006, p180): the wall-clock test
# ``test_members_run_within_concurrency_and_faster_than_serial`` is retired
# wholesale. Its ``elapsed < delay * total * 0.6`` assertion counted DB
# transaction and SQLite write time into the "concurrency benefit" and
# flaked under the 4-worker gate (elapsed=0.587s vs a 0.324s threshold on
# an otherwise passing run). The replacement below proves the same t095
# AC-003 claim — limit-bounded parallel progress plus queueing beyond the
# limit — from controlled block/release events: a serial driver can never
# admit the second member of a wave, and a driver without the semaphore
# would exceed the peak. No assertion reads elapsed time.
@pytest.mark.asyncio
async def test_members_run_concurrently_and_queue_beyond_limit(repo, tmp_path):
    """受配额并发：上限内成员同时推进，超限成员排队，不靠耗时阈值（AC-003）。"""
    total = 9
    limit = 3
    probe = _GatedProbe()
    service = _service(repo, tmp_path, concurrency=limit)
    service._probe_one_member = probe  # type: ignore[assignment]

    accepted = await service.request_probe_jobs([f"p{i}" for i in range(total)])

    # 第一波：恰好 limit 名成员进入并阻塞；其余成员必须停在配额之外。
    await probe.wait_entered(limit)
    await _settle_probe(probe, limit)
    assert probe.active == limit
    assert probe.peak == limit

    # 释放第一波后，第二波才被允许进入，峰值仍不超过上限。
    probe.release_wave()
    await probe.wait_entered(limit)
    await _settle_probe(probe, limit * 2)
    assert probe.active == limit
    assert probe.peak == limit

    # 第三波收尾：所有已受理成员最终收敛，没有任务被丢弃。
    probe.release_wave()
    await probe.wait_entered(limit)
    await _settle_probe(probe, total)
    assert probe.peak == limit
    probe.release_wave()
    await service.await_probe_jobs()

    job = await repo.get_probe_job(accepted.job_id)
    assert job.processed == total and job.failed == 0 and job.state == "done"


@pytest.mark.asyncio
async def test_members_queue_when_over_concurrency_limit(repo, tmp_path):
    """超配额成员排队而非丢弃：上限内峰值受限且全部收敛（AC-003）。"""
    probe = _StubProbe(delay=0.01)
    service = _service(repo, tmp_path, concurrency=2)
    service._probe_one_member = probe  # type: ignore[assignment]

    accepted = await service.request_probe_jobs([f"p{i}" for i in range(6)])
    await service.await_probe_jobs()

    assert probe.peak <= 2
    job = await repo.get_probe_job(accepted.job_id)
    assert job.processed == 6 and job.failed == 0 and job.state == "done"


@pytest.mark.asyncio
async def test_parallel_jobs_keep_member_results_isolated(repo, tmp_path):
    """多作业并发时成员结果不串线；替代 t094「驱动串行」的旧断言（AC-003）。"""

    async def probe(job_id: str, proxy_id: str) -> tuple[str, str | None]:
        await asyncio.sleep(0.01)
        return ("ok", None) if proxy_id.startswith("a") else ("failed", "wrong")

    service = _service(repo, tmp_path, concurrency=4)
    service._probe_one_member = probe  # type: ignore[assignment]
    a = await service.request_probe_jobs(["a1", "a2"])
    b = await service.request_probe_jobs(["b1", "b2"])
    await service.await_probe_jobs()

    ja = await repo.get_probe_job(a.job_id)
    jb = await repo.get_probe_job(b.job_id)
    assert all(m.state == "ok" for m in ja.members)
    assert all(m.state == "failed" for m in jb.members)
    assert ja.processed == 2 and jb.processed == 2


@pytest.mark.asyncio
async def test_slow_member_does_not_block_other_members(repo, tmp_path):
    """单成员超时彼此独立：慢成员不阻塞其他成员完成（AC-003）。"""

    async def probe(job_id: str, proxy_id: str) -> tuple[str, str | None]:
        if proxy_id == "slow":
            await asyncio.sleep(0.3)
            return "failed", "timeout"
        await asyncio.sleep(0.01)
        return "ok", None

    service = _service(repo, tmp_path, concurrency=4)
    service._probe_one_member = probe  # type: ignore[assignment]
    accepted = await service.request_probe_jobs(["slow", "fast1", "fast2", "fast3"])
    await service.await_probe_jobs()

    job = await repo.get_probe_job(accepted.job_id)
    states = {m.proxy_id: m.state for m in job.members}
    assert states["slow"] == "failed"
    assert states["fast1"] == states["fast2"] == states["fast3"] == "ok"
    assert job.processed == 4
