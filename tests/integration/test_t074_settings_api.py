"""t074 AC-001: settings API auth, CSRF, validation and persistence.

Drives the real FastAPI app with a temporary SQLite DB; no Docker needed.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api_auth import create_auth_context
from cbrowser.api.app import create_app


@pytest.fixture
def env(tmp_path: Path):
    ctx = create_auth_context(tmp_path)
    app = create_app(
        db_path=tmp_path / "t074.db",
        admin_password_file=ctx.admin_password_file,
        artifacts_root=tmp_path / "artifacts",
    )
    with TestClient(app, base_url=ctx.allowed_origin) as client:
        login = client.post(
            "/api/v1/auth/login", json={"password": ctx.admin_password}
        )
        assert login.status_code == 200
        yield client, ctx, login.json()["csrf_token"]


def _auth(ctx, csrf: str) -> dict[str, str]:
    return {"X-CSRF-Token": csrf, "Origin": ctx.allowed_origin}


def test_get_requires_session(env) -> None:
    client, _ctx, _csrf = env
    client.cookies.clear()
    assert client.get("/api/v1/settings").status_code == 401


# t119 replaced the closed 2-key /api/v1/settings response contract
# (theme, locale) with the 4-key contract including idle_sleep_enabled and
# idle_sleep_minutes; exact default/persistence/partial assertions now live
# in tests/integration/test_t119_idle_sleep_settings_api.py while auth, CSRF,
# and unknown-key rejection remain guarded here.


def test_patch_requires_csrf(env) -> None:
    client, ctx, _csrf = env
    resp = client.patch(
        "/api/v1/settings",
        json={"theme": "light"},
        headers={"Origin": ctx.allowed_origin},
    )
    assert resp.status_code == 403


def test_patch_rejects_unknown_key(env) -> None:
    client, ctx, csrf = env
    resp = client.patch(
        "/api/v1/settings",
        json={"theme": "light", "bogus": "x"},
        headers=_auth(ctx, csrf),
    )
    assert resp.status_code == 422, resp.text
