"""t0364: scripts/import_chrome_to_container.py orchestration tests.

The exporter itself (snapshot/Keychain/decrypt/submit) is covered by the
t0352 suite; here only the script layer is exercised with the exporter and
control-plane login replaced by fakes, so no real Chrome profile, Keychain
entry or container is touched.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = ROOT / "scripts" / "import_chrome_to_container.py"


def _load_module():
    spec = importlib.util.spec_from_file_location(
        "import_chrome_to_container", SCRIPT_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


script = _load_module()


def _args(**overrides):
    base = {
        "confirm_keychain": False,
        "confirm_passwords": False,
        "target": "existing",
        "env_selector": "US-Shop-01",
        "proxy_id": None,
        "direct_egress_confirmed": False,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def test_validate_requires_keychain_confirm_for_cookies() -> None:
    with pytest.raises(script.ScriptError) as excinfo:
        script.validate_combinations(_args(), ("cookies",))
    assert excinfo.value.reason == "invalid_args"
    script.validate_combinations(_args(confirm_keychain=True), ("cookies",))


def test_validate_requires_password_confirm() -> None:
    with pytest.raises(script.ScriptError) as excinfo:
        script.validate_combinations(
            _args(confirm_keychain=True), ("cookies", "passwords")
        )
    assert excinfo.value.reason == "invalid_args"
    script.validate_combinations(
        _args(confirm_keychain=True, confirm_passwords=True), ("cookies", "passwords")
    )


def test_validate_new_target_requires_egress_decision() -> None:
    with pytest.raises(script.ScriptError):
        script.validate_combinations(
            _args(target="new", env_selector=None), ("bookmarks",)
        )
    script.validate_combinations(
        _args(target="new", env_selector=None, proxy_id="prx_1"), ("bookmarks",)
    )
    script.validate_combinations(
        _args(target="new", env_selector=None, direct_egress_confirmed=True),
        ("bookmarks",),
    )


def test_validate_existing_requires_env() -> None:
    with pytest.raises(script.ScriptError):
        script.validate_combinations(_args(env_selector=None), ("bookmarks",))


def test_selected_types_defaults_and_toggles() -> None:
    args = SimpleNamespace(
        types=None,
        no_cookies=True,
        no_local_storage=False,
        no_indexed_db=False,
        no_bookmarks=False,
        no_preferences=False,
        include_history=True,
        include_passwords=False,
    )
    selected = script.resolve_selected_types(args)
    assert "cookies" not in selected
    assert "history" in selected
    assert "local_storage" in selected


def _fake_session(monkeypatch, items):
    monkeypatch.setattr(script, "_api_get_json", lambda session, path: {"items": items})
    return {
        "opener": None,
        "origin": "http://127.0.0.1:56661",
        "cookie": "x",
        "csrf_token": "y",
    }


def test_resolve_target_by_name_and_id(monkeypatch) -> None:
    session = _fake_session(
        monkeypatch,
        [
            {"id": "prf_a", "name": "US-Shop-01", "observed_state": "stopped"},
            {"id": "prf_b", "name": "Other", "observed_state": "stopped"},
        ],
    )
    assert (
        script.resolve_existing_target(session, "US-Shop-01")["profile_id"] == "prf_a"
    )
    assert script.resolve_existing_target(session, "prf_b")["profile_id"] == "prf_b"


def test_resolve_target_rejects_unknown_ambiguous_and_running(monkeypatch) -> None:
    session = _fake_session(
        monkeypatch,
        [
            {"id": "prf_a", "name": "Dup", "observed_state": "stopped"},
            {"id": "prf_b", "name": "Dup", "observed_state": "stopped"},
            {"id": "prf_c", "name": "Running", "observed_state": "running"},
        ],
    )
    with pytest.raises(script.ScriptError) as exc_not_found:
        script.resolve_existing_target(session, "Missing")
    assert exc_not_found.value.reason == "target_not_found"
    with pytest.raises(script.ScriptError) as exc_amb:
        script.resolve_existing_target(session, "Dup")
    assert exc_amb.value.reason == "ambiguous_target"
    with pytest.raises(script.ScriptError) as exc_run:
        script.resolve_existing_target(session, "Running")
    assert exc_run.value.reason == "target_not_stopped"


def test_loopback_validation_rejects_non_loopback() -> None:
    with pytest.raises(script.ScriptError) as excinfo:
        script._login("http://192.168.31.76:56661", None)
    assert excinfo.value.reason == "invalid_source"


def test_export_flow_resolves_and_waits(monkeypatch, capsys) -> None:
    captured = {}

    def fake_run_export(options):
        captured["options"] = options
        return {
            "submitted": True,
            "http_status": 201,
            "response": {"job_id": "imp_1", "status": "running"},
        }

    monkeypatch.setattr(script, "_login", lambda url, pw: {"origin": url})
    monkeypatch.setattr(
        script, "resolve_existing_target", lambda session, sel: {"profile_id": "prf_a"}
    )
    monkeypatch.setattr(script, "run_export", fake_run_export)
    monkeypatch.setattr(
        script,
        "wait_for_job",
        lambda session, job_id, timeout_seconds=600.0: {"status": "complete"},
    )

    rc = script.main(
        [
            "export",
            "--profile",
            "Default",
            "--env",
            "US-Shop-01",
            "--no-cookies",
        ]
    )
    assert rc == 0
    options = captured["options"]
    assert options.target == "existing"
    assert options.profile_id == "prf_a"
    assert options.submit is True
    out = json.loads(capsys.readouterr().out)
    assert out["job_final"]["status"] == "complete"


def test_export_validation_fails_before_login_or_export(monkeypatch, capsys) -> None:
    calls = {"login": 0, "run": 0}

    def counting_login(url, pw):
        calls["login"] += 1
        return {"origin": url}

    def counting_run(options):
        calls["run"] += 1
        return {}

    monkeypatch.setattr(script, "_login", counting_login)
    monkeypatch.setattr(script, "run_export", counting_run)

    rc = script.main(["export", "--profile", "Default", "--env", "US-Shop-01"])
    assert rc == 2
    assert calls == {"login": 0, "run": 0}
    assert json.loads(capsys.readouterr().out)["error"] == "invalid_args"


def test_discover_json(monkeypatch, capsys) -> None:
    fake = SimpleNamespace(
        profile_identifier="Default",
        display_name="Person 1",
        chrome_version="158.0",
        last_used=True,
        to_dict=lambda: {"profile_identifier": "Default", "display_name": "Person 1"},
    )
    monkeypatch.setattr(
        script, "discover_chrome_profiles", lambda user_data_dir=None: [fake]
    )
    assert script.main(["discover", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["profiles"][0]["profile_identifier"] == "Default"
