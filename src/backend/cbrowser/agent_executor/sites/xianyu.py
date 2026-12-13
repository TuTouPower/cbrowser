"""Xianyu (Goofish) site adapter (t0382).

Search/detail prefer the page's own ``window.lib.mtop.request`` SDK
(zero hand-written signing) and fall back to DOM extraction.  IM read/
send runs on the real page through snapshot refs and real CDP input,
with a post-send tail verification.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any
from urllib.parse import quote

from .errors import SiteError
from .registry import ActionDef, SiteAdapter
from .runtime import SiteContext

BASE = "https://www.goofish.com"
MTOP_SEARCH_API = "mtop.taobao.idlemtopsearch.pc.search"
MTOP_DETAIL_API = "mtop.taobao.idle.pc.detail"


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


async def _open(ctx: SiteContext, url: str) -> None:
    await ctx.open_page(url)
    from urllib.parse import urlsplit

    await ctx.wait_for_host(urlsplit(url).hostname)
    await ctx.wait_cloudflare_clear()
    await ctx.assert_no_risk()


def check_mtop_ret(ctx: SiteContext, payload: Any) -> None:
    ret = payload.get("ret") if isinstance(payload, dict) else None
    if isinstance(ret, list):
        text = " ".join(str(r) for r in ret)
        if any(k in text for k in ("FAIL_SYS_SESSION_EXPIRED", "SESSION_EXPIRED", "FAIL_SYS_TOKEN")):
            raise ctx.risk_error("login_wall", f"xianyu MTOP session expired: {text[:120]}")


def parse_mtop_search(payload: dict) -> list[dict[str, Any]]:
    result_list = (((payload.get("data") or {}).get("resultList")) or [])
    out = []
    for entry in result_list:
        data = entry.get("data") or {}
        item_root = data.get("item") or {}
        main = item_root.get("main") or {}
        ex = main.get("exContent") or item_root.get("exContent") or data.get("exContent") or {}
        if not main and not ex:
            continue
        args = ((main.get("clickParam") or {}).get("args") or {})
        out.append(
            {
                "item_id": str(args.get("item_id") or ex.get("item_id") or ""),
                "title": ex.get("title", ""),
                "price": args.get("price", ""),
                "city": args.get("p_city") or ex.get("area", ""),
                "want_num": args.get("wantNum"),
                "condition": ex.get("condition") or ex.get("stuffStatus", ""),
                "brand": ex.get("brand", ""),
                "seller": ex.get("userNickName", ""),
            }
        )
    return out


def parse_mtop_detail(payload: dict) -> dict[str, Any]:
    data = payload.get("data") or {}
    item = data.get("itemDO") or {}
    seller = data.get("sellerDO") or {}
    images = [img.get("url", "") for img in item.get("imageInfos") or [] if isinstance(img, dict)]
    return {
        "item_id": str(item.get("itemId") or ""),
        "title": item.get("title", ""),
        "desc": item.get("desc", ""),
        "price": item.get("soldPrice") or item.get("defaultPrice", ""),
        "original_price": item.get("originalPrice", ""),
        "want_count": item.get("wantCnt"),
        "collect_count": item.get("collectCnt"),
        "browse_count": item.get("browseCnt"),
        "status": item.get("itemStatusStr", ""),
        "images": [u for u in images if u],
        "seller": {
            "nick": seller.get("nick", ""),
            "seller_id": str(seller.get("sellerId", "")),
            "city": seller.get("publishCity", ""),
            "summary": seller.get("xianyuSummary", ""),
            "reply_ratio_24h": seller.get("replyRatio24h"),
        },
    }


_IM_NOISE_EXACT = {"发送", "闲鱼号", "立即购买"}


def filter_im_texts(texts: list[Any]) -> list[str]:
    out = []
    for raw in texts or []:
        text = str(raw or "").strip()
        if not text or text in _IM_NOISE_EXACT:
            continue
        if len(text) <= 12 and text.startswith("消息") and text.replace("消息", "").replace("+", "").strip().isdigit():
            continue
        if text == "消息":
            continue
        out.append(text)
    return out


async def _status(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx, f"{BASE}/personal")
    # Wait for the SPA shell to render something before judging (f0006).
    try:
        await ctx.wait_for_expression(
            "(document.body.innerText || '').trim().length > 0", timeout_ms=10000
        )
    except Exception:  # noqa: BLE001 - blank page simply yields no positive evidence
        pass
    url = str(await ctx.evaluate("location.href") or "")
    body = await ctx.page_snapshot_text()
    cookie = str(await ctx.evaluate("document.cookie") or "")
    # _m_h5_tk is issued to anonymous visitors too; never login evidence.
    has_login_cookie = any(marker in cookie for marker in ("unb=", "tracknick="))
    has_positive_dom = "退出登录" in body or "我的闲鱼" in body
    logged_in = (
        "passport." not in url
        and "请先登录" not in body
        and "登录后" not in body
        and (has_login_cookie or has_positive_dom)
        and body.strip() != ""
    )
    return {"logged_in": bool(logged_in), "url": url}


_MTOP_SEARCH_JS = """
(async () => {
  if (!window.lib || !window.lib.mtop || !window.lib.mtop.request) return {__no_sdk: true};
  return await window.lib.mtop.request(REQUEST_JSON);
})()
"""

_SEARCH_DOM_JS = """
(() => {
  const rows = [];
  for (const a of document.querySelectorAll('a[href*="item?id="]')) {
    rows.push({href: a.href, text: (a.innerText || a.textContent || '').trim().slice(0, 300)});
  }
  return rows;
})()
"""


def parse_search_dom_rows(rows: list[dict]) -> list[dict[str, Any]]:
    import re

    out = []
    for row in rows or []:
        href = str(row.get("href", ""))
        m = re.search(r"[?&]id=(\d+)", href)
        text = str(row.get("text", ""))
        price = re.search(r"[¥￥]\s*([\d.,]+)", text)
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        title = max(lines, key=len) if lines else ""
        out.append(
            {
                "item_id": m.group(1) if m else "",
                "title": title,
                "price": price.group(1) if price else "",
                "url": href,
            }
        )
    return out


async def _search(ctx: SiteContext, params: dict) -> dict:
    keyword = str(_param(params, "q", "keyword", required=True, action="search"))
    page = params.get("page", 1)
    await _open(ctx, f"{BASE}/search?q={quote(keyword)}")
    # MTOP-first path through the page SDK.
    mtop_data: dict[str, Any] = {
        "pageNumber": page,
        "keyword": keyword,
        "rowsPerPage": 30,
        "fromFilter": True,
        "searchReqFromPage": "pcSearch",
    }
    if params.get("min_price") is not None or params.get("max_price") is not None:
        mtop_data["propValueStr"] = {
            "searchFilter": f"priceRange:{params.get('min_price', '')},{params.get('max_price', '')};"
        }
    if params.get("province") or params.get("city"):
        mtop_data["extraFilterValue"] = json.dumps(
            {
                "divisionList": [
                    {"province": params.get("province", ""), "city": params.get("city", "")}
                ],
                "excludeMultiPlacesSellers": "0",
                "extraDivision": "",
            },
            ensure_ascii=False,
        )
    request = {
        "api": MTOP_SEARCH_API,
        "v": "1.0",
        "type": "POST",
        "ecode": 0,
        "sessionOption": "AutoLoginOnly",
        "data": mtop_data,
    }
    try:
        await ctx.wait_for_expression("document.readyState === 'complete'", timeout_ms=10000)
    except Exception:  # noqa: BLE001 - readiness wait is best-effort before SDK call
        pass
    try:
        sdk_result = await ctx.evaluate(
            _MTOP_SEARCH_JS.replace("REQUEST_JSON", json.dumps(request, ensure_ascii=False))
        )
    except Exception:  # noqa: BLE001 - navigation races fall back to DOM below
        sdk_result = None
    if isinstance(sdk_result, dict) and not sdk_result.get("__no_sdk"):
        check_mtop_ret(ctx, sdk_result)
        items = parse_mtop_search(sdk_result)
        if items:
            return {"keyword": keyword, "source": "mtop", "items": items}
    rows = await ctx.evaluate(_SEARCH_DOM_JS)
    return {"keyword": keyword, "source": "dom", "items": parse_search_dom_rows(rows or [])}


async def _detail(ctx: SiteContext, params: dict) -> dict:
    item_id = str(_param(params, "item_id", "itemId", "id", required=True, action="detail"))
    await _open(ctx, f"{BASE}/item?id={quote(item_id)}")
    request = {
        "api": MTOP_DETAIL_API,
        "v": "1.0",
        "type": "POST",
        "ecode": 0,
        "sessionOption": "AutoLoginOnly",
        "data": {"itemId": item_id},
    }
    try:
        await ctx.wait_for_expression("document.readyState === 'complete'", timeout_ms=10000)
    except Exception:  # noqa: BLE001 - readiness wait is best-effort before SDK call
        pass
    try:
        sdk_result = await ctx.evaluate(
            _MTOP_SEARCH_JS.replace("REQUEST_JSON", json.dumps(request, ensure_ascii=False))
        )
    except Exception:  # noqa: BLE001 - navigation races fall back to DOM below
        sdk_result = None
    if isinstance(sdk_result, dict) and not sdk_result.get("__no_sdk"):
        check_mtop_ret(ctx, sdk_result)
        parsed = parse_mtop_detail(sdk_result)
        if parsed.get("title") or parsed.get("item_id"):
            return {**parsed, "source": "mtop"}
    data = await ctx.evaluate(
        "(() => { const t = (s) => { const e = document.querySelector(s); return e ? (e.innerText||'').trim() : ''; };"
        " return {title: t('h1'), text: (document.body.innerText||'').slice(0,2000)}; })()"
    )
    return {
        "item_id": item_id,
        "title": (data or {}).get("title", "") if isinstance(data, dict) else "",
        "text": (data or {}).get("text", "")[:500] if isinstance(data, dict) else "",
        "source": "dom",
    }


_IM_LIST_JS = """
(() => {
  const rows = [];
  for (const a of document.querySelectorAll('a[href*="/im"]')) {
    rows.push({href: a.href, text: (a.innerText || '').trim().slice(0, 200)});
  }
  for (const el of document.querySelectorAll('#conv-list-scrollable [class*="conversation-item"]')) {
    rows.push({href: '', text: (el.innerText || '').trim().slice(0, 200)});
  }
  return rows;
})()
"""

_IM_READ_JS = """
(() => {
  const peer = (() => {
    const e = document.querySelector('[class*="message-topbar"] [class*="text1"]');
    return e ? (e.innerText || '').trim() : '';
  })();
  const texts = [];
  for (const el of document.querySelectorAll('#message-list-scrollable [class*="message-row"] [class*="message-text"], [class*="message-list"] [class*="message-row"] [class*="message-text"]')) {
    texts.push(el.innerText || '');
  }
  const card = document.querySelector('main a[href*="/item?id="]');
  const itemCard = card ? {url: card.href, text: (card.innerText || '').trim().slice(0, 200)} : null;
  return {peer: peer, messages: texts, item_card: itemCard};
})()
"""


async def _im_list(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx, f"{BASE}/im")
    rows = await ctx.evaluate(_IM_LIST_JS)
    conversations = []
    for row in rows or []:
        href = str(row.get("href", ""))
        import re

        item_m = re.search(r"itemId=(\d+)", href)
        peer_m = re.search(r"peerUserId=(\d+)", href)
        conversations.append(
            {
                "text": str(row.get("text", ""))[:120],
                "item_id": item_m.group(1) if item_m else "",
                "peer_user_id": peer_m.group(1) if peer_m else "",
                "url": href,
            }
        )
    return {"conversations": conversations}


async def _im_read(ctx: SiteContext, params: dict) -> dict:
    item_id = _param(params, "item_id", "itemId")
    peer_id = _param(params, "peer_user_id", "peerUserId")
    url = f"{BASE}/im"
    if item_id:
        url += f"?itemId={quote(str(item_id))}"
        if peer_id:
            url += f"&peerUserId={quote(str(peer_id))}"
    await _open(ctx, url)
    data = await ctx.evaluate(_IM_READ_JS)
    data = data if isinstance(data, dict) else {}
    return {
        "peer": data.get("peer", ""),
        "item_card": data.get("item_card"),
        "messages": filter_im_texts(data.get("messages") or []),
    }


async def _open_chat(ctx: SiteContext, params: dict) -> dict:
    item_id = str(_param(params, "item_id", "itemId", "id", required=True, action="open-chat"))
    await _open(ctx, f"{BASE}/item?id={quote(item_id)}")
    ref = await ctx.locate_ref(text="聊一聊")
    if not ref:
        raise SiteError(
            "target_not_found",
            "聊一聊 button not found on item page",
            details={"item_id": item_id},
        )
    await ctx.click_ref(ref)
    landed = str(await ctx.evaluate("location.href") or "")
    return {"item_id": item_id, "url": landed}


async def _im_messages(ctx: SiteContext) -> list[str]:
    data = await ctx.evaluate(_IM_READ_JS)
    data = data if isinstance(data, dict) else {}
    return filter_im_texts(data.get("messages") or [])


async def _im_peer_name(ctx: SiteContext) -> str:
    data = await ctx.evaluate(_IM_READ_JS)
    data = data if isinstance(data, dict) else {}
    return str(data.get("peer", "") or "")


async def _im_send(ctx: SiteContext, params: dict) -> dict:
    text = str(_param(params, "text", "content", required=True, action="im-send"))
    peer = _param(params, "peer", "name")
    item_id = _param(params, "item_id", "itemId")
    if not peer and not item_id:
        # Explicit anchoring required (f0007): never send into whatever
        # conversation happens to be open by default.
        raise SiteError(
            "invalid_params",
            "im-send requires peer or item_id to anchor the conversation",
        )
    url = f"{BASE}/im"
    if item_id:
        url += f"?itemId={quote(str(item_id))}"
    await _open(ctx, url)
    if peer:
        ref = await ctx.locate_exact_name(str(peer))
        if not ref:
            raise SiteError(
                "target_not_found",
                f"conversation peer {peer!r} not found; refusing to send",
                details={"peer": str(peer)},
            )
        await ctx.click_ref(ref)
    before = await _im_messages(ctx)
    ref = await ctx.locate_unique_textbox(exclude_text="搜索")
    await ctx.click_ref(ref)
    await ctx.input_ref(ref, text)
    nodes = await ctx.snapshot_nodes()
    send_buttons = [
        n
        for n in nodes
        if str(n.get("name", "")) == "发送"
        and (n.get("role") == "button" or str(n.get("tag", "")).lower() in ("button", "a"))
    ]
    if len(send_buttons) != 1:
        raise SiteError(
            "target_not_found",
            f"im send button must be unique, found {len(send_buttons)}",
            details={"count": len(send_buttons)},
        )
    await ctx.click_ref(str(send_buttons[0].get("ref", "")))
    # Post-send verification (bounded poll): count grows and tail matches.
    deadline = time.monotonic() + 15.0
    polls = 0
    while True:
        messages = await _im_messages(ctx)
        if len(messages) > len(before) and messages and messages[-1] == text:
            return {
                "sent": True,
                "verified": True,
                "count": len(messages),
                "peer": str(peer) if peer else await _im_peer_name(ctx),
            }
        polls += 1
        if polls >= 200 or time.monotonic() >= deadline:
            raise SiteError(
                "verification_failed",
                "im-send could not verify message tail within timeout",
                details={"count": len(messages), "last": messages[-1] if messages else ""},
            )
        await asyncio.sleep(ctx.poll_interval)


async def _publish(ctx: SiteContext, params: dict) -> dict:
    if ctx.publish and not ctx.confirm:
        raise SiteError(
            "confirmation_required",
            "publishing requires --publish --confirm",
            details={"action": "publish", "missing": "confirm"},
        )
    title = str(_param(params, "title", required=True, action="publish"))
    description = str(params.get("description", params.get("desc", "")))
    images = params.get("images") or []
    if isinstance(images, str):
        images = [images]
    if len(images) > 9:
        raise SiteError(
            "invalid_params",
            f"xianyu publish supports at most 9 images, got {len(images)}",
            details={"count": len(images)},
        )
    sandbox_images = [await ctx.push_exchange_file(str(p)) for p in images]
    await _open(ctx, f"{BASE}/publish")
    if sandbox_images:
        file_ref = await ctx.locate_ref(tag="input", attr_contains=("type", "file"))
        if not file_ref:
            raise SiteError("target_not_found", "publish file input not found")
        await ctx.set_input_files(file_ref, sandbox_images)
    for criteria, value in (
        ({"attr_contains": ("placeholder", "标题")}, title),
        ({"tag": "textarea"}, description),
        ({"attr_contains": ("placeholder", "价格")}, str(params.get("price", ""))),
    ):
        if not value:
            continue
        ref = await ctx.locate_ref(**criteria)
        if not ref:
            raise SiteError("target_not_found", f"publish field not found: {criteria}")
        await ctx.click_ref(ref)
        await ctx.input_ref(ref, value)
    if ctx.publish:
        ref = await ctx.locate_ref(text="发布", role="button")
        if not ref:
            ref = await ctx.locate_ref(text="发布")
        if not ref:
            raise SiteError("target_not_found", "publish button not found")
        await ctx.click_ref(ref)
        try:
            await ctx.wait_for_expression(
                "location.href.includes('item?id=')", timeout_ms=20000
            )
        except SiteError:
            raise SiteError(
                "verification_failed",
                "publish clicked but item page was not reached",
            ) from None
        landed = str(await ctx.evaluate("location.href") or "")
        return {"state": "published", "url": landed, "images": sandbox_images}
    return {"state": "awaiting_confirmation", "title": title, "images": sandbox_images}


def _p(**kw: Any) -> dict:
    required = kw.pop("required", [])
    return {"type": "object", "properties": {n: {"type": t} for n, t in kw.items()}, "required": required}


XIANYU_ADAPTER = SiteAdapter(
    name="xianyu",
    network_policy="domestic_direct",
    description="闲鱼 MTOP 搜索/详情与 IM/发布",
    base_url=BASE,
    actions=(
        ActionDef("status", level="read", description="登录态验活", handler=_status),
        ActionDef("search", level="read", description="MTOP 搜索（SDK 缺失回退 DOM）", params_schema=_p(q="string", keyword="string", page="integer", min_price="number", max_price="number", province="string", city="string"), handler=_search),
        ActionDef("detail", level="read", description="商品详情（MTOP/DOM）", params_schema=_p(item_id="string", required=["item_id"]), handler=_detail),
        ActionDef("im-list", level="read", description="IM 会话列表", handler=_im_list),
        ActionDef("im-read", level="read", description="读取会话消息（清洗控件文本）", params_schema=_p(item_id="string", peer_user_id="string"), handler=_im_read),
        ActionDef("open-chat", level="read", description="详情页点击「聊一聊」打开会话", params_schema=_p(item_id="string", required=["item_id"]), handler=_open_chat),
        ActionDef("im-send", level="write", description="IM 发消息并复检尾行（需 --confirm）", params_schema=_p(text="string", peer="string", item_id="string", required=["text"]), handler=_im_send),
        ActionDef("publish", level="draft", description="发布闲置（默认待确认，--publish --confirm 才提交）", params_schema=_p(title="string", description="string", price="string", images="array", required=["title"]), handler=_publish),
    ),
)
