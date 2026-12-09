"""t0349 AC-0003/AC-0005 unit tests: desktop data layout, credential cold start and ports."""

from __future__ import annotations

import json
import logging
import socket
import stat
from pathlib import Path

import pytest

from cbrowser.next_core import desktop_runtime


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((desktop_runtime.DESKTOP_HOST, 0))
        return int(sock.getsockname()[1])


def _listening_socket(port: int) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind((desktop_runtime.DESKTOP_HOST, port))
    sock.listen(1)
    return sock


def test_ensure_desktop_layout_creates_private_directories(tmp_path: Path) -> None:
    root = tmp_path / "Application Support" / "cbrowser"
    desktop_runtime.ensure_desktop_layout(root)
    for path in [
        root,
        root / "state",
        root / "storage",
        root / "vault",
        root / "auth",
        root / "artifacts",
        root / "engine-cache",
        root / "imports",
    ]:
        assert path.is_dir()
        assert stat.S_IMODE(path.stat().st_mode) == 0o700


def test_missing_password_file_generates_private_credential(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "data"
    monkeypatch.setenv("CBROWSER_ADMIN_PASSWORD_FILE", str(tmp_path / "does-not-exist"))
    credential = desktop_runtime.resolve_admin_credential(root)

    assert credential.source == "generated"
    assert credential.generated is True
    assert len(credential.secret) >= desktop_runtime.MIN_ADMIN_PASSWORD_BYTES
    credential_path = root / "auth" / "admin_password"
    assert credential_path.is_file()
    assert stat.S_IMODE(credential_path.stat().st_mode) == 0o600
    assert credential_path.read_text(encoding="utf-8").strip() == credential.secret


def test_existing_local_credential_is_reused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "data"
    monkeypatch.delenv("CBROWSER_ADMIN_PASSWORD_FILE", raising=False)
    first = desktop_runtime.resolve_admin_credential(root)
    second = desktop_runtime.resolve_admin_credential(root)
    assert first.secret == second.secret
    assert second.source == "local_file"
    assert second.generated is False


def test_explicit_password_file_wins(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "data"
    secret_file = tmp_path / "admin_password"
    secret_file.write_text("configured-secret-123\n", encoding="utf-8")
    monkeypatch.setenv("CBROWSER_ADMIN_PASSWORD_FILE", str(secret_file))
    credential = desktop_runtime.resolve_admin_credential(root)
    assert credential.source == "password_file"
    assert credential.secret == "configured-secret-123"
    assert not (root / "auth" / "admin_password").exists()


def test_short_configured_password_file_fails_loudly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret_file = tmp_path / "short-password"
    secret_file.write_text("short\n", encoding="utf-8")
    monkeypatch.setenv("CBROWSER_ADMIN_PASSWORD_FILE", str(secret_file))
    root = tmp_path / "data"
    with pytest.raises(RuntimeError, match="at least 8 bytes"):
        desktop_runtime.resolve_admin_credential(root)
    assert not (root / "auth" / "admin_password").exists()


def test_desktop_cli_password_file_argument_wins(tmp_path: Path) -> None:
    secret_file = tmp_path / "cli-password"
    secret_file.write_text("cli-supplied-secret\n", encoding="utf-8")
    credential = desktop_runtime.resolve_admin_credential(
        tmp_path / "data", password_file=secret_file
    )
    assert credential.source == "password_file"
    assert credential.secret == "cli-supplied-secret"


def test_choose_ports_steps_aside_from_running_docker_default() -> None:
    main_default = _free_port()
    import_default = _free_port()
    blocker = _listening_socket(main_default)
    try:
        ports = desktop_runtime.choose_desktop_ports(
            preferred_port=main_default,
            preferred_import_port=import_default,
        )
    finally:
        blocker.close()
    assert ports.port != main_default
    assert ports.main_port_preferred is False
    assert 1 <= ports.port <= 65535
    origins = desktop_runtime.desktop_allowed_origins(ports.port)
    assert f"http://127.0.0.1:{ports.port}" in origins
    assert f"http://localhost:{ports.port}" in origins
    assert str(main_default) not in origins


def test_choose_ports_prefers_free_ports() -> None:
    main_default = _free_port()
    import_default = _free_port()
    ports = desktop_runtime.choose_desktop_ports(
        preferred_port=main_default,
        preferred_import_port=import_default,
    )
    assert ports.port == main_default
    assert ports.import_port == import_default
    assert ports.main_port_preferred is True


def test_bootstrap_never_returns_a_non_loopback_bind() -> None:
    assert desktop_runtime.ensure_loopback_host(None) == "127.0.0.1"
    assert desktop_runtime.ensure_loopback_host("localhost") == "127.0.0.1"
    assert desktop_runtime.ensure_loopback_host("::1") == "::1"
    with pytest.raises(ValueError):
        desktop_runtime.ensure_loopback_host("0.0.0.0")


def test_runtime_descriptor_has_version_and_no_secret(tmp_path: Path) -> None:
    root = tmp_path / "data"
    desktop_runtime.ensure_desktop_layout(root)
    credential = desktop_runtime.resolve_admin_credential(root)
    path = desktop_runtime.write_runtime_descriptor(
        root,
        app_version="2.3.4",
        port=61234,
        import_port=61235,
        allowed_origins=desktop_runtime.desktop_allowed_origins(61234),
    )
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["app_version"] == "2.3.4"
    assert payload["port"] == 61234
    assert payload["host"] == "127.0.0.1"
    assert "http://127.0.0.1:61234" in payload["allowed_origins"]
    body = path.read_text(encoding="utf-8")
    assert credential.secret not in body
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_redacting_formatter_masks_cookie_and_password() -> None:
    formatter = desktop_runtime.RedactingFormatter("%(message)s")
    record = logging.LogRecord(
        "test",
        logging.INFO,
        __file__,
        1,
        "Cookie: cbrowser_session=abc123 password=super-secret",
        (),
        None,
    )
    rendered = formatter.format(record)
    assert "abc123" not in rendered
    assert "super-secret" not in rendered
    assert "cbrowser_session=<redacted>" in rendered


def test_configure_desktop_logging_writes_private_redacted_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CBROWSER_DESKTOP_LOG_DIR", str(tmp_path / "logs"))
    root_logger = logging.getLogger()
    before = list(root_logger.handlers)
    handler = desktop_runtime.configure_desktop_logging(tmp_path)
    try:
        logging.getLogger("cbrowser.test").info("token=leaky-token-abc")
    finally:
        root_logger.removeHandler(handler)
        handler.close()
    for previous in before:
        assert previous in root_logger.handlers
    log_path = tmp_path / "logs" / "desktop.log"
    assert log_path.is_file()
    assert stat.S_IMODE(log_path.stat().st_mode) == 0o600
    text = log_path.read_text(encoding="utf-8")
    assert "leaky-token-abc" not in text
    assert "<redacted>" in text


def test_configure_logging_custom_root_uses_root_logs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CBROWSER_DESKTOP_LOG_DIR", raising=False)
    monkeypatch.delenv("CBROWSER_DESKTOP_DATA_ROOT", raising=False)
    root = tmp_path / "portable" / "cbrowser"
    desktop_runtime.ensure_desktop_layout(root)
    root_logger = logging.getLogger()
    handler = desktop_runtime.configure_desktop_logging(root)
    try:
        logging.getLogger("cbrowser.test").info("hello")
    finally:
        root_logger.removeHandler(handler)
        handler.close()
    assert (root / "logs" / "desktop.log").is_file()
    assert desktop_runtime.desktop_log_dir_for(root) == root / "logs"


def test_env_data_root_routes_logs_inside_env_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_home = tmp_path / "home"
    (fake_home / "Library" / "Logs" / "cbrowser").mkdir(parents=True)
    env_root = tmp_path / "env-desktop-data"
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("CBROWSER_DESKTOP_DATA_ROOT", str(env_root))
    monkeypatch.delenv("CBROWSER_DESKTOP_LOG_DIR", raising=False)

    assert desktop_runtime.desktop_log_dir() == env_root.resolve() / "logs"
    assert desktop_runtime.desktop_log_dir_for(desktop_runtime.desktop_data_root()) == env_root.resolve() / "logs"

    root_logger = logging.getLogger()
    handler = desktop_runtime.configure_desktop_logging(desktop_runtime.desktop_data_root())
    try:
        logging.getLogger("cbrowser.test").info("env-scoped")
    finally:
        root_logger.removeHandler(handler)
        handler.close()

    assert (env_root / "logs" / "desktop.log").is_file()
    assert not (fake_home / "Library" / "Logs" / "cbrowser" / "desktop.log").exists()



def test_read_allow_lan_access_defaults_on_and_reads_checkpoint(tmp_path: Path) -> None:
    assert desktop_runtime.read_allow_lan_access(tmp_path) is True
    state_dir = tmp_path / "state"
    state_dir.mkdir(parents=True)
    (state_dir / "state_checkpoint.json").write_text(
        json.dumps({"settings": {"allow_lan_access": False}}), encoding="utf-8"
    )
    assert desktop_runtime.read_allow_lan_access(tmp_path) is False


def test_desktop_allowed_origins_include_lan_when_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        desktop_runtime, "local_ipv4_addresses", lambda: ["192.168.1.50"]
    )
    origins = desktop_runtime.desktop_allowed_origins(56661, allow_lan_access=True)
    assert "http://192.168.1.50:56661" in origins
    assert desktop_runtime.desktop_allowed_origins(56661) == (
        "http://127.0.0.1:56661,http://localhost:56661"
    )


def test_resolve_desktop_host_honors_lan_setting() -> None:
    assert desktop_runtime.resolve_desktop_host("127.0.0.1", allow_lan_access=True) == "0.0.0.0"
    assert desktop_runtime.resolve_desktop_host("127.0.0.1", allow_lan_access=False) == "127.0.0.1"
    assert desktop_runtime.resolve_desktop_host(None, allow_lan_access=True) == "0.0.0.0"
    assert desktop_runtime.resolve_desktop_host(None, allow_lan_access=False) == "127.0.0.1"
    with pytest.raises(ValueError):
        desktop_runtime.resolve_desktop_host("0.0.0.0", allow_lan_access=False)
