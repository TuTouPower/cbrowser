"""t0349 AC-0003/AC-0004 integration tests: desktop cold start, auth and capabilities."""

from __future__ import annotations

import socket
from pathlib import Path

import pytest

from cbrowser.next_core import create_asgi_app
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


@pytest.mark.asyncio
async def test_desktop_cold_start_without_password_file_and_capability_contract(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CBROWSER_ADMIN_PASSWORD_FILE", raising=False)
    monkeypatch.delenv("CBROWSER_ALLOWED_ORIGIN", raising=False)
    bootstrap = desktop_runtime.bootstrap_desktop(
        tmp_path / "Application Support" / "cbrowser",
        preferred_port=_free_port(),
        preferred_import_port=_free_port(),
    )
    assert bootstrap.credential.generated is True
    assert bootstrap.ports.port != desktop_runtime.DEFAULT_HTTPS_PORT

    app = create_asgi_app(
        data_root=bootstrap.root,
        admin_credential=bootstrap.credential.secret,
        allowed_origin=bootstrap.allowed_origins,
        desktop_mode=True,
        container_mode=False,
        import_port=bootstrap.ports.import_port,
    )
    hub = app.hub
    origin = f"http://127.0.0.1:{bootstrap.ports.port}"
    try:
        code, body = await hub.handle_request("GET", "/api/v1/profiles")
        assert code == 401
        assert body["error"] == "unauthorized"

        code, auth = await hub.handle_request(
            "POST", "/api/v1/auth/login", body={"password": bootstrap.credential.secret}
        )
        assert code == 200
        session = auth["session_token"]
        csrf = auth["csrf_token"]

        code, caps = await hub.handle_request(
            "GET", "/api/v1/system/capabilities", session_token=session
        )
        assert code == 200
        assert caps["runtime_mode"] == "desktop"
        assert caps["container_mode"] is False
        assert caps["remote_display_supported"] is False
        assert caps["window_activation_supported"] is True
        assert caps["runnable_platforms"] == ["macos"]
        assert caps["ip_protection_level"] == "browser_args_only"

        # Unauthenticated writes are rejected before CSRF/origin handling.
        code, body = await hub.handle_request(
            "POST",
            "/api/v1/profiles",
            origin=origin,
            body={"name": "No Session"},
        )
        assert code == 401

        # Authenticated mutation still needs the CSRF token and allowed Origin.
        code, body = await hub.handle_request(
            "POST",
            "/api/v1/profiles",
            session_token=session,
            origin=origin,
            body={"name": "No CSRF"},
        )
        assert code == 403
        assert body["error"] == "csrf_invalid"

        code, body = await hub.handle_request(
            "POST",
            "/api/v1/profiles",
            session_token=session,
            csrf_token=csrf,
            origin="http://evil.example",
            body={"name": "Bad Origin"},
        )
        assert code == 403
        assert body["error"] == "origin_forbidden"

        # A migrated windows environment remains visible but is not runnable.
        windows = hub.store.create_profile(
            name="Migrated Windows",
            fingerprint_platform="windows",
            fingerprint_seed=123456,
        )
        code, body = await hub.handle_request(
            "PATCH",
            f"/api/v1/profiles/{windows.profile_id}/runtime/desired-state",
            session_token=session,
            csrf_token=csrf,
            origin=origin,
            body={"desired_state": "running"},
        )
        assert code == 422
        assert body["error"] == "unsupported_platform"
        assert hub.store.profiles[windows.profile_id].fingerprint_platform == "windows"
    finally:
        hub.store.close()


def test_port_selection_avoids_a_running_docker_default(tmp_path: Path) -> None:
    preferred = desktop_runtime.DEFAULT_HTTPS_PORT
    blocker: socket.socket | None
    try:
        # Nothing is listening yet: hold the port ourselves so the desktop
        # bundle has to step aside, the same situation as a running Docker
        # deployment publishing 56661.
        blocker = _listening_socket(preferred)
    except OSError:
        # A real deployment already holds the default port on this host.
        blocker = None
    try:
        bootstrap = desktop_runtime.bootstrap_desktop(
            tmp_path / "data",
            preferred_port=preferred,
            preferred_import_port=_free_port(),
        )
    finally:
        if blocker is not None:
            blocker.close()
    assert bootstrap.ports.port != preferred
    assert bootstrap.ports.main_port_preferred is False
    assert f"http://127.0.0.1:{bootstrap.ports.port}" in bootstrap.allowed_origins
    assert (tmp_path / "data" / "auth" / "admin_password").is_file()
