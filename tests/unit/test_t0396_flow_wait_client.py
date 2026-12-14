"""t0396 unit tests: ASGI WS interception, ExecutorSession/SiteContext wait, and Flow wait lifecycle."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from cbrowser.agent_executor.session import ExecutorSession
from cbrowser.agent_executor.sites import flow as flow_mod
from cbrowser.agent_executor.sites.errors import SiteError
from cbrowser.agent_executor.sites.flow import _download_via_viewer, _wait_new_tile
from cbrowser.agent_executor.sites.registry import ActionDef, SiteAdapter
from cbrowser.agent_executor.sites.runtime import SiteContext
from cbrowser.agent_executor.transport import CdpDisconnectedError, CdpError
from cbrowser.next_core.asgi_ws_streams import _relay_bridge_cdp, _serve_stub_cdp
from cbrowser.next_core.cdp_automation import AutomationController, CdpTunnelFilter
from cbrowser.next_core.sandbox_types import CdpBackendBridge
from cbrowser.next_core.sandbox_zygote import ZygoteSandboxCoordinator
from cbrowser.next_core.state_store import AuthoritativeStateStore
from cbrowser.next_core.storage_cow import CowSnapshotStore, SealedAssetVault


class _FakeBridgeBackend:
    def __init__(self) -> None:
        self.bg_calls: list[tuple[str, bool, bool]] = []
        self.forwarded: list[dict[str, Any]] = []
        self.confirm = True
        self.incoming_q: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

    async def spawn(self, prof: Any, spec: Any, *, proxy_url: str | None = None) -> dict[str, Any]:
        del prof, proxy_url
        return {"id": spec.runtime_instance_id}

    async def stop(self, profile_id: str, handle: Any, *, max_wait_sec: float = 15.0) -> None:
        del profile_id, handle, max_wait_sec

    async def read_pending_write_bytes(self, profile_id: str, handle: Any) -> int:
        del profile_id, handle
        return 0

    async def set_background_rendering(
        self, profile_id: str, handle: Any, enabled: bool, *, wait_mode: bool = False
    ) -> bool:
        del handle
        self.bg_calls.append((profile_id, bool(enabled), bool(wait_mode)))
        return self.confirm

    def subscribe_frames(self, profile_id: str) -> asyncio.Queue[bytes]:
        del profile_id
        return asyncio.Queue()

    def unsubscribe_frames(self, profile_id: str, q: asyncio.Queue[bytes]) -> None:
        del profile_id, q

    def open_cdp_tunnel(self, profile_id: str, handle: Any) -> Any:
        del profile_id, handle
        outer = self

        class _Ctx:
            async def __aenter__(self) -> CdpBackendBridge:
                async def _send(raw: str) -> None:
                    outer.forwarded.append(json.loads(raw))

                return CdpBackendBridge(send_text=_send, incoming=outer.incoming_q)

            async def __aexit__(self, *args: Any) -> None:
                del args

        return _Ctx()


@pytest.mark.asyncio
async def test_asgi_ws_intercepts_render_wait_auto_restores_and_cleans_on_disconnect(
    tmp_path: Path,
) -> None:
    store = AuthoritativeStateStore(tmp_path / "state")
    prof = store.create_profile(name="ws_prof")
    pid = prof.profile_id
    backend = _FakeBridgeBackend()
    coord = ZygoteSandboxCoordinator(
        store,
        CowSnapshotStore(tmp_path / "storage"),
        SealedAssetVault(tmp_path / "vault"),
        backend=backend,
        container_mode=False,
    )
    await coord.start_profile(pid)
    ctl = AutomationController(coord, store=store, allowed_origins=frozenset())

    in_q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
    out_msgs: list[dict[str, Any]] = []

    async def _receive() -> dict[str, Any]:
        return await in_q.get()

    async def _send(msg: dict[str, Any]) -> None:
        out_msgs.append(msg)

    token, _tok_rec = ctl.issue_token()

    async def _run_relay() -> None:
        async with ctl.open_cdp_session(pid, authorization=f"Bearer {token}"):
            await _relay_bridge_cdp(
                _receive,
                _send,
                coordinator=coord,
                profile_id=pid,
                tunnel_filter=CdpTunnelFilter(),
            )

    relay_task = asyncio.create_task(_run_relay())
    await asyncio.sleep(0.02)
    assert out_msgs[0] == {"type": "websocket.accept"}

    # Invalid params -> -32602.
    await in_q.put({"type": "websocket.receive", "text": json.dumps({"id": 1, "method": "Cbrowser.setRenderWait", "params": {"enabled": "yes"}})})
    await asyncio.sleep(0.02)
    err1 = json.loads(out_msgs[-1]["text"])
    assert err1["error"]["code"] == -32602

    # Enter wait mode -> local reply, never forwarded to Chrome.
    await in_q.put({"type": "websocket.receive", "text": json.dumps({"id": 2, "method": "Cbrowser.setRenderWait", "params": {"enabled": True, "seq": 1, "phase": "generation"}})})
    await asyncio.sleep(0.02)
    res2 = json.loads(out_msgs[-1]["text"])["result"]
    assert res2["ok"] and res2["occluded"] is True and res2["waitMode"] is True
    assert backend.forwarded == []
    assert backend.bg_calls[-1] == (pid, True, True)

    # Wait-safe CDP passes through while occluded without restoring!
    await in_q.put({"type": "websocket.receive", "text": json.dumps({"id": 3, "method": "Runtime.evaluate", "params": {"expression": "1+1"}})})
    await asyncio.sleep(0.02)
    assert [m["method"] for m in backend.forwarded] == ["Runtime.evaluate"]
    assert coord._background_rendering[pid] is True

    # Non-wait-safe command when restore fails -> returns -32000 restore_failed and does NOT forward!
    backend.confirm = False
    await in_q.put({"type": "websocket.receive", "text": json.dumps({"id": 4, "method": "Input.dispatchMouseEvent", "params": {}})})
    await asyncio.sleep(0.02)
    err4 = json.loads(out_msgs[-1]["text"])
    assert err4["error"]["message"] == "restore_failed"
    assert [m["method"] for m in backend.forwarded] == ["Runtime.evaluate"]

    # Wait-safe re-enter succeeds then disconnect automatically clears tunnel & updates state.
    backend.confirm = True
    await in_q.put({"type": "websocket.receive", "text": json.dumps({"id": 5, "method": "Cbrowser.setRenderWait", "params": {"enabled": True, "seq": 2}})})
    await asyncio.sleep(0.02)
    await in_q.put({"type": "websocket.receive", "text": json.dumps({"id": 6, "method": "Page.captureScreenshot", "params": {}})})
    await asyncio.sleep(0.02)
    assert backend.bg_calls[-1] == (pid, False, False)
    assert [m["method"] for m in backend.forwarded] == ["Runtime.evaluate", "Page.captureScreenshot"]

    await in_q.put({"type": "websocket.receive", "text": json.dumps({"id": 7, "method": "Cbrowser.setRenderWait", "params": {"enabled": True, "seq": 3}})})
    await asyncio.sleep(0.02)
    assert coord._background_rendering[pid] is True
    await in_q.put({"type": "websocket.disconnect"})
    await relay_task
    assert coord._render_wait.tunnel_count(pid) == 0
    # After automation disconnect with zero viewers, waitMode is cleared.
    assert coord._render_wait.rendered_mode[pid][1] is False


@pytest.mark.asyncio
async def test_serve_stub_cdp_handles_render_wait() -> None:
    in_q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
    out_msgs: list[dict[str, Any]] = []
    await in_q.put({"type": "websocket.receive", "text": json.dumps({"id": 9, "method": "Cbrowser.setRenderWait", "params": {"enabled": True, "seq": 1}})})
    await in_q.put({"type": "websocket.disconnect"})
    await _serve_stub_cdp(in_q.get, lambda m: asyncio.sleep(0, result=out_msgs.append(m)), tunnel_filter=CdpTunnelFilter())
    reply = json.loads(out_msgs[1]["text"])
    assert reply["id"] == 9 and reply["result"]["stub"] is True and reply["result"]["applied"] is False


class _StubCdpClient:
    def __init__(self) -> None:
        self.sent: list[tuple[str, dict[str, Any], str | None]] = []
        self.raise_on_render_wait: Exception | None = None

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
            if self.raise_on_render_wait is not None:
                raise self.raise_on_render_wait
            return {"ok": True, "enabled": bool((params or {}).get("enabled")), "applied": True}
        if method == "Target.getTargets":
            return {"targetInfos": [{"targetId": "t1", "type": "page", "url": "https://x", "title": "x"}]}
        if method == "Target.attachToTarget":
            return {"sessionId": "s1"}
        if method == "Target.createTarget":
            return {"targetId": "t2"}
        if method == "Page.getFrameTree":
            return {"frameTree": {"frame": {"id": "f1", "loaderId": "l1", "url": "https://x"}, "childFrames": []}}
        if method == "DOM.getDocument":
            return {
                "root": {
                    "nodeId": 1,
                    "backendNodeId": 10,
                    "nodeName": "HTML",
                    "attributes": [],
                    "children": [{"nodeId": 2, "backendNodeId": 11, "nodeName": "BUTTON", "attributes": []}],
                }
            }
        if method == "Accessibility.getFullAXTree":
            return {"nodes": [{"role": {"value": "button"}, "name": {"value": "Go"}, "backendDOMNodeId": 11}]}
        if method == "DOM.resolveNode":
            return {"object": {"objectId": "obj1"}}
        if method == "DOM.getContentQuads":
            return {"quads": [[0, 0, 10, 0, 10, 10, 0, 10]]}
        if method == "DOM.pushNodesByBackendIdsToFrontend":
            return {"nodeIds": [12]}
        if method == "DOM.querySelectorAll":
            return {"nodeIds": [12]}
        if method == "Page.captureScreenshot":
            return {"data": "AQID"}
        if method == "Runtime.evaluate":
            return {"result": {"value": True}}
        return {}

    async def send_request(self, method: str, params: dict[str, Any] | None = None, session_id: str | None = None) -> tuple[Any, asyncio.Future[Any]]:
        self.sent.append((method, dict(params or {}), session_id))
        fut: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        fut.set_result({"result": {}})
        return ("k", fut)

    def response_error(self, resp: dict[str, Any]) -> Exception | None:
        del resp
        return None

    async def close(self) -> None:
        pass


@pytest.mark.asyncio
async def test_executor_session_exits_wait_before_every_interactive_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from cbrowser.agent_executor.refs import RefEntry

    sess = ExecutorSession("ws://127.0.0.1:1/cdp", "tok", "prf_1", "rt_1")
    client = _StubCdpClient()
    monkeypatch.setattr(sess, "_client", client)
    sess.ledger.baseline(["t1"])
    sess._target_sessions["t1"] = "s1"
    sess._snapshots["t1"] = {
        "e1": RefEntry(
            ref="e1",
            role="button",
            name="Go",
            frame_id="f1",
            loader_id="l1",
            backend_node_id=11,
            signature="button:Go",
            target_id="t1",
            runtime_instance_id="rt_1",
        )
    }

    async def _always_valid(target_id: str, ref: str) -> RefEntry:
        return sess._snapshots[target_id][ref]

    monkeypatch.setattr(sess, "_validated_entry", _always_valid)

    # Poll methods keep wait active without sending enabled=False.
    assert await sess.set_render_wait(True, phase="generation") is True
    snap = await sess.snapshot("t1")
    btn_ref = str(snap["nodes"][0]["ref"])
    await sess.extract("t1", "1+1")
    await sess.wait_for("t1", "true", 100)
    await sess.list_targets()
    assert sess._render_wait_active is True
    assert not any(m == "Cbrowser.setRenderWait" and not p["enabled"] for m, p, _ in client.sent)

    # Every interactive / screenshot / nav / upload / cleanup method exits wait FIRST!
    for coro_fn in (
        lambda: sess.click("t1", btn_ref),
        lambda: sess.input_text("t1", btn_ref, "hi"),
        lambda: sess.press_key("t1", "Enter", btn_ref),
        lambda: sess.screenshot("t1", str(tmp_path / "shot.png")),
        lambda: sess.navigate("t1", "https://example.com"),
        lambda: sess.new_page("https://example.com/2"),
        lambda: sess.set_input_files("t1", btn_ref, ["/exchange/uploads/a.png"]),
        lambda: sess.set_input_files_by_selector("t1", "input[type=file]", ["/exchange/uploads/a.png"]),
        lambda: sess.set_input_files_by_backend_id("t1", 11, ["/exchange/uploads/a.png"]),
        lambda: sess.set_intercept_file_chooser("t1", True),
        lambda: sess.cleanup(),
        lambda: sess.close(),
    ):
        client.sent.clear()
        await sess.set_render_wait(True, phase="generation")
        client.sent.clear()
        await coro_fn()
        assert sess._render_wait_active is False
        assert client.sent[0][0] == "Cbrowser.setRenderWait"
        assert client.sent[0][1]["enabled"] is False
        assert len(client.sent) >= 1

    # Fallback -32601 (standalone Chrome without hub) never raises; close ignores disconnect.
    client.raise_on_render_wait = CdpError("not found", -32601)
    assert await sess.set_render_wait(True) is False
    client.raise_on_render_wait = CdpDisconnectedError("gone")
    sess._render_wait_active = True
    assert await sess.set_render_wait(False) is False
    assert sess._render_wait_active is False


class _WaitFlowSession:
    def __init__(self) -> None:
        self.profile_id = "prf_fw"
        self.runtime_instance_id = "rt-1"
        self.active_target_id: str | None = "t1"
        self.wait_events: list[tuple[str, bool, str]] = []
        self.in_wait = False
        self.nodes: list[dict[str, Any]] = []
        self.tile_queue: list[list[dict[str, Any]]] = []
        self.post_restore_tiles: list[dict[str, Any]] | None = None
        self.body = ""
        self.clicked: list[tuple[str, bool]] = []
        self.snapshots_in_wait: list[bool] = []
        self.downloads_triggered = 0

    async def list_targets(self) -> list[dict]:
        return [{"target_id": "t1", "url": "https://flow.google.com/project/p1"}]

    async def set_render_wait(self, enabled: bool, *, phase: str = "") -> bool:
        self.in_wait = bool(enabled)
        self.wait_events.append(("set_render_wait", bool(enabled), phase))
        return True

    async def evaluate(self, target_id: str, expression: str) -> dict:
        del target_id
        if "FLOW-IMAGE-TILE" in expression or "flow-video-tile" in expression:
            if not self.in_wait and self.post_restore_tiles is not None:
                return {"value": list(self.post_restore_tiles)}
            batch = self.tile_queue.pop(0) if len(self.tile_queue) > 1 else (self.tile_queue[0] if self.tile_queue else [])
            return {"value": batch}
        return {"value": self.body}

    extract = evaluate

    async def snapshot(self, target_id: str) -> dict:
        del target_id
        self.snapshots_in_wait.append(self.in_wait)
        return {"target_id": "t1", "nodes": [dict(n) for n in self.nodes]}

    async def click(self, target_id: str, ref: str) -> dict:
        del target_id
        self.clicked.append((ref, self.in_wait))
        assert not self.in_wait, f"clicked {ref} while still in wait mode!"
        if ref == "fmt_1080p":
            self.nodes = [{"ref": "dl_btn", "role": "button", "name": "Download media", "tag": "button", "attrs": {}}]
        elif ref == "toast_dl":
            self.downloads_triggered += 1
        return {}


class _FakeCtl:
    def __init__(self, session: _WaitFlowSession, payload: bytes = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64) -> None:
        self.session = session
        self.payload = payload
        self.polls = 0
        self.ready_on_poll = 999
        self.pulled: list[str] = []

    async def list_artifacts(self, selector: str) -> dict[str, Any]:
        del selector
        self.polls += 1
        if self.session.downloads_triggered > 0 or self.polls >= self.ready_on_poll:
            return {"items": [{"id": "art_new", "name": "upscaled_1080p.mp4", "direction": "download"}]}
        return {"items": []}

    async def pull_artifact(self, selector: str, name: str, dest: Path) -> dict[str, Any]:
        del selector
        self.pulled.append(name)
        dest.write_bytes(self.payload)
        return {"bytes": len(self.payload)}


def _make_flow_ctx(session: Any, *, ctl: Any = None, action: str = "image") -> SiteContext:
    return SiteContext(
        session=session,
        adapter=SiteAdapter(
            name="google-flow",
            network_policy="overseas_proxy",
            actions=(ActionDef(name=action),),
        ),
        action=ActionDef(name=action),
        profile_selector="prf_fw",
        profile_id="prf_fw",
        target_id="t1",
        poll_interval=0.001,
        control_client=ctl,
    )


@pytest.mark.asyncio
async def test_site_context_and_flow_generation_wait_lifecycle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("cbrowser.agent_executor.sites.flow_wait._sleep", lambda _s: asyncio.sleep(0))
    # 1. Enters wait, enforces candidate_seen >= 2 across temp->final ID change, exits on match.
    s = _WaitFlowSession()
    t_temp = {"kind": "image", "id": "TMP1", "src": "https://flow.google.com/TMP1", "poster": "", "hasReuse": True, "isUpload": False}
    t_final = {"kind": "image", "id": "REAL1", "src": "https://flow.google.com/REAL1", "poster": "", "hasReuse": True, "isUpload": False}
    s.tile_queue = [[], [t_temp], [t_final], [t_final]]
    ctx = _make_flow_ctx(s)
    tile = await _wait_new_tile(ctx, 0, timeout=5.0, kind="image")
    assert tile["id"] == "REAL1"
    assert s.in_wait is False
    assert s.wait_events == [
        ("set_render_wait", True, "generation"),
        ("set_render_wait", False, "generation"),
    ]

    # 2. Post-restore rescue if rAF-gated tile appears only after restore; then real timeout restores + no retry.
    s2 = _WaitFlowSession()
    s2.tile_queue = [[]]
    s2.post_restore_tiles = [t_final]
    ctx2 = _make_flow_ctx(s2)
    rescued = await _wait_new_tile(ctx2, 0, timeout=0.02, kind="image")
    assert rescued["id"] == "REAL1" and s2.in_wait is False

    s3 = _WaitFlowSession()
    s3.tile_queue = [[]]
    ctx3 = _make_flow_ctx(s3)
    with pytest.raises(SiteError) as exc_to:
        await _wait_new_tile(ctx3, 0, timeout=0.02, kind="image")
    assert exc_to.value.code == "submitted_outcome_unknown"
    assert exc_to.value.details["charge_status"] == "unknown"
    assert s3.in_wait is False and s3.wait_events[-1] == ("set_render_wait", False, "generation")

    # 3. CancelledError always clears wait without masking (risk_rejected covered in test_t0396_wait_error_recovery.py).
    async def _cancel_eval(tid: str, expr: str) -> dict:
        del tid, expr
        raise asyncio.CancelledError()

    s4 = _WaitFlowSession()
    monkeypatch.setattr(s4, "extract", _cancel_eval)
    with pytest.raises(asyncio.CancelledError):
        await _wait_new_tile(ctx=_make_flow_ctx(s4), baseline=0, timeout=5.0)
    assert s4.in_wait is False


@pytest.mark.asyncio
async def test_flow_download_via_viewer_wait_and_toast_restore(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = _WaitFlowSession()
    s.nodes = [
        {"ref": "tile_0", "role": "group", "name": "Tile", "tag": "flow-video-tile", "attrs": {}},
        {"ref": "dl_btn", "role": "button", "name": "Download media", "tag": "button", "attrs": {}},
        {"ref": "fmt_1080p", "role": "menuitem", "name": "1080p Upscaled", "tag": "div", "attrs": {}},
    ]
    ctl = _FakeCtl(s)
    ctx = _make_flow_ctx(s, ctl=ctl, action="upscale")
    monkeypatch.setattr("cbrowser.agent_executor.sites.flow_wait._sleep", lambda _s: asyncio.sleep(0))

    # Poll 1: clicks fmt_1080p (wait OFF); Poll 2: menu gone -> enters download_ready wait;
    # Poll 3: toast button appears while wait ON -> EXITS wait BEFORE clicking toast button!
    poll_count = 0
    orig_snap = s.snapshot

    async def _dynamic_snap(tid: str) -> dict:
        nonlocal poll_count
        poll_count += 1
        if poll_count >= 5:
            s.nodes = [
                {"ref": "dl_btn", "role": "button", "name": "Download media", "tag": "button", "attrs": {}},
                {"ref": "toast_dl", "role": "button", "name": "Download", "tag": "button", "attrs": {}},
            ]
        return await orig_snap(tid)

    monkeypatch.setattr(s, "snapshot", _dynamic_snap)
    out_file = tmp_path / "upscaled.mp4"
    res = await _download_via_viewer(
        ctx,
        0,
        out_file,
        format_hint="1080p",
        require_format=True,
        kind="video",
        charge_status="charged",
    )
    assert out_file.exists() and res["bytes"] > 0
    assert ctl.pulled == ["upscaled_1080p.mp4"]
    assert s.in_wait is False
    assert ("fmt_1080p", False) in s.clicked
    assert ("toast_dl", False) in s.clicked
    assert ("set_render_wait", True, "download_ready") in s.wait_events
    assert s.wait_events[-1] == ("set_render_wait", False, "download_ready")
    assert any(s.snapshots_in_wait[2:])  # At least one poll happened while wait=True!

    # Timeout/error mid download_ready wait MUST restore wait state before raising.
    s_err = _WaitFlowSession()
    s_err.nodes = [
        {"ref": "tile_0", "role": "group", "name": "Tile", "tag": "flow-video-tile", "attrs": {}},
        {"ref": "dl_btn", "role": "button", "name": "Download media", "tag": "button", "attrs": {}},
        {"ref": "fmt_1080p", "role": "menuitem", "name": "1080p Upscaled", "tag": "div", "attrs": {}},
    ]
    ctl_err = _FakeCtl(s_err)
    orig_list = ctl_err.list_artifacts

    async def _cancel_on_second_poll(selector: str) -> dict[str, Any]:
        res_l = await orig_list(selector)
        if ctl_err.polls >= 3 and s_err.in_wait:
            raise asyncio.CancelledError()
        return res_l

    monkeypatch.setattr(ctl_err, "list_artifacts", _cancel_on_second_poll)
    with pytest.raises(asyncio.CancelledError):
        await _download_via_viewer(
            _make_flow_ctx(s_err, ctl=ctl_err, action="upscale"),
            0,
            tmp_path / "never.mp4",
            format_hint="1080p",
            require_format=True,
            kind="video",
            charge_status="unknown",
        )
    assert s_err.in_wait is False
    assert s_err.wait_events[-1] == ("set_render_wait", False, "download_ready")
