"""t0381: douyin / bilibili / zhihu site adapters over the t0380 framework."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pytest

from cbrowser.agent_executor.sites.bilibili import (
    BILIBILI_ADAPTER,
    encode_query,
    get_mixin_key,
    parse_view_rights,
    sign_wbi,
)
from cbrowser.agent_executor.sites.cli import run_site_command
from cbrowser.agent_executor.sites.douyin import (
    DOUYIN_ADAPTER,
    filter_scheduled_works,
    parse_sec_uid,
)
from cbrowser.agent_executor.sites.errors import RiskBlockedError, SiteError
from cbrowser.agent_executor.sites.registry import load_registry
from cbrowser.agent_executor.sites.runtime import SiteContext
from cbrowser.agent_executor.sites.zhihu import ZHIHU_ADAPTER, rewrite_paging_next


def _envelope(data: Any, *, status: int = 200) -> str:
    return json.dumps(
        {"status": status, "ok": status < 400, "empty": False, "data": data},
        ensure_ascii=False,
    )


class FakeSession:
    def __init__(self) -> None:
        self.profile_id = "prf_fake"
        self.runtime_instance_id = "rt-1"
        self.active_target_id: str | None = None
        self.url = "about:blank"
        self.title = ""
        self.body = ""
        self.cookie = "passport_csrf_token=abc; s_v_web_id=xyz; login_time=1700000000"
        self.calls: list[tuple[str, Any]] = []
        self.fetched_urls: list[str] = []
        self.fetch_queue: list[tuple[str, str]] = []
        self.snapshot_nodes: list[dict] = []
        self.dom_values: dict[str, Any] = {}

    async def list_targets(self) -> list[dict]:
        return [{"target_id": "t-1", "url": self.url}]

    async def new_page(self, url: str | None = None) -> dict:
        self.calls.append(("new_page", url))
        self.active_target_id = "t-1"
        if url:
            self.url = url
        return {"target_id": "t-1"}

    async def adopt(self, target_id: str) -> dict:
        self.calls.append(("adopt", target_id))
        self.active_target_id = target_id
        return {"target_id": target_id}

    async def navigate(self, target_id: str, url: str) -> dict:
        self.calls.append(("navigate", url))
        self.url = url
        return {}

    async def wait_for(self, target_id: str, expression: str, timeout_ms: int) -> dict:
        self.calls.append(("wait_for", expression))
        if "已保存" in expression:
            value = "已保存" in self.body
        elif "content/manage" in expression:
            value = "content/manage" in self.url
        elif "/p/'" in expression or '"/p/"' in expression or "/p/" in expression:
            value = "/p/" in self.url
        else:
            value = True
        if not value:
            raise SiteError("step_timeout", f"fake wait_for unsatisfied: {expression}")
        return {"value": value}

    async def snapshot(self, target_id: str) -> dict:
        self.calls.append(("snapshot", target_id))
        countdown = getattr(self, "_close_countdown", 0)
        if countdown:
            countdown -= 1
            self._close_countdown = countdown
            if countdown == 0:
                self.snapshot_nodes = [
                    n
                    for n in self.snapshot_nodes
                    if n.get("backend_node_id") not in (900, 901)
                ]
        if getattr(self, "positional_refs", False):
            nodes = [
                {**node, "ref": f"f0e{index}"}
                for index, node in enumerate(self.snapshot_nodes)
            ]
            return {"target_id": target_id, "nodes": nodes}
        return {"target_id": target_id, "nodes": list(self.snapshot_nodes)}

    def _resolve_ref(self, ref: str) -> dict | None:
        if getattr(self, "positional_refs", False) and ref.startswith("f0e"):
            try:
                return self.snapshot_nodes[int(ref[3:])]
            except (ValueError, IndexError):
                return None
        return next((n for n in self.snapshot_nodes if n.get("ref") == ref), None)

    async def click(self, target_id: str, ref: str) -> dict:
        self.calls.append(("click", ref))
        node = self._resolve_ref(ref)
        node_name = str(node.get("name", "")) if node else ""
        if ref == "r-publish":
            self.url = "https://creator.douyin.com/creator-micro/content/manage"
        if ref == "r-pub":
            self.url = "https://zhuanlan.zhihu.com/p/123"
        if (ref == "r-answer-entry" or node_name == "写回答") and not getattr(self, "no_editor", False):
            if not any(n.get("backend_node_id") == 900 for n in self.snapshot_nodes):
                editor = {"ref": "r-editor", "role": "textbox", "name": "", "tag": "div", "attrs": {"contenteditable": "true"}, "backend_node_id": 900, "frame_id": "f1"}
                if getattr(self, "insert_editor_at", None) is not None:
                    self.snapshot_nodes.insert(self.insert_editor_at, editor)
                else:
                    self.snapshot_nodes.append(editor)
        if ref == "r-pin-entry" or node_name == "发想法":
            if not any(n.get("backend_node_id") == 901 for n in self.snapshot_nodes):
                self.snapshot_nodes.append(
                    {"ref": "r-pin-editor", "role": "textbox", "name": "", "tag": "div", "attrs": {"contenteditable": "true"}, "backend_node_id": 901, "frame_id": "f1"}
                )
        if ref in ("r-submit-answer", "r-submit-pin") or node_name in ("发布回答", "发布想法"):
            # Editor closes asynchronously: absent only from the 2nd
            # snapshot after submit (f0018 delayed-close modelling).
            self._close_backend = 901 if node_name == "发布想法" or ref == "r-submit-pin" else 900
            self._close_countdown = 2
        if node_name == "回复":
            if not any(n.get("backend_node_id") == 950 for n in self.snapshot_nodes):
                self.snapshot_nodes.append(
                    {"ref": "r-thread-editor", "role": "textbox", "name": "", "tag": "textarea", "attrs": {}, "backend_node_id": 950, "frame_id": "f1"}
                )
        if node_name == "点赞" and getattr(self, "insert_pressed_on_click", False):
            self.snapshot_nodes.insert(
                0,
                {"ref": "r-pressed-front", "role": "button", "name": "点赞", "tag": "button", "attrs": {"aria-pressed": "true"}, "backend_node_id": 9, "frame_id": "f1"},
            )
        if (ref == "r-send" or node_name == "发送") and getattr(self, "unmount_editor_on_send", False):
            self.snapshot_nodes = [
                n
                for n in self.snapshot_nodes
                if (n.get("attrs") or {}).get("placeholder") != "写评论"
            ]
        if (ref == "r-send" or node_name == "发送") and getattr(self, "last_input_text", ""):
            if getattr(self, "append_on_send", True):
                if getattr(self, "delayed_render", False):
                    self._pending_body = self.last_input_text
                    self._body_delay = 2
                else:
                    self.body += self.last_input_text
        return {"x": 1, "y": 2}

    async def input_text(self, target_id: str, ref: str, text: str) -> dict:
        self.calls.append(("input", (ref, text)))
        self.last_input_text = text
        return {}

    async def press_key(self, target_id: str, key: str, ref: str | None = None) -> dict:
        self.calls.append(("press_key", key))
        return {"key": key}

    async def set_input_files(self, target_id: str, ref: str, files: list[str]) -> dict:
        self.calls.append(("set_input_files", (ref, list(files))))
        return {}

    async def extract(self, target_id: str, expression: str) -> dict:
        if expression.startswith("location.href ="):
            self.url = json.loads(expression.split("=", 1)[1].strip())
            return {"value": self.url}
        if expression == "location.href":
            return {"value": self.url}
        if expression == "document.title":
            return {"value": self.title}
        if expression == "document.cookie":
            return {"value": self.cookie}
        if "data-cid" in expression:
            return {"value": getattr(self, "cid_index", -1)}
        if "return e ? !(" in expression:
            # Anchored-clear JS: model querySelector hit/miss semantics
            # faithfully — decode the JS string literal argument (it is
            # JSON-dumped, with unicode escapes), then apply the
            # expression's own miss ternary literal (f0014).
            miss = re.search(r"\)\s*:\s*(true|false)\s*;", expression)
            selector = None
            qs_at = expression.find("querySelector(")
            if qs_at >= 0:
                try:
                    selector, _ = json.JSONDecoder().raw_decode(
                        expression[qs_at + len("querySelector(") :].lstrip()
                    )
                except (ValueError, json.JSONDecodeError):
                    selector = None
            placeholder_match = (
                re.search(r"\[placeholder=\"([^\"]*)\"\]", selector)
                if isinstance(selector, str)
                else None
            )
            if miss and placeholder_match:
                hit = any(
                    (n.get("attrs") or {}).get("placeholder") == placeholder_match.group(1)
                    for n in self.snapshot_nodes
                )
                if not hit:
                    return {"value": miss.group(1) == "true"}
            return {"value": getattr(self, "editors_cleared", True)}
        if "editors_cleared" in expression or ".every(" in expression:
            return {"value": getattr(self, "editors_cleared", True)}
        if "innerText.includes(" in expression:
            match = re.search(r"innerText\.includes\(('(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\")\)", expression)
            needle = match.group(1)[1:-1] if match else ""
            return {"value": needle in self.body}
        if "innerText.slice(0, 2000)" in expression or expression == "(document.body ? document.body.innerText : '')":
            delay = getattr(self, "_body_delay", 0)
            if delay:
                delay -= 1
                self._body_delay = delay
                if delay == 0 and getattr(self, "_pending_body", ""):
                    self.body += self._pending_body
                    self._pending_body = ""
            if expression == "(document.body ? document.body.innerText : '')":
                return {"value": self.body}
            # Faithful slice(0,2000) semantics on the innerText part only.
            return {"value": f"{self.url}\n{self.title}\n{self.body[:2000]}"}
        if "innerText.slice(0, 500)" in expression:
            return {"value": self.body}
        if "fetch(init.url" in expression:
            assert expression.strip().startswith("(async () =>")
            init = json.loads(expression.split("const init = ", 1)[1].split(";\n", 1)[0])
            url = str(init["url"])
            self.fetched_urls.append(url)
            # Later-queued (more specific, call-ordered) responses win ties
            # such as view/conclusion/get containing web-interface/view.
            for needle, raw in reversed(self.fetch_queue):
                if needle in url:
                    return {"value": raw}
            raise AssertionError(f"no fake fetch response queued for {url}")
        for marker, value in self.dom_values.items():
            if marker in expression:
                return {"value": value}
        return {"value": None}

    async def cleanup(self) -> dict:
        return {}

    async def close(self) -> None:
        return None


class FakeControl:
    def __init__(self, *, proxy_id: str | None = None) -> None:
        self._proxy_id = proxy_id
        self.pushed: list[tuple[str, str]] = []

    async def get_profile(self, selector: str) -> dict:
        return {"profile_id": "prf_fake", "proxy_id": self._proxy_id}

    async def push_artifact(self, selector: str, path: Any, remote_name: str | None = None) -> dict:
        name = remote_name or Path(str(path)).name
        self.pushed.append((selector, name))
        return {"sandbox_path": f"/exchange/uploads/{name}"}


def _ctx(session: FakeSession, adapter: Any, action_name: str, *, control: Any = None, **ctx_kw: Any) -> SiteContext:
    action = adapter.action(action_name)
    assert action is not None
    return SiteContext(
        session=session,
        adapter=adapter,
        action=action,
        profile_selector="Demo",
        profile_id="prf_fake",
        runtime_instance_id="rt-1",
        base_url="http://127.0.0.1:56661",
        control_client=control or FakeControl(),
        poll_interval=0.01,
        **ctx_kw,
    )


def _handler(adapter: Any, name: str):
    action = adapter.action(name)
    assert action is not None and action.handler is not None
    return action.handler


# -- AC-0001 registry/schema/profile -----------------------------------------


def test_registry_contains_three_domestic_sites() -> None:
    registry = load_registry(include_env=False)
    for name in ("douyin", "bilibili", "zhihu"):
        adapter = registry.require(name)
        assert adapter.network_policy == "domestic_direct"
        assert adapter.actions


async def test_site_action_without_profile_rejected(tmp_path: Path, capsys) -> None:
    code = await run_site_command(
        ["douyin", "status"],
        session_factory=lambda **kw: FakeSession(),
        control_factory=lambda **kw: FakeControl(),
    )
    payload = json.loads(capsys.readouterr().out.strip())
    assert code != 0
    assert payload["error"]["code"] == "profile_required"


# -- AC-0002 douyin ------------------------------------------------------------


def test_sec_uid_validation() -> None:
    assert parse_sec_uid("MS4wLjABAAAA" + "aB3_-xYz9") == "MS4wLjABAAAAaB3_-xYz9"
    for bad in ("MS4wLjABAAA", "12345", "MS4wLjABAAAAshort", ""):
        with pytest.raises(SiteError) as exc:
            parse_sec_uid(bad)
        assert exc.value.code == "invalid_params"


async def test_douyin_user_posts_validates_sec_uid_before_fetch() -> None:
    session = FakeSession()
    ctx = _ctx(session, DOUYIN_ADAPTER, "user-posts")
    with pytest.raises(SiteError) as exc:
        await _handler(DOUYIN_ADAPTER, "user-posts")(ctx, {"sec_uid": "12345"})
    assert exc.value.code == "invalid_params"
    assert session.fetched_urls == []


def test_filter_scheduled_works() -> None:
    items = [
        {"public_time": 100, "id": "past"},
        {"public_time": 200, "id": "future"},
        {"public_time": "300", "id": "future-str"},
        {"id": "no-time"},
    ]
    assert [i["id"] for i in filter_scheduled_works(items, 150)] == ["future", "future-str"]


async def test_douyin_creator_works_scheduled_filter() -> None:
    session = FakeSession()
    session.fetch_queue = [
        (
            "work_list",
            _envelope(
                {
                    "status_code": 0,
                    "items": [
                        {"id": 111, "title": "old", "status": 0, "public_time": 1000},
                        {"id": 222, "title": "timed", "status": 0, "public_time": 4102444800},
                    ],
                }
            ),
        )
    ]
    ctx = _ctx(session, DOUYIN_ADAPTER, "creator-works")
    result = await _handler(DOUYIN_ADAPTER, "creator-works")(ctx, {"scheduled": True})
    assert result["scheduled_only"] is True
    assert [i["title"] for i in result["items"]] == ["timed"]
    assert "status=0" in session.fetched_urls[-1]


async def test_douyin_creator_metrics_preserves_big_ids() -> None:
    session = FakeSession()
    session.fetch_queue = [
        (
            "creator/item/list",
            _envelope({"status_code": 0, "items": [{"id": 7641234567890123456, "metrics": {"play": 3}}]}),
        )
    ]
    ctx = _ctx(session, DOUYIN_ADAPTER, "creator-metrics")
    result = await _handler(DOUYIN_ADAPTER, "creator-metrics")(ctx, {})
    assert result["items"][0]["id"] == "7641234567890123456"
    assert isinstance(result["items"][0]["id"], str)


def _upload_session() -> FakeSession:
    session = FakeSession()
    session.body = "继续编辑 草稿已保存"
    session.snapshot_nodes = [
        {"ref": "r-file", "role": "textbox", "name": "", "tag": "input", "attrs": {"type": "file"}},
        {"ref": "r-title", "role": "textbox", "name": "标题", "tag": "input", "attrs": {"placeholder": "填写作品标题"}},
        {"ref": "r-body", "role": "textbox", "name": "", "tag": "div", "attrs": {"contenteditable": "true"}},
        {"ref": "r-draft", "role": "button", "name": "暂存离开", "tag": "button", "attrs": {}},
        {"ref": "r-publish", "role": "button", "name": "发布", "tag": "button", "attrs": {}},
    ]
    return session


async def test_douyin_upload_defaults_to_draft(tmp_path: Path) -> None:
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"fake")
    session = _upload_session()
    control = FakeControl()
    ctx = _ctx(session, DOUYIN_ADAPTER, "upload", control=control, publish=False, confirm=False)
    result = await _handler(DOUYIN_ADAPTER, "upload")(ctx, {"video": str(video), "title": "t", "description": "d"})
    assert result["state"] == "draft"
    assert control.pushed == [("Demo", "clip.mp4")]
    assert ("set_input_files", ("r-file", ["/exchange/uploads/clip.mp4"])) in session.calls
    clicked = [arg for method, arg in session.calls if method == "click"]
    assert "r-draft" in clicked
    assert "r-publish" not in clicked


async def test_douyin_upload_publish_requires_confirm(tmp_path: Path) -> None:
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"fake")
    session = _upload_session()
    control = FakeControl()
    ctx = _ctx(session, DOUYIN_ADAPTER, "upload", control=control, publish=True, confirm=False)
    with pytest.raises(SiteError) as exc:
        await _handler(DOUYIN_ADAPTER, "upload")(ctx, {"video": str(video), "title": "t"})
    assert exc.value.code == "confirmation_required"
    # Gate fires before any push/input side effect (f0006).
    assert control.pushed == []
    assert not [c for c in session.calls if c[0] in ("set_input_files", "input", "click")]


async def test_douyin_search_dom_parse() -> None:
    session = FakeSession()
    session.dom_values = {
        'data-e2e="scroll-list"': [
            {
                "href": "https://www.douyin.com/video/764123456789012345",
                "text": "12:34\n@作者甲\n这是标题正文\n9.8万",
            }
        ]
    }
    ctx = _ctx(session, DOUYIN_ADAPTER, "search")
    result = await _handler(DOUYIN_ADAPTER, "search")(ctx, {"q": "关键词"})
    assert result["items"][0]["aweme_id"] == "764123456789012345"
    assert result["items"][0]["author"] == "作者甲"
    assert result["items"][0]["duration_text"] == "12:34"


# -- AC-0003 bilibili ----------------------------------------------------------


def test_wbi_signing_rules() -> None:
    # Fixed external vector (computed independently from the documented
    # 64-bit table; constants pin the table itself, not a self-oracle).
    img_key = "7cd084941caf351abc4971b116602dd9b"
    sub_key = "4932ca0a8830a28a4d9e8f7a6b5c4d3e"[:32]
    mixin = get_mixin_key(img_key, sub_key)
    assert mixin == "284d811bada9b0a303444c89d2103a85"
    assert encode_query({"b": "x y", "a": 1}) == "a=1&b=x%20y"
    assert "+" not in encode_query({"q": "a b c"})
    # Cleaning applies only to the signing query, never unsigned requests.
    assert encode_query({"x": "a!b(c)"}, clean=True) == "x=abc"
    assert encode_query({"x": "a!b(c)"}) != "x=abc"
    signed = sign_wbi(
        {"bvid": "BV17x411q7vC", "cid": 42, "keyword": "test vid"},
        img_key,
        sub_key,
        wts=1700000000,
    )
    assert signed["wts"] == 1700000000
    assert signed["w_rid"] == "9972e35c1322b0a4e59e956baa3cf979"


def test_bilibili_no_download_or_write_actions() -> None:
    names = {a.name for a in BILIBILI_ADAPTER.actions}
    assert names == {
        "status", "search", "popular", "ranking", "dynamic", "history",
        "view", "comments", "subtitle", "ai-summary", "up-info",
        "up-videos", "favorites",
    }


def test_parse_view_rights() -> None:
    rights = parse_view_rights(
        {"rights": {"pay": 1, "ugc_pay": 0, "is_upower_exclusive": 1}, "redirect_url": "https://x/"}
    )
    assert rights["pay"] is True
    assert rights["ugc_pay"] is False
    assert rights["upower_exclusive"] is True
    assert rights["redirect_url"] == "https://x/"


async def test_bilibili_412_and_352_trigger_risk_breaker() -> None:
    session = FakeSession()
    session.fetch_queue = [
        ("web-interface/view", '{"status": 412, "ok": false, "non_json": true, "body_preview": "<html>"}')
    ]
    ctx = _ctx(session, BILIBILI_ADAPTER, "view")
    with pytest.raises(RiskBlockedError):
        await _handler(BILIBILI_ADAPTER, "view")(ctx, {"bvid": "BV1xx"})

    session = FakeSession()
    session.fetch_queue = [
        ("web-interface/view", _envelope({"code": -352, "message": "risk"}))
    ]
    ctx = _ctx(session, BILIBILI_ADAPTER, "view")
    with pytest.raises(RiskBlockedError) as exc:
        await _handler(BILIBILI_ADAPTER, "view")(ctx, {"bvid": "BV1xx"})
    assert exc.value.signal == "bilibili_-352"


async def test_bilibili_subtitle_flow() -> None:
    session = FakeSession()
    session.fetch_queue = [
        ("web-interface/view", _envelope({"code": 0, "data": {"bvid": "BV1xx", "cid": 42, "owner": {"mid": 7}}})),
        (
            "web-interface/nav",
            _envelope({"code": 0, "data": {"isLogin": True, "wbi_img": {"img_url": "https://i0.hdslb.com/bfs/wbi/" + "a" * 32 + ".png", "sub_url": "https://i0.hdslb.com/bfs/wbi/" + "b" * 32 + ".png"}}}),
        ),
        (
            "player/wbi/v2",
            _envelope({"code": 0, "data": {"subtitle": {"subtitles": [{"lan": "ai-zh", "subtitle_url": "//aisub.example.com/sub.json"}]}}}),
        ),
        ("aisub.example.com/sub.json", _envelope({"body": [{"from": 0.0, "to": 1.5, "content": "你好"}]})),
    ]
    ctx = _ctx(session, BILIBILI_ADAPTER, "subtitle")
    result = await _handler(BILIBILI_ADAPTER, "subtitle")(ctx, {"bvid": "BV1xx"})
    assert result["cid"] == 42
    assert result["lines"] == [{"from": 0.0, "to": 1.5, "content": "你好"}]
    assert any("wts=" in url and "w_rid=" in url for url in session.fetched_urls)
    # The w_rid actually sent must match the documented signing of the
    # captured query params (mixin correctness itself is pinned by the
    # fixed-vector test above).
    from urllib.parse import parse_qs, urlsplit

    player_url = next(u for u in session.fetched_urls if "player/wbi/v2" in u)
    captured = {k: v[0] for k, v in parse_qs(urlsplit(player_url).query).items()}
    expected_rid = hashlib.md5(
        (
            encode_query(
                {"bvid": captured["bvid"], "cid": captured["cid"], "wts": captured["wts"]},
                clean=True,
            )
            + get_mixin_key("a" * 32, "b" * 32)
        ).encode()
    ).hexdigest()
    assert captured["w_rid"] == expected_rid


# -- AC-0004 zhihu -------------------------------------------------------------


def test_rewrite_paging_next() -> None:
    assert (
        rewrite_paging_next("https://api.zhihu.com/v4/questions/1/feeds?offset=20")
        == "https://www.zhihu.com/api/v4/questions/1/feeds?offset=20"
    )
    assert (
        rewrite_paging_next("https://api.zhihu.com/api/v4/questions/1/feeds")
        == "https://www.zhihu.com/api/v4/questions/1/feeds"
    )
    assert rewrite_paging_next("https://www.zhihu.com/api/v4/x") == "https://www.zhihu.com/api/v4/x"
    assert rewrite_paging_next("https://example.com/y") == "https://example.com/y"


async def test_zhihu_question_answers_big_ids_and_paging() -> None:
    session = FakeSession()
    session.fetch_queue = [
        (
            "/feeds?",
            _envelope(
                {
                    "data": [{"id": 6123456789012345678, "content": "ans"}],
                    "paging": {"is_end": False, "next": "https://api.zhihu.com/v4/questions/6123456789012345678/feeds?offset=20"},
                }
            ),
        )
    ]
    ctx = _ctx(session, ZHIHU_ADAPTER, "question-answers")
    result = await _handler(ZHIHU_ADAPTER, "question-answers")(ctx, {"qid": "6123456789012345678"})
    assert result["answers"][0]["id"] == "6123456789012345678"
    assert result["paging"]["next"].startswith("https://www.zhihu.com/api/v4/")
    assert "/feeds?" in session.fetched_urls[-1]


async def test_zhihu_search_filters_ai_cards() -> None:
    session = FakeSession()
    session.fetch_queue = [
        (
            "search_v3",
            _envelope(
                {
                    "data": [
                        {"type": "search_result", "object": {"type": "answer", "id": 1234567890123456789, "title": "T"}},
                        {"type": "ai_zhida", "object": {"type": "answer", "id": 1}},
                    ]
                }
            ),
        )
    ]
    ctx = _ctx(session, ZHIHU_ADAPTER, "search")
    result = await _handler(ZHIHU_ADAPTER, "search")(ctx, {"q": "关键词"})
    assert len(result["items"]) == 1
    assert result["items"][0]["id"] == "1234567890123456789"


async def test_zhihu_40362_triggers_risk_breaker() -> None:
    session = FakeSession()
    session.fetch_queue = [
        ("/api/v4/me", _envelope({"error": {"code": 40362, "message": "abnormal request"}}))
    ]
    ctx = _ctx(session, ZHIHU_ADAPTER, "status")
    with pytest.raises(RiskBlockedError) as exc:
        await _handler(ZHIHU_ADAPTER, "status")(ctx, {})
    assert exc.value.signal == "zhihu_40362"


async def test_zhihu_write_article_defaults_draft() -> None:
    session = FakeSession()
    session.body = "草稿已保存"
    session.snapshot_nodes = [
        {"ref": "r-title", "role": "textbox", "name": "", "tag": "textarea", "attrs": {"placeholder": "请输入标题"}},
        {"ref": "r-body", "role": "textbox", "name": "", "tag": "div", "attrs": {"contenteditable": "true"}},
        {"ref": "r-pub", "role": "button", "name": "发布", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, ZHIHU_ADAPTER, "write-article", publish=False, confirm=False)
    result = await _handler(ZHIHU_ADAPTER, "write-article")(ctx, {"title": "标题", "content": "正文"})
    assert result["state"] == "draft"
    clicked = [arg for method, arg in session.calls if method == "click"]
    assert "r-pub" not in clicked
    inputs = [arg for method, arg in session.calls if method == "input"]
    assert ("r-title", "标题") in inputs and ("r-body", "正文") in inputs


async def test_zhihu_write_actions_require_confirm_at_cli(tmp_path: Path, capsys) -> None:
    session_calls: list[object] = []
    code = await run_site_command(
        ["zhihu", "comment", "--profile", "Demo", "--id", "123", "--content", "hi",
         "--lock-dir", str(tmp_path / "locks")],
        session_factory=lambda **kw: session_calls.append(kw) or FakeSession(),
        control_factory=lambda **kw: FakeControl(),
    )
    payload = json.loads(capsys.readouterr().out.strip())
    assert code != 0
    assert payload["error"]["code"] == "confirmation_required"
    assert session_calls == []


# -- Round-1 review regressions -----------------------------------------------


async def test_schema_cli_lists_all_three_sites(tmp_path: Path, capsys) -> None:
    expected = {
        "douyin": {"status", "search", "detail", "user-posts", "upload", "dm-send"},
        "bilibili": {"status", "search", "view", "subtitle", "ai-summary"},
        "zhihu": {"status", "search", "hot", "question-answers", "write-article", "pin"},
    }
    adapters = {"douyin": DOUYIN_ADAPTER, "bilibili": BILIBILI_ADAPTER, "zhihu": ZHIHU_ADAPTER}
    for site, actions in expected.items():
        code = await run_site_command(["schema", site])
        payload = json.loads(capsys.readouterr().out.strip())
        assert code == 0, payload
        assert payload["data"]["name"] == site
        assert payload["data"]["network_policy"] == "domestic_direct"
        names = {a["name"] for a in payload["data"]["actions"]}
        assert actions <= names
        # Equality (not subset): schema must mirror the adapter exactly (f0006).
        assert names == {a.name for a in adapters[site].actions}


async def test_bilibili_view_handler_rights() -> None:
    session = FakeSession()
    session.fetch_queue = [
        (
            "web-interface/view",
            _envelope(
                {
                    "code": 0,
                    "data": {
                        "bvid": "BV1xx",
                        "aid": 123,
                        "cid": 42,
                        "title": "t",
                        "owner": {"mid": 7, "name": "up"},
                        "stat": {"view": 10},
                        "pages": [{"cid": 42, "page": 1, "part": "p"}],
                        "rights": {"pay": 1, "ugc_pay": 0, "is_upower_exclusive": 1},
                        "redirect_url": "https://bangumi.example/",
                    },
                }
            ),
        )
    ]
    ctx = _ctx(session, BILIBILI_ADAPTER, "view")
    result = await _handler(BILIBILI_ADAPTER, "view")(ctx, {"bvid": "BV1xx"})
    assert result["rights"]["pay"] is True
    assert result["rights"]["upower_exclusive"] is True
    assert result["rights"]["redirect_url"].startswith("https://bangumi")
    assert result["aid"] == "123"


async def test_bilibili_ai_summary_handler() -> None:
    session = FakeSession()
    session.fetch_queue = [
        ("web-interface/view", _envelope({"code": 0, "data": {"bvid": "BV1xx", "cid": 42, "owner": {"mid": 7}}})),
        (
            "web-interface/nav",
            _envelope({"code": 0, "data": {"wbi_img": {"img_url": "https://i0.hdslb.com/bfs/wbi/" + "a" * 32 + ".png", "sub_url": "https://i0.hdslb.com/bfs/wbi/" + "b" * 32 + ".png"}}}),
        ),
        (
            "conclusion/get",
            _envelope({"code": 0, "data": {"summary": "摘要", "outline": [{"title": "一"}]}}),
        ),
    ]
    ctx = _ctx(session, BILIBILI_ADAPTER, "ai-summary")
    result = await _handler(BILIBILI_ADAPTER, "ai-summary")(ctx, {"bvid": "BV1xx"})
    assert result["summary"] == "摘要"
    assert any("conclusion/get" in u for u in session.fetched_urls)


async def test_douyin_risk_signal_breaks_detail() -> None:
    session = FakeSession()
    session.fetch_queue = [
        (
            "aweme/detail",
            _envelope({"status_code": 1, "status_msg": "captcha verify required"}),
        )
    ]
    ctx = _ctx(session, DOUYIN_ADAPTER, "detail")
    with pytest.raises(RiskBlockedError):
        await _handler(DOUYIN_ADAPTER, "detail")(ctx, {"aweme_id": "764123456789012345"})


async def test_zhihu_comments_v5_children() -> None:
    session = FakeSession()
    session.fetch_queue = [
        (
            "root_comment",
            _envelope(
                {
                    "data": [
                        {"id": 111, "content": "root", "author": {"name": "u1"}, "child_comment_count": 1},
                        {"id": 222, "content": "lone", "author": {"name": "u2"}, "child_comment_count": 0},
                    ]
                }
            ),
        ),
        (
            "child_comment",
            _envelope({"data": [{"id": 333, "content": "child", "author": {"name": "u3"}}]}),
        ),
    ]
    ctx = _ctx(session, ZHIHU_ADAPTER, "comments")
    result = await _handler(ZHIHU_ADAPTER, "comments")(
        ctx, {"id": "999888777666555444", "with_children": True}
    )
    assert [c["id"] for c in result["comments"]] == ["111", "222"]
    assert [c["content"] for c in result["children"]] == ["child"]
    assert sum("child_comment" in u for u in session.fetched_urls) == 1


async def test_douyin_dm_send_peer_missing_refuses() -> None:
    session = FakeSession()
    session.snapshot_nodes = [
        {"ref": "r-box", "role": "textbox", "name": "消息输入", "tag": "textarea", "attrs": {}},
        {"ref": "r-send", "role": "button", "name": "发送", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, DOUYIN_ADAPTER, "dm-send")
    with pytest.raises(SiteError) as exc:
        await _handler(DOUYIN_ADAPTER, "dm-send")(
            ctx, {"text": "你好", "peer": "不存在的会话"}
        )
    assert exc.value.code == "target_not_found"
    assert not [c for c in session.calls if c[0] in ("input", "click")]


async def test_douyin_like_verifies_state() -> None:
    session = FakeSession()
    session.snapshot_nodes = [
        {"ref": "r-like", "role": "button", "name": "点赞", "tag": "button", "attrs": {"aria-pressed": "true"}},
        {"ref": "r-count", "role": "static", "name": "1234 点赞", "tag": "span", "attrs": {}},
    ]
    ctx = _ctx(session, DOUYIN_ADAPTER, "like")
    result = await _handler(DOUYIN_ADAPTER, "like")(ctx, {"aweme_id": "764123456789012345"})
    assert result["liked"] is True and result["verified"] is True
    # Already-pressed is idempotent: no click that could toggle it off.
    assert result["via"] == "already_pressed"
    assert ("click", "r-like") not in session.calls

    session2 = FakeSession()
    ctx2 = _ctx(session2, DOUYIN_ADAPTER, "like")
    result2 = await _handler(DOUYIN_ADAPTER, "like")(ctx2, {"aweme_id": "764123456789012345"})
    assert result2["liked"] is False  # keyboard fallback unverified: no false success


async def test_zhihu_write_answer_missing_entry_refuses() -> None:
    session = FakeSession()
    session.snapshot_nodes = [
        {"ref": "r-comment", "role": "textbox", "name": "", "tag": "div", "attrs": {"contenteditable": "true"}},
        {"ref": "r-pub", "role": "button", "name": "发布", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, ZHIHU_ADAPTER, "write-answer")
    with pytest.raises(SiteError) as exc:
        await _handler(ZHIHU_ADAPTER, "write-answer")(ctx, {"qid": "123", "content": "答案"})
    assert exc.value.code == "target_not_found"
    assert not [c for c in session.calls if c[0] == "input"]


async def test_douyin_upload_publish_verified(tmp_path: Path) -> None:
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"fake")
    session = _upload_session()
    ctx = _ctx(session, DOUYIN_ADAPTER, "upload", publish=True, confirm=True)
    result = await _handler(DOUYIN_ADAPTER, "upload")(ctx, {"video": str(video), "title": "t"})
    assert result["state"] == "published"
    assert ("click", "r-publish") in session.calls


def test_find_ref_exact_name_beats_substring() -> None:
    from cbrowser.agent_executor.sites.runtime import find_ref_in

    nodes = [
        {"ref": "r-link", "role": "link", "name": "发布作品", "tag": "a", "attrs": {}},
        {"ref": "r-btn", "role": "button", "name": "发布", "tag": "button", "attrs": {}},
    ]
    assert find_ref_in(nodes, text="发布") == "r-btn"
    boxes = [
        {"ref": "r-search", "role": "textbox", "name": "搜索", "tag": "input", "attrs": {}},
        {"ref": "r-comment", "role": "textbox", "name": "评论", "tag": "textarea", "attrs": {}},
    ]
    assert find_ref_in(boxes, role="textbox", exclude_text="搜索") == "r-comment"


async def test_zhihu_write_answer_positional_refs_inline_editor() -> None:
    session = FakeSession()
    session.positional_refs = True
    session.insert_editor_at = 1
    session.snapshot_nodes = [
        {"ref": "x0", "role": "button", "name": "写回答", "tag": "button", "attrs": {}, "backend_node_id": 1, "frame_id": "f1"},
        {"ref": "x1", "role": "textbox", "name": "", "tag": "div", "attrs": {"contenteditable": "true"}, "backend_node_id": 2, "frame_id": "f1"},
        {"ref": "x2", "role": "button", "name": "发布回答", "tag": "button", "attrs": {}, "backend_node_id": 3, "frame_id": "f1"},
    ]
    ctx = _ctx(session, ZHIHU_ADAPTER, "write-answer")
    result = await _handler(ZHIHU_ADAPTER, "write-answer")(ctx, {"qid": "123", "content": "答案正文"})
    assert result["state"] == "submitted"
    inputs = [arg for method, arg in session.calls if method == "input"]
    assert any(text == "答案正文" for _, text in inputs)
    # Exact positional landing: editor inserted at index 1 is f0e1 (f0012).
    assert ("input", ("f0e1", "答案正文")) in session.calls


async def test_douyin_like_inactive_and_other_candidate_not_false_positive() -> None:
    session = FakeSession()
    session.snapshot_nodes = [
        {"ref": "r-like", "role": "button", "name": "点赞", "tag": "button", "attrs": {"aria-pressed": "false", "class": "btn inactive"}, "backend_node_id": 1, "frame_id": "f1"},
        {"ref": "r-other", "role": "button", "name": "点赞", "tag": "button", "attrs": {"class": "active"}, "backend_node_id": 2, "frame_id": "f1"},
    ]
    ctx = _ctx(session, DOUYIN_ADAPTER, "like")
    result = await _handler(DOUYIN_ADAPTER, "like")(ctx, {"aweme_id": "764123456789012345"})
    assert result["liked"] is False  # clicked node itself never became pressed


async def test_douyin_reply_new_text_requires_cleared_editor() -> None:
    session = FakeSession()
    session.editors_cleared = False
    session.snapshot_nodes = [
        {"ref": "r-box", "role": "textbox", "name": "评论", "tag": "textarea", "attrs": {}},
        {"ref": "r-send", "role": "button", "name": "发送", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, DOUYIN_ADAPTER, "reply-comment")
    result = await _handler(DOUYIN_ADAPTER, "reply-comment")(
        ctx, {"aweme_id": "764123456789012345", "text": "新回复内容XYZ"}
    )
    assert result["verified"] is False


async def test_douyin_reply_cid_anchors_thread() -> None:
    session = FakeSession()
    session.snapshot_nodes = [
        {"ref": "r-c1", "role": "generic", "name": "第一条评论", "tag": "div", "attrs": {"data-cid": "111"}, "backend_node_id": 11, "frame_id": "f1"},
        {"ref": "r-c2", "role": "generic", "name": "第二条评论", "tag": "div", "attrs": {"data-cid": "222"}, "backend_node_id": 12, "frame_id": "f1"},
        {"ref": "r-reply-2", "role": "button", "name": "回复", "tag": "button", "attrs": {}, "backend_node_id": 22, "frame_id": "f1"},
        {"ref": "r-c3", "role": "generic", "name": "第三条评论", "tag": "div", "attrs": {"data-cid": "333"}, "backend_node_id": 13, "frame_id": "f1"},
        {"ref": "r-reply-3", "role": "button", "name": "回复", "tag": "button", "attrs": {}, "backend_node_id": 23, "frame_id": "f1"},
        {"ref": "r-box", "role": "textbox", "name": "评论", "tag": "textarea", "attrs": {}, "backend_node_id": 24, "frame_id": "f1"},
        {"ref": "r-send", "role": "button", "name": "发送", "tag": "button", "attrs": {}, "backend_node_id": 25, "frame_id": "f1"},
    ]
    ctx = _ctx(session, DOUYIN_ADAPTER, "reply-comment")
    result = await _handler(DOUYIN_ADAPTER, "reply-comment")(
        ctx, {"aweme_id": "764123456789012345", "text": "回复第二条", "cid": "222"}
    )
    assert result["verified"] is True
    assert ("click", "r-reply-2") in session.calls
    assert ("click", "r-reply-3") not in session.calls
    assert ("input", ("r-thread-editor", "回复第二条")) in session.calls

    session2 = FakeSession()
    session2.snapshot_nodes = [dict(n) for n in session.snapshot_nodes]
    ctx2 = _ctx(session2, DOUYIN_ADAPTER, "reply-comment")
    with pytest.raises(SiteError) as exc:
        await _handler(DOUYIN_ADAPTER, "reply-comment")(
            ctx2, {"aweme_id": "764123456789012345", "text": "x", "cid": "999"}
        )
    assert exc.value.code == "target_not_found"
    assert not [c for c in session2.calls if c[0] == "input"]


async def test_douyin_verify_check_and_empty_body_branches() -> None:
    session = FakeSession()
    session.fetch_queue = [
        ("aweme/detail", _envelope({"status_code": 0, "search_nil_type": "verify_check"}))
    ]
    ctx = _ctx(session, DOUYIN_ADAPTER, "detail")
    with pytest.raises(RiskBlockedError) as excinfo:
        await _handler(DOUYIN_ADAPTER, "detail")(ctx, {"aweme_id": "764123456789012345"})
    assert excinfo.value.signal == "verify_check"

    session2 = FakeSession()
    session2.fetch_queue = [
        ("aweme/detail", '{"status": 200, "ok": true, "empty": true, "data": null}')
    ]
    ctx2 = _ctx(session2, DOUYIN_ADAPTER, "detail")
    with pytest.raises(SiteError) as exc:
        await _handler(DOUYIN_ADAPTER, "detail")(ctx2, {"aweme_id": "764123456789012345"})
    assert exc.value.code == "empty_response"


async def test_real_snapshot_attrs_contract() -> None:
    """find_ref_in must work on build_snapshot's real output (f0010)."""
    from cbrowser.agent_executor.refs import build_snapshot
    from cbrowser.agent_executor.sites.runtime import find_ref_in

    entries = build_snapshot(
        target_id="t-1",
        frames=[("f1", "l1")],
        dom_nodes={
            10: ("INPUT", {"type": "file", "id": "up"}, 0),
            11: ("INPUT", {"type": "text", "placeholder": "填写作品标题"}, 0),
            12: ("DIV", {"contenteditable": "true"}, 0),
            13: ("BUTTON", {"aria-pressed": "true"}, 0),
        },
        ax_nodes=[
            {"backendDOMNodeId": 10, "frameId": "", "role": {"value": "button"}, "name": {"value": "上传"}},
            {"backendDOMNodeId": 11, "frameId": "", "role": {"value": "textbox"}, "name": {"value": "标题"}},
            {"backendDOMNodeId": 12, "frameId": "", "role": {"value": "textbox"}, "name": {"value": "正文"}},
            {"backendDOMNodeId": 13, "frameId": "", "role": {"value": "button"}, "name": {"value": "点赞"}},
        ],
        runtime_instance_id="rt-1",
    )
    nodes = [
        {"ref": e.ref, "role": e.role, "name": e.name, "tag": e.tag, "attrs": e.attrs}
        for e in entries
    ]
    assert find_ref_in(nodes, tag="input", attr_contains=("type", "file")) == entries[0].ref
    assert find_ref_in(nodes, attr_contains=("placeholder", "标题")) == entries[1].ref
    assert find_ref_in(nodes, attr_contains=("contenteditable", "true")) == entries[2].ref
    assert entries[3].attrs.get("aria-pressed") == "true"


async def test_douyin_like_inserted_pressed_candidate_not_anchored() -> None:
    session = FakeSession()
    session.insert_pressed_on_click = True
    session.snapshot_nodes = [
        {"ref": "r-like", "role": "button", "name": "点赞", "tag": "button", "attrs": {"aria-pressed": "false"}, "backend_node_id": 1, "frame_id": "f1"},
    ]
    ctx = _ctx(session, DOUYIN_ADAPTER, "like")
    result = await _handler(DOUYIN_ADAPTER, "like")(ctx, {"aweme_id": "764123456789012345"})
    # The inserted pressed candidate at front must not be mistaken for
    # the clicked node (identity anchored from the locate snapshot).
    assert result["liked"] is False


async def test_douyin_like_static_count_first_already_pressed() -> None:
    session = FakeSession()
    session.snapshot_nodes = [
        {"ref": "r-count", "role": "static", "name": "1234 点赞", "tag": "span", "attrs": {}},
        {"ref": "r-like", "role": "button", "name": "点赞", "tag": "button", "attrs": {"aria-pressed": "true"}},
    ]
    ctx = _ctx(session, DOUYIN_ADAPTER, "like")
    result = await _handler(DOUYIN_ADAPTER, "like")(ctx, {"aweme_id": "764123456789012345"})
    assert result["liked"] is True and result["via"] == "already_pressed"


async def test_douyin_reply_server_reject_not_verified() -> None:
    session = FakeSession()
    session.body = "完全同意观点 这条评论的观点"  # text pre-exists (quoted)
    session.editors_cleared = True  # optimistic clear on failed send
    session.append_on_send = False  # server silently rejects
    session.snapshot_nodes = [
        {"ref": "r-box", "role": "textbox", "name": "评论", "tag": "textarea", "attrs": {}},
        {"ref": "r-send", "role": "button", "name": "发送", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, DOUYIN_ADAPTER, "reply-comment")
    result = await _handler(DOUYIN_ADAPTER, "reply-comment")(
        ctx, {"aweme_id": "764123456789012345", "text": "完全同意观点"}
    )
    assert result["verified"] is False


async def test_douyin_reply_delayed_render_verified() -> None:
    session = FakeSession()
    session.delayed_render = True
    session.snapshot_nodes = [
        {"ref": "r-box", "role": "textbox", "name": "评论", "tag": "textarea", "attrs": {}},
        {"ref": "r-send", "role": "button", "name": "发送", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, DOUYIN_ADAPTER, "reply-comment")
    result = await _handler(DOUYIN_ADAPTER, "reply-comment")(
        ctx, {"aweme_id": "764123456789012345", "text": "延迟渲染回复"}
    )
    assert result["verified"] is True


async def test_zhihu_comment_handler_verified_and_rejected() -> None:
    def _session() -> FakeSession:
        s = FakeSession()
        s.snapshot_nodes = [
            {"ref": "r-box", "role": "textbox", "name": "评论", "tag": "textarea", "attrs": {"placeholder": "写评论"}},
            {"ref": "r-send", "role": "button", "name": "发送", "tag": "button", "attrs": {}},
        ]
        return s

    session = _session()
    ctx = _ctx(session, ZHIHU_ADAPTER, "comment")
    result = await _handler(ZHIHU_ADAPTER, "comment")(ctx, {"id": "999888777666555444", "content": "好回答"})
    assert result["state"] == "submitted"

    session2 = _session()
    session2.append_on_send = False
    session2.editors_cleared = True
    ctx2 = _ctx(session2, ZHIHU_ADAPTER, "comment")
    with pytest.raises(SiteError) as exc:
        await _handler(ZHIHU_ADAPTER, "comment")(ctx2, {"id": "999888777666555444", "content": "好回答"})
    assert exc.value.code == "verification_failed"


async def test_zhihu_pin_handler_submitted() -> None:
    session = FakeSession()
    session.snapshot_nodes = [
        {"ref": "r-pin-entry", "role": "button", "name": "发想法", "tag": "button", "attrs": {}},
        {"ref": "r-submit-pin", "role": "button", "name": "发布想法", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, ZHIHU_ADAPTER, "pin")
    result = await _handler(ZHIHU_ADAPTER, "pin")(ctx, {"content": "想法正文"})
    assert result["state"] == "submitted"
    assert ("input", ("r-pin-editor", "想法正文")) in session.calls


async def test_zhihu_write_answer_editor_absent_negative() -> None:
    session = FakeSession()
    session.no_editor = True
    session.snapshot_nodes = [
        {"ref": "r-answer-entry", "role": "button", "name": "写回答", "tag": "button", "attrs": {}, "backend_node_id": 1, "frame_id": "f1"},
        {"ref": "r-comment-box", "role": "textbox", "name": "", "tag": "div", "attrs": {"contenteditable": "true"}, "backend_node_id": 2, "frame_id": "f1"},
    ]
    ctx = _ctx(session, ZHIHU_ADAPTER, "write-answer")
    with pytest.raises(SiteError) as exc:
        await _handler(ZHIHU_ADAPTER, "write-answer")(ctx, {"qid": "123", "content": "答案"})
    assert exc.value.code == "target_not_found"
    assert not [c for c in session.calls if c[0] == "input"]


async def test_zhihu_comment_long_page_beyond_slice_window() -> None:
    session = FakeSession()
    session.body = "长页面填充" * 800  # >2000 chars; appended comment lands past the old window
    session.snapshot_nodes = [
        {"ref": "r-box", "role": "textbox", "name": "评论", "tag": "textarea", "attrs": {"placeholder": "写评论"}},
        {"ref": "r-send", "role": "button", "name": "发送", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, ZHIHU_ADAPTER, "comment")
    result = await _handler(ZHIHU_ADAPTER, "comment")(ctx, {"id": "999888777666555444", "content": "长页回复"})
    assert result["state"] == "submitted"


async def test_zhihu_comment_editor_unmount_selector_miss() -> None:
    session = FakeSession()
    session.unmount_editor_on_send = True
    session.snapshot_nodes = [
        {"ref": "r-box", "role": "textbox", "name": "评论", "tag": "textarea", "attrs": {"placeholder": "写评论"}},
        {"ref": "r-send", "role": "button", "name": "发送", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, ZHIHU_ADAPTER, "comment")
    result = await _handler(ZHIHU_ADAPTER, "comment")(ctx, {"id": "999888777666555444", "content": "好回答"})
    assert result["state"] == "submitted"


async def test_zhihu_pin_with_images_and_missing_file_input(tmp_path: Path) -> None:
    pic = tmp_path / "pic.png"
    pic.write_bytes(b"png")
    session = FakeSession()
    session.snapshot_nodes = [
        {"ref": "r-pin-entry", "role": "button", "name": "发想法", "tag": "button", "attrs": {}},
        {"ref": "r-file", "role": "button", "name": "", "tag": "input", "attrs": {"type": "file"}},
        {"ref": "r-submit-pin", "role": "button", "name": "发布想法", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, ZHIHU_ADAPTER, "pin")
    result = await _handler(ZHIHU_ADAPTER, "pin")(ctx, {"content": "想法", "images": [str(pic)]})
    assert result["state"] == "submitted"
    assert ("set_input_files", ("r-file", ["/exchange/uploads/pic.png"])) in session.calls

    session2 = FakeSession()
    session2.snapshot_nodes = [
        {"ref": "r-pin-entry", "role": "button", "name": "发想法", "tag": "button", "attrs": {}},
        {"ref": "r-submit-pin", "role": "button", "name": "发布想法", "tag": "button", "attrs": {}},
    ]
    ctx2 = _ctx(session2, ZHIHU_ADAPTER, "pin")
    with pytest.raises(SiteError) as exc:
        await _handler(ZHIHU_ADAPTER, "pin")(ctx2, {"content": "想法", "images": [str(pic)]})
    assert exc.value.code == "target_not_found"
    assert not [c for c in session2.calls if c[0] in ("input", "set_input_files")]


async def test_douyin_reply_long_page_beyond_slice_window() -> None:
    session = FakeSession()
    session.body = "长页面填充" * 800
    session.snapshot_nodes = [
        {"ref": "r-box", "role": "textbox", "name": "评论", "tag": "textarea", "attrs": {}},
        {"ref": "r-send", "role": "button", "name": "发送", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, DOUYIN_ADAPTER, "reply-comment")
    result = await _handler(DOUYIN_ADAPTER, "reply-comment")(
        ctx, {"aweme_id": "764123456789012345", "text": "长页回复内容"}
    )
    assert result["verified"] is True


async def test_douyin_dm_read_peer_missing_negative() -> None:
    session = FakeSession()
    session.snapshot_nodes = [
        {"ref": "r-other", "role": "button", "name": "别人会话", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, DOUYIN_ADAPTER, "dm-read")
    with pytest.raises(SiteError) as exc:
        await _handler(DOUYIN_ADAPTER, "dm-read")(ctx, {"peer": "不存在"})
    assert exc.value.code == "target_not_found"


async def test_douyin_reply_preexisting_text_not_verified() -> None:
    session = FakeSession()
    session.body = "这条评论说的对 完全同意观点"
    session.editors_cleared = False
    session.snapshot_nodes = [
        {"ref": "r-search", "role": "textbox", "name": "搜索", "tag": "input", "attrs": {}},
        {"ref": "r-box", "role": "textbox", "name": "评论", "tag": "textarea", "attrs": {}},
        {"ref": "r-send", "role": "button", "name": "发送", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, DOUYIN_ADAPTER, "reply-comment")
    result = await _handler(DOUYIN_ADAPTER, "reply-comment")(
        ctx, {"aweme_id": "764123456789012345", "text": "完全同意观点"}
    )
    # Text pre-existed and the editor never cleared: no false success.
    assert result["verified"] is False
    # Input went to the comment box, not the search box.
    assert ("input", ("r-box", "完全同意观点")) in session.calls


async def test_douyin_dm_send_substring_peer_refuses() -> None:
    session = FakeSession()
    session.snapshot_nodes = [
        {"ref": "r-other", "role": "button", "name": "张三推荐", "tag": "button", "attrs": {}},
        {"ref": "r-box", "role": "textbox", "name": "消息输入", "tag": "textarea", "attrs": {}},
        {"ref": "r-send", "role": "button", "name": "发送", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, DOUYIN_ADAPTER, "dm-send")
    with pytest.raises(SiteError) as exc:
        await _handler(DOUYIN_ADAPTER, "dm-send")(ctx, {"text": "你好", "peer": "张三"})
    assert exc.value.code == "target_not_found"
    assert not [c for c in session.calls if c[0] in ("input", "click")]


async def test_zhihu_write_answer_editor_diff_and_verify() -> None:
    session = FakeSession()
    session.snapshot_nodes = [
        {"ref": "r-entry", "role": "button", "name": "写回答", "tag": "button", "attrs": {}},
        {"ref": "r-comment-box", "role": "textbox", "name": "", "tag": "div", "attrs": {"contenteditable": "true"}},
        {"ref": "r-submit-answer", "role": "button", "name": "发布回答", "tag": "button", "attrs": {}},
    ]
    # Entry ref must be the fake's hook ref.
    session.snapshot_nodes[0]["ref"] = "r-answer-entry"
    ctx = _ctx(session, ZHIHU_ADAPTER, "write-answer")
    result = await _handler(ZHIHU_ADAPTER, "write-answer")(ctx, {"qid": "123", "content": "答案正文"})
    assert result["state"] == "submitted"
    assert ("input", ("r-editor", "答案正文")) in session.calls


async def test_zhihu_article_publish_verified() -> None:
    session = FakeSession()
    session.body = "草稿已保存"
    session.snapshot_nodes = [
        {"ref": "r-title", "role": "textbox", "name": "", "tag": "textarea", "attrs": {"placeholder": "请输入标题"}},
        {"ref": "r-body", "role": "textbox", "name": "", "tag": "div", "attrs": {"contenteditable": "true"}},
        {"ref": "r-pub", "role": "button", "name": "发布", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, ZHIHU_ADAPTER, "write-article", publish=True, confirm=True)
    result = await _handler(ZHIHU_ADAPTER, "write-article")(ctx, {"title": "标题", "content": "正文"})
    assert result["state"] == "published"
