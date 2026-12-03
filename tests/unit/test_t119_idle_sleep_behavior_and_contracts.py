"""t119: unit tests for global idle-sleep settings, per-profile exemption, state sync, timer reset, and deployment retirement."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from alembic import command
from alembic.config import Config

import cbrowser.supervisor.core as core_mod
from cbrowser.adapters.database.migrations import run_database_migrations
from cbrowser.adapters.database.repository import (
    CONFIG_VERSION_FIELDS,
    INSTANT_FIELDS,
    ProfileRepository,
)
from cbrowser.adapters.database.session import create_engine_and_maker
from cbrowser.domain.models import ProfileConfig
from cbrowser.shared import runtime_tuning as tuning
from cbrowser.shared.state_protocol import (
    IdleSleepPolicy,
    StateChangeNotice,
    StateSnapshot,
    SupervisorProfileState,
)
from cbrowser.supervisor.core import ActiveSession, SupervisorCore
from cbrowser.supervisor.path_validator import PathValidator
from cbrowser.supervisor.port_allocator import PortAllocator
from cbrowser.supervisor.state_cache import SupervisorStateCache
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parents[2]


def _alembic_cfg(db_path: Path) -> Config:
    cfg = Config()
    cfg.attributes["configure_logger"] = False
    cfg.set_main_option("script_location", str(ROOT / "src" / "backend" / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    return cfg


def _state(
    profile_id: str,
    *,
    state_revision: int = 1,
    disable_idle_sleep: bool = False,
    desired_state: str = "running",
    desired_state_source: str = "manual",
    intent_generation: int = 3,
) -> SupervisorProfileState:
    return SupervisorProfileState(
        profile_id=profile_id,
        display_number=1 if profile_id == "p1" else 2,
        desired_state=desired_state,
        observed_state="running",
        runtime_instance_id=f"inst-{profile_id}",
        config_version=1,
        failure_count=0,
        state_revision=state_revision,
        intent_generation=intent_generation,
        desired_state_source=desired_state_source,
        disable_idle_sleep=disable_idle_sleep,
        updated_at="2026-12-03T00:00:00Z",
    )


def _supervisor_core(
    tmp_path: Path,
    *,
    policy_box: list[IdleSleepPolicy | None],
    profiles_box: list[list[SupervisorProfileState]],
):
    class FakeApi:
        def __init__(self) -> None:
            self.patches: list[tuple[str, dict]] = []

        async def patch(self, url: str, **kwargs):
            self.patches.append((url, kwargs))

            class Resp:
                status_code = 200
                headers: dict[str, str] = {}

                def raise_for_status(self) -> None:
                    return None

                def json(self) -> dict:
                    return {}

            return Resp()

    validator = PathValidator(tmp_path)
    for pid in ("p1", "p2"):
        secret_dir = validator.get_secret_dir(pid)
        secret_dir.mkdir(parents=True, exist_ok=True)
        (secret_dir / "agent_secret.txt").write_text("x" * 40, encoding="utf-8")

    docker_calls: list[str] = []
    stream_starts: list[dict] = []
    uds_controls: list[tuple[str, str, dict | None]] = []

    class FakeUdsClient:
        def __init__(self, pid: str) -> None:
            self._pid = pid

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, path: str, json: dict | None = None):
            uds_controls.append((self._pid, path, json))
            return SimpleNamespace(
                status_code=200,
                json=lambda: {"status": "ok", "action": "consumer_state", "data": {"status": "ok"}},
            )

    async def start_stream(**kwargs):
        stream_starts.append(kwargs)
        return SimpleNamespace(id=f"stream-new-{len(stream_starts)}", status="running")

    def get_profile_containers(pid: str):
        sess = core._sessions.get(pid)
        browser_id = sess.browser_container_id if sess else f"b-{pid}"
        stream_id = sess.stream_container_id if sess else None
        return {
            "browser": SimpleNamespace(id=browser_id, name=f"cbrowser-{pid}-browser", status="running"),
            "stream": SimpleNamespace(id=stream_id, name=f"cbrowser-{pid}-stream", status="running")
            if stream_id
            else None,
        }

    adapter = SimpleNamespace(
        validator=validator,
        resolve_gateway_container_id=lambda: "gw-1",
        attach_profile_infrastructure=MagicMock(
            return_value={"gateway_ip": "10.0.0.2", "gateway_url": "ws://10.0.0.2:8443"}
        ),
        inspect_media_network=MagicMock(
            return_value={"exists": True, "conforms": True, "gateway_attached_id": "gw-1"}
        ),
        get_stream_container_name=lambda pid: f"stream-{pid}",
        get_profile_containers=get_profile_containers,
        cleanup_container_by_name=lambda name: docker_calls.append(name),
        start_stream_container=start_stream,
        inspect_browser_network_policy=MagicMock(return_value={"conforms": True}),
        browser_policy_spec=MagicMock(return_value=SimpleNamespace()),
        verify_container_policy=MagicMock(return_value=True),
    )

    api = FakeApi()
    core = SupervisorCore(
        adapter,
        PortAllocator(30000, 30010),
        None,
        api,
        gateway_url="ws://10.0.0.2:8443",
        gateway_container_id="gw-1",
        gateway_control=SimpleNamespace(
            has_foreground_viewers=AsyncMock(return_value=False),
            agent_registered=AsyncMock(return_value=False),
            registration_status=AsyncMock(return_value={}),
        ),
        stream_on_demand=True,
    )
    core.stream_idle_grace_seconds = 30.0
    core._auth_headers = lambda: {}
    core.resource_monitor = SimpleNamespace(sample=AsyncMock())
    core._agent_uds_client = lambda pid: FakeUdsClient(pid)  # type: ignore[method-assign]

    async def fake_snapshot(_cursor: str | None, _limit: int) -> StateSnapshot:
        return StateSnapshot(
            api_epoch="e1",
            profiles=list(profiles_box[0]),
            idle_sleep=policy_box[0],
            next_cursor=None,
        )

    core.state_cache._fetch = fake_snapshot  # type: ignore[method-assign]
    return core, api, docker_calls, stream_starts, uds_controls


def test_instant_fields_include_disable_idle_sleep() -> None:
    assert "disable_idle_sleep" in ProfileConfig.model_fields
    assert ProfileConfig(name="Test").disable_idle_sleep is False
    assert "disable_idle_sleep" in INSTANT_FIELDS
    assert "disable_idle_sleep" not in CONFIG_VERSION_FIELDS


def test_deployment_and_runtime_tuning_retire_idle_sleep_env_vars(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert not hasattr(tuning, "IDLE_SLEEP_ENV")
    assert not hasattr(tuning, "IDLE_SLEEP_THRESHOLD_ENV")

    for rel in ("compose.yaml", ".env.example", "scripts/deploy.sh"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "CBROWSER_IDLE_SLEEP" not in text, rel
        assert "CBROWSER_IDLE_SLEEP_THRESHOLD" not in text, rel

    monkeypatch.setenv("CBROWSER_IDLE_SLEEP", "0")
    monkeypatch.setenv("CBROWSER_IDLE_SLEEP_THRESHOLD", "5")
    core, _, _, _, _ = _supervisor_core(
        tmp_path, policy_box=[None], profiles_box=[[]]
    )
    assert core.idle_sleep_enabled is True
    assert core.idle_sleep_threshold_seconds == 900.0


@pytest.mark.asyncio
async def test_migration_0023_upgrades_legacy_db_and_preserves_defaults(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "legacy_0022.db"
    cfg = _alembic_cfg(db_path)
    command.upgrade(cfg, "a11800220001")

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO profiles (
                id, name, fingerprint_seed, screen_width, screen_height,
                geoip, clipboard_sync, color_scheme,
                set_google_default, capture_preview, restore_session,
                user_data_dir, sort_order,
                current_config_version, created_at, updated_at,
                fingerprint_platform, capture_preview_epoch, display_number,
                include_cjk_fonts, allow_extensions, extension_ids, mute_audio
            ) VALUES (
                'p-legacy', 'Legacy', 123456, 1920, 1080,
                1, 1, 'light',
                1, 1, 1,
                '/data/profiles/p-legacy/profile', 0,
                1, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z',
                'windows', 0, 1,
                0, 0, '[]', 0
            )
            """
        )
        conn.execute(
            "INSERT INTO settings (key, value, updated_at) VALUES ('ui.theme', 'light', '2026-01-01T00:00:00Z')"
        )
        conn.commit()

    run_database_migrations(db_path)

    with sqlite3.connect(db_path) as conn:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(profiles)").fetchall()}
        assert "disable_idle_sleep" in cols
        val = conn.execute(
            "SELECT disable_idle_sleep FROM profiles WHERE id = 'p-legacy'"
        ).fetchone()
        assert val is not None and val[0] == 0

    engine, maker = create_engine_and_maker(db_path)
    try:
        repo = ProfileRepository(maker)
        profile = await repo.get_profile("p-legacy")
        assert profile is not None
        assert profile.config.disable_idle_sleep is False
        settings = await repo.get_settings()
        assert settings.theme == "light"
        assert settings.idle_sleep_enabled is True
        assert settings.idle_sleep_minutes == 15
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_state_cache_fences_idle_sleep_policy_by_revision_and_epoch() -> None:
    snap_e1 = StateSnapshot(
        api_epoch="e1",
        profiles=[_state("p1", state_revision=1)],
        idle_sleep=IdleSleepPolicy(enabled=True, minutes=15, revision=2),
    )
    fetcher = AsyncMock(return_value=snap_e1)
    cache = SupervisorStateCache(fetcher)
    assert await cache.sync_now() is True
    assert cache.idle_sleep_policy == IdleSleepPolicy(enabled=True, minutes=15, revision=2)

    # Stale revision under the same epoch is ignored.
    cache.apply_notice(
        StateChangeNotice(
            api_epoch="e1",
            idle_sleep=IdleSleepPolicy(enabled=False, minutes=99, revision=1),
        )
    )
    assert cache.idle_sleep_policy == IdleSleepPolicy(enabled=True, minutes=15, revision=2)

    # Newer revision updates global policy immediately.
    cache.apply_notice(
        StateChangeNotice(
            api_epoch="e1",
            idle_sleep=IdleSleepPolicy(enabled=False, minutes=30, revision=3),
        )
    )
    assert cache.idle_sleep_policy == IdleSleepPolicy(enabled=False, minutes=30, revision=3)

    # Epoch change invalidates cached policy until fresh snapshot lands via sync_now().
    cache.apply_notice(StateChangeNotice(api_epoch="e2"))
    assert cache.authoritative() is False
    assert cache.idle_sleep_policy is None

    fetcher.return_value = StateSnapshot(
        api_epoch="e2",
        profiles=[_state("p1", state_revision=1)],
        idle_sleep=IdleSleepPolicy(enabled=True, minutes=45, revision=1),
    )
    assert await cache.sync_now() is True
    assert cache.authoritative() is True
    assert cache.idle_sleep_policy == IdleSleepPolicy(enabled=True, minutes=45, revision=1)


@pytest.mark.asyncio
async def test_global_toggle_resets_idle_timer_and_preserves_stream_and_throttling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy_box: list[IdleSleepPolicy | None] = [
        IdleSleepPolicy(enabled=False, minutes=1, revision=1)
    ]
    profiles_box = [[_state("p1", state_revision=1)]]
    core, api, docker_calls, stream_starts, uds_controls = _supervisor_core(
        tmp_path, policy_box=policy_box, profiles_box=profiles_box
    )
    core._sessions["p1"] = ActiveSession(
        "p1", "inst-p1", 1, 30000, "b1", "s1", desired_state="running", observed_state="running"
    )
    await core.state_cache.sync_now()

    clock = [100.0]
    monkeypatch.setattr(core_mod.time, "monotonic", lambda: clock[0])

    # While globally disabled: no sleep even after hours, but stream teardown & real UDS throttling work.
    await core.sample_resources()
    clock[0] = 131.0  # past 30s stream idle grace
    await core.sample_resources()
    assert core._sessions["p1"].stream_container_id is None  # stream torn down after 30s
    assert "stream-p1" in docker_calls
    assert ("p1", "/control", {"action": "consumer_state", "params": {"active": False}}) in uds_controls
    last_targets = core.resource_monitor.sample.await_args_list[-1].args[0]
    assert last_targets[0].has_foreground_viewers is False

    # Even while globally disabled, a torn-down stream can be re-created on demand.
    demand = await core.handle_consumer_demand("p1", viewer_handshake=True, active=True)
    assert demand["stream_requested"] is True
    assert len(stream_starts) == 1
    assert core._sessions["p1"].stream_container_id == "stream-new-1"
    assert ("p1", "/control", {"action": "consumer_state", "params": {"active": True}}) in uds_controls

    # Drop viewer demand cleanly and let stream tear down again before re-enabling auto-sleep.
    core.update_consumer_interest("p1", handshaking=False, viewer=False)
    clock[0] = 200.0
    await core.sample_resources()
    clock[0] = 231.0
    await core.sample_resources()
    assert core._sessions["p1"].stream_container_id is None

    clock[0] = 3700.0
    await core.sample_resources()
    assert api.patches == []
    assert "p1" not in core._idle_since

    # Re-enable global auto-sleep at t=3700 -> countdown must restart at t=3700 (not instant sleep!).
    core.state_cache.apply_notice(
        StateChangeNotice(
            api_epoch="e1",
            idle_sleep=IdleSleepPolicy(enabled=True, minutes=1, revision=2),
        )
    )
    await core.sample_resources()
    assert api.patches == []
    assert core._idle_since["p1"] == 3700.0

    clock[0] = 3759.0
    await core.sample_resources()
    assert api.patches == []

    clock[0] = 3761.0
    await core.sample_resources()
    assert len(api.patches) == 1
    assert api.patches[0][1]["headers"]["X-Cbrowser-Intent-Source"] == "idle_sleep"


@pytest.mark.asyncio
async def test_per_profile_exemption_and_dynamic_minutes_and_race_abort(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy_box: list[IdleSleepPolicy | None] = [
        IdleSleepPolicy(enabled=True, minutes=5, revision=1)
    ]
    profiles_box = [
        [
            _state("p1", state_revision=1, disable_idle_sleep=True),
            _state("p2", state_revision=1, disable_idle_sleep=False),
        ]
    ]
    core, api, docker_calls, stream_starts, uds_controls = _supervisor_core(
        tmp_path, policy_box=policy_box, profiles_box=profiles_box
    )
    core._sessions["p1"] = ActiveSession(
        "p1", "inst-p1", 1, 30000, "b1", "s1", desired_state="running", observed_state="running"
    )
    core._sessions["p2"] = ActiveSession(
        "p2", "inst-p2", 1, 30001, "b2", "s2", desired_state="running", observed_state="running"
    )
    await core.state_cache.sync_now()

    clock = [100.0]
    monkeypatch.setattr(core_mod.time, "monotonic", lambda: clock[0])

    # Both start idle at t=100; p1 is exempt so _idle_since is never accumulated, yet throttling runs for both.
    await core.sample_resources()
    assert "p1" not in core._idle_since
    assert core._idle_since["p2"] == 100.0
    assert ("p1", "/control", {"action": "consumer_state", "params": {"active": False}}) in uds_controls
    assert ("p2", "/control", {"action": "consumer_state", "params": {"active": False}}) in uds_controls
    last_targets = core.resource_monitor.sample.await_args_list[-1].args[0]
    assert all(target.has_foreground_viewers is False for target in last_targets)

    # At t=250 (150s idle): threshold=5min (300s) -> neither sleeps yet, both reclaim idle streams.
    clock[0] = 250.0
    await core.sample_resources()
    assert api.patches == []
    assert core._sessions["p1"].stream_container_id is None
    assert core._sessions["p2"].stream_container_id is None
    assert set(docker_calls) == {"stream-p1", "stream-p2"}

    # Exempt p1 still restores its stream on demand after teardown.
    demand = await core.handle_consumer_demand("p1", viewer_handshake=True, active=True)
    assert demand["stream_requested"] is True
    assert len(stream_starts) == 1
    core.update_consumer_interest("p1", handshaking=False, viewer=False)
    clock[0] = 251.0
    await core.sample_resources()
    clock[0] = 282.0
    await core.sample_resources()
    assert core._sessions["p1"].stream_container_id is None

    # Shrink wait minutes 5 -> 2 (120s): p2 has been idle >= 120s -> sleeps immediately; p1 stays awake!
    core.state_cache.apply_notice(
        StateChangeNotice(
            api_epoch="e1",
            idle_sleep=IdleSleepPolicy(enabled=True, minutes=2, revision=2),
        )
    )
    await core.sample_resources()
    assert len(api.patches) == 1
    assert api.patches[0][0].endswith("/p2/runtime/desired-state")
    core._sessions.pop("p2", None)
    api.patches.clear()

    # Clear p1 exemption at t=282 -> starts fresh timer at t=282; does NOT sleep at t=401 (119s).
    core.state_cache.apply_notice(
        StateChangeNotice(
            api_epoch="e1",
            states=[_state("p1", state_revision=2, disable_idle_sleep=False)],
        )
    )
    await core.sample_resources()
    assert core._idle_since["p1"] == 282.0
    clock[0] = 401.0
    await core.sample_resources()
    assert api.patches == []

    # Increase wait minutes 2 -> 5 (300s): passing old 120s boundary at t=403 does NOT sleep!
    core.state_cache.apply_notice(
        StateChangeNotice(
            api_epoch="e1",
            idle_sleep=IdleSleepPolicy(enabled=True, minutes=5, revision=3),
        )
    )
    clock[0] = 403.0
    await core.sample_resources()
    assert api.patches == []

    # Once elapsed past raised 300s threshold (t=583 >= 282+300), p1 sleeps cleanly.
    clock[0] = 583.0
    await core.sample_resources()
    assert len(api.patches) == 1
    assert api.patches[0][1]["headers"]["X-Cbrowser-Intent-Source"] == "idle_sleep"
    api.patches.clear()

    # Race check inside maybe_idle_sleep: if notice toggles disable_idle_sleep=True before RPC, abort.
    core.state_cache.apply_notice(
        StateChangeNotice(
            api_epoch="e1",
            states=[_state("p1", state_revision=3, disable_idle_sleep=True)],
        )
    )
    assert await core.maybe_idle_sleep("p1", idle_seconds=999.0) is False
    assert api.patches == []

    # Reconcile guard (t119_code_f002): in-flight desired_state='stopped' / source='idle_sleep'
    # must NOT stop container and instead sends wake intent when profile is now exempt.
    core.stop_profile = AsyncMock()  # type: ignore[method-assign]
    await core._reconcile_stopped_intent(
        "p1",
        {
            "desired_state": "stopped",
            "desired_state_source": "idle_sleep",
            "intent_generation": 4,
            "disable_idle_sleep": True,
        },
        {"id": "b1", "status": "running"},
        None,
        "inst-p1",
    )
    core.stop_profile.assert_not_awaited()
    assert len(api.patches) == 1
    assert api.patches[0][1]["headers"]["X-Cbrowser-Intent-Source"] == "wake"
    assert api.patches[0][1]["json"] == {"desired_state": "running"}
