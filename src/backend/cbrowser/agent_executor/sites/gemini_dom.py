"""DOM interaction, hydration, navigation, upload, download & delete helpers for Gemini Web (t0402)."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .errors import SiteError
from .gemini_probes import (
    GEMINI_HOME,
    _JS_ACCOUNT_PROBE,
    _JS_CHATS_PROBE,
    _JS_HYDRATION_STATE,
    _JS_MODES_PROBE,
    _JS_PLUS_MENU_ITEMS,
    _JS_SCROLL_CHATS,
    _JS_STATUS_PROBE,
    _JS_TURNS_PROBE,
    _JS_UPLOAD_PREVIEW,
    classify_chat_status,
    classify_gemini_error,
    extract_chat_id,
    looks_like_image,
)
from .runtime import SiteContext, find_ref_in

_UPLOAD_SELECTOR = 'input[type="file"][accept*="image/*"]'
_ABORT_HOSTS = {
    "accounts.google.com": "login_required",
    "consent.google.com": "consent_gate",
}
_IMAGE_CREATE_LABELS = ("制作图片", "Create images", "Create image", "Imagen")
_SEND_LABELS = ("发送", "Send message", "Send", "提交", "Submit")
_PLUS_LABELS = ("上传和工具", "Upload and tools", "Add files", "Open upload file menu")
_CONV_MORE_LABELS = ("对话操作菜单", "Conversation actions", "More options for")


def _sleep_step(ctx: SiteContext, floor: float = 0.25) -> float:
    return min(floor, max(0.02, ctx.poll_interval))


def _is_stale_exc(exc: Exception) -> bool:
    msg = str(exc).lower()
    return (
        "ref_stale" in msg
        or "stale" in msg
        or "not found in latest snapshot" in msg
    )


async def _retry_stale(fn: Callable[[], Awaitable[Any]], *, retries: int = 3) -> Any:
    """Retry transient snapshot ref staleness after Angular hydration/re-render."""
    for attempt in range(retries):
        try:
            return await fn()
        except Exception as exc:  # noqa: BLE001 - inspect stale ref error text
            if attempt + 1 < retries and _is_stale_exc(exc):
                await asyncio.sleep(0.25)
                continue
            raise


async def _click_located(
    ctx: SiteContext,
    locate_fn: Callable[[], Awaitable[str | None]],
    *,
    timeout: float = 5.0,
    error_message: str,
) -> None:
    """Poll until ``locate_fn`` finds a ref, then click with stale-ref re-lookup."""

    async def _find_and_click() -> bool:
        ref = await locate_fn()
        if not ref:
            return False
        await ctx.click_ref(ref)
        return True

    deadline = time.monotonic() + max(0.2, timeout)
    while True:
        if await _retry_stale(_find_and_click):
            return
        if time.monotonic() >= deadline:
            raise SiteError("target_not_found", error_message)
        await asyncio.sleep(_sleep_step(ctx, 0.3))


async def _detect_dom_control_hints(ctx: SiteContext, selector: str) -> tuple[str, ...]:
    """Read an element's ``aria-label`` and visible clean text for snapshot matching.

    Never returns ``data-test-id`` because ``refs.py:_DISPLAY_ATTR_KEYS`` omits it
    from CDP snapshots.
    """
    val = await ctx.evaluate(
        f"""(() => {{
            const el = document.querySelector({json.dumps(selector)});
            if (!el) return null;
            const c = el.cloneNode(true);
            c.querySelectorAll('mat-icon, .mat-icon, .cdk-visually-hidden').forEach((n) => n.remove());
            const al = (el.getAttribute('aria-label') || '').trim();
            const tx = (c.innerText || c.textContent || '').trim();
            return {{ aria_label: al, text: tx }};
        }})()"""
    )
    if not isinstance(val, dict):
        return ()
    hints: list[str] = []
    for key in ("aria_label", "text"):
        s = str(val.get(key) or "").strip()
        if s and s not in hints:
            hints.append(s)
    return tuple(hints)


def _match_button_in_snap(
    snap: list[dict[str, Any]],
    *,
    hints: tuple[str, ...] = (),
    role: str | None = "button",
    tag: str | None = None,
) -> str | None:
    for hint in hints:
        if not hint:
            continue
        ref = (
            find_ref_in(snap, text=hint, role=role, tag=tag)
            or find_ref_in(snap, attr_contains=("aria-label", hint), role=role, tag=tag)
        )
        if ref:
            return ref
    return None


async def _locate_button(
    ctx: SiteContext,
    *,
    nodes: list[dict[str, Any]] | None = None,
    dom_selector: str | None = None,
    labels: tuple[str, ...] = (),
) -> str | None:
    """Locate an interactive button ref via DOM aria-label/text hints or fallbacks."""
    snap = nodes if nodes is not None else await ctx.snapshot_nodes()
    ctx._cached_nodes = snap
    if dom_selector:
        dom_hints = await _detect_dom_control_hints(ctx, dom_selector)
        if ref := _match_button_in_snap(snap, hints=dom_hints, role="button"):
            return ref
    return _match_button_in_snap(snap, hints=labels, role="button")


async def _navigate_for_ready(
    ctx: SiteContext, *, target_url: str | None, force_reload: bool, navigate_if_away: bool
) -> None:
    """Land the active page on the requested Gemini URL (or home when away)."""
    if target_url:
        current = str(await ctx.evaluate("location.href") or "")
        if force_reload or current != target_url:
            await ctx.open_page(target_url)
    elif navigate_if_away:
        await ctx.ensure_target()
        current = str(await ctx.evaluate("location.href") or "")
        host = (urlsplit(current).hostname or "").lower()
        if host in _ABORT_HOSTS:
            raise ctx.risk_error(_ABORT_HOSTS[host], f"landed on {host} wall")
        if not current or current == "about:blank" or not host.endswith("gemini.google.com"):
            await ctx.open_page(GEMINI_HOME)


async def _wait_for_composer(ctx: SiteContext, *, timeout_ms: int) -> None:
    """Wait for the Gemini host, composer hydration, and risk-wall clearance."""
    await ctx.wait_for_host("gemini.google.com", timeout_ms=timeout_ms, abort_hosts=_ABORT_HOSTS)
    await ctx.wait_for_expression(
        "document.readyState !== 'loading' && "
        "(!!document.querySelector('div.ql-editor[role=\"textbox\"]') || "
        "!!document.querySelector('a[href*=\"ServiceLogin\"]') || "
        "!!document.querySelector('.load-turn-error'))",
        timeout_ms=timeout_ms,
    )
    if settle := min(0.5, max(0.0, ctx.poll_interval)):
        await asyncio.sleep(settle)
    await ctx.assert_no_risk()


async def _ensure_gemini_ready(
    ctx: SiteContext,
    *,
    target_url: str | None = None,
    force_reload: bool = False,
    navigate_if_away: bool = True,
    timeout_ms: int = 20000,
) -> dict[str, Any]:
    """Adopt/open Gemini Web, verify login, wait hydration, and hydrate chat turns if ``/app/<id>``."""
    if not ctx.target_id and not getattr(ctx.session, "active_target_id", None):
        await ctx.adopt_by_url_contains("gemini.google.com")
    await _navigate_for_ready(ctx, target_url=target_url, force_reload=force_reload, navigate_if_away=navigate_if_away)
    await _wait_for_composer(ctx, timeout_ms=timeout_ms)

    acct = await ctx.evaluate(_JS_ACCOUNT_PROBE)
    if not isinstance(acct, dict) or not acct.get("logged_in"):
        raise ctx.risk_error(
            "login_required",
            "Google Gemini session is not logged in; human sign-in required",
        )
    target_cid = extract_chat_id(target_url)
    if target_cid and target_url and "/app/" in target_url:
        await wait_chat_hydrated(ctx, target_cid, timeout=min(15.0, timeout_ms / 1000.0))
    return acct


async def wait_chat_hydrated(
    ctx: SiteContext, cid: str, *, timeout: float = 15.0
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Wait until conversation ``cid`` loads turns, errors out, redirects, or settles empty.

    History fetches can lag several seconds behind the composer (sidebar
    spinner / loading animation visible, ``readyState`` still interactive).
    Polling stops early only on a settled document with nothing loading, so
    nonexistent conversations still fail fast while slow valid ones load.
    """
    deadline = time.monotonic() + max(0.5, timeout)
    status_info = await read_status(ctx)
    turns_probe = await read_turns(ctx)
    while True:
        turns = list(turns_probe.get("turns") or [])
        landed_url = str(turns_probe.get("url") or status_info.get("url") or "")
        if turns or status_info.get("state") != "idle" or extract_chat_id(landed_url) != cid:
            return status_info, turns_probe
        load_state = await ctx.evaluate(_JS_HYDRATION_STATE)
        if (
            isinstance(load_state, dict)
            and load_state.get("ready") == "complete"
            and not load_state.get("loading_visible")
        ):
            return status_info, turns_probe
        if time.monotonic() >= deadline:
            return status_info, turns_probe
        await asyncio.sleep(_sleep_step(ctx, 0.35))
        status_info = await read_status(ctx)
        turns_probe = await read_turns(ctx)


async def ensure_chat_target(
    ctx: SiteContext, cid: str, *, timeout_ms: int = 20000
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Navigate to ``/app/<cid>``, wait for hydration, and verify the landing.

    Raises ``target_not_found`` when Gemini redirects elsewhere, reports a
    load-turn error, or settles on the requested URL with no turns — callers
    must never silently operate on the homepage or a stale page instead.
    Returns ``(acct, status_info, turns_probe)``.
    """
    acct = await _ensure_gemini_ready(ctx, target_url=f"{GEMINI_HOME}/{cid}", timeout_ms=timeout_ms)
    status_info, turns_probe = await wait_chat_hydrated(
        ctx, cid, timeout=min(15.0, timeout_ms / 1000.0)
    )
    landed_url = str(turns_probe.get("url") or status_info.get("url") or acct.get("url") or "")
    if status_info.get("state") == "error" and ".load-turn-error" in (status_info.get("error_sources") or []):
        raise SiteError(
            "target_not_found",
            f"failed to load conversation {cid}: {status_info.get('error_message')}",
            details=status_info,
        )
    if extract_chat_id(landed_url) != cid or (
        not (turns_probe.get("turns")) and status_info.get("state") == "idle"
    ):
        raise SiteError(
            "target_not_found",
            f"conversation {cid!r} not found or inaccessible (landed at {landed_url})",
            details={"requested_chat_id": cid, "landed_url": landed_url},
        )
    return acct, status_info, turns_probe


async def read_turns(ctx: SiteContext) -> dict[str, Any]:
    raw = await ctx.evaluate(_JS_TURNS_PROBE)
    return raw if isinstance(raw, dict) else {"turns": []}


async def read_status(ctx: SiteContext) -> dict[str, Any]:
    raw = await ctx.evaluate(_JS_STATUS_PROBE)
    return classify_chat_status(raw if isinstance(raw, dict) else {})


async def _locate_textbox(ctx: SiteContext) -> str:
    nodes = await ctx.snapshot_nodes()
    ctx._cached_nodes = nodes
    textboxes = [n for n in nodes if n.get("role") == "textbox" and n.get("ref")]
    for tb in textboxes:
        if "ql-editor" in str((tb.get("attrs") or {}).get("class", "")):
            return str(tb["ref"])
    if len(textboxes) == 1:
        return str(textboxes[0]["ref"])
    raise SiteError(
        "target_not_found",
        f"expected Gemini prompt textbox, found {len(textboxes)} candidates",
        details={"count": len(textboxes)},
    )


async def input_textbox(ctx: SiteContext, prompt: str) -> None:
    """Locate the prompt textbox and input text, re-snapshotting if hydrated mid-call."""

    async def _attempt() -> Any:
        tb_ref = await _locate_textbox(ctx)
        return await ctx.input_ref(tb_ref, prompt)

    await _retry_stale(_attempt)


async def submit_composer(ctx: SiteContext) -> None:
    """Click the Gemini Send button if rendered, else submit via Enter."""

    async def _locate_and_click() -> bool:
        send_ref = await _locate_button(
            ctx,
            dom_selector=(
                'input-area-v2 button:has(mat-icon[fonticon="arrow_upward"]), '
                'input-area-v2 button:has(mat-icon[data-mat-icon-name="arrow_upward"]), '
                "button.send-button"
            ),
            labels=_SEND_LABELS,
        )
        if not send_ref:
            return False
        await ctx.click_ref(send_ref)
        return True

    if not await _retry_stale(_locate_and_click):
        await ctx.press_key("Enter")


async def open_mode_menu(ctx: SiteContext) -> list[dict[str, Any]]:
    await _click_located(
        ctx,
        lambda: _locate_button(
            ctx,
            dom_selector='button[data-test-id="bard-mode-menu-button"]',
            labels=("打开模式选择器", "Open mode", "mode"),
        ),
        timeout=5.0,
        error_message="Gemini mode switcher button not found on page",
    )
    deadline = time.monotonic() + 5.0
    while True:
        modes = await ctx.evaluate(_JS_MODES_PROBE)
        if isinstance(modes, list) and modes:
            return modes
        if time.monotonic() >= deadline:
            raise SiteError("target_not_found", "Gemini mode menu opened with no selectable modes")
        await asyncio.sleep(_sleep_step(ctx, 0.2))


def _match_mode_entry(modes: list[dict[str, Any]], query: str) -> dict[str, Any]:
    target = query.strip()
    low = target.lower()
    for candidate in modes:
        cid = str(candidate.get("id") or "").lower()
        cname = str(candidate.get("name") or "").lower()
        if low in (cid, cname):
            return candidate
    sub = [
        m
        for m in modes
        if low in str(m.get("name") or "").lower()
        or low in str(m.get("description") or "").lower()
    ]
    if len(sub) == 1:
        return sub[0]
    if len(sub) > 1:
        raise SiteError(
            "invalid_params",
            f"ambiguous mode {query!r}",
            details={"matches": [m.get("name") for m in sub]},
        )
    raise SiteError(
        "target_not_found",
        f"Gemini mode {query!r} not found",
        details={"available": [m.get("name") for m in modes]},
    )


async def select_mode(ctx: SiteContext, mode_query: str) -> dict[str, Any]:
    if not mode_query.strip():
        raise SiteError("invalid_params", "--mode must not be empty")
    modes = await open_mode_menu(ctx)
    try:
        matched = _match_mode_entry(modes, mode_query)
    except SiteError:
        await ctx.press_key("Escape")
        raise
    if matched.get("locked") or not matched.get("available", True):
        await ctx.press_key("Escape")
        raise SiteError(
            "mode_locked",
            f"Gemini mode {matched.get('name')!r} is locked for this account",
            details={"mode": matched},
        )
    if matched.get("selected"):
        await ctx.press_key("Escape")
        return matched

    mode_id = str(matched.get("id") or "")
    mode_name = str(matched.get("name") or "")

    async def _find_option() -> str | None:
        nodes = await ctx.snapshot_nodes()
        ctx._cached_nodes = nodes
        hints = await _detect_dom_control_hints(ctx, f'gem-menu-item[data-test-id="bard-mode-option-{mode_id}"]')
        for hint in (*hints, mode_name):
            if hint and (ref := find_ref_in(nodes, text=hint, role="menuitemradio")):
                return ref
        return find_ref_in(nodes, role="menuitemradio", attr_contains=("aria-label", mode_name))

    try:
        await _click_located(
            ctx,
            _find_option,
            timeout=4.0,
            error_message=f"clickable option ref not found for mode {mode_name!r}",
        )
    except SiteError:
        await ctx.press_key("Escape")
        raise
    if step := min(0.3, max(0.0, ctx.poll_interval)):
        await asyncio.sleep(step)
    return matched


async def _wait_sidebar_loaded(ctx: SiteContext) -> dict[str, Any]:
    probe = await ctx.evaluate(_JS_CHATS_PROBE) or {}
    deadline = time.monotonic() + 5.0
    while (
        isinstance(probe, dict)
        and not probe.get("chats")
        and probe.get("loading_spinner")
        and time.monotonic() < deadline
    ):
        await asyncio.sleep(_sleep_step(ctx, 0.35))
        probe = await ctx.evaluate(_JS_CHATS_PROBE) or {}
    if isinstance(probe, dict) and not probe.get("chats") and not probe.get("sidebar_visible"):
        toggle = await _locate_button(
            ctx,
            dom_selector='button[data-test-id="side-nav-menu-button"], button[data-test-id="side-nav-sparkle-button"], button:has(mat-icon[fonticon="menu"])',
            labels=("主菜单", "Main menu", "Expand menu", "Open navigation"),
        )
        if toggle:
            await _retry_stale(lambda: ctx.click_ref(toggle))
            if step := min(0.5, max(0.0, ctx.poll_interval)):
                await asyncio.sleep(step)
            probe = await ctx.evaluate(_JS_CHATS_PROBE) or {}
    return probe if isinstance(probe, dict) else {"chats": []}


async def _scroll_once(
    ctx: SiteContext, prev_len: int
) -> tuple[dict[str, Any], list[dict[str, Any]], bool]:
    """Scroll the sidebar once and poll briefly for newly loaded conversations."""
    await ctx.evaluate(_JS_SCROLL_CHATS)
    probe: dict[str, Any] = {}
    chats: list[dict[str, Any]] = []
    grew = False
    for wait_step in (_sleep_step(ctx, 0.25), min(1.0, max(0.05, ctx.poll_interval * 4))):
        await asyncio.sleep(wait_step)
        probe = await ctx.evaluate(_JS_CHATS_PROBE) or {}
        chats = list(probe.get("chats") or [])
        if len(chats) > prev_len:
            grew = True
            break
    return probe, chats, grew


async def _scroll_for_more_chats(
    ctx: SiteContext, probe: dict[str, Any], *, limit: int, query: str | None, include_all: bool
) -> list[dict[str, Any]]:
    chats = list(probe.get("chats") or [])
    need_scroll = bool(probe.get("scrolled_more")) and (include_all or bool(query) or len(chats) < limit)
    max_scrolls = 25 if (include_all or query) else 10
    prev_len = len(chats)
    for _ in range(max_scrolls):
        if not need_scroll or (not include_all and not query and len(chats) >= limit):
            break
        probe, chats, grew = await _scroll_once(ctx, prev_len)
        if grew:
            prev_len = len(chats)
        need_scroll = bool(probe.get("scrolled_more"))
        if not grew:
            break
    return chats


async def collect_chats(
    ctx: SiteContext, *, limit: int = 32, query: str | None = None, include_all: bool = False
) -> tuple[list[dict[str, Any]], int]:
    """Collect sidebar conversations with spinner settle, scroll pagination, and filtering."""
    probe = await _wait_sidebar_loaded(ctx)
    chats = await _scroll_for_more_chats(
        ctx, probe, limit=limit, query=query, include_all=include_all
    )
    total_loaded = len(chats)
    if query:
        needle = query.strip().lower()
        chats = [
            c
            for c in chats
            if needle in str(c.get("title") or "").lower()
            or needle in str(c.get("chat_id") or "").lower()
        ]
    return chats[:limit], total_loaded


async def resolve_chat_id(ctx: SiteContext, chat_arg: str) -> tuple[str, str]:
    """Resolve a user-supplied chat ID, URL, or unique title to ``(chat_id, title)``."""
    direct = extract_chat_id(chat_arg)
    if direct:
        return direct, ""
    rows, _ = await collect_chats(ctx, limit=200, include_all=True)
    target = chat_arg.strip()
    exact = [c for c in rows if str(c.get("title") or "").strip() == target]
    if not exact:
        exact = [c for c in rows if str(c.get("title") or "").strip().lower() == target.lower()]
    matches = exact or [c for c in rows if target.lower() in str(c.get("title") or "").lower()]
    if len(matches) > 1:
        raise SiteError(
            "ambiguous_chat",
            f"multiple chats match {chat_arg!r}; use exact chat_id instead",
            details={"query": chat_arg, "matches": [{"chat_id": m.get("chat_id"), "title": m.get("title")} for m in matches[:10]]},
        )
    if not matches:
        raise SiteError("target_not_found", f"no Gemini chat matches {chat_arg!r}", details={"query": chat_arg})
    return str(matches[0]["chat_id"]), str(matches[0].get("title") or "")


async def prepare_conversation(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    """Handle shared ``--new-chat`` / ``--chat`` / ``--mode`` targeting."""
    chat_arg = str(params.get("chat") or "").strip()
    new_chat = bool(params.get("new_chat"))
    mode = str(params.get("mode") or "").strip()
    if new_chat:
        acct = await _ensure_gemini_ready(ctx, target_url=GEMINI_HOME, force_reload=True)
    elif chat_arg:
        cid, _ = await resolve_chat_id(ctx, chat_arg)
        acct, _status_info, _turns_probe = await ensure_chat_target(ctx, cid)
    else:
        acct = await _ensure_gemini_ready(ctx, navigate_if_away=True)
    if mode:
        await select_mode(ctx, mode)
    return acct


def _pick_image_create_item(items: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Pick the ``image_create`` menu entry by icon first, label fallback second."""
    for it in items:
        if it.get("icon") == "image_create":
            return it
    for it in items:
        if any(lbl.lower() in str(it.get("text") or "").lower() for lbl in _IMAGE_CREATE_LABELS):
            return it
    return None


async def enable_image_create_tool(ctx: SiteContext) -> None:
    """Activate Gemini's '+' -> ``image_create`` tool without matching unrelated tool chips."""
    is_active = await ctx.evaluate(
        "!!document.querySelector("
        "'input-area-v2 button:has(mat-icon[fonticon=\"image_create\"]), "
        "input-area-v2 button:has(mat-icon[data-mat-icon-name=\"image_create\"])')"
    )
    if is_active:
        return

    await _click_located(
        ctx,
        lambda: _locate_button(
            ctx,
            dom_selector=(
                'input-area-v2 button:has(mat-icon[fonticon="plus"]), '
                'input-area-v2 button:has(mat-icon[data-mat-icon-name="plus"])'
            ),
            labels=_PLUS_LABELS,
        ),
        timeout=5.0,
        error_message="Gemini '+' upload/tools button not found on page",
    )
    if step := min(0.3, max(0.0, ctx.poll_interval)):
        await asyncio.sleep(step)

    menu_items = await ctx.evaluate(_JS_PLUS_MENU_ITEMS)
    items = menu_items if isinstance(menu_items, list) else []
    target_item = _pick_image_create_item(items)
    if target_item is None:
        await ctx.press_key("Escape")
        raise SiteError(
            "unsupported_capability",
            "image generation tool ('image_create') is unavailable in '+' menu",
            details={"menu_items": items},
        )
    if target_item.get("disabled"):
        await ctx.press_key("Escape")
        raise SiteError("mode_locked", "image generation tool is locked/disabled", details={"item": target_item})
    if target_item.get("checked"):
        await ctx.press_key("Escape")
        return

    await _click_plus_menu_item(ctx, str(target_item.get("text") or ""))


async def _click_plus_menu_item(ctx: SiteContext, target_text: str) -> None:
    """Click the '+' menu entry whose snapshot name contains ``target_text``."""

    async def _find_menu_item() -> str | None:
        menu_nodes = await ctx.snapshot_nodes()
        ctx._cached_nodes = menu_nodes
        for cand in menu_nodes:
            role = str(cand.get("role") or "")
            tag = str(cand.get("tag") or "").upper()
            name = str(cand.get("name") or "")
            if (role in ("menuitemcheckbox", "menuitem") or tag == "GEM-MENU-ITEM") and target_text and target_text in name:
                return str(cand.get("ref") or "")
        return None

    try:
        await _click_located(ctx, _find_menu_item, timeout=4.0, error_message="clickable image generation menu item ref not found")
    except SiteError:
        await ctx.press_key("Escape")
        raise
    if step := min(0.3, max(0.0, ctx.poll_interval)):
        await asyncio.sleep(step)


def normalize_image_paths(params: dict[str, Any]) -> list[Path]:
    """Validate and resolve ``image`` / ``images`` paths using header-only reads."""
    raw_items: list[str] = []
    single = params.get("image")
    if isinstance(single, str):
        raw_items.append(single)
    elif isinstance(single, list):
        raw_items.extend(str(x) for x in single if x)
    extra = params.get("images")
    if isinstance(extra, list):
        raw_items.extend(str(x) for x in extra if x)
    if not raw_items:
        raise SiteError("invalid_params", "at least one --image path is required")
    paths: list[Path] = []
    for raw in raw_items:
        p = Path(raw).expanduser()
        if not p.is_file():
            raise SiteError("invalid_params", f"image file does not exist: {raw}", details={"path": raw})
        with p.open("rb") as fh:
            head = fh.read(64)
        if not head:
            raise SiteError("invalid_params", f"image file is empty: {raw}", details={"path": raw})
        if not looks_like_image(head):
            raise SiteError("invalid_params", f"file is not a supported image (PNG/JPEG/GIF/WebP): {raw}", details={"path": raw})
        paths.append(p)
    return paths


async def upload_images_to_composer(
    ctx: SiteContext, local_paths: list[Path], *, wait_timeout: float
) -> list[str]:
    """Push images into ``/exchange/uploads``, attach to input, and wait for previews."""
    sandbox_paths = [
        await ctx.push_exchange_file(str(p), remote_name=p.name if len(local_paths) == 1 else f"{idx:02d}_{p.name}")
        for idx, p in enumerate(local_paths)
    ]
    await ctx.wait_for_expression(f"document.querySelectorAll({json.dumps(_UPLOAD_SELECTOR)}).length > 0", timeout_ms=10000)
    await ctx.set_file_input_by_selector(_UPLOAD_SELECTOR, sandbox_paths)

    preview_deadline = time.monotonic() + min(wait_timeout, 25.0)
    while True:
        preview = await ctx.evaluate(_JS_UPLOAD_PREVIEW) or {}
        if quota_err := str(preview.get("quota_error") or "").strip():
            raise SiteError(classify_gemini_error(quota_err), quota_err, details=preview)
        ready_count = int(preview.get("ready_count") or 0)
        spinner_count = int(preview.get("spinner_count") or 0)
        if ready_count >= len(sandbox_paths) and spinner_count == 0:
            return sandbox_paths
        if time.monotonic() >= preview_deadline:
            raise SiteError(
                "upload_failed",
                f"uploaded {len(sandbox_paths)} image(s), preview timed out (ready={ready_count}, spinners={spinner_count})",
                details={"expected": len(sandbox_paths), **preview},
            )
        await asyncio.sleep(_sleep_step(ctx, 0.3))


async def _find_dialog_confirm_ref(ctx: SiteContext) -> str | None:
    dlg_nodes = await ctx.snapshot_nodes()
    ctx._cached_nodes = dlg_nodes
    hints = await _detect_dom_control_hints(ctx, '[data-test-id="confirm-button"], [role="dialog"] button:last-of-type, mat-dialog-actions button:last-child')
    return _match_button_in_snap(dlg_nodes, hints=tuple(dict.fromkeys((*hints, "删除", "Delete"))), role="button")


async def _find_delete_menu_ref(ctx: SiteContext) -> str | None:
    menu_nodes = await ctx.snapshot_nodes()
    ctx._cached_nodes = menu_nodes
    hints = await _detect_dom_control_hints(ctx, '[data-test-id="delete-button"]')
    targets = tuple(dict.fromkeys((*hints, "删除", "Delete")))
    for cand in menu_nodes:
        role = str(cand.get("role") or "")
        tag = str(cand.get("tag") or "").upper()
        name = str(cand.get("name") or "").strip()
        if (role in ("menuitem", "button") or tag == "GEM-MENU-ITEM") and any(t == name or t in name for t in targets):
            return str(cand.get("ref") or "")
    return None


async def _open_delete_dialog(ctx: SiteContext, cid: str, *, wait_timeout: float) -> None:
    """Open the conversation actions menu and confirm deletion in its dialog."""
    await _click_located(
        ctx,
        lambda: _locate_button(
            ctx,
            dom_selector='conversation-actions-icon button, top-bar-actions button:has(mat-icon[fonticon="more_vert"]), top-bar-actions button:has(mat-icon[data-mat-icon-name="more_vert"])',
            labels=_CONV_MORE_LABELS,
        ),
        timeout=min(wait_timeout, 6.0),
        error_message=f"conversation actions menu button not found for chat {cid}",
    )
    # Angular menu/dialog open animations (~400ms) make freshly snapshot refs
    # clickable-but-missing; let the surface settle before locating targets.
    await asyncio.sleep(0.45)
    try:
        await _click_located(ctx, lambda: _find_delete_menu_ref(ctx), timeout=4.0, error_message=f"delete option not found in conversation menu for chat {cid}")
    except SiteError:
        await ctx.press_key("Escape")
        raise
    await ctx.wait_for_expression(
        "!!document.querySelector('[role=\"dialog\"], mat-dialog-container')", timeout_ms=4000
    )
    await asyncio.sleep(0.45)
    await _click_located(ctx, lambda: _find_dialog_confirm_ref(ctx), timeout=4.0, error_message=f"delete confirmation button not found for chat {cid}")


def _sidebar_confirms_deleted(state: Any, was_in_sidebar: bool) -> bool:
    """True when the sidebar list was present before and the item is now gone."""
    return bool(
        was_in_sidebar
        and isinstance(state, dict)
        and state.get("hasList")
        and not state.get("hasItem")
    )


async def _recheck_reopened(ctx: SiteContext, cid: str, final_url: str) -> dict[str, Any] | None:
    """Reopen ``/app/<cid>`` after dialog close; deleted payload or ``None`` when it survives."""
    await ctx.open_page(f"{GEMINI_HOME}/{cid}")
    # Cold history loads lag seconds behind the composer; only a
    # settled-empty landing (or redirect away) proves deletion.
    recheck_status, recheck_turns = await wait_chat_hydrated(ctx, cid, timeout=15.0)
    final_url = str(recheck_turns.get("url") or recheck_status.get("url") or final_url)
    if extract_chat_id(final_url) != cid or not (recheck_turns.get("turns")):
        return {"deleted": True, "chat_id": cid, "url": final_url}
    return None


async def _await_deletion_verified(
    ctx: SiteContext, cid: str, *, was_in_sidebar: bool, wait_timeout: float
) -> dict[str, Any]:
    """Verify deletion via URL/sidebar disappearance or settled-empty reopen."""
    deadline = time.monotonic() + max(3.0, wait_timeout)
    final_url = ""
    dlg_closed_at: float | None = None
    while True:
        state = await ctx.evaluate(
            f"(() => ({{ url: location.href, dlg: !!document.querySelector('[role=\"dialog\"], mat-dialog-container'), "
            f"hasList: !!document.querySelector('conversations-list'), hasItem: !!document.querySelector('conversations-list a[href*={json.dumps(cid)}]') }}))()"
        )
        final_url = str((state or {}).get("url") if isinstance(state, dict) else (await ctx.evaluate("location.href") or ""))
        if extract_chat_id(final_url) != cid:
            return {"deleted": True, "chat_id": cid, "url": final_url}
        if isinstance(state, dict) and not state.get("dlg"):
            if _sidebar_confirms_deleted(state, was_in_sidebar):
                return {"deleted": True, "chat_id": cid, "url": final_url}
            dlg_closed_at = dlg_closed_at or time.monotonic()
            if time.monotonic() - dlg_closed_at >= 2.0:
                rechecked = await _recheck_reopened(ctx, cid, final_url)
                if rechecked is not None:
                    return rechecked
                break
        if time.monotonic() >= deadline:
            break
        await asyncio.sleep(_sleep_step(ctx, 0.25))

    raise SiteError("verification_failed", f"failed to confirm deletion of Gemini chat {cid}", details={"chat_id": cid, "url": final_url})


async def delete_conversation_flow(ctx: SiteContext, cid: str, *, wait_timeout: float) -> dict[str, Any]:
    """Open conversation menu, confirm deletion, and verify removal cleanly."""
    was_in_sidebar = bool(
        await ctx.evaluate(f"!!document.querySelector('conversations-list a[href*={json.dumps(cid)}]')")
    )
    await _open_delete_dialog(ctx, cid, wait_timeout=wait_timeout)
    return await _await_deletion_verified(ctx, cid, was_in_sidebar=was_in_sidebar, wait_timeout=wait_timeout)
