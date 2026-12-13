"""V2EX site adapter (t0383).

Cloudflare Turnstile walls abort immediately (never refresh-loop).
Writes carry the page's one-time ``once`` token through real CDP
form interaction and stop at draft unless explicitly published.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any
from urllib.parse import quote

from .errors import SiteError
from .registry import ActionDef, SiteAdapter
from .runtime import SiteContext

BASE = "https://www.v2ex.com"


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


async def _open(ctx: SiteContext, url: str = BASE) -> None:
    await ctx.open_page(url)
    await ctx.wait_for_host("v2ex.com")
    await ctx.wait_cloudflare_clear(timeout_ms=30000)
    try:
        await ctx.wait_for_expression(
            "document.readyState === 'complete' && location.hostname.includes('v2ex.com')",
            timeout_ms=15000,
        )
    except Exception:  # noqa: BLE001 - settled-wait is best-effort; fetch still verifies
        pass
    await ctx.assert_no_risk()


async def _fetch(ctx: SiteContext, path: str) -> Any:
    payload = await ctx.same_origin_fetch(f"{BASE}{path}")
    if payload.get("status") == 429:
        raise ctx.risk_error("rate_limited", f"v2ex {path} returned HTTP 429")
    if isinstance(payload.get("status"), int) and payload["status"] >= 400:
        raise ctx.risk_error(
            f"http_{payload['status']}_risk",
            f"v2ex {path} returned HTTP {payload['status']}",
        )
    if payload.get("non_json"):
        raise ctx.risk_error(
            "rate_limited", f"v2ex {path} returned a non-JSON risk response"
        )
    if payload.get("empty"):
        raise SiteError("empty_response", f"v2ex empty response at {path}", details={"path": path})
    return payload.get("data")


def _topic_summary(topic: dict) -> dict[str, Any]:
    return {
        "id": topic.get("id"),
        "title": topic.get("title", ""),
        "node_name": topic.get("node_name", ""),
        "replies": topic.get("replies"),
        "last_touched": topic.get("last_touched", ""),
        "url": f"{BASE}/t/{topic.get('id')}" if topic.get("id") else "",
    }


async def _status(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx)
    user = await ctx.evaluate(
        "(() => { const a = document.querySelector('#Top a[href^=\"/member/\"]');"
        " return a ? (a.innerText || a.getAttribute('href') || '').trim() : ''; })()"
    )
    text = str(user or "")
    username = text.lstrip("/") if "/" in text else text
    return {"logged_in": bool(username), "username": username}


async def _hot(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx)
    data = await _fetch(ctx, "/api/topics/hot.json")
    return {"items": [_topic_summary(t) for t in data or [] if isinstance(t, dict)]}


async def _latest(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx)
    data = await _fetch(ctx, "/api/topics/latest.json")
    return {"items": [_topic_summary(t) for t in data or [] if isinstance(t, dict)]}


async def _nodes(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx)
    data = await _fetch(ctx, "/api/nodes/all.json")
    return {
        "nodes": [
            {"name": n.get("name", ""), "title": n.get("title", ""), "topics": n.get("topics")}
            for n in data or []
            if isinstance(n, dict)
        ]
    }


async def _topics(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx)
    if params.get("id"):
        data = await _fetch(ctx, f"/api/topics/show.json?id={params['id']}")
        items = data if isinstance(data, list) else [data] if isinstance(data, dict) else []
        return {"items": [_topic_summary(t) for t in items if isinstance(t, dict)]}
    if params.get("node_name") or params.get("node"):
        node = quote(str(params.get("node_name") or params.get("node")))
        data = await _fetch(ctx, f"/api/topics/show.json?node_name={node}")
    elif params.get("username"):
        data = await _fetch(ctx, f"/api/topics/show.json?username={quote(str(params['username']))}")
    else:
        raise SiteError(
            "invalid_params",
            "topics requires one of node_name, id, username",
        )
    return {"items": [_topic_summary(t) for t in data or [] if isinstance(t, dict)]}


async def _replies(ctx: SiteContext, params: dict) -> dict:
    topic_id = _param(params, "topic_id", "id", required=True, action="replies")
    await _open(ctx, f"{BASE}/t/{topic_id}")
    data = await _fetch(ctx, f"/api/replies/show.json?topic_id={topic_id}")
    return {
        "topic_id": topic_id,
        "replies": [
            {
                "id": r.get("id"),
                "content": str(r.get("content", ""))[:500],
                "member": ((r.get("member") or {}).get("username", "")) if isinstance(r.get("member"), dict) else "",
                "created": r.get("created", ""),
            }
            for r in data or []
            if isinstance(r, dict)
        ],
    }


async def _member(ctx: SiteContext, params: dict) -> dict:
    username = str(_param(params, "username", required=True, action="member"))
    await _open(ctx)
    data = await _fetch(ctx, f"/api/members/show.json?username={quote(username)}")
    data = data if isinstance(data, dict) else {}
    return {"username": data.get("username", username), "id": data.get("id"), "website": data.get("website", "")}


_ME_JS = """
(() => {
  const pick = (sel) => {
    const el = document.querySelector(sel);
    return el ? (el.innerText || '').trim() : '';
  };
  const notif = pick('a[href="/notifications"]');
  const notifMatch = notif.match(/(\\d+)\\s*未读提醒/);
  return {
    balance: pick('a.balance_area'),
    unread: notifMatch ? Number(notifMatch[1]) : 0,
    checkin_present: !!document.querySelector('a[href^="/mission/daily"]'),
  };
})()
"""


async def _me(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx)
    data = await ctx.evaluate(_ME_JS)
    data = data if isinstance(data, dict) else {}
    return {
        "balance": str(data.get("balance", "")),
        "unread": int(data.get("unread") or 0),
        "checkin_present": bool(data.get("checkin_present")),
    }


_NOTIFICATIONS_JS = """
(() => {
  const rows = [];
  for (const el of document.querySelectorAll('#Main .box .cell[id^="n_"]')) {
    const timeEl = el.querySelector('.snow');
    const payloadEl = el.querySelector('.payload');
    rows.push({
      time: timeEl ? (timeEl.innerText || '').trim() : '',
      text: payloadEl ? (payloadEl.innerText || '').trim().slice(0, 300) : '',
    });
  }
  return rows;
})()
"""


async def _notifications(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx, f"{BASE}/notifications")
    rows = await ctx.evaluate(_NOTIFICATIONS_JS)
    return {"items": [r for r in rows or [] if isinstance(r, dict)]}


async def _login(ctx: SiteContext, params: dict) -> dict:
    alias = str(
        _param(params, "credential_alias", "alias", required=True, action="login")
    )
    credential = ctx.credential(alias)
    await _open(ctx, f"{BASE}/signin")
    captcha_present = bool(
        await ctx.evaluate(
            "!!document.querySelector('img[src*=\"/_captcha\"], [class*=\"captcha\"], [id*=\"captcha\"]')"
        )
    )
    if captcha_present:
        raise ctx.risk_error(
            "captcha", "v2ex login shows a graphical captcha; human completion required"
        )
    user_ref = (
        await ctx.locate_ref(attr_contains=("placeholder", "用户名"))
        or await ctx.locate_ref(role="textbox", exclude_text="搜索")
    )
    pass_ref = await ctx.locate_ref(tag="input", attr_contains=("type", "password"))
    if not user_ref or not pass_ref:
        raise SiteError("target_not_found", "v2ex login fields not found")
    await ctx.click_ref(user_ref)
    await ctx.input_ref(user_ref, credential.username)
    await ctx.click_ref(pass_ref)
    await ctx.input_ref(pass_ref, credential.password)
    ref = await ctx.locate_ref(text="登录", role="button") or await ctx.locate_ref(text="登录")
    if not ref:
        raise SiteError("target_not_found", "v2ex login button not found")
    await ctx.click_ref(ref)
    try:
        await ctx.wait_for_expression(
            "!!document.querySelector('#Top a[href^=\"/member/\"]')", timeout_ms=15000
        )
    except Exception:  # noqa: BLE001 - verified via _status below
        pass
    result = await _status(ctx, {})
    if not result.get("logged_in"):
        raise SiteError("verification_failed", "v2ex login did not establish a session")
    return result


async def _once_token(ctx: SiteContext, action: str) -> str:
    token = await ctx.evaluate(
        "(() => { const e = document.querySelector('input[name=\"once\"]');"
        " return e ? (e.value || '') : ''; })()"
    )
    if not token:
        raise SiteError(
            "target_not_found",
            f"one-time once token not found on {action} form; refusing to submit",
        )
    return str(token)


async def _daily_checkin(ctx: SiteContext, params: dict) -> dict:
    if not ctx.confirm:
        raise SiteError(
            "confirmation_required",
            "daily-checkin requires --confirm",
            details={"action": "daily-checkin", "missing": "confirm"},
        )
    await _open(ctx, f"{BASE}/mission/daily")
    state = await ctx.evaluate(
        "(() => { const btns = Array.from(document.querySelectorAll('input.super.normal.button, a[href^=\"/mission/daily/redeem\"]'));"
        " const btn = btns.find(b => ((b.value||'') + (b.innerText||'') + (b.getAttribute('onclick')||'')).includes('领取'));\n"
        " const signed = /(已签到|签到成功|今日已签到)/.test(document.body.innerText || '');\n"
        " const loggedIn = !!document.querySelector('#Top a[href^=\"/member/\"]');\n"
        " if (!btn) return {present: false, signed: signed, logged_in: loggedIn};\n"
        " const onclick = btn.getAttribute('onclick') || '';\n"
        " const m = onclick.match(/once=(\\d+)/);\n"
        " return {present: true, once: m ? m[1] : '', href: btn.getAttribute('href') || '', signed: signed, logged_in: loggedIn}; })()"
    )
    state = state if isinstance(state, dict) else {}
    if not state.get("present"):
        # Positive evidence only (f0018): a missing button on a login
        # wall or drifted page must not masquerade as already-signed.
        if state.get("signed") and state.get("logged_in"):
            return {"checked_in": True, "already": True}
        raise SiteError(
            "verification_failed",
            "daily checkin button absent and no signed-in evidence found",
        )
    once = str(state.get("once") or "")
    if not once:
        raise SiteError("target_not_found", "daily checkin once token not found")
    await _open(ctx, f"{BASE}/mission/daily/redeem?once={quote(once)}")
    deadline = time.monotonic() + 10.0
    polls = 0
    while True:
        after = await ctx.evaluate(
            "!!document.querySelector('input.super.normal.button[value*=\"领取\"], a[href^=\"/mission/daily/redeem\"]')"
        )
        if not after:
            return {"checked_in": True}
        polls += 1
        if polls >= 200 or time.monotonic() >= deadline:
            raise SiteError(
                "verification_failed", "daily checkin button still present after redeem"
            )
        await asyncio.sleep(ctx.poll_interval)


async def _input_field(ctx: SiteContext, text: str, **criteria: Any) -> str:
    ref = await ctx.locate_ref(**criteria)
    if not ref:
        raise SiteError("target_not_found", f"field not found: {criteria}")
    await ctx.click_ref(ref)
    await ctx.input_ref(ref, text)
    return ref


async def _create_topic(ctx: SiteContext, params: dict) -> dict:
    if ctx.publish and not ctx.confirm:
        raise SiteError(
            "confirmation_required",
            "publishing requires --publish --confirm",
            details={"action": "create-topic", "missing": "confirm"},
        )
    title = str(_param(params, "title", required=True, action="create-topic"))
    content = str(_param(params, "content", "raw", required=True, action="create-topic"))
    node = params.get("node_name") or params.get("node")
    url = f"{BASE}/new/{quote(str(node))}" if node else f"{BASE}/write"
    await _open(ctx, url)
    await _once_token(ctx, "create-topic")
    pre_body = await ctx.full_body_text()
    await _input_field(ctx, title, attr_contains=("placeholder", "标题"))
    await _input_field(ctx, content, tag="textarea")
    if node:
        node_ref = await ctx.locate_ref(attr_contains=("placeholder", "节点"))
        if node_ref:
            await ctx.click_ref(node_ref)
            await ctx.input_ref(node_ref, str(node))
    if not ctx.publish:
        return {"state": "awaiting_confirmation", "title": title}
    ref = await ctx.locate_ref(text="创建主题", role="button") or await ctx.locate_ref(text="创建主题") or await ctx.locate_ref(text="发布", role="button")
    if not ref:
        raise SiteError("target_not_found", "create-topic submit button not found")
    await ctx.click_ref(ref)
    try:
        await ctx.wait_for_expression(
            f"document.body.innerText.includes({json.dumps(title, ensure_ascii=False)})",
            timeout_ms=15000,
        )
    except Exception:  # noqa: BLE001 - verified below via body polling
        pass
    # Occurrence-growth verification against the pre-submit baseline
    # (f0010): a title already present on the write page (sidebar
    # topics) must not masquerade as a successful creation.
    deadline = time.monotonic() + 15.0
    polls = 0
    while True:
        body = await ctx.full_body_text()
        if body.count(title) > pre_body.count(title):
            return {"state": "published", "title": title}
        polls += 1
        if polls >= 200 or time.monotonic() >= deadline:
            raise SiteError(
                "verification_failed",
                "created topic title did not appear beyond its pre-submit baseline",
            )
        await asyncio.sleep(ctx.poll_interval)


async def _reply(ctx: SiteContext, params: dict) -> dict:
    if ctx.publish and not ctx.confirm:
        raise SiteError(
            "confirmation_required",
            "publishing requires --publish --confirm",
            details={"action": "reply", "missing": "confirm"},
        )
    topic_id = _param(params, "topic_id", "id", required=True, action="reply")
    content = str(_param(params, "content", "raw", required=True, action="reply"))
    await _open(ctx, f"{BASE}/t/{topic_id}")
    await _once_token(ctx, "reply")
    pre_body = await ctx.full_body_text()
    ref = await _input_field(ctx, content, tag="textarea")
    editor_node = next((n for n in ctx._cached_nodes if str(n.get("ref")) == ref), None)
    if not ctx.publish:
        return {"state": "awaiting_confirmation", "topic_id": topic_id}
    send_ref = await ctx.locate_ref(text="发布回复", role="button") or await ctx.locate_ref(text="回复", role="button")
    if not send_ref:
        raise SiteError("target_not_found", "reply submit button not found")
    await ctx.click_ref(send_ref)
    if not await ctx.verify_text_submitted(content, pre_body, editor_node):
        raise SiteError("verification_failed", "reply submission could not be verified")
    return {"state": "submitted", "topic_id": topic_id}


def _p(**kw: Any) -> dict:
    required = kw.pop("required", [])
    return {"type": "object", "properties": {n: {"type": t} for n, t in kw.items()}, "required": required}


V2EX_ADAPTER = SiteAdapter(
    name="v2ex",
    network_policy="overseas_proxy",
    description="V2EX 主题/回复/签到与 once 机制写操作",
    base_url=BASE,
    actions=(
        ActionDef("status", level="read", description="登录态验活", handler=_status),
        ActionDef("hot", level="read", description="热门主题", handler=_hot),
        ActionDef("latest", level="read", description="最新主题", handler=_latest),
        ActionDef("nodes", level="read", description="全部节点", handler=_nodes),
        ActionDef("topics", level="read", description="按节点/主题/用户查主题", params_schema=_p(node_name="string", node="string", id="integer", username="string"), handler=_topics),
        ActionDef("replies", level="read", description="主题回复", params_schema=_p(topic_id="integer", required=["topic_id"]), handler=_replies),
        ActionDef("member", level="read", description="用户信息", params_schema=_p(username="string", required=["username"]), handler=_member),
        ActionDef("me", level="read", description="铜币余额/未读提醒/签到状态", handler=_me),
        ActionDef("notifications", level="read", description="提醒列表", handler=_notifications),
        ActionDef("login", level="auth", description="凭据登录（遇图形验证码熔断，别名必填）", params_schema=_p(credential_alias="string", alias="string", required=["credential_alias"]), handler=_login),
        ActionDef("daily-checkin", level="write", description="每日签到（需 --confirm）", handler=_daily_checkin),
        ActionDef("create-topic", level="draft", description="发新主题（默认待确认，once 校验）", params_schema=_p(title="string", content="string", raw="string", node_name="string", node="string", required=["title", "content"]), handler=_create_topic),
        ActionDef("reply", level="draft", description="回复主题（默认待确认，once 校验）", params_schema=_p(topic_id="integer", content="string", raw="string", required=["topic_id", "content"]), handler=_reply),
    ),
)
