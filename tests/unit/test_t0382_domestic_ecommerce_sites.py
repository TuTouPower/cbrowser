"""t0382: xianyu / taobao / jd site adapters."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from cbrowser.agent_executor.sites.cli import run_site_command
from cbrowser.agent_executor.sites.errors import RiskBlockedError, SiteError
from cbrowser.agent_executor.sites.jd import (
    JD_ADAPTER,
    jd_hd_image,
    parse_jd_prices,
    should_retry_search,
)
from cbrowser.agent_executor.sites.registry import load_registry
from cbrowser.agent_executor.sites.runtime import SiteContext
from cbrowser.agent_executor.sites.taobao import TAOBAO_ADAPTER, _wangwang_matches, parse_jsonp_rate_text, parse_search_rows
from cbrowser.agent_executor.sites.xianyu import (
    XIANYU_ADAPTER,
    filter_im_texts,
    parse_mtop_detail,
    parse_mtop_search,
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
        self.cookie = "pin=fakeuser; tracknick=fake"
        self.calls: list[tuple[str, Any]] = []
        self.fetched_urls: list[str] = []
        self.fetch_queue: list[tuple[str, str]] = []
        self.snapshot_nodes: list[dict] = []
        self.dom_values: dict[str, Any] = {}
        self.no_sdk = False
        self.mtop_by_api: dict[str, Any] = {}
        self.im_data: dict[str, Any] = {"peer": "卖家", "messages": []}
        self.last_input_text = ""
        self.search_sequence: list[Any] = []

    async def list_targets(self) -> list[dict]:
        return list(self.targets)

    async def new_page(self, url: str | None = None) -> dict:
        self.calls.append(("new_page", url))
        self.active_target_id = "t-1"
        if url:
            self._set_url(url)
        return {"target_id": "t-1"}

    def _set_url(self, url: str) -> None:
        if getattr(self, "passport_redirect", False) and "jdcs" in url:
            self.url = "https://passport.jd.com/new/login.aspx"
        else:
            self.url = url

    async def adopt(self, target_id: str) -> dict:
        self.calls.append(("adopt", target_id))
        self.active_target_id = target_id
        target = next((t for t in self.targets if t["target_id"] == target_id), None)
        if target:
            self.url = target["url"]
        return {"target_id": target_id}

    async def navigate(self, target_id: str, url: str) -> dict:
        self.calls.append(("navigate", url))
        self._set_url(url)
        return {}

    async def wait_for(self, target_id: str, expression: str, timeout_ms: int) -> dict:
        self.calls.append(("wait_for", expression))
        if "content/manage" in expression or "item?id=" in expression:
            value = "item?id=" in self.url or "content/manage" in self.url
        elif "y" in expression and "已保存" in expression:
            value = "已保存" in self.body
        else:
            value = True
        if not value:
            raise SiteError("step_timeout", "fake wait_for unsatisfied")
        return {"value": value}

    async def wait_for_target_count(self, count: int, timeout_ms: int) -> dict:
        self.calls.append(("wait_for_target_count", count))
        if len(self.targets) >= count:
            return {"count": len(self.targets), "targets": [t["target_id"] for t in self.targets]}
        raise SiteError("step_timeout", "fake target count not reached")

    async def snapshot(self, target_id: str) -> dict:
        self.calls.append(("snapshot", target_id))
        return {"target_id": target_id, "nodes": list(self.snapshot_nodes)}

    def _resolve(self, ref: str) -> dict | None:
        return next((n for n in self.snapshot_nodes if n.get("ref") == ref), None)

    async def click(self, target_id: str, ref: str) -> dict:
        self.calls.append(("click", ref))
        node = self._resolve(ref)
        name = str(node.get("name", "")) if node else ""
        if name == "聊一聊":
            self._set_url(f"{self.url.split('?')[0].rsplit('/', 1)[0]}/im?itemId=1")
            self.url = "https://www.goofish.com/im?peerUserId=2"
        if name == "加入购物车" and not getattr(self, "no_toast_on_cart", False):
            self.body += " 成功加入购物车"
        if name == "联系客服" and getattr(self, "cs_no_new_target", False):
            pass
        elif name == "联系客服":
            if "jd.com" in self.url:
                sku_m = re.search(r"/(\d+)\.html", self.url)
                sku = sku_m.group(1) if sku_m else "1001"
                cs_url = (
                    "https://passport.jd.com/new/login.aspx"
                    if getattr(self, "cs_passport", False)
                    else f"https://jdcs.jd.com/index.action?pid={sku}"
                )
                self.targets.append({"target_id": "t-cs", "url": cs_url})
            else:
                id_m = re.search(r"[?&]id=(\d+)", self.url)
                item_q = id_m.group(1) if id_m else "0"
                self.targets.append(
                    {"target_id": "t-cs", "url": f"https://wangwang.taobao.com/chat?itemId={item_q}"}
                )
        if name == "发布" and "goofish.com/publish" in self.url:
            self.url = "https://www.goofish.com/item?id=777"
        if name == "发送" and getattr(self, "append_wrong_on_send", False):
            self.im_data["messages"] = [*self.im_data.get("messages", []), "别的消息XYZ"]
            self.body += "别的消息XYZ"
        if (
            name == "发送"
            and self.last_input_text
            and not getattr(self, "no_append_on_send", False)
            and not getattr(self, "append_wrong_on_send", False)
        ):
            self.body += self.last_input_text
            self.im_data["messages"] = [*self.im_data.get("messages", []), self.last_input_text]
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
            self._set_url(json.loads(expression.split("=", 1)[1].strip()))
            return {"value": self.url}
        if expression == "location.href":
            return {"value": self.url}
        if expression == "document.title":
            return {"value": self.title}
        if expression == "document.cookie":
            return {"value": self.cookie}
        if "window.lib.mtop.request" in expression:
            if self.no_sdk:
                return {"value": {"__no_sdk": True}}
            start = expression.find("mtop.request(")
            request, _ = json.JSONDecoder().raw_decode(expression[start + len("mtop.request("):].lstrip())
            return {"value": self.mtop_by_api.get(request.get("api"), {})}
        if "return e ? !(" in expression or ".every(" in expression:
            return {"value": getattr(self, "editors_cleared", True)}
        if "innerText.includes(" in expression:
            match = re.search(r"innerText\.includes\(('(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\")\)", expression)
            needle = match.group(1)[1:-1] if match else ""
            return {"value": needle in self.body}
        if "innerText.slice(0, 2000)" in expression or expression == "(document.body ? document.body.innerText : '')":
            if expression == "(document.body ? document.body.innerText : '')":
                return {"value": self.body}
            return {"value": f"{self.url}\n{self.title}\n{self.body[:2000]}"}
        if "innerText.slice(0, 500)" in expression:
            return {"value": self.body[:500]}
        if "#message-list-scrollable" in expression:
            return {"value": self.im_data}
        if "data-sku" in expression and self.search_sequence:
            return {"value": self.search_sequence.pop(0)}
        if "fetch(init.url" in expression:
            assert expression.strip().startswith("(async () =>")
            init = json.loads(expression.split("const init = ", 1)[1].split(";\n", 1)[0])
            url = str(init["url"])
            self.fetched_urls.append(url)
            for needle, raw in reversed(self.fetch_queue):
                if needle in url:
                    return {"value": raw}
            raise AssertionError(f"no fake fetch response queued for {url}")
        if "#nocaptcha" in expression and getattr(self, "risk_sequence", None):
            return {"value": self.risk_sequence.pop(0)}
        if "cs-panel" in expression and getattr(self, "panel_sequence", None):
            return {"value": self.panel_sequence.pop(0)}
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
        poll_interval=0.01,
        **kw,
    )


def _handler(adapter: Any, name: str):
    action = adapter.action(name)
    assert action is not None and action.handler is not None
    return action.handler


def test_registry_contains_ecommerce_sites() -> None:
    registry = load_registry(include_env=False)
    expected = {
        "xianyu": {"status", "search", "detail", "im-list", "im-read", "open-chat", "im-send", "publish"},
        "taobao": {"status", "search", "detail", "rates", "cs-read", "cart-add", "cs-open", "cs-send"},
        "jd": {"status", "search", "detail", "cart-list", "cs-read", "cart-add", "cs-open", "cs-send"},
    }
    for name, actions in expected.items():
        adapter = registry.require(name)
        assert adapter.network_policy == "domestic_direct"
        assert {a.name for a in adapter.actions} == actions


async def test_schema_and_profile_gate(tmp_path: Path, capsys) -> None:
    code = await run_site_command(["schema", "taobao"])
    payload = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert {a["name"] for a in payload["data"]["actions"]} == {a.name for a in TAOBAO_ADAPTER.actions}
    code = await run_site_command(
        ["xianyu", "status"],
        session_factory=lambda **kw: FakeSession(),
        control_factory=lambda **kw: FakeControl(),
    )
    payload = json.loads(capsys.readouterr().out.strip())
    assert code != 0 and payload["error"]["code"] == "profile_required"


# -- xianyu --------------------------------------------------------------------


def test_mtop_parse_and_im_filter() -> None:
    payload = {
        "data": {
            "resultList": [
                {
                    "data": {
                        "item": {
                            "main": {
                                "clickParam": {"args": {"item_id": "123", "price": "9.9", "p_city": "上海", "wantNum": 3}},
                                "exContent": {"title": "二手书", "condition": "几乎全新"},
                            },
                        },
                    }
                }
            ]
        }
    }
    items = parse_mtop_search(payload)
    assert items[0]["item_id"] == "123" and items[0]["condition"] == "几乎全新"
    detail = parse_mtop_detail(
        {"data": {"itemDO": {"itemId": 123, "title": "t", "soldPrice": "5", "imageInfos": [{"url": "u1"}]}, "sellerDO": {"nick": "s", "sellerId": 9}}}
    )
    assert detail["item_id"] == "123" and detail["images"] == ["u1"]
    assert filter_im_texts(["你好", "发送", "消息12+", "闲鱼号", "在吗"]) == ["你好", "在吗"]


async def test_xianyu_search_mtop_then_dom_fallback() -> None:
    session = FakeSession()
    session.mtop_by_api = {
        "mtop.taobao.idlemtopsearch.pc.search": {
            "ret": ["SUCCESS::调用成功"],
            "data": {"resultList": [{"data": {"item": {"main": {"clickParam": {"args": {"item_id": "42", "price": "3"}}, "exContent": {"title": "书"}}}}}]},
        }
    }
    ctx = _ctx(session, XIANYU_ADAPTER, "search")
    result = await _handler(XIANYU_ADAPTER, "search")(ctx, {"q": "书"})
    assert result["source"] == "mtop" and result["items"][0]["item_id"] == "42"

    session2 = FakeSession()
    session2.no_sdk = True
    session2.dom_values = {
        'a[href*="item?id="]': [
            {"href": "https://www.goofish.com/item?id=77", "text": "好书 ¥12.50\n上海"}
        ]
    }
    ctx2 = _ctx(session2, XIANYU_ADAPTER, "search")
    result2 = await _handler(XIANYU_ADAPTER, "search")(ctx2, {"q": "书"})
    assert result2["source"] == "dom"
    assert result2["items"][0]["item_id"] == "77" and result2["items"][0]["price"] == "12.50"


async def test_xianyu_im_send_gate_and_verify(tmp_path: Path, capsys) -> None:
    calls: list[object] = []
    code = await run_site_command(
        ["xianyu", "im-send", "--profile", "Demo", "--text", "你好", "--lock-dir", str(tmp_path / "l")],
        session_factory=lambda **kw: calls.append(kw) or FakeSession(),
        control_factory=lambda **kw: FakeControl(),
    )
    payload = json.loads(capsys.readouterr().out.strip())
    assert code != 0 and payload["error"]["code"] == "confirmation_required"
    assert calls == []

    session = FakeSession()
    session.snapshot_nodes = [
        {"ref": "r-peer", "role": "button", "name": "卖家", "tag": "button", "attrs": {}},
        {"ref": "r-box", "role": "textbox", "name": "输入", "tag": "textarea", "attrs": {}},
        {"ref": "r-send", "role": "button", "name": "发送", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, XIANYU_ADAPTER, "im-send")
    result = await _handler(XIANYU_ADAPTER, "im-send")(ctx, {"text": "你好卖家", "peer": "卖家"})
    assert result["verified"] is True
    assert result["peer"] == "卖家"


async def test_xianyu_publish_image_limit_before_push(tmp_path: Path) -> None:
    control = FakeControl()
    session = FakeSession()
    ctx = _ctx(session, XIANYU_ADAPTER, "publish", control=control)
    with pytest.raises(SiteError) as exc:
        await _handler(XIANYU_ADAPTER, "publish")(ctx, {"title": "t", "images": ["a.png"] * 10})
    assert exc.value.code == "invalid_params"
    assert control.pushed == []


# -- taobao --------------------------------------------------------------------


def test_taobao_search_rows_and_jsonp() -> None:
    rows = parse_search_rows(
        [
            {
                "item_id": "",
                "href": "https://item.taobao.com/item.htm?id=9988776655",
                "title": "商品A",
                "price_int": "¥9",
                "price_float": ".90",
                "sales": "100人付款",
                "shop": "5年老店回头客88 好店",
                "city": "杭州",
            },
            {"item_id": "12345678901", "href": "", "title": "B", "price_int": "1", "price_float": "", "sales": "", "shop": "店", "city": ""},
        ]
    )
    assert rows[0]["item_id"] == "9988776655"
    assert rows[0]["shop"] == "好店"
    assert rows[1]["url"].endswith("id=12345678901")
    payload = parse_jsonp_rate_text('cb({"rateDetail":{"rateList":[{"rateContent":"很好"}]}})')
    assert payload["rateDetail"]["rateList"][0]["rateContent"] == "很好"


async def test_taobao_search_warmup_order_never_deep_link() -> None:
    session = FakeSession()
    session.dom_values = {"doubleCard--": []}
    ctx = _ctx(session, TAOBAO_ADAPTER, "search")
    await _handler(TAOBAO_ADAPTER, "search")(ctx, {"q": "测试商品"})
    methods = session.calls
    home_idx = next(
        i for i, (m, a) in enumerate(methods) if m == "new_page" and a == "https://www.taobao.com"
    )
    assign_idx = next(
        i for i, (m, a) in enumerate(methods) if isinstance(a, str) and a.startswith("location.href =")
    )
    search_assign = methods[assign_idx][1]
    assert home_idx < assign_idx
    assert "s.taobao.com/search" in search_assign
    # Never new_page directly onto the search deep link.
    assert not any(m == "new_page" and isinstance(a, str) and "s.taobao.com" in a for m, a in methods)


async def test_taobao_risk_dom_blocks() -> None:
    session = FakeSession()
    session.dom_values = {"#nocaptcha": True, "doubleCard--": []}
    session.body = "安全验证"
    ctx = _ctx(session, TAOBAO_ADAPTER, "search")
    with pytest.raises(RiskBlockedError):
        await _handler(TAOBAO_ADAPTER, "search")(ctx, {"q": "x"})


async def test_taobao_cart_add_requires_confirm_at_cli(tmp_path: Path, capsys) -> None:
    calls: list[object] = []
    code = await run_site_command(
        ["taobao", "cart-add", "--profile", "Demo", "--item-id", "123", "--lock-dir", str(tmp_path / "l")],
        session_factory=lambda **kw: calls.append(kw) or FakeSession(),
        control_factory=lambda **kw: FakeControl(),
    )
    payload = json.loads(capsys.readouterr().out.strip())
    assert code != 0 and payload["error"]["code"] == "confirmation_required"
    assert calls == []


# -- jd ------------------------------------------------------------------------


def test_jd_helpers() -> None:
    assert parse_jd_prices([{"p": "-1.00", "op": "9.90"}])["price"] == "9.90"
    assert parse_jd_prices([{"p": "-1.00"}])["price"] == ""
    assert jd_hd_image("https://img10.360buyimg.com/s300x300_jfs/t1.jpg") == "https://img10.360buyimg.com/jfs/t1.jpg"
    assert should_retry_search([], "加载中") is True
    assert should_retry_search([], "暂无相关商品") is False
    assert should_retry_search([{"sku": "1"}], "") is False


async def test_jd_search_cold_retry_once() -> None:
    session = FakeSession()
    row = {"sku": "1001", "title": "自营 商品", "price_text": "¥12.00", "shop": "京东自营"}
    session.search_sequence = [[], [row]]
    ctx = _ctx(session, JD_ADAPTER, "search")
    result = await _handler(JD_ADAPTER, "search")(ctx, {"q": "测试"})
    assert result["attempts"] == 2
    assert result["items"][0]["sku"] == "1001"
    assert result["items"][0]["title"] == "商品"

    session2 = FakeSession()
    session2.search_sequence = [[]]
    session2.body = "暂无相关商品"
    ctx2 = _ctx(session2, JD_ADAPTER, "search")
    result2 = await _handler(JD_ADAPTER, "search")(ctx2, {"q": "不存在xyz"})
    assert result2["attempts"] == 1 and result2["items"] == []


async def test_jd_detail_realtime_price_and_hd_image() -> None:
    session = FakeSession()
    session.fetch_queue = [
        ("p.3.cn/prices/mgets", _envelope([{"p": "-1.00", "op": "33.50"}]))
    ]
    session.dom_values = {
        "spec-preview": {"title": "商品标题", "text": "¥44.00", "image": "https://img.360buyimg.com/s200x200_jfs/t9.jpg", "param_labels": []}
    }
    ctx = _ctx(session, JD_ADAPTER, "detail")
    result = await _handler(JD_ADAPTER, "detail")(ctx, {"sku": "1001"})
    assert result["price"] == "33.50"  # realtime API wins over DOM 44.00
    assert result["image"] == "https://img.360buyimg.com/jfs/t9.jpg"


async def test_jd_cs_passport_wall_blocks() -> None:
    session = FakeSession()
    session.passport_redirect = True
    ctx = _ctx(session, JD_ADAPTER, "cs-read")
    with pytest.raises(RiskBlockedError) as exc:
        await _handler(JD_ADAPTER, "cs-read")(ctx, {"sku": "1001"})
    assert exc.value.signal == "login_wall"


# -- Round-1 review regressions ------------------------------------------------


async def test_xianyu_detail_mtop_priority_and_dom_fallback() -> None:
    session = FakeSession()
    session.mtop_by_api = {
        "mtop.taobao.idle.pc.detail": {
            "ret": ["SUCCESS::调用成功"],
            "data": {
                "itemDO": {"itemId": 123, "title": "MTOP标题", "soldPrice": "8.80", "imageInfos": [{"url": "u"}]},
                "sellerDO": {"nick": "卖家", "sellerId": 9, "publishCity": "杭州"},
            },
        }
    }
    ctx = _ctx(session, XIANYU_ADAPTER, "detail")
    result = await _handler(XIANYU_ADAPTER, "detail")(ctx, {"item_id": "123"})
    assert result["source"] == "mtop" and result["title"] == "MTOP标题"

    session2 = FakeSession()
    session2.no_sdk = True
    session2.dom_values = {
        "document.body.innerText||''": {"title": "DOM标题", "text": "DOM正文"},
    }
    # DOM detail JS uses querySelector('h1') + slice; marker key below matches its text.
    session2.dom_values = {"h1": {"title": "DOM标题", "text": "DOM正文"}}
    ctx2 = _ctx(session2, XIANYU_ADAPTER, "detail")
    result2 = await _handler(XIANYU_ADAPTER, "detail")(ctx2, {"item_id": "123"})
    assert result2["source"] == "dom" and result2["title"] == "DOM标题"


async def test_xianyu_im_send_failure_and_anchor_required() -> None:
    session = FakeSession()
    session.no_append_on_send = True
    session.snapshot_nodes = [
        {"ref": "r-peer", "role": "button", "name": "卖家", "tag": "button", "attrs": {}},
        {"ref": "r-box", "role": "textbox", "name": "输入", "tag": "textarea", "attrs": {}},
        {"ref": "r-send", "role": "button", "name": "发送", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, XIANYU_ADAPTER, "im-send")
    with pytest.raises(SiteError) as exc:
        await _handler(XIANYU_ADAPTER, "im-send")(ctx, {"text": "在吗", "peer": "卖家"})
    assert exc.value.code == "verification_failed"

    session2 = FakeSession()
    ctx2 = _ctx(session2, XIANYU_ADAPTER, "im-send")
    with pytest.raises(SiteError) as exc2:
        await _handler(XIANYU_ADAPTER, "im-send")(ctx2, {"text": "在吗"})
    assert exc2.value.code == "invalid_params"
    assert session2.calls == []


async def test_xianyu_publish_draft_gate_and_publish_paths(tmp_path: Path) -> None:
    img = tmp_path / "p.png"
    img.write_bytes(b"png")

    def _session() -> FakeSession:
        s = FakeSession()
        s.snapshot_nodes = [
            {"ref": "r-file", "role": "button", "name": "", "tag": "input", "attrs": {"type": "file"}},
            {"ref": "r-title", "role": "textbox", "name": "", "tag": "input", "attrs": {"placeholder": "标题"}},
            {"ref": "r-desc", "role": "textbox", "name": "", "tag": "textarea", "attrs": {}},
            {"ref": "r-publish", "role": "button", "name": "发布", "tag": "button", "attrs": {}},
        ]
        return s

    # Draft default: fills and pushes, never clicks 发布.
    session = _session()
    control = FakeControl()
    ctx = _ctx(session, XIANYU_ADAPTER, "publish", control=control)
    result = await _handler(XIANYU_ADAPTER, "publish")(
        ctx, {"title": "标题", "description": "描述", "images": [str(img)]}
    )
    assert result["state"] == "awaiting_confirmation"
    assert control.pushed == [("Demo", "p.png")]
    assert ("click", "r-publish") not in session.calls

    # --publish without --confirm: zero side effects.
    session2 = _session()
    control2 = FakeControl()
    ctx2 = _ctx(session2, XIANYU_ADAPTER, "publish", control=control2, publish=True, confirm=False)
    with pytest.raises(SiteError) as exc:
        await _handler(XIANYU_ADAPTER, "publish")(ctx2, {"title": "标题", "images": [str(img)]})
    assert exc.value.code == "confirmation_required"
    assert control2.pushed == [] and session2.calls == []

    # --publish --confirm: clicks and verifies landing on item page.
    session3 = _session()
    ctx3 = _ctx(session3, XIANYU_ADAPTER, "publish", publish=True, confirm=True)
    result3 = await _handler(XIANYU_ADAPTER, "publish")(
        ctx3, {"title": "标题", "images": [str(img)]}
    )
    assert result3["state"] == "published"
    assert "item?id=" in result3["url"]


async def test_taobao_detail_warmup_order() -> None:
    session = FakeSession()
    session.dom_values = {"mainTitle--": {"title": "T", "text": "¥9.90 100人付款", "shop": "好店", "location": "杭州", "skus": []}}
    ctx = _ctx(session, TAOBAO_ADAPTER, "detail")
    result = await _handler(TAOBAO_ADAPTER, "detail")(ctx, {"item_id": "12345678901"})
    assert result["shop"] == "好店" and result["location"] == "杭州"
    methods = session.calls
    home_idx = next(i for i, (m, a) in enumerate(methods) if m == "new_page" and a == "https://www.taobao.com")
    assign_idx = next(i for i, (m, a) in enumerate(methods) if isinstance(a, str) and a.startswith("location.href ="))
    assert home_idx < assign_idx
    assert "item.htm?id=12345678901" in methods[assign_idx][1]
    assert not any(m == "new_page" and isinstance(a, str) and "item.htm" in a for m, a in methods)


async def test_taobao_risk_recheck_after_wait_and_url_wall() -> None:
    session = FakeSession()
    session.risk_sequence = [False, True]
    session.dom_values = {"doubleCard--": []}
    ctx = _ctx(session, TAOBAO_ADAPTER, "search")
    with pytest.raises(RiskBlockedError):
        await _handler(TAOBAO_ADAPTER, "search")(ctx, {"q": "x"})
    # No retry after the risk wall: exactly one search navigation.
    assert (
        sum(
            1
            for m, a in session.calls
            if m == "extract" and isinstance(a, str) and "s.taobao.com/search" in a
        )
        == 1
    )

    session2 = FakeSession()
    session2.url = "https://www.taobao.com/punish?x=1"
    ctx2 = _ctx(session2, TAOBAO_ADAPTER, "search")
    with pytest.raises(RiskBlockedError):
        await _ctx_risk(ctx2)


async def _ctx_risk(ctx: SiteContext) -> None:
    from cbrowser.agent_executor.sites.taobao import _assert_no_risk

    await _assert_no_risk(ctx)


async def test_taobao_rates_escapes_params() -> None:
    session = FakeSession()
    session.dom_values = {
        "list_detail_rate": 'cb({"rateDetail":{"rateList":[{"rateContent":"好","rateDate":"2024-01-01","auctionSku":"红色"}]}})'
    }
    ctx = _ctx(session, TAOBAO_ADAPTER, "rates")
    result = await _handler(TAOBAO_ADAPTER, "rates")(
        ctx, {"item_id": "123", "seller_id": "2');globalThis.__pwned=1;//"}
    )
    assert result["rates"][0]["content"] == "好"
    extracts = [a for m, a in session.calls if m == "extract" and isinstance(a, str)]
    joined = "\n".join(extracts)
    assert "');globalThis" not in joined
    assert "%3BglobalThis" in joined or "%3bglobalThis" in joined


async def test_taobao_cart_add_preexisting_phrase_no_toast_fails() -> None:
    session = FakeSession()
    session.body = "买家评价：已加入购物车，效果很好"
    session.no_toast_on_cart = True
    session.dom_values = {"mainTitle--": {"title": "T", "text": "", "shop": "", "location": "", "skus": []}}
    session.snapshot_nodes = [
        {"ref": "r-cart", "role": "button", "name": "加入购物车", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, TAOBAO_ADAPTER, "cart-add")
    with pytest.raises(SiteError) as exc:
        await _handler(TAOBAO_ADAPTER, "cart-add")(ctx, {"item_id": "12345678901"})
    assert exc.value.code == "verification_failed"


async def test_cs_gates_zero_side_effects(tmp_path: Path, capsys) -> None:
    cases = [
        ["taobao", "cs-send", "--profile", "Demo", "--text", "hi", "--item-id", "123"],
        ["jd", "cart-add", "--profile", "Demo", "--sku", "1001"],
        ["jd", "cs-send", "--profile", "Demo", "--text", "hi", "--sku", "1001"],
    ]
    for argv in cases:
        calls: list[object] = []
        code = await run_site_command(
            [*argv, "--lock-dir", str(tmp_path / "l")],
            session_factory=lambda **kw: calls.append(kw) or FakeSession(),
            control_factory=lambda **kw: FakeControl(),
        )
        payload = json.loads(capsys.readouterr().out.strip())
        assert code != 0
        assert payload["error"]["code"] == "confirmation_required", argv
        assert calls == [], argv


async def test_jd_search_retry_cap_two_attempts() -> None:
    session = FakeSession()
    row = {"sku": "1001", "title": "商品", "price_text": "¥1", "shop": ""}
    session.search_sequence = [[], [], [row]]
    ctx = _ctx(session, JD_ADAPTER, "search")
    result = await _handler(JD_ADAPTER, "search")(ctx, {"q": "x"})
    assert result["attempts"] == 2
    assert result["items"] == []


async def test_jd_cs_open_new_target_and_passport() -> None:
    session = FakeSession()
    session.snapshot_nodes = [
        {"ref": "r-cs", "role": "button", "name": "联系客服", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, JD_ADAPTER, "cs-open")
    result = await _handler(JD_ADAPTER, "cs-open")(ctx, {"sku": "1001"})
    assert result["opened"] is True and result["via"] == "new_target"
    assert "jdcs.jd.com" in result["url"]

    session2 = FakeSession()
    session2.cs_passport = True
    session2.snapshot_nodes = [
        {"ref": "r-cs", "role": "button", "name": "联系客服", "tag": "button", "attrs": {}},
    ]
    ctx2 = _ctx(session2, JD_ADAPTER, "cs-open")
    with pytest.raises(RiskBlockedError) as exc:
        await _handler(JD_ADAPTER, "cs-open")(ctx2, {"sku": "1001"})
    assert exc.value.signal == "login_wall"


async def test_jd_detail_price_fetch_failure_falls_back_to_dom() -> None:
    session = FakeSession()
    # No fetch response queued for p.3.cn -> _fetch_json raises inside handler catch.
    session.dom_values = {
        "spec-preview": {"title": "T", "text": "¥44.00", "image": "", "params": [{"key": "品牌", "value": "京东"}]}
    }
    # Graphic fallback also has no queued response -> caught, stays empty.
    ctx = _ctx(session, JD_ADAPTER, "detail")
    result = await _handler(JD_ADAPTER, "detail")(ctx, {"sku": "1001"})
    assert result["price"] == "44.00" and result["price_source"] == "dom"
    assert result["params"] == [{"key": "品牌", "value": "京东"}]


async def test_jd_cart_gate_failure_and_evil_window_not_adopted() -> None:
    session = FakeSession()
    session.fetch_queue = [("gate.action", _envelope({}, status=500))]
    ctx = _ctx(session, JD_ADAPTER, "cart-add")
    with pytest.raises(SiteError) as exc:
        await _handler(JD_ADAPTER, "cart-add")(ctx, {"sku": "1001"})
    assert exc.value.code == "verification_failed"

    session2 = FakeSession()
    session2.targets = [
        {"target_id": "t-1", "url": "https://item.jd.com/1001.html"},
        {"target_id": "t-evil", "url": "https://jdcs.jd.com.evil.example/index.action?pid=1001"},
    ]
    session2.url = "https://item.jd.com/1001.html"
    session2.snapshot_nodes = [
        {"ref": "r-cs", "role": "button", "name": "联系客服", "tag": "button", "attrs": {}},
        {"ref": "r-box", "role": "textbox", "name": "输入", "tag": "textarea", "attrs": {}},
        {"ref": "r-send", "role": "button", "name": "发送", "tag": "button", "attrs": {}},
    ]
    ctx2 = _ctx(session2, JD_ADAPTER, "cs-send")
    result = await _handler(JD_ADAPTER, "cs-send")(ctx2, {"text": "咨询", "sku": "1001"})
    assert result["sent"] is True
    assert ("adopt", "t-evil") not in session2.calls


async def test_taobao_warmup_layer_risk_no_retry() -> None:
    from cbrowser.agent_executor.sites.taobao import _warmup_open

    session = FakeSession()
    session.risk_sequence = [True]
    ctx = _ctx(session, TAOBAO_ADAPTER, "search")
    with pytest.raises(RiskBlockedError):
        await _warmup_open(ctx, "https://s.taobao.com/search?q=x")
    assert (
        sum(
            1
            for m, a in session.calls
            if m == "extract" and isinstance(a, str) and "s.taobao.com/search" in a and a.startswith("location.href =")
        )
        == 1
    )


async def test_jd_status_negative_and_cs_send_negative() -> None:
    session = FakeSession()
    session.cookie = ""
    ctx = _ctx(session, JD_ADAPTER, "status")
    result = await _handler(JD_ADAPTER, "status")(ctx, {})
    assert result["logged_in"] is False

    session2 = FakeSession()
    session2.no_append_on_send = True
    session2.targets = [{"target_id": "t-cs", "url": "https://jdcs.jd.com/index.action?pid=1001"}]
    session2.url = "https://jdcs.jd.com/index.action?pid=1001"
    session2.snapshot_nodes = [
        {"ref": "r-box", "role": "textbox", "name": "输入", "tag": "textarea", "attrs": {}},
        {"ref": "r-send", "role": "button", "name": "发送", "tag": "button", "attrs": {}},
    ]
    ctx2 = _ctx(session2, JD_ADAPTER, "cs-send")
    with pytest.raises(SiteError) as exc:
        await _handler(JD_ADAPTER, "cs-send")(ctx2, {"text": "咨询", "sku": "1001"})
    assert exc.value.code == "verification_failed"


async def test_taobao_status_handler() -> None:
    session = FakeSession()
    ctx = _ctx(session, TAOBAO_ADAPTER, "status")
    result = await _handler(TAOBAO_ADAPTER, "status")(ctx, {})
    assert result["logged_in"] is True

    session2 = FakeSession()
    session2.cookie = ""
    session2.body = "亲，请登录"
    ctx2 = _ctx(session2, TAOBAO_ADAPTER, "status")
    result2 = await _handler(TAOBAO_ADAPTER, "status")(ctx2, {})
    assert result2["logged_in"] is False


def test_wangwang_anchor_exact_values() -> None:
    assert _wangwang_matches("https://wangwang.taobao.com/chat?itemId=222", "222", None) is True
    assert _wangwang_matches("https://wangwang.taobao.com/chat?itemId=1222", "222", None) is False
    assert _wangwang_matches("https://wangwang.taobao.com/chat?to=wangwang&itemId=222", "222", None) is True
    assert _wangwang_matches("https://www.taobao.com/activity?itemId=222", "222", None) is False
    # Key-scoped: a stray note=222 parameter does not anchor item 222.
    assert _wangwang_matches("https://wangwang.taobao.com/chat?itemId=111&note=222", "222", None) is False
    assert _wangwang_matches("https://wangwang.taobao.com/chat?sellerId=s9", None, "s9") is True
    assert _wangwang_matches("https://wangwang.tmall.com/chat?itemId=222", "222", None) is True
    assert _wangwang_matches("https://wangwang.taobao.com.evil.example/chat?itemId=222", "222", None) is False


async def test_taobao_cs_send_similar_item_window_not_adopted() -> None:
    session = FakeSession()
    session.targets = [
        {"target_id": "t-1", "url": "https://item.taobao.com/item.htm?id=111"},
        {"target_id": "t-1222", "url": "https://wangwang.taobao.com/chat?itemId=1222"},
    ]
    session.url = "https://item.taobao.com/item.htm?id=111"
    session.snapshot_nodes = [
        {"ref": "r-cs", "role": "button", "name": "联系客服", "tag": "button", "attrs": {}},
        {"ref": "r-box", "role": "textbox", "name": "输入", "tag": "textarea", "attrs": {}},
        {"ref": "r-send", "role": "button", "name": "发送", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, TAOBAO_ADAPTER, "cs-send")
    result = await _handler(TAOBAO_ADAPTER, "cs-send")(
        ctx, {"text": "咨询222", "item_id": "222"}
    )
    assert result["sent"] is True
    assert ("adopt", "t-1222") not in session.calls


async def test_xianyu_status_blank_page_not_logged_in() -> None:
    session = FakeSession()
    session.cookie = ""
    session.body = ""
    ctx = _ctx(session, XIANYU_ADAPTER, "status")
    result = await _handler(XIANYU_ADAPTER, "status")(ctx, {})
    assert result["logged_in"] is False

    # Visitor MTOP token alone is not login evidence (f0014).
    session2 = FakeSession()
    session2.cookie = "_m_h5_tk=visitor-token"
    session2.body = "闲鱼首页外壳文本"
    ctx2 = _ctx(session2, XIANYU_ADAPTER, "status")
    result2 = await _handler(XIANYU_ADAPTER, "status")(ctx2, {})
    assert result2["logged_in"] is False


async def test_xianyu_im_send_wrong_tail_rejected() -> None:
    session = FakeSession()
    session.append_wrong_on_send = True
    session.snapshot_nodes = [
        {"ref": "r-peer", "role": "button", "name": "卖家", "tag": "button", "attrs": {}},
        {"ref": "r-box", "role": "textbox", "name": "输入", "tag": "textarea", "attrs": {}},
        {"ref": "r-send", "role": "button", "name": "发送", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, XIANYU_ADAPTER, "im-send")
    with pytest.raises(SiteError) as exc:
        await _handler(XIANYU_ADAPTER, "im-send")(ctx, {"text": "在吗", "peer": "卖家"})
    assert exc.value.code == "verification_failed"


async def test_xianyu_im_list_read_open_chat_handlers() -> None:
    session = FakeSession()
    session.dom_values = {
        "#conv-list-scrollable": [
            {"href": "https://www.goofish.com/im?itemId=42&peerUserId=7", "text": "卖家: 在吗"}
        ]
    }
    ctx = _ctx(session, XIANYU_ADAPTER, "im-list")
    result = await _handler(XIANYU_ADAPTER, "im-list")(ctx, {})
    assert result["conversations"][0]["item_id"] == "42"

    session2 = FakeSession()
    session2.im_data = {"peer": "卖家", "messages": ["你好", "发送", "在吗"], "item_card": {"url": "https://www.goofish.com/item?id=42", "text": "商品"}}
    ctx2 = _ctx(session2, XIANYU_ADAPTER, "im-read")
    result2 = await _handler(XIANYU_ADAPTER, "im-read")(ctx2, {"item_id": "42"})
    assert result2["messages"] == ["你好", "在吗"]
    assert result2["item_card"]["url"].endswith("id=42")

    session3 = FakeSession()
    session3.snapshot_nodes = [
        {"ref": "r-chat", "role": "button", "name": "聊一聊", "tag": "button", "attrs": {}},
    ]
    ctx3 = _ctx(session3, XIANYU_ADAPTER, "open-chat")
    result3 = await _handler(XIANYU_ADAPTER, "open-chat")(ctx3, {"item_id": "42"})
    assert ("click", "r-chat") in session3.calls
    assert "/im" in result3["url"]


async def test_taobao_cs_send_panel_wrong_item_reanchors() -> None:
    session = FakeSession()
    session.url = "https://item.taobao.com/item.htm?id=111"
    session.targets = [{"target_id": "t-1", "url": session.url}]
    session.dom_values = {"cs-panel": True}
    session.snapshot_nodes = [
        {"ref": "r-cs", "role": "button", "name": "联系客服", "tag": "button", "attrs": {}},
        {"ref": "r-box", "role": "textbox", "name": "输入", "tag": "textarea", "attrs": {}},
        {"ref": "r-send", "role": "button", "name": "发送", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, TAOBAO_ADAPTER, "cs-send")
    result = await _handler(TAOBAO_ADAPTER, "cs-send")(
        ctx, {"text": "咨询222", "item_id": "222"}
    )
    assert result["sent"] is True
    # Opened item 222's CS via cs-open (warmup assignment to item 222)
    # instead of sending into item 111's page panel (f0013).
    assert any(
        m == "extract" and isinstance(a, str) and "location.href =" in a and "id=222" in a
        for m, a in session.calls
    )


async def test_taobao_cs_send_panel_reanchor_in_page() -> None:
    session = FakeSession()
    session.cs_no_new_target = True  # 联系客服 only opens the in-page panel
    session.url = "https://item.taobao.com/item.htm?id=111"
    session.targets = [{"target_id": "t-1", "url": session.url}]
    session.dom_values = {"cs-panel": True}
    session.snapshot_nodes = [
        {"ref": "r-cs", "role": "button", "name": "联系客服", "tag": "button", "attrs": {}},
        {"ref": "r-box", "role": "textbox", "name": "输入", "tag": "textarea", "attrs": {}},
        {"ref": "r-send", "role": "button", "name": "发送", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, TAOBAO_ADAPTER, "cs-send")
    result = await _handler(TAOBAO_ADAPTER, "cs-send")(
        ctx, {"text": "咨询222", "item_id": "222"}
    )
    assert result["sent"] is True


async def test_taobao_cs_open_non_wangwang_new_window_rejected() -> None:
    session = FakeSession()
    session.snapshot_nodes = [
        {"ref": "r-cs", "role": "button", "name": "联系客服", "tag": "button", "attrs": {}},
    ]
    orig_click = session.click

    async def _click(target_id: str, ref: str) -> dict:
        result = await orig_click(target_id, ref)
        session.targets = [
            t
            for t in session.targets
            if not (t["target_id"] == "t-cs" and "wangwang" in t["url"])
        ]
        session.targets.append({"target_id": "t-cs", "url": "https://www.taobao.com/activity/promo?to=wangwang"})
        return result

    session.click = _click  # type: ignore[method-assign]
    ctx = _ctx(session, TAOBAO_ADAPTER, "cs-open")
    with pytest.raises(SiteError) as exc:
        await _handler(TAOBAO_ADAPTER, "cs-open")(ctx, {"item_id": "12345678901"})
    assert exc.value.code == "verification_failed"
    # Rejected target must not become the current target (f0018).
    assert ctx.target_id == "t-1"
    assert ("adopt", "t-cs") not in session.calls


async def test_taobao_cs_read_iframe_filters_controls() -> None:
    session = FakeSession()
    session.targets = [{"target_id": "t-cs", "url": "https://wangwang.taobao.com/chat?itemId=1"}]
    session.url = "https://wangwang.taobao.com/chat?itemId=1"
    session.dom_values = {"[class*=\"message\"]": []}
    session.snapshot_nodes = [
        {"ref": "n1", "role": "button", "name": "发送按钮", "tag": "button", "attrs": {}, "frame_id": "f1"},
        {"ref": "n2", "role": "textbox", "name": "请输入消息", "tag": "textarea", "attrs": {}, "frame_id": "f1"},
        {"ref": "n3", "role": "static", "name": "买家消息你好", "tag": "div", "attrs": {}, "frame_id": "f1"},
        {"ref": "n4", "role": "combobox", "name": "发送给商家", "tag": "select", "attrs": {}, "frame_id": "f1"},
        {"ref": "n5", "role": "static", "name": "客服中心标题", "tag": "div", "attrs": {}, "frame_id": "f1"},
        {"ref": "n6", "role": "static", "name": "买家消息你好", "tag": "div", "attrs": {}, "frame_id": "f0"},
        {"ref": "n7", "role": "button", "name": "买家消息你好", "tag": "button", "attrs": {}, "frame_id": "f1"},
    ]
    ctx = _ctx(session, TAOBAO_ADAPTER, "cs-read")
    result = await _handler(TAOBAO_ADAPTER, "cs-read")(ctx, {})
    assert result["messages"] == ["买家消息你好"]


async def test_taobao_risk_each_selector_blocks() -> None:
    for selector in ("#nocaptcha", "#nc_1_wrapper", "#baxia-dialog-content"):
        session = FakeSession()
        session.url = "https://www.taobao.com/"
        session.dom_values = {selector: True}
        ctx = _ctx(session, TAOBAO_ADAPTER, "search")
        with pytest.raises(RiskBlockedError):
            await _ctx_risk(ctx)


async def test_jd_status_cart_and_cs_send_handlers() -> None:
    session = FakeSession()
    ctx = _ctx(session, JD_ADAPTER, "status")
    result = await _handler(JD_ADAPTER, "status")(ctx, {})
    assert result["logged_in"] is True

    session2 = FakeSession()
    session2.fetch_queue = [
        (
            "pcCart_jc_getCurrentCart",
            _envelope({"groupList": [{"items": [{"Id": "1001", "Name": "测试商品", "Price": "9.9", "Count": 1}]}]}),
        )
    ]
    ctx2 = _ctx(session2, JD_ADAPTER, "cart-list")
    result2 = await _handler(JD_ADAPTER, "cart-list")(ctx2, {})
    assert result2["items"][0]["sku"] == "1001"
    assert result2["items"][0]["name"] == "测试商品"
    assert result2["items"][0]["price"] == "9.9"
    assert result2["items"][0]["count"] == 1

    session3 = FakeSession()
    session3.fetch_queue = [
        ("gate.action", _envelope({})),
        (
            "pcCart_jc_getCurrentCart",
            _envelope({"groupList": [{"items": [{"Id": "1001", "Name": "测试商品"}]}]}),
        ),
    ]
    ctx3 = _ctx(session3, JD_ADAPTER, "cart-add")
    result3 = await _handler(JD_ADAPTER, "cart-add")(ctx3, {"sku": "1001"})
    assert result3["added"] is True
    assert any("gate.action" in u for u in session3.fetched_urls)
    assert any("pcCart_jc_getCurrentCart" in u for u in session3.fetched_urls)

    session4 = FakeSession()
    session4.targets = [{"target_id": "t-cs", "url": "https://jdcs.jd.com/index.action?pid=1001"}]
    session4.url = "https://jdcs.jd.com/index.action?pid=1001"
    session4.snapshot_nodes = [
        {"ref": "r-box", "role": "textbox", "name": "输入", "tag": "textarea", "attrs": {}},
        {"ref": "r-send", "role": "button", "name": "发送", "tag": "button", "attrs": {}},
    ]
    ctx4 = _ctx(session4, JD_ADAPTER, "cs-send")
    result4 = await _handler(JD_ADAPTER, "cs-send")(ctx4, {"text": "咨询一下", "sku": "1001"})
    assert result4["sent"] is True


async def test_taobao_cs_send_promo_window_not_adopted() -> None:
    session = FakeSession()
    session.targets = [
        {"target_id": "t-1", "url": "https://item.taobao.com/item.htm?id=111"},
        {"target_id": "t-promo", "url": "https://www.taobao.com/activity?to=wangwang&itemId=222"},
    ]
    session.url = "https://item.taobao.com/item.htm?id=111"
    session.snapshot_nodes = [
        {"ref": "r-cs", "role": "button", "name": "联系客服", "tag": "button", "attrs": {}},
        {"ref": "r-box", "role": "textbox", "name": "输入", "tag": "textarea", "attrs": {}},
        {"ref": "r-send", "role": "button", "name": "发送", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, TAOBAO_ADAPTER, "cs-send")
    result = await _handler(TAOBAO_ADAPTER, "cs-send")(
        ctx, {"text": "咨询222", "item_id": "222"}
    )
    assert result["sent"] is True
    assert ("adopt", "t-promo") not in session.calls


async def test_taobao_cs_send_panel_recheck_failure_refuses() -> None:
    session = FakeSession()
    session.cs_no_new_target = True
    session.panel_sequence = [True, True, False]
    session.url = "https://item.taobao.com/item.htm?id=111"
    session.targets = [{"target_id": "t-1", "url": session.url}]
    session.snapshot_nodes = [
        {"ref": "r-cs", "role": "button", "name": "联系客服", "tag": "button", "attrs": {}},
        {"ref": "r-box", "role": "textbox", "name": "输入", "tag": "textarea", "attrs": {}},
        {"ref": "r-send", "role": "button", "name": "发送", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, TAOBAO_ADAPTER, "cs-send")
    with pytest.raises(SiteError) as exc:
        await _handler(TAOBAO_ADAPTER, "cs-send")(ctx, {"text": "咨询222", "item_id": "222"})
    assert exc.value.code == "target_not_found"
    assert not [c for c in session.calls if c[0] == "input"]
