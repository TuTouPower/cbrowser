"""Docker Adapter for cbrowser Runtime Supervisor."""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import logging
import os
import re
import shutil
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import docker
import requests
from cbrowser.domain.proxy_endpoint import HOST_GATEWAY_HOSTNAME
from cbrowser.engine_artifacts import (
    EngineArtifactError,
    enforce_pinned_engine_env,
    get_approved_artifact,
)
from cbrowser.shared.endpoints import DEFAULT_GATEWAY_PORT, GatewayEndpoint
from cbrowser.redact import docker_error_detail, redact
from cbrowser.runtime_agent.socket_root import (
    AGENT_SOCKET_PATH_ENV,
    agent_socket_path,
)
from cbrowser.supervisor.address_pool import (
    MediaNetworkPlan,
    MediaPoolExhaustedError,
    MediaSubnetAllocator,
    host_route_networks,
    media_network_labels,
    plan_from_labels,
)
from cbrowser.supervisor.container_spec import (
    browser_command,
    browser_labels,
    cache_init_environment,
    cache_init_labels,
    container_runtime_instance_id,
    gated_entrypoint,
    policy_agent_environment,
    policy_agent_labels,
    stream_environment,
    stream_labels,
    stream_ports,
    x11_helper_labels,
)
from cbrowser.shared.atomic_write import atomic_write_text
from cbrowser.shared.egress_plan import (
    ProfileEgressPlan,
    derive_supervisor_egress_plan,
    parse_upstream_endpoint,
)
from cbrowser.supervisor.gate_identity import gate_labels
from cbrowser.supervisor.media_egress import BRIDGE_OPTION, STREAM_SYSCTLS, bridge_name, table_name
from cbrowser.supervisor.network_policy import NetworkPolicySpec
from cbrowser.supervisor.policy_agent_client import (
    PolicyAgentClient,
    PolicyAgentRejected,
    PolicyAgentUnavailable,
)
from cbrowser.supervisor.policy_agent_protocol import (
    PolicyAgentIdentity,
    policy_spec_digest,
)
from cbrowser.supervisor.network_spec import (
    browser_network_name,
    endpoint_port,
    network_labels,
    network_ownership_matches,
    profile_network_name,
)
from cbrowser.supervisor.path_validator import (
    AGENT_SOCKET_ROOT_ENV,
    PathSecurityError,
    PathValidator,
    SocketRootError,
    prepare_socket_dir,
    validate_socket_deployment,
)
from cbrowser.shared.storage_layout import RUNTIME_GATES_PREFIX
from cbrowser.supervisor.storage_layout import MountPlanner
from cbrowser.supervisor.volume_spec import (
    SINGLETON_LOCK_NAMES,
    browser_volumes,
    cache_init_volumes,
    extension_mount,
    font_set_mount,
    stream_volumes,
)
from cbrowser.udp_mux import udp_mux_bounds
from docker.errors import DockerException, NotFound

logger = logging.getLogger("cbrowser.supervisor.docker_adapter")

PROXY_CREDENTIALS_FILENAME = "proxy_credentials.json"


def proxy_endpoint_from_credentials(creds_path: Path) -> str | None:
    """Build the credentialless proxy URL used for Browser egress policy resolution."""
    parsed = parse_upstream_endpoint(creds_path)
    return parsed[0] if parsed is not None else None


def _snapshot_has_proxy(snapshot_path: Path) -> bool | None:
    """Read whether the frozen runtime config snapshot binds a proxy."""
    try:
        payload = json.loads(snapshot_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    config = payload.get("config")
    if not isinstance(config, dict):
        return None
    return bool(config.get("proxy_id"))


def _udp_mux_helper_environment() -> dict[str, str]:
    minimum, maximum = udp_mux_bounds()
    return {
        "CBROWSER_UDP_MUX_MIN_PORT": str(minimum),
        "CBROWSER_UDP_MUX_MAX_PORT": str(maximum),
    }


_HELPER_LOG_TAIL_BYTES = 2000


def _helper_log_tail(helper: Any) -> str:
    """Truncated, redacted tail of a policy helper's output for logging.

    A failing ``logs()`` never masks the primary outcome: it yields an
    empty summary instead.
    """
    try:
        raw = helper.logs()
    except Exception:  # noqa: BLE001 - a failing logs() never masks the primary outcome
        return ""
    if isinstance(raw, bytes):
        output = raw[-_HELPER_LOG_TAIL_BYTES:].decode("utf-8", errors="replace")
    else:
        output = str(raw)[-_HELPER_LOG_TAIL_BYTES:]
    return redact(output)


def _parse_profile_number(raw: Any) -> int | None:
    """Parse a zero-padded profile-number label; invalid means unusable."""
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw if raw >= 1 else None
    if isinstance(raw, str) and raw.isdigit():
        value = int(raw)
        return value if value >= 1 else None
    return None


def _parse_config_version(raw: Any) -> int | None:
    """Parse a config-version label; missing or malformed means unusable."""
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw if raw >= 1 else None
    if isinstance(raw, str) and raw.isdigit():
        value = int(raw)
        return value if value >= 1 else None
    return None


class DockerSandboxError(Exception):
    pass


class LoopbackMappingError(DockerSandboxError):
    """The Docker daemon could not map a loopback proxy to the host
    gateway (t052 AC-011): the Browser/probe must fail *before* starting,
    with a remediation, never start successfully and then fail to connect.
    """


CACHE_GENERATION_FILENAME = ".cbrowser-cache-generation.json"


@dataclass(frozen=True)
class _CacheGeneration:
    """A fully validated, sealed cache tree generation (t022 A44).

    Trust basis for reuse: the root's identity (resolved path + device +
    inode) plus the sidecar record the Supervisor itself sealed after a
    complete tree validation. Any mismatch — unknown root, missing or
    altered sidecar, changed identity — falls back to full validation.

    Scope of the seal: the fingerprint covers each entry's relative path,
    kind, size and mtime, and symlink targets. It is NOT a content hash —
    the model relies on the deployment invariant that only the Supervisor
    writes these trees (runtime consumers mount them read-only). A writer
    outside that invariant could alter file contents while preserving
    size and mtime undetected; deployments that cannot hold the invariant
    must not treat a sealed generation as content proof.
    """

    root_identity: tuple[str, int, int]
    generation: int
    fingerprint: str
    entry_count: int


@dataclass
class _PolicyAgentHandle:
    """Supervisor-side record of one target's persistent Policy Agent."""

    identity: PolicyAgentIdentity
    client: PolicyAgentClient
    agent_container_id: str
    spec: NetworkPolicySpec | None = None
    digest: str | None = None
    revision: int = 0
    upstream_url: str | None = None
    pending_spec: NetworkPolicySpec | None = None
    pending_upstream_url: str | None = None


class DockerAdapter:
    def __init__(
        self,
        path_validator: PathValidator,
        engine_cache_dir: Path | str,
        docker_client: docker.DockerClient | None = None,
        browser_image: str | None = None,
        stream_image: str | None = None,
        resource_prefix: str = "cbrowser-t005",
        geoip_cache_dir: Path | str | None = None,
        policy_image: str | None = None,
        runtime_uid: int = 1000,
        runtime_gid: int = 1000,
        manage_ownership: bool = False,
        media_subnet_pool: str | None = None,
        deployment_instance_id: str | None = None,
        network_timeout: float | None = None,
        engine_build: str | None = None,
        expected_binary_sha256: str | None = None,
        sandbox_mem_limit: str | None = None,
        sandbox_memswap_limit: str | None = None,
        sandbox_pids_limit: int | None = None,
        stream_mem_limit: str | None = None,
        stream_memswap_limit: str | None = None,
        stream_pids_limit: int | None = None,
        policy_mem_limit: str | None = None,
        policy_memswap_limit: str | None = None,
        policy_pids_limit: int | None = None,
    ):
        self.validator = path_validator
        # t080 / ADR 029: typed volume-subpath mount planning.  The local
        # roots are pure container-internal logical paths; the planner
        # fails closed for any source outside the managed volumes.
        # t082 / ADR 039: Policy Agent control root.  Production points
        # it at a short path (sun_path bound) via compose; the default
        # keeps it under the managed control tree.
        self.policy_agent_root = Path(
            os.environ.get("CBROWSER_POLICY_AGENT_ROOT")
            or (self.validator.data_root / "control" / "policy-agents")
        )
        self.mount_planner = MountPlanner(
            resource_prefix=resource_prefix,
            data_root=self.validator.data_root,
            socket_root=self.validator.socket_root,
            fonts_root=os.environ.get("CBROWSER_FONTS_DIR", "/fonts"),
            policy_agent_root=self.policy_agent_root,
        )
        self._policy_agents: dict[str, _PolicyAgentHandle] = {}
        self._policy_agent_client_factory = PolicyAgentClient
        self.engine_cache = self.validator.validate_safe_path(engine_cache_dir)
        self.geoip_cache = self.validator.validate_safe_path(
            geoip_cache_dir or self.engine_cache / "geoip"
        )
        self.engine_cache.mkdir(parents=True, exist_ok=True)
        self.geoip_cache.mkdir(parents=True, exist_ok=True)
        self._cache_generations: dict[Path, _CacheGeneration] = {}
        self._cache_generations_stale: set[Path] = set()
        self._validate_cache_paths()
        self.client = docker_client or docker.from_env()
        self.browser_image = browser_image or os.environ.get("CBROWSER_BROWSER_IMAGE")
        self.stream_image = stream_image or os.environ.get("CBROWSER_STREAM_IMAGE")
        for image in (self.browser_image, self.stream_image):
            if not image or not (image.startswith("sha256:") or "@sha256:" in image):
                raise ValueError(
                    "Explicit immutable Browser and Stream images are required"
                )
        # A22: explicitly supplied prefixes are validated at the
        # deployment entry points (deploy.sh and Supervisor startup in
        # runner main). Construction is not an entry point: the value
        # arriving here is already validated, or is the compiled-in
        # default deployment prefix "cbrowser-t005", which predates the
        # A22 pattern and is not deployment input.
        self.resource_prefix = resource_prefix
        # Deployment identity (A59/AC-021): the deployment this Supervisor
        # belongs to. It is written as the com.cbrowser.instance-id label
        # on every resource this deployment creates, and scans only claim
        # sandboxes, helpers, gateways and networks carrying this label
        # value. Per-launch runtime instance ids are not labels; they
        # travel in the containers' runtime configuration.
        self.deployment_instance_id = deployment_instance_id or os.environ.get(
            "CBROWSER_INSTANCE_ID"
        ) or None
        # AC-015: Docker calls for network allocation/creation must not
        # hang the Supervisor forever; each call is bounded by this
        # timeout (seconds), overridable via CBROWSER_DOCKER_NETWORK_TIMEOUT.
        self.network_timeout = network_timeout
        if self.network_timeout is None:
            try:
                self.network_timeout = float(
                    os.environ.get("CBROWSER_DOCKER_NETWORK_TIMEOUT", "30")
                )
            except ValueError:
                self.network_timeout = 30.0
        self._reserved_subnets: set[str] = set()
        self.runtime_uid = runtime_uid
        self.runtime_gid = runtime_gid
        self.manage_ownership = manage_ownership
        self._profile_numbers: dict[str, int] = {}
        self.policy_image = policy_image or os.environ.get(
            "CBROWSER_NETWORK_POLICY_IMAGE"
        )
        self.media_allocator = MediaSubnetAllocator(
            media_subnet_pool
            or os.environ.get("CBROWSER_MEDIA_SUBNET_POOL")
            or "10.251.0.0/16"
        )
        self._cache_lock = asyncio.Lock()
        # Media subnet allocation reads Docker's network list and then
        # creates the allocation; concurrent launches must not pick the
        # same subnet from the same snapshot. The lock guards only the
        # snapshot+allocate+reserve phase; the Docker create itself runs
        # outside it (AC-015: a hung create must not stall every Profile).
        # Subnets reserved by an in-flight create are recorded in
        # ``_reserved_subnets`` so a concurrent allocation never reuses
        # them; a failed create discards its reservation.
        self._media_network_lock = threading.Lock()
        self._binary_ready = False
        self._geoip_ready = False
        requested_build = engine_build or os.environ.get("CBROWSER_ENGINE_BUILD") or None
        artifact = get_approved_artifact(engine_build=requested_build)
        self.engine_build = artifact.engine_build
        requested_sha = expected_binary_sha256 or os.environ.get("CBROWSER_ENGINE_BINARY_SHA256") or None
        if (
            requested_sha
            and artifact.binary_sha256
            and requested_sha.strip().lower() != artifact.binary_sha256.lower()
        ):
            raise ValueError(
                "Configured engine binary SHA-256 conflicts with approved ADR 021 artifact manifest"
            )
        self.expected_binary_sha256 = requested_sha or artifact.binary_sha256
        # t113 AC-009: non-zero container hard limits per retained role.
        # Standalone DockerAdapter construction always enforces concrete
        # limits (never None/unlimited) and rejects zero or non-positive values.
        def _require_mem_limit(explicit: str | None, *env_keys: str, default: str) -> str:
            raw = explicit
            if raw is None:
                for key in env_keys:
                    val = os.environ.get(key)
                    if val is not None and val.strip():
                        raw = val.strip()
                        break
            value = (raw or default).strip()
            if value in ("0", "-1") or value.startswith("-"):
                raise ValueError(f"Container memory limit must be non-zero positive: {value!r}")
            return value

        def _require_pids_limit(explicit: int | None, *env_keys: str, default: int) -> int:
            if explicit is not None:
                val = int(explicit)
            else:
                env_val = None
                for key in env_keys:
                    candidate = os.environ.get(key)
                    if candidate is not None and candidate.strip():
                        env_val = candidate.strip()
                        break
                val = int(env_val) if env_val is not None else default
            if val <= 0:
                raise ValueError(f"Container pids limit must be > 0, got {val}")
            return val

        self.sandbox_mem_limit = _require_mem_limit(
            sandbox_mem_limit,
            "CBROWSER_BROWSER_MEM_LIMIT",
            "CBROWSER_SANDBOX_MEM_LIMIT",
            default="2g",
        )
        self.sandbox_memswap_limit = _require_mem_limit(
            sandbox_memswap_limit,
            "CBROWSER_BROWSER_MEMSWAP_LIMIT",
            "CBROWSER_SANDBOX_MEMSWAP_LIMIT",
            default="2g",
        )
        self.sandbox_pids_limit = _require_pids_limit(
            sandbox_pids_limit,
            "CBROWSER_BROWSER_PIDS_LIMIT",
            "CBROWSER_SANDBOX_PIDS_LIMIT",
            default=512,
        )
        self.stream_mem_limit = _require_mem_limit(
            stream_mem_limit,
            "CBROWSER_STREAM_MEM_LIMIT",
            default="512m",
        )
        self.stream_memswap_limit = _require_mem_limit(
            stream_memswap_limit,
            "CBROWSER_STREAM_MEMSWAP_LIMIT",
            default="512m",
        )
        self.stream_pids_limit = _require_pids_limit(
            stream_pids_limit,
            "CBROWSER_STREAM_PIDS_LIMIT",
            default=128,
        )
        self.policy_mem_limit = _require_mem_limit(
            policy_mem_limit,
            "CBROWSER_POLICY_MEM_LIMIT",
            default="128m",
        )
        self.policy_memswap_limit = _require_mem_limit(
            policy_memswap_limit,
            "CBROWSER_POLICY_MEMSWAP_LIMIT",
            default="128m",
        )
        self.policy_pids_limit = _require_pids_limit(
            policy_pids_limit,
            "CBROWSER_POLICY_PIDS_LIMIT",
            default=32,
        )

    def _prepare_policy_gate(
        self, profile_id: str, instance_id: str, role: str
    ) -> Path:
        if not self.policy_image or not (
            self.policy_image.startswith("sha256:") or "@sha256:" in self.policy_image
        ):
            raise DockerSandboxError(
                "Explicit immutable network policy image is required"
            )
        self.validator.get_runtime_dir(profile_id)
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", instance_id):
            raise DockerSandboxError("Invalid runtime instance identity")
        # New directory for every container launch; no prior ready marker is reused.
        gate = self.validator.validate_safe_path(
            self.validator.data_root
            / "control"
            / "gates"
            / profile_id
            / instance_id
            / f"{role}_{uuid.uuid4().hex}",
            allow_create=True,
        )
        gate.mkdir(parents=True, mode=0o755, exist_ok=False)
        gate.chmod(0o755)
        source = Path(__file__).with_name("startup_gate.py").read_text(encoding="utf-8")
        atomic_write_text(gate / "startup_gate.py", source, mode=0o644)
        return gate

    @staticmethod
    def _gated_entrypoint(instance_id: str, role: str) -> list[str]:
        return gated_entrypoint(instance_id, role)

    # ---------------- t082: persistent Policy Agents ----------------

    @staticmethod
    def _policy_agent_slot(profile_id: str, instance_id: str, role: str) -> str:
        digest = hashlib.sha256(
            f"{profile_id}\0{instance_id}\0{role}".encode("utf-8")
        ).hexdigest()
        return digest[:20]

    def _agent_profile_number(
        self, profile_id: str, target: Any | None
    ) -> int:
        """Display number for Agent naming/labelling.

        The Supervisor's remembered mapping is authoritative; for a
        takeover target whose mapping was not (re)learned, the Browser
        container's own ``com.cbrowser.profile-number`` label is the
        fallback — the number is a property of the Profile, recorded
        on every sandbox at creation.
        """
        number = self._profile_numbers.get(profile_id)
        if number is not None:
            return number
        if target is not None:
            parsed = _parse_profile_number(
                (getattr(target, "labels", None) or {}).get(
                    "com.cbrowser.profile-number"
                )
            )
            if parsed is not None:
                return parsed
        raise DockerSandboxError(
            "Profile display number is unknown for this sandbox"
        )

    def _policy_agent_name(
        self, profile_id: str, target: Any | None = None
    ) -> str:
        # t097: the Browser Policy Agent carries the Profile's display
        # number like its Browser/Stream siblings
        # (``<prefix>-<NNNN>-policy-agent``); the per-binding slot hash
        # survives only as the control-socket directory name.
        return (
            f"{self.resource_prefix}-"
            f"{self._agent_profile_number(profile_id, target):04d}-policy-agent"
        )

    def _policy_agent_socket_path(
        self, profile_id: str, instance_id: str, role: str
    ) -> Path:
        slot = self._policy_agent_slot(profile_id, instance_id, role)
        return self.policy_agent_root / slot / "agent.sock"

    def _policy_agent_identity(
        self,
        profile_id: str,
        instance_id: str,
        config_version: Any,
        role: str,
        target_container_id: str,
    ) -> PolicyAgentIdentity:
        if not self.deployment_instance_id:
            raise DockerSandboxError(
                "Deployment instance identity is required for Policy Agents"
            )
        version = _parse_config_version(str(config_version))
        if version is None:
            raise DockerSandboxError("Invalid config version for Policy Agent")
        if role != "browser":
            # t097: Policy Agents exist only for the Browser target;
            # Stream isolation is a property of the media topology.
            raise DockerSandboxError("Invalid role for Policy Agent")
        return PolicyAgentIdentity(
            deployment_id=self.deployment_instance_id,
            profile_id=profile_id,
            runtime_instance_id=instance_id,
            config_version=version,
            role=role,  # type: ignore[arg-type]
            target_container_id=target_container_id,
        )

    def _policy_agent_client(
        self, identity: PolicyAgentIdentity
    ) -> PolicyAgentClient:
        socket_path = self._policy_agent_socket_path(
            identity.profile_id, identity.runtime_instance_id, identity.role
        )
        return self._policy_agent_client_factory(socket_path, identity)

    def _scan_policy_agent_containers(self) -> list[Any]:
        try:
            containers = self.client.containers.list(
                all=True,
                filters={
                    "label": [
                        f"com.cbrowser.prefix={self.resource_prefix}",
                        "com.cbrowser.role=network-policy-agent",
                    ]
                },
            )
        except DockerException as exc:
            raise DockerSandboxError(
                "Policy agent scan failed: " + docker_error_detail(exc)
            ) from None
        return [
            container
            for container in containers
            if (container.labels or {}).get("com.cbrowser.managed-by")
            == "supervisor"
            and self._owns_deployment(container.labels or {})
        ]

    @staticmethod
    def _agent_labels_match(
        labels: dict[str, Any], identity: PolicyAgentIdentity
    ) -> bool:
        return (
            labels.get("com.cbrowser.profile-id") == identity.profile_id
            and labels.get("com.cbrowser.runtime-instance-id")
            == identity.runtime_instance_id
            and labels.get("com.cbrowser.config-version")
            == str(identity.config_version)
            and labels.get("com.cbrowser.target-role") == identity.role
            and labels.get("com.cbrowser.target-container-id")
            == identity.target_container_id
        )

    def _adopt_policy_agent(
        self, agent_container: Any, identity: PolicyAgentIdentity
    ) -> _PolicyAgentHandle | None:
        """Adopt an existing Agent container after a health/identity check."""
        client = self._policy_agent_client(identity)
        try:
            health = client.health()
        except (PolicyAgentUnavailable, PolicyAgentRejected):
            return None
        echoed = health.get("identity") or {}
        if echoed != identity.model_dump(mode="json"):
            return None
        handle = _PolicyAgentHandle(
            identity=identity,
            client=client,
            agent_container_id=agent_container.id,
            digest=health.get("spec_digest"),
            revision=int(health.get("policy_revision") or 0),
        )
        self._policy_agents[identity.target_container_id] = handle
        return handle

    def ensure_policy_agent(
        self,
        target: Any,
        *,
        profile_id: str,
        instance_id: str,
        config_version: Any,
        role: str,
    ) -> _PolicyAgentHandle:
        """Return the target's live Policy Agent, adopting or creating it.

        An Agent is created once per (profile, instance, role) and then
        reused for the target's whole lifetime; steady-state policy
        work never creates another container.
        """
        identity = self._policy_agent_identity(
            profile_id, instance_id, config_version, role, target.id
        )
        handle = self._policy_agents.get(target.id)
        if handle is not None and handle.identity == identity:
            try:
                handle.client.health()
                return handle
            except (PolicyAgentUnavailable, PolicyAgentRejected):
                self._policy_agents.pop(target.id, None)
                handle = None
        name = self._policy_agent_name(profile_id, target)
        existing = None
        try:
            existing = self.client.containers.get(name)
        except NotFound:
            existing = None
        except DockerException as exc:
            raise DockerSandboxError(
                "Policy agent lookup failed: " + docker_error_detail(exc)
            ) from None
        if existing is not None:
            labels = existing.labels or {}
            if self._agent_labels_match(labels, identity):
                adopted = self._adopt_policy_agent(existing, identity)
                if adopted is not None:
                    return adopted
            # Owned but stale/unhealthy: it serves a dead binding, so it
            # is removed before its replacement is created.
            self._remove_policy_agent_container(existing)
        # t097 convergence: an Agent bound to this exact target under a
        # legacy shape (pre-t097 hash-slot name, no profile grouping)
        # must not survive alongside its replacement — adopt it when it
        # already is the current shape, remove it otherwise. Agents
        # bound to the target with a mismatched identity are stale for
        # the same reason and are removed as well.
        for agent_container in self._scan_policy_agent_containers():
            labels = agent_container.labels or {}
            if labels.get("com.cbrowser.target-container-id") != target.id:
                continue
            if self._agent_labels_match(labels, identity) and (
                getattr(agent_container, "name", "") or ""
            ).lstrip("/") == name:
                adopted = self._adopt_policy_agent(agent_container, identity)
                if adopted is not None:
                    return adopted
            self._remove_policy_agent_container(agent_container)
        return self._create_policy_agent(target, identity)

    def _create_policy_agent(
        self, target: Any, identity: PolicyAgentIdentity
    ) -> _PolicyAgentHandle:
        if not self.policy_image or not (
            self.policy_image.startswith("sha256:")
            or "@sha256:" in self.policy_image
        ):
            raise DockerSandboxError(
                "Explicit immutable network policy image is required"
            )
        slot = self._policy_agent_slot(
            identity.profile_id, identity.runtime_instance_id, identity.role
        )
        slot_dir = self.policy_agent_root / slot
        slot_dir.mkdir(parents=True, exist_ok=True)
        # No live Agent owns this slot (ensure path verified); a socket
        # file here is a dead predecessor's residue.
        (slot_dir / "agent.sock").unlink(missing_ok=True)
        name = self._policy_agent_name(identity.profile_id, target)
        agent = None
        try:
            agent = self.client.containers.create(
                self.policy_image,
                entrypoint=["python3", "-m", "cbrowser.supervisor.policy_agent"],
                name=name,
                detach=True,
                user="0:0",
                read_only=True,
                cap_drop=["ALL"],
                cap_add=["NET_ADMIN"],
                security_opt=["no-new-privileges:true"],
                shm_size="16m",
                mem_limit=self.policy_mem_limit,
                memswap_limit=self.policy_memswap_limit,
                pids_limit=self.policy_pids_limit,
                network_mode=f"container:{target.id}",
                environment={
                    **policy_agent_environment(
                        deployment_id=identity.deployment_id,
                        profile_id=identity.profile_id,
                        runtime_instance_id=identity.runtime_instance_id,
                        config_version=identity.config_version,
                        role=identity.role,
                        target_container_id=identity.target_container_id,
                    ),
                    **_udp_mux_helper_environment(),
                },
                tmpfs={"/tmp": "rw,nosuid,nodev,size=4m"},
                mounts=[
                    self.mount_planner.mount(
                        slot_dir, "/run/cbrowser_policy_agent", "rw"
                    )
                ],
                labels=policy_agent_labels(
                    self.resource_prefix,
                    identity.profile_id,
                    identity.runtime_instance_id,
                    identity.config_version,
                    identity.role,
                    identity.target_container_id,
                    self._agent_profile_number(identity.profile_id, target),
                    deployment_id=self.deployment_instance_id,
                ),
            )
            agent.start()
        except DockerException as exc:
            if agent is not None:
                try:
                    agent.remove(force=True)
                except Exception:  # noqa: BLE001 - startup failure path
                    pass
            raise DockerSandboxError(
                "Policy agent creation failed: " + docker_error_detail(exc)
            ) from None
        client = self._policy_agent_client(identity)
        deadline = time.monotonic() + 15.0
        while True:
            try:
                health = client.health()
                if (health.get("identity") or {}) == identity.model_dump(
                    mode="json"
                ):
                    break
            except (PolicyAgentUnavailable, PolicyAgentRejected):
                pass
            if time.monotonic() >= deadline:
                logger.error(
                    "Policy agent did not become healthy: profile=%s "
                    "role=%s output=%s",
                    identity.profile_id,
                    identity.role,
                    _helper_log_tail(agent),
                )
                try:
                    agent.remove(force=True)
                except Exception:  # noqa: BLE001 - startup failure path
                    pass
                raise DockerSandboxError("Policy agent failed to start")
            time.sleep(0.2)
        handle = _PolicyAgentHandle(
            identity=identity, client=client, agent_container_id=agent.id
        )
        self._policy_agents[identity.target_container_id] = handle
        return handle

    def _remove_policy_agent_container(self, agent_container: Any) -> None:
        labels = agent_container.labels or {}
        if (
            labels.get("com.cbrowser.prefix") != self.resource_prefix
            or labels.get("com.cbrowser.managed-by") != "supervisor"
            or labels.get("com.cbrowser.role") != "network-policy-agent"
            or not self._owns_deployment(labels)
        ):
            logger.warning(
                "Policy agent identity mismatch retained: container=%s",
                getattr(agent_container, "id", None),
            )
            return
        target_id = labels.get("com.cbrowser.target-container-id")
        if target_id:
            self._policy_agents.pop(target_id, None)
        try:
            agent_container.remove(force=True)
        except NotFound:
            pass
        except DockerException as exc:
            logger.warning(
                "Policy agent removal failed: error_type=%s",
                type(exc).__name__,
            )
            return
        profile_id = labels.get("com.cbrowser.profile-id")
        instance_id = labels.get("com.cbrowser.runtime-instance-id")
        role = labels.get("com.cbrowser.target-role")
        if profile_id and instance_id and role:
            slot_dir = self.policy_agent_root / self._policy_agent_slot(
                profile_id, instance_id, role
            )
            shutil.rmtree(slot_dir, ignore_errors=True)

    def _remove_policy_agents_for_profile(self, profile_id: str) -> None:
        for agent_container in self._scan_policy_agent_containers():
            labels = agent_container.labels or {}
            if labels.get("com.cbrowser.profile-id") == profile_id:
                self._remove_policy_agent_container(agent_container)

    def _remove_policy_agents_for_target(self, target_container_id: str) -> None:
        for agent_container in self._scan_policy_agent_containers():
            labels = agent_container.labels or {}
            if labels.get("com.cbrowser.target-container-id") == target_container_id:
                self._remove_policy_agent_container(agent_container)

    def repair_policy_agent(
        self,
        target: Any,
        *,
        profile_id: str,
        instance_id: str,
        config_version: Any,
        role: str,
    ) -> _PolicyAgentHandle:
        """Rebuild the target's Agent (never the target itself)."""
        self._policy_agents.pop(target.id, None)
        self._remove_policy_agents_for_target(target.id)
        return self.ensure_policy_agent(
            target,
            profile_id=profile_id,
            instance_id=instance_id,
            config_version=config_version,
            role=role,
        )

    def _identity_for_target(self, target: Any) -> PolicyAgentIdentity | None:
        labels = target.labels or {}
        profile_id = labels.get("com.cbrowser.profile-id")
        role = labels.get("com.cbrowser.role")
        instance_id = container_runtime_instance_id(target)
        config_version = labels.get("com.cbrowser.config-version")
        if (
            not profile_id
            or role != "browser"
            or not instance_id
            or config_version is None
            or not self.deployment_instance_id
        ):
            return None
        try:
            return self._policy_agent_identity(
                profile_id, instance_id, config_version, role, target.id
            )
        except DockerSandboxError:
            return None

    def _handle_for_container(self, target: Any) -> _PolicyAgentHandle | None:
        """The target's Agent handle, adopting an existing Agent if needed."""
        handle = self._policy_agents.get(target.id)
        if handle is not None:
            return handle
        identity = self._identity_for_target(target)
        if identity is None:
            return None
        for agent_container in self._scan_policy_agent_containers():
            labels = agent_container.labels or {}
            if labels.get(
                "com.cbrowser.target-container-id"
            ) == target.id and self._agent_labels_match(labels, identity):
                return self._adopt_policy_agent(agent_container, identity)
        return None

    def ensure_policy_agent_for_container(
        self, target: Any
    ) -> _PolicyAgentHandle:
        """Ensure (adopt or create) the Agent for a labelled target."""
        identity = self._identity_for_target(target)
        if identity is None:
            raise DockerSandboxError(
                "Target container lacks a usable Policy Agent identity"
            )
        return self.ensure_policy_agent(
            target,
            profile_id=identity.profile_id,
            instance_id=identity.runtime_instance_id,
            config_version=identity.config_version,
            role=identity.role,
        )

    def _cleanup_orphan_policy_agents(self) -> None:
        """Reap Agents whose target is gone or whose binding went stale.

        Runs once at Supervisor startup alongside the helper reaper.
        An Agent whose target still exists with a matching identity is
        left running for core takeover; anything else owned is removed
        with its control slot.

        t097 convergence: Stream Policy Agents are abolished, so an
        owned Agent bound to a Stream target is removed outright (its
        full identity is re-verified by the removal path). A Browser
        Agent verified against a live target but carrying a legacy
        shape (pre-t097 name or missing profile grouping labels) is
        replaced in the current shape via the ensure path, so an
        upgraded deployment converges to exactly one current Agent per
        Browser with no legacy residue.
        """
        for agent_container in self._scan_policy_agent_containers():
            labels = agent_container.labels or {}
            if labels.get("com.cbrowser.target-role") == "stream":
                self._remove_policy_agent_container(agent_container)
                continue
            target_id = labels.get("com.cbrowser.target-container-id")
            target = None
            if target_id:
                try:
                    target = self.client.containers.get(target_id)
                except NotFound:
                    target = None
                except DockerException:
                    continue
            identity = self._identity_for_target(target) if target else None
            if identity is None or not self._agent_labels_match(labels, identity):
                self._remove_policy_agent_container(agent_container)
                continue
            if target is not None:
                try:
                    legacy_shape = (
                        (getattr(agent_container, "name", "") or "").lstrip("/")
                        != self._policy_agent_name(identity.profile_id, target)
                        or labels.get("com.cbrowser.profile-number")
                        != f"{self._agent_profile_number(identity.profile_id, target):04d}"
                    )
                except DockerSandboxError:
                    # The display number is unresolvable for this
                    # Profile, so the current shape cannot be derived;
                    # retain the verified Agent untouched.
                    continue
                if not legacy_shape:
                    continue
                try:
                    self.ensure_policy_agent(
                        target,
                        profile_id=identity.profile_id,
                        instance_id=identity.runtime_instance_id,
                        config_version=identity.config_version,
                        role="browser",
                    )
                except DockerSandboxError:
                    logger.warning(
                        "Legacy policy agent replacement failed; the "
                        "start path will retry: profile=%s",
                        identity.profile_id,
                    )


    def _resolve_via_agent(
        self, handle: _PolicyAgentHandle, url: str
    ) -> list[tuple[str, int]]:
        """Resolve ``url``'s endpoint from the target namespace's view.

        The Policy Agent lives in the target's netns, so its resolver
        sees exactly the DNS the target sees -- with no docker exec
        into the gated business container.  IP literals never reach
        the Agent (they resolve to themselves).
        """
        parsed = urlsplit(url if "://" in url else "http://" + url)
        if not parsed.hostname:
            raise DockerSandboxError("Network endpoint hostname is required")
        port = parsed.port or endpoint_port(parsed.scheme)
        if port is None:
            raise DockerSandboxError("Network endpoint requires an explicit port")
        try:
            return [(str(ipaddress.ip_address(parsed.hostname)), port)]
        except ValueError:
            pass
        try:
            return handle.client.resolve(parsed.hostname, port)
        except (PolicyAgentUnavailable, PolicyAgentRejected) as exc:
            raise DockerSandboxError(
                "Runtime endpoint DNS resolution failed"
            ) from None

    def _resolved_endpoint(self, container: Any, url: str) -> list[tuple[str, int]]:
        parsed = urlsplit(url if "://" in url else "http://" + url)
        if not parsed.hostname:
            raise DockerSandboxError("Network endpoint hostname is required")
        try:
            ipaddress.ip_address(parsed.hostname)
            port = parsed.port or endpoint_port(parsed.scheme)
            if port is None:
                raise DockerSandboxError(
                    "Network endpoint requires an explicit port"
                )
            return [(str(ipaddress.ip_address(parsed.hostname)), port)]
        except ValueError:
            pass
        handle = self._handle_for_container(container)
        if handle is None:
            raise DockerSandboxError(
                "Runtime endpoint DNS resolution failed: policy agent unavailable"
            )
        return self._resolve_via_agent(handle, url)

    def _install_network_policy(
        self,
        container: Any,
        policy: dict[str, Any],
        gate: Path,
        instance_id: str,
        role: str,
        *,
        profile_id: str | None = None,
        config_version: Any = None,
    ) -> None:
        """Install ``policy`` through the target's persistent Policy Agent.

        The gate's ready marker is written only after the Agent has
        applied the spec in the target namespace and verified it
        there; any failure leaves the gate closed and raises.
        """
        validated_policy = NetworkPolicySpec.model_validate(policy)
        if not self.policy_image or not (
            self.policy_image.startswith("sha256:")
            or "@sha256:" in self.policy_image
        ):
            raise DockerSandboxError(
                "Explicit immutable network policy image is required"
            )
        resolved_profile = (
            profile_id
            or (container.labels or {}).get("com.cbrowser.profile-id")
            or instance_id
        )
        resolved_version: Any = config_version
        if resolved_version is None:
            resolved_version = (container.labels or {}).get(
                "com.cbrowser.config-version", 0
            )
        handle = self.ensure_policy_agent(
            container,
            profile_id=resolved_profile,
            instance_id=instance_id,
            config_version=resolved_version,
            role=role,
        )
        digest = policy_spec_digest(validated_policy)
        revision = (
            handle.revision
            if handle.revision >= 1 and handle.digest == digest
            else handle.revision + 1
        )
        try:
            handle.client.install(validated_policy, revision)
        except PolicyAgentRejected as exc:
            raise DockerSandboxError(
                "Runtime network policy installation failed: "
                + exc.error_code
            ) from None
        except PolicyAgentUnavailable:
            raise DockerSandboxError(
                "Runtime network policy installation failed: agent unavailable"
            ) from None
        handle.spec = validated_policy
        handle.digest = digest
        handle.revision = revision
        if (
            handle.pending_spec is not None
            and policy_spec_digest(handle.pending_spec) == digest
        ):
            handle.upstream_url = handle.pending_upstream_url
        handle.pending_spec = None
        handle.pending_upstream_url = None
        atomic_write_text(
            gate / "ready.json",
            json.dumps({"instance_id": instance_id, "role": role, "status": "ready"}),
            mode=0o644,
        )

    def _assign_runtime_ownership(self, path: Path, label: str) -> None:
        if not self.manage_ownership:
            return
        try:
            os.chown(path, self.runtime_uid, self.runtime_gid)
        except OSError as exc:
            raise DockerSandboxError(
                f"Cannot assign {label} ownership: {type(exc).__name__}"
            ) from None

    def _policy_from_egress_plan(
        self,
        container: Any,
        plan: ProfileEgressPlan,
        *,
        for_install: bool = False,
    ) -> dict[str, Any]:
        """Derive the Browser policy spec under the frozen-resolution rule.

        One resolution per policy revision, shared by install and by
        every later inspection: while the upstream endpoint is
        unchanged, the frozen spec is returned without any DNS work.
        A changed upstream is a refresh transaction -- resolve once
        through the Agent, install the new revision (the Agent keeps
        the old rules in force if the install fails), and only then
        freeze the new spec.  ``for_install`` derives the spec for a
        startup install without applying the refresh itself.
        """
        handle = self._handle_for_container(container)
        if handle is None:
            # First derivation for a target whose Agent this process
            # has not adopted yet (e.g. after a Supervisor restart):
            # adopt or recreate the Agent, never fall back to exec.
            try:
                handle = self.ensure_policy_agent_for_container(container)
            except DockerSandboxError:
                raise DockerSandboxError(
                    "Runtime network policy derivation failed: "
                    "policy agent unavailable"
                ) from None
        upstream = plan.upstream_url
        if for_install:
            resolved = (
                self._resolve_via_agent(handle, upstream)
                if upstream is not None
                else []
            )
            spec_dict = plan.to_network_policy_spec(resolved)
            handle.pending_spec = NetworkPolicySpec.model_validate(spec_dict)
            handle.pending_upstream_url = upstream
            return spec_dict
        if upstream == handle.upstream_url and handle.spec is not None:
            return handle.spec.model_dump()
        resolved = (
            self._resolve_via_agent(handle, upstream)
            if upstream is not None
            else []
        )
        spec = NetworkPolicySpec.model_validate(
            plan.to_network_policy_spec(resolved)
        )
        digest = policy_spec_digest(spec)
        if handle.revision >= 1 and digest == handle.digest:
            # Same effective rules (e.g. first derivation after an
            # Agent takeover): freeze the records, install nothing.
            handle.spec = spec
            handle.upstream_url = upstream
            return spec.model_dump()
        revision = handle.revision + 1
        try:
            handle.client.install(spec, revision)
        except PolicyAgentRejected as exc:
            raise DockerSandboxError(
                "Runtime network policy refresh failed: " + exc.error_code
            ) from None
        except PolicyAgentUnavailable:
            raise DockerSandboxError(
                "Runtime network policy refresh failed: agent unavailable"
            ) from None
        handle.spec = spec
        handle.digest = digest
        handle.revision = revision
        handle.upstream_url = upstream
        return spec.model_dump()

    def _browser_egress_policy(
        self, container: Any, *, has_proxy: bool, creds_file: Path
    ) -> dict[str, Any]:
        """Derive the unified Browser netfilter spec from proxy binding and credentials."""
        plan = derive_supervisor_egress_plan(
            has_proxy=has_proxy, creds_path=creds_file
        )
        return self._policy_from_egress_plan(container, plan)

    def _validate_cache_paths(self) -> None:
        for root in (self.engine_cache, self.geoip_cache):
            self._validate_cache_root(root)

    def _validate_cache_root(self, root: Path) -> None:
        """Reuse a sealed generation when possible; validate fully otherwise.

        The fast path is a fingerprint check, not a blind trust: the tree
        fingerprint (entry set, kinds, symlink targets, file size+mtime)
        is recomputed and compared against the sealed record together
        with the root identity and the sidecar contents. Any drift — a
        file swapped for a symlink, entries added or removed — falls back
        to the complete per-entry validation, after which the new
        generation is sealed atomically. What the fast path saves is the
        per-entry PathValidator rule evaluation, not the tree walk.
        """
        validated_root = self.validator.validate_safe_path(root)
        stat = os.stat(validated_root)
        identity = (str(validated_root), stat.st_dev, stat.st_ino)
        record = self._cache_generations.get(root)
        if (
            record is not None
            and root not in self._cache_generations_stale
            and record.root_identity == identity
            and self._cache_sidecar_matches(root, record)
        ):
            fingerprint, entry_count = self._cache_tree_fingerprint(root)
            if fingerprint == record.fingerprint and entry_count == record.entry_count:
                return
        if root == self.engine_cache:
            self._binary_ready = False
        for item in root.rglob("*"):
            self.validator.validate_safe_path(item)
        fingerprint, entry_count = self._cache_tree_fingerprint(root)
        generation = self._next_cache_generation(root, record)
        sealed = _CacheGeneration(
            root_identity=identity,
            generation=generation,
            fingerprint=fingerprint,
            entry_count=entry_count,
        )
        self._write_cache_sidecar(root, sealed)
        self._cache_generations[root] = sealed
        self._cache_generations_stale.discard(root)

    def _next_cache_generation(
        self, root: Path, record: _CacheGeneration | None
    ) -> int:
        """Generation numbers stay monotonic across process restarts: a
        fresh process continues from the sidecar it finds on disk instead
        of restarting at 1 and overwriting the previous seal's number."""
        candidates = [0]
        if record is not None:
            candidates.append(record.generation)
        try:
            payload = json.loads(
                (root / CACHE_GENERATION_FILENAME).read_text(encoding="utf-8")
            )
            if isinstance(payload, dict) and isinstance(
                payload.get("generation"), int
            ):
                candidates.append(payload["generation"])
        except (OSError, ValueError):
            pass
        return max(candidates) + 1

    def _cache_sidecar_matches(self, root: Path, record: _CacheGeneration) -> bool:
        try:
            payload = json.loads(
                (root / CACHE_GENERATION_FILENAME).read_text(encoding="utf-8")
            )
        except (OSError, ValueError):
            return False
        return (
            isinstance(payload, dict)
            and payload.get("generation") == record.generation
            and payload.get("fingerprint") == record.fingerprint
            and payload.get("entry_count") == record.entry_count
        )

    def _write_cache_sidecar(self, root: Path, record: _CacheGeneration) -> None:
        payload = json.dumps(
            {
                "generation": record.generation,
                "fingerprint": record.fingerprint,
                "entry_count": record.entry_count,
            },
            sort_keys=True,
        )
        # Atomic switch via the shared storage helper: the new generation
        # becomes visible in one rename, never as a half-written record.
        atomic_write_text(root / CACHE_GENERATION_FILENAME, payload)

    @staticmethod
    def _cache_tree_fingerprint(root: Path) -> tuple[str, int]:
        digest = hashlib.sha256()
        entries = []
        for item in root.rglob("*"):
            if item.name == CACHE_GENERATION_FILENAME:
                continue
            relative = item.relative_to(root).as_posix()
            if item.is_symlink():
                entries.append((relative, "link", os.readlink(item)))
            elif item.is_dir():
                entries.append((relative, "dir", ""))
            elif item.is_file():
                stat = item.stat()
                entries.append(
                    (relative, "file", f"{stat.st_size}:{stat.st_mtime_ns}")
                )
            else:
                entries.append((relative, "other", ""))
        for relative, kind, detail in sorted(entries):
            digest.update(f"{relative}\0{kind}\0{detail}\n".encode())
        return digest.hexdigest(), len(entries)

    async def cleanup_orphan_helpers(self) -> None:
        """Reap prior coordinator helpers once, under the startup coordinator lock.

        Never call from periodic reconciliation: a live installer may be running.
        All candidates are validated before removing any container.
        """
        await asyncio.to_thread(self._cleanup_orphan_helpers)
        await asyncio.to_thread(self._cleanup_orphan_policy_agents)

    def _owns_deployment(self, labels: dict[str, Any]) -> bool:
        """Deployment ownership test (A59/AC-021, strict t069).

        A resource belongs to this Supervisor only when its
        ``com.cbrowser.instance-id`` label carries the same deployment
        instance id. Missing or mismatched labels mean "not ours":
        skip, never claim, never delete. An unconfigured Supervisor
        owns nothing — configuration is required at startup
        (``run_supervisor``), so this state must never arise in
        production.
        """
        if not self.deployment_instance_id:
            return False
        return labels.get("com.cbrowser.instance-id") == self.deployment_instance_id

    def _cleanup_orphan_helpers(self) -> None:
        candidates = self.client.containers.list(
            all=True,
            filters={
                "label": [
                    f"com.cbrowser.prefix={self.resource_prefix}",
                    "com.cbrowser.managed-by=supervisor",
                ]
            },
        )
        owned = []
        for container in candidates:
            labels = container.labels or {}
            role = labels.get("com.cbrowser.role")
            if role not in {"cache-init", "network-policy", "x11-permissions"}:
                continue
            name_role = {
                "cache-init": "cache",
                "network-policy": "policy",
                "x11-permissions": "x11",
            }[role]
            if (
                labels.get("com.cbrowser.prefix") != self.resource_prefix
                or labels.get("com.cbrowser.managed-by") != "supervisor"
                or not self._owns_deployment(labels)
                or not re.fullmatch(
                    re.escape(f"{self.resource_prefix}-{name_role}-") + r"[0-9a-f]{12}",
                    container.name,
                )
            ):
                logger.warning(
                    "Orphan helper identity mismatch retained: role=%s",
                    role,
                )
                continue
            owned.append(container)
        for container in owned:
            try:
                container.remove(force=True)
            except NotFound:
                pass

    async def ensure_runtime_cache(self, need_geoip: bool) -> None:
        try:
            enforce_pinned_engine_env(
                os.environ,
                expected_build=self.engine_build,
                expected_binary_sha256=self.expected_binary_sha256,
            )
        except EngineArtifactError as exc:
            raise DockerSandboxError(
                f"Engine artifact pinning check failed: {exc}"
            ) from None
        async with self._cache_lock:
            if self._binary_ready and (not need_geoip or self._geoip_ready):
                return
            await asyncio.to_thread(self._initialize_cache, need_geoip)
            # Initialization may have rewritten the trees: the sealed
            # generations no longer describe them, so the next validation
            # is a full one and seals a new generation.
            self._cache_generations_stale.update(
                (self.engine_cache, self.geoip_cache)
            )
            self._validate_cache_paths()
            self._binary_ready = True
            self._geoip_ready = self._geoip_ready or need_geoip

    def _initialize_cache(self, need_geoip: bool) -> None:
        try:
            enforce_pinned_engine_env(
                os.environ,
                expected_build=self.engine_build,
                expected_binary_sha256=self.expected_binary_sha256,
            )
        except EngineArtifactError as exc:
            raise DockerSandboxError(
                f"Engine artifact pinning check failed: {exc}"
            ) from None
        # Only the initializer receives writable cache mounts. Runtime consumers
        # see the completed cache read-only, including GeoIP data.
        (self.engine_cache / "geoip").mkdir(exist_ok=True)
        run_id = uuid.uuid4().hex
        marker_name = f"cache_init_{run_id}.json"
        marker = self.engine_cache / marker_name
        script = """import json, os
from pathlib import Path
from cbrowser.engine_artifacts import (
    detect_auto_update_markers,
    enforce_pinned_engine_env,
    verify_extracted_engine_cache,
    verify_wrapper_package,
)
from cloakbrowser.download import ensure_binary

cache_dir = Path('/data/engine-cache')
pinned_build = os.environ['CBROWSER_ENGINE_BUILD']
enforce_pinned_engine_env(
    os.environ,
    expected_build=pinned_build,
    expected_binary_sha256=os.environ.get('CBROWSER_ENGINE_BINARY_SHA256'),
)
verify_wrapper_package()
if detect_auto_update_markers(cache_dir):
    raise RuntimeError('Forbidden auto-update marker present in engine cache')
binary = Path(ensure_binary(browser_version=pinned_build))
if not binary.is_file():
    raise RuntimeError('Browser binary initialization did not complete')
verify_extracted_engine_cache(cache_dir, engine_build=pinned_build, run_version_probe=True)
if os.environ['CBROWSER_INIT_GEOIP'] == '1':
    from cloakbrowser.geoip import _ensure_geoip_db
    database = _ensure_geoip_db()
    if database is None or not database.is_file():
        raise RuntimeError('GeoIP initialization did not complete')
path = cache_dir / os.environ['CBROWSER_INIT_MARKER']
with path.open('w') as output:
    json.dump({'run_id':os.environ['CBROWSER_INIT_RUN_ID']},output)
    output.flush()
    os.fsync(output.fileno())
"""
        helper = None
        try:
            helper = self.client.containers.run(
                self.browser_image,
                entrypoint="python3",
                command=["-c", script],
                name=f"{self.resource_prefix}-cache-{run_id[:12]}",
                detach=True,
                read_only=True,
                user="0:0",
                cap_drop=["ALL"],
                cap_add=["DAC_OVERRIDE", "FOWNER"],
                security_opt=["no-new-privileges:true"],
                tmpfs={"/tmp": "rw,size=512m", "/home/cbrowser": "rw,size=64m"},
                mounts=cache_init_volumes(
                    planner=self.mount_planner,
                    engine_cache=self.engine_cache,
                    geoip_cache=self.geoip_cache,
                ),
                environment=cache_init_environment(
                    need_geoip,
                    marker_name,
                    run_id,
                    engine_build=self.engine_build,
                    download_proxy=os.environ.get("CBROWSER_ENGINE_DOWNLOAD_PROXY", ""),
                ),
                labels=gate_labels(cache_init_labels(
                    self.resource_prefix,
                    deployment_id=self.deployment_instance_id,
                )),
            )
            result = helper.wait(timeout=600)
            if result.get("StatusCode") != 0:
                raise DockerSandboxError(
                    "Runtime cache initializer exited unsuccessfully"
                )
            if (
                not marker.is_file()
                or json.loads(marker.read_text()).get("run_id") != run_id
            ):
                raise DockerSandboxError("Runtime cache initializer did not complete")
        except DockerException as exc:
            raise DockerSandboxError(
                f"Runtime cache initializer failed: {docker_error_detail(exc)}"
            ) from None
        finally:
            marker.unlink(missing_ok=True)
            if helper is not None:
                helper.remove(force=True)
        self._apply_cache_permissions()

    def _apply_cache_permissions(self) -> None:
        """Give the read-only runtime user access without world-writable modes."""
        for root in (self.engine_cache, self.geoip_cache):
            for path in [root, *root.rglob("*")]:
                if path.is_symlink():
                    continue
                if self.manage_ownership:
                    stat = path.stat()
                    if (
                        stat.st_uid != self.runtime_uid
                        or stat.st_gid != self.runtime_gid
                    ):
                        try:
                            os.chown(
                                path,
                                self.runtime_uid,
                                self.runtime_gid,
                                follow_symlinks=False,
                            )
                        except OSError as exc:
                            raise DockerSandboxError(
                                "Cannot assign runtime cache ownership: "
                                f"{type(exc).__name__}"
                            ) from None
                if path.is_dir() or path.stat().st_mode & 0o111:
                    mode = 0o750
                else:
                    mode = 0o640
                path.chmod(mode)

    def remember_profile_number(self, profile_id: str, number: int) -> None:
        """Record the Profile's stable display number for name derivation."""
        if number < 1:
            raise DockerSandboxError("Profile display number must be positive")
        self._profile_numbers[profile_id] = number

    def _require_profile_number(self, profile_id: str) -> int:
        number = self._profile_numbers.get(profile_id)
        if number is None:
            raise DockerSandboxError(
                "Profile display number is unknown for this sandbox"
            )
        return number

    def get_browser_container_name(self, profile_id: str) -> str:
        return (
            f"{self.resource_prefix}-{self._require_profile_number(profile_id):04d}"
            "-browser"
        )

    def get_stream_container_name(self, profile_id: str) -> str:
        return (
            f"{self.resource_prefix}-{self._require_profile_number(profile_id):04d}"
            "-stream"
        )

    def get_network_name(self, profile_id: str) -> str:
        return profile_network_name(self.resource_prefix, profile_id)

    def get_browser_network_name(self, profile_id: str) -> str:
        return browser_network_name(self.resource_prefix, profile_id)

    def prepare_profile_directories(self, profile_id: str) -> dict[str, Path]:
        profile_dir = self.validator.get_profile_data_dir(profile_id)
        runtime_dir = self.validator.get_runtime_dir(profile_id)
        events_dir = self.validator.get_events_dir(profile_id)
        exchange_dir = self.validator.get_exchange_dir(profile_id)
        upload_dir = self.validator.get_upload_dir(profile_id)
        preview_dir = self.validator.get_preview_dir(profile_id)

        for d in (
            profile_dir.parent,
            exchange_dir.parent,
            profile_dir,
            runtime_dir,
            events_dir,
            exchange_dir,
            upload_dir,
            preview_dir,
        ):
            self._secure_directory(d, 0o750)

        x11_dir = self.validator.validate_runtime_source(
            profile_id, runtime_dir / "x11", allow_create=True
        )
        pulse_dir = self.validator.validate_runtime_source(
            profile_id, runtime_dir / "pulse", allow_create=True
        )
        self._secure_directory(x11_dir, 0o750)
        self._secure_directory(pulse_dir, 0o750)

        return {
            "profile": profile_dir,
            "runtime": runtime_dir,
            "events": events_dir,
            "exchange": exchange_dir,
            "uploads": upload_dir,
            "x11": x11_dir,
            "pulse": pulse_dir,
            "preview": preview_dir,
        }

    def prepare_agent_socket_dir(
        self, profile_id: str, runtime_instance_id: str
    ) -> Path:
        try:
            if os.environ.get(AGENT_SOCKET_ROOT_ENV):
                validate_socket_deployment(
                    self.validator.socket_root, profile_id, runtime_instance_id
                )
            return prepare_socket_dir(
                self.validator.socket_root,
                profile_id,
                runtime_instance_id,
                managed_uid=self.runtime_uid if self.manage_ownership else None,
                managed_gid=self.runtime_gid if self.manage_ownership else None,
            )
        except SocketRootError as exc:
            raise DockerSandboxError(
                f"Agent socket root prepare failed: {type(exc).__name__}"
            ) from None

    def _agent_socket_environment(
        self, profile_id: str, runtime_instance_id: str
    ) -> dict[str, str]:
        root = self.validator.socket_root
        return {
            AGENT_SOCKET_ROOT_ENV: str(root),
            AGENT_SOCKET_PATH_ENV: str(
                agent_socket_path(root, profile_id, runtime_instance_id)
            ),
            "PROFILE_ID": profile_id,
            "RUNTIME_INSTANCE_ID": runtime_instance_id,
        }

    def _secure_directory(self, directory: Path, mode: int) -> None:
        """Own Profile data by the runtime UID with exact non-world modes.

        Managed deployment (the Supervisor container) must own the entries by
        uid/gid 1000; host-direct development runs keep the developer as owner
        but never fall back to globally writable modes.
        """
        directory.mkdir(parents=True, exist_ok=True)
        self._assign_runtime_ownership(directory, "Profile directory")
        os.chmod(directory, mode)

    def setup_x11_permissions(self, x11_dir: Path) -> None:
        """Fix X11 socket directory permissions with a least-privilege helper.

        The helper only chmods one mounted directory: it drops every
        capability except FOWNER (required to chmod a directory owned by the
        runtime uid), runs on a read-only rootfs with no-new-privileges, and
        is always removed — success, failure and cancellation alike.
        """
        helper = None
        try:
            helper = self.client.containers.run(
                self.browser_image,
                # Deterministic managed name so a Supervisor killed
                # mid-helper leaves an orphan the startup reaper can
                # recognize and remove (review t022_code_f006).
                name=f"{self.resource_prefix}-x11-{uuid.uuid4().hex[:12]}",
                entrypoint="chmod",
                command=["0750", "/x11"],
                mounts=[self.mount_planner.mount(x11_dir, "/x11", "rw")],
                user="0:0",
                detach=True,
                read_only=True,
                cap_drop=["ALL"],
                cap_add=["FOWNER"],
                security_opt=["no-new-privileges:true"],
                labels=gate_labels(x11_helper_labels(
                    self.resource_prefix,
                    deployment_id=self.deployment_instance_id,
                )),
            )
            result = helper.wait(timeout=30)
            if result.get("StatusCode") != 0:
                raise DockerSandboxError(
                    "X11 permission helper exited unsuccessfully"
                )
        except DockerSandboxError:
            raise
        except DockerException as exc:
            logger.error(
                "Failed to setup X11 permissions: error_type=%s detail=%s",
                type(exc).__name__,
                docker_error_detail(exc),
            )
            raise DockerSandboxError(
                f"X11 permission initialization failed: {docker_error_detail(exc)}"
            ) from None
        except Exception as exc:  # noqa: BLE001 - wait/transport errors map to the same explicit outcome
            logger.error(
                "Failed to setup X11 permissions: error_type=%s detail=%s",
                type(exc).__name__,
                docker_error_detail(exc),
            )
            raise DockerSandboxError(
                f"X11 permission initialization failed: {docker_error_detail(exc)}"
            ) from None
        finally:
            if helper is not None:
                try:
                    helper.remove(force=True)
                except Exception as exc:  # noqa: BLE001 - cleanup must never mask the helper outcome
                    logger.warning(
                        "Failed to remove X11 permission helper: error_type=%s",
                        type(exc).__name__,
                    )

    async def create_profile_network(self, profile_id: str) -> Any:
        return await asyncio.to_thread(self._ensure_media_network, profile_id)

    async def create_browser_network(self, profile_id: str) -> Any:
        return await asyncio.to_thread(
            self._ensure_network, profile_id, self.get_browser_network_name(profile_id)
        )

    def _ensure_network(self, profile_id: str, net_name: str) -> Any:
        try:
            try:
                existing = self.client.networks.get(net_name)
            except NotFound:
                existing = None
            if existing is not None:
                self._require_network_ownership(existing, net_name)
                return existing
            return self.client.networks.create(
                net_name,
                driver="bridge",
                labels=gate_labels(network_labels(
                    self.resource_prefix,
                    profile_id,
                    deployment_id=self.deployment_instance_id,
                )),
            )
        except DockerException as e:
            raise DockerSandboxError(
                f"Failed to create network {net_name}: {docker_error_detail(e)}"
            ) from e

    def _docker_call(self, fn: Any, *args: Any, **kwargs: Any) -> Any:
        """Run one Docker call in a daemon thread, bounded by timeout.

        AC-015: a Docker call that never returns (hung daemon, wedged
        socket) must fail the caller after ``network_timeout`` seconds
        instead of wedging the Supervisor. The hung call leaks one
        daemon thread -- it can never block the caller again -- and the
        caller's lock is released, so other Profiles keep starting.
        The original exception (NotFound, APIError, ...) is re-raised
        unchanged; only a timeout becomes DockerSandboxError.
        """
        outcome: dict[str, Any] = {}
        error: dict[str, BaseException] = {}

        def _run() -> None:
            try:
                outcome["value"] = fn(*args, **kwargs)
            except BaseException as exc:  # noqa: BLE001 - re-raised below
                error["error"] = exc

        thread = threading.Thread(target=_run, daemon=True)
        thread.start()
        thread.join(timeout=self.network_timeout)
        if thread.is_alive():
            raise DockerSandboxError(
                "Docker call timed out after "
                f"{self.network_timeout:g}s: "
                f"{getattr(fn, '__name__', repr(fn))}"
            )
        if "error" in error:
            raise error["error"]
        return outcome["value"]

    def _used_subnets(self) -> list[ipaddress.IPv4Network]:
        """Every subnet Docker already knows, plus host route targets."""
        used: list[ipaddress.IPv4Network] = []
        try:
            networks = self._docker_call(self.client.networks.list)
        except DockerSandboxError:
            raise
        except DockerException as e:
            raise DockerSandboxError(
                "Failed to list networks for subnet allocation: "
                f"{docker_error_detail(e)}"
            ) from e
        for network in networks:
            config = (network.attrs.get("IPAM") or {}).get("Config") or []
            for entry in config:
                subnet = entry.get("Subnet") if isinstance(entry, dict) else None
                if not subnet:
                    continue
                try:
                    parsed = ipaddress.ip_network(subnet)
                except ValueError:
                    continue
                if isinstance(parsed, ipaddress.IPv4Network):
                    used.append(parsed)
        for subnet in self._reserved_subnets:
            try:
                parsed = ipaddress.ip_network(subnet)
            except ValueError:
                continue
            if isinstance(parsed, ipaddress.IPv4Network):
                used.append(parsed)
        used.extend(host_route_networks())
        return used

    def _media_acl(self, action: str, bridge: str, *args: str) -> None:
        if not self.policy_image or not (
            self.policy_image.startswith("sha256:") or "@sha256:" in self.policy_image
        ):
            raise DockerSandboxError("Explicit immutable media ACL image is required")
        try:
            self._docker_call(
                self.client.containers.run,
                self.policy_image,
                command=[action, bridge, *args],
                entrypoint=["python3", "-m", "cbrowser.supervisor.media_egress"],
                remove=True,
                network_mode="host",
                user="0:0",
                read_only=True,
                cap_drop=["ALL"],
                cap_add=["NET_ADMIN"],
                security_opt=["no-new-privileges"],
            )
        except DockerException as exc:
            raise DockerSandboxError(
                f"Failed to {action} media ACL for {bridge}: {docker_error_detail(exc)}"
            ) from None

    def _retire_media_acl(self, network: Any) -> None:
        if plan_from_labels(network.attrs.get("Labels")) is not None:
            bridge = self._media_bridge_from_network(network)
            if bridge:
                try:
                    self._media_acl("remove", bridge)
                except DockerSandboxError as exc:
                    # The bridge is already gone. Its ACL matches no traffic;
                    # proceed with tearing down the rest of the Profile.
                    logger.warning(
                        "Media bridge %s removed but ACL cleanup failed: %s", bridge, exc
                    )

    def restore_running_media_acls(self, gateway_port: int) -> None:
        """Reassert owned media guards once, before Supervisor adopts live Streams."""
        for stream in self.scan_active_containers():
            if stream["role"] != "stream" or stream["status"] != "running":
                continue
            try:
                container = self.client.containers.get(stream["id"])
                media = self.inspect_media_network(stream["profile_id"])
                bridge = media["bridge"]
                plan = media["plan"]
                if bridge is None:
                    # Legacy topology remains subject to versioned reconciliation.
                    continue
                if not media["conforms"] or media["endpoints"].get(container.id) != plan.stream_endpoint:
                    raise DockerSandboxError("Existing Stream has an invalid media endpoint")
                bindings = container.attrs.get("NetworkSettings", {}).get("Ports") or {}
                if len(bindings) != 1:
                    raise DockerSandboxError("Existing Stream has invalid media port bindings")
                key, addresses = next(iter(bindings.items()))
                port, separator, protocol = key.partition("/")
                if not (separator and protocol == "udp" and port.isdecimal() and
                        addresses == [{"HostIp": "127.0.0.1", "HostPort": port}]):
                    raise DockerSandboxError("Existing Stream media is not published on loopback")
                self._media_acl("apply", bridge, plan.stream_endpoint, plan.gateway_endpoint,
                                str(gateway_port), port)
            except NotFound:
                continue
            except DockerSandboxError as exc:
                logger.error("Stopping Stream %s without a confirmed media ACL: %s", stream["id"], exc)
                try:
                    container.stop(timeout=2)
                except NotFound:
                    pass

    @staticmethod
    def _media_bridge_from_network(network: Any) -> str | None:
        bridge = (network.attrs.get("Options") or {}).get(BRIDGE_OPTION)
        if not isinstance(bridge, str):
            return None
        try:
            table_name(bridge)
        except ValueError:
            return None
        return bridge

    def _ensure_media_network(self, profile_id: str) -> Any:
        """Create the Profile media network with the fixed-endpoint spec.

        Existing networks are returned as-is; conformance is a separate
        inspection (reconcile migrates non-conforming networks by
        rebuild). New networks always get an allocated explicit subnet:
        allocation failure is explicit, never an auto-subnet fallback.
        A routable bridge preserves Docker's loopback UDP publishing.
        Stream startup requires the daemon-side ACL for this bridge.

        AC-015: the allocation lock guards only the get+allocate+reserve
        phase. The Docker create runs outside it, bounded by
        ``network_timeout`` via ``_docker_call``, so a hung create fails
        this caller instead of stalling every Profile's network setup.
        A create conflict is an error, never a retry: exactly one
        create attempt is made, and its reservation is discarded on any
        failure. The same Profile is never created concurrently in
        production -- the core holds the per-profile lock across its
        start path -- so a name conflict here means a genuine conflict.
        """
        net_name = self.get_network_name(profile_id)
        try:
            with self._media_network_lock:
                try:
                    existing = self._docker_call(self.client.networks.get, net_name)
                except NotFound:
                    existing = None
                if existing is not None:
                    self._require_network_ownership(existing, net_name)
                    return existing
                try:
                    plan = self.media_allocator.allocate(self._used_subnets())
                except MediaPoolExhaustedError as e:
                    raise DockerSandboxError(str(e)) from e
                self._reserved_subnets.add(plan.subnet)
            ipam = docker.types.IPAMConfig(
                pool_configs=[
                    docker.types.IPAMPool(
                        subnet=plan.subnet, iprange=plan.ip_range
                    )
                ]
            )
            try:
                created = self._docker_call(
                    self.client.networks.create,
                    net_name,
                    driver="bridge",
                    internal=False,
                    enable_ipv6=False,
                    options={BRIDGE_OPTION: bridge_name(uuid.uuid4().hex[:13])},
                    ipam=ipam,
                    labels=gate_labels(media_network_labels(
                        network_labels(
                            self.resource_prefix,
                            profile_id,
                            deployment_id=self.deployment_instance_id,
                        ),
                        plan,
                    )),
                )
            except Exception:
                with self._media_network_lock:
                    self._reserved_subnets.discard(plan.subnet)
                raise
            # The network now exists in Docker's list, so the reservation
            # is no longer needed: only in-flight creates stay reserved.
            with self._media_network_lock:
                self._reserved_subnets.discard(plan.subnet)
            return created
        except DockerSandboxError:
            raise
        except DockerException as e:
            raise DockerSandboxError(
                f"Failed to create network {net_name}: {docker_error_detail(e)}"
            ) from e

    def inspect_media_network(self, profile_id: str) -> dict[str, Any]:
        """Conformance snapshot of the Profile media network.

        ``conforms`` requires the recorded plan labels, a live IPAM
        config that matches them and the owned ACL bridge shape. Legacy
        or inconsistent networks are reported for replacement.
        """
        net_name = self.get_network_name(profile_id)
        result: dict[str, Any] = {
            "exists": False,
            "conforms": False,
            "plan": None,
            "bridge": None,
            "gateway_attached_id": None,
            "gateway_ip": None,
            "endpoints": {},
        }
        try:
            network = self.client.networks.get(net_name)
        except NotFound:
            return result
        except DockerException as e:
            raise DockerSandboxError(
                f"Failed to inspect network {net_name}: {docker_error_detail(e)}"
            ) from e
        self._require_network_ownership(network, net_name)
        network.reload()
        result["exists"] = True
        plan = plan_from_labels(network.attrs.get("Labels") or {})
        ipam_entries = (network.attrs.get("IPAM") or {}).get("Config") or []
        ipam_matches = plan is not None and any(
            isinstance(entry, dict)
            and entry.get("Subnet") == plan.subnet
            and entry.get("IPRange") == plan.ip_range
            for entry in ipam_entries
        )
        endpoints: dict[str, str] = {}
        for container_id, info in (
            network.attrs.get("Containers") or {}
        ).items():
            if isinstance(info, dict):
                endpoints[container_id] = (info.get("IPv4Address") or "").split(
                    "/"
                )[0]
        result["endpoints"] = endpoints
        if plan is not None:
            result["plan"] = plan
            for container_id, ip in endpoints.items():
                if ip == plan.gateway_endpoint:
                    result["gateway_attached_id"] = container_id
                    result["gateway_ip"] = ip
        result["bridge"] = self._media_bridge_from_network(network)
        result["conforms"] = bool(
            plan is not None
            and ipam_matches
            and network.attrs.get("Driver") == "bridge"
            and network.attrs.get("Internal") is False
            and network.attrs.get("EnableIPv6") is False
            and result["bridge"] is not None
        )
        return result

    def _require_network_ownership(self, network: Any, name: str) -> None:
        labels = network.attrs.get("Labels") or {}
        if network.name != name or not network_ownership_matches(
            labels,
            deployment_id=self.deployment_instance_id,
        ):
            raise DockerSandboxError("Docker network ownership mismatch")

    def _validate_infra_container(self, container_id: str, expected_role: str) -> Any:
        if not container_id or not isinstance(container_id, str):
            raise DockerSandboxError(
                f"Explicit {expected_role} container ID is required"
            )
        try:
            container = self.client.containers.get(container_id)
        except NotFound:
            raise DockerSandboxError(
                f"Infrastructure container {container_id} not found"
            ) from None
        except DockerException as e:
            raise DockerSandboxError(
                f"Failed to inspect infrastructure container {container_id}: {docker_error_detail(e)}"
            ) from e

        labels = container.labels or {}
        if container.status != "running":
            raise DockerSandboxError("Infrastructure container is not running")
        if labels.get("com.cbrowser.managed-by") != "supervisor":
            raise DockerSandboxError(
                f"Infrastructure container {container_id} not managed by supervisor"
            )
        if labels.get("com.cbrowser.prefix") != self.resource_prefix:
            raise DockerSandboxError(
                f"Infrastructure container {container_id} prefix mismatch: "
                f"{labels.get('com.cbrowser.prefix')} != {self.resource_prefix}"
            )
        if labels.get("com.cbrowser.role") != expected_role:
            raise DockerSandboxError(
                f"Infrastructure container {container_id} role mismatch: "
                f"expected {expected_role}, got {labels.get('com.cbrowser.role')}"
            )
        return container

    def _reconnect_browser_to_media_network(
        self, network: Any, profile_id: str
    ) -> None:
        """Ensure the running Browser is attached to the rebuilt media net."""
        list_containers = getattr(self.client.containers, "list", None)
        if not callable(list_containers):
            # Narrow unit doubles model reconnect through the endpoint list.
            return
        try:
            containers = list_containers(
                all=True,
                filters={"label": f"com.cbrowser.profile-id={profile_id}"},
            )
        except DockerException as exc:
            raise DockerSandboxError(
                f"Failed to locate Browser for media rebuild: {docker_error_detail(exc)}"
            ) from exc
        try:
            network.reload()
        except DockerException as exc:
            raise DockerSandboxError(
                f"Failed to refresh media network: {docker_error_detail(exc)}"
            ) from exc
        connected = set((network.attrs.get("Containers") or {}).keys())
        for container in containers:
            labels = container.labels or {}
            if (
                labels.get("com.cbrowser.prefix") == self.resource_prefix
                and labels.get("com.cbrowser.managed-by") == "supervisor"
                and labels.get("com.cbrowser.role") == "browser"
                and container.status == "running"
                and container.id not in connected
            ):
                try:
                    network.connect(container)
                    connected.add(container.id)
                except DockerException as exc:
                    raise DockerSandboxError(
                        "Failed to reconnect Browser to media network: "
                        f"{docker_error_detail(exc)}"
                    ) from exc

    def rebuild_media_network(self, profile_id: str) -> Any:
        """Rebuild a nonconformant media network around live containers.

        Docker refuses to remove a network with active endpoints, so
        every verified endpoint is disconnected first and the
        Browser is reconnected afterwards, preserving pages and Profile
        data. Stream must be stopped first so it can't reconnect without
        its new egress ACL. An unknown endpoint aborts the
        rebuild before anything is detached. The Gateway is not
        reconnected here — the caller re-attaches it at the new plan's
        fixed endpoint.
        """
        net_name = self.get_network_name(profile_id)
        try:
            net = self.client.networks.get(net_name)
        except NotFound:
            new_net = self._ensure_media_network(profile_id)
            # A missing network loses the Browser endpoint too. Reconnect the
            # running Browser; the caller re-attaches the Gateway at the
            # fixed endpoint. Unknown endpoints are never guessed.
            self._reconnect_browser_to_media_network(new_net, profile_id)
            return new_net
        except DockerException as e:
            raise DockerSandboxError(
                f"Failed to get network {net_name}: {docker_error_detail(e)}"
            ) from e
        self._require_network_ownership(net, net_name)
        net.reload()
        endpoints: list[Any] = []
        for container_id in list((net.attrs.get("Containers") or {}).keys()):
            try:
                container = self.client.containers.get(container_id)
            except DockerException as e:
                raise DockerSandboxError(
                    f"Failed to inspect endpoint container {container_id} "
                    f"in network {net_name}: {docker_error_detail(e)}"
                ) from e
            labels = container.labels or {}
            if (
                labels.get("com.cbrowser.prefix") != self.resource_prefix
                or labels.get("com.cbrowser.managed-by") != "supervisor"
                or labels.get("com.cbrowser.role")
                not in {"browser", "stream", "gateway"}
            ):
                raise DockerSandboxError(
                    f"Unknown endpoint container {container.name} "
                    f"({container_id}) in network {net_name}"
                )
            if labels.get("com.cbrowser.role") == "stream":
                raise DockerSandboxError("Cannot rebuild the media bridge while Stream is attached")
            endpoints.append(container)
        for container in endpoints:
            try:
                net.disconnect(container)
            except DockerException as e:
                raise DockerSandboxError(
                    f"Failed to disconnect {container.name} from "
                    f"{net_name}: {docker_error_detail(e)}"
                ) from e
        try:
            net.remove()
        except DockerException as e:
            for container in endpoints:
                try:
                    net.connect(container)
                except DockerException:
                    pass
            raise DockerSandboxError(
                f"Failed to remove network {net_name}: {docker_error_detail(e)}"
            ) from e
        self._retire_media_acl(net)
        new_net = self._ensure_media_network(profile_id)
        for container in endpoints:
            if (container.labels or {}).get("com.cbrowser.role") == "gateway":
                continue
            try:
                new_net.connect(container)
            except DockerException as e:
                raise DockerSandboxError(
                    f"Failed to reconnect {container.name} to "
                    f"{net_name}: {docker_error_detail(e)}"
                ) from e
        self._reconnect_browser_to_media_network(new_net, profile_id)
        return new_net

    def attach_profile_infrastructure(
        self,
        profile_id: str,
        gateway_container_id: str | None,
        gateway_port: int = DEFAULT_GATEWAY_PORT,
    ) -> dict[str, Any]:
        net_name = self.get_network_name(profile_id)
        try:
            net = self.client.networks.get(net_name)
        except NotFound:
            raise DockerSandboxError(f"Profile network {net_name} not found") from None
        except DockerException as e:
            raise DockerSandboxError(f"Failed to get network {net_name}: {docker_error_detail(e)}") from e

        self._require_network_ownership(net, net_name)

        gw = (
            self._validate_infra_container(gateway_container_id, "gateway")
            if gateway_container_id
            else None
        )

        newly_connected: list[Any] = []
        try:
            net.reload()
            connected_containers = net.attrs.get("Containers") or {}
            plan = plan_from_labels(net.attrs.get("Labels") or {})

            targets = [c for c in (gw,) if c is not None]
            for container in targets:
                if plan is not None:
                    # Fixed-endpoint spec: the endpoint must be free or
                    # already held by this Gateway; a different holder is
                    # an explicit conflict, never a silent renumber.
                    for other_id, info in connected_containers.items():
                        other_ip = (
                            (info.get("IPv4Address") or "").split("/")[0]
                            if isinstance(info, dict)
                            else ""
                        )
                        if other_ip == plan.gateway_endpoint and other_id != container.id:
                            raise DockerSandboxError(
                                "Gateway fixed endpoint is held by another "
                                f"container on {net_name}"
                            )
                    current_ip = None
                    if container.id in connected_containers:
                        current_ip = (
                            connected_containers[container.id].get(
                                "IPv4Address"
                            )
                            or ""
                        ).split("/")[0]
                    if current_ip == plan.gateway_endpoint:
                        continue
                    if container.id in connected_containers:
                        # Attached at a drifted address: re-attach at the
                        # fixed endpoint (infra container, safe to move).
                        net.disconnect(container)
                        net.reload()
                        connected_containers = net.attrs.get("Containers") or {}
                    net.connect(
                        container, ipv4_address=plan.gateway_endpoint
                    )
                    newly_connected.append(container)
                    net.reload()
                    connected_containers = net.attrs.get("Containers") or {}
                    continue
                if container.id not in connected_containers:
                    net.connect(container)
                    newly_connected.append(container)
                    net.reload()
                    connected_containers = net.attrs.get("Containers") or {}

            if gw:
                gw.reload()
            gw_ip = None
            if gw:
                gw_networks = gw.attrs.get("NetworkSettings", {}).get("Networks", {})
                gw_ip = gw_networks.get(net_name, {}).get("IPAddress")
                if not gw_ip:
                    net.reload()
                    c_map = net.attrs.get("Containers") or {}
                    if gw.id in c_map:
                        gw_ip = c_map[gw.id].get("IPv4Address", "").split("/")[0]

                if not gw_ip:
                    raise DockerSandboxError(
                        f"Failed to allocate or retrieve IPv4 address for "
                        f"gateway on {net_name}"
                    )
                if plan is not None and gw_ip != plan.gateway_endpoint:
                    raise DockerSandboxError(
                        "Gateway address does not match the fixed endpoint "
                        f"for {net_name}"
                    )

            result: dict[str, Any] = {}
            if gw_ip:
                result["gateway_ip"] = gw_ip
                result["gateway_url"] = f"ws://{gw_ip}:{gateway_port}"
            return result
        except Exception as exc:
            for c in newly_connected:
                try:
                    net.disconnect(c)
                except Exception as disconnect_exc:  # noqa: BLE001 - rollback disconnect failure logged before raising primary error
                    logger.debug(
                        "Rollback disconnect failed: %s",
                        type(disconnect_exc).__name__,
                    )
            if isinstance(exc, DockerSandboxError):
                raise
            raise DockerSandboxError(
                f"Infrastructure attachment failed on {net_name}: {docker_error_detail(exc)}"
            ) from exc

    def disconnect_profile_infrastructure(
        self,
        profile_id: str,
        gateway_container_id: str | None = None,
    ) -> None:
        net_name = self.get_network_name(profile_id)
        try:
            net = self.client.networks.get(net_name)
        except NotFound:
            return
        except DockerException as e:
            raise DockerSandboxError(f"Failed to get network {net_name}: {docker_error_detail(e)}") from e

        self._require_network_ownership(net, net_name)
        net.reload()
        connected = net.attrs.get("Containers") or {}

        targets = []
        if gateway_container_id:
            targets.append(
                self._validate_infra_container(gateway_container_id, "gateway")
            )
        if not targets:
            for cid in list(connected.keys()):
                try:
                    c = self.client.containers.get(cid)
                    labels = c.labels or {}
                    if (
                        labels.get("com.cbrowser.prefix") == self.resource_prefix
                        and labels.get("com.cbrowser.managed-by") == "supervisor"
                        and labels.get("com.cbrowser.role") == "gateway"
                    ):
                        targets.append(c)
                except DockerException:
                    pass

        for c in targets:
            if c.id in connected:
                try:
                    net.disconnect(c)
                except DockerException as e:
                    raise DockerSandboxError(
                        f"Failed to disconnect {c.id} from {net_name}: {docker_error_detail(e)}"
                    ) from e

    def _configured_asset_mounts(self, cfg: Any) -> list[dict[str, str]]:
        if not isinstance(cfg, dict):
            return []
        asset_mounts: list[dict[str, str]] = []
        font_set_id = cfg.get("font_set_id")
        if isinstance(font_set_id, str) and font_set_id:
            # t075: the mount is built at the volume_spec boundary
            # from the planner's configured fonts root. A bound
            # set that is missing or malformed fails container
            # creation here — it is never silently skipped.
            asset_mounts.append(
                font_set_mount(
                    planner=self.mount_planner,
                    platform=cfg.get("fingerprint_platform", "windows"),
                    font_set_id=font_set_id,
                )
            )
        if bool(cfg.get("allow_extensions")) and isinstance(cfg.get("extension_ids"), list):
            for asset_id in cfg["extension_ids"]:
                if isinstance(asset_id, str) and asset_id:
                    asset_mounts.append(
                        extension_mount(
                            planner=self.mount_planner,
                            asset_id=asset_id,
                        )
                    )
        return asset_mounts

    async def start_browser_container(
        self,
        profile_id: str,
        runtime_instance_id: str,
        snapshot_json_path: Path,
        display: str = ":99",
    ) -> Any:
        b_name = self.get_browser_container_name(profile_id)
        net_name = self.get_browser_network_name(profile_id)
        await self.create_browser_network(profile_id)
        dirs = self.prepare_profile_directories(profile_id)
        snapshot_json_path = self.validator.validate_runtime_source(
            profile_id, snapshot_json_path
        )
        snapshot = json.loads(snapshot_json_path.read_text(encoding="utf-8"))
        await self.ensure_runtime_cache(snapshot.get("config", {}).get("geoip", True))
        await asyncio.to_thread(self.setup_x11_permissions, dirs["x11"])

        target_snap = dirs["runtime"] / "snapshot.json"
        if snapshot_json_path != target_snap:
            atomic_write_text(
                target_snap, snapshot_json_path.read_text(encoding="utf-8"), mode=0o600
            )
            if self.manage_ownership:
                os.chown(target_snap, self.runtime_uid, self.runtime_gid)

        await asyncio.to_thread(self.cleanup_container_by_name, b_name)

        # The prior owned Browser has been removed. Chromium's singleton links
        # refer to its old hostname/PID and cannot be reused in a new container.
        # Unlink the entries themselves; never follow a stale socket/cookie link.
        for filename in SINGLETON_LOCK_NAMES:
            lock_path = dirs["profile"] / filename
            if lock_path.is_symlink() or lock_path.exists():
                lock_path.unlink()

        gate = self._prepare_policy_gate(profile_id, runtime_instance_id, "browser")
        self._validate_cache_paths()
        creds_file = (
            self.validator.get_secret_dir(profile_id) / PROXY_CREDENTIALS_FILENAME
        )
        has_proxy = isinstance(snapshot.get("config"), dict) and bool(
            snapshot["config"].get("proxy_id")
        )
        mounts = browser_volumes(
            planner=self.mount_planner,
            profile_id=profile_id,
            dirs=dirs,
            gate=gate,
            engine_cache=self.engine_cache,
            geoip_cache=self.geoip_cache,
            credentials_path=creds_file if has_proxy else None,
        )
        socket_dir = self.prepare_agent_socket_dir(profile_id, runtime_instance_id)
        mounts.append(
            self.mount_planner.mount(socket_dir, str(socket_dir), "rw")
        )
        mounts.extend(self._configured_asset_mounts(snapshot.get("config")))
        # The Browser connects directly to the upstream proxy via SDK ``proxy=``:
        # the credentials file (Profile secret dir) is mounted read-only into
        # the Browser. The egress plan derives both host-gateway injection and
        # the strict OUTPUT DROP allowlist from the same model.
        egress_plan = derive_supervisor_egress_plan(
            has_proxy=has_proxy, creds_path=creds_file
        )
        upstream_url = egress_plan.upstream_url
        upstream_host = urlsplit(upstream_url).hostname if upstream_url else None
        extra_hosts = (
            {HOST_GATEWAY_HOSTNAME: "host-gateway"}
            if upstream_host == HOST_GATEWAY_HOSTNAME
            else None
        )
        command = browser_command(
            profile_id,
            runtime_instance_id,
            display,
            engine_build=self.engine_build,
        )

        try:
            container = await asyncio.to_thread(
                self.client.containers.run,
                self.browser_image,
                command=command,
                entrypoint=self._gated_entrypoint(runtime_instance_id, "browser"),
                name=b_name,
                detach=True,
                user="1000:1000",
                read_only=True,
                cap_drop=["ALL"],
                security_opt=["no-new-privileges"],
                ipc_mode="shareable",
                shm_size="512m",
                mem_limit=self.sandbox_mem_limit,
                memswap_limit=self.sandbox_memswap_limit,
                pids_limit=self.sandbox_pids_limit,
                network=net_name,
                extra_hosts=extra_hosts,
                restart_policy={"Name": "no"},
                tmpfs={
                    "/tmp": "rw,exec,nosuid,nodev,size=512m",
                    "/home/cbrowser": "rw,mode=0755,size=64m",
                },
                mounts=mounts,
                environment=self._agent_socket_environment(
                    profile_id, runtime_instance_id
                ),
                labels=gate_labels(browser_labels(
                    self.resource_prefix,
                    profile_id,
                    snapshot["version"],
                    self._require_profile_number(profile_id),
                    deployment_id=self.deployment_instance_id,
                )),
            )
            await asyncio.to_thread(
                self.ensure_policy_agent,
                container,
                profile_id=profile_id,
                instance_id=runtime_instance_id,
                config_version=snapshot["version"],
                role="browser",
            )
            browser_policy = await asyncio.to_thread(
                self._policy_from_egress_plan,
                container,
                egress_plan,
                for_install=True,
            )
            await asyncio.to_thread(
                self._install_network_policy,
                container,
                browser_policy,
                gate,
                runtime_instance_id,
                "browser",
                profile_id=profile_id,
                config_version=snapshot["version"],
            )
            return container
        except DockerException as e:
            detail = docker_error_detail(e)
            if upstream_host == HOST_GATEWAY_HOSTNAME and (
                "host-gateway" in detail.lower()
                or "extra_hosts" in detail.lower()
            ):
                raise LoopbackMappingError(
                    "Loopback proxy mapping failed: the Docker daemon could "
                    "not map host.docker.internal to the host gateway, so "
                    "the Browser cannot reach the host-local proxy at "
                    f"{redact(upstream_url)}. Use a Docker daemon that supports "
                    "host-gateway extra hosts (Docker 20.10+ / OrbStack), "
                    "or move the proxy to a non-loopback address."
                ) from e
            raise DockerSandboxError(
                f"Failed to run browser container {b_name}: {detail}"
            ) from e

    def _bound_snapshot_geometry(
        self, profile_id: str, snapshot_json_path: Path | None
    ) -> tuple[int | None, int | None]:
        if snapshot_json_path is None:
            return None, None
        try:
            snapshot_path = self.validator.validate_runtime_source(
                profile_id, snapshot_json_path
            )
            snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, PathSecurityError) as exc:
            raise DockerSandboxError(
                f"Bound config snapshot is missing or invalid: {type(exc).__name__}"
            ) from None
        config = snapshot.get("config")
        if not isinstance(config, dict):
            raise DockerSandboxError(
                "Bound config snapshot lacks a config object for screen geometry"
            )
        width = config.get("screen_width")
        height = config.get("screen_height")
        for name, value in (("screen_width", width), ("screen_height", height)):
            if type(value) is not int or not 100 <= value <= 10000:
                raise DockerSandboxError(
                    f"Bound config snapshot {name} is missing or invalid"
                )
        return width, height

    async def start_stream_container(
        self,
        profile_id: str,
        runtime_instance_id: str,
        browser_container_name: str,
        udp_mux_port: int,
        gateway_url: str | None = None,
        agent_secret_path: Path | None = None,
        display: str = ":99",
        selkies_tokens_path: Path | None = None,
        snapshot_json_path: Path | None = None,
        gateway_port: int = DEFAULT_GATEWAY_PORT,
    ) -> Any:
        endpoint = GatewayEndpoint.from_url(
            gateway_url or GatewayEndpoint(port=gateway_port).ws_url
        )
        if endpoint.port != gateway_port:
            raise DockerSandboxError(
                "Gateway URL port does not match the configured Gateway port"
            )
        resolved_gateway_url = gateway_url or endpoint.ws_url
        if agent_secret_path is None or not agent_secret_path.is_file():
            raise DockerSandboxError(
                "Explicit Stream Agent credential file is required"
            )
        if selkies_tokens_path is None or not selkies_tokens_path.is_file():
            raise DockerSandboxError(
                "Explicit Stream Selkies token credential file is required"
            )
        secret_file = self.validator.validate_secret_source(
            profile_id, agent_secret_path
        )
        if (secret_file.stat().st_mode & 0o077) != 0:
            raise DockerSandboxError(
                "Stream Agent credential file must have 0600 permissions"
            )
        token_stat = selkies_tokens_path.stat()
        if (token_stat.st_mode & 0o077) != 0:
            raise DockerSandboxError(
                "Stream Selkies token credential file must have 0600 permissions"
            )
        screen_width, screen_height = self._bound_snapshot_geometry(
            profile_id, snapshot_json_path
        )
        s_name = self.get_stream_container_name(profile_id)
        net_name = self.get_network_name(profile_id)
        dirs = self.prepare_profile_directories(profile_id)
        x11_socket = self.validator.validate_runtime_source(
            profile_id, dirs["x11"] / "X99"
        )
        xauth_file = self.validator.validate_runtime_source(
            profile_id, dirs["runtime"] / "Xauthority"
        )
        pulse_dir = dirs["pulse"]

        b_inspect = await asyncio.to_thread(
            self.client.api.inspect_container, browser_container_name
        )
        browser_hostname = b_inspect.get("Config", {}).get("Hostname", "")

        await asyncio.to_thread(self.cleanup_container_by_name, s_name)

        selkies_file = self.validator.validate_secret_source(
            profile_id, selkies_tokens_path
        )

        mounts = stream_volumes(
            planner=self.mount_planner,
            x11_socket=x11_socket,
            xauth_file=xauth_file,
            pulse_dir=pulse_dir,
            secret_file=secret_file,
            selkies_file=selkies_file,
        )
        parsed_version = _parse_config_version(
            b_inspect.get("Config", {}).get("Labels", {}).get(
                "com.cbrowser.config-version"
            )
        )
        if parsed_version is None:
            raise DockerSandboxError(
                "Browser container config-version label is unusable"
            )
        config_version = str(parsed_version)
        clipboard_sync = True
        if snapshot_json_path is not None:
            try:
                snapshot_path = self.validator.validate_runtime_source(
                    profile_id, snapshot_json_path
                )
                parsed_snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
                config = (
                    parsed_snapshot.get("config")
                    if isinstance(parsed_snapshot, dict)
                    else None
                )
                clipboard_sync = (
                    bool(config.get("clipboard_sync", True))
                    if isinstance(config, dict)
                    else False
                )
            except (OSError, ValueError, PathSecurityError) as exc:
                logger.warning(
                    "Stream snapshot clipboard_sync unavailable: "
                    "profile=%s error_type=%s",
                    profile_id,
                    type(exc).__name__,
                )
                clipboard_sync = False
        env = stream_environment(
            display=display,
            profile_id=profile_id,
            runtime_instance_id=runtime_instance_id,
            gateway_url=resolved_gateway_url,
            config_version=config_version,
            udp_mux_port=udp_mux_port,
            screen_width=screen_width,
            screen_height=screen_height,
            clipboard_sync=clipboard_sync,
            build_id=os.environ.get("CBROWSER_BUILD_ID") or None,
        )
        env.update(self._agent_socket_environment(profile_id, runtime_instance_id))
        ports = stream_ports(udp_mux_port)

        try:
            media = await asyncio.to_thread(self.inspect_media_network, profile_id)
            plan = media["plan"]
            if (
                not media["conforms"]
                or plan is None
                or endpoint.host != plan.gateway_endpoint
            ):
                raise DockerSandboxError(
                    "Stream requires a conformant media bridge and fixed Gateway endpoint"
                )
            if media["gateway_ip"] != plan.gateway_endpoint:
                raise DockerSandboxError("Gateway is not attached to the media bridge")
            stream_ip = plan.stream_endpoint
            if stream_ip in media["endpoints"].values():
                raise DockerSandboxError("Stream endpoint is already in use")
            await asyncio.to_thread(
                self._media_acl,
                "apply",
                media["bridge"],
                stream_ip,
                plan.gateway_endpoint,
                str(gateway_port),
                str(udp_mux_port),
            )
            container = await asyncio.to_thread(
                self.client.containers.run,
                self.stream_image,
                name=s_name,
                detach=True,
                user="1000:1000",
                read_only=True,
                cap_drop=["ALL"],
                security_opt=["no-new-privileges"],
                hostname=browser_hostname,
                ipc_mode=f"container:{browser_container_name}",
                mem_limit=self.stream_mem_limit,
                memswap_limit=self.stream_memswap_limit,
                pids_limit=self.stream_pids_limit,
                network=net_name,
                networking_config={
                    net_name: self.client.api.create_endpoint_config(ipv4_address=stream_ip)
                },
                dns=["127.0.0.1"],
                sysctls=STREAM_SYSCTLS,
                ports=ports,
                restart_policy={"Name": "no"},
                tmpfs={"/tmp": "rw,exec,nosuid,nodev,size=256m"},
                mounts=mounts,
                environment=env,
                labels=gate_labels(stream_labels(
                    self.resource_prefix,
                    profile_id,
                    config_version,
                    self._require_profile_number(profile_id),
                    deployment_id=self.deployment_instance_id,
                )),
            )
            return container
        except Exception as exc:  # noqa: BLE001 - creation failure is owned by the creator
            # The ACL remains until the bridge is removed. If a Docker call
            # times out after creating Stream, the extant container stays fenced.
            if isinstance(exc, DockerSandboxError):
                raise
            if isinstance(exc, DockerException):
                raise DockerSandboxError(
                    f"Failed to run stream container {s_name}: "
                    f"{docker_error_detail(exc)}"
                ) from None
            raise DockerSandboxError(
                f"Failed to initialize stream container {s_name}: "
                f"{docker_error_detail(exc)}"
            ) from None

    @staticmethod
    def _stop_running_browser_before_removal(
        container: Any, role: str | None, name: str
    ) -> bool:
        if (
            role != "browser"
            or getattr(container, "status", None) != "running"
            or not callable(getattr(container, "stop", None))
        ):
            return True
        try:
            container.stop(timeout=8)
            return True
        except NotFound:
            return False
        except DockerException as stop_exc:
            logger.warning(
                "Graceful stop before removal failed for %s: error_type=%s",
                name,
                type(stop_exc).__name__,
            )
            return True

    def cleanup_container_by_name(self, name: str) -> None:
        try:
            c = self.client.containers.get(name)
            labels = c.labels or {}
            # Strict safety check: only remove container if it matches our prefix label
            profile_number = _parse_profile_number(
                labels.get("com.cbrowser.profile-number")
            )
            role = labels.get("com.cbrowser.role")
            if (
                c.name == name
                and labels.get("com.cbrowser.prefix") == self.resource_prefix
                and labels.get("com.cbrowser.managed-by") == "supervisor"
                and role in {"browser", "stream"}
                and profile_number is not None
                and name
                == f"{self.resource_prefix}-{profile_number:04d}-{role}"
            ):
                if not self._stop_running_browser_before_removal(c, role, name):
                    return
                c.remove(force=True)
                logger.info(f"Removed container {name}")
            else:
                raise DockerSandboxError("Docker container ownership mismatch")
        except NotFound:
            pass
        except DockerException as e:
            raise DockerSandboxError(
                f"Container removal failed: {type(e).__name__}"
            ) from None

    def cleanup_network_by_name(self, name: str) -> None:
        try:
            net = self.client.networks.get(name)
            self._require_network_ownership(net, name)
            net.reload()
            containers = net.attrs.get("Containers") or {}
            infra_to_disconnect = []
            for cid in list(containers.keys()):
                try:
                    c = self.client.containers.get(cid)
                except DockerException as e:
                    raise DockerSandboxError(
                        f"Failed to inspect endpoint container {cid} in "
                        f"network {name}: {docker_error_detail(e)}"
                    ) from e
                labels = c.labels or {}
                prefix = labels.get("com.cbrowser.prefix")
                managed = labels.get("com.cbrowser.managed-by")
                role = labels.get("com.cbrowser.role")
                if prefix != self.resource_prefix or managed != "supervisor":
                    raise DockerSandboxError(
                        f"Unknown endpoint container {c.name} ({cid}) in network {name}"
                    )
                if role in {"browser", "stream"}:
                    raise DockerSandboxError(
                        f"Cannot cleanup network {name}: runtime container "
                        f"{c.name} (role={role}) is still attached"
                    )
                if role == "gateway":
                    infra_to_disconnect.append(c)
                else:
                    raise DockerSandboxError(
                        f"Unauthorized container role {role} in network {name}"
                    )

            for c in infra_to_disconnect:
                try:
                    net.disconnect(c)
                except DockerException as e:
                    raise DockerSandboxError(
                        f"Failed to disconnect endpoint {c.name} from {name}: {docker_error_detail(e)}"
                    ) from e
            net.remove()
            self._retire_media_acl(net)
            logger.info(f"Removed network {name}")
        except NotFound:
            pass
        except DockerSandboxError:
            raise
        except DockerException as e:
            raise DockerSandboxError(
                f"Network removal failed: {type(e).__name__}"
            ) from None

    async def teardown_profile(self, profile_id: str) -> None:
        await asyncio.to_thread(self._teardown_profile_sync, profile_id)

    def _teardown_profile_sync(self, profile_id: str) -> None:
        s_name = self.get_stream_container_name(profile_id)
        b_name = self.get_browser_container_name(profile_id)
        net_name = self.get_network_name(profile_id)

        self._remove_policy_agents_for_profile(profile_id)

        self.cleanup_container_by_name(s_name)
        self.cleanup_container_by_name(b_name)
        self.cleanup_network_by_name(net_name)
        self.cleanup_network_by_name(self.get_browser_network_name(profile_id))

    def _validated_policy_gate_dir(
        self, container: Any, profile: str, instance: str, role: str
    ) -> Path | None:
        runtime_volume = self.mount_planner.volume("runtime")
        active_mounts = [
            mount
            for mount in (container.attrs.get("Mounts") or [])
            if mount.get("Destination") == "/run/cbrowser_policy"
        ]
        if len(active_mounts) != 1:
            return None
        active = active_mounts[0]
        if (
            active.get("Type") != "volume"
            or active.get("Name") != runtime_volume
            or active.get("RW") is not False
        ):
            return None

        host_mounts = [
            mount
            for mount in (
                container.attrs.get("HostConfig", {}).get("Mounts") or []
            )
            if mount.get("Target") == "/run/cbrowser_policy"
        ]
        if len(host_mounts) != 1:
            return None
        spec = host_mounts[0]
        if (
            spec.get("Type") != "volume"
            or spec.get("Source") != runtime_volume
            or spec.get("ReadOnly") is not True
        ):
            return None
        subpath = (spec.get("VolumeOptions") or {}).get("Subpath")
        if not isinstance(subpath, str) or "\\" in subpath:
            return None
        parts = subpath.split("/")
        if len(parts) != 4 or parts[:3] != [RUNTIME_GATES_PREFIX, profile, instance]:
            return None
        gate_name = parts[3]
        if gate_name in {".", ".."} or not gate_name.startswith(role + "_"):
            return None

        expected = (
            self.validator.data_root / "control" / "gates" / profile / instance
        )
        gate = self.validator.validate_safe_path(expected / gate_name)
        if gate.parent != expected or gate.name != gate_name:
            return None
        return gate

    def _runtime_policy_ready(self, container: Any) -> bool:
        labels = container.labels or {}
        if labels.get("com.cbrowser.network-policy") != "v1":
            return False
        profile = labels.get("com.cbrowser.profile-id")
        instance = container_runtime_instance_id(container)
        role = labels.get("com.cbrowser.role")
        if not profile or not instance or not role:
            return False
        try:
            gate = self._validated_policy_gate_dir(
                container, profile, instance, role
            )
            if gate is None:
                return False
            marker = gate / "ready.json"
            if marker.is_symlink():
                return False
            value = json.loads(marker.read_text(encoding="utf-8"))
            return value == {
                "instance_id": instance,
                "role": role,
                "status": "ready",
            }
        except (OSError, ValueError, TypeError, KeyError, PathSecurityError):
            return False

    def scan_gateway_containers(self) -> list[Any]:
        """Running containers carrying this deployment's Gateway identity.

        Gateway identity is resolved from labels on every scan (t026):
        prefix + managed-by + role=gateway. A replaced Gateway container
        (new ID) is found without any static startup parameter.
        """
        try:
            containers = self.client.containers.list(
                all=False,
                filters={"label": f"com.cbrowser.prefix={self.resource_prefix}"},
            )
        except DockerException as e:
            raise DockerSandboxError(
                f"Gateway scan failed: {type(e).__name__}"
            ) from None
        result = []
        for container in containers:
            labels = container.labels or {}
            if (
                labels.get("com.cbrowser.managed-by") == "supervisor"
                and labels.get("com.cbrowser.role") == "gateway"
                and self._owns_deployment(labels)
                and container.status == "running"
            ):
                result.append(container)
        return result

    def resolve_gateway_container_id(self) -> str | None:
        """The current Gateway container ID, or None when absent."""
        gateways = self.scan_gateway_containers()
        return gateways[0].id if gateways else None

    def browser_policy_spec(
        self, profile_id: str, container: Any
    ) -> dict[str, Any]:
        """Expected live Browser netfilter spec derived from the unified egress model."""
        creds_file = (
            self.validator.get_secret_dir(profile_id) / PROXY_CREDENTIALS_FILENAME
        )
        snapshot_file = (
            self.validator.get_runtime_dir(profile_id) / "snapshot.json"
        )
        snap_has_proxy = _snapshot_has_proxy(snapshot_file)
        has_proxy = (
            snap_has_proxy if snap_has_proxy is not None else creds_file.is_file()
        )
        return self._browser_egress_policy(
            container, has_proxy=has_proxy, creds_file=creds_file
        )

    def verify_container_policy(
        self, container: Any, policy: dict[str, Any]
    ) -> bool:
        """True only when the target's live netns rules equal the spec.

        The check runs inside the target's persistent Policy Agent and
        is attested against the applied policy revision; no container
        is created and nothing is exec'd.  An unreachable or refusing
        Agent is an adapter error, never a silent pass.
        """
        validated = NetworkPolicySpec.model_validate(policy)
        handle = self._handle_for_container(container)
        if handle is None or handle.revision < 1:
            raise DockerSandboxError(
                "Runtime network policy verification failed: policy agent unavailable"
            )
        try:
            return handle.client.inspect(validated, handle.revision)
        except PolicyAgentRejected as exc:
            raise DockerSandboxError(
                "Runtime network policy verification failed: " + exc.error_code
            ) from None
        except PolicyAgentUnavailable:
            raise DockerSandboxError(
                "Runtime network policy verification failed: agent unavailable"
            ) from None

    def fail_close_container(self, container: Any) -> None:
        """Replace the container's rules with DROP-everything (AC-005).

        Returns only when the Agent confirms the live rules are the
        fail-closed set; an unconfirmed closure raises so the caller
        can escalate to pausing the exact target.
        """
        handle = self._handle_for_container(container)
        if handle is None:
            raise DockerSandboxError(
                "Runtime fail-closed installation failed: policy agent unavailable"
            )
        try:
            confirmed = handle.client.fail_close()
        except (PolicyAgentRejected, PolicyAgentUnavailable) as exc:
            raise DockerSandboxError(
                "Runtime fail-closed installation failed"
            ) from None
        if not confirmed:
            raise DockerSandboxError(
                "Runtime fail-closed installation was not confirmed"
            )

    def reinstall_container_policy(
        self, container: Any, policy: dict[str, Any]
    ) -> None:
        """Re-apply the desired spec as a new revision through the Agent.

        Used by the Supervisor's isolation recovery: a target paused
        because its rules could not be confirmed gets the current
        desired policy reinstalled (Agent-side replace with rollback),
        after which a fresh inspection decides whether it may resume.
        """
        validated = NetworkPolicySpec.model_validate(policy)
        handle = self._handle_for_container(container)
        if handle is None:
            raise DockerSandboxError(
                "Runtime network policy reinstall failed: policy agent unavailable"
            )
        revision = handle.revision + 1
        try:
            handle.client.install(validated, revision)
        except PolicyAgentRejected as exc:
            raise DockerSandboxError(
                "Runtime network policy reinstall failed: " + exc.error_code
            ) from None
        except PolicyAgentUnavailable:
            raise DockerSandboxError(
                "Runtime network policy reinstall failed: agent unavailable"
            ) from None
        handle.spec = validated
        handle.digest = policy_spec_digest(validated)
        handle.revision = revision

    def pause_container(self, container: Any) -> None:
        """Pause one exact container (t082 security isolation)."""
        try:
            container.pause()
        except DockerException as exc:
            raise DockerSandboxError(
                "Container pause failed: " + docker_error_detail(exc)
            ) from None

    def unpause_container(self, container: Any) -> None:
        """Resume one exact container previously paused by the Supervisor."""
        try:
            container.unpause()
        except DockerException as exc:
            raise DockerSandboxError(
                "Container unpause failed: " + docker_error_detail(exc)
            ) from None

    def get_profile_containers(self, profile_id: str) -> dict[str, Any]:
        """Live Browser/Stream container objects for one Profile.

        Each role is fetched by its deterministic name; a container is
        only returned when its labels bind it to this prefix, Profile
        and role — anything else reads as missing rather than adopted.
        """
        result: dict[str, Any] = {
            "browser": None,
            "stream": None,
        }
        names = {
            "browser": self.get_browser_container_name(profile_id),
            "stream": self.get_stream_container_name(profile_id),
        }
        for role, name in names.items():
            try:
                container = self.client.containers.get(name)
            except NotFound:
                continue
            except DockerException as e:
                raise DockerSandboxError(
                    f"Failed to inspect {role} container {name}: {docker_error_detail(e)}"
                ) from e
            labels = container.labels or {}
            if (
                labels.get("com.cbrowser.prefix") != self.resource_prefix
                or labels.get("com.cbrowser.profile-id") != profile_id
                or labels.get("com.cbrowser.role") != role
            ):
                continue
            result[role] = container
        return result

    def scan_active_containers(self) -> list[dict[str, Any]]:
        try:
            containers = self.client.containers.list(
                all=True,
                filters={"label": f"com.cbrowser.prefix={self.resource_prefix}"},
            )
            result = []
            for c in containers:
                labels = c.labels or {}
                role = labels.get("com.cbrowser.role")
                if role not in {"browser", "stream"}:
                    continue
                # Scan boundary: a resource whose identity (profile label
                # or runtime configuration) or config-version label is
                # missing or malformed is rejected on its own —
                # never adopted, never bulk-deleted, and never allowed to
                # abort the scan of the remaining resources.
                profile_id = labels.get("com.cbrowser.profile-id")
                instance_id = container_runtime_instance_id(c)
                config_version = _parse_config_version(
                    labels.get("com.cbrowser.config-version")
                )
                profile_number = _parse_profile_number(
                    labels.get("com.cbrowser.profile-number")
                )
                if (
                    not isinstance(profile_id, str)
                    or not profile_id
                    or not isinstance(instance_id, str)
                    or not instance_id
                    or config_version is None
                    or profile_number is None
                ):
                    logger.warning(
                        "Container scan rejected a resource with unusable "
                        "identity labels: role=%s",
                        role,
                    )
                    continue
                # A59/AC-021: a sandbox from another deployment (or
                # predating deployment labels) is not ours: skip it,
                # never claim it for this deployment.
                if not self._owns_deployment(labels):
                    logger.warning(
                        "Container scan rejected a resource from another "
                        "deployment: profile=%s",
                        profile_id,
                    )
                    continue
                self.remember_profile_number(profile_id, profile_number)
                result.append(
                    {
                        "id": c.id,
                        "name": c.name,
                        "status": c.status,
                        "profile_id": profile_id,
                        "instance_id": instance_id,
                        "role": role,
                        "config_version": str(config_version),
                        "policy_ready": self._runtime_policy_ready(c),
                    }
                )
            return result
        except DockerException as e:
            raise DockerSandboxError(
                f"Container scan failed: {type(e).__name__}"
            ) from None
