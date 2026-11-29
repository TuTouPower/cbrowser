"""Real Docker container graph topology for Gateway, API, Supervisor and Caddy."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import time
import uuid
from pathlib import Path
from typing import Any

import docker
from docker.types import Mount
import httpx
from cbrowser.shared.endpoints import DEFAULT_GATEWAY_PORT

from e2e_env import require_e2e_env, worker_resource_offsets
from e2e_volumes import (
    api_volume_mounts,
    init_prefix_volumes,
    is_real_docker_client,
    prepare_minimal_e2e_fonts_root,
    remove_prefix_volumes,
    supervisor_volume_mounts,
)
from cbrowser.network_config import DEFAULT_HTTPS_PORT, generate_caddyfile
from .selkies_assets import prepare_selkies_web_assets

logger = logging.getLogger("cbrowser.gateway_probe.topology")


def published_host_port(container: Any, container_port: str) -> int:
    """Read the host port the Docker daemon actually bound for a publish."""
    bindings = (
        container.attrs.get("NetworkSettings", {})
        .get("Ports", {})
        .get(container_port)
        or []
    )
    host_ports = [b["HostPort"] for b in bindings if b.get("HostPort")]
    if not host_ports:
        raise RuntimeError(
            f"Docker did not publish {container_port} for {container.name}"
        )
    return int(host_ports[0])


async def wait_until_ready(
    url: str,
    path: str,
    headers: dict[str, str] | None = None,
    timeout: float = 30.0,
    verify: bool = True,
) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    async with httpx.AsyncClient(
        base_url=url, verify=verify, trust_env=False
    ) as client:
        while asyncio.get_running_loop().time() < deadline:
            try:
                resp = await client.get(path, headers=headers)
                if resp.status_code == 200:
                    return
            except (httpx.TransportError, httpx.HTTPError):
                pass
            await asyncio.sleep(0.2)
    raise TimeoutError(f"Service at {url}{path} not ready within {timeout}s")


class GatewayTopologyHarness:
    """Manages the real Docker container topology for Gateway E2E tests."""

    def __init__(
        self,
        work_dir: Path,
        agent_heartbeat_timeout_sec: float = 30.0,
        stream_idle_grace_sec: float | None = None,
    ) -> None:
        self.work_dir = work_dir
        self.agent_heartbeat_timeout_sec = agent_heartbeat_timeout_sec
        self.stream_idle_grace_sec = stream_idle_grace_sec

        self.docker_client = docker.from_env()
        self.prefix = f"t006_relay_{uuid.uuid4().hex[:8]}"
        self.deployment_instance_id = worker_resource_offsets()[
            "CBROWSER_INSTANCE_ID"
        ]

        self.containers: list[docker.models.containers.Container] = []
        self.networks: list[docker.models.networks.Network] = []

        self.browser_image = self._get_image("CBROWSER_RUNTIME_TEST_IMAGE")
        self.stream_image = self._get_image("CBROWSER_STREAM_TEST_IMAGE")
        self.gateway_image = self._get_image("CBROWSER_GATEWAY_IMAGE")
        self.supervisor_image = self._get_image("CBROWSER_SUPERVISOR_TEST_IMAGE")
        self.api_image = self._get_image("CBROWSER_API_TEST_IMAGE")
        self.caddy_image = self._get_image("CBROWSER_CADDY_TEST_IMAGE")

        env = require_e2e_env(
            "CBROWSER_RUNTIME_ENGINE_CACHE",
            "CBROWSER_RUNTIME_GEOIP_CACHE",
            paths=("CBROWSER_RUNTIME_ENGINE_CACHE", "CBROWSER_RUNTIME_GEOIP_CACHE"),
        )
        self.engine_cache_src = Path(env["CBROWSER_RUNTIME_ENGINE_CACHE"])
        self.geoip_cache_src = Path(env["CBROWSER_RUNTIME_GEOIP_CACHE"])

        self.caddy_host_port: int = 0
        self.origin = ""

        self.data_dir = self.work_dir / "data"
        self.control_dir = self.data_dir / "control"
        self.static_dir = self.work_dir / "static"

        self.keys: dict[str, str] = {}
        self.key_files: dict[str, Path] = {}
        self.admin_password = secrets.token_urlsafe(32)

        self.edge_network: docker.models.networks.Network | None = None
        self.api_container: docker.models.containers.Container | None = None
        self.gateway_container: docker.models.containers.Container | None = None
        self.supervisor_container: docker.models.containers.Container | None = None
        self.caddy_container: docker.models.containers.Container | None = None

        self.api_ip: str = ""
        self.gateway_ip: str = ""
        self.supervisor_url: str = ""
        self.api_internal_url: str = ""

    def _get_image(self, var_name: str) -> str:
        val = require_e2e_env(var_name)[var_name]
        assert val.startswith("sha256:"), (
            f"Invalid immutable image ID in {var_name}: {val}"
        )
        return val

    def prepare_static(self) -> None:
        """Prepares the Caddy static root; subclasses may replace this."""
        prepare_selkies_web_assets(self.stream_image, self.static_dir)

    def api_environment_extra(self) -> dict[str, str]:
        """Extra environment variables for the API container."""
        return {}

    def supervisor_environment_extra(self) -> dict[str, str]:
        """Extra environment variables for the Supervisor container."""
        if self.stream_idle_grace_sec is None:
            return {}
        return {"CBROWSER_STREAM_IDLE_GRACE_SEC": str(self.stream_idle_grace_sec)}

    def _init_dirs_and_secrets(self) -> None:
        # Confine host secret storage under a 0o700 work tree (t024 AC-011/A33);
        # runtime storage, caches, and fonts live inside dedicated Docker named
        # volumes matching production compose.yaml.
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.work_dir.chmod(0o700)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.data_dir.chmod(0o700)
        self.control_dir.mkdir(parents=True, exist_ok=True)
        self.control_dir.chmod(0o700)

        for name in (
            "supervisor",
            "agent",
            "gateway",
            "gateway_api",
            # t064: the two edge-authorization hops (Caddy->API proof and
            # API->Gateway viewer grant key).
            "edge_proof",
            "viewer_grant",
        ):
            val = secrets.token_urlsafe(32)
            f = self.control_dir / f"{name}_key"
            f.write_text(val, encoding="utf-8")
            f.chmod(0o600)
            self.keys[name] = val
            self.key_files[name] = f

        pwd_file = self.control_dir / "admin_password"
        pwd_file.write_text(self.admin_password, encoding="utf-8")
        pwd_file.chmod(0o600)
        self.key_files["admin_password"] = pwd_file

    def _run_container(
        self, role: str, image_id: str, **kwargs
    ) -> docker.models.containers.Container:
        labels = kwargs.pop("labels", {})
        labels.update(
            {
                "com.cbrowser.prefix": self.prefix,
                "com.cbrowser.test": "t006-relay",
                "com.cbrowser.role": role,
                "com.cbrowser.instance-id": self.deployment_instance_id,
            }
        )
        # Gateway requires managed-by=supervisor for infra validation
        if role == "gateway":
            labels["com.cbrowser.managed-by"] = "supervisor"
        environment = {
            "HTTP_PROXY": "",
            "HTTPS_PROXY": "",
            "ALL_PROXY": "",
            "http_proxy": "",
            "https_proxy": "",
            "all_proxy": "",
            "NO_PROXY": "",
            "no_proxy": "",
            **(kwargs.pop("environment", {}) or {}),
        }
        container = self.docker_client.containers.run(
            image_id,
            name=f"{self.prefix}-{role}",
            detach=True,
            network=self.edge_network.name,
            labels=labels,
            environment=environment,
            **kwargs,
        )
        self.containers.append(container)
        return container

    def _start_gateway_container(self) -> None:
        self.gateway_container = self._run_container(
            "gateway",
            self.gateway_image,
            read_only=True,
            tmpfs={"/tmp": "rw,size=256m"},
            environment={
                "CBROWSER_GATEWAY_HOST": "0.0.0.0",
                "CBROWSER_GATEWAY_PORT": str(DEFAULT_GATEWAY_PORT),
                "CBROWSER_AGENT_KEY_FILE": "/run/secrets/agent_key",
                "CBROWSER_GATEWAY_TOKEN_FILE": "/run/secrets/gateway_key",
                "CBROWSER_GATEWAY_API_URL": f"http://{self.api_ip}:8000",
                "CBROWSER_GATEWAY_API_TOKEN_FILE": "/run/secrets/gateway_api_key",
                # t064: local verification key for API-minted viewer grants.
                "CBROWSER_VIEWER_GRANT_KEY_FILE": "/run/secrets/viewer_grant_key",
                # t054: the deploy port (dynamic Docker-assigned host port
                # here); the Gateway derives its Origin whitelist from it.
                "CBROWSER_HTTPS_PORT": str(self.caddy_host_port),
                "CBROWSER_AGENT_HEARTBEAT_TIMEOUT_SEC": str(
                    self.agent_heartbeat_timeout_sec
                ),
                "CBROWSER_UDP_MUX_MIN_PORT": os.environ.get(
                    "CBROWSER_E2E_UDP_BASE", "30000"
                ),
                "CBROWSER_UDP_MUX_MAX_PORT": str(
                    int(os.environ.get("CBROWSER_E2E_UDP_BASE", "30000")) + 991
                ),
            },
            volumes={
                str(self.control_dir): {"bind": "/run/secrets", "mode": "ro"},
            },
            ports={f"{DEFAULT_GATEWAY_PORT}/tcp": ("127.0.0.1", None)},
        )
        self.gateway_container.reload()
        self.gateway_ip = self.gateway_container.attrs["NetworkSettings"]["Networks"][
            self.edge_network.name
        ]["IPAddress"]

    def _start_supervisor_container(self) -> None:
        mounts = supervisor_volume_mounts(
            self.prefix,
            data_root="/data",
            socket_root="/run/cb/socks",
            policy_agent_root="/run/cb/policy-agents",
            fonts_root="/fonts",
            extra_mounts=[
                Mount(
                    target="/run/secrets",
                    source=str(self.control_dir),
                    type="bind",
                    read_only=True,
                )
            ],
        )

        self.supervisor_container = self._run_container(
            "supervisor",
            self.supervisor_image,
            read_only=True,
            cap_add=["FOWNER", "DAC_OVERRIDE"],
            tmpfs={"/tmp": "rw,size=256m"},
            environment={
                "CBROWSER_BROWSER_IMAGE": self.browser_image,
                "CBROWSER_STREAM_IMAGE": self.stream_image,
                "CBROWSER_NETWORK_POLICY_IMAGE": (
                    os.environ.get("CBROWSER_NETWORK_POLICY_IMAGE")
                    or self.supervisor_image
                ),
                # Lane isolation for concurrent t032 topology runs:
                # separate Supervisor UDP mux ranges and media subnets.
                "CBROWSER_UDP_MUX_MIN_PORT": os.environ.get(
                    "CBROWSER_E2E_UDP_BASE", "30000"
                ),
                "CBROWSER_UDP_MUX_MAX_PORT": str(
                    int(os.environ.get("CBROWSER_E2E_UDP_BASE", "30000")) + 991
                ),
                "CBROWSER_MEDIA_SUBNET_POOL": os.environ.get(
                    "CBROWSER_E2E_MEDIA_POOL", "10.251.0.0/16"
                ),
                "CBROWSER_DATA_ROOT": "/data",
                "CBROWSER_SOCKET_ROOT": "/run/cb/socks",
                "CBROWSER_POLICY_AGENT_ROOT": "/run/cb/policy-agents",
                "CBROWSER_ENGINE_CACHE": "/data/engine-cache",
                "CBROWSER_GEOIP_CACHE": "/data/engine-cache/geoip",
                "CBROWSER_FONTS_DIR": "/fonts",
                "CBROWSER_MANAGE_OWNERSHIP": "1",
                **self.supervisor_environment_extra(),
            },
            mounts=mounts,
            ports={"8005/tcp": ("127.0.0.1", None)},
            command=[
                "--api-url",
                f"http://{self.api_ip}:8000",
                "--gateway-control-url",
                f"http://{self.gateway_ip}:{DEFAULT_GATEWAY_PORT}",
                "--gateway-port",
                str(DEFAULT_GATEWAY_PORT),
                # Production passes the stable container name; the Supervis-
                # or resolves the live Gateway by labels on every scan, so
                # a Gateway rebuilt at deployment time is followed without
                # a restarted Supervisor pointing at a dead ID (t049).
                "--gateway-container-id",
                f"{self.prefix}-gateway",
                "--prefix",
                self.prefix,
                "--deployment-instance-id",
                self.deployment_instance_id,
                "--data-root",
                "/data",
                "--engine-cache",
                "/data/engine-cache",
                "--geoip-cache",
                "/data/engine-cache/geoip",
                "--token-file",
                "/run/secrets/supervisor_key",
                "--agent-key-file",
                "/run/secrets/agent_key",
                "--gateway-token-file",
                "/run/secrets/gateway_key",
                "--host",
                "0.0.0.0",
                "--port",
                "8005",
            ],
        )

        self.supervisor_container.reload()
        sup_ports = self.supervisor_container.attrs["NetworkSettings"]["Ports"]
        if "8005/tcp" not in sup_ports or not sup_ports["8005/tcp"]:
            st = self.supervisor_container.status
            raise RuntimeError(f"Supervisor container did not expose 8005/tcp ({st})")
        sup_port = sup_ports["8005/tcp"][0]["HostPort"]
        self.supervisor_url = f"http://127.0.0.1:{sup_port}"

    def _remove_container(
        self, container: docker.models.containers.Container | None
    ) -> None:
        if container is None:
            return
        container_id = container.id
        try:
            container.remove(force=True)
        except docker.errors.NotFound:
            pass
        self.containers = [c for c in self.containers if c.id != container_id]

    async def rebuild_gateway(self, timeout_sec: float = 60.0) -> None:
        """Force-recreate the Gateway while profiles keep running (t049).

        The old container is removed and a new one is started on the same
        edge network under the same name, mirroring the deployment upgrade
        that recreates the Gateway container.
        """
        self._remove_container(self.gateway_container)
        self.gateway_container = None
        self._start_gateway_container()
        host_port = published_host_port(
            self.gateway_container, f"{DEFAULT_GATEWAY_PORT}/tcp"
        )
        await wait_until_ready(
            f"http://127.0.0.1:{host_port}",
            "/gateway/v1/health",
            timeout=timeout_sec,
        )

    async def rebuild_supervisor(self, timeout_sec: float = 60.0) -> None:
        """Force-recreate the Supervisor while profiles keep running (t049)."""
        self._remove_container(self.supervisor_container)
        self.supervisor_container = None
        self._start_supervisor_container()
        await wait_until_ready(
            self.supervisor_url,
            "/supervisor/v1/health",
            headers={"Authorization": f"Bearer {self.keys['supervisor']}"},
            timeout=timeout_sec,
        )

    async def rebuild_gateway_and_supervisor(
        self, timeout_sec: float = 60.0
    ) -> None:
        """Recreate both infrastructure containers together (t049 AC-007).

        Mirrors a deployment upgrade (``docker compose up -d`` recreating
        Gateway and Supervisor): the old Supervisor is gone before the new
        Gateway starts, so no in-memory session can help, and the fresh
        Gateway is not attached to any Profile media network yet.
        """
        self._remove_container(self.supervisor_container)
        self.supervisor_container = None
        self._remove_container(self.gateway_container)
        self.gateway_container = None
        self._start_gateway_container()
        host_port = published_host_port(
            self.gateway_container, f"{DEFAULT_GATEWAY_PORT}/tcp"
        )
        await wait_until_ready(
            f"http://127.0.0.1:{host_port}",
            "/gateway/v1/health",
            timeout=timeout_sec,
        )
        self._start_supervisor_container()
        await wait_until_ready(
            self.supervisor_url,
            "/supervisor/v1/health",
            headers={"Authorization": f"Bearer {self.keys['supervisor']}"},
            timeout=timeout_sec,
        )

    async def start(self) -> None:
        try:
            await self._do_start()
        except BaseException as start_exc:
            logger.error(
                "GatewayTopologyHarness.start failed: %s; cleaning up topology",
                type(start_exc).__name__,
            )
            try:
                await self.cleanup()
            except BaseException as cleanup_exc:
                logger.error(
                    "GatewayTopologyHarness.cleanup also failed during start: %s",
                    type(cleanup_exc).__name__,
                )
                raise cleanup_exc from start_exc
            raise

    async def _do_start(self) -> None:
        self._init_dirs_and_secrets()
        self.prepare_static()
        fonts_root: Path | None = None
        if is_real_docker_client(self.docker_client):
            fonts_root, _ = prepare_minimal_e2e_fonts_root(
                self.work_dir / "fonts_src",
                browser_image=self.browser_image,
                docker_client=self.docker_client,
            )
        init_prefix_volumes(
            self.docker_client,
            self.prefix,
            self.supervisor_image,
            engine_cache_src=self.engine_cache_src,
            geoip_cache_src=self.geoip_cache_src,
            fonts_root_src=fonts_root,
            extra_labels={"com.cbrowser.instance-id": self.deployment_instance_id},
        )

        self.edge_network = self.docker_client.networks.create(
            f"{self.prefix}-edge",
            labels={
                "com.cbrowser.prefix": self.prefix,
                "com.cbrowser.instance-id": self.deployment_instance_id,
            },
        )
        self.networks.append(self.edge_network)

        caddyfile_path = self.work_dir / "Caddyfile"
        caddyfile_content = generate_caddyfile(
            DEFAULT_HTTPS_PORT,
            api_upstream=f"http://{self.prefix}-api:8000",
            gateway_upstream=(
                f"http://{self.prefix}-gateway:{DEFAULT_GATEWAY_PORT}"
            ),
            frontend_dir="/var/www/html",
        )
        caddyfile_path.write_text(caddyfile_content, encoding="utf-8")

        self.caddy_container = self._run_container(
            "caddy",
            self.caddy_image,
            read_only=True,
            # t064: the rendered Caddyfile references the edge proof only
            # as an {env.*} placeholder; the value arrives here.
            environment={
                "CBROWSER_EDGE_PROOF_SECRET": self.keys["edge_proof"],
            },
            tmpfs={
                "/tmp": "rw,size=64m",
                "/config": "rw,size=32m",
                "/data": "rw,size=64m",
            },
            volumes={
                str(caddyfile_path): {"bind": "/etc/caddy/Caddyfile", "mode": "ro"},
                str(self.static_dir): {"bind": "/var/www/html", "mode": "ro"},
            },
            ports={"443/tcp": ("127.0.0.1", None)},
            command=[
                "caddy",
                "run",
                "--config",
                "/etc/caddy/Caddyfile",
                "--adapter",
                "caddyfile",
            ],
        )
        self.caddy_container.reload()
        self.caddy_host_port = published_host_port(
            self.caddy_container, "443/tcp"
        )
        self.origin = f"https://127.0.0.1:{self.caddy_host_port}"
        # 1. API container
        self.api_container = self._run_container(
            "api",
            self.api_image,
            read_only=True,
            tmpfs={"/tmp": "rw,size=256m"},
            environment={
                "CBROWSER_DB_PATH": "/data/db/cbrowser.db",
                "CBROWSER_DATA_ROOT": "/data",
                "CBROWSER_FONTS_DIR": "/fonts",
                # The automation tunnel is gated on the API coordinator
                # being enabled (t031); the production stack sets both,
                # so the harness must too or every CDP handshake closes
                # with 1011 before auth is even evaluated.
                "CBROWSER_SUPERVISOR_URL": f"http://{self.prefix}-supervisor:8005",
                "CBROWSER_REQUIRE_SUPERVISOR": "1",
                "CBROWSER_SUPERVISOR_TOKEN_FILE": "/run/secrets/supervisor_key",
                "CBROWSER_GATEWAY_API_TOKEN_FILE": "/run/secrets/gateway_api_key",
                "CBROWSER_ADMIN_PASSWORD_FILE": "/run/secrets/admin_password",
                "CBROWSER_HTTPS_PORT": str(self.caddy_host_port),
                # t064: edge proof verification + viewer grant minting.
                "CBROWSER_EDGE_PROOF_FILE": "/run/secrets/edge_proof_key",
                "CBROWSER_VIEWER_GRANT_KEY_FILE": "/run/secrets/viewer_grant_key",
                **self.api_environment_extra(),
            },
            mounts=api_volume_mounts(
                self.prefix,
                extra_mounts=[
                    Mount(
                        target="/run/secrets",
                        source=str(self.control_dir),
                        type="bind",
                        read_only=True,
                    )
                ],
            ),
            ports={"8000/tcp": ("127.0.0.1", None)},
        )

        self.api_container.reload()
        self.api_ip = self.api_container.attrs["NetworkSettings"]["Networks"][
            self.edge_network.name
        ]["IPAddress"]
        api_ports = self.api_container.attrs["NetworkSettings"]["Ports"]
        if "8000/tcp" not in api_ports or not api_ports["8000/tcp"]:
            st = self.api_container.status
            raise RuntimeError(f"API container did not expose 8000/tcp ({st})")
        api_port = api_ports["8000/tcp"][0]["HostPort"]
        self.api_internal_url = f"http://127.0.0.1:{api_port}"

        # Wait for the Control API to listen BEFORE starting Supervisor so
        # Supervisor's initial StateSnapshot does not hit ConnectError and
        # enter 2s backoff while tests issue profile starts.
        await wait_until_ready(self.api_internal_url, "/api/v1/health")

        # 3. Gateway container
        self._start_gateway_container()

        # 4. Supervisor container
        self._start_supervisor_container()

        await wait_until_ready(
            self.supervisor_url,
            "/supervisor/v1/health",
            headers={"Authorization": f"Bearer {self.keys['supervisor']}"},
        )
        await wait_until_ready(self.origin, "/api/v1/health", verify=False)
        if is_real_docker_client(self.docker_client):
            await self._wait_until_fonts_ready()

    async def _wait_until_fonts_ready(self, timeout: float = 30.0) -> None:
        """Wait until API startup finishes adopting the seeded font sets."""
        deadline = asyncio.get_running_loop().time() + timeout
        headers = await self.login_api()
        async with httpx.AsyncClient(
            base_url=self.origin, headers=headers, verify=False, trust_env=False
        ) as client:
            while asyncio.get_running_loop().time() < deadline:
                resp = await client.get("/api/v1/font-sets")
                if resp.status_code == 200:
                    defaults = resp.json().get("default_font_set_id") or {}
                    if defaults.get("windows"):
                        return
                await asyncio.sleep(0.15)
        raise TimeoutError(
            f"API font catalog did not adopt default windows font set within {timeout}s"
        )

    def run_supervisor_json(self, script: str, *args: str) -> Any:
        """Execute a short inspection script inside ``supervisor_container``."""
        if self.supervisor_container is None:
            raise RuntimeError("Supervisor container is not running")
        result = self.supervisor_container.exec_run(
            ["python3", "-c", script, *args],
            demux=True,
        )
        stdout_b, stderr_b = result.output if isinstance(result.output, tuple) else (result.output, b"")
        stdout = (stdout_b or b"").decode("utf-8", errors="replace")
        stderr = (stderr_b or b"").decode("utf-8", errors="replace")
        if result.exit_code != 0:
            raise RuntimeError(
                f"Supervisor inspection command exited {result.exit_code}: {stderr or stdout}"
            )
        return json.loads(stdout)

    async def login_api(
        self, client: httpx.AsyncClient | None = None
    ) -> dict[str, str]:
        """Performs login through HTTPS Caddy entrypoint and returns auth headers."""
        should_close = False
        if client is None:
            client = httpx.AsyncClient(
                base_url=self.origin, verify=False, trust_env=False
            )
            should_close = True
        try:
            resp = await client.post(
                "/api/v1/auth/login",
                json={"password": self.admin_password},
                headers={"Origin": self.origin},
            )
            resp.raise_for_status()
            data = resp.json()
            csrf_token = data["csrf_token"]
            session_cookie = resp.cookies.get("cbrowser_session")
            if not session_cookie:
                for val in resp.headers.get_list("set-cookie"):
                    if "cbrowser_session=" in val:
                        part = val.split("cbrowser_session=", 1)[1]
                        session_cookie = part.split(";", 1)[0]
                        break
            return {
                "Cookie": f"cbrowser_session={session_cookie}",
                "X-CSRF-Token": csrf_token,
                "Origin": self.origin,
            }
        finally:
            if should_close:
                await client.aclose()

    async def create_and_start_profile(
        self,
        name: str = "e2e_profile",
        *,
        demand_stream: bool = True,
    ) -> dict[str, Any]:
        """Creates profile, sets desired state, starts via Supervisor.

        When ``demand_stream`` is True (default for media/viewer E2E probes)
        and Supervisor starts in t113 pure-browser mode, issues a viewer
        consumer-demand signal and waits for Gateway visibility before returning.
        """
        self.gateway_container.reload()
        if self.gateway_container.status != "running":
            try:
                gw_logs = self.gateway_container.logs().decode(
                    "utf-8", errors="replace"
                )
            except Exception as exc:
                gw_logs = f"<unavailable: {type(exc).__name__}: {exc}>"
            gw_state = self.gateway_container.attrs.get("State", {})
            raise AssertionError(
                "Gateway container is not running: "
                f"status={self.gateway_container.status} state={gw_state}\n"
                f"Gateway logs:\n{gw_logs}"
            )
        auth_headers = await self.login_api()
        async with httpx.AsyncClient(
            base_url=self.origin,
            headers=auth_headers,
            verify=False,
            trust_env=False,
        ) as api_http:
            # Local media/session probes do not measure public IP lookup. Keep
            # external GeoIP latency outside the unchanged readiness budget.
            resp = await api_http.post(
                "/api/v1/profiles", json={"name": name, "geoip": False}
            )
            assert resp.status_code == 201, f"Failed to create profile: {resp.text}"
            profile_id = resp.json()["id"]
            profile_number = resp.json()["display_number"]

            resp = await api_http.patch(
                f"/api/v1/profiles/{profile_id}/runtime/desired-state",
                json={"desired_state": "running"},
            )
            assert resp.status_code == 202, f"Failed to set desired state: {resp.text}"

        sup_headers = {"Authorization": f"Bearer {self.keys['supervisor']}"}
        gw_headers = {"Authorization": f"Bearer {self.keys['gateway']}"}
        gw_api_headers = {"Authorization": f"Bearer {self.keys['gateway_api']}"}
        gw_ports = self.gateway_container.attrs["NetworkSettings"]["Ports"]
        gw_port = gw_ports[f"{DEFAULT_GATEWAY_PORT}/tcp"][0]["HostPort"]
        gateway_internal_url = f"http://127.0.0.1:{gw_port}"

        deadline = asyncio.get_running_loop().time() + 90.0
        runtime_instance_id = None
        browser_cname = None
        stream_cname = None
        udp_mux_port = None
        demand_sent = False

        async with (
            httpx.AsyncClient(
                base_url=gateway_internal_url,
                headers=gw_headers,
                trust_env=False,
            ) as gw_http,
            httpx.AsyncClient(
                base_url=self.api_internal_url,
                headers=gw_api_headers,
                trust_env=False,
            ) as api_http,
            httpx.AsyncClient(
                base_url=self.supervisor_url,
                headers=sup_headers,
                timeout=30.0,
                trust_env=False,
            ) as sup_http,
        ):
            while asyncio.get_running_loop().time() < deadline:
                try:
                    st_resp = await sup_http.get(
                        f"/supervisor/v1/profiles/{profile_id}/status"
                    )
                    rt_resp = await api_http.get(
                        f"/api/v1/internal/gateway/profiles/{profile_id}/runtime"
                    )
                    rt_json = rt_resp.json() if rt_resp.status_code == 200 else {}
                    rt_ok = rt_json.get("observed_state") in ("running", "ready")
                    st_json = st_resp.json() if st_resp.status_code == 200 else {}
                    if (
                        st_resp.status_code == 200
                        and st_json.get("observed_state") == "running"
                        and st_json.get("browser_container_id")
                        and st_json.get("runtime_instance_id")
                        and rt_ok
                    ):
                        runtime_instance_id = st_json["runtime_instance_id"]
                        udp_mux_port = st_json.get("udp_mux_port")
                        if not browser_cname:
                            b_cid = st_json["browser_container_id"]
                            browser_cname = await asyncio.to_thread(
                                lambda c=b_cid: self.docker_client.containers.get(c).name
                            )
                        if not demand_stream:
                            break
                        if not demand_sent and not st_json.get("stream_container_id"):
                            demand_resp = await sup_http.post(
                                f"/supervisor/v1/profiles/{profile_id}/consumer-demand",
                                json={"viewer_handshake": True, "active": True},
                            )
                            assert demand_resp.status_code == 200, (
                                f"On-demand stream request failed: {demand_resp.status_code} {demand_resp.text}"
                            )
                            demand_sent = True
                            continue
                        stream_cid = st_json.get("stream_container_id")
                        if stream_cid:
                            vis_resp = await gw_http.get(
                                f"/gateway/v1/internal/profiles/{profile_id}/visibility",
                                params={"runtime_instance_id": runtime_instance_id},
                            )
                            if vis_resp.status_code == 200:
                                stream_cname = await asyncio.to_thread(
                                    lambda c=stream_cid: self.docker_client.containers.get(c).name
                                )
                                break
                except (httpx.TransportError, docker.errors.NotFound):
                    pass
                await asyncio.sleep(0.3)
            else:
                sup_logs = self.supervisor_container.logs().decode("utf-8", errors="replace")
                raise TimeoutError(
                    (
                        "Stream Agent did not register in 90s"
                        if demand_stream
                        else "Pure-browser runtime did not reach running in 90s"
                    )
                    + f"\nSupervisor logs:\n{sup_logs[-4000:]}"
                )

        return {
            "profile_id": profile_id,
            "runtime_instance_id": runtime_instance_id,
            "browser_container": browser_cname,
            "stream_container": stream_cname,
            "udp_mux_port": udp_mux_port,
        }

    async def cleanup(self) -> None:
        """Tears down all Docker resources strictly labeled with self.prefix."""
        cleanup_prefixed_resources(self.docker_client, self.prefix)


def _record_e2e_deletion(
    name: str, labels: dict[str, Any], action: str, cleanup_prefix: str
) -> None:
    """Append a structured deletion record so a container that vanishes
    mid-test can be attributed to a specific cleanup caller and xdist worker
    in the next gate run (t045 container-disappearance diagnosis)."""
    log_path = os.environ.get("CBROWSER_E2E_DELETION_LOG")
    if not log_path:
        return
    import inspect
    import json
    from datetime import datetime, timezone

    caller = "unknown"
    try:
        for frame in inspect.stack()[1:]:
            if "topology.py" not in frame.filename:
                caller = f"{Path(frame.filename).name}:{frame.function}"
                break
    except Exception:
        pass
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "action": action,
        "container": name,
        "label_prefix": (labels or {}).get("com.cbrowser.prefix"),
        "cleanup_prefix": cleanup_prefix,
        "caller": caller,
        "worker": os.environ.get("PYTEST_XDIST_WORKER", "controller"),
    }
    try:
        with open(log_path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


def cleanup_prefixed_resources(docker_client: Any, prefix: str) -> None:
    """Core cleanup helper: removes resources strictly labeled with prefix."""
    errors: list[str] = []

    # 1. Containers: verify com.cbrowser.prefix label, remove owned
    # containers. Stop infrastructure first so the Supervisor cannot
    # create a replacement Stream while the Profile containers are being
    # torn down, then re-list to catch anything created in the race.
    role_priority = {"api": 0, "supervisor": 1, "gateway": 2, "caddy": 3}
    removed_ids: set[str] = set()
    for attempt in range(3):
        try:
            owned_containers = docker_client.containers.list(
                all=True,
                filters={"label": f"com.cbrowser.prefix={prefix}"},
            )
        except Exception as exc:  # noqa: BLE001
            owned_containers = []
            errors.append(f"containers_list: {type(exc).__name__}")
            break

        def _labels(container):
            labels = getattr(container, "labels", None)
            if labels is None and hasattr(container, "attrs"):
                labels = container.attrs.get("Config", {}).get("Labels", {}) or {}
            return labels or {}

        owned_containers = [
            c for c in owned_containers
            if _labels(c).get("com.cbrowser.prefix") == prefix
            and str(getattr(c, "id", "")) not in removed_ids
        ]
        owned_containers.sort(
            key=lambda c: role_priority.get(_labels(c).get("com.cbrowser.role"), 10)
        )
        if not owned_containers:
            break
        for c in owned_containers:
            c_name = getattr(c, "name", "unnamed")
            _record_e2e_deletion(c_name, _labels(c), "container_remove", prefix)
            try:
                c.stop(timeout=1)
            except docker.errors.NotFound:
                pass
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Container stop error for %s: %s", c_name, type(exc).__name__
                )
            try:
                c.remove(force=True, v=True)
                removed_ids.add(str(getattr(c, "id", c_name)))
            except docker.errors.NotFound:
                removed_ids.add(str(getattr(c, "id", c_name)))
            except Exception as exc:  # noqa: BLE001
                logger.error(
                    "Container remove error for %s: %s", c_name, type(exc).__name__
                )
                errors.append(f"container_remove({c_name}): {type(exc).__name__}")

    # 2. Networks: verify com.cbrowser.prefix label, delete empty owned networks
    try:
        owned_networks = docker_client.networks.list(
            filters={"label": f"com.cbrowser.prefix={prefix}"},
        )
    except Exception as exc:  # noqa: BLE001
        owned_networks = []
        errors.append(f"networks_list: {type(exc).__name__}")

    for n in owned_networks:
        n_lbls = getattr(n, "attrs", {}).get("Labels") or {}
        if n_lbls.get("com.cbrowser.prefix") != prefix:
            continue

        n_name = getattr(n, "name", "unnamed")
        try:
            if hasattr(n, "reload"):
                n.reload()
        except docker.errors.NotFound:
            continue
        except Exception as exc:  # noqa: BLE001
            errors.append(f"network_reload({n_name}): {type(exc).__name__}")
            continue

        containers_attached = getattr(n, "attrs", {}).get("Containers") or {}
        network_gone = False
        for _ in range(20):
            if not containers_attached:
                break
            time.sleep(0.25)
            try:
                n.reload()
            except docker.errors.NotFound:
                # Another teardown step already removed this network: it is
                # clean by definition, not an error.
                network_gone = True
                break
            containers_attached = getattr(n, "attrs", {}).get("Containers") or {}
        if network_gone:
            continue
        if containers_attached:
            errors.append(f"network_not_empty({n_name})")
            continue

        try:
            n.remove()
        except docker.errors.NotFound:
            pass
        except Exception as exc:  # noqa: BLE001
            err_t = type(exc).__name__
            logger.error("Network remove error for %s: %s", n_name, err_t)
            errors.append(f"network_remove({n_name}): {err_t}")

    # 3. Volumes: remove owned <prefix>-{db,data,runtime,fonts} volumes
    errors.extend(remove_prefix_volumes(docker_client, prefix))

    if errors:
        raise RuntimeError(f"Cleanup encountered failures: {', '.join(errors)}")
