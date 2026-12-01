"""Authenticated environment preview thumbnail read endpoint (t040)."""

from __future__ import annotations

import json
from typing import Annotated

from cbrowser.domain.models import AuthenticatedSession
from cbrowser.api.v1.deps import get_profile_service
from cbrowser.auth.dependencies import require_csrf_and_origin, require_user_session
from cbrowser.preview import read_policy, read_preview
from cbrowser.services.profile_service import ProfileNotFoundError, ProfileService
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

preview_router = APIRouter(prefix="/api/v1", tags=["profiles"])

_NOT_FOUND = "Preview not found"


class PreviewInterestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    active: bool = True
    ttl_seconds: float | None = Field(default=None, gt=0, le=300)


class PreviewInterestResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    profile_id: str
    active: bool
    capture_preview_enabled: bool


@preview_router.get(
    "/profiles/{profile_id}/preview",
    response_class=FileResponse,
    responses={
        200: {
            "content": {
                "image/jpeg": {"schema": {"type": "string", "format": "binary"}}
            },
            "description": "Latest environment preview JPEG",
        }
    },
)
async def get_preview(
    profile_id: str,
    request: Request,
    session: Annotated[AuthenticatedSession, Depends(require_user_session)],
    service: Annotated[ProfileService, Depends(get_profile_service)],
):
    policy_row = await service.get_preview_policy(profile_id)
    if policy_row is None:
        raise HTTPException(status_code=404, detail=_NOT_FOUND)
    if not policy_row[0]:
        raise HTTPException(status_code=404, detail=_NOT_FOUND)
    if hasattr(service, "note_consumer_demand"):
        await service.note_consumer_demand(profile_id)
    coordinator = getattr(request.app.state, "coordinator", None)
    if coordinator is not None and hasattr(coordinator, "set_preview_interest"):
        await coordinator.set_preview_interest(
            profile_id, active=True, observer_id=session.id
        )
    epoch = policy_row[1]
    directory = service.get_preview_dir(profile_id)
    if directory is None:
        raise HTTPException(status_code=404, detail=_NOT_FOUND)
    policy = read_policy(directory)
    if policy is None:
        raise HTTPException(status_code=404, detail=_NOT_FOUND)
    try:
        runtime = await service.get_runtime(profile_id)
    except ProfileNotFoundError:
        raise HTTPException(status_code=404, detail=_NOT_FOUND) from None
    snapshot = read_preview(
        directory, policy, epoch=epoch, runtime_instance_id=runtime.runtime_instance_id
    )
    if snapshot is None:
        raise HTTPException(status_code=404, detail=_NOT_FOUND)
    meta, jpeg = snapshot
    etag = json.dumps(f"{meta.captured_at}:{meta.image_sha256}")
    headers = {
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
        "ETag": etag,
    }
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return Response(
        jpeg,
        media_type="image/jpeg",
        headers=headers,
    )


@preview_router.post(
    "/profiles/{profile_id}/preview/interest",
    response_model=PreviewInterestResponse,
    dependencies=[Depends(require_csrf_and_origin)],
)
async def update_preview_interest(
    profile_id: str,
    payload: PreviewInterestRequest,
    request: Request,
    session: Annotated[AuthenticatedSession, Depends(require_user_session)],
    service: Annotated[ProfileService, Depends(get_profile_service)],
):
    policy_row = await service.get_preview_policy(profile_id)
    if policy_row is None:
        raise HTTPException(status_code=404, detail=_NOT_FOUND)
    enabled = bool(policy_row[0])
    # Explicit capture_preview=False always overrides preview interest.
    effective_active = bool(payload.active and enabled)
    if effective_active and hasattr(service, "note_consumer_demand"):
        await service.note_consumer_demand(profile_id)
    coordinator = getattr(request.app.state, "coordinator", None)
    if coordinator is not None and hasattr(coordinator, "set_preview_interest"):
        await coordinator.set_preview_interest(
            profile_id,
            active=effective_active,
            ttl_seconds=payload.ttl_seconds,
            observer_id=session.id,
        )
    return PreviewInterestResponse(
        profile_id=profile_id,
        active=effective_active,
        capture_preview_enabled=enabled,
    )


@preview_router.delete(
    "/profiles/{profile_id}/preview/interest",
    response_model=PreviewInterestResponse,
    dependencies=[Depends(require_csrf_and_origin)],
)
async def release_preview_interest(
    profile_id: str,
    request: Request,
    session: Annotated[AuthenticatedSession, Depends(require_user_session)],
    service: Annotated[ProfileService, Depends(get_profile_service)],
):
    policy_row = await service.get_preview_policy(profile_id)
    if policy_row is None:
        raise HTTPException(status_code=404, detail=_NOT_FOUND)
    coordinator = getattr(request.app.state, "coordinator", None)
    if coordinator is not None and hasattr(coordinator, "set_preview_interest"):
        await coordinator.set_preview_interest(
            profile_id, active=False, observer_id=session.id
        )
    return PreviewInterestResponse(
        profile_id=profile_id,
        active=False,
        capture_preview_enabled=bool(policy_row[0]),
    )
