"""Desktop runtime bootstrap: user data root, credential cold start and loopback ports.

The macOS desktop application runs the same single-core control hub as the
container deployment, but without Docker and without a pre-seeded admin
password file. This module owns the three cold-start concerns:

1. the user-level data root under ``~/Library/Application Support/cbrowser``
   with ``0700`` directories;
2. the administrator credential: an explicit password file wins, an existing
   local ``auth/admin_password`` (``0600``) is reused, and a missing one is
   generated once and persisted ``0600`` instead of crashing the process;
3. loopback-only port selection that steps aside from a running Docker
   deployment already holding ``DEFAULT_HTTPS_PORT``, plus the matching
   ``allowed_origins`` whitelist.

Only the bootstrap functions live here; the ASGI application stays in
``asgi_app`` and the CLI wiring in ``cli``. Secrets are never written to the
runtime descriptor or the log stream.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import secrets
import socket
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from ..network_config import DEFAULT_HTTPS_PORT
from ..redact import redact
from ..shared.atomic_write import atomic_write_text
from .cdp_automation import DEFAULT_IMPORT_PORT

logger = logging.getLogger("cbrowser.next_core.desktop_runtime")

APP_NAME = "cbrowser"
APP_SUPPORT_SUBDIR = "cbrowser"
CREDENTIAL_FILENAME = "admin_password"
MIN_ADMIN_PASSWORD_BYTES = 8
DESKTOP_READY_PREFIX = "CBROWSER_DESKTOP_READY "
DESKTOP_HOST = "127.0.0.1"

DIR_MODE = 0o700
FILE_MODE = 0o600

_DATA_ROOT_ENV = "CBROWSER_DESKTOP_DATA_ROOT"
_LOG_DIR_ENV = "CBROWSER_DESKTOP_LOG_DIR"
_PASSWORD_FILE_ENV = "CBROWSER_ADMIN_PASSWORD_FILE"

_RUNTIME_DESCRIPTOR = "runtime.json"


@dataclass(frozen=True)
class DesktopCredential:
    """Resolved administrator credential and its provenance (never logged)."""

    secret: str
    source: str
    path: Path | None
    generated: bool


@dataclass(frozen=True)
class DesktopPorts:
    port: int
    import_port: int
    main_port_preferred: bool
    import_port_preferred: bool


@dataclass(frozen=True)
class DesktopBootstrap:
    root: Path
    credential: DesktopCredential
    ports: DesktopPorts
    allowed_origins: str
    allow_lan_access: bool = True


def canonical_desktop_data_root() -> Path:
    """Default user-level data root ignoring environment overrides."""
    return Path.home() / "Library" / "Application Support" / APP_SUPPORT_SUBDIR


def canonical_desktop_log_dir() -> Path:
    """Default user-level log directory ignoring environment overrides."""
    return Path.home() / "Library" / "Logs" / APP_SUPPORT_SUBDIR


def desktop_data_root() -> Path:
    """Return the user-level data root for the desktop application."""
    override = os.environ.get(_DATA_ROOT_ENV)
    if override:
        return Path(override).expanduser()
    return canonical_desktop_data_root()


def desktop_log_dir() -> Path:
    """Return the user-level log directory for the desktop application."""
    return desktop_log_dir_for(None)


def desktop_log_dir_for(root: Path | None = None) -> Path:
    """Log directory paired with a data root.

    Only the canonical user data root ``~/Library/Application Support/cbrowser``
    maps to ``~/Library/Logs/cbrowser``; any other root (via explicit
    ``root`` or ``CBROWSER_DESKTOP_DATA_ROOT``) logs under ``<root>/logs`` so
    custom/portable roots never collide with the user's real log dir.
    """
    override = os.environ.get(_LOG_DIR_ENV)
    if override:
        return Path(override).expanduser()
    candidate = desktop_data_root() if root is None else Path(root)
    resolved = candidate.expanduser().resolve()
    if resolved == canonical_desktop_data_root().expanduser().resolve():
        return canonical_desktop_log_dir()
    return resolved / "logs"


def desktop_log_path(root: Path | None = None) -> Path:
    return desktop_log_dir_for(root) / "desktop.log"


def ensure_private_dir(path: Path, mode: int = DIR_MODE) -> Path:
    """Create ``path`` (and parents) and enforce the minimal directory mode."""
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(path, mode)
    return path


def ensure_desktop_layout(root: Path) -> Path:
    """Create the desktop data subdirectories with ``0700`` permissions."""
    ensure_private_dir(root)
    for name in ("state", "storage", "vault", "auth", "artifacts", "engine-cache", "imports"):
        ensure_private_dir(root / name)
    return root


def _credential_path(root: Path) -> Path:
    return root / "auth" / CREDENTIAL_FILENAME


def _read_local_secret(path: Path) -> str | None:
    try:
        info = path.stat()
    except OSError:
        return None
    if info.st_mode & 0o077:
        # Our own credential file lost its private mode; tighten it again.
        os.chmod(path, FILE_MODE)
    try:
        value = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return value or None


def _write_local_secret(path: Path, secret: str) -> None:
    ensure_private_dir(path.parent)
    atomic_write_text(path, secret + "\n", mode=FILE_MODE)


def resolve_admin_credential(
    root: Path,
    *,
    password_file: Path | str | None = None,
) -> DesktopCredential:
    """Resolve the admin credential without ever crashing on a missing file.

    Precedence: an existing ``CBROWSER_ADMIN_PASSWORD_FILE`` content, then the
    previously generated local credential, then a freshly generated random
    secret persisted ``0600``. A configured-but-missing password file only
    logs a warning and falls through, which is the cold-start fix for the
    desktop bundle. A configured file that exists but is shorter than
    ``MIN_ADMIN_PASSWORD_BYTES`` raises instead of silently minting another
    password, so the operator sees the configuration error.
    """
    ensure_private_dir(root)
    ensure_private_dir(root / "auth")

    configured = str(password_file) if password_file is not None else os.environ.get(
        _PASSWORD_FILE_ENV
    )
    if configured:
        configured_path = Path(configured).expanduser()
        if configured_path.is_file():
            try:
                value = configured_path.read_text(encoding="utf-8").strip()
            except OSError:
                value = ""
            if len(value.encode("utf-8")) >= MIN_ADMIN_PASSWORD_BYTES:
                logger.info("Using administrator credential from password file")
                return DesktopCredential(value, "password_file", configured_path, False)
            # A configured credential that is too short is a configuration
            # error, not a reason to mint a different password silently.
            raise RuntimeError(
                f"administrator password file {configured_path} must contain at "
                f"least {MIN_ADMIN_PASSWORD_BYTES} bytes"
            )
        else:
            logger.warning("Configured administrator password file is missing; using desktop bootstrap")

    local_path = _credential_path(root)
    existing = _read_local_secret(local_path)
    if existing is not None and len(existing.encode("utf-8")) >= MIN_ADMIN_PASSWORD_BYTES:
        return DesktopCredential(existing, "local_file", local_path, False)

    secret = secrets.token_urlsafe(24)
    _write_local_secret(local_path, secret)
    logger.info("Generated desktop administrator credential at %s (0600)", local_path)
    return DesktopCredential(secret, "generated", local_path, True)


def local_ipv4_addresses() -> list[str]:
    """Non-loopback IPv4 addresses of this host (best effort, deduped)."""
    found: list[str] = []

    def _add(value: object) -> None:
        text = str(value or "")
        try:
            address = ipaddress.ip_address(text)
        except ValueError:
            return
        if address.version == 4 and not address.is_loopback and not address.is_unspecified:
            if text not in found:
                found.append(text)

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("8.8.8.8", 80))
            _add(probe.getsockname()[0])
    except OSError:
        pass
    try:
        for _family, _type, _proto, _canon, sockaddr in socket.getaddrinfo(
            socket.gethostname(), None, socket.AF_INET
        ):
            _add(sockaddr[0])
    except OSError:
        pass
    return found


def desktop_allowed_origins(port: int, *, allow_lan_access: bool = False) -> str:
    """Allowed Origin whitelist matching the dynamically selected port."""
    origins = [f"http://127.0.0.1:{port}", f"http://localhost:{port}"]
    if allow_lan_access:
        origins.extend(f"http://{address}:{port}" for address in local_ipv4_addresses())
    return ",".join(origins)


def read_allow_lan_access(root: Path) -> bool:
    """Persisted LAN-access preference; missing/corrupt state defaults to allowed."""
    checkpoint = root / "state" / "state_checkpoint.json"
    try:
        data = json.loads(checkpoint.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True
    settings = data.get("settings") if isinstance(data, dict) else None
    if not isinstance(settings, dict):
        return True
    value = settings.get("allow_lan_access", True)
    return value if isinstance(value, bool) else True


def resolve_desktop_host(host: str | None, *, allow_lan_access: bool) -> str:
    """Bind host for desktop mode: explicit loopback wins; otherwise honor the setting."""
    if host in (None, "", "localhost"):
        return "0.0.0.0" if allow_lan_access else DESKTOP_HOST
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if allow_lan_access:
            return str(host)
        raise ValueError(f"desktop mode requires a loopback host, got {host!r}") from None
    if address.is_loopback:
        return "0.0.0.0" if allow_lan_access else str(address)
    if allow_lan_access:
        return str(address)
    raise ValueError(f"desktop mode requires a loopback host, got {host!r}")


def port_is_available(port: int, host: str = DESKTOP_HOST) -> bool:
    if not 1 <= port <= 65535:
        return False
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((host, port))
        except OSError:
            return False
    return True


def _ephemeral_port(host: str = DESKTOP_HOST) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


def choose_desktop_ports(
    *,
    host: str = DESKTOP_HOST,
    preferred_port: int = DEFAULT_HTTPS_PORT,
    preferred_import_port: int = DEFAULT_IMPORT_PORT,
) -> DesktopPorts:
    """Prefer the stock ports, otherwise allocate a free loopback port.

    A running Docker deployment publishes ``DEFAULT_HTTPS_PORT`` on the
    host, so the desktop bundle must transparently fall back to another
    port and publish matching origins.
    """
    if port_is_available(preferred_port, host):
        port = preferred_port
        main_preferred = True
    else:
        port = _ephemeral_port(host)
        main_preferred = False
        while port == preferred_import_port:
            port = _ephemeral_port(host)

    if (
        preferred_import_port != port
        and port_is_available(preferred_import_port, host)
    ):
        import_port = preferred_import_port
        import_preferred = True
    else:
        import_port = _ephemeral_port(host)
        import_preferred = False
        while import_port in {port}:
            import_port = _ephemeral_port(host)
    return DesktopPorts(port, import_port, main_preferred, import_preferred)


def ensure_loopback_host(host: str | None) -> str:
    """Force the desktop management API to bind loopback only."""
    if host in (None, "", "localhost"):
        return DESKTOP_HOST
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        raise ValueError(f"desktop mode requires a loopback host, got {host!r}") from None
    if not address.is_loopback:
        raise ValueError(f"desktop mode requires a loopback host, got {host!r}")
    return str(address)


def runtime_descriptor_path(root: Path) -> Path:
    return root / _RUNTIME_DESCRIPTOR


def write_runtime_descriptor(
    root: Path,
    *,
    app_version: str,
    port: int,
    import_port: int,
    allowed_origins: str,
    host: str = DESKTOP_HOST,
) -> Path:
    """Persist the current runtime description (no secret material)."""
    path = runtime_descriptor_path(root)
    payload = {
        "app": APP_NAME,
        "app_version": app_version,
        "host": host,
        "port": int(port),
        "import_port": int(import_port),
        "allowed_origins": [item for item in allowed_origins.split(",") if item],
        "pid": os.getpid(),
        "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    atomic_write_text(path, json.dumps(payload, indent=2) + "\n", mode=FILE_MODE)
    return path


def read_runtime_descriptor(root: Path) -> dict[str, object] | None:
    path = runtime_descriptor_path(root)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


class RedactingFormatter(logging.Formatter):
    """Format log records through the shared secret redactor."""

    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


def configure_desktop_logging(
    root: Path | None = None,
    level: int = logging.INFO,
    *,
    log_dir: Path | str | None = None,
) -> logging.Handler:
    """Attach a ``0600`` redacted log file paired with ``root``.

    The real user data root logs under ``~/Library/Logs/cbrowser``; a custom
    root logs under ``<root>/logs`` unless ``log_dir`` or
    ``CBROWSER_DESKTOP_LOG_DIR`` overrides it.
    """
    directory = Path(log_dir) if log_dir is not None else desktop_log_dir_for(root)
    path = directory / "desktop.log"
    ensure_private_dir(path.parent)
    handler = logging.FileHandler(path, mode="a", encoding="utf-8")
    os.chmod(path, FILE_MODE)
    handler.setFormatter(
        RedactingFormatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    )
    handler.setLevel(level)
    root_logger = logging.getLogger()
    root_logger.setLevel(level)
    root_logger.addHandler(handler)
    return handler


def bootstrap_desktop(
    root: Path | None = None,
    *,
    preferred_port: int = DEFAULT_HTTPS_PORT,
    preferred_import_port: int = DEFAULT_IMPORT_PORT,
    password_file: Path | str | None = None,
    allow_lan_access: bool | None = None,
) -> DesktopBootstrap:
    """One call that prepares the data root, credential and loopback ports."""
    resolved_root = root or desktop_data_root()
    ensure_desktop_layout(resolved_root)
    try:
        from .migrated_profile_repair import repair_migrated_profiles

        report = repair_migrated_profiles(resolved_root)
        if report.repaired:
            logger.info("repaired migrated profiles: %s", ", ".join(report.repaired))
        if report.failed:
            logger.warning(
                "migrated profile repair failed: %s",
                ", ".join(f"{pid} ({reason})" for pid, reason in report.failed),
            )
    except Exception:  # noqa: BLE001 - repair must never block desktop startup
        logger.exception("migrated profile repair failed for %s", resolved_root)
    credential = resolve_admin_credential(resolved_root, password_file=password_file)
    ports = choose_desktop_ports(
        preferred_port=preferred_port,
        preferred_import_port=preferred_import_port,
    )
    lan_allowed = read_allow_lan_access(resolved_root) if allow_lan_access is None else allow_lan_access
    return DesktopBootstrap(
        root=resolved_root,
        credential=credential,
        ports=ports,
        allowed_origins=desktop_allowed_origins(ports.port, allow_lan_access=lan_allowed),
        allow_lan_access=lan_allowed,
    )
