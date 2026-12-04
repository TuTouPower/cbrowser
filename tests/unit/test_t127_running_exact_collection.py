"""t127: Verify SingleCoreControlHub /api/v1/profiles/collection supports status=running_exact."""

from __future__ import annotations

from pathlib import Path
import pytest

from cbrowser.next_core.control_server import SingleCoreControlHub
from cbrowser.next_core.sandbox_zygote import ZygoteSandboxCoordinator
from cbrowser.next_core.state_store import AuthoritativeStateStore
from cbrowser.next_core.storage_cow import CowSnapshotStore, SealedAssetVault


@pytest.mark.asyncio
async def test_profiles_collection_running_exact_excludes_starting_and_keeps_running(
    tmp_path: Path,
) -> None:
    store = AuthoritativeStateStore(tmp_path / "state")
    snaps = CowSnapshotStore(tmp_path / "storage")
    vault = SealedAssetVault(tmp_path / "vault")
    coord = ZygoteSandboxCoordinator(store, snaps, vault, container_mode=False)
    phrase = "t127_hub_secret_phrase"
    hub = SingleCoreControlHub(
        store=store,
        snapshots=snaps,
        vault=vault,
        coordinator=coord,
        admin_password=phrase,
    )
    _, login_res = hub.login(phrase)
    tok = login_res["session_token"]

    p_run1 = store.create_profile(name="US-ads")
    p_run2 = store.create_profile(name="188")
    p_starting = store.create_profile(name="Booting-Env")
    p_stopping = store.create_profile(name="Stopping-Env")
    p_stopped = store.create_profile(name="Idle-Env")
    p_error = store.create_profile(name="Broken-Env")

    store.transition_runtime(p_run1.profile_id, desired_state="running", observed_state="running")
    store.transition_runtime(p_run2.profile_id, desired_state="running", observed_state="running")
    store.transition_runtime(p_starting.profile_id, desired_state="running", observed_state="starting")
    store.transition_runtime(p_stopping.profile_id, desired_state="stopped", observed_state="stopping")
    store.transition_runtime(p_stopped.profile_id, desired_state="stopped", observed_state="stopped")
    store.transition_runtime(p_error.profile_id, desired_state="running", observed_state="error")

    code_exact, exact_page = await hub.handle_request(
        "GET",
        "/api/v1/profiles/collection",
        session_token=tok,
        query={"status": "running_exact", "page": "1", "page_size": "100"},
    )
    assert code_exact == 200
    assert exact_page["total"] == 2
    assert [item["name"] for item in exact_page["items"]] == ["US-ads", "188"]

    code_bucket, bucket_page = await hub.handle_request(
        "GET",
        "/api/v1/profiles/collection",
        session_token=tok,
        query={"status": "running", "page": "1", "page_size": "100"},
    )
    assert code_bucket == 200
    assert bucket_page["total"] == 3
    assert [item["name"] for item in bucket_page["items"]] == [
        "US-ads",
        "188",
        "Booting-Env",
    ]
