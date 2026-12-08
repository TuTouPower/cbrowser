"""t0349 AC-0005 unit tests: no secrets in desktop logs, errors or clipboard paths."""

from __future__ import annotations

import logging

from cbrowser.next_core import create_asgi_app
from cbrowser.next_core.surface_stream import ClipboardMode, SurfaceSessionController
from cbrowser.redact import redact


def test_login_error_does_not_echo_the_submitted_password(tmp_path) -> None:
    app = create_asgi_app(data_root=tmp_path / "data", admin_credential="correct-horse-123")
    try:
        code, body = app.hub.login("wrong-password-456")
    finally:
        app.hub.store.close()
    assert code == 401
    assert body["error"] == "invalid_credentials"
    assert "wrong-password-456" not in body["message"]


def test_redactor_masks_cookie_password_and_token_shapes() -> None:
    text = (
        "Cookie: cbrowser_session=session-abc; cbrowser_csrf=csrf-abc\n"
        "Authorization: Bearer token-xyz\n"
        "password=super-secret proxy=http://user:pass@example.test:8080"
    )
    cleaned = redact(text)
    for secret in ("session-abc", "csrf-abc", "token-xyz", "super-secret", "user:pass"):
        assert secret not in cleaned
    assert "<redacted>" in cleaned


def test_clipboard_text_is_never_logged(caplog) -> None:
    controller = SurfaceSessionController(remote_width=1280, remote_height=800, clipboard_mode=ClipboardMode.PASTE_ONLY)
    controller.attach_viewer("vw_1")
    controller.focus_viewer("vw_1")
    clipboard_text = "extremely-sensitive-clipboard-content"
    with caplog.at_level(logging.DEBUG):
        assert controller.explicit_paste_from_host("vw_1", clipboard_text) is True
    assert clipboard_text not in caplog.text
