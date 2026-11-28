"""t056 coordinator error tests: A26 (version-bound last errors) and
A15 (downstream ErrorResponse preserved in the Profile error_reason).

Replaces test_runtime_coordinator_error_settle.py wholesale: that file
asserted the old semantics (a read of a converged runtime *cleared* the
stored error).  Under A26 a read never clears; an error settles only
when an instance of its target version reaches running, on a write
path.
"""

from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest
from cbrowser.adapters.database.migrations import run_database_migrations
from cbrowser.adapters.database.repository import ProfileRepository
from cbrowser.adapters.database.session import create_engine_and_maker
from cbrowser.api.runtime_coordinator import (
    ReconcileOutcome,
    RuntimeCoordinator,
)
from cbrowser.api.v1.runtime_views import make_runtime_response
from cbrowser.domain.models import ProfileConfig
from cbrowser.services.profile_service import ProfileService
from pydantic import SecretStr


def _coordinator(profile_service=None) -> RuntimeCoordinator:
    return RuntimeCoordinator(
        supervisor_url=None,
        supervisor_token=SecretStr("test-token-1234567890abcdef"),
        profile_service=profile_service or object(),
    )


def _running_runtime(config_version: int, instance_id: str = "inst-1"):
    return SimpleNamespace(
        desired_state="running",
        observed_state="running",
        runtime_instance_id=instance_id,
        config_version=config_version,
    )


# ---------------------------------------------------------------- A26: pure reads


def test_read_does_not_clear_error() -> None:
    coordinator = _coordinator()
    coordinator.set_last_error("p1", "Supervisor start failed (503)")
    for _ in range(3):
        assert coordinator.get_last_error("p1") == "Supervisor start failed (503)"
    # A read with a merely pending runtime also leaves the error alone.
    pending = SimpleNamespace(
        desired_state="running",
        observed_state="stopped",
        runtime_instance_id=None,
        config_version=1,
    )
    assert coordinator.get_last_error("p1", runtime=pending) is not None
    assert coordinator.get_last_error("p1") == "Supervisor start failed (503)"


def test_old_version_running_keeps_new_version_error() -> None:
    """AC-009 (unit core): an old version running does not settle a new
    version's failure.  Repeated reads keep returning the error."""
    coordinator = _coordinator()
    coordinator.set_last_error(
        "p1", "Supervisor start failed (502)", config_version=2
    )
    old_running = _running_runtime(config_version=1)
    for _ in range(3):
        assert coordinator.get_last_error("p1", runtime=old_running) is not None
        assert coordinator.get_last_error("p1") is not None
    # The new version running settles the read...
    new_running = _running_runtime(config_version=2)
    assert coordinator.get_last_error("p1", runtime=new_running) is None
    # ...but only the write path clears the stored entry.
    assert coordinator.get_last_error("p1") is not None
    coordinator.clear_last_error_if_converged("p1", new_running)
    assert coordinator.get_last_error("p1") is None


def test_versionless_error_clears_on_any_running() -> None:
    """An error recorded without a target version (e.g. Supervisor not
    configured) settles on any running instance, as before."""
    coordinator = _coordinator()
    coordinator.set_last_error("p1", "Supervisor is not configured")
    converged = SimpleNamespace(
        desired_state="running",
        observed_state="running",
        runtime_instance_id="inst-1",
    )
    assert coordinator.get_last_error("p1", runtime=converged) is None
    coordinator.clear_last_error_if_converged("p1", converged)
    assert coordinator.get_last_error("p1") is None


def test_clear_with_older_version_keeps_newer_error() -> None:
    """A clear bound to an older version must not erase a newer
    version's failure (supersession only flows forward)."""
    coordinator = _coordinator()
    coordinator.set_last_error("p1", "boom", config_version=3)
    coordinator.clear_last_error("p1", config_version=2)
    assert coordinator.get_last_error("p1") == "boom"
    coordinator.clear_last_error("p1", config_version=3)
    assert coordinator.get_last_error("p1") is None


def test_set_preserves_target_version_on_follow_up() -> None:
    """A follow-up message about the same failure (no version passed)
    keeps the original target version."""
    coordinator = _coordinator()
    coordinator.set_last_error("p1", "boom", config_version=2)
    coordinator.set_last_error("p1", "boom; retry limit reached")
    old_running = _running_runtime(config_version=1)
    assert coordinator.get_last_error("p1", runtime=old_running) is not None
    new_running = _running_runtime(config_version=2)
    assert coordinator.get_last_error("p1", runtime=new_running) is None


# ------------------------------------------------- A26 + A15 end to end


async def _make_service(tmp_path):
    db_path = tmp_path / "coord_t056.db"
    run_database_migrations(db_path)
    engine, maker = create_engine_and_maker(db_path)
    service = ProfileService(ProfileRepository(maker))
    return db_path, engine, service


def _make_coordinator(service, handler) -> RuntimeCoordinator:
    return RuntimeCoordinator(
        supervisor_url="http://supervisor.internal:8005",
        supervisor_token=SecretStr("test-token-1234567890abcdef"),
        profile_service=service,
        transport=httpx.MockTransport(handler),
    )


