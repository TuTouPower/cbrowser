"""t0412: ControlPlaneClient file bridge merges and pulls pending browser downloads."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from cbrowser.agent_executor.control_client import ControlApiError, ControlPlaneClient


def _client(tmp_path: Path, handler: Any) -> ControlPlaneClient:
    base_url = "http://test.local"
    cache = tmp_path / "admin_session.json"
    cache.write_text(
        json.dumps(
            {
                "version": 1,
                "sessions": {
                    base_url: {"session_token": "sess", "csrf_token": "csrf"}
                },
            }
        ),
        encoding="utf-8",
    )
    return ControlPlaneClient(
        base_url=base_url,
        session_cache_path=cache,
        transport=httpx.MockTransport(handler),
    )


@pytest.mark.asyncio
async def test_list_artifacts_merges_only_pending_downloads(tmp_path: Path) -> None:
    seen_paths: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_paths.append((request.method, request.url.path))
        if request.url.path == "/api/v1/profiles/prf_p1":
            return httpx.Response(200, json={"profile_id": "prf_p1"})
        if request.url.path == "/api/v1/profiles/prf_p1/artifacts":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "a1",
                        "artifact_id": "a1",
                        "name": "up.txt",
                        "filename": "up.txt",
                        "direction": "upload",
                        "size": 2,
                    }
                ],
            )
        if request.url.path == "/api/v1/pending-downloads":
            assert request.url.params.get("profile_id") == "prf_p1"
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "dl_111111111111",
                        "profile_id": "prf_p1",
                        "name": "down.bin",
                        "size": 4,
                        "state": "pending",
                        "created_at": "2026-12-21T00:00:00Z",
                    },
                    {
                        "id": "dl_222222222222",
                        "profile_id": "prf_p1",
                        "name": "claimed.bin",
                        "size": 4,
                        "state": "claimed",
                        "created_at": "2026-12-21T00:00:01Z",
                    },
                ],
            )
        raise AssertionError(f"unexpected request {request.method} {request.url}")

    listing = await _client(tmp_path, handler).list_artifacts("prf_p1")
    assert [item["name"] for item in listing["items"]] == ["up.txt", "down.bin"]
    pending = listing["items"][1]
    assert pending["pending_download"] is True
    assert pending["direction"] == "download"
    assert pending["sandbox_path"] == "/exchange/downloads/down.bin"
    assert ("GET", "/api/v1/pending-downloads") in seen_paths


@pytest.mark.asyncio
async def test_pull_pending_download_claims_streams_and_acks(tmp_path: Path) -> None:
    calls: list[tuple[str, str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        calls.append((request.method, request.url.path, body))
        if request.url.path == "/api/v1/profiles/prf_p1":
            return httpx.Response(200, json={"profile_id": "prf_p1"})
        if request.url.path == "/api/v1/profiles/prf_p1/artifacts":
            return httpx.Response(200, json=[])
        if request.url.path == "/api/v1/pending-downloads":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "dl_111111111111",
                        "profile_id": "prf_p1",
                        "name": "down.bin",
                        "size": 4,
                        "state": "pending",
                        "created_at": "2026-12-21T00:00:00Z",
                    }
                ],
            )
        if request.url.path == "/api/v1/pending-downloads/dl_111111111111/claim":
            assert request.headers.get("X-CSRF-Token") == "csrf"
            return httpx.Response(
                200,
                json={
                    "id": "dl_111111111111",
                    "profile_id": "prf_p1",
                    "name": "down.bin",
                    "size": 4,
                    "state": "claimed",
                    "created_at": "2026-12-21T00:00:00Z",
                    "claim_token": "claim-1",
                    "claim_expires_at": "2026-12-21T00:10:00Z",
                },
            )
        if request.url.path == "/api/v1/pending-downloads/dl_111111111111/content":
            assert request.headers.get("X-Download-Claim") == "claim-1"
            return httpx.Response(200, content=b"DATA")
        if request.url.path == "/api/v1/pending-downloads/dl_111111111111/ack":
            assert request.headers.get("X-CSRF-Token") == "csrf"
            assert body == {"claim_token": "claim-1"}
            return httpx.Response(200, json={"deleted": "dl_111111111111"})
        raise AssertionError(f"unexpected request {request.method} {request.url}")

    dest = tmp_path / "out.bin"
    result = await _client(tmp_path, handler).pull_artifact(
        "prf_p1", "down.bin", dest
    )
    assert dest.read_bytes() == b"DATA"
    assert result["bytes"] == 4
    assert result["direction"] == "download"
    paths = [path for _method, path, _body in calls]
    assert "/api/v1/pending-downloads/dl_111111111111/claim" in paths
    assert "/api/v1/pending-downloads/dl_111111111111/content" in paths
    assert "/api/v1/pending-downloads/dl_111111111111/ack" in paths
    assert "/api/v1/pending-downloads/dl_111111111111/release" not in paths


@pytest.mark.asyncio
async def test_pull_pending_download_failure_releases_claim(tmp_path: Path) -> None:
    released: list[Any] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        if request.url.path == "/api/v1/profiles/prf_p1":
            return httpx.Response(200, json={"profile_id": "prf_p1"})
        if request.url.path == "/api/v1/profiles/prf_p1/artifacts":
            return httpx.Response(200, json=[])
        if request.url.path == "/api/v1/pending-downloads":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "dl_111111111111",
                        "profile_id": "prf_p1",
                        "name": "down.bin",
                        "size": 4,
                        "state": "pending",
                        "created_at": "2026-12-21T00:00:00Z",
                    }
                ],
            )
        if request.url.path == "/api/v1/pending-downloads/dl_111111111111/claim":
            return httpx.Response(
                200,
                json={
                    "id": "dl_111111111111",
                    "profile_id": "prf_p1",
                    "name": "down.bin",
                    "size": 4,
                    "state": "claimed",
                    "created_at": "2026-12-21T00:00:00Z",
                    "claim_token": "claim-2",
                    "claim_expires_at": "2026-12-21T00:10:00Z",
                },
            )
        if request.url.path == "/api/v1/pending-downloads/dl_111111111111/content":
            return httpx.Response(
                500,
                json={"error": "internal", "message": "boom", "retryable": True},
            )
        if request.url.path == "/api/v1/pending-downloads/dl_111111111111/release":
            released.append(body)
            return httpx.Response(
                200,
                json={
                    "id": "dl_111111111111",
                    "profile_id": "prf_p1",
                    "name": "down.bin",
                    "size": 4,
                    "state": "pending",
                    "created_at": "2026-12-21T00:00:00Z",
                },
            )
        raise AssertionError(f"unexpected request {request.method} {request.url}")

    with pytest.raises(ControlApiError):
        await _client(tmp_path, handler).pull_artifact(
            "prf_p1", "down.bin", tmp_path / "out.bin"
        )
    assert released == [{"claim_token": "claim-2"}]


@pytest.mark.asyncio
async def test_pull_pending_download_keeps_file_when_ack_response_is_lost(
    tmp_path: Path,
) -> None:
    ack_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal ack_calls
        if request.url.path == "/api/v1/profiles/prf_p1":
            return httpx.Response(200, json={"profile_id": "prf_p1"})
        if request.url.path == "/api/v1/profiles/prf_p1/artifacts":
            return httpx.Response(200, json=[])
        if request.url.path == "/api/v1/pending-downloads":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "dl_111111111111",
                        "profile_id": "prf_p1",
                        "name": "down.bin",
                        "size": 4,
                        "state": "pending",
                        "created_at": "2026-12-21T00:00:00Z",
                    }
                ],
            )
        if request.url.path == "/api/v1/pending-downloads/dl_111111111111/claim":
            return httpx.Response(
                200,
                json={
                    "id": "dl_111111111111",
                    "profile_id": "prf_p1",
                    "name": "down.bin",
                    "size": 4,
                    "state": "claimed",
                    "created_at": "2026-12-21T00:00:00Z",
                    "claim_token": "claim-lost",
                    "claim_expires_at": "2026-12-21T00:10:00Z",
                },
            )
        if request.url.path == "/api/v1/pending-downloads/dl_111111111111/content":
            return httpx.Response(200, content=b"DATA")
        if request.url.path == "/api/v1/pending-downloads/dl_111111111111/ack":
            ack_calls += 1
            if ack_calls == 1:
                return httpx.Response(
                    500,
                    json={"error": "internal", "message": "response lost", "retryable": True},
                )
            return httpx.Response(
                404,
                json={"error": "download_not_found", "message": "consumed", "retryable": False},
            )
        raise AssertionError(f"unexpected request {request.method} {request.url}")

    dest = tmp_path / "out.bin"
    result = await _client(tmp_path, handler).pull_artifact(
        "prf_p1", "down.bin", dest
    )
    assert ack_calls == 2
    assert dest.read_bytes() == b"DATA"
    assert result["bytes"] == 4


@pytest.mark.asyncio
async def test_pull_pending_download_updates_token_after_409_reclaim_and_retries_ack(
    tmp_path: Path,
) -> None:
    ack_tokens: list[str] = []
    claim_calls = 0
    release_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal claim_calls, release_calls
        body = json.loads(request.content) if request.content else None
        if request.url.path == "/api/v1/profiles/prf_p1":
            return httpx.Response(200, json={"profile_id": "prf_p1"})
        if request.url.path == "/api/v1/profiles/prf_p1/artifacts":
            return httpx.Response(200, json=[])
        if request.url.path == "/api/v1/pending-downloads":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "dl_111111111111",
                        "profile_id": "prf_p1",
                        "name": "down.bin",
                        "size": 4,
                        "state": "pending",
                        "created_at": "2026-12-21T00:00:00Z",
                    }
                ],
            )
        if request.url.path == "/api/v1/pending-downloads/dl_111111111111/claim":
            claim_calls += 1
            return httpx.Response(
                200,
                json={
                    "id": "dl_111111111111",
                    "profile_id": "prf_p1",
                    "name": "down.bin",
                    "size": 4,
                    "state": "claimed",
                    "created_at": "2026-12-21T00:00:00Z",
                    "claim_token": f"token-{claim_calls}",
                    "claim_expires_at": "2026-12-21T00:10:00Z",
                },
            )
        if request.url.path == "/api/v1/pending-downloads/dl_111111111111/content":
            return httpx.Response(200, content=b"DATA")
        if request.url.path == "/api/v1/pending-downloads/dl_111111111111/ack":
            token = str((body or {}).get("claim_token") or "")
            ack_tokens.append(token)
            if token == "token-1":
                return httpx.Response(
                    409,
                    json={"error": "claim_expired", "message": "expired", "retryable": True},
                )
            if token == "token-2" and ack_tokens.count("token-2") == 1:
                return httpx.Response(
                    500,
                    json={"error": "internal", "message": "transient", "retryable": True},
                )
            return httpx.Response(200, json={"deleted": "dl_111111111111"})
        if request.url.path == "/api/v1/pending-downloads/dl_111111111111/release":
            release_calls += 1
            return httpx.Response(
                200,
                json={
                    "id": "dl_111111111111",
                    "profile_id": "prf_p1",
                    "name": "down.bin",
                    "size": 4,
                    "state": "pending",
                    "created_at": "2026-12-21T00:00:00Z",
                },
            )
        raise AssertionError(f"unexpected request {request.method} {request.url}")

    dest = tmp_path / "out.bin"
    result = await _client(tmp_path, handler).pull_artifact(
        "prf_p1", "down.bin", dest
    )
    assert dest.read_bytes() == b"DATA"
    assert result["bytes"] == 4
    assert claim_calls == 2
    assert ack_tokens == ["token-1", "token-2", "token-2"]
    assert release_calls == 0
