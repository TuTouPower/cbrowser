"""t115: coordinator error is an intent-bound domain fact, not a sticky
in-memory residue driven by the retry budget counter.

Replaces ``test_t056_coordinator_errors.py`` wholesale: that file asserted
the retired in-memory ``set_last_error`` / ``clear_last_error`` lifecycle.
Under the intent-bound model the error lives on the runtime row, settles by
intent generation or target version on a pure read, and has no clear path.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

from pydantic import SecretStr

from cbrowser.api.runtime_coordinator import RuntimeCoordinator
from cbrowser.domain.models import ProfileRuntime

ERROR = "Runtime start failed; retry required"


def _runtime(**overrides) -> ProfileRuntime:
    base = dict(
        profile_id="p1",
        display_number=1,
        desired_state="running",
        observed_state="error",
        runtime_instance_id=None,
        config_version=2,
        failure_count=1,
        restart_blocked=False,
        intent_generation=1,
        last_error=None,
        last_error_intent_generation=None,
        last_error_config_version=None,
        updated_at="2026-11-29T00:00:00+00:00",
    )
    base.update(overrides)
    return ProfileRuntime(**base)


def _coordinator(rt: ProfileRuntime) -> RuntimeCoordinator:
    return RuntimeCoordinator(
        supervisor_url="http://127.0.0.1:9",
        supervisor_token=SecretStr("test-token-1234567890abcdef"),
        profile_service=SimpleNamespace(get_runtime=AsyncMock(return_value=rt)),
    )


def test_error_visible_for_current_intent() -> None:
    rt = _runtime(
        last_error=ERROR,
        last_error_intent_generation=1,
        last_error_config_version=2,
    )
    assert _coordinator(rt).get_last_error("p1", runtime=rt) == ERROR


def test_error_auto_invalidates_on_new_intent() -> None:
    """A stopped intent (new generation) needs no clear path at all."""
    rt = _runtime(
        desired_state="stopped",
        observed_state="stopped",
        failure_count=2,
        last_error=ERROR,
        last_error_intent_generation=1,
        last_error_config_version=2,
        intent_generation=2,
    )
    assert _coordinator(rt).get_last_error("p1", runtime=rt) is None


def test_target_version_running_settles_error() -> None:
    rt = _runtime(
        observed_state="running",
        runtime_instance_id="inst-2",
        last_error=ERROR,
        last_error_intent_generation=1,
        last_error_config_version=2,
    )
    assert _coordinator(rt).get_last_error("p1", runtime=rt) is None


def test_old_version_running_keeps_new_version_error() -> None:
    rt = _runtime(
        observed_state="running",
        runtime_instance_id="inst-1",
        config_version=1,
        last_error=ERROR,
        last_error_intent_generation=1,
        last_error_config_version=2,
    )
    assert _coordinator(rt).get_last_error("p1", runtime=rt) == ERROR


async def test_failure_count_never_writes_error() -> None:
    """Retry-budget history must never become a user-visible error."""
    rt = _runtime(failure_count=1, last_error=None)
    coord = _coordinator(rt)
    await coord.reconcile_profile_now("p1")
    assert coord.get_last_error("p1", runtime=rt) is None


async def test_stopped_profile_with_failure_history_stays_clean() -> None:
    rt = _runtime(
        desired_state="stopped",
        observed_state="stopped",
        failure_count=3,
        restart_blocked=True,
        last_error=None,
    )
    coord = _coordinator(rt)
    await coord.reconcile_profile_now("p1")
    assert coord.get_last_error("p1", runtime=rt) is None
