"""Shared types and helpers for cross-profile artifact batch operations."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .download_reconciler import ArtifactMetadata
from .download_sync import is_safe_regular_file, stat_sig
from .serializers import format_error_response, serialize_artifact_v1

MAX_IDEMPOTENCY_RECORDS = 256


class ArtifactBatchError(Exception):
    """Request-level batch failure rendered as the canonical ErrorResponse."""

    def __init__(
        self,
        status_code: int,
        error: str,
        message: str,
        *,
        retryable: bool = False,
        details: Any = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error = error
        self.message = message
        self.retryable = retryable
        self.details = details

    def payload(self) -> dict[str, Any]:
        return format_error_response(
            self.error,
            self.message,
            retryable=self.retryable,
            details=self.details,
        )


def serialize_global_artifact(art: ArtifactMetadata, store: Any) -> dict[str, Any]:
    serialized = serialize_artifact_v1(art)
    prof = store.profiles.get(art.profile_id)
    return {
        **{
            key: serialized[key]
            for key in (
                "id",
                "profile_id",
                "name",
                "size",
                "kind",
                "state",
                "content_type",
                "sha256",
                "container_path",
                "created_at",
            )
        },
        "profile_name": prof.name if prof else art.profile_id,
        "profile_display_number": prof.display_number if prof else 0,
    }


def result_item(
    artifact_id: str,
    source_profile_id: str | None,
    status: str,
    *,
    target_profile_id: str | None = None,
    target_artifact_id: str | None = None,
    target_name: str | None = None,
    reason: str | None = None,
    error: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "artifact_id": artifact_id,
        "source_profile_id": source_profile_id,
        "status": status,
        "target_profile_id": target_profile_id,
        "target_artifact_id": target_artifact_id,
        "target_name": target_name,
        "reason": reason,
        "error": error,
    }


def failed_item(
    artifact_id: str,
    source_profile_id: str | None,
    code: str,
    message: str,
    *,
    target_profile_id: str | None = None,
    target_artifact_id: str | None = None,
    target_name: str | None = None,
    retryable: bool = False,
) -> dict[str, Any]:
    return result_item(
        artifact_id,
        source_profile_id,
        "failed",
        target_profile_id=target_profile_id,
        target_artifact_id=target_artifact_id,
        target_name=target_name,
        error=format_error_response(code, message, retryable=retryable),
    )


def summarize(items: list[dict[str, Any]]) -> dict[str, Any]:
    succeeded = sum(1 for item in items if item["status"] == "succeeded")
    failed = sum(1 for item in items if item["status"] == "failed")
    skipped = sum(1 for item in items if item["status"] == "skipped")
    return {
        "items": items,
        "succeeded": succeeded,
        "failed": failed,
        "skipped": skipped,
    }


def artifact_meta(artifacts: Any, artifact_id: str) -> ArtifactMetadata | None:
    with artifacts._items_lock:
        return artifacts._items.get(artifact_id)


def exchange_subdir(direction: str) -> str:
    return "uploads" if direction == "upload" else "downloads"


def managed_path(artifacts: Any, meta: ArtifactMetadata) -> Path:
    return (
        artifacts.artifacts_root
        / meta.profile_id
        / exchange_subdir(meta.direction)
        / f"{meta.artifact_id}_{meta.filename}"
    )


def exchange_dir(artifacts: Any, profile_id: str, direction: str) -> Path:
    if direction == "upload":
        return artifacts.exchange_uploads_dir(profile_id)
    return artifacts.exchange_downloads_dir(profile_id)


def safe_regular_sig(path: Path) -> tuple[int, int, int, int, int] | None:
    if not is_safe_regular_file(path):
        return None
    try:
        return stat_sig(os.lstat(path))
    except OSError:
        return None
