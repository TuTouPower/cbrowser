"""t0402: Google Gemini web site adapter (chat, image upload, image generation)."""

from __future__ import annotations

import asyncio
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


def _jpeg_bytes(width: int = 2048, height: int = 2048) -> bytes:
    sof0 = struct.pack(">BHHB", 8, height, width, 3) + b"\x01\x11\x00\x02\x11\x01\x03\x11\x01"
    return b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xc0" + struct.pack(">H", len(sof0) + 2) + sof0 + b"\xff\xd9"


def _node(ref: str, role: str, name: str, tag: str = "BUTTON", attrs: dict | None = None) -> dict:
    return {"ref": ref, "role": role, "name": name, "tag": tag, "attrs": attrs or {}}


class FakeControl:
    def __init__(self, *, has_proxy: bool = True, profile_id: str | None = None) -> None:
        self.profile_id = profile_id or f"fake-gem-{uuid.uuid4().hex[:8]}"
        self.has_proxy = has_proxy
        self.pushed: list[tuple[str, str]] = []
        self.downloads: list[dict[str, Any]] = []
        self.download_payload: bytes = _jpeg_bytes(1024, 768)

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


class FakeSession:
    """Stateful fake ExecutorSession mirroring the Gemini Web DOM contract (d0066)."""

    def __init__(self, control: FakeControl | None = None) -> None:
        self.control = control or FakeControl()
        self.profile_id = self.control.profile_id
        self.runtime_instance_id = "rt-gem-1"
        self.active_target_id: str | None = None
        self.url = "about:blank"
        self.title = "Google Gemini"
        self.body = ""
        self.logged_in = True
        self.account = "Test User (user@example.com)"
        self.plan = "Pro"
        self.active_mode = "自动"
        self.active_mode_id = "8c46e95b1a07cecc"
        self.modes = [
            {"id": "8c46e95b1a07cecc", "name": "自动", "description": "根据需求调整回答", "locked": False},
            {"id": "56fdd199312815e2", "name": "日常帮助", "description": "4 Hydrogen", "locked": False},
            {"id": "e6fa609c3fa255c0", "name": "更深入的分析", "description": "4 Neon", "locked": False},
            {"id": "upsell_MODE_CATEGORY_ULTRA", "name": "代码和复杂工作", "description": "4 Carbon", "locked": True},
        ]
        self.sidebar_chats = [
            {"chat_id": "aaaa1111bbbb2222", "title": "Pinned Research", "href": "/app/aaaa1111bbbb2222", "pinned": True},
            {"chat_id": "cccc3333dddd4444", "title": "Python Tips", "href": "/app/cccc3333dddd4444", "pinned": False},
            {"chat_id": "eeee5555ffff6666", "title": "Duplicate Topic", "href": "/app/eeee5555ffff6666", "pinned": False},
            {"chat_id": "7777888899990000", "title": "Duplicate Topic", "href": "/app/7777888899990000", "pinned": False},
        ]
        self.more_chats = [
            {"chat_id": "1111222233334444", "title": "Archived History Chat", "href": "/app/1111222233334444", "pinned": False},
        ]
        self.scrolled_sidebar = False
        self.turns: list[dict[str, Any]] = []
        self.chat_store: dict[str, list[dict[str, Any]]] = {
            "cccc3333dddd4444": [
                {
                    "user_prompt": "How to reverse a list?",
                    "reply": "Use list.reverse() or slicing [::-1].",
                    "uploaded_images": [],
                    "generated_images": [],
                    "has_actions": True,
                }
            ]
        }
        self.status_queue: list[dict[str, Any]] = []
        self.error_signals: list[dict[str, str]] = []
        self.load_turn_error: str = ""
        self.has_image_create_tool = True
        self.image_tool_active = False
        self.uploaded_previews: list[dict[str, Any]] = []
        self.upload_spinner_count = 0
        self.upload_should_fail = False
        self.send_creates_image = True
        self.refusal_reply: str | None = None
        self.stay_generating = False
        self.inputs: list[str] = []
        self.clicked: list[str] = []
        self.selector_files: list[tuple[str, list[str]]] = []
        self.menu_open: str | None = None
        self.delete_confirm_open = False
        self.next_chat_id = "newchat1234567890"
        self.nodes: list[dict[str, Any]] = []
        # Review-driven knobs (t0402 round 1): delayed hydration/generation,
        # localized labels, DOM hint bridge, and slow/stuck upload previews.
        self.other_tool_active = False
        self.image_tool_label = "制作图片"
        self.delete_label = "删除"
        self.confirm_label = "删除"
        self.dom_hints: dict[str, dict[str, str]] = {}
        self.hydration_delay_polls = 0
        self.generating_polls = 0
        self.upload_spinner_polls = 0
        self.upload_spinner_stuck = False
        self.image_ready_delay_polls = 0
        self.image_never_ready = False
        self.delete_fails = False
        self.delete_keeps_url = False
        self.preview_poll_count = 0
        self._pending_turns: list[dict[str, Any]] | None = None
        self._hydration_remaining = 0
        self._upload_remaining = 0
        self._image_ready_remaining = 0

    def _visible_sidebar_chats(self) -> list[dict[str, Any]]:
        return list(self.sidebar_chats) + (list(self.more_chats) if self.scrolled_sidebar else [])

    def _chat_id_from_url(self) -> str | None:
        if "/app/" in self.url:
            part = self.url.split("/app/", 1)[1].split("?", 1)[0].strip("/")
            return part or None
        return None

    def _rebuild_nodes(self) -> None:
        nodes = [
            _node("tb-1", "textbox", "为 Gemini 输入提示", tag="DIV", attrs={"class": "ql-editor", "role": "textbox"}),
            _node("plus-1", "button", "上传和工具", attrs={"aria-label": "上传和工具", "data-icon": "plus"}),
            _node("mode-1", "button", f"打开模式选择器，当前模式为“{self.active_mode}”", attrs={"data-test-id": "bard-mode-menu-button"}),
            _node("temp-1", "button", "开启临时对话", attrs={"aria-label": "开启临时对话"}),
        ]
        if self.inputs or self.uploaded_previews:
            nodes.append(_node("send-1", "button", "发送", attrs={"aria-label": "发送", "data-icon": "arrow_upward"}))
        if self.image_tool_active:
            nodes.append(_node("tool-chip", "button", "取消选择“图片”", attrs={"aria-label": "取消选择“图片”"}))
        elif self.other_tool_active:
            nodes.append(_node("tool-chip-other", "button", "取消选择“深度研究”", attrs={"aria-label": "取消选择“深度研究”"}))
        if self.menu_open == "plus":
            if self.has_image_create_tool:
                nodes.append(_node("mi-img", "menuitemcheckbox", self.image_tool_label, tag="GEM-MENU-ITEM", attrs={"aria-checked": "true" if self.image_tool_active else "false"}))
            nodes.append(_node("mi-search", "menuitemcheckbox", "在 Google 上搜索", tag="GEM-MENU-ITEM", attrs={"aria-checked": "false"}))
        elif self.menu_open == "mode":
            for idx, m in enumerate(self.modes):
                nodes.append(
                    _node(
                        f"mode-opt-{idx}",
                        "menuitemradio",
                        f"{m['name']}\n{m['description']}",
                        tag="GEM-MENU-ITEM",
                        attrs={
                            "data-test-id": f"bard-mode-option-{m['id']}",
                            "aria-checked": "true" if m["name"] == self.active_mode else "false",
                        },
                    )
                )
        elif self.menu_open == "conv_more":
            nodes.append(_node("del-btn", "menuitem", self.delete_label, tag="GEM-MENU-ITEM", attrs={"data-test-id": "delete-button"}))
        if self.delete_confirm_open:
            nodes.append(_node("dlg-del", "button", self.confirm_label, attrs={"data-test-id": "confirm-button"}))
        if self._chat_id_from_url():
            nodes.append(_node("conv-more", "button", "打开对话操作菜单。", attrs={"aria-label": "打开对话操作菜单。"}))
        for t_idx, turn in enumerate(self.turns):
            for g_idx, g in enumerate(turn.get("generated_images", [])):
                if g.get("ready", True):
                    nodes.append(
                        _node(
                            f"dl-img-{t_idx}-{g_idx}",
                            "button",
                            "下载完整尺寸的图片",
                            attrs={"data-test-id": "download-generated-image-button", "aria-label": "下载完整尺寸的图片"},
                        )
                    )
        self.nodes = nodes

    async def list_targets(self) -> list[dict]:
        return [{"target_id": "t-gem-1", "url": self.url}] if self.active_target_id else []

    async def new_page(self, url: str | None = None) -> dict:
        self.active_target_id = "t-gem-1"
        if url:
            await self.navigate("t-gem-1", url)
        return {"target_id": "t-gem-1"}

    async def adopt(self, target_id: str) -> dict:
        self.active_target_id = target_id
        return {"target_id": target_id}

    async def navigate(self, target_id: str, url: str) -> dict:
        self.url = url
        self.menu_open = None
        self.delete_confirm_open = False
        self.image_tool_active = False
        self.uploaded_previews = []
        self.inputs = []
        cid = self._chat_id_from_url()
        loaded: list[dict[str, Any]] = []
        if cid:
            if cid in self.chat_store:
                loaded = [dict(t) for t in self.chat_store[cid]]
            elif any(c["chat_id"] == cid for c in (*self.sidebar_chats, *self.more_chats)):
                loaded = [{"user_prompt": "Hi", "reply": f"Loaded {cid}", "uploaded_images": [], "generated_images": [], "has_actions": True}]
        if cid and loaded and self.hydration_delay_polls > 0:
            self._pending_turns = loaded
            self._hydration_remaining = self.hydration_delay_polls
            self.turns = []
        else:
            self._pending_turns = None
            self._hydration_remaining = 0
            self.turns = loaded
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
        if ref == "plus-1":
            self.menu_open = "plus" if self.menu_open != "plus" else None
        elif ref == "mode-1":
            self.menu_open = "mode" if self.menu_open != "mode" else None
        elif ref == "mi-img":
            self.image_tool_active = not self.image_tool_active
            self.menu_open = None
        elif ref == "tool-chip":
            self.image_tool_active = False
        elif ref.startswith("mode-opt-"):
            idx = int(ref.split("-")[-1])
            chosen = self.modes[idx]
            self.active_mode = chosen["name"]
            self.active_mode_id = chosen["id"]
            self.menu_open = None
        elif ref == "conv-more":
            self.menu_open = "conv_more"
        elif ref == "del-btn":
            self.menu_open = None
            self.delete_confirm_open = True
        elif ref == "dlg-del":
            cid = self._chat_id_from_url()
            self.delete_confirm_open = False
            self.menu_open = None
            if self.delete_fails:
                pass  # Dialog closes but the conversation survives (verification must fail).
            elif self.delete_keeps_url:
                self.sidebar_chats = [c for c in self.sidebar_chats if c["chat_id"] != cid]
                self.more_chats = [c for c in self.more_chats if c["chat_id"] != cid]
                self.turns = []
            else:
                self.sidebar_chats = [c for c in self.sidebar_chats if c["chat_id"] != cid]
                self.more_chats = [c for c in self.more_chats if c["chat_id"] != cid]
                self.url = "https://gemini.google.com/app"
                self.turns = []
        elif ref == "send-1":
            self._submit_prompt()
        elif ref.startswith("dl-img-"):
            self.control.downloads.append(
                {
                    "artifact_id": f"art_{len(self.control.downloads) + 1}",
                    "name": f"Gemini_Generated_Image_{len(self.control.downloads) + 1}.jpeg",
                    "direction": "download",
                }
            )
        return {"x": 10, "y": 10}

    def _submit_prompt(self) -> None:
        prompt_text = self.inputs[-1] if self.inputs else ""
        if not self._chat_id_from_url():
            self.url = f"https://gemini.google.com/app/{self.next_chat_id}"
        if self.stay_generating:
            self.turns.append(
                {
                    "user_prompt": prompt_text,
                    "reply": "",
                    "uploaded_images": list(self.uploaded_previews),
                    "generated_images": [],
                    "has_actions": False,
                    "busy": True,
                }
            )
            self.status_queue.append(
                {
                    "has_stop_button": True,
                    "has_busy_markdown": True,
                    "last_has_actions": False,
                }
            )
            return
        gen_imgs = []
        reply_text = f"Echo: {prompt_text}"
        if self.refusal_reply is not None:
            reply_text = self.refusal_reply
        elif self.image_tool_active and self.send_creates_image:
            ready = not (self.image_never_ready or self.image_ready_delay_polls > 0)
            if self.image_ready_delay_polls > 0 and not self.image_never_ready:
                self._image_ready_remaining = self.image_ready_delay_polls
            gen_imgs = [{"index": 0, "alt": "AI generated", "width": 1024, "height": 768, "ready": ready, "has_download_button": True, "error": ""}]
            reply_text = ""
        self.turns.append(
            {
                "user_prompt": prompt_text,
                "reply": reply_text,
                "uploaded_images": list(self.uploaded_previews),
                "generated_images": gen_imgs,
                "has_actions": True,
                "busy": False,
            }
        )
        self.inputs = []
        self.uploaded_previews = []

    async def input_text(self, target_id: str, ref: str, text: str) -> dict:
        self.inputs.append(text)
        return {}

    async def press_key(self, target_id: str, key: str, ref: str | None = None) -> dict:
        if key == "Escape":
            self.menu_open = None
            self.delete_confirm_open = False
        elif key == "Enter":
            self._submit_prompt()
        return {"key": key}

    async def set_input_files_by_selector(self, target_id: str, selector: str, files: list[str]) -> dict:
        self.selector_files.append((selector, list(files)))
        if not self.upload_should_fail:
            slow = self.upload_spinner_polls > 0 or self.upload_spinner_stuck
            self._upload_remaining = self.upload_spinner_polls
            self.uploaded_previews = [
                {"src": f"blob:https://gemini.google.com/{i}", "width": 0 if slow else 128, "height": 0 if slow else 128, "alt": Path(f).name}
                for i, f in enumerate(files)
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
        if "hasItem" in expression:
            cid_now = self._chat_id_from_url()
            return {"value": {"url": self.url, "dlg": self.delete_confirm_open, "hasList": True, "hasItem": bool(cid_now) and any(c["chat_id"] == cid_now for c in self._visible_sidebar_chats())}}
        if expression.startswith("!!document.querySelector('conversations-list"):
            cid_now = self._chat_id_from_url()
            return {"value": bool(cid_now) and any(c["chat_id"] == cid_now for c in self._visible_sidebar_chats())}
        expr_norm = expression.replace('\\"', '"')
        for hint_key, hint_val in self.dom_hints.items():
            if hint_key in expr_norm:
                return {"value": dict(hint_val)}
        if "__GEMINI_HYDRATION_STATE__" in expression:
            return {"value": {"ready": "complete", "loading_visible": self._pending_turns is not None}}
        if "__GEMINI_STATUS_PROBE__" in expression:
            return {"value": self._build_status_payload()}
        if "__GEMINI_ACCOUNT_PROBE__" in expression:
            return {
                "value": {
                    "logged_in": self.logged_in,
                    "account": self.account if self.logged_in else "",
                    "plan": self.plan if self.logged_in else "",
                    "active_mode": self.active_mode,
                    "url": self.url,
                    "chat_id": self._chat_id_from_url(),
                    "has_textbox": self.logged_in,
                }
            }
        if "__GEMINI_MODES_PROBE__" in expression:
            return {
                "value": [
                    {
                        "id": m["id"],
                        "name": m["name"],
                        "description": m["description"],
                        "selected": m["name"] == self.active_mode,
                        "locked": m["locked"],
                        "available": not m["locked"],
                    }
                    for m in self.modes
                ]
            }
        if "__GEMINI_CHATS_PROBE__" in expression:
            rows = list(self.sidebar_chats) + (list(self.more_chats) if self.scrolled_sidebar else [])
            cid = self._chat_id_from_url()
            return {
                "value": {
                    "chats": [
                        {
                            "chat_id": c["chat_id"],
                            "title": c["title"],
                            "href": c["href"],
                            "url": f"https://gemini.google.com{c['href']}",
                            "pinned": c["pinned"],
                            "active": c["chat_id"] == cid,
                        }
                        for c in rows
                    ],
                    "scrolled_more": not self.scrolled_sidebar and bool(self.more_chats),
                }
            }
        if "__GEMINI_SCROLL_CHATS__" in expression:
            self.scrolled_sidebar = True
            return {"value": len(self.sidebar_chats) + len(self.more_chats)}
        if "__GEMINI_TURNS_PROBE__" in expression:
            if self._pending_turns is not None:
                if self._hydration_remaining > 0:
                    self._hydration_remaining -= 1
                    return {"value": {"chat_id": self._chat_id_from_url(), "title": self.title, "url": self.url, "turns": []}}
                self.turns = self._pending_turns
                self._pending_turns = None
            return {"value": {"chat_id": self._chat_id_from_url(), "title": self.title, "url": self.url, "turns": list(self.turns)}}
        if "__GEMINI_UPLOAD_PREVIEW__" in expression:
            self.preview_poll_count += 1
            if self.upload_spinner_stuck:
                spinner = 1
            elif self._upload_remaining > 0:
                self._upload_remaining -= 1
                if self._upload_remaining == 0:
                    for prev in self.uploaded_previews:
                        prev["width"] = 128
                        prev["height"] = 128
                    spinner = 0
                else:
                    spinner = 1
            else:
                spinner = self.upload_spinner_count
            return {
                "value": {
                    "ready_count": len([p for p in self.uploaded_previews if p.get("width", 0) > 0]),
                    "spinner_count": spinner,
                    "quota_error": "",
                }
            }
        if "__GEMINI_PLUS_MENU_ITEMS__" in expression:
            if self.menu_open != "plus":
                return {"value": []}
            items = [{"icon": "search", "text": "在 Google 上搜索", "checked": False}]
            if self.has_image_create_tool:
                items.insert(0, {"icon": "image_create", "text": self.image_tool_label, "checked": self.image_tool_active})
            return {"value": items}
        return {"value": None}

    def _build_status_payload(self) -> dict[str, Any]:
        queued = self.status_queue.pop(0) if self.status_queue else {}
        last = self.turns[-1] if self.turns else None
        gen_imgs = last.get("generated_images", []) if last else []
        if self._image_ready_remaining > 0:
            self._image_ready_remaining -= 1
            if self._image_ready_remaining == 0:
                for turn in self.turns:
                    for gen in turn.get("generated_images", []):
                        gen["ready"] = True
                self._rebuild_nodes()
        forced_gen = self.generating_polls > 0
        if forced_gen:
            self.generating_polls -= 1
        stop = queued.get("has_stop_button", self.stay_generating)
        busy = queued.get("has_busy_markdown", bool(last and last.get("busy")))
        actions = queued.get("last_has_actions", bool(last and last.get("has_actions")))
        if forced_gen:
            stop, busy, actions = True, True, False
        return {
            "url": self.url,
            "title": self.title,
            "chat_id": self._chat_id_from_url(),
            "user_turns": len(self.turns),
            "model_turns": len(self.turns) if not (queued.get("model_turns") == 0) else 0,
            "has_stop_button": stop,
            "has_busy_markdown": busy,
            "has_hidden_loading_animation": True,  # Always present at opacity:0 when idle (d0066)
            "last_has_actions": actions,
            "last_has_generated_image": bool(gen_imgs),
            "last_image_ready": bool(gen_imgs) and all(g.get("ready", True) for g in gen_imgs),
            "last_image_loading": bool(gen_imgs) and any(not g.get("ready", True) for g in gen_imgs),
            "last_text": last.get("reply", "") if last else "",
            "error_signals": (
                [{"source": ".load-turn-error", "text": self.load_turn_error}] if self.load_turn_error else []
            )
            + list(self.error_signals),
        }

    async def cleanup(self) -> dict:
        return {}

    async def close(self) -> None:
        pass


@pytest.fixture(autouse=True)
def _isolate_test_cache(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Keep profile serial locks and session state out of host ~/.cache under xdist."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / ".cache"))


def _run_cli(argv: list[str], *, session: FakeSession | None = None, control: FakeControl | None = None):
    if control is not None:
        ctl = control
    elif session is not None:
        ctl = session.control
    else:
        ctl = FakeControl()
    sess = session or FakeSession(ctl)

    def _ctl_factory(base_url: str = ""):
        return ctl

    def _sess_factory(**kw: Any):
        return sess

    code = asyncio.run(run_site_command(argv, session_factory=_sess_factory, control_factory=_ctl_factory))
    return code, sess, ctl


# ---------------------------------------------------------------------------
# Registration, schema & CLI safety gates
# ---------------------------------------------------------------------------


def test_gemini_registered_in_registry_and_schema(capsys: pytest.CaptureFixture[str]) -> None:
    registry = load_registry(include_env=False)
    adapter = registry.require("gemini")
    assert adapter.network_policy == "overseas_proxy"
    assert "google_gemini" in adapter.aliases
    assert registry.require("google_gemini") is adapter

    code = asyncio.run(run_site_command(["schema", "gemini"]))
    payload = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    actions = {a["name"]: a for a in payload["data"]["actions"]}
    expected_actions = {
        "status",
        "models",
        "tabs",
        "close-tab",
        "new-chat",
        "chats",
        "select-chat",
        "chat-status",
        "send",
        "reply",
        "send-image",
        "create-image",
        "download-image",
        "delete-chat",
    }
    assert set(actions) == expected_actions
    assert payload["data"]["aliases"] == ["google_gemini"]
    assert payload["data"]["network_policy"] == "overseas_proxy"
    assert actions["select-chat"]["params_schema"].get("required") == ["chat"]
    assert actions["send"]["params_schema"].get("required") == ["prompt"]
    assert actions["create-image"]["params_schema"].get("required") == ["prompt", "out"]
    assert actions["download-image"]["params_schema"].get("required") == ["out"]
    assert actions["send"]["params_schema"]["properties"]["prompt"]["type"] == "string"
    assert "limit" in actions["chats"]["params_schema"]["properties"]
    assert "query" in actions["chats"]["params_schema"]["properties"]
    for write_act in ("send", "send-image", "create-image", "delete-chat"):
        assert actions[write_act]["level"] == "write"
    for read_act in ("status", "models", "tabs", "close-tab", "new-chat", "chats", "select-chat", "chat-status", "reply", "download-image"):
        assert actions[read_act]["level"] == "read"


def test_gates_profile_required_network_policy_and_confirm(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    code, _, _ = _run_cli(["gemini", "status"])
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 1 and out["error"]["code"] == "profile_required"

    code, _, _ = _run_cli(["gemini", "status", "--profile", "#1"], control=FakeControl(has_proxy=False))
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 1 and out["error"]["code"] == "network_policy_mismatch"

    for argv in (
        ["gemini", "send", "--profile", "p", "--prompt", "hi"],
        ["gemini", "send-image", "--profile", "p", "--image", str(tmp_path / "a.png")],
        ["gemini", "create-image", "--profile", "p", "--prompt", "moon", "--out", str(tmp_path / "o.jpg")],
        ["gemini", "delete-chat", "--profile", "p"],
    ):
        code, _, _ = _run_cli(argv)
        out = json.loads(capsys.readouterr().out.strip())
        assert code == 1 and out["error"]["code"] == "confirmation_required", argv


# ---------------------------------------------------------------------------
# Pure helpers: status state machine, chat id, error classification, image probe
# ---------------------------------------------------------------------------


def test_classify_chat_status_distinguishes_all_four_states_and_ignores_hidden_anim() -> None:
    from cbrowser.agent_executor.sites.gemini import classify_chat_status

    idle = classify_chat_status(
        {
            "url": "https://gemini.google.com/app",
            "chat_id": None,
            "user_turns": 0,
            "model_turns": 0,
            "has_stop_button": False,
            "has_busy_markdown": False,
            "has_hidden_loading_animation": True,
            "last_has_actions": False,
            "last_has_generated_image": False,
            "last_image_ready": False,
            "last_image_loading": False,
            "error_signals": [],
        }
    )
    assert idle["state"] == "idle"

    completed = classify_chat_status(
        {
            "url": "https://gemini.google.com/app/abc123def456",
            "chat_id": "abc123def456",
            "user_turns": 1,
            "model_turns": 1,
            "has_stop_button": False,
            "has_busy_markdown": False,
            "has_hidden_loading_animation": True,
            "last_has_actions": True,
            "last_has_generated_image": False,
            "last_image_ready": False,
            "last_image_loading": False,
            "error_signals": [],
        }
    )
    assert completed["state"] == "completed"

    for gen_overrides in (
        {"has_stop_button": True},
        {"has_busy_markdown": True},
        {"user_turns": 2, "model_turns": 1},
        {"last_has_actions": False},
        {"last_has_generated_image": True, "last_image_ready": False, "last_image_loading": True},
    ):
        base = {
            "url": "https://gemini.google.com/app/abc123def456",
            "chat_id": "abc123def456",
            "user_turns": 1,
            "model_turns": 1,
            "has_stop_button": False,
            "has_busy_markdown": False,
            "has_hidden_loading_animation": True,
            "last_has_actions": True,
            "last_has_generated_image": False,
            "last_image_ready": False,
            "last_image_loading": False,
            "error_signals": [],
            **gen_overrides,
        }
        assert classify_chat_status(base)["state"] == "generating", gen_overrides

    err = classify_chat_status(
        {
            "url": "https://gemini.google.com/app/abc123def456",
            "chat_id": "abc123def456",
            "user_turns": 1,
            "model_turns": 1,
            "has_stop_button": False,
            "has_busy_markdown": False,
            "last_has_actions": False,
            "error_signals": [{"source": ".response-footer.has-inline-failure-notice", "text": "Something went wrong"}],
        }
    )
    assert err["state"] == "error"
    assert "Something went wrong" in err["error_message"]


def test_extract_chat_id_image_magic_and_dimensions() -> None:
    from cbrowser.agent_executor.sites.gemini import (
        classify_gemini_error,
        extract_chat_id,
        looks_like_image,
        parse_image_dimensions,
    )

    assert extract_chat_id("https://gemini.google.com/app/4c779ed4b08c6303?pli=1") == "4c779ed4b08c6303"
    assert extract_chat_id("4c779ed4b08c6303") == "4c779ed4b08c6303"
    assert extract_chat_id("https://gemini.google.com/app") is None

    png = _png_bytes(64, 48)
    jpg = _jpeg_bytes(2048, 1024)
    assert looks_like_image(png) is True
    assert looks_like_image(jpg) is True
    assert looks_like_image(b"<html>error</html>") is False
    assert parse_image_dimensions(png) == (64, 48)
    assert parse_image_dimensions(jpg) == (2048, 1024)

    assert classify_gemini_error("This request violates safety guidelines.") == "safety_rejected"
    assert classify_gemini_error("Too many requests / 429") == "risk_rejected"
    assert classify_gemini_error("You reached your image generation quota") == "quota_exceeded"
    assert classify_gemini_error("Network glitch") == "generation_failed"


# ---------------------------------------------------------------------------
# End-to-end handler behavior with FakeSession
# ---------------------------------------------------------------------------


def test_status_models_and_login_wall(capsys: pytest.CaptureFixture[str]) -> None:
    sess = FakeSession()
    code, _, _ = _run_cli(["gemini", "status", "--profile", "p"], session=sess)
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert out["data"]["logged_in"] is True
    assert out["data"]["plan"] == "Pro"
    assert out["data"]["account"] == "Test User (user@example.com)"
    assert out["data"]["active_mode"] == "自动"
    assert out["data"]["url"] == "https://gemini.google.com/app"
    assert out["data"]["chat_id"] is None
    assert out["data"]["has_textbox"] is True
    assert out["data"]["state"] == "idle"

    code, _, _ = _run_cli(["gemini", "models", "--profile", "p"], session=sess)
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    names = [m["name"] for m in out["data"]["models"]]
    assert "自动" in names
    selected = [m for m in out["data"]["models"] if m["selected"]]
    assert len(selected) == 1 and selected[0]["name"] == "自动"
    assert all(m["description"] for m in out["data"]["models"])
    locked = [m for m in out["data"]["models"] if m["locked"]]
    assert len(locked) == 1 and locked[0]["available"] is False

    sess_wall = FakeSession()
    sess_wall.url = "https://accounts.google.com/v3/signin"
    sess_wall.logged_in = False
    code, _, _ = _run_cli(["gemini", "status", "--profile", "p"], session=sess_wall)
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 1 and out["error"]["code"] == "risk_blocked"

    # On gemini.google.com but signed out: account probe gates with login_required risk.
    sess_out = FakeSession()
    sess_out.logged_in = False
    code, _, _ = _run_cli(["gemini", "status", "--profile", "p"], session=sess_out)
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 1 and out["error"]["code"] == "risk_blocked"


def test_new_chat_chats_list_and_select_chat(capsys: pytest.CaptureFixture[str]) -> None:
    sess = FakeSession()
    code, _, _ = _run_cli(["gemini", "new-chat", "--profile", "p", "--mode", "更深入的分析"], session=sess)
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert out["data"]["state"] == "idle"
    assert out["data"]["mode"] == "更深入的分析"

    # Locked mode fails cleanly
    code, _, _ = _run_cli(["gemini", "new-chat", "--profile", "p", "--mode", "代码和复杂工作"], session=sess)
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 1 and out["error"]["code"] == "mode_locked"

    # Scroll pagination + query filter
    code, _, _ = _run_cli(["gemini", "chats", "--profile", "p", "--limit", "5"], session=sess)
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert out["data"]["count"] == 5
    assert any(c["chat_id"] == "1111222233334444" for c in out["data"]["chats"])
    assert out["data"]["chats"][0]["pinned"] is True

    # Select by exact title
    code, _, _ = _run_cli(["gemini", "select-chat", "--profile", "p", "--chat", "Python Tips"], session=sess)
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert out["data"]["chat_id"] == "cccc3333dddd4444"
    assert out["data"]["turn_count"] == 1

    # Ambiguous title refuses to guess
    code, _, _ = _run_cli(["gemini", "select-chat", "--profile", "p", "--chat", "Duplicate Topic"], session=sess)
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 1 and out["error"]["code"] == "ambiguous_chat"

    # Unknown chat fails cleanly
    code, _, _ = _run_cli(["gemini", "select-chat", "--profile", "p", "--chat", "Nonexistent XYZ"], session=sess)
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 1 and out["error"]["code"] == "target_not_found"


def test_send_no_wait_chat_status_and_reply(capsys: pytest.CaptureFixture[str]) -> None:
    sess = FakeSession()
    sess.stay_generating = True
    prompt = 'Line1\nLine2 with "quotes" — keep verbatim!'
    code, _, _ = _run_cli(
        ["gemini", "send", "--profile", "p", "--confirm", "--prompt", prompt, "--no-wait"],
        session=sess,
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert out["data"]["state"] == "generating"
    assert out["data"]["chat_id"] == "newchat1234567890"
    assert sess.inputs[-1] == prompt

    # Inspect generating status without reloading away from active tab
    code, _, _ = _run_cli(["gemini", "chat-status", "--profile", "p"], session=sess)
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and out["data"]["state"] == "generating"

    # Transition to completed and read reply
    sess.stay_generating = False
    sess.turns[-1]["has_actions"] = True
    sess.turns[-1]["busy"] = False
    sess.turns[-1]["reply"] = "Verbatim received."
    code, _, _ = _run_cli(["gemini", "chat-status", "--profile", "p"], session=sess)
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and out["data"]["state"] == "completed"

    code, _, _ = _run_cli(["gemini", "reply", "--profile", "p"], session=sess)
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert out["data"]["user_prompt"] == prompt
    assert out["data"]["reply"] == "Verbatim received."


def test_send_timeout_returns_submitted_outcome_unknown_without_retry(capsys: pytest.CaptureFixture[str]) -> None:
    sess = FakeSession()
    sess.stay_generating = True
    code, _, _ = _run_cli(
        ["gemini", "send", "--profile", "p", "--confirm", "--prompt", "hi", "--wait-timeout", "0.05"],
        session=sess,
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 1
    assert out["error"]["code"] == "submitted_outcome_unknown"
    assert len(sess.turns) == 1  # Never auto-retried


def test_send_image_uploads_waits_preview_and_rejects_bad_files(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    missing = tmp_path / "missing.png"
    code, _, _ = _run_cli(
        ["gemini", "send-image", "--profile", "p", "--confirm", "--image", str(missing)],
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 1 and out["error"]["code"] == "invalid_params"

    img1 = tmp_path / "a.png"
    img2 = tmp_path / "b.png"
    img1.write_bytes(_png_bytes())
    img2.write_bytes(_png_bytes())
    sess = FakeSession()
    code, _, ctl = _run_cli(
        [
            "gemini",
            "send-image",
            "--profile",
            "p",
            "--confirm",
            "--image",
            str(img1),
            "--image",
            str(img2),
            "--prompt",
            "Describe both images",
        ],
        session=sess,
        control=sess.control,
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert out["data"]["uploaded_count"] == 2
    assert len(ctl.pushed) == 2
    assert sess.selector_files[0][0] == 'input[type="file"][accept*="image/*"]'
    assert len(sess.selector_files[0][1]) == 2
    assert "Echo: Describe both images" in out["data"]["reply"]

    # Upload preview failure raises diagnostic upload_failed
    sess_fail = FakeSession()
    sess_fail.upload_should_fail = True
    code, _, _ = _run_cli(
        ["gemini", "send-image", "--profile", "p", "--confirm", "--image", str(img1), "--wait-timeout", "0.05"],
        session=sess_fail,
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 1 and out["error"]["code"] == "upload_failed"


def test_create_image_and_download_image_end_to_end_and_failures(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    out_file = tmp_path / "moon.jpg"
    sess = FakeSession()
    code, _, ctl = _run_cli(
        ["gemini", "create-image", "--profile", "p", "--confirm", "--prompt", "Yellow moon", "--out", str(out_file)],
        session=sess,
        control=sess.control,
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert out_file.is_file() and out_file.read_bytes() == ctl.download_payload
    assert out["data"]["width"] == 1024 and out["data"]["height"] == 768
    assert out["data"]["bytes"] == len(ctl.download_payload)

    # Rescue download without re-generating
    rescue_file = tmp_path / "rescue.jpg"
    turns_before = len(sess.turns)
    code, _, _ = _run_cli(
        ["gemini", "download-image", "--profile", "p", "--out", str(rescue_file)],
        session=sess,
        control=sess.control,
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert rescue_file.is_file()
    assert len(sess.turns) == turns_before

    # Invalid HTML download is rejected and unlinked
    bad_file = tmp_path / "bad.jpg"
    sess.control.download_payload = b"<!DOCTYPE html><html>error</html>"
    code, _, _ = _run_cli(
        ["gemini", "download-image", "--profile", "p", "--out", str(bad_file)],
        session=sess,
        control=sess.control,
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 1 and out["error"]["code"] == "download_failed"
    assert not bad_file.exists()

    # Lock/refusal with 0 generated images maps to safety_rejected
    sess_refuse = FakeSession()
    sess_refuse.refusal_reply = "I cannot generate images that violate safety policies."
    code, _, _ = _run_cli(
        ["gemini", "create-image", "--profile", "p", "--confirm", "--prompt", "bad", "--out", str(tmp_path / "x.jpg")],
        session=sess_refuse,
        control=sess_refuse.control,
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 1 and out["error"]["code"] == "safety_rejected"


def test_new_chat_temp_reply_aliases_and_create_image_ref_image(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    sess = FakeSession()
    code, _, _ = _run_cli(["gemini", "new-chat", "--profile", "p", "--temp"], session=sess)
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and out["data"]["temp"] is True
    assert "开启临时对话" in sess.clicked

    ref_img = tmp_path / "ref.png"
    ref_img.write_bytes(_png_bytes())
    out_ref = tmp_path / "ref_gen.jpg"
    code, _, ctl = _run_cli(
        [
            "gemini",
            "create-image",
            "--profile",
            "p",
            "--confirm",
            "--ref-image",
            str(ref_img),
            "--prompt",
            "Restyle as watercolor",
            "--out",
            str(out_ref),
        ],
        session=sess,
        control=sess.control,
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and out_ref.is_file() and len(ctl.pushed) == 1

    code, _, _ = _run_cli(
        ["gemini", "reply", "--profile", "p", "--turn", "0", "--all"],
        session=sess,
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and out["data"]["turn_index"] == 0 and len(out["data"]["turns"]) == 1


def test_delete_chat_removes_conversation(capsys: pytest.CaptureFixture[str]) -> None:
    sess = FakeSession()
    code, _, _ = _run_cli(
        ["gemini", "delete-chat", "--profile", "p", "--confirm", "--chat", "cccc3333dddd4444"],
        session=sess,
        control=sess.control,
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert out["data"]["deleted"] is True
    assert not any(c["chat_id"] == "cccc3333dddd4444" for c in sess.sidebar_chats)


# ---------------------------------------------------------------------------
# Round-1 review follow-ups (t0402_code_f0001..f0008, test_f0001/f0002/f0005)
# ---------------------------------------------------------------------------


def test_new_chat_force_reload_exits_temp_and_clears_turns(capsys: pytest.CaptureFixture[str]) -> None:
    """f0001: new-chat already on /app must still reset temp mode and old turns."""
    sess = FakeSession()
    code, _, _ = _run_cli(["gemini", "new-chat", "--profile", "p", "--temp"], session=sess)
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and out["data"]["temp"] is True and out["data"]["state"] == "idle"

    code, _, _ = _run_cli(
        ["gemini", "send", "--profile", "p", "--confirm", "--prompt", "temp secret question"], session=sess
    )
    json.loads(capsys.readouterr().out.strip())
    assert code == 0 and len(sess.turns) == 1

    # Re-invoking --temp on the same /app page must end in temp mode, not toggle it off.
    code, _, _ = _run_cli(["gemini", "new-chat", "--profile", "p", "--temp"], session=sess)
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and out["data"]["temp"] is True and out["data"]["state"] == "idle"
    assert sess.turns == []
    assert sess.clicked.count("开启临时对话") == 2

    code, _, _ = _run_cli(
        ["gemini", "send", "--profile", "p", "--confirm", "--prompt", "another temp question"], session=sess
    )
    capsys.readouterr()
    assert code == 0 and len(sess.turns) == 1

    # A plain new-chat must leave temp mode and drop the old turns.
    code, _, _ = _run_cli(["gemini", "new-chat", "--profile", "p"], session=sess)
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and out["data"]["temp"] is False and out["data"]["state"] == "idle"
    assert out["data"]["chat_id"] is None
    assert sess.turns == []

    code, _, _ = _run_cli(["gemini", "reply", "--profile", "p"], session=sess)
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 1 and out["error"]["code"] == "target_not_found"


def test_wait_for_submission_ack_never_matches_prior_completed_turn(monkeypatch: pytest.MonkeyPatch) -> None:
    """f0002: ack must ignore the previous completed turn on existing chats."""
    import cbrowser.agent_executor.sites.gemini as gemini_mod

    seq = [
        {"state": "completed", "user_turns": 1, "has_stop_button": False, "has_busy_markdown": False},
        {"state": "completed", "user_turns": 1, "has_stop_button": False, "has_busy_markdown": False},
        {"state": "generating", "user_turns": 1, "has_stop_button": True, "has_busy_markdown": True},
    ]
    polls = {"n": 0}

    async def _fake_read_status(ctx: Any) -> dict[str, Any]:
        idx = min(polls["n"], len(seq) - 1)
        polls["n"] += 1
        return dict(seq[idx])

    class _Ctx:
        poll_interval = 0.01

    monkeypatch.setattr(gemini_mod, "read_status", _fake_read_status)
    ack = asyncio.run(gemini_mod._wait_for_submission_ack(_Ctx(), pre_count=1, timeout=5.0))
    assert ack["state"] == "generating"
    assert polls["n"] == 3

    with pytest.raises(SiteError) as excinfo:
        gemini_mod._finish_no_wait(
            {"state": "error", "error_code": "quota_exceeded", "error_message": "quota hit"}, "p", 1
        )
    assert excinfo.value.code == "quota_exceeded"

    # f0012: an ack expiring on the previous turn's state must not fake success.
    for stale in (
        {"state": "completed", "user_turns": 1},
        {"state": "idle", "user_turns": 0},
        {"state": "generating", "user_turns": 1, "has_stop_button": False, "has_busy_markdown": False},
    ):
        pre = 1 if stale["state"] != "idle" else 0
        with pytest.raises(SiteError) as exc2:
            gemini_mod._finish_no_wait(stale, "p", pre)
        assert exc2.value.code == "submitted_outcome_unknown", stale

    # Confirmed via fresh generating signals: truthful turn_count = pre + 1.
    confirmed = gemini_mod._finish_no_wait(
        {"state": "generating", "user_turns": 1, "has_stop_button": True}, "p", 1
    )
    assert confirmed["submitted"] is True and confirmed["turn_count"] == 2


def test_send_no_wait_on_existing_chat_reports_new_turn(capsys: pytest.CaptureFixture[str]) -> None:
    """f0002 at CLI level: --no-wait against a completed chat returns the new turn."""
    sess = FakeSession()
    code, _, _ = _run_cli(
        ["gemini", "select-chat", "--profile", "p", "--chat", "cccc3333dddd4444"], session=sess
    )
    capsys.readouterr()
    assert code == 0
    sess.stay_generating = True
    code, _, _ = _run_cli(
        [
            "gemini", "send", "--profile", "p", "--confirm",
            "--chat", "cccc3333dddd4444", "--prompt", "follow up", "--no-wait",
        ],
        session=sess,
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert out["data"]["state"] == "generating"
    assert out["data"]["chat_id"] == "cccc3333dddd4444"
    assert out["data"]["turn_count"] == 2
    assert len(sess.turns) == 2


def test_chat_param_hydration_gates_status_reply_and_send(capsys: pytest.CaptureFixture[str]) -> None:
    """f0003: --chat navigation must wait for history hydration before reading state."""
    sess = FakeSession()
    sess.hydration_delay_polls = 3

    code, _, _ = _run_cli(
        ["gemini", "chat-status", "--profile", "p", "--chat", "cccc3333dddd4444"], session=sess
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and out["data"]["state"] == "completed" and out["data"]["user_turns"] == 1

    code, _, _ = _run_cli(
        ["gemini", "reply", "--profile", "p", "--chat", "cccc3333dddd4444"], session=sess
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and out["data"]["reply"] == "Use list.reverse() or slicing [::-1]."

    code, _, _ = _run_cli(
        [
            "gemini", "send", "--profile", "p", "--confirm",
            "--chat", "cccc3333dddd4444", "--prompt", "new question",
        ],
        session=sess,
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert out["data"]["turn_index"] == 1
    assert out["data"]["reply"] == "Echo: new question"


def test_chats_query_select_by_id_url_and_error_paths(capsys: pytest.CaptureFixture[str]) -> None:
    """test_f0001 leftovers: --query filter, exact id/URL select, load errors."""
    sess = FakeSession()
    sess.sidebar_chats.append(
        {"chat_id": "2024aaaaaaaabbbb", "title": "2024 Vision Board_a1", "href": "/app/2024aaaaaaaabbbb", "pinned": False}
    )

    code, _, _ = _run_cli(["gemini", "chats", "--profile", "p", "--query", "Python"], session=sess)
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and out["data"]["count"] == 1
    row = out["data"]["chats"][0]
    assert row["title"] == "Python Tips" and row["pinned"] is False and row["active"] is False

    code, _, _ = _run_cli(["gemini", "chats", "--profile", "p", "--query", "cccc3333"], session=sess)
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and out["data"]["count"] == 1 and out["data"]["chats"][0]["chat_id"] == "cccc3333dddd4444"

    # f0008: explicit --limit 0 must fail validation, not fall back to the default.
    code, _, _ = _run_cli(["gemini", "chats", "--profile", "p", "--limit", "0"], session=sess)
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 1 and out["error"]["code"] == "invalid_params"

    code, _, _ = _run_cli(
        ["gemini", "select-chat", "--profile", "p", "--chat", "cccc3333dddd4444"], session=sess
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and out["data"]["chat_id"] == "cccc3333dddd4444" and out["data"]["turn_count"] == 1

    code, _, _ = _run_cli(
        ["gemini", "select-chat", "--profile", "p", "--chat", "https://gemini.google.com/app/aaaa1111bbbb2222"],
        session=sess,
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and out["data"]["chat_id"] == "aaaa1111bbbb2222"

    # Titles containing digits/underscores resolve by title, never as bare chat ids.
    code, _, _ = _run_cli(
        ["gemini", "select-chat", "--profile", "p", "--chat", "2024 Vision Board_a1"], session=sess
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and out["data"]["chat_id"] == "2024aaaaaaaabbbb"

    # Unknown bare hex id redirects to an empty conversation -> target_not_found.
    code, _, _ = _run_cli(
        ["gemini", "select-chat", "--profile", "p", "--chat", "deadbeefdeadbeef"], session=sess
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 1 and out["error"]["code"] == "target_not_found"

    # .load-turn-error surface maps to target_not_found, not a silent empty read.
    sess.load_turn_error = "failed to load conversation"
    code, _, _ = _run_cli(
        ["gemini", "select-chat", "--profile", "p", "--chat", "eeee5555ffff6666"], session=sess
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 1 and out["error"]["code"] == "target_not_found"


def test_chat_status_cli_idle_error_and_reply_error_fields(capsys: pytest.CaptureFixture[str]) -> None:
    """test_f0001/f0008: CLI idle+error branches and reply top-level error summary."""
    sess = FakeSession()
    code, _, _ = _run_cli(["gemini", "chat-status", "--profile", "p"], session=sess)
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and out["data"]["state"] == "idle"

    code, _, _ = _run_cli(
        ["gemini", "select-chat", "--profile", "p", "--chat", "Python Tips"], session=sess
    )
    capsys.readouterr()
    assert code == 0
    sess.error_signals = [{"source": ".response-footer.has-inline-failure-notice", "text": "Something went wrong"}]

    code, _, _ = _run_cli(["gemini", "chat-status", "--profile", "p"], session=sess)
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and out["data"]["state"] == "error"
    assert "Something went wrong" in out["data"]["error_message"]

    code, _, _ = _run_cli(["gemini", "reply", "--profile", "p"], session=sess)
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and out["data"]["state"] == "error"
    assert out["data"]["error_code"] == "generation_failed"
    assert "Something went wrong" in out["data"]["error_message"]


def test_reply_wait_sync_send_and_image_metadata(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    """test_f0001/f0005: reply --wait, sync send success, uploaded/generated metadata."""
    sess = FakeSession()
    sess.stay_generating = True
    code, _, _ = _run_cli(
        ["gemini", "send", "--profile", "p", "--confirm", "--prompt", "first question", "--no-wait"],
        session=sess,
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and out["data"]["state"] == "generating"

    sess.generating_polls = 2
    sess.stay_generating = False
    sess.turns[-1]["busy"] = False
    sess.turns[-1]["reply"] = "Done reply"
    sess.turns[-1]["has_actions"] = True
    code, _, _ = _run_cli(["gemini", "reply", "--profile", "p", "--wait"], session=sess)
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and out["data"]["reply"] == "Done reply" and out["data"]["state"] == "completed"

    # Synchronous send (default wait) returns the completed reply directly.
    sess2 = FakeSession()
    code, _, _ = _run_cli(
        ["gemini", "send", "--profile", "p", "--confirm", "--prompt", "sync hello"], session=sess2
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and out["data"]["state"] == "completed"
    assert out["data"]["reply"] == "Echo: sync hello" and out["data"]["turn_index"] == 0

    # Image metadata rides along on reply turns.
    img = tmp_path / "meta.png"
    img.write_bytes(_png_bytes())
    sess3 = FakeSession()
    code, _, _ = _run_cli(
        ["gemini", "send-image", "--profile", "p", "--confirm", "--image", str(img), "--prompt", "describe it"],
        session=sess3,
    )
    capsys.readouterr()
    assert code == 0
    code, _, _ = _run_cli(
        [
            "gemini", "create-image", "--profile", "p", "--confirm",
            "--prompt", "draw a square", "--out", str(tmp_path / "meta_gen.jpg"),
        ],
        session=sess3,
    )
    capsys.readouterr()
    assert code == 0
    code, _, _ = _run_cli(["gemini", "reply", "--profile", "p", "--turn", "0"], session=sess3)
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and len(out["data"]["uploaded_images"]) == 1
    assert out["data"]["uploaded_images"][0]["alt"] == "meta.png"
    code, _, _ = _run_cli(["gemini", "reply", "--profile", "p"], session=sess3)
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and len(out["data"]["generated_images"]) == 1
    assert out["data"]["generated_images"][0]["width"] == 1024

    code, _, _ = _run_cli(["gemini", "reply", "--profile", "p", "--turn", "9"], session=sess3)
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 1 and out["error"]["code"] == "invalid_params"


def test_send_image_spinner_gate_and_stuck_upload(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    """test_f0002: submission waits for preview readiness and spinner clearance."""
    img = tmp_path / "slow.png"
    img.write_bytes(_png_bytes())

    sess = FakeSession()
    sess.upload_spinner_polls = 3
    code, _, _ = _run_cli(
        ["gemini", "send-image", "--profile", "p", "--confirm", "--image", str(img), "--prompt", "look"],
        session=sess,
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and out["data"]["uploaded_count"] == 1
    assert sess.preview_poll_count >= 3

    sess_stuck = FakeSession()
    sess_stuck.upload_spinner_stuck = True
    code, _, _ = _run_cli(
        [
            "gemini", "send-image", "--profile", "p", "--confirm",
            "--image", str(img), "--wait-timeout", "0.05",
        ],
        session=sess_stuck,
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 1 and out["error"]["code"] == "upload_failed"
    assert sess_stuck.turns == []


def test_send_image_rejects_empty_and_non_image_files(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    """test_f0005: empty and non-image uploads are rejected before touching the page."""
    empty = tmp_path / "empty.png"
    empty.write_bytes(b"")
    code, _, _ = _run_cli(
        ["gemini", "send-image", "--profile", "p", "--confirm", "--image", str(empty)], session=FakeSession()
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 1 and out["error"]["code"] == "invalid_params"

    fake = tmp_path / "fake.png"
    fake.write_bytes(b"<html>not an image</html>")
    code, _, _ = _run_cli(
        ["gemini", "send-image", "--profile", "p", "--confirm", "--image", str(fake)], session=FakeSession()
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 1 and out["error"]["code"] == "invalid_params"


def test_create_image_language_independent_other_tool_and_ready_delay(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """f0006/test_f0002: icon-only activation, other active tools, real-pixel wait."""
    sess = FakeSession()
    sess.other_tool_active = True
    sess.image_tool_label = "Crear imágenes"
    sess.image_ready_delay_polls = 3
    out_file = tmp_path / "moon_delay.jpg"
    code, _, ctl = _run_cli(
        ["gemini", "create-image", "--profile", "p", "--confirm", "--prompt", "Yellow moon", "--out", str(out_file)],
        session=sess,
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert "Crear imágenes" in sess.clicked
    assert out_file.read_bytes() == ctl.download_payload

    sess_missing = FakeSession()
    sess_missing.has_image_create_tool = False
    code, _, _ = _run_cli(
        [
            "gemini", "create-image", "--profile", "p", "--confirm",
            "--prompt", "Yellow moon", "--out", str(tmp_path / "nope.jpg"),
        ],
        session=sess_missing,
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 1 and out["error"]["code"] == "unsupported_capability"

    sess_never = FakeSession()
    sess_never.image_never_ready = True
    code, _, _ = _run_cli(
        [
            "gemini", "create-image", "--profile", "p", "--confirm",
            "--prompt", "Yellow moon", "--out", str(tmp_path / "never.jpg"), "--wait-timeout", "0.5",
        ],
        session=sess_never,
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 1 and out["error"]["code"] == "submitted_outcome_unknown"
    assert len(sess_never.turns) == 1


def test_download_image_bytes_sha_and_turn_selection(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    """test_f0005: rescued bytes/sha256 integrity and --turn/--image-index bounds."""
    import hashlib

    sess = FakeSession()
    for prompt in ("first moon", "second star"):
        code, _, ctl = _run_cli(
            [
                "gemini", "create-image", "--profile", "p", "--confirm",
                "--prompt", prompt, "--out", str(tmp_path / f"{prompt.split()[0]}.jpg"),
            ],
            session=sess,
        )
        capsys.readouterr()
        assert code == 0
    assert len(sess.turns) == 2

    rescue = tmp_path / "rescue0.jpg"
    code, _, _ = _run_cli(
        ["gemini", "download-image", "--profile", "p", "--out", str(rescue), "--turn", "0"], session=sess
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and out["data"]["turn_index"] == 0
    assert rescue.read_bytes() == ctl.download_payload
    assert out["data"]["sha256"] == hashlib.sha256(ctl.download_payload).hexdigest()
    assert out["data"]["bytes"] == len(ctl.download_payload)

    code, _, _ = _run_cli(
        ["gemini", "download-image", "--profile", "p", "--out", str(tmp_path / "x.jpg"), "--turn", "5"],
        session=sess,
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 1 and out["error"]["code"] == "invalid_params"

    code, _, _ = _run_cli(
        ["gemini", "download-image", "--profile", "p", "--out", str(tmp_path / "y.jpg"), "--image-index", "3"],
        session=sess,
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 1 and out["error"]["code"] == "invalid_params"


def test_delete_chat_localized_labels_and_verification_paths(capsys: pytest.CaptureFixture[str]) -> None:
    """f0004/f0005: DOM-hint localized delete, sidebar gating, failure verdict."""
    sess = FakeSession()
    sess.delete_label = "Eliminar"
    sess.confirm_label = "Eliminar"
    sess.dom_hints = {
        '[data-test-id="delete-button"]': {"aria_label": "Eliminar", "text": "Eliminar"},
        '[data-test-id="confirm-button"]': {"aria_label": "Eliminar", "text": ""},
    }
    code, _, _ = _run_cli(
        ["gemini", "delete-chat", "--profile", "p", "--confirm", "--chat", "cccc3333dddd4444"], session=sess
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and out["data"]["deleted"] is True

    # Deletion that silently does not happen must fail verification, not report ok.
    # Hydration delay on the reopen forces the settled-wait path (f0011).
    sess_fail = FakeSession()
    sess_fail.delete_fails = True
    sess_fail.hydration_delay_polls = 3
    code, _, _ = _run_cli(
        [
            "gemini", "delete-chat", "--profile", "p", "--confirm",
            "--chat", "cccc3333dddd4444", "--wait-timeout", "6",
        ],
        session=sess_fail,
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 1 and out["error"]["code"] == "verification_failed"
    assert any(c["chat_id"] == "cccc3333dddd4444" for c in sess_fail.sidebar_chats)

    # URL stays on the deleted chat, but the sidebar item disappearance proves deletion.
    sess_stay = FakeSession()
    sess_stay.delete_keeps_url = True
    code, _, _ = _run_cli(
        ["gemini", "delete-chat", "--profile", "p", "--confirm", "--chat", "cccc3333dddd4444"], session=sess_stay
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and out["data"]["deleted"] is True

    # Old chats beyond the initially rendered sidebar window still delete cleanly.
    sess_old = FakeSession()
    code, _, _ = _run_cli(
        ["gemini", "delete-chat", "--profile", "p", "--confirm", "--chat", "1111222233334444"], session=sess_old
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and out["data"]["deleted"] is True
    assert not any(c["chat_id"] == "1111222233334444" for c in sess_old.more_chats)


def test_dom_control_hints_never_return_data_test_id() -> None:
    """f0004: snapshot matching uses aria-label/text only; data-test-id is stripped upstream."""
    from cbrowser.agent_executor.sites.gemini_dom import _detect_dom_control_hints

    class _Ctx:
        async def evaluate(self, expression: str) -> dict[str, Any]:
            return {"aria_label": "Eliminar", "text": "Eliminar", "data_test_id": "delete-button"}

    hints = asyncio.run(_detect_dom_control_hints(_Ctx(), '[data-test-id="delete-button"]'))
    assert hints == ("Eliminar",)
    assert "delete-button" not in hints


def test_download_button_locator_requires_button_role() -> None:
    """f0004: non-button containers sharing the label must not offset the download index."""
    from cbrowser.agent_executor.sites.gemini_download import _find_download_buttons

    class _Ctx:
        poll_interval = 0.01

        async def evaluate(self, expression: str) -> dict[str, Any]:
            if "download-generated-image-button" in expression:
                return {"aria_label": "Download full size", "text": ""}
            return None

        async def snapshot_nodes(self) -> list[dict[str, Any]]:
            return [
                {"ref": "container-1", "role": "generic", "tag": "DIV", "name": "Download full size", "attrs": {}},
                {"ref": "btn-1", "role": "button", "tag": "BUTTON", "name": "Download full size", "attrs": {}},
            ]

    nodes = asyncio.run(_find_download_buttons(_Ctx()))
    assert [n["ref"] for n in nodes] == ["btn-1"]


def test_chat_target_invalid_id_never_falls_back_to_homepage(capsys: pytest.CaptureFixture[str]) -> None:
    """f0010: --chat with an inaccessible id errors instead of acting on /app."""
    sess = FakeSession()
    for argv in (
        ["gemini", "chat-status", "--profile", "p", "--chat", "deadbeefdeadbeef"],
        ["gemini", "reply", "--profile", "p", "--chat", "deadbeefdeadbeef"],
        ["gemini", "send", "--profile", "p", "--confirm", "--chat", "deadbeefdeadbeef", "--prompt", "hi"],
        ["gemini", "download-image", "--profile", "p", "--chat", "deadbeefdeadbeef", "--out", "x.jpg"],
    ):
        code, _, _ = _run_cli(argv, session=sess)
        out = json.loads(capsys.readouterr().out.strip())
        assert code == 1 and out["error"]["code"] == "target_not_found", argv
    # The send attempt must not have created a turn on the homepage.
    assert sess.turns == []
    assert not any("hi" == t.get("user_prompt") for t in sess.turns)


def test_chat_target_already_on_page_still_waits_hydration(capsys: pytest.CaptureFixture[str]) -> None:
    """f0010: already located on /app/<cid> must not skip the hydration wait."""
    sess = FakeSession()
    sess.hydration_delay_polls = 3
    asyncio.run(sess.navigate("t-gem-1", "https://gemini.google.com/app/cccc3333dddd4444"))
    assert sess.turns == []  # history still in flight
    code, _, _ = _run_cli(
        [
            "gemini", "send", "--profile", "p", "--confirm",
            "--chat", "cccc3333dddd4444", "--prompt", "after cold load",
        ],
        session=sess,
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert out["data"]["turn_index"] == 1
    assert out["data"]["reply"] == "Echo: after cold load"


# ---------------------------------------------------------------------------
# Concurrent multi-tab sessions, tab switching & thinking-level modes
# ---------------------------------------------------------------------------


class MultiTabFakeSession:
    """Target-isolated multi-tab Gemini fake supporting concurrent waits & Thinking levels."""

    def __init__(self, control: FakeControl | None = None, *, gen_delay_polls: int = 0) -> None:
        self.control = control or FakeControl()
        self.profile_id = self.control.profile_id
        self.runtime_instance_id = "rt-gem-multi"
        self.active_target_id: str | None = None
        self.gen_delay_polls = gen_delay_polls
        self.logged_in = True
        self.account = "Ultra User (ultra@example.com)"
        self.plan = "Ultra"
        self.modes = [
            {"id": "1d44b34bcaa1c04d", "name": "Auto", "description": "Adapts to your needs", "locked": False},
            {"id": "95a4c0abcba24364", "name": "Code & complex work", "description": "4 Carbon", "locked": False},
        ]
        self.thinking_levels = [
            {"name": "Low", "description": "Fast and efficient", "locked": False},
            {"name": "Medium", "description": "Balanced depth", "locked": False},
            {"name": "High", "description": "Extra thorough", "locked": False},
        ]
        self.sidebar_chats = [
            {"chat_id": "aaaa1111bbbb2222", "title": "Chat Alpha", "href": "/app/aaaa1111bbbb2222", "pinned": False},
            {"chat_id": "cccc3333dddd4444", "title": "Chat Beta", "href": "/app/cccc3333dddd4444", "pinned": False},
        ]
        self.tabs: dict[str, dict[str, Any]] = {}
        self.next_tab_seq = 0
        self.next_chat_seq = 0
        self.active_wait_count = 0
        self.peak_concurrent_waits = 0

    def _new_tab_state(self, tid: str, url: str, *, cleanable: bool = True) -> dict[str, Any]:
        st: dict[str, Any] = {
            "target_id": tid,
            "url": url,
            "title": "Google Gemini",
            "active_mode": "Auto",
            "thinking_level": "Low",
            "menu_open": None,
            "turns": [],
            "inputs": [],
            "gen_polls_left": 0,
            "cleanable": cleanable,
            "nodes": [],
        }
        cid = self._cid(url)
        if cid:
            st["turns"] = [
                {
                    "user_prompt": f"Seed {cid}",
                    "reply": f"Loaded {cid}",
                    "uploaded_images": [],
                    "generated_images": [],
                    "has_actions": True,
                    "busy": False,
                }
            ]
        self._rebuild(st)
        return st

    @staticmethod
    def _cid(url: str) -> str | None:
        if "/app/" in url:
            part = url.split("/app/", 1)[1].split("?", 1)[0].strip("/")
            return part or None
        return None

    def _rebuild(self, st: dict[str, Any]) -> None:
        label = (
            f"Carbon {st['thinking_level']}"
            if st["active_mode"] == "Code & complex work"
            else st["active_mode"]
        )
        nodes = [
            _node("tb-1", "textbox", "Enter a prompt for Gemini", tag="DIV", attrs={"class": "ql-editor", "role": "textbox"}),
            _node("mode-1", "button", f"Open mode picker, currently {label}", attrs={"data-test-id": "bard-mode-menu-button"}),
        ]
        if st["inputs"]:
            nodes.append(_node("send-1", "button", "Send message", attrs={"aria-label": "Send message"}))
        if st["menu_open"] in ("mode", "thinking"):
            for idx, m in enumerate(self.modes):
                nodes.append(
                    _node(
                        f"mode-opt-{idx}",
                        "menuitemradio",
                        f"{m['name']}\n{m['description']}",
                        tag="GEM-MENU-ITEM",
                        attrs={
                            "data-test-id": f"bard-mode-option-{m['id']}",
                            "aria-checked": "true" if m["name"] == st["active_mode"] else "false",
                        },
                    )
                )
            nodes.append(_node("thinking-trigger", "menuitem", "Thinking level", tag="GEM-MENU-ITEM"))
        if st["menu_open"] == "thinking":
            for idx, lvl in enumerate(self.thinking_levels):
                nodes.append(
                    _node(
                        f"think-opt-{idx}",
                        "menuitemradio",
                        f"{lvl['name']}\n{lvl['description']}",
                        tag="GEM-MENU-ITEM",
                        attrs={"aria-checked": "true" if lvl["name"] == st["thinking_level"] else "false"},
                    )
                )
        st["nodes"] = nodes

    async def list_targets(self) -> list[dict[str, Any]]:
        return [
            {
                "target_id": tid,
                "url": st["url"],
                "title": st["title"],
                "active": tid == self.active_target_id,
                "cleanable": st["cleanable"],
            }
            for tid, st in self.tabs.items()
        ]

    async def new_page(self, url: str | None = None) -> dict[str, Any]:
        self.next_tab_seq += 1
        tid = f"tab-{self.next_tab_seq}"
        self.tabs[tid] = self._new_tab_state(tid, url or "about:blank", cleanable=True)
        self.active_target_id = tid
        return {"target_id": tid}

    async def adopt(self, target_id: str) -> dict[str, Any]:
        if target_id not in self.tabs:
            raise SiteError("target_not_found", f"missing tab {target_id}")
        self.active_target_id = target_id
        return {"target_id": target_id}

    async def navigate(self, target_id: str, url: str) -> dict[str, Any]:
        st = self.tabs[target_id]
        st.update(url=url, menu_open=None, active_mode="Auto", thinking_level="Low", inputs=[], gen_polls_left=0)
        cid = self._cid(url)
        st["turns"] = (
            [{"user_prompt": f"Seed {cid}", "reply": f"Loaded {cid}", "uploaded_images": [], "generated_images": [], "has_actions": True, "busy": False}]
            if cid
            else []
        )
        self._rebuild(st)
        return {}

    async def close_target(self, target_id: str) -> dict[str, Any]:
        if target_id not in self.tabs:
            return {"closed": False, "target_id": target_id, "reason": "not_found"}
        if len(self.tabs) <= 1:
            return {"closed": False, "target_id": target_id, "reason": "last_tab_protected"}
        if not self.tabs[target_id]["cleanable"]:
            return {"closed": False, "target_id": target_id, "reason": "user_tab_protected"}
        self.tabs.pop(target_id)
        if self.active_target_id == target_id:
            self.active_target_id = None
        return {"closed": True, "target_id": target_id}

    async def wait_for(self, target_id: str, expression: str, timeout_ms: int) -> dict[str, Any]:
        return {"value": True}

    async def snapshot(self, target_id: str) -> dict[str, Any]:
        st = self.tabs[target_id]
        self._rebuild(st)
        return {"target_id": target_id, "nodes": list(st["nodes"])}

    async def click(self, target_id: str, ref: str) -> dict[str, Any]:
        st = self.tabs[target_id]
        if ref == "mode-1":
            st["menu_open"] = "mode" if st["menu_open"] is None else None
        elif ref.startswith("mode-opt-"):
            idx = int(ref.split("-")[-1])
            st["active_mode"] = self.modes[idx]["name"]
            st["menu_open"] = None
        elif ref == "thinking-trigger":
            st["menu_open"] = "thinking"
        elif ref.startswith("think-opt-"):
            idx = int(ref.split("-")[-1])
            st["thinking_level"] = self.thinking_levels[idx]["name"]
            st["menu_open"] = None
        elif ref == "send-1":
            self.next_chat_seq += 1
            cid = f"a{self.next_chat_seq:015x}"
            st["url"] = f"https://gemini.google.com/app/{cid}"
            prompt = st["inputs"][-1] if st["inputs"] else ""
            st["inputs"] = []
            mode_label = (
                f"Carbon {st['thinking_level']}"
                if st["active_mode"] == "Code & complex work"
                else st["active_mode"]
            )
            st["turns"].append(
                {
                    "user_prompt": prompt,
                    "reply": f"[{target_id}/{mode_label}] Echo: {prompt}",
                    "uploaded_images": [],
                    "generated_images": [],
                    "has_actions": self.gen_delay_polls == 0,
                    "busy": self.gen_delay_polls > 0,
                }
            )
            st["gen_polls_left"] = self.gen_delay_polls
        self._rebuild(st)
        return {"x": 10, "y": 10}

    async def input_text(self, target_id: str, ref: str, text: str) -> dict[str, Any]:
        self.tabs[target_id]["inputs"].append(text)
        self._rebuild(self.tabs[target_id])
        return {}

    async def press_key(self, target_id: str, key: str, ref: str | None = None) -> dict[str, Any]:
        if key == "Escape":
            self.tabs[target_id]["menu_open"] = None
        return {"key": key}

    async def extract(self, target_id: str, expression: str) -> dict[str, Any]:
        st = self.tabs[target_id]
        if expression == "location.href":
            return {"value": st["url"]}
        if expression == "document.title":
            return {"value": st["title"]}
        if "__GEMINI_ACCOUNT_PROBE__" not in expression and "!!document.querySelector('div.ql-editor" in expression:
            return {"value": self.logged_in}
        if "innerText.slice" in expression:
            return {"value": f"{st['url']}\n{st['title']}\n{st.get('body', '')}"}
        if "__GEMINI_ACCOUNT_PROBE__" in expression:
            mode_str = (
                f"Carbon {st['thinking_level']}"
                if st["active_mode"] == "Code & complex work"
                else st["active_mode"]
            )
            return {
                "value": {
                    "logged_in": self.logged_in,
                    "account": self.account,
                    "plan": self.plan,
                    "active_mode": mode_str,
                    "url": st["url"],
                    "chat_id": self._cid(st["url"]),
                    "has_textbox": True,
                }
            }
        if "__GEMINI_MODES_PROBE__" in expression:
            return {
                "value": [
                    {**m, "selected": m["name"] == st["active_mode"], "available": not m["locked"]}
                    for m in self.modes
                ]
            }
        if "__GEMINI_MODE_MENU_EXTRAS_PROBE__" in expression:
            return {
                "value": {
                    "menu_open": st["menu_open"] in ("mode", "thinking"),
                    "has_thinking_level": st["menu_open"] in ("mode", "thinking"),
                    "thinking_trigger_text": "Thinking level",
                }
            }
        if "__GEMINI_THINKING_OPTIONS_PROBE__" in expression:
            if st["menu_open"] != "thinking":
                return {"value": []}
            return {
                "value": [
                    {**lvl, "selected": lvl["name"] == st["thinking_level"], "available": not lvl["locked"]}
                    for lvl in self.thinking_levels
                ]
            }
        if "__GEMINI_STATUS_PROBE__" in expression:
            # First poll after submit registers ack; subsequent polls stay generating until countdown ends.
            generating = st["gen_polls_left"] > 0
            if st["gen_polls_left"] > 0:
                if st["gen_polls_left"] == self.gen_delay_polls:
                    self.active_wait_count += 1
                    self.peak_concurrent_waits = max(self.peak_concurrent_waits, self.active_wait_count)
                st["gen_polls_left"] -= 1
                if st["gen_polls_left"] == 0:
                    self.active_wait_count = max(0, self.active_wait_count - 1)
                    if st["turns"]:
                        st["turns"][-1]["has_actions"] = True
                        st["turns"][-1]["busy"] = False
            return {
                "value": {
                    "url": st["url"],
                    "title": st["title"],
                    "chat_id": self._cid(st["url"]),
                    "user_turns": len(st["turns"]),
                    "model_turns": len(st["turns"]),
                    "has_stop_button": generating,
                    "has_busy_markdown": generating,
                    "has_hidden_loading_animation": False,
                    "last_has_actions": bool(st["turns"] and st["turns"][-1]["has_actions"]),
                    "last_has_generated_image": False,
                    "last_image_ready": False,
                    "last_image_loading": False,
                    "last_text": st["turns"][-1]["reply"] if st["turns"] else "",
                    "error_signals": [],
                }
            }
        if "__GEMINI_TURNS_PROBE__" in expression:
            return {"value": {"chat_id": self._cid(st["url"]), "title": st["title"], "url": st["url"], "turns": list(st["turns"])}}
        if "__GEMINI_CHATS_PROBE__" in expression:
            cid = self._cid(st["url"])
            return {
                "value": {
                    "chats": [{**c, "url": f"https://gemini.google.com{c['href']}", "active": c["chat_id"] == cid} for c in self.sidebar_chats],
                    "scrolled_more": False,
                }
            }
        if "__GEMINI_HYDRATION_STATE__" in expression:
            return {"value": {"ready": "complete", "loading_visible": False}}
        return {"value": None}

    async def cleanup(self) -> dict:
        return {}

    async def close(self) -> None:
        pass


def test_gemini_concurrent_multi_tab_thinking_level_and_tabs_lifecycle(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Concurrent Gemini invocations must not hit profile_lock_conflict and must isolate per-tab chats."""
    sess = MultiTabFakeSession(gen_delay_polls=15)
    ctl = sess.control

    async def _run_concurrent() -> tuple[list[dict[str, Any]], dict[str, Any]]:
        results: list[dict[str, Any]] = []

        async def _send_one(prompt: str) -> None:
            code = await run_site_command(
                [
                    "gemini",
                    "send",
                    "--profile",
                    "p",
                    "--confirm",
                    "--new-chat",
                    "--mode",
                    "Carbon High",
                    "--prompt",
                    prompt,
                ],
                session_factory=lambda **kw: sess,
                control_factory=lambda **kw: ctl,
            )
            assert code == 0

        # Launch 3 prompts concurrently: UI setup serializes via ui_lock while waits run in parallel.
        await asyncio.gather(
            _send_one("Prompt Alpha"),
            _send_one("Prompt Beta"),
            _send_one("Prompt Gamma"),
        )
        raw_lines = [line for line in capsys.readouterr().out.strip().splitlines() if line.strip()]
        for line in raw_lines:
            results.append(json.loads(line))

        code_tabs = await run_site_command(
            ["gemini", "tabs", "--profile", "p"],
            session_factory=lambda **kw: sess,
            control_factory=lambda **kw: ctl,
        )
        assert code_tabs == 0
        tabs_payload = json.loads(capsys.readouterr().out.strip())
        return results, tabs_payload

    results, tabs_payload = asyncio.run(_run_concurrent())
    assert len(results) == 3
    returned_tids = {r["data"]["target_id"] for r in results}
    assert len(returned_tids) == 3  # 3 distinct tabs allocated automatically
    assert all(r["data"]["state"] == "completed" for r in results)
    assert all("Carbon High" in r["data"]["reply"] for r in results)
    assert sess.peak_concurrent_waits >= 2  # Polling overlapped concurrently without ui_lock blocking

    assert tabs_payload["data"]["gemini_count"] == 3
    listed_cids = {t["chat_id"] for t in tabs_payload["data"]["tabs"]}
    assert {r["data"]["chat_id"] for r in results} == listed_cids

    # select-chat jumps directly to an existing open chat tab without opening a duplicate.
    target_chat = results[0]["data"]["chat_id"]
    target_tid = results[0]["data"]["target_id"]
    code, _, _ = _run_cli(
        ["gemini", "select-chat", "--profile", "p", "--chat", target_chat],
        session=sess,  # type: ignore[arg-type]
        control=ctl,
    )
    sel_out = json.loads(capsys.readouterr().out.strip())
    assert code == 0, sel_out
    assert sel_out["data"]["target_id"] == target_tid
    assert len(sess.tabs) == 3

    # models lists thinking_levels when Thinking level submenu is exposed.
    code, _, _ = _run_cli(
        ["gemini", "models", "--profile", "p", "--target", target_tid],
        session=sess,  # type: ignore[arg-type]
        control=ctl,
    )
    models_out = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert [l["name"] for l in models_out["data"]["thinking_levels"]] == ["Low", "Medium", "High"]

    # close-tab closes an agent-created tab and protects user tabs.
    sess.tabs[target_tid]["cleanable"] = False
    code, _, _ = _run_cli(
        ["gemini", "close-tab", "--profile", "p", "--target", target_tid],
        session=sess,  # type: ignore[arg-type]
        control=ctl,
    )
    err_out = json.loads(capsys.readouterr().out.strip())
    assert code == 1 and err_out["error"]["code"] == "tab_protected"

    close_tid = results[1]["data"]["target_id"]
    code, _, _ = _run_cli(
        ["gemini", "close-tab", "--profile", "p", "--target", close_tid],
        session=sess,  # type: ignore[arg-type]
        control=ctl,
    )
    ok_close = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and ok_close["data"]["closed"] is True
    assert close_tid not in sess.tabs


def test_merge_save_state_preserves_concurrent_sibling_targets(tmp_path: Path) -> None:
    """Concurrent state merges retain live sibling target snapshots and ledger records."""
    from cbrowser.agent_executor.state import load_state, merge_save_state

    state_file = tmp_path / "state.json"
    merge_save_state(
        state_file,
        {"tab-1": {"e1": {"ref": "e1"}}},
        {"tab-1": {"origin": "agent", "manageable": True, "cleanable": True}},
        profile_id="prf_1",
        runtime_instance_id="rt_1",
        active_target_id="tab-1",
        touched_target_ids={"tab-1"},
        live_target_ids={"tab-1", "tab-2"},
    )
    merge_save_state(
        state_file,
        {"tab-2": {"e2": {"ref": "e2"}}},
        {"tab-2": {"origin": "agent", "manageable": True, "cleanable": True}},
        profile_id="prf_1",
        runtime_instance_id="rt_1",
        active_target_id="tab-2",
        update_active_target=False,
        touched_target_ids={"tab-2"},
        live_target_ids={"tab-1", "tab-2"},
    )
    loaded = load_state(state_file)
    assert set(loaded["snapshots"]) == {"tab-1", "tab-2"}
    assert set(loaded["ledger"]) == {"tab-1", "tab-2"}
    assert loaded["active_target_id"] == "tab-1"


def test_gemini_mounted_composer_ignores_prompt_risk_keywords(capsys: pytest.CaptureFixture[str]) -> None:
    """Mounted ql-editor pages must not false-positive block prompts/history containing words like '滑块'."""
    sess = MultiTabFakeSession()
    asyncio.run(sess.new_page("https://gemini.google.com/app"))
    tid = sess.active_target_id
    assert tid is not None
    sess.tabs[tid]["body"] = "请做一个带比例滑块和429重试的网页工具"
    code, _, _ = _run_cli(
        ["gemini", "status", "--profile", "p", "--target", tid],
        session=sess,  # type: ignore[arg-type]
        control=sess.control,
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and out["data"]["logged_in"] is True


def test_merge_save_state_never_downgrades_agent_ownership(tmp_path: Path) -> None:
    """Concurrent workers adopting or observing sibling tabs must not strip cleanable=True."""
    from cbrowser.agent_executor.state import load_state, merge_save_state

    state_file = tmp_path / "state.json"
    merge_save_state(
        state_file,
        {"tab-1": {"e1": {"ref": "e1"}}},
        {"tab-1": {"origin": "agent", "manageable": True, "cleanable": True, "opener_id": None}},
        profile_id="prf_1",
        runtime_instance_id="rt_1",
        active_target_id="tab-1",
        touched_target_ids={"tab-1"},
        live_target_ids={"tab-1", "tab-2"},
    )
    merge_save_state(
        state_file,
        {},
        {
            "tab-1": {"origin": "unknown", "manageable": True, "cleanable": False, "opener_id": None},
            "tab-2": {"origin": "agent", "manageable": True, "cleanable": True, "opener_id": None},
        },
        profile_id="prf_1",
        runtime_instance_id="rt_1",
        active_target_id="tab-2",
        touched_target_ids={"tab-1", "tab-2"},
        live_target_ids={"tab-1", "tab-2"},
    )
    loaded = load_state(state_file)
    assert loaded["ledger"]["tab-1"]["origin"] == "agent"
    assert loaded["ledger"]["tab-1"]["cleanable"] is True

    merge_save_state(
        state_file,
        {},
        {},
        profile_id="prf_1",
        runtime_instance_id="rt_1",
        active_target_id="tab-2",
        touched_target_ids=set(),
        live_target_ids={"tab-1", "tab-2"},
        closed_target_ids={"tab-2"},
    )
    loaded_after = load_state(state_file)
    assert "tab-2" not in loaded_after["ledger"]
    assert loaded_after.get("active_target_id") is None


def test_gemini_edge_cases_tabs_select_close_and_image_wait(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Cover hostname matching, non-Gemini tab protection, close-tab errors, nav skip, and image wait."""
    from cbrowser.agent_executor.sites.gemini import _wait_turn_completed
    from cbrowser.agent_executor.sites.runtime import ProfileLock, SiteContext

    sess = MultiTabFakeSession()
    # User tab on example.com + Google sign-in redirect carrying continue=...gemini.google.com
    asyncio.run(sess.new_page("https://example.com/work"))
    user_tid = sess.active_target_id
    assert user_tid is not None
    sess.tabs[user_tid]["cleanable"] = False
    asyncio.run(sess.new_page("https://accounts.google.com/v3/signin?continue=https://gemini.google.com/app"))
    auth_tid = sess.active_target_id
    assert auth_tid is not None
    # Live Gemini tab holding chat cccc3333dddd4444 with ?hl=zh-CN query param
    asyncio.run(sess.new_page("https://gemini.google.com/app/cccc3333dddd4444?hl=zh-CN"))
    gem_tid = sess.active_target_id
    assert gem_tid is not None
    sess.active_target_id = user_tid

    # tabs must NOT classify accounts.google.com?...continue=gemini.google.com as a Gemini tab.
    code, _, _ = _run_cli(["gemini", "tabs", "--profile", "p"], session=sess, control=sess.control)  # type: ignore[arg-type]
    tabs_out = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and tabs_out["data"]["gemini_count"] == 1
    by_id = {t["target_id"]: t for t in tabs_out["data"]["tabs"]}
    assert by_id[auth_tid]["is_gemini"] is False

    # select-chat with a direct cid jumps to gem_tid without clobbering user_tid (example.com)
    # and without reloading ?hl=zh-CN.
    code, _, _ = _run_cli(
        ["gemini", "select-chat", "--profile", "p", "--chat", "cccc3333dddd4444"],
        session=sess,  # type: ignore[arg-type]
        control=sess.control,
    )
    sel_out = json.loads(capsys.readouterr().out.strip())
    assert code == 0 and sel_out["data"]["target_id"] == gem_tid
    assert sess.tabs[user_tid]["url"] == "https://example.com/work"
    assert "?hl=zh-CN" in sess.tabs[gem_tid]["url"]

    # close-tab --chat with valid unopened cid raises target_not_found (not invalid_params).
    code, _, _ = _run_cli(
        ["gemini", "close-tab", "--profile", "p", "--chat", "deadbeefdeadbeef"],
        session=sess,  # type: ignore[arg-type]
        control=sess.control,
    )
    err_out = json.loads(capsys.readouterr().out.strip())
    assert code == 1 and err_out["error"]["code"] == "target_not_found"

    # Concurrent gemini shares profile lock with sibling gemini, but conflicts with exclusive non-concurrent lock.
    excl = ProfileLock(sess.profile_id, tmp_path / "locks", shared=False)
    excl.acquire()
    try:
        code_lock, _, _ = _run_cli(
            ["gemini", "tabs", "--profile", "p", "--lock-dir", str(tmp_path / "locks")],
            session=sess,  # type: ignore[arg-type]
            control=sess.control,
        )
        lock_out = json.loads(capsys.readouterr().out.strip())
        assert code_lock == 1 and lock_out["error"]["code"] == "profile_lock_conflict"
    finally:
        excl.release()

    # ensure_target drops stale dead active_target_id instead of returning it.
    sess.active_target_id = "dead-tab-999"
    gem_adapter = load_registry(include_env=False).require("gemini")
    gem_status_act = gem_adapter.action("status")
    assert gem_status_act is not None
    ctx_live = SiteContext(
        session=sess,
        adapter=gem_adapter,
        action=gem_status_act,
        profile_selector="p",
        profile_id=sess.profile_id,
    )
    assert asyncio.run(ctx_live.ensure_target()) in sess.tabs

    # Title-based select-chat when no Gemini tab exists yet never clobbers a user's non-Gemini tab.
    sess_cold = MultiTabFakeSession()
    asyncio.run(sess_cold.new_page("https://example.com/work"))
    cold_user_tid = sess_cold.active_target_id
    assert cold_user_tid is not None
    sess_cold.tabs[cold_user_tid]["cleanable"] = False
    code_title, _, _ = _run_cli(
        ["gemini", "select-chat", "--profile", "p", "--chat", "Chat Beta"],
        session=sess_cold,  # type: ignore[arg-type]
        control=sess_cold.control,
    )
    title_out = json.loads(capsys.readouterr().out.strip())
    assert code_title == 0 and title_out["data"]["chat_id"] == "cccc3333dddd4444"
    assert sess_cold.tabs[cold_user_tid]["url"] == "https://example.com/work"
    assert title_out["data"]["target_id"] != cold_user_tid

    # Post-stream stall check does not false-fail while image is still loading.
    class _ImagePendingCtx:
        target_id = "tab-img"
        poll_interval = 0.01
        concurrent_sessions = True
        session = None

        def __init__(self) -> None:
            self.calls = 0

        async def evaluate(self, expr: str) -> dict[str, Any]:
            self.calls += 1
            if self.calls < 4:
                return {
                    "url": "https://gemini.google.com/app/1111222233334444",
                    "chat_id": "1111222233334444",
                    "user_turns": 1,
                    "model_turns": 1,
                    "has_stop_button": False,
                    "has_busy_markdown": True,
                    "last_has_actions": False,
                    "last_has_generated_image": True,
                    "last_image_ready": False,
                    "last_image_loading": True,
                    "last_text": "",
                    "error_signals": [],
                }
            return {
                "url": "https://gemini.google.com/app/1111222233334444",
                "chat_id": "1111222233334444",
                "user_turns": 1,
                "model_turns": 1,
                "has_stop_button": False,
                "has_busy_markdown": False,
                "last_has_actions": True,
                "last_has_generated_image": True,
                "last_image_ready": True,
                "last_image_loading": False,
                "last_text": "",
                "error_signals": [],
            }

    res = asyncio.run(_wait_turn_completed(_ImagePendingCtx(), pre_count=0, timeout=5.0, expect_image=True))  # type: ignore[arg-type]
    assert res["state"] == "completed"
    assert res["last_image_ready"] is True
