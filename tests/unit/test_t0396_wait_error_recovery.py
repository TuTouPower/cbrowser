"""t0396 unit tests: Round 2 error-recovery, restore_failed, and Flow action exit paths."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from cbrowser.agent_executor.dialogs import DialogRecord
from cbrowser.agent_executor.refs import RefEntry
from cbrowser.agent_executor.session import ExecutorSession, SessionError
from cbrowser.agent_executor.sites import flow as flow_mod
from cbrowser.agent_executor.sites.errors import SiteError
from cbrowser.agent_executor.sites.flow import _download_via_viewer, _image, _wait_new_tile
from cbrowser.agent_executor.sites.registry import ActionDef, SiteAdapter
from cbrowser.agent_executor.sites.runtime import SiteContext
from cbrowser.agent_executor.transport import CdpError


class _RecoveryCdpClient:
    def __init__(self) -> None:
        self.sent: list[tuple[str, dict[str, Any], str | None]] = []
        self.render_wait_res: dict[str, Any] = {"ok": True, "enabled": True, "applied": True}
        self.fail_on_exit: Exception | None = None

    async def send(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        session_id: str | None = None,
        timeout: float = 30.0,
    ) -> dict[str, Any]:
        del timeout
        self.sent.append((method, dict(params or {}), session_id))
        if method == "Cbrowser.setRenderWait":
            if params and params.get("enabled") is False and self.fail_on_exit is not None:
                raise self.fail_on_exit
            return dict(self.render_wait_res)
        if method == "Page.getFrameTree":
            return {"frameTree": {"frame": {"id": "f1", "loaderId": "l1", "url": "https://x"}, "childFrames": [{"frame": {"id": "cf1", "loaderId": "cl1", "url": "https://x/sub"}, "childFrames": []}]}}
        if method == "Page.createIsolatedWorld":
            return {"executionContextId": 99}
        if method == "Runtime.evaluate":
            return {"result": {"value": "ok"}}
        return {}

    async def close(self) -> None:
        pass


@pytest.mark.asyncio
async def test_executor_session_applied_false_restore_failed_and_dialog_child_frames(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sess = ExecutorSession("ws://127.0.0.1:1/cdp", "tok", "prf_1", "rt_1")
    client = _RecoveryCdpClient()
    monkeypatch.setattr(sess, "_client", client)
    sess.ledger.baseline(["t1"])
    sess._target_sessions["t1"] = "s1"

    # applied=False (e.g. _serve_stub_cdp) must NOT set _render_wait_active=True (f0004).
    client.render_wait_res = {"ok": True, "enabled": True, "applied": False, "stub": True}
    assert await sess.set_render_wait(True) is False
    assert sess._render_wait_active is False

    # applied=True enters wait, and extract_in_child_frames + dialog_answer exit wait FIRST!
    client.render_wait_res = {"ok": True, "enabled": True, "applied": True}
    assert await sess.set_render_wait(True) is True
    assert sess._render_wait_active is True
    client.sent.clear()
    client.render_wait_res = {"ok": True, "enabled": False, "applied": True}
    res_child = await sess.extract_in_child_frames("t1", "1+1")
    assert res_child == ["ok"]
    assert client.sent[0][0] == "Cbrowser.setRenderWait" and client.sent[0][1]["enabled"] is False
    assert sess._render_wait_active is False

    client.render_wait_res = {"ok": True, "enabled": True, "applied": True}
    assert await sess.set_render_wait(True) is True
    sess.dialogs.record_opening(DialogRecord(target_id="t1", dialog_type="alert", message="ok?"))
    client.sent.clear()
    client.render_wait_res = {"ok": True, "enabled": False, "applied": True}
    await sess.dialog_answer("t1", answer="accept")
    assert client.sent[0][0] == "Cbrowser.setRenderWait" and client.sent[0][1]["enabled"] is False
    assert sess._render_wait_active is False

    # restore_failed (-32000) keeps _render_wait_active=True and blocks subsequent interaction!
    client.render_wait_res = {"ok": True, "enabled": True, "applied": True}
    assert await sess.set_render_wait(True) is True
    client.fail_on_exit = CdpError("restore_failed", -32000)
    sess._snapshots["t1"] = {
        "e0": RefEntry("e0", "button", "Go", "f1", "l1", 11, "button:Go", "t1", "rt_1")
    }
    client.sent.clear()
    with pytest.raises(CdpError, match="restore_failed"):
        await sess.click("t1", "e0")
    assert sess._render_wait_active is True
    assert [m for m, _, _ in client.sent] == ["Cbrowser.setRenderWait"]


class _WaitCapableSession:
    def __init__(self) -> None:
        self.profile_id = "prf_err"
        self.runtime_instance_id = "rt_1"
        self.active_target_id: str | None = "t1"
        self.in_wait = False
        self.wait_events: list[tuple[bool, str]] = []
        self.body = ""
        self.tiles: list[dict[str, Any]] = []
        self.exit_exc: BaseException | None = None
        self.nodes: list[dict[str, Any]] = []
        self.eval_calls_after_timeout: list[bool] = []
        self.generate_clicks = 0

    async def list_targets(self) -> list[dict]:
        return [{"target_id": "t1", "url": "https://flow.google.com/project/p1"}]

    async def new_page(self, url: str | None = None) -> dict:
        del url
        return {"target_id": "t1"}

    async def adopt(self, target_id: str) -> dict:
        return {"target_id": target_id}

    async def navigate(self, target_id: str, url: str) -> dict:
        del target_id, url
        return {}

    async def set_render_wait(self, enabled: bool, *, phase: str = "") -> bool:
        if not enabled and self.exit_exc is not None:
            raise self.exit_exc
        self.in_wait = bool(enabled)
        self.wait_events.append((bool(enabled), phase))
        return True

    async def extract(self, target_id: str, expression: str) -> dict:
        del target_id
        self.eval_calls_after_timeout.append(self.in_wait)
        if "FLOW-IMAGE-TILE" in expression or "flow-video-tile" in expression:
            return {"value": list(self.tiles)}
        return {"value": self.body}

    evaluate = extract

    async def snapshot(self, target_id: str) -> dict:
        del target_id
        return {"target_id": "t1", "nodes": list(self.nodes)}

    async def click(self, target_id: str, ref: str) -> dict:
        del target_id
        assert not self.in_wait
        if ref == "gen":
            self.generate_clicks += 1
        elif ref == "fmt":
            self.nodes = [{"ref": "dl", "role": "button", "name": "Download media", "tag": "button", "attrs": {}}]
        return {}


class _DirectCtl:
    def __init__(self, payload: bytes) -> None:
        self.payload = payload
        self.calls = 0
        self.land_after = 999

    async def list_artifacts(self, selector: str) -> dict[str, Any]:
        del selector
        self.calls += 1
        if self.calls >= self.land_after:
            return {"items": [{"id": "a1", "name": "direct.png", "direction": "download"}]}
        return {"items": []}

    async def pull_artifact(self, selector: str, name: str, dest: Path) -> dict[str, Any]:
        del selector, name
        dest.write_bytes(self.payload)
        return {"bytes": len(self.payload)}


def _ctx(session: _WaitCapableSession, *, ctl: Any = None, action: str = "image") -> SiteContext:
    return SiteContext(
        session=session,
        adapter=SiteAdapter(name="google-flow", network_policy="overseas_proxy", actions=(ActionDef(name=action),)),
        action=ActionDef(name=action),
        profile_selector="prf_err",
        profile_id="prf_err",
        target_id="t1",
        poll_interval=0.001,
        control_client=ctl,
    )


@pytest.mark.asyncio
async def test_wait_error_paths_risk_safety_cancel_restore_failed_and_direct_download(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("cbrowser.agent_executor.sites.flow_wait._sleep", lambda _s: asyncio.sleep(0))

    # 1. risk_rejected and safety_rejected both clear wait and preserve charge_status.
    s1 = _WaitCapableSession()
    s1.body = "Please verify captcha unusual traffic"
    with pytest.raises(SiteError) as exc1:
        await _wait_new_tile(_ctx(s1), 0, timeout=1.0, kind="image")
    assert exc1.value.code == "risk_rejected" and exc1.value.details["charge_status"] == "unknown"
    assert s1.in_wait is False

    s2 = _WaitCapableSession()
    s2.body = "Blocked content due to safety policy"
    with pytest.raises(SiteError) as exc2:
        await _wait_new_tile(_ctx(s2), 0, timeout=1.0, kind="image")
    assert exc2.value.code == "safety_rejected" and exc2.value.details["charge_status"] == "not_charged"
    assert s2.in_wait is False

    # 2. Timeout + CancelledError during exit-wait cleanup NEVER swallows CancelledError (f0003).
    s3 = _WaitCapableSession()
    s3.exit_exc = asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):
        await _wait_new_tile(_ctx(s3), 0, timeout=0.002, kind="image")

    # 3. Timeout + restore_failed skips occluded recheck and reports restore_failed=True without retry.
    s4 = _WaitCapableSession()
    s4.exit_exc = CdpError("restore_failed", -32000)
    with pytest.raises(SiteError) as exc4:
        await _wait_new_tile(_ctx(s4), 0, timeout=0.002, kind="image")
    assert exc4.value.code == "submitted_outcome_unknown"
    assert exc4.value.details.get("restore_failed") is True

    # 4. SiteContext.render_wait propagates cancellation cleanly and resets wait on SiteError.
    s5 = _WaitCapableSession()
    ctx5 = _ctx(s5)
    async with ctx5.render_wait("generation"):
        assert s5.in_wait is True
    assert s5.in_wait is False
    with pytest.raises(SiteError):
        async with ctx5.render_wait("generation"):
            raise SiteError("boom", "err")
    assert s5.in_wait is False

    # 5. _download_via_viewer direct download (no toast) and unsupported_capability both exit wait!
    s6 = _WaitCapableSession()
    s6.nodes = [
        {"ref": "tile", "role": "group", "name": "Tile", "tag": "flow-image-tile", "attrs": {}},
        {"ref": "dl", "role": "button", "name": "Download media", "tag": "button", "attrs": {}},
        {"ref": "fmt", "role": "menuitem", "name": "Original size", "tag": "div", "attrs": {}},
    ]
    ctl6 = _DirectCtl(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
    ctl6.land_after = 4
    dl_ok = await _download_via_viewer(_ctx(s6, ctl=ctl6), 0, tmp_path / "direct.png", format_hint="Original size", kind="image")
    assert Path(dl_ok["path"]).exists() and s6.in_wait is False
    assert (True, "download_ready") in s6.wait_events and s6.wait_events[-1] == (False, "download_ready")

    # unsupported_capability clears wait and preserves charge_status="not_charged".
    s7 = _WaitCapableSession()
    s7.nodes = [
        {"ref": "tile", "role": "group", "name": "Tile", "tag": "flow-image-tile", "attrs": {}},
        {"ref": "dl", "role": "button", "name": "Download media", "tag": "button", "attrs": {}},
        {"ref": "other", "role": "menuitem", "name": "720p Original", "tag": "div", "attrs": {}},
    ]
    monkeypatch.setattr("cbrowser.agent_executor.sites.flow_viewer_wait._download_budget_sec", lambda *a: 0.002)
    with pytest.raises(SiteError) as exc7:
        await _download_via_viewer(_ctx(s7, ctl=_DirectCtl(b"")), 0, tmp_path / "miss.mp4", format_hint="1080p", require_format=True, kind="video")
    assert exc7.value.code == "unsupported_capability" and exc7.value.details["charge_status"] == "not_charged"
    assert s7.in_wait is False
    assert _image is not None
