"""Chrome import job engine: staging swap, profile-scoped rollback, fences, idempotency."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import secrets
import shutil
from pathlib import Path
from typing import Callable

from .chrome_import_bundle import (
    BINDING_POLICY_CREATE,
    BINDING_POLICY_REBIND,
    DEFAULT_IMPORT_TOKEN_TTL_SECONDS,
    IDEMPOTENCY_RETENTION,
    REASON_BINDING_CONFLICT,
    REASON_DB_LOCKED,
    REASON_DISK_FULL,
    REASON_DUPLICATE,
    REASON_EGRESS_REQUIRED,
    REASON_FONT_SET_UNAVAILABLE,
    REASON_IDEMPOTENCY_CONFLICT,
    REASON_INVALID_SOURCE,
    REASON_JOB_INTERRUPTED,
    REASON_NOT_REQUESTED,
    REASON_SNAPSHOT_INCONSISTENT,
    REASON_TARGET_NOT_FOUND,
    REASON_TARGET_NOT_STOPPED,
    REASON_UNSUPPORTED_PLATFORM,
    REASON_UNSUPPORTED_TYPE,
    TARGET_PLATFORMS,
    TYPE_BOOKMARKS,
    TYPE_COOKIES,
    TYPE_HISTORY,
    TYPE_INDEXED_DB,
    TYPE_LOCAL_STORAGE,
    TYPE_PASSWORDS,
    TYPE_PREFERENCES,
    ChromeImportError,
    ImportAbort,
    ImportBundleHeader,
    ImportCancelled,
    ImportJob,
    ImportJobRequest,
    ImportJobStatus,
    ImportReport,
    ImportRequestError,
    RecordError,
    SpoolResult,
    TypeOutcome,
    encode_bundle,
    iter_spool,
    read_bundle_header,
    request_fingerprint,
    sha256_file,
    spool_bundle,
)
from .chrome_import_cdp import CoordinatorCdpInjector, ImportInjector, ImportTokenStore
from .chrome_import_offline import (
    write_bookmarks_offline,
    write_cookies_offline,
    write_history_offline,
    write_passwords_offline,
    write_preferences_offline,
)
from .sandbox_zygote import ZygoteSandboxCoordinator
from .state_store import (
    AuthoritativeStateStore,
    ImportIdempotencyRecord,
    ImportSourceBinding,
    ProfileRecord,
)
from .storage_cow import (
    CowSnapshotStore,
    InsufficientDiskHeadroomError,
    SealedAssetVault,
    directory_logical_bytes,
    physical_copy_tree,
    utc_now_iso,
)

logger = logging.getLogger(__name__)


class ChromeImportEngine:
    """Single-writer ImportJob engine with profile-scoped staging and rollback."""

    def __init__(
        self,
        store: AuthoritativeStateStore,
        snapshots: CowSnapshotStore,
        coordinator: ZygoteSandboxCoordinator,
        *,
        vault: SealedAssetVault | None = None,
        injector: ImportInjector | None = None,
        container_mode: bool | None = None,
        workspace_root: Path | None = None,
        clock: Callable[[], float] | None = None,
        random_seed_source: Callable[[int, int], int] | None = None,
    ) -> None:
        self.store = store
        self.snapshots = snapshots
        self.coordinator = coordinator
        self.vault = vault
        self.injector: ImportInjector = injector or CoordinatorCdpInjector(coordinator)
        self.container_mode = (
            bool(coordinator.container_mode) if container_mode is None else bool(container_mode)
        )
        self.workspace_root = workspace_root or (snapshots.root / "import_jobs")
        self.workspace_root.mkdir(parents=True, exist_ok=True)
        self._clock = clock
        self._random_seed = random_seed_source or (lambda low, high: random.SystemRandom().randint(low, high))
        self.tokens = ImportTokenStore(clock=clock)
        self._jobs: dict[str, ImportJob] = {}
        self._fences: dict[str, str] = {}
        self._cancel: set[str] = set()
        # Distinguishes this process's in-flight RUNNING records from records
        # left behind by a crashed predecessor (f0018).
        self._epoch = secrets.token_hex(8)
        self.coordinator.set_import_fence_checker(self.is_fenced)

    # -- tokens / lookup ----------------------------------------------------

    def issue_import_token(self, *, ttl_seconds: int = DEFAULT_IMPORT_TOKEN_TTL_SECONDS) -> tuple[str, str]:
        return self.tokens.issue(ttl_seconds=ttl_seconds)

    def get_job(self, job_id: str) -> ImportJob | None:
        return self._jobs.get(job_id)

    def _remember_job(self, job: ImportJob) -> None:
        """Register a job under the 200-entry cap, never evicting a fenced job."""
        self._jobs[job.job_id] = job
        if len(self._jobs) > 200:
            protected = set(self._fences.values())
            for stale in list(self._jobs):
                if len(self._jobs) <= 200:
                    break
                if stale in protected:
                    continue
                self._jobs.pop(stale, None)

    def is_fenced(self, profile_id: str) -> bool:
        return profile_id in self._fences

    def cancel(self, job_id: str) -> bool:
        job = self._jobs.get(job_id)
        if job is None or job.status in ImportJobStatus.TERMINAL:
            return False
        self._cancel.add(job_id)
        return True

    # -- main entry ---------------------------------------------------------

    async def create_job(self, request: ImportJobRequest, bundle_path: Path) -> ImportJob:
        fingerprint = ""
        if request.idempotency_key:
            bundle_sha = await asyncio.to_thread(sha256_file, bundle_path)
            fingerprint = request_fingerprint(request, bundle_sha)
            cached = await self._replay_idempotent(request, fingerprint)
            if cached is not None:
                return cached

        header = read_bundle_header(bundle_path)

        if request.target == "existing":
            profile = self._require_existing_target(request)
            pid = profile.profile_id
        else:
            profile = None
            pid = None
            self._validate_new_binding(request, header)

        job = ImportJob(
            job_id=f"imp_{secrets.token_hex(8)}",
            target_mode=request.target,
            idempotency_key=request.idempotency_key,
            profile_id=pid,
        )
        self._remember_job(job)
        if request.idempotency_key:
            await self._persist_idempotency(request, job, fingerprint, ImportJobStatus.RUNNING)

        job.status = ImportJobStatus.RUNNING
        job.updated_at = utc_now_iso()
        workspace = self.workspace_root / job.job_id
        workspace.mkdir(parents=True, exist_ok=True)
        os.chmod(workspace, 0o700)
        created_profile_id: str | None = None
        fence_key: str | None = None
        try:
            if request.target == "new":
                platform, font_set_id = self._validate_new_target(request, header)
                seed = self._random_seed(100000, 999999)
                pid = f"prf_{secrets.token_hex(6)}"
                job.profile_id = pid
                if request.idempotency_key:
                    await self._persist_idempotency(request, job, fingerprint, ImportJobStatus.RUNNING)
            else:
                assert profile is not None
                self._validate_bindings(request, header, profile.profile_id)
                pid = profile.profile_id
                platform = request.platform or profile.fingerprint_platform
                font_set_id = request.font_set_id or profile.font_set_id
                seed = self._random_seed(100000, 999999)

            if pid in self._fences:
                raise ImportAbort("environment is busy", reason=REASON_TARGET_NOT_STOPPED)
            report = ImportReport(
                target_mode=request.target,
                source=header.source.to_dict(),
                profile_id=pid,
                platform=platform,
            )
            if request.target == "existing":
                # Register the fence and re-validate the target while holding the
                # same lifecycle lock that start/stop take. A start already holding
                # the lock must finish first (we then observe ``running`` and abort);
                # a start after this point is rejected by the fence check inside
                # ``start_profile``. Registering outside the lock left a TOCTOU
                # window that could swap the data dir of a running profile (f0016).
                async with self.coordinator.profile_lifecycle_lock(pid):
                    self._require_existing_target(request)
                    if pid in self._fences:
                        raise ImportAbort("environment is busy", reason=REASON_TARGET_NOT_STOPPED)
                    self._fences[pid] = job.job_id
                    fence_key = pid
                    report.restore_point_id = await self._create_restore_point_async()
            else:
                self._fences[pid] = job.job_id
                fence_key = pid
            job.report = report
            self._append_risk(report, request, header, platform)

            try:
                spool = await asyncio.to_thread(spool_bundle, bundle_path, workspace)
            except OSError as exc:
                raise ImportAbort("bundle spool write failed", reason=REASON_DISK_FULL) from exc
            self._cancel_check(job)
            try:
                stage, target_dir = await asyncio.to_thread(self._prepare_stage, workspace, pid)
            except InsufficientDiskHeadroomError as exc:
                raise ImportAbort("insufficient disk headroom", reason=REASON_DISK_FULL) from exc
            except OSError as exc:
                raise ImportAbort("staging copy failed", reason=REASON_DISK_FULL) from exc
            try:
                await asyncio.to_thread(self._apply_offline, spool, request, report, stage)
            except OSError as exc:
                raise ImportAbort("offline apply failed", reason=REASON_DISK_FULL) from exc
            self._cancel_check(job)

            async with self.coordinator.profile_lifecycle_lock(pid):
                try:
                    previous = await asyncio.to_thread(
                        self._swap_into_place, stage, target_dir, workspace
                    )
                except OSError as exc:
                    raise ImportAbort("target swap failed", reason=REASON_DISK_FULL) from exc
            if request.target == "new":
                created_profile_id = self._create_new_profile(
                    pid, request, header, platform, font_set_id, seed
                )

            try:
                await self._inject(spool, request, report, pid, job)
                self._cancel_check(job)
                self._finalize_overall(report)
                if report.overall == "failed":
                    reason = self._first_failure_reason(report)
                    raise ImportAbort("all import types failed", reason=reason)
                await self._finalize_bindings(request, header, report)
                job.status = report.overall
                job.error = None
                if previous is not None:
                    shutil.rmtree(previous, ignore_errors=True)
            except BaseException:
                await self._rollback_existing(request, pid, workspace, previous)
                raise
            job.updated_at = utc_now_iso()
        except ImportCancelled as exc:
            await self._rollback(job, request, created_profile_id)
            job.status = ImportJobStatus.CANCELLED
            job.error = exc.reason
            if job.report is not None:
                job.report.overall = ImportJobStatus.FAILED
                job.report.error = exc.reason
        except ChromeImportError as exc:
            await self._rollback(job, request, created_profile_id)
            job.status = ImportJobStatus.FAILED
            job.error = exc.reason
            if job.report is not None:
                job.report.overall = ImportJobStatus.FAILED
                job.report.error = exc.reason
        except Exception:  # noqa: BLE001 - never leak record values
            logger.exception("chrome import job %s failed", job.job_id)
            await self._rollback(job, request, created_profile_id)
            job.status = ImportJobStatus.FAILED
            job.error = REASON_SNAPSHOT_INCONSISTENT
            if job.report is not None:
                job.report.overall = ImportJobStatus.FAILED
                job.report.error = REASON_SNAPSHOT_INCONSISTENT
        finally:
            if fence_key is not None:
                self._fences.pop(fence_key, None)
            self._cancel.discard(job.job_id)
            shutil.rmtree(workspace, ignore_errors=True)
            if request.idempotency_key:
                await self._persist_idempotency(request, job, fingerprint, job.status)
        return job

    # -- idempotency --------------------------------------------------------

    async def _replay_idempotent(
        self, request: ImportJobRequest, fingerprint: str
    ) -> ImportJob | None:
        assert request.idempotency_key is not None
        record = self.store.get_import_idempotency(request.idempotency_key)
        if record is None:
            return None
        if record.fingerprint != fingerprint:
            raise ImportRequestError(
                "idempotency key was used with a different request",
                reason=REASON_IDEMPOTENCY_CONFLICT,
            )
        if record.result_json:
            try:
                replay = ImportJob.from_result_dict(json.loads(record.result_json))
            except (ValueError, TypeError):
                return None
            replay.idempotency_key = request.idempotency_key
            self._remember_job(replay)
            return replay
        in_flight = (
            record.job_id in self._jobs
            and self._jobs[record.job_id].status == ImportJobStatus.RUNNING
        )
        if record.status == ImportJobStatus.RUNNING and (
            record.writer_epoch != self._epoch or not in_flight
        ):
            # The writer died mid-flight (or this process lost the job). Surface a
            # terminal result so retries do not observe a phantom running job (f0018).
            interrupted = ImportJob(
                job_id=record.job_id,
                target_mode=record.target_mode,
                idempotency_key=request.idempotency_key,
                profile_id=record.profile_id,
                status=ImportJobStatus.FAILED,
                error=REASON_JOB_INTERRUPTED,
            )
            await self._persist_idempotency(
                request, interrupted, fingerprint, ImportJobStatus.FAILED
            )
            self._remember_job(interrupted)
            return interrupted
        replay = ImportJob(
            job_id=record.job_id,
            target_mode=record.target_mode,
            idempotency_key=request.idempotency_key,
            profile_id=record.profile_id,
            status=record.status or ImportJobStatus.RUNNING,
        )
        self._remember_job(replay)
        return replay

    async def _persist_idempotency(
        self,
        request: ImportJobRequest,
        job: ImportJob,
        fingerprint: str,
        status: str,
    ) -> None:
        if not request.idempotency_key:
            return
        existing = self.store.get_import_idempotency(request.idempotency_key)
        now = utc_now_iso()
        terminal = status in ImportJobStatus.TERMINAL
        result_json = json.dumps(job.to_dict(), ensure_ascii=False, sort_keys=True) if terminal else ""
        self.store.upsert_import_idempotency(
            ImportIdempotencyRecord(
                key=request.idempotency_key,
                job_id=job.job_id,
                target_mode=request.target,
                profile_id=job.profile_id,
                fingerprint=fingerprint,
                status=status,
                result_json=result_json,
                writer_epoch=self._epoch,
                created_at=existing.created_at if existing is not None else now,
                updated_at=now,
            ),
            retention=IDEMPOTENCY_RETENTION,
        )

    # -- target validation --------------------------------------------------

    def _require_existing_target(self, request: ImportJobRequest) -> ProfileRecord:
        if not request.profile_id or request.profile_id not in self.store.profiles:
            raise ImportRequestError("target profile not found", reason=REASON_TARGET_NOT_FOUND)
        profile = self.store.profiles[request.profile_id]
        observed = profile.runtime.observed_state
        if observed in {"running", "starting", "stopping"} or profile.runtime.runtime_instance_id:
            raise ImportRequestError(
                "target profile must be stopped before import", reason=REASON_TARGET_NOT_STOPPED
            )
        return profile

    def _validate_new_target(
        self, request: ImportJobRequest, header: ImportBundleHeader
    ) -> tuple[str, str | None]:
        platform = request.platform or header.source.platform
        if platform not in TARGET_PLATFORMS:
            raise ImportRequestError(
                f"unsupported target platform: {platform!r}", reason=REASON_UNSUPPORTED_PLATFORM
            )
        supported = self.coordinator.supported_platforms
        if supported is not None and platform not in supported:
            raise ImportRequestError(
                f"target platform not runnable: {platform!r}", reason=REASON_UNSUPPORTED_PLATFORM
            )
        if not request.proxy_id and not request.direct_egress_confirmed:
            raise ImportRequestError(
                "explicit proxy or direct egress confirmation is required",
                reason=REASON_EGRESS_REQUIRED,
            )
        if request.proxy_id and request.proxy_id not in self.store.proxies:
            raise ImportRequestError("unknown proxy_id", reason=REASON_INVALID_SOURCE)
        font_set_id: str | None = None
        if self.container_mode:
            font_set_id = self._resolve_font_set(request.font_set_id, platform)
        elif request.font_set_id:
            font_set_id = str(request.font_set_id)
        return platform, font_set_id

    def _resolve_font_set(self, requested: str | None, platform: str) -> str:
        if self.vault is None:
            raise ImportRequestError(
                "font set vault unavailable for container import",
                reason=REASON_FONT_SET_UNAVAILABLE,
            )
        assets = self.vault.list_sealed_assets("font_set")
        if requested:
            for asset in assets:
                if asset.asset_id == requested and (asset.platform or "").lower() == platform:
                    return asset.asset_id
            raise ImportRequestError(
                "requested font set is missing or for another platform",
                reason=REASON_FONT_SET_UNAVAILABLE,
            )
        for asset in assets:
            if (asset.platform or "").lower() == platform:
                return asset.asset_id
        raise ImportRequestError(
            f"no sealed font set for platform {platform!r}", reason=REASON_FONT_SET_UNAVAILABLE
        )

    def _validate_new_binding(self, request: ImportJobRequest, header: ImportBundleHeader) -> None:
        other = self.store.find_binding_by_source(
            header.source.browser, header.source.profile_identifier
        )
        if other is not None and request.binding_policy not in {
            BINDING_POLICY_CREATE,
            BINDING_POLICY_REBIND,
        }:
            raise ImportRequestError(
                "source is already bound; pass binding_policy=create to import as a new profile",
                reason=REASON_BINDING_CONFLICT,
            )

    def _validate_bindings(
        self, request: ImportJobRequest, header: ImportBundleHeader, profile_id: str
    ) -> None:
        source = header.source
        own = self.store.get_import_binding(profile_id)
        if own is not None and own.profile_identifier != source.profile_identifier:
            if request.binding_policy != BINDING_POLICY_REBIND:
                raise ImportRequestError(
                    "profile is bound to a different import source; pass binding_policy=rebind",
                    reason=REASON_BINDING_CONFLICT,
                )
        other = self.store.find_binding_by_source(source.browser, source.profile_identifier)
        if other is not None and other.profile_id != profile_id:
            if request.binding_policy != BINDING_POLICY_REBIND:
                raise ImportRequestError(
                    "source is already bound to another profile; pass binding_policy=rebind",
                    reason=REASON_BINDING_CONFLICT,
                )

    # -- spool / offline / swap --------------------------------------------

    def _prepare_stage(self, workspace: Path, pid: str) -> tuple[Path, Path]:
        stage = workspace / "stage"
        if stage.exists():
            shutil.rmtree(stage)
        target_dir = self.snapshots.profile_dir(pid)
        if target_dir.exists():
            # Physical staging doubles the profile's footprint; fail fast with a
            # stable disk_full reason instead of filling the disk mid-copy (f0019).
            self.snapshots.preflight_disk_headroom(directory_logical_bytes(target_dir))
            physical_copy_tree(target_dir, stage)
        else:
            stage.mkdir(parents=True)
        return stage, target_dir

    def _apply_offline(
        self,
        spool: SpoolResult,
        request: ImportJobRequest,
        report: ImportReport,
        stage: Path,
    ) -> None:
        spool_dir = stage.parent / "spool"
        for rtype in (
            TYPE_COOKIES,
            TYPE_BOOKMARKS,
            TYPE_HISTORY,
            TYPE_PASSWORDS,
            TYPE_PREFERENCES,
        ):
            skip_reason = self._type_skip_reason(rtype, request)
            if skip_reason is not None:
                if rtype in spool.raw_counts:
                    skipped = TypeOutcome()
                    skipped.skip(skip_reason, spool.raw_counts[rtype])
                    self._merge_outcome(report, rtype, skipped)
                continue
            if rtype == TYPE_COOKIES and request.target == "existing":
                continue
            spool_path = spool_dir / f"{rtype}.ndjson"
            if not spool_path.is_file():
                continue
            outcome = self._apply_offline_type(rtype, stage, spool_path, request)
            self._merge_outcome(report, rtype, outcome)

    def _apply_offline_type(
        self, rtype: str, stage: Path, spool_path: Path, request: ImportJobRequest
    ) -> TypeOutcome:
        records = iter_spool(spool_path)
        if rtype == TYPE_COOKIES:
            return write_cookies_offline(stage, records)
        if rtype == TYPE_BOOKMARKS:
            return write_bookmarks_offline(stage, records)
        if rtype == TYPE_HISTORY:
            return write_history_offline(stage, records)
        if rtype == TYPE_PASSWORDS:
            target_os = "linux" if self.container_mode else "macos"
            return write_passwords_offline(stage, records, target_os=target_os)
        if rtype == TYPE_PREFERENCES:
            return write_preferences_offline(stage, records)
        raise RecordError(f"unsupported offline type: {rtype}", reason=REASON_UNSUPPORTED_TYPE)

    def _swap_into_place(self, stage: Path, target_dir: Path, workspace: Path) -> Path | None:
        previous = workspace / "previous_profile"
        if previous.exists():
            shutil.rmtree(previous)
        had_target = target_dir.exists()
        if had_target:
            os.replace(str(target_dir), str(previous))
        try:
            os.replace(str(stage), str(target_dir))
        except BaseException:
            if had_target and previous.exists() and not target_dir.exists():
                os.replace(str(previous), str(target_dir))
            raise
        return previous if previous.exists() else None

    # -- injection / report -------------------------------------------------

    async def _inject(
        self,
        spool: SpoolResult,
        request: ImportJobRequest,
        report: ImportReport,
        pid: str,
        job: ImportJob,
    ) -> None:
        inject_types: list[str] = []
        if request.target == "existing" and TYPE_COOKIES in spool.raw_counts:
            inject_types.append(TYPE_COOKIES)
        for rtype in (TYPE_LOCAL_STORAGE, TYPE_INDEXED_DB):
            if rtype in spool.raw_counts:
                inject_types.append(rtype)
        spool_dir = self.workspace_root / job.job_id / "spool"
        for rtype in inject_types:
            self._cancel_check(job)
            records = iter_spool(spool_dir / f"{rtype}.ndjson")
            try:
                outcome = await self.injector.apply(pid, rtype, records)
            except ChromeImportError as exc:
                outcome = TypeOutcome()
                outcome.fail(exc.reason, spool.raw_counts.get(rtype, 1))
            except Exception as exc:  # noqa: BLE001 - CDP infrastructure failure aborts
                raise ImportAbort("cdp injection failed", reason=REASON_DB_LOCKED) from exc
            self._merge_outcome(report, rtype, outcome)
        if pid in self.coordinator.active_sandboxes:
            await self.coordinator.stop_profile_for_import(pid)
        if spool.unsupported.skipped or spool.unsupported.failed:
            self._merge_outcome(report, "unsupported", spool.unsupported)
        for kind, outcome in spool.pre_failures.items():
            self._merge_outcome(report, kind, outcome)

    def _append_risk(
        self,
        report: ImportReport,
        request: ImportJobRequest,
        header: ImportBundleHeader,
        platform: str,
    ) -> None:
        report.risk.append("sessions_may_require_reverification")
        if request.target == "new":
            report.risk.append(
                "egress_change_may_invalidate_sessions"
                if request.proxy_id
                else "direct_egress_confirmed_sessions_may_invalidate"
            )
            report.risk.append("fingerprint_differs_from_source_browser")
        elif platform != header.source.platform:
            report.risk.append("fingerprint_platform_mismatch")

    @staticmethod
    def _type_skip_reason(rtype: str, request: ImportJobRequest) -> str | None:
        if rtype == TYPE_HISTORY and not request.include_history:
            return REASON_NOT_REQUESTED
        if rtype == TYPE_PASSWORDS and not request.include_passwords:
            return REASON_NOT_REQUESTED
        if rtype == TYPE_PREFERENCES and not request.include_preferences:
            return REASON_NOT_REQUESTED
        return None

    @staticmethod
    def _merge_outcome(report: ImportReport, kind: str, outcome: TypeOutcome) -> None:
        report.types.setdefault(kind, TypeOutcome()).merge(outcome)

    @staticmethod
    def _finalize_overall(report: ImportReport) -> None:
        imported = sum(o.imported for o in report.types.values())
        failed = sum(o.failed for o in report.types.values())
        skip_reasons = {
            reason
            for outcome in report.types.values()
            for reason, count in outcome.reasons.items()
            if count > 0
        }
        if failed > 0:
            report.overall = "partial" if imported > 0 else "failed"
        elif imported == 0 and (skip_reasons - {REASON_NOT_REQUESTED, REASON_DUPLICATE}):
            report.overall = "partial"
        else:
            report.overall = "complete"

    @staticmethod
    def _first_failure_reason(report: ImportReport) -> str:
        for outcome in report.types.values():
            for reason, count in sorted(outcome.reasons.items()):
                if count > 0 and reason not in {REASON_NOT_REQUESTED, REASON_DUPLICATE}:
                    return reason
        return REASON_INVALID_SOURCE

    # -- bindings / rollback / cancel --------------------------------------

    async def _finalize_bindings(
        self, request: ImportJobRequest, header: ImportBundleHeader, report: ImportReport
    ) -> None:
        if not report.profile_id:
            return
        source = header.source
        now = utc_now_iso()
        own = self.store.get_import_binding(report.profile_id)
        if request.binding_policy == BINDING_POLICY_REBIND:
            other = self.store.find_binding_by_source(source.browser, source.profile_identifier)
            if other is not None and other.profile_id != report.profile_id:
                self.store.delete_import_binding(other.profile_id)
        type_counts = {
            kind: {"imported": o.imported, "skipped": o.skipped, "failed": o.failed}
            for kind, o in report.types.items()
        }
        binding = ImportSourceBinding(
            profile_id=report.profile_id,
            browser=source.browser,
            profile_identifier=source.profile_identifier,
            source_platform=source.platform,
            chrome_version=source.chrome_version,
            source_path=None,
            last_imported_at=now,
            type_counts=type_counts,
            created_at=own.created_at if own is not None else now,
            updated_at=now,
        )
        self.store.upsert_import_binding(binding)

    async def _create_restore_point_async(self) -> str:
        checkpoint_bytes = self.store.export_checkpoint_bytes()
        seq = self.store.seq
        count = len(self.store.profiles)

        def _snapshot() -> str:
            manifest = self.snapshots.create_restore_point(
                state_checkpoint_bytes=checkpoint_bytes,
                checkpoint_seq=seq,
                profile_count=count,
            )
            return manifest.snapshot_id

        return await asyncio.to_thread(_snapshot)

    def _create_new_profile(
        self,
        pid: str,
        request: ImportJobRequest,
        header: ImportBundleHeader,
        platform: str,
        font_set_id: str | None,
        seed: int,
    ) -> str:
        self.store.create_profile(
            name=str(request.name or f"Chrome Import {header.source.profile_identifier}"),
            profile_id=pid,
            group_id=request.group_id,
            proxy_id=request.proxy_id,
            fingerprint_platform=platform,
            fingerprint_seed=seed,
            font_set_id=font_set_id or f"default_{platform}",
        )
        return pid

    async def _rollback_existing(
        self,
        request: ImportJobRequest,
        pid: str,
        workspace: Path,
        previous: Path | None,
    ) -> None:
        if request.target != "existing":
            return
        if pid in self.coordinator.active_sandboxes:
            try:
                await self.coordinator.stop_profile_for_import(pid)
            except Exception:  # noqa: BLE001
                pass
        target_dir = self.snapshots.profile_dir(pid)
        if previous is not None and previous.exists():
            if target_dir.exists():
                shutil.rmtree(target_dir, ignore_errors=True)
            os.replace(str(previous), str(target_dir))
        elif previous is None:
            # The target had no data dir before import; remove the partial tree
            # created by the swap so a failed import leaves no residue (f0017).
            shutil.rmtree(target_dir, ignore_errors=True)

    async def _rollback(
        self,
        job: ImportJob,
        request: ImportJobRequest,
        created_profile_id: str | None,
    ) -> None:
        if request.target == "new":
            if created_profile_id and created_profile_id in self.store.profiles:
                try:
                    if created_profile_id in self.coordinator.active_sandboxes:
                        await self.coordinator.stop_profile_for_import(created_profile_id)
                except Exception:  # noqa: BLE001
                    pass
                try:
                    self.store.remove_profile_record(created_profile_id)
                except Exception:  # noqa: BLE001
                    pass
                shutil.rmtree(self.snapshots.profile_dir(created_profile_id), ignore_errors=True)

    def _cancel_check(self, job: ImportJob) -> None:
        if job.job_id in self._cancel:
            raise ImportCancelled("import cancelled")



__all__ = [
    "ChromeImportEngine",
    "ImportJob",
    "ImportJobRequest",
    "ImportReport",
    "ImportRequestError",
    "TypeOutcome",
    "encode_bundle",
    "read_bundle_header",
]
