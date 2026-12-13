"""Reddit site adapter (t0383, draft-only writes).

Red-line carried from the field manual: there is deliberately NO
final-submit action.  ``draft-post``/``draft-comment``/``draft-reply``
only ever click Save Draft-family controls and verify by reopening.
"""

from __future__ import annotations

import asyncio
import re
import time
from typing import Any
from urllib.parse import quote

from .errors import SiteError
from .registry import ActionDef, SiteAdapter
from .runtime import SiteContext, node_identity

BASE = "https://www.reddit.com"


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
    await ctx.wait_for_host("reddit.com")
    await ctx.wait_cloudflare_clear()
    await ctx.assert_no_risk()


async def _status(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx, BASE)
    try:
        await ctx.wait_for_expression(
            "!!document.querySelector('a[href$=\"/communities\"]')", timeout_ms=10000
        )
    except Exception:  # noqa: BLE001 - anonymous pages never render the account menu link
        pass
    # Only the account-menu /communities link identifies the logged-in
    # user; generic /user/ author links must never count as login proof.
    user = await ctx.evaluate(
        "(() => { const as = Array.from(document.querySelectorAll('a[href$=\"/communities\"]'));"
        " for (const a of as) { const m = (a.getAttribute('href') || '').match(/\\/user\\/([^\\/]+)\\/communities/);"
        " if (m) return m[1]; }"
        " return ''; })()"
    )
    username = str(user or "")
    return {"logged_in": bool(username), "username": username}


_SEARCH_JS_BY_TYPE = {
    "posts": """
(() => {
  const rows = [];
  for (const a of document.querySelectorAll('a[id^="search-post-title-"]')) {
    rows.push({title: (a.innerText || '').trim(), href: a.href});
  }
  return rows;
})()
""",
    "people": """
(() => {
  const rows = [];
  for (const a of document.querySelectorAll('a[href*="/user/"]')) {
    const name = (a.innerText || '').trim().split('\\n')[0];
    if (name) rows.push({title: name, href: a.href});
  }
  return rows;
})()
""",
    "communities": """
(() => {
  const rows = [];
  for (const a of document.querySelectorAll('a[href*="/r/"]')) {
    const name = (a.innerText || '').trim().split('\\n')[0];
    if (name && name.startsWith('r/')) rows.push({title: name, href: a.href});
  }
  return rows;
})()
""",
    "comments": """
(() => {
  const rows = [];
  for (const a of document.querySelectorAll('a[href*="/comments/"]')) {
    const name = (a.innerText || '').trim().slice(0, 300);
    if (name) rows.push({title: name, href: a.href});
  }
  return rows;
})()
""",
    "media": """
(() => {
  const rows = [];
  for (const a of document.querySelectorAll('a[id^="search-post-title-"], a[href*="/comments/"] img')) {
    const link = a.tagName === 'IMG' ? a.closest('a') : a;
    if (link) rows.push({title: (link.innerText || '').trim(), href: link.href});
  }
  return rows;
})()
""",
}
_SEARCH_JS_BY_TYPE["all"] = _SEARCH_JS_BY_TYPE["posts"]


async def _search(ctx: SiteContext, params: dict) -> dict:
    keyword = str(_param(params, "q", "keyword", required=True, action="search"))
    kind = str(params.get("type", "all"))
    if kind not in ("all", "posts", "communities", "media", "comments", "people"):
        raise SiteError("invalid_params", f"invalid search type {kind!r}")
    url = f"{BASE}/search/?q={quote(keyword)}&type={kind}"
    if params.get("sort"):
        url += f"&sort={quote(str(params['sort']))}"
    if params.get("time"):
        url += f"&t={quote(str(params['time']))}"
    await _open(ctx, url)
    _wait_selectors = {
        "posts": "a[id^=\"search-post-title-\"]",
        "all": "a[id^=\"search-post-title-\"]",
        "people": "a[href*=\"/user/\"]",
        "communities": "a[href*=\"/r/\"]",
        "comments": "a[href*=\"/comments/\"]",
        "media": "a[href*=\"/comments/\"]",
    }
    try:
        await ctx.wait_for_expression(
            f"document.querySelectorAll('{_wait_selectors[kind]}').length > 0",
            timeout_ms=15000,
        )
    except Exception:  # noqa: BLE001 - genuine empty results stay empty
        pass
    rows = await ctx.evaluate(_SEARCH_JS_BY_TYPE[kind])
    return {
        "keyword": keyword,
        "type": kind,
        "items": [
            {"title": str(r.get("title", "")), "url": str(r.get("href", ""))}
            for r in rows or []
            if isinstance(r, dict)
        ],
    }


_FEED_JS = """
(() => {
  const rows = [];
  for (const el of document.querySelectorAll('shreddit-post')) {
    rows.push({
      title: el.getAttribute('post-title') || '',
      permalink: el.getAttribute('permalink') || '',
    });
  }
  return rows;
})()
"""


async def _feed(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx, BASE)
    try:
        await ctx.wait_for_expression(
            "document.querySelectorAll('shreddit-post').length > 0", timeout_ms=15000
        )
    except Exception:  # noqa: BLE001 - genuine empty feed stays empty
        pass
    rows = await ctx.evaluate(_FEED_JS)
    return {
        "items": [
            {
                "title": str(r.get("title", "")),
                "url": f"{BASE}{r.get('permalink')}" if str(r.get("permalink", "")).startswith("/") else str(r.get("permalink", "")),
            }
            for r in rows or []
            if isinstance(r, dict)
        ]
    }


_POST_JS = """
(() => {
  const q = (sel) => {
    const el = document.querySelector(sel);
    return el ? (el.innerText || '').trim() : '';
  };
  const comments = [];
  for (const c of document.querySelectorAll('shreddit-comment-tree shreddit-comment')) {
    const clone = c.cloneNode(true);
    for (const nested of clone.querySelectorAll('shreddit-comment')) nested.remove();
    comments.push({
      thingid: c.getAttribute('thingid') || '',
      depth: Number(c.getAttribute('depth') || 0),
      permalink: c.getAttribute('permalink') || '',
      author: (((c.querySelector('[slot=\"commentauthorname\"]') || {}).innerText || '').trim()),
      text: (clone.innerText || '').trim().slice(0, 1000),
    });
  }
  return {
    title: q('h1') || document.title || '',
    community: (location.pathname.match(/\\/r\\/([^/]+)/) || [])[1] || '',
    comments: comments,
  };
})()
"""


def _post_url(params: dict) -> str:
    if params.get("url"):
        url = str(params["url"])
        return url if url.startswith("http") else f"{BASE}{url}"
    permalink = str(_param(params, "permalink", required=True, action="post"))
    return permalink if permalink.startswith("http") else f"{BASE}{permalink}"


async def _post(ctx: SiteContext, params: dict) -> dict:
    url = _post_url(params)
    await _open(ctx, url)
    try:
        await ctx.wait_for_expression(
            "document.querySelectorAll('shreddit-comment').length > 0", timeout_ms=15000
        )
    except Exception:  # noqa: BLE001 - post with zero comments stays empty
        pass
    data = await ctx.evaluate(_POST_JS)
    data = data if isinstance(data, dict) else {}
    comments = []
    for c in data.get("comments") or []:
        if not isinstance(c, dict):
            continue
        comments.append(
            {
                "thingid": str(c.get("thingid", "")),
                "depth": int(c.get("depth") or 0),
                "permalink": str(c.get("permalink", "")),
                "author": str(c.get("author", "")),
                "text": str(c.get("text", "")),
            }
        )
    return {"url": url, "title": str(data.get("title", "")), "community": str(data.get("community", "")), "comments": _isolate_comment_texts(comments)}


def _isolate_comment_texts(comments: list[dict]) -> list[dict]:
    """Strip descendant comment texts from each parent (defense in depth).

    The page JS already clones each comment without nested ones; this
    Python pass additionally removes any remaining descendant text so
    parent bodies never contain child replies even when the JS
    isolation misses (e.g. markup drift).
    """
    out = []
    for index, comment in enumerate(comments):
        text = comment.get("text", "")
        for descendant in comments[index + 1:]:
            if descendant.get("depth", 0) <= comment.get("depth", 0):
                break
            child_text = descendant.get("text", "")
            if child_text and child_text in text:
                text = text.replace(child_text, "", 1)
        out.append({**comment, "text": text.strip()})
    return out


async def _locate_editor(ctx: SiteContext, *, before_nodes: list[dict]) -> dict:
    """Find the newly-appeared textbox/contenteditable after an entry click."""
    before_ids = {
        ident for n in before_nodes if (ident := node_identity(n)) is not None
    }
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
                return node
        polls += 1
        if polls >= 200 or time.monotonic() >= deadline:
            raise SiteError("target_not_found", "editor did not appear after entry click")
        await asyncio.sleep(ctx.poll_interval)


async def _click_exact(ctx: SiteContext, *texts: str) -> str:
    for text in texts:
        ref = await ctx.locate_ref(text=text, role="button")
        if not ref:
            ref = await ctx.locate_ref(text=text)
        if ref:
            await ctx.click_ref(ref)
            return ref
    raise SiteError("target_not_found", f"button not found: {texts}")


async def _click_fresh(ctx: SiteContext, locate: Any) -> str:
    """Locate+click with bounded re-locate on ref_stale (React churn)."""
    last_exc: Exception | None = None
    for _ in range(3):
        ref = await locate()
        if not ref:
            raise SiteError("target_not_found", "target not found for click")
        try:
            await ctx.click_ref(ref)
            return ref
        except SiteError as exc:
            if "ref_stale" not in exc.code and "ref_stale" not in exc.message and "signature changed" not in exc.message:
                raise
            last_exc = exc
    raise last_exc or SiteError("target_not_found", "target vanished during click retries")


async def _draft_post(ctx: SiteContext, params: dict) -> dict:
    community = str(_param(params, "community", required=True, action="draft-post"))
    if community.startswith("r/"):
        community = community[len("r/"):]
    community = community.strip("/")
    if not re.fullmatch(r"[A-Za-z0-9_]+", community):
        raise SiteError(
            "invalid_params",
            f"invalid community name {community!r}",
            details={"community": community},
        )
    title = str(_param(params, "title", required=True, action="draft-post"))
    body = str(_param(params, "body", "text", "content", required=True, action="draft-post"))
    await _open(ctx, f"{BASE}/r/{quote(community)}/submit/")
    try:
        await ctx.wait_for_expression(
            "!!document.querySelector('post-composer-title')", timeout_ms=20000
        )
    except Exception:  # noqa: BLE001 - locate below decides with a clear error
        pass
    # The real title input lives in the POST-COMPOSER-TITLE shadow
    # root: the AX snapshot exposes the host element, and focusing it
    # delegates into the shadow textarea for CDP text insertion.
    title_ref = None
    _title_deadline = time.monotonic() + 15.0
    while True:
        title_ref = (
            await ctx.locate_ref(tag="POST-COMPOSER-TITLE")
            or await ctx.locate_ref(attr_contains=("placeholder", "Title"))
            or await ctx.locate_ref(text="Title")
        )
        if title_ref or time.monotonic() >= _title_deadline:
            break
        await asyncio.sleep(ctx.poll_interval)
    if not title_ref:
        raise SiteError("target_not_found", "post title field not found")
    await _click_fresh(ctx, lambda: ctx.locate_ref(tag="POST-COMPOSER-TITLE"))
    # The shadow host itself is not DOM-focusable; after the real
    # mouse click lands on it, per-character CDP key events type into
    # the shadow textarea that received focus.
    for char in title:
        await ctx.press_key(char)
    body_ref = (
        await ctx.locate_ref(text="Post body text field", role="textbox")
        or await ctx.locate_ref(attr_contains=("contenteditable", "true"))
    )
    if not body_ref:
        raise SiteError("target_not_found", "post body editor not found")
    # Body editor: locate+click+input with stale-retry (typing into
    # the title re-renders the composer and replaces nodes).
    for _attempt in range(3):
        try:
            await ctx.click_ref(body_ref)
            await ctx.input_ref(body_ref, body)
            break
        except SiteError as exc:
            if _attempt == 2 or (
                "ref_stale" not in exc.code
                and "signature changed" not in exc.message
                and "detached" not in exc.message
            ):
                raise
            body_ref = await ctx.locate_ref(
                text="Post body text field", role="textbox"
            ) or await ctx.locate_ref(attr_contains=("contenteditable", "true"))
            if not body_ref:
                raise SiteError("target_not_found", "post body editor not found") from None
    button_ref = (
        await ctx.locate_ref(text="Update Draft", role="button")
        or await ctx.locate_ref(text="Save Draft", role="button")
        or await ctx.locate_ref(attr_contains=("id", "save-draft-button"))
    )
    if not button_ref:
        raise SiteError("target_not_found", "Save Draft button not found; refusing to touch submit")
    await _click_fresh(
        ctx,
        lambda: ctx.locate_ref(attr_contains=("id", "save-draft-button")),
    )
    # Verify: draft param in URL or the save host button flips its label.
    deadline = time.monotonic() + 15.0
    polls = 0
    while True:
        state = await ctx.evaluate(
            "(() => { const b = document.querySelector('#save-draft-button');"
            " return {url: location.href, btn: b ? (b.textContent || '').trim() : ''}; })()"
        )
        state = state if isinstance(state, dict) else {}
        current = str(state.get("url", ""))
        if "draft" in current or "Update Draft" in str(state.get("btn", "")):
            return {"state": "draft", "url": current, "community": community}
        polls += 1
        if polls >= 200 or time.monotonic() >= deadline:
            raise SiteError("verification_failed", "draft save could not be verified")
        await asyncio.sleep(ctx.poll_interval)


async def _verify_draft_saved(
    ctx: SiteContext, text: str, reopen: Any, editor_identity: Any = None
) -> None:
    """Wait for the editor to close, reopen it, and poll for the draft.

    Reopening is the persistence proof (f0019): an editor that never
    closed still contains the typed text in-page, which proves
    nothing about the save having landed.  The editor must first be
    observed closed (its stable identity gone), then reopened.
    """
    if editor_identity is not None:
        deadline = time.monotonic() + 10.0
        polls = 0
        while True:
            ids = {
                ident
                for n in await ctx.snapshot_nodes()
                if (ident := node_identity(n)) is not None
            }
            if editor_identity not in ids:
                break
            polls += 1
            if polls >= 200 or time.monotonic() >= deadline:
                raise SiteError(
                    "verification_failed",
                    "editor did not close after Save; draft persistence unverified",
                )
            await asyncio.sleep(ctx.poll_interval)
    await reopen()
    import json as _json

    deadline = time.monotonic() + 15.0
    polls = 0
    while True:
        shown = await ctx.evaluate(
            "(() => { const els = Array.from(document.querySelectorAll('textarea,[contenteditable=\"true\"]'));"
            " return els.some(e => (((e.value ?? e.innerText) || '').includes("
            + _json.dumps(text, ensure_ascii=False)
            + "))); })()"
        )
        if shown:
            return
        polls += 1
        if polls >= 200 or time.monotonic() >= deadline:
            raise SiteError(
                "verification_failed",
                "draft text could not be verified after Save",
            )
        await asyncio.sleep(ctx.poll_interval)


async def _draft_comment(ctx: SiteContext, params: dict) -> dict:
    url = _post_url(params)
    text = str(_param(params, "text", "content", required=True, action="draft-comment"))
    await _open(ctx, url)
    before = await ctx.snapshot_nodes()
    await _click_exact(ctx, "Join the conversation")
    editor = await _locate_editor(ctx, before_nodes=before)
    await ctx.click_ref(str(editor["ref"]))
    await ctx.input_ref(str(editor["ref"]), text)
    await _click_exact(ctx, "Cancel")
    await _click_exact(ctx, "Save")
    await _verify_draft_saved(
        ctx,
        text,
        reopen=lambda: _click_exact(ctx, "Join the conversation"),
        editor_identity=node_identity(editor),
    )
    return {"state": "draft", "url": url}


async def _draft_reply(ctx: SiteContext, params: dict) -> dict:
    url = _post_url(params)
    thingid = str(_param(params, "thingid", required=True, action="draft-reply"))
    author = str(_param(params, "author", required=True, action="draft-reply"))
    text = str(_param(params, "text", "content", required=True, action="draft-reply"))
    await _open(ctx, url)
    if not re.fullmatch(r"t[13]_[A-Za-z0-9]+", thingid):
        raise SiteError(
            "invalid_params",
            f"invalid thingid format {thingid!r} (expected t1_…/t3_…)",
            details={"thingid": thingid},
        )
    import json as _json

    found = await ctx.evaluate(
        "(() => { const c = document.querySelector('shreddit-comment[thingid="
        + _json.dumps(thingid)
        + "]'); if (!c) return null;"
        " const a = c.querySelector('[slot=\"commentauthorname\"]');"
        " return {author: a ? (a.innerText || '').trim() : '', permalink: c.getAttribute('permalink') || ''}; })()"
    )
    found = found if isinstance(found, dict) else {}
    if not found:
        raise SiteError(
            "target_not_found",
            f"parent comment {thingid!r} not found; refusing to reply elsewhere",
            details={"thingid": thingid},
        )
    if str(found.get("author", "")) != author:
        raise SiteError(
            "target_not_found",
            f"parent comment author mismatch: expected {author!r}, page shows {found.get('author')!r}",
            details={"thingid": thingid, "author": author},
        )
    before = await ctx.snapshot_nodes()
    reply_ref = _find_parent_reply_ref(before, thingid)
    if not reply_ref:
        raise SiteError(
            "target_not_found",
            f"Reply button for parent comment {thingid!r} not anchored; refusing to guess",
            details={"thingid": thingid},
        )
    await ctx.click_ref(reply_ref)
    editor = await _locate_editor(ctx, before_nodes=before)
    await ctx.click_ref(str(editor["ref"]))
    await ctx.input_ref(str(editor["ref"]), text)
    await _click_exact(ctx, "Cancel")
    await _click_exact(ctx, "Save")

    async def _reopen_reply() -> None:
        ref = _find_parent_reply_ref(await ctx.snapshot_nodes(), thingid)
        if not ref:
            raise SiteError(
                "target_not_found",
                f"Reply button for parent comment {thingid!r} not anchored on reopen",
                details={"thingid": thingid},
            )
        await ctx.click_ref(ref)

    await _verify_draft_saved(
        ctx, text, reopen=_reopen_reply, editor_identity=node_identity(editor)
    )
    return {"state": "draft", "url": url, "thingid": thingid}


def _find_parent_reply_ref(nodes: list[dict], thingid: str) -> str | None:
    """First Reply button after the thingid comment node, before the next comment."""

    def _is_comment_node(node: dict) -> bool:
        attrs = node.get("attrs") or {}
        return thingid in str(attrs.get("id", "")) or thingid in str(node.get("name", ""))

    start = next((i for i, n in enumerate(nodes) if _is_comment_node(n)), None)
    if start is None:
        return None
    for node in nodes[start + 1:]:
        attrs = node.get("attrs") or {}
        if str(attrs.get("id", "")).startswith(("t1_", "t3_")) and not _is_comment_node(node):
            break
        if str(node.get("name", "")) == "Reply" and (
            node.get("role") == "button" or str(node.get("tag", "")).lower() == "button"
        ):
            return str(node.get("ref", ""))
    return None


def _p(**kw: Any) -> dict:
    required = kw.pop("required", [])
    return {"type": "object", "properties": {n: {"type": t} for n, t in kw.items()}, "required": required}


REDDIT_ADAPTER = SiteAdapter(
    name="reddit",
    network_policy="overseas_proxy",
    description="Reddit 搜索/帖子评论树与仅草稿写操作（无最终提交）",
    base_url=BASE,
    actions=(
        ActionDef("status", level="read", description="登录态验活", handler=_status),
        ActionDef("search", level="read", description="站内搜索", params_schema=_p(q="string", keyword="string", type="string", sort="string", time="string"), handler=_search),
        ActionDef("feed", level="read", description="首页信息流", handler=_feed),
        ActionDef("post", level="read", description="帖子正文与评论树", params_schema=_p(url="string", permalink="string"), handler=_post),
        ActionDef("draft-post", level="draft", description="存帖子草稿（仅 Save Draft）", params_schema=_p(community="string", title="string", body="string", required=["community", "title", "body"]), handler=_draft_post),
        ActionDef("draft-comment", level="draft", description="存顶层评论草稿（Cancel→Save）", params_schema=_p(url="string", permalink="string", text="string", content="string", required=["text"]), handler=_draft_comment),
        ActionDef("draft-reply", level="draft", description="存楼中楼回复草稿（核对父评论）", params_schema=_p(url="string", permalink="string", thingid="string", author="string", text="string", content="string", required=["thingid", "text"]), handler=_draft_reply),
    ),
)
