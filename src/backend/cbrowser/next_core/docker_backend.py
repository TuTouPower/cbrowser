"""Real Docker / OrbStack SandboxBackend for the clean-slate 2-image architecture.

Maintains a single global managed bridge (`cbrowser-isolated-br0` or custom test bridge),
spawns read-only isolated single-sandbox containers from `Dockerfile.zygote`, applies
creation-time dual-stack `nftables` rules atomically, and bridges live binary `CBSF`
surface frames & structured input over a per-sandbox Unix Domain Socket.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import socket
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .guest_daemon import KIND_CBSF, KIND_JSON, read_uds_frame, write_uds_frame
from .linux_sandbox_driver import render_nftables_atomic_ruleset, render_profile_fontconfig_xml
from .sandbox_zygote import GLOBAL_MANAGED_BRIDGE, EgressRuleSet, SandboxRuntimeSpec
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
    reply_queue: asyncio.Queue[dict[str, Any]] | None = None


class DockerSandboxBackend:
    """Real single-sandbox Docker execution backend implementing `SandboxBackend`."""

    def __init__(
        self,
        *,
        zygote_image: str,
        bridge_name: str = GLOBAL_MANAGED_BRIDGE,
        container_prefix: str = "cbrowser-cs",
        runtime_sock_root: Path = Path("/tmp/cbrowser-cs-socks"),
        apply_nftables: bool = True,
    ) -> None:
        self.zygote_image = zygote_image
        self.bridge_name = bridge_name
        self.container_prefix = container_prefix
        self.runtime_sock_root = runtime_sock_root
        self.apply_nftables = apply_nftables
        self._frame_subscribers: dict[str, set[asyncio.Queue[bytes]]] = {}
        self._bridge_ready = False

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
        rc, _, _ = await self._run_docker("network", "inspect", self.bridge_name, check=False)
        if rc != 0:
            await self._run_docker("network", "create", "--driver", "bridge", self.bridge_name)
        self._bridge_ready = True
        return self.bridge_name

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
            "--read-only",
            "--tmpfs",
            "/tmp:rw,size=256m",
            "--shm-size=512m",
            "--security-opt=no-new-privileges:true",
            "--cap-drop=ALL",
        ]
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
            ]
        )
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
            ]
        )
        if control_tcp_host_port is not None:
            args.extend(["--control-tcp", "0.0.0.0:19800"])
        return args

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

    async def _pump_uds(self, handle: DockerSandboxHandle) -> None:
        assert handle.reader is not None and handle.reply_queue is not None
        while True:
            frame = await read_uds_frame(handle.reader)
            if frame is None:
                break
            kind, payload = frame
            if kind == KIND_CBSF:
                self._publish_frame(handle.profile_id, payload)
            elif kind == KIND_JSON:
                await handle.reply_queue.put(json.loads(payload.decode("utf-8")))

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
        (spec_dir / "fonts.conf").write_text(
            render_profile_fontconfig_xml(Path("/mnt/fonts"), include_cjk_fonts=prof.include_cjk_fonts),
            encoding="utf-8",
        )
        (spec_dir / "egress.nft").write_text(
            render_nftables_atomic_ruleset(spec.egress_rules),
            encoding="utf-8",
        )
        container_name = f"{self.container_prefix}-{prof.display_number:04d}-{spec.runtime_instance_id[-6:]}"
        use_loopback_tcp = os.uname().sysname == "Darwin"
        host_tcp_port: int | None = None
        if use_loopback_tcp:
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
            reply_queue=asyncio.Queue(),
        )
        connected = False
        for _ in range(100):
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
            await self._run_docker("rm", "-f", container_name, check=False)
            raise RuntimeError(f"guest_daemon did not become ready in container {container_name}")
        if self.apply_nftables and handle.writer is not None:
            try:
                await self.refresh_egress(prof.profile_id, handle, spec.egress_rules)
            except BaseException:
                await self.stop(prof.profile_id, handle)
                raise
        return handle

    async def _send_cmd(self, handle: DockerSandboxHandle, cmd: dict[str, Any]) -> dict[str, Any] | None:
        if handle.writer is None or handle.reply_queue is None:
            return None
        await write_uds_frame(handle.writer, KIND_JSON, json.dumps(cmd).encode("utf-8"))
        return await asyncio.wait_for(handle.reply_queue.get(), timeout=5.0)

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
        await self._send_cmd(
            handle,
            {
                "action": "input",
                "kind": event.kind.value,
                "code": event.code,
                "text": event.text,
                "x": event.x,
                "y": event.y,
                "delta_x": event.delta_x,
                "delta_y": event.delta_y,
            },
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

    async def stop(self, profile_id: str, handle: DockerSandboxHandle, *, max_wait_sec: float = 15.0) -> None:
        with suppress(Exception):
            await self._send_cmd(handle, {"action": "stop"})
        if handle.pump_task is not None:
            handle.pump_task.cancel()
            with suppress(asyncio.CancelledError):
                await handle.pump_task
        if handle.writer is not None:
            handle.writer.close()
        await self._run_docker("stop", "-t", str(int(max(1, min(15, max_wait_sec)))), handle.container_name, check=False)
        await self._run_docker("rm", "-f", handle.container_name, check=False)
