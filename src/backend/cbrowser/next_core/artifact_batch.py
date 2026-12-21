"""Cross-profile artifact queries, batch delete, idempotency, and SSE notifications."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any, Callable

from .artifact_batch_common import (
    MAX_IDEMPOTENCY_RECORDS,
    ArtifactBatchError,
    artifact_meta,
    failed_item,
    result_item,
    serialize_global_artifact,
    summarize,
)
from .serializers import format_sse_frame
from .storage_cow import atomic_write_bytes


def parse_artifact_ids(raw: Any) -> list[str]:
    if not isinstance(raw, list) or not raw:
        raise ArtifactBatchError(422, "validation_error", "artifact_ids 不能为空")
    artifact_ids: list[str] = []
    seen: set[str] = set()
    for value in raw:
        if not isinstance(value, str) or not value.strip():
            raise ArtifactBatchError(422, "validation_error", "artifact_ids 必须为非空字符串列表")
        item = value.strip()
        if item not in seen:
            seen.add(item)
            artifact_ids.append(item)
    return artifact_ids


def validate_target_profile(store: Any, target_profile_id: Any) -> str:
    if not isinstance(target_profile_id, str) or not target_profile_id.strip():
        raise ArtifactBatchError(422, "validation_error", "target_profile_id 不能为空")
    pid = target_profile_id.strip()
    if pid not in store.profiles:
        raise ArtifactBatchError(
            422,
            "invalid_target_profile",
            "目标环境不存在",
            details={"target_profile_id": pid},
        )
    return pid


def _query_positive_int(query: dict[str, Any], key: str, default: int, *, maximum: int | None = None) -> int:
    raw = query.get(key)
    if raw is None or raw == "":
        value = default
    else:
        try:
            value = int(str(raw))
        except (TypeError, ValueError) as exc:
            raise ArtifactBatchError(422, "validation_error", f"{key} 必须为整数") from exc
    value = max(1, value)
    if maximum is not None:
        value = min(maximum, value)
    return value


def list_global_artifacts(
    artifacts: Any,
    store: Any,
    query: dict[str, Any],
) -> dict[str, Any]:
    profile_filter = str(query.get("profile_id") or "").strip()
    if profile_filter.lower() == "all":
        profile_filter = ""
    kind = str(query.get("kind") or query.get("direction") or "").strip().lower()
    if kind == "all":
        kind = ""
    if kind and kind not in {"upload", "download"}:
        raise ArtifactBatchError(422, "validation_error", "kind 仅支持 upload 或 download")
    search = str(query.get("search") or "").strip().lower()
    page = _query_positive_int(query, "page", 1)
    page_size = _query_positive_int(query, "page_size", 50, maximum=200)

    with artifacts._items_lock:
        snapshot = list(artifacts._items.values())

    matched = [
        art
        for art in snapshot
        if (not profile_filter or art.profile_id == profile_filter)
        and (not kind or art.direction == kind)
        and (not search or search in art.filename.lower())
    ]
    matched.sort(key=lambda art: (art.created_at, art.artifact_id), reverse=True)
    total = len(matched)
    start = (page - 1) * page_size
    page_items = matched[start : start + page_size]
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [serialize_global_artifact(art, store) for art in page_items],
    }


def batch_delete_artifacts(
    artifacts: Any,
    artifact_ids: list[str],
) -> tuple[dict[str, Any], dict[str, int]]:
    items: list[dict[str, Any]] = []
    affected: dict[str, int] = {}
    with artifacts._batch_lock:
        for artifact_id in artifact_ids:
            meta = artifact_meta(artifacts, artifact_id)
            if meta is None:
                items.append(failed_item(artifact_id, None, "artifact_not_found", "未找到文件"))
                continue
            try:
                artifacts.delete_artifact(meta.profile_id, artifact_id)
            except KeyError:
                items.append(
                    failed_item(
                        artifact_id,
                        meta.profile_id,
                        "artifact_not_found",
                        "未找到文件",
                    )
                )
            except (OSError, RuntimeError) as exc:
                items.append(
                    failed_item(
                        artifact_id,
                        meta.profile_id,
                        "artifact_delete_failed",
                        str(exc) or "删除文件失败",
                    )
                )
            else:
                affected[meta.profile_id] = affected.get(meta.profile_id, 0) + 1
                items.append(result_item(artifact_id, meta.profile_id, "succeeded"))
    return summarize(items), affected


def idempotency_fingerprint(action: str, artifact_ids: list[str], target_profile_id: str | None = None) -> str:
    return json.dumps(
        {
            "action": action,
            "artifact_ids": sorted(artifact_ids),
            "target_profile_id": target_profile_id,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _idempotency_path(artifacts: Any) -> Path:
    return artifacts.artifacts_root / "artifact_batch_idempotency.json"


def _load_idempotency_records(artifacts: Any) -> dict[str, dict[str, Any]]:
    path = _idempotency_path(artifacts)
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, dict) or not isinstance(raw.get("records"), dict):
        return {}
    records: dict[str, dict[str, Any]] = {}
    for key, record in raw["records"].items():
        if (
            isinstance(key, str)
            and isinstance(record, dict)
            and isinstance(record.get("fingerprint"), str)
            and isinstance(record.get("response"), dict)
        ):
            records[key] = {
                "fingerprint": record["fingerprint"],
                "response": record["response"],
                "affected": record.get("affected") if isinstance(record.get("affected"), dict) else {},
            }
    return records


def _store_idempotency_record(
    artifacts: Any,
    key: str,
    fingerprint: str,
    payload: dict[str, Any],
    affected: dict[str, int],
) -> None:
    records = _load_idempotency_records(artifacts)
    records[key] = {"fingerprint": fingerprint, "response": payload, "affected": affected}
    while len(records) > MAX_IDEMPOTENCY_RECORDS:
        records.pop(next(iter(records)))
    atomic_write_bytes(
        _idempotency_path(artifacts),
        json.dumps({"version": 1, "records": records}, ensure_ascii=False, sort_keys=True).encode("utf-8"),
    )


def run_idempotent_batch(
    artifacts: Any,
    key: str | None,
    fingerprint: str,
    operation: Callable[[], tuple[dict[str, Any], dict[str, int]]],
) -> tuple[dict[str, Any], dict[str, int], bool]:
    normalized = key.strip() if isinstance(key, str) and key.strip() else None
    with artifacts._batch_lock:
        if normalized is None:
            payload, affected = operation()
            return payload, affected, False
        records = _load_idempotency_records(artifacts)
        existing = records.get(normalized)
        if existing is not None:
            if existing.get("fingerprint") != fingerprint:
                raise ArtifactBatchError(
                    409,
                    "idempotency_key_conflict",
                    "该幂等键已用于不同的批量请求",
                )
            return existing["response"], existing.get("affected") or {}, True
        payload, affected = operation()
        _store_idempotency_record(artifacts, normalized, fingerprint, payload, affected)
        return payload, affected, False


def emit_artifact_changes(hub: Any, affected: dict[str, int]) -> None:
    for profile_id, count in sorted(affected.items()):
        if count <= 0:
            continue
        hub._emit_sse(
            format_sse_frame(
                "artifacts_changed",
                f"{hub.epoch}:artbatch:{uuid.uuid4().hex[:12]}",
                {
                    "event": "artifacts_changed",
                    "profile_id": profile_id,
                    "count": count,
                },
            )
        )
