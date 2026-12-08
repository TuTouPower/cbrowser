"""t0177 Round-2 regressions: fence TOCTOU, rollback residue, crash idempotency, disk preflight."""

from __future__ import annotations

import asyncio
from pathlib import Path

from cbrowser.next_core import ImportJobRequest
from cbrowser.next_core.chrome_import_bundle import request_fingerprint, sha256_file
from cbrowser.next_core.state_store import ImportIdempotencyRecord

from tests.unit.t0177_helpers import (
    FakeInjector,
    StubBackend,
    bundle,
    dir_fingerprint,
    make_env,
    recording_injector,
)


def test_start_landing_between_check_and_swap_aborts_import(tmp_path: Path) -> None:
    """A start that wins the lifecycle lock must make the import re-check and abort."""

    async def _run() -> None:
        spawn_started = asyncio.Event()
        release = asyncio.Event()

        class BlockingBackend(StubBackend):
            async def spawn(self, prof, spec, *, proxy_url=None):
                spawn_started.set()
                await release.wait()
                return await super().spawn(prof, spec, proxy_url=proxy_url)

        store, snapshots, _vault, font_rec, coordinator, engine = make_env(
            tmp_path, backend=BlockingBackend()
        )
        try:
            profile = store.create_profile(
                name="Race", fingerprint_platform="macos", font_set_id=font_rec.asset_id
            )
            target_dir = snapshots.profile_dir(profile.profile_id)
            (target_dir / "Default").mkdir(parents=True)
            (target_dir / "Default" / "sentinel.txt").write_text("keep", encoding="utf-8")
            before = dir_fingerprint(target_dir)

            start_task = asyncio.create_task(coordinator.start_profile(profile.profile_id))
            await asyncio.wait_for(spawn_started.wait(), timeout=2)

            import_task = asyncio.create_task(
                engine.create_job(
                    ImportJobRequest.from_body(
                        {"target": "existing", "profile_id": profile.profile_id}
                    ),
                    bundle(tmp_path, [{"type": "bookmarks", "data": {"url": "https://race.test"}}]),
                )
            )
            # Let the import pass the lock-free pre-check and block on the lock.
            await asyncio.sleep(0.05)
            release.set()
            await asyncio.wait_for(start_task, timeout=2)
            job = await asyncio.wait_for(import_task, timeout=3)

            assert job.status == "failed", job.to_dict()
            assert job.error == "target_not_stopped"
            assert store.profiles[profile.profile_id].runtime.observed_state == "running"
            # No swap may have touched the running profile's data directory.
            assert before == dir_fingerprint(target_dir)
        finally:
            store.close()

    asyncio.run(_run())


def test_failed_import_without_prior_dir_leaves_no_residue(tmp_path: Path) -> None:
    async def _run() -> None:
        store, snapshots, _vault, font_rec, _coord, engine = make_env(tmp_path)
        try:
            profile = store.create_profile(
                name="NoPrior", fingerprint_platform="macos", font_set_id=font_rec.asset_id
            )
            target_dir = snapshots.profile_dir(profile.profile_id)
            assert not target_dir.exists()

            engine.injector = FakeInjector()
            engine.injector.fail_with = RuntimeError("boom")
            job = await engine.create_job(
                ImportJobRequest.from_body(
                    {"target": "existing", "profile_id": profile.profile_id}
                ),
                bundle(
                    tmp_path,
                    [
                        {"type": "bookmarks", "data": {"url": "https://x.test"}},
                        {"type": "local_storage", "data": {"origin": "https://x.test", "key": "k", "value": "v"}},
                    ],
                ),
            )
            assert job.status == "failed"
            assert not target_dir.exists()
        finally:
            store.close()

    asyncio.run(_run())


def test_crashed_running_idempotency_record_returns_job_interrupted(tmp_path: Path) -> None:
    async def _run() -> None:
        store, _snap, _vault, _font, _coord, engine = make_env(tmp_path)
        try:
            request = ImportJobRequest.from_body(
                {"target": "new", "direct_egress_confirmed": True, "idempotency_key": "crashed-key"}
            )
            path = bundle(tmp_path, [{"type": "bookmarks", "data": {"url": "https://a.test"}}])
            fingerprint = request_fingerprint(request, sha256_file(path))
            store.upsert_import_idempotency(
                ImportIdempotencyRecord(
                    key="crashed-key",
                    job_id="imp_dead",
                    target_mode="new",
                    profile_id=None,
                    fingerprint=fingerprint,
                    status="running",
                    result_json="",
                    writer_epoch="dead-process",
                )
            )
            job = await engine.create_job(request, path)
            assert job.job_id == "imp_dead"
            assert job.status == "failed"
            assert job.error == "job_interrupted"
            record = store.get_import_idempotency("crashed-key")
            assert record is not None and record.status == "failed" and record.result_json

            # A second retry must keep returning the terminal result, not resurrect.
            replay = await engine.create_job(request, path)
            assert replay.status == "failed" and replay.error == "job_interrupted"
        finally:
            store.close()

    asyncio.run(_run())


def test_disk_headroom_preflight_fails_before_staging(tmp_path: Path) -> None:
    async def _run() -> None:
        store, snapshots, _vault, font_rec, _coord, engine = make_env(tmp_path)
        try:
            profile = store.create_profile(
                name="Disk", fingerprint_platform="macos", font_set_id=font_rec.asset_id
            )
            target_dir = snapshots.profile_dir(profile.profile_id)
            (target_dir / "Default").mkdir(parents=True)
            sentinel = target_dir / "Default" / "sentinel.txt"
            sentinel.write_text("keep", encoding="utf-8")
            # Sparse file: reports a huge logical size without consuming disk, so
            # only the staging preflight (not the restore-point preflight) trips.
            sparse = target_dir / "Default" / "sparse.bin"
            with sparse.open("wb") as fp:
                fp.truncate(10**13)

            recording_injector(engine, [])
            job = await engine.create_job(
                ImportJobRequest.from_body(
                    {"target": "existing", "profile_id": profile.profile_id}
                ),
                bundle(tmp_path, [{"type": "bookmarks", "data": {"url": "https://x.test"}}]),
            )
            assert job.status == "failed"
            assert job.error == "disk_full"
            assert sentinel.read_text(encoding="utf-8") == "keep"
            assert sparse.stat().st_size == 10**13
            # No physical staging copy was attempted.
            assert list(engine.workspace_root.iterdir()) == []
        finally:
            store.close()

    asyncio.run(_run())
