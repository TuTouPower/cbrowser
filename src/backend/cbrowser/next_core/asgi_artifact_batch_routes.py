"""ASGI HTTP handlers for cross-profile artifact queries and batch operations."""

from __future__ import annotations

from typing import Any

from .artifact_batch import (
    ArtifactBatchError,
    batch_delete_artifacts,
    emit_artifact_changes,
    idempotency_fingerprint,
    list_global_artifacts,
    parse_artifact_ids,
    run_idempotent_batch,
    validate_target_profile,
)
from .artifact_transfer import batch_transfer_artifacts
from .artifact_zip import ZIP_STREAM_CHUNK_BYTES, build_batch_zip
from .artifacts_and_extensions import ProfileArtifactCatalog
from .asgi_http_io import attachment_content_disposition, send_json
from .control_server import SingleCoreControlHub
from .state_store import AuthoritativeStateStore

_COLLECTION_PATH = "/api/v1/artifacts/collection"
_DELETE_PATH = "/api/v1/artifacts/batch-delete"
_COPY_PATH = "/api/v1/artifacts/batch-copy"
_MOVE_PATH = "/api/v1/artifacts/batch-move"
_DOWNLOAD_PATH = "/api/v1/artifacts/batch-download"


def _require_body_dict(body: Any, allowed_keys: set[str]) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise ArtifactBatchError(422, "validation_error", "请求体必须为 JSON 对象")
    unknown = set(body) - allowed_keys
    if unknown:
        raise ArtifactBatchError(
            422,
            "validation_error",
            f"不支持的请求字段：{sorted(unknown)}",
        )
    return body


def handle_artifact_batch_routes(
    *,
    method: str,
    path: str,
    body: Any,
    query: dict[str, Any],
    sess: str | None,
    csrf: str | None,
    req_origin: str | None,
    idempotency_key: str | None,
    hub: SingleCoreControlHub,
    store: AuthoritativeStateStore,
    artifacts: ProfileArtifactCatalog,
) -> tuple[int, Any] | None:
    if path == _COLLECTION_PATH and method == "GET":
        read_err = hub.authorize_read(sess)
        if read_err is not None:
            return read_err
        try:
            return 200, list_global_artifacts(artifacts, store, query)
        except ArtifactBatchError as exc:
            return exc.status_code, exc.payload()

    if method != "POST" or path not in {_DELETE_PATH, _COPY_PATH, _MOVE_PATH}:
        return None
    auth_err = hub.authorize_mutation(
        session_token=sess,
        csrf_token=csrf,
        origin=req_origin,
    )
    if auth_err is not None:
        return auth_err
    try:
        if path == _DELETE_PATH:
            payload = _require_body_dict(body, {"artifact_ids"})
            artifact_ids = parse_artifact_ids(payload.get("artifact_ids"))
            result, affected, replayed = run_idempotent_batch(
                artifacts,
                idempotency_key,
                idempotency_fingerprint("delete", artifact_ids),
                lambda: batch_delete_artifacts(artifacts, artifact_ids),
            )
            if not replayed:
                emit_artifact_changes(hub, affected)
            return 200, result

        payload = _require_body_dict(body, {"artifact_ids", "target_profile_id"})
        artifact_ids = parse_artifact_ids(payload.get("artifact_ids"))
        target_profile_id = validate_target_profile(store, payload.get("target_profile_id"))
        move = path == _MOVE_PATH
        result, affected, replayed = run_idempotent_batch(
            artifacts,
            idempotency_key,
            idempotency_fingerprint(
                "move" if move else "copy",
                artifact_ids,
                target_profile_id,
            ),
            lambda: batch_transfer_artifacts(
                artifacts,
                artifact_ids,
                target_profile_id,
                move=move,
            ),
        )
        if not replayed:
            emit_artifact_changes(hub, affected)
        return 200, result
    except ArtifactBatchError as exc:
        return exc.status_code, exc.payload()


async def handle_artifact_batch_download(
    *,
    send: Any,
    method: str,
    path: str,
    body: Any,
    sess: str | None,
    csrf: str | None,
    req_origin: str | None,
    hub: SingleCoreControlHub,
    store: AuthoritativeStateStore,
    artifacts: ProfileArtifactCatalog,
) -> bool:
    if method != "POST" or path != _DOWNLOAD_PATH:
        return False
    auth_err = hub.authorize_mutation(
        session_token=sess,
        csrf_token=csrf,
        origin=req_origin,
    )
    if auth_err is not None:
        await send_json(send, auth_err[0], auth_err[1])
        return True
    try:
        payload = _require_body_dict(body, {"artifact_ids"})
        artifact_ids = parse_artifact_ids(payload.get("artifact_ids"))
        tmp_path, zip_name = build_batch_zip(artifacts, store, artifact_ids)
    except ArtifactBatchError as exc:
        await send_json(send, exc.status_code, exc.payload())
        return True

    try:
        size_bytes = tmp_path.stat().st_size
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [
                    (b"content-type", b"application/zip"),
                    (b"content-length", str(size_bytes).encode("ascii")),
                    (b"content-disposition", attachment_content_disposition(zip_name)),
                    (b"cache-control", b"no-store"),
                ],
            }
        )
        with tmp_path.open("rb") as archive_file:
            while True:
                chunk = archive_file.read(ZIP_STREAM_CHUNK_BYTES)
                if not chunk:
                    break
                await send(
                    {
                        "type": "http.response.body",
                        "body": chunk,
                        "more_body": True,
                    }
                )
        await send({"type": "http.response.body", "body": b"", "more_body": False})
    except (ConnectionError, BrokenPipeError):
        pass
    finally:
        tmp_path.unlink(missing_ok=True)
    return True
