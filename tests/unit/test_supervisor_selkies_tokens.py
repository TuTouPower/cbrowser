"""Unit tests for Selkies token generation, permissions, and mounts."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from cbrowser.domain.models import ProfileConfig
from cbrowser.supervisor.core import SupervisorCore
from cbrowser.supervisor.docker_adapter import DockerAdapter, DockerSandboxError
from cbrowser.supervisor.path_validator import PathValidator
from cbrowser.supervisor.port_allocator import PortAllocator
from cbrowser.supervisor.selkies_tokens import SelkiesTokens

BROWSER = "sha256:f2a8d42810c13c8480b83e4308669c754e86b0fe4a24c6215159e43a8d1f5346"
STREAM = "sha256:072e86762d2f1810e86a2d20169d4be451b5a19e0ebabc880e882de63ac0d531"


def test_selkies_tokens_randomness_and_uniqueness() -> None:
    t1 = SelkiesTokens.generate()
    t2 = SelkiesTokens.generate()

    assert t1.master_token != t2.master_token
    assert t1.controller_token != t2.controller_token
    assert t1.master_token != t1.controller_token

    # 32 bytes urlsafe is 43 or 44 base64 chars
    assert len(t1.master_token) >= 42
    assert len(t1.controller_token) >= 42
    assert isinstance(t1.master_token, str)
    assert isinstance(t1.controller_token, str)


def test_selkies_tokens_write_credentials_file_0600(tmp_path: Path) -> None:
    tokens = SelkiesTokens.generate()
    target = tmp_path / "selkies_tokens.json"

    tokens.write_credentials_file(target)

    assert target.is_file()
    # File permissions must be 0600 (owner rw only, group and other must be 0)
    mode = target.stat().st_mode & 0o777
    assert mode == 0o600

    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["master_token"] == tokens.master_token
    assert data["controller_token"] == tokens.controller_token


@pytest.mark.asyncio
async def test_start_stream_container_requires_selkies_tokens_file(
    tmp_path: Path,
) -> None:
    root = tmp_path / "data"
    engine = root / "engine_cache"
    engine.mkdir(parents=True)
    (engine / "geoip").mkdir(parents=True)
    validator = PathValidator(root)
    mock_client = MagicMock()

    adapter = DockerAdapter(
        path_validator=validator,
        engine_cache_dir=engine,
        docker_client=mock_client,
        browser_image=BROWSER,
        stream_image=STREAM,
        policy_image=BROWSER,
    )

    adapter.remember_profile_number("p1", 1)

    dirs = adapter.prepare_profile_directories("p1")
    (dirs["x11"] / "X99").touch()
    (dirs["runtime"] / "Xauthority").touch()
    secret_dir = adapter.validator.get_secret_dir("p1")
    secret_dir.mkdir(parents=True, exist_ok=True)
    agent_secret = secret_dir / "agent_secret.txt"
    agent_secret.write_text("agent_secret_test", encoding="utf-8")
    agent_secret.chmod(0o600)

    expected_msg = "Explicit Stream Selkies token credential file is required"
    # 1. Missing selkies_tokens_path argument -> raises DockerSandboxError
    with pytest.raises(DockerSandboxError, match=expected_msg):
        await adapter.start_stream_container(
            profile_id="p1",
            runtime_instance_id="r1",
            browser_container_name="cbrowser-p1-browser",
            udp_mux_port=30006,
            agent_secret_path=agent_secret,
            selkies_tokens_path=None,
        )

    # 2. Path points to non-existent file -> raises DockerSandboxError
    non_existent = root / "runtime" / "p1" / "non_existent.json"
    with pytest.raises(DockerSandboxError, match=expected_msg):
        await adapter.start_stream_container(
            profile_id="p1",
            runtime_instance_id="r1",
            browser_container_name="cbrowser-p1-browser",
            udp_mux_port=30006,
            agent_secret_path=agent_secret,
            selkies_tokens_path=non_existent,
        )


@pytest.mark.asyncio
async def test_start_stream_container_enforces_0600_permissions(tmp_path: Path) -> None:
    root = tmp_path / "data"
    engine = root / "engine_cache"
    engine.mkdir(parents=True)
    (engine / "geoip").mkdir(parents=True)
    validator = PathValidator(root)
    mock_client = MagicMock()

    adapter = DockerAdapter(
        path_validator=validator,
        engine_cache_dir=engine,
        docker_client=mock_client,
        browser_image=BROWSER,
        stream_image=STREAM,
        policy_image=BROWSER,
    )

    adapter.remember_profile_number("p1", 1)

    dirs = adapter.prepare_profile_directories("p1")
    secret_dir = adapter.validator.get_secret_dir("p1")
    secret_dir.mkdir(parents=True, exist_ok=True)
    agent_secret = secret_dir / "agent_secret.txt"
    agent_secret.write_text("agent_secret_test", encoding="utf-8")
    agent_secret.chmod(0o600)

    tokens_path = dirs["runtime"] / "selkies_tokens.json"
    tokens_path.write_text("{}", encoding="utf-8")

    # Insecure permission 0o644 (group/other readable) -> must be rejected
    tokens_path.chmod(0o644)
    with pytest.raises(DockerSandboxError, match="must have 0600 permissions"):
        await adapter.start_stream_container(
            profile_id="p1",
            runtime_instance_id="r1",
            browser_container_name="cbrowser-p1-browser",
            udp_mux_port=30006,
            agent_secret_path=agent_secret,
            selkies_tokens_path=tokens_path,
        )

    # Insecure permission 0o664 -> must be rejected
    tokens_path.chmod(0o664)
    with pytest.raises(DockerSandboxError, match="must have 0600 permissions"):
        await adapter.start_stream_container(
            profile_id="p1",
            runtime_instance_id="r1",
            browser_container_name="cbrowser-p1-browser",
            udp_mux_port=30006,
            agent_secret_path=agent_secret,
            selkies_tokens_path=tokens_path,
        )


# NOTE (t113 AC-004): retired test_supervisor_core_start_profile_provisions_selkies_tokens
# because default SupervisorCore starts profiles without Stream when zero
# viewers exist; replaced below verifying 0600 Selkies tokens are still
# provisioned on start_profile AND consumed by on-demand Stream creation.
@pytest.mark.asyncio
async def test_t113_start_profile_provisions_selkies_tokens_and_ondemand_stream(
    tmp_path: Path, fixture_font_set: str
) -> None:
    root = tmp_path / "data"
    engine = root / "engine_cache"
    engine.mkdir(parents=True)
    (engine / "geoip").mkdir(parents=True)
    validator = PathValidator(root)
    dirs = {
        "profile": root / "profiles" / "p1",
        "runtime": root / "runtime" / "p1",
        "events": root / "events" / "p1",
        "exchange": root / "exchange" / "p1",
        "x11": root / "runtime" / "p1" / "x11",
        "pulse": root / "runtime" / "p1" / "pulse",
    }
    for d in dirs.values():
        d.mkdir(parents=True, exist_ok=True)

    key_file = tmp_path / "agent_key"
    key_file.write_text("01234567890123456789012345678901", encoding="utf-8")
    key_file.chmod(0o600)

    mock_stream_c = MagicMock()
    mock_stream_c.id = "s_id"
    mock_stream_c.name = "stream_c"
    mock_stream_c.status = "running"
    mock_stream_c.reload = MagicMock()

    mock_browser_c = MagicMock()
    mock_browser_c.id = "b_id"
    mock_browser_c.name = "browser_c"

    def write_runner_info(profile_id, runtime_instance_id, snapshot_json_path):
        (dirs["runtime"] / "x11" / "X99").touch()
        (dirs["runtime"] / "pulse" / "pulse.sock").touch()
        (dirs["runtime"] / "Xauthority").touch()
        (dirs["runtime"] / "agent.sock").touch()
        runner_info = dirs["runtime"] / "runner_info.json"
        runner_info.write_text(
            json.dumps(
                {
                    "profile_id": profile_id,
                    "runtime_instance_id": runtime_instance_id,
                    "config_version": 1,
                    "browser_pid": 12345,
                }
            ),
            encoding="utf-8",
        )
        return mock_browser_c

    adapter = SimpleNamespace(
        validator=validator,
        prepare_profile_directories=lambda _: dirs,
        create_profile_network=AsyncMock(),
        attach_profile_infrastructure=MagicMock(return_value={}),
        start_browser_container=AsyncMock(side_effect=write_runner_info),
        start_stream_container=AsyncMock(return_value=mock_stream_c),
        get_stream_container_name=lambda pid: f"stream-{pid}",
        get_profile_containers=lambda _pid: {"browser": mock_browser_c, "stream": None},
        cleanup_container_by_name=MagicMock(),
        teardown_profile=AsyncMock(),
        cleanup_profile_processes=MagicMock(),
        ensure_runtime_cache=AsyncMock(),
    )

    (dirs["runtime"] / "agent.sock").touch()

    events = SimpleNamespace(
        drain_runtime_events=AsyncMock(return_value=0),
        forward_exit_event=AsyncMock(),
        emit_event=AsyncMock(),
    )
    ports = PortAllocator(30000, 30010)

    def _handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/state/snapshot"):
            state = {
                "profile_id": "p1",
                "display_number": 1,
                "desired_state": "running",
                "observed_state": "stopped",
                "runtime_instance_id": None,
                "config_version": 1,
                "failure_count": 0,
                "restart_blocked": False,
                "last_exit_event_id": None,
                "backoff_started_at": None,
                "next_retry_at": None,
                "updated_at": "2026-01-01T00:00:00+00:00",
                "state_revision": 1,
            }
            return httpx.Response(
                200,
                json={
                    "api_epoch": "selkies-test-epoch",
                    "profiles": [state],
                    "next_cursor": None,
                },
            )
        return httpx.Response(
            200,
            json={"status": "ok", "desired_state": "running", "restart_blocked": False},
        )

    transport = httpx.MockTransport(_handler)

    mock_gw = SimpleNamespace(
        has_foreground_viewers=AsyncMock(return_value=True),
        disconnect_viewers=AsyncMock(),
    )

    async with httpx.AsyncClient(
        transport=transport, base_url="http://test-api"
    ) as api:
        core = SupervisorCore(
            docker_adapter=adapter,
            port_allocator=ports,
            event_forwarder=events,
            api_client=api,
            gateway_url="ws://supervisor-host-gw:18097",
            token_file=None,
            agent_key_file=key_file,
            gateway_control=mock_gw,
        )

        session = await core.start_profile(
            "p1", ProfileConfig(name="p1", font_set_id=fixture_font_set)
        )
        assert session.stream_container_id is None
        adapter.start_stream_container.assert_not_called()

        # Verify 0600 credentials are ready immediately on pure-browser start.
        tokens_file = validator.get_secret_dir("p1") / f"selkies_tokens_{session.runtime_instance_id}.json"
        assert tokens_file.is_file()
        assert (tokens_file.stat().st_mode & 0o777) == 0o600
        assert not tokens_file.is_relative_to(dirs["runtime"])

        # Trigger on-demand stream creation and verify the same secret file is passed.
        core.update_consumer_interest("p1", handshaking=True)
        assert await core.ensure_stream_for_consumer("p1") is True
        call_kwargs = adapter.start_stream_container.call_args.kwargs
        assert call_kwargs["selkies_tokens_path"] == tokens_file

        data = json.loads(tokens_file.read_text(encoding="utf-8"))
        assert "master_token" in data
        assert "controller_token" in data
        assert len(data["master_token"]) >= 42

        # Verify session and attributes do not leak master_token
        session_dict = vars(session)
        assert data["master_token"] not in str(session_dict)


# NOTE (t080): test_start_stream_container_mounts_tokens_file_readonly was removed wholesale because they asserted the
# pre-t080 host bind-mount `volumes` dict representation; ADR 029
# replaces it with typed named-volume subpath `mounts`.  The same
# scenarios are covered under the new representation by
# tests/unit/test_t080_adapter_mounts.py.

