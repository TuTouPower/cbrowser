"""t0396 integration tests: full ASGI hub + CDP WS + ExecutorSession + Flow wait lifecycle."""

from __future__ import annotations

import asyncio
import json
import os
import socket
import threading
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn

from cbrowser.agent_executor.session import ExecutorSession
from cbrowser.agent_executor.sites import flow as flow_mod
from cbrowser.agent_executor.sites.registry import ActionDef, SiteAdapter
from cbrowser.agent_executor.sites.runtime import SiteContext
from cbrowser.next_core.asgi_app import create_asgi_app
from cbrowser.next_core.sandbox_types import CdpBackendBridge


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _IntegrationSandboxBackend:
    """In-memory sandbox backend answering CDP methods and recording wait_mode toggles."""

    def __init__(self, data_root: Path) -> None:
        self.data_root = data_root
        self.bg_calls: list[tuple[str, bool, bool]] = []
        self.occluded: dict[str, bool] = {}
        self.wait_mode: dict[str, bool] = {}
        self.clicks_when_occluded = 0
        self.shots_when_occluded = 0
        self.step = 0
        self.menu_open = False
        self.toast_ready = False
        self._last_bid = 0

    async def spawn(self, prof: Any, spec: Any, *, proxy_url: str | None = None) -> dict[str, Any]:
        del prof, proxy_url
        dl_dir = self.data_root / "artifacts" / spec.profile_id / "exchange" / "downloads"
        dl_dir.mkdir(parents=True, exist_ok=True)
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
        self.occluded[profile_id] = bool(enabled)
        self.wait_mode[profile_id] = bool(wait_mode) if enabled else False
        self.bg_calls.append((profile_id, bool(enabled), bool(wait_mode)))
        return True

    def subscribe_frames(self, profile_id: str) -> asyncio.Queue[bytes]:
        del profile_id
        return asyncio.Queue()

    def unsubscribe_frames(self, profile_id: str, q: asyncio.Queue[bytes]) -> None:
        del profile_id, q

    def open_cdp_tunnel(self, profile_id: str, handle: Any) -> Any:
        del handle
        outer = self
        incoming: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

        class _Ctx:
            async def __aenter__(self) -> CdpBackendBridge:
                async def _send_text(raw: str) -> None:
                    req = json.loads(raw)
                    method = req.get("method")
                    params = req.get("params") or {}
                    result: dict[str, Any] = {}
                    if method == "Target.getTargets":
                        result = {
                            "targetInfos": [
                                {"targetId": "t-1", "type": "page", "url": "https://flow.google.com/project/p1", "title": "Flow"}
                            ]
                        }
                    elif method == "Target.attachToTarget":
                        result = {"sessionId": "s-1"}
                    elif method == "Page.getFrameTree":
                        result = {
                            "frameTree": {
                                "frame": {"id": "f-1", "loaderId": "l-1", "url": "https://flow.google.com/project/p1"},
                                "childFrames": [],
                            }
                        }
                    elif method == "DOM.getDocument":
                        children: list[dict[str, Any]] = [
                            {"nodeId": 2, "backendNodeId": 19, "nodeName": "FLOW-VIDEO-TILE", "attributes": []},
                            {"nodeId": 3, "backendNodeId": 20, "nodeName": "BUTTON", "attributes": []},
                        ]
                        if outer.menu_open:
                            children.append({"nodeId": 4, "backendNodeId": 21, "nodeName": "DIV", "attributes": []})
                        if outer.toast_ready:
                            children.append({"nodeId": 5, "backendNodeId": 22, "nodeName": "BUTTON", "attributes": []})
                        result = {
                            "root": {
                                "nodeId": 1,
                                "backendNodeId": 10,
                                "nodeName": "HTML",
                                "attributes": [],
                                "children": children,
                            }
                        }
                    elif method == "Accessibility.getFullAXTree":
                        nodes = [
                            {"role": {"value": "group"}, "name": {"value": "Video"}, "backendDOMNodeId": 19},
                            {"role": {"value": "button"}, "name": {"value": "Download media"}, "backendDOMNodeId": 20},
                        ]
                        if outer.menu_open:
                            nodes.append({"role": {"value": "menuitem"}, "name": {"value": "1080p Upscaled"}, "backendDOMNodeId": 21})
                        if outer.toast_ready:
                            nodes.append({"role": {"value": "button"}, "name": {"value": "Download"}, "backendDOMNodeId": 22})
                        result = {"nodes": nodes}
                    elif method == "Runtime.evaluate":
                        expr = str(params.get("expression") or "")
                        if "FLOW-IMAGE-TILE" in expr or "flow-video-tile" in expr:
                            outer.step += 1
                            if outer.step == 1:
                                result = {"result": {"value": []}}
                            else:
                                result = {
                                    "result": {
                                        "value": [
                                            {
                                                "kind": "image",
                                                "id": "G_INTEGRATION_1",
                                                "src": "https://flow.google.com/img1",
                                                "poster": "",
                                                "hasReuse": True,
                                                "isUpload": False,
                                            }
                                        ]
                                    }
                                }
                        else:
                            result = {"result": {"value": ""}}
                    elif method == "DOM.resolveNode":
                        bid = int(params.get("backendNodeId") or 0)
                        outer._last_bid = bid
                        tag = "DIV" if bid == 21 else ("FLOW-VIDEO-TILE" if bid == 19 else "BUTTON")
                        result = {"object": {"objectId": f"obj-{bid}:{tag}"}}
                    elif method == "Runtime.callFunctionOn":
                        result = {"result": {"value": True}}
                    elif method == "DOM.describeNode":
                        oid = str(params.get("objectId") or "")
                        tag = oid.split(":", 1)[1] if ":" in oid else "BUTTON"
                        result = {"node": {"nodeName": tag, "attributes": []}}
                    elif method == "DOM.getContentQuads":
                        result = {"quads": [[10, 10, 50, 10, 50, 40, 10, 40]]}
                    elif method == "DOM.scrollIntoViewIfNeeded":
                        result = {}
                    elif method == "Input.dispatchMouseEvent":
                        if outer.occluded.get(profile_id):
                            outer.clicks_when_occluded += 1
                        if params.get("type") == "mouseReleased":
                            if outer._last_bid == 20:
                                outer.menu_open = True
                            elif outer._last_bid == 21:
                                outer.menu_open = False
                            elif outer._last_bid == 22 and outer.toast_ready:
                                dl_path = outer.data_root / "artifacts" / profile_id / "exchange" / "downloads" / "final_1080p.mp4"
                                dl_path.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)
                    elif method == "Page.captureScreenshot":
                        if outer.occluded.get(profile_id):
                            outer.shots_when_occluded += 1
                        result = {"data": "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8Xw8AAoMBgDt2S2YAAAAASUVORK5CYII="}

                    resp: dict[str, Any] = {"id": req.get("id"), "result": result}
                    if "sessionId" in req:
                        resp["sessionId"] = req["sessionId"]
                    await incoming.put({"event": "cdp_message", "data": json.dumps(resp)})

                return CdpBackendBridge(send_text=_send_text, incoming=incoming)

            async def __aexit__(self, *args: Any) -> None:
                await incoming.put(None)

        return _Ctx()


class _AppCtl:
    def __init__(self, app: Any, profile_id: str) -> None:
        self.app = app
        self.profile_id = profile_id

    async def list_artifacts(self, selector: str) -> dict[str, Any]:
        del selector
        cb = getattr(self.app.hub.coordinator, "_refresh_activity_cb", None)
        if cb is not None:
            cb(self.profile_id)
        items = [
            {
                "artifact_id": rec.artifact_id,
                "name": rec.filename,
                "direction": rec.direction,
            }
            for rec in self.app.artifacts.list_for_profile(self.profile_id)
        ]
        for pending in self.app.pending_downloads.list_pending(profile_id=self.profile_id):
            items.append(
                {
                    "artifact_id": pending["id"],
                    "name": pending["name"],
                    "direction": "download",
                    "pending_download": True,
                }
            )
        return {"items": items}

    async def pull_artifact(self, selector: str, name: str, dest: Path) -> dict[str, Any]:
        del selector
        pending = next(
            (
                it
                for it in self.app.pending_downloads.list_pending(profile_id=self.profile_id)
                if it["name"] == name
            ),
            None,
        )
        if pending is not None:
            did = pending["id"]
            record, token, _exp = self.app.pending_downloads.claim(did)
            _rec, fd = self.app.pending_downloads.open_content(did, token)
            try:
                chunks: list[bytes] = []
                while chunk := os.read(fd, 262_144):
                    chunks.append(chunk)
                data = b"".join(chunks)
            finally:
                os.close(fd)
            self.app.pending_downloads.ack(did, token)
            sig = self.app.hub.coordinator.activities.get(self.profile_id)
            if sig is not None:
                sig.active_downloads = self.app.pending_downloads.pending_count(self.profile_id)
            dest.write_bytes(data)
            return {"bytes": len(data)}
        rec = next(r for r in self.app.artifacts.list_for_profile(self.profile_id) if r.filename == name)
        _meta, data = self.app.artifacts.read_artifact_bytes(self.profile_id, rec.artifact_id)
        dest.write_bytes(data)
        return {"bytes": len(data)}


@pytest.mark.asyncio
async def test_full_asgi_wait_lifecycle_concurrent_session_and_recovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    backend = _IntegrationSandboxBackend(tmp_path)
    app = create_asgi_app(
        data_root=tmp_path,
        admin_credential="test-pass-1234",
        allowed_origin="http://127.0.0.1:8080",
        sandbox_backend=backend,
        container_mode=False,
        supervisor_tick_sec=0.05,
    )
    app.hub.store.proxies.clear()
    prof = app.hub.store.create_profile(name="integ_wait")
    pid = prof.profile_id
    await app.hub.coordinator.start_profile(pid)

    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    sess: ExecutorSession | None = None
    sess2: ExecutorSession | None = None
    sess3: ExecutorSession | None = None
    try:
        base_http = f"http://127.0.0.1:{port}"
        async with httpx.AsyncClient() as http:
            for _ in range(50):
                try:
                    if (await http.get(f"{base_http}/healthz")).status_code == 200:
                        break
                except Exception:
                    await asyncio.sleep(0.05)

            token, _tok_rec = app.hub.automation.issue_token()
            rt_id = app.hub.store.profiles[pid].runtime.runtime_instance_id or ""
            ws_url = f"ws://127.0.0.1:{port}/api/v1/automation/profiles/{pid}/cdp"
            sess = ExecutorSession(ws_url, token, pid, rt_id)
            await sess.start()
            ctx = SiteContext(
                session=sess,
                adapter=SiteAdapter(
                    name="google-flow",
                    network_policy="overseas_proxy",
                    actions=(ActionDef(name="image"),),
                ),
                action=ActionDef(name="image"),
                profile_selector=pid,
                profile_id=pid,
                target_id="t-1",
                poll_interval=0.01,
                control_client=_AppCtl(app, pid),
            )
            monkeypatch.setattr("cbrowser.agent_executor.sites.flow_wait._sleep", lambda _s: asyncio.sleep(0))

            # 1. Generation wait engages wait_mode occlusion over real WS and discovers twice-stable tile.
            tile = await flow_mod._wait_new_tile(ctx, 0, timeout=5.0, kind="image")  # noqa: SLF001
            assert tile["id"] == "G_INTEGRATION_1"
            assert any(c == (pid, True, True) for c in backend.bg_calls)
            assert backend.occluded[pid] is False

            # 2. Download-ready wait: enters wait once menu closes -> discovers toast -> restores before click!
            orig_snap = sess.snapshot
            snap_calls = 0

            async def _snap_with_toast(tid: str) -> dict:
                nonlocal snap_calls
                snap_calls += 1
                if snap_calls >= 5:
                    backend.toast_ready = True
                return await orig_snap(tid)

            monkeypatch.setattr(sess, "snapshot", _snap_with_toast)
            dl_out = tmp_path / "out.mp4"
            calls_before_dl = len(backend.bg_calls)
            dl_res = await flow_mod._download_via_viewer(  # noqa: SLF001
                ctx,
                0,
                dl_out,
                format_hint="1080p",
                require_format=True,
                kind="video",
                charge_status="charged",
            )
            assert dl_out.exists() and dl_res["bytes"] > 0
            assert (pid, True, True) in backend.bg_calls[calls_before_dl:]
            assert backend.clicks_when_occluded == 0
            assert backend.occluded[pid] is False

            # 3. Concurrent second session connecting while sess is waiting IMMEDIATELY restores.
            assert await sess.set_render_wait(True, phase="generation") is True
            assert backend.occluded[pid] is True and backend.wait_mode[pid] is True

            sess2 = ExecutorSession(ws_url, token, pid, rt_id)
            await sess2.start()
            assert backend.occluded[pid] is False
            snap2 = await sess2.snapshot("t-1")
            btn2 = next(str(n["ref"]) for n in snap2["nodes"] if n["name"] == "Download media")
            await sess2.click("t-1", btn2)
            await sess2.screenshot("t-1", str(tmp_path / "shot2.png"))
            assert backend.clicks_when_occluded == 0
            assert backend.shots_when_occluded == 0
            await sess2.close()
            sess2 = None
            # Uvicorn's server loop finishes WS teardown asynchronously; wait boundedly for re-engage.
            for _ in range(40):
                if backend.occluded[pid] is True:
                    break
                await asyncio.sleep(0.025)
            assert backend.occluded[pid] is True

            # 3b. Active download detected by live ASGI supervisor loop blocks wait -> clearing re-engages!
            tmp_dl = tmp_path / "artifacts" / pid / "exchange" / "downloads" / "temp.crdownload"
            tmp_dl.write_bytes(b"partial")
            for _ in range(40):
                if backend.occluded[pid] is False:
                    break
                await asyncio.sleep(0.025)
            assert backend.occluded[pid] is False
            tmp_dl.unlink()
            for _ in range(40):
                if backend.occluded[pid] is True:
                    break
                await asyncio.sleep(0.025)
            assert backend.occluded[pid] is True

            # 3c. In-flight ASGI HTTP POST /api/v1/profiles/{pid}/artifacts upload blocks wait -> release re-engages!
            login_resp = await http.post(
                f"{base_http}/api/v1/auth/login",
                json={"password": "test-pass-1234"},
                headers={"Origin": "http://127.0.0.1:8080"},
            )
            assert login_resp.status_code == 200
            csrf_tok = login_resp.json()["csrf_token"]
            upload_started = asyncio.Event()
            allow_upload_finish = asyncio.Event()

            async def _slow_upload_body():
                yield b'{"filename":"ref.png","content_base64":"'
                upload_started.set()
                await allow_upload_finish.wait()
                yield b'AQID"}'

            upload_task = asyncio.create_task(
                http.post(
                    f"{base_http}/api/v1/profiles/{pid}/artifacts",
                    content=_slow_upload_body(),
                    headers={
                        "Origin": "http://127.0.0.1:8080",
                        "X-CSRF-Token": csrf_tok,
                        "Content-Type": "application/json",
                    },
                )
            )
            await asyncio.wait_for(upload_started.wait(), timeout=3.0)
            for _ in range(40):
                if backend.occluded[pid] is False:
                    break
                await asyncio.sleep(0.025)
            assert backend.occluded[pid] is False
            allow_upload_finish.set()
            up_res = await upload_task
            assert up_res.status_code in (200, 201)
            for _ in range(40):
                if backend.occluded[pid] is True:
                    break
                await asyncio.sleep(0.025)
            assert backend.occluded[pid] is True

            # 4. Abrupt WS disconnect on sess clears wait state -> subsequent sess3 works un-occluded.
            await sess._client.close()  # noqa: SLF001
            for _ in range(40):
                if (
                    app.hub.coordinator._render_wait.tunnel_count(pid) == 0  # noqa: SLF001
                    and backend.wait_mode[pid] is False
                ):
                    break
                await asyncio.sleep(0.025)
            assert app.hub.coordinator._render_wait.tunnel_count(pid) == 0  # noqa: SLF001
            assert backend.wait_mode[pid] is False

            sess3 = ExecutorSession(ws_url, token, pid, rt_id)
            await sess3.start()
            assert backend.occluded[pid] is False
            snap3 = await sess3.snapshot("t-1")
            btn3 = next(str(n["ref"]) for n in snap3["nodes"] if n["name"] == "Download media")
            await sess3.click("t-1", btn3)
            shot3 = await sess3.screenshot("t-1", str(tmp_path / "shot3.png"))
            assert Path(shot3["path"]).exists()
            assert backend.clicks_when_occluded == 0
            assert backend.shots_when_occluded == 0
    finally:
        for active in (sess3, sess2, sess):
            if active is not None:
                try:
                    await active.close()
                except Exception:
                    pass
        server.should_exit = True
        thread.join(timeout=5)
