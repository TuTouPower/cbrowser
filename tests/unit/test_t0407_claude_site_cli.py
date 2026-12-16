"""t0407: Claude Web site adapter unit tests (all 18 actions, gates, upload & Files download)."""

from __future__ import annotations

import asyncio
import base64
import json
import struct
import uuid
import zlib
from pathlib import Path
from typing import Any

import pytest

from cbrowser.agent_executor.sites.cli import run_site_command
from cbrowser.agent_executor.sites.errors import RiskBlockedError, SiteError
from cbrowser.agent_executor.sites.registry import load_registry


def _png_bytes(width: int = 16, height: int = 12) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + b"\xff\x00\x00" * width for _ in range(height))

    def _chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(raw)) + _chunk(b"IEND", b"")


def _node(ref: str, role: str, name: str, tag: str = "BUTTON", attrs: dict | None = None) -> dict:
    return {"ref": ref, "role": role, "name": name, "tag": tag, "attrs": attrs or {}}


class FakeControl:
    def __init__(self, *, has_proxy: bool = True, profile_id: str | None = None) -> None:
        self.profile_id = profile_id or f"fake-claude-{uuid.uuid4().hex[:8]}"
        self.has_proxy = has_proxy
        self.pushed: list[tuple[str, str]] = []
        self.downloads: list[dict[str, Any]] = []
        self.download_payload: bytes = b"print('hello claude')\n"

    async def get_profile(self, selector: str) -> dict[str, Any]:
        return {
            "profile_id": self.profile_id,
            "proxy_id": "prx_us" if self.has_proxy else None,
            "proxy_name": "US Proxy" if self.has_proxy else None,
        }

    async def push_artifact(self, selector: str, path: Path, *, remote_name: str | None = None) -> dict[str, Any]:
        name = remote_name or path.name
        self.pushed.append((str(path), name))
        return {"sandbox_path": f"/exchange/uploads/{name}"}

    async def list_artifacts(self, selector: str) -> dict[str, Any]:
        return {"items": list(self.downloads)}

    async def pull_artifact(self, selector: str, name: str, dest: Path) -> dict[str, Any]:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(self.download_payload)
        return {"name": name, "bytes": len(self.download_payload), "saved_to": str(dest)}


class FakeClaudeSession:
    """Stateful fake ExecutorSession mirroring the Claude Web DOM contract (d0067)."""

    def __init__(self, control: FakeControl | None = None) -> None:
        self.control = control or FakeControl()
        self.profile_id = self.control.profile_id
        self.runtime_instance_id = "rt-claude-1"
        self.active_target_id: str | None = None
        self.url = "about:blank"
        self.title = "Claude"
        self.body = ""
        self.logged_in = True
        self.account = "Test User"
        self.plan = "Free"
        self.active_model = "Sonnet 5.5"
        self.active_effort = "Extra"
        self.primary_models = [
            {"name": "Fable 5.2", "description": "For toughest challenges", "tier_hint": "Pro, Max, or Ultra", "locked": True},
            {"name": "Opus 5.5", "description": "For complex work", "tier_hint": "Pro", "locked": True},
            {"name": "Sonnet 5.5", "description": "Most efficient", "tier_hint": "", "locked": False},
            {"name": "Haiku 5.5", "description": "Fastest", "tier_hint": "", "locked": False},
        ]
        self.more_models = [
            {"name": "Sonnet 5", "description": "", "tier_hint": "", "locked": False},
            {"name": "Opus 5", "description": "", "tier_hint": "Pro", "locked": True},
        ]
        self.effort_levels = [
            {"name": "Low", "description": "", "locked": False},
            {"name": "Medium", "description": "Recommended", "locked": False},
            {"name": "High", "description": "", "locked": False},
            {"name": "Extra", "description": "", "locked": False},
            {"name": "Max", "description": "5× or more usage", "locked": False},
        ]
        self.chats = [
            {"chat_id": "11111111-1111-1111-1111-111111111111", "title": "Pinned Research", "pinned": True, "model": "claude-sonnet-5-5", "effort": "xhigh"},
            {"chat_id": "22222222-2222-2222-2222-222222222222", "title": "Python Tips", "pinned": False, "model": "claude-haiku-5-5", "effort": "low"},
            {"chat_id": "33333333-3333-3333-3333-333333333333", "title": "Duplicate Topic", "pinned": False, "model": "claude-sonnet-5-5", "effort": "high"},
            {"chat_id": "44444444-4444-4444-4444-444444444444", "title": "Duplicate Topic", "pinned": False, "model": "claude-sonnet-5-5", "effort": "high"},
        ]
        self.chat_store: dict[str, list[dict[str, Any]]] = {
            "22222222-2222-2222-2222-222222222222": [
                {
                    "user_prompt": "How to sort?",
                    "reply": "Use sorted(items).",
                    "thinking": "Choosing concise answer.",
                    "turn_statuses": ["Choosing concise answer."],
                    "uploaded_files": [],
                    "uploaded_images": [],
                    "artifacts": [],
                    "has_actions": True,
                    "is_streaming": False,
                    "stopped_by_user": False,
                }
            ]
        }
        self.session_files_store: dict[str, list[dict[str, Any]]] = {
            "22222222-2222-2222-2222-222222222222": [
                {
                    "name": "hello_probe.py",
                    "path": "/mnt/user-data/outputs/hello_probe.py",
                    "kind": "output",
                    "size": 22,
                    "content_type": "text/x-python",
                    "created_at": "2026-12-17T00:00:00Z",
                    "downloadable": True,
                    "source": "wiggle",
                }
            ]
        }
        self.turns: list[dict[str, Any]] = []
        self.error_signals: list[dict[str, str]] = []
        self.uploaded_previews: list[dict[str, Any]] = []
        self.upload_should_fail = False
        self.upload_spinner_stuck = False
        self.stay_generating = False
        self.delete_fails = False
        self.rename_fails = False
        self.pin_fails = False
        self.wiggle_fallback_only = False
        self.wiggle_bytes = b"wiggle raw bytes"
        self.inputs: list[str] = []
        self.clicked: list[str] = []
        self.selector_files: list[tuple[str, list[str]]] = []
        self.menu_open: str | None = None
        self.delete_confirm_open = False
        self.rename_input_open = False
        self.next_chat_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
        self.nodes: list[dict[str, Any]] = []

    def _chat_id_from_url(self) -> str | None:
        if "/chat/" in self.url:
            return self.url.split("/chat/", 1)[1].split("?", 1)[0].strip("/") or None
        return None

    def _rebuild_nodes(self) -> None:
        cid = self._chat_id_from_url()
        nodes = [
            _node("tb-1", "textbox", "Write your prompt to Claude", tag="DIV", attrs={"data-testid": "chat-input"}),
            _node("model-1", "button", f"Model: {self.active_model} {self.active_effort}", attrs={"data-testid": "model-selector-dropdown"}),
            _node("send-1", "button", "Send message", attrs={"data-testid": "chat-input-send"}),
        ]
        if self.stay_generating or any(t.get("is_streaming") for t in self.turns):
            nodes.append(_node("stop-1", "button", "Stop response", attrs={"data-testid": "chat-input-stop"}))
        if self.menu_open in ("model", "more_models", "effort"):
            for idx, m in enumerate(self.primary_models):
                role = "menuitem" if m["locked"] else "menuitemradio"
                nodes.append(_node(f"pm-{idx}", role, m["name"]))
            nodes.append(_node("trig-effort", "menuitem", f"Effort {self.active_effort}"))
            nodes.append(_node("trig-more", "menuitem", "More models"))
        if self.menu_open == "more_models":
            for idx, m in enumerate(self.more_models):
                role = "menuitem" if m["locked"] else "menuitemradio"
                nodes.append(_node(f"mm-{idx}", role, m["name"]))
        if self.menu_open == "effort":
            for idx, lvl in enumerate(self.effort_levels):
                nodes.append(_node(f"ef-{idx}", "menuitemradio", lvl["name"]))
        if cid:
            nodes.append(_node("title-menu", "button", f"More options for {self.title}", attrs={"data-testid": "chat-title-menu"}))
            for idx, sf in enumerate(self.session_files_store.get(cid, [])):
                stem = Path(sf["name"]).stem.replace("_", " ").title()
                if not self.wiggle_fallback_only:
                    nodes.append(_node(f"dl-btn-{idx}", "button", f"Download {stem}", attrs={"aria-label": f"Download {stem}"}))
            if not self.wiggle_fallback_only and self.session_files_store.get(cid):
                nodes.append(_node("more-opt", "button", "More options", attrs={"aria-label": "More options"}))
        if self.menu_open == "more_opt":
            nodes.append(_node("more-dl", "menuitem", "Download as TXT"))
        if self.menu_open == "title":
            nodes.append(_node("pin-trig", "menuitem", "Pin", attrs={"data-testid": "pin-session-trigger"}))
            nodes.append(_node("ren-trig", "menuitem", "Rename", attrs={"data-testid": "rename-session-trigger"}))
            nodes.append(_node("del-trig", "menuitem", "Delete", attrs={"data-testid": "delete-session-trigger"}))
        if self.rename_input_open:
            nodes.append(_node("ren-inp", "textbox", "Name", tag="INPUT", attrs={"data-testid": "name-chat"}))
        if self.delete_confirm_open:
            nodes.append(_node("dlg-del", "button", "Delete"))
        self.nodes = nodes

    async def list_targets(self) -> list[dict]:
        return [{"target_id": "t-claude-1", "url": self.url, "title": self.title}] if self.active_target_id else []

    async def new_page(self, url: str | None = None) -> dict:
        self.active_target_id = "t-claude-1"
        if url:
            await self.navigate("t-claude-1", url)
        return {"target_id": "t-claude-1"}

    async def adopt(self, target_id: str) -> dict:
        self.active_target_id = target_id
        return {"target_id": target_id}

    async def navigate(self, target_id: str, url: str) -> dict:
        self.url = url
        self.menu_open = None
        self.delete_confirm_open = False
        self.rename_input_open = False
        self.uploaded_previews = []
        self.inputs = []
        cid = self._chat_id_from_url()
        if cid:
            if cid in self.chat_store:
                self.turns = [dict(t) for t in self.chat_store[cid]]
            elif any(c["chat_id"] == cid for c in self.chats):
                self.turns = [{"user_prompt": "Hi", "reply": f"Loaded {cid}", "thinking": "", "turn_statuses": [], "uploaded_files": [], "uploaded_images": [], "artifacts": [], "has_actions": True, "is_streaming": False, "stopped_by_user": False}]
            else:
                self.turns = []
        else:
            self.turns = []
        self._rebuild_nodes()
        return {}

    async def wait_for(self, target_id: str, expression: str, timeout_ms: int) -> dict:
        return {"value": True}

    async def snapshot(self, target_id: str) -> dict:
        self._rebuild_nodes()
        return {"target_id": target_id, "nodes": list(self.nodes)}

    async def click(self, target_id: str, ref: str) -> dict:
        self._rebuild_nodes()
        node = next((n for n in self.nodes if n["ref"] == ref), None)
        name = str(node["name"]) if node else ref
        self.clicked.append(name)
        if ref == "model-1":
            self.menu_open = "model" if self.menu_open is None else None
        elif ref == "trig-more":
            self.menu_open = "more_models"
        elif ref == "trig-effort":
            self.menu_open = "effort"
        elif ref.startswith("pm-"):
            self.active_model = self.primary_models[int(ref.split("-")[1])]["name"]
            self.menu_open = None
        elif ref.startswith("mm-"):
            self.active_model = self.more_models[int(ref.split("-")[1])]["name"]
            self.menu_open = None
        elif ref.startswith("ef-"):
            self.active_effort = self.effort_levels[int(ref.split("-")[1])]["name"]
            self.menu_open = None
        elif ref == "title-menu":
            self.menu_open = "title"
        elif ref == "pin-trig":
            self.menu_open = None
            cid = self._chat_id_from_url()
            if cid and not self.pin_fails:
                for c in self.chats:
                    if c["chat_id"] == cid:
                        c["pinned"] = not c["pinned"]
        elif ref == "ren-trig":
            self.menu_open = None
            self.rename_input_open = True
        elif ref == "del-trig":
            self.menu_open = None
            self.delete_confirm_open = True
        elif ref == "dlg-del":
            self.delete_confirm_open = False
            cid = self._chat_id_from_url()
            if not self.delete_fails:
                self.chats = [c for c in self.chats if c["chat_id"] != cid]
                self.url = "https://claude.ai/new"
                self.turns = []
        elif ref == "send-1":
            self._submit_prompt()
        elif ref == "stop-1":
            self.stay_generating = False
            if self.turns:
                self.turns[-1]["is_streaming"] = False
                self.turns[-1]["stopped_by_user"] = True
                self.turns[-1]["has_actions"] = False
        elif ref == "more-opt":
            self.menu_open = "more_opt"
        elif ref in ("more-dl",) or ref.startswith("dl-btn-"):
            self.menu_open = None
            if not self.wiggle_fallback_only:
                self.control.downloads.append({"artifact_id": f"art_{len(self.control.downloads) + 1}", "name": "hello_probe.py", "direction": "download"})
        return {"x": 10, "y": 10}

    def _submit_prompt(self) -> None:
        prompt_text = self.inputs[-1] if self.inputs else ""
        if not self._chat_id_from_url():
            self.url = f"https://claude.ai/chat/{self.next_chat_id}"
            self.chats.insert(0, {"chat_id": self.next_chat_id, "title": prompt_text[:20] or "New", "pinned": False, "model": self.active_model, "effort": self.active_effort})
        if self.stay_generating:
            self.turns.append({
                "user_prompt": prompt_text,
                "reply": "",
                "thinking": "",
                "turn_statuses": [],
                "uploaded_files": [p["name"] for p in self.uploaded_previews],
                "uploaded_images": [p for p in self.uploaded_previews if p.get("is_img")],
                "artifacts": [],
                "has_actions": False,
                "is_streaming": True,
                "stopped_by_user": False,
            })
        else:
            self.turns.append({
                "user_prompt": prompt_text,
                "reply": f"Echo: {prompt_text}",
                "thinking": "Evaluated prompt.",
                "turn_statuses": ["Evaluated prompt."],
                "uploaded_files": [p["name"] for p in self.uploaded_previews],
                "uploaded_images": [p for p in self.uploaded_previews if p.get("is_img")],
                "artifacts": [],
                "has_actions": True,
                "is_streaming": False,
                "stopped_by_user": False,
            })
        self.inputs = []
        self.uploaded_previews = []

    async def input_text(self, target_id: str, ref: str, text: str) -> dict:
        if ref == "ren-inp":
            cid = self._chat_id_from_url()
            if cid and not self.rename_fails:
                for c in self.chats:
                    if c["chat_id"] == cid:
                        c["title"] = text
                self.title = f"{text} - Claude"
            self.rename_input_open = False
        else:
            self.inputs.append(text)
        return {}

    async def press_key(self, target_id: str, key: str, ref: str | None = None) -> dict:
        if key == "Escape":
            self.menu_open = None
            self.delete_confirm_open = False
            self.rename_input_open = False
        elif key == "Enter" and not self.rename_input_open:
            self._submit_prompt()
        return {"key": key}

    async def set_input_files_by_selector(self, target_id: str, selector: str, files: list[str]) -> dict:
        self.selector_files.append((selector, list(files)))
        if not self.upload_should_fail:
            self.uploaded_previews = [
                {
                    "name": Path(f).name,
                    "is_img": Path(f).suffix.lower() in (".png", ".jpg", ".jpeg", ".gif", ".webp"),
                }
                for f in files
            ]
        return {}

    async def extract(self, target_id: str, expression: str) -> dict:
        if expression == "location.href":
            return {"value": self.url}
        if expression == "document.title":
            return {"value": self.title}
        if "innerText.slice(0, 2000)" in expression:
            return {"value": f"{self.url}\n{self.title}\n{self.body}"}
        if "innerText.slice(0, 500)" in expression:
            return {"value": self.body}
        if "chat-input-send" in expression:
            return {"value": bool(self.inputs or self.uploaded_previews)}
        if "el.select()" in expression:
            return {"value": True}
        if "__CLAUDE_ACCOUNT_PROBE__" in expression:
            return {"value": {
                "logged_in": self.logged_in,
                "account": self.account if self.logged_in else "",
                "plan": self.plan if self.logged_in else "",
                "model_label": f"Model: {self.active_model} {self.active_effort}",
                "incognito": "incognito" in self.url,
                "url": self.url,
                "chat_id": self._chat_id_from_url(),
                "has_textbox": self.logged_in,
            }}
        if "__CLAUDE_MODEL_MENU_PROBE__" in expression:
            if self.menu_open is None:
                return {"value": {"menu_open": False, "models": []}}
            return {"value": {
                "menu_open": True,
                "models": [
                    {**m, "selected": m["name"] == self.active_model, "available": not m["locked"], "submenu": False}
                    for m in self.primary_models
                ],
                "has_effort": True,
                "has_more_models": True,
            }}
        if "__CLAUDE_SUBMENU_PROBE__" in expression:
            if self.menu_open == "more_models":
                return {"value": [{**m, "selected": m["name"] == self.active_model, "available": not m["locked"], "submenu": True} for m in self.more_models]}
            if self.menu_open == "effort":
                return {"value": [{**e, "selected": e["name"] == self.active_effort, "available": not e["locked"], "submenu": True} for e in self.effort_levels]}
            return {"value": []}
        if "__CLAUDE_CHATS_PROBE__" in expression:
            cid = self._chat_id_from_url()
            return {"value": {
                "chats": [{**c, "href": f"/chat/{c['chat_id']}", "url": f"https://claude.ai/chat/{c['chat_id']}", "active": c["chat_id"] == cid} for c in self.chats],
                "source": "api",
            }}
        if "__CLAUDE_HYDRATION_STATE__" in expression:
            return {"value": {"ready": "complete", "has_input": True, "loading_visible": False}}
        if "__CLAUDE_STATUS_PROBE__" in expression:
            last = self.turns[-1] if self.turns else None
            return {"value": {
                "url": self.url,
                "title": self.title,
                "chat_id": self._chat_id_from_url(),
                "user_turns": len(self.turns),
                "assistant_turns": len(self.turns),
                "has_stop_button": self.stay_generating or bool(last and last.get("is_streaming")),
                "is_streaming": self.stay_generating or bool(last and last.get("is_streaming")),
                "has_turn_status": bool(last and last.get("turn_statuses")),
                "last_has_actions": bool(last and last.get("has_actions")),
                "stopped_by_user": bool(last and last.get("stopped_by_user")),
                "last_text": last.get("reply", "") if last else "",
                "error_signals": list(self.error_signals),
            }}
        if "__CLAUDE_TURNS_PROBE__" in expression:
            return {"value": {"chat_id": self._chat_id_from_url(), "title": self.title, "url": self.url, "turns": list(self.turns)}}
        if "__CLAUDE_UPLOAD_PREVIEW__" in expression:
            return {"value": {
                "ready_count": len(self.uploaded_previews),
                "img_ready": sum(1 for p in self.uploaded_previews if p.get("is_img")),
                "img_count": sum(1 for p in self.uploaded_previews if p.get("is_img")),
                "spinner_count": 1 if self.upload_spinner_stuck else 0,
                "file_names": [p["name"] for p in self.uploaded_previews],
                "upload_error": "file too large" if self.upload_should_fail else "",
            }}
        if "__CLAUDE_FILES_PROBE__" in expression:
            cid = self._chat_id_from_url()
            return {"value": {"chat_id": cid, "files": list(self.session_files_store.get(cid or "", [])), "sources": ["wiggle"]}}
        if "__CLAUDE_WIGGLE_DOWNLOAD__" in expression:
            return {"value": {"ok": True, "status": 200, "b64": base64.b64encode(self.wiggle_bytes).decode(), "len": len(self.wiggle_bytes)}}
        return {"value": None}

    async def cleanup(self) -> dict:
        return {}

    async def close(self) -> None:
        pass


@pytest.fixture(autouse=True)
def _isolate_test_cache(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / ".cache"))


def _run_cli(argv: list[str], *, session: FakeClaudeSession | None = None, control: FakeControl | None = None):
    ctl = control or (session.control if session else FakeControl())
    sess = session or FakeClaudeSession(ctl)
    code = asyncio.run(run_site_command(argv, session_factory=lambda **_: sess, control_factory=lambda base_url="": ctl))
    return code, sess, ctl


def test_claude_registered_in_registry_and_schema(capsys: pytest.CaptureFixture[str]) -> None:
    registry = load_registry(include_env=False)
    adapter = registry.require("claude")
    assert adapter.network_policy == "overseas_proxy"
    assert set(adapter.aliases) == {"claude_ai", "anthropic_claude"}
    assert registry.require("claude_ai") is adapter
    assert registry.require("anthropic_claude") is adapter
    assert adapter.extra.get("concurrent_sessions") is True

    code = asyncio.run(run_site_command(["schema", "claude"]))
    payload = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    actions = {a["name"]: a for a in payload["data"]["actions"]}
    expected = {
        "status", "models", "tabs", "close-tab", "new-chat", "chats", "select-chat",
        "rename-chat", "pin-chat", "delete-chat", "chat-status", "send", "stop",
        "reply", "send-image", "send-file", "files", "download-file",
    }
    assert set(actions) == expected
    assert actions["select-chat"]["params_schema"]["required"] == ["chat"]
    assert actions["rename-chat"]["params_schema"]["required"] == ["title"]
    assert actions["send"]["params_schema"]["required"] == ["prompt"]
    assert actions["download-file"]["params_schema"]["required"] == ["out"]
    for w in ("send", "send-image", "send-file", "stop", "rename-chat", "pin-chat", "delete-chat"):
        assert actions[w]["level"] == "write"
    for r in ("status", "models", "tabs", "close-tab", "new-chat", "chats", "select-chat", "chat-status", "reply", "files", "download-file"):
        assert actions[r]["level"] == "read"


def test_claude_gates_profile_network_and_confirm(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    code, _, _ = _run_cli(["claude", "status"])
    assert code == 1 and json.loads(capsys.readouterr().out)["error"]["code"] == "profile_required"

    code, _, _ = _run_cli(["claude", "status", "--profile", "#1"], control=FakeControl(has_proxy=False))
    assert code == 1 and json.loads(capsys.readouterr().out)["error"]["code"] == "network_policy_mismatch"

    for argv in (
        ["claude", "send", "--profile", "p", "--prompt", "hi"],
        ["claude", "send-image", "--profile", "p", "--image", str(tmp_path / "a.png")],
        ["claude", "send-file", "--profile", "p", "--file", str(tmp_path / "a.txt")],
        ["claude", "stop", "--profile", "p"],
        ["claude", "rename-chat", "--profile", "p", "--title", "New"],
        ["claude", "pin-chat", "--profile", "p"],
        ["claude", "delete-chat", "--profile", "p"],
    ):
        code, _, _ = _run_cli(argv)
        assert code == 1 and json.loads(capsys.readouterr().out)["error"]["code"] == "confirmation_required", argv


def test_claude_parsers_and_status_classifier() -> None:
    from cbrowser.agent_executor.sites.claude_probes import (
        classify_chat_status,
        classify_claude_error,
        extract_chat_id,
        parse_model_effort_label,
    )

    assert extract_chat_id("https://claude.ai/chat/d6e61efe-45ba-3a95-95ca-82c2e7fcee56") == "d6e61efe-45ba-3a95-95ca-82c2e7fcee56"
    assert extract_chat_id("d6e61efe-45ba-3a95-95ca-82c2e7fcee56") == "d6e61efe-45ba-3a95-95ca-82c2e7fcee56"
    assert extract_chat_id("https://claude.ai/new") is None
    assert extract_chat_id("My 2026-12-17 note") is None

    assert parse_model_effort_label("Model: Sonnet 5.5 Extra") == ("Sonnet 5.5", "Extra")
    assert parse_model_effort_label("Haiku 5.5\nLow") == ("Haiku 5.5", "Low")

    assert classify_claude_error("429 Too many requests") == "risk_rejected"
    assert classify_claude_error("You reached your limit; upgrade to Pro") == "quota_exceeded"
    assert classify_claude_error("Acceptable Use Policy violation") == "safety_rejected"
    assert classify_claude_error("File too large to upload") == "upload_failed"
    assert classify_claude_error("Unexpected failure") == "generation_failed"

    assert classify_chat_status({"user_turns": 0, "assistant_turns": 0})["state"] == "idle"
    assert classify_chat_status({"user_turns": 1, "assistant_turns": 1, "is_streaming": True})["state"] == "generating"
    assert classify_chat_status({"user_turns": 1, "assistant_turns": 1, "stopped_by_user": True, "last_has_actions": False})["state"] == "completed"
    err = classify_chat_status({"user_turns": 1, "assistant_turns": 1, "error_signals": [{"source": "alert", "text": "rate limit"}]})
    assert err["state"] == "error" and err["error_code"] == "risk_rejected"


def test_status_models_locked_and_login_wall(capsys: pytest.CaptureFixture[str]) -> None:
    sess = FakeClaudeSession()
    code, _, _ = _run_cli(["claude", "status", "--profile", "p"], session=sess)
    out = json.loads(capsys.readouterr().out)
    assert code == 0
    assert out["data"]["plan"] == "Free"
    assert out["data"]["active_model"] == "Sonnet 5.5"
    assert out["data"]["active_effort"] == "Extra"

    code, _, _ = _run_cli(["claude", "models", "--profile", "p"], session=sess)
    out = json.loads(capsys.readouterr().out)
    assert code == 0
    names = [m["name"] for m in out["data"]["models"]]
    assert "Sonnet 5" in names and "Opus 5.5" in names
    assert [e["name"] for e in out["data"]["effort_levels"]] == ["Low", "Medium", "High", "Extra", "Max"]

    # Selecting locked paid model fails cleanly with mode_locked
    code, _, _ = _run_cli(["claude", "new-chat", "--profile", "p", "--model", "Opus 5.5"], session=sess)
    assert code == 1 and json.loads(capsys.readouterr().out)["error"]["code"] == "mode_locked"

    # Logged-out raises risk_blocked
    sess_out = FakeClaudeSession()
    sess_out.logged_in = False
    code, _, _ = _run_cli(["claude", "status", "--profile", "p"], session=sess_out)
    assert code == 1 and json.loads(capsys.readouterr().out)["error"]["code"] == "risk_blocked"


def test_new_chat_chats_select_rename_pin_and_delete(capsys: pytest.CaptureFixture[str]) -> None:
    sess = FakeClaudeSession()
    code, _, _ = _run_cli(
        ["claude", "new-chat", "--profile", "p", "--incognito", "--mode", "Haiku 5.5 Low"],
        session=sess,
    )
    out = json.loads(capsys.readouterr().out)
    assert code == 0
    assert out["data"]["incognito"] is True
    assert out["data"]["model"] == "Haiku 5.5"
    assert out["data"]["effort"] == "Low"

    code, _, _ = _run_cli(["claude", "new-chat", "--profile", "p", "--temp"], session=sess)
    assert code == 0 and json.loads(capsys.readouterr().out)["data"]["incognito"] is True

    code, _, _ = _run_cli(["claude", "chats", "--profile", "p", "--limit", "2"], session=sess)
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and len(out["data"]["chats"]) == 2

    code, _, _ = _run_cli(["claude", "chats", "--profile", "p", "--query", "Pinned"], session=sess)
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["data"]["count"] == 1 and out["data"]["chats"][0]["pinned"] is True

    code, _, _ = _run_cli(["claude", "select-chat", "--profile", "p", "--chat", "Duplicate Topic"], session=sess)
    assert code == 1 and json.loads(capsys.readouterr().out)["error"]["code"] == "ambiguous_chat"

    code, _, _ = _run_cli(["claude", "select-chat", "--profile", "p", "--chat", "Unknown XYZ"], session=sess)
    assert code == 1 and json.loads(capsys.readouterr().out)["error"]["code"] == "target_not_found"

    code, _, _ = _run_cli(["claude", "select-chat", "--profile", "p", "--chat", "Python Tips"], session=sess)
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["data"]["chat_id"] == "22222222-2222-2222-2222-222222222222"

    code, _, _ = _run_cli(["claude", "rename-chat", "--profile", "p", "--confirm", "--title", "Python Mastery"], session=sess)
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["data"]["title"] == "Python Mastery"

    code, _, _ = _run_cli(["claude", "pin-chat", "--profile", "p", "--confirm"], session=sess)
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["data"]["pinned"] is True and out["data"]["changed"] is True

    code, _, _ = _run_cli(["claude", "pin-chat", "--profile", "p", "--confirm", "--unpin"], session=sess)
    assert code == 0 and json.loads(capsys.readouterr().out)["data"]["pinned"] is False

    sess_pin_fail = FakeClaudeSession()
    sess_pin_fail.pin_fails = True
    code, _, _ = _run_cli(
        ["claude", "pin-chat", "--profile", "p", "--confirm", "--chat", "Python Tips", "--wait-timeout", "0.1"],
        session=sess_pin_fail,
    )
    assert code == 1 and json.loads(capsys.readouterr().out)["error"]["code"] == "verification_failed"

    code, _, _ = _run_cli(["claude", "delete-chat", "--profile", "p", "--confirm"], session=sess)
    assert code == 0 and json.loads(capsys.readouterr().out)["data"]["deleted"] is True


def test_send_stop_reply_and_timeout_no_retry(capsys: pytest.CaptureFixture[str]) -> None:
    sess = FakeClaudeSession()
    code, _, _ = _run_cli(["claude", "new-chat", "--profile", "p"], session=sess)
    assert code == 0 and json.loads(capsys.readouterr().out)["ok"] is True

    code, _, _ = _run_cli(["claude", "chat-status", "--profile", "p"], session=sess)
    assert code == 0 and json.loads(capsys.readouterr().out)["data"]["state"] == "idle"

    sess.stay_generating = True
    prompt = "Line1\nLine2 verbatim"
    code, _, _ = _run_cli(
        ["claude", "send", "--profile", "p", "--confirm", "--prompt", prompt, "--no-wait"],
        session=sess,
    )
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["data"]["state"] == "generating" and out["data"]["user_prompt"] == prompt

    code, _, _ = _run_cli(["claude", "chat-status", "--profile", "p"], session=sess)
    st_gen = json.loads(capsys.readouterr().out)["data"]
    assert code == 0 and st_gen["state"] == "generating" and st_gen["has_stop_button"] is True

    code, _, _ = _run_cli(["claude", "stop", "--profile", "p", "--confirm"], session=sess)
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["data"]["stopped"] is True and out["data"]["stopped_by_user"] is True

    code, _, _ = _run_cli(["claude", "chat-status", "--profile", "p"], session=sess)
    assert code == 0 and json.loads(capsys.readouterr().out)["data"]["state"] == "completed"

    code, _, _ = _run_cli(["claude", "reply", "--profile", "p", "--all"], session=sess)
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["data"]["stopped_by_user"] is True and len(out["data"]["turns"]) == 1
    assert out["data"]["turns"][0]["user_prompt"] == prompt

    # Stored chat turn verification (user_prompt / reply / thinking / turn_statuses) + --wait + error fields
    sess.chat_store["22222222-2222-2222-2222-222222222222"][0]["uploaded_files"] = ["in.txt"]
    sess.chat_store["22222222-2222-2222-2222-222222222222"][0]["artifacts"] = [{"label": "View Out", "text": "Out"}]
    code, _, _ = _run_cli(
        ["claude", "reply", "--profile", "p", "--chat", "22222222-2222-2222-2222-222222222222", "--turn", "0", "--wait"],
        session=sess,
    )
    out = json.loads(capsys.readouterr().out)
    assert code == 0
    assert out["data"]["user_prompt"] == "How to sort?"
    assert out["data"]["reply"] == "Use sorted(items)."
    assert out["data"]["thinking"] == "Choosing concise answer."
    assert out["data"]["turn_statuses"] == ["Choosing concise answer."]
    assert out["data"]["uploaded_files"] == ["in.txt"]
    assert out["data"]["artifacts"][0]["label"] == "View Out"

    sess.error_signals = [{"source": "failed-send-status-region", "text": "429 Too many requests"}]
    code, _, _ = _run_cli(
        ["claude", "chat-status", "--profile", "p", "--chat", "22222222-2222-2222-2222-222222222222"],
        session=sess,
    )
    err_st = json.loads(capsys.readouterr().out)["data"]
    assert code == 0 and err_st["state"] == "error" and err_st["error_code"] == "risk_rejected"
    assert "429" in err_st["error_message"]

    code, _, _ = _run_cli(["claude", "reply", "--profile", "p"], session=sess)
    err_rep = json.loads(capsys.readouterr().out)["data"]
    assert code == 0 and err_rep["state"] == "error" and err_rep["error_code"] == "risk_rejected"
    assert "429" in err_rep["error_message"]

    # Sync send timeout raises submitted_outcome_unknown without auto-retry
    sess2 = FakeClaudeSession()
    sess2.stay_generating = True
    code, _, _ = _run_cli(
        ["claude", "send", "--profile", "p", "--confirm", "--prompt", "hi", "--wait-timeout", "0.05"],
        session=sess2,
    )
    out = json.loads(capsys.readouterr().out)
    assert code == 1 and out["error"]["code"] == "submitted_outcome_unknown"
    assert len(sess2.turns) == 1


def test_send_image_send_file_and_files_download(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    img = tmp_path / "split.png"
    img.write_bytes(_png_bytes())
    txt_file = tmp_path / "notes.txt"
    txt_file.write_text("hello world\n", encoding="utf-8")

    # send-image rejects non-image
    code, _, _ = _run_cli(["claude", "send-image", "--profile", "p", "--confirm", "--image", str(txt_file)])
    assert code == 1 and json.loads(capsys.readouterr().out)["error"]["code"] == "invalid_params"

    sess = FakeClaudeSession()
    code, _, ctl = _run_cli(
        ["claude", "send-image", "--profile", "p", "--confirm", "--image", str(img), "--prompt", "Describe"],
        session=sess,
        control=sess.control,
    )
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["data"]["uploaded_count"] == 1
    assert "file-upload" in sess.selector_files[0][0]

    code, _, ctl2 = _run_cli(
        ["claude", "send-file", "--profile", "p", "--confirm", "--file", str(txt_file), "--prompt", "Summarize"],
        session=sess,
        control=sess.control,
    )
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["data"]["uploaded_count"] == 1 and len(ctl2.pushed) == 2

    # files & download-file via /exchange/downloads
    code, _, _ = _run_cli(
        ["claude", "files", "--profile", "p", "--chat", "22222222-2222-2222-2222-222222222222"],
        session=sess,
    )
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["data"]["count"] == 1 and out["data"]["files"][0]["name"] == "hello_probe.py"

    dl_dest = tmp_path / "out" / "hello_probe.py"
    code, _, _ = _run_cli(
        ["claude", "download-file", "--profile", "p", "--chat", "22222222-2222-2222-2222-222222222222", "--out", str(dl_dest)],
        session=sess,
        control=sess.control,
    )
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and dl_dest.is_file() and out["data"]["via"] == "exchange_downloads"

    # wiggle API fallback when no UI download triggers
    sess.wiggle_fallback_only = True
    dl_dest2 = tmp_path / "out" / "fallback.py"
    code, _, _ = _run_cli(
        ["claude", "download-file", "--profile", "p", "--chat", "22222222-2222-2222-2222-222222222222", "--out", str(dl_dest2)],
        session=sess,
        control=sess.control,
    )
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and dl_dest2.read_bytes() == sess.wiggle_bytes and out["data"]["via"] == "wiggle_api"


def test_tabs_close_tab_and_concurrent_workers(capsys: pytest.CaptureFixture[str]) -> None:
    class MultiTabClaudeSession(FakeClaudeSession):
        def __init__(self, control: FakeControl | None = None) -> None:
            super().__init__(control)
            self.tab_urls = {"user-tab": "https://claude.ai/chat/22222222-2222-2222-2222-222222222222"}
            self.cleanable = {"user-tab": False}
            self.seq = 0
            self.active_target_id = "user-tab"
            self.url = self.tab_urls["user-tab"]

        async def list_targets(self) -> list[dict]:
            return [
                {"target_id": tid, "url": u, "title": "Claude", "cleanable": self.cleanable.get(tid, False)}
                for tid, u in self.tab_urls.items()
            ]

        async def new_page(self, url: str | None = None) -> dict:
            self.seq += 1
            tid = f"agent-tab-{self.seq}"
            self.tab_urls[tid] = url or "https://claude.ai/new"
            self.cleanable[tid] = True
            self.active_target_id = tid
            self.url = self.tab_urls[tid]
            self.turns = []
            return {"target_id": tid}

        async def adopt(self, target_id: str) -> dict:
            self.active_target_id = target_id
            self.url = self.tab_urls.get(target_id, self.url)
            cid = self._chat_id_from_url()
            self.turns = [dict(t) for t in self.chat_store.get(cid or "", [])]
            return {"target_id": target_id}

        async def close_target(self, target_id: str) -> dict:
            if target_id not in self.tab_urls:
                return {"closed": False, "target_id": target_id, "reason": "not_found"}
            if len(self.tab_urls) <= 1:
                return {"closed": False, "target_id": target_id, "reason": "last_tab_protected"}
            if not self.cleanable.get(target_id):
                return {"closed": False, "target_id": target_id, "reason": "user_tab_protected"}
            del self.tab_urls[target_id]
            return {"closed": True, "target_id": target_id}

    sess = MultiTabClaudeSession()
    # select-chat reuses already open tab without opening a new tab or disrupting generating tab
    code, _, _ = _run_cli(["claude", "new-chat", "--profile", "p", "--new-tab"], session=sess)
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["data"]["target_id"] == "agent-tab-1"

    code, _, _ = _run_cli(
        ["claude", "select-chat", "--profile", "p", "--chat", "22222222-2222-2222-2222-222222222222"],
        session=sess,
    )
    sel_out = json.loads(capsys.readouterr().out)
    assert code == 0 and sel_out["data"]["target_id"] == "user-tab"

    # Re-focus agent-tab-1 as generating and select user-tab without disrupting agent-tab-1
    sess.tab_urls["agent-tab-1"] = "https://claude.ai/chat/11111111-1111-1111-1111-111111111111"
    sess.active_target_id = "agent-tab-1"
    sess.url = sess.tab_urls["agent-tab-1"]
    sess.stay_generating = True
    code, _, _ = _run_cli(["claude", "select-chat", "--profile", "p", "--chat", "22222222-2222-2222-2222-222222222222"], session=sess)
    assert code == 0 and json.loads(capsys.readouterr().out)["data"]["target_id"] == "user-tab"
    assert sess.tab_urls["agent-tab-1"] == "https://claude.ai/chat/11111111-1111-1111-1111-111111111111"
    sess.stay_generating = False

    code, _, _ = _run_cli(["claude", "tabs", "--profile", "p"], session=sess)
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["data"]["claude_count"] == 2

    code, _, _ = _run_cli(["claude", "close-tab", "--profile", "p", "--target", "user-tab"], session=sess)
    assert code == 1 and json.loads(capsys.readouterr().out)["error"]["code"] == "tab_protected"

    code, _, _ = _run_cli(["claude", "close-tab", "--profile", "p", "--chat", "11111111-1111-1111-1111-111111111111"], session=sess)
    assert code == 0 and json.loads(capsys.readouterr().out)["data"]["closed"] is True

    # Last remaining tab is also protected even if marked cleanable
    sess.cleanable["user-tab"] = True
    code, _, _ = _run_cli(["claude", "close-tab", "--profile", "p", "--target", "user-tab"], session=sess)
    assert code == 1 and json.loads(capsys.readouterr().out)["error"]["code"] == "tab_protected"


def test_more_models_send_attachments_and_error_edges(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    # Selecting model from More models submenu (Sonnet 5)
    sess = FakeClaudeSession()
    code, _, _ = _run_cli(["claude", "new-chat", "--profile", "p", "--model", "Sonnet 5", "--effort", "High"], session=sess)
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["data"]["model"] == "Sonnet 5" and out["data"]["effort"] == "High"

    # send with --file + --image together
    img = tmp_path / "pic.png"
    img.write_bytes(_png_bytes())
    doc = tmp_path / "spec.md"
    doc.write_text("# spec\n", encoding="utf-8")
    code, _, ctl = _run_cli(
        ["claude", "send", "--profile", "p", "--confirm", "--prompt", "Read both", "--image", str(img), "--file", str(doc)],
        session=sess,
        control=sess.control,
    )
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["data"]["uploaded_count"] == 2 and len(ctl.pushed) == 2

    # send-file rejects empty file and upload failure/stuck timeout
    empty = tmp_path / "empty.txt"
    empty.write_bytes(b"")
    code, _, _ = _run_cli(["claude", "send-file", "--profile", "p", "--confirm", "--file", str(empty)])
    assert code == 1 and json.loads(capsys.readouterr().out)["error"]["code"] == "invalid_params"

    sess_stuck = FakeClaudeSession()
    sess_stuck.upload_spinner_stuck = True
    code, _, _ = _run_cli(
        ["claude", "send-file", "--profile", "p", "--confirm", "--file", str(doc), "--wait-timeout", "0.05"],
        session=sess_stuck,
    )
    assert code == 1 and json.loads(capsys.readouterr().out)["error"]["code"] == "upload_failed"

    # rename-chat / delete-chat verification failures
    sess_fail = FakeClaudeSession()
    sess_fail.rename_fails = True
    code, _, _ = _run_cli(
        ["claude", "rename-chat", "--profile", "p", "--confirm", "--chat", "Python Tips", "--title", "FailTitle", "--wait-timeout", "0.1"],
        session=sess_fail,
    )
    assert code == 1 and json.loads(capsys.readouterr().out)["error"]["code"] == "verification_failed"

    sess_del_fail = FakeClaudeSession()
    sess_del_fail.delete_fails = True
    code, _, _ = _run_cli(
        ["claude", "delete-chat", "--profile", "p", "--confirm", "--chat", "Python Tips", "--wait-timeout", "0.1"],
        session=sess_del_fail,
    )
    assert code == 1 and json.loads(capsys.readouterr().out)["error"]["code"] == "verification_failed"

    # download-file validation: directory target, out-of-range index, bad image bytes
    out_dir = tmp_path / "existing_dir"
    out_dir.mkdir()
    code, _, _ = _run_cli(
        ["claude", "download-file", "--profile", "p", "--chat", "22222222-2222-2222-2222-222222222222", "--out", str(out_dir)],
        session=sess,
    )
    assert code == 1 and json.loads(capsys.readouterr().out)["error"]["code"] == "invalid_params"

    code, _, _ = _run_cli(
        ["claude", "download-file", "--profile", "p", "--chat", "22222222-2222-2222-2222-222222222222", "--index", "9", "--out", str(tmp_path / "x.py")],
        session=sess,
    )
    assert code == 1 and json.loads(capsys.readouterr().out)["error"]["code"] == "invalid_params"

    bad_img_ctl = FakeControl()
    bad_img_ctl.download_payload = b"<html>not an image</html>"
    sess_bad = FakeClaudeSession(bad_img_ctl)
    sess_bad.session_files_store["22222222-2222-2222-2222-222222222222"] = [
        {"name": "chart.png", "path": "/mnt/user-data/outputs/chart.png", "kind": "output", "source": "wiggle"}
    ]
    bad_out = tmp_path / "bad.png"
    code, _, _ = _run_cli(
        ["claude", "download-file", "--profile", "p", "--chat", "22222222-2222-2222-2222-222222222222", "--out", str(bad_out)],
        session=sess_bad,
        control=bad_img_ctl,
    )
    assert code == 1 and json.loads(capsys.readouterr().out)["error"]["code"] == "download_failed"
    assert not bad_out.exists()

    # Empty chat reply raises target_not_found
    sess_empty = FakeClaudeSession()
    code, _, _ = _run_cli(["claude", "reply", "--profile", "p"], session=sess_empty)
    assert code == 1 and json.loads(capsys.readouterr().out)["error"]["code"] == "target_not_found"

    # Transient SessionError(error_code="ref_stale", "node was replaced (signature changed)") retries cleanly
    class _StaleOnceError(Exception):
        def __init__(self) -> None:
            super().__init__("node was replaced (signature changed); snapshot again")
            self.error_code = "ref_stale"

    class _StaleDeleteSession(FakeClaudeSession):
        def __init__(self) -> None:
            super().__init__()
            self.raised_once = False

        async def click(self, target_id: str, ref: str) -> dict:
            if ref == "dlg-del" and not self.raised_once:
                self.raised_once = True
                raise _StaleOnceError()
            return await super().click(target_id, ref)

    sess_stale = _StaleDeleteSession()
    code, _, _ = _run_cli(
        ["claude", "delete-chat", "--profile", "p", "--confirm", "--chat", "Python Tips"],
        session=sess_stale,
    )
    assert code == 0 and json.loads(capsys.readouterr().out)["data"]["deleted"] is True
    assert sess_stale.raised_once is True


def test_claude_concurrent_multi_tab_parallel_wait(capsys: pytest.CaptureFixture[str]) -> None:
    """Concurrent Claude workers share ProfileLock and poll streaming tabs in parallel."""

    class ParallelTabSession(FakeClaudeSession):
        def __init__(self, control: FakeControl | None = None) -> None:
            super().__init__(control)
            self.tabs: dict[str, dict[str, Any]] = {}
            self.seq = 0
            self.active_waits = 0
            self.peak_waits = 0

        async def list_targets(self) -> list[dict]:
            return [
                {"target_id": tid, "url": st["url"], "title": "Claude", "cleanable": True, "active": tid == self.active_target_id}
                for tid, st in self.tabs.items()
            ]

        async def new_page(self, url: str | None = None) -> dict:
            self.seq += 1
            tid = f"p-tab-{self.seq}"
            self.tabs[tid] = {"url": url or "https://claude.ai/new", "turns": [], "inputs": [], "polls": 0, "model": "Sonnet 5.5", "effort": "Extra"}
            self.active_target_id = tid
            return {"target_id": tid}

        async def adopt(self, target_id: str) -> dict:
            self.active_target_id = target_id
            return {"target_id": target_id}

        async def navigate(self, target_id: str, url: str) -> dict:
            self.tabs[target_id]["url"] = url
            return {}

        async def snapshot(self, target_id: str) -> dict:
            return {
                "target_id": target_id,
                "nodes": [
                    _node("tb-1", "textbox", "Write your prompt to Claude", tag="DIV", attrs={"data-testid": "chat-input"}),
                    _node("send-1", "button", "Send message", attrs={"data-testid": "chat-input-send"}),
                ],
            }

        async def click(self, target_id: str, ref: str) -> dict:
            st = self.tabs[target_id]
            if ref == "send-1":
                prompt = st["inputs"][-1] if st["inputs"] else ""
                st["inputs"] = []
                st["url"] = f"https://claude.ai/chat/00000000-0000-0000-0000-00000000000{target_id[-1]}"
                st["turns"].append({"user_prompt": prompt, "reply": f"[{target_id}] {prompt}", "thinking": "", "turn_statuses": [], "artifacts": [], "has_actions": False, "is_streaming": True, "stopped_by_user": False})
                st["polls"] = 6
            return {"x": 1, "y": 1}

        async def input_text(self, target_id: str, ref: str, text: str) -> dict:
            self.tabs[target_id]["inputs"].append(text)
            return {}

        async def extract(self, target_id: str, expression: str) -> dict:
            st = self.tabs[target_id]
            if expression == "location.href":
                return {"value": st["url"]}
            if expression == "document.title":
                return {"value": "Claude"}
            if "chat-input-send" in expression:
                return {"value": bool(st["inputs"])}
            if "__CLAUDE_ACCOUNT_PROBE__" in expression:
                return {"value": {"logged_in": True, "account": "A", "plan": "Free", "model_label": f"Model: {st['model']} {st['effort']}", "incognito": False, "url": st["url"], "chat_id": self._cid_of(st["url"]), "has_textbox": True}}
            if "__CLAUDE_STATUS_PROBE__" in expression:
                if st["polls"] > 0:
                    if st["polls"] == 6:
                        self.active_waits += 1
                        self.peak_waits = max(self.peak_waits, self.active_waits)
                    st["polls"] -= 1
                    if st["polls"] == 0:
                        self.active_waits = max(0, self.active_waits - 1)
                        st["turns"][-1]["is_streaming"] = False
                        st["turns"][-1]["has_actions"] = True
                generating = st["polls"] > 0
                return {"value": {"url": st["url"], "title": "Claude", "chat_id": self._cid_of(st["url"]), "user_turns": len(st["turns"]), "assistant_turns": len(st["turns"]), "has_stop_button": generating, "is_streaming": generating, "has_turn_status": False, "last_has_actions": not generating and bool(st["turns"]), "stopped_by_user": False, "last_text": st["turns"][-1]["reply"] if st["turns"] else "", "error_signals": []}}
            if "__CLAUDE_TURNS_PROBE__" in expression:
                return {"value": {"chat_id": self._cid_of(st["url"]), "title": "Claude", "url": st["url"], "turns": list(st["turns"])}}
            return {"value": None}

        @staticmethod
        def _cid_of(url: str) -> str | None:
            return url.split("/chat/", 1)[1] if "/chat/" in url else None

    sess = ParallelTabSession()
    ctl = sess.control

    async def _run_two() -> list[dict[str, Any]]:
        async def _send_one(prompt: str) -> None:
            code = await run_site_command(
                ["claude", "send", "--profile", "p", "--confirm", "--new-chat", "--new-tab", "--prompt", prompt],
                session_factory=lambda **kw: sess,
                control_factory=lambda **kw: ctl,
            )
            assert code == 0

        await asyncio.gather(_send_one("Task Alpha"), _send_one("Task Beta"))
        lines = [ln for ln in capsys.readouterr().out.strip().splitlines() if ln.strip()]
        return [json.loads(ln) for ln in lines]

    outs = asyncio.run(_run_two())
    assert len(outs) == 2
    assert sess.peak_waits >= 2
    assert {o["data"]["target_id"] for o in outs} == {"p-tab-1", "p-tab-2"}
    replies = {o["data"]["reply"] for o in outs}
    assert any("Task Alpha" in r for r in replies) and any("Task Beta" in r for r in replies)
