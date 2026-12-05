"""Unit tests for single-core CdpTunnelFilter, profile selector resolution, and 4403 mapping.

Replaces the retired t031 ``test_agent_executor_control.py`` (whose ``/control/claim``,
``/control/handoff``, and ``/control/dialogs`` HTTP endpoints were retired with the
multi-container runtime).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from cbrowser.agent_executor.session import ExecutorSession, SessionError
from cbrowser.next_core.cdp_automation import CdpTunnelFilter, resolve_profile_selector
from cbrowser.next_core.state_store import AuthoritativeStateStore


def _msg(method: str, msg_id: int = 1, **kw: object) -> dict[str, object]:
    params = kw.pop("params", {})
    out: dict[str, object] = {"id": msg_id, "method": method, "params": params}
    out.update(kw)
    return out


def test_browser_close_always_rejected_and_preserves_session_id() -> None:
    flt = CdpTunnelFilter()
    decision, resp = flt.filter_outgoing(_msg("Browser.close", msg_id=4, sessionId="sess-9"))
    assert decision == "reject"
    assert resp is not None
    assert resp["id"] == 4
    assert resp["sessionId"] == "sess-9"
    err = resp["error"]
    assert isinstance(err, dict)
    assert err["code"] == -32000
    assert str(err["message"]).startswith("cbrowser tunnel:")
    assert "Browser.close" in str(err["message"])


def test_idless_destructive_command_is_dropped_without_forward() -> None:
    flt = CdpTunnelFilter()
    decision, resp = flt.filter_outgoing({"method": "Browser.close"})
    assert decision == "reject"
    assert resp is None


def test_download_behavior_overrides_rejected() -> None:
    flt = CdpTunnelFilter()
    for method in ("Browser.setDownloadBehavior", "Page.setDownloadBehavior"):
        decision, resp = flt.filter_outgoing(_msg(method))
        assert decision == "reject", method
        assert resp is not None


def test_all_emulation_set_and_network_overrides_rejected() -> None:
    flt = CdpTunnelFilter()
    for method in (
        "Emulation.setUserAgentOverride",
        "Emulation.setDeviceMetricsOverride",
        "Emulation.setGeolocationOverride",
        "Emulation.setTimezoneOverride",
        "Emulation.setLocaleOverride",
        "Emulation.setTouchEmulationEnabled",
        "Emulation.setFocusEmulationEnabled",
        "Emulation.setEmulatedMedia",
        "Emulation.setAutomationOverride",
        "Network.emulateNetworkConditions",
        "Network.setUserAgentOverride",
    ):
        decision, resp = flt.filter_outgoing(_msg(method))
        assert decision == "reject", method
        assert resp is not None
        assert "cbrowser tunnel:" in str(resp["error"]["message"])  # type: ignore[index]


def test_safe_cdp_methods_forward_untouched() -> None:
    flt = CdpTunnelFilter()
    for method in (
        "Target.getTargets",
        "Target.createTarget",
        "Page.navigate",
        "Page.captureScreenshot",
        "DOM.getDocument",
        "Accessibility.getFullAXTree",
        "Input.dispatchMouseEvent",
        "Input.dispatchKeyEvent",
        "Input.insertText",
        "Runtime.evaluate",
        "Page.handleJavaScriptDialog",
    ):
        decision, resp = flt.filter_outgoing(_msg(method))
        assert decision == "forward", method
        assert resp is None


def test_last_tab_protected_on_close_target_and_page_close() -> None:
    flt = CdpTunnelFilter()
    flt.filter_outgoing(_msg("Target.getTargets", msg_id=2))
    flt.observe_incoming(
        {
            "id": 2,
            "result": {
                "targetInfos": [
                    {"targetId": "t-1", "type": "page"},
                    {"targetId": "t-2", "type": "page"},
                ]
            },
        }
    )
    assert flt.filter_outgoing(_msg("Target.closeTarget", msg_id=3, params={"targetId": "t-1"}))[0] == "forward"

    flt.observe_incoming({"method": "Target.targetDestroyed", "params": {"targetId": "t-2"}})
    decision, resp = flt.filter_outgoing(_msg("Target.closeTarget", msg_id=4, params={"targetId": "t-1"}))
    assert decision == "reject"
    assert resp is not None
    assert "last_tab_protected" in str(resp["error"]["message"])  # type: ignore[index]

    # Error response on getTargets must not wipe known_pages
    flt.filter_outgoing(_msg("Target.getTargets", msg_id=5))
    flt.observe_incoming({"id": 5, "error": {"code": -32000, "message": "boom"}})
    assert flt.filter_outgoing(_msg("Target.closeTarget", msg_id=6, params={"targetId": "t-1"}))[0] == "reject"

    # Page.close via attached session is also blocked for the last tab
    flt.filter_outgoing(_msg("Target.attachToTarget", msg_id=7, params={"targetId": "t-1"}))
    flt.observe_incoming({"id": 7, "result": {"sessionId": "s-1"}})
    assert flt.filter_outgoing(_msg("Page.close", msg_id=8, sessionId="s-1"))[0] == "reject"
    assert flt.filter_outgoing(_msg("Page.close", msg_id=9, sessionId="s-other"))[0] == "forward"


def test_auto_attached_targets_and_script_cleanup_on_disconnect() -> None:
    flt = CdpTunnelFilter()
    flt.observe_incoming(
        {
            "method": "Target.attachedToTarget",
            "params": {
                "sessionId": "auto-s1",
                "targetInfo": {"targetId": "t-auto", "type": "page"},
            },
        }
    )
    assert flt.filter_outgoing(_msg("Page.close", msg_id=2, sessionId="auto-s1"))[0] == "reject"
    flt.observe_incoming({"method": "Target.detachedFromTarget", "params": {"sessionId": "auto-s1"}})
    assert flt.filter_outgoing(_msg("Page.close", msg_id=3, sessionId="auto-s1"))[0] == "forward"

    flt.filter_outgoing(
        _msg("Page.addScriptToEvaluateOnNewDocument", msg_id=10, sessionId="s-9", params={"source": "1"})
    )
    flt.observe_incoming({"id": 10, "result": {"identifier": "scr-42"}})
    cleanup = flt.disconnect_cleanup_commands()
    assert len(cleanup) == 1
    assert cleanup[0]["method"] == "Page.removeScriptToEvaluateOnNewDocument"
    assert cleanup[0]["params"] == {"identifier": "scr-42"}
    assert cleanup[0]["sessionId"] == "s-9"
    assert flt.disconnect_cleanup_commands() == []


def test_resolve_profile_selector_by_id_number_name_and_ambiguity(tmp_path: Path) -> None:
    store = AuthoritativeStateStore(tmp_path / "state")
    try:
        p1 = store.create_profile(name="US-Shop-01")
        p2 = store.create_profile(name="Dup-Name")
        p3 = store.create_profile(name="Dup-Name")

        assert resolve_profile_selector(store, p1.profile_id).profile_id == p1.profile_id
        assert resolve_profile_selector(store, f"#{p1.display_number}").profile_id == p1.profile_id
        assert resolve_profile_selector(store, str(p2.display_number)).profile_id == p2.profile_id
        assert resolve_profile_selector(store, "US-Shop-01").profile_id == p1.profile_id

        with pytest.raises(ValueError, match="ambiguous_profile_name"):
            resolve_profile_selector(store, "Dup-Name")
        assert p2.profile_id != p3.profile_id

        with pytest.raises(KeyError):
            resolve_profile_selector(store, "nonexistent")
        with pytest.raises(KeyError):
            resolve_profile_selector(store, "   ")
    finally:
        store.close()


@pytest.mark.asyncio
async def test_executor_session_start_maps_4403_to_control_revoked() -> None:
    session = ExecutorSession(
        endpoint="ws://127.0.0.1:9/api/v1/automation/profiles/p1/cdp",
        token="cbat_test",
        profile_id="p1",
        runtime_instance_id="inst-1",
    )

    class _Closed:
        code = 4403

    class _Exc(Exception):
        rcvd = _Closed()

    class _FakeClient:
        async def connect(self) -> None:
            raise _Exc("closed")

    session._client = _FakeClient()  # type: ignore[assignment]
    with pytest.raises(SessionError) as exc:
        await session.start()
    assert exc.value.error_code == "control_revoked"
