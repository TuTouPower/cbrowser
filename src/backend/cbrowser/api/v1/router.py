"""FastAPI /api/v1 router for cbrowser."""

from __future__ import annotations

import logging
import re
import uuid
from typing import Annotated, Any

from cbrowser.domain.models import AuthenticatedSession
from cbrowser.domain.profile_locale import default_include_cjk_fonts
from cbrowser.adapters.database.repository import (
    InstanceConflictError,
    InvalidConfigVersionError,
)
from cbrowser.api.v1.deps import get_profile_service
from cbrowser.api.v1.groups_router import group_router
from cbrowser.api.v1.proxies_router import proxy_router
from cbrowser.api.v1.settings_router import settings_router
from cbrowser.api.runtime_coordinator import (
    RuntimeEventBroadcaster,
    TypedSseEvent,
)
from cbrowser.preview import PreviewPolicy, clear_preview, write_policy
from cbrowser.api.v1.control_router import (
    get_optional_control_service,
)
from cbrowser.api.v1.runtime_views import (
    fence_search_defaults,
    fence_transport,
    make_runtime_event_data,
    make_runtime_response,
    resolve_operation_id,
)
from cbrowser.auth.dependencies import require_csrf_and_origin, require_user_session
from cbrowser.domain.models import (
    CandidateEntry,
    CollectionPage,
    ConfigVersionResponse,
    ErrorResponse,
    ProfileCollectionItem,
    ProfileConfig,
    ProfileCreateRequest,
    ProfileDeletionBatchResponse,
    ProfileDeletionOperation,
    ProfileDeletionRequest,
    ProfileDuplicateRequest,
    ProfileBatchJobRequest,
    ProfileResetRequest,
    ProfileResponse,
    ProfileRuntimeEventData,
    ProfileRuntimeResponse,
    ProfileRuntimeStatusEvent,
    ProfileUpdateRequest,
    ProxyProbeJob,
    ProxyProbeJobAccepted,
    RuntimeDesiredStateRequest,
    RuntimeEvent,
    RuntimeEventReportRequest,
    RuntimeEventResponse,
    RuntimeAlertsResponse,
    RuntimeInstanceBindRequest,
    RuntimeObservedReportRequest,
    ValidationErrorResponse,
)
from cbrowser.services.profile_service import (
    ConstraintViolationError,
    DatabaseLockError,
    InvalidFontSetBindingError,
    InvalidProfileNameError,
    ProfileDeletionFailedError,
    ProfileNotFoundError,
    ProfileOperationConflictError,
    ProfileRunningError,
    ProfileService,
    StaleInstanceError,
)
from cbrowser.services.control_service import ProfileControlService
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
from fastapi.responses import StreamingResponse

logger = logging.getLogger("cbrowser.api.v1.router")


async def runtime_view(
    service: ProfileService, profile_id: str, rt: Any, coordinator: Any
) -> ProfileRuntimeResponse:
    profile = await service.get_profile(profile_id)
    return await make_runtime_response(
        rt, coordinator, current_config_version=profile.current_config_version
    )


async def _apply_preview_policy(
    profile_id: str,
    enabled: bool,
    epoch: int,
    request: Request,
    service: ProfileService,
) -> None:
    # Concurrent PATCHes race on the policy file: serialize on the
    # per-profile lock and re-read the authoritative DB policy inside it,
    # so a stale `enabled` read from before a newer commit can never
    # overwrite that newer policy file (old enabled vs new disabled).
    # The 10s supervisor RPC stays outside the lock so the same-profile
    # start/stop/bind/delete never blocks behind a slow dispatch.
    async with service.profile_lock(profile_id):
        fresh = await service.get_preview_policy(profile_id)
        if fresh is None:
            return
        enabled, epoch = fresh
        instance: str | None = None
        try:
            runtime = await service.get_runtime(profile_id)
            instance = runtime.runtime_instance_id
        except ProfileNotFoundError:
            pass
        directory = service.get_preview_dir(profile_id)
        if directory is None:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Preview storage unavailable",
            )
        try:
            write_policy(
                directory,
                PreviewPolicy(
                    enabled=enabled,
                    epoch=epoch,
                    runtime_instance_id=instance,
                ),
            )
        except OSError as exc:
            logger.error(
                "Preview policy write failed: profile=%s error_type=%s",
                profile_id,
                type(exc).__name__,
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Preview storage unavailable",
            ) from None
        if not enabled:
            clear_preview(directory)
            await service.clear_preview_capture(profile_id)
    coordinator = getattr(request.app.state, "coordinator", None)
    if coordinator is not None:
        await coordinator.request_preview_policy(profile_id, enabled, epoch, instance)
        if coordinator.has_pending_preview_policy(profile_id):
            coordinator.trigger_reconcile(profile_id)


v1_router = APIRouter(prefix="/api/v1")
profile_router = APIRouter(
    tags=["profiles"], dependencies=[Depends(require_csrf_and_origin)]
)


@v1_router.get("/health")
async def health_check():
    return {"status": "ok", "version": "2.0.0"}


@v1_router.get(
    "/events",
    response_model=ProfileRuntimeStatusEvent,
    response_class=StreamingResponse,
    responses={
        status.HTTP_200_OK: {
            "description": "SSE stream for profile runtime status updates",
            "content": {
                "text/event-stream": {
                    "schema": {"$ref": "#/components/schemas/ProfileRuntimeStatusEvent"}
                }
            },
        },
        status.HTTP_401_UNAUTHORIZED: {
            "model": ErrorResponse,
            "description": "Authentication required",
        },
    },
)
async def subscribe_runtime_events(
    request: Request,
    session: Annotated[AuthenticatedSession, Depends(require_user_session)],
    service: Annotated[ProfileService, Depends(get_profile_service)],
    control_service: Annotated[
        ProfileControlService | None, Depends(get_optional_control_service)
    ] = None,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
    last_event_id_query: Annotated[str | None, Query(alias="last_event_id")] = None,
):
    async def get_initial_snapshots() -> list[ProfileRuntimeEventData | TypedSseEvent]:
        snapshots: list[ProfileRuntimeEventData | TypedSseEvent] = []
        profiles = await service.list_profiles()
        coordinator = getattr(request.app.state, "coordinator", None)
        for p in profiles:
            try:
                rt = await service.get_runtime(p.id)
                last_err = (
                    coordinator.get_last_error(p.id, runtime=rt)
                    if coordinator
                    else None
                )
                search_defaults = fence_search_defaults(
                    coordinator.get_search_defaults(p.id)
                    if coordinator is not None
                    and hasattr(coordinator, "get_search_defaults")
                    else None,
                    rt.runtime_instance_id,
                )
                transport = fence_transport(
                    coordinator.get_transport(p.id)
                    if coordinator is not None
                    and hasattr(coordinator, "get_transport")
                    else None,
                    rt.runtime_instance_id,
                )
                control = None
                if control_service is not None:
                    try:
                        control = await control_service.get_state(p.id)
                    except Exception:  # noqa: BLE001 - snapshot stays usable
                        control = None
                snapshots.append(
                    make_runtime_event_data(
                        rt,
                        p.current_config_version,
                        last_coordinator_error=last_err,
                        search_defaults=search_defaults,
                        transport=transport,
                        control=control,
                    )
                )
            except Exception as exc:  # noqa: BLE001 - single profile failure must not abort initial SSE snapshot
                logger.warning(
                    "SSE snapshot unavailable: profile=%s error_type=%s",
                    p.id,
                    type(exc).__name__,
                )
        # t094: rebuild in-flight probe-job progress on reconnect after the
        # event ring window is exceeded (AC-004/AC-005).
        try:
            for job in await service.list_unfinished_probe_jobs():
                snapshots.append(
                    TypedSseEvent(
                        id=f"snapshot:{job.job_id}",
                        event="probe_job_progress",
                        data=job,
                    )
                )
        except Exception as exc:  # noqa: BLE001 - snapshot stays usable
            logger.warning(
                "SSE probe-job snapshot unavailable: error_type=%s",
                type(exc).__name__,
            )
        return snapshots

    effective_last_event_id = last_event_id or last_event_id_query
    coordinator = getattr(request.app.state, "coordinator", None)
    broadcaster = (
        coordinator.broadcaster
        if coordinator is not None
        else RuntimeEventBroadcaster()
    )
    generator = broadcaster.subscribe(
        last_event_id=effective_last_event_id,
        initial_snapshot_provider=get_initial_snapshots,
    )
    return StreamingResponse(
        generator,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@profile_router.post(
    "/profiles",
    response_model=ProfileResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "Idempotency conflict",
        },
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "model": ValidationErrorResponse,
            "description": "Validation error",
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": ErrorResponse,
            "description": "Database busy (retryable)",
        },
    },
)
async def create_profile(
    payload: ProfileCreateRequest,
    service: Annotated[ProfileService, Depends(get_profile_service)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    x_operation_id: Annotated[str | None, Header(alias="X-Operation-ID")] = None,
    operation_id: Annotated[str | None, Query()] = None,
):
    op_id = resolve_operation_id(idempotency_key, x_operation_id, operation_id)
    config = ProfileConfig(
        name=payload.name,
        fingerprint_seed=payload.fingerprint_seed
        if payload.fingerprint_seed is not None
        else ProfileConfig().fingerprint_seed,
        group_id=payload.group_id,
        proxy_id=payload.proxy_id,
        timezone=payload.timezone,
        locale=payload.locale,
        screen_width=payload.screen_width,
        screen_height=payload.screen_height,
        geoip=payload.geoip,
        clipboard_sync=payload.clipboard_sync,
        color_scheme=payload.color_scheme,
        fingerprint_platform=payload.fingerprint_platform,
        include_cjk_fonts=(
            payload.include_cjk_fonts
            if payload.include_cjk_fonts is not None
            else default_include_cjk_fonts(payload.locale)
        ),
        allow_extensions=payload.allow_extensions,
        extension_ids=payload.extension_ids,
        set_google_default=payload.set_google_default,
        capture_preview=payload.capture_preview,
        disable_idle_sleep=payload.disable_idle_sleep,
        restore_session=payload.restore_session,
        mute_audio=payload.mute_audio,
        notes=payload.notes,
        sort_order=payload.sort_order,
    )
    try:
        profile = await service.create_profile(
            config=config,
            operation_id=op_id,
            req_payload=payload.model_dump(),
        )
    except InvalidFontSetBindingError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from None
    return ProfileResponse.from_domain(profile)


@profile_router.get(
    "/profiles",
    response_model=list[ProfileResponse],
    responses={
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": ErrorResponse,
            "description": "Database busy (retryable)",
        },
    },
)
async def list_profiles(
    service: Annotated[ProfileService, Depends(get_profile_service)],
):
    profiles = await service.list_profiles()
    return [ProfileResponse.from_domain(p) for p in profiles]


@profile_router.get(
    "/profiles/collection",
    response_model=CollectionPage[ProfileCollectionItem],
    responses={
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": ErrorResponse,
            "description": "Database busy (retryable)",
        },
    },
)
async def list_profiles_collection(
    request: Request,
    service: Annotated[ProfileService, Depends(get_profile_service)],
    search: Annotated[str | None, Query(max_length=255)] = None,
    group_id: Annotated[str | None, Query()] = None,
    proxy_id: Annotated[str | None, Query()] = None,
    status: Annotated[str | None, Query(pattern="^(all|running|running_exact|stopped|error)$")] = None,
    platform: Annotated[str | None, Query(pattern="^(all|windows|macos)$")] = None,
    sort: Annotated[str, Query(pattern="^(default|manual|name|recent|created)$")] = "default",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=1000)] = 50,
):
    """t076 AC-001: bounded server-side profile page (search/filter/sort
    run against the full set; page_size is clamped to 1..100).

    t098: every row carries its runtime projection, resolved for the
    page's ids only. The coordinator error is a field on that runtime
    row, read with the intent-bound, convergence-aware predicate and
    bounded by the page."""
    return await service.list_profiles_page(
        search=search,
        group_id=group_id,
        proxy_id=proxy_id,
        status=status,
        platform=platform,
        sort=sort,
        page=page,
        page_size=page_size,
        coordinator=getattr(request.app.state, "coordinator", None),
    )


@profile_router.get(
    "/profiles/candidates",
    response_model=list[CandidateEntry],
)
async def list_profile_candidates(
    service: Annotated[ProfileService, Depends(get_profile_service)],
    search: Annotated[str, Query(max_length=255)] = "",
    limit: Annotated[int, Query(ge=1, le=500)] = 20,
):
    """t076 AC-006: bounded name search over profiles."""
    return await service.list_profile_candidates(search=search, limit=limit)


@profile_router.get(
    "/profiles/runtime-alerts",
    response_model=RuntimeAlertsResponse,
)
async def get_runtime_alerts(
    request: Request,
    service: Annotated[ProfileService, Depends(get_profile_service)],
):
    """t098: compact read model for the global coordinator-error
    banner — only profiles with a live coordinator error are listed.
    Row runtime state itself travels with the bounded collection
    (t098); the former all-profiles runtime summary is gone."""
    coordinator = getattr(request.app.state, "coordinator", None)
    if coordinator is None:
        return RuntimeAlertsResponse(entries=[])
    entries = await service.list_coordinator_errors(coordinator)
    return RuntimeAlertsResponse(entries=entries)


@profile_router.get(
    "/profiles/{profile_id}",
    response_model=ProfileResponse,
    responses={
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "Profile not found",
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": ErrorResponse,
            "description": "Database busy (retryable)",
        },
    },
)
async def get_profile(
    profile_id: str,
    service: Annotated[ProfileService, Depends(get_profile_service)],
):
    try:
        p = await service.get_profile(profile_id)
        return ProfileResponse.from_domain(p)
    except ProfileNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Profile {profile_id} not found",
        )


@profile_router.put(
    "/profiles/{profile_id}",
    response_model=ProfileResponse,
    responses={
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "Profile not found",
        },
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "Idempotency conflict",
        },
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "model": ValidationErrorResponse,
            "description": "Validation error",
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": ErrorResponse,
            "description": "Database busy (retryable)",
        },
    },
)
@profile_router.patch(
    "/profiles/{profile_id}",
    response_model=ProfileResponse,
    responses={
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "Profile not found",
        },
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "Idempotency conflict",
        },
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "model": ValidationErrorResponse,
            "description": "Validation error",
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": ErrorResponse,
            "description": "Database busy (retryable)",
        },
    },
)
async def update_profile(
    profile_id: str,
    payload: ProfileUpdateRequest,
    request: Request,
    service: Annotated[ProfileService, Depends(get_profile_service)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    x_operation_id: Annotated[str | None, Header(alias="X-Operation-ID")] = None,
    operation_id: Annotated[str | None, Query()] = None,
):
    op_id = resolve_operation_id(idempotency_key, x_operation_id, operation_id)
    patch_data = payload.model_dump(exclude_unset=True)
    preview_patch = "capture_preview" in patch_data
    idle_sleep_patch = "disable_idle_sleep" in patch_data
    try:
        p = await service.update_profile(
            profile_id=profile_id,
            patch_data=patch_data,
            operation_id=op_id,
        )
    except InvalidFontSetBindingError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from None
    except ProfileNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Profile {profile_id} not found",
        )
    if preview_patch:
        after = await service.get_preview_policy(profile_id)
        if after is not None:
            await _apply_preview_policy(profile_id, after[0], after[1], request, service)
    if idle_sleep_patch:
        coordinator = getattr(request.app.state, "coordinator", None)
        if coordinator is not None:
            await coordinator.publish_profile_change(profile_id)
    return ProfileResponse.from_domain(p)


@profile_router.delete(
    "/profiles/{profile_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "Profile not found",
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": ErrorResponse,
            "description": "Database busy (retryable)",
        },
    },
)
async def delete_profile(
    profile_id: str,
    service: Annotated[ProfileService, Depends(get_profile_service)],
):
    # t078: DELETE drives the durable deletion lifecycle synchronously
    # (stop-then-delete); artifact cleanup happens inside the lifecycle
    # via the wired cleaner and its outcome is part of the operation
    # record, never silently swallowed here.
    try:
        await service.delete_profile(profile_id)
        return
    except ProfileNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Profile {profile_id} not found",
        )
    except ProfileDeletionFailedError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "profile_deletion_failed",
                "stage": exc.operation.failed_stage,
                "message": str(exc),
            },
        )


@profile_router.post(
    "/profile-deletions",
    response_model=ProfileDeletionBatchResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def create_profile_deletions(
    payload: ProfileDeletionRequest,
    service: Annotated[ProfileService, Depends(get_profile_service)],
    idempotency_key: Annotated[
        str | None, Header(alias="Idempotency-Key")
    ] = None,
):
    # t111: the caller-supplied key is the durable batch identity. A lost
    # receipt can be recovered by repeating the same request with the same
    # key: the batch is reused and existing intents are joined, never
    # duplicated. Validate before any side effect.
    if idempotency_key is not None and not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9_-]{7,63}", idempotency_key
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid Idempotency-Key",
        )
    batch_id, operations = await service.request_deletions(
        payload.profile_ids, batch_id=idempotency_key
    )
    return ProfileDeletionBatchResponse(
        batch_id=batch_id, operations=operations
    )


@profile_router.get(
    "/profile-deletions/batches/{batch_id}",
    response_model=ProfileDeletionBatchResponse,
)
async def get_profile_deletion_batch(
    batch_id: str,
    service: Annotated[ProfileService, Depends(get_profile_service)],
):
    operations = await service.list_deletion_batch(batch_id)
    if not operations:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Deletion batch {batch_id} not found",
        )
    return ProfileDeletionBatchResponse(
        batch_id=batch_id, operations=operations
    )


@profile_router.get(
    "/profile-deletions/{operation_id}",
    response_model=ProfileDeletionOperation,
)
async def get_profile_deletion(
    operation_id: str,
    service: Annotated[ProfileService, Depends(get_profile_service)],
):
    operation = await service.get_deletion(operation_id)
    if operation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Deletion operation {operation_id} not found",
        )
    return operation


@profile_router.post(
    "/profile-batch-jobs",
    response_model=ProxyProbeJobAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
async def create_profile_batch_job(
    payload: ProfileBatchJobRequest,
    service: Annotated[ProfileService, Depends(get_profile_service)],
):
    """Submit a server-driven environment batch (t094 AC-007).

    The target set and action are frozen at submission; progress is read
    from the job and pushed over SSE like proxy probe jobs.
    """
    return await service.request_profile_batch_job(
        payload.action,
        list(dict.fromkeys(payload.profile_ids)),
        payload.group_id,
    )


@profile_router.get("/profile-batch-jobs/{job_id}", response_model=ProxyProbeJob)
async def get_profile_batch_job(
    job_id: str,
    service: Annotated[ProfileService, Depends(get_profile_service)],
):
    job = await service.get_probe_job(job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Profile batch job {job_id} not found",
        )
    return job


@profile_router.post(
    "/profile-deletions/{operation_id}/retry",
    response_model=ProfileDeletionOperation,
)
async def retry_profile_deletion(
    operation_id: str,
    service: Annotated[ProfileService, Depends(get_profile_service)],
):
    try:
        return await service.retry_deletion(operation_id)
    except ProfileNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Deletion operation {operation_id} not found",
        )


@profile_router.post(
    "/profiles/{profile_id}/duplicate",
    response_model=ProfileResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_400_BAD_REQUEST: {
            "model": ErrorResponse,
            "description": "Invalid duplicate name",
        },
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "Profile not found",
        },
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "Profile is running or operation conflicts",
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": ErrorResponse,
            "description": "Database busy (retryable)",
        },
    },
)
async def duplicate_profile(
    profile_id: str,
    payload: ProfileDuplicateRequest,
    service: Annotated[ProfileService, Depends(get_profile_service)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    x_operation_id: Annotated[str | None, Header(alias="X-Operation-ID")] = None,
    operation_id: Annotated[str | None, Query()] = None,
):
    op_id = resolve_operation_id(idempotency_key, x_operation_id, operation_id)
    try:
        profile = await service.duplicate_profile(
            profile_id,
            include_browser_state=payload.include_browser_state,
            name=payload.name,
            operation_id=op_id,
        )
    except ProfileNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Profile {profile_id} not found",
        ) from None
    except InvalidProfileNameError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from None
    except ProfileOperationConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from None
    except ProfileRunningError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from None
    except ConstraintViolationError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from None
    except DatabaseLockError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from None
    return ProfileResponse.from_domain(profile)


@profile_router.post(
    "/profiles/{profile_id}/reset",
    response_model=ProfileResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: {
            "model": ErrorResponse,
            "description": "Confirmation required",
        },
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "Profile not found",
        },
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "Profile is running",
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": ErrorResponse,
            "description": "Database busy (retryable)",
        },
    },
)
async def reset_profile(
    profile_id: str,
    payload: ProfileResetRequest,
    service: Annotated[ProfileService, Depends(get_profile_service)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    x_operation_id: Annotated[str | None, Header(alias="X-Operation-ID")] = None,
    operation_id: Annotated[str | None, Query()] = None,
):
    if not payload.confirm:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Reset requires explicit confirmation",
        )
    op_id = resolve_operation_id(idempotency_key, x_operation_id, operation_id)
    try:
        profile = await service.reset_profile(profile_id, operation_id=op_id)
    except ProfileNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Profile {profile_id} not found",
        ) from None
    except ProfileOperationConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from None
    except ProfileRunningError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from None
    except DatabaseLockError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from None
    return ProfileResponse.from_domain(profile)


@profile_router.get(
    "/profiles/{profile_id}/versions",
    response_model=list[ConfigVersionResponse],
    responses={
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "Profile not found",
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": ErrorResponse,
            "description": "Database busy (retryable)",
        },
    },
)
async def list_versions(
    profile_id: str,
    service: Annotated[ProfileService, Depends(get_profile_service)],
):
    try:
        versions = await service.list_config_versions(profile_id)
        return [
            ConfigVersionResponse(
                id=v.id,
                profile_id=v.profile_id,
                version=v.version,
                config=v.config,
                created_at=v.created_at,
            )
            for v in versions
        ]
    except ProfileNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Profile {profile_id} not found",
        )


@profile_router.get(
    "/profiles/{profile_id}/versions/{version}",
    response_model=ConfigVersionResponse,
    responses={
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "Version not found",
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": ErrorResponse,
            "description": "Database busy (retryable)",
        },
    },
)
async def get_version(
    profile_id: str,
    version: int,
    service: Annotated[ProfileService, Depends(get_profile_service)],
):
    try:
        v = await service.get_config_version(profile_id, version)
        return ConfigVersionResponse(
            id=v.id,
            profile_id=v.profile_id,
            version=v.version,
            config=v.config,
            created_at=v.created_at,
        )
    except ProfileNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"Version {version} not found"
        )


@profile_router.get(
    "/profiles/{profile_id}/runtime",
    response_model=ProfileRuntimeResponse,
    responses={
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "Profile not found",
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": ErrorResponse,
            "description": "Database busy (retryable)",
        },
    },
)
async def get_profile_runtime(
    profile_id: str,
    request: Request,
    service: Annotated[ProfileService, Depends(get_profile_service)],
):
    try:
        rt = await service.get_runtime(profile_id)
        coord = getattr(request.app.state, "coordinator", None)
        # t083: this read is pure — it projects maintained observations
        # only.  Transport/search-defaults refresh happens in the
        # coordinator's bounded background loop, never synchronously
        # on a GET (no downstream RPC, font hashing or Docker work).
        return await runtime_view(service, profile_id, rt, coord)
    except ProfileNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Profile {profile_id} not found",
        )


@profile_router.post(
    "/profiles/{profile_id}/runtime/search-defaults/retry",
    response_model=ProfileRuntimeResponse,
    responses={
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "Profile not found",
        },
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "Live instance changed; retry against the current instance",
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": ErrorResponse,
            "description": "Runtime or supervisor unavailable",
        },
    },
)
async def retry_profile_search_defaults(
    profile_id: str,
    request: Request,
    service: Annotated[ProfileService, Depends(get_profile_service)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
):
    from cbrowser.api.runtime_coordinator import (
        SearchDefaultsConflictError,
        SearchDefaultsUnavailableError,
    )

    coord = getattr(request.app.state, "coordinator", None)
    if coord is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Runtime coordinator is unavailable",
        )
    try:
        # The caller's idempotency key becomes the end-to-end request_id:
        # repeating this call with the same key is deduplicated by the
        # supervisor and the runtime agent instead of executing twice.
        await coord.retry_search_defaults(
            profile_id, request_id=idempotency_key or None
        )
        rt = await service.get_runtime(profile_id)
        return await runtime_view(service, profile_id, rt, coord)
    except ProfileNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Profile {profile_id} not found",
        )
    except SearchDefaultsConflictError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Live instance changed; retry against the current instance",
        )
    except SearchDefaultsUnavailableError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Search defaults retry is unavailable for this runtime",
        )


async def apply_desired_state_intent(
    profile_id: str,
    desired_state: str,
    request: Request,
    response: Response,
    service: ProfileService,
    *,
    op_id: str | None = None,
    source: str = "manual",
    expected_intent_generation: int | None = None,
    decision_at: float | None = None,
):
    resolved_op_id = op_id or f"intent_{profile_id}_{uuid.uuid4().hex[:12]}"
    try:
        rt = await service.set_desired_state(
            profile_id,
            desired_state,
            operation_id=resolved_op_id,
            source=source,
            expected_intent_generation=expected_intent_generation,
            decision_at=decision_at,
        )
        coord = getattr(request.app.state, "coordinator", None)
        if coord:
            coord.publish_profile_change_later(profile_id)
            coord.trigger_reconcile(profile_id)
        response.headers["X-Cbrowser-Intent-Generation"] = str(
            rt.intent_generation
        )
        response.headers["X-Cbrowser-Operation-Id"] = resolved_op_id
        return await runtime_view(service, profile_id, rt, coord)
    except ProfileNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Profile {profile_id} not found",
        )


@profile_router.patch(
    "/profiles/{profile_id}/runtime/desired-state",
    response_model=ProfileRuntimeResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        status.HTTP_202_ACCEPTED: {
            "headers": {
                "X-Cbrowser-Intent-Generation": {
                    "description": "Monotonic intent generation",
                    "schema": {"type": "integer"},
                },
                "X-Cbrowser-Operation-Id": {
                    "description": "Idempotency key of the accepted intent",
                    "schema": {"type": "string"},
                },
            },
        },
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "Profile not found",
        },
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "Idempotency conflict",
        },
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "model": ValidationErrorResponse,
            "description": "Validation error",
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": ErrorResponse,
            "description": "Database busy (retryable)",
        },
    },
)
async def set_desired_state(
    profile_id: str,
    payload: RuntimeDesiredStateRequest,
    request: Request,
    response: Response,
    service: Annotated[ProfileService, Depends(get_profile_service)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    x_operation_id: Annotated[str | None, Header(alias="X-Operation-ID")] = None,
    operation_id: Annotated[str | None, Query()] = None,
):
    op_id = resolve_operation_id(idempotency_key, x_operation_id, operation_id)
    # Public API desired-state writes are always explicit user ("manual") intents.
    return await apply_desired_state_intent(
        profile_id,
        payload.desired_state,
        request,
        response,
        service,
        op_id=op_id,
        source="manual",
    )


@profile_router.post(
    "/profiles/{profile_id}/stop",
    response_model=ProfileRuntimeResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        status.HTTP_202_ACCEPTED: {
            "headers": {
                "X-Cbrowser-Intent-Generation": {
                    "description": "Monotonic intent generation",
                    "schema": {"type": "integer"},
                },
                "X-Cbrowser-Operation-Id": {
                    "description": "Idempotency key of the accepted intent",
                    "schema": {"type": "string"},
                },
            },
        },
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "Profile not found",
        },
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "Idempotency conflict",
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": ErrorResponse,
            "description": "Database busy (retryable)",
        },
    },
)
async def stop_profile(
    profile_id: str,
    request: Request,
    response: Response,
    service: Annotated[ProfileService, Depends(get_profile_service)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    x_operation_id: Annotated[str | None, Header(alias="X-Operation-ID")] = None,
    operation_id: Annotated[str | None, Query()] = None,
):
    op_id = resolve_operation_id(idempotency_key, x_operation_id, operation_id)
    if op_id is None:
        op_id = f"intent_{profile_id}_{uuid.uuid4().hex[:12]}"
    try:
        rt = await service.set_desired_state(profile_id, "stopped", operation_id=op_id)
        coord = getattr(request.app.state, "coordinator", None)
        if coord:
            coord.publish_profile_change_later(profile_id)
            coord.trigger_reconcile(profile_id)
        response.headers["X-Cbrowser-Intent-Generation"] = str(
            rt.intent_generation
        )
        response.headers["X-Cbrowser-Operation-Id"] = op_id
        return await runtime_view(service, profile_id, rt, coord)
    except ProfileNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Profile {profile_id} not found",
        )


async def bind_runtime(
    profile_id: Annotated[str, Query()],
    payload: RuntimeInstanceBindRequest,
    request: Request,
    service: Annotated[ProfileService, Depends(get_profile_service)],
    control_service: Annotated[
        ProfileControlService | None, Depends(get_optional_control_service)
    ] = None,
):
    try:
        rt = await service.bind_runtime_instance(
            profile_id,
            payload.runtime_instance_id,
            payload.config_version,
            payload.expected_current_instance,
        )
        coord = getattr(request.app.state, "coordinator", None)
        if coord:
            coord.publish_profile_change_later(profile_id)
        if control_service is not None:
            # A fresh instance binding ends any previous agent control:
            # the old session's tunnels died with the old runtime.
            await control_service.note_runtime_started(
                profile_id, "profile_restart"
            )
        return await runtime_view(service, profile_id, rt, coord)
    except ProfileNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Profile {profile_id} not found",
        )
    except InvalidConfigVersionError as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(e)
        )
    except InstanceConflictError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))


async def report_observed_state(
    profile_id: Annotated[str, Query()],
    payload: RuntimeObservedReportRequest,
    request: Request,
    service: Annotated[ProfileService, Depends(get_profile_service)],
    control_service: Annotated[
        ProfileControlService | None, Depends(get_optional_control_service)
    ] = None,
):
    try:
        rt = await service.report_observed_state(
            profile_id,
            payload.runtime_instance_id,
            payload.observed_state,
            payload.config_version,
            payload.reason,
            browser_product=payload.browser_product,
            browser_user_agent=payload.browser_user_agent,
        )
        coord = getattr(request.app.state, "coordinator", None)
        if coord:
            coord.publish_profile_change_later(profile_id)
        if (
            control_service is not None
            and rt is not None
            and payload.observed_state == "error"
        ):
            # Crash observation releases the instance: control returns
            # to the user immediately, not at the next bind.
            await control_service.note_runtime_started(profile_id, "crash")
        return await runtime_view(service, profile_id, rt, coord)
    except ProfileNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Profile {profile_id} not found",
        )
    except StaleInstanceError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    except InvalidConfigVersionError as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(e)
        )


async def report_runtime_event(
    payload: RuntimeEventReportRequest,
    request: Request,
    service: Annotated[ProfileService, Depends(get_profile_service)],
):
    if payload.event_type == "exit" and payload.exit_code is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="exit_code cannot be null for exit event",
        )

    event = RuntimeEvent(
        event_id=payload.event_id,
        profile_id=payload.profile_id,
        runtime_instance_id=payload.runtime_instance_id,
        event_type=payload.event_type,
        exit_code=payload.exit_code,
        exit_reason=payload.exit_reason,
        config_version=payload.config_version,
        payload=payload.payload,
    )
    res = await service.process_runtime_event(event)
    coord = getattr(request.app.state, "coordinator", None)
    if coord:
        coord.publish_profile_change_later(payload.profile_id)
    return res


v1_router.include_router(profile_router)
v1_router.include_router(group_router)
v1_router.include_router(proxy_router)
v1_router.include_router(settings_router)
