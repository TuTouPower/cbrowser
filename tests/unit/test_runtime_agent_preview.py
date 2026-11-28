from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from cbrowser.preview import (
    PreviewPolicy,
    preview_dir,
    read_policy,
    write_policy,
)
from cbrowser.runtime_agent.agent import create_agent_app
from cbrowser.runtime_agent.preview_capture import PreviewCaptureLoop


def _runner_dir(tmp_path: Path) -> Path:
    run_dir = tmp_path / "run"
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "runner_info.json").write_text(
        json.dumps(
            {
                "profile_id": "p1",
                "runtime_instance_id": "inst-1",
                "config_version": 1,
                "display": ":99",
                "browser_ws_url": "ws://127.0.0.1:9222/cdp",
            }
        ),
        encoding="utf-8",
    )
    return run_dir


@pytest.mark.asyncio
async def test_disabled_policy_skips_capture(tmp_path: Path) -> None:
    directory = preview_dir(tmp_path, "p1")
    write_policy(
        directory,
        PreviewPolicy(enabled=False, epoch=5, runtime_instance_id="inst-1"),
    )
    loop = PreviewCaptureLoop(
        directory,
        ":99",
        "inst-1",
        capture=lambda _d: pytest.fail("capture must be skipped"),
    )

    await loop.capture_once()

    assert loop.last_captured_at is None
    assert not (directory / "latest.jpg").exists()


@pytest.mark.asyncio
async def test_missing_policy_skips_capture(tmp_path: Path) -> None:
    directory = preview_dir(tmp_path, "p1")
    loop = PreviewCaptureLoop(
        directory,
        ":99",
        "inst-1",
        capture=lambda _d: pytest.fail("capture must be skipped"),
    )

    await loop.capture_once()

    assert loop.last_captured_at is None


@pytest.mark.asyncio
async def test_health_details_include_preview_captured_at(tmp_path: Path) -> None:
    directory = preview_dir(tmp_path, "p1")
    loop = PreviewCaptureLoop(directory, ":99", "inst-1")
    loop.last_captured_at = "2026-11-08T00:00:00+00:00"
    app = create_agent_app(
        run_dir=_runner_dir(tmp_path),
        default_download_dir=tmp_path / "downloads",
        preview_loop=loop,
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://agent"
    ) as client:
        resp = await client.get("/health")

    assert resp.status_code == 200
    assert resp.json()["details"]["preview_captured_at"] == "2026-11-08T00:00:00+00:00"


@pytest.mark.asyncio
async def test_control_preview_policy_updates_in_memory_policy(
    tmp_path: Path,
) -> None:
    directory = preview_dir(tmp_path, "p1")
    loop = PreviewCaptureLoop(directory, ":99", "inst-1")
    app = create_agent_app(
        run_dir=_runner_dir(tmp_path),
        default_download_dir=tmp_path / "downloads",
        preview_loop=loop,
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://agent"
    ) as client:
        resp = await client.post(
            "/control",
            json={
                "action": "preview_policy",
                "params": {
                    "enabled": True,
                    "epoch": 7,
                    "runtime_instance_id": "inst-1",
                    "request_id": "r1",
                },
            },
        )

    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"
    assert loop.policy == PreviewPolicy(
        enabled=True, epoch=7, runtime_instance_id="inst-1"
    )
    assert read_policy(directory) is None


@pytest.mark.asyncio
async def test_set_policy_is_epoch_monotonic_and_never_writes(tmp_path: Path) -> None:
    directory = preview_dir(tmp_path, "p1")
    loop = PreviewCaptureLoop(directory, ":99", "inst-1")
    loop.set_policy(enabled=True, epoch=9, runtime_instance_id="inst-1")
    assert loop.policy == PreviewPolicy(
        enabled=True, epoch=9, runtime_instance_id="inst-1"
    )
    loop.set_policy(enabled=True, epoch=8, runtime_instance_id="inst-1")
    assert loop.policy.epoch == 9
    assert read_policy(directory) is None


@pytest.mark.asyncio
async def test_t113_preview_interest_starts_stops_capture_and_policy_disabled_wins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """t113 AC-003 / f015: per-profile interest gates capture, release stops it,
    and explicit capture_preview=False overrides any active subscriber interest."""
    import cbrowser.runtime_agent.preview_capture as pc_mod

    directory = preview_dir(tmp_path, "p1")
    write_policy(
        directory,
        PreviewPolicy(enabled=True, epoch=10, runtime_instance_id="inst-1"),
    )
    captures: list[str] = []

    def fake_capture(display: str) -> tuple[bytes, tuple[int, int]]:
        captures.append(display)
        return b"jpeg-bytes", (480, 300)

    monkeypatch.setattr(pc_mod, "valid_frame", lambda _b, _size=None: True)
    loop = PreviewCaptureLoop(
        directory,
        ":99",
        "inst-1",
        capture=fake_capture,
        require_interest=True,
    )
    # 1) Interest absent -> skip even though policy.enabled=True.
    await loop.capture_once()
    assert captures == []

    # 2) UDS /control preview_interest=True enables capture.
    app = create_agent_app(
        run_dir=_runner_dir(tmp_path),
        default_download_dir=tmp_path / "downloads",
        preview_loop=loop,
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://agent"
    ) as client:
        resp_on = await client.post(
            "/control",
            json={"action": "preview_interest", "params": {"active": True}},
        )
        assert resp_on.status_code == 200
        await loop.capture_once()
        assert len(captures) == 1

        # 3) Release interest -> capture stops immediately.
        resp_off = await client.post(
            "/control",
            json={"action": "preview_interest", "params": {"active": False}},
        )
        assert resp_off.status_code == 200
        await loop.capture_once()
        assert len(captures) == 1

        # 4) Re-subscribing interest CANNOT override explicit policy disabled.
        loop.set_policy(enabled=False, epoch=11, runtime_instance_id="inst-1")
        await client.post(
            "/control",
            json={"action": "preview_interest", "params": {"active": True}},
        )
        await loop.capture_once()
        assert len(captures) == 1


@pytest.mark.asyncio
async def test_t113_f019_runtime_coordinator_expires_preview_interest_by_clock():
    """t113 AC-003 f019: injected clock expiry sends active=False to Supervisor once TTL elapses."""
    import json
    from types import SimpleNamespace
    import httpx
    from cbrowser.api.runtime_coordinator import RuntimeCoordinator

    now = [100.0]
    posts: list[tuple[str, dict]] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        posts.append((request.url.path, json.loads(request.content.decode())))
        return httpx.Response(200, json={"status": "ok"})

    coord = RuntimeCoordinator(
        "http://supervisor.local",
        "sup-token",
        SimpleNamespace(),
        transport=httpx.MockTransport(handler),
        convergence_clock=lambda: now[0],
    )
    try:
        await coord.set_preview_interest("p1", active=True, ttl_seconds=10.0)
        assert posts == [("/supervisor/v1/profiles/p1/preview-interest", {"active": True})]

        now[0] = 109.5
        await coord._expire_preview_interests()
        assert len(posts) == 1

        now[0] = 110.0
        await coord._expire_preview_interests()
        assert posts == [
            ("/supervisor/v1/profiles/p1/preview-interest", {"active": True}),
            ("/supervisor/v1/profiles/p1/preview-interest", {"active": False}),
        ]
        assert "p1" not in coord._preview_interest_until
    finally:
        if coord._client is not None:
            await coord._client.aclose()
