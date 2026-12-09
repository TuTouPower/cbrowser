"""t0354: failure-injection and rollback/count hardening for the Chrome importer."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from cbrowser.next_core import ImportJobRequest
from cbrowser.next_core.chrome_import import REASON_DISK_FULL
from cbrowser.next_core.chrome_import_bundle import REASON_INVALID_BUNDLE
from cbrowser.next_core.chrome_import_cdp import CoordinatorCdpInjector
from tests.unit.test_t0177_chrome_import import (
    FakeInjector,
    _make_env,
    _new_request,
    _records,
    _write_bundle,
)
from tests.unit.t0177_helpers import StubCdpCoordinator


def _cookie_responder(*, store: bool, accept: bool, wrong_host: bool = False, stored_name=None, stored_path=None):
    reads: list[str] = []

    async def _respond(message, bridge):
        method = message.get("method")
        request_id = message.get("id")
        params = message.get("params") or {}
        if method == "Storage.setCookies":
            if accept:
                for cookie in params.get("cookies") or []:
                    stored = dict(cookie)
                    if stored_name is not None:
                        stored["name"] = stored_name
                    if stored_path is not None:
                        stored["path"] = stored_path
                    bridge.cookies.append(stored)
            result = {}
        elif method == "Storage.getCookies":
            reads.append("getCookies")
            cookies = [dict(c) for c in bridge.cookies] if store else []
            if wrong_host:
                for cookie in cookies:
                    cookie["domain"] = ".other.test"
            result = {"cookies": cookies}
        else:
            result = {}
        await bridge.incoming.put(
            {"event": "cdp_message", "data": json.dumps({"id": request_id, "result": result})}
        )

    _respond.reads = reads  # type: ignore[attr-defined]
    return _respond


def test_silent_cookie_rejection_is_not_counted_imported() -> None:
    async def _run() -> None:
        responder = _cookie_responder(store=False, accept=False)
        injector = CoordinatorCdpInjector(StubCdpCoordinator(responder))
        outcome = await injector.apply(
            "p1", "cookies", iter([{"host_key": ".a.test", "name": "sid", "value": "v"}])
        )
        assert outcome.imported == 0
        assert outcome.failed == 1
        assert outcome.reasons == {"inject_failed": 1}
        assert responder.reads == ["getCookies"]  # type: ignore[attr-defined]

    asyncio.run(_run())


def test_cookie_readback_keeps_a_silently_accepted_cookie_counted() -> None:
    async def _run() -> None:
        responder = _cookie_responder(store=True, accept=True)
        injector = CoordinatorCdpInjector(StubCdpCoordinator(responder))
        outcome = await injector.apply(
            "p1", "cookies", iter([{"host_key": ".a.test", "name": "sid", "value": "v"}])
        )
        assert outcome.imported == 1
        assert outcome.failed == 0
        assert responder.reads == ["getCookies"]  # type: ignore[attr-defined]

        wrong = _cookie_responder(store=True, accept=True, wrong_host=True)
        wrong_injector = CoordinatorCdpInjector(StubCdpCoordinator(wrong))
        rejected = await wrong_injector.apply(
            "p1", "cookies", iter([{"host_key": ".a.test", "name": "sid", "value": "v"}])
        )
        assert rejected.imported == 0 and rejected.failed == 1

        wrong_name = _cookie_responder(store=True, accept=True, stored_name="sid")
        wrong_name_injector = CoordinatorCdpInjector(StubCdpCoordinator(wrong_name))
        renamed = await wrong_name_injector.apply(
            "p1", "cookies", iter([{"host_key": ".a.test", "name": "other", "value": "v"}])
        )
        # The stored cookie is for name "sid"; a row asking for "other" must not match.
        assert renamed.imported == 0 and renamed.failed == 1

        wrong_path = _cookie_responder(store=True, accept=True, stored_path="/")
        wrong_path_injector = CoordinatorCdpInjector(StubCdpCoordinator(wrong_path))
        moved = await wrong_path_injector.apply(
            "p1", "cookies", iter([{"host_key": ".a.test", "name": "sid", "value": "v", "path": "/x"}])
        )
        assert moved.imported == 0 and moved.failed == 1

        batch = _cookie_responder(store=True, accept=True)
        batch_injector = CoordinatorCdpInjector(StubCdpCoordinator(batch))
        bulk = await batch_injector.apply(
            "p1",
            "cookies",
            iter(
                [
                    {"host_key": ".a.test", "name": "a", "value": "1"},
                    {"host_key": ".a.test", "name": "b", "value": "2"},
                    {"host_key": ".a.test", "name": "c", "value": "3"},
                ]
            ),
        )
        assert bulk.imported == 3 and bulk.failed == 0
        assert len(batch.reads) == 1  # one jar read per batch, not per cookie

    asyncio.run(_run())


def test_malformed_ndjson_is_rejected_without_residue(tmp_path: Path) -> None:
    async def _run() -> None:
        store, _snapshots, _vault, _font, _coord, _inj, engine = _make_env(tmp_path)
        try:
            bundle = tmp_path / "broken.ndjson"
            bundle.write_text(
                json.dumps(
                    {
                        "format": "cbrowser.chrome-import",
                        "version": 1,
                        "source": {
                            "browser": "chrome",
                            "profile_identifier": "Default",
                            "platform": "macos",
                            "chrome_version": "158.0.8127.108",
                        },
                    }
                )
                + "\n{not-json}\n",
                encoding="utf-8",
            )
            job = await engine.create_job(await _new_request(), bundle)
            assert job.status == "failed"
            assert job.error == REASON_INVALID_BUNDLE
            assert store.profiles == {}
            assert store.import_bindings == {}
            assert engine._fences == {}
            assert list(engine.workspace_root.iterdir()) == []
        finally:
            store.close()

    asyncio.run(_run())


def test_swap_failure_maps_to_disk_full_and_keeps_target(tmp_path: Path, monkeypatch) -> None:
    async def _run() -> None:
        store, snapshots, _vault, font_rec, _coord, _inj, engine = _make_env(tmp_path)
        try:
            profile = store.create_profile(
                name="Swap", fingerprint_platform="macos", font_set_id=font_rec.asset_id
            )
            profile_dir = snapshots.profile_dir(profile.profile_id)
            (profile_dir / "Default").mkdir(parents=True)
            sentinel = profile_dir / "Default" / "sentinel.txt"
            sentinel.write_text("before", encoding="utf-8")

            from cbrowser.next_core import chrome_import as chrome_import_module

            real_replace = chrome_import_module.os.replace
            def _flaky_replace(src, dst):
                if str(dst) == str(profile_dir) and "stage" in str(src):
                    raise OSError("disk full")
                return real_replace(src, dst)

            monkeypatch.setattr(chrome_import_module.os, "replace", _flaky_replace)
            job = await engine.create_job(
                ImportJobRequest.from_body({"target": "existing", "profile_id": profile.profile_id}),
                _write_bundle(tmp_path, _records()),
            )
            assert job.status == "failed"
            assert job.error == REASON_DISK_FULL
            assert sentinel.read_text(encoding="utf-8") == "before"
            assert not engine.is_fenced(profile.profile_id)
            assert list(engine.workspace_root.iterdir()) == []
        finally:
            store.close()

    asyncio.run(_run())


def test_noop_rollback_changes_the_failure_state_the_regression_asserts(
    tmp_path: Path, monkeypatch
) -> None:
    """Mutation guard: if rollback is suppressed, the old failure assertions fail."""

    async def _run() -> None:
        store, snapshots, _vault, font_rec, _coord, injector, engine = _make_env(tmp_path)
        try:
            profile = store.create_profile(
                name="Mutant", fingerprint_platform="macos", font_set_id=font_rec.asset_id
            )
            profile_dir = snapshots.profile_dir(profile.profile_id)
            (profile_dir / "Default").mkdir(parents=True)
            sentinel = profile_dir / "Default" / "sentinel.txt"
            sentinel.write_text("before", encoding="utf-8")
            injector.fail_with = RuntimeError("injected cdp failure")

            async def _noop(*_args, **_kwargs):
                return None

            monkeypatch.setattr(engine, "_rollback_existing", _noop)
            job = await engine.create_job(
                ImportJobRequest.from_body({"target": "existing", "profile_id": profile.profile_id}),
                _write_bundle(tmp_path, _records()),
            )
            assert job.status == "failed"
            # With rollback suppressed the imported stage stays in place: the
            # failed import's bookmark is visible, proving the rollback
            # regression assertions are discriminating.
            imported = profile_dir / "Default" / "Bookmarks"
            assert imported.is_file()
            assert "example.test" in imported.read_text(encoding="utf-8")
        finally:
            store.close()

    asyncio.run(_run())
