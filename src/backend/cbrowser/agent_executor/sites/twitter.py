"""Twitter/X site adapter (t0383).

GraphQL queryIds are extracted dynamically from the loaded page
bundle (never hard-coded).  Media helpers pick the highest-bitrate
MP4 variant and normalise images to ``?name=orig``.  Posting follows
the upload-attachments-first order and never auto-retries a submit.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlencode

from .errors import SiteError
from .registry import ActionDef, SiteAdapter
from .runtime import SiteContext

BASE = "https://x.com"
# Public web-client bearer embedded by X's own frontend bundle.
_WEB_BEARER = (
    "AAAAAAAAAAAAAAAAAAAAANRILgAAAAAAnNwIzUejRCOuH5E6I8xnZz4puTs="
    "1Zv7ttfk8LF81IUq16cHjhLTvJu4FA33AGWWjCpTnA"
)
_FEATURES = {
    "responsive_web_graphql_exclude_directive_enabled": True,
    "verified_is_blue_verified": True,
    "responsive_web_graphql_timeline_navigation_enabled": True,
    "creator_subscriptions_tweet_previews_api_enabled": True,
    "blue_actors_caret_replies_commands_enabled": True,
    "tweet_with_visibility_results_prefer_gql_limited_actions_policy_enabled": True,
    "longform_notetweets_consumption_enabled": True,
    "view_counts_everywhere_api_enabled": True,
}


def extract_query_id(bundle_text: str, operation: str) -> str | None:
    # Real bundles place queryId immediately before operationName
    # (``queryId:"…",operationName:"…"``); an adjacent match cannot
    # cross into a neighbouring operation's entry.
    pattern = (
        r'queryId:"([A-Za-z0-9_-]+)"\s*,\s*operationName:"'
        + re.escape(operation)
        + r'"'
    )
    match = re.search(pattern, bundle_text or "")
    return match.group(1) if match else None


def pick_best_variant(variants: list[dict]) -> str | None:
    best_url: str | None = None
    best_bitrate = -1
    for variant in variants or []:
        if not isinstance(variant, dict):
            continue
        if variant.get("content_type") != "video/mp4":
            continue
        try:
            bitrate = int(variant.get("bitrate") or 0)
        except (TypeError, ValueError):
            bitrate = 0
        if bitrate > best_bitrate and variant.get("url"):
            best_bitrate = bitrate
            best_url = str(variant["url"])
    return best_url


def orig_image_url(url: str) -> str:
    if re.search(r"[?&]name=\w+", url):
        return re.sub(r"([?&]name=)\w+", r"\g<1>orig", url, count=1)
    return url + ("&name=orig" if "?" in url else "?name=orig")


def unwrap_tweet(obj: Any) -> dict[str, Any]:
    if isinstance(obj, dict) and isinstance(obj.get("tweet"), dict):
        return obj["tweet"]
    return obj if isinstance(obj, dict) else {}


def tweet_text(tweet: dict) -> str:
    note = (
        (((tweet.get("note_tweet") or {}).get("note_tweet_results") or {}).get("result") or {}).get("text")
    )
    if note:
        return str(note)
    return str((tweet.get("legacy") or {}).get("full_text", ""))


def parse_user_schema(data: dict) -> dict[str, Any]:
    core = data.get("core") or {}
    legacy = data.get("legacy") or {}
    avatar = str(((data.get("avatar") or {}).get("image_url")) or legacy.get("profile_image_url_https", ""))
    return {
        "user_id": str(data.get("rest_id") or legacy.get("id_str", "")),
        "screen_name": core.get("screen_name") or legacy.get("screen_name", ""),
        "name": core.get("name") or legacy.get("name", ""),
        "avatar_url": avatar.replace("_normal", "_400x400"),
        "followers_count": legacy.get("followers_count"),
        "description": legacy.get("description", ""),
    }


def summarize_tweet(tweet: dict) -> dict[str, Any]:
    legacy = tweet.get("legacy") or {}
    media = (
        ((legacy.get("extended_entities") or {}).get("media"))
        or ((legacy.get("entities") or {}).get("media"))
        or []
    )
    media_out = []
    for item in media:
        if not isinstance(item, dict):
            continue
        if item.get("type") == "video":
            best = pick_best_variant((item.get("video_info") or {}).get("variants") or [])
            media_out.append({"type": "video", "url": best, "poster": item.get("media_url_https", "")})
        elif item.get("type") == "photo":
            media_out.append({"type": "photo", "url": orig_image_url(str(item.get("media_url_https", "")))})
        else:
            media_out.append({"type": item.get("type", ""), "url": item.get("media_url_https", "")})
    user = (((tweet.get("core") or {}).get("user_results") or {}).get("result") or {})
    return {
        "tweet_id": str(legacy.get("id_str") or tweet.get("rest_id", "")),
        "text": tweet_text(tweet),
        "author": user.get("legacy", {}).get("screen_name", "") if isinstance(user, dict) else "",
        "media": media_out,
    }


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
    await ctx.wait_for_host("x.com")
    await ctx.wait_cloudflare_clear()
    await ctx.assert_no_risk()


def _graphql_headers(ctx: SiteContext, csrf: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {_WEB_BEARER}",
        "x-csrf-token": csrf,
        "x-twitter-auth-type": "OAuth2Session",
        "x-twitter-active-user": "yes",
    }


async def _csrf_and_qid(ctx: SiteContext, operation: str) -> tuple[str, str]:
    cookie = str(await ctx.evaluate("document.cookie") or "")
    csrf = ""
    match = re.search(r"(?:^|;\s*)ct0=([^;]+)", cookie)
    if match:
        csrf = unquote(match.group(1))
    # Fetch bundle texts page-side but return only the window around
    # each operationName occurrence; the single Python implementation
    # (extract_query_id) then applies the one matching rule.
    # Main-bundle script tags arrive with SPA boot; poll with a
    # bounded retry instead of a single shot at page-open time.
    qid = None
    deadline = time.monotonic() + 25.0
    polls = 0
    while True:
        bundle_windows = await ctx.evaluate(
            "(async () => {\n"
            "  const OP = " + json.dumps(operation) + ";\n"
            "  const scripts = Array.from(document.querySelectorAll('script[src]'))\n"
            "    .map(s => s.src).filter(src => src.includes('client-web/main.') || src.includes('abs.twimg.com'));\n"
            "  const windows = [];\n"
            "  for (const src of scripts.slice(0, 10)) {\n"
            "    try {\n"
            "      const text = await (await fetch(src)).text();\n"
            "      let idx = text.indexOf('operationName:\"' + OP + '\"');\n"
            "      while (idx >= 0 && windows.length < 4) {\n"
            "        windows.push(text.slice(Math.max(0, idx - 500), idx + 60));\n"
            "        idx = text.indexOf('operationName:\"' + OP + '\"', idx + 1);\n"
            "      }\n"
            "    } catch (e) {}\n"
            "  }\n"
            "  return windows;\n"
            "})()"
        )
        for bundle_text in bundle_windows or []:
            qid = extract_query_id(str(bundle_text), operation)
            if qid:
                break
        if qid:
            break
        polls += 1
        if polls >= 200 or time.monotonic() >= deadline:
            break
        await asyncio.sleep(ctx.poll_interval)
    if not qid:
        raise SiteError(
            "cdp_error",
            f"could not extract dynamic queryId for operation {operation}",
            details={"operation": operation},
        )
    return csrf, str(qid)


async def _graphql_get(ctx: SiteContext, operation: str, variables: dict) -> dict:
    csrf, qid = await _csrf_and_qid(ctx, operation)
    query = urlencode(
        {
            "variables": json.dumps(variables, ensure_ascii=False, separators=(",", ":")),
            "features": json.dumps(_FEATURES, separators=(",", ":")),
        }
    )
    payload = await ctx.same_origin_fetch(
        f"{BASE}/i/api/graphql/{qid}/{operation}?{query}",
        headers=_graphql_headers(ctx, csrf),
    )
    if payload.get("non_json") or payload.get("empty"):
        raise SiteError(
            "cdp_error",
            f"twitter GraphQL {operation} returned no JSON body",
            details={"operation": operation, "status": payload.get("status")},
        )
    data = payload.get("data")
    return data if isinstance(data, dict) else {"data": data}


def _user_result(payload: dict) -> dict:
    return (((payload.get("data") or {}).get("user") or {}).get("result") or {})


async def _status(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx, BASE)
    cookie = str(await ctx.evaluate("document.cookie") or "")
    has_ct0 = "ct0=" in cookie
    twid_match = re.search(r"twid=u%3D(\d+)|twid=u=(\d+)", cookie)
    user_id = (twid_match.group(1) or twid_match.group(2)) if twid_match else ""
    user: dict[str, Any] = {}
    if user_id:
        data = await _graphql_get(ctx, "UserByRestId", {"userId": user_id, "withSafetyModeUserFields": True})
        user = parse_user_schema(_user_result(data))
    return {"logged_in": bool(has_ct0 and user_id), "user_id": user_id, "user": user}


_USER_SEARCH_JS = """
(() => {
  const rows = [];
  for (const cell of document.querySelectorAll('[data-testid="UserCell"]')) {
    const a = cell.querySelector('a[href*="/"]');
    rows.push({text: (cell.innerText || '').trim().slice(0, 400), href: a ? a.href : ''});
  }
  return rows;
})()
"""


async def _search_users(ctx: SiteContext, params: dict) -> dict:
    keyword = str(_param(params, "q", "keyword", required=True, action="search-users"))
    await _open(ctx, f"{BASE}/search?q={quote(keyword)}&src=typed_query&f=user")
    rows = await ctx.evaluate(_USER_SEARCH_JS)
    items = []
    for row in rows or []:
        text = str(row.get("text", ""))
        handle_m = re.search(r"@([A-Za-z0-9_]+)", text)
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        items.append(
            {
                "name": lines[0] if lines else "",
                "handle": handle_m.group(1) if handle_m else "",
                "bio": " ".join(lines[2:])[:200] if len(lines) > 2 else "",
                "url": str(row.get("href", "")),
            }
        )
    return {"keyword": keyword, "items": items}


async def _user(ctx: SiteContext, params: dict) -> dict:
    handle = str(_param(params, "handle", "screen_name", required=True, action="user")).lstrip("@")
    await _open(ctx, BASE)
    data = await _graphql_get(
        ctx,
        "UserByScreenName",
        {"screen_name": handle, "withSafetyModeUserFields": True},
    )
    return parse_user_schema(_user_result(data))


_TWEET_ROWS_JS = """
(() => {
  const rows = [];
  for (const art of document.querySelectorAll('article[data-testid="tweet"]')) {
    const textEl = art.querySelector('[data-testid="tweetText"]');
    const links = Array.from(art.querySelectorAll('a[href*="/status/"]'));
    let href = '';
    for (const a of links) {
      if (/^\\/(?:[^/]+|i)\\/status\\/\\d+\\/?$/.test(new URL(a.href).pathname)) { href = a.href; break; }
    }
    rows.push({text: textEl ? (textEl.innerText || '').trim() : '', href: href});
  }
  return rows;
})()
"""


def parse_tweet_rows(rows: list[dict]) -> list[dict[str, Any]]:
    out = []
    for row in rows or []:
        href = str(row.get("href", ""))
        m = re.search(r"/status/(\d+)", href)
        if not m:
            continue
        out.append({"tweet_id": m.group(1), "text": str(row.get("text", "")), "url": href})
    return out


def _timeline_tweets(payload: dict) -> tuple[list[dict], str | None]:
    instructions = (
        (((payload.get("data") or {}).get("search_by_raw_query") or {}).get("search_timeline") or {}).get("timeline") or {}
    ).get("instructions") or []
    tweets: list[dict] = []
    cursor: str | None = None
    for ins in instructions:
        if not isinstance(ins, dict):
            continue
        entries = ins.get("entries") or []
        for entry in entries:
            content = entry.get("content") or {}
            if content.get("entryType") == "TimelineTimelineCursor" and content.get("cursorType") == "Bottom":
                cursor = str(content.get("value", "")) or None
            result = ((content.get("itemContent") or {}).get("tweet_results") or {}).get("result")
            if isinstance(result, dict):
                tweets.append(summarize_tweet(unwrap_tweet(result)))
    return tweets, cursor


async def _search(ctx: SiteContext, params: dict) -> dict:
    keyword = str(_param(params, "q", "keyword", required=True, action="search"))
    mode = str(params.get("mode", "dom"))
    if mode == "graphql":
        await _open(ctx, BASE)
        product = str(params.get("product", "Top"))
        data = await _graphql_get(
            ctx,
            "SearchTimeline",
            {
                "rawQuery": keyword,
                "count": 20,
                "querySource": "typed_query",
                "product": product,
            },
        )
        tweets, cursor = _timeline_tweets(data)
        return {"keyword": keyword, "mode": mode, "items": tweets, "cursor": cursor}
    kind = str(params.get("type", "top"))
    f_map = {"top": "", "live": "&f=live", "image": "&f=image", "video": "&f=video"}
    suffix = f_map.get(kind, "")
    await _open(ctx, f"{BASE}/search?q={quote(keyword)}&src=typed_query{suffix}")
    try:
        await ctx.wait_for_expression(
            "document.querySelectorAll('article[data-testid=\"tweet\"] a[href*=\"/status/\"]').length > 0",
            timeout_ms=15000,
        )
    except SiteError:
        pass
    rows = await ctx.evaluate(_TWEET_ROWS_JS)
    return {"keyword": keyword, "mode": "dom", "items": parse_tweet_rows(rows or [])}


async def _user_tweets(ctx: SiteContext, params: dict) -> dict:
    handle = str(_param(params, "handle", "screen_name", required=True, action="user-tweets")).lstrip("@")
    await _open(ctx, BASE)
    user_data = await _graphql_get(
        ctx, "UserByScreenName", {"screen_name": handle, "withSafetyModeUserFields": True}
    )
    user = parse_user_schema(_user_result(user_data))
    user_id = user.get("user_id", "")
    if not user_id:
        raise SiteError("cdp_error", f"could not resolve user id for @{handle}")
    data = await _graphql_get(
        ctx,
        "UserTweets",
        {"userId": user_id, "count": int(params.get("count", 20)), "includePromotedContent": False},
    )
    instructions = (
        (((data.get("data") or {}).get("user") or {}).get("result") or {}).get("timeline") or {}
    ).get("timeline", {}).get("instructions") or []
    tweets = []
    cursor = None
    for ins in instructions:
        if not isinstance(ins, dict):
            continue
        for entry in ins.get("entries") or []:
            content = entry.get("content") or {}
            if str(entry.get("entryId", "")).startswith("TimelinePinEntry"):
                continue
            if content.get("entryType") == "TimelineTimelineCursor" and content.get("cursorType") == "Bottom":
                cursor = str(content.get("value", "")) or None
                continue
            result = ((content.get("itemContent") or {}).get("tweet_results") or {}).get("result")
            if isinstance(result, dict):
                tweets.append(summarize_tweet(unwrap_tweet(result)))
    return {"handle": handle, "items": tweets, "cursor": cursor}


async def _tweet_detail(ctx: SiteContext, tweet_id: str) -> dict:
    data = await _graphql_get(
        ctx,
        "TweetDetail",
        {"focalTweetId": tweet_id, "with_rudex": False, "rankMode": "Relevance", "referrer": "tweet"},
    )
    instructions = (
        (((data.get("data") or {}).get("threaded_conversation_with_injections_v2") or {}).get("instructions") or [])
    )
    for ins in instructions:
        if not isinstance(ins, dict):
            continue
        for entry in ins.get("entries") or []:
            content = entry.get("content") or {}
            result = ((content.get("itemContent") or {}).get("tweet_results") or {}).get("result")
            if not isinstance(result, dict):
                continue
            summary = summarize_tweet(unwrap_tweet(result))
            if summary.get("tweet_id") == str(tweet_id):
                return summary
    raise SiteError("cdp_error", f"tweet {tweet_id} not found in TweetDetail results")


async def _tweet(ctx: SiteContext, params: dict) -> dict:
    tweet_id = str(_param(params, "tweet_id", "id", required=True, action="tweet"))
    await _open(ctx, BASE)
    return await _tweet_detail(ctx, tweet_id)


def _download_file(url: str, dest: Path) -> int:
    import urllib.request

    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 - fixed media CDN hosts from GraphQL payloads
        data = response.read()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return len(data)


async def _media(ctx: SiteContext, params: dict) -> dict:
    tweet_id = str(_param(params, "tweet_id", "id", required=True, action="media"))
    await _open(ctx, BASE)
    summary = await _tweet_detail(ctx, tweet_id)
    items = [m for m in summary.get("media", []) if m.get("url")]
    downloads = []
    download_dir = params.get("download_dir")
    if download_dir:
        for index, item in enumerate(items):
            suffix = ".mp4" if item.get("type") == "video" else ".jpg"
            dest = Path(str(download_dir)) / f"{tweet_id}_{index}{suffix}"
            size = _download_file(str(item["url"]), dest)
            downloads.append({"url": item["url"], "path": str(dest), "bytes": size})
    return {"tweet_id": tweet_id, "items": items, "downloads": downloads}


def _media_files(params: dict, action: str) -> list[str]:
    media_files = params.get("media") or params.get("images") or []
    if isinstance(media_files, str):
        media_files = [media_files]
    if len(media_files) > 4:
        raise SiteError(
            "invalid_params",
            f"twitter {action} media limit is 4 attachments",
            details={"count": len(media_files)},
        )
    return [str(p) for p in media_files]


async def _post(ctx: SiteContext, params: dict) -> dict:
    if ctx.publish and not ctx.confirm:
        raise SiteError(
            "confirmation_required",
            "publishing requires --publish --confirm",
            details={"action": "post", "missing": "confirm"},
        )
    text = str(_param(params, "text", "content", required=True, action="post"))
    # Media limit gate BEFORE any push (shared with reply, f0016).
    media_files = _media_files(params, "post")
    sandbox_media = [await ctx.push_exchange_file(p) for p in media_files]
    await _open(ctx, f"{BASE}/compose/post")
    if sandbox_media:
        ref = await ctx.locate_ref(testid="fileInput")
        if not ref:
            ref = await ctx.locate_ref(tag="input", attr_contains=("type", "file"))
        if not ref:
            raise SiteError("target_not_found", "tweet file input not found")
        await ctx.set_input_files(ref, sandbox_media)
        await ctx.wait_for_expression(
            "!!document.querySelector('[data-testid=\"attachments\"] img, [data-testid=\"attachments\"] video')",
            timeout_ms=30000,
        )
    ref = await ctx.locate_ref(testid="tweetTextarea_0")
    if not ref:
        ref = await ctx.locate_ref(role="textbox", exclude_text="搜索")
    if not ref:
        raise SiteError("target_not_found", "tweet textarea not found")
    await ctx.click_ref(ref)
    await ctx.input_ref(ref, text)
    if not ctx.publish:
        return {"state": "awaiting_confirmation", "media": sandbox_media}
    await _publish_tweet(ctx)
    return {"state": "published", "media": sandbox_media}


async def _publish_tweet(ctx: SiteContext) -> None:
    pre_links = await ctx.evaluate(
        "Array.from(document.querySelectorAll('[data-testid=\"toast\"] a[href*=\"/status/\"]')).map(a => a.href)"
    )
    pre_set = {str(x) for x in pre_links or []}
    clicked = False
    for testid in ("tweetButtonInline", "tweetButton"):
        ref = await ctx.locate_ref(testid=testid)
        if ref:
            await ctx.click_ref(ref)
            clicked = True
            break
    if not clicked:
        raise SiteError("target_not_found", "tweet publish button not found")
    deadline = time.monotonic() + 20.0
    polls = 0
    while True:
        links = await ctx.evaluate(
            "Array.from(document.querySelectorAll('[data-testid=\"toast\"] a[href*=\"/status/\"]')).map(a => a.href)"
        )
        new_links = [str(x) for x in links or [] if str(x) not in pre_set]
        if new_links:
            return
        polls += 1
        if polls >= 200 or time.monotonic() >= deadline:
            raise SiteError(
                "verification_failed",
                "tweet submit clicked but no new status toast appeared; not retrying",
            )
        await asyncio.sleep(ctx.poll_interval)


async def _reply(ctx: SiteContext, params: dict) -> dict:
    if ctx.publish and not ctx.confirm:
        raise SiteError(
            "confirmation_required",
            "publishing requires --publish --confirm",
            details={"action": "reply", "missing": "confirm"},
        )
    tweet_id = str(_param(params, "tweet_id", "id", required=True, action="reply"))
    text = str(_param(params, "text", "content", required=True, action="reply"))
    media_files = _media_files(params, "reply")
    sandbox_media = [await ctx.push_exchange_file(p) for p in media_files]
    await _open(ctx, f"{BASE}/compose/post?in_reply_to={quote(tweet_id)}")
    if sandbox_media:
        ref = await ctx.locate_ref(testid="fileInput") or await ctx.locate_ref(
            tag="input", attr_contains=("type", "file")
        )
        if not ref:
            raise SiteError("target_not_found", "reply file input not found")
        await ctx.set_input_files(ref, sandbox_media)
        await ctx.wait_for_expression(
            "!!document.querySelector('[data-testid=\"attachments\"] img, [data-testid=\"attachments\"] video')",
            timeout_ms=30000,
        )
    ref = await ctx.locate_ref(testid="tweetTextarea_0")
    if not ref:
        ref = await ctx.locate_unique_textbox(exclude_text="搜索")
    await ctx.click_ref(ref)
    await ctx.input_ref(ref, text)
    if not ctx.publish:
        return {"state": "awaiting_confirmation", "tweet_id": tweet_id, "media": sandbox_media}
    await _publish_tweet(ctx)
    return {"state": "published", "tweet_id": tweet_id, "media": sandbox_media}


def _p(**kw: Any) -> dict:
    required = kw.pop("required", [])
    return {"type": "object", "properties": {n: {"type": t} for n, t in kw.items()}, "required": required}


TWITTER_ADAPTER = SiteAdapter(
    name="twitter",
    network_policy="overseas_proxy",
    description="推特/X 搜索、用户、推文媒体与发布回复",
    base_url=BASE,
    actions=(
        ActionDef("status", level="read", description="登录态验活（ct0/twid + UserByRestId）", handler=_status),
        ActionDef("search-users", level="read", description="搜索用户（DOM UserCell）", params_schema=_p(q="string", keyword="string"), handler=_search_users),
        ActionDef("user", level="read", description="用户详情（动态 queryId）", params_schema=_p(handle="string", required=["handle"]), handler=_user),
        ActionDef("search", level="read", description="搜索推文（DOM 或 GraphQL）", params_schema=_p(q="string", keyword="string", type="string", mode="string", product="string"), handler=_search),
        ActionDef("user-tweets", level="read", description="用户推文（过滤置顶/游标）", params_schema=_p(handle="string", count="integer", required=["handle"]), handler=_user_tweets),
        ActionDef("tweet", level="read", description="推文详情与媒体解析", params_schema=_p(tweet_id="string", required=["tweet_id"]), handler=_tweet),
        ActionDef("media", level="read", description="最高码率视频/原图提取，可下载落盘", params_schema=_p(tweet_id="string", download_dir="string", required=["tweet_id"]), handler=_media),
        ActionDef("post", level="draft", description="发推：先附件后正文，默认待确认", params_schema=_p(text="string", content="string", media="array", images="array", required=["text"]), handler=_post),
        ActionDef("reply", level="draft", description="回复推文：先附件后正文，默认待确认", params_schema=_p(tweet_id="string", text="string", content="string", media="array", required=["tweet_id", "text"]), handler=_reply),
    ),
)
