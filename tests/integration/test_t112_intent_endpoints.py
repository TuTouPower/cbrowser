"""t112: intent writes are 202 receipts, not convergence commands."""

from __future__ import annotations

import asyncio
import secrets
from pathlib import Path

from cbrowser.adapters.database.migrations import run_database_migrations
from cbrowser.adapters.database.repository import ProfileRepository
from cbrowser.adapters.database.session import create_engine_and_maker
from cbrowser.api.app import create_app
from cbrowser.domain.models import ProfileConfig
from cbrowser.services.profile_service import ProfileService
from fastapi.testclient import TestClient
from types import SimpleNamespace

ORIGIN = "https://127.0.0.1:56661"


def test_intent_writes_return_202_with_generation(tmp_path: Path):
    db_file = tmp_path / "t112_intent.db"
    run_database_migrations(db_file)
    admin_pwd_file = tmp_path / "admin_pwd.txt"
    admin_pwd = secrets.token_urlsafe(32)
    admin_pwd_file.write_text(admin_pwd, encoding="utf-8")
    engine, maker = create_engine_and_maker(db_file)
    service = ProfileService(ProfileRepository(maker), data_root=tmp_path / "data")

    async def _seed() -> str:
        repo = ProfileRepository(maker)
        profile = await repo.create_profile(ProfileConfig(name="intent-target"))
        return profile.id

    profile_id = asyncio.run(_seed())
    app = create_app(
        db_path=db_file, admin_password_file=admin_pwd_file, service=service
    )
    with TestClient(app, base_url=ORIGIN) as client:
        login = client.post(
            "/api/v1/auth/login", json={"password": admin_pwd}
        )
        headers = {
            "X-CSRF-Token": login.json()["csrf_token"],
            "Origin": ORIGIN,
        }
        start = client.patch(
            f"/api/v1/profiles/{profile_id}/runtime/desired-state",
            json={"desired_state": "running"},
            headers={**headers, "Idempotency-Key": "intent-start-001"},
        )
        assert start.status_code == 202
        assert start.headers["X-Cbrowser-Operation-Id"] == "intent-start-001"
        assert int(start.headers["X-Cbrowser-Intent-Generation"]) > 0
        assert start.json()["desired_state"] == "running"

        stop = client.post(
            f"/api/v1/profiles/{profile_id}/stop",
            headers={**headers, "Idempotency-Key": "intent-stop-001"},
        )
        assert stop.status_code == 202
        assert stop.headers["X-Cbrowser-Operation-Id"] == "intent-stop-001"
        assert stop.json()["desired_state"] == "stopped"
    asyncio.run(engine.dispose())


def test_legacy_command_endpoints_are_gone(tmp_path: Path):
    """AC-009: start/stop command RPC routes are removed from the
    Supervisor control app itself (not merely absent from the API app)."""
    from cbrowser.supervisor.control_server import create_control_app
    from fastapi.testclient import TestClient

    token_file = tmp_path / "control_token"
    token_file.write_text("A" * 32, encoding="utf-8")
    token_file.chmod(0o600)
    app = create_control_app(SimpleNamespace(), token_file)
    with TestClient(app, base_url="http://supervisor") as client:
        routes = {r.path for r in app.routes}
        assert "/supervisor/v1/profiles/start" not in routes
        assert "/supervisor/v1/profiles/stop" not in routes
        for path in (
            "/supervisor/v1/profiles/start",
            "/supervisor/v1/profiles/stop",
        ):
            resp = client.post(
                path,
                json={},
                headers={"Authorization": "Bearer " + "A" * 32},
            )
            assert resp.status_code == 404
