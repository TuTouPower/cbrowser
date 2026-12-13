"""Zhihu site adapter (t0381).

All ids flow through the shared big-int-safe fetch (19-digit ids stay
strings).  ``paging.next`` cross-domain urls are rewritten to the
same-origin ``www.zhihu.com/api/v4`` form before reuse.  Risk codes
40362/40353 abort through the shared risk breaker.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any
from urllib.parse import quote, urlsplit, urlunsplit

from .errors import SiteError
from .registry import ActionDef, SiteAdapter
from .runtime import SiteContext

WWW = "https://www.zhihu.com"
ZHUANLAN = "https://zhuanlan.zhihu.com"


def rewrite_paging_next(url: str) -> str:
    """Rewrite ``api.zhihu.com`` paging urls to same-origin www form."""
    if not url:
        return url
    parts = urlsplit(url)
    if parts.hostname != "api.zhihu.com":
        return url
    path = parts.path or "/"
    if path.startswith("/api/"):
        path = path[len("/api"):]
    if not path.startswith("/v4/"):
        path = "/v4" + (path if path.startswith("/") else "/" + path)
    return urlunsplit(
        (parts.scheme or "https", "www.zhihu.com", "/api" + path, parts.query, parts.fragment)
    )


def filter_search_items(items: list[dict]) -> list[dict]:
    return [i for i in items or [] if isinstance(i, dict) and i.get("type") == "search_result"]


def _search_object(item: dict) -> dict[str, Any]:
    obj = item.get("object") or {}
    return {
        "type": obj.get("type", ""),
        "id": str(obj.get("id", "")),
        "title": obj.get("title", ""),
        "excerpt": obj.get("excerpt", ""),
        "author": (obj.get("author") or {}).get("name", ""),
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
    await ctx.wait_for_host(urlsplit(url).hostname)
    await ctx.wait_cloudflare_clear()
    await ctx.assert_no_risk()


async def _fetch(ctx: SiteContext, url: str) -> dict[str, Any]:
    payload = await ctx.same_origin_fetch(url)
    if payload.get("non_json"):
        raise SiteError(
            "non_json_response",
            f"non-JSON zhihu response at {url}",
            details={"url": url, "status": payload.get("status")},
        )
    if payload.get("empty"):
        raise SiteError(
            "empty_response", f"empty zhihu response at {url}", details={"url": url}
        )
    data = payload.get("data")
    if not isinstance(data, dict):
        return {"data": data}
    # Error-shaped bodies carry {"error": {"code": ..., "message": ...}}.
    error = data.get("error") if isinstance(data.get("error"), dict) else {}
    code = str(error.get("code", ""))
    message = str(error.get("message", ""))
    if code == "40362" or "40362" in message:
        raise ctx.risk_error("zhihu_40362", f"zhihu risk code 40362: {message}")
    if code == "40353" or payload.get("status") == 403:
        raise ctx.risk_error("login_wall", f"zhihu login wall ({code or payload.get('status')}): {message}")
    return data


async def _status(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx, WWW)
    data = await _fetch(ctx, f"{WWW}/api/v4/me?include=url_token")
    return {
        "logged_in": bool(data.get("id")),
        "id": str(data.get("id", "")),
        "url_token": data.get("url_token", ""),
        "name": data.get("name", ""),
    }


async def _search(ctx: SiteContext, params: dict) -> dict:
    keyword = str(_param(params, "q", "keyword", required=True, action="search"))
    await _open(ctx, WWW)
    data = await _fetch(
        ctx,
        f"{WWW}/api/v4/search_v3?t=general&q={quote(keyword)}&offset=0&limit=20",
    )
    items = filter_search_items(data.get("data") or [])
    return {"keyword": keyword, "items": [_search_object(i) for i in items]}


async def _hot(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx, WWW)
    data = await _fetch(ctx, f"{WWW}/api/v3/feed/topstory/hot-lists/total?limit=50")
    return {"items": data.get("data") or []}


async def _recommend(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx, WWW)
    data = await _fetch(
        ctx, f"{WWW}/api/v3/feed/topstory/recommend?limit=10&desktop=true"
    )
    return {"items": data.get("data") or []}


async def _question_answers(ctx: SiteContext, params: dict) -> dict:
    qid = str(_param(params, "qid", "question_id", "id", required=True, action="question-answers"))
    await _open(ctx, f"{WWW}/question/{qid}")
    data = await _fetch(
        ctx,
        f"{WWW}/api/v4/questions/{qid}/feeds?limit=20&offset=0&order=default&include=data[*].content,voteup_count,comment_count",
    )
    paging = data.get("paging") or {}
    return {
        "qid": qid,
        "answers": data.get("data") or [],
        "paging": {
            "is_end": paging.get("is_end"),
            "next": rewrite_paging_next(str(paging.get("next", ""))),
        },
    }


def _normalize_comment(comment: dict) -> dict[str, Any]:
    return {
        "id": str(comment.get("id", "")),
        "content": comment.get("content", ""),
        "like_count": comment.get("like_count"),
        "author": ((comment.get("author") or {}).get("name", "")),
        "child_comment_count": comment.get("child_comment_count", 0),
    }


async def _comments(ctx: SiteContext, params: dict) -> dict:
    obj_id = str(_param(params, "id", "aid", "article_id", required=True, action="comments"))
    obj_type = str(params.get("object_type", params.get("type", "answers")))
    if obj_type not in ("answers", "articles"):
        raise SiteError(
            "invalid_params",
            f"object_type must be answers|articles, got {obj_type!r}",
            details={"object_type": obj_type},
        )
    await _open(ctx, WWW)
    data = await _fetch(
        ctx,
        f"{WWW}/api/v4/comment_v5/{obj_type}/{obj_id}/root_comment?order_by=score&limit=20&offset=",
    )
    roots = [_normalize_comment(c) for c in data.get("data") or [] if isinstance(c, dict)]
    children: list[dict] = []
    if params.get("with_children"):
        for root in roots:
            if int(root.get("child_comment_count") or 0) > 0:
                child_data = await _fetch(
                    ctx,
                    f"{WWW}/api/v4/comment_v5/comment/{root['id']}/child_comment?limit=20&offset=0",
                )
                children.extend(
                    _normalize_comment(c)
                    for c in child_data.get("data") or []
                    if isinstance(c, dict)
                )
    return {"object_type": obj_type, "id": obj_id, "comments": roots, "children": children}


async def _answer(ctx: SiteContext, params: dict) -> dict:
    aid = str(_param(params, "aid", "id", required=True, action="answer"))
    await _open(ctx, f"{WWW}/answer/{aid}")
    data = await _fetch(
        ctx,
        f"{WWW}/api/v4/answers/{aid}?include=content,voteup_count,comment_count,author,question",
    )
    return {
        "id": str(data.get("id", aid)),
        "content": data.get("content", ""),
        "voteup_count": data.get("voteup_count"),
        "comment_count": data.get("comment_count"),
        "author": (data.get("author") or {}).get("name", ""),
        "question_id": str((data.get("question") or {}).get("id", "")),
    }


_ARTICLE_DOM_JS = """
(() => {
  const pick = (sel) => {
    const el = document.querySelector(sel);
    return el ? (el.innerText || '').trim() : '';
  };
  const images = [];
  for (const img of document.querySelectorAll('.Post-RichTextContainer img, .RichText img')) {
    const url = img.getAttribute('data-original') || img.getAttribute('data-actualsrc')
      || img.getAttribute('data-src') || img.getAttribute('src') || '';
    if (url) images.push(url);
  }
  return {
    title: pick('.Post-Title') || pick('h1.ContentItem-title'),
    author: pick('.AuthorInfo-name'),
    content: pick('.Post-RichTextContainer') || pick('.RichText'),
    images: images,
  };
})()
"""


async def _article(ctx: SiteContext, params: dict) -> dict:
    article_id = str(_param(params, "id", "article_id", required=True, action="article"))
    await _open(ctx, f"{ZHUANLAN}/p/{article_id}")
    result = await ctx.evaluate(_ARTICLE_DOM_JS)
    data = result if isinstance(result, dict) else {}
    return {
        "id": article_id,
        "title": data.get("title", ""),
        "author": data.get("author", ""),
        "content": data.get("content", ""),
        "images": data.get("images") or [],
    }


async def _member(ctx: SiteContext, params: dict) -> dict:
    slug = str(_param(params, "slug", "url_token", "id", required=True, action="member"))
    await _open(ctx, WWW)
    profile = await _fetch(ctx, f"{WWW}/api/v4/members/{quote(slug)}")
    content_type = params.get("content_type", params.get("type"))
    content: list = []
    if content_type in ("answers", "articles", "pins"):
        data = await _fetch(
            ctx, f"{WWW}/api/v4/members/{quote(slug)}/{content_type}?limit=20&offset=0"
        )
        content = data.get("data") or []
    return {"profile": profile, "content_type": content_type, "content": content}


async def _input_by(ctx: SiteContext, text: str, **criteria: Any) -> str:
    ref = await ctx.locate_ref(**criteria)
    if not ref:
        raise SiteError("target_not_found", f"input not found: {criteria}")
    await ctx.click_ref(ref)
    await ctx.input_ref(ref, text)
    return ref


async def _click_text(ctx: SiteContext, *texts: str) -> dict:
    for text in texts:
        for criteria in (
            {"text": text, "role": "button"},
            {"text": text, "tag": "button"},
            {"text": text},
        ):
            ref = await ctx.locate_ref(**criteria)
            if ref:
                return await ctx.click_ref(ref)
    raise SiteError("target_not_found", f"no clickable matches {texts}")


async def _write_article(ctx: SiteContext, params: dict) -> dict:
    # Confirmation gate before any editor side effect (f0006).
    if ctx.publish and not ctx.confirm:
        raise SiteError(
            "confirmation_required",
            "publishing an article requires --publish --confirm",
            details={"action": "write-article", "missing": "confirm"},
        )
    title = str(_param(params, "title", required=True, action="write-article"))
    content = str(_param(params, "content", required=True, action="write-article"))
    await _open(ctx, f"{ZHUANLAN}/write")
    await _input_by(ctx, title, attr_contains=("placeholder", "标题"))
    await _input_by(ctx, content, attr_contains=("contenteditable", "true"))
    if ctx.publish:
        await _click_text(ctx, "发布")
        try:
            await ctx.wait_for_expression(
                "location.pathname.includes('/p/')", timeout_ms=15000
            )
        except SiteError:
            raise SiteError(
                "verification_failed",
                "article publish clicked but article page was not reached",
            ) from None
        return {"state": "published", "title": title}
    # Editor auto-saves drafts; verify the saved marker before claiming it.
    try:
        await ctx.wait_for_expression(
            "document.body.innerText.includes('已保存')", timeout_ms=10000
        )
    except SiteError:
        raise SiteError(
            "verification_failed",
            "article draft auto-save could not be verified (已保存 marker absent)",
        ) from None
    return {"state": "draft", "title": title}


async def _click_entry_and_find_editor(ctx: SiteContext, *entry_texts: str) -> tuple[str, tuple | None]:
    """Click an editor entry and locate the editor it opened (f0011/f0014).

    The editor is identified by stable node identity diff
    (``backend_node_id``/signature, never positional snapshot refs):
    a textbox/contenteditable node whose identity did not exist before
    the click.  Returns ``(ref, identity)`` for the current snapshot.
    """
    from .runtime import node_identity

    before_ids = {
        ident
        for n in await ctx.snapshot_nodes()
        if (ident := node_identity(n)) is not None
    }
    clicked = False
    for text in entry_texts:
        ref = await ctx.locate_ref(text=text, role="button")
        if not ref:
            ref = await ctx.locate_ref(text=text)
        if ref:
            await ctx.click_ref(ref)
            clicked = True
            break
    if not clicked:
        raise SiteError(
            "target_not_found",
            f"editor entry not found: {entry_texts}; refusing to use another editor",
        )
    deadline = time.monotonic() + 10.0
    polls = 0
    while True:
        for node in await ctx.snapshot_nodes():
            ref = str(node.get("ref", ""))
            ident = node_identity(node)
            if not ref or ident is None or ident in before_ids:
                continue
            attrs = node.get("attrs") or {}
            if (
                node.get("role") == "textbox"
                or str(node.get("tag", "")).lower() == "textarea"
                or "contenteditable" in attrs
            ):
                return ref, ident
        polls += 1
        if polls >= 200 or time.monotonic() >= deadline:
            raise SiteError(
                "target_not_found",
                f"editor did not appear after clicking {entry_texts}",
            )
        await asyncio.sleep(ctx.poll_interval)


async def _verify_editor_closed(ctx: SiteContext, editor_identity: tuple | None) -> None:
    """Poll until the editor identity disappears (bounded wait, f0018)."""
    from .runtime import node_identity

    if editor_identity is None:
        raise SiteError(
            "verification_failed",
            "editor has no stable identity; submission cannot be verified",
        )
    deadline = time.monotonic() + 15.0
    polls = 0
    while True:
        ids = {
            ident
            for n in await ctx.snapshot_nodes()
            if (ident := node_identity(n)) is not None
        }
        if editor_identity not in ids:
            return
        polls += 1
        if polls >= 200 or time.monotonic() >= deadline:
            raise SiteError(
                "verification_failed",
                "editor is still open after submit; submission not verified",
            )
        await asyncio.sleep(ctx.poll_interval)


async def _write_answer(ctx: SiteContext, params: dict) -> dict:
    qid = str(_param(params, "qid", "question_id", required=True, action="write-answer"))
    content = str(_param(params, "content", "text", required=True, action="write-answer"))
    await _open(ctx, f"{WWW}/question/{qid}")
    editor_ref, editor_identity = await _click_entry_and_find_editor(ctx, "写回答")
    await ctx.click_ref(editor_ref)
    await ctx.input_ref(editor_ref, content)
    await _click_text(ctx, "发布回答", "发布")
    await _verify_editor_closed(ctx, editor_identity)
    return {"state": "submitted", "qid": qid}


async def _comment(ctx: SiteContext, params: dict) -> dict:
    obj_id = str(_param(params, "id", "aid", "article_id", required=True, action="comment"))
    content = str(_param(params, "content", "text", required=True, action="comment"))
    obj_type = str(params.get("object_type", params.get("type", "answers")))
    page = f"{WWW}/answer/{obj_id}" if obj_type == "answers" else f"{ZHUANLAN}/p/{obj_id}"
    await _open(ctx, page)
    pre_body = await ctx.full_body_text()
    editor_ref = await _input_by(ctx, content, role="textbox", exclude_text="搜索")
    editor_node = next(
        (n for n in ctx._cached_nodes if str(n.get("ref")) == editor_ref), None
    )
    await _click_text(ctx, "发送", "发布")
    if not await ctx.verify_text_submitted(content, pre_body, editor_node):
        raise SiteError(
            "verification_failed",
            "comment submission could not be verified after send",
        )
    return {"state": "submitted", "id": obj_id}


async def _pin(ctx: SiteContext, params: dict) -> dict:
    content = str(_param(params, "content", "text", required=True, action="pin"))
    await _open(ctx, WWW)
    editor_ref, editor_identity = await _click_entry_and_find_editor(ctx, "发想法")
    images = params.get("images") or []
    if isinstance(images, str):
        images = [images]
    sandbox_images = [await ctx.push_exchange_file(str(p)) for p in images]
    if sandbox_images:
        file_ref = await ctx.locate_ref(tag="input", attr_contains=("type", "file"))
        if not file_ref:
            raise SiteError(
                "target_not_found", "pin image file input not found"
            )
        await ctx.set_input_files(file_ref, sandbox_images)
    await ctx.click_ref(editor_ref)
    await ctx.input_ref(editor_ref, content)
    await _click_text(ctx, "发布想法", "发布")
    await _verify_editor_closed(ctx, editor_identity)
    return {"state": "submitted", "images": sandbox_images}


def _p(**kw: Any) -> dict:
    required = kw.pop("required", [])
    return {"type": "object", "properties": {n: {"type": t} for n, t in kw.items()}, "required": required}


ZHIHU_ADAPTER = SiteAdapter(
    name="zhihu",
    network_policy="domestic_direct",
    description="知乎搜索/热榜/问答/评论与专栏写作",
    base_url=WWW,
    actions=(
        ActionDef("status", level="read", description="/api/v4/me 登录验活", handler=_status),
        ActionDef("search", level="read", description="search_v3 搜索（过滤穿插卡）", params_schema=_p(q="string", keyword="string"), handler=_search),
        ActionDef("hot", level="read", description="热榜", handler=_hot),
        ActionDef("recommend", level="read", description="首页推荐流", handler=_recommend),
        ActionDef("question-answers", level="read", description="问题回答（/feeds，ID 保真）", params_schema=_p(qid="string", required=["qid"]), handler=_question_answers),
        ActionDef("comments", level="read", description="Comment v5 根评论与楼中楼", params_schema=_p(id="string", object_type="string", with_children="boolean", required=["id"]), handler=_comments),
        ActionDef("answer", level="read", description="单回答详情", params_schema=_p(aid="string", required=["aid"]), handler=_answer),
        ActionDef("article", level="read", description="专栏文章 DOM 提取", params_schema=_p(id="string", required=["id"]), handler=_article),
        ActionDef("member", level="read", description="用户主页与内容", params_schema=_p(slug="string", content_type="string", required=["slug"]), handler=_member),
        ActionDef("write-article", level="draft", description="写专栏文章（默认草稿）", params_schema=_p(title="string", content="string", required=["title", "content"]), handler=_write_article),
        ActionDef("write-answer", level="write", description="写回答（需 --confirm）", params_schema=_p(qid="string", content="string", required=["qid", "content"]), handler=_write_answer),
        ActionDef("comment", level="write", description="发表评论（需 --confirm）", params_schema=_p(id="string", content="string", object_type="string", required=["id", "content"]), handler=_comment),
        ActionDef("pin", level="write", description="发想法/配图（需 --confirm）", params_schema=_p(content="string", images="array", required=["content"]), handler=_pin),
    ),
)
