"""Linux.do (Discourse) site adapter (t0383).

Every entry waits out the Cloudflare challenge through the shared
``wait_for``-style polling (never in-page timers that navigation
would destroy) and aborts on 429/turnstile signals.  Writes default
to awaiting confirmation; the CSRF POST only fires on publish.
"""

from __future__ import annotations

from typing import Any

from .errors import SiteError
from .registry import ActionDef, SiteAdapter
from .runtime import SiteContext

BASE = "https://linux.do"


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
    await ctx.wait_for_host("linux.do")
    await ctx.wait_cloudflare_clear(timeout_ms=30000)
    # CF auto-redirects reload the document; wait for a settled DOM
    # before any fetch/evaluate touches the page context.
    try:
        await ctx.wait_for_expression(
            "document.readyState === 'complete' && location.hostname.includes('linux.do')",
            timeout_ms=15000,
        )
    except Exception:  # noqa: BLE001 - settled-wait is best-effort; fetch still verifies
        pass
    await ctx.assert_no_risk()


async def _fetch(ctx: SiteContext, path: str, *, method: str = "GET", body: Any = None, headers: dict[str, str] | None = None) -> dict:
    payload = await ctx.same_origin_fetch(
        f"{BASE}{path}", method=method, body=body, headers=headers or {}
    )
    if payload.get("status") == 429:
        raise ctx.risk_error(
            "rate_limited", f"linux.do {method} {path} returned HTTP 429"
        )
    if isinstance(payload.get("status"), int) and payload["status"] >= 400:
        raise ctx.risk_error(
            f"http_{payload['status']}_risk",
            f"linux.do {method} {path} returned HTTP {payload['status']}",
        )
    if payload.get("non_json"):
        raise ctx.risk_error(
            f"http_{payload.get('status')}_risk",
            f"linux.do {method} {path} returned a non-JSON risk response (HTTP {payload.get('status')})",
        )
    if payload.get("empty"):
        raise SiteError(
            "empty_response", f"linux.do empty response at {path}", details={"path": path}
        )
    data = payload.get("data")
    return data if isinstance(data, dict) else {"data": data}


async def _status(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx)
    data = await _fetch(ctx, "/session/current.json")
    user = data.get("current_user") or {}
    return {
        "logged_in": bool(user.get("id")),
        "id": user.get("id"),
        "username": user.get("username", ""),
        "trust_level": user.get("trust_level"),
    }


def _topic_summary(topic: dict) -> dict[str, Any]:
    return {
        "id": topic.get("id"),
        "title": topic.get("title", ""),
        "slug": topic.get("slug", ""),
        "posts_count": topic.get("posts_count"),
        "views": topic.get("views"),
        "last_posted_at": topic.get("last_posted_at", ""),
    }


async def _search(ctx: SiteContext, params: dict) -> dict:
    query = str(_param(params, "q", "keyword", required=True, action="search"))
    from urllib.parse import quote

    await _open(ctx)
    data = await _fetch(ctx, f"/search.json?q={quote(query)}")
    return {
        "topics": [_topic_summary(t) for t in data.get("topics") or [] if isinstance(t, dict)],
        "posts": [
            {"id": p.get("id"), "topic_id": p.get("topic_id"), "blurb": str(p.get("blurb", ""))[:200]}
            for p in data.get("posts") or []
            if isinstance(p, dict)
        ],
    }


async def _topics(ctx: SiteContext, params: dict) -> dict:
    kind = str(params.get("type", "latest"))
    if kind not in ("latest", "hot", "top"):
        raise SiteError("invalid_params", f"topics type must be latest|hot|top, got {kind!r}")
    await _open(ctx)
    path = f"/{kind}.json?per_page=30"
    if kind == "top":
        period = str(params.get("period", "daily"))
        if period not in ("daily", "weekly", "monthly", "quarterly", "yearly", "all"):
            raise SiteError("invalid_params", f"invalid period {period!r}")
        path += f"&period={period}"
    data = await _fetch(ctx, path)
    return {"type": kind, "topics": [_topic_summary(t) for t in data.get("topic_list", {}).get("topics") or [] if isinstance(t, dict)]}


async def _categories(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx)
    path = "/categories.json"
    if params.get("parent_category_id"):
        path += f"?parent_category_id={params['parent_category_id']}"
    data = await _fetch(ctx, path)
    return {
        "categories": [
            {"id": c.get("id"), "name": c.get("name", ""), "slug": c.get("slug", "")}
            for c in data.get("category_list", {}).get("categories") or []
            if isinstance(c, dict)
        ]
    }


async def _tags(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx)
    data = await _fetch(ctx, "/tags.json")
    return {
        "tags": [
            {"id": t.get("id"), "name": t.get("name", "")}
            for t in data.get("tags") or []
            if isinstance(t, dict)
        ]
    }


async def _topic(ctx: SiteContext, params: dict) -> dict:
    topic_id = _param(params, "topic_id", "id", required=True, action="topic")
    await _open(ctx, f"{BASE}/t/{topic_id}")
    path = f"/t/{topic_id}.json"
    if params.get("raw"):
        path += "?include_raw=true"
    data = await _fetch(ctx, path)
    posts = ((data.get("post_stream") or {}).get("posts") or [])
    return {
        "id": data.get("id"),
        "title": data.get("title", ""),
        "posts": [
            {
                "post_number": p.get("post_number"),
                "username": p.get("username", ""),
                "raw": p.get("raw", "") if params.get("raw") else None,
                "cooked": str(p.get("cooked", ""))[:500] if not params.get("raw") else None,
            }
            for p in posts
            if isinstance(p, dict)
        ],
    }


async def _user_topics(ctx: SiteContext, params: dict) -> dict:
    username = str(_param(params, "username", required=True, action="user-topics"))
    await _open(ctx)
    data = await _fetch(ctx, f"/topics/created-by/{username}.json")
    topics = ((data.get("topic_list") or {}).get("topics") or [])
    return {"username": username, "topics": [_topic_summary(t) for t in topics if isinstance(t, dict)]}


async def _user_replies(ctx: SiteContext, params: dict) -> dict:
    username = str(_param(params, "username", required=True, action="user-replies"))
    await _open(ctx)
    data = await _fetch(ctx, f"/user_actions.json?username={username}&filter=5&offset=0&limit=20")
    return {
        "username": username,
        "actions": [
            {"post_id": a.get("post_id"), "topic_id": a.get("topic_id"), "excerpt": str(a.get("excerpt", ""))[:200]}
            for a in data.get("user_actions") or []
            if isinstance(a, dict)
        ],
    }


async def _login(ctx: SiteContext, params: dict) -> dict:
    alias = str(
        _param(params, "credential_alias", "alias", required=True, action="login")
    )
    credential = ctx.credential(alias)
    await _open(ctx, f"{BASE}/login")
    turnstile_present = bool(
        await ctx.evaluate(
            "!!document.querySelector('script[src*=\"challenges.cloudflare.com\"],"
            " .cf-turnstile, iframe[src*=\"challenges.cloudflare.com\"]')"
        )
    )
    if turnstile_present:
        raise ctx.risk_error(
            "turnstile", "linux.do login requires human Turnstile; refusing to bypass"
        )
    user_ref = await ctx.locate_ref(attr_contains=("placeholder", "用户名")) or await ctx.locate_ref(
        attr_contains=("id", "login-account-name")
    )
    pass_ref = await ctx.locate_ref(attr_contains=("placeholder", "密码")) or await ctx.locate_ref(
        attr_contains=("id", "login-account-password")
    )
    if not user_ref or not pass_ref:
        raise SiteError("target_not_found", "linux.do login fields not found")
    await ctx.click_ref(user_ref)
    await ctx.input_ref(user_ref, credential.username)
    await ctx.click_ref(pass_ref)
    await ctx.input_ref(pass_ref, credential.password)
    ref = await ctx.locate_ref(text="登录", role="button") or await ctx.locate_ref(text="登录")
    if not ref:
        raise SiteError("target_not_found", "linux.do login button not found")
    await ctx.click_ref(ref)
    try:
        await ctx.wait_for_expression(
            "!!window.location.pathname.includes('/u/') || !!document.querySelector('[data-user-card], .current-user')",
            timeout_ms=15000,
        )
    except Exception:  # noqa: BLE001 - fall through to session verification
        pass
    data = await _fetch(ctx, "/session/current.json")
    user = data.get("current_user") or {}
    if not user.get("id"):
        raise SiteError("verification_failed", "linux.do login did not establish a session")
    return {"logged_in": True, "username": user.get("username", "")}


async def _csrf_token(ctx: SiteContext) -> str:
    token = await ctx.evaluate(
        "(() => { const m = document.querySelector('meta[name=\"csrf-token\"]');"
        " return m ? (m.getAttribute('content') || '') : ''; })()"
    )
    if token:
        return str(token)
    data = await _fetch(ctx, "/session/csrf.json")
    return str(data.get("csrf", "") or "")


async def _create_topic(ctx: SiteContext, params: dict) -> dict:
    if ctx.publish and not ctx.confirm:
        raise SiteError(
            "confirmation_required",
            "publishing requires --publish --confirm",
            details={"action": "create-topic", "missing": "confirm"},
        )
    title = str(_param(params, "title", required=True, action="create-topic"))
    raw = str(_param(params, "raw", "content", required=True, action="create-topic"))
    if not ctx.publish:
        return {"state": "awaiting_confirmation", "title": title}
    await _open(ctx)
    token = await _csrf_token(ctx)
    body: dict[str, Any] = {"title": title, "raw": raw}
    if params.get("category_id"):
        body["category"] = params["category_id"]
    if params.get("tags"):
        body["tags"] = params["tags"]
    data = await _fetch(
        ctx,
        "/posts.json",
        method="POST",
        body=body,
        headers={
            "Content-Type": "application/json",
            "X-CSRF-Token": token,
            "X-Requested-With": "XMLHttpRequest",
        },
    )
    post = data.get("post") or data
    if not (post.get("id") or post.get("topic_id")):
        raise SiteError("verification_failed", "create-topic response carried no post id")
    return {"state": "published", "topic_id": data.get("topic_id") or post.get("topic_id"), "post_id": post.get("id")}


async def _reply(ctx: SiteContext, params: dict) -> dict:
    if ctx.publish and not ctx.confirm:
        raise SiteError(
            "confirmation_required",
            "publishing requires --publish --confirm",
            details={"action": "reply", "missing": "confirm"},
        )
    topic_id = _param(params, "topic_id", "id", required=True, action="reply")
    raw = str(_param(params, "raw", "content", required=True, action="reply"))
    if not ctx.publish:
        return {"state": "awaiting_confirmation", "topic_id": topic_id}
    await _open(ctx, f"{BASE}/t/{topic_id}")
    token = await _csrf_token(ctx)
    body: dict[str, Any] = {"topic_id": topic_id, "raw": raw}
    if params.get("reply_to_post_number"):
        body["reply_to_post_number"] = params["reply_to_post_number"]
    data = await _fetch(
        ctx,
        "/posts.json",
        method="POST",
        body=body,
        headers={
            "Content-Type": "application/json",
            "X-CSRF-Token": token,
            "X-Requested-With": "XMLHttpRequest",
        },
    )
    post = data.get("post") or data
    if not post.get("id"):
        raise SiteError("verification_failed", "reply response carried no post id")
    return {"state": "published", "topic_id": topic_id, "post_id": post.get("id")}


def _p(**kw: Any) -> dict:
    required = kw.pop("required", [])
    return {"type": "object", "properties": {n: {"type": t} for n, t in kw.items()}, "required": required}


LINUX_DO_ADAPTER = SiteAdapter(
    name="linux_do",
    network_policy="overseas_proxy",
    description="Linux.do Discourse 搜索/话题/发帖回帖",
    base_url=BASE,
    actions=(
        ActionDef("status", level="read", description="当前登录用户验活", handler=_status),
        ActionDef("search", level="read", description="站内搜索", params_schema=_p(q="string", keyword="string"), handler=_search),
        ActionDef("topics", level="read", description="话题流 latest/hot/top", params_schema=_p(type="string", period="string"), handler=_topics),
        ActionDef("categories", level="read", description="分类列表", params_schema=_p(parent_category_id="integer"), handler=_categories),
        ActionDef("tags", level="read", description="标签列表", handler=_tags),
        ActionDef("topic", level="read", description="帖子详情（可取 Markdown 原文）", params_schema=_p(topic_id="integer", raw="boolean", required=["topic_id"]), handler=_topic),
        ActionDef("user-topics", level="read", description="用户发帖", params_schema=_p(username="string", required=["username"]), handler=_user_topics),
        ActionDef("user-replies", level="read", description="用户回帖", params_schema=_p(username="string", required=["username"]), handler=_user_replies),
        ActionDef("login", level="auth", description="凭据登录（遇 Turnstile 熔断，别名必填）", params_schema=_p(credential_alias="string", alias="string", required=["credential_alias"]), handler=_login),
        ActionDef("create-topic", level="draft", description="发新帖（默认待确认）", params_schema=_p(title="string", raw="string", content="string", category_id="integer", tags="array", required=["title", "raw"]), handler=_create_topic),
        ActionDef("reply", level="draft", description="回帖（默认待确认）", params_schema=_p(topic_id="integer", raw="string", content="string", reply_to_post_number="integer", required=["topic_id", "raw"]), handler=_reply),
    ),
)
