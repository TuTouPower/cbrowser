"""t119: integration tests for global idle-sleep settings API, per-profile disable_idle_sleep instant updates, and Supervisor sync."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from api_auth import create_auth_context
from cbrowser.api.app import create_app


def _auth_headers(ctx, csrf: str) -> dict[str, str]:
    return {"X-CSRF-Token": csrf, "Origin": ctx.allowed_origin}


@pytest.fixture
def api_env(tmp_path: Path):
    ctx = create_auth_context(tmp_path)
    app = create_app(
        db_path=tmp_path / "t119.db",
        admin_password_file=ctx.admin_password_file,
        supervisor_token_file=ctx.supervisor_token_file,
        artifacts_root=tmp_path / "artifacts",
    )
    with TestClient(app, base_url=ctx.allowed_origin) as client:
        login = client.post("/api/v1/auth/login", json={"password": ctx.admin_password})
        assert login.status_code == 200
        yield client, ctx, login.json()["csrf_token"], tmp_path / "t119.db"


def _wire_notice_spy(client: TestClient) -> list[dict]:
    pushed_notices: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/supervisor/v1/state-changes":
            pushed_notices.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(200, json={"status": "ok"})
        return httpx.Response(404, json={"error": "not_found"})

    coord = getattr(client.app.state, "coordinator", None)
    assert coord is not None
    coord.supervisor_url = "http://supervisor.internal"
    coord._token_str = "s" * 32
    coord.transport = httpx.MockTransport(handler)
    coord._client = httpx.AsyncClient(transport=coord.transport)
    return pushed_notices


def test_settings_defaults_validation_persistence_and_supervisor_notice(
    api_env,
) -> None:
    client, ctx, csrf, db_path = api_env
    headers = _auth_headers(ctx, csrf)

    # Unauthenticated and missing-CSRF access fail closed
    with TestClient(client.app, base_url=ctx.allowed_origin) as anon:
        assert anon.get("/api/v1/settings").status_code == 401
        assert (
            anon.patch(
                "/api/v1/settings",
                json={"idle_sleep_enabled": False},
                headers={"Origin": ctx.allowed_origin},
            ).status_code
            == 401
        )
    assert (
        client.patch(
            "/api/v1/settings",
            json={"idle_sleep_enabled": False},
            headers={"Origin": ctx.allowed_origin},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            "/api/v1/settings",
            json={"idle_sleep_enabled": False},
            headers={"X-CSRF-Token": csrf, "Origin": "https://evil.example"},
        ).status_code
        == 403
    )

    # Defaults returned on fresh DB
    get_resp = client.get("/api/v1/settings", headers=headers)
    assert get_resp.status_code == 200
    assert get_resp.json() == {
        "theme": "dark",
        "locale": "zh",
        "idle_sleep_enabled": True,
        "idle_sleep_minutes": 15,
    }

    # Wire mock transport on coordinator to record pushed StateChangeNotices
    pushed_notices = _wire_notice_spy(client)

    # Validation failures return 422 ErrorResponse without mutating persisted state
    for bad_payload in (
        {"idle_sleep_minutes": 0},
        {"idle_sleep_minutes": -5},
        {"idle_sleep_minutes": 1441},
        {"idle_sleep_minutes": 1.5},
        {"idle_sleep_minutes": "not-an-int"},
        {"idle_sleep_minutes": True},
        {"idle_sleep_enabled": "bogus"},
        {"idle_sleep_enabled": 2},
        {"unknown_key": "x"},
    ):
        bad = client.patch("/api/v1/settings", json=bad_payload, headers=headers)
        assert bad.status_code == 422, f"{bad_payload}: {bad.text}"
        body = bad.json()
        assert {"error", "message", "retryable"} <= body.keys()

    # Explicitly verify persisted values were untouched after 422 rejections
    after_bad = client.get("/api/v1/settings", headers=headers)
    assert after_bad.status_code == 200
    assert after_bad.json() == {
        "theme": "dark",
        "locale": "zh",
        "idle_sleep_enabled": True,
        "idle_sleep_minutes": 15,
    }

    # Partial updates keep other fields untouched
    p1 = client.patch(
        "/api/v1/settings",
        json={"idle_sleep_enabled": False},
        headers=headers,
    )
    assert p1.status_code == 200, p1.text
    assert p1.json() == {
        "theme": "dark",
        "locale": "zh",
        "idle_sleep_enabled": False,
        "idle_sleep_minutes": 15,
    }
    p2 = client.patch(
        "/api/v1/settings",
        json={"idle_sleep_minutes": 45, "locale": "en"},
        headers=headers,
    )
    assert p2.status_code == 200, p2.text
    assert p2.json() == {
        "theme": "dark",
        "locale": "en",
        "idle_sleep_enabled": False,
        "idle_sleep_minutes": 45,
    }
    p3 = client.patch(
        "/api/v1/settings",
        json={"theme": "light"},
        headers=headers,
    )
    assert p3.status_code == 200, p3.text
    assert p3.json() == {
        "theme": "light",
        "locale": "en",
        "idle_sleep_enabled": False,
        "idle_sleep_minutes": 45,
    }

    # Pushed notices reflect monotonic idle_sleep revisions (theme-only PATCH does not push idle_sleep)
    sleep_notices = [n for n in pushed_notices if n.get("idle_sleep") is not None]
    assert len(sleep_notices) == 2
    assert sleep_notices[0]["idle_sleep"]["enabled"] is False
    assert sleep_notices[0]["idle_sleep"]["minutes"] == 15
    assert sleep_notices[1]["idle_sleep"]["enabled"] is False
    assert sleep_notices[1]["idle_sleep"]["minutes"] == 45
    assert sleep_notices[1]["idle_sleep"]["revision"] > sleep_notices[0]["idle_sleep"]["revision"]

    # Boundary values 1 and 1440 succeed
    assert client.patch("/api/v1/settings", json={"idle_sleep_minutes": 1}, headers=headers).status_code == 200
    assert client.patch("/api/v1/settings", json={"idle_sleep_minutes": 1440}, headers=headers).status_code == 200

    # Internal supervisor snapshot exposes latest idle_sleep policy
    sup_token = Path(ctx.supervisor_token_file).read_text(encoding="utf-8").strip()
    snap = client.get(
        "/api/v1/internal/supervisor/state/snapshot",
        headers={"Authorization": f"Bearer {sup_token}"},
    )
    assert snap.status_code == 200
    assert snap.json()["idle_sleep"]["minutes"] == 1440

    # Persists cleanly across app restart
    app2 = create_app(
        db_path=db_path,
        admin_password_file=ctx.admin_password_file,
        supervisor_token_file=ctx.supervisor_token_file,
        artifacts_root=db_path.parent / "artifacts",
    )
    with TestClient(app2, base_url=ctx.allowed_origin) as client2:
        login2 = client2.post("/api/v1/auth/login", json={"password": ctx.admin_password})
        assert login2.status_code == 200
        res2 = client2.get(
            "/api/v1/settings",
            headers=_auth_headers(ctx, login2.json()["csrf_token"]),
        )
        assert res2.status_code == 200
        assert res2.json() == {
            "theme": "light",
            "locale": "en",
            "idle_sleep_enabled": False,
            "idle_sleep_minutes": 1440,
        }


def test_profile_disable_idle_sleep_instant_no_version_or_pending_and_syncs_state(
    api_env,
) -> None:
    client, ctx, csrf, db_path = api_env
    headers = _auth_headers(ctx, csrf)

    pushed_notices = _wire_notice_spy(client)

    created = client.post(
        "/api/v1/profiles",
        json={"name": "Stay Awake", "geoip": False},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    profile = created.json()
    pid = profile["id"]
    assert profile["disable_idle_sleep"] is False
    assert profile["current_config_version"] == 1

    # Simulate an active running profile bound to config_version=1
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            UPDATE profile_runtimes
            SET desired_state = 'running',
                observed_state = 'running',
                runtime_instance_id = 'inst-1',
                config_version = 1
            WHERE profile_id = ?
            """,
            (pid,),
        )
        conn.commit()

    rt_before = client.get(f"/api/v1/profiles/{pid}/runtime", headers=headers).json()
    rev_before = rt_before["state_revision"]

    updated = client.patch(
        f"/api/v1/profiles/{pid}",
        json={"disable_idle_sleep": True},
        headers=headers,
    )
    assert updated.status_code == 200, updated.text
    u = updated.json()
    assert u["disable_idle_sleep"] is True
    assert u["current_config_version"] == 1

    versions = client.get(f"/api/v1/profiles/{pid}/versions", headers=headers)
    assert versions.status_code == 200
    assert len(versions.json()) == 1

    rt_after = client.get(f"/api/v1/profiles/{pid}/runtime", headers=headers).json()
    assert rt_after["config_pending"] is False
    assert rt_after["observed_state"] == "running"
    assert rt_after["state_revision"] > rev_before

    # Pushed notice carries updated disable_idle_sleep and higher state_revision
    profile_notices = [
        s
        for n in pushed_notices
        for s in n.get("states", [])
        if s.get("profile_id") == pid
    ]
    assert profile_notices
    assert profile_notices[-1]["disable_idle_sleep"] is True
    assert profile_notices[-1]["state_revision"] == rt_after["state_revision"]

    # Snapshot and collection include disable_idle_sleep=True
    sup_token = Path(ctx.supervisor_token_file).read_text(encoding="utf-8").strip()
    snap = client.get(
        "/api/v1/internal/supervisor/state/snapshot",
        headers={"Authorization": f"Bearer {sup_token}"},
    ).json()
    assert snap["profiles"][0]["disable_idle_sleep"] is True

    col = client.get("/api/v1/profiles/collection", headers=headers).json()
    assert col["items"][0]["disable_idle_sleep"] is True

    # Explicit null on PATCH disable_idle_sleep returns 422 (t119_code_f001), never 500
    null_resp = client.patch(
        f"/api/v1/profiles/{pid}",
        json={"disable_idle_sleep": None},
        headers=headers,
    )
    assert null_resp.status_code == 422, null_resp.text
    assert {"error", "message", "retryable"} <= null_resp.json().keys()
    assert client.get(f"/api/v1/profiles/{pid}", headers=headers).json()["disable_idle_sleep"] is True

    # Creating explicitly with disable_idle_sleep=True and toggling stopped profile works without version bump
    created_exempt = client.post(
        "/api/v1/profiles",
        json={"name": "Born Exempt", "geoip": False, "disable_idle_sleep": True},
        headers=headers,
    )
    assert created_exempt.status_code == 201, created_exempt.text
    p2 = created_exempt.json()
    assert p2["disable_idle_sleep"] is True
    p2_id = p2["id"]
    p2_rt_before = client.get(f"/api/v1/profiles/{p2_id}/runtime", headers=headers).json()
    p2_pat = client.patch(
        f"/api/v1/profiles/{p2_id}",
        json={"disable_idle_sleep": False},
        headers=headers,
    )
    assert p2_pat.status_code == 200
    assert p2_pat.json()["disable_idle_sleep"] is False
    assert p2_pat.json()["current_config_version"] == 1
    p2_rt_after = client.get(f"/api/v1/profiles/{p2_id}/runtime", headers=headers).json()
    assert p2_rt_after["config_pending"] is False
    assert p2_rt_after["state_revision"] > p2_rt_before["state_revision"]


def test_internal_idle_sleep_desired_state_fenced_against_exemption_and_global_disable(
    api_env,
) -> None:
    """t119_code_f002: internal source=idle_sleep write refuses to stop when exempt or globally disabled."""
    client, ctx, csrf, db_path = api_env
    headers = _auth_headers(ctx, csrf)
    sup_token = Path(ctx.supervisor_token_file).read_text(encoding="utf-8").strip()
    sup_headers = {"Authorization": f"Bearer {sup_token}"}

    # Case A: Single-profile disable_idle_sleep=True races ahead of stale-generation idle_sleep RPC.
    p_a = client.post(
        "/api/v1/profiles", json={"name": "Race A", "geoip": False}, headers=headers
    ).json()
    pid_a = p_a["id"]
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "UPDATE profile_runtimes SET desired_state='running', observed_state='running', "
            "runtime_instance_id='inst-a', config_version=1 WHERE profile_id=?",
            (pid_a,),
        )
        conn.commit()
    gen_a = client.get("/api/v1/internal/supervisor/state/snapshot", headers=sup_headers).json()["profiles"][0]["intent_generation"]

    assert (
        client.patch(
            f"/api/v1/profiles/{pid_a}",
            json={"disable_idle_sleep": True},
            headers=headers,
        ).status_code
        == 200
    )
    sleep_a = client.patch(
        f"/api/v1/internal/supervisor/profiles/{pid_a}/runtime/desired-state",
        json={"desired_state": "stopped"},
        headers={
            **sup_headers,
            "X-Cbrowser-Intent-Source": "idle_sleep",
            "X-Cbrowser-Expected-Intent-Generation": str(gen_a),
        },
    )
    assert sleep_a.status_code == 200, sleep_a.text
    assert sleep_a.json()["desired_state"] == "running"
    snap_a_after = client.get("/api/v1/internal/supervisor/state/snapshot", headers=sup_headers).json()["profiles"]
    st_a_after = next(item for item in snap_a_after if item["profile_id"] == pid_a)
    assert st_a_after["desired_state"] == "running"
    assert st_a_after["intent_generation"] == gen_a
    assert st_a_after["desired_state_source"] != "idle_sleep"

    # Case B: Global idle_sleep_enabled=False races ahead of stale-generation idle_sleep RPC.
    p_b = client.post(
        "/api/v1/profiles", json={"name": "Race B", "geoip": False}, headers=headers
    ).json()
    pid_b = p_b["id"]
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "UPDATE profile_runtimes SET desired_state='running', observed_state='running', "
            "runtime_instance_id='inst-b', config_version=1 WHERE profile_id=?",
            (pid_b,),
        )
        conn.commit()
    snap_b = client.get("/api/v1/internal/supervisor/state/snapshot", headers=sup_headers).json()["profiles"]
    gen_b = next(item["intent_generation"] for item in snap_b if item["profile_id"] == pid_b)

    assert (
        client.patch(
            "/api/v1/settings",
            json={"idle_sleep_enabled": False},
            headers=headers,
        ).status_code
        == 200
    )
    sleep_b = client.patch(
        f"/api/v1/internal/supervisor/profiles/{pid_b}/runtime/desired-state",
        json={"desired_state": "stopped"},
        headers={
            **sup_headers,
            "X-Cbrowser-Intent-Source": "idle_sleep",
            "X-Cbrowser-Expected-Intent-Generation": str(gen_b),
        },
    )
    assert sleep_b.status_code == 200, sleep_b.text
    assert sleep_b.json()["desired_state"] == "running"
    snap_b_after = client.get("/api/v1/internal/supervisor/state/snapshot", headers=sup_headers).json()["profiles"]
    st_b_after = next(item for item in snap_b_after if item["profile_id"] == pid_b)
    assert st_b_after["desired_state"] == "running"
    assert st_b_after["intent_generation"] == gen_b
    assert st_b_after["desired_state_source"] != "idle_sleep"
