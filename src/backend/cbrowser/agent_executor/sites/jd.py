"""JD site adapter (t0382).

Search cold-start empty pages retry exactly once (non-risk,
non-genuine-empty only).  Detail prefers the realtime price API and
normalises thumbnail URLs to HD originals.  Customer service uses the
real CDP click (JS clicks cannot open the CS window) and aborts on
the ``passport.jd.com`` secondary-login wall.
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

HOME = "https://www.jd.com"
ITEM = "https://item.jd.com"
SEARCH = "https://search.jd.com/Search"
CS = "https://jdcs.jd.com/index.action"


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


def jd_hd_image(url: str) -> str:
    return re.sub(r"360buyimg\.com/s\d+x\d+_jfs/", "360buyimg.com/jfs/", str(url or ""))


def parse_jd_prices(payload: Any) -> dict[str, Any]:
    entries = payload if isinstance(payload, list) else []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        for key in ("p", "op", "m"):
            value = entry.get(key)
            if value not in (None, "", "-1.00", -1.0, "-1"):
                return {"price": str(value), "source_field": key}
    return {"price": "", "source_field": None}


def should_retry_search(items: list, body_text: str) -> bool:
    if items:
        return False
    if any(marker in body_text for marker in ("没有找到相关", "暂无相关商品")):
        return False
    return True


async def _open(ctx: SiteContext, url: str, *, warmup: bool = False) -> str:
    if warmup:
        landed = await ctx.warmup_then_navigate(HOME, url)
    else:
        await ctx.open_page(url)
        landed = await ctx.wait_for_host(urlsplit(url).hostname)
        await ctx.wait_cloudflare_clear()
        await ctx.assert_no_risk()
    return landed


async def _status(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx, "https://home.jd.com/")
    cookie = str(await ctx.evaluate("document.cookie") or "")
    user = await ctx.evaluate(
        "(() => { const e = document.querySelector('.user-info, #aliveUserName, .user-name');"
        " return e ? (e.innerText || '').trim() : ''; })()"
    )
    url = str(await ctx.evaluate("location.href") or "")
    logged_in = ("pin=" in cookie or bool(user)) and _host_of(url) != "passport.jd.com"
    return {"logged_in": bool(logged_in), "user": str(user or ""), "has_pin_cookie": "pin=" in cookie}


_SEARCH_DOM_JS = """
(() => {
  const rows = [];
  for (const card of document.querySelectorAll('div[data-sku]')) {
    const sku = card.getAttribute('data-sku') || '';
    const titleEl = card.querySelector('[class*="_goods_title_container"] span[title], [class*="_goods_title_"] [title]');
    const priceEl = card.querySelector('[class*="_price_"]');
    const shopEl = card.querySelector('[class*="_name_"] [class*="_limit_"], [class*="_shop_"] a, .p-shop a');
    rows.push({
      sku: sku,
      title: titleEl ? (titleEl.getAttribute('title') || '').trim() : '',
      price_text: priceEl ? (priceEl.innerText || '').trim() : '',
      shop: shopEl ? (shopEl.innerText || '').trim() : '',
    });
  }
  return rows;
})()
"""


def parse_search_rows(rows: list[dict]) -> list[dict[str, Any]]:
    out = []
    for row in rows or []:
        if not isinstance(row, dict) or not row.get("sku"):
            continue
        title = re.sub(r"^(广告|自营|秒杀|PLUS)\s*", "", str(row.get("title", ""))).strip()
        price_m = re.search(r"([\d.,]+)", str(row.get("price_text", "")))
        out.append(
            {
                "sku": str(row["sku"]),
                "title": title,
                "price": price_m.group(1) if price_m else "",
                "shop": str(row.get("shop", "")),
                "url": f"{ITEM}/{row['sku']}.html",
            }
        )
    return out


async def _search(ctx: SiteContext, params: dict) -> dict:
    keyword = str(_param(params, "q", "keyword", required=True, action="search"))
    url = f"{SEARCH}?keyword={quote(keyword)}&enc=utf-8"
    attempts = 0
    while True:
        attempts += 1
        await _open(ctx, url, warmup=attempts == 1)
        try:
            await ctx.wait_for_expression(
                "document.querySelectorAll('div[data-sku]').length > 0", timeout_ms=8000
            )
        except SiteError:
            pass
        rows = await ctx.evaluate(_SEARCH_DOM_JS)
        items = parse_search_rows(rows or [])
        body = await ctx.full_body_text()
        if items or attempts >= 2 or not should_retry_search(items, body):
            return {"keyword": keyword, "items": items, "attempts": attempts}
        # Cold-start empty page: exactly one retry (loop bound).
        await asyncio.sleep(ctx.poll_interval)


_DETAIL_DOM_JS = """
(() => {
  const pick = (sel) => {
    const el = document.querySelector(sel);
    return el ? (el.innerText || '').trim() : '';
  };
  const img = document.querySelector('[class*="spec-preview"] img, [class*="main-img"] img, #spec-img');
  const paramsRows = [];
  for (const dt of document.querySelectorAll('#SPXQ-title .attrs dt, #parameter2 dt, .Ptable dt')) {
    const dd = dt.nextElementSibling;
    paramsRows.push({
      key: (dt.innerText || '').trim(),
      value: dd ? (dd.innerText || '').trim() : '',
    });
  }
  return {
    title: pick('h1'),
    text: (document.body.innerText || '').slice(0, 3000),
    image: img ? (img.getAttribute('src') || '') : '',
    params: paramsRows,
  };
})()
"""


async def _fetch_json(ctx: SiteContext, url: str) -> Any:
    payload = await ctx.same_origin_fetch(url)
    if payload.get("non_json") or payload.get("empty"):
        return None
    return payload.get("data")


def parse_jd_graphic_image(payload: Any) -> str:
    html = ""
    if isinstance(payload, dict):
        html = str(((payload.get("data") or {}).get("graphicContent") or ""))
    m = re.search(r'<img[^>]+src="([^"]+)"', html)
    return jd_hd_image(m.group(1)) if m else ""


async def _detail(ctx: SiteContext, params: dict) -> dict:
    sku = str(_param(params, "sku", "item_id", "id", required=True, action="detail"))
    url = f"{ITEM}/{quote(sku)}.html"
    await _open(ctx, url, warmup=True)
    try:
        price_data = await _fetch_json(ctx, f"https://p.3.cn/prices/mgets?skuIds=J_{quote(sku)}&type=1")
        price = parse_jd_prices(price_data)
    except Exception:  # noqa: BLE001 - realtime price is best-effort; DOM fallback below
        price = {"price": "", "source_field": None}
    dom = await ctx.evaluate(_DETAIL_DOM_JS)
    dom = dom if isinstance(dom, dict) else {}
    if not price["price"]:
        text = str(dom.get("text", ""))
        m = re.search(r"[¥￥]\s*([\d.,]+)", text)
        price = {"price": m.group(1) if m else "", "source_field": "dom"}
    image = jd_hd_image(str(dom.get("image", "")))
    if not image:
        try:
            graphic = await _fetch_json(
                ctx,
                "https://api.m.jd.com/client.action?appid=item-v3&functionId=pc_item_getWareGraphic"
                f"&client=pc&clientVersion=1.0.0&body={quote(json.dumps({'skuId': sku}))}",
            )
            image = parse_jd_graphic_image(graphic)
        except Exception:  # noqa: BLE001 - graphic fallback is best-effort
            image = ""
    return {
        "sku": sku,
        "title": dom.get("title", ""),
        "price": price["price"],
        "price_source": price["source_field"],
        "image": image,
        "params": [
            {"key": p.get("key", ""), "value": p.get("value", "")}
            for p in dom.get("params") or []
            if isinstance(p, dict)
        ],
    }


async def _cart_list(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx, HOME, warmup=False)
    data = await _fetch_json(
        ctx,
        "https://api.m.jd.com/api?appid=JDC_mall_cart&functionId=pcCart_jc_getCurrentCart"
        + "&body=" + quote(json.dumps({"serInfo": {"area": "22_1930_50948_52157"}})),
    )
    items = []
    if isinstance(data, dict):
        for group in data.get("groupList") or []:
            for item in (group or {}).get("items") or []:
                items.append(
                    {
                        "sku": str(item.get("Id") or item.get("skuId") or ""),
                        "name": item.get("Name") or item.get("name", ""),
                        "price": item.get("Price") or item.get("price", ""),
                        "count": item.get("Count") or item.get("count"),
                    }
                )
    return {"items": items}


async def _cart_add(ctx: SiteContext, params: dict) -> dict:
    sku = str(_param(params, "sku", "item_id", required=True, action="cart-add"))
    await _open(ctx, f"{ITEM}/{quote(sku)}.html", warmup=True)
    gate = f"https://cart.jd.com/gate.action?pid={quote(sku)}&pcount=1&ptype=1"
    payload = await ctx.same_origin_fetch(gate)
    if payload.get("status", 0) >= 400:
        raise SiteError(
            "verification_failed",
            f"jd cart gate returned HTTP {payload.get('status')}",
            details={"sku": sku},
        )
    cart = await _cart_list(ctx, {})
    added = any(i.get("sku") == sku for i in cart.get("items", []))
    if not added:
        raise SiteError(
            "verification_failed",
            "jd cart-add could not verify sku in cart after gate call",
            details={"sku": sku},
        )
    return {"sku": sku, "added": True}


_CS_READ_JS = """
(() => {
  const texts = [];
  for (const el of document.querySelectorAll('[class*="message"], [class*="msg"], [class*="bubble"]')) {
    const t = (el.innerText || '').trim();
    if (t) texts.push(t.slice(0, 500));
  }
  return texts;
})()
"""


def _host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


async def _assert_not_passport(ctx: SiteContext) -> None:
    url = str(await ctx.evaluate("location.href") or "")
    if _host_of(url) == "passport.jd.com":
        raise ctx.risk_error(
            "login_wall",
            "jd customer-service secondary login wall (passport.jd.com); human scan required",
        )


async def _open_cs(ctx: SiteContext, url: str) -> None:
    """Open a CS page, polling location for the passport wall (f0002)."""
    await ctx.open_page(url)
    deadline = time.monotonic() + 15.0
    polls = 0
    while True:
        current = str(await ctx.evaluate("location.href") or "")
        if _host_of(current) == "passport.jd.com":
            raise ctx.risk_error(
                "login_wall",
                "jd customer-service secondary login wall (passport.jd.com); human scan required",
            )
        host = urlsplit(current).hostname or ""
        if host == "jdcs.jd.com":
            break
        polls += 1
        if polls >= 200 or time.monotonic() >= deadline:
            raise SiteError(
                "step_timeout",
                f"jd CS page did not reach jdcs host (last url={current!r})",
            )
        await asyncio.sleep(ctx.poll_interval)
    await ctx.assert_no_risk()
    await _assert_not_passport(ctx)


async def _cs_read(ctx: SiteContext, params: dict) -> dict:
    sku = _param(params, "sku", "pid")
    url = f"{CS}?pid={quote(str(sku))}" if sku else CS
    await _open_cs(ctx, url)
    texts = await ctx.evaluate(_CS_READ_JS)
    return {"messages": [str(t) for t in texts or []]}


async def _click_exact(ctx: SiteContext, text: str) -> str:
    """Click the unique exact-name button; ambiguity is an error (f0008)."""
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


async def _cs_open(ctx: SiteContext, params: dict) -> dict:
    sku = str(_param(params, "sku", "item_id", "pid", required=True, action="cs-open"))
    await _open(ctx, f"{ITEM}/{quote(sku)}.html", warmup=True)
    before_ids = {str(t.get("target_id")) for t in await ctx.session.list_targets()}
    await _click_exact(ctx, "联系客服")
    try:
        await ctx.wait_for_target_count(len(before_ids) + 1, timeout_ms=8000)
    except Exception:  # noqa: BLE001 - fall through to direct CS url
        await _open_cs(ctx, f"{CS}?pid={quote(sku)}")
        return {"opened": True, "via": "direct_url"}
    # Adopt the NEW target and verify it (f0002): passport walls and
    # unrelated popups must not report opened.
    new_targets = [
        t
        for t in await ctx.session.list_targets()
        if str(t.get("target_id")) not in before_ids
    ]
    if len(new_targets) != 1:
        raise SiteError(
            "verification_failed",
            f"jd cs-open expected exactly one new target, found {len(new_targets)}",
        )
    new_url = str(new_targets[0].get("url", ""))
    if _host_of(new_url) == "passport.jd.com":
        raise ctx.risk_error(
            "login_wall",
            "jd customer-service secondary login wall (passport.jd.com); human scan required",
        )
    if _host_of(new_url) != "jdcs.jd.com":
        raise SiteError(
            "verification_failed",
            f"jd cs-open new target is not a jdcs window: {new_url}",
        )
    await ctx.session.adopt(str(new_targets[0]["target_id"]))
    ctx.target_id = str(new_targets[0]["target_id"])
    return {"opened": True, "via": "new_target", "url": new_url}


def _jdcs_pid_matches(url: str, sku: str) -> bool:
    if _host_of(url) != "jdcs.jd.com":
        return False
    from urllib.parse import parse_qs

    pid_values = parse_qs(urlsplit(url).query).get("pid", [])
    return sku in pid_values


async def _cs_send(ctx: SiteContext, params: dict) -> dict:
    text = str(_param(params, "text", "content", required=True, action="cs-send"))
    sku = str(_param(params, "sku", "pid", "item_id", required=True, action="cs-send"))
    adopted = await ctx.adopt_by_url_matching(lambda u: _jdcs_pid_matches(u, sku))
    if not adopted:
        await _cs_open(ctx, {"sku": sku})
        adopted = await ctx.adopt_by_url_matching(lambda u: _jdcs_pid_matches(u, sku))
    if not adopted:
        raise SiteError(
            "target_not_found",
            f"jdcs window for pid={sku} not found; refusing to send",
            details={"sku": sku},
        )
    await _assert_not_passport(ctx)
    pre_body = await ctx.full_body_text()
    ref = await ctx.locate_unique_textbox(exclude_text="搜索")
    editor_node = next((n for n in ctx._cached_nodes if str(n.get("ref")) == ref), None)
    await ctx.click_ref(ref)
    await ctx.input_ref(ref, text)
    await _click_exact(ctx, "发送")
    if not await ctx.verify_text_submitted(text, pre_body, editor_node):
        raise SiteError(
            "verification_failed", "jd cs-send could not verify delivery"
        )
    return {"sent": True, "verified": True, "sku": sku}


def _p(**kw: Any) -> dict:
    required = kw.pop("required", [])
    return {"type": "object", "properties": {n: {"type": t} for n, t in kw.items()}, "required": required}


JD_ADAPTER = SiteAdapter(
    name="jd",
    network_policy="domestic_direct",
    description="京东搜索/详情/实时价与咚咚客服",
    base_url=HOME,
    actions=(
        ActionDef("status", level="read", description="登录态验活", handler=_status),
        ActionDef("search", level="read", description="搜索（冷启动空页最多重试1次）", params_schema=_p(q="string", keyword="string"), handler=_search),
        ActionDef("detail", level="read", description="详情与实时价（过滤-1.00，高清图）", params_schema=_p(sku="string", required=["sku"]), handler=_detail),
        ActionDef("cart-list", level="read", description="购物车列表", handler=_cart_list),
        ActionDef("cs-read", level="read", description="咚咚客服消息读取", params_schema=_p(sku="string"), handler=_cs_read),
        ActionDef("cart-add", level="write", description="加入购物车并复检购物车（需 --confirm）", params_schema=_p(sku="string", required=["sku"]), handler=_cart_add),
        ActionDef("cs-open", level="read", description="真实点击联系客服或直达客服页", params_schema=_p(sku="string", required=["sku"]), handler=_cs_open),
        ActionDef("cs-send", level="write", description="客服发消息并复检送达（需 --confirm，sku 必填锚定窗口）", params_schema=_p(text="string", sku="string", required=["text", "sku"]), handler=_cs_send),
    ),
)
