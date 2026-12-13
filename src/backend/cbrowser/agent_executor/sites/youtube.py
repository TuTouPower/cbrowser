"""YouTube site adapter (t0383, read-only).

Strict division with ``yt-dlp``: no media download, no comments or
likes.  SAPISIDHASH is computed from the page cookie; player-response
JSON is extracted by bracket balancing; subtitle capture validates
the ``v`` parameter against the requested video id.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from typing import Any
from urllib.parse import parse_qs, quote, urlsplit

from .errors import SiteError
from .registry import ActionDef, SiteAdapter
from .runtime import SiteContext

BASE = "https://www.youtube.com"


def sapisidhash(sapisid: str, now: int, origin: str = "https://www.youtube.com") -> str:
    digest = hashlib.sha1(f"{now} {sapisid} {origin}".encode("utf-8")).hexdigest()
    return f"{now}_{digest}"


def extract_balanced_json(text: str, marker: str) -> dict[str, Any] | None:
    """Extract the first balanced JSON object after ``marker``."""
    idx = (text or "").find(marker)
    if idx < 0:
        return None
    start = text.find("{", idx)
    if start < 0:
        return None
    depth = 0
    in_string = False
    escaped = False
    for pos in range(start, len(text)):
        ch = text[pos]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    parsed = json.loads(text[start : pos + 1])
                except ValueError:
                    return None
                return parsed if isinstance(parsed, dict) else None
    return None


def pick_pot_url(resource_urls: list[Any], video_id: str) -> str | None:
    for raw in resource_urls or []:
        url = str(raw or "")
        if "/api/timedtext" not in url or "pot=" not in url:
            continue
        params = parse_qs(urlsplit(url).query)
        if params.get("v", [""])[0] == video_id:
            return url
    return None


def find_continuation(data: Any, target_id: str) -> str | None:
    """Recursively find a continuation token for a targetId section."""
    if isinstance(data, dict):
        if data.get("targetId") == target_id:
            token = ((data.get("continuation") or {}).get("nextContinuationData") or {}).get("continuation")
            if token:
                return str(token)
            # Direct token fields used by some payload shapes.
            for key in ("continuationToken", "token"):
                if data.get(key):
                    return str(data[key])
        for value in data.values():
            found = find_continuation(value, target_id)
            if found:
                return found
    elif isinstance(data, list):
        for item in data:
            found = find_continuation(item, target_id)
            if found:
                return found
    return None


def parse_home_videos(data: Any) -> list[dict[str, Any]]:
    """Collect video entries from ytInitialData-shaped payloads."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()

    def _walk(node: Any) -> None:
        if isinstance(node, dict):
            video_id = ""
            title = ""
            channel = ""
            renderer = node.get("lockupViewModel") or node.get("videoRenderer")
            if isinstance(renderer, dict):
                video_id = str((((renderer.get("contentId")) or "")))
                meta = renderer.get("metadata") or {}
                # Real lockup shape (verified live): the title lives at
                # metadata.lockupMetadataViewModel.title.content and the
                # channel line under its metadata.rows[].textParts.
                lockup_meta = meta.get("lockupMetadataViewModel") or {}
                if isinstance(lockup_meta, dict):
                    title = str(((lockup_meta.get("title") or {}).get("content", "")))
                    rows = ((lockup_meta.get("metadata") or {}).get("rows") or [])
                    for row in rows:
                        if not isinstance(row, dict):
                            continue
                        parts = [
                            str(p.get("text", ""))
                            for p in row.get("textParts") or []
                            if isinstance(p, dict) and p.get("text")
                        ]
                        if parts:
                            channel = parts[0]
                            break
                if not title:
                    title_rows = ((meta.get("title") or {}).get("rows") or [])
                    if title_rows and isinstance(title_rows[0], dict):
                        title = str(title_rows[0].get("text", ""))
                if not video_id:
                    endpoint = (((renderer.get("onTap") or {}).get("innertubeCommand") or {}).get("watchEndpoint") or {})
                    video_id = str(endpoint.get("videoId", ""))
                if not channel:
                    subtitle_rows = ((meta.get("subtitle") or {}).get("rows") or [])
                    if subtitle_rows and isinstance(subtitle_rows[0], dict):
                        channel = str(subtitle_rows[0].get("text", ""))
            if video_id and video_id not in seen:
                seen.add(video_id)
                out.append(
                    {
                        "video_id": video_id,
                        "title": title,
                        "channel": channel,
                        "url": f"{BASE}/watch?v={video_id}",
                    }
                )
            for value in node.values():
                _walk(value)
        elif isinstance(node, list):
            for item in node:
                _walk(item)

    _walk(data)
    return out


def parse_comments(payload: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    def _walk(node: Any) -> None:
        if isinstance(node, dict):
            comment = node.get("commentEntityPayload")
            if isinstance(comment, dict):
                texts = [
                    str(tt.get("text", ""))
                    for tt in (comment.get("content") or {}).get("runs") or []
                    if isinstance(tt, dict)
                ]
                out.append(
                    {
                        "author": str(
                            (((comment.get("author") or {}).get("channelName") or {}).get("text", ""))
                            if isinstance(comment.get("author"), dict)
                            else ""
                        ),
                        "text": "".join(texts),
                    }
                )
            for value in node.values():
                _walk(value)
        elif isinstance(node, list):
            for item in node:
                _walk(item)

    _walk(payload)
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


async def _open(ctx: SiteContext, url: str) -> None:
    await ctx.open_page(url)
    await ctx.wait_for_host("youtube.com")
    await ctx.wait_cloudflare_clear()
    await ctx.assert_no_risk()


async def _yt_context(ctx: SiteContext) -> tuple[str, dict]:
    info = await ctx.evaluate(
        "(() => { const d = (window.ytcfg && window.ytcfg.data_) || {};"
        " return {key: d.INNERTUBE_API_KEY || '', context: d.INNERTUBE_CONTEXT || {}}; })()"
    )
    info = info if isinstance(info, dict) else {}
    return str(info.get("key", "")), (info.get("context") if isinstance(info.get("context"), dict) else {})


async def _initial_data(ctx: SiteContext) -> Any:
    try:
        await ctx.wait_for_expression("!!window.ytInitialData", timeout_ms=15000)
    except Exception:  # noqa: BLE001 - fall through and extract what exists
        pass
    return await ctx.evaluate("window.ytInitialData || null")


async def _sapisid_header(ctx: SiteContext) -> dict[str, str]:
    cookie = str(await ctx.evaluate("document.cookie") or "")
    sapisid = ""
    match = re.search(r"(?:^|;\s*)(?:__Secure-3PAPISID|SAPISID)=([^;]+)", cookie)
    if match:
        sapisid = match.group(1)
    if not sapisid:
        return {}
    return {
        "Authorization": f"SAPISIDHASH {sapisidhash(sapisid, int(time.time()))}",
        "X-Origin": BASE,
    }


async def _browse(ctx: SiteContext, body: dict, *, signed: bool = False) -> dict:
    key, context = await _yt_context(ctx)
    merged = {"context": context, **body}
    headers = await _sapisid_header(ctx) if signed else {}
    payload = await ctx.same_origin_fetch(
        f"{BASE}/youtubei/v1/browse?key={quote(key)}&prettyPrint=false",
        method="POST",
        body=merged,
        headers=headers,
    )
    data = payload.get("data")
    return data if isinstance(data, dict) else {"data": data}


async def _status(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx, BASE)
    logged = await ctx.evaluate(
        "((window.ytcfg && window.ytcfg.get && window.ytcfg.get('LOGGED_IN')) === true)"
    )
    return {"logged_in": bool(logged)}


async def _home(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx, BASE)
    data = await _initial_data(ctx)
    items = parse_home_videos(data)
    continuation = find_continuation(data, "home-feed")
    return {"items": items, "continuation": continuation}


async def _subscriptions(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx, f"{BASE}/feed/channels")
    data = await _initial_data(ctx)
    channels: list[dict[str, Any]] = []

    def _walk(node: Any) -> None:
        if isinstance(node, dict):
            renderer = node.get("channelRenderer")
            if isinstance(renderer, dict):
                handle = ""
                for source in (
                    renderer.get("channelHandleText"),
                    renderer.get("canonicalBaseUrl"),
                    renderer.get("subscriberCountText"),
                ):
                    if isinstance(source, dict) and source.get("simpleText"):
                        handle = str(source["simpleText"])
                        break
                    if isinstance(source, str) and source:
                        handle = source
                        break
                channels.append(
                    {
                        "channel_id": str(renderer.get("channelId", "")),
                        "handle": handle,
                        "title": str(((renderer.get("title") or {}).get("simpleText", "")) if isinstance(renderer.get("title"), dict) else ""),
                    }
                )
            for value in node.values():
                _walk(value)
        elif isinstance(node, list):
            for item in node:
                _walk(item)

    _walk(data)
    return {"channels": channels}


async def _history(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx, BASE)
    data = await _browse(ctx, {"browseId": "FEhistory"}, signed=True)
    return {"items": parse_home_videos(data)}


async def _playlist(ctx: SiteContext, params: dict) -> dict:
    list_id = str(params.get("list_id", params.get("playlist_id", "WL")))
    await _open(ctx, f"{BASE}/playlist?list={quote(list_id)}")
    data = await _initial_data(ctx)
    if list_id == "WL":
        return {"list_id": list_id, "items": parse_home_videos(data)}
    browse_id = "VL" + list_id
    browsed = await _browse(ctx, {"browseId": browse_id}, signed=True)
    return {"list_id": list_id, "items": parse_home_videos(browsed)}


_SP_FILTERS = {
    "video": "EgIQAQ%3D%3D",
    "shorts": "EgIQCQ%3D%3D",
    "channel": "EgIQAg%3D%3D",
    "playlist": "EgIQAw%3D%3D",
}


async def _search(ctx: SiteContext, params: dict) -> dict:
    keyword = str(_param(params, "q", "keyword", required=True, action="search"))
    sp = str(params.get("sp", ""))
    if not sp:
        parts = []
        kind = str(params.get("type", "video"))
        if kind in _SP_FILTERS:
            parts.append(_SP_FILTERS[kind])
        sort = str(params.get("sort", ""))
        if sort == "date":
            parts.append("CAI%3D")
        elif sort == "views":
            parts.append("CAM%3D")
        sp = "%2C".join(parts)
    url = f"{BASE}/results?search_query={quote(keyword)}"
    if sp:
        url += f"&sp={sp}"
    await _open(ctx, url)
    if params.get("continuation"):
        key, context = await _yt_context(ctx)
        headers = await _sapisid_header(ctx)
        payload = await ctx.same_origin_fetch(
            f"{BASE}/youtubei/v1/search?key={quote(key)}&prettyPrint=false",
            method="POST",
            body={"context": context, "continuation": str(params["continuation"])},
            headers=headers,
        )
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        return {"keyword": keyword, "items": parse_home_videos(data)}
    data = await _initial_data(ctx)
    return {"keyword": keyword, "items": parse_home_videos(data)}


async def _channel(ctx: SiteContext, params: dict) -> dict:
    handle = str(
        _param(params, "handle", "channel", required=True, action="channel")
    ).lstrip("@")
    await _open(ctx, BASE)
    key, context = await _yt_context(ctx)
    headers = await _sapisid_header(ctx)
    resolved = await ctx.same_origin_fetch(
        f"{BASE}/youtubei/v1/navigation/resolve_url?key={quote(key)}&prettyPrint=false",
        method="POST",
        body={"context": context, "url": f"{BASE}/@{handle}"},
        headers=headers,
    )
    data = resolved.get("data") if isinstance(resolved.get("data"), dict) else {}
    browse_id = (
        (((data.get("endpoint") or {}).get("browseEndpoint") or {}).get("browseId"))
        or ""
    )
    if not browse_id:
        raise SiteError(
            "cdp_error",
            f"could not resolve channel handle @{handle} to a browseId",
            details={"handle": handle},
        )
    browsed = await _browse(ctx, {"browseId": str(browse_id)}, signed=True)
    return {"handle": handle, "browse_id": str(browse_id), "items": parse_home_videos(browsed)}


async def _video(ctx: SiteContext, params: dict) -> dict:
    video_id = str(_param(params, "video_id", "id", required=True, action="video"))
    if not re.fullmatch(r"[A-Za-z0-9_-]{6,20}", video_id):
        raise SiteError(
            "invalid_params", f"invalid video_id {video_id!r}", details={"video_id": video_id}
        )
    # Lightweight metadata: stay on the home page and fetch the watch
    # HTML in-page — never navigate to the watch page (no playback).
    await _open(ctx, BASE)
    watch_path = f"/watch?v={quote(video_id, safe='')}"
    html = await ctx.evaluate(
        "fetch(location.origin + "
        + json.dumps(watch_path)
        + ", {credentials: 'include'}).then(r => r.text())"
    )
    text = str(html or "")
    player = extract_balanced_json(text, "ytInitialPlayerResponse") or {}
    details = player.get("videoDetails") or {}
    playability = player.get("playabilityStatus") or {}
    status = str(playability.get("status", ""))
    members_only = "BADGE_STYLE_TYPE_MEMBERS_ONLY" in text and status != "OK"
    return {
        "video_id": video_id,
        "title": details.get("title", ""),
        "author": details.get("author", ""),
        "playability_status": status,
        "members_only": members_only,
    }


async def _comments(ctx: SiteContext, params: dict) -> dict:
    video_id = str(_param(params, "video_id", "id", required=True, action="comments"))
    await _open(ctx, f"{BASE}/watch?v={quote(video_id)}")
    key, context = await _yt_context(ctx)
    headers = await _sapisid_header(ctx)

    async def _next(body: dict) -> dict:
        payload = await ctx.same_origin_fetch(
            f"{BASE}/youtubei/v1/next?key={quote(key)}&prettyPrint=false",
            method="POST",
            body={"context": context, **body},
            headers=headers,
        )
        data = payload.get("data")
        return data if isinstance(data, dict) else {}

    first = await _next({"videoId": video_id})
    token = find_continuation(first, "comments-section")
    merged = parse_comments(first)
    if token:
        second = await _next({"videoId": video_id, "continuation": token})
        seen = {(c.get("author"), c.get("text")) for c in merged}
        for comment in parse_comments(second):
            if (comment.get("author"), comment.get("text")) not in seen:
                merged.append(comment)
    return {"video_id": video_id, "comments": merged}


async def _subtitle(ctx: SiteContext, params: dict) -> dict:
    video_id = str(_param(params, "video_id", "id", required=True, action="subtitle"))
    await _open(ctx, f"{BASE}/watch?v={quote(video_id)}")
    await ctx.evaluate(
        "(() => { try { const p = document.querySelector('#movie_player');"
        " if (p && p.loadModule) p.loadModule('captions'); } catch (e) {} return true; })()"
    )
    # The captions module loads asynchronously; poll resource entries
    # with a bounded wait until a pot= URL for this video appears.
    pot_url = None
    deadline = time.monotonic() + 30.0
    polls = 0
    while True:
        resources = await ctx.evaluate(
            "performance.getEntriesByType('resource').map(e => e.name)"
        )
        pot_url = pick_pot_url(resources if isinstance(resources, list) else [], video_id)
        if pot_url:
            break
        polls += 1
        if polls >= 200 or time.monotonic() >= deadline:
            break
        await asyncio.sleep(ctx.poll_interval)
    if not pot_url:
        return {"video_id": video_id, "available": False, "lines": []}
    payload = await ctx.same_origin_fetch(pot_url + "&fmt=json3")
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    lines = []
    for event in data.get("events") or []:
        if not isinstance(event, dict):
            continue
        segs = event.get("segs") or []
        text = "".join(str(s.get("utf8", "")) for s in segs if isinstance(s, dict)).strip()
        if text:
            lines.append(
                {
                    "start_ms": event.get("tStartMs"),
                    "duration_ms": event.get("dDurationMs"),
                    "text": text,
                }
            )
    return {"video_id": video_id, "available": True, "lines": lines}


def _p(**kw: Any) -> dict:
    required = kw.pop("required", [])
    return {"type": "object", "properties": {n: {"type": t} for n, t in kw.items()}, "required": required}


YOUTUBE_ADAPTER = SiteAdapter(
    name="youtube",
    network_policy="overseas_proxy",
    description="YouTube 登录态检索与字幕截获（只读；下载交 yt-dlp）",
    base_url=BASE,
    actions=(
        ActionDef("status", level="read", description="LOGGED_IN 验活", handler=_status),
        ActionDef("home", level="read", description="首页推荐流", handler=_home),
        ActionDef("subscriptions", level="read", description="订阅频道列表", handler=_subscriptions),
        ActionDef("history", level="read", description="观看历史（SAPISIDHASH）", handler=_history),
        ActionDef("playlist", level="read", description="播放列表（含 WL）", params_schema=_p(list_id="string"), handler=_playlist),
        ActionDef("search", level="read", description="条件搜索与续页", params_schema=_p(q="string", keyword="string", sp="string", type="string", sort="string", continuation="string"), handler=_search),
        ActionDef("channel", level="read", description="频道主页（resolve_url+browse）", params_schema=_p(handle="string", required=["handle"]), handler=_channel),
        ActionDef("video", level="read", description="轻量视频元数据（不触发播放）", params_schema=_p(video_id="string", required=["video_id"]), handler=_video),
        ActionDef("comments", level="read", description="只读评论（continuation）", params_schema=_p(video_id="string", required=["video_id"]), handler=_comments),
        ActionDef("subtitle", level="read", description="截获 pot= 字幕并校验 v", params_schema=_p(video_id="string", required=["video_id"]), handler=_subtitle),
    ),
)
