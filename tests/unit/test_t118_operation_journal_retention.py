"""t118 AC-005: internal stop journal retention, replay and pruning."""

from __future__ import annotations

import json
import os
from pathlib import Path

import httpx
import pytest
from cbrowser.supervisor.core import ActiveSession, SupervisorCore
from cbrowser.supervisor.event_forwarder import EventForwarder
from cbrowser.supervisor.operation_journal import is_internal_operation_id, OperationJournal
from cbrowser.supervisor.path_validator import PathValidator
from cbrowser.supervisor.port_allocator import PortAllocator


def _request(profile_id: str, instance_id: str) -> dict:
    return {
        "profile_id": profile_id,
        "runtime_instance_id": instance_id,
    }


def _result(request: dict) -> dict:
    return dict(request, status="stopped")


def _set_mtime(path: Path, order: int) -> None:
    stamp = 1_700_000_000_000_000_000 + order * 1_000_000_000
    os.utime(path, ns=(stamp, stamp))


def test_internal_journal_is_bounded_per_profile_and_keeps_newest(tmp_path):
    journal = OperationJournal(
        tmp_path,
        internal_per_profile_limit=100,
        internal_global_limit=100,
    )
    operation_ids = []
    for index in range(6):
        operation_id = f"reconcile_stop:profile:i{index}"
        request = _request("profile", f"i{index}")
        journal.complete(
            operation_id, request, _result(request), internal=True
        )
        operation_ids.append((operation_id, request))
        _set_mtime(journal._path(operation_id), index)
    user_request = _request("profile", "manual")
    journal.complete("user-stop", user_request, _result(user_request), internal=False)
    _set_mtime(journal._path("user-stop"), 100)

    journal.internal_per_profile_limit = 2
    removed = journal.prune_internal()

    assert removed == 4
    assert journal.lookup(*operation_ids[-1]) is not None
    assert journal.lookup(*operation_ids[-2]) is not None
    assert all(journal.lookup(*entry) is None for entry in operation_ids[:-2])
    assert journal.lookup("user-stop", user_request) == _result(user_request)
    assert len(list(tmp_path.glob("*.json"))) == 3


def test_internal_journal_global_bound_keeps_user_entries(tmp_path):
    journal = OperationJournal(
        tmp_path,
        internal_per_profile_limit=10,
        internal_global_limit=100,
    )
    operation_ids = []
    for index in range(5):
        profile_id = f"p{index}"
        operation_id = f"reconcile_stop:{profile_id}:i{index}"
        request = _request(profile_id, f"i{index}")
        journal.complete(
            operation_id, request, _result(request), internal=True
        )
        operation_ids.append((operation_id, request))
        _set_mtime(journal._path(operation_id), index)
    user_request = _request("p0", "manual")
    journal.complete("user-stop", user_request, _result(user_request), internal=False)

    journal.internal_global_limit = 2
    removed = journal.prune_internal()

    assert removed == 3
    assert journal.lookup(*operation_ids[-1]) is not None
    assert journal.lookup(*operation_ids[-2]) is not None
    assert all(journal.lookup(*entry) is None for entry in operation_ids[:-2])
    assert journal.lookup("user-stop", user_request) == _result(user_request)


def test_legacy_entries_join_the_bounded_internal_set(tmp_path):
    legacy_path = tmp_path / "legacy.json"
    legacy_path.write_text(
        json.dumps(
            {
                "request": _request("legacy-profile", "old"),
                "result": {"status": "stopped"},
            }
        ),
        encoding="utf-8",
    )
    _set_mtime(legacy_path, 0)
    journal = OperationJournal(
        tmp_path,
        internal_per_profile_limit=10,
        internal_global_limit=10,
    )
    request = _request("legacy-profile", "new")
    journal.complete(
        "reconcile_stop:legacy-profile:new",
        request,
        _result(request),
        internal=True,
    )
    _set_mtime(journal._path("reconcile_stop:legacy-profile:new"), 1)

    journal.internal_per_profile_limit = 1
    journal.internal_global_limit = 1
    assert journal.prune_internal() == 1
    assert not legacy_path.exists()
    assert journal.lookup("reconcile_stop:legacy-profile:new", request) is not None


def test_pending_internal_entry_survives_restart_and_resumes(tmp_path):
    request = _request("profile", "instance")
    operation_id = "reconcile_stop:profile:instance"
    OperationJournal(
        tmp_path, internal_per_profile_limit=2, internal_global_limit=10
    ).begin(operation_id, request, internal=True)

    restarted = OperationJournal(
        tmp_path, internal_per_profile_limit=2, internal_global_limit=10
    )
    # Pending, not completed: the replay is the resume signal, not a
    # conflicting request.
    assert restarted.begin(operation_id, request, internal=True) is None
    assert restarted.lookup(operation_id, request) is None


@pytest.mark.asyncio
async def test_pruned_internal_stop_id_cannot_touch_new_instance(tmp_path):
    async with httpx.AsyncClient(
        base_url="http://127.0.0.1:1", trust_env=False
    ) as api:
        core = SupervisorCore(
            type("D", (), {"validator": PathValidator(tmp_path)})(),
            PortAllocator(),
            EventForwarder(str(api.base_url), tmp_path / "spool", client=api),
            api,
            stop_journal_per_profile_limit=1,
            stop_journal_global_limit=10,
        )
        current = ActiveSession(
            "profile", "new_runtime", 1, 30000, "browser", "stream"
        )
        core._sessions["profile"] = current

        assert is_internal_operation_id("prestart_cleanup:profile:old_runtime")
        old_id = "reconcile_stop:profile:old_runtime"
        old_request = _request("profile", "old_runtime")
        core.operations.complete(
            old_id, old_request, _result(old_request), internal=True
        )
        newer_request = _request("profile", "new_runtime")
        core.operations.complete(
            "reconcile_stop:profile:new_runtime",
            newer_request,
            _result(newer_request),
            internal=True,
        )
        assert core.operations.lookup(old_id, old_request) is None

        result = await core.stop_profile(
            "profile",
            expected_instance="old_runtime",
            operation_id=old_id,
        )

        assert result == dict(old_request, status="superseded_noop")
        assert core.get_session("profile") is current
        await core.api.aclose()


@pytest.mark.asyncio
async def test_stop_cycles_keep_journal_bounded(tmp_path):
    """Repeated idle-sleep/reconcile stops do not grow the journal with the
    instance generation; internal entries stay within the profile bound."""

    class _Docker:
        def __init__(self, root):
            self.validator = PathValidator(root)
            self.teardown_calls = 0

        async def teardown_profile(self, profile_id):
            self.teardown_calls += 1

        def scan_active_containers(self):
            return []

    docker = _Docker(tmp_path / "data")
    async with httpx.AsyncClient(
        base_url="http://127.0.0.1:1", trust_env=False
    ) as api:
        core = SupervisorCore(
            docker,
            PortAllocator(),
            EventForwarder(str(api.base_url), tmp_path / "spool", client=api),
            api,
            stop_journal_per_profile_limit=2,
            stop_journal_global_limit=10,
        )
        for index in range(6):
            core._sessions["profile"] = ActiveSession(
                "profile",
                f"i{index}",
                1,
                30000,
                "browser",
                "stream",
            )
            result = await core.stop_profile("profile")
            assert result["status"] == "stopped"
        operations_dir = docker.validator.data_root / "control" / "operations"
        records = [
            json.loads(path.read_text(encoding="utf-8"))
            for path in operations_dir.glob("*.json")
        ]
        assert len(records) == 2
        assert all(record["internal"] is True for record in records)
        assert docker.teardown_calls == 6
        await core.api.aclose()


def test_prestart_cleanup_is_internal_and_pruned(tmp_path):
    from cbrowser.supervisor.operation_journal import is_internal_operation_id

    assert is_internal_operation_id("prestart_cleanup:p1:inst_0") is True
    journal = OperationJournal(tmp_path, internal_per_profile_limit=1, internal_global_limit=5)
    for index in range(3):
        op_id = f"prestart_cleanup:p1:inst_{index}"
        journal.complete(
            op_id,
            {"profile_id": "p1", "expected_instance": f"inst_{index}"},
            {"status": "stopped"},
        )
    files = list(tmp_path.glob("*.json"))
    assert len(files) == 1
    assert json.loads(files[0].read_text(encoding="utf-8"))["operation_id"] == "prestart_cleanup:p1:inst_2"


def test_prune_internal_skips_non_dict_json(tmp_path):
    (tmp_path / "bad_list.json").write_text("[]", encoding="utf-8")
    journal = OperationJournal(tmp_path, internal_per_profile_limit=1, internal_global_limit=5)
    journal.complete(
        "reconcile_stop:p1:inst_0",
        {"profile_id": "p1"},
        {"status": "stopped"},
    )
    assert (tmp_path / "bad_list.json").exists()
