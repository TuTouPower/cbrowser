"""FastAPI Internal Control Server for cbrowser Supervisor.

AC-003:
- Authenticated HTTP control plane using Bearer token from external token file.
- Unauthorized requests rejected with 401.
- Endpoints:
  - GET /supervisor/v1/health
  - GET /supervisor/v1/profiles/{profile_id}/status
  - POST /supervisor/v1/profiles/reset-blocked
"""

from __future__ import annotations

import asyncio
import hmac
import inspect
import logging
import os
import time
from types import SimpleNamespace
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import quote

import websockets
from cbrowser.domain.models import (
    PreviewPolicySyncRequest,
    ProfileConfig,
)
from cbrowser.shared.state_protocol import StateChangeNotice
from cbrowser.secret_files import read_secret_file
from cbrowser.services.tunnel_registry import AutomationTunnelRegistry
from cbrowser.supervisor.core import (
    LifecycleConflictError,
    RuntimeUnavailableError,
    SupervisorCore,
)
from cbrowser.supervisor.path_validator import (
    managed_socket_target,
    resolve_socket_root,
)
from cbrowser.supervisor.port_allocator import (
    PortAllocationBlockedError,
    PortPoolExhaustedError,
)
from cbrowser.supervisor.protocol import (
    ProfileRuntimeStatus,
    ReadinessResponse,
    ReconcileAllResponse,
    ResetBlockedRequest,
    ResetBlockedResponse,
    PreviewPolicySyncResponse,
    SearchDefaultsRetryRequest,
    SearchDefaultsStatusResponse,
    TransportObservationResponse,
    AnswerAttendantDialogRequest,
    AnswerAttendantDialogResponse,
    AttendantDialogsResponse,
    CloseTunnelsRequest,
    CloseTunnelsResponse,
)
from fastapi import Depends, FastAPI, Header, HTTPException, Request, WebSocket, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, SecretStr
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger("cbrowser.supervisor.control_server")


class _PreviewInterestPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    active: bool = True
    ttl_seconds: float | None = None


class _ConsumerDemandPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    viewer_handshake: bool = False
    automation: bool = False
    active: bool = True


def _bearer_token(authorization: str) -> str:
    scheme, _, token = authorization.partition(" ")
    return token.strip() if scheme.lower() == "bearer" else ""


_SUPERVISOR_ERROR_NAMES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    409: "conflict",
    502: "bad_gateway",
    503: "service_unavailable",
}


def _supervisor_error_content(status_code: int, message: str) -> dict:
    """Unified ErrorResponse body (t056 A15): the same ``error`` /
    ``message`` / ``retryable`` shape the API returns."""
    return {
        "error": _SUPERVISOR_ERROR_NAMES.get(status_code, "http_error"),
        "message": message,
        "retryable": status_code == 503,
    }


def create_control_app(
    core: SupervisorCore,
    token_file: Path | str,
) -> FastAPI:
    app = FastAPI(title="cbrowser Supervisor Control API", version="1.0.0")

    # t056 A15: the Supervisor answers failures in the same ErrorResponse
    # shape as the API, so the Coordinator can parse and preserve the
    # downstream error code and message instead of a bare detail string.
    # Registered under Starlette's HTTPException (t056 A15): FastAPI's
    # HTTPException subclasses it, so this catches both route-raised
    # errors and routing 404s (which Starlette raises itself).
    @app.exception_handler(StarletteHTTPException)
    async def supervisor_http_exception_handler(
        request: Request, exc: HTTPException
    ):
        detail = exc.detail
        message = detail if isinstance(detail, str) else "Request failed"
        return JSONResponse(
            status_code=exc.status_code,
            headers=exc.headers,
            content=_supervisor_error_content(exc.status_code, message),
        )

    @app.exception_handler(RequestValidationError)
    async def supervisor_validation_exception_handler(
        request: Request, exc: RequestValidationError
    ):
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={
                "error": "validation_error",
                "message": "Invalid request payload",
                "details": [
                    {
                        "loc": err.get("loc", []),
                        "msg": err.get("msg", "Invalid value"),
                        "type": err.get("type", "value_error"),
                    }
                    for err in exc.errors()
                ],
                "retryable": False,
            },
        )

    @app.exception_handler(Exception)
    async def supervisor_generic_exception_handler(
        request: Request, exc: Exception
    ):
        logger.error("Unhandled Supervisor error: %s", type(exc).__name__)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=_supervisor_error_content(
                status.HTTP_500_INTERNAL_SERVER_ERROR,
                "An internal server error occurred",
            ),
        )

    # t031: live Supervisor-layer tunnels + the generation fence.
    # Direct Supervisor-token holders are infrastructure-trusted (the
    # token is the inter-service credential); automation clients are
    # fenced at the API proxy, and forwarded handshakes carrying a
    # generation at or below the fence are stale and rejected here.
    app.state.supervisor_tunnels = AutomationTunnelRegistry(
        layer="supervisor"
    )

    try:
        expected_token = SecretStr(
            read_secret_file(
                token_file,
                label="Supervisor control token",
                minimum_bytes=32,
            )
        )
    except RuntimeError as exc:
        raise ValueError(str(exc)) from None

    def verify_token(authorization: Annotated[str | None, Header()] = None) -> None:
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing or invalid Bearer authorization header",
                headers={"WWW-Authenticate": "Bearer"},
            )
        provided_token = authorization[len("Bearer ") :].strip()
        if not hmac.compare_digest(
            provided_token.encode("utf-8"),
            expected_token.get_secret_value().encode("utf-8"),
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Unauthorized supervisor token",
                headers={"WWW-Authenticate": "Bearer"},
            )

    @app.get("/supervisor/v1/health", dependencies=[Depends(verify_token)])
    async def health():
        return {"status": "ok", "role": "supervisor"}

    @app.post(
        "/supervisor/v1/state-changes",
        dependencies=[Depends(verify_token)],
    )
    async def state_changes(notice: StateChangeNotice):
        # t083: pushed minimal state from the API.  Applying it marks
        # the Profiles dirty; the runner's loop drains the dirty set
        # into a targeted scan/recovery pass within the same tick
        # cadence, so intent changes enter coordination in seconds.
        core.state_cache.apply_notice(notice)
        return {"status": "ok"}

    @app.get(
        "/supervisor/v1/profiles/{profile_id}/status",
        response_model=ProfileRuntimeStatus,
        dependencies=[Depends(verify_token)],
    )
    async def get_status(profile_id: str):
        session = core._sessions.get(profile_id)
        # t083: persisted state comes from the minimal state cache;
        # an unknown/unauthoritative state is the former query failure.
        cached = await core._state_entry(profile_id)
        if cached is None:
            raise HTTPException(503, "Persisted runtime state is unavailable")
        runtime = SimpleNamespace(
            runtime_instance_id=cached.get("runtime_instance_id"),
            observed_state=cached.get("observed_state"),
            desired_state=cached.get("desired_state"),
            restart_blocked=cached.get("restart_blocked", False),
            failure_count=cached.get("failure_count", 0),
        )
        if session and session.runtime_instance_id == runtime.runtime_instance_id:
            return ProfileRuntimeStatus(
                profile_id=profile_id,
                runtime_instance_id=session.runtime_instance_id,
                observed_state=session.observed_state,
                desired_state=runtime.desired_state,
                udp_mux_port=session.udp_mux_port,
                browser_container_id=session.browser_container_id,
                stream_container_id=session.stream_container_id,
                restart_blocked=runtime.restart_blocked,
                failure_count=runtime.failure_count,
            )
        else:
            return ProfileRuntimeStatus(
                profile_id=profile_id,
                runtime_instance_id=runtime.runtime_instance_id,
                observed_state=runtime.observed_state,
                desired_state=runtime.desired_state,
                udp_mux_port=None,
                browser_container_id=None,
                stream_container_id=None,
                restart_blocked=runtime.restart_blocked,
                failure_count=runtime.failure_count,
            )

    @app.get(
        "/supervisor/v1/profiles/{profile_id}/search-defaults",
        response_model=SearchDefaultsStatusResponse,
        dependencies=[Depends(verify_token)],
    )
    async def get_search_defaults(profile_id: str):
        instance_id, search_defaults = await core.get_search_defaults(profile_id)
        return SearchDefaultsStatusResponse(
            profile_id=profile_id,
            runtime_instance_id=instance_id,
            search_defaults=search_defaults,
        )

    @app.get(
        "/supervisor/v1/profiles/{profile_id}/transport",
        response_model=TransportObservationResponse,
        dependencies=[Depends(verify_token)],
    )
    async def get_transport(profile_id: str):
        observation = core.get_transport_observation(profile_id)
        return TransportObservationResponse(
            profile_id=profile_id,
            runtime_instance_id=observation.runtime_instance_id,
            transport=observation,
        )

    @app.post(
        "/supervisor/v1/reconcile",
        response_model=ReconcileAllResponse,
        dependencies=[Depends(verify_token)],
    )
    async def reconcile_all():
        return await core.reconcile_all()

    @app.get(
        "/supervisor/v1/readiness",
        response_model=ReadinessResponse,
        dependencies=[Depends(verify_token)],
    )
    async def readiness():
        return await core.readiness()

    @app.post(
        "/supervisor/v1/profiles/search-defaults/retry",
        dependencies=[Depends(verify_token)],
    )
    async def retry_search_defaults(req: SearchDefaultsRetryRequest):
        try:
            await core.retry_search_defaults(
                req.profile_id, req.runtime_instance_id, req.request_id
            )
        except LifecycleConflictError:
            raise HTTPException(409, "Conflicting lifecycle operation") from None
        except RuntimeUnavailableError:
            raise HTTPException(503, "Runtime agent unavailable") from None
        return {"status": "ok"}

    @app.post(
        "/supervisor/v1/profiles/{profile_id}/preview-policy",
        response_model=PreviewPolicySyncResponse,
        dependencies=[Depends(verify_token)],
    )
    async def sync_preview_policy(
        profile_id: str, req: PreviewPolicySyncRequest
    ):
        await core.apply_preview_policy(profile_id, req)
        return PreviewPolicySyncResponse()

    @app.post(
        "/supervisor/v1/profiles/{profile_id}/preview-interest",
        dependencies=[Depends(verify_token)],
    )
    async def sync_preview_interest(
        profile_id: str, req: _PreviewInterestPayload
    ):
        if hasattr(core, "set_preview_interest"):
            await core.set_preview_interest(
                profile_id, bool(req.active), req.ttl_seconds
            )
        return {
            "profile_id": profile_id,
            "active": bool(req.active),
            "ttl_seconds": req.ttl_seconds,
        }

    @app.post(
        "/supervisor/v1/profiles/{profile_id}/consumer-demand",
        dependencies=[Depends(verify_token)],
    )
    async def sync_consumer_demand(
        profile_id: str, req: _ConsumerDemandPayload
    ):
        if hasattr(core, "handle_consumer_demand"):
            return await core.handle_consumer_demand(
                profile_id,
                viewer_handshake=req.viewer_handshake,
                automation=req.automation,
                active=req.active,
            )
        return {
            "profile_id": profile_id,
            "stream_requested": False,
            "status": "unsupported",
            "waking": False,
        }

    @app.post(
        "/supervisor/v1/profiles/reset-blocked",
        response_model=ResetBlockedResponse,
        dependencies=[Depends(verify_token)],
    )
    async def reset_blocked(
        req: ResetBlockedRequest,
        operation_id: Annotated[str, Header(alias="Idempotency-Key", min_length=1)],
    ):
        await core.reset_blocked(req.profile_id, operation_id)
        return ResetBlockedResponse(profile_id=req.profile_id)

    @app.get(
        "/supervisor/v1/profiles/{profile_id}/resources",
        dependencies=[Depends(verify_token)],
    )
    async def resources(profile_id: str):
        from dataclasses import asdict

        decision = (
            core.resource_monitor.policy.get_decision(profile_id)
            if core.resource_monitor is not None
            else None
        )
        return {
            "profile_id": profile_id,
            "decision": asdict(decision) if decision else None,
        }

    @app.post(
        "/supervisor/v1/profiles/{profile_id}/control/close-tunnels",
        response_model=CloseTunnelsResponse,
        dependencies=[Depends(verify_token)],
    )
    async def close_control_tunnels(
        profile_id: str, req: CloseTunnelsRequest
    ):
        """t031: close every live Supervisor tunnel for the profile.

        Called by the API coordinator during a takeover (control moves
        to the user). The generation fence advances even when no tunnel
        is live, so stale forwarded handshakes stay rejected. The
        resident dialog attendant is released best-effort through the
        Agent control channel; a False there degrades to the attendant's
        own release-on-stop path and never blocks the tunnel close.
        """
        registry = getattr(app.state, "supervisor_tunnels", None)
        closed: list[str] = []
        if registry is not None:
            closed = await registry.close_all_for_profile(
                profile_id, generation=req.generation
            )
        attendant_released = await core.release_dialog_attendant(profile_id)
        return CloseTunnelsResponse(
            profile_id=profile_id,
            generation=req.generation,
            closed_tunnel_ids=closed,
            attendant_released=attendant_released,
        )

    @app.get(
        "/supervisor/v1/profiles/{profile_id}/control/dialogs",
        response_model=AttendantDialogsResponse,
        dependencies=[Depends(verify_token)],
    )
    async def list_control_dialogs(profile_id: str):
        """t031: peek dialogs held by the resident attendant.

        A session attached after a dialog opened cannot observe it
        through its own CDP session, so this peek is how a later
        session discovers a held dialog before answering it.
        """
        dialogs = await core.list_attendant_dialogs(profile_id)
        return AttendantDialogsResponse(
            profile_id=profile_id,
            dialogs=dialogs if dialogs is not None else [],
        )

    @app.post(
        "/supervisor/v1/profiles/{profile_id}/control/answer-dialog",
        response_model=AnswerAttendantDialogResponse,
        dependencies=[Depends(verify_token)],
    )
    async def answer_control_dialog(
        profile_id: str, req: AnswerAttendantDialogRequest
    ):
        """t031: answer a held dialog on the attendant's session."""
        answered = await core.answer_attendant_dialog(
            profile_id,
            req.target_id,
            req.accept,
            req.prompt_text,
        )
        if answered is None:
            raise HTTPException(
                status_code=404, detail="no held dialog for target"
            )
        return AnswerAttendantDialogResponse(
            profile_id=profile_id,
            dialog=answered,
            action="accept" if req.accept else "dismiss",
        )

    @app.websocket("/supervisor/v1/profiles/{profile_id}/cdp")
    async def cdp_proxy(websocket: WebSocket, profile_id: str):
        """Proxy an authorized CDP WebSocket to this Profile's Agent UDS."""
        token = _bearer_token(websocket.headers.get("authorization", ""))
        if not token or not hmac.compare_digest(
            token.encode("utf-8"),
            expected_token.get_secret_value().encode("utf-8"),
        ):
            logger.warning("CDP WebSocket rejected: invalid supervisor token")
            await websocket.close(code=4401)
            return
        # t031: forwarded handshakes carry the control generation the
        # API proxy claimed with. At or below the fence means a stale
        # API process replaying a pre-takeover generation: reject.
        # Absent header = direct infrastructure caller (trusted token).
        registry = getattr(app.state, "supervisor_tunnels", None)
        presented_generation: int | None = None
        raw_generation = websocket.headers.get("x-cbrowser-control-generation")
        if raw_generation is not None:
            try:
                presented_generation = int(raw_generation)
            except ValueError:
                presented_generation = None
        if (
            registry is not None
            and registry.is_generation_fenced(profile_id, presented_generation)
        ):
            logger.warning(
                "CDP WebSocket rejected: stale control generation "
                "profile=%s generation=%s",
                profile_id,
                presented_generation,
            )
            await websocket.close(code=4403, reason="control_revoked")
            return
        await websocket.accept()

        session = core._sessions.get(profile_id)
        if session is None or session.observed_state != "running":
            logger.warning("CDP WebSocket rejected: profile is not running")
            await websocket.close(code=4404)
            return

        tunnel_record = None
        if registry is not None:
            tunnel_record = registry.register(
                profile_id,
                lambda: websocket.close(
                    code=4403, reason="control_revoked"
                ),
                generation=presented_generation,
            )
        automation_counted = False
        if hasattr(core, "_cdp_tunnel_counts"):
            count = core._cdp_tunnel_counts.get(profile_id, 0) + 1
            core._cdp_tunnel_counts[profile_id] = count
            automation_counted = True
            if isinstance(getattr(core, "_automation_demand_until", None), dict):
                core._automation_demand_until.pop(profile_id, None)
            if count == 1 and hasattr(core, "set_automation_interest"):
                core.set_automation_interest(profile_id, True)
            if count == 1 and hasattr(core, "sync_consumer_browser_state"):
                await core.sync_consumer_browser_state(profile_id)

        root = (
            getattr(core, "socket_root", None)
            or getattr(core.docker.validator, "socket_root", None)
            or resolve_socket_root()
        )
        upstream = None
        tasks: list[Any] = []
        try:
            uds_wait = max(
                0.0, float(os.environ.get("CBROWSER_AGENT_UDS_WAIT_SEC", "5.0"))
            )
            uds_deadline = time.monotonic() + uds_wait
            while True:
                with managed_socket_target(
                    root, profile_id, session.runtime_instance_id
                ) as uds_target:
                    if Path(uds_target).is_socket():
                        try:
                            upstream = await websockets.unix_connect(
                                uds_target,
                                uri="ws://localhost/cdp",
                                max_size=32 * 1024 * 1024,
                                ping_interval=10,
                                ping_timeout=10,
                                **(
                                    {"proxy": None}
                                    if "proxy" in inspect.signature(websockets.connect).parameters
                                    else {}
                                ),
                            )
                            break
                        except (FileNotFoundError, ConnectionRefusedError):
                            if time.monotonic() >= uds_deadline:
                                raise
                current = core._sessions.get(profile_id)
                if current is not session or current.observed_state != "running":
                    await websocket.close(code=4404)
                    return
                if time.monotonic() >= uds_deadline:
                    await websocket.close(code=1011)
                    return
                await asyncio.sleep(0.05)

            async def client_to_upstream():
                while True:
                    message = await websocket.receive()
                    if message["type"] == "websocket.disconnect":
                        return
                    if message.get("text") is not None:
                        await upstream.send(message["text"])
                    elif message.get("bytes") is not None:
                        await upstream.send(message["bytes"])

            async def upstream_to_client():
                async for message in upstream:
                    if isinstance(message, bytes):
                        await websocket.send_bytes(message)
                    else:
                        await websocket.send_text(message)

            tasks = [
                asyncio.create_task(client_to_upstream(), name="client_to_upstream"),
                asyncio.create_task(upstream_to_client(), name="upstream_to_client"),
            ]
            done, pending = await asyncio.wait(
                tasks, return_when=asyncio.FIRST_COMPLETED
            )
            logger.warning(
                "CDP task finished: profile=%s done=%s pending=%s",
                profile_id,
                [task.get_name() for task in done],
                [task.get_name() for task in pending],
            )
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            for task in done:
                task.result()
        except Exception as exc:  # noqa: BLE001 - tunnel teardown never crashes the control service
            logger.info(
                "CDP tunnel closed: profile=%s error_type=%s detail=%s",
                profile_id,
                type(exc).__name__,
                str(exc)[:200],
            )
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if upstream is not None:
                await upstream.close()
            if tunnel_record is not None and registry is not None:
                registry.unregister(tunnel_record.tunnel_id)
            if automation_counted and hasattr(core, "_cdp_tunnel_counts"):
                remaining = max(0, core._cdp_tunnel_counts.get(profile_id, 1) - 1)
                if remaining == 0:
                    core._cdp_tunnel_counts.pop(profile_id, None)
                    if hasattr(core, "set_automation_interest"):
                        core.set_automation_interest(profile_id, False)
                    if hasattr(core, "sync_consumer_browser_state"):
                        await core.sync_consumer_browser_state(profile_id)
                else:
                    core._cdp_tunnel_counts[profile_id] = remaining
            try:
                await websocket.close()
            except Exception:  # noqa: BLE001 - already-closed client socket is harmless
                pass

    return app
