"""Browser Runner managing display, audio, CloakBrowser process and exit observation."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import signal
import subprocess
import time
import urllib.request
import uuid
from collections import OrderedDict
from pathlib import Path
from typing import Any

from cbrowser.domain.models import ConfigVersionSnapshot, ProfileConfig
from cbrowser.domain.runtime_policy import ExitReason
from cbrowser.engine_artifacts import (
    current_linux_platform_tag,
    enforce_pinned_engine_env,
    verify_extracted_engine_cache,
)
from cbrowser.shared.egress_plan import (
    PROXY_CREDENTIALS_CHANGED,
    ProfileEgressPlan,
    ProxyCredentialsChangedError,
    resolve_runtime_egress_plan,
)
from cbrowser.extensions.manifest import (
    EXTENSION_ASSET_ID_RE,
    EXTENSION_MOUNT_ROOT,
    EXTENSION_UNAVAILABLE,
    verify_extension_directory,
)
from cloakbrowser.browser import seed_widevine_hint

from .cdp_guard import CdpGuard
from cloakbrowser.browser import _VIEWPORT_UNSET

from .stealth_launch import (
    build_stealth_launch_spec,
    launch_stealth_native,
)
from .event_storage import EventStorage, atomic_write_json
from .fontconfig import (
    FONT_SET_MOUNT_ROOT,
    FONT_SET_UNAVAILABLE,
    FontConfigUnavailableError,
    profile_font_dirs,
    prepare_profile_fontconfig,
)
from .font_verification import verify_mounted_font_set
from .profile_defaults import (
    SEARCH_DEFAULTS_RETRY_FILE,
    run_search_defaults_initialization,
)
from .protocol import RuntimeEventRecord, RuntimeStateRecord
from .security import validate_runtime_id

logger = logging.getLogger("cbrowser.runtime_agent.runner")

PROXY_CREDENTIALS_PATH = Path("/run/cbrowser/proxy_credentials.json")


class ExtensionUnavailableError(RuntimeError):
    """Fail closed when bound managed extensions are missing or tampered (t104)."""

    def __init__(self) -> None:
        super().__init__(EXTENSION_UNAVAILABLE)


def resolve_browser_egress_plan(
    config: ProfileConfig,
    snapshot: ConfigVersionSnapshot,
    credentials_path: Path = PROXY_CREDENTIALS_PATH,
) -> ProfileEgressPlan:
    """Resolve the Profile egress plan from frozen snapshot and credentials file."""
    return resolve_runtime_egress_plan(
        config.proxy_id,
        snapshot.proxy_credential_revision,
        credentials_path,
    )


def load_config_snapshot(
    profile_id: str,
    config_snapshot_path: Path,
) -> tuple[ConfigVersionSnapshot, ProfileConfig]:
    """Validate the frozen config before creating runtime paths or processes."""
    validate_runtime_id(profile_id)
    if not config_snapshot_path.is_file():
        raise ValueError("Config snapshot file not found")
    try:
        snapshot = ConfigVersionSnapshot.model_validate(
            json.loads(config_snapshot_path.read_text(encoding="utf-8"))
        )
    except Exception as exc:  # noqa: BLE001 - corrupted config snapshot file wrapped into ValueError
        logger.error("Failed to parse config snapshot (%s)", type(exc).__name__)
        raise ValueError("Invalid config snapshot format") from None
    validate_runtime_id(snapshot.profile_id)
    if snapshot.version < 1:
        raise ValueError("Invalid config snapshot version")
    if snapshot.profile_id != profile_id:
        raise ValueError("profile_id mismatch")
    try:
        config = ProfileConfig.model_validate(snapshot.config)
    except Exception as exc:  # noqa: BLE001 - config schema validation error wrapped into ValueError
        logger.error("Invalid ProfileConfig (%s)", type(exc).__name__)
        raise ValueError("ProfileConfig validation failed") from None
    return snapshot, config


class BrowserRunner:
    """Manages the full lifecycle of Xvfb, Openbox, PulseAudio, and CloakBrowser."""

    def __init__(
        self,
        profile_id: str,
        runtime_instance_id: str,
        config_snapshot_path: Path | str,
        run_dir: Path | str,
        user_data_dir: Path | str,
        events_dir: Path | str | None = None,
        engine_cache_dir: Path | str = "/data/engine-cache",
        display: str = ":99",
        engine_build: str | None = None,
        extension_mount_root: Path | str | None = None,
    ) -> None:
        self.profile_id = validate_runtime_id(profile_id)
        self.runtime_instance_id = validate_runtime_id(runtime_instance_id)
        self.config_snapshot_path = Path(config_snapshot_path)
        self.run_dir = Path(run_dir)
        self.user_data_dir = Path(user_data_dir)
        self.events_dir = Path(events_dir) if events_dir else self.run_dir
        self.engine_cache_dir = Path(engine_cache_dir)
        self.display = display
        self.extension_mount_root = (
            Path(extension_mount_root)
            if extension_mount_root is not None
            else EXTENSION_MOUNT_ROOT
        )
        if engine_build is not None and (
            not isinstance(engine_build, str)
            or not re.fullmatch(r"\d+\.\d+\.\d+\.\d+(?:\.\d+)?(?:-pro)?", engine_build)
        ):
            raise ValueError("Invalid initialized engine build")
        self.engine_build = engine_build

        # 1. Strictly validate immutable configuration snapshot before starting
        self.snapshot, self.profile_config = load_config_snapshot(
            self.profile_id, self.config_snapshot_path
        )
        self.config_version = self.snapshot.version

        self.event_storage = EventStorage(self.events_dir)
        self.pulse_dir = self.run_dir / "pulse"
        self.openbox_dir = self.run_dir / "openbox"
        self.x11_dir = Path("/tmp/.X11-unix")
        self.x11_config_dir = self.run_dir / "x11-config"
        self.xauth_path = self.run_dir / "Xauthority"
        self.runner_info_file = self.run_dir / "runner_info.json"

        self.fontconfig_path: Path | None = None
        self.font_verification: dict | None = None
        self.xvfb_proc: subprocess.Popen[Any] | None = None
        self.openbox_proc: subprocess.Popen[Any] | None = None
        self.chrome_pid: int | None = None
        self.cdp_port: int | None = None
        self._chrome_port: int = 0
        self._cdp_guard: CdpGuard | None = None
        self.browser_ws_url: str | None = None
        self.browser_context: Any = None
        self.browser_version: str | None = None
        # t113 AC-006: license key for the shared native launch spec; the
        # Playwright path reads it from env internally.
        self._license_key: str | None = os.environ.get("CLOAKBROWSER_LICENSE_KEY")
        self.engine_artifact_info: dict[str, Any] | None = None
        self.is_running = False
        self.exit_task: asyncio.Task[None] | None = None
        self._search_defaults_retry_task: asyncio.Task[None] | None = None
        # Bounded dedupe window for retry request ids (review
        # t022_code_f015): only the most recent ids are remembered.
        self._search_defaults_processed_requests: OrderedDict[str, None] = (
            OrderedDict()
        )

    def _resolve_extension_paths(self, cfg: ProfileConfig) -> list[str] | None:
        if not cfg.allow_extensions or not cfg.extension_ids:
            return None
        resolved: list[str] = []
        seen_chromium_ids: set[str] = set()
        for asset_id in cfg.extension_ids:
            if not EXTENSION_ASSET_ID_RE.fullmatch(asset_id):
                raise ExtensionUnavailableError()
            ext_dir = self.extension_mount_root / asset_id
            if ext_dir.is_symlink() or not ext_dir.is_dir():
                raise ExtensionUnavailableError()
            verdict = verify_extension_directory(ext_dir, expected_asset_id=asset_id)
            if not verdict["ok"] or not verdict.get("chromium_id"):
                raise ExtensionUnavailableError()
            cid = str(verdict["chromium_id"])
            if cid in seen_chromium_ids:
                raise ExtensionUnavailableError()
            seen_chromium_ids.add(cid)
            resolved.append(str(ext_dir))
        return resolved

    def resolve_engine_binary(self) -> Path:
        """Verify and resolve the approved pinned Linux build; fail closed on drift."""
        target = current_linux_platform_tag()
        enforce_pinned_engine_env(
            os.environ,
            expected_build=self.engine_build,
            allow_binary_override=False,
        )
        verification = verify_extracted_engine_cache(
            self.engine_cache_dir,
            platform_tag=target,
            engine_build=self.engine_build,
            run_version_probe=True,
        )
        self.browser_version = verification.engine_build
        self.engine_artifact_info = verification.to_dict()
        return Path(verification.binary_path)

    def setup_pulse(self) -> tuple[Path, Path]:
        """Configure and start PulseAudio daemon with 48000Hz null sink."""
        self.pulse_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.pulse_dir.chmod(0o700)
        cookie_path = self.pulse_dir / "pulse.cookie"
        sock_path = self.pulse_dir / "pulse.sock"

        if not cookie_path.exists() or cookie_path.stat().st_size != 256:
            cookie_path.write_bytes(os.urandom(256))
        cookie_path.chmod(0o600)

        config_dir = self.pulse_dir / "config"
        config_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        config_dir.chmod(0o700)
        daemon_conf = config_dir / "daemon.conf"
        daemon_conf.write_text(
            "default-sample-rate = 48000\n"
            "alternate-sample-rate = 48000\n"
            # The virtual sink is the Agent's audio readiness anchor; the
            # default 20s idle timeout makes the daemon (and its socket)
            # disappear whenever Chrome is not actively playing audio.
            "exit-idle-time = -1\n",
            encoding="utf-8",
        )
        daemon_conf.chmod(0o600)

        pulse_pa = self.pulse_dir / "pulse.pa"
        pulse_pa.write_text(
            f"load-module module-native-protocol-unix auth-anonymous=0 "
            f"auth-cookie={cookie_path} socket={sock_path}\n"
            f"load-module module-null-sink sink_name=cbrowser_sink rate=48000 "
            f'format=s16le channels=2 sink_properties=device.description="Virtual"\n'
            f"set-default-sink cbrowser_sink\n",
            encoding="utf-8",
        )
        pulse_pa.chmod(0o600)

        env = dict(os.environ)
        env["PULSE_CONFIG_PATH"] = str(config_dir)
        env["PULSE_COOKIE"] = str(cookie_path)

        proc = subprocess.run(
            [
                "pulseaudio",
                "--system=false",
                "--daemonize=yes",
                "--fail=yes",
                f"--file={pulse_pa}",
                "-n",
            ],
            env=env,
            capture_output=True,
            check=False,
        )
        if proc.returncode != 0 and not sock_path.exists():
            err = proc.stderr.decode().strip()
            logger.error("Failed to start PulseAudio daemon: %s", err)
            raise RuntimeError(f"PulseAudio start failed: {err}")

        logger.info("PulseAudio initialized at 48000Hz (socket=%s)", sock_path)
        return sock_path, cookie_path

    @staticmethod
    def _clear_stale_x11_state(lock_path: Path, sock_path: Path) -> None:
        """Drop X11 leftovers only when staleness is actually proven.

        Proven means one of: the lock names a PID that no longer exists,
        or — with no lock at all — the socket refuses connections. A
        missing lock alone proves nothing about the socket: a live X
        server whose lock was removed externally keeps its socket
        (review t022_code_f012).
        """
        if lock_path.exists():
            try:
                holder = int(lock_path.read_text(encoding="utf-8").strip())
            except (OSError, ValueError):
                # An unreadable or corrupt lock cannot prove the display is
                # stale; keep the lock and its socket untouched.
                raise RuntimeError(
                    "X display lock cannot be verified as stale; refusing to remove it"
                ) from None
            try:
                os.kill(holder, 0)
            except ProcessLookupError:
                pass
            except PermissionError:
                raise RuntimeError("X display is held by another process") from None
            else:
                raise RuntimeError("X display is already in use")
            lock_path.unlink(missing_ok=True)
            sock_path.unlink(missing_ok=True)
            return
        if not sock_path.exists():
            return
        import socket as _socket

        probe = _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM)
        try:
            probe.settimeout(1.0)
            probe.connect(str(sock_path))
        except (ConnectionRefusedError, FileNotFoundError):
            sock_path.unlink(missing_ok=True)
        except OSError:
            raise RuntimeError(
                "X display socket cannot be verified as stale; refusing to remove it"
            ) from None
        else:
            raise RuntimeError("X display is already in use") from None
        finally:
            probe.close()

    def setup_display(self, width: int = 1920, height: int = 1080) -> Path:
        """Configure Xauthority, start Xvfb, and launch Openbox."""
        self.x11_dir.mkdir(parents=True, exist_ok=True)
        self.x11_config_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.x11_config_dir.chmod(0o700)
        cookie_file = self.x11_config_dir / "cookie.hex"
        mcookie = os.urandom(16).hex()
        cookie_file.write_text(mcookie, encoding="utf-8")
        cookie_file.chmod(0o600)

        self.xauth_path.touch(mode=0o600, exist_ok=True)
        subprocess.run(
            [
                "xauth",
                "-q",
                "-f",
                str(self.xauth_path),
                "add",
                self.display,
                ".",
                mcookie,
            ],
            env=dict(os.environ),
            check=True,
        )
        self.xauth_path.chmod(0o600)

        xvfb_cmd = [
            "Xvfb",
            self.display,
            "-auth",
            str(self.xauth_path),
            "-screen",
            "0",
            f"{width}x{height}x24",
            "-dpi",
            "96",
            "+extension",
            "MIT-SHM",
            "+extension",
            "XTEST",
            "+extension",
            "XFIXES",
            "-nolisten",
            "tcp",
        ]
        display_num = self.display.lstrip(":")
        sock_path = self.x11_dir / f"X{display_num}"
        lock_path = Path(f"/tmp/.X{display_num}-lock")

        # Remove only a stale lock whose owner is gone; a live display is an error.
        self._clear_stale_x11_state(lock_path, sock_path)

        self.xvfb_proc = subprocess.Popen(
            xvfb_cmd,
            env=dict(os.environ),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        logger.info("Started Xvfb on %s (pid %d)", self.display, self.xvfb_proc.pid)

        display_num = self.display.lstrip(":")
        sock_path = self.x11_dir / f"X{display_num}"
        for _ in range(50):
            if sock_path.exists():
                break
            time.sleep(0.05)

        if not sock_path.exists():
            xvfb_err = (
                self.xvfb_proc.stderr.read().decode() if self.xvfb_proc.stderr else ""
            )
            logger.error("Xvfb failed: %s", xvfb_err)
            raise RuntimeError(
                f"Xvfb failed to create X11 socket at {sock_path}: {xvfb_err}"
            )

        self.openbox_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.openbox_dir.chmod(0o700)
        rc_file = self.openbox_dir / "rc.xml"
        rc_file.write_text(
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<openbox_config xmlns="http://openbox.org/3.4/rc">\n'
            "  <applications>\n"
            '    <application class="*">\n'
            "      <maximized>yes</maximized>\n"
            "      <decor>no</decor>\n"
            "    </application>\n"
            "  </applications>\n"
            "</openbox_config>\n",
            encoding="utf-8",
        )
        rc_file.chmod(0o600)
        env = dict(os.environ)
        env["DISPLAY"] = self.display
        env["XAUTHORITY"] = str(self.xauth_path)
        self.openbox_proc = subprocess.Popen(
            ["openbox", "--config-file", str(rc_file)],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        logger.info(
            "Started Openbox on %s (pid %d)", self.display, self.openbox_proc.pid
        )
        return self.xauth_path

    def _browser_environment(
        self,
        pulse_sock: Path,
        pulse_cookie: Path,
        wrapper_path: Path,
        fontconfig_path: Path | None = None,
    ) -> dict[str, str]:
        """Build an explicit child environment instead of mutating ``os.environ``."""
        env = dict(os.environ)
        for forbidden_var in (
            "CLOAKBROWSER_DOWNLOAD_URL",
            "CLOAKBROWSER_SKIP_CHECKSUM",
            "CLOAKBROWSER_LICENSE_KEY",
        ):
            env.pop(forbidden_var, None)
        env.update(
            {
                "DISPLAY": self.display,
                "XAUTHORITY": str(self.xauth_path),
                "PULSE_SERVER": f"unix:{pulse_sock}",
                "PULSE_COOKIE": str(pulse_cookie),
                "CLOAKBROWSER_BINARY_PATH": str(wrapper_path),
                "CLOAKBROWSER_CACHE_DIR": str(self.engine_cache_dir),
                "CLOAKBROWSER_AUTO_UPDATE": "false",
            }
        )
        pinned_build = self.browser_version or self.engine_build
        if pinned_build:
            env["CLOAKBROWSER_VERSION"] = pinned_build
        # A profile only sees its CJK bundle when a generated fontconfig file
        # was prepared for it; otherwise the variable must not leak in from
        # the runner's own environment.
        env.pop("FONTCONFIG_FILE", None)
        # Strip ambient container/daemon proxy variables (e.g. OrbStack transparent
        # proxy injection) so a Profile only ever uses the explicit egress plan
        # passed through CloakBrowser SDK ``proxy=``, never an ambient host proxy.
        for proxy_var in (
            "HTTP_PROXY",
            "HTTPS_PROXY",
            "ALL_PROXY",
            "NO_PROXY",
            "http_proxy",
            "https_proxy",
            "all_proxy",
            "no_proxy",
        ):
            env.pop(proxy_var, None)
        if fontconfig_path is not None:
            env["FONTCONFIG_FILE"] = str(fontconfig_path)
        return env

    # Chromium Preferences values for the native shell theme (spike
    # s027, verified on the pinned engine): 1 = light, 2 = dark.
    _NATIVE_COLOR_SCHEMES = {"light": 1, "dark": 2}

    def _apply_native_color_scheme(self, color_scheme: str) -> None:
        """Merge the bound color scheme into this Profile's Preferences.

        Writes ``browser.theme.color_scheme2`` for the native shell
        and pins ``extensions.theme.system_theme`` to 0 so the
        Chromium built-in theme (not a GTK system theme) decides the
        shell appearance. Existing Preferences content is preserved;
        a missing, unreadable or malformed Preferences file starts
        from an empty document, matching Chromium's own recovery.
        Write failures propagate (fail-closed): the caller treats a
        scheme that cannot be recorded as a start failure.
        """
        preferences_path = self.user_data_dir / "Default" / "Preferences"
        preferences: dict[str, Any] = {}
        try:
            parsed = json.loads(
                preferences_path.read_text(encoding="utf-8")
            )
        except (OSError, ValueError):
            parsed = None
        if isinstance(parsed, dict):
            preferences = parsed

        def _section(parent: dict[str, Any], key: str) -> dict[str, Any]:
            child = parent.get(key)
            if not isinstance(child, dict):
                child = {}
                parent[key] = child
            return child

        _section(_section(preferences, "browser"), "theme")[
            "color_scheme2"
        ] = self._NATIVE_COLOR_SCHEMES[color_scheme]
        _section(_section(preferences, "extensions"), "theme")[
            "system_theme"
        ] = 0
        preferences_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(preferences_path, preferences)

    async def _resolve_browser_version(self) -> tuple[str | None, str | None]:
        """Read CDP ``Browser.getVersion`` product and userAgent (AC-010).

        Once the persistent context is up, a Playwright CDP session can issue
        the browser-level command. This is observational only: any failure
        leaves both fields unset instead of blocking browser readiness.
        """
        try:
            context = self.browser_context
            if hasattr(context, "version"):
                # t113 AC-006: native CDP context exposes browser-level
                # commands directly; no Playwright driver needed.
                info = await context.version()
            else:
                pages = list(context.pages)
                page = pages[0] if pages else await context.new_page()
                session = await context.new_cdp_session(page)
                try:
                    info = await session.send("Browser.getVersion")
                finally:
                    await session.detach()
            product = info.get("product")
            user_agent = info.get("userAgent")
            return (
                product if isinstance(product, str) else None,
                user_agent if isinstance(user_agent, str) else None,
            )
        except Exception as exc:  # noqa: BLE001 - version observation is best-effort
            logger.warning(
                "Browser.getVersion unavailable (%s)", type(exc).__name__
            )
            return None, None

    async def start(self) -> None:
        """Initialize all subsystems and launch CloakBrowser."""
        cfg = self.profile_config
        width = cfg.screen_width
        height = cfg.screen_height

        # A generation is never relaunched: terminal journals recover independently
        # of a stale last-written cache, and incomplete generations require a new ID.
        if self.is_running:
            return
        prev_state = self.event_storage.get_instance_state(
            self.profile_id,
            self.runtime_instance_id,
            recover_terminal=True,
        )
        if prev_state is not None:
            if prev_state.state in ("stopped", "error"):
                logger.info("Terminal runtime launch suppressed")
                return
            raise RuntimeError("Runtime instance is already initialized")

        # Resolve the unified egress plan before starting any subsystem.
        # A missing file, malformed credentials or a stale credential
        # revision fails closed without launching the browser (AC-007/008).
        egress_plan = resolve_browser_egress_plan(
            cfg,
            self.snapshot,
            PROXY_CREDENTIALS_PATH,
        )

        chrome_bin = self.resolve_engine_binary()
        self.event_storage.save_state(
            RuntimeStateRecord(
                profile_id=self.profile_id,
                runtime_instance_id=self.runtime_instance_id,
                config_version=self.config_version,
                state="starting",
            )
        )
        pulse_sock, pulse_cookie = self.setup_pulse()
        self.setup_display(width, height)

        self.user_data_dir.mkdir(parents=True, exist_ok=True)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        # t075: the bound set is verified where it is consumed — the
        # actual mount inside this container, through the Profile's own
        # generated fontconfig — before the browser launches.  Any
        # failure (missing binding or mount, broken manifest, platform
        # mismatch, missing files, an empty filtered view, or a CJK
        # capability mismatch) fails closed with font_set_unavailable;
        # the browser is never launched on unusable fonts and there is
        # no base-fonts fallback.  The verdict is kept for runner_info
        # so the Agent's health answer is this instance's conclusion.
        font_dirs = profile_font_dirs(
            cfg.fingerprint_platform, cfg.font_set_id
        )
        self.fontconfig_path = prepare_profile_fontconfig(
            self.run_dir,
            font_dirs,
            include_cjk_fonts=cfg.include_cjk_fonts,
            platform=cfg.fingerprint_platform,
        )
        verdict: dict | None = None
        if self.fontconfig_path is not None:
            verdict = await asyncio.to_thread(
                verify_mounted_font_set,
                mount_root=FONT_SET_MOUNT_ROOT,
                platform=cfg.fingerprint_platform,
                font_set_id=cfg.font_set_id,
                include_cjk_fonts=cfg.include_cjk_fonts,
                fontconfig_path=self.fontconfig_path,
            )
        if verdict is None or verdict["status"] != "verified":
            self.event_storage.save_state(
                RuntimeStateRecord(
                    profile_id=self.profile_id,
                    runtime_instance_id=self.runtime_instance_id,
                    config_version=self.config_version,
                    state="error",
                    exit_code=1,
                    exit_reason=FONT_SET_UNAVAILABLE,
                )
            )
            raise FontConfigUnavailableError()
        self.font_verification = verdict
        try:
            resolved_extension_paths = await asyncio.to_thread(
                self._resolve_extension_paths, cfg
            )
        except ExtensionUnavailableError:
            self.event_storage.save_state(
                RuntimeStateRecord(
                    profile_id=self.profile_id,
                    runtime_instance_id=self.runtime_instance_id,
                    config_version=self.config_version,
                    state="error",
                    exit_code=1,
                    exit_reason=EXTENSION_UNAVAILABLE,
                )
            )
            raise
        # SDK capability/proxy selection uses the real build version. Seed CDM
        # metadata with the real binary before the process-observation wrapper
        # changes the SDK executable path. The SDK remains the only launch path.
        seed_widevine_hint(self.user_data_dir, chrome_bin)
        # t099 (spike s027): the Profile color scheme must also drive the
        # native Chromium shell theme, not only the web preference passed
        # to the context below. Write the bound scheme into this
        # Profile's Preferences before launch; the write is fail-closed
        # (a profile that cannot record its scheme does not start with a
        # silently mismatched shell).
        self._apply_native_color_scheme(cfg.color_scheme)

        # Create wrapper to capture true Chrome process PID and exit code
        wrapper_path = self.run_dir / "chrome_wrapper.sh"
        pid_file = self.run_dir / "chrome.pid"
        exit_code_file = self.run_dir / "chrome.exit_code"
        pid_file.unlink(missing_ok=True)
        exit_code_file.unlink(missing_ok=True)

        wrapper_script = (
            f"#!/bin/bash\n"
            f'"{chrome_bin}" "$@" &\n'
            f"CPID=$!\n"
            f'echo "$CPID" > "{pid_file}"\n'
            f"wait $CPID\n"
            f"STATUS=$?\n"
            f'echo "$STATUS" > "{exit_code_file}"\n'
            f"exit $STATUS\n"
        )
        wrapper_path.write_text(wrapper_script, encoding="utf-8")
        wrapper_path.chmod(0o755)

        browser_env = self._browser_environment(
            pulse_sock, pulse_cookie, wrapper_path, self.fontconfig_path
        )

        extra_args: list[str] = [
            "--no-sandbox",
            "--window-position=0,0",
            f"--window-size={width},{height}",
            "--force-device-scale-factor=1",
            "--remote-debugging-port=0",
            "--remote-debugging-address=127.0.0.1",
            "--autoplay-policy=no-user-gesture-required",
            "--close-window-with-last-tab=never",
            f"--fingerprint-platform={cfg.fingerprint_platform}",
            "--fingerprint-noise=false",
            f"--fingerprint-screen-width={width}",
            f"--fingerprint-screen-height={height}",
            # GTK is present only for the file chooser; its IME reads a stale
            # keymap after Selkies remaps keycodes for composed text.
            "--disable-gtk-ime",
        ]
        if cfg.fingerprint_seed:
            extra_args.append(f"--fingerprint={cfg.fingerprint_seed}")

        # t075: no GPU vendor flag is ever passed.  The fixed engine
        # derives GPU identity from the persistent seed + platform
        # (spike s026); the old hand-picked vendor flag was passed
        # through with no validation and is abolished.

        if cfg.mute_audio:
            extra_args.append("--mute-audio")
        if cfg.restore_session:
            extra_args.append("--restore-last-session")

        # t113 AC-008: bound Chromium renderer processes per profile container.
        raw_renderer_limit = os.environ.get("CBROWSER_RENDERER_PROCESS_LIMIT", "2").strip()
        try:
            renderer_limit = int(raw_renderer_limit)
        except ValueError:
            renderer_limit = 2
        if renderer_limit > 0:
            extra_args.append(f"--renderer-process-limit={renderer_limit}")

        extra_args.extend(egress_plan.extra_browser_args)

        active_port_file = self.user_data_dir / "DevToolsActivePort"
        active_port_file.unlink(missing_ok=True)

        async def _await_browser_ws_url(proc: Any | None = None) -> str:
            for _ in range(100):
                if proc is not None and proc.returncode is not None:
                    raise RuntimeError(
                        f"Browser wrapper exited prematurely (rc={proc.returncode})"
                    )
                if pid_file.exists():
                    try:
                        parsed_pid = int(pid_file.read_text().strip())
                        if parsed_pid > 0:
                            self.chrome_pid = parsed_pid
                            break
                    except (OSError, ValueError):
                        pass
                await asyncio.sleep(0.1)
            if not self.chrome_pid:
                raise RuntimeError("Failed to resolve Chrome PID from wrapper")

            for _ in range(100):
                if proc is not None and proc.returncode is not None:
                    raise RuntimeError(
                        f"Browser wrapper exited before writing CDP port (rc={proc.returncode})"
                    )
                if active_port_file.exists():
                    try:
                        lines = active_port_file.read_text().splitlines()
                        if lines:
                            parsed_port = int(lines[0])
                            if parsed_port > 0:
                                self._chrome_port = parsed_port
                                break
                    except (OSError, ValueError, IndexError):
                        pass
                await asyncio.sleep(0.1)
            if not self._chrome_port:
                raise RuntimeError(f"Failed to resolve CDP port from {active_port_file}")

            ws_url = await self._discover_browser_ws_url()
            if not ws_url:
                raise RuntimeError("Failed to obtain webSocketDebuggerUrl from Chrome")
            self.browser_ws_url = ws_url
            return ws_url

        logger.info(
            "Launching CloakBrowser natively (profile=%s, instance=%s)...",
            self.profile_id,
            self.runtime_instance_id,
        )

        # CloakBrowser resolves binary/cache/license from launch env before
        # spawning the wrapper. Scope the process-wide mutation to spec + spawn.
        previous_binary = os.environ.get("CLOAKBROWSER_BINARY_PATH")
        previous_cache = os.environ.get("CLOAKBROWSER_CACHE_DIR")
        os.environ["CLOAKBROWSER_BINARY_PATH"] = str(wrapper_path)
        os.environ["CLOAKBROWSER_CACHE_DIR"] = str(self.engine_cache_dir)
        try:
            spec = await build_stealth_launch_spec(
                user_data_dir=str(self.user_data_dir),
                headless=False,
                proxy=egress_plan.proxy_url,
                args=extra_args,
                stealth_args=True,
                user_agent=None,
                viewport=_VIEWPORT_UNSET,
                locale=cfg.locale,
                timezone=cfg.timezone,
                color_scheme=cfg.color_scheme,
                geoip=cfg.geoip,
                allow_extensions=cfg.allow_extensions,
                extension_paths=resolved_extension_paths,
                license_key=self._license_key,
                browser_version=self.browser_version,
                release_channel=None,
                kwargs={"env": browser_env},
            )
            self.browser_context = await launch_stealth_native(
                wrapper_path=wrapper_path,
                user_data_dir=str(self.user_data_dir),
                spec=spec,
                env=browser_env,
                browser_ws_url_ready=_await_browser_ws_url,
            )
        finally:
            if previous_binary is None:
                os.environ.pop("CLOAKBROWSER_BINARY_PATH", None)
            else:
                os.environ["CLOAKBROWSER_BINARY_PATH"] = previous_binary
            if previous_cache is None:
                os.environ.pop("CLOAKBROWSER_CACHE_DIR", None)
            else:
                os.environ["CLOAKBROWSER_CACHE_DIR"] = previous_cache
        logger.info("CloakBrowser native CDP context initialized")

        if not self.chrome_pid or not self._chrome_port or not self.browser_ws_url:
            await _await_browser_ws_url(None)

        self._cdp_guard = CdpGuard(self._chrome_port)
        self.cdp_port = await self._cdp_guard.start()

        browser_product, browser_user_agent = await self._resolve_browser_version()

        await self._configure_window(width, height)
        # Default-search setup is best-effort (D1=B) and runs before
        # publishing runner_info.json / running state so the temporary
        # chrome://settings page is closed before any Agent or CDP consumer
        # sees readiness (fast DOM fill keeps this around ~4s).
        await run_search_defaults_initialization(
            self.browser_context,
            self.user_data_dir,
            self.run_dir,
            set_google_default=cfg.set_google_default,
            runtime_instance_id=self.runtime_instance_id,
        )
        self.is_running = True

        # Write runner_info.json for the independent Agent process to consume
        runner_info = {
            "profile_id": self.profile_id,
            "runtime_instance_id": self.runtime_instance_id,
            "config_version": self.config_version,
            "cdp_port": self.cdp_port,
            "browser_ws_url": self.browser_ws_url,
            "display": self.display,
            "pulse_sock": str(pulse_sock),
            "pulse_cookie": str(pulse_cookie),
            "xauth_path": str(self.xauth_path),
            "browser_pid": self.chrome_pid,
            "runner_pid": os.getpid(),
            "engine_build": self.engine_build or self.browser_version,
            "engine_artifact": self.engine_artifact_info,
            "browser_product": browser_product,
            "browser_user_agent": browser_user_agent,
            "font_verification": self.font_verification,
        }
        self.event_storage.save_state(
            RuntimeStateRecord(
                profile_id=self.profile_id,
                runtime_instance_id=self.runtime_instance_id,
                config_version=self.config_version,
                state="running",
                browser_pid=self.chrome_pid,
            )
        )
        atomic_write_json(self.runner_info_file, runner_info)
        logger.info("Runner ready (browser_pid=%d)", self.chrome_pid)

        # Monitor Chrome process exit in background
        self.exit_task = asyncio.create_task(self._wait_for_chrome_exit(exit_code_file))
        self._search_defaults_retry_task = asyncio.create_task(
            self._watch_search_defaults_retries()
        )

    async def _process_search_defaults_retry(self) -> bool:
        """Consume one fenced retry request against the live browser context.

        Returns True when a request file was consumed. Requests naming another
        profile or a stale instance are rejected; a repeated request_id is an
        idempotent no-op. The browser is never restarted and existing tabs are
        untouched (initialization only opens and closes its own page).
        """
        request_path = self.run_dir / SEARCH_DEFAULTS_RETRY_FILE
        if not request_path.exists():
            return False
        try:
            request = json.loads(request_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            request_path.unlink(missing_ok=True)
            return True
        request_path.unlink(missing_ok=True)
        if (
            not isinstance(request, dict)
            or request.get("profile_id") != self.profile_id
            or request.get("runtime_instance_id") != self.runtime_instance_id
            or not isinstance(request.get("request_id"), str)
            or not request["request_id"]
        ):
            logger.warning("Search defaults retry rejected: identity mismatch")
            return True
        request_id = request["request_id"]
        if request_id in self._search_defaults_processed_requests:
            self._search_defaults_processed_requests.move_to_end(request_id)
            return True
        self._search_defaults_processed_requests[request_id] = None
        while len(self._search_defaults_processed_requests) > 64:
            self._search_defaults_processed_requests.popitem(last=False)
        await run_search_defaults_initialization(
            self.browser_context,
            self.user_data_dir,
            self.run_dir,
            set_google_default=self.profile_config.set_google_default,
            runtime_instance_id=self.runtime_instance_id,
            request_id=request_id,
        )
        return True

    async def _watch_search_defaults_retries(self) -> None:
        while True:
            try:
                await self._process_search_defaults_retry()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - watcher must survive bad requests
                logger.warning(
                    "Search defaults retry processing failed (%s)",
                    type(exc).__name__,
                )
            await asyncio.sleep(0.5)

    async def _discover_browser_ws_url(self) -> str | None:
        """Poll Chrome's /json/version for the browser-level WS endpoint."""
        url = f"http://127.0.0.1:{self._chrome_port}/json/version"

        def _get_ws_url() -> str | None:
            with urllib.request.urlopen(url, timeout=1.0) as resp:
                data = json.loads(resp.read().decode())
                return data.get("webSocketDebuggerUrl")

        for _ in range(50):
            try:
                found = await asyncio.to_thread(_get_ws_url)
                if found:
                    return found
            except Exception:  # noqa: BLE001 - poll until Chrome is ready
                pass
            await asyncio.sleep(0.1)
        return None

    async def _configure_window(self, width: int, height: int) -> None:
        """Resize the actual Chrome window before publishing readiness."""
        env = dict(
            os.environ,
            DISPLAY=self.display,
            XAUTHORITY=str(self.xauth_path),
        )

        def _do_configure() -> bool:
            result = subprocess.run(
                ["xdotool", "search", "--onlyvisible", "--pid", str(self.chrome_pid)],
                env=env,
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
            windows = result.stdout.splitlines()
            if result.returncode == 0 and windows:
                for window in windows:
                    subprocess.run(
                        ["xdotool", "windowsize", window, str(width), str(height)],
                        env=env,
                        capture_output=True,
                        check=True,
                        timeout=2,
                    )
                    subprocess.run(
                        ["xdotool", "windowmove", window, "0", "0"],
                        env=env,
                        capture_output=True,
                        check=True,
                        timeout=2,
                    )
                return True
            return False

        for _ in range(30):
            if await asyncio.to_thread(_do_configure):
                return
            await asyncio.sleep(0.2)
        raise RuntimeError("Chrome window did not become available")

    async def _wait_for_chrome_exit(self, exit_code_file: Path) -> None:
        """Poll for Chrome exit from wrapper and persist terminal state."""
        exit_code = None
        exit_reason = None
        while self.is_running:
            if exit_code_file.exists():
                try:
                    exit_code = int(exit_code_file.read_text().strip())
                    exit_reason = (
                        ExitReason.NORMAL.value
                        if exit_code == 0
                        else ExitReason.ABNORMAL.value
                    )
                    break
                except (OSError, ValueError):
                    pass
            # Also check if chrome_pid is alive
            if self.chrome_pid:
                try:
                    os.kill(self.chrome_pid, 0)
                except OSError:
                    # Allow the wrapper to finish recording its real wait status.
                    for _ in range(10):
                        await asyncio.sleep(0.1)
                        if exit_code_file.exists():
                            try:
                                exit_code = int(exit_code_file.read_text().strip())
                                exit_reason = (
                                    ExitReason.NORMAL.value
                                    if exit_code == 0
                                    else ExitReason.ABNORMAL.value
                                )
                                break
                            except (OSError, ValueError):
                                pass
                    if exit_code is None:
                        # Missing status is an observation failure.
                        logger.warning(
                            "Chrome process disappeared without exit code from wrapper"
                        )
                        exit_code = None
                        exit_reason = ExitReason.ABNORMAL_LOST.value
                    break
            await asyncio.sleep(0.2)

        if exit_code is None and exit_reason is None:
            exit_reason = ExitReason.ABNORMAL_LOST.value

        # t113 AC-006: no Playwright Node driver exists; the wrapper records
        # the direct Chrome exit code so zero (with Xvfb alive) is genuine.
        infrastructure_failure = exit_code is None or (
            exit_code == 0
            and self.xvfb_proc is not None
            and self.xvfb_proc.poll() is not None
        )
        if infrastructure_failure:
            exit_reason = ExitReason.PROCESS_OBSERVATION_LOST.value

        logger.info(
            "Chrome process terminated with exit code %s (reason=%s)",
            exit_code,
            exit_reason,
        )

        event = RuntimeEventRecord(
            event_id=str(
                uuid.uuid5(
                    uuid.NAMESPACE_URL,
                    f"cbrowser/{self.profile_id}/{self.runtime_instance_id}/exit",
                )
            ),
            profile_id=self.profile_id,
            runtime_instance_id=self.runtime_instance_id,
            event_type="lifecycle" if infrastructure_failure else "exit",
            exit_code=None if infrastructure_failure else exit_code,
            exit_reason=exit_reason,
            config_version=self.config_version,
            payload={"exit_code": exit_code, "exit_reason": exit_reason},
        )
        self.event_storage.save_runtime_event(event)

        state = RuntimeStateRecord(
            profile_id=self.profile_id,
            runtime_instance_id=self.runtime_instance_id,
            config_version=self.config_version,
            state="error" if infrastructure_failure else "stopped",
            exit_code=exit_code,
            exit_reason=exit_reason,
            browser_pid=self.chrome_pid,
        )
        self.event_storage.save_state(state)

        # Acknowledge termination only after both durable writes succeed.
        self.is_running = False
        logger.info("Exit event and terminal state persisted. No restart.")
        if infrastructure_failure:
            raise RuntimeError("Browser process observation failed")

    async def stop(self) -> None:
        """Gracefully stop browser context, Xvfb and Openbox."""
        if (
            self._search_defaults_retry_task is not None
            and not self._search_defaults_retry_task.done()
        ):
            self._search_defaults_retry_task.cancel()
            try:
                await self._search_defaults_retry_task
            except asyncio.CancelledError:
                pass
        if self.exit_task is not None and not self.exit_task.done():
            self.exit_task.cancel()
            try:
                await self.exit_task
            except asyncio.CancelledError:
                pass
        if self._cdp_guard is not None:
            await self._cdp_guard.close()
            self._cdp_guard = None
        if self.browser_context:
            try:
                await self.browser_context.close()
            except Exception as exc:  # noqa: BLE001 - browser context cleanup failure logged without masking teardown
                logger.debug(
                    "Browser context close failed during stop: %s",
                    type(exc).__name__,
                )

        for label, proc in (("Openbox", self.openbox_proc), ("Xvfb", self.xvfb_proc)):
            if proc and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    try:
                        proc.wait(timeout=1)
                    except Exception as exc:  # noqa: BLE001
                        logger.debug("%s kill wait failed during stop: %s", label, type(exc).__name__)
                except Exception as exc:  # noqa: BLE001 - display process wait timeout during stop logged
                    logger.debug(
                        "%s wait failed during stop: %s", label, type(exc).__name__
                    )
        self.is_running = False
        logger.info("Runner stopped cleanly")


def main() -> None:
    """Command-line entrypoint for independent Browser Runner process."""
    import argparse

    parser = argparse.ArgumentParser(description="Browser Runner")
    parser.add_argument("--profile-id", required=True)
    parser.add_argument("--runtime-instance-id", required=True)
    parser.add_argument("--config-snapshot", required=True)
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--user-data-dir", required=True)
    parser.add_argument("--events-dir")
    parser.add_argument("--engine-cache-dir", default="/data/engine-cache")
    parser.add_argument("--display", default=":99")
    parser.add_argument(
        "--engine-build",
        help="Initialized SDK cache build, including -pro when applicable",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s [%(levelname)s] runner: %(message)s"
    )
    runner = BrowserRunner(
        profile_id=args.profile_id,
        runtime_instance_id=args.runtime_instance_id,
        config_snapshot_path=args.config_snapshot,
        run_dir=args.run_dir,
        user_data_dir=args.user_data_dir,
        events_dir=args.events_dir,
        engine_cache_dir=args.engine_cache_dir,
        display=args.display,
        engine_build=args.engine_build,
    )

    async def run():
        loop = asyncio.get_running_loop()
        stopping = asyncio.Event()
        for signum in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(signum, stopping.set)
        stop_task = asyncio.create_task(stopping.wait())
        try:
            await runner.start()
            if runner.exit_task is not None:
                done, _ = await asyncio.wait(
                    [runner.exit_task, stop_task],
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if runner.exit_task in done:
                    await runner.exit_task
        finally:
            stop_task.cancel()
            await asyncio.gather(stop_task, return_exceptions=True)
            await runner.stop()
            for signum in (signal.SIGTERM, signal.SIGINT):
                loop.remove_signal_handler(signum)

    asyncio.run(run())


if __name__ == "__main__":
    try:
        main()
    except ProxyCredentialsChangedError as exc:
        logger.error("Browser Runner refused to launch: %s", exc)
        raise SystemExit(1) from None
    except FontConfigUnavailableError:
        logger.error("Browser Runner refused to launch: font_set_unavailable")
        raise SystemExit(1) from None
    except ExtensionUnavailableError:
        logger.error("Browser Runner refused to launch: %s", EXTENSION_UNAVAILABLE)
        raise SystemExit(1) from None
    except Exception as exc:  # noqa: BLE001 - CLI top-level exception handler redacts credentials and exits status 1
        # SDK exceptions can embed launch arguments and proxy credentials.
        logger.error("Browser Runner failed (%s)", type(exc).__name__)
        raise SystemExit(1) from None
