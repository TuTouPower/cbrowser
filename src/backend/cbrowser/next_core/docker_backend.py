"""Real Docker / OrbStack SandboxBackend for the clean-slate 2-image architecture.

Supports two execution transports seamlessly:
1. **In-container Docker Engine Unix Socket API** (`httpx.AsyncHTTPTransport(uds="/var/run/docker.sock")`)
   with typed Docker named-volume subpath mounts (`storage_volume`, `vault_volume`,
   `runtime_volume`, `engine_cache_volume`) and native Linux UDS CBSF streaming — zero
   `docker` CLI dependency inside `cbrowser-core`.
2. **Host `docker` CLI mode** (when `storage_volume` is None) for host-driven E2E tests.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import socket
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
import uuid

logger = logging.getLogger("cbrowser.next_core.docker_backend")

from .guest_daemon import KIND_CBAU, KIND_CBSF, KIND_JSON, read_uds_frame, write_uds_frame
from .linux_sandbox_driver import (
    build_cloakbrowser_launch_argv,
    render_nftables_atomic_ruleset,
    render_profile_fontconfig_xml,
)
from .proxy_url_parser import HOST_GATEWAY_HOSTNAME
from .sandbox_zygote import GLOBAL_MANAGED_BRIDGE, CdpBackendBridge, EgressRuleSet, SandboxRuntimeSpec
from .state_store import ProfileRecord
from .surface_stream import InputEventFrame


@dataclass
class DockerSandboxHandle:
    profile_id: str
    container_name: str
    container_id: str
    sock_path: Path
    spec_dir: Path
    reader: asyncio.StreamReader | None = None
    writer: asyncio.StreamWriter | None = None
    pump_task: asyncio.Task[None] | None = None
    reply_queue: asyncio.Queue[dict[str, Any]] = field(default_factory=asyncio.Queue)
    write_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    next_req_id: int = 0
    pending_replies: dict[int, asyncio.Future[dict[str, Any]]] = field(default_factory=dict)
    cdp_queues: dict[str, asyncio.Queue[dict[str, Any] | None]] = field(default_factory=dict)


class DockerSandboxBackend:
    """Real single-sandbox Docker execution backend implementing `SandboxBackend`."""

    is_container_backend: bool = True

    def __init__(
        self,
        *,
        zygote_image: str,
        bridge_name: str = GLOBAL_MANAGED_BRIDGE,
        container_prefix: str = "cbrowser-sandbox",
        compose_project: str = "cbrowser",
        runtime_sock_root: Path = Path("/run/cbrowser"),
        apply_nftables: bool = True,
        docker_sock: Path = Path("/var/run/docker.sock"),
        storage_volume: str | None = None,
        vault_volume: str | None = None,
        runtime_volume: str | None = None,
        artifacts_volume: str | None = None,
        artifacts_root: Path | None = None,
        engine_cache_volume: str | None = None,
        chrome_binary_in_container: str = "/data/engine-cache/chromium-146.0.7680.177.3/chrome",
    ) -> None:
        self.zygote_image = zygote_image
        self.bridge_name = bridge_name
        self.container_prefix = container_prefix
        self.compose_project = compose_project or "cbrowser"
        self.runtime_sock_root = runtime_sock_root
        self.apply_nftables = apply_nftables
        self.docker_sock = docker_sock
        self.storage_volume = storage_volume
        self.vault_volume = vault_volume
        self.runtime_volume = runtime_volume
        self.artifacts_volume = artifacts_volume
        self.artifacts_root = artifacts_root
        self.engine_cache_volume = engine_cache_volume
        self.chrome_binary_in_container = chrome_binary_in_container
        self._frame_subscribers: dict[str, set[asyncio.Queue[bytes]]] = {}
        self._audio_subscribers: dict[str, set[asyncio.Queue[bytes]]] = {}
        self._clipboard_subscribers: dict[str, set[asyncio.Queue[str]]] = {}
        self._last_audible_monotonic: dict[str, float] = {}
        self._audible_callback: Any = None
        self._bridge_ready = False

    def set_audible_callback(self, callback: Any) -> None:
        self._audible_callback = callback

    @property
    def _use_engine_uds_api(self) -> bool:
        return bool(self.storage_volume and self.vault_volume and self.runtime_volume)

    async def _docker_api(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        expected_statuses: tuple[int, ...] = (200, 201, 204),
    ) -> tuple[int, Any]:
        import httpx

        transport = httpx.AsyncHTTPTransport(uds=str(self.docker_sock))
        async with httpx.AsyncClient(transport=transport, base_url="http://docker", timeout=30.0) as client:
            resp = await client.request(method, path, json=json_body)
            if resp.status_code not in expected_statuses:
                raise RuntimeError(f"docker API {method} {path} failed ({resp.status_code}): {resp.text[:300]}")
            if not resp.content:
                return resp.status_code, None
            try:
                return resp.status_code, resp.json()
            except ValueError:
                return resp.status_code, resp.text

    async def _run_docker(self, *args: str, check: bool = True) -> tuple[int, str, str]:
        proc = await asyncio.create_subprocess_exec(
            "docker",
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out_b, err_b = await proc.communicate()
        out = out_b.decode("utf-8", errors="replace").strip()
        err = err_b.decode("utf-8", errors="replace").strip()
        rc = proc.returncode or 0
        if check and rc != 0:
            raise RuntimeError(f"docker {' '.join(args)} failed (rc={rc}): {err}")
        return rc, out, err

    async def ensure_bridge(self) -> str:
        """Ensure the single global managed bridge exists (O(1) NIC invariant #16)."""
        if self._bridge_ready:
            return self.bridge_name
        if self._use_engine_uds_api:
            st, _ = await self._docker_api("GET", f"/networks/{self.bridge_name}", expected_statuses=(200, 404))
            if st == 404:
                await self._docker_api(
                    "POST",
                    "/networks/create",
                    json_body={"Name": self.bridge_name, "Driver": "bridge", "CheckDuplicate": True},
                    expected_statuses=(201, 409),
                )
            self._bridge_ready = True
            return self.bridge_name

        rc, _, _ = await self._run_docker("network", "inspect", self.bridge_name, check=False)
        if rc != 0:
            await self._run_docker("network", "create", "--driver", "bridge", self.bridge_name)
        self._bridge_ready = True
        return self.bridge_name

    def _compose_labels(self, prof: ProfileRecord) -> dict[str, str]:
        """Compose grouping labels shared by both sandbox creation paths.

        The project value mirrors the core container's own compose project
        (``CBROWSER_COMPOSE_PROJECT``, default ``cbrowser``) so OrbStack /
        Docker Desktop group sandboxes under the core stack; the service is
        per-profile-numbered (``<NNNN>-sandbox``) like the legacy
        ``<NNNN>-browser`` convention. Labels are grouping metadata only:
        ownership/cleanup decisions never read them.
        """
        return {
            "com.docker.compose.project": self.compose_project,
            "com.docker.compose.service": f"{prof.display_number:04d}-sandbox",
        }

    def build_docker_run_args(
        self,
        prof: ProfileRecord,
        spec: SandboxRuntimeSpec,
        *,
        container_name: str,
        spec_dir: Path,
        sock_dir: Path,
        control_tcp_host_port: int | None = None,
    ) -> list[str]:
        hw = spec.hardware
        args = [
            "run",
            "-d",
            "--rm",
            "--name",
            container_name,
            "--network",
            self.bridge_name,
            f"--add-host={HOST_GATEWAY_HOSTNAME}:host-gateway",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,size=256m",
            "--shm-size=512m",
            "--security-opt=no-new-privileges:true",
            "--cap-drop=ALL",
        ]
        for label_key, label_value in self._compose_labels(prof).items():
            args.extend(["--label", f"{label_key}={label_value}"])
        if self.apply_nftables:
            args.append("--cap-add=NET_ADMIN")
        if control_tcp_host_port is not None:
            args.extend(["-p", f"127.0.0.1:{control_tcp_host_port}:19800"])
        args.extend(
            [
                "-v",
                f"{spec.user_data_dir}:/data/profile:rw",
                "-v",
                f"{spec.readonly_font_mount}:/mnt/fonts:ro",
                "-v",
                f"{spec_dir}:/mnt/spec:ro",
                "-v",
                f"{sock_dir}:/run/cbrowser:rw",
                "-e",
                "FONTCONFIG_FILE=/mnt/spec/fonts.conf",
                "-e",
                f"TZ={spec.effective_timezone}",
            ]
        )
        if self.artifacts_root is not None:
            up_dir = self.artifacts_root / prof.profile_id / "exchange" / "uploads"
            dl_dir = self.artifacts_root / prof.profile_id / "exchange" / "downloads"
            up_dir.mkdir(parents=True, exist_ok=True)
            dl_dir.mkdir(parents=True, exist_ok=True)
            with suppress(OSError):
                os.chmod(dl_dir, 0o777)
            args.extend([
                "-v",
                f"{up_dir}:/exchange/uploads:ro",
                "-v",
                f"{dl_dir}:/exchange/downloads:rw",
            ])
        for idx, ext_mount in enumerate(spec.readonly_extension_mounts):
            args.extend(["-v", f"{ext_mount}:/mnt/extensions/{idx}:ro"])
        args.extend(
            [
                self.zygote_image,
                "python3",
                "-m",
                "cbrowser.next_core.guest_daemon",
                "zygote",
                "--display",
                ":99",
                "--width",
                str(hw.screen_width),
                "--height",
                str(hw.screen_height),
                "--control-sock",
                "/run/cbrowser/guest.sock",
                "--launch-spec",
                "/mnt/spec/launch.json",
            ]
        )
        if control_tcp_host_port is not None:
            args.extend(["--control-tcp", "0.0.0.0:19800"])
        return args

    def _build_engine_container_payload(
        self,
        prof: ProfileRecord,
        spec: SandboxRuntimeSpec,
    ) -> dict[str, Any]:
        assert self.storage_volume and self.vault_volume and self.runtime_volume
        hw = spec.hardware
        mounts: list[dict[str, Any]] = [
            {
                "Type": "volume",
                "Source": self.storage_volume,
                "Target": "/data/profile",
                "ReadOnly": False,
                "VolumeOptions": {"Subpath": f"profiles/{prof.profile_id}"},
            },
            {
                "Type": "volume",
                "Source": self.vault_volume,
                "Target": "/mnt/fonts",
                "ReadOnly": True,
                "VolumeOptions": {"Subpath": f"font_set/{prof.font_set_id}"},
            },
            {
                "Type": "volume",
                "Source": self.runtime_volume,
                "Target": "/run/cbrowser",
                "ReadOnly": False,
                "VolumeOptions": {"Subpath": prof.profile_id},
            },
            {
                "Type": "volume",
                "Source": self.runtime_volume,
                "Target": "/mnt/spec",
                "ReadOnly": True,
                "VolumeOptions": {"Subpath": f"{prof.profile_id}.spec"},
            },
        ]
        for idx, ext_id in enumerate(prof.extension_ids if prof.allow_extensions else ()):
            mounts.append(
                {
                    "Type": "volume",
                    "Source": self.vault_volume,
                    "Target": f"/mnt/extensions/{idx}",
                    "ReadOnly": True,
                    "VolumeOptions": {"Subpath": f"extension/{ext_id}"},
                }
            )
        if self.artifacts_volume:
            if self.artifacts_root is not None:
                up_dir = self.artifacts_root / prof.profile_id / "exchange" / "uploads"
                dl_dir = self.artifacts_root / prof.profile_id / "exchange" / "downloads"
                up_dir.mkdir(parents=True, exist_ok=True)
                dl_dir.mkdir(parents=True, exist_ok=True)
                with suppress(OSError):
                    os.chmod(dl_dir, 0o777)
            mounts.extend(
                [
                    {
                        "Type": "volume",
                        "Source": self.artifacts_volume,
                        "Target": "/exchange/uploads",
                        "ReadOnly": True,
                        "VolumeOptions": {"Subpath": f"{prof.profile_id}/exchange/uploads"},
                    },
                    {
                        "Type": "volume",
                        "Source": self.artifacts_volume,
                        "Target": "/exchange/downloads",
                        "ReadOnly": False,
                        "VolumeOptions": {"Subpath": f"{prof.profile_id}/exchange/downloads"},
                    },
                ]
            )
        if self.engine_cache_volume:
            mounts.append(
                {
                    "Type": "volume",
                    "Source": self.engine_cache_volume,
                    "Target": "/data/engine-cache",
                    "ReadOnly": True,
                    "VolumeOptions": {"Subpath": "engine-cache"},
                }
            )
        cap_add = ["NET_ADMIN", "SETUID", "SETGID", "CHOWN", "DAC_OVERRIDE"] if self.apply_nftables else []
        return {
            "Image": self.zygote_image,
            "Labels": self._compose_labels(prof),
            "Env": ["FONTCONFIG_FILE=/mnt/spec/fonts.conf", f"TZ={spec.effective_timezone}"],
            "Cmd": [
                "python3",
                "-m",
                "cbrowser.next_core.guest_daemon",
                "zygote",
                "--display",
                ":99",
                "--width",
                str(hw.screen_width),
                "--height",
                str(hw.screen_height),
                "--control-sock",
                "/run/cbrowser/guest.sock",
                "--launch-spec",
                "/mnt/spec/launch.json",
            ],
            "HostConfig": {
                "AutoRemove": True,
                "ReadonlyRootfs": True,
                "ShmSize": 512 * 1024 * 1024,
                "Tmpfs": {"/tmp": "rw,size=256m"},
                "SecurityOpt": ["no-new-privileges:true"],
                "CapDrop": ["ALL"],
                "CapAdd": cap_add,
                "ExtraHosts": ["host.docker.internal:host-gateway"],
                "NetworkMode": self.bridge_name,
                "Mounts": mounts,
            },
        }

    def subscribe_frames(self, profile_id: str) -> asyncio.Queue[bytes]:
        q: asyncio.Queue[bytes] = asyncio.Queue(maxsize=64)
        self._frame_subscribers.setdefault(profile_id, set()).add(q)
        return q

    def unsubscribe_frames(self, profile_id: str, queue: asyncio.Queue[bytes]) -> None:
        subs = self._frame_subscribers.get(profile_id)
        if subs is not None:
            subs.discard(queue)

    def _publish_frame(self, profile_id: str, packet_bytes: bytes) -> None:
        for q in list(self._frame_subscribers.get(profile_id, ())):
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                q.put_nowait(packet_bytes)
            except asyncio.QueueFull:
                pass

    def subscribe_audio_frames(self, profile_id: str) -> asyncio.Queue[bytes]:
        q: asyncio.Queue[bytes] = asyncio.Queue(maxsize=64)
        self._audio_subscribers.setdefault(profile_id, set()).add(q)
        return q

    def unsubscribe_audio_frames(self, profile_id: str, queue: asyncio.Queue[bytes]) -> None:
        subs = self._audio_subscribers.get(profile_id)
        if subs is not None:
            subs.discard(queue)

    def _publish_audio_frame(self, profile_id: str, packet_bytes: bytes) -> None:
        if len(packet_bytes) >= 16 and packet_bytes[:4] == b"CBAU" and (packet_bytes[11] & 1):
            self._last_audible_monotonic[profile_id] = time.monotonic()
            if self._audible_callback is not None:
                self._audible_callback(profile_id)
        for q in list(self._audio_subscribers.get(profile_id, ())):
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                q.put_nowait(packet_bytes)
            except asyncio.QueueFull:
                pass

    def is_audio_recently_audible(self, profile_id: str, *, window_sec: float = 3.0) -> bool:
        last_ts = self._last_audible_monotonic.get(profile_id)
        if last_ts is None:
            return False
        return (time.monotonic() - last_ts) <= window_sec

    def subscribe_clipboard(self, profile_id: str) -> asyncio.Queue[str]:
        q: asyncio.Queue[str] = asyncio.Queue(maxsize=32)
        self._clipboard_subscribers.setdefault(profile_id, set()).add(q)
        return q

    def unsubscribe_clipboard(self, profile_id: str, queue: asyncio.Queue[str]) -> None:
        subs = self._clipboard_subscribers.get(profile_id)
        if subs is not None:
            subs.discard(queue)

    def _publish_clipboard_update(self, profile_id: str, text: str) -> None:
        if not text:
            return
        for q in list(self._clipboard_subscribers.get(profile_id, ())):
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                q.put_nowait(text)
            except asyncio.QueueFull:
                pass

    async def _pump_uds(self, handle: DockerSandboxHandle) -> None:
        assert handle.reader is not None
        try:
            while True:
                frame = await read_uds_frame(handle.reader)
                if frame is None:
                    break
                kind, payload = frame
                if kind == KIND_CBSF:
                    self._publish_frame(handle.profile_id, payload)
                elif kind == KIND_CBAU:
                    self._publish_audio_frame(handle.profile_id, payload)
                elif kind == KIND_JSON:
                    msg = json.loads(payload.decode("utf-8"))
                    req_id = msg.get("req_id")
                    ev_kind = msg.get("event")
                    if isinstance(req_id, int) and req_id in handle.pending_replies:
                        fut = handle.pending_replies.pop(req_id)
                        if not fut.done():
                            fut.set_result(msg)
                    elif ev_kind in {"cdp_message", "cdp_closed"}:
                        conn_id = str(msg.get("conn_id", ""))
                        q = handle.cdp_queues.get(conn_id)
                        if q is not None:
                            await q.put(msg)
                    elif ev_kind == "clipboard_update":
                        self._publish_clipboard_update(handle.profile_id, str(msg.get("text") or ""))
                    else:
                        await handle.reply_queue.put(msg)
        finally:
            for fut in list(handle.pending_replies.values()):
                if not fut.done():
                    fut.set_exception(ConnectionError("UDS control channel closed"))
            handle.pending_replies.clear()
            for q in list(handle.cdp_queues.values()):
                with suppress(asyncio.QueueFull):
                    q.put_nowait({"event": "cdp_closed", "reason": "sandbox_disconnected"})

    async def spawn(
        self,
        prof: ProfileRecord,
        spec: SandboxRuntimeSpec,
        *,
        proxy_url: str | None = None,
    ) -> DockerSandboxHandle:
        await self.ensure_bridge()
        sock_dir = self.runtime_sock_root / prof.profile_id
        spec_dir = self.runtime_sock_root / f"{prof.profile_id}.spec"
        sock_dir.mkdir(parents=True, exist_ok=True)
        spec_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(sock_dir, 0o777)

        (spec_dir / "fonts.conf").write_text(
            render_profile_fontconfig_xml(
                Path("/mnt/fonts"),
                include_cjk_fonts=(prof.locale == "zh-CN"),
                platform=prof.fingerprint_platform,
            ),
            encoding="utf-8",
        )
        (spec_dir / "egress.nft").write_text(
            render_nftables_atomic_ruleset(spec.egress_rules),
            encoding="utf-8",
        )

        container_ext_mounts = tuple(
            Path(f"/mnt/extensions/{idx}")
            for idx in range(len(prof.extension_ids if prof.allow_extensions else ()))
        )
        container_spec = SandboxRuntimeSpec(
            runtime_instance_id=spec.runtime_instance_id,
            profile_id=spec.profile_id,
            zygote_generation=spec.zygote_generation,
            network_bridge=spec.network_bridge,
            egress_rules=spec.egress_rules,
            hardware=spec.hardware,
            readonly_font_mount=Path("/mnt/fonts"),
            readonly_extension_mounts=container_ext_mounts,
            user_data_dir=Path("/data/profile"),
            effective_timezone=spec.effective_timezone,
            timezone_source=spec.timezone_source,
        )
        chrome_argv = build_cloakbrowser_launch_argv(
            prof,
            container_spec,
            chrome_binary=Path(self.chrome_binary_in_container),
            proxy_url=proxy_url,
        )
        launch_spec = {
            "user_data_dir": "/data/profile",
            "fontconfig_file": "/mnt/spec/fonts.conf",
            "nft_file": "/mnt/spec/egress.nft",
            "apply_nftables": self.apply_nftables,
            "color_scheme": prof.color_scheme,
            "mute_audio": prof.mute_audio,
            "timezone": spec.effective_timezone,
            "cdp_port": 9222,
            "chrome_argv": chrome_argv if self.engine_cache_volume else [],
        }
        (spec_dir / "launch.json").write_text(json.dumps(launch_spec, ensure_ascii=False), encoding="utf-8")

        container_name = f"{self.container_prefix}-{prof.display_number:04d}-{spec.runtime_instance_id[-6:]}"
        host_tcp_port: int | None = None
        if self._use_engine_uds_api:
            payload = self._build_engine_container_payload(prof, spec)
            _, created = await self._docker_api(
                "POST",
                f"/containers/create?name={container_name}",
                json_body=payload,
                expected_statuses=(201,),
            )
            cid = str(created["Id"])
            await self._docker_api("POST", f"/containers/{cid}/start", expected_statuses=(204, 304))
        else:
            if os.uname().sysname == "Darwin":
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                    s.bind(("127.0.0.1", 0))
                    host_tcp_port = int(s.getsockname()[1])
            run_args = self.build_docker_run_args(
                prof,
                spec,
                container_name=container_name,
                spec_dir=spec_dir,
                sock_dir=sock_dir,
                control_tcp_host_port=host_tcp_port,
            )
            _, cid, _ = await self._run_docker(*run_args)

        sock_path = sock_dir / "guest.sock"
        handle = DockerSandboxHandle(
            profile_id=prof.profile_id,
            container_name=container_name,
            container_id=cid,
            sock_path=sock_path,
            spec_dir=spec_dir,
        )
        connected = False
        for _ in range(120):
            try:
                if host_tcp_port is not None:
                    reader, writer = await asyncio.open_connection("127.0.0.1", host_tcp_port)
                elif sock_path.exists():
                    reader, writer = await asyncio.open_unix_connection(str(sock_path))
                else:
                    await asyncio.sleep(0.05)
                    continue
                hello = await asyncio.wait_for(read_uds_frame(reader), timeout=1.0)
                if hello is None or hello[0] != KIND_JSON:
                    writer.close()
                    await asyncio.sleep(0.05)
                    continue
                handle.reader = reader
                handle.writer = writer
                handle.pump_task = asyncio.create_task(self._pump_uds(handle))
                connected = True
                break
            except (OSError, TimeoutError):
                await asyncio.sleep(0.05)
        if not connected:
            await self._remove_container(container_name)
            raise RuntimeError(f"guest_daemon did not become ready in container {container_name}")
        return handle

    async def _remove_container(self, container_name: str, *, stop_timeout: int = 5) -> None:
        if self._use_engine_uds_api:
            with suppress(Exception):
                await self._docker_api(
                    "POST",
                    f"/containers/{container_name}/stop?t={stop_timeout}",
                    expected_statuses=(204, 304, 404),
                )
            with suppress(Exception):
                await self._docker_api(
                    "DELETE",
                    f"/containers/{container_name}?force=true",
                    expected_statuses=(204, 404),
                )
        else:
            await self._run_docker("stop", "-t", str(stop_timeout), container_name, check=False)
            await self._run_docker("rm", "-f", container_name, check=False)

    async def _send_cmd(
        self,
        handle: DockerSandboxHandle,
        cmd: dict[str, Any],
        *,
        timeout: float = 5.0,
    ) -> dict[str, Any] | None:
        if handle.writer is None:
            return None
        loop = asyncio.get_running_loop()
        handle.next_req_id += 1
        req_id = handle.next_req_id
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        handle.pending_replies[req_id] = fut
        wire_payload = json.dumps({**cmd, "req_id": req_id}).encode("utf-8")
        try:
            async with handle.write_lock:
                await write_uds_frame(handle.writer, KIND_JSON, wire_payload)
            return await asyncio.wait_for(fut, timeout=timeout)
        finally:
            handle.pending_replies.pop(req_id, None)

    @asynccontextmanager
    async def open_cdp_tunnel(
        self,
        profile_id: str,
        handle: DockerSandboxHandle,
    ) -> AsyncIterator[CdpBackendBridge]:
        conn_id = f"cdp_{uuid.uuid4().hex[:12]}"
        incoming: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        handle.cdp_queues[conn_id] = incoming
        try:
            resp = await self._send_cmd(
                handle,
                {"action": "cdp_open", "conn_id": conn_id},
                timeout=12.0,
            )
            if not resp or not resp.get("ok"):
                err_msg = str((resp or {}).get("error") or "cdp_open_failed")
                raise RuntimeError(err_msg)

            async def _send_text(raw_text: str) -> None:
                send_resp = await self._send_cmd(
                    handle,
                    {"action": "cdp_send", "conn_id": conn_id, "data": raw_text},
                    timeout=10.0,
                )
                if not send_resp or not send_resp.get("ok"):
                    raise ConnectionError(str((send_resp or {}).get("error") or "cdp_send_failed"))

            yield CdpBackendBridge(send_text=_send_text, incoming=incoming)
        finally:
            handle.cdp_queues.pop(conn_id, None)
            with suppress(Exception):
                await self._send_cmd(
                    handle,
                    {"action": "cdp_close", "conn_id": conn_id},
                    timeout=3.0,
                )

    async def refresh_egress(self, profile_id: str, handle: DockerSandboxHandle, rules: EgressRuleSet) -> None:
        await self._send_cmd(
            handle,
            {
                "action": "refresh_egress",
                "proxy_enforced": rules.proxy_enforced,
                "allowed_endpoints": list(rules.allowed_endpoints),
                "allow_loopback_dns": rules.allow_loopback_dns,
                "default_policy": rules.default_policy,
            },
        )

    async def forward_input(self, profile_id: str, handle: DockerSandboxHandle, event: InputEventFrame) -> None:
        resp = await self._send_cmd(
            handle,
            {
                "action": "input",
                "kind": event.kind.value,
                "code": event.code,
                "key": event.key,
                "text": event.text,
                "x": event.x,
                "y": event.y,
                "delta_x": event.delta_x,
                "delta_y": event.delta_y,
            },
        )
        if resp is not None and resp.get("ok") is False:
            logger.warning(
                "guest refused input profile=%s kind=%s error=%s",
                profile_id,
                event.kind.value,
                resp.get("error"),
            )

    async def capture_preview(self, profile_id: str, handle: DockerSandboxHandle) -> bytes | None:
        resp = await self._send_cmd(handle, {"action": "capture_preview"})
        if resp and resp.get("png_b64"):
            return base64.b64decode(str(resp["png_b64"]))
        return None

    async def read_pending_write_bytes(self, profile_id: str, handle: DockerSandboxHandle) -> int | None:
        resp = await self._send_cmd(handle, {"action": "write_bytes"})
        if resp and "pending_write_bytes" in resp:
            return int(resp["pending_write_bytes"])
        return 0

    async def request_keyframe(self, profile_id: str, handle: DockerSandboxHandle) -> bool:
        resp = await self._send_cmd(handle, {"action": "request_keyframe"})
        return bool(resp and resp.get("ok", True))

    async def set_capture_demand(self, profile_id: str, handle: DockerSandboxHandle, active: bool) -> bool:
        resp = await self._send_cmd(handle, {"action": "capture_demand", "enabled": bool(active)})
        return bool(resp is None or resp.get("ok", True))

    async def set_background_rendering(
        self,
        profile_id: str,
        handle: DockerSandboxHandle,
        enabled: bool,
        *,
        wait_mode: bool = False,
    ) -> bool:
        resp = await self._send_cmd(
            handle,
            {"action": "background_rendering", "enabled": bool(enabled), "wait_mode": bool(wait_mode)},
        )
        return bool(resp and resp.get("applied") and resp.get("occluded") is bool(enabled))

    async def stop(self, profile_id: str, handle: DockerSandboxHandle, *, max_wait_sec: float = 15.0) -> None:
        with suppress(Exception):
            await self._send_cmd(handle, {"action": "stop"})
        if handle.pump_task is not None:
            handle.pump_task.cancel()
            with suppress(asyncio.CancelledError):
                await handle.pump_task
        if handle.writer is not None:
            handle.writer.close()
        await self._remove_container(handle.container_name, stop_timeout=int(max(1, min(15, max_wait_sec))))
