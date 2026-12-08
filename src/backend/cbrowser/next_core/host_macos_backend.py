"""macOS host native CloakBrowser SandboxBackend and lifecycle management.

Runs CloakBrowser ``145.0.7632.109.2`` directly on the macOS host without Docker
or ``--no-sandbox`` (preserving Chromium sandbox isolation), routes authenticated
HTTP/HTTPS/SOCKS5 proxies through :class:`LocalAuthProxyBridge`, prevents host
idle sleep via ``caffeinate``, and exposes native window activation + preview.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import platform
import signal
import subprocess
import tempfile
import urllib.request
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..engine_artifacts import (
    EngineVerificationResult,
    current_macos_platform_tag,
    enforce_pinned_engine_env,
    get_approved_artifact,
    verify_extracted_engine_cache,
)
from .guest_daemon import cleanup_stale_chromium_singleton_locks
from .linux_sandbox_driver import sync_chromium_theme_preferences
from .local_proxy_bridge import LocalAuthProxyBridge
from .sandbox_zygote import CdpBackendBridge, EgressRuleSet, SandboxRuntimeSpec, UnsupportedPlatformError
from .state_store import ProfileRecord
from .surface_stream import InputEventFrame

logger = logging.getLogger("cbrowser.next_core.host_macos_backend")
_CDP_WS_MAX_BYTES = 32 * 1024 * 1024


def _parse_positive_int_env(name: str, default: int) -> int:
    raw = os.environ.get(name, str(default)).strip()
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value > 0 else 0


def _append_proxy_privacy_args(argv: list[str], proxy_url: str | None) -> None:
    if not proxy_url:
        return
    argv.extend(
        [
            f"--proxy-server={proxy_url}",
            "--proxy-bypass-list=<-loopback>",
            "--disable-quic",
            "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
        ]
    )


def _append_extension_args(argv: list[str], prof: ProfileRecord, spec: SandboxRuntimeSpec) -> None:
    if not prof.allow_extensions:
        argv.extend(["--disable-extensions", "--disable-component-extensions-with-background-pages"])
    elif spec.readonly_extension_mounts:
        joined = ",".join(str(p) for p in spec.readonly_extension_mounts)
        argv.extend([f"--disable-extensions-except={joined}", f"--load-extension={joined}"])


def build_macos_cloakbrowser_launch_argv(
    prof: ProfileRecord,
    spec: SandboxRuntimeSpec,
    *,
    chrome_binary: Path,
    proxy_url: str | None = None,
) -> list[str]:
    """Construct CloakBrowser macOS launch argv (Chromium sandbox strictly enabled)."""
    if prof.fingerprint_platform != "macos":
        raise UnsupportedPlatformError(prof.fingerprint_platform, ("macos",))

    argv = [
        str(chrome_binary),
        f"--user-data-dir={spec.user_data_dir}",
        f"--fingerprint={prof.fingerprint_seed}",
        "--fingerprint-platform=macos",
        f"--fingerprint-hardware-concurrency={spec.hardware.cpu_cores}",
        f"--lang={prof.locale}",
        "--autoplay-policy=no-user-gesture-required",
        "--no-first-run",
        "--no-default-browser-check",
        "--fingerprint-noise=false",
        "--close-window-with-last-tab=never",
        "--remote-debugging-address=127.0.0.1",
        "--remote-debugging-port=0",
    ]
    effective_tz = (prof.timezone or getattr(spec, "effective_timezone", "") or "").strip()
    if effective_tz:
        argv.append(f"--timezone={effective_tz}")
    for enabled, flag in (
        (prof.color_scheme == "dark", "--force-dark-mode"),
        (bool(prof.mute_audio), "--mute-audio"),
        (bool(prof.restore_session), "--restore-last-session"),
    ):
        if enabled:
            argv.append(flag)

    renderer_limit = _parse_positive_int_env("CBROWSER_RENDERER_PROCESS_LIMIT", 2)
    if renderer_limit > 0:
        argv.append(f"--renderer-process-limit={renderer_limit}")

    _append_proxy_privacy_args(argv, proxy_url)
    _append_extension_args(argv, prof, spec)

    if "--no-sandbox" in argv:
        raise ValueError("--no-sandbox is forbidden for macOS host browser launches")
    return argv


@dataclass
class HostMacosSandboxHandle:
    profile_id: str
    pid: int
    process: Any
    user_data_dir: Path
    downloads_dir: Path
    cdp_port: int | None = None
    proxy_bridge: LocalAuthProxyBridge | None = None
    caffeinate_proc: Any = None
    manually_stopped: bool = False
    _extra_queues: dict[str, set[asyncio.Queue[bytes]]] = field(default_factory=dict)


def _read_devtools_port(user_data_dir: Path) -> int | None:
    port_file = user_data_dir / "DevToolsActivePort"
    if not port_file.is_file():
        return None
    try:
        lines = port_file.read_text(encoding="utf-8").splitlines()
        if lines and lines[0].strip().isdigit():
            return int(lines[0].strip())
    except OSError:
        return None
    return None


def _default_macos_activate_window(pid: int) -> bool:
    if platform.system() != "Darwin":
        return False
    # Prefer AppKit NSRunningApplication directly so activation works without System Events TCC prompts.
    try:
        import ctypes

        ctypes.cdll.LoadLibrary("/System/Library/Frameworks/AppKit.framework/AppKit")
        objc = ctypes.cdll.LoadLibrary("/usr/lib/libobjc.A.dylib")
        objc.objc_getClass.restype = ctypes.c_void_p
        objc.objc_getClass.argtypes = [ctypes.c_char_p]
        objc.sel_registerName.restype = ctypes.c_void_p
        objc.sel_registerName.argtypes = [ctypes.c_char_p]

        cls = objc.objc_getClass(b"NSRunningApplication")
        sel_pid = objc.sel_registerName(b"runningApplicationWithProcessIdentifier:")
        sel_act = objc.sel_registerName(b"activateWithOptions:")
        msg_pid = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int)(
            ("objc_msgSend", objc)
        )
        msg_act = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong)(
            ("objc_msgSend", objc)
        )
        app_ptr = msg_pid(cls, sel_pid, int(pid))
        if app_ptr and bool(msg_act(app_ptr, sel_act, 3)):
            return True
    except Exception:
        pass

    try:
        res = subprocess.run(
            [
                "/usr/bin/osascript",
                "-e",
                f'tell application "System Events" to set frontmost of (first process whose unix id is {int(pid)}) to true',
            ],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return res.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


async def _fetch_loopback_cdp_json(cdp_port: int, endpoint: str, *, timeout: float = 1.5) -> Any:
    url = f"http://127.0.0.1:{cdp_port}{endpoint}"

    def _read() -> Any:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(url, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    return await asyncio.to_thread(_read)


async def _cdp_capture_screenshot(cdp_port: int) -> bytes | None:
    import websockets

    try:
        pages = await _fetch_loopback_cdp_json(cdp_port, "/json", timeout=1.5)
        page = next((p for p in pages if p.get("type") == "page" and p.get("webSocketDebuggerUrl")), None)
        if not page:
            return None
        async with websockets.connect(
            page["webSocketDebuggerUrl"],
            open_timeout=2.0,
            max_size=_CDP_WS_MAX_BYTES,
            proxy=None,
        ) as ws:
            await ws.send(json.dumps({"id": 1, "method": "Page.captureScreenshot", "params": {"format": "png"}}))
            while True:
                msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=3.0))
                if msg.get("id") == 1:
                    data_b64 = (msg.get("result") or {}).get("data")
                    return base64.b64decode(data_b64) if data_b64 else None
    except Exception:
        return None


def _default_macos_capture_window(pid: int, cdp_port: int | None) -> bytes | None:
    del cdp_port
    if platform.system() != "Darwin" or not Path("/usr/bin/swift").is_file():
        return None
    with tempfile.TemporaryDirectory(prefix="cb_shot_") as tmp:
        swift_src = Path(tmp) / "wid.swift"
        shot_png = Path(tmp) / "win.png"
        swift_src.write_text(
            "\n".join(
                [
                    "import CoreGraphics",
                    "import Foundation",
                    f"let targetPid = Int32({int(pid)})",
                    "let opts: CGWindowListOption = [.optionOnScreenOnly, .excludeDesktopElements]",
                    "if let list = CGWindowListCopyWindowInfo(opts, kCGNullWindowID) as? [[String: Any]] {",
                    "    for w in list {",
                    "        if let p = w[kCGWindowOwnerPID as String] as? Int32, p == targetPid,",
                    "           let wid = w[kCGWindowNumber as String] as? UInt32,",
                    "           let layer = w[kCGWindowLayer as String] as? Int, layer == 0 {",
                    "            print(wid)",
                    "            break",
                    "        }",
                    "    }",
                    "}",
                ]
            ),
            encoding="utf-8",
        )
        try:
            wid_res = subprocess.run(
                ["/usr/bin/swift", str(swift_src)],
                capture_output=True,
                text=True,
                timeout=8,
            )
            wid = wid_res.stdout.strip().splitlines()[0] if wid_res.stdout.strip() else ""
            if wid and wid.isdigit():
                cap = subprocess.run(
                    ["/usr/sbin/screencapture", "-x", "-l", wid, str(shot_png)],
                    capture_output=True,
                    timeout=5,
                )
                if cap.returncode == 0 and shot_png.is_file() and shot_png.stat().st_size > 0:
                    return shot_png.read_bytes()
        except (OSError, subprocess.SubprocessError):
            return None
    return None


def _stop_caffeinate_proc(proc: Any) -> None:
    if proc is None:
        return
    with suppress(OSError, subprocess.SubprocessError):
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)


def _signal_browser_group(pid: int, signum: int) -> bool:
    try:
        os.killpg(pid, signum)
    except ProcessLookupError:
        return False
    return True


async def _wait_for_browser_group_exit(handle: HostMacosSandboxHandle, timeout_sec: float) -> bool:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_sec
    while True:
        handle.process.poll()
        try:
            if not _signal_browser_group(handle.pid, 0):
                return True
        except PermissionError:
            # Darwin may deny the probe while the last helper is exiting.
            pass
        remaining = deadline - loop.time()
        if remaining <= 0:
            return False
        await asyncio.sleep(min(0.05, remaining))


class HostMacosSandboxBackend:
    """Native macOS CloakBrowser sandbox execution backend implementing `SandboxBackend`."""

    is_container_backend: bool = False
    is_desktop_host_backend: bool = True
    supported_platforms: tuple[str, ...] = ("macos",)
    remote_display_supported: bool = False
    window_activation_supported: bool = True
    ip_protection_level: str = "browser_args_only"

    def __init__(
        self,
        *,
        engine_cache_dir: Path,
        artifacts_root: Path | None = None,
        platform_tag: str | None = None,
        engine_build: str | None = None,
        run_version_probe: bool = True,
        prevent_idle_sleep: bool = True,
        binary_override: Path | None = None,
        activate_window_fn: Callable[[int], bool] | None = None,
        capture_window_fn: Callable[[int, int | None], bytes | None] | None = None,
    ) -> None:
        self.engine_cache_dir = Path(engine_cache_dir)
        self.artifacts_root = Path(artifacts_root) if artifacts_root is not None else None
        self.platform_tag = platform_tag
        self.engine_build = engine_build
        self.run_version_probe = run_version_probe
        self.prevent_idle_sleep = prevent_idle_sleep
        self._binary_override = Path(binary_override) if binary_override is not None else None
        self._activate_window_fn = activate_window_fn or _default_macos_activate_window
        self._capture_window_fn = capture_window_fn
        self._frame_subscribers: dict[str, set[asyncio.Queue[bytes]]] = {}
        self._verified_engine: EngineVerificationResult | None = None

    def resolve_and_verify_engine(self) -> Path:
        if self._binary_override is not None:
            if not self._binary_override.is_file() or not os.access(self._binary_override, os.X_OK):
                raise FileNotFoundError(f"configured binary_override not executable: {self._binary_override}")
            return self._binary_override
        tag = self.platform_tag or current_macos_platform_tag()
        artifact = get_approved_artifact(tag, self.engine_build)
        enforce_pinned_engine_env(
            os.environ,
            expected_build=artifact.engine_build,
            expected_binary_sha256=artifact.binary_sha256,
            allow_binary_override=False,
        )
        verified = verify_extracted_engine_cache(
            self.engine_cache_dir,
            platform_tag=artifact.platform_tag,
            engine_build=artifact.engine_build,
            run_version_probe=self.run_version_probe,
        )
        self._verified_engine = verified
        return Path(verified.binary_path)

    def _prepare_profile_dirs_and_env(
        self,
        prof: ProfileRecord,
        spec: SandboxRuntimeSpec,
    ) -> tuple[Path, dict[str, str]]:
        spec.user_data_dir.mkdir(parents=True, exist_ok=True)
        cleanup_stale_chromium_singleton_locks(spec.user_data_dir)
        (spec.user_data_dir / "DevToolsActivePort").unlink(missing_ok=True)

        dl_dir = (
            self.artifacts_root / prof.profile_id / "exchange" / "downloads"
            if self.artifacts_root is not None
            else spec.user_data_dir / "Downloads"
        )
        dl_dir.mkdir(parents=True, exist_ok=True)

        sync_chromium_theme_preferences(
            spec.user_data_dir,
            prof.color_scheme,
            screen_width=None,
            screen_height=None,
            download_dir=str(dl_dir),
        )
        env = {k: v for k, v in os.environ.items() if k != "FONTCONFIG_FILE"}
        env["CLOAKBROWSER_AUTO_UPDATE"] = "false"
        tz = (prof.timezone or spec.effective_timezone or "").strip()
        if tz:
            env["TZ"] = tz
        return dl_dir, env

    def _start_caffeinate(self, browser_pid: int) -> Any:
        if not self.prevent_idle_sleep or platform.system() != "Darwin":
            return None
        if not Path("/usr/bin/caffeinate").is_file():
            return None
        with suppress(OSError):
            return subprocess.Popen(
                ["/usr/bin/caffeinate", "-i", "-w", str(browser_pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        return None

    async def _wait_for_devtools_port(self, proc: Any, user_data_dir: Path) -> int | None:
        for _ in range(10):
            if proc.poll() is not None:
                return None
            cdp_port = _read_devtools_port(user_data_dir)
            if cdp_port is not None:
                return cdp_port
            await asyncio.sleep(0.05)
        return None

    async def spawn(
        self,
        prof: ProfileRecord,
        spec: SandboxRuntimeSpec,
        *,
        proxy_url: str | None = None,
    ) -> HostMacosSandboxHandle:
        if prof.fingerprint_platform != "macos":
            raise UnsupportedPlatformError(prof.fingerprint_platform, self.supported_platforms)

        chrome_bin = self.resolve_and_verify_engine()
        dl_dir, env = self._prepare_profile_dirs_and_env(prof, spec)

        bridge: LocalAuthProxyBridge | None = None
        if proxy_url:
            bridge = LocalAuthProxyBridge(proxy_url)
            await bridge.start()

        try:
            argv = build_macos_cloakbrowser_launch_argv(
                prof,
                spec,
                chrome_binary=chrome_bin,
                proxy_url=bridge.local_proxy_url if bridge is not None else None,
            )
            proc = subprocess.Popen(
                argv,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except BaseException:
            if bridge is not None:
                await bridge.stop()
            raise

        handle = HostMacosSandboxHandle(
            profile_id=prof.profile_id,
            pid=proc.pid,
            process=proc,
            user_data_dir=spec.user_data_dir,
            downloads_dir=dl_dir,
            proxy_bridge=bridge,
        )
        try:
            handle.caffeinate_proc = self._start_caffeinate(proc.pid)
            handle.cdp_port = await self._wait_for_devtools_port(proc, spec.user_data_dir)
        except BaseException:
            await self.stop(prof.profile_id, handle, max_wait_sec=2.0)
            raise
        return handle

    def is_interactive_window_alive(self, profile_id: str, handle: HostMacosSandboxHandle) -> bool:
        del profile_id
        if handle.manually_stopped:
            return False
        return handle.process.poll() is None

    def is_process_alive(self, profile_id: str, handle: HostMacosSandboxHandle) -> bool:
        return self.is_interactive_window_alive(profile_id, handle)

    async def activate_window(self, profile_id: str, handle: HostMacosSandboxHandle) -> bool:
        if not self.is_interactive_window_alive(profile_id, handle):
            return False
        return await asyncio.to_thread(self._activate_window_fn, handle.pid)

    async def _terminate_browser_process(self, handle: HostMacosSandboxHandle, *, max_wait_sec: float) -> None:
        cdp_port = handle.cdp_port or _read_devtools_port(handle.user_data_dir)
        if handle.process.poll() is None and cdp_port is not None:
            await self._try_cdp_close(cdp_port, timeout_sec=min(2.0, max_wait_sec))
            if await _wait_for_browser_group_exit(handle, min(2.0, max_wait_sec)):
                return

        # The process group can still contain helpers after its leader exits.
        try:
            if not _signal_browser_group(handle.pid, signal.SIGTERM):
                return
            if await _wait_for_browser_group_exit(handle, max(0.5, max_wait_sec)):
                return
            if not _signal_browser_group(handle.pid, signal.SIGKILL):
                return
        except PermissionError:
            if await _wait_for_browser_group_exit(handle, 3.0):
                return
            raise
        if not await _wait_for_browser_group_exit(handle, 3.0):
            raise TimeoutError("browser process group did not exit")

    async def stop(self, profile_id: str, handle: HostMacosSandboxHandle, *, max_wait_sec: float = 15.0) -> None:
        del profile_id
        handle.manually_stopped = True
        try:
            _stop_caffeinate_proc(handle.caffeinate_proc)
            await self._terminate_browser_process(handle, max_wait_sec=max_wait_sec)
        finally:
            if handle.proxy_bridge is not None:
                with suppress(Exception):
                    await handle.proxy_bridge.stop()
            cleanup_stale_chromium_singleton_locks(handle.user_data_dir)

    async def _try_cdp_close(self, cdp_port: int, *, timeout_sec: float = 2.0) -> None:
        import websockets

        with suppress(Exception):
            version_info = await _fetch_loopback_cdp_json(cdp_port, "/json/version", timeout=1.0)
            ws_url = version_info.get("webSocketDebuggerUrl") if isinstance(version_info, dict) else None
            if ws_url:
                async with websockets.connect(
                    ws_url,
                    open_timeout=1.5,
                    max_size=_CDP_WS_MAX_BYTES,
                    proxy=None,
                ) as ws:
                    await asyncio.wait_for(
                        ws.send(json.dumps({"id": 1, "method": "Browser.close", "params": {}})),
                        timeout=timeout_sec,
                    )

    async def refresh_egress(self, profile_id: str, handle: HostMacosSandboxHandle, rules: EgressRuleSet) -> None:
        del profile_id, handle, rules
        return None

    async def forward_input(self, profile_id: str, handle: HostMacosSandboxHandle, event: InputEventFrame) -> None:
        del profile_id, handle, event
        return None

    async def capture_preview(self, profile_id: str, handle: HostMacosSandboxHandle) -> bytes | None:
        if not self.is_interactive_window_alive(profile_id, handle):
            return None
        cdp_port = handle.cdp_port or _read_devtools_port(handle.user_data_dir)
        handle.cdp_port = cdp_port
        if self._capture_window_fn is not None:
            return self._capture_window_fn(handle.pid, cdp_port)
        native_png = await asyncio.to_thread(_default_macos_capture_window, handle.pid, cdp_port)
        if native_png:
            return native_png
        if cdp_port is not None:
            return await _cdp_capture_screenshot(cdp_port)
        return None

    async def read_pending_write_bytes(self, profile_id: str, handle: HostMacosSandboxHandle) -> int | None:
        del profile_id, handle
        return 0

    @asynccontextmanager
    async def open_cdp_tunnel(self, profile_id: str, handle: HostMacosSandboxHandle):
        import websockets

        cdp_port = handle.cdp_port or _read_devtools_port(handle.user_data_dir)
        handle.cdp_port = cdp_port
        if cdp_port is None:
            raise RuntimeError(f"cdp_port_unavailable:{profile_id}")
        version_info = await _fetch_loopback_cdp_json(cdp_port, "/json/version", timeout=2.0)
        ws_url = version_info.get("webSocketDebuggerUrl") if isinstance(version_info, dict) else None
        if not ws_url:
            raise RuntimeError(f"cdp_ws_unavailable:{profile_id}")

        incoming: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        async with websockets.connect(
            ws_url,
            open_timeout=5.0,
            max_size=_CDP_WS_MAX_BYTES,
            proxy=None,
        ) as ws:
            async def _pump() -> None:
                try:
                    async for raw_msg in ws:
                        await incoming.put({"event": "cdp_message", "data": str(raw_msg)})
                except Exception:
                    pass
                finally:
                    await incoming.put({"event": "cdp_closed", "reason": "host_cdp_closed"})

            pump_task = asyncio.create_task(_pump())
            try:
                async def _send_text(text: str) -> None:
                    await ws.send(text)

                yield CdpBackendBridge(send_text=_send_text, incoming=incoming)
            finally:
                pump_task.cancel()
                with suppress(asyncio.CancelledError, Exception):
                    await pump_task

    def subscribe_frames(self, profile_id: str) -> asyncio.Queue[bytes]:
        q: asyncio.Queue[bytes] = asyncio.Queue(maxsize=64)
        self._frame_subscribers.setdefault(profile_id, set()).add(q)
        return q

    def unsubscribe_frames(self, profile_id: str, queue: asyncio.Queue[bytes]) -> None:
        subs = self._frame_subscribers.get(profile_id)
        if subs is not None:
            subs.discard(queue)
