"""t0407: focused unit tests for Claude download triggers, card/sidepane fallback, stale recovery & submenu switch."""

from __future__ import annotations

import asyncio
import base64
from pathlib import Path
from typing import Any

import pytest

from cbrowser.agent_executor.sites.claude import CLAUDE_ADAPTER
from cbrowser.agent_executor.sites.claude_dom import collect_models_and_effort
from cbrowser.agent_executor.sites.claude_download import (
    download_session_file,
    list_session_files,
)
from cbrowser.agent_executor.sites.errors import SiteError
from cbrowser.agent_executor.sites.runtime import SiteContext


class _StaleOnceError(Exception):
    def __init__(self) -> None:
        super().__init__("node was replaced (signature changed); snapshot again")
        self.error_code = "ref_stale"


class _MockCtl:
    def __init__(self, *, artifact_payload: bytes = b"artifact bytes") -> None:
        self.downloads: list[dict[str, Any]] = []
        self.artifact_payload = artifact_payload
        self.pulled: list[str] = []

    async def list_artifacts(self, selector: str) -> dict[str, Any]:
        return {"items": list(self.downloads)}

    async def pull_artifact(self, selector: str, name: str, dest: Path) -> dict[str, Any]:
        self.pulled.append(name)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(self.artifact_payload)
        return {"name": name, "bytes": len(self.artifact_payload)}


class _DownloadSession:
    def __init__(self, *, files: list[dict[str, Any]], nodes: list[dict[str, Any]]) -> None:
        self.profile_id = "prf-dl"
        self.runtime_instance_id = "rt-dl"
        self.active_target_id = "tab-dl"
        self.url = "https://claude.ai/chat/22222222-2222-2222-2222-222222222222"
        self._files = list(files)
        self._drawer_files: list[dict[str, Any]] = []
        self._nodes = list(nodes)
        self.clicked: list[str] = []
        self.stale_refs: set[str] = set()
        self.sidepane_open = False
        self.more_open = False
        self.drawer_open = False
        self.wiggle_bytes = b"WIGGLE_DATA"
        self.ctl = _MockCtl()

    async def snapshot(self, target_id: str) -> dict[str, Any]:
        nodes = list(self._nodes)
        if self.sidepane_open:
            nodes.append({"ref": "more-opt", "role": "button", "name": "More options", "attrs": {}})
        if self.more_open:
            nodes.append({"ref": "more-dl", "role": "menuitem", "name": "Download as Markdown", "attrs": {}})
        return {"target_id": target_id, "nodes": nodes}

    async def click(self, target_id: str, ref: str) -> dict[str, Any]:
        if ref in self.stale_refs:
            self.stale_refs.remove(ref)
            raise _StaleOnceError()
        self.clicked.append(ref)
        if ref == "files-toggle":
            self.drawer_open = not self.drawer_open
        elif ref == "card-open":
            self.sidepane_open = True
        elif ref == "more-opt":
            self.more_open = True
        elif ref in ("dl-inline", "more-dl"):
            self.ctl.downloads.append({"artifact_id": "art_1", "name": "out.txt", "direction": "download"})
        return {"x": 1, "y": 1}

    async def press_key(self, target_id: str, key: str, ref: str | None = None) -> dict[str, Any]:
        self.more_open = False
        return {"key": key}

    async def evaluate(self, expression: str) -> Any:
        return await self.extract("tab-dl", expression)

    async def extract(self, target_id: str, expression: str) -> dict[str, Any]:
        if expression == "location.href":
            return {"value": self.url}
        if "aria-pressed" in expression:
            return {"value": "true" if self.drawer_open else "false"}
        if "__CLAUDE_FILES_PROBE__" in expression:
            rows = self._drawer_files if (not self._files and self.drawer_open) else self._files
            return {"value": {"chat_id": "22222222-2222-2222-2222-222222222222", "files": list(rows), "sources": ["wiggle"]}}
        if "__CLAUDE_WIGGLE_DOWNLOAD__" in expression:
            return {
                "value": {
                    "ok": True,
                    "status": 200,
                    "b64": base64.b64encode(self.wiggle_bytes).decode(),
                    "len": len(self.wiggle_bytes),
                }
            }
        return {"value": None}

    async def wait_for(self, target_id: str, expression: str, timeout_ms: int) -> dict[str, Any]:
        return {"value": True}


def _ctx(sess: Any, ctl: Any = None) -> SiteContext:
    return SiteContext(
        session=sess,
        adapter=CLAUDE_ADAPTER,
        action=CLAUDE_ADAPTER.actions[0],
        profile_selector="p",
        profile_id="prf-dl",
        control_client=ctl if ctl is not None else getattr(sess, "ctl", None),
        target_id="tab-dl",
        poll_interval=0.01,
    )


def test_download_never_misroutes_to_unrelated_inline_button_or_sidepane(tmp_path: Path) -> None:
    files = [
        {"name": "e2e_out.txt", "path": "/mnt/user-data/outputs/e2e_out.txt", "kind": "output", "source": "wiggle"},
        {"name": "e2e_note.txt", "path": "/mnt/user-data/uploads/e2e_note.txt", "kind": "upload", "source": "wiggle"},
        {"name": "E2e out", "path": "E2e out", "kind": "inline_card", "source": "dom_card"},
    ]
    nodes = [
        {"ref": "dl-other", "role": "button", "name": "Download E2e out", "attrs": {"aria-label": "Download E2e out"}},
        {"ref": "stale-sidepane-more", "role": "button", "name": "More options", "attrs": {}},
    ]
    sess = _DownloadSession(files=files, nodes=nodes)
    dest = tmp_path / "note.txt"
    res = asyncio.run(download_session_file(_ctx(sess), file_query="e2e_note.txt", dest=dest, timeout=0.5))
    assert res["via"] == "wiggle_api"
    assert dest.read_bytes() == b"WIGGLE_DATA"
    assert sess.clicked == []

    # Unmatched inline_card must NOT click unrelated single inline button or pre-open sidepane More options
    sess2 = _DownloadSession(
        files=[{"name": "Missing Card", "path": "Missing Card", "kind": "inline_card", "source": "dom_card"}],
        nodes=nodes,
    )
    with pytest.raises(SiteError) as ei:
        asyncio.run(download_session_file(_ctx(sess2), file_query="Missing Card", dest=tmp_path / "x.txt", timeout=0.4))
    assert ei.value.code == "download_failed"
    assert sess2.clicked == []


def test_download_default_prefers_output_over_inline_card_and_checks_dest_image_ext(tmp_path: Path) -> None:
    files = [
        {"name": "report.txt", "path": "/mnt/user-data/outputs/report.txt", "kind": "output", "source": "wiggle"},
        {"name": "Report", "path": "Report", "kind": "inline_card", "source": "dom_card"},
    ]
    sess = _DownloadSession(files=files, nodes=[])
    dest = tmp_path / "report.txt"
    res = asyncio.run(download_session_file(_ctx(sess), dest=dest, timeout=0.4))
    assert res["name"] == "report.txt"
    assert res["remote_path"] == "/mnt/user-data/outputs/report.txt"
    assert res["via"] == "wiggle_api"

    # Destination .png suffix enforces image magic even when inline_card title lacks extension
    sess_bad_img = _DownloadSession(
        files=[{"name": "Inline Chart", "path": "Inline Chart", "kind": "inline_card", "source": "dom_card"}],
        nodes=[{"ref": "dl-inline", "role": "button", "name": "Download Inline Chart", "attrs": {"aria-label": "Download Inline Chart"}}],
    )
    sess_bad_img.ctl.artifact_payload = b"<html>corrupted</html>"
    bad_png = tmp_path / "chart.png"
    with pytest.raises(SiteError) as ei:
        asyncio.run(download_session_file(_ctx(sess_bad_img), dest=bad_png, timeout=0.5))
    assert ei.value.code == "download_failed"
    assert not bad_png.exists()


def test_files_drawer_toggle_sidepane_menuitem_priority_and_stale_retry(tmp_path: Path) -> None:
    # Drawer fallback clicks Files toggle (recovering from ref_stale) then closes it cleanly
    sess_drawer = _DownloadSession(
        files=[],
        nodes=[{"ref": "files-toggle", "role": "button", "name": "Files", "attrs": {"data-testid": "wiggle-controls-actions-toggle"}}],
    )
    sess_drawer._drawer_files = [{"name": "summary.md", "path": "summary.md", "kind": "drawer_file", "source": "files_drawer"}]
    sess_drawer.stale_refs.add("files-toggle")
    listing = asyncio.run(list_session_files(_ctx(sess_drawer)))
    assert listing["count"] == 1 and listing["files"][0]["name"] == "summary.md"
    assert sess_drawer.clicked.count("files-toggle") == 2

    # Opening matching card triggers sidepane More options -> selects menuitem over earlier body Download button
    sess_side = _DownloadSession(
        files=[{"name": "Architecture Note", "path": "Architecture Note", "kind": "inline_card", "source": "dom_card"}],
        nodes=[
            {"ref": "dl-body-other", "role": "button", "name": "Download Unrelated", "attrs": {}},
            {"ref": "card-open", "role": "button", "name": "View Architecture Note", "attrs": {"data-testid": "file-card-open"}},
        ],
    )
    sess_side.stale_refs.add("card-open")
    out_md = tmp_path / "arch.md"
    res = asyncio.run(download_session_file(_ctx(sess_side), dest=out_md, timeout=0.8))
    assert res["via"] == "exchange_downloads"
    assert "more-dl" in sess_side.clicked
    assert "dl-body-other" not in sess_side.clicked


class _SubmenuRaceSession:
    def __init__(self) -> None:
        self.active_target_id = "t-m"
        self.menu_state = "closed"
        self.stale_polls = 0
        self.log: list[str] = []

    async def snapshot(self, target_id: str) -> dict[str, Any]:
        nodes = [{"ref": "model-btn", "role": "button", "name": "Model: Sonnet 5.5 Extra", "attrs": {"data-testid": "model-selector-dropdown"}}]
        if self.menu_state != "closed":
            nodes.extend([
                {"ref": "trig-more", "role": "menuitem", "name": "More models"},
                {"ref": "trig-effort", "role": "menuitem", "name": "Effort Extra"},
            ])
        return {"target_id": target_id, "nodes": nodes}

    async def click(self, target_id: str, ref: str) -> dict[str, Any]:
        self.log.append(ref)
        if ref == "model-btn":
            self.menu_state = "root"
        elif ref == "trig-more":
            self.menu_state = "more_models"
            self.stale_polls = 1
        elif ref == "trig-effort":
            assert self.stale_polls == 0
            self.menu_state = "effort"
        return {"x": 1, "y": 1}

    async def press_key(self, target_id: str, key: str, ref: str | None = None) -> dict[str, Any]:
        self.log.append(f"key:{key}")
        self.menu_state = "root" if self.menu_state in ("more_models", "effort") else "closed"
        return {"key": key}

    async def extract(self, target_id: str, expression: str) -> dict[str, Any]:
        if "__CLAUDE_MODEL_MENU_PROBE__" in expression:
            if self.menu_state == "closed":
                return {"value": {"menu_open": False, "models": []}}
            return {"value": {"menu_open": True, "models": [{"name": "Sonnet 5.5", "selected": True, "locked": False, "available": True}], "has_more_models": True, "has_effort": True}}
        if "__CLAUDE_SUBMENU_PROBE__" not in expression:
            return {"value": None}
        if self.stale_polls > 0:
            self.stale_polls -= 1
            return {"value": [{"name": "Sonnet 5", "selected": False, "locked": False, "available": True, "submenu": True}]}
        if self.menu_state == "effort":
            return {"value": [{"name": "Low", "selected": False, "locked": False, "available": True, "submenu": True}]}
        return {"value": []}


def test_collect_models_and_effort_closes_more_models_before_opening_effort() -> None:
    sess = _SubmenuRaceSession()
    res = asyncio.run(collect_models_and_effort(_ctx(sess)))
    assert [m["name"] for m in res["models"]] == ["Sonnet 5.5", "Sonnet 5"]
    assert [e["name"] for e in res["effort_levels"]] == ["Low"]
    assert sess.log.index("key:Escape") < sess.log.index("trig-effort")
