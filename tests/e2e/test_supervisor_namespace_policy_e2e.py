"""Production-grade Kernel E2E Blackbox Test for Network Policy and Startup Gate.

Contract invariants:
1. Startup Gate Process Sentinel (real subprocess test):
   - Blocks application startup while ready.json is absent.
   - Rejects missing ready.json on timeout or malformed JSON.
   - Rejects mismatched instance_id, mismatched role, or status != 'ready'.
   - Successfully executes application command ONLY when valid marker arrives.
2. Kernel Network Policy Application & Isolation:
   - Uses CBROWSER_SUPERVISOR_TEST_IMAGE as the immutable Policy Agent
     image (t082: one persistent Agent per target netns replaces the
     one-shot policy helper).
   - Uses CBROWSER_RUNTIME_TEST_IMAGE as Python raw server/client target.
   - Target containers run as UID 1000:1000, read_only=True, cap_drop=['ALL'].
   - Policy Agent container runs with cap_drop=['ALL'],
     cap_add=['NET_ADMIN'], security_opt=['no-new-privileges:true'],
     read_only=True, network_mode='container:<target_id>', and only
     its own socket directory bind-mounted at
     /run/cbrowser_policy_agent.
   - Agent entrypoint is explicitly
     ['python3', '-m', 'cbrowser.supervisor.policy_agent']; the test
     drives it through the production PolicyAgentClient over the
     bind-mounted Unix socket.
   - Policy persistence after the Agent exits and is removed.
   - Positive same-peer communication to explicitly allowed TCP endpoint.
   - Negative same-peer blocked port (listening raw socket, but not in policy).
   - Negative cross-peer / blocked bridge communication.
   - Negative other-bridge communication (isolated network).
   - IPv4 public egress verified reachable (e.g. 1.1.1.1:80).
   - Non-modified namespaces remain unaffected.
   - Real dual-stack / ULA IPv6 fail-closed verification.
3. Clean-up & Tracking:
   - Strict tracking of all containers and networks with 't005-nsbb-' prefix.
   - Exact cleanup in finally blocks ensuring 0 leaked resources.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import docker
import pytest

from e2e_env import require_e2e_env
from e2e_volumes import (
    ContainerPolicyAgentClient,
    init_prefix_volumes,
    policy_agent_socket_mount,
    remove_prefix_volumes,
)
from cbrowser.supervisor.container_spec import policy_agent_environment
from cbrowser.supervisor.network_policy import NetworkPolicySpec
from cbrowser.supervisor.policy_agent_protocol import PolicyAgentIdentity

pytestmark = [
    pytest.mark.serial,
    pytest.mark.e2e_images(
        "CBROWSER_RUNTIME_TEST_IMAGE",
        "CBROWSER_NETWORK_POLICY_IMAGE",
        "CBROWSER_SUPERVISOR_TEST_IMAGE",
    ),
]

logger = logging.getLogger("cbrowser.test.namespace_policy_e2e")


def _get_required_env_image(env_var: str) -> str:
    val = require_e2e_env(env_var)[env_var]
    if not (val.startswith("sha256:") or "@sha256:" in val):
        pytest.fail(f"Env var {env_var} must be immutable digest, got: {val}")
    return val


@pytest.fixture
def policy_helper_image(docker_client: docker.DockerClient) -> str:
    img = os.environ.get("CBROWSER_NETWORK_POLICY_IMAGE") or _get_required_env_image(
        "CBROWSER_NETWORK_POLICY_IMAGE"
    )
    try:
        docker_client.images.get(img)
    except docker.errors.ImageNotFound:
        pytest.fail(f"CBROWSER_NETWORK_POLICY_IMAGE ({img}) not found")
    return img


@pytest.fixture
def policy_client_image(docker_client: docker.DockerClient) -> str:
    img = _get_required_env_image("CBROWSER_SUPERVISOR_TEST_IMAGE")
    try:
        docker_client.images.get(img)
    except docker.errors.ImageNotFound:
        pytest.fail(f"CBROWSER_SUPERVISOR_TEST_IMAGE ({img}) not found")
    return img


@pytest.fixture
def runtime_target_image(docker_client: docker.DockerClient) -> str:
    img = _get_required_env_image("CBROWSER_RUNTIME_TEST_IMAGE")
    try:
        docker_client.images.get(img)
    except docker.errors.ImageNotFound:
        pytest.fail(f"CBROWSER_RUNTIME_TEST_IMAGE ({img}) not found")
    return img


@pytest.fixture
def docker_client() -> docker.DockerClient:
    return docker.from_env()


@pytest.fixture
def resource_tracker(docker_client: docker.DockerClient):
    """Tracks created containers, networks, and volume prefixes for cleanup."""
    containers: list[docker.models.containers.Container] = []
    networks: list[docker.models.networks.Network] = []
    volume_prefixes: list[str] = []

    class Tracker:
        def counts(self) -> tuple[int, int]:
            """Return (containers, networks) registered so far."""
            return len(containers), len(networks)

        def register_container(
            self, container: docker.models.containers.Container
        ) -> docker.models.containers.Container:
            containers.append(container)
            return container

        def register_network(
            self, network: docker.models.networks.Network
        ) -> docker.models.networks.Network:
            networks.append(network)
            return network

        def register_volume_prefix(self, prefix: str) -> None:
            if prefix not in volume_prefixes:
                volume_prefixes.append(prefix)

    tracker = Tracker()
    yield tracker

    for c in reversed(containers):
        try:
            c.stop(timeout=2)
        except docker.errors.NotFound:
            pass
        except Exception as exc:  # noqa: BLE001
            logger.debug("Container stop error: %s", type(exc).__name__)
        try:
            c.remove(force=True)
        except docker.errors.NotFound:
            pass
        except Exception as exc:  # noqa: BLE001
            logger.debug("Container remove error: %s", type(exc).__name__)

    for n in reversed(networks):
        try:
            n.remove()
        except docker.errors.NotFound:
            pass
        except Exception as exc:  # noqa: BLE001
            logger.debug("Network remove error: %s", type(exc).__name__)

    for vp in reversed(volume_prefixes):
        remove_prefix_volumes(docker_client, vp)


def test_startup_gate_subprocess_sentinel(tmp_path: Path) -> None:
    """Verify startup_gate.py in a real subprocess: sentinel blocks & execs."""
    gate_dir = tmp_path / "gate"
    gate_dir.mkdir(parents=True)
    out_file = tmp_path / "app_executed.txt"

    instance_id = f"inst-{uuid.uuid4().hex[:6]}"
    role = "browser"

    gate_script = (
        Path(__file__).resolve().parents[2]
        / "src"
        / "backend"
        / "cbrowser"
        / "supervisor"
        / "startup_gate.py"
    )

    cmd = [
        sys.executable,
        str(gate_script),
        "--instance-id",
        instance_id,
        "--role",
        role,
        "--gate-dir",
        str(gate_dir),
        "--timeout",
        "3.0",
        "--poll-interval",
        "0.05",
        "--",
        sys.executable,
        "-c",
        f"from pathlib import Path; Path({str(out_file)!r}).write_text('SUCCESS')",
    ]

    # 1. Absence of marker: process waits and does not execute application
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert proc.poll() is None, "Gate exited prematurely while marker absent"
    assert not out_file.exists(), "Target app ran before marker appeared!"

    # 2. Corrupt / malformed JSON: gate must reject and exit with non-zero
    marker_file = gate_dir / "ready.json"
    marker_file.write_text("{corrupt-json", encoding="utf-8")
    ret_corrupt = proc.wait(timeout=2.0)
    assert ret_corrupt != 0, f"Gate did not reject corrupt JSON (ret={ret_corrupt})"
    assert not out_file.exists()
    marker_file.unlink()

    # 3. Mismatched instance_id: gate must reject and exit with non-zero
    proc_wrong_inst = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    marker_file.write_text(
        json.dumps({"instance_id": "other-inst", "role": role, "status": "ready"}),
        encoding="utf-8",
    )
    ret_wrong_inst = proc_wrong_inst.wait(timeout=2.0)
    assert ret_wrong_inst != 0, "Gate did not reject mismatched instance_id"
    assert not out_file.exists()
    marker_file.unlink()

    # 4. Mismatched role: gate must reject and exit with non-zero
    proc_wrong_role = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    marker_file.write_text(
        json.dumps({"instance_id": instance_id, "role": "stream", "status": "ready"}),
        encoding="utf-8",
    )
    ret_wrong_role = proc_wrong_role.wait(timeout=2.0)
    assert ret_wrong_role != 0, "Gate did not reject mismatched role"
    assert not out_file.exists()
    marker_file.unlink()

    # 5. Non-ready status: gate must reject and exit with non-zero
    proc_wrong_status = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    marker_file.write_text(
        json.dumps(
            {"instance_id": instance_id, "role": role, "status": "initializing"}
        ),
        encoding="utf-8",
    )
    ret_wrong_status = proc_wrong_status.wait(timeout=2.0)
    assert ret_wrong_status != 0, "Gate did not reject non-ready status"
    assert not out_file.exists()
    marker_file.unlink()

    # 6. Valid ready marker: gate allows os.execv of application command
    proc_valid = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert proc_valid.poll() is None
    assert not out_file.exists()

    tmp_marker = gate_dir / "ready.json.tmp"
    tmp_marker.write_text(
        json.dumps({"instance_id": instance_id, "role": role, "status": "ready"}),
        encoding="utf-8",
    )
    tmp_marker.replace(gate_dir / "ready.json")

    ret_valid = proc_valid.wait(timeout=2.0)
    assert ret_valid == 0, f"Gate failed with exit code {ret_valid}"
    assert out_file.exists(), "Target application was not executed upon valid marker"
    assert out_file.read_text().strip() == "SUCCESS"


def _wait_for_server_ready(container: docker.models.containers.Container) -> None:
    """Bounded wait for Python raw TCP server inside container to log READY."""
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        logs = container.logs().decode("utf-8", errors="replace")
        if "READY" in logs:
            return
        time.sleep(0.05)
    raise TimeoutError(f"Server {container.name} did not become READY in 10s")


def _run_python_probe(
    container: docker.models.containers.Container,
    host: str,
    port: int,
    send_payload: bytes = b"PING\n",
    timeout: float = 1.5,
    family: int = 4,
) -> tuple[int, str]:
    """Execute raw Python client probe inside target container."""
    py_code = (
        "import socket, sys\n"
        "host = sys.argv[1]\n"
        "port = int(sys.argv[2])\n"
        "timeout = float(sys.argv[3])\n"
        "payload = sys.argv[4].encode('utf-8')\n"
        "family = socket.AF_INET6 if int(sys.argv[5]) == 6 else socket.AF_INET\n"
        "try:\n"
        "    s = socket.socket(family, socket.SOCK_STREAM)\n"
        "    s.settimeout(timeout)\n"
        "    s.connect((host, port))\n"
        "    s.sendall(payload)\n"
        "    data = s.recv(1024)\n"
        "    s.close()\n"
        "    sys.stdout.write('RECV:' + data.decode('utf-8', errors='replace'))\n"
        "    sys.exit(0)\n"
        "except Exception as e:\n"
        "    sys.stderr.write(f'ERR:{type(e).__name__}:{e}')\n"
        "    sys.exit(1)\n"
    )
    res = container.exec_run(
        [
            "python3",
            "-c",
            py_code,
            host,
            str(port),
            str(timeout),
            send_payload.decode("utf-8", errors="replace"),
            str(family),
        ],
        user="1000:1000",
    )
    return res.exit_code, res.output.decode("utf-8", errors="replace")


def _start_policy_agent(
    docker_client: docker.DockerClient,
    resource_tracker: Any,
    image: str,
    prefix: str,
    target: docker.models.containers.Container,
    socket_root: Path | None = None,
    *,
    driver_image: str | None = None,
) -> ContainerPolicyAgentClient:
    """Start the target's persistent Policy Agent and return its client.

    Mirrors the production creation shape (docker_adapter): policy
    image, NET_ADMIN only, read-only root, the target's netns, and a
    single named-volume subpath carrying only this Agent's socket directory.
    """
    del socket_root
    init_prefix_volumes(docker_client, prefix, image, roles=("runtime",))
    resource_tracker.register_volume_prefix(prefix)
    identity = PolicyAgentIdentity(
        deployment_id="e2e",
        profile_id=f"e2e-{prefix}",
        runtime_instance_id="e2e-inst",
        config_version=1,
        role="browser",
        target_container_id=target.id,
    )
    agent = resource_tracker.register_container(
        docker_client.containers.create(
            image=image,
            name=f"{prefix}-policy-agent",
            entrypoint=["python3", "-m", "cbrowser.supervisor.policy_agent"],
            command=[],
            network_mode=f"container:{target.id}",
            cap_drop=["ALL"],
            cap_add=["NET_ADMIN"],
            security_opt=["no-new-privileges:true"],
            read_only=True,
            environment=policy_agent_environment(
                deployment_id=identity.deployment_id,
                profile_id=identity.profile_id,
                runtime_instance_id=identity.runtime_instance_id,
                config_version=identity.config_version,
                role=identity.role,
                target_container_id=identity.target_container_id,
            ),
            mounts=[policy_agent_socket_mount(prefix)],
            detach=True,
        )
    )
    agent.start()
    client = ContainerPolicyAgentClient(
        docker_client,
        prefix,
        driver_image or image,
        identity,
        timeout=10.0,
    )
    try:
        health = client.wait_ready_health(timeout_sec=15.0)
    except TimeoutError as exc:
        logs = agent.logs().decode("utf-8", errors="replace")
        raise TimeoutError(f"{exc}: {logs}") from None
    assert health.get("identity") == identity.model_dump(mode="json")
    return client


def test_kernel_network_policy_real_netns(
    docker_client: docker.DockerClient,
    policy_helper_image: str,
    policy_client_image: str,
    runtime_target_image: str,
    resource_tracker: Any,
    tmp_path: Path,
) -> None:
    """Verify kernel network policy in dual-stack netns."""
    prefix = f"t005-nsbb-{uuid.uuid4().hex[:8]}"

    server_script = (
        "import socket, threading, sys\n"
        "def serve(port, msg):\n"
        "    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)\n"
        "    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)\n"
        "    s.bind(('0.0.0.0', port))\n"
        "    s.listen(5)\n"
        "    while True:\n"
        "        conn, _ = s.accept()\n"
        "        _ = conn.recv(1024)\n"
        "        conn.sendall(msg.encode('utf-8'))\n"
        "        conn.close()\n"
        "threading.Thread("
        "target=serve, args=(8888, 'PROXY_PONG'), daemon=True).start()\n"
        "threading.Thread("
        "target=serve, args=(9999, 'OTHER_PONG'), daemon=True).start()\n"
        "sys.stdout.write('READY\\n')\n"
        "sys.stdout.flush()\n"
        "import time\n"
        "while True: time.sleep(1)\n"
    )

    idle_script = "import time; [time.sleep(1) for _ in iter(int, 1)]"

    primary_net = resource_tracker.register_network(
        docker_client.networks.create(
            name=f"{prefix}-pri-net",
            driver="bridge",
            enable_ipv6=True,
            ipam=docker.types.IPAMConfig(
                pool_configs=[
                    docker.types.IPAMPool(
                        subnet=f"fdcb:{uuid.uuid4().hex[:4]}:{uuid.uuid4().hex[:4]}::/64"
                    ),
                ]
            ),
            check_duplicate=True,
        )
    )

    sec_net = resource_tracker.register_network(
        docker_client.networks.create(
            name=f"{prefix}-sec-net",
            driver="bridge",
            check_duplicate=True,
        )
    )

    target_a = resource_tracker.register_container(
        docker_client.containers.create(
            image=runtime_target_image,
            name=f"{prefix}-target-a",
            entrypoint=["python3", "-u", "-c", idle_script],
            command=[],
            network=primary_net.name,
            user="1000:1000",
            read_only=True,
            cap_drop=["ALL"],
            tmpfs={"/tmp": "rw,noexec,nosuid,size=16m"},
            detach=True,
        )
    )
    target_a.start()

    target_b = resource_tracker.register_container(
        docker_client.containers.create(
            image=runtime_target_image,
            name=f"{prefix}-peer-b",
            entrypoint=["python3", "-u", "-c", server_script],
            command=[],
            network=primary_net.name,
            user="1000:1000",
            read_only=True,
            cap_drop=["ALL"],
            tmpfs={"/tmp": "rw,noexec,nosuid,size=16m"},
            detach=True,
        )
    )
    target_b.start()

    target_c = resource_tracker.register_container(
        docker_client.containers.create(
            image=runtime_target_image,
            name=f"{prefix}-proxy-c",
            entrypoint=["python3", "-u", "-c", server_script],
            command=[],
            network=primary_net.name,
            user="1000:1000",
            read_only=True,
            cap_drop=["ALL"],
            tmpfs={"/tmp": "rw,noexec,nosuid,size=16m"},
            detach=True,
        )
    )
    target_c.start()

    target_d = resource_tracker.register_container(
        docker_client.containers.create(
            image=runtime_target_image,
            name=f"{prefix}-other-d",
            entrypoint=["python3", "-u", "-c", server_script],
            command=[],
            network=sec_net.name,
            user="1000:1000",
            read_only=True,
            cap_drop=["ALL"],
            tmpfs={"/tmp": "rw,noexec,nosuid,size=16m"},
            detach=True,
        )
    )
    target_d.start()

    target_e = resource_tracker.register_container(
        docker_client.containers.create(
            image=runtime_target_image,
            name=f"{prefix}-ctrl-e",
            entrypoint=["python3", "-u", "-c", idle_script],
            command=[],
            network=sec_net.name,
            user="1000:1000",
            read_only=True,
            cap_drop=["ALL"],
            tmpfs={"/tmp": "rw,noexec,nosuid,size=16m"},
            detach=True,
        )
    )
    target_e.start()

    _wait_for_server_ready(target_b)
    _wait_for_server_ready(target_c)
    _wait_for_server_ready(target_d)

    target_a.reload()
    target_b.reload()
    target_c.reload()
    target_d.reload()
    target_e.reload()

    ip_b = target_b.attrs["NetworkSettings"]["Networks"][primary_net.name]["IPAddress"]
    ip_c = target_c.attrs["NetworkSettings"]["Networks"][primary_net.name]["IPAddress"]
    ip_d = target_d.attrs["NetworkSettings"]["Networks"][sec_net.name]["IPAddress"]

    code_ctrl, out_ctrl = _run_python_probe(target_e, ip_d, 8888)
    assert code_ctrl == 0 and "PROXY_PONG" in out_ctrl, (
        f"Control container E failed to reach D: code={code_ctrl}, out={out_ctrl}"
    )

    spec = NetworkPolicySpec(
        role="browser",
        allowed_tcp=[(ip_c, 8888)],
        allowed_udp=[],
    )

    agent_client = _start_policy_agent(
        docker_client,
        resource_tracker,
        policy_helper_image,
        prefix,
        target_a,
        tmp_path,
        driver_image=policy_client_image,
    )
    agent_client.install(spec, 1)
    assert agent_client.inspect(spec, 1) is True

    # 1. Positive case: Target C port 8888 allowed
    code_c_allowed, out_c_allowed = _run_python_probe(target_a, ip_c, 8888)
    assert code_c_allowed == 0, f"Allowed proxy C unreachable: {out_c_allowed}"
    assert "PROXY_PONG" in out_c_allowed

    # 2. Negative case: Target C unlisted port 9999 blocked
    code_c_blocked, out_c_blocked = _run_python_probe(target_a, ip_c, 9999, timeout=1.0)
    assert code_c_blocked != 0, (
        f"Unlisted port on proxy C was not blocked! Out: {out_c_blocked}"
    )

    # 3. Negative case: Same-bridge unauthorized peer B blocked
    code_b_blocked, out_b_blocked = _run_python_probe(target_a, ip_b, 8888, timeout=1.0)
    assert code_b_blocked != 0, (
        f"Unauthorized peer B was not blocked! Out: {out_b_blocked}"
    )

    # 4. Negative case: Target D on secondary bridge blocked
    code_d_blocked, out_d_blocked = _run_python_probe(target_a, ip_d, 8888, timeout=1.0)
    assert code_d_blocked != 0, (
        f"Target D on secondary bridge was reachable! Out: {out_d_blocked}"
    )

    # 5. Non-public / RFC1918 / CGNAT / Benchmark ranges blocked
    code_cgnat, _ = _run_python_probe(target_a, "100.64.1.1", 80, timeout=0.8)
    assert code_cgnat != 0, "CGNAT range was not blocked!"

    code_bench, _ = _run_python_probe(target_a, "198.18.1.1", 80, timeout=0.8)
    assert code_bench != 0, "Benchmark range was not blocked!"

    # 6. Public IPv4 egress preserved.  Same-condition baseline first
    # (t024 AC-011/A33): if this host itself cannot reach the target, the
    # environment -- not the namespace policy -- is what blocks egress,
    # and the case fails as an environment failure instead of a policy
    # verdict.  The negative cases above do not depend on Internet access
    # and have already run.
    import socket as _socket

    try:
        with _socket.create_connection(("1.1.1.1", 80), timeout=3.0):
            pass
    except OSError as exc:
        pytest.fail(
            f"environment has no public egress to 1.1.1.1:80 ({exc}); "
            "the positive egress control cannot be evaluated"
        )
    code_pub, out_pub = _run_python_probe(
        target_a, "1.1.1.1", 80, send_payload=b"HEAD / HTTP/1.0\r\n\r\n", timeout=3.0
    )
    assert code_pub == 0, f"Public IPv4 egress was blocked: {out_pub}"

    # 7. IPv6 ULA fail-closed verification
    v6_b = target_b.attrs["NetworkSettings"]["Networks"][primary_net.name].get(
        "GlobalIPv6Address"
    )
    v6_c = target_c.attrs["NetworkSettings"]["Networks"][primary_net.name].get(
        "GlobalIPv6Address"
    )
    assert v6_b and v6_c, "IPv6 ULA addresses must be present for fail-closed probe"
    code_v6_c, out_v6_c = _run_python_probe(
        target_a, v6_c, 8888, timeout=1.0, family=6
    )
    assert code_v6_c != 0, f"IPv6 ULA on peer C not blocked: {out_v6_c}"
    code_v6_b, out_v6_b = _run_python_probe(
        target_a, v6_b, 8888, timeout=1.0, family=6
    )
    assert code_v6_b != 0, f"IPv6 ULA on peer B not blocked: {out_v6_b}"

    # 8. Verify other namespace (Target B) was NOT modified
    code_b_to_c, out_b_to_c = _run_python_probe(target_b, ip_c, 9999, timeout=1.5)
    assert code_b_to_c == 0 and "OTHER_PONG" in out_b_to_c, (
        f"Target B namespace was modified by the Agent! Out: {out_b_to_c}"
    )

    # 9. The rules live in the target netns, not in the Agent process:
    # removing the Agent changes nothing about enforcement.
    agent_container = docker_client.containers.get(f"{prefix}-policy-agent")
    agent_container.remove(force=True)
    code_after, out_after = _run_python_probe(target_a, ip_c, 8888)
    assert code_after == 0 and "PROXY_PONG" in out_after, out_after
    code_blocked_after, _ = _run_python_probe(target_a, ip_c, 9999, timeout=1.0)
    assert code_blocked_after != 0


def test_wait_for_server_ready_polls_until_log_marker() -> None:
    class FakeContainer:
        name = "fake-ready-container"

        def __init__(self) -> None:
            self.calls = 0

        def logs(self) -> bytes:
            self.calls += 1
            return b"" if self.calls == 1 else b"READY\n"

    container = FakeContainer()
    _wait_for_server_ready(container)  # type: ignore[arg-type]
    assert container.calls == 2


def test_wait_for_server_ready_times_out(monkeypatch) -> None:
    class SilentContainer:
        name = "silent-container"

        def logs(self) -> bytes:
            return b""

    clock = iter([0.0, 11.0])
    monkeypatch.setattr(time, "monotonic", lambda: next(clock))
    with pytest.raises(TimeoutError, match="did not become READY"):
        _wait_for_server_ready(SilentContainer())  # type: ignore[arg-type]


def _run_udp_probe(
    container: docker.models.containers.Container,
    host: str,
    port: int,
    payload: bytes = b"STUN_PROBE",
) -> tuple[int, str]:
    """Attempt a single UDP send inside the target container."""
    py_code = (
        "import socket, sys\n"
        "host, port, data = sys.argv[1], int(sys.argv[2]), sys.argv[3].encode('utf-8')\n"
        "try:\n"
        "    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)\n"
        "    s.settimeout(0.5)\n"
        "    s.sendto(data, (host, port))\n"
        "    s.close()\n"
        "    sys.stdout.write('SENT')\n"
        "    sys.exit(0)\n"
        "except Exception as e:\n"
        "    sys.stderr.write(f'ERR:{type(e).__name__}:{e}')\n"
        "    sys.exit(1)\n"
    )
    res = container.exec_run(
        ["python3", "-c", py_code, host, str(port), payload.decode("utf-8")],
        user="1000:1000",
    )
    return res.exit_code, res.output.decode("utf-8", errors="replace")


def test_kernel_proxy_enforced_blocks_public_egress_and_non_proxy_udp(
    docker_client: docker.DockerClient,
    policy_helper_image: str,
    policy_client_image: str,
    runtime_target_image: str,
    resource_tracker: Any,
    tmp_path: Path,
) -> None:
    """p102/d047 E2E: when proxy_enforced=True (proxied Browser), dual-stack
    filter rules end in OUTPUT -j DROP instead of OUTPUT -j ACCEPT. Only the
    resolved proxy TCP endpoint is reachable; direct public IPv4 egress
    (1.1.1.1:80), unauthorized IPv6 ULA peers, external DNS (8.8.8.8:53/udp),
    and WebRTC-like STUN UDP (port 3478) are all blocked at the kernel layer.

    t094: the policy is derived from the Browser-side egress plan helpers,
    with no probe helper container or dedicated bridge network involved.
    """
    from cbrowser.shared.egress_plan import derive_supervisor_egress_plan

    prefix = f"t102-strict-{uuid.uuid4().hex[:8]}"

    server_script = (
        "import socket, threading, sys\n"
        "def serve_tcp(port, msg):\n"
        "    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)\n"
        "    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)\n"
        "    s.bind(('0.0.0.0', port))\n"
        "    s.listen(5)\n"
        "    while True:\n"
        "        conn, _ = s.accept()\n"
        "        _ = conn.recv(1024)\n"
        "        conn.sendall(msg.encode('utf-8'))\n"
        "        conn.close()\n"
        "def serve_udp(port):\n"
        "    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)\n"
        "    s.bind(('0.0.0.0', port))\n"
        "    while True:\n"
        "        data, addr = s.recvfrom(2048)\n"
        "        sys.stdout.write(f'UDP_RECV:{port}:{len(data)}\\n')\n"
        "        sys.stdout.flush()\n"
        "threading.Thread(target=serve_tcp, args=(8888, 'PROXY_PONG'), daemon=True).start()\n"
        "threading.Thread(target=serve_tcp, args=(9999, 'OTHER_PONG'), daemon=True).start()\n"
        "threading.Thread(target=serve_udp, args=(3478,), daemon=True).start()\n"
        "sys.stdout.write('READY\\n')\n"
        "sys.stdout.flush()\n"
        "import time\n"
        "while True: time.sleep(1)\n"
    )
    idle_script = "import time; [time.sleep(1) for _ in iter(int, 1)]"

    primary_net = resource_tracker.register_network(
        docker_client.networks.create(
            name=f"{prefix}-net",
            driver="bridge",
            enable_ipv6=True,
            ipam=docker.types.IPAMConfig(
                pool_configs=[
                    docker.types.IPAMPool(
                        subnet=f"fdcb:{uuid.uuid4().hex[:4]}:{uuid.uuid4().hex[:4]}::/64"
                    ),
                ]
            ),
            check_duplicate=True,
        )
    )

    def _spawn(name_suffix: str, script: str) -> docker.models.containers.Container:
        c = resource_tracker.register_container(
            docker_client.containers.create(
                image=runtime_target_image,
                name=f"{prefix}-{name_suffix}",
                entrypoint=["python3", "-u", "-c", script],
                command=[],
                network=primary_net.name,
                user="1000:1000",
                read_only=True,
                cap_drop=["ALL"],
                tmpfs={"/tmp": "rw,noexec,nosuid,size=16m"},
                detach=True,
            )
        )
        c.start()
        return c

    target_a = _spawn("target-a", idle_script)
    peer_b = _spawn("peer-b", server_script)
    proxy_c = _spawn("proxy-c", server_script)

    _wait_for_server_ready(peer_b)
    _wait_for_server_ready(proxy_c)
    peer_b.reload()
    proxy_c.reload()

    ip_b = peer_b.attrs["NetworkSettings"]["Networks"][primary_net.name]["IPAddress"]
    ip_c = proxy_c.attrs["NetworkSettings"]["Networks"][primary_net.name]["IPAddress"]
    v6_b = peer_b.attrs["NetworkSettings"]["Networks"][primary_net.name].get("GlobalIPv6Address")
    v6_c = proxy_c.attrs["NetworkSettings"]["Networks"][primary_net.name].get("GlobalIPv6Address")
    assert v6_b and v6_c

    import socket as _socket

    try:
        with _socket.create_connection(("1.1.1.1", 80), timeout=3.0):
            pass
    except OSError as exc:
        pytest.fail(f"host cannot reach 1.1.1.1:80 baseline ({exc})")

    # Derive strict proxy policy from the Browser-side unified plan helper.
    # Building the plan must produce zero Docker resource events: no helper
    # container and no dedicated probe network (the t094 in-process probe
    # replaced the sandbox path entirely).
    before = resource_tracker.counts()
    creds_path = tmp_path / "proxy_credentials.json"
    creds_path.write_text(
        json.dumps(
            {
                "scheme": "http",
                "host": ip_c,
                "port": 8888,
                "username": "user",
                "password": "secret",
                "credential_revision": 1,
            }
        ),
        encoding="utf-8",
    )
    plan = derive_supervisor_egress_plan(has_proxy=True, creds_path=creds_path)
    spec = NetworkPolicySpec.model_validate(
        plan.to_network_policy_spec(allowed_tcp=[(ip_c, 8888)])
    )
    assert resource_tracker.counts() == before
    assert spec.proxy_enforced is True

    agent_client = _start_policy_agent(
        docker_client,
        resource_tracker,
        policy_helper_image,
        prefix,
        target_a,
        tmp_path,
        driver_image=policy_client_image,
    )
    agent_client.install(spec, 1)
    assert agent_client.inspect(spec, 1) is True

    # 1. Allowed proxy TCP works.
    code_ok, out_ok = _run_python_probe(target_a, ip_c, 8888)
    assert code_ok == 0 and "PROXY_PONG" in out_ok, out_ok

    # 2. Unlisted port on proxy host & unauthorized peer (IPv4 + IPv6) blocked.
    code_9999, _ = _run_python_probe(target_a, ip_c, 9999, timeout=0.8)
    assert code_9999 != 0
    code_b4, _ = _run_python_probe(target_a, ip_b, 8888, timeout=0.8)
    assert code_b4 != 0
    code_b6, _ = _run_python_probe(target_a, v6_b, 8888, timeout=0.8, family=6)
    assert code_b6 != 0
    code_c6, _ = _run_python_probe(target_a, v6_c, 8888, timeout=0.8, family=6)
    assert code_c6 != 0

    # 3. Direct public IPv4 egress blocked (the exact hole p102/d047 closed).
    code_pub, out_pub = _run_python_probe(
        target_a, "1.1.1.1", 80, send_payload=b"HEAD / HTTP/1.0\r\n\r\n", timeout=1.2
    )
    assert code_pub != 0, f"proxy_enforced failed to block direct public IPv4: {out_pub}"

    # 4. WebRTC STUN-like UDP & external DNS UDP rejected by netfilter OUTPUT DROP.
    code_udp_stun, out_udp_stun = _run_udp_probe(target_a, ip_b, 3478)
    assert code_udp_stun != 0, f"STUN UDP unexpectedly succeeded: {out_udp_stun}"
    code_udp_dns, out_udp_dns = _run_udp_probe(target_a, "8.8.8.8", 53)
    assert code_udp_dns != 0, f"External DNS UDP unexpectedly succeeded: {out_udp_dns}"
    assert "UDP_RECV" not in peer_b.logs().decode("utf-8", errors="replace")
