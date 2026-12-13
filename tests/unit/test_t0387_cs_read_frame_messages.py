"""t0387: cs-read child-frame container reads and JS coverage locks.

Covers the four follow-ups left by t0382:
1. ``cs-read`` reads message containers inside child frames instead of the
   hard-coded control-name table.
2. ``jd`` ``status`` user/passport conjuncts and ``cart-list`` no-sku branch.
3. ``taobao`` ``status`` tracknick/body conjuncts and wangwang path-segment
   anchors.
4. Real execution of the taobao search ``spm`` ancestor JS and the message
   container JS against stub DOMs (Node).
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from cbrowser.agent_executor.session import ExecutorSession, SessionError
from cbrowser.agent_executor.sites.errors import RiskBlockedError
from cbrowser.agent_executor.sites.jd import JD_ADAPTER
from cbrowser.agent_executor.sites.taobao import (
    _CS_MESSAGES_JS,
    _SEARCH_DOM_JS,
    TAOBAO_ADAPTER,
    _wangwang_matches,
)

from tests.unit.test_t0382_domestic_ecommerce_sites import (
    FakeSession,
    _ctx,
    _envelope,
    _handler,
)

# ---------------------------------------------------------------- child frames


class _FakeCdpClient:
    """Serve frame enumeration, isolated worlds and per-context values."""

    def __init__(
        self,
        tree: dict[str, Any],
        values: dict[int, Any] | None = None,
        *,
        broken_frames: set[str] | None = None,
        error_contexts: set[int] | None = None,
    ) -> None:
        self.tree = tree
        self.values = values or {}
        self.broken_frames = broken_frames or set()
        self.error_contexts = error_contexts or set()
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def send(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        session_id: str | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        payload = dict(params or {})
        self.calls.append((method, payload))
        if method == "Page.getFrameTree":
            return {"frameTree": self.tree}
        if method == "Page.createIsolatedWorld":
            frame_id = str(payload.get("frameId", ""))
            if frame_id in self.broken_frames:
                raise SessionError("cdp_error", f"frame {frame_id} is gone")
            return {"executionContextId": 100 + int(frame_id.removeprefix("f"))}
        if method == "Runtime.evaluate":
            context_id = int(payload.get("contextId", 0))
            if context_id in self.error_contexts:
                return {"exceptionDetails": {"exception": {"description": "boom"}}}
            return {"result": {"value": self.values.get(context_id)}}
        raise AssertionError(f"unexpected CDP method {method}")


def _frame(frame_id: str, *children: dict[str, Any]) -> dict[str, Any]:
    return {
        "frame": {"id": frame_id, "loaderId": f"l-{frame_id}"},
        "childFrames": list(children),
    }


def _session_with(client: _FakeCdpClient) -> ExecutorSession:
    session = ExecutorSession(
        endpoint="ws://127.0.0.1:1/cdp",
        token="token",
        profile_id="prf_fake",
        runtime_instance_id="rt-1",
    )
    session._client = client  # type: ignore[assignment]
    session._target_sessions["t-1"] = "s-1"
    session._session_targets["s-1"] = "t-1"
    return session


async def test_child_frame_evaluation_skips_main_and_broken_frames() -> None:
    tree = _frame("f1", _frame("f2", _frame("f4")), _frame("f3"), _frame("f5"))
    client = _FakeCdpClient(
        tree,
        values={102: ["真消息A"], 103: ["真消息B"], 104: []},
        broken_frames={"f5"},
    )
    session = _session_with(client)

    results = await session.extract_in_child_frames("t-1", "probe()")

    assert results == [["真消息A"], [], ["真消息B"]]
    contexts = [
        params["contextId"]
        for method, params in client.calls
        if method == "Runtime.evaluate"
    ]
    assert contexts == [102, 104, 103]
    assert all(
        params["expression"] == "probe()"
        for method, params in client.calls
        if method == "Runtime.evaluate"
    )


async def test_child_frame_evaluation_skips_frames_that_raise() -> None:
    tree = _frame("f1", _frame("f2"), _frame("f3"))
    client = _FakeCdpClient(
        tree,
        values={102: ["ok"], 103: ["unreachable"]},
        error_contexts={102},
    )
    session = _session_with(client)

    results = await session.extract_in_child_frames("t-1", "probe()")

    assert results == [["unreachable"]]


async def test_child_frame_evaluation_without_children_returns_empty() -> None:
    client = _FakeCdpClient(_frame("f1"))
    session = _session_with(client)

    assert await session.extract_in_child_frames("t-1", "probe()") == []


# --------------------------------------------------------------------- cs-read


def _cs_session(main_texts: list[str], child_texts: list[list[str]]) -> FakeSession:
    session = FakeSession()
    session.targets = [
        {"target_id": "t-cs", "url": "https://wangwang.taobao.com/chat?itemId=1"}
    ]
    session.url = "https://wangwang.taobao.com/chat?itemId=1"
    session.dom_values = {'[class*="message"]': main_texts}
    session.child_frame_texts = child_texts
    return session


async def test_cs_read_uses_child_frame_containers_not_snapshot_chrome() -> None:
    session = _cs_session([], [["买家消息你好"], ["卖家消息在的"]])
    session.snapshot_nodes = [
        {
            "ref": "n1",
            "role": "static",
            "name": "在线客服咨询",
            "tag": "div",
            "attrs": {},
            "frame_id": "f1",
        },
        {
            "ref": "n2",
            "role": "generic",
            "name": "消息设置与通知",
            "tag": "div",
            "attrs": {},
            "frame_id": "f1",
        },
        {
            "ref": "n3",
            "role": "static",
            "name": "买家消息你好",
            "tag": "div",
            "attrs": {},
            "frame_id": "f1",
        },
    ]
    ctx = _ctx(session, TAOBAO_ADAPTER, "cs-read")

    result = await _handler(TAOBAO_ADAPTER, "cs-read")(ctx, {})

    assert result["messages"] == ["买家消息你好", "卖家消息在的"]
    assert ("snapshot", "t-cs") not in session.calls


async def test_cs_read_keeps_main_frame_priority() -> None:
    session = _cs_session(["主帧消息"], [["子帧消息"]])
    ctx = _ctx(session, TAOBAO_ADAPTER, "cs-read")

    result = await _handler(TAOBAO_ADAPTER, "cs-read")(ctx, {})

    assert result["messages"] == ["主帧消息"]


async def test_cs_read_without_any_message_container_returns_empty() -> None:
    session = _cs_session([], [[], []])
    ctx = _ctx(session, TAOBAO_ADAPTER, "cs-read")

    result = await _handler(TAOBAO_ADAPTER, "cs-read")(ctx, {})

    assert result["messages"] == []


# ------------------------------------------------------------- jd status/cart


async def test_jd_status_user_conjunct_alone_marks_logged_in() -> None:
    session = FakeSession()
    session.cookie = "other=1"
    session.dom_values = {".user-info": "京东用户"}
    ctx = _ctx(session, JD_ADAPTER, "status")

    result = await _handler(JD_ADAPTER, "status")(ctx, {})

    assert result["logged_in"] is True
    assert result["has_pin_cookie"] is False
    assert result["user"] == "京东用户"


async def test_jd_status_pin_cookie_alone_marks_logged_in() -> None:
    session = FakeSession()
    session.cookie = "pin=fakeuser"
    ctx = _ctx(session, JD_ADAPTER, "status")

    result = await _handler(JD_ADAPTER, "status")(ctx, {})

    assert result["logged_in"] is True
    assert result["has_pin_cookie"] is True
    assert result["user"] == ""


async def test_jd_status_passport_landing_blocks_instead_of_logging_in() -> None:
    session = FakeSession()
    session.cookie = "pin=fakeuser"
    session.dom_values = {".user-info": "京东用户"}
    session.load_redirect_url = "https://passport.jd.com/new/login.aspx"
    # The real passport page carries both 「获取验证码」 and login-wall text;
    # pattern order alone would report captcha, so the host verdict must win.
    session.body = "扫码安全登录 获取验证码 用户名登录"
    ctx = _ctx(session, JD_ADAPTER, "status")

    with pytest.raises(RiskBlockedError) as exc:
        await _handler(JD_ADAPTER, "status")(ctx, {})

    assert exc.value.code == "risk_blocked"
    assert exc.value.signal == "login_wall"


async def test_jd_cart_list_skips_entries_without_sku() -> None:
    session = FakeSession()
    session.fetch_queue = [
        (
            "pcCart_jc_getCurrentCart",
            _envelope(
                {
                    "groupList": [
                        {
                            "items": [
                                {"Name": "无编号商品", "Price": "1.0", "Count": 2},
                                {"skuId": "2002", "Name": "备用编号", "Price": "2.0", "Count": 1},
                                {"Id": "1001", "Name": "正常商品", "Price": "9.9", "Count": 3},
                            ]
                        }
                    ]
                }
            ),
        )
    ]
    ctx = _ctx(session, JD_ADAPTER, "cart-list")

    result = await _handler(JD_ADAPTER, "cart-list")(ctx, {})

    assert [item["sku"] for item in result["items"]] == ["2002", "1001"]
    assert result["items"][1]["name"] == "正常商品"
    assert result["items"][1]["price"] == "9.9"
    assert result["items"][1]["count"] == 3


# ---------------------------------------------------------- taobao status/send


async def test_taobao_status_requires_tracknick_cookie() -> None:
    session = FakeSession()
    session.cookie = "other=1"
    session.body = "首页正文"
    ctx = _ctx(session, TAOBAO_ADAPTER, "status")

    result = await _handler(TAOBAO_ADAPTER, "status")(ctx, {})

    assert result["logged_in"] is False


async def test_taobao_status_requires_clean_body() -> None:
    session = FakeSession()
    session.cookie = "tracknick=fake"
    session.body = "请先登录 亲，请登录"
    ctx = _ctx(session, TAOBAO_ADAPTER, "status")

    result = await _handler(TAOBAO_ADAPTER, "status")(ctx, {})

    assert result["logged_in"] is False


def test_wangwang_path_segment_anchor() -> None:
    assert _wangwang_matches("https://wangwang.taobao.com/222/chat", "222", None)
    assert not _wangwang_matches("https://wangwang.taobao.com/1222/chat", "222", None)
    assert not _wangwang_matches("https://www.taobao.com/222/chat", "222", None)
    assert _wangwang_matches("https://wangwang.tmall.com/s9/chat", None, "s9")
    assert not _wangwang_matches("https://wangwang.taobao.com/222/chat", "1222", None)


# ---------------------------------------------------------------- JS execution


def _run_js(tmp_path: Path, expr: str, harness: str) -> Any:
    node = shutil.which("node")
    if not node:
        pytest.skip("node not available for JS execution evidence")
    (tmp_path / "expr.js").write_text(expr, encoding="utf-8")
    runner = tmp_path / "runner.mjs"
    runner.write_text(
        "import { readFileSync } from 'node:fs';\n"
        "const expr = readFileSync(new URL('./expr.js', import.meta.url), 'utf8');\n"
        f"{harness}\n"
        "console.log(JSON.stringify(await eval(expr)));\n",
        encoding="utf-8",
    )
    proc = subprocess.run(
        [node, str(runner)], capture_output=True, text=True, timeout=60, check=False
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


_CS_DOM_HARNESS = """
const nodes = [
  { className: 'cs-header-title', innerText: '在线客服咨询' },
  { className: 'notice-bar', innerText: '消息设置与通知' },
  { className: 'message-item', innerText: '  买家消息你好  ' },
  { className: 'bubble-right', innerText: '卖家消息在的' },
  { className: 'msg-item next-empty', innerText: '   ' },
  { className: 'plain-div', innerText: '普通 chrome 文案' },
  { className: 'message-item long', innerText: 'x'.repeat(600) },
  // Nested pair: an outer list container wrapping one real message bubble.
  {
    className: 'message-list',
    innerText: '嵌套消息',
    children: [{ className: 'bubble-right', innerText: '嵌套消息' }],
  },
];
const matches = (node, selector) => selector
  .split(',')
  .map((part) => part.trim())
  .filter(Boolean)
  .some((part) => {
    const m = part.match(/^\\[class\\*="([^"]+)"\\]$/);
    return m ? node.className.includes(m[1]) : false;
  });
const descendants = (node) => (node.children || []).flatMap((c) => [c, ...descendants(c)]);
const flat = nodes.flatMap((node) => [node, ...descendants(node)]);
for (const node of flat) {
  node.querySelector = (selector) =>
    descendants(node).find((child) => matches(child, selector)) || null;
}
globalThis.document = {
  querySelectorAll: (selector) => flat.filter((n) => matches(n, selector)),
};
"""


def test_cs_messages_js_returns_only_message_containers(tmp_path: Path) -> None:
    texts = _run_js(tmp_path, _CS_MESSAGES_JS, _CS_DOM_HARNESS)

    # Nested containers report once (innermost), never twice.
    assert texts == ["买家消息你好", "卖家消息在的", "x" * 500, "嵌套消息"]


_SEARCH_DOM_HARNESS = """
const el = (attrs, innerText, children = {}, parent = null) => ({
  attrs,
  innerText,
  children,
  parentElement: parent,
  getAttribute(key) {
    return Object.prototype.hasOwnProperty.call(this.attrs, key) ? this.attrs[key] : null;
  },
  querySelector(selector) {
    return Object.prototype.hasOwnProperty.call(this.children, selector)
      ? this.children[selector]
      : null;
  },
});
const anchor = (href) => ({ href });
const card = (attrs, href, children = {}) => {
  const node = el(attrs, '卡片正文', {
    'a[href*="item.taobao.com"], a[href*="detail.tmall.com"]': href ? anchor(href) : null,
    '[class*="title--"]': el({}, '标题'),
    '[class*="priceInt--"]': el({}, '9'),
    '[class*="priceFloat--"]': el({}, '.9'),
    '[class*="realSales--"]': el({}, '100+人付款'),
    '[class*="shopName--"]': el({}, '店铺'),
    '[class*="procity--"]': el({}, '浙江 杭州'),
    ...children,
  });
  return node;
};
// A: href id wins over any spm ancestor.
const rootA = el({}, '', {});
const parentA = el({}, '', {}, rootA);
const cardA = card({ 'data-spm-act-id': '9999999999' }, 'https://item.taobao.com/item.htm?id=111');
cardA.parentElement = parentA;
// B: spm on the card itself.
const cardB = card({ 'data-spm-act-id': '2222222222' }, 'https://item.taobao.com/item.htm');
// C: spm on the grandparent (third lookup level).
const rootC = el({}, '', {});
const grandC = el({ 'data-spm-act-id': '3333333333' }, '', {}, rootC);
const parentC = el({}, '', {}, grandC);
const cardC = card({}, 'https://item.taobao.com/item.htm');
cardC.parentElement = parentC;
// D: spm only on the great-grandparent (fourth level, out of reach).
const greatD = el({ 'data-spm-act-id': '4444444444' }, '');
const parentD = el({}, '', {}, greatD);
const rootD = el({}, '', {}, parentD);
const cardD = card({}, 'https://item.taobao.com/item.htm');
cardD.parentElement = rootD;
// E: spm present but not a 10+ digit id.
const cardE = card({ 'data-spm-act-id': '12345' }, 'https://item.taobao.com/item.htm');
// F: neither href id nor spm.
const cardF = card({}, 'http://example.com/other');
globalThis.document = {
  querySelectorAll: (selector) => (selector.includes('doubleCard--') ? [cardA, cardB, cardC, cardD, cardE, cardF] : []),
};
"""


def test_taobao_search_spm_ancestor_js_scenarios(tmp_path: Path) -> None:
    rows = _run_js(tmp_path, _SEARCH_DOM_JS, _SEARCH_DOM_HARNESS)

    assert [row["item_id"] for row in rows] == [
        "111",
        "2222222222",
        "3333333333",
        "",
        "",
        "",
    ]
    assert rows[0]["href"] == "https://item.taobao.com/item.htm?id=111"
    assert rows[5]["href"] == "http://example.com/other"
    assert all(row["title"] == "标题" for row in rows)
