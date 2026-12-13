"""Taobao/Tmall site adapter (t0382).

Anti-risk navigation is structural: pages are NEVER opened by direct
deep link.  Every search/detail entry warms up on ``www.taobao.com``
first, then navigates in-page (``location.href``) to the target, per
the shared ``warmup_then_navigate`` helper.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any
from urllib.parse import quote, urlsplit

from .errors import SiteError
from .registry import ActionDef, SiteAdapter
from .runtime import SiteContext

HOME = "https://www.taobao.com"
ITEM = "https://item.taobao.com/item.htm"
TMALL_ITEM = "https://detail.tmall.com/item.htm"


def _param(params: dict, *names: str, required: bool = False, action: str = "") -> Any:
    for name in names:
        if params.get(name) not in (None, ""):
            return params[name]
    if required:
        raise SiteError(
            "invalid_params",
            f"action {action!r} missing required param ({'/'.join(names)})",
            details={"missing": list(names)},
        )
    return None


def item_url(params: dict) -> str:
    if params.get("url"):
        return str(params["url"])
    item_id = str(_param(params, "item_id", "id", required=True, action="item"))
    host = TMALL_ITEM if params.get("tmall") else ITEM
    return f"{host}?id={quote(item_id)}"


async def _warmup_open(ctx: SiteContext, url: str) -> str:
    landed = await ctx.warmup_then_navigate(HOME, url)
    await _assert_no_risk(ctx)
    return landed


_RISK_DOM_JS = """
(() => {
  const visible = (el) => {
    if (!el) return false;
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) return false;
    let cur = el;
    while (cur) {
      const s = getComputedStyle(cur);
      if (s.display === 'none' || s.visibility === 'hidden') return false;
      cur = cur.parentElement;
    }
    return true;
  };
  return visible(document.querySelector('#nocaptcha'))
    || visible(document.querySelector('#nc_1_wrapper'))
    || visible(document.querySelector('#baxia-dialog-content'));
})()
"""


async def _assert_no_risk(ctx: SiteContext) -> None:
    url = str(await ctx.evaluate("location.href") or "")
    risk_url = any(
        marker in url
        for marker in ("/punish", "/captcha", "/verify", "_____tmd_____", "x5sec")
    )
    dom_risk = bool(await ctx.evaluate(_RISK_DOM_JS))
    if risk_url or dom_risk:
        raise ctx.risk_error(
            "taobao_risk", f"taobao risk wall (url_risk={risk_url}, dom_risk={dom_risk})"
        )
    await ctx.assert_no_risk()


async def _status(ctx: SiteContext, params: dict) -> dict:
    await ctx.open_page(HOME)
    await ctx.wait_for_host("taobao.com")
    await ctx.wait_cloudflare_clear()
    await ctx.assert_no_risk()
    cookie = str(await ctx.evaluate("document.cookie") or "")
    body = await ctx.page_snapshot_text()
    logged_in = "tracknick=" in cookie and "亲，请登录" not in body
    return {"logged_in": logged_in}


_SEARCH_DOM_JS = """
(() => {
  const rows = [];
  for (const card of document.querySelectorAll('[class*="doubleCard--"]')) {
    const a = card.querySelector('a[href*="item.taobao.com"], a[href*="detail.tmall.com"]');
    let itemId = '';
    const href = a ? a.href : '';
    const m = href ? href.match(/[?&]id=(\\d+)/) : null;
    if (m) {
      itemId = m[1];
    } else {
      let cur = card;
      for (let depth = 0; depth < 3 && cur; depth++) {
        const spm = cur.getAttribute && cur.getAttribute('data-spm-act-id');
        if (spm && /^\\d{10,}$/.test(spm)) { itemId = spm; break; }
        cur = cur.parentElement;
      }
    }
    const textOf = (sel) => {
      const el = card.querySelector(sel);
      return el ? (el.innerText || '').trim() : '';
    };
    rows.push({
      item_id: itemId,
      href: href,
      title: textOf('[class*="title--"]'),
      price_int: textOf('[class*="priceInt--"]'),
      price_float: textOf('[class*="priceFloat--"]'),
      sales: textOf('[class*="realSales--"]'),
      shop: textOf('[class*="shopName--"]'),
      city: textOf('[class*="procity--"]'),
    });
  }
  return rows;
})()
"""


def parse_search_rows(rows: list[dict]) -> list[dict[str, Any]]:
    out = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        shop = re.sub(r"\d+年老店|回头客[\d万]+", "", str(row.get("shop", ""))).strip()
        href = str(row.get("href", ""))
        item_id = str(row.get("item_id", ""))
        if not item_id:
            m = re.search(r"[?&]id=(\d+)", href)
            item_id = m.group(1) if m else ""
        if not item_id:
            continue
        price = f"{row.get('price_int', '')}{row.get('price_float', '')}".strip()
        out.append(
            {
                "item_id": item_id,
                "title": str(row.get("title", "")),
                "price": price,
                "sales": str(row.get("sales", "")),
                "shop": shop,
                "city": str(row.get("city", "")),
                "url": href or f"{ITEM}?id={item_id}",
            }
        )
    return out


async def _search(ctx: SiteContext, params: dict) -> dict:
    keyword = str(_param(params, "q", "keyword", required=True, action="search"))
    sort = params.get("sort", "")
    url = f"https://s.taobao.com/search?q={quote(keyword)}"
    if sort in ("sale-desc", "price-asc"):
        url += f"&sort={sort}"
    await _warmup_open(ctx, url)
    try:
        await ctx.wait_for_expression(
            "document.querySelectorAll('a[href*=\"item.taobao.com\"], a[href*=\"detail.tmall.com\"]').length > 0",
            timeout_ms=15000,
        )
    except SiteError:
        pass
    try:
        await ctx.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    except Exception:  # noqa: BLE001 - scroll is best-effort lazy-load trigger
        pass
    # Risk walls often render during the wait above; re-check before
    # extracting so a slider never degrades into a successful empty page.
    await _assert_no_risk(ctx)
    rows = await ctx.evaluate(_SEARCH_DOM_JS)
    await _assert_no_risk(ctx)
    return {"keyword": keyword, "source": "dom", "items": parse_search_rows(rows or [])}


_DETAIL_DOM_JS = """
(() => {
  const pick = (sel) => {
    const el = document.querySelector(sel);
    return el ? (el.innerText || '').trim() : '';
  };
  const skus = [];
  for (const el of document.querySelectorAll('[class*="skuItem--"], [class*="valueItem--"]')) {
    const cls = el.className || '';
    skus.push({
      text: (el.innerText || '').trim(),
      disabled: /disabled|gray/.test(cls),
    });
  }
  return {
    title: pick('[class*="mainTitle--"]') || document.title || '',
    text: (document.body.innerText || '').slice(0, 3000),
    shop: pick('[class*="shopName--"]') || pick('[class*="seller--"]'),
    location: pick('[class*="procity--"]') || pick('[class*="location--"]'),
    skus: skus,
  };
})()
"""


def parse_detail_dom(data: dict) -> dict[str, Any]:
    text = str(data.get("text", ""))
    price_m = re.search(r"[¥￥]\s*([\d.,]+)", text)
    sales_m = re.search(r"([\d.]+(?:万|\+)?)\s*人付款", text)
    return {
        "title": data.get("title", ""),
        "shop": str(data.get("shop", "")),
        "location": str(data.get("location", "")),
        "price": price_m.group(1) if price_m else "",
        "sales": sales_m.group(1) if sales_m else "",
        "skus": [
            {"text": s.get("text", ""), "available": not bool(s.get("disabled"))}
            for s in data.get("skus") or []
            if isinstance(s, dict) and s.get("text")
        ],
    }


async def _detail(ctx: SiteContext, params: dict) -> dict:
    url = item_url(params)
    await _warmup_open(ctx, url)
    try:
        await ctx.wait_for_expression(
            "document.readyState === 'complete'", timeout_ms=15000
        )
    except SiteError:
        pass
    await _assert_no_risk(ctx)
    data = await ctx.evaluate(_DETAIL_DOM_JS)
    parsed = parse_detail_dom(data if isinstance(data, dict) else {})
    return {"url": url, **parsed}


def parse_jsonp_rate_text(text: str) -> dict[str, Any]:
    """Unwrap a ``callback({...})`` JSONP payload; raise on garbage."""
    stripped = str(text or "").strip()
    start = stripped.find("(")
    end = stripped.rfind(")")
    if start < 0 or end <= start:
        raise SiteError(
            "non_json_response", "taobao rates response is not JSONP", details={}
        )
    try:
        payload = json.loads(stripped[start + 1 : end])
    except ValueError as exc:
        raise SiteError(
            "non_json_response", f"taobao rates JSONP parse failed: {exc}"
        ) from None
    return payload if isinstance(payload, dict) else {"data": payload}


async def _rates(ctx: SiteContext, params: dict) -> dict:
    item_id = str(_param(params, "item_id", "id", required=True, action="rates"))
    seller_id = str(_param(params, "seller_id", required=True, action="rates"))
    await _warmup_open(ctx, f"{ITEM}?id={quote(item_id)}")
    from urllib.parse import urlencode

    rate_url = "https://rate.tmall.com/list_detail_rate.htm?" + urlencode(
        {
            "itemId": item_id,
            "sellerId": seller_id,
            "order": 3,
            "currentPage": 1,
            "append": 0,
            "content": 1,
            "needFold": 0,
        }
    )
    raw = await ctx.evaluate(
        f"fetch({json.dumps(rate_url)}, {{credentials: 'include'}}).then(r => r.text())"
    )
    payload = parse_jsonp_rate_text(str(raw or ""))
    rate_list = ((payload.get("rateDetail") or {}).get("rateList") or [])
    return {
        "item_id": item_id,
        "rates": [
            {
                "content": r.get("rateContent", ""),
                "date": r.get("rateDate", ""),
                "sku": r.get("auctionSku", ""),
            }
            for r in rate_list
            if isinstance(r, dict)
        ],
    }


async def _snapshot_click_exact(ctx: SiteContext, text: str) -> str:
    """Click the unique exact-text button; raise when ambiguous/absent."""
    nodes = await ctx.snapshot_nodes()
    exact = [
        n
        for n in nodes
        if str(n.get("name", "")) == text
        and (n.get("role") == "button" or str(n.get("tag", "")).lower() in ("button", "a"))
    ]
    if not exact:
        raise SiteError("target_not_found", f"button {text!r} not found")
    if len(exact) > 1:
        raise SiteError(
            "target_not_found",
            f"button {text!r} is ambiguous ({len(exact)} matches)",
            details={"count": len(exact)},
        )
    ref = str(exact[0].get("ref", ""))
    await ctx.click_ref(ref)
    return ref


async def _cart_add(ctx: SiteContext, params: dict) -> dict:
    url = item_url(params)
    await _warmup_open(ctx, url)
    success_phrases = ("成功加入购物车", "已加入购物车")

    def _phrase_count(body: str) -> int:
        return sum(body.count(p) for p in success_phrases)

    # Baseline first (f0003): pages routinely contain the phrase in
    # reviews/recommendations; only growth after the click counts.
    before = _phrase_count(await ctx.full_body_text())
    await _snapshot_click_exact(ctx, "加入购物车")
    deadline = time.monotonic() + 10.0
    polls = 0
    while True:
        body = await ctx.full_body_text()
        if _phrase_count(body) > before:
            return {"added": True, "verified": True}
        polls += 1
        if polls >= 200 or time.monotonic() >= deadline:
            if "请选择" in body:
                raise SiteError(
                    "verification_failed",
                    "cart-add rejected: please select a specification first",
                )
            raise SiteError(
                "verification_failed", "cart-add toast not observed after click"
            )
        await asyncio.sleep(ctx.poll_interval)


_CS_MESSAGES_JS = """
(() => {
  const texts = [];
  for (const el of document.querySelectorAll('[class*="message"], [class*="msg-item"], [class*="bubble"]')) {
    const t = (el.innerText || '').trim();
    if (t) texts.push(t.slice(0, 500));
  }
  return texts;
})()
"""


_CS_PANEL_JS = (
    "!!document.querySelector('[class*=\"wangwang\"], [class*=\"cs-panel\"], [class*=\"im-window\"]')"
)


async def _cs_read(ctx: SiteContext, params: dict) -> dict:
    adopted = await ctx.adopt_by_url_matching(_is_wangwang_host)
    if not adopted:
        # In-page panel only when a CS panel is verifiably present on
        # the current page; never adopt an arbitrary taobao page (f0010).
        panel = bool(await ctx.evaluate(_CS_PANEL_JS))
        if not panel:
            raise SiteError(
                "target_not_found",
                "no taobao customer-service window or panel is open; run cs-open first",
            )
        adopted = ctx.target_id or await ctx.ensure_target()
    await ctx.assert_no_risk()
    texts = await ctx.evaluate(_CS_MESSAGES_JS)
    messages = [str(t) for t in texts or []]
    if not messages:
        # CS chat commonly lives in a child frame: snapshot nodes from
        # non-main frames carry the rendered message text (f0009).
        # Only message-carrying roles pass; every widget role and known
        # chrome labels are excluded (f0016/f0019).
        _message_roles = {"static", "generic", "paragraph", "listitem", "log"}
        _control_names = {
            "发送", "发送按钮", "请输入消息", "请输入内容",
            "客服中心标题", "发送给商家",
        }
        frame_texts = [
            str(n.get("name", "")).strip()
            for n in await ctx.snapshot_nodes()
            if str(n.get("frame_id", "")) not in ("", "f0")
            and str(n.get("name", "")).strip()
            and n.get("role") in _message_roles
            and str(n.get("name", "")).strip() not in _control_names
        ]
        messages = frame_texts
    return {"messages": messages}


async def _cs_open(ctx: SiteContext, params: dict) -> dict:
    url = item_url(params)
    await _warmup_open(ctx, url)
    before_ids = {str(t.get("target_id")) for t in await ctx.session.list_targets()}
    await _snapshot_click_exact(ctx, "联系客服")
    try:
        await ctx.wait_for_target_count(len(before_ids) + 1, timeout_ms=8000)
    except Exception:  # noqa: BLE001 - in-page CS panel is an accepted outcome
        panel = bool(await ctx.evaluate(_CS_PANEL_JS))
        if panel:
            return {"opened": True, "via": "in_page_panel"}
        raise SiteError(
            "verification_failed",
            "cs-open produced neither a new target nor a visible CS panel",
        ) from None
    # Adopt the NEW target and verify it is actually a CS window (f0002).
    new_targets = [
        t
        for t in await ctx.session.list_targets()
        if str(t.get("target_id")) not in before_ids
    ]
    if len(new_targets) != 1:
        raise SiteError(
            "verification_failed",
            f"cs-open expected exactly one new target, found {len(new_targets)}",
        )
    new_url = str(new_targets[0].get("url", ""))
    if "login.taobao.com" in new_url or "login.tmall.com" in new_url:
        raise ctx.risk_error("login_wall", f"taobao cs-open landed on login wall: {new_url}")
    # Host-level wangwang check BEFORE adopting (f0018/f0021): a promo
    # URL merely containing "wangwang" in query or as a subdomain label
    # of a foreign host is not a CS window, and a rejected target must
    # not become the current target.
    if not _is_wangwang_host(new_url):
        raise SiteError(
            "verification_failed",
            f"cs-open new target is not a wangwang CS window: {new_url}",
        )
    await ctx.session.adopt(str(new_targets[0]["target_id"]))
    ctx.target_id = str(new_targets[0]["target_id"])
    return {"opened": True, "via": "new_target", "url": new_url}


def _is_wangwang_host(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return host == "wangwang.taobao.com" or host == "wangwang.tmall.com"


def _wangwang_matches(url: str, item_id: str | None, seller_id: str | None) -> bool:
    """Exact anchor match: host plus query-value/path-segment equality.

    Whole-URL substring matching would adopt an itemId=1222 window for
    item 222 (f0022); only exact parameter values (or path segments)
    count as anchors.
    """
    if not _is_wangwang_host(url):
        return False
    from urllib.parse import parse_qs

    parts = urlsplit(url)
    query = parse_qs(parts.query)
    segments = {seg for seg in parts.path.split("/") if seg}
    # Key-scoped equality (f0023): a stray note=222 parameter must not
    # anchor item 222; only item-ish keys (or exact path segments) do.
    item_values = {
        v
        for key in ("itemId", "item_id", "item", "id")
        for v in query.get(key, [])
    }
    seller_values = {
        v
        for key in ("sellerId", "seller_id", "seller", "sellerNick")
        for v in query.get(key, [])
    }
    if item_id and (str(item_id) in item_values or str(item_id) in segments):
        return True
    if seller_id and (str(seller_id) in seller_values or str(seller_id) in segments):
        return True
    return False


async def _cs_send(ctx: SiteContext, params: dict) -> dict:
    text = str(_param(params, "text", "content", required=True, action="cs-send"))
    item_id = _param(params, "item_id", "id")
    seller_id = _param(params, "seller_id")
    if not item_id and not seller_id:
        raise SiteError(
            "invalid_params",
            "cs-send requires item_id or seller_id to anchor the CS window",
        )
    def _matches(url: str) -> bool:
        return _wangwang_matches(
            url,
            str(item_id) if item_id else None,
            str(seller_id) if seller_id else None,
        )

    # Ambiguous multi-window matches refuse outright (f0013): falling
    # through to a panel guess would misdirect the message.
    targets = await ctx.session.list_targets()
    match_count = sum(1 for t in targets if _matches(str(t.get("url", ""))))
    if match_count > 1:
        raise SiteError(
            "target_not_found",
            f"multiple wangwang windows match the anchor ({match_count}); refusing to send",
        )
    async def _panel_anchor_ok() -> bool:
        # Panel path only when the CURRENT page is anchored to the same
        # item (URL id) — a panel on another item's page is a different
        # shop's CS session (f0013/f0017).
        if not bool(await ctx.evaluate(_CS_PANEL_JS)):
            return False
        current_url = str(await ctx.evaluate("location.href") or "")
        from urllib.parse import parse_qs

        page_ids = parse_qs(urlsplit(current_url).query).get("id", [])
        if item_id and str(item_id) in page_ids:
            return True
        if not item_id and seller_id:
            panel_text = str(
                await ctx.evaluate(
                    "(() => { const e = document.querySelector("
                    "'[class*=\"wangwang\"], [class*=\"cs-panel\"], [class*=\"im-window\"]');"
                    " return e ? (e.innerText || '') : ''; })()"
                )
                or ""
            )
            return str(seller_id) in panel_text
        return False

    adopted = await ctx.adopt_by_url_matching(_matches)
    if not adopted and not await _panel_anchor_ok():
        # Open from the item page, then re-anchor by the cs-open outcome.
        opened = await _cs_open(ctx, params)
        if opened.get("via") == "in_page_panel":
            # _cs_open navigated THIS page to the anchored item and
            # verified its panel; re-verify anchoring on the new page
            # instead of demanding a wangwang URL it will never have.
            if not await _panel_anchor_ok():
                raise SiteError(
                    "target_not_found",
                    "taobao CS panel after re-anchor is not anchored to the given item/seller; refusing to send",
                )
            adopted = ctx.target_id
        else:
            adopted = await ctx.adopt_by_url_matching(_matches)
            if not adopted:
                adopted = ctx.target_id
                current_url = str(await ctx.evaluate("location.href") or "")
                if not _is_wangwang_host(current_url):
                    raise SiteError(
                        "target_not_found",
                        "taobao CS window for the given item/seller not found; refusing to send",
                    )
    pre_body = await ctx.full_body_text()
    ref = await ctx.locate_unique_textbox(exclude_text="搜索")
    editor_node = next((n for n in ctx._cached_nodes if str(n.get("ref")) == ref), None)
    await ctx.click_ref(ref)
    await ctx.input_ref(ref, text)
    await _snapshot_click_exact(ctx, "发送")
    if not await ctx.verify_text_submitted(text, pre_body, editor_node):
        raise SiteError(
            "verification_failed", "cs-send could not verify message on screen"
        )
    return {"sent": True, "verified": True}


def _p(**kw: Any) -> dict:
    required = kw.pop("required", [])
    return {"type": "object", "properties": {n: {"type": t} for n, t in kw.items()}, "required": required}


TAOBAO_ADAPTER = SiteAdapter(
    name="taobao",
    network_policy="domestic_direct",
    description="淘宝/天猫：首页预热页内跳转、搜索/详情/评价与网页客服",
    base_url=HOME,
    actions=(
        ActionDef("status", level="read", description="首页登录态验活", handler=_status),
        ActionDef("search", level="read", description="首页预热后页内跳转搜索（绝不直达深链）", params_schema=_p(q="string", keyword="string", sort="string"), handler=_search),
        ActionDef("detail", level="read", description="商品详情（经首页跳转）", params_schema=_p(item_id="string", url="string", tmall="boolean"), handler=_detail),
        ActionDef("rates", level="read", description="评价列表（JSONP 低频拉取）", params_schema=_p(item_id="string", seller_id="string", required=["item_id", "seller_id"]), handler=_rates),
        ActionDef("cs-read", level="read", description="读取网页客服会话消息", handler=_cs_read),
        ActionDef("cart-add", level="write", description="加入购物车（唯一按钮+toast复检，需 --confirm）", params_schema=_p(item_id="string", url="string"), handler=_cart_add),
        ActionDef("cs-open", level="read", description="详情页点击联系客服打开网页客服", params_schema=_p(item_id="string", url="string"), handler=_cs_open),
        ActionDef("cs-send", level="write", description="客服发消息并复检上屏（需 --confirm 与 item_id 锚定）", params_schema=_p(text="string", item_id="string", seller_id="string", required=["text", "item_id"]), handler=_cs_send),
    ),
)
