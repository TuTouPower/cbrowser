"""Independent automation-token CDP endpoint proxied through Supervisor."""

from __future__ import annotations

import asyncio
import inspect
import logging
from typing import Annotated
from urllib.parse import quote, urlsplit

import websockets
from cbrowser.domain.models import AuthenticatedSession
from cbrowser.api.v1.router import get_profile_service
from cbrowser.auth.dependencies import require_user_session
from cbrowser.domain.models import AutomationEndpointResponse
from cbrowser.services.profile_service import ProfileNotFoundError, ProfileService
from cbrowser.shared.runtime_tuning import wake_timeout_seconds
from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket
from pydantic import SecretStr

automation_router = APIRouter(prefix="/api/v1", tags=["automation"])
logger = logging.getLogger("cbrowser.api.automation")


def _cdp_path(profile_id: str) -> str:
    return f"/api/v1/automation/profiles/{profile_id}/cdp"


def _bearer_token(authorization: str) -> str:
    scheme, _, token = authorization.partition(" ")
    return token.strip() if scheme.lower() == "bearer" else ""


async def _accept_and_close(
    websocket: WebSocket, *, code: int, reason: str | None = None
) -> None:
    """Accept before closing so real ASGI/uvicorn clients receive the explicit
    application close code (4404/4503) instead of HTTP 403."""
    await websocket.accept()
    if reason is None:
        await websocket.close(code=code)
    else:
        await websocket.close(code=code, reason=reason)


def _resolve_profile_service(
    websocket: WebSocket, coordinator: object
) -> ProfileService | None:
    service = getattr(websocket.app.state, "profile_service", None)
    if service is not None:
        return service
    overrides = getattr(websocket.app, "dependency_overrides", None) or {}
    provider = overrides.get(get_profile_service)
    if callable(provider):
        provided = provider()
        if provided is not None:
            return provided
    return getattr(coordinator, "profile_service", None) or getattr(
        coordinator, "_profile_service", None
    )


@automation_router.get(
    "/profiles/{profile_id}/automation",
    response_model=AutomationEndpointResponse,
)
async def automation_status(
    profile_id: str,
    request: Request,
    session: Annotated[AuthenticatedSession, Depends(require_user_session)],
    service: Annotated[ProfileService, Depends(get_profile_service)],
):
    try:
        runtime = await service.get_runtime(profile_id)
    except ProfileNotFoundError:
        raise HTTPException(404, f"Profile {profile_id} not found") from None
    coordinator = getattr(request.app.state, "coordinator", None)
    return AutomationEndpointResponse(
        profile_id=profile_id,
        cdp_ws_path=_cdp_path(profile_id),
        supervisor_configured=bool(coordinator and coordinator.is_enabled()),
        runtime_observed_state=runtime.observed_state,
        runtime_instance_id=runtime.runtime_instance_id,
    )


def _supervisor_ws_url(base_url: str, profile_id: str) -> str:
    parsed = urlsplit(base_url)
    scheme = "wss" if parsed.scheme == "https" else "ws"
    return f"{scheme}://{parsed.netloc}/supervisor/v1/profiles/{quote(profile_id, safe='')}/cdp"


def wake_wait_budget_seconds() -> float:
    """t118 AC-007: API automation wait consumes the shared wake timeout."""
    return max(0.2, wake_timeout_seconds())


def _websocket_kwargs() -> dict:
    kwargs = {
        "max_size": 32 * 1024 * 1024,
        "ping_interval": 10,
        "ping_timeout": 10,
    }
    if "proxy" in inspect.signature(websockets.connect).parameters:
        kwargs["proxy"] = None
    return kwargs


async def _claim_control_or_close(
    websocket: WebSocket,
    control_service: Any,
    profile_id: str,
    token_id: str,
    *,
    accept_before_close: bool = False,
) -> tuple[int | None, bool]:
    """Claim exclusive automation control or close WebSocket with mapped close code."""
    try:
        state, _ = await control_service.claim(profile_id, token_id, None)
        return state.generation, True
    except Exception as exc:  # noqa: BLE001 - mapped to close codes
        from cbrowser.services.control_service import (
            ControlConflictError,
            ControlNotFoundError,
        )

        if isinstance(exc, ControlNotFoundError):
            code, reason = 4404, None
        elif isinstance(exc, ControlConflictError):
            logger.warning(
                "Automation CDP rejected by control: profile=%s code=%s",
                profile_id,
                exc.code,
            )
            code, reason = 4403, "control_revoked"
        else:
            logger.warning(
                "Automation CDP control claim failed: profile=%s error=%s",
                profile_id,
                type(exc).__name__,
            )
            code, reason = 1011, None
        if accept_before_close:
            await _accept_and_close(websocket, code=code, reason=reason)
        elif reason is not None:
            await websocket.close(code=code, reason=reason)
        else:
            await websocket.close(code=code)
        return None, False


@automation_router.websocket("/automation/profiles/{profile_id}/cdp")
async def automation_cdp(websocket: WebSocket, profile_id: str):
    token = _bearer_token(websocket.headers.get("authorization", ""))
    auth_service = getattr(websocket.app.state, "auth_service", None)
    if auth_service is None or not token:
        logger.warning("Automation CDP rejected: missing token")
        await websocket.close(code=4401)
        return
    from cbrowser.shared.client_ip import resolve_client_ip

    client_ip = resolve_client_ip(
        websocket.client.host if websocket.client else None,
        websocket.headers.get("x-forwarded-for"),
        getattr(websocket.app.state, "trusted_proxy_cidrs", []),
    )
    allowed, reason = await auth_service.authorize_automation(
        token, profile_id, client_ip=client_ip
    )
    if not allowed:
        logger.warning(
            "Automation CDP rejected: profile=%s reason=%s", profile_id, reason
        )
        await websocket.close(code=4408 if reason == "rate_limited" else 4401)
        return

    coordinator = getattr(websocket.app.state, "coordinator", None)
    supervisor_token = getattr(websocket.app.state, "supervisor_token", None)
    if (
        coordinator is None
        or not coordinator.is_enabled()
        or not isinstance(supervisor_token, SecretStr)
    ):
        await websocket.close(code=1011)
        return

    # t031 + t113 f025: verify token identity, profile stop source, and implicit
    # control claim BEFORE any wake DB write or Supervisor automation demand so
    # rejected/conflicted handshakes never wake sleeping instances or leak demand.
    token_id = await auth_service.resolve_automation_token_id(token)
    if token_id is None:
        logger.warning(
            "Automation CDP rejected: profile=%s missing token identity",
            profile_id,
        )
        await websocket.close(code=4401)
        return

    service = _resolve_profile_service(websocket, coordinator)
    should_wait_running = False
    needs_wake = False
    wake_expected_generation: int | None = None
    if service is not None:
        try:
            rt = await service.get_runtime(profile_id)
            if (
                rt.desired_state == "stopped"
                and getattr(rt, "desired_state_source", "manual") == "idle_sleep"
            ):
                needs_wake = True
                wake_expected_generation = getattr(rt, "intent_generation", None)
                should_wait_running = True
            elif rt.desired_state == "stopped":
                await _accept_and_close(
                    websocket, code=4404, reason="manually_stopped"
                )
                return
            elif rt.desired_state == "running" and rt.observed_state != "running":
                should_wait_running = True
        except ProfileNotFoundError:
            await _accept_and_close(websocket, code=4404)
            return

    control_generation: int | None = None
    control_service = getattr(websocket.app.state, "control_service", None)
    if control_service is not None:
        control_generation, ok = await _claim_control_or_close(
            websocket, control_service, profile_id, token_id
        )
        if not ok:
            return
    else:
        logger.warning(
            "Automation CDP without control service: profile=%s "
            "(pre-t031 degraded path)",
            profile_id,
        )

    registry = getattr(websocket.app.state, "automation_tunnels", None)
    tunnel_record = None
    upstream = None
    tasks = []
    demand_acquired = False
    handed_off_to_supervisor = False
    closed_by_precheck = False
    try:
        if service is not None and needs_wake:
            await service.set_desired_state(
                profile_id,
                "running",
                source="wake",
                expected_intent_generation=wake_expected_generation,
            )
            coordinator.publish_profile_change_later(profile_id)
            coordinator.trigger_reconcile(profile_id)
        if service is not None and hasattr(service, "note_consumer_demand"):
            await service.note_consumer_demand(profile_id)
        if hasattr(coordinator, "request_consumer_demand"):
            demand = await coordinator.request_consumer_demand(
                profile_id, automation=True, active=True
            )
            demand_acquired = True
            if demand.get("status") == "manually_stopped":
                await _accept_and_close(
                    websocket, code=4404, reason="manually_stopped"
                )
                closed_by_precheck = True
                return
            if demand.get("waking"):
                should_wait_running = True
        if service is not None and should_wait_running:
            wake_timeout = wake_wait_budget_seconds()
            deadline = asyncio.get_running_loop().time() + wake_timeout
            while asyncio.get_running_loop().time() < deadline:
                rt_now = await service.get_runtime(profile_id)
                if rt_now.observed_state == "running":
                    break
                if (
                    rt_now.desired_state == "stopped"
                    and getattr(rt_now, "desired_state_source", "manual") == "manual"
                ):
                    await _accept_and_close(
                        websocket, code=4404, reason="manually_stopped"
                    )
                    closed_by_precheck = True
                    return
                await asyncio.sleep(0.1)
            else:
                await _accept_and_close(
                    websocket, code=4503, reason="wake_timeout"
                )
                closed_by_precheck = True
                return
        if control_service is not None and should_wait_running:
            # Supervisor's container startup emits profile_restart (/close-tunnels),
            # bumping control generation during wake; refresh claim before tunneling.
            control_generation, ok = await _claim_control_or_close(
                websocket,
                control_service,
                profile_id,
                token_id,
                accept_before_close=True,
            )
            if not ok:
                closed_by_precheck = True
                return

        await websocket.accept()
        if registry is not None:
            tunnel_record = registry.register(
                profile_id,
                lambda: websocket.close(
                    code=4403, reason="control_revoked"
                ),
                generation=control_generation,
                agent_instance_id=token_id,
                agent_session_id=None,
            )
        forward_headers = {
            "Authorization": f"Bearer {supervisor_token.get_secret_value()}"
        }
        if control_generation is not None:
            # The Supervisor rejects forwarded handshakes at or below
            # its fenced generation (stale API processes after takeover).
            forward_headers["X-cbrowser-Control-Generation"] = str(
                control_generation
            )
        upstream = await websockets.connect(
            _supervisor_ws_url(coordinator.supervisor_url, profile_id),
            additional_headers=forward_headers,
            **_websocket_kwargs(),
        )
        handed_off_to_supervisor = True

        async def client_to_supervisor():
            while True:
                message = await websocket.receive()
                if message["type"] == "websocket.disconnect":
                    return
                if message.get("text") is not None:
                    await upstream.send(message["text"])
                elif message.get("bytes") is not None:
                    await upstream.send(message["bytes"])

        async def supervisor_to_client():
            async for message in upstream:
                if isinstance(message, bytes):
                    await websocket.send_bytes(message)
                else:
                    await websocket.send_text(message)

        tasks = [
            asyncio.create_task(client_to_supervisor(), name="client_to_supervisor"),
            asyncio.create_task(supervisor_to_client(), name="supervisor_to_client"),
        ]
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        logger.warning(
            "Automation CDP task finished: profile=%s done=%s",
            profile_id,
            [task.get_name() for task in done],
        )
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        for task in done:
            task.result()
    except Exception as exc:  # noqa: BLE001 - tunnel teardown must not crash the API
        logger.warning(
            "Automation CDP tunnel closed: profile=%s error_type=%s",
            profile_id,
            type(exc).__name__,
        )
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        # t055 A10: read the peer's close code BEFORE the local close.
        # After a local close websockets reports our own 1000 when the
        # peer never closed, so a later read would propagate a code the
        # peer never sent. A client that left first suppresses
        # propagation even when a code is present: the client is gone,
        # and the code no longer describes this tunnel's ending.
        peer_close_code = (
            upstream.close_code if upstream is not None else None
        )
        client_initiated_close = any(
            task.get_name() == "client_to_supervisor"
            and task.done()
            and not task.cancelled()
            and task.exception() is None
            for task in tasks
        )
        if upstream is not None:
            try:
                await upstream.close()
            except Exception as exc:  # noqa: BLE001 - a failing close must not block the client close
                logger.warning(
                    "Automation CDP upstream close failed: profile=%s error_type=%s",
                    profile_id,
                    type(exc).__name__,
                )
        if tunnel_record is not None and registry is not None:
            registry.unregister(tunnel_record.tunnel_id)
        if (
            demand_acquired
            and not handed_off_to_supervisor
            and hasattr(coordinator, "request_consumer_demand")
            and (registry is None or not registry.list_for_profile(profile_id))
        ):
            try:
                await coordinator.request_consumer_demand(
                    profile_id, automation=True, active=False
                )
            except Exception as exc_release:  # noqa: BLE001 - best-effort cleanup on failed handshake
                logger.warning(
                    "Automation CDP failed releasing demand: profile=%s error_type=%s",
                    profile_id,
                    type(exc_release).__name__,
                )
        if not closed_by_precheck:
            try:
                # Propagate the control-revoked close from the Supervisor
                # proxy; dropping it would turn a 4403 takeover into a
                # generic 1000 for the client.
                if (
                    peer_close_code is not None
                    and peer_close_code != 1005
                    and not client_initiated_close
                ):
                    await websocket.close(code=peer_close_code)
                else:
                    await websocket.close()
            except Exception:  # noqa: BLE001 - already-closed client socket is harmless
                pass
