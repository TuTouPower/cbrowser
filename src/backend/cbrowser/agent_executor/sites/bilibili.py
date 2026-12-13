"""Bilibili site adapter (t0381, read-only).

Division of labour with ``yt-dlp`` is strict: no media download and no
comment/like write actions exist here.  WBI signing follows the public
mixin-key table; query spaces encode as ``%20`` (never ``+``).
"""

from __future__ import annotations

import hashlib
import re
import time
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

from .errors import SiteError
from .registry import ActionDef, SiteAdapter
from .runtime import SiteContext

API = "https://api.bilibili.com"
WWW = "https://www.bilibili.com"

MIXIN_KEY_ENC_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49,
    33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40,
    61, 26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11,
    36, 20, 34, 44, 52,
]

RISK_CODES = {-101, -111, -403, -352}


def get_mixin_key(img_key: str, sub_key: str) -> str:
    raw = img_key + sub_key
    if len(raw) < 64:
        raise SiteError(
            "cdp_error",
            f"wbi keys too short: need 64 chars total, got {len(raw)}",
        )
    return "".join(raw[i] for i in MIXIN_KEY_ENC_TAB)[:32]


def _clean_value(value: Any) -> str:
    return re.sub(r"[!'()*]", "", str(value))


def encode_query(params: dict[str, Any], *, clean: bool = False) -> str:
    """Sorted query string with %20 spaces; None values are skipped.

    The ``[!'()*]`` value cleaning is a WBI-signing rule only (f0007):
    unsigned requests must send the caller's values verbatim.
    """
    items = sorted(
        (str(k), _clean_value(v) if clean else str(v))
        for k, v in params.items()
        if v is not None
    )
    return urlencode(items, quote_via=quote)


def sign_wbi(
    params: dict[str, Any], img_key: str, sub_key: str, *, wts: int | None = None
) -> dict[str, Any]:
    """Return a signed copy of ``params`` (sorted keys, wts, w_rid)."""
    signed: dict[str, Any] = {k: v for k, v in params.items() if v is not None}
    signed["wts"] = int(time.time()) if wts is None else int(wts)
    query = encode_query(signed, clean=True)
    mixin = get_mixin_key(img_key, sub_key)
    signed["w_rid"] = hashlib.md5((query + mixin).encode("utf-8")).hexdigest()
    return signed


def wbi_keys_from_nav(data: dict[str, Any]) -> tuple[str, str]:
    wbi = ((data or {}).get("wbi_img") or {})
    def _stem(url: Any) -> str:
        name = urlsplit(str(url or "")).path.rsplit("/", 1)[-1]
        return name.rsplit(".", 1)[0]
    return _stem(wbi.get("img_url")), _stem(wbi.get("sub_url"))


def parse_view_rights(data: dict[str, Any]) -> dict[str, Any]:
    rights = (data or {}).get("rights") or {}
    return {
        "pay": bool(rights.get("pay")),
        "ugc_pay": bool(rights.get("ugc_pay") or rights.get("arc_pay")),
        "upower_exclusive": bool(
            rights.get("is_upower_exclusive") or (data or {}).get("is_upower_exclusive")
        ),
        "redirect_url": (data or {}).get("redirect_url"),
        "is_season_display": bool(rights.get("is_season_display")),
    }


async def _open_home(ctx: SiteContext) -> None:
    await ctx.open_page(WWW)
    await ctx.wait_for_host("bilibili.com")
    await ctx.wait_cloudflare_clear()
    await ctx.assert_no_risk()


async def _api(ctx: SiteContext, path: str, params: dict[str, Any] | None = None, *, signed: bool = False) -> dict[str, Any]:
    params = {k: v for k, v in (params or {}).items() if v is not None}
    if signed:
        nav = await _api(ctx, "/x/web-interface/nav")
        img_key, sub_key = wbi_keys_from_nav(nav)
        if not img_key or not sub_key:
            raise SiteError(
                "cdp_error", "bilibili WBI keys unavailable from nav response"
            )
        params = sign_wbi(params or {}, img_key, sub_key)
    query = encode_query(params or {})
    url = f"{API}{path}" + (f"?{query}" if query else "")
    payload = await ctx.same_origin_fetch(url)
    if payload.get("non_json"):
        raise ctx.risk_error(
            "bilibili_412", f"bilibili non-JSON response (HTTP 412 risk wall) at {path}"
        )
    if payload.get("empty"):
        raise SiteError(
            "empty_response", f"empty bilibili response at {path}", details={"url": url}
        )
    raw = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    code = raw.get("code")
    if code in RISK_CODES:
        raise ctx.risk_error(f"bilibili_{code}", f"bilibili risk code {code}: {raw.get('message', '')}")
    if code not in (None, 0):
        raise SiteError(
            "cdp_error",
            f"bilibili API error code={code} message={raw.get('message', '')}",
            details={"path": path, "code": code},
        )
    data = raw.get("data")
    return data if isinstance(data, dict) else {"data": data}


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


async def _status(ctx: SiteContext, params: dict) -> dict:
    await _open_home(ctx)
    nav = await _api(ctx, "/x/web-interface/nav")
    img_key, sub_key = wbi_keys_from_nav(nav)
    return {
        "is_login": bool(nav.get("isLogin")),
        "uname": nav.get("uname", ""),
        "mid": nav.get("mid"),
        "wbi_keys_present": bool(img_key and sub_key),
    }


def _normalize_search(items: list[dict]) -> list[dict[str, Any]]:
    out = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        out.append(
            {
                "bvid": item.get("bvid") or item.get("bv_id", ""),
                "title": re.sub(r"<[^>]+>", "", str(item.get("title", ""))),
                "author": item.get("author") or item.get("uname", ""),
                "mid": item.get("mid"),
                "duration": item.get("duration", ""),
                "url": item.get("arcurl") or "",
            }
        )
    return out


async def _search(ctx: SiteContext, params: dict) -> dict:
    keyword = str(_param(params, "q", "keyword", required=True, action="search"))
    search_type = str(params.get("type", "video"))
    page = params.get("page", 1)
    await _open_home(ctx)
    try:
        data = await _api(
            ctx,
            "/x/web-interface/search/type",
            {"search_type": search_type, "keyword": keyword, "page": page},
        )
    except Exception as exc:
        # Risk-wall errors (incl. -352/-403/412) fall back to the WBI search
        # endpoint exactly once; risk_error from the fallback propagates.
        from .errors import RiskBlockedError

        if not isinstance(exc, RiskBlockedError):
            raise
        data = await _api(
            ctx,
            "/x/web-interface/wbi/search/type",
            {"search_type": search_type, "keyword": keyword, "page": page},
            signed=True,
        )
    result = data.get("result") or []
    return {"keyword": keyword, "type": search_type, "items": _normalize_search(result)}


async def _popular(ctx: SiteContext, params: dict) -> dict:
    await _open_home(ctx)
    data = await _api(
        ctx,
        "/x/web-interface/popular",
        {"ps": params.get("ps", 20), "pn": params.get("pn", 1)},
    )
    return {"items": _normalize_search(data.get("list") or [])}


async def _ranking(ctx: SiteContext, params: dict) -> dict:
    await _open_home(ctx)
    data = await _api(
        ctx,
        "/x/web-interface/ranking/v2",
        {"rid": params.get("rid", 0), "type": params.get("type", "all")},
    )
    return {"items": _normalize_search(data.get("list") or [])}


async def _dynamic(ctx: SiteContext, params: dict) -> dict:
    await _open_home(ctx)
    dyn_id = _param(params, "id", "dynamic_id")
    mid = _param(params, "mid")
    if dyn_id:
        data = await _api(ctx, "/x/polymer/web-dynamic/v1/detail", {"id": dyn_id})
    elif mid:
        data = await _api(ctx, "/x/polymer/web-dynamic/v1/feed/space", {"host_mid": mid})
    else:
        data = await _api(ctx, "/x/polymer/web-dynamic/v1/feed/all", {"type": params.get("type", "all")})
    return {"items": data.get("items") or [], "offset": data.get("offset")}


async def _history(ctx: SiteContext, params: dict) -> dict:
    await _open_home(ctx)
    data = await _api(
        ctx,
        "/x/web-interface/history/cursor",
        {"ps": params.get("ps", 20), "type": params.get("type", "archive")},
    )
    return {
        "items": (data.get("list") or []),
        "cursor": data.get("cursor"),
    }


async def _view_data(ctx: SiteContext, bvid: str) -> dict:
    return await _api(ctx, "/x/web-interface/view", {"bvid": bvid})


async def _view(ctx: SiteContext, params: dict) -> dict:
    bvid = str(_param(params, "bvid", required=True, action="view"))
    await _open_home(ctx)
    data = await _view_data(ctx, bvid)
    return {
        "bvid": data.get("bvid", bvid),
        "aid": str(data.get("aid", "")),
        "cid": data.get("cid"),
        "title": data.get("title", ""),
        "owner": {
            "mid": (data.get("owner") or {}).get("mid"),
            "name": (data.get("owner") or {}).get("name", ""),
        },
        "stat": data.get("stat") or {},
        "pages": [
            {"cid": p.get("cid"), "page": p.get("page"), "part": p.get("part", "")}
            for p in data.get("pages") or []
        ],
        "rights": parse_view_rights(data),
    }


async def _resolve_aid(ctx: SiteContext, params: dict) -> str:
    if params.get("aid"):
        return str(params["aid"])
    bvid = _param(params, "bvid", required=True, action="comments")
    data = await _view_data(ctx, str(bvid))
    return str(data.get("aid", ""))


async def _comments(ctx: SiteContext, params: dict) -> dict:
    await _open_home(ctx)
    aid = await _resolve_aid(ctx, params)
    root = _param(params, "root", "rpid")
    if root:
        data = await _api(
            ctx,
            "/x/v2/reply/reply",
            {"type": 1, "oid": aid, "root": root, "pn": params.get("pn", 1), "ps": params.get("ps", 20)},
        )
        replies = data.get("replies") or []
    else:
        data = await _api(
            ctx,
            "/x/v2/reply",
            {"type": 1, "oid": aid, "sort": params.get("sort", 2), "ps": params.get("ps", 20), "pn": params.get("pn", 1)},
        )
        replies = data.get("replies") or []
    return {
        "aid": aid,
        "comments": [
            {
                "rpid": str(r.get("rpid", "")),
                "content": ((r.get("content") or {}).get("message", "")),
                "like": r.get("like"),
                "uname": ((r.get("member") or {}).get("uname", "")),
                "child_count": r.get("rcount", 0),
            }
            for r in replies
            if isinstance(r, dict)
        ],
    }


async def _subtitle(ctx: SiteContext, params: dict) -> dict:
    bvid = str(_param(params, "bvid", required=True, action="subtitle"))
    await _open_home(ctx)
    view = await _view_data(ctx, bvid)
    if view.get("cid") is None:
        raise SiteError(
            "invalid_params",
            f"view for bvid {bvid!r} returned no cid; cannot request subtitles",
            details={"bvid": bvid},
        )
    data = await _api(
        ctx, "/x/player/wbi/v2", {"bvid": bvid, "cid": view.get("cid")}, signed=True
    )
    subtitles = ((data.get("subtitle") or {}).get("subtitles") or [])
    if not subtitles and data.get("need_login_subtitle"):
        raise SiteError(
            "cdp_error", "bilibili subtitle requires login (need_login_subtitle=true)"
        )
    chosen = subtitles[0] if subtitles else {}
    if params.get("index"):
        idx = int(params["index"])  # type: ignore[arg-type]
        if 0 <= idx < len(subtitles):
            chosen = subtitles[idx]
    url = str(chosen.get("subtitle_url", ""))
    if url.startswith("//"):
        url = "https:" + url
    lines: list[dict] = []
    if url:
        payload = await ctx.same_origin_fetch(url)
        body = ((payload.get("data") or {}).get("body") or [])
        lines = [
            {"from": ln.get("from"), "to": ln.get("to"), "content": ln.get("content", "")}
            for ln in body
            if isinstance(ln, dict)
        ]
    return {
        "bvid": bvid,
        "cid": view.get("cid"),
        "lang": chosen.get("lan", ""),
        "available": [s.get("lan", "") for s in subtitles],
        "lines": lines,
    }


async def _ai_summary(ctx: SiteContext, params: dict) -> dict:
    bvid = str(_param(params, "bvid", required=True, action="ai-summary"))
    await _open_home(ctx)
    view = await _view_data(ctx, bvid)
    if view.get("cid") is None:
        raise SiteError(
            "invalid_params",
            f"view for bvid {bvid!r} returned no cid; cannot request ai-summary",
            details={"bvid": bvid},
        )
    data = await _api(
        ctx,
        "/x/web-interface/view/conclusion/get",
        {
            "bvid": bvid,
            "cid": view.get("cid"),
            "up_mid": (view.get("owner") or {}).get("mid"),
        },
        signed=True,
    )
    return {"bvid": bvid, "summary": data.get("summary") or data, "outline": data.get("outline") or []}


async def _up_info(ctx: SiteContext, params: dict) -> dict:
    mid = _param(params, "mid", required=True, action="up-info")
    await _open_home(ctx)
    data = await _api(ctx, "/x/space/wbi/acc/info", {"mid": mid}, signed=True)
    return {"mid": str(mid), "name": data.get("name", ""), "fans": data.get("fans"), "sign": data.get("sign", "")}


async def _up_videos(ctx: SiteContext, params: dict) -> dict:
    mid = _param(params, "mid", required=True, action="up-videos")
    await _open_home(ctx)
    data = await _api(
        ctx,
        "/x/space/wbi/arc/search",
        {
            "mid": mid,
            "order": params.get("order", "pubdate"),
            "ps": params.get("ps", 30),
            "pn": params.get("pn", 1),
        },
        signed=True,
    )
    vlist = ((data.get("list") or {}).get("vlist") or [])
    return {"mid": str(mid), "items": _normalize_search(vlist), "count": (data.get("page") or {}).get("count")}


async def _favorites(ctx: SiteContext, params: dict) -> dict:
    await _open_home(ctx)
    media_id = _param(params, "media_id", "fid")
    if media_id:
        data = await _api(
            ctx,
            "/x/v3/fav/resource/list",
            {"media_id": media_id, "pn": params.get("pn", 1), "ps": params.get("ps", 20)},
        )
        return {"media_id": str(media_id), "items": data.get("medias") or [], "info": data.get("info") or {}}
    mid = _param(params, "mid", "up_mid", required=True, action="favorites")
    data = await _api(ctx, "/x/v3/fav/folder/created/list-all", {"up_mid": mid})
    return {"folders": data.get("list") or []}


def _p(**kw: Any) -> dict:
    required = kw.pop("required", [])
    return {"type": "object", "properties": {n: {"type": t} for n, t in kw.items()}, "required": required}


BILIBILI_ADAPTER = SiteAdapter(
    name="bilibili",
    network_policy="domestic_direct",
    description="哔哩哔哩检索与信息获取（只读；下载交 yt-dlp，无发评论/点赞）",
    base_url=WWW,
    actions=(
        ActionDef("status", level="read", description="nav 验活与 WBI 密钥提取", handler=_status),
        ActionDef("search", level="read", description="站内搜索（风控自动切 WBI）", params_schema=_p(q="string", keyword="string", type="string", page="integer"), handler=_search),
        ActionDef("popular", level="read", description="全站热门", params_schema=_p(ps="integer", pn="integer"), handler=_popular),
        ActionDef("ranking", level="read", description="分区排行榜", params_schema=_p(rid="integer", type="string"), handler=_ranking),
        ActionDef("dynamic", level="read", description="关注动态流/指定UP/单条详情", params_schema=_p(mid="integer", id="string", type="string"), handler=_dynamic),
        ActionDef("history", level="read", description="观看历史", params_schema=_p(ps="integer", type="string"), handler=_history),
        ActionDef("view", level="read", description="视频元数据与付费权益预检", params_schema=_p(bvid="string", required=["bvid"]), handler=_view),
        ActionDef("comments", level="read", description="顶层热评与楼中楼", params_schema=_p(bvid="string", aid="string", root="string", pn="integer", ps="integer", sort="integer"), handler=_comments),
        ActionDef("subtitle", level="read", description="WBI 字幕正文拉取", params_schema=_p(bvid="string", index="integer", required=["bvid"]), handler=_subtitle),
        ActionDef("ai-summary", level="read", description="官方 AI 总结", params_schema=_p(bvid="string", required=["bvid"]), handler=_ai_summary),
        ActionDef("up-info", level="read", description="UP 主资料（WBI）", params_schema=_p(mid="integer", required=["mid"]), handler=_up_info),
        ActionDef("up-videos", level="read", description="UP 主投稿（WBI）", params_schema=_p(mid="integer", order="string", ps="integer", pn="integer", required=["mid"]), handler=_up_videos),
        ActionDef("favorites", level="read", description="收藏夹列表与内容", params_schema=_p(mid="integer", media_id="integer", pn="integer", ps="integer"), handler=_favorites),
    ),
)
