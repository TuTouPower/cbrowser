"""t118 AC-003 / AC-004: shared probe budget, bounded auto queue and
terminal pending observations across auto and job paths."""

from __future__ import annotations

import asyncio
import datetime
from pathlib import Path

import pytest
import pytest_asyncio

from cbrowser.adapters.database.repository import ProfileRepository
from cbrowser.domain.egress_observation import EgressObservation
from cbrowser.domain.proxy_endpoint import ProxyEndpoint
from cbrowser.services.egress_probe import EgressProbeResult
from cbrowser.services.profile_service import ProfileService


class _StubRunner:
    def __init__(
        self,
        *,
        delay: float = 0.0,
        gate: asyncio.Event | None = None,
    ) -> None:
        self._delay = delay
        self._gate = gate
        self.active = 0
        self.peak = 0

    async def probe(self, proxy_id, endpoint, credential_revision):
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            if self._gate is not None:
                await self._gate.wait()
            elif self._delay:
                await asyncio.sleep(self._delay)
            return EgressProbeResult(
                egress_ip="198.51.100.9",
                country_code="US",
                country_name="United States",
                city=None,
                latency_ms=5,
            )
        finally:
            self.active -= 1


@pytest_asyncio.fixture
async def repo(db_context):
    _engine, session_maker = db_context
    return ProfileRepository(session_maker)


def _endpoint(host: str) -> ProxyEndpoint:
    return ProxyEndpoint(scheme="http", host=host, port=8080, username="user")


async def _make_proxy(repo: ProfileRepository, name: str) -> object:
    return await repo.create_proxy(
        {
            "name": name,
            "scheme": "http",
            "host": f"{name}.example.com",
            "port": 8080,
            "username": "user",
            "password": "secret",
        }
    )


async def _queue_pending_probe(
    service: ProfileService, proxy, endpoint: ProxyEndpoint
) -> None:
    await service._record_pending_observation(proxy.id, endpoint)
    service._schedule_probe(proxy.id)


@pytest.mark.asyncio
async def test_auto_probes_share_the_configured_budget(repo, tmp_path: Path):
    """Creating/updating >limit proxies caps the auto-probe peak (AC-003)."""
    runner = _StubRunner(delay=0.02)
    service = ProfileService(
        repo,
        data_root=tmp_path / "data",
        egress_probe_runner=runner,
        probe_concurrency=2,
        probe_queue_limit=16,
    )
    proxies = [await _make_proxy(repo, f"auto-{i}") for i in range(6)]
    for proxy in proxies:
        endpoint = _endpoint(proxy.host)
        await _queue_pending_probe(service, proxy, endpoint)
    await service.await_pending_probes()
    await asyncio.sleep(0)

    assert 2 <= runner.peak <= 2, runner.peak
    for proxy in proxies:
        got = await repo.get_proxy(proxy.id)
        assert got is not None
        assert got.observation_status == "ok"
    assert service._auto_probe_admitted == 0


@pytest.mark.asyncio
async def test_mixed_auto_and_job_probes_never_exceed_budget(repo, tmp_path: Path):
    """Auto and job member probes draw from the same semaphore (AC-003)."""
    runner = _StubRunner(delay=0.02)
    service = ProfileService(
        repo,
        data_root=tmp_path / "data",
        egress_probe_runner=runner,
        probe_concurrency=2,
        probe_queue_limit=16,
    )
    job_proxies = [await _make_proxy(repo, f"job-{i}") for i in range(4)]
    auto_proxies = [await _make_proxy(repo, f"mix-{i}") for i in range(4)]
    for proxy in auto_proxies:
        await _queue_pending_probe(service, proxy, _endpoint(proxy.host))

    accepted = await service.request_probe_jobs([p.id for p in job_proxies])
    await service.await_probe_jobs()
    await service.await_pending_probes()
    await asyncio.sleep(0)

    assert runner.peak <= 2, runner.peak
    job = await repo.get_probe_job(accepted.job_id)
    assert job is not None
    assert job.processed == 4 and job.state == "done"
    for proxy in auto_proxies:
        got = await repo.get_proxy(proxy.id)
        assert got is not None
        assert got.observation_status == "ok"


@pytest.mark.asyncio
async def test_auto_probe_over_queue_limit_gets_terminal_failure(repo, tmp_path: Path):
    """Past the explicit queue bound the auto probe is not accepted; it is
    recorded as a terminal failed observation, not silently dropped."""
    gate = asyncio.Event()
    runner = _StubRunner(gate=gate)
    service = ProfileService(
        repo,
        data_root=tmp_path / "data",
        egress_probe_runner=runner,
        probe_concurrency=1,
        probe_queue_limit=1,
    )
    proxies = [await _make_proxy(repo, f"burst-{i}") for i in range(5)]
    for proxy in proxies:
        await _queue_pending_probe(service, proxy, _endpoint(proxy.host))
    await asyncio.sleep(0.05)
    gate.set()
    await service.await_pending_probes()
    await asyncio.sleep(0)

    statuses = {}
    for proxy in proxies:
        got = await repo.get_proxy(proxy.id)
        assert got is not None
        statuses[proxy.id] = (got.observation_status, got.observation_error_code)
    admitted = [status for status, _ in statuses.values() if status == "ok"]
    rejected = [
        code for status, code in statuses.values() if status == "failed"
    ]
    assert len(admitted) == 2, statuses
    assert rejected == ["probe_queue_overflow"] * 3, statuses
    assert service._auto_probe_admitted == 0


@pytest.mark.asyncio
async def test_late_old_endpoint_terminal_does_not_shadow_current_pending(
    repo, tmp_path: Path
):
    """A late old-endpoint terminal must not hide the current endpoint's pending
    observation from restart convergence (AC-004)."""
    proxy = await _make_proxy(repo, "endpoint-shadow")
    old_endpoint = _endpoint(proxy.host)
    await repo.record_egress_observation(
        proxy.id,
        EgressObservation(
            proxy_id=proxy.id,
            endpoint_fingerprint=old_endpoint.fingerprint,
            credential_revision=proxy.credential_revision,
            status="pending",
            observed_at=datetime.datetime.now(datetime.timezone.utc)
            - datetime.timedelta(seconds=5),
        ),
    )
    await repo.update_proxy(proxy.id, {"host": "new.example.com"}, False)
    current = await repo.get_proxy(proxy.id)
    assert current is not None
    current_endpoint = _endpoint(current.host)
    await repo.record_egress_observation(
        proxy.id,
        EgressObservation(
            proxy_id=proxy.id,
            endpoint_fingerprint=current_endpoint.fingerprint,
            credential_revision=current.credential_revision,
            status="pending",
            observed_at=datetime.datetime.now(datetime.timezone.utc),
        ),
    )
    await repo.record_egress_observation(
        proxy.id,
        EgressObservation(
            proxy_id=proxy.id,
            endpoint_fingerprint=old_endpoint.fingerprint,
            credential_revision=proxy.credential_revision,
            status="failed",
            error_code="old_endpoint_late",
            observed_at=datetime.datetime.now(datetime.timezone.utc)
            + datetime.timedelta(seconds=1),
        ),
    )

    converged = await repo.converge_orphaned_pending_observations()
    assert converged == 1
    got = await repo.get_proxy(proxy.id)
    assert got is not None
    assert got.observation_status == "failed"
    assert got.observation_error_code == "probe_interrupted"


@pytest.mark.asyncio
async def test_orphan_auto_pending_converges_after_restart_and_can_reprobe(
    repo, tmp_path: Path
):
    """An auto probe pending at process death becomes terminal on restart
    and a manual re-probe is allowed (AC-004)."""
    proxy = await _make_proxy(repo, "orphan")
    await repo.record_egress_observation(
        proxy.id,
        EgressObservation(
            proxy_id=proxy.id,
            endpoint_fingerprint=_endpoint(proxy.host).fingerprint,
            credential_revision=proxy.credential_revision,
            status="pending",
            observed_at=datetime.datetime.now(datetime.timezone.utc),
        ),
    )

    restarted = ProfileService(
        repo, data_root=tmp_path / "data", egress_probe_runner=_StubRunner()
    )
    await restarted.resume_pending_probe_jobs()

    got = await repo.get_proxy(proxy.id)
    assert got is not None
    assert got.observation_status == "failed"
    assert got.observation_error_code == "probe_interrupted"
    listed = await repo.list_proxies()
    assert listed[0].observation_status == "failed"

    reprobed = await restarted.probe_proxy_egress(proxy.id)
    assert reprobed is not None
    assert reprobed.observation_status == "ok"


@pytest.mark.asyncio
async def test_job_restart_converges_pending_observation(repo, tmp_path: Path):
    """A job member pending at process death is resumed and the observation
    read model leaves pending (AC-004)."""
    proxy = await _make_proxy(repo, "job-orphan")
    await repo.create_probe_job(job_id="j-orphan", proxy_ids=[proxy.id])
    await repo.record_egress_observation(
        proxy.id,
        EgressObservation(
            proxy_id=proxy.id,
            endpoint_fingerprint=_endpoint(proxy.host).fingerprint,
            credential_revision=proxy.credential_revision,
            status="pending",
            observed_at=datetime.datetime.now(datetime.timezone.utc),
        ),
    )

    restarted = ProfileService(
        repo, data_root=tmp_path / "data", egress_probe_runner=_StubRunner()
    )
    await restarted.resume_pending_probe_jobs()
    await restarted.await_probe_jobs()

    job = await repo.get_probe_job("j-orphan")
    assert job is not None and job.state == "done"
    got = await repo.get_proxy(proxy.id)
    assert got is not None
    assert got.observation_status == "ok"


@pytest.mark.asyncio
async def test_job_fault_converges_pending_observations(repo, tmp_path: Path):
    """A driver fault closes the job and appends a terminal observation."""
    proxy = await _make_proxy(repo, "job-fault")
    await repo.create_probe_job(job_id="j-fault", proxy_ids=[proxy.id])
    await repo.record_egress_observation(
        proxy.id,
        EgressObservation(
            proxy_id=proxy.id,
            endpoint_fingerprint=_endpoint(proxy.host).fingerprint,
            credential_revision=proxy.credential_revision,
            status="pending",
            observed_at=datetime.datetime.now(datetime.timezone.utc),
        ),
    )

    await repo.finalize_probe_job("j-fault", completed=0, failed=1)

    got = await repo.get_proxy(proxy.id)
    assert got is not None
    assert got.observation_status == "failed"
    assert got.observation_error_code == "driver_interrupted"


@pytest.mark.asyncio
async def test_late_old_endpoint_or_credential_result_does_not_override(
    repo, tmp_path: Path
):
    """History is append-only, but reads use the newest row of the *current*
    endpoint/credential identity (AC-004)."""
    proxy = await _make_proxy(repo, "late-result")
    endpoint = _endpoint(proxy.host)
    now = datetime.datetime.now(datetime.timezone.utc)
    await repo.record_egress_observation(
        proxy.id,
        EgressObservation(
            proxy_id=proxy.id,
            endpoint_fingerprint=endpoint.fingerprint,
            credential_revision=proxy.credential_revision,
            status="ok",
            egress_ip="203.0.113.7",
            country_code="JP",
            country_name="Japan",
            city="Tokyo",
            observed_at=now,
        ),
    )
    await repo.record_egress_observation(
        proxy.id,
        EgressObservation(
            proxy_id=proxy.id,
            endpoint_fingerprint="old-endpoint-fingerprint",
            credential_revision=proxy.credential_revision,
            status="ok",
            egress_ip="198.51.100.1",
            country_code="ZZ",
            country_name="Old",
            city="Old",
            observed_at=now + datetime.timedelta(minutes=1),
        ),
    )
    await repo.record_egress_observation(
        proxy.id,
        EgressObservation(
            proxy_id=proxy.id,
            endpoint_fingerprint=endpoint.fingerprint,
            credential_revision=proxy.credential_revision + 1,
            status="failed",
            error_code="old_credential",
            observed_at=now + datetime.timedelta(minutes=2),
        ),
    )

    got = await repo.get_proxy(proxy.id)
    assert got is not None
    assert got.observation_status == "ok"
    assert got.country_code == "JP"
    assert got.egress_ip == "203.0.113.7"

    listed = await repo.list_proxies()
    assert listed[0].observation_status == "ok"
    assert listed[0].country_code == "JP"
    jp_page = await repo.list_proxies_page(
        country_code="JP", page=1, page_size=50
    )
    assert [item.id for item in jp_page.items] == [proxy.id]
    zz_page = await repo.list_proxies_page(
        country_code="ZZ", page=1, page_size=50
    )
    assert zz_page.items == []


@pytest.mark.asyncio
async def test_terminal_observation_is_not_overridden_by_fallback(repo, tmp_path: Path):
    """A runtime fallback may only fail an actually pending newest row."""
    proxy = await _make_proxy(repo, "terminal-guard")
    endpoint = _endpoint(proxy.host)
    await repo.record_egress_observation(
        proxy.id,
        EgressObservation(
            proxy_id=proxy.id,
            endpoint_fingerprint=endpoint.fingerprint,
            credential_revision=proxy.credential_revision,
            status="ok",
            egress_ip="203.0.113.7",
            country_code="JP",
            observed_at=datetime.datetime.now(datetime.timezone.utc),
        ),
    )

    assert (
        await repo.fail_latest_pending_observation(
            proxy.id, error_code="probe_failed"
        )
        is False
    )
    got = await repo.get_proxy(proxy.id)
    assert got is not None
    assert got.observation_status == "ok"
