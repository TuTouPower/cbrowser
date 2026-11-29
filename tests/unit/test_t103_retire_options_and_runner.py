"""t103 AC-001 / AC-002 / AC-005 unit contracts: removed fields, mute_audio, runner args."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from cbrowser.adapters.database.models import ProfileModel
from cbrowser.adapters.database.repository import (
    CONFIG_VERSION_FIELDS,
    INSTANT_FIELDS,
    METADATA_FIELDS,
)
from cbrowser.domain.models import (
    ProfileConfig,
    ProfileCreateRequest,
    ProfileResponse,
    ProfileUpdateRequest,
)
from cbrowser.fingerprint_verification.probe_collector import sanitize_config_summary
from cbrowser.runtime_agent.runner import BrowserRunner

REMOVED_FIELDS = (
    "humanize",
    "human_preset",
    "auto_launch",
    "allow_3p_cookies",
    "transparent_proxy",
    "portable_cookies",
    "launch_args",
)


def test_removed_fields_absent_across_orm_domain_classification_and_probe() -> None:
    orm_cols = set(ProfileModel.__table__.columns.keys())
    for field in REMOVED_FIELDS:
        assert field not in orm_cols, field
        assert field not in ProfileConfig.model_fields, field
        assert field not in ProfileCreateRequest.model_fields, field
        assert field not in ProfileUpdateRequest.model_fields, field
        assert field not in ProfileResponse.model_fields, field
        assert field not in CONFIG_VERSION_FIELDS, field
        assert field not in METADATA_FIELDS, field
        assert field not in INSTANT_FIELDS, field

    assert "mute_audio" in orm_cols
    assert "mute_audio" in CONFIG_VERSION_FIELDS
    default_cfg = ProfileConfig(name="Default")
    default_req = ProfileCreateRequest(name="Default")
    assert default_cfg.locale is None
    assert default_req.locale == "en-US"
    for model in (default_cfg, default_req):
        assert model.mute_audio is False
        assert model.clipboard_sync is True
        assert model.set_google_default is True
        assert model.restore_session is True
        assert model.capture_preview is True
        assert model.geoip is True
        assert model.timezone is None
        assert model.screen_width == 1920
        assert model.screen_height == 1080
        assert model.color_scheme == "light"
        assert model.allow_extensions is False
        assert model.extension_ids == []

    summary = sanitize_config_summary(ProfileConfig(name="Probe", mute_audio=True))
    for field in REMOVED_FIELDS:
        assert field not in summary
    assert summary["mute_audio"] is True

    # Legacy snapshot payloads carrying removed keys fail strict ProfileConfig validation
    for field in REMOVED_FIELDS:
        with pytest.raises(ValidationError):
            ProfileConfig(name="Bad", **{field: None if field != "launch_args" else []})


def test_launch_args_module_retired() -> None:
    import importlib.util

    assert importlib.util.find_spec("cbrowser.launch_args") is None


# NOTE (t113 AC-006): retired test_runner_injects_mute_audio_and_restore_session_without_dead_flags
# because runner.launch_stealth_persistent_context was replaced with launch_stealth_native;
# replaced below against the native spec and launch path.
@pytest.mark.asyncio
async def test_t113_runner_injects_mute_audio_and_restore_session_in_native_launch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_specs: list[dict] = []

    async def fake_native_launch(
        *, wrapper_path, user_data_dir, spec, env, browser_ws_url_ready
    ):
        captured_specs.append(spec)
        root_dir = Path(user_data_dir).parent
        pid_file = root_dir / "run" / "chrome.pid"
        pid_file.parent.mkdir(parents=True, exist_ok=True)
        pid_file.write_text("99999", encoding="utf-8")
        dt_file = Path(user_data_dir) / "DevToolsActivePort"
        dt_file.parent.mkdir(parents=True, exist_ok=True)
        dt_file.write_text("9222\n/devtools/browser/x\n", encoding="utf-8")
        await browser_ws_url_ready(SimpleNamespace(pid=99999, returncode=None))
        return SimpleNamespace(pages=[], new_page=AsyncMock(), close=AsyncMock())

    monkeypatch.setattr("cbrowser.runtime_agent.runner.launch_stealth_native", fake_native_launch)
    monkeypatch.setattr("cbrowser.runtime_agent.runner.seed_widevine_hint", lambda *_a, **_kw: None)
    monkeypatch.setattr("cbrowser.runtime_agent.runner.profile_font_dirs", lambda *_a, **_kw: [tmp_path / "f"])
    monkeypatch.setattr("cbrowser.runtime_agent.runner.prepare_profile_fontconfig", lambda *_a, **_kw: tmp_path / "fonts.conf")
    monkeypatch.setattr("cbrowser.runtime_agent.runner.verify_mounted_font_set", lambda **_kw: {"status": "verified"})

    for idx, (mute, restore) in enumerate([(True, True), (False, False)]):
        run_root = tmp_path / f"case_{idx}"
        (run_root / "fonts").mkdir(parents=True, exist_ok=True)
        snap = run_root / "snapshot.json"
        snap.write_text(
            json.dumps(
                {
                    "id": f"s{idx}",
                    "profile_id": "prof1",
                    "version": 1,
                    "config": {
                        "name": "RunTest",
                        "fingerprint_platform": "windows",
                        "font_set_id": "a" * 64,
                        "geoip": False,
                        "locale": "en-US",
                        "mute_audio": mute,
                        "restore_session": restore,
                        "set_google_default": False,
                        "allow_extensions": False,
                        "extension_ids": [],
                    },
                    "created_at": "2026-01-01T00:00:00+00:00",
                }
            ),
            encoding="utf-8",
        )
        runner = BrowserRunner(
            "prof1",
            f"inst_{idx}",
            snap,
            run_root / "run",
            run_root / "profile",
            events_dir=run_root / "events",
            engine_cache_dir=run_root / "engine",
        )
        chrome_bin = run_root / "engine" / "chrome"
        chrome_bin.parent.mkdir(parents=True, exist_ok=True)
        chrome_bin.write_text("", encoding="utf-8")
        monkeypatch.setattr(runner, "resolve_engine_binary", lambda cb=chrome_bin: cb)
        monkeypatch.setattr(runner, "setup_pulse", lambda rr=run_root: (rr / "pulse.sock", rr / "pulse.cookie"))
        monkeypatch.setattr(runner, "setup_display", lambda *_a, **_kw: None)
        (run_root / "run").mkdir(parents=True, exist_ok=True)
        (run_root / "run" / "chrome.pid").write_text("99999", encoding="utf-8")
        (run_root / "profile").mkdir(parents=True, exist_ok=True)
        monkeypatch.setattr(runner, "_resolve_browser_version", AsyncMock(return_value=("Chrome/146", "UA")))
        monkeypatch.setattr(runner, "_apply_native_color_scheme", lambda *_a, **_kw: None)
        monkeypatch.setattr(runner, "_configure_window", AsyncMock())

        class _FakeUrlopenResp:
            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

            def read(self) -> bytes:
                return b'{"webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/browser/x"}'

        monkeypatch.setattr("cbrowser.runtime_agent.runner.urllib.request.urlopen", lambda *_a, **_kw: _FakeUrlopenResp())
        monkeypatch.setattr(
            "cbrowser.runtime_agent.runner.CdpGuard",
            lambda _port: SimpleNamespace(start=AsyncMock(return_value=19222)),
        )
        monkeypatch.setattr("cbrowser.runtime_agent.runner.run_search_defaults_initialization", AsyncMock(return_value="disabled"))
        monkeypatch.setattr("cbrowser.runtime_agent.runner.asyncio.create_task", lambda coro: (coro.close() or None) if hasattr(coro, "close") else None)

        await runner.start()

    assert len(captured_specs) == 2
    on_spec, off_spec = captured_specs
    for spec in captured_specs:
        assert "humanize" not in spec["context_kwargs"]
        assert "human_preset" not in spec["context_kwargs"]
        args = spec["native_args"]
        assert "--fingerprint-allow-3p-cookies" not in args
        assert "--fingerprint-transparent-proxy" not in args
        assert "--fingerprint-portable-cookies" not in args

    assert "--mute-audio" in on_spec["native_args"]
    assert "--restore-last-session" in on_spec["native_args"]
    assert "--disable-extensions" not in on_spec["ignore_default_args"]

    assert "--mute-audio" not in off_spec["native_args"]
    assert "--restore-last-session" not in off_spec["native_args"]
    assert "--disable-extensions" not in off_spec["ignore_default_args"]
