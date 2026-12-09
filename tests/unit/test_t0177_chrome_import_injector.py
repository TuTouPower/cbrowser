"""t0177 Round-1 review regressions: real injector lock, CDP envelope, result checks."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from cbrowser.next_core import ImportJobRequest
from cbrowser.next_core.chrome_import import ImportAbort
from cbrowser.next_core.chrome_import_cdp import CoordinatorCdpInjector, _cookie_param
from cbrowser.next_core.chrome_import_offline import _cookie_row

from tests.unit.t0177_helpers import (
    FakeBridge,
    FakeInjector,
    StubBackend,
    StubCdpCoordinator,
    bundle,
    default_responder,
    make_env,
)


def test_real_injector_existing_import_completes_without_lock_deadlock(tmp_path: Path) -> None:
    async def _run() -> None:
        backend = StubBackend()
        store, _snapshots, _vault, font_rec, coordinator, engine = make_env(tmp_path, backend=backend)
        try:
            profile = store.create_profile(
                name="RealInjector", fingerprint_platform="macos", font_set_id=font_rec.asset_id
            )
            path = bundle(
                tmp_path,
                [
                    {"type": "cookies", "data": {"host_key": ".a.test", "name": "sid", "value": "v", "path": "/"}},
                    {"type": "local_storage", "data": {"origin": "https://a.test", "key": "k", "value": "v"}},
                    {"type": "indexed_db", "data": {"origin": "https://a.test", "name": "db", "store": "s", "records": [{"id": 1, "tag": "x"}]}},
                ],
            )
            job = await asyncio.wait_for(
                engine.create_job(
                    ImportJobRequest.from_body({"target": "existing", "profile_id": profile.profile_id}),
                    path,
                ),
                timeout=6,
            )
            assert job.status == "complete", job.to_dict()
            assert backend.stopped.count(profile.profile_id) >= 1
            assert profile.profile_id not in coordinator.active_sandboxes
        finally:
            store.close()

    asyncio.run(_run())


def test_external_start_and_stop_are_rejected_while_import_fenced(tmp_path: Path) -> None:
    async def _run() -> None:
        store, _snap, _vault, font_rec, coordinator, engine = make_env(tmp_path)
        try:
            profile = store.create_profile(
                name="FencedStart", fingerprint_platform="macos", font_set_id=font_rec.asset_id
            )
            block = asyncio.Event()
            started = asyncio.Event()
            engine.injector = FakeInjector(block=block, done=started)
            task = asyncio.create_task(
                engine.create_job(
                    ImportJobRequest.from_body({"target": "existing", "profile_id": profile.profile_id}),
                    bundle(
                        tmp_path,
                        [{"type": "local_storage", "data": {"origin": "https://a.test", "key": "k", "value": "v"}}],
                    ),
                )
            )
            await asyncio.wait_for(started.wait(), timeout=2)
            with pytest.raises(RuntimeError, match="profile_import_locked"):
                await coordinator.start_profile(profile.profile_id)
            with pytest.raises(RuntimeError, match="profile_import_locked"):
                await coordinator.stop_profile(profile.profile_id)
            block.set()
            job = await asyncio.wait_for(task, timeout=5)
            assert job.status == "complete"
        finally:
            store.close()

    asyncio.run(_run())


def test_cdp_send_unwraps_genuine_envelope_and_maps_closed() -> None:
    async def _run() -> None:
        injector = CoordinatorCdpInjector(StubCdpCoordinator(), command_timeout=1.0)
        bridge = FakeBridge(default_responder)
        result = await injector._send(bridge, "Storage.setCookies", {"cookies": []})
        assert result == {}
        assert bridge.sent[0]["method"] == "Storage.setCookies"

        async def _close_responder(message, bridge):
            await bridge.incoming.put({"event": "cdp_closed"})

        with pytest.raises(ImportAbort):
            await injector._send(FakeBridge(_close_responder), "Network.setCookie", {})
    asyncio.run(_run())


def test_cdp_result_failures_are_counted_not_reported_complete() -> None:
    async def _run() -> None:
        async def _cookie_fail(message, bridge):
            await bridge.incoming.put(
                {"event": "cdp_message", "data": json.dumps({"id": message["id"], "result": {"success": False}})}
            )

        outcome = await CoordinatorCdpInjector(StubCdpCoordinator(_cookie_fail)).apply(
            "p1", "cookies", iter([{"host_key": "a.test", "name": "n", "value": "v"}])
        )
        assert outcome.imported == 0 and outcome.failed == 1
        assert outcome.reasons["inject_failed"] == 1

        async def _evaluate_exception(message, bridge):
            method = message.get("method")
            if method == "Target.createTarget":
                result = {"targetId": "t"}
            elif method == "Target.attachToTarget":
                result = {"sessionId": "s"}
            elif method == "Runtime.evaluate":
                result = {"exceptionDetails": {"text": "boom"}}
            else:
                result = {}
            await bridge.incoming.put(
                {"event": "cdp_message", "data": json.dumps({"id": message["id"], "result": result})}
            )

        idb = await CoordinatorCdpInjector(StubCdpCoordinator(_evaluate_exception)).apply(
            "p1",
            "indexed_db",
            iter([{"origin": "https://a.test", "name": "db", "store": "s", "records": [{"id": 1}]}]),
        )
        assert idb.failed == 1 and idb.reasons["inject_failed"] == 1

        no_key = await CoordinatorCdpInjector(StubCdpCoordinator()).apply(
            "p1",
            "indexed_db",
            iter([{"origin": "https://a.test", "name": "db", "store": "s", "records": [{"tag": "x"}]}]),
        )
        assert no_key.failed == 1 and no_key.reasons["unsupported_type"] == 1
    asyncio.run(_run())


class _StrictBridgeState:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.cookies: list[dict] = []


def _strict_responder(state: _StrictBridgeState):
    async def _respond(message, bridge):
        state.sent.append(message)
        method = message.get("method")
        params = message.get("params") or {}
        session_id = message.get("sessionId")
        request_id = message.get("id")
        if method == "Browser.close":
            await bridge.incoming.put({"event": "cdp_closed"})
            return
        # Page-scoped commands are rejected unless a flattened page session is used.
        if method in {"Network.setCookie", "DOMStorage.setDOMStorageItem", "DOMStorage.setDOMStorageItems"}:
            await bridge.incoming.put(
                {
                    "event": "cdp_message",
                    "data": json.dumps(
                        {
                            "id": request_id,
                            "error": {"code": -32601, "message": f"'{method}' wasn't found"},
                        }
                    ),
                }
            )
            return
        if method == "Runtime.evaluate" and not session_id:
            await bridge.incoming.put(
                {
                    "event": "cdp_message",
                    "data": json.dumps(
                        {
                            "id": request_id,
                            "error": {"code": -32601, "message": "'Runtime.evaluate' wasn't found"},
                        }
                    ),
                }
            )
            return
        result: dict = {}
        if method == "Target.createTarget":
            result = {"targetId": "strict-target"}
        elif method == "Target.attachToTarget":
            result = {"sessionId": "strict-session"}
        elif method == "Page.navigate":
            bridge.last_origin = str(params.get("url") or "").rstrip("/")
            result = {"frameId": "strict-frame"}
        elif method == "Storage.setCookies":
            # Real Chrome returns {} when a cookie is silently rejected; the
            # injector must read the store back before counting it.
            state.cookies.extend(params.get("cookies") or [])
            result = {}
        elif method == "Storage.getCookies":
            result = {"cookies": [dict(cookie) for cookie in state.cookies]}
        elif method == "Runtime.evaluate":
            expression = str(params.get("expression") or "")
            if "document.readyState" in expression:
                result = {
                    "result": {"type": "string", "value": f"{bridge.last_origin}|complete"}
                }
            else:
                result = {"result": {"type": "boolean", "value": True}}
        await bridge.incoming.put(
            {"event": "cdp_message", "data": json.dumps({"id": request_id, "result": result})}
        )

    return _respond


def test_cdp_page_session_routing_uses_storage_set_cookies() -> None:
    async def _run() -> None:
        state = _StrictBridgeState()
        injector = CoordinatorCdpInjector(
            StubCdpCoordinator(_strict_responder(state)), command_timeout=2.0
        )

        cookies = await injector.apply(
            "p1", "cookies", iter([{"host_key": ".a.test", "name": "sid", "value": "v"}])
        )
        assert cookies.imported == 1 and cookies.failed == 0, cookies.reasons

        local = await injector.apply(
            "p1", "local_storage", iter([{"origin": "https://a.test", "key": "k", "value": "v"}])
        )
        assert local.imported == 1 and local.failed == 0, local.reasons

        idb = await injector.apply(
            "p1",
            "indexed_db",
            iter([{"origin": "https://a.test", "name": "db", "store": "s", "records": [{"id": 1}]}]),
        )
        assert idb.imported == 1 and idb.failed == 0, idb.reasons

        methods = [m.get("method") for m in state.sent]
        assert "Storage.setCookies" in methods
        assert "Network.setCookie" not in methods
        assert "DOMStorage.setDOMStorageItem" not in methods
        assert any(
            m.get("method") == "Runtime.evaluate" and m.get("sessionId") == "strict-session"
            for m in state.sent
        )
        # A page session must be obtained before page-scoped work.
        attach_index = methods.index("Target.attachToTarget")
        first_eval = next(i for i, m in enumerate(state.sent) if m.get("method") == "Runtime.evaluate")
        assert attach_index < first_eval
    asyncio.run(_run())


def test_cookies_only_existing_import_completes_with_strict_bridge(tmp_path: Path) -> None:
    async def _run() -> None:
        state = _StrictBridgeState()
        backend = StubBackend(_strict_responder(state))
        store, _snapshots, _vault, font_rec, coordinator, engine = make_env(tmp_path, backend=backend)
        try:
            profile = store.create_profile(
                name="CookiesOnly", fingerprint_platform="macos", font_set_id=font_rec.asset_id
            )
            path = bundle(
                tmp_path,
                [{"type": "cookies", "data": {"host_key": ".a.test", "name": "sid", "value": "v"}}],
            )
            job = await asyncio.wait_for(
                engine.create_job(
                    ImportJobRequest.from_body({"target": "existing", "profile_id": profile.profile_id}),
                    path,
                ),
                timeout=6,
            )
            assert job.status == "complete", job.to_dict()
            assert job.report.types["cookies"].imported == 1
            assert job.report.types["cookies"].failed == 0
            assert profile.profile_id not in coordinator.active_sandboxes
        finally:
            store.close()

    asyncio.run(_run())


def test_cookie_param_preserves_host_only_scope() -> None:
    # A leading-dot-less host_key is host-only: pass a URL, never a domain, so
    # the cookie is not widened to subdomains (f0023).
    host_only = _cookie_param(
        _cookie_row({"host_key": "a.test", "name": "n", "value": "v", "path": "/x", "secure": True})
    )
    assert "domain" not in host_only
    assert host_only["url"] == "https://a.test/x"
    assert host_only["sourceScheme"] == "Secure"

    domain_cookie = _cookie_param(
        _cookie_row({"host_key": ".a.test", "name": "n", "value": "v", "path": "/"})
    )
    assert domain_cookie["domain"] == ".a.test"
    assert "url" not in domain_cookie
