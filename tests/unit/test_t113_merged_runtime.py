"""t113 AC-006: runner + UDS Agent in one asyncio process, no supervisord."""

from pathlib import Path

import pytest


def test_entrypoint_has_no_supervisord():
    root = Path(__file__).resolve().parents[2]
    entrypoint = (
        root / "config/docker/browser_runtime/entrypoint.sh"
    ).read_text()
    assert "supervisord" not in entrypoint
    assert "cbrowser.runtime_agent.merged_runtime" in entrypoint


async def test_merged_runtime_runs_both_components(monkeypatch):
    import asyncio
    import signal
    from types import SimpleNamespace

    from cbrowser.runtime_agent import merged_runtime

    calls = []

    class FakeRunner:
        exit_task = None

        def __init__(self, **_kwargs):
            calls.append("runner_init")

        async def start(self):
            calls.append("runner_start")

        async def stop(self):
            calls.append("runner_stop")

    async def fake_agent(*_args, **_kwargs):
        calls.append("agent_start")
        await asyncio.sleep(3600)

    monkeypatch.setattr(merged_runtime, "run_uds_agent", fake_agent)

    args = SimpleNamespace(
        run_dir="/tmp/run", download_dir="/tmp/dl", events_dir=None
    )
    runner = FakeRunner()

    async def scenario():
        captured = {}

        def add_handler(sig, cb):
            captured[sig] = cb

        def remove_handler(sig):
            captured.pop(sig, None)

        loop = asyncio.get_running_loop()
        orig_add, orig_remove = loop.add_signal_handler, loop.remove_signal_handler
        loop.add_signal_handler = add_handler
        loop.remove_signal_handler = remove_handler
        try:
            task = asyncio.create_task(merged_runtime.run_merged(runner, args))
            while signal.SIGTERM not in captured:
                await asyncio.sleep(0.01)
            captured[signal.SIGTERM]()
            await asyncio.wait_for(task, timeout=5)
        finally:
            loop.add_signal_handler, loop.remove_signal_handler = orig_add, orig_remove

    await asyncio.wait_for(scenario(), timeout=8)
    assert "runner_init" in calls
    assert "runner_start" in calls
    assert "agent_start" in calls
    assert "runner_stop" in calls


async def test_t113_agent_crash_restarts_in_process_without_stopping_browser(
    monkeypatch,
):
    """t113 AC-006 / f012/f015: UDS Agent crash logs via merged_runtime.logger,
    restarts inside agent_supervisor, and never tears down the Browser."""
    import asyncio
    import signal
    from types import SimpleNamespace

    from cbrowser.runtime_agent import merged_runtime

    agent_attempts = 0
    calls: list[str] = []

    class FakeRunner:
        exit_task = None

        async def start(self):
            calls.append("runner_start")

        async def stop(self):
            calls.append("runner_stop")

    async def flaky_agent(*_args, **_kwargs):
        nonlocal agent_attempts
        agent_attempts += 1
        calls.append(f"agent_attempt_{agent_attempts}")
        if agent_attempts < 3:
            raise RuntimeError("transient agent error")
        await asyncio.sleep(3600)

    monkeypatch.setattr(merged_runtime, "run_uds_agent", flaky_agent)
    orig_sleep = asyncio.sleep

    async def fast_sleep(delay):
        await orig_sleep(0 if delay >= 1 else delay)

    monkeypatch.setattr(merged_runtime.asyncio, "sleep", fast_sleep)

    args = SimpleNamespace(
        run_dir="/tmp/run", download_dir="/tmp/dl", events_dir=None
    )
    runner = FakeRunner()
    captured = {}

    def add_handler(sig, cb):
        captured[sig] = cb

    def remove_handler(sig):
        captured.pop(sig, None)

    loop = asyncio.get_running_loop()
    orig_add, orig_remove = loop.add_signal_handler, loop.remove_signal_handler
    loop.add_signal_handler = add_handler
    loop.remove_signal_handler = remove_handler
    try:
        task = asyncio.create_task(merged_runtime.run_merged(runner, args))
        while agent_attempts < 3:
            await orig_sleep(0.01)
        # Browser remained untouched across both UDS agent crashes/restarts.
        assert "runner_stop" not in calls
        assert calls.count("runner_start") == 1
        captured[signal.SIGTERM]()
        await asyncio.wait_for(task, timeout=5)
    finally:
        loop.add_signal_handler, loop.remove_signal_handler = orig_add, orig_remove

    assert agent_attempts == 3
    assert "runner_stop" in calls


async def test_t113_docker_adapter_policy_agent_uses_dedicated_image_and_limits(
    tmp_path: Path,
):
    """t113 AC-006/AC-007/AC-009: DockerAdapter uses minimal policy image,
    per-role non-zero hard limits, and shares Browser IPC without shm_size."""
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    import pytest
    from docker.errors import NotFound
    from cbrowser.supervisor.docker_adapter import DockerAdapter
    from cbrowser.supervisor.path_validator import PathValidator
    from cbrowser.supervisor.policy_agent_protocol import PolicyAgentIdentity

    root = (tmp_path / "data").resolve()
    engine = root / "engine"
    (engine / "geoip").mkdir(parents=True)
    client = MagicMock()
    created_containers: list[tuple[tuple, dict]] = []
    run_containers: list[tuple[tuple, dict]] = []

    def fake_create(*args, **kwargs):
        created_containers.append((args, kwargs))
        c = MagicMock()
        c.id = f"cid-{len(created_containers)}"
        c.name = kwargs.get("name", "c")
        c.status = "running"
        return c

    def fake_run(*args, **kwargs):
        run_containers.append((args, kwargs))
        c = MagicMock()
        c.id = f"rcid-{len(run_containers)}"
        c.name = kwargs.get("name", "s")
        c.status = "running"
        return c

    client.containers.create.side_effect = fake_create
    client.containers.run.side_effect = fake_run
    client.containers.get.side_effect = NotFound("none")
    client.networks.get.side_effect = NotFound("none")
    client.api.inspect_container.return_value = {
        "Config": {
            "Hostname": "cbrowser-p1-browser",
            "Labels": {"com.cbrowser.config-version": "1"},
        }
    }
    policy_digest = "sha256:" + "c" * 64
    stream_digest = "sha256:" + "b" * 64
    browser_digest = "sha256:" + "a" * 64

    adapter = DockerAdapter(
        PathValidator(root),
        engine,
        docker_client=client,
        browser_image=browser_digest,
        stream_image=stream_digest,
        policy_image=policy_digest,
    )
    assert adapter.sandbox_mem_limit == "2g"
    assert adapter.sandbox_pids_limit == 512
    assert adapter.stream_mem_limit == "512m"
    assert adapter.stream_pids_limit == 128
    assert adapter.policy_mem_limit == "128m"
    assert adapter.policy_pids_limit == 32
    adapter._profile_numbers["p1"] = 1

    target = MagicMock()
    target.id = "browser-cid-1"
    target.name = "cbrowser-p1-browser"
    target.labels = {"com.cbrowser.profile-number": "1"}
    identity = PolicyAgentIdentity(
        deployment_id="dep-1",
        profile_id="p1",
        runtime_instance_id="inst-1",
        config_version=1,
        role="browser",
        target_container_id=target.id,
    )
    adapter._policy_agent_client = lambda ident: SimpleNamespace(  # type: ignore[method-assign]
        health=lambda: {"identity": ident.model_dump(mode="json")}
    )
    adapter._create_policy_agent(target, identity)
    args, kwargs = created_containers[-1]
    assert args[0] == policy_digest
    assert kwargs["entrypoint"] == [
        "python3",
        "-m",
        "cbrowser.supervisor.policy_agent",
    ]
    assert "NET_ADMIN" in kwargs["cap_add"]
    assert kwargs["mem_limit"] == "128m"
    assert kwargs["memswap_limit"] == "128m"
    assert kwargs["pids_limit"] == 32

    # AC-007/AC-009: Stream shares Browser IPC without conflicting shm_size,
    # and enforces stream-specific limits.
    validator = adapter.validator
    secret_dir = validator.get_secret_dir("p1")
    secret_dir.mkdir(parents=True, exist_ok=True)
    secret_file = secret_dir / "agent_secret.txt"
    secret_file.write_text("x" * 40, encoding="utf-8")
    secret_file.chmod(0o600)
    tokens_file = secret_dir / "selkies_tokens_inst-1.json"
    tokens_file.write_text('{"master_token":"m","controller_token":"c"}', encoding="utf-8")
    tokens_file.chmod(0o600)
    rt_dir = validator.get_runtime_dir("p1")
    (rt_dir / "x11").mkdir(parents=True, exist_ok=True)
    (rt_dir / "x11" / "X99").touch()
    (rt_dir / "pulse").mkdir(parents=True, exist_ok=True)
    (rt_dir / "pulse" / "pulse.sock").touch()
    (rt_dir / "Xauthority").touch()
    snap_file = rt_dir / "snapshot.json"
    snap_file.write_text(
        '{"config": {"screen_width": 1280, "screen_height": 800}}',
        encoding="utf-8",
    )

    adapter.inspect_media_network = MagicMock(  # type: ignore[method-assign]
        return_value={
            "exists": True,
            "conforms": True,
            "gateway_ip": "10.0.0.1",
            "endpoints": {},
            "bridge": "br0",
            "plan": SimpleNamespace(
                gateway_endpoint="10.0.0.1", stream_endpoint="10.0.0.2"
            ),
        }
    )
    adapter._media_acl = MagicMock()  # type: ignore[method-assign]
    await adapter.start_stream_container(
        profile_id="p1",
        runtime_instance_id="inst-1",
        browser_container_name="cbrowser-p1-browser",
        udp_mux_port=30005,
        gateway_url="ws://10.0.0.1:18080",
        agent_secret_path=secret_file,
        selkies_tokens_path=tokens_file,
        snapshot_json_path=snap_file,
    )
    stream_args, stream_kwargs = run_containers[-1]
    assert stream_args[0] == stream_digest
    assert stream_kwargs["ipc_mode"] == "container:cbrowser-p1-browser"
    assert "shm_size" not in stream_kwargs
    assert stream_kwargs["mem_limit"] == "512m"
    assert stream_kwargs["memswap_limit"] == "512m"
    assert stream_kwargs["pids_limit"] == 128

    with pytest.raises(ValueError):
        DockerAdapter(
            PathValidator(root),
            engine,
            docker_client=client,
            browser_image=browser_digest,
            stream_image=stream_digest,
            policy_image=policy_digest,
            policy_pids_limit=0,
        )


@pytest.mark.asyncio
async def test_t113_browser_container_uses_sandbox_limits_and_shm(tmp_path: Path):
    """AC-007/AC-009: start_browser_container applies sandbox limits (2g/512) and shareable 512m shm."""
    import json
    from unittest.mock import AsyncMock, MagicMock
    from docker.errors import NotFound
    from cbrowser.supervisor.docker_adapter import DockerAdapter
    from cbrowser.supervisor.path_validator import PathValidator

    root = tmp_path / "data"
    engine = root / "engine-cache"
    (engine / "geoip").mkdir(parents=True)
    client = MagicMock()
    client.containers.get.side_effect = NotFound("none")
    run_containers: list[tuple[tuple, dict]] = []

    def _run(*args, **kwargs):
        run_containers.append((args, kwargs))
        c = MagicMock()
        c.id = "browser-cid"
        c.name = kwargs.get("name", "browser-box")
        return c

    client.containers.run.side_effect = _run
    browser_digest = "sha256:" + "1" * 64
    stream_digest = "sha256:" + "2" * 64
    policy_digest = "sha256:" + "3" * 64
    adapter = DockerAdapter(
        PathValidator(root),
        engine,
        docker_client=client,
        browser_image=browser_digest,
        stream_image=stream_digest,
        policy_image=policy_digest,
    )
    adapter._profile_numbers["p1"] = 1
    rt_dir = adapter.validator.get_runtime_dir("p1")
    rt_dir.mkdir(parents=True, exist_ok=True)
    snap = rt_dir / "snapshot.json"
    snap.write_text(
        json.dumps({"version": 1, "config": {"screen_width": 1280, "screen_height": 720}})
    )

    adapter.create_browser_network = AsyncMock(return_value="cbrowser-browser-net-p1")  # type: ignore[method-assign]
    adapter.ensure_runtime_cache = AsyncMock()  # type: ignore[method-assign]
    adapter._validate_cache_paths = MagicMock()  # type: ignore[method-assign]
    adapter.setup_x11_permissions = MagicMock()  # type: ignore[method-assign]
    adapter.ensure_policy_agent = MagicMock()  # type: ignore[method-assign]
    adapter._policy_from_egress_plan = MagicMock(return_value="policy")  # type: ignore[method-assign]
    adapter._install_network_policy = MagicMock()  # type: ignore[method-assign]

    await adapter.start_browser_container(
        profile_id="p1",
        runtime_instance_id="inst-1",
        snapshot_json_path=snap,
    )
    args, kwargs = run_containers[-1]
    assert args[0] == browser_digest
    assert kwargs["ipc_mode"] == "shareable"
    assert kwargs["shm_size"] == "512m"
    assert kwargs["mem_limit"] == "2g"
    assert kwargs["memswap_limit"] == "2g"
    assert kwargs["pids_limit"] == 512


def test_t113_network_policy_image_contains_media_egress_and_policy_agent():
    """Minimal network_policy image packages both policy_agent and media_egress modules."""
    root = Path(__file__).resolve().parents[2]
    dockerfile = (root / "config/docker/network_policy_runtime/Dockerfile").read_text()
    dockerignore = (
        root / "config/docker/network_policy_runtime/Dockerfile.dockerignore"
    ).read_text()
    for mod in ("network_policy.py", "media_egress.py", "policy_agent.py", "policy_agent_protocol.py"):
        assert mod in dockerfile
        assert f"!src/backend/cbrowser/supervisor/{mod}" in dockerignore


def test_t113_setup_display_isolates_xvfb_and_openbox_process_groups(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Xvfb and Openbox must use start_new_session so tini -g leaves Xvfb up until Browser.close flushes state."""
    from cbrowser.runtime_agent import runner as runner_mod
    from cbrowser.runtime_agent.runner import BrowserRunner

    br = BrowserRunner.__new__(BrowserRunner)
    br.display = ":199"
    br.x11_dir = tmp_path / "x11"
    br.x11_config_dir = tmp_path / "x11-config"
    br.xauth_path = tmp_path / "Xauthority"
    br.openbox_dir = tmp_path / "openbox"
    br.xvfb_proc = None
    br.openbox_proc = None

    monkeypatch.setattr(runner_mod.subprocess, "run", lambda *_a, **_kw: None)
    popen_calls: list[tuple[list[str], dict]] = []

    class FakeProc:
        pid = 1000

        def poll(self):
            return None

    def fake_popen(cmd, **kwargs):
        popen_calls.append((list(cmd), dict(kwargs)))
        if cmd[0] == "Xvfb":
            (br.x11_dir / "X199").touch()
        return FakeProc()

    monkeypatch.setattr(runner_mod.subprocess, "Popen", fake_popen)
    br.setup_display(1280, 720)
    assert len(popen_calls) == 2
    assert popen_calls[0][0][0] == "Xvfb"
    assert popen_calls[0][1].get("start_new_session") is True
    assert popen_calls[1][0][0] == "openbox"
    assert popen_calls[1][1].get("start_new_session") is True


async def test_t113_merged_runtime_keeps_uds_agent_alive_after_browser_exit(
    monkeypatch: pytest.MonkeyPatch,
):
    """Browser or Xvfb failure in runner.exit_task must keep UDS agent serving /health until SIGTERM."""
    import asyncio
    import signal
    from types import SimpleNamespace

    from cbrowser.runtime_agent import merged_runtime

    agent_running = asyncio.Event()
    agent_cancelled = False
    calls: list[str] = []

    class FakeRunner:
        def __init__(self) -> None:
            self.exit_task: asyncio.Task[None] | None = None

        async def start(self) -> None:
            async def _fail_exit() -> None:
                await asyncio.sleep(0.02)
                raise RuntimeError("Browser process observation failed")

            self.exit_task = asyncio.create_task(_fail_exit())

        async def stop(self) -> None:
            calls.append("runner_stop")

    async def fake_agent(*_args, **_kwargs) -> None:
        nonlocal agent_cancelled
        agent_running.set()
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            agent_cancelled = True
            raise

    monkeypatch.setattr(merged_runtime, "run_uds_agent", fake_agent)
    args = SimpleNamespace(run_dir="/tmp/run", download_dir="/tmp/dl", events_dir=None)
    runner = FakeRunner()

    captured: dict[int, object] = {}
    loop = asyncio.get_running_loop()
    orig_add, orig_remove = loop.add_signal_handler, loop.remove_signal_handler
    loop.add_signal_handler = lambda sig, cb: captured.__setitem__(sig, cb)  # type: ignore[method-assign]
    loop.remove_signal_handler = lambda sig: captured.pop(sig, None)  # type: ignore[method-assign]
    try:
        task = asyncio.create_task(merged_runtime.run_merged(runner, args))
        await asyncio.wait_for(agent_running.wait(), timeout=2.0)
        assert runner.exit_task is not None
        with pytest.raises(RuntimeError):
            await runner.exit_task
        await asyncio.sleep(0.05)
        # UDS agent and run_merged must stay alive after browser exit until SIGTERM.
        assert not task.done()
        assert not agent_cancelled
        assert "runner_stop" not in calls

        cb = captured[signal.SIGTERM]
        cb()  # type: ignore[operator]
        await asyncio.wait_for(task, timeout=2.0)
    finally:
        loop.add_signal_handler, loop.remove_signal_handler = orig_add, orig_remove

    assert agent_cancelled
    assert "runner_stop" in calls
