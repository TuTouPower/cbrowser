"""Authenticated service RPC for the Docker Supervisor."""

import hmac
from pathlib import Path
from typing import Annotated

from cbrowser.api.v1 import router as runtime_api
from cbrowser.api.v1.deps import get_profile_service
from cbrowser.domain.models import (
    ConfigVersionResponse,
    PreviewObservedRequest,
    ProfileResponse,
    ProfileRuntimeResponse,
    RuntimeDesiredStateRequest,
    RuntimeEventResponse,
)
from cbrowser.preview import clear_preview
from cbrowser.secret_files import read_secret_file
from cbrowser.api.state_projection import profile_state_from_runtime
from cbrowser.shared.state_protocol import (
    API_EPOCH,
    MAX_STATE_BATCH,
    StateSnapshot,
)
from cbrowser.service_errors import ServiceNotConfiguredError
from cbrowser.services.profile_service import ProfileNotFoundError, ProfileService
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, SecretStr

bearer = HTTPBearer(auto_error=False, scheme_name="SupervisorServiceBearer")


def read_supervisor_token(path: Path | str | None) -> SecretStr | None:
    if path is None:
        return None
    return SecretStr(
        read_secret_file(path, label="Supervisor service token", minimum_bytes=32)
    )


def require_supervisor(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> None:
    token = getattr(request.app.state, "supervisor_token", None)
    if token is None:
        raise ServiceNotConfiguredError("Supervisor RPC is not configured")
    if credentials is None or not hmac.compare_digest(
        credentials.credentials.encode("utf-8"),
        token.get_secret_value().encode("utf-8"),
    ):
        raise HTTPException(
            401,
            "Invalid Supervisor credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )


supervisor_router = APIRouter(
    prefix="/api/v1/internal/supervisor",
    tags=["internal-supervisor"],
    dependencies=[Depends(require_supervisor)],
)


@supervisor_router.get("/health")
def supervisor_rpc_health() -> dict[str, str]:
    return {"status": "ok"}


@supervisor_router.get(
    "/state/snapshot",
    response_model=StateSnapshot,
    include_in_schema=False,
)
async def get_state_snapshot(
    service: Annotated[ProfileService, Depends(get_profile_service)],
    cursor: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_STATE_BATCH)] = MAX_STATE_BATCH,
) -> StateSnapshot:
    """One keyset batch of the minimal Supervisor state protocol.

    One SELECT per batch regardless of Profile count; the caller
    follows ``next_cursor`` until it is null, and only a fully read
    snapshot of one epoch may act as the coordination authority.
    """
    runtimes = await service.list_runtime_batch(
        after_profile_id=cursor, limit=limit
    )
    idle_sleep = await service.get_idle_sleep_policy()
    states = [profile_state_from_runtime(rt) for rt in runtimes]
    next_cursor = (
        states[-1].profile_id if len(states) == limit and states else None
    )
    return StateSnapshot(
        api_epoch=API_EPOCH,
        profiles=states,
        idle_sleep=idle_sleep,
        next_cursor=next_cursor,
    )


@supervisor_router.patch(
    "/profiles/{profile_id}/runtime/desired-state",
    response_model=ProfileRuntimeResponse,
    status_code=status.HTTP_200_OK,
)
async def supervisor_set_desired_state(
    profile_id: str,
    payload: RuntimeDesiredStateRequest,
    request: Request,
    response: Response,
    service: Annotated[ProfileService, Depends(get_profile_service)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    x_operation_id: Annotated[str | None, Header(alias="X-Operation-ID")] = None,
    operation_id: Annotated[str | None, Query()] = None,
    x_cbrowser_intent_source: Annotated[
        str | None, Header(alias="X-Cbrowser-Intent-Source")
    ] = None,
    x_cbrowser_expected_intent_generation: Annotated[
        int | None, Header(alias="X-Cbrowser-Expected-Intent-Generation")
    ] = None,
    x_cbrowser_idle_decision_at: Annotated[
        str | None, Header(alias="X-Cbrowser-Idle-Decision-At")
    ] = None,
):
    source = (x_cbrowser_intent_source or "manual").strip()
    if source not in ("manual", "idle_sleep", "wake"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Unsupported X-Cbrowser-Intent-Source",
        )
    op_id = runtime_api.resolve_operation_id(
        idempotency_key, x_operation_id, operation_id
    )
    return await runtime_api.apply_desired_state_intent(
        profile_id,
        payload.desired_state,
        request,
        response,
        service,
        op_id=op_id,
        source=source,
        expected_intent_generation=x_cbrowser_expected_intent_generation,
        decision_at=(
            float(x_cbrowser_idle_decision_at)
            if x_cbrowser_idle_decision_at is not None
            and x_cbrowser_idle_decision_at.strip()
            else None
        ),
    )


# Reuse the canonical API handlers and their service transactions. This service
# surface grants configuration reads, runtime intent and reports, never Profile CRUD.
# t083: the former GET /profiles (rich list) and GET /profiles/{id}/runtime
# (UI aggregate) routes are deleted — Supervisor coordination consumes
# only the minimal batch state protocol below (GET /state/snapshot plus
# pushed StateChangeNotice), never the UI runtime response.
for path, method, endpoint, response_model in (
    ("/profiles/{profile_id}", "GET", runtime_api.get_profile, ProfileResponse),
    (
        "/profiles/{profile_id}/versions/{version}",
        "GET",
        runtime_api.get_version,
        ConfigVersionResponse,
    ),
    ("/runtimes/bind", "POST", runtime_api.bind_runtime, ProfileRuntimeResponse),
    (
        "/runtimes/observed",
        "POST",
        runtime_api.report_observed_state,
        ProfileRuntimeResponse,
    ),
    (
        "/runtimes/events",
        "POST",
        runtime_api.report_runtime_event,
        RuntimeEventResponse,
    ),
):
    supervisor_router.add_api_route(
        path, endpoint, methods=[method], response_model=response_model
    )


class ProxyCredentialsResponse(BaseModel):
    """Current proxy credentials for the Supervisor's Browser sandbox.

    ``proxy_credential_revision`` is the revision frozen in the bound config
    version; ``credential_revision`` is the proxy's current revision. The
    Supervisor refuses to launch when they disagree (AC-007).
    """

    scheme: str
    host: str
    port: int
    username: str | None = None
    password: str | None = None
    credential_revision: int
    proxy_credential_revision: int | None = None


@supervisor_router.get(
    "/proxies/{proxy_id}/credentials",
    response_model=ProxyCredentialsResponse,
    include_in_schema=False,
)
async def get_proxy_credentials(
    proxy_id: str,
    profile_id: Annotated[str, Query()],
    version: Annotated[int, Query(ge=1)],
    service: Annotated[ProfileService, Depends(get_profile_service)],
) -> ProxyCredentialsResponse:
    """Return current proxy credentials plus the version's frozen revision.

    Read-only service-plane RPC protected by the Supervisor bearer token. The
    password is returned only over this internal channel and is never logged.
    Both reads go through the service/repository layer: the frozen revision
    comes from the domain config-version snapshot, the live credentials from
    the proxy library.
    """
    try:
        snapshot = await service.get_config_version(profile_id, version)
    except ProfileNotFoundError:
        raise HTTPException(404, "Config version not found") from None
    cfg = snapshot.config if isinstance(snapshot.config, dict) else {}
    if cfg.get("proxy_id") != proxy_id:
        raise HTTPException(404, "Proxy credentials not found")
    creds = await service.get_proxy_credentials(proxy_id)
    if creds is None:
        raise HTTPException(404, "Proxy credentials not found")
    return ProxyCredentialsResponse(
        **creds,
        proxy_credential_revision=snapshot.proxy_credential_revision,
    )


@supervisor_router.post(
    "/profiles/{profile_id}/preview",
    include_in_schema=False,
)
async def report_preview_observation(
    profile_id: str,
    payload: PreviewObservedRequest,
    request: Request,
    service: Annotated[ProfileService, Depends(get_profile_service)],
):
    accepted = await service.record_preview_capture(
        profile_id,
        payload.captured_at,
        payload.runtime_instance_id,
        payload.policy_epoch,
    )
    if not accepted:
        directory = service.get_preview_dir(profile_id)
        if directory is not None:
            clear_preview(directory)
        return {"status": "ok"}
    coordinator = getattr(request.app.state, "coordinator", None)
    if coordinator is not None:
        await coordinator.publish_profile_preview(profile_id, payload.captured_at)
    return {"status": "ok"}
