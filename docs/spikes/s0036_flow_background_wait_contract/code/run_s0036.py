"""Host driver for s0036: boots an isolated cbrowser-zygote container and runs incontainer_probe.py."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "src" / "backend"))

from cbrowser.next_core.docker_backend import DockerSandboxBackend
from cbrowser.next_core.identity_guard import HardwareProfile
from cbrowser.next_core.sandbox_types import EgressRuleSet
from cbrowser.next_core.sandbox_zygote import SandboxRuntimeSpec
from cbrowser.next_core.state_store import ProfileRecord

ROOT = Path(__file__).resolve().parent


def _resolve_font_dir() -> Path:
    win_root = REPO_ROOT / "data" / "fonts" / "windows"
    subdirs = sorted(p for p in win_root.iterdir() if p.is_dir())
    if subdirs:
        return subdirs[0]
    return win_root


class _SpikeBackend(DockerSandboxBackend):
    def build_docker_run_args(self, *args, **kwargs):
        command = super().build_docker_run_args(*args, **kwargs)
        command[1:1] = [
            "--cap-add=SETUID",
            "--cap-add=SETGID",
            "--cap-add=CHOWN",
            "--cap-add=DAC_OVERRIDE",
            "-v",
            f"{self.engine_cache_volume}:/data/engine-cache:ro",
        ]
        return command


async def _run() -> dict:
    run_id = uuid.uuid4().hex[:8]
    out_dir = Path(".scratch/s0036_spike")
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f"s0036_{run_id}_") as td:
        base = Path(td)
        sock_root = base / "run"
        art_root = base / "artifacts"
        user_data = base / "profile_data"
        sock_root.mkdir()
        art_root.mkdir()
        user_data.mkdir()
        for d in (base, sock_root, art_root, user_data):
            d.chmod(0o777)

        backend = _SpikeBackend(
            zygote_image="cbrowser-zygote:2.0.0",
            bridge_name=f"cbrowser-s0036-{run_id}",
            compose_project=f"cbrowser-s0036-{run_id}",
            container_prefix=f"cbrowser-s0036-{run_id}",
            runtime_sock_root=sock_root,
            artifacts_root=art_root,
            engine_cache_volume="cbrowser-e2e-engine-cache",
            apply_nftables=False,
        )
        prof = ProfileRecord(
            profile_id=f"prf_s0036_{run_id}",
            display_number=990,
            name="SpikeS0036",
            fingerprint_platform="windows",
            locale="en-US",
            timezone="UTC",
            color_scheme="dark",
            mute_audio=True,
            font_set_id="fon_s0036",
        )
        spec = SandboxRuntimeSpec(
            runtime_instance_id=f"rt_{run_id}",
            profile_id=prof.profile_id,
            zygote_generation="zyg_s0036",
            network_bridge=backend.bridge_name,
            egress_rules=EgressRuleSet(
                proxy_enforced=False,
                allowed_endpoints=(),
                allow_loopback_dns=True,
                revision=1,
            ),
            hardware=HardwareProfile(
                platform="windows",
                cpu_cores=4,
                device_memory_gb=8,
                screen_width=1920,
                screen_height=1080,
            ),
            readonly_font_mount=_resolve_font_dir(),
            readonly_extension_mounts=(),
            user_data_dir=user_data,
        )
        handle = await backend.spawn(prof, spec)
        try:
            await backend.set_capture_demand(prof.profile_id, handle, False)
            probe_src = ROOT / "incontainer_probe.py"
            subprocess.run(
                ["docker", "exec", "-i", handle.container_name, "tee", "/tmp/incontainer_probe.py"],
                input=probe_src.read_bytes(),
                stdout=subprocess.DEVNULL,
                check=True,
            )
            exec_res = subprocess.run(
                ["docker", "exec", handle.container_name, "python3", "/tmp/incontainer_probe.py"],
                capture_output=True,
                text=True,
                timeout=180,
            )
            if exec_res.returncode != 0:
                logs = subprocess.run(["docker", "logs", "--tail", "60", handle.container_name], capture_output=True, text=True)
                raise RuntimeError(
                    f"incontainer_probe failed: {exec_res.stderr}\n{exec_res.stdout}\nCONTAINER LOGS:\n{logs.stdout}\n{logs.stderr}"
                )
            res_text = subprocess.check_output(
                ["docker", "exec", handle.container_name, "cat", "/tmp/s0036_result.json"],
                text=True,
            )
            result = json.loads(res_text)
            (out_dir / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
            return result
        finally:
            await backend.stop(prof.profile_id, handle, max_wait_sec=5.0)
            subprocess.run(["docker", "network", "rm", backend.bridge_name], capture_output=True)


if __name__ == "__main__":
    print(json.dumps(asyncio.run(_run()), indent=2))
