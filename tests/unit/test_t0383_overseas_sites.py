"""t0383: twitter / youtube / linux_do / v2ex / reddit adapters."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pytest

from cbrowser.agent_executor.sites.cli import run_site_command
from cbrowser.agent_executor.sites.errors import RiskBlockedError, SiteError
from cbrowser.agent_executor.sites.linux_do import LINUX_DO_ADAPTER
from cbrowser.agent_executor.sites.reddit import REDDIT_ADAPTER
from cbrowser.agent_executor.sites.registry import load_registry
from cbrowser.agent_executor.sites.runtime import EnvCredentialProvider, SiteContext
from cbrowser.agent_executor.sites.twitter import (
    TWITTER_ADAPTER,
    extract_query_id,
    orig_image_url,
    pick_best_variant,
)
from cbrowser.agent_executor.sites.v2ex import V2EX_ADAPTER
from cbrowser.agent_executor.sites.youtube import (
    YOUTUBE_ADAPTER,
    extract_balanced_json,
    pick_pot_url,
    sapisidhash,
)


def _envelope(data: Any, *, status: int = 200) -> str:
    return json.dumps({"status": status, "ok": status < 400, "empty": False, "data": data}, ensure_ascii=False)


class FakeSession:
    def __init__(self) -> None:
        self.profile_id = "prf_fake"
        self.runtime_instance_id = "rt-1"
        self.active_target_id: str | None = None
        self.targets: list[dict] = [{"target_id": "t-1", "url": "about:blank"}]
        self.url = "about:blank"
        self.title = ""
        self.body = ""
        self.cookie = "ct0=csrf-token; twid=u%3D12345"
        self.calls: list[tuple[str, Any]] = []
        self.fetched_urls: list[str] = []
        self.fetch_queue: list[tuple[str, str]] = []
        self.snapshot_nodes: list[dict] = []
        self.dom_values: dict[str, Any] = {}
        self.last_input_text = ""
        self.toast_links: list[str] = []
        self.html_hint = ""
        self.initial_data: Any = None
        self.logged_in_eval = True
        self.checkin_calls = 0

    async def list_targets(self) -> list[dict]:
        return list(self.targets)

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
        value = True
        if "innerText.includes" in expression:
            m = re.search(r"includes\(('(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\")\)", expression)
            needle = m.group(1)[1:-1] if m else ""
            value = needle in self.body
        if not value:
            raise SiteError("step_timeout", "fake wait_for unsatisfied")
        return {"value": value}

    async def wait_for_target_count(self, count: int, timeout_ms: int) -> dict:
        if len(self.targets) >= count:
            return {"count": len(self.targets), "targets": [t["target_id"] for t in self.targets]}
        raise SiteError("step_timeout", "fake target count")

    async def snapshot(self, target_id: str) -> dict:
        self.calls.append(("snapshot", target_id))
        return {"target_id": target_id, "nodes": list(self.snapshot_nodes)}

    def _resolve(self, ref: str) -> dict | None:
        if ref.startswith("f0e"):
            try:
                return self.snapshot_nodes[int(ref[3:])]
            except (ValueError, IndexError):
                return None
        return next((n for n in self.snapshot_nodes if n.get("ref") == ref), None)

    async def click(self, target_id: str, ref: str) -> dict:
        self.calls.append(("click", ref))
        node = self._resolve(ref)
        name = str(node.get("name", "")) if node else ""
        if name in ("Save Draft", "Update Draft") or ref == "r-save":
            self.url += "&draft=1"
        if name == "Save":
            if getattr(self, "save_persists", True):
                self.draft_saved_text = self.last_input_text
                self.snapshot_nodes = [
                    n for n in self.snapshot_nodes if n.get("backend_node_id") not in (950, 951)
                ]
            else:
                self.draft_saved_text = ""
            self.reopened = False
        if name in ("Join the conversation", "Reply") and getattr(self, "draft_saved_text", ""):
            self.reopened = True
        if name == "Join the conversation":
            if not any(n.get("backend_node_id") == 950 for n in self.snapshot_nodes):
                self.snapshot_nodes.append(
                    {"ref": "r-editor", "role": "textbox", "name": "", "tag": "div", "attrs": {"contenteditable": "true"}, "backend_node_id": 950, "frame_id": "f1"}
                )
        if name == "Reply":
            if not any(n.get("backend_node_id") == 951 for n in self.snapshot_nodes):
                self.snapshot_nodes.append(
                    {"ref": "r-reply-editor", "role": "textbox", "name": "", "tag": "div", "attrs": {"contenteditable": "true"}, "backend_node_id": 951, "frame_id": "f1"}
                )
        if ref == "r-tweetbtn" and not getattr(self, "no_toast", False):
            self.toast_links = ["https://x.com/u/status/999888777"]
            self.body += "你的帖子已发送"
        if name == "Save" and self.last_input_text:
            self.body += self.last_input_text
        if name == "创建主题" and getattr(self, "created_title", ""):
            self.body += self.created_title
        if name in ("发送", "发布回复") and self.last_input_text:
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
        self.calls.append(("extract", expression))
        if expression.startswith("location.href ="):
            self.url = json.loads(expression.split("=", 1)[1].strip())
            return {"value": self.url}
        if expression == "location.href":
            return {"value": self.url}
        if expression == "document.title":
            return {"value": self.title}
        if expression == "document.cookie":
            return {"value": self.cookie}
        if "client-web/main." in expression:
            # Model the page JS: return only the window around the
            # requested operationName if the bundle contains it.
            bundle = getattr(
                self,
                "bundle_text",
                'queryId:"QIDvalue123",operationName:"TweetDetail" '
                'queryId:"QIDuser456",operationName:"UserByRestId" '
                'queryId:"QIDuser789",operationName:"UserByScreenName"',
            )
            op_match = re.search(r'const OP = "([^"]+)"', expression)
            op = op_match.group(1) if op_match else ""
            idx = bundle.find(f'operationName:"{op}"')
            if idx < 0:
                return {"value": []}
            return {"value": [bundle[max(0, idx - 500): idx + 60]]}
        if "challenges.cloudflare.com" in expression and "querySelector" in expression:
            return {"value": bool(getattr(self, "turnstile_present", False))}
        if "_captcha" in expression and "querySelector" in expression:
            return {"value": bool(getattr(self, "captcha_present", False))}
        if "return e ? !(" in expression:
            miss = re.search(r"\)\s*:\s*(true|false)\s*;", expression)
            selector = None
            qs_at = expression.find("querySelector(")
            if qs_at >= 0:
                try:
                    selector, _ = json.JSONDecoder().raw_decode(
                        expression[qs_at + len("querySelector("):].lstrip()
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
        if ".every(" in expression:
            return {"value": getattr(self, "editors_cleared", True)}
        if "els.some" in expression:
            m = re.search(r"includes\((\"(?:[^\"\\]|\\.)*\")\)", expression)
            needle = json.loads(m.group(1)) if m else ""
            saved = getattr(self, "draft_saved_text", "")
            return {"value": bool(saved and getattr(self, "reopened", False) and needle in saved)}
        if 'input[name="once"]' in expression:
            return {"value": getattr(self, "once_value", "12345")}
        if "getEntriesByType('resource')" in expression:
            seq = getattr(self, "resource_sequence", None)
            if seq:
                return {"value": seq.pop(0)}
            return {"value": getattr(self, "resource_urls", [])}
        if "fetch(location.origin" in expression:
            return {"value": getattr(self, "watch_html", "")}
        if "ytInitialData" in expression:
            return {"value": self.initial_data}
        if "LOGGED_IN" in expression:
            return {"value": self.logged_in_eval}
        if "INNERTUBE_API_KEY" in expression:
            return {"value": {"key": "APIKEY", "context": {"client": {"hl": "en"}}}}
        if "value*=" in expression and "领取" in expression:
            return {"value": bool(getattr(self, "checkin_never_clears", False))}
        if "mission/daily/redeem" in expression and "present" in expression:
            self.checkin_calls += 1
            if getattr(self, "checkin_never_clears", False):
                return {"value": {"present": True, "once": "777", "href": ""}}
            if self.checkin_calls == 1:
                return {"value": {"present": True, "once": "777", "href": ""}}
            return {"value": {"present": False}}
        if "toast" in expression and "/status/" in expression:
            return {"value": list(self.toast_links)}
        if "#save-draft-button" in expression:
            drafted = "draft" in self.url
            return {"value": {"url": self.url, "btn": "Update Draft" if drafted else "Save Draft"}}
        if "innerText.slice(0, 2000)" in expression or expression == "(document.body ? document.body.innerText : '')":
            if expression == "(document.body ? document.body.innerText : '')":
                return {"value": self.body}
            return {"value": f"{self.url}\n{self.title}\n{self.body[:2000]}"}
        if "innerText.slice(0, 500)" in expression:
            return {"value": self.body[:500]}
        if "document.documentElement.innerHTML" in expression:
            return {"value": self.html_hint}
        if "fetch(init.url" in expression:
            assert expression.strip().startswith("(async () =>")
            init = json.loads(expression.split("const init = ", 1)[1].split(";\n", 1)[0])
            url = str(init["url"])
            self.fetched_urls.append(url)
            if "current.json" in url and "Just a moment" in self.title:
                return {"value": '{"status": 403, "ok": false, "non_json": true, "body_preview": "cf"}'}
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
    def __init__(self, *, proxy_id: str | None = "prx_1") -> None:
        self._proxy_id = proxy_id
        self.pushed: list[tuple[str, str]] = []

    async def get_profile(self, selector: str) -> dict:
        return {"profile_id": "prf_fake", "proxy_id": self._proxy_id}

    async def push_artifact(self, selector: str, path: Any, remote_name: str | None = None) -> dict:
        name = remote_name or Path(str(path)).name
        self.pushed.append((selector, name))
        return {"sandbox_path": f"/exchange/uploads/{name}"}


def _ctx(session: FakeSession, adapter: Any, action_name: str, *, control: Any = None, **kw: Any) -> SiteContext:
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
        credential_provider=EnvCredentialProvider(),
        poll_interval=0.01,
        **kw,
    )


def _handler(adapter: Any, name: str):
    action = adapter.action(name)
    assert action is not None and action.handler is not None
    return action.handler


def test_registry_overseas_sites() -> None:
    registry = load_registry(include_env=False)
    expected = {
        "twitter": {"status", "search-users", "user", "search", "user-tweets", "tweet", "media", "post", "reply"},
        "youtube": {"status", "home", "subscriptions", "history", "playlist", "search", "channel", "video", "comments", "subtitle"},
        "linux_do": {"status", "search", "topics", "categories", "tags", "topic", "user-topics", "user-replies", "login", "create-topic", "reply"},
        "v2ex": {"status", "hot", "latest", "nodes", "topics", "replies", "member", "me", "notifications", "login", "daily-checkin", "create-topic", "reply"},
        "reddit": {"status", "search", "feed", "post", "draft-post", "draft-comment", "draft-reply"},
    }
    for name, actions in expected.items():
        adapter = registry.require(name)
        assert adapter.network_policy == "overseas_proxy"
        assert {a.name for a in adapter.actions} == actions


async def test_schema_cli_all_five_sites(capsys) -> None:
    adapters = {
        "twitter": TWITTER_ADAPTER,
        "youtube": YOUTUBE_ADAPTER,
        "linux_do": LINUX_DO_ADAPTER,
        "v2ex": V2EX_ADAPTER,
        "reddit": REDDIT_ADAPTER,
    }
    for site, adapter in adapters.items():
        code = await run_site_command(["schema", site])
        payload = json.loads(capsys.readouterr().out.strip())
        assert code == 0, payload
        assert {a["name"] for a in payload["data"]["actions"]} == {
            a.name for a in adapter.actions
        }


async def test_profile_required_for_overseas_action(capsys) -> None:
    code = await run_site_command(
        ["twitter", "status"],
        session_factory=lambda **kw: FakeSession(),
        control_factory=lambda **kw: FakeControl(),
    )
    payload = json.loads(capsys.readouterr().out.strip())
    assert code != 0 and payload["error"]["code"] == "profile_required"


# -- twitter -------------------------------------------------------------------


def test_twitter_pure_helpers() -> None:
    bundle = 'x({queryId:"abcDEF123_-",operationName:"TweetDetail"});y({queryId:"zzz",operationName:"UserByRestId"})'
    assert extract_query_id(bundle, "TweetDetail") == "abcDEF123_-"
    assert extract_query_id(bundle, "UserByScreenName") is None
    variants = [
        {"content_type": "video/mp4", "bitrate": 256000, "url": "low.mp4"},
        {"content_type": "application/x-mpegURL", "bitrate": 9999999, "url": "playlist.m3u8"},
        {"content_type": "video/mp4", "bitrate": 2176000, "url": "hd.mp4"},
    ]
    assert pick_best_variant(variants) == "hd.mp4"
    assert orig_image_url("https://pbs.twimg.com/media/X.jpg") == "https://pbs.twimg.com/media/X.jpg?name=orig"
    assert orig_image_url("https://pbs.twimg.com/media/X.jpg?name=small") == "https://pbs.twimg.com/media/X.jpg?name=orig"


def test_youtube_parse_home_lockup_metadata_shape() -> None:
    from cbrowser.agent_executor.sites.youtube import parse_home_videos

    data = {
        "contents": [
            {
                "lockupViewModel": {
                    "contentId": "VID12345678",
                    "metadata": {
                        "lockupMetadataViewModel": {
                            "title": {"content": "真实标题"},
                            "metadata": {"rows": [{"textParts": [{"text": "频道名"}, {"text": " · "}, {"text": "1万观看"}]}]},
                        }
                    },
                }
            }
        ]
    }
    items = parse_home_videos(data)
    assert items[0]["video_id"] == "VID12345678"
    assert items[0]["title"] == "真实标题"
    assert items[0]["channel"] == "频道名"


def test_youtube_pure_helpers() -> None:
    expected = hashlib.sha1(b"1700000000 SAPISIDVALUE https://www.youtube.com").hexdigest()
    assert sapisidhash("SAPISIDVALUE", 1700000000) == f"1700000000_{expected}"
    html = 'pre ytInitialPlayerResponse = {"a": "brace } inside", "b": {"c": 1}}; tail'
    parsed = extract_balanced_json(html, "ytInitialPlayerResponse")
    assert parsed == {"a": "brace } inside", "b": {"c": 1}}
    urls = [
        "https://www.youtube.com/api/timedtext?v=OTHER&pot=abc",
        "https://www.youtube.com/api/timedtext?v=VID1&pot=xyz",
        "https://www.youtube.com/api/timedtext?v=VID1",
    ]
    assert pick_pot_url(urls, "VID1").endswith("pot=xyz")


async def test_twitter_post_gate_and_order(tmp_path: Path) -> None:
    media = tmp_path / "v.mp4"
    media.write_bytes(b"v")
    session = FakeSession()
    control = FakeControl()
    ctx = _ctx(session, TWITTER_ADAPTER, "post", control=control, publish=True, confirm=False)
    with pytest.raises(SiteError) as exc:
        await _handler(TWITTER_ADAPTER, "post")(ctx, {"text": "hi", "media": [str(media)]})
    assert exc.value.code == "confirmation_required"
    assert control.pushed == [] and session.calls == []

    session2 = FakeSession()
    session2.snapshot_nodes = [
        {"ref": "r-file", "role": "button", "name": "", "tag": "input", "attrs": {"type": "file", "data-testid": "fileInput"}},
        {"ref": "r-text", "role": "textbox", "name": "", "tag": "div", "attrs": {"data-testid": "tweetTextarea_0"}},
        {"ref": "r-tweetbtn", "role": "button", "name": "发帖", "tag": "button", "attrs": {"data-testid": "tweetButtonInline"}},
    ]
    control2 = FakeControl()
    ctx2 = _ctx(session2, TWITTER_ADAPTER, "post", control=control2, publish=True, confirm=True)
    result = await _handler(TWITTER_ADAPTER, "post")(ctx2, {"text": "hello", "media": [str(media)]})
    assert result["state"] == "published"
    assert control2.pushed == [("Demo", "v.mp4")]
    assert ("set_input_files", ("r-file", ["/exchange/uploads/v.mp4"])) in session2.calls
    methods = [m for m, _ in session2.calls]
    assert methods.index("set_input_files") < methods.index("input")


async def test_twitter_post_timeout_no_retry(tmp_path: Path) -> None:
    session = FakeSession()
    session.no_toast = True
    session.snapshot_nodes = [
        {"ref": "r-text", "role": "textbox", "name": "", "tag": "div", "attrs": {"data-testid": "tweetTextarea_0"}},
        {"ref": "r-tweetbtn", "role": "button", "name": "发帖", "tag": "button", "attrs": {"data-testid": "tweetButtonInline"}},
    ]
    ctx = _ctx(session, TWITTER_ADAPTER, "post", publish=True, confirm=True)
    with pytest.raises(SiteError) as exc:
        await _handler(TWITTER_ADAPTER, "post")(ctx, {"text": "hello"})
    assert exc.value.code == "verification_failed"
    assert session.calls.count(("click", "r-tweetbtn")) == 1


# -- linux.do / v2ex ------------------------------------------------------------


async def test_linux_do_cf_wait_then_status() -> None:
    session = FakeSession()
    session.title = "Just a moment..."
    session.fetch_queue = [
        ("/session/current.json", _envelope({"current_user": {"id": 7, "username": "u", "trust_level": 2}}))
    ]

    async def _clear() -> None:
        await asyncio.sleep(0.05)
        session.title = "Linux.do"

    task = asyncio.create_task(_clear())
    ctx = _ctx(session, LINUX_DO_ADAPTER, "status")
    result = await _handler(LINUX_DO_ADAPTER, "status")(ctx, {})
    await task
    assert result["logged_in"] is True and result["username"] == "u"


async def test_linux_do_rate_limit_breaks() -> None:
    session = FakeSession()
    session.fetch_queue = [("/session/current.json", _envelope({}, status=429))]
    ctx = _ctx(session, LINUX_DO_ADAPTER, "status")
    with pytest.raises(RiskBlockedError) as excinfo:
        await _handler(LINUX_DO_ADAPTER, "status")(ctx, {})
    assert excinfo.value.signal == "rate_limited"


async def test_linux_do_login_turnstile_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CBROWSER_SITE_CREDENTIAL_LINUX_DO_USERNAME", "u1")
    monkeypatch.setenv("CBROWSER_SITE_CREDENTIAL_LINUX_DO_PASSWORD", "p1-secret")
    session = FakeSession()
    session.turnstile_present = True
    ctx = _ctx(session, LINUX_DO_ADAPTER, "login")
    with pytest.raises(RiskBlockedError) as exc:
        await _handler(LINUX_DO_ADAPTER, "login")(ctx, {"credential_alias": "linux.do"})
    assert exc.value.signal == "turnstile"
    assert not [c for c in session.calls if c[0] == "input"]


async def test_v2ex_login_captcha_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CBROWSER_SITE_CREDENTIAL_V2EX_COM_USERNAME", "u1")
    monkeypatch.setenv("CBROWSER_SITE_CREDENTIAL_V2EX_COM_PASSWORD", "p1-secret")
    session = FakeSession()
    session.captcha_present = True
    ctx = _ctx(session, V2EX_ADAPTER, "login")
    with pytest.raises(RiskBlockedError) as exc:
        await _handler(V2EX_ADAPTER, "login")(ctx, {"credential_alias": "v2ex.com"})
    assert exc.value.signal == "captcha"
    assert not [c for c in session.calls if c[0] == "input"]


async def test_linux_do_reply_default_no_post() -> None:
    session = FakeSession()
    ctx = _ctx(session, LINUX_DO_ADAPTER, "reply")
    result = await _handler(LINUX_DO_ADAPTER, "reply")(ctx, {"topic_id": 42, "raw": "回复内容"})
    assert result["state"] == "awaiting_confirmation"
    assert session.fetched_urls == []


# -- reddit ----------------------------------------------------------------------


def test_reddit_has_no_submit_actions() -> None:
    levels = {a.level for a in REDDIT_ADAPTER.actions}
    assert levels <= {"read", "draft"}
    write_names = {a.name for a in REDDIT_ADAPTER.actions if a.level == "write"}
    assert write_names == set()


async def test_reddit_draft_post_saves_only() -> None:
    session = FakeSession()
    session.snapshot_nodes = [
        {"ref": "r-titlehost", "role": "generic", "name": "", "tag": "POST-COMPOSER-TITLE", "attrs": {"class": "block"}},
        {"ref": "r-body", "role": "textbox", "name": "Post body text field", "tag": "div", "attrs": {"contenteditable": "true"}},
        {"ref": "r-save", "role": "generic", "name": "", "tag": "R-POST-FORM-SUBMIT-BUTTON", "attrs": {"id": "save-draft-button"}},
        {"ref": "r-submit", "role": "button", "name": "Post", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, REDDIT_ADAPTER, "draft-post")
    result = await _handler(REDDIT_ADAPTER, "draft-post")(
        ctx, {"community": "test", "title": "标题", "body": "正文"}
    )
    assert result["state"] == "draft"
    clicked = [a for m, a in session.calls if m == "click"]
    assert "r-save" in clicked and "r-submit" not in clicked
    pressed = "".join(str(a) for m, a in session.calls if m == "press_key")
    assert pressed == "标题"
    assert ("input", ("r-body", "正文")) in session.calls


async def test_reddit_draft_comment_cancel_save_only() -> None:
    session = FakeSession()
    session.snapshot_nodes = [
        {"ref": "r-join", "role": "button", "name": "Join the conversation", "tag": "button", "attrs": {}},
        {"ref": "r-cancel", "role": "button", "name": "Cancel", "tag": "button", "attrs": {}},
        {"ref": "r-save", "role": "button", "name": "Save", "tag": "button", "attrs": {}},
        {"ref": "r-comment-btn", "role": "button", "name": "Comment", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, REDDIT_ADAPTER, "draft-comment")
    result = await _handler(REDDIT_ADAPTER, "draft-comment")(
        ctx, {"url": "https://www.reddit.com/r/test/comments/abc/post/", "text": "草稿评论"}
    )
    assert result["state"] == "draft"
    clicked = [a for m, a in session.calls if m == "click"]
    assert "r-cancel" in clicked and "r-save" in clicked
    assert "r-comment-btn" not in clicked
    assert ("input", ("r-editor", "草稿评论")) in session.calls


async def test_twitter_tweet_detail_anchors_focal_id() -> None:
    session = FakeSession()
    session.bundle_text = (
        'queryId:"ZXQUNIQUE42",operationName:"TweetDetail" '
        'queryId:"QIDuser456",operationName:"UserByRestId"'
    )
    session.fetch_queue = [
        (
            "TweetDetail",
            _envelope(
                {
                    "data": {
                        "threaded_conversation_with_injections_v2": {
                            "instructions": [
                                {
                                    "entries": [
                                        {"content": {"itemContent": {"tweet_results": {"result": {"rest_id": "111", "legacy": {"id_str": "111", "full_text": "父推文"}}}}}},
                                        {"content": {"itemContent": {"tweet_results": {"result": {"rest_id": "999", "legacy": {"id_str": "999", "full_text": "焦点推文", "extended_entities": {"media": [{"type": "video", "media_url_https": "p.jpg", "video_info": {"variants": [{"content_type": "video/mp4", "bitrate": 100, "url": "lo.mp4"}, {"content_type": "video/mp4", "bitrate": 2000, "url": "hi.mp4"}]}}]}}}}}}},
                                    ]
                                }
                            ]
                        }
                    }
                }
            )
        )
    ]
    ctx = _ctx(session, TWITTER_ADAPTER, "tweet")
    result = await _handler(TWITTER_ADAPTER, "tweet")(ctx, {"tweet_id": "999"})
    assert result["tweet_id"] == "999"
    assert result["text"] == "焦点推文"
    assert result["media"][0]["url"] == "hi.mp4"
    # The unique bundle qid must reach the request URL verbatim: a
    # hard-coded qid in production cannot pass this.
    assert any("/ZXQUNIQUE42/TweetDetail" in u for u in session.fetched_urls)


async def test_twitter_status_happy_path_uses_bundle_qid() -> None:
    session = FakeSession()
    session.fetch_queue = [
        (
            "UserByRestId",
            _envelope(
                {
                    "data": {
                        "user": {
                            "result": {
                                "rest_id": "12345",
                                "core": {"screen_name": "TuTouPower", "name": "TuTouPower"},
                                "legacy": {"id_str": "12345", "screen_name": "TuTouPower", "followers_count": 3},
                            }
                        }
                    }
                }
            )
        )
    ]
    ctx = _ctx(session, TWITTER_ADAPTER, "status")
    result = await _handler(TWITTER_ADAPTER, "status")(ctx, {})
    assert result["logged_in"] is True
    assert result["user"]["screen_name"] == "TuTouPower"
    assert any("/QIDuser456/UserByRestId" in u for u in session.fetched_urls)


async def test_twitter_unknown_operation_qid_raises() -> None:
    session = FakeSession()
    session.bundle_text = 'queryId:"abc",operationName:"TweetDetail"'
    ctx = _ctx(session, TWITTER_ADAPTER, "status")
    # UserByRestId not in bundle -> dynamic extraction fails structurally.
    with pytest.raises(SiteError) as exc:
        await _handler(TWITTER_ADAPTER, "status")(ctx, {})
    assert exc.value.code == "cdp_error"


async def test_youtube_video_never_navigates_to_watch() -> None:
    session = FakeSession()
    session.watch_html = (
        'x ytInitialPlayerResponse = {"videoDetails": {"title": "T", "author": "A"},'
        ' "playabilityStatus": {"status": "LOGIN_REQUIRED"}};'
    )
    ctx = _ctx(session, YOUTUBE_ADAPTER, "video")
    result = await _handler(YOUTUBE_ADAPTER, "video")(ctx, {"video_id": "VID1234567"})
    assert result["title"] == "T"
    # LOGIN_REQUIRED without badge-gated playback is not members-only (f0014).
    assert result["members_only"] is False
    assert not any(
        m in ("new_page", "navigate") and isinstance(a, str) and "/watch?v=" in a
        for m, a in session.calls
    )


async def test_youtube_subtitle_polls_for_pot() -> None:
    session = FakeSession()
    session.resource_sequence = [
        [],
        ["https://www.youtube.com/api/timedtext?v=VID1234567&pot=tok123"],
    ]
    session.fetch_queue = [
        (
            "timedtext",
            _envelope({"events": [{"tStartMs": 0, "dDurationMs": 1000, "segs": [{"utf8": "你好"}]}]}),
        )
    ]
    ctx = _ctx(session, YOUTUBE_ADAPTER, "subtitle")
    result = await _handler(YOUTUBE_ADAPTER, "subtitle")(ctx, {"video_id": "VID1234567"})
    assert result["available"] is True
    assert result["lines"][0]["text"] == "你好"


async def test_v2ex_daily_checkin_flow() -> None:
    session = FakeSession()
    ctx = _ctx(session, V2EX_ADAPTER, "daily-checkin", confirm=True)
    result = await _handler(V2EX_ADAPTER, "daily-checkin")(ctx, {})
    assert result["checked_in"] is True
    # The redeem navigation itself (not just JS text) must have happened.
    assert any(
        m in ("navigate", "new_page") and isinstance(a, str) and "redeem?once=777" in a
        for m, a in session.calls
    )

    session2 = FakeSession()
    ctx2 = _ctx(session2, V2EX_ADAPTER, "daily-checkin", confirm=False)
    with pytest.raises(SiteError) as exc:
        await _handler(V2EX_ADAPTER, "daily-checkin")(ctx2, {})
    assert exc.value.code == "confirmation_required"
    assert session2.calls == []


async def test_v2ex_reply_once_missing_and_default_gate() -> None:
    session = FakeSession()
    session.once_value = ""
    session.snapshot_nodes = [
        {"ref": "r-body", "role": "textbox", "name": "", "tag": "textarea", "attrs": {}},
    ]
    ctx = _ctx(session, V2EX_ADAPTER, "reply", publish=True, confirm=True)
    with pytest.raises(SiteError) as exc:
        await _handler(V2EX_ADAPTER, "reply")(ctx, {"topic_id": 42, "content": "回复"})
    assert exc.value.code == "target_not_found"
    assert not [c for c in session.calls if c[0] == "input"]


async def test_linux_do_create_topic_default_gate() -> None:
    session = FakeSession()
    ctx = _ctx(session, LINUX_DO_ADAPTER, "create-topic")
    result = await _handler(LINUX_DO_ADAPTER, "create-topic")(
        ctx, {"title": "t", "raw": "正文"}
    )
    assert result["state"] == "awaiting_confirmation"
    assert session.fetched_urls == [] and session.calls == []

    session2 = FakeSession()
    ctx2 = _ctx(session2, LINUX_DO_ADAPTER, "create-topic", publish=True, confirm=False)
    with pytest.raises(SiteError) as exc:
        await _handler(LINUX_DO_ADAPTER, "create-topic")(ctx2, {"title": "t", "raw": "x"})
    assert exc.value.code == "confirmation_required"
    assert session2.calls == []


async def test_twitter_reply_default_no_submit() -> None:
    session = FakeSession()
    session.snapshot_nodes = [
        {"ref": "r-text", "role": "textbox", "name": "", "tag": "div", "attrs": {"data-testid": "tweetTextarea_0"}},
        {"ref": "r-tweetbtn", "role": "button", "name": "发帖", "tag": "button", "attrs": {"data-testid": "tweetButtonInline"}},
    ]
    ctx = _ctx(session, TWITTER_ADAPTER, "reply")
    result = await _handler(TWITTER_ADAPTER, "reply")(
        ctx, {"tweet_id": "999", "text": "回复草稿"}
    )
    assert result["state"] == "awaiting_confirmation"
    assert ("click", "r-tweetbtn") not in session.calls


async def test_reddit_draft_save_not_persisted_refuses() -> None:
    session = FakeSession()
    session.save_persists = False
    session.snapshot_nodes = [
        {"ref": "r-join", "role": "button", "name": "Join the conversation", "tag": "button", "attrs": {}},
        {"ref": "r-cancel", "role": "button", "name": "Cancel", "tag": "button", "attrs": {}},
        {"ref": "r-save", "role": "button", "name": "Save", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, REDDIT_ADAPTER, "draft-comment")
    with pytest.raises(SiteError) as exc:
        await _handler(REDDIT_ADAPTER, "draft-comment")(
            ctx, {"url": "https://www.reddit.com/r/test/comments/abc/post/", "text": "草稿评论"}
        )
    assert exc.value.code == "verification_failed"


async def test_v2ex_create_topic_baseline_and_once() -> None:
    session = FakeSession()
    session.body = "侧栏 《我的主题》 讨论"
    session.created_title = ""
    session.snapshot_nodes = [
        {"ref": "r-title", "role": "textbox", "name": "", "tag": "input", "attrs": {"placeholder": "标题"}},
        {"ref": "r-body", "role": "textbox", "name": "", "tag": "textarea", "attrs": {}},
        {"ref": "r-create", "role": "button", "name": "创建主题", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, V2EX_ADAPTER, "create-topic", publish=True, confirm=True)
    with pytest.raises(SiteError) as exc:
        await _handler(V2EX_ADAPTER, "create-topic")(
            ctx, {"title": "我的主题", "content": "正文"}
        )
    assert exc.value.code == "verification_failed"

    session2 = FakeSession()
    session2.once_value = ""
    session2.snapshot_nodes = list(session.snapshot_nodes)
    ctx2 = _ctx(session2, V2EX_ADAPTER, "create-topic", publish=True, confirm=True)
    with pytest.raises(SiteError) as exc2:
        await _handler(V2EX_ADAPTER, "create-topic")(
            ctx2, {"title": "t", "content": "c"}
        )
    assert exc2.value.code == "target_not_found"


async def test_linux_do_create_topic_publish_verified() -> None:
    session = FakeSession()
    session.dom_values = {"csrf-token": "tok123"}
    session.fetch_queue = [
        ("/posts.json", _envelope({"post": {"id": 55, "topic_id": 42}}))
    ]
    ctx = _ctx(session, LINUX_DO_ADAPTER, "create-topic", publish=True, confirm=True)
    result = await _handler(LINUX_DO_ADAPTER, "create-topic")(
        ctx, {"title": "标题", "raw": "正文"}
    )
    assert result["state"] == "published" and result["post_id"] == 55
    assert any("/posts.json" in u for u in session.fetched_urls)


async def test_v2ex_reply_handler_paths() -> None:
    session = FakeSession()
    session.snapshot_nodes = [
        {"ref": "r-body", "role": "textbox", "name": "", "tag": "textarea", "attrs": {}},
        {"ref": "r-sendreply", "role": "button", "name": "发布回复", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, V2EX_ADAPTER, "reply", publish=False, confirm=False)
    result = await _handler(V2EX_ADAPTER, "reply")(ctx, {"topic_id": 42, "content": "回复正文"})
    assert result["state"] == "awaiting_confirmation"
    assert ("click", "r-sendreply") not in session.calls

    session2 = FakeSession()
    session2.snapshot_nodes = [
        {"ref": "r-body", "role": "textbox", "name": "", "tag": "textarea", "attrs": {}},
        {"ref": "r-sendreply", "role": "button", "name": "发布回复", "tag": "button", "attrs": {}},
    ]
    ctx2 = _ctx(session2, V2EX_ADAPTER, "reply", publish=True, confirm=True)
    result2 = await _handler(V2EX_ADAPTER, "reply")(ctx2, {"topic_id": 42, "content": "回复正文"})
    assert result2["state"] == "submitted"
    assert ("click", "r-sendreply") in session2.calls


async def test_reddit_post_handler_normalizes_comment_tree() -> None:
    session = FakeSession()
    session.dom_values = {
        "shreddit-comment-tree": {
            "title": "帖子标题",
            "community": "test",
            "comments": [
                {"thingid": "t1_1", "depth": "2", "permalink": "/p1", "author": "甲", "text": "父评论正文（不含子评论）子评论正文"},
                {"thingid": "t1_2", "depth": 3, "permalink": "/p2", "author": "乙", "text": "子评论正文"},
            ],
        }
    }
    ctx = _ctx(session, REDDIT_ADAPTER, "post")
    result = await _handler(REDDIT_ADAPTER, "post")(
        ctx, {"url": "https://www.reddit.com/r/test/comments/abc/post/"}
    )
    assert result["title"] == "帖子标题"
    assert result["comments"][0]["depth"] == 2
    assert result["comments"][0]["text"] == "父评论正文（不含子评论）"
    assert result["comments"][1]["depth"] == 3
    assert result["comments"][0]["thingid"] == "t1_1"
    assert result["comments"][0]["permalink"] == "/p1"
    assert result["comments"][0]["author"] == "甲"
    assert result["community"] == "test"


async def test_v2ex_checkin_never_clears_fails() -> None:
    session = FakeSession()
    session.checkin_never_clears = True
    ctx = _ctx(session, V2EX_ADAPTER, "daily-checkin", confirm=True)
    with pytest.raises(SiteError) as exc:
        await _handler(V2EX_ADAPTER, "daily-checkin")(ctx, {})
    assert exc.value.code == "verification_failed"


async def test_v2ex_create_and_reply_publish_gates() -> None:
    # create-topic default: fills only, never clicks submit.
    session = FakeSession()
    session.snapshot_nodes = [
        {"ref": "r-title", "role": "textbox", "name": "", "tag": "input", "attrs": {"placeholder": "标题"}},
        {"ref": "r-body", "role": "textbox", "name": "", "tag": "textarea", "attrs": {}},
        {"ref": "r-create", "role": "button", "name": "创建主题", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, V2EX_ADAPTER, "create-topic")
    result = await _handler(V2EX_ADAPTER, "create-topic")(
        ctx, {"title": "标题", "content": "正文"}
    )
    assert result["state"] == "awaiting_confirmation"
    assert ("click", "r-create") not in session.calls

    # create-topic publish without confirm: zero session calls.
    session2 = FakeSession()
    ctx2 = _ctx(session2, V2EX_ADAPTER, "create-topic", publish=True, confirm=False)
    with pytest.raises(SiteError) as exc2:
        await _handler(V2EX_ADAPTER, "create-topic")(ctx2, {"title": "t", "content": "c"})
    assert exc2.value.code == "confirmation_required"
    assert session2.calls == []

    # reply publish without confirm: zero session calls.
    session3 = FakeSession()
    ctx3 = _ctx(session3, V2EX_ADAPTER, "reply", publish=True, confirm=False)
    with pytest.raises(SiteError) as exc3:
        await _handler(V2EX_ADAPTER, "reply")(ctx3, {"topic_id": 42, "content": "c"})
    assert exc3.value.code == "confirmation_required"
    assert session3.calls == []


async def test_v2ex_create_topic_publish_success() -> None:
    session = FakeSession()
    session.created_title = "我的主题"
    session.snapshot_nodes = [
        {"ref": "r-title", "role": "textbox", "name": "", "tag": "input", "attrs": {"placeholder": "标题"}},
        {"ref": "r-body", "role": "textbox", "name": "", "tag": "textarea", "attrs": {}},
        {"ref": "r-create", "role": "button", "name": "创建主题", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, V2EX_ADAPTER, "create-topic", publish=True, confirm=True)
    result = await _handler(V2EX_ADAPTER, "create-topic")(
        ctx, {"title": "我的主题", "content": "正文"}
    )
    assert result["state"] == "published"
    assert ("click", "r-create") in session.calls


async def test_twitter_reply_publish_gate() -> None:
    session = FakeSession()
    ctx = _ctx(session, TWITTER_ADAPTER, "reply", publish=True, confirm=False)
    with pytest.raises(SiteError) as exc:
        await _handler(TWITTER_ADAPTER, "reply")(ctx, {"tweet_id": "999", "text": "x"})
    assert exc.value.code == "confirmation_required"
    assert session.calls == []


async def test_twitter_reply_publish_verified() -> None:
    session = FakeSession()
    session.snapshot_nodes = [
        {"ref": "r-text", "role": "textbox", "name": "", "tag": "div", "attrs": {"data-testid": "tweetTextarea_0"}},
        {"ref": "r-tweetbtn", "role": "button", "name": "发帖", "tag": "button", "attrs": {"data-testid": "tweetButtonInline"}},
    ]
    ctx = _ctx(session, TWITTER_ADAPTER, "reply", publish=True, confirm=True)
    result = await _handler(TWITTER_ADAPTER, "reply")(
        ctx, {"tweet_id": "999", "text": "回复正文"}
    )
    assert result["state"] == "published"
    assert session.calls.count(("click", "r-tweetbtn")) == 1


async def test_reddit_draft_reply_happy_path() -> None:
    session = FakeSession()
    session.dom_values = {
        "shreddit-comment[thingid=": {"author": "目标作者", "permalink": "/r/test/comments/x/y/t1_1/"},
    }
    session.snapshot_nodes = [
        {"ref": "r-c1", "role": "generic", "name": "目标作者的评论 t1_1", "tag": "shreddit-comment", "attrs": {"id": "t1_1"}, "backend_node_id": 11, "frame_id": "f1"},
        {"ref": "r-reply-1", "role": "button", "name": "Reply", "tag": "button", "attrs": {}, "backend_node_id": 21, "frame_id": "f1"},
        {"ref": "r-cancel", "role": "button", "name": "Cancel", "tag": "button", "attrs": {}},
        {"ref": "r-save", "role": "button", "name": "Save", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, REDDIT_ADAPTER, "draft-reply")
    result = await _handler(REDDIT_ADAPTER, "draft-reply")(
        ctx,
        {
            "url": "https://www.reddit.com/r/test/comments/abc/post/",
            "thingid": "t1_1",
            "author": "目标作者",
            "text": "回复草稿正文",
        },
    )
    assert result["state"] == "draft"
    assert ("click", "r-reply-1") in session.calls
    assert ("input", ("r-reply-editor", "回复草稿正文")) in session.calls


async def test_reddit_draft_reply_wrong_author_refuses() -> None:
    session = FakeSession()
    session.dom_values = {
        "shreddit-comment[thingid=": {"author": "别人", "permalink": "/r/test/comments/x/y/t1_1/"},
    }
    # A Reply button anchored right after the parent comment exists:
    # only the author check prevents clicking it (f0009 discrimination).
    session.snapshot_nodes = [
        {"ref": "r-c1", "role": "generic", "name": "别人的评论 t1_1", "tag": "shreddit-comment", "attrs": {"id": "t1_1"}, "backend_node_id": 11, "frame_id": "f1"},
        {"ref": "r-reply-1", "role": "button", "name": "Reply", "tag": "button", "attrs": {}, "backend_node_id": 21, "frame_id": "f1"},
    ]
    ctx = _ctx(session, REDDIT_ADAPTER, "draft-reply")
    with pytest.raises(SiteError) as exc:
        await _handler(REDDIT_ADAPTER, "draft-reply")(
            ctx,
            {
                "url": "https://www.reddit.com/r/test/comments/abc/post/",
                "thingid": "t1_1",
                "author": "目标作者",
                "text": "回复草稿",
            },
        )
    assert exc.value.code == "target_not_found"
    assert not [c for c in session.calls if c[0] == "input"]
    assert ("click", "r-reply-1") not in session.calls
