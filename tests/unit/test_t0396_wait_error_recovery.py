"""t0396 unit tests: Round 2 error-recovery, restore_failed, and Flow action exit paths."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

import pytest

from cbrowser.agent_executor.dialogs import DialogRecord
from cbrowser.agent_executor.refs import RefEntry
from cbrowser.agent_executor.session import ExecutorSession
from cbrowser.agent_executor.sites import flow as flow_mod
from cbrowser.agent_executor.sites.errors import SiteError
from cbrowser.agent_executor.sites.flow import FLOW_ADAPTER, _download_via_viewer, _wait_new_tile
from cbrowser.agent_executor.sites.registry import ActionDef, SiteAdapter
from cbrowser.agent_executor.sites.runtime import EnvCredentialProvider, SiteContext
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
        self.exit_attempted = False
        self.evals_after_exit_attempt = 0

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
        if not enabled:
            self.exit_attempted = True
            if self.exit_exc is not None:
                raise self.exit_exc
        self.in_wait = bool(enabled)
        self.wait_events.append((bool(enabled), phase))
        return True

    async def extract(self, target_id: str, expression: str) -> dict:
        del target_id
        if self.exit_attempted:
            self.evals_after_exit_attempt += 1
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
        if ref == "fmt":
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
    assert s4.evals_after_exit_attempt == 0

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


@pytest.mark.asyncio
async def test_download_via_viewer_format_clicked_timeout_exits_wait_and_raises_transient_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("cbrowser.agent_executor.sites.flow_wait._sleep", lambda _s: asyncio.sleep(0))
    monkeypatch.setattr("cbrowser.agent_executor.sites.flow_viewer_wait._sleep", lambda _s: asyncio.sleep(0))
    monkeypatch.setattr("cbrowser.agent_executor.sites.flow_viewer_wait._download_budget_sec", lambda *a: 0.5)

    ctl = _DirectCtl(b"")
    s = _WaitCapableSession()
    s.body = "Render still pending on server"
    s.nodes = [
        {"ref": "tile", "role": "group", "name": "Tile", "tag": "flow-video-tile", "attrs": {}},
        {"ref": "dl", "role": "button", "name": "Download media", "tag": "button", "attrs": {}},
        {"ref": "fmt", "role": "menuitem", "name": "1080p Upscaled", "tag": "div", "attrs": {}},
    ]

    def _det_monotonic() -> float:
        # Advance deterministically by poll count so scheduler jitter never skips download_ready wait.
        if ctl.calls <= 1:
            return 100.0
        if ctl.calls == 2:
            return 100.1
        if ctl.calls == 3:
            return 100.2
        return 101.5

    monkeypatch.setattr("cbrowser.agent_executor.sites.flow_viewer_wait.time.monotonic", _det_monotonic)
    with pytest.raises(SiteError) as exc:
        await _download_via_viewer(
            _ctx(s, ctl=ctl),
            0,
            tmp_path / "never_landed.mp4",
            format_hint="1080p",
            require_format=True,
            kind="video",
            charge_status="charged",
        )
    assert exc.value.code == "transient_error"
    assert exc.value.details["charge_status"] == "charged"
    assert exc.value.details["format_clicked"] is True
    assert exc.value.details["picked_name"] == "1080p Upscaled"
    assert "Render still pending" in exc.value.details["body_tail"]
    assert s.in_wait is False
    assert (True, "download_ready") in s.wait_events
    assert s.wait_events[-1] == (False, "download_ready")
    assert s.evals_after_exit_attempt >= 1


class _FlowActionWaitSession:
    def __init__(self, *, mode: str = "image", credit_line: str = "Generating will use 48 credits") -> None:
        self.profile_id = "prf_act"
        self.runtime_instance_id = "rt_act"
        self.active_target_id: str | None = "t1"
        self.url = "https://flow.google.com/project/proj-1"
        self.title = "Flow"
        self.in_wait = False
        self.wait_events: list[tuple[bool, str]] = []
        self.generate_clicks = 0
        self.inputs: list[str] = []
        self.tile_queue: list[list[dict[str, Any]]] = []
        self.viewer_video_src = ""
        self.nodes: list[dict[str, Any]] = []
        if mode == "image":
            self.settings_label = "\U0001f34c Nano Banana 3\ncrop_9_16\nx2"
            self.body = "What do you want to create?"
            self.nodes = [
                {"ref": "fam", "role": "button", "name": "Select model family", "tag": "button", "attrs": {}},
                {"ref": "prompt", "role": "textbox", "name": "What do you want to create?", "tag": "div", "attrs": {}},
                {"ref": "gen", "role": "button", "name": "Start generation", "tag": "FLOW-GENERATE-ICON-BUTTON", "attrs": {}},
                {"ref": "host0", "role": "none", "name": "", "tag": "FLOW-IMAGE-TILE", "attrs": {}},
            ]
        elif mode == "video":
            self.settings_label = "\U0001f34c Nano Banana 3\ncrop_16_9\nx1"
            self.body = f"What do you want to create? {credit_line}"
            self.nodes = [
                {"ref": "trig", "role": "button", "name": "Settings trigger", "tag": "button", "attrs": {}},
                {"ref": "r-image", "role": "radio", "name": "Image", "tag": "button", "attrs": {}},
                {"ref": "r-video", "role": "radio", "name": "Video", "tag": "button", "attrs": {}},
                {"ref": "r-frames", "role": "radio", "name": "Frames", "tag": "button", "attrs": {}},
                {"ref": "r-720", "role": "radio", "name": "720p", "tag": "button", "attrs": {}},
                {"ref": "fam", "role": "button", "name": "Select model family", "tag": "button", "attrs": {}},
                {"ref": "slot-start", "role": "button", "name": "Start", "tag": "button", "attrs": {}},
                {"ref": "prompt", "role": "textbox", "name": "What do you want to create?", "tag": "div", "attrs": {}},
                {"ref": "gen", "role": "button", "name": "Start generation", "tag": "FLOW-GENERATE-ICON-BUTTON", "attrs": {}},
                {"ref": "host0", "role": "none", "name": "", "tag": "FLOW-VIDEO-TILE", "attrs": {}},
            ]
        else:
            self.settings_label = "Video"
            self.body = ""
            self.nodes = [{"ref": "host0", "role": "none", "name": "", "tag": "FLOW-VIDEO-TILE", "attrs": {}}]

    async def set_render_wait(self, enabled: bool, *, phase: str = "") -> bool:
        self.in_wait = bool(enabled)
        self.wait_events.append((bool(enabled), phase))
        return True

    async def list_targets(self) -> list[dict[str, Any]]:
        return [{"target_id": "t1", "url": self.url}]

    async def new_page(self, url: str | None = None) -> dict[str, Any]:
        if url:
            self.url = url
        return {"target_id": "t1"}

    async def adopt(self, target_id: str) -> dict[str, Any]:
        return {"target_id": target_id}

    async def navigate(self, target_id: str, url: str) -> dict[str, Any]:
        del target_id
        self.url = url
        return {}

    async def wait_for(self, target_id: str, expression: str, timeout_ms: int) -> dict[str, Any]:
        del target_id, expression, timeout_ms
        return {"value": True}

    async def snapshot(self, target_id: str) -> dict[str, Any]:
        del target_id
        return {"target_id": "t1", "nodes": [dict(n) for n in self.nodes]}

    async def click(self, target_id: str, ref: str) -> dict[str, Any]:
        del target_id
        assert not self.in_wait
        node = next((n for n in self.nodes if n["ref"] == ref), None)
        name = str(node["name"]) if node else ""
        if ref == "gen":
            self.generate_clicks += 1
        elif name == "Download media":
            self.nodes.extend([
                {"ref": "fmt-orig", "role": "menuitem", "name": "Original size", "tag": "div", "attrs": {}},
                {"ref": "fmt-1080", "role": "menuitem", "name": "1080p Upscaled", "tag": "div", "attrs": {}},
            ])
        elif node and node["role"] == "menuitem":
            self.nodes = [n for n in self.nodes if n["role"] != "menuitem"]
            if "Nano Banana" in name:
                self.settings_label = f"{name}\ncrop_9_16\nx2"
                self.body = f"{name}\ncrop_9_16\nx2 What do you want to create?"
            elif "Veo" in name:
                self.body = f"{self.body} {name}"
        elif name == "Select model family":
            self.nodes = [n for n in self.nodes if n["role"] != "menuitem"]
            if self.settings_label.strip().startswith("Video"):
                self.nodes.append({"ref": "mi-veo", "role": "menuitem", "name": "Veo 3.1 - Lite", "tag": "div", "attrs": {}})
            else:
                self.nodes.append({"ref": "mi-nano", "role": "menuitem", "name": "\U0001f34c Nano Banana 3", "tag": "div", "attrs": {}})
        elif name == "Video" and node and node["role"] == "radio":
            self.settings_label = "Video \u00b7 720p \u00b7 8s\ncrop_9_16\nx2"
        elif name == "Start":
            self.nodes.append({"ref": "up", "role": "button", "name": "Upload media", "tag": "button", "attrs": {}})
        elif node and str(node["tag"]).upper() in ("FLOW-IMAGE-TILE", "FLOW-VIDEO-TILE"):
            self.nodes.append({"ref": "dl", "role": "button", "name": "Download media", "tag": "button", "attrs": {}})
        return {}

    async def input_text(self, target_id: str, ref: str, text: str) -> dict[str, Any]:
        del target_id, ref
        assert not self.in_wait
        self.inputs.append(text)
        return {}

    async def press_key(self, target_id: str, key: str, ref: str | None = None) -> dict[str, Any]:
        del target_id, ref
        if key == "Escape":
            self.nodes = [n for n in self.nodes if n["role"] != "menuitem"]
        return {}

    async def set_input_files_by_selector(self, target_id: str, selector: str, files: list[str]) -> dict[str, Any]:
        del target_id, selector, files
        assert not self.in_wait
        return {}

    async def extract(self, target_id: str, expression: str) -> dict[str, Any]:
        del target_id
        if expression.startswith("location.href ="):
            self.url = json.loads(expression.split("=", 1)[1].strip())
            return {"value": self.url}
        if expression == "location.href":
            return {"value": self.url}
        if expression == "document.title":
            return {"value": self.title}
        if "newProject" in expression:
            return {"value": {"newProject": True}}
        if "const v = document.querySelector('video')" in expression:
            return {"value": self.viewer_video_src}
        if "'Settings trigger'" in expression:
            return {"value": self.settings_label}
        if "flow-image-tile, flow-video-tile" in expression:
            if len(self.tile_queue) > 1:
                return {"value": self.tile_queue.pop(0)}
            return {"value": list(self.tile_queue[-1]) if self.tile_queue else []}
        if "innerText.slice(0, 500)" in expression or expression == "(document.body ? document.body.innerText : '')":
            return {"value": self.body}
        return {"value": None}


class _FlowActionCtl:
    def __init__(self, artifacts_queue: list[dict[str, Any]], pull_bytes: bytes) -> None:
        self.artifacts_queue = artifacts_queue
        self.pull_bytes = pull_bytes

    async def get_profile(self, selector: str) -> dict[str, Any]:
        del selector
        return {"profile_id": "prf_act", "proxy_id": "prx_1"}

    async def push_artifact(self, selector: str, path: Any, remote_name: str | None = None) -> dict[str, Any]:
        del selector
        name = remote_name or Path(str(path)).name
        return {"sandbox_path": f"/exchange/uploads/{name}"}

    async def list_artifacts(self, selector: str) -> dict[str, Any]:
        del selector
        if len(self.artifacts_queue) > 1:
            return self.artifacts_queue.pop(0)
        return self.artifacts_queue[-1]

    async def pull_artifact(self, selector: str, name: str, out_path: Any) -> dict[str, Any]:
        del selector, name
        dest = Path(out_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(self.pull_bytes)
        return {"bytes": len(self.pull_bytes)}


@pytest.mark.asyncio
async def test_flow_actions_with_set_render_wait_max_cost_and_single_submit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("cbrowser.agent_executor.sites.flow_wait._sleep", lambda _s: asyncio.sleep(0))
    monkeypatch.setattr("cbrowser.agent_executor.sites.flow_viewer_wait._sleep", lambda _s: asyncio.sleep(0))

    def _action_ctx(session: _FlowActionWaitSession, name: str, ctl: _FlowActionCtl, *, confirm: bool = False) -> SiteContext:
        act = FLOW_ADAPTER.action(name)
        assert act is not None and act.handler is not None
        return SiteContext(
            session=session,
            adapter=FLOW_ADAPTER,
            action=act,
            profile_selector="Demo",
            profile_id="prf_act",
            runtime_instance_id="rt_act",
            base_url="https://flow.google.com",
            credential_provider=EnvCredentialProvider(),
            control_client=ctl,
            poll_interval=0.001,
            confirm=confirm,
        )

    # 1. image action engages generation + download_ready wait, submits once, and cleans up.
    s_img = _FlowActionWaitSession(mode="image")
    img_row = {"kind": "image", "id": "", "text": "cube", "src": "https://flow.google.com/asb/IMGTOK1=s512-rw", "poster": ""}
    s_img.tile_queue = [[], [img_row], [img_row]]
    ctl_img = _FlowActionCtl([{"items": []}, {"items": []}, {"items": []}, {"items": []}, {"items": [{"name": "cube.jpg", "direction": "download"}]}], b"\xff\xd8\xff\xe0" + b"\x00" * 32)
    res_img = await FLOW_ADAPTER.action("image").handler(  # type: ignore[misc]
        _action_ctx(s_img, "image", ctl_img),
        {"prompt": "red cube", "model": "Nano Banana 3", "aspect": "9:16", "project": "proj-1", "out": str(tmp_path / "img.jpg")},
    )
    assert res_img["charge_status"] == "charged"
    assert s_img.generate_clicks == 1
    assert (True, "generation") in s_img.wait_events and s_img.wait_events[-1] == (False, "download_ready")
    assert s_img.in_wait is False

    # 2. video --max-cost refusal rejects before submit or wait; compliant budget submits once cleanly.
    s_vid_refuse = _FlowActionWaitSession(mode="video", credit_line="Generating will use 48 credits")
    with pytest.raises(SiteError) as exc_budget:
        await FLOW_ADAPTER.action("video").handler(  # type: ignore[misc]
            _action_ctx(s_vid_refuse, "video", _FlowActionCtl([{"items": []}], b"")),
            {
                "prompt": "push in", "model": "Veo 3.1", "aspect": "9:16", "duration": 4,
                "resolution": "720p", "max_cost": 1, "start_frame": "s.png", "project": "proj-1", "out": str(tmp_path / "v0.mp4"),
            },
        )
    assert exc_budget.value.code == "transient_error" and exc_budget.value.details["charge_status"] == "not_charged"
    assert s_vid_refuse.generate_clicks == 0 and s_vid_refuse.wait_events == []

    def _fake_dl(url: str, dest: Path, **_kw: Any) -> int:
        del url
        dest.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)
        return 72

    monkeypatch.setattr(flow_mod, "_download_file", _fake_dl)
    monkeypatch.setattr(
        flow_mod, "_probe_video",
        lambda _p: {"has_audio": True, "width": 720, "height": 1280, "short_side": 720, "duration": 8.0},
    )
    s_vid = _FlowActionWaitSession(mode="video", credit_line="Generating will use 48 credits")
    s_vid.viewer_video_src = "https://flow-content.google/video/u1?Expires=1&Signature=x"
    vid_row = {"kind": "video", "id": "", "text": "play_circle", "src": "https://flow.google.com/asb/VIDTOK9", "poster": ""}
    s_vid.tile_queue = [[], [vid_row], [vid_row]]
    res_vid = await FLOW_ADAPTER.action("video").handler(  # type: ignore[misc]
        _action_ctx(s_vid, "video", _FlowActionCtl([{"items": []}], b"")),
        {
            "prompt": "push in", "model": "Veo 3.1", "aspect": "9:16", "duration": 4,
            "resolution": "720p", "max_cost": 50, "start_frame": "s.png", "project": "proj-1", "out": str(tmp_path / "v1.mp4"),
        },
    )
    assert res_vid["charge_status"] == "charged" and res_vid["cost_estimate"] == 48
    assert s_vid.generate_clicks == 1
    assert (True, "generation") in s_vid.wait_events and s_vid.wait_events[-1] == (False, "generation")
    assert s_vid.in_wait is False

    # 3. upscale enters download_ready wait and clears cleanly.
    s_up = _FlowActionWaitSession(mode="upscale")
    s_up.tile_queue = [[vid_row]]
    monkeypatch.setattr(
        flow_mod, "_probe_video",
        lambda _p: {"has_audio": True, "width": 1080, "height": 1920, "short_side": 1080, "duration": 8.0},
    )
    ctl_up = _FlowActionCtl(
        [{"items": []}, {"items": []}, {"items": []}, {"items": []}, {"items": [{"name": "up_1080p.mp4", "direction": "download"}]}],
        b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64,
    )
    res_up = await FLOW_ADAPTER.action("upscale").handler(  # type: ignore[misc]
        _action_ctx(s_up, "upscale", ctl_up, confirm=True),
        {"asset_id": "VIDTOK9", "project": "proj-1", "out": str(tmp_path / "u1.mp4")},
    )
    assert res_up["charge_status"] == "charged"
    assert (True, "download_ready") in s_up.wait_events and s_up.wait_events[-1] == (False, "download_ready")
    assert s_up.in_wait is False
