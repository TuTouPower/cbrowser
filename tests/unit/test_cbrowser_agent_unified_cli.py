"""End-to-end unit tests for unified ``cbrowser-agent`` CLI and single-core CDP bridge.

Covers:
1. ``cbrowser-agent skill`` self-contained guide & ``SKILL.md`` contract completeness.
2. Control-plane CLI subcommands (``status``, ``profiles``, ``proxies``, ``tokens``, ``artifacts``)
   including ``0600`` session/token custody, automatic CSRF + Origin headers, and ``/exchange`` paths.
3. Full single-core CDP tunnel bridge:
   ``cbrowser-agent run --profile <name>`` -> ``POST /api/v1/automation/profiles/{selector}/session`` ->
   ``WS /api/v1/automation/profiles/{id}/cdp`` (``CdpTunnelFilter``) ->
   ``ZygoteSandboxCoordinator`` -> ``DockerSandboxBackend.open_cdp_tunnel`` ->
   ``GuestSandboxDaemon`` UDS -> loopback CloakBrowser CDP WebSocket.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import socket
import stat
import sys
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
import uvicorn
import websockets

from cbrowser.agent_executor.cli import amain
from cbrowser.next_core.asgi_app import create_asgi_app
from cbrowser.next_core.docker_backend import DockerSandboxBackend, DockerSandboxHandle
from cbrowser.next_core.guest_daemon import KIND_JSON, GuestSandboxDaemon, read_uds_frame
from cbrowser.next_core.sandbox_zygote import CdpBackendBridge, EgressRuleSet, SandboxRuntimeSpec
from cbrowser.next_core.state_store import ProfileRecord
from cbrowser.next_core.surface_stream import InputEventFrame

_TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _FakeSandboxBrowserCdp:
    """In-memory loopback browser-level CDP endpoint simulating CloakBrowser inside sandbox."""

    def __init__(self) -> None:
        self.received: list[dict[str, Any]] = []
        self.targets: dict[str, dict[str, str]] = {
            "t-user": {
                "targetId": "t-user",
                "type": "page",
                "url": "https://initial.example/",
                "title": "Initial Tab",
            }
        }
        self._seq = 0

    async def handler(self, ws: Any) -> None:
        async for raw in ws:
            msg = json.loads(raw)
            self.received.append(msg)
            method = msg.get("method")
            params = msg.get("params") or {}
            msg_id = msg.get("id")
            session_id = msg.get("sessionId")
            result: dict[str, Any] = {}

            if method == "Target.getTargets":
                result = {"targetInfos": list(self.targets.values())}
            elif method == "Target.createTarget":
                self._seq += 1
                tid = f"t-agent-{self._seq}"
                self.targets[tid] = {
                    "targetId": tid,
                    "type": "page",
                    "url": str(params.get("url") or "about:blank"),
                    "title": "Privacy Search",
                }
                result = {"targetId": tid}
            elif method == "Target.attachToTarget":
                result = {"sessionId": f"sess-{params.get('targetId')}"}
            elif method == "Target.closeTarget":
                self.targets.pop(str(params.get("targetId") or ""), None)
                result = {"success": True}
            elif method == "Page.getFrameTree":
                result = {
                    "frameTree": {
                        "frame": {"id": "f-main", "loaderId": "ldr-1", "url": "https://example.com/"},
                        "childFrames": [],
                    }
                }
            elif method == "DOM.getDocument":
                result = {
                    "root": {
                        "nodeName": "HTML",
                        "backendNodeId": 1,
                        "attributes": [],
                        "children": [
                            {
                                "nodeName": "BODY",
                                "backendNodeId": 2,
                                "attributes": [],
                                "children": [
                                    {
                                        "nodeName": "INPUT",
                                        "backendNodeId": 21,
                                        "attributes": ["id", "search-box"],
                                        "children": [],
                                    }
                                ],
                            }
                        ],
                    }
                }
            elif method == "Accessibility.getFullAXTree":
                result = {
                    "nodes": [
                        {
                            "nodeId": 1,
                            "backendDOMNodeId": 21,
                            "frameId": "f-main",
                            "role": {"value": "textbox"},
                            "name": {"value": "Query"},
                        }
                    ]
                }
            elif method == "DOM.resolveNode":
                result = {"object": {"type": "object", "objectId": f"obj-{params.get('backendNodeId')}"}}
            elif method == "DOM.describeNode":
                result = {"node": {"nodeName": "INPUT", "attributes": ["id", "search-box"]}}
            elif method == "Runtime.evaluate":
                expr = str(params.get("expression") or "")
                if "isConnected" in expr or "readyState" in expr:
                    result = {"result": {"value": True}}
                else:
                    result = {"result": {"value": {"title": "Privacy Search", "ok": True}}}
            elif method == "Page.captureScreenshot":
                result = {"data": base64.b64encode(_TINY_PNG).decode("ascii")}
            elif method == "Page.addScriptToEvaluateOnNewDocument":
                result = {"identifier": "scr-temp-1"}

            if isinstance(msg_id, int):
                resp: dict[str, Any] = {"id": msg_id, "result": result}
                if session_id is not None:
                    resp["sessionId"] = session_id
                await ws.send(json.dumps(resp))


class _UdsGuestSandboxBackend:
    """Test SandboxBackend wiring real GuestSandboxDaemon UDS + DockerSandboxBackend._pump_uds."""

    is_container_backend = False

    def __init__(self, uds_dir: Path, browser_ws_url: str) -> None:
        self.uds_dir = uds_dir
        self.browser_ws_url = browser_ws_url
        self._helper = DockerSandboxBackend(zygote_image="unused", apply_nftables=False)
        self._daemons: dict[str, tuple[GuestSandboxDaemon, asyncio.AbstractServer]] = {}

    async def spawn(
        self,
        prof: ProfileRecord,
        spec: SandboxRuntimeSpec,
        *,
        proxy_url: str | None = None,
    ) -> DockerSandboxHandle:
        sock_path = self.uds_dir / f"{prof.display_number}.sock"
        daemon = GuestSandboxDaemon(control_sock=sock_path)
        daemon.browser_cdp_ws_url = self.browser_ws_url
        daemon._last_rgba = b"\x20\x40\x60\xff" * (daemon.width * daemon.height)
        srv = await asyncio.start_unix_server(daemon._handle_client, path=str(sock_path))
        self._daemons[prof.profile_id] = (daemon, srv)

        reader, writer = await asyncio.open_unix_connection(str(sock_path))
        hello = await read_uds_frame(reader)
        assert hello is not None and hello[0] == KIND_JSON
        handle = DockerSandboxHandle(
            profile_id=prof.profile_id,
            container_name="fake-ctr",
            container_id="cid-1",
            sock_path=sock_path,
            spec_dir=self.uds_dir,
            reader=reader,
            writer=writer,
        )
        handle.pump_task = asyncio.create_task(self._helper._pump_uds(handle))
        return handle

    async def stop(self, profile_id: str, handle: DockerSandboxHandle, *, max_wait_sec: float = 5.0) -> None:
        if handle.pump_task is not None:
            handle.pump_task.cancel()
            try:
                await handle.pump_task
            except asyncio.CancelledError:
                pass
        if handle.writer is not None:
            handle.writer.close()
        pair = self._daemons.pop(profile_id, None)
        if pair is not None:
            daemon, srv = pair
            daemon._stop_event.set()
            srv.close()
            await srv.wait_closed()

    async def refresh_egress(self, profile_id: str, handle: DockerSandboxHandle, rules: EgressRuleSet) -> None:
        return None

    async def forward_input(self, profile_id: str, handle: DockerSandboxHandle, event: InputEventFrame) -> None:
        return None

    async def capture_preview(self, profile_id: str, handle: DockerSandboxHandle) -> bytes | None:
        return await self._helper.capture_preview(profile_id, handle)

    async def read_pending_write_bytes(self, profile_id: str, handle: DockerSandboxHandle) -> int | None:
        return 0

    def subscribe_frames(self, profile_id: str) -> asyncio.Queue[bytes]:
        return self._helper.subscribe_frames(profile_id)

    def unsubscribe_frames(self, profile_id: str, queue: asyncio.Queue[bytes]) -> None:
        self._helper.unsubscribe_frames(profile_id, queue)

    @asynccontextmanager
    async def open_cdp_tunnel(
        self, profile_id: str, handle: DockerSandboxHandle
    ) -> AsyncIterator[CdpBackendBridge]:
        async with self._helper.open_cdp_tunnel(profile_id, handle) as bridge:
            yield bridge


@asynccontextmanager
async def _live_uvicorn_server(app: Any, port: int) -> AsyncIterator[str]:
    cfg = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(cfg)
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.02)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        await task


async def _exec_cli(
    argv: list[str],
    capsys: pytest.CaptureFixture[str],
    *,
    stdin_obj: dict[str, Any] | None = None,
    monkeypatch: pytest.MonkeyPatch | None = None,
) -> tuple[int, str]:
    if stdin_obj is not None and monkeypatch is not None:
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(stdin_obj)))
    rc = await amain(argv)
    captured = capsys.readouterr()
    return rc, captured.out


@pytest.mark.asyncio
async def test_skill_subcommand_and_skill_markdown_contract(
    capsys: pytest.CaptureFixture[str],
) -> None:
    rc, out = await _exec_cli(["skill"], capsys)
    assert rc == 0
    assert "cbrowser-agent profiles" in out
    assert "cbrowser-agent proxies" in out
    assert "cbrowser-agent artifacts push" in out
    assert "cbrowser-agent chrome-import discover" in out
    assert "cbrowser-agent run --profile" in out
    assert "[cbrowser-agent:skill] end of guide" in out

    repo_root = Path(__file__).resolve().parents[2]
    skill_md = (repo_root / "assets" / "skills" / "cbrowser-agent" / "SKILL.md").read_text(encoding="utf-8")
    for required in (
        "怎么操控 `cbrowser`",
        "怎么操控隐私浏览器",
        "cbrowser-agent profiles",
        "cbrowser-agent proxies",
        "cbrowser-agent artifacts push",
        "cbrowser-agent chrome-import",
        "cbrowser-agent run --profile",
        "/exchange/uploads/",
        "press_key",
        "screenshot",
    ):
        assert required in skill_md, required


@pytest.mark.asyncio
async def test_unified_cli_control_plane_and_single_core_cdp_bridge(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.delenv("CBROWSER_AGENT_TOKEN", raising=False)

    fake_browser = _FakeSandboxBrowserCdp()
    browser_port = _free_port()
    browser_srv = await websockets.serve(fake_browser.handler, "127.0.0.1", browser_port)

    pw_file = tmp_path / "admin_pw.txt"
    pw_file.write_text("S3cretAdminPass!", encoding="utf-8")

    with tempfile.TemporaryDirectory(dir="/tmp", prefix="cb-uds-") as uds_tmp:
        backend = _UdsGuestSandboxBackend(
            Path(uds_tmp),
            f"ws://127.0.0.1:{browser_port}",
        )
        hub_port = _free_port()
        base_url = f"http://127.0.0.1:{hub_port}"
        app = create_asgi_app(
            data_root=tmp_path / "data",
            admin_credential="S3cretAdminPass!",
            allowed_origin=base_url,
            sandbox_backend=backend,
        )
        fdir = tmp_path / "src_fonts"
        fdir.mkdir()
        (fdir / "SegoeUI.ttf").write_bytes(b"TTF" * 64)
        app.hub.vault.import_and_seal_directory(
            asset_kind="font_set",
            source_dir=fdir,
            platform="windows",
        )
        monkeypatch.setenv("CBROWSER_BASE_URL", base_url)
        monkeypatch.setenv("CBROWSER_ADMIN_PASSWORD_FILE", str(pw_file))

        try:
            async with _live_uvicorn_server(app, hub_port):
                # 1. Control plane: status, proxy add, profile create/list/get/update
                rc, out = await _exec_cli(["status"], capsys)
                assert rc == 0
                st_payload = json.loads(out)
                assert st_payload["ok"] is True
                assert st_payload["data"]["authenticated"] is True

                rc, out = await _exec_cli(
                    ["proxies", "add", "--name", "US-Exit", "--url", "socks5://127.0.0.1:1080"],
                    capsys,
                )
                assert rc == 0
                proxy_id = json.loads(out)["data"]["id"]

                rc, out = await _exec_cli(
                    [
                        "profiles",
                        "create",
                        "--name",
                        "US-Shop-01",
                        "--proxy",
                        proxy_id,
                        "--os",
                        "windows",
                        "--locale",
                        "en-US",
                    ],
                    capsys,
                )
                assert rc == 0
                prof_id = json.loads(out)["data"]["profile_id"]

                rc, out = await _exec_cli(["profiles", "get", "#1"], capsys)
                assert rc == 0
                assert json.loads(out)["data"]["profile_id"] == prof_id

                # 2. Issue cbat_ token directly to default 0600 config path without stdout leak
                tok_path = tmp_path / "config" / "cbrowser" / "agent_token"
                rc, out = await _exec_cli(
                    ["tokens", "issue", "--name", "e2e-agent", "--save-to", str(tok_path)],
                    capsys,
                )
                assert rc == 0
                issued = json.loads(out)["data"]
                assert "bearer_token" not in issued
                assert issued["saved_to"] == str(tok_path)
                assert stat.S_IMODE(tok_path.stat().st_mode) == 0o600
                raw_token = tok_path.read_text(encoding="utf-8").strip()
                assert raw_token.startswith("cbat_")

                # 3. Artifacts push -> sandbox_path (/exchange/uploads/...) & pull
                upload_src = tmp_path / "doc.txt"
                upload_src.write_text("hello sandbox", encoding="utf-8")
                rc, out = await _exec_cli(["artifacts", "push", "US-Shop-01", str(upload_src)], capsys)
                assert rc == 0
                pushed = json.loads(out)["data"]
                assert pushed["sandbox_path"] == "/exchange/uploads/doc.txt"

                pulled_dest = tmp_path / "pulled_doc.txt"
                rc, out = await _exec_cli(
                    ["artifacts", "pull", "#1", "doc.txt", "--out", str(pulled_dest)],
                    capsys,
                )
                assert rc == 0
                assert pulled_dest.read_text(encoding="utf-8") == "hello sandbox"

                # 4. Run privacy browser automation by profile name WITHOUT --endpoint or --runtime-instance!
                #    Profile starts stopped -> auto-wakes -> bridges through GuestSandboxDaemon UDS -> fake browser!
                rc, out = await _exec_cli(
                    ["run", "--profile", "US-Shop-01"],
                    capsys,
                    stdin_obj={
                        "version": 1,
                        "steps": [
                            {"action": "new_page", "url": "https://example.com"},
                            {"action": "wait_for", "expression": "document.readyState === 'complete'"},
                            {"action": "snapshot"},
                        ],
                    },
                    monkeypatch=monkeypatch,
                )
                assert rc == 0, out
                res1 = json.loads(out)
                assert res1["ok"] is True
                created_tid = res1["results"][0]["result"]["target_id"]
                snap_nodes = res1["results"][2]["result"]["nodes"]
                assert snap_nodes[0]["ref"] == "f0e0"

                # 5. Second CLI invocation reuses persisted state + active_target_id (omitted targetId!)
                page_shot = tmp_path / "page.png"
                rc, out = await _exec_cli(
                    ["run", "--profile", "US-Shop-01"],
                    capsys,
                    stdin_obj={
                        "version": 1,
                        "steps": [
                            {"action": "input", "ref": "f0e0", "text": "cloak query"},
                            {"action": "press_key", "key": "Enter"},
                            {"action": "extract", "expression": "({title: document.title})"},
                            {"action": "screenshot", "path": str(page_shot)},
                            {"action": "targets"},
                        ],
                    },
                    monkeypatch=monkeypatch,
                )
                assert rc == 0, out
                res2 = json.loads(out)
                assert res2["ok"] is True
                assert page_shot.read_bytes() == _TINY_PNG
                targets_list = res2["results"][4]["result"]["targets"]
                active_entries = [t for t in targets_list if t["target_id"] == created_tid]
                assert len(active_entries) == 1
                assert active_entries[0]["active"] is True
                assert active_entries[0]["url"] == "https://example.com"

                # 6. Preview X11 screenshot while sandbox is running
                desk_shot = tmp_path / "desk.png"
                rc, out = await _exec_cli(
                    ["profiles", "preview", "US-Shop-01", "--out", str(desk_shot)],
                    capsys,
                )
                assert rc == 0
                assert desk_shot.stat().st_size > 20

                # 7. Direct WS check: CdpTunnelFilter blocks Browser.close & Emulation.set*,
                #    cleans up addScriptToEvaluateOnNewDocument on disconnect, and reconciles downloads!
                dl_dir = tmp_path / "data" / "artifacts" / prof_id / "exchange" / "downloads"
                dl_dir.mkdir(parents=True, exist_ok=True)
                (dl_dir / "auto_report.csv").write_text("a,b\n1,2\n", encoding="utf-8")

                ws_url = f"ws://127.0.0.1:{hub_port}/api/v1/automation/profiles/{prof_id}/cdp"
                async with websockets.connect(
                    ws_url,
                    additional_headers={"Authorization": f"Bearer {raw_token}"},
                    proxy=None,
                ) as raw_ws:
                    await raw_ws.send(json.dumps({"id": 51, "method": "Browser.close"}))
                    r_close = json.loads(await raw_ws.recv())
                    assert r_close["id"] == 51
                    assert "cbrowser tunnel:" in r_close["error"]["message"]

                    await raw_ws.send(
                        json.dumps(
                            {
                                "id": 52,
                                "method": "Emulation.setTimezoneOverride",
                                "params": {"timezoneId": "UTC"},
                            }
                        )
                    )
                    r_emu = json.loads(await raw_ws.recv())
                    assert r_emu["id"] == 52
                    assert "cbrowser tunnel:" in r_emu["error"]["message"]

                    await raw_ws.send(
                        json.dumps(
                            {
                                "id": 53,
                                "method": "Page.addScriptToEvaluateOnNewDocument",
                                "sessionId": "sess-x",
                                "params": {"source": "window.__temp = 1"},
                            }
                        )
                    )
                    r_scr = json.loads(await raw_ws.recv())
                    assert r_scr["id"] == 53
                    assert r_scr["result"]["identifier"] == "scr-temp-1"

                # Wait briefly for disconnect cleanup to propagate over UDS
                await asyncio.sleep(0.1)
                browser_methods = [m.get("method") for m in fake_browser.received]
                assert "Browser.close" not in browser_methods
                assert "Emulation.setTimezoneOverride" not in browser_methods
                assert "Page.removeScriptToEvaluateOnNewDocument" in browser_methods

                # Reconciled download is immediately visible via artifacts list
                rc, out = await _exec_cli(["artifacts", "list", "US-Shop-01"], capsys)
                assert rc == 0
                art_names = [i["name"] for i in json.loads(out)["data"]["items"]]
                assert "auto_report.csv" in art_names

                # 8. Explicit cleanup closes agent-created page while protecting user page
                rc, out = await _exec_cli(
                    ["run", "--profile", "US-Shop-01"],
                    capsys,
                    stdin_obj={"version": 1, "steps": [{"action": "cleanup"}]},
                    monkeypatch=monkeypatch,
                )
                assert rc == 0
                assert json.loads(out)["results"][0]["result"]["closed"] == [created_tid]
                assert "t-user" in fake_browser.targets

                # Stop profile cleanly
                rc, _ = await _exec_cli(["profiles", "stop", "US-Shop-01"], capsys)
                assert rc == 0
        finally:
            for pid, h in list(app.hub.coordinator.active_handles.items()):
                await backend.stop(pid, h)
            app.hub.store.close()
            browser_srv.close()
            await browser_srv.wait_closed()
