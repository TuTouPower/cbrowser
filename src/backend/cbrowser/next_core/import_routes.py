"""Chrome data import route guards and HTTP dispatch handlers."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from .cdp_automation import is_import_local_port, is_loopback_host_header
from .chrome_import import ChromeImportError, ImportJobRequest
from .chrome_import_bundle import DEFAULT_IMPORT_TOKEN_TTL_SECONDS
from .serializers import _serialize_import_binding, format_error_response

if TYPE_CHECKING:
    from .control_server import SingleCoreControlHub


def import_admin_guard(
    hub: SingleCoreControlHub,
    *,
    session_token: str | None,
    csrf_token: str | None,
    origin: str | None,
    mutate: bool,
) -> tuple[int, Any] | None:
    """Admin-origin import control plane (token mint, job/binding views).

    These routes live on the main admin API (same origin as the web UI), so
    admin session + CSRF/Origin is the whole gate; no import-port or Host
    requirement applies (f0020).
    """
    if mutate:
        return hub.authorize_mutation(
            session_token=session_token, csrf_token=csrf_token, origin=origin
        )
    return hub.authorize_read(session_token)


def import_submit_guard(
    hub: SingleCoreControlHub,
    *,
    session_token: str | None,
    csrf_token: str | None,
    origin: str | None,
    import_token: str | None,
    host_header: str | None,
    local_port: int | None,
    allow_token: bool,
) -> tuple[tuple[int, Any] | None, bool]:
    """Bundle submission gate: dedicated import port + loopback Host.

    Reachability is enforced by the loopback-only published port and the
    mandatory loopback ``Host``; peer IP is deliberately not consulted
    because Docker bridge peers are the gateway even for host-loopback
    clients (f0021).
    """
    if not is_import_local_port((None, local_port), hub.import_port):
        return (
            403,
            format_error_response(
                "import_listener_required", "导入接口仅接受专用导入端口", retryable=False
            ),
        ), False
    # A missing Host is not a pass: HTTP/1.0 clients could otherwise bypass
    # the loopback gate entirely (f0015).
    if host_header is None or not is_loopback_host_header(host_header):
        return (
            403,
            format_error_response(
                "import_loopback_required", "导入接口仅接受回环 Host", retryable=False
            ),
        ), False
    if allow_token:
        if import_token:
            if not hub.import_engine.tokens.is_valid(import_token):
                return (
                    403,
                    format_error_response(
                        "import_token_invalid", "一次性导入令牌无效或已过期", retryable=False
                    ),
                ), False
            return None, True
        admin_err = hub.authorize_mutation(
            session_token=session_token, csrf_token=csrf_token, origin=origin
        )
        return admin_err, False
    admin_err = hub.authorize_mutation(
        session_token=session_token, csrf_token=csrf_token, origin=origin
    )
    return admin_err, False


async def import_token_route(
    hub: SingleCoreControlHub,
    method: str,
    body: dict[str, Any],
    *,
    session_token: str | None,
    csrf_token: str | None,
    origin: str | None,
) -> tuple[int, Any]:
    del method
    err = import_admin_guard(
        hub,
        session_token=session_token,
        csrf_token=csrf_token,
        origin=origin,
        mutate=True,
    )
    if err is not None:
        return err
    raw_ttl = body.get("ttl_seconds")
    try:
        ttl_seconds = int(raw_ttl) if raw_ttl is not None else DEFAULT_IMPORT_TOKEN_TTL_SECONDS
    except (TypeError, ValueError):
        return 400, format_error_response(
            "invalid_request", "ttl_seconds 必须为整数", retryable=False
        )
    if ttl_seconds <= 0:
        return 400, format_error_response(
            "invalid_request", "ttl_seconds 必须为正整数", retryable=False
        )
    plaintext, expires_at = hub.import_engine.issue_import_token(ttl_seconds=ttl_seconds)
    return 201, {"token": plaintext, "expires_at": expires_at, "scope": "import"}


async def import_job_routes(
    hub: SingleCoreControlHub,
    method: str,
    path: str,
    body: dict[str, Any],
    *,
    session_token: str | None,
    csrf_token: str | None,
    origin: str | None,
    import_token: str | None,
    host_header: str | None,
    local_port: int | None,
    bundle_path: Path | None,
) -> tuple[int, Any]:
    parts = path.strip("/").split("/")
    is_submit = method == "POST" and len(parts) == 3
    if is_submit:
        err, used_token = import_submit_guard(
            hub,
            session_token=session_token,
            csrf_token=csrf_token,
            origin=origin,
            import_token=import_token,
            host_header=host_header,
            local_port=local_port,
            allow_token=True,
        )
        if err is not None:
            return err
        if used_token and not hub.import_engine.tokens.consume(import_token):
            return 403, format_error_response(
                "import_token_invalid", "一次性导入令牌无效或已过期", retryable=False
            )
        if bundle_path is None:
            return 400, format_error_response(
                "invalid_request", "缺少导入包请求体", retryable=False
            )
        try:
            request = ImportJobRequest.from_body(body)
            job = await hub.import_engine.create_job(request, bundle_path)
        except ChromeImportError as exc:
            code = (
                409
                if exc.reason
                in {
                    "target_not_stopped",
                    "binding_conflict",
                    "idempotency_key_conflict",
                    "import_in_progress",
                }
                else 422
            )
            return code, format_error_response(exc.reason, str(exc), retryable=False)
        return 201, job.to_dict()

    err = import_admin_guard(
        hub,
        session_token=session_token,
        csrf_token=csrf_token,
        origin=origin,
        mutate=method == "POST",
    )
    if err is not None:
        return err
    if method == "GET" and len(parts) == 4:
        job = hub.import_engine.get_job(parts[3])
        if job is None:
            return 404, format_error_response("not_found", "未找到导入作业", retryable=False)
        return 200, job.to_dict()
    if method == "GET" and len(parts) == 3:
        jobs = list(hub.import_engine._jobs.values())
        return 200, {"items": [j.to_dict() for j in jobs[-100:]]}
    if method == "POST" and len(parts) == 5 and parts[4] == "cancel":
        cancelled = hub.import_engine.cancel(parts[3])
        if not cancelled:
            return 409, format_error_response(
                "job_not_cancellable", "作业不存在或已结束", retryable=False
            )
        return 200, {"job_id": parts[3], "cancelled": True}
    return 404, format_error_response(
        "not_found", f"未找到路由 {method} {path}", retryable=False
    )


async def import_binding_routes(
    hub: SingleCoreControlHub,
    method: str,
    path: str,
    *,
    session_token: str | None,
    csrf_token: str | None,
    origin: str | None,
) -> tuple[int, Any]:
    parts = path.strip("/").split("/")
    err = import_admin_guard(
        hub,
        session_token=session_token,
        csrf_token=csrf_token,
        origin=origin,
        mutate=method == "DELETE",
    )
    if err is not None:
        return err
    if len(parts) == 3 and method == "GET":
        return 200, {
            "items": [_serialize_import_binding(b) for b in hub.store.list_import_bindings()]
        }
    if len(parts) == 5 and method == "GET":
        binding = hub.store.get_import_binding(parts[3])
        if binding is None:
            return 404, format_error_response(
                "not_found", "该环境没有导入来源绑定", retryable=False
            )
        return 200, _serialize_import_binding(binding)
    if len(parts) == 5 and method == "DELETE":
        if hub.store.get_import_binding(parts[3]) is None:
            return 404, format_error_response(
                "not_found", "该环境没有导入来源绑定", retryable=False
            )
        hub.store.delete_import_binding(parts[3])
        return 200, {"profile_id": parts[3], "unbound": True}
    return 404, format_error_response(
        "not_found", f"未找到路由 {method} {path}", retryable=False
    )


async def handle_import_routes(
    hub: SingleCoreControlHub,
    method: str,
    path: str,
    *,
    body: dict[str, Any],
    query: dict[str, Any],
    session_token: str | None,
    csrf_token: str | None,
    origin: str | None,
    import_token: str | None,
    host_header: str | None,
    local_port: int | None,
    bundle_path: Path | None,
) -> tuple[int, Any] | None:
    del query
    if path == "/api/v1/import-tokens":
        if method != "POST":
            return 405, format_error_response(
                "method_not_allowed", "导入令牌仅支持 POST", retryable=False
            )
        return await import_token_route(
            hub,
            method,
            body,
            session_token=session_token,
            csrf_token=csrf_token,
            origin=origin,
        )
    parts = path.strip("/").split("/")
    if parts[:3] == ["api", "v1", "import-jobs"]:
        return await import_job_routes(
            hub,
            method,
            path,
            body,
            session_token=session_token,
            csrf_token=csrf_token,
            origin=origin,
            import_token=import_token,
            host_header=host_header,
            local_port=local_port,
            bundle_path=bundle_path,
        )
    if (len(parts) == 3 and parts == ["api", "v1", "import-bindings"]) or (
        len(parts) == 5 and parts[:3] == ["api", "v1", "profiles"] and parts[4] == "import-binding"
    ):
        return await import_binding_routes(
            hub,
            method,
            path,
            session_token=session_token,
            csrf_token=csrf_token,
            origin=origin,
        )
    return None
