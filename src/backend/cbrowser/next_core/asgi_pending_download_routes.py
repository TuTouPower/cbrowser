"""ASGI routes for claiming, streaming, and acknowledging pending browser downloads."""

from __future__ import annotations

import os
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from .asgi_http_io import attachment_content_disposition, extract_header, send_json
from .control_server import SingleCoreControlHub
from .pending_downloads import (
    PendingDownloadError,
    PendingDownloadManager,
    serialize_pending_download,
)
from .serializers import format_error_response, format_sse_frame

_CONTENT_CHUNK_BYTES = 262_144


def emit_pending_download_changed(
    hub: SingleCoreControlHub,
    *,
    profile_id: str,
    change: str,
    count: int,
    download_id: str | None = None,
) -> None:
    payload: dict[str, Any] = {
        "event": "pending_downloads_changed",
        "profile_id": profile_id,
        "change": change,
        "count": count,
    }
    if download_id is not None:
        payload["download_id"] = download_id
    hub._emit_sse(
        format_sse_frame(
            "pending_downloads_changed",
            f"{hub.epoch}:pend:{uuid.uuid4().hex[:12]}",
            payload,
        )
    )


def _download_id_from_parts(parts: list[str]) -> str:
    if len(parts) == 5 and parts[:3] == ["api", "v1", "pending-downloads"]:
        return parts[3]
    return ""


async def _stream_pending_content(
    send: Any,
    *,
    pending: PendingDownloadManager,
    hub: SingleCoreControlHub,
    download_id: str,
    claim_token: str,
) -> None:
    try:
        record, fd = pending.open_content(download_id, claim_token)
    except PendingDownloadError as exc:
        if exc.claim_released:
            status = pending.item_status(download_id)
            if status is not None and status[1] == "pending":
                emit_pending_download_changed(
                    hub,
                    profile_id=status[0],
                    change="released",
                    download_id=download_id,
                    count=pending.pending_count(status[0]),
                )
        await send_json(send, exc.status_code, exc.payload())
        return
    try:
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [
                    (b"content-type", b"application/octet-stream"),
                    (b"content-length", str(record.size_bytes).encode("ascii")),
                    (b"content-disposition", attachment_content_disposition(record.filename)),
                    (b"cache-control", b"no-store"),
                    (b"x-content-type-options", b"nosniff"),
                    (b"content-security-policy", b"default-src 'none'; sandbox"),
                ],
            }
        )
        while True:
            chunk = os.read(fd, _CONTENT_CHUNK_BYTES)
            if not chunk:
                break
            await send({"type": "http.response.body", "body": chunk, "more_body": True})
        await send({"type": "http.response.body", "body": b"", "more_body": False})
    except BaseException:
        released = pending.release_after_failure(download_id, claim_token)
        if released is not None:
            emit_pending_download_changed(
                hub,
                profile_id=released.profile_id,
                change="released",
                download_id=released.download_id,
                count=pending.pending_count(released.profile_id),
            )
        raise
    finally:
        os.close(fd)


async def handle_pending_download_get(
    send: Any,
    *,
    method: str,
    parts: list[str],
    query: dict[str, Any],
    headers: list[tuple[bytes, bytes]],
    sess: str | None,
    hub: SingleCoreControlHub,
    pending: PendingDownloadManager,
) -> bool:
    if method != "GET":
        return False
    if parts == ["api", "v1", "pending-downloads"]:
        auth_err = hub.authorize_read(sess)
        if auth_err is not None:
            await send_json(send, auth_err[0], auth_err[1])
            return True
        profile_id = str(query.get("profile_id") or "").strip() or None
        await send_json(send, 200, pending.list_pending(profile_id=profile_id))
        return True
    if len(parts) == 5 and parts[:3] == ["api", "v1", "pending-downloads"] and parts[4] == "content":
        auth_err = hub.authorize_read(sess)
        if auth_err is not None:
            await send_json(send, auth_err[0], auth_err[1])
            return True
        claim_token = extract_header(headers, "x-download-claim") or ""
        await _stream_pending_content(
            send,
            pending=pending,
            hub=hub,
            download_id=parts[3],
            claim_token=claim_token,
        )
        return True
    return False


def _mutation_token(headers: list[tuple[bytes, bytes]], body: Any) -> str:
    header_token = extract_header(headers, "x-download-claim")
    if header_token:
        return header_token
    if isinstance(body, dict) and isinstance(body.get("claim_token"), str):
        return str(body["claim_token"])
    return ""


def _handle_claim(
    hub: SingleCoreControlHub,
    pending: PendingDownloadManager,
    download_id: str,
) -> tuple[int, Any]:
    record, token, expires_at = pending.claim(download_id)
    emit_pending_download_changed(
        hub,
        profile_id=record.profile_id,
        change="claimed",
        download_id=record.download_id,
        count=pending.pending_count(record.profile_id),
    )
    return 200, {
        **serialize_pending_download(record, state="claimed"),
        "claim_token": token,
        "claim_expires_at": expires_at,
    }


def _handle_renew(
    pending: PendingDownloadManager,
    download_id: str,
    token: str,
) -> tuple[int, Any]:
    record, expires_at = pending.renew(download_id, token)
    return 200, {
        **serialize_pending_download(record, state="claimed"),
        "claim_expires_at": expires_at,
    }


def _handle_release(
    hub: SingleCoreControlHub,
    pending: PendingDownloadManager,
    download_id: str,
    token: str,
) -> tuple[int, Any]:
    record = pending.release(download_id, token)
    emit_pending_download_changed(
        hub,
        profile_id=record.profile_id,
        change="released",
        download_id=record.download_id,
        count=pending.pending_count(record.profile_id),
    )
    return 200, serialize_pending_download(record, state="pending")


async def _handle_ack(
    hub: SingleCoreControlHub,
    pending: PendingDownloadManager,
    download_id: str,
    token: str,
    sync_pending_activity: Callable[[str], Awaitable[None]],
) -> tuple[int, Any]:
    record, remaining = pending.ack(download_id, token)
    await sync_pending_activity(record.profile_id)
    emit_pending_download_changed(
        hub,
        profile_id=record.profile_id,
        change="removed",
        download_id=record.download_id,
        count=remaining,
    )
    return 200, {"deleted": record.download_id, "profile_id": record.profile_id}


async def handle_pending_download_routes(
    *,
    method: str,
    parts: list[str],
    headers: list[tuple[bytes, bytes]],
    body: Any,
    sess: str | None,
    csrf: str | None,
    req_origin: str | None,
    hub: SingleCoreControlHub,
    pending: PendingDownloadManager,
    sync_pending_activity: Callable[[str], Awaitable[None]] | None = None,
) -> tuple[int, Any] | None:
    """Handle claim/ack/release POSTs; return None for unrelated routes."""
    if method != "POST" or len(parts) != 5 or parts[:3] != ["api", "v1", "pending-downloads"]:
        return None
    action = parts[4]
    if action not in {"claim", "ack", "release", "renew"}:
        return None
    auth_err = hub.authorize_mutation(session_token=sess, csrf_token=csrf, origin=req_origin)
    if auth_err is not None:
        return auth_err
    download_id = _download_id_from_parts(parts)
    try:
        if action == "claim":
            return _handle_claim(hub, pending, download_id)
        token = _mutation_token(headers, body)
        if action == "renew":
            return _handle_renew(pending, download_id, token)
        if action == "release":
            return _handle_release(hub, pending, download_id, token)
        if sync_pending_activity is None:
            return 503, format_error_response("service_unavailable", "下载同步服务暂不可用", retryable=True)
        return await _handle_ack(hub, pending, download_id, token, sync_pending_activity)
    except PendingDownloadError as exc:
        if exc.claim_released:
            status = pending.item_status(download_id)
            if status is not None and status[1] == "pending":
                emit_pending_download_changed(
                    hub,
                    profile_id=status[0],
                    change="released",
                    download_id=download_id,
                    count=pending.pending_count(status[0]),
                )
        return exc.status_code, exc.payload()
