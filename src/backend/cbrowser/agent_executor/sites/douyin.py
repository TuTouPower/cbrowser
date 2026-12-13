"""Douyin site adapter (t0381).

Consumer actions run on ``www.douyin.com`` and creator actions on
``creator.douyin.com``, always through a logged-in page's same-origin
fetch (the page SDK injects a_bogus/msToken) or real CDP snapshot/ref
interaction.  Signing is never forged outside the page; empty bodies
and risk signals abort through the shared risk breaker.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any

from .errors import SiteError
from .registry import ActionDef, SiteAdapter
from .runtime import SiteContext

WWW = "https://www.douyin.com"
CREATOR = "https://creator.douyin.com"
SEC_UID_RE = re.compile(r"^MS4wLjABAAAA[A-Za-z0-9_-]{8,}$")
_AWEME_ID_RE = re.compile(r"/video/(\d{10,25})")
_MODAL_ID_RE = re.compile(r"[?&]modal_id=(\d{10,25})")


def parse_sec_uid(value: Any) -> str:
    text = str(value or "")
    if not SEC_UID_RE.match(text):
        raise SiteError(
            "invalid_params",
            "sec_uid must match ^MS4wLjABAAAA[A-Za-z0-9_-]{8,}$",
            details={"sec_uid": text[:32]},
        )
    return text


def parse_aweme_id_from_url(url: str) -> str | None:
    match = _AWEME_ID_RE.search(url) or _MODAL_ID_RE.search(url)
    return match.group(1) if match else None


def filter_scheduled_works(items: list[dict], now_ts: float) -> list[dict]:
    """Keep only locally-scheduled (future public_time) works."""
    out = []
    for item in items or []:
        public_time = item.get("public_time")
        try:
            ts = float(public_time)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
        if ts > now_ts:
            out.append(item)
    return out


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


async def _fetch(ctx: SiteContext, url: str) -> dict[str, Any]:
    payload = await ctx.same_origin_fetch(url)
    if payload.get("empty"):
        raise SiteError(
            "empty_response",
            f"empty body from {url} (signature missing or endpoint offline)",
            details={"url": url, "status": payload.get("status")},
        )
    if payload.get("non_json"):
        raise SiteError(
            "non_json_response",
            f"non-JSON response from {url}",
            details={"url": url, "status": payload.get("status")},
        )
    data = payload.get("data")
    return data if isinstance(data, dict) else {"data": data}


def _raise_if_risk(ctx: SiteContext, data: dict[str, Any]) -> None:
    status_code = data.get("status_code")
    blob = " ".join(
        str(data.get(key, ""))
        for key in ("status_msg", "search_nil_type", "msg", "message")
    ).lower()
    if "verify_check" in blob:
        raise ctx.risk_error("verify_check", "douyin verify_check risk signal")
    if status_code not in (None, 0) and re.search(
        r"login|cookie|auth|captcha|verify|安全校验|滑块|验证码", blob
    ):
        raise ctx.risk_error("douyin_risk", f"douyin risk signal: {blob[:120]}")


async def _open(ctx: SiteContext, url: str, *, home: str | None = None) -> str:
    if home and home != url:
        landed = await ctx.warmup_then_navigate(home, url)
    else:
        await ctx.open_page(url)
        landed = await ctx.wait_for_host(_host(url))
        await ctx.wait_cloudflare_clear()
        await ctx.assert_no_risk()
    return landed


def _host(url: str) -> str | None:
    from urllib.parse import urlsplit

    return urlsplit(url).hostname


async def _click_button_text(ctx: SiteContext, *texts: str) -> dict:
    # Prefer an exact-name button node over substring hits (f0004).
    for text in texts:
        for criteria in (
            {"text": text, "role": "button"},
            {"text": text, "tag": "button"},
            {"text": text},
        ):
            ref = await ctx.locate_ref(**criteria)
            if ref:
                return await ctx.click_ref(ref)
    raise SiteError(
        "target_not_found",
        f"no button matches any of {texts}",
        details={"texts": list(texts)},
    )


def _summary_aweme(item: dict) -> dict[str, Any]:
    stats = item.get("statistics") or {}
    video = ((item.get("video") or {}).get("play_addr") or {}).get("url_list") or []
    images = [
        ((img.get("url_list") or [{}])[0].get("url"))
        for img in item.get("images") or []
        if isinstance(img, dict)
    ]
    return {
        "aweme_id": str(item.get("aweme_id") or item.get("id") or ""),
        "desc": item.get("desc", ""),
        "author": {
            "name": (item.get("author") or {}).get("nickname", ""),
            "sec_uid": (item.get("author") or {}).get("sec_uid", ""),
        },
        "statistics": {
            "play": stats.get("play_count"),
            "digg": stats.get("digg_count"),
            "comment": stats.get("comment_count"),
            "collect": stats.get("collect_count"),
            "share": stats.get("share_count"),
        },
        "video_url": video[0] if video else None,
        "images": [u for u in images if u],
    }


async def _status(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx, WWW)
    cookie = str(await ctx.evaluate("document.cookie") or "")
    # s_v_web_id is issued to anonymous visitors too (f0005); require the
    # login markers instead.
    www_logged_in = "passport_csrf_token" in cookie and "login_time" in cookie
    await _open(ctx, CREATOR, home=WWW)
    data = await _fetch(ctx, f"{CREATOR}/web/api/media/user/info/?aid=1128")
    _raise_if_risk(ctx, data)
    user = data.get("user_info") or data.get("user") or {}
    return {
        "www_logged_in": www_logged_in,
        "creator_logged_in": bool(user),
        "creator_user": {
            "nickname": user.get("nickname", ""),
            "unique_id": user.get("unique_id", ""),
        },
    }


_SEARCH_ROWS_JS = """
(() => {
  const rows = [];
  for (const li of document.querySelectorAll('[data-e2e="scroll-list"] li')) {
    const a = li.querySelector('a[href*="/video/"]');
    if (!a) continue;
    rows.push({href: a.href, text: li.innerText || ''});
  }
  return rows;
})()
"""

_SEARCH_ROWS_JS_EXISTS = (
    "document.querySelectorAll('[data-e2e=\"scroll-list\"] li a[href*=\"/video/\"]').length > 0"
)
_USER_SEARCH_JS_EXISTS = (
    "document.querySelectorAll('a[href*=\"/user/MS4wLjABAAAA\"]').length > 0"
)

_USER_SEARCH_JS = """
(() => {
  const rows = [];
  for (const a of document.querySelectorAll('a[href*="/user/MS4wLjABAAAA"]')) {
    rows.push({href: a.href, text: (a.innerText || '').trim()});
  }
  return rows;
})()
"""


def parse_search_rows(rows: list[dict]) -> list[dict[str, Any]]:
    out = []
    for row in rows or []:
        href = str(row.get("href", ""))
        aweme_id = parse_aweme_id_from_url(href)
        if not aweme_id:
            continue
        lines = [ln.strip() for ln in str(row.get("text", "")).splitlines() if ln.strip()]
        duration = next((ln for ln in lines if re.fullmatch(r"\d{1,2}:\d{2}(:\d{2})?", ln)), "")
        author = next((ln[1:] for ln in lines if ln.startswith("@")), "")
        body = [ln for ln in lines if ln != duration and not ln.startswith("@") and not re.fullmatch(r"\d+(\.\d+)?[万亿]?", ln)]
        out.append(
            {
                "aweme_id": aweme_id,
                "title": max(body, key=len) if body else "",
                "author": author,
                "duration_text": duration,
                "url": href,
            }
        )
    return out


async def _search(ctx: SiteContext, params: dict) -> dict:
    keyword = str(_param(params, "q", "keyword", required=True, action="search"))
    kind = str(params.get("type", "video"))
    from urllib.parse import quote

    url = f"{WWW}/search/{quote(keyword)}?type={kind}"
    await _open(ctx, url, home=WWW)
    # SSR list renders asynchronously after navigation; give it a bounded
    # wait, then extract whatever exists (genuine no-results stay empty).
    try:
        await ctx.wait_for_expression(
            _SEARCH_ROWS_JS_EXISTS if kind != "user" else _USER_SEARCH_JS_EXISTS,
            timeout_ms=15000,
        )
    except SiteError:
        # Virtualised lists often render only after a scroll nudge.
        try:
            await ctx.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            await ctx.wait_for_expression(
                _SEARCH_ROWS_JS_EXISTS if kind != "user" else _USER_SEARCH_JS_EXISTS,
                timeout_ms=10000,
            )
        except SiteError:
            pass
    if kind == "user":
        rows = await ctx.evaluate(_USER_SEARCH_JS)
        items = []
        for row in rows or []:
            href = str(row.get("href", ""))
            sec_uid = re.search(r"/user/(MS4wLjABAAAA[A-Za-z0-9_-]+)", href)
            items.append(
                {
                    "sec_uid": sec_uid.group(1) if sec_uid else "",
                    "name": str(row.get("text", "")).splitlines()[0] if row.get("text") else "",
                    "url": href,
                }
            )
        return {"keyword": keyword, "type": kind, "items": items}
    rows = await ctx.evaluate(_SEARCH_ROWS_JS)
    return {"keyword": keyword, "type": kind, "items": parse_search_rows(rows or [])}


async def _resolve_aweme_id(ctx: SiteContext, params: dict) -> str:
    direct = _param(params, "aweme_id", "id")
    if direct:
        return str(direct)
    url = str(_param(params, "url", required=True, action="detail"))
    parsed = parse_aweme_id_from_url(url)
    if parsed:
        return parsed
    await _open(ctx, url)
    landed = str(await ctx.evaluate("location.href") or "")
    resolved = parse_aweme_id_from_url(landed)
    if not resolved:
        raise SiteError(
            "invalid_params",
            f"cannot resolve aweme_id from url {url!r}",
            details={"url": url, "landed": landed},
        )
    return resolved


async def _detail(ctx: SiteContext, params: dict) -> dict:
    aweme_id = await _resolve_aweme_id(ctx, params)
    await _open(ctx, f"{WWW}/video/{aweme_id}")
    data = await _fetch(
        ctx, f"{WWW}/aweme/v1/web/aweme/detail/?aweme_id={aweme_id}&aid=6383"
    )
    _raise_if_risk(ctx, data)
    detail = data.get("aweme_detail") or {}
    return _summary_aweme(detail)


async def _user_posts(ctx: SiteContext, params: dict) -> dict:
    sec_uid = parse_sec_uid(_param(params, "sec_uid", required=True, action="user-posts"))
    await _open(ctx, f"{WWW}/user/{sec_uid}")
    data = await _fetch(
        ctx,
        f"{WWW}/aweme/v1/web/aweme/post/?sec_user_id={sec_uid}&max_cursor=0&count=20&aid=6383",
    )
    _raise_if_risk(ctx, data)
    return {"sec_uid": sec_uid, "items": [_summary_aweme(i) for i in data.get("aweme_list") or []]}


async def _comments(ctx: SiteContext, params: dict) -> dict:
    aweme_id = str(_param(params, "aweme_id", "id", required=True, action="comments"))
    await _open(ctx, f"{WWW}/video/{aweme_id}")
    cursor = params.get("cursor", 0)
    data = await _fetch(
        ctx,
        f"{WWW}/aweme/v1/web/comment/list/?aweme_id={aweme_id}&count=20&cursor={cursor}&aid=6383",
    )
    _raise_if_risk(ctx, data)
    return {
        "aweme_id": aweme_id,
        "comments": [
            {
                "cid": str(c.get("cid", "")),
                "text": c.get("text", ""),
                "digg_count": c.get("digg_count"),
                "user": (c.get("user") or {}).get("nickname", ""),
            }
            for c in data.get("comments") or []
        ],
    }


async def _creator_works(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx, CREATOR, home=WWW)
    status = str(params.get("status", "0"))
    scheduled_only = bool(params.get("scheduled")) or status == "16"
    fetch_status = "0" if scheduled_only else status
    max_cursor = params.get("max_cursor", 0)
    data = await _fetch(
        ctx,
        f"{CREATOR}/janus/douyin/creator/pc/work_list?page_size=20&status={fetch_status}&max_cursor={max_cursor}",
    )
    _raise_if_risk(ctx, data)
    items = data.get("items") or data.get("work_list") or data.get("list") or []
    # Always surface the scheduled subset alongside the raw listing (f0008).
    scheduled_items = filter_scheduled_works(items, time.time()) if fetch_status == "0" else []
    if scheduled_only:
        items = scheduled_items
    return {
        "status": fetch_status,
        "scheduled_only": scheduled_only,
        "scheduled_items": scheduled_items,
        "items": [
            {
                "id": str(i.get("id") or i.get("item_id") or ""),
                "title": i.get("title") or i.get("desc", ""),
                "status": i.get("status"),
                "public_time": i.get("public_time"),
            }
            for i in items
        ],
        "max_cursor": data.get("max_cursor"),
    }


async def _creator_metrics(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx, CREATOR, home=WWW)
    data = await _fetch(
        ctx,
        f"{CREATOR}/web/api/creator/item/list?count=50&order_by=1&fields=metrics,review,visibility&need_cooperation=true&need_long_article=true&max_cursor=0",
    )
    _raise_if_risk(ctx, data)
    items = data.get("items") or data.get("item_list") or []
    return {
        "items": [
            {
                "id": str(i.get("id") or ""),
                "metrics": i.get("metrics") or {},
                "review": i.get("review"),
                "visibility": i.get("visibility"),
            }
            for i in items
        ]
    }


async def _creator_get(ctx: SiteContext, path: str) -> dict:
    await _open(ctx, CREATOR, home=WWW)
    data = await _fetch(ctx, f"{CREATOR}{path}")
    _raise_if_risk(ctx, data)
    return data


async def _drafts(ctx: SiteContext, params: dict) -> dict:
    data = await _creator_get(ctx, "/web/api/media/aweme/draft/?aid=1128")
    items = data.get("drafts") or data.get("items") or data.get("list") or []
    return {"items": items}


async def _topics(ctx: SiteContext, params: dict) -> dict:
    keyword = str(params.get("keyword", params.get("q", "")))
    from urllib.parse import quote

    data = await _creator_get(
        ctx,
        f"/aweme/v1/search/challengesug/?keyword={quote(keyword)}&source=challenge_create&aid=2906",
    )
    return {"suggestions": data.get("suggestions") or data.get("challenge_list") or []}


async def _hotspots(ctx: SiteContext, params: dict) -> dict:
    keyword = str(params.get("keyword", params.get("q", "")))
    from urllib.parse import quote

    data = await _creator_get(ctx, f"/aweme/v1/hotspot/recommend/?keyword={quote(keyword)}&aid=1128")
    return {"items": data.get("hotspot_list") or data.get("items") or []}


async def _mixes(ctx: SiteContext, params: dict) -> dict:
    data = await _creator_get(ctx, "/web/api/mix/list/?status=0,1,2,3,6")
    return {"items": data.get("mix_list") or data.get("items") or []}


async def _pois(ctx: SiteContext, params: dict) -> dict:
    keyword = str(_param(params, "keyword", "q", required=True, action="pois"))
    from urllib.parse import quote

    data = await _creator_get(
        ctx, f"/aweme/v1/life/video_api/search/poi/?keyword={quote(keyword)}&count=10&aid=1128"
    )
    return {"items": data.get("poi_list") or data.get("items") or []}


_DM_LIST_JS = """
(() => {
  const rows = [];
  for (const el of document.querySelectorAll('[class*="conversation-item"], [data-e2e*="conversation"]')) {
    rows.push({text: (el.innerText || '').trim().slice(0, 200)});
  }
  return rows;
})()
"""

_DM_READ_JS = """
(() => {
  const rows = [];
  for (const el of document.querySelectorAll('[class*="message"], [data-e2e*="message"]')) {
    const text = (el.innerText || '').trim();
    if (text) rows.push({text: text.slice(0, 500)});
  }
  return rows;
})()
"""


async def _dm_list(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx, f"{CREATOR}/creator-micro/data/following/chat", home=WWW)
    rows = await ctx.evaluate(_DM_LIST_JS)
    return {"conversations": rows or []}


async def _dm_read(ctx: SiteContext, params: dict) -> dict:
    peer = _param(params, "peer", "conversation_id", "name")
    await _open(ctx, f"{CREATOR}/creator-micro/data/following/chat", home=WWW)
    if peer:
        ref = await ctx.locate_exact_name(str(peer))
        if not ref:
            raise SiteError(
                "target_not_found",
                f"dm peer {peer!r} not found (exact name required)",
                details={"peer": str(peer)},
            )
        await ctx.click_ref(ref)
    rows = await ctx.evaluate(_DM_READ_JS)
    texts = [str(r.get("text", "")) for r in rows or [] if r.get("text")]
    return {"peer": str(peer) if peer else None, "messages": texts}


async def _like(ctx: SiteContext, params: dict) -> dict:
    aweme_id = str(_param(params, "aweme_id", "id", required=True, action="like"))
    await _open(ctx, f"{WWW}/video/{aweme_id}")
    from .runtime import node_identity

    def _candidates(nodes: list[dict]) -> list[dict]:
        return [
            n
            for n in nodes
            if (n.get("role") == "button" or str(n.get("tag", "")).lower() == "button")
            and "点赞" in str(n.get("name", ""))
        ]

    def _pressed(node: dict) -> bool:
        attrs = node.get("attrs") or {}
        if attrs.get("aria-pressed") == "true":
            return True
        if attrs.get("aria-pressed") == "false":
            return False
        tokens = set(str(attrs.get("class", "")).split())
        if tokens & {"inactive", "unliked", "not-active"}:
            return False
        return bool(tokens & {"active", "liked", "selected"})

    # Anchor the clicked node from the SAME snapshot locate_ref used
    # (f0019): refs are positional per snapshot, so the clicked node is
    # identified by stable identity (or its candidate index) from that
    # cached snapshot — never by comparing ref strings across snapshots.
    ref = await ctx.locate_ref(text="点赞", role="button")
    if not ref:
        # No blind keyboard fallback (f0012): without the button node
        # there is nothing verifiable to act on.
        return {
            "aweme_id": aweme_id,
            "liked": False,
            "verified": False,
            "via": "not_found",
        }
    cached = list(ctx._cached_nodes)
    candidates = _candidates(cached)
    clicked_node = next((n for n in cached if str(n.get("ref")) == ref), None)
    clicked_index = candidates.index(clicked_node) if clicked_node in candidates else 0
    clicked_identity = node_identity(clicked_node) if clicked_node else None
    if clicked_node is not None and _pressed(clicked_node):
        return {
            "aweme_id": aweme_id,
            "liked": True,
            "verified": True,
            "via": "already_pressed",
        }
    await ctx.click_ref(ref)
    # Poll only the clicked candidate's pressed state (f0019).
    verified = False
    deadline = time.monotonic() + 10.0
    polls = 0
    while True:
        after = _candidates(await ctx.snapshot_nodes())
        target_node = None
        if clicked_identity is not None:
            target_node = next(
                (n for n in after if node_identity(n) == clicked_identity), None
            )
            if target_node is None:
                break  # identity gone: never fall back to another candidate
        elif clicked_index < len(after):
            target_node = after[clicked_index]
        if target_node is not None and _pressed(target_node):
            verified = True
            break
        polls += 1
        if polls >= 200 or time.monotonic() >= deadline:
            break
        await asyncio.sleep(ctx.poll_interval)
    return {"aweme_id": aweme_id, "liked": verified, "verified": verified, "via": "click"}


async def _input_by(ctx: SiteContext, text: str, **criteria: Any) -> str:
    ref = await ctx.locate_ref(**criteria)
    if not ref:
        raise SiteError("target_not_found", f"input not found: {criteria}")
    await ctx.click_ref(ref)
    await ctx.input_ref(ref, text)
    return ref


async def _reply_comment(ctx: SiteContext, params: dict) -> dict:
    aweme_id = str(_param(params, "aweme_id", "id", required=True, action="reply-comment"))
    text = str(_param(params, "text", "content", required=True, action="reply-comment"))
    await _open(ctx, f"{WWW}/video/{aweme_id}")
    pre_body = await ctx.full_body_text()
    editor_node: dict | None = None
    if params.get("cid"):
        # Anchor inside the cid comment container itself (f0021): the
        # reply button is the one in the same snapshot range between
        # this container and the next container — never a DOM/AX zip.
        from .runtime import node_identity

        cid = str(params["cid"])
        nodes = await ctx.snapshot_nodes()

        def _container_cid(node: dict) -> str:
            attrs = node.get("attrs") or {}
            return str(attrs.get("data-cid") or attrs.get("data-comment-id") or "")

        def _is_container(node: dict) -> bool:
            attrs = node.get("attrs") or {}
            return bool(
                attrs.get("data-cid")
                or attrs.get("data-comment-id")
                or str(attrs.get("id", "")).startswith("comment-")
            )

        starts = [i for i, n in enumerate(nodes) if _is_container(n)]
        target_start = next(
            (
                i
                for i in starts
                if _container_cid(nodes[i]) == cid
                or str((nodes[i].get("attrs") or {}).get("id", "")) == cid
                or str((nodes[i].get("attrs") or {}).get("id", "")).endswith("-" + cid)
            ),
            None,
        )
        if target_start is None:
            raise SiteError(
                "target_not_found",
                f"comment cid {cid!r} container not found; refusing to reply elsewhere",
                details={"cid": cid},
            )
        target_end = next((i for i in starts if i > target_start), len(nodes))
        buttons = [
            n
            for n in nodes[target_start:target_end]
            if str(n.get("name", "")) == "回复"
            and (n.get("role") == "button" or str(n.get("tag", "")).lower() == "button")
        ]
        if not buttons:
            raise SiteError(
                "target_not_found",
                f"reply button inside cid {cid!r} container not found",
                details={"cid": cid},
            )
        before_ids = {
            ident for n in nodes if (ident := node_identity(n)) is not None
        }
        await ctx.click_ref(str(buttons[0].get("ref", "")))
        # Input into the editor this button opened (stable-identity
        # diff), never a pre-existing top-level comment box (f0021).
        deadline = time.monotonic() + 10.0
        polls = 0
        while True:
            for node in await ctx.snapshot_nodes():
                ident = node_identity(node)
                if ident is None or ident in before_ids:
                    continue
                attrs = node.get("attrs") or {}
                if (
                    node.get("role") == "textbox"
                    or str(node.get("tag", "")).lower() == "textarea"
                    or "contenteditable" in attrs
                ):
                    editor_node = node
                    break
            if editor_node is not None:
                break
            polls += 1
            if polls >= 200 or time.monotonic() >= deadline:
                raise SiteError(
                    "target_not_found",
                    f"thread editor did not appear for cid {cid!r}",
                    details={"cid": cid},
                )
            await asyncio.sleep(ctx.poll_interval)
        await ctx.click_ref(str(editor_node["ref"]))
        await ctx.input_ref(str(editor_node["ref"]), text)
    else:
        editor_ref = await _input_by(ctx, text, role="textbox", exclude_text="搜索")
        editor_node = next(
            (n for n in ctx._cached_nodes if str(n.get("ref")) == editor_ref), None
        )
    await _click_button_text(ctx, "发送")
    verified = await ctx.verify_text_submitted(text, pre_body, editor_node)
    return {"aweme_id": aweme_id, "replied": verified, "verified": verified}


async def _dm_send(ctx: SiteContext, params: dict) -> dict:
    text = str(_param(params, "text", "content", required=True, action="dm-send"))
    peer = _param(params, "peer", "conversation_id", "name")
    await _open(ctx, f"{CREATOR}/creator-micro/data/following/chat", home=WWW)
    if peer:
        # Exact-name only: a substring hit on a different conversation
        # would misdirect the message (f0013).
        ref = await ctx.locate_exact_name(str(peer))
        if not ref:
            raise SiteError(
                "target_not_found",
                f"dm peer {peer!r} not found in conversation list; refusing to send",
                details={"peer": str(peer)},
            )
        await ctx.click_ref(ref)
    await _input_by(ctx, text, role="textbox", exclude_text="搜索")
    await _click_button_text(ctx, "发送")
    rows = await ctx.evaluate(_DM_READ_JS)
    texts = [str(r.get("text", "")) for r in rows or []]
    verified = bool(texts) and text in texts[-1]
    if not verified:
        raise SiteError(
            "verification_failed",
            "dm-send could not verify the sent message in the conversation tail",
            details={"last_message": texts[-1] if texts else ""},
        )
    return {"sent": True, "verified": True, "last_message": texts[-1]}


async def _dismiss_guide(ctx: SiteContext) -> None:
    for text in ("我知道了", "知道了", "关闭"):
        ref = await ctx.locate_ref(text=text)
        if ref:
            await ctx.click_ref(ref)
            return


async def _upload(ctx: SiteContext, params: dict) -> dict:
    # Confirmation gate before any push/input side effect (f0006).
    if ctx.publish and not ctx.confirm:
        raise SiteError(
            "confirmation_required",
            "publishing requires --publish --confirm",
            details={"action": "upload", "missing": "confirm"},
        )
    video = str(_param(params, "video", "file", required=True, action="upload"))
    title = str(params.get("title", ""))
    body = str(_param(params, "description", "text", "content") or "")
    sandbox_video = await ctx.push_exchange_file(video)
    sandbox_cover = None
    if params.get("cover"):
        sandbox_cover = await ctx.push_exchange_file(str(params["cover"]))
    await _open(ctx, f"{CREATOR}/creator-micro/content/upload", home=CREATOR)
    await _dismiss_guide(ctx)
    file_ref = await ctx.locate_ref(tag="input", attr_contains=("type", "file"))
    if not file_ref:
        raise SiteError("target_not_found", "upload file input not found")
    await ctx.set_input_files(file_ref, [sandbox_video])
    await ctx.wait_for_expression(
        "!!document.querySelector('input[placeholder*=\"填写作品标题\"]')",
        timeout_ms=60000,
    )
    if title:
        await _input_by(ctx, title, attr_contains=("placeholder", "标题"))
    if body:
        await _input_by(ctx, body, attr_contains=("contenteditable", "true"))
    if sandbox_cover:
        cover_ref = await ctx.locate_ref(text="上传新封面")
        if not cover_ref:
            raise SiteError(
                "target_not_found", "cover upload entry (上传新封面) not found"
            )
        await ctx.click_ref(cover_ref)
        cover_input = await ctx.locate_ref(tag="input", attr_contains=("type", "file"))
        if not cover_input:
            raise SiteError("target_not_found", "cover file input not found")
        await ctx.set_input_files(cover_input, [sandbox_cover])
    if ctx.publish:
        await _click_button_text(ctx, "发布")
        try:
            await ctx.wait_for_expression(
                "location.href.includes('/creator-micro/content/manage')",
                timeout_ms=20000,
            )
        except SiteError:
            raise SiteError(
                "verification_failed",
                "publish clicked but manage page was not reached",
            ) from None
        return {
            "state": "published",
            "sandbox_video": sandbox_video,
            "sandbox_cover": sandbox_cover,
        }
    await _click_button_text(ctx, "暂存离开")
    draft_verified = bool(
        await ctx.evaluate(
            f"document.body.innerText.includes({json.dumps('继续编辑', ensure_ascii=False)})"
        )
    )
    if not draft_verified:
        raise SiteError(
            "verification_failed",
            "draft save could not be verified (继续编辑 marker absent)",
        )
    return {
        "state": "draft",
        "sandbox_video": sandbox_video,
        "sandbox_cover": sandbox_cover,
    }


def _p(**kw: Any) -> dict:
    required = kw.pop("required", [])
    props = {name: {"type": t} for name, t in kw.items()}
    return {"type": "object", "properties": props, "required": required}


DOUYIN_ADAPTER = SiteAdapter(
    name="douyin",
    network_policy="domestic_direct",
    description="抖音消费端与创作者中心只读、互动与上传发布",
    base_url=WWW,
    actions=(
        ActionDef("status", level="read", description="登录态验活（消费端+创作者中心）", handler=_status),
        ActionDef("search", level="read", description="搜索视频/用户（SSR DOM）", params_schema=_p(q="string", keyword="string", type="string"), handler=_search),
        ActionDef("detail", level="read", description="作品详情（含短链解析）", params_schema=_p(aweme_id="string", url="string"), handler=_detail),
        ActionDef("user-posts", level="read", description="指定用户作品列表", params_schema=_p(sec_uid="string", required=["sec_uid"]), handler=_user_posts),
        ActionDef("comments", level="read", description="作品评论列表", params_schema=_p(aweme_id="string", cursor="integer", required=["aweme_id"]), handler=_comments),
        ActionDef("creator-works", level="read", description="创作者作品列表（scheduled=true 或 status=16 表示定时作品：以 status=0 拉取后按 public_time>now 本地过滤；回执恒含 scheduled_items 子集）", params_schema=_p(status="string", scheduled="boolean", max_cursor="integer"), handler=_creator_works),
        ActionDef("creator-metrics", level="read", description="创作者深层指标（大整数 ID 保真）", handler=_creator_metrics),
        ActionDef("drafts", level="read", description="草稿箱列表", handler=_drafts),
        ActionDef("topics", level="read", description="话题联想", params_schema=_p(keyword="string", q="string"), handler=_topics),
        ActionDef("hotspots", level="read", description="热点词推荐", params_schema=_p(keyword="string", q="string"), handler=_hotspots),
        ActionDef("mixes", level="read", description="合集列表", handler=_mixes),
        ActionDef("pois", level="read", description="POI 搜索", params_schema=_p(keyword="string", q="string"), handler=_pois),
        ActionDef("dm-list", level="read", description="私信会话列表", handler=_dm_list),
        ActionDef("dm-read", level="read", description="读取会话消息", params_schema=_p(peer="string", conversation_id="string"), handler=_dm_read),
        ActionDef("like", level="write", description="点赞视频", params_schema=_p(aweme_id="string", required=["aweme_id"]), handler=_like),
        ActionDef("reply-comment", level="write", description="回复评论", params_schema=_p(aweme_id="string", text="string", content="string", cid="string", required=["aweme_id", "text"]), handler=_reply_comment),
        ActionDef("dm-send", level="write", description="发送私信并复检", params_schema=_p(text="string", content="string", peer="string", required=["text"]), handler=_dm_send),
        ActionDef("upload", level="draft", description="上传作品（默认草稿，--publish --confirm 才发布）", params_schema=_p(video="string", file="string", cover="string", title="string", description="string", text="string", required=["video"]), handler=_upload),
    ),
)
