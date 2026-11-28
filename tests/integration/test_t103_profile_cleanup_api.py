"""t103 AC-001 / AC-002 / AC-004 integration tests: strict 422s, mute_audio, N vs N+1 upgrade adoption & Supervisor snapshot.json."""

from __future__ import annotations

import json
import secrets
import sqlite3
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest
from alembic import command
from fastapi.testclient import TestClient

from cbrowser.adapters.database.migrations import (
    get_alembic_config,
    run_database_migrations,
)
from cbrowser.api.app import create_app
from cbrowser.domain.models import ConfigVersionSnapshot, ProfileConfig
from cbrowser.supervisor.control_server import create_control_app
from cbrowser.supervisor.docker_adapter import DockerAdapter
from cbrowser.supervisor.path_validator import PathValidator
from tests.unit.test_t103_launch_args_migration import (
    REVISION_BEFORE,
    WIN_SET,
    _insert_profile,
    _insert_version,
)

REMOVED_FIELD_CASES = [
    ("humanize", True),
    ("human_preset", "careful"),
    ("auto_launch", True),
    ("allow_3p_cookies", False),
    ("transparent_proxy", True),
    ("portable_cookies", False),
    ("launch_args", ["--no-first-run"]),
]


@pytest.fixture
def api_client(tmp_path: Path):
    db_file = tmp_path / "cleanup.db"
    run_database_migrations(db_file)
    admin_pass = secrets.token_urlsafe(32)
    admin_file = tmp_path / "admin.pwd"
    admin_file.write_text(admin_pass, encoding="utf-8")
    admin_file.chmod(0o600)
    sup_file = tmp_path / "sup.token"
    sup_token = secrets.token_urlsafe(32)
    sup_file.write_text(sup_token, encoding="utf-8")
    sup_file.chmod(0o600)
    app = create_app(
        db_path=db_file,
        admin_password_file=admin_file,
        supervisor_token_file=sup_file,
    )
    with TestClient(app, base_url="https://127.0.0.1:56661") as client:
        login = client.post("/api/v1/auth/login", json={"password": admin_pass})
        assert login.status_code == 200
        client.headers.update(
            {
                "X-CSRF-Token": login.json()["csrf_token"],
                "Origin": "https://127.0.0.1:56661",
            }
        )
        yield client, db_file, sup_token


@pytest.mark.parametrize("field,value", REMOVED_FIELD_CASES)
def test_create_and_update_reject_removed_fields_with_422_and_zero_writes(
    api_client, field: str, value
) -> None:
    client, _, _ = api_client

    bad_create = client.post("/api/v1/profiles", json={"name": "Bad", field: value})
    assert bad_create.status_code == 422, bad_create.text
    body = bad_create.json()
    assert any(field in str(d.get("loc", [])) for d in body.get("details", [])), body
    assert client.get("/api/v1/profiles").json() == []

    good_create = client.post("/api/v1/profiles", json={"name": "Clean"})
    assert good_create.status_code == 201, good_create.text
    created = good_create.json()
    pid = created["id"]
    assert created["mute_audio"] is False
    assert created["clipboard_sync"] is True
    assert created["set_google_default"] is True
    assert created["restore_session"] is True
    assert created["capture_preview"] is True
    assert created["geoip"] is True
    assert created["locale"] == "en-US"
    assert created["timezone"] is None
    assert created["screen_width"] == 1920
    assert created["screen_height"] == 1080
    assert created["color_scheme"] == "light"
    assert created["allow_extensions"] is False
    assert created["extension_ids"] == []
    for gone, _ in REMOVED_FIELD_CASES:
        assert gone not in created

    for method in ("patch", "put"):
        bad_upd = getattr(client, method)(
            f"/api/v1/profiles/{pid}", json={field: value}
        )
        assert bad_upd.status_code == 422, bad_upd.text
        upd_body = bad_upd.json()
        assert any(
            field in str(d.get("loc", [])) for d in upd_body.get("details", [])
        ), upd_body

    versions = client.get(f"/api/v1/profiles/{pid}/versions").json()
    assert [v["version"] for v in versions] == [1]
