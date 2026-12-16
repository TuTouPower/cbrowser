"""DOM interaction, hydration, model/effort switching, upload & chat-lifecycle helpers for Claude Web (t0407)."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlsplit

from .claude_probes import (
    CLAUDE_HOME,
    CLAUDE_INCOGNITO,
    EFFORT_LEVELS,
    _JS_ACCOUNT_PROBE,
    _JS_CHATS_PROBE,
    _JS_HYDRATION_STATE,
    _JS_MODEL_MENU_PROBE,
    _JS_STATUS_PROBE,
    _JS_SUBMENU_PROBE,
    _JS_TURNS_PROBE,
    classify_chat_status,
    extract_chat_id,
    parse_model_effort_label,
)
from .errors import SiteError
from .runtime import SiteContext, find_ref_in

_ABORT_HOSTS = {
    "accounts.google.com": "login_required",
    "auth.anthropic.com": "login_required",
}


def _sleep_step(ctx: SiteContext, floor: float = 0.25) -> float:
    return min(floor, max(0.02, ctx.poll_interval))


def _is_stale_exc(exc: Exception) -> bool:
    if getattr(exc, "error_code", None) == "ref_stale":
        return True
    msg = str(exc).lower()
    return (
        "ref_stale" in msg
        or "stale" in msg
        or "signature changed" in msg
        or "not found in latest snapshot" in msg
    )


async def _retry_stale(fn: Callable[[], Awaitable[Any]], *, retries: int = 3) -> Any:
    """Retry transient snapshot ref staleness after React re-render."""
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
        await asyncio.sleep(_sleep_step(ctx, 0.25))


async def _detect_dom_hints(ctx: SiteContext, selector: str) -> tuple[str, ...]:
    val = await ctx.evaluate(
        f"""(() => {{
            const el = document.querySelector({json.dumps(selector)});
            if (!el) return null;
            const al = (el.getAttribute('aria-label') || '').trim();
            const tx = (el.innerText || el.textContent || '').replace(/[\\ue000-\\uf8ff]/g, '').trim();
            return {{ aria_label: al, text: tx }};
        }})()"""
    )
    if not isinstance(val, dict):
        return ()
    hints: list[str] = []
    for k in ("aria_label", "text"):
        s = str(val.get(k) or "").strip()
        if s and s not in hints:
            hints.append(s)
    return tuple(hints)


def _match_button_in_snap(
    snap: list[dict[str, Any]],
    *,
    hints: tuple[str, ...] = (),
    role: str | None = "button",
) -> str | None:
    for hint in hints:
        if not hint:
            continue
        ref = find_ref_in(snap, text=hint, role=role) or find_ref_in(
            snap, attr_contains=("aria-label", hint), role=role
        )
        if ref:
            return ref
    return None


async def _locate_button(
    ctx: SiteContext,
    *,
    testid: str | None = None,
    dom_selector: str | None = None,
    labels: tuple[str, ...] = (),
) -> str | None:
    snap = await ctx.snapshot_nodes()
    ctx._cached_nodes = snap
    if testid:
        for n in snap:
            if n.get("ref") and (n.get("attrs") or {}).get("data-testid") == testid:
                return str(n["ref"])
    if dom_selector:
        hints = await _detect_dom_hints(ctx, dom_selector)
        if ref := _match_button_in_snap(snap, hints=hints, role="button"):
            return ref
    return _match_button_in_snap(snap, hints=labels, role="button")


def is_claude_url(url: str) -> bool:
    """Return True when ``url`` belongs to ``claude.ai``."""
    host = (urlsplit(str(url or "")).hostname or "").lower()
    return host == "claude.ai" or host.endswith(".claude.ai")


async def apply_target_param(ctx: SiteContext, params: dict[str, Any]) -> None:
    raw = str(params.get("target") or params.get("tab") or "").strip()
    if raw:
        await ctx.bind_target(raw)


async def _find_tab_for_chat(ctx: SiteContext, cid: str) -> str | None:
    targets = await ctx.session.list_targets()
    for item in targets or []:
        url = str(item.get("url") or "")
        if is_claude_url(url) and extract_chat_id(url) == cid and item.get("target_id"):
            return str(item["target_id"])
    return None


async def _adopt_existing_claude_tab(ctx: SiteContext) -> str | None:
    targets = await ctx.session.list_targets()
    if not targets:
        return None
    active = str(getattr(ctx.session, "active_target_id", None) or "")
    claude_tabs = [t for t in targets if t.get("target_id") and is_claude_url(str(t.get("url") or ""))]
    if not claude_tabs:
        return None
    chosen = next((t for t in claude_tabs if str(t["target_id"]) == active), claude_tabs[0])
    tid = str(chosen["target_id"])
    adopted = await ctx.session.adopt(tid)
    ctx.target_id = str(adopted.get("target_id") or tid)
    return ctx.target_id


async def _has_non_claude_user_tab(ctx: SiteContext) -> bool:
    targets = await ctx.session.list_targets()
    for item in targets or []:
        url = str(item.get("url") or "")
        host = (urlsplit(url).hostname or "").lower()
        if url and url != "about:blank" and not is_claude_url(url) and host not in _ABORT_HOSTS:
            return True
    return False


async def _probe_current_tab_busy(ctx: SiteContext) -> tuple[bool, bool]:
    raw = await ctx.evaluate(_JS_STATUS_PROBE)
    if not isinstance(raw, dict):
        return False, False
    st = classify_chat_status(raw)
    has_conv = bool(raw.get("chat_id")) or int(raw.get("user_turns") or 0) > 0
    return st.get("state") == "generating", has_conv


async def _wait_document_swap(ctx: SiteContext, pre_origin: object) -> None:
    if not isinstance(pre_origin, (int, float)) or isinstance(pre_origin, bool) or pre_origin <= 0:
        return
    try:
        await ctx.wait_for_expression(
            f"typeof performance !== 'undefined' && performance.timeOrigin !== {pre_origin!r}",
            timeout_ms=5000,
        )
    except Exception:  # noqa: BLE001 - SPA fallback
        pass


async def _navigate_for_ready(
    ctx: SiteContext, *, target_url: str | None, force_reload: bool, navigate_if_away: bool
) -> None:
    if target_url:
        current = str(await ctx.evaluate("location.href") or "")
        target_cid = extract_chat_id(target_url)
        if not force_reload and target_cid and is_claude_url(current) and extract_chat_id(current) == target_cid:
            return
        if force_reload or current != target_url:
            pre_origin = (
                await ctx.evaluate("typeof performance !== 'undefined' ? performance.timeOrigin : null")
                if is_claude_url(current)
                else None
            )
            await ctx.open_page(target_url)
            await _wait_document_swap(ctx, pre_origin)
    elif navigate_if_away:
        await ctx.ensure_target()
        current = str(await ctx.evaluate("location.href") or "")
        host = (urlsplit(current).hostname or "").lower()
        if host in _ABORT_HOSTS:
            raise ctx.risk_error(_ABORT_HOSTS[host], f"landed on {host} wall")
        if not current or current == "about:blank" or not is_claude_url(current):
            await ctx.open_page(CLAUDE_HOME)


async def _wait_for_composer(ctx: SiteContext, *, timeout_ms: int) -> None:
    await ctx.wait_for_host("claude.ai", timeout_ms=timeout_ms, abort_hosts=_ABORT_HOSTS)
    await ctx.wait_cloudflare_clear(timeout_ms=timeout_ms)
    await ctx.wait_for_expression(
        "document.readyState !== 'loading' && "
        "(!!document.querySelector('[data-testid=\"chat-input\"]') || "
        "!!document.querySelector('a[href*=\"/login\"]') || "
        "!!document.querySelector('[data-testid=\"login-button\"]'))",
        timeout_ms=timeout_ms,
    )
    try:
        await ctx.wait_for_expression(
            "!!document.querySelector('[data-testid=\"model-selector-dropdown\"]') || "
            "!!document.querySelector('a[href*=\"/login\"]')",
            timeout_ms=min(3000, timeout_ms),
        )
    except Exception:  # noqa: BLE001 - best-effort dropdown settle
        pass
    if settle := min(0.4, max(0.0, ctx.poll_interval)):
        await asyncio.sleep(settle)
    if not await ctx.evaluate("!!document.querySelector('[data-testid=\"chat-input\"]')"):
        await ctx.assert_no_risk()


def enrich_account_info(raw: dict[str, Any] | None) -> dict[str, Any]:
    acct = dict(raw or {})
    label = str(acct.get("model_label") or acct.get("active_mode") or "")
    model, effort = parse_model_effort_label(label)
    if not acct.get("active_model") and model:
        acct["active_model"] = model
    if not acct.get("active_effort") and effort:
        acct["active_effort"] = effort
    return acct


async def _ensure_claude_ready(
    ctx: SiteContext,
    *,
    target_url: str | None = None,
    force_reload: bool = False,
    navigate_if_away: bool = True,
    use_new_tab: bool = False,
    timeout_ms: int = 20000,
) -> dict[str, Any]:
    opened_new_tab = False
    if use_new_tab and not ctx.pinned_target:
        await ctx.open_new_page(target_url or CLAUDE_HOME)
        opened_new_tab = True
    elif not ctx.target_id and not ctx.pinned_target:
        adopted = await _adopt_existing_claude_tab(ctx)
        if not adopted and navigate_if_away and await _has_non_claude_user_tab(ctx):
            await ctx.open_new_page(target_url or CLAUDE_HOME)
            opened_new_tab = True
    if not opened_new_tab:
        await _navigate_for_ready(
            ctx, target_url=target_url, force_reload=force_reload, navigate_if_away=navigate_if_away
        )
    await _wait_for_composer(ctx, timeout_ms=timeout_ms)
    raw_acct = await ctx.evaluate(_JS_ACCOUNT_PROBE)
    acct = enrich_account_info(raw_acct if isinstance(raw_acct, dict) else {})
    if not acct.get("logged_in"):
        raise ctx.risk_error("login_required", "Claude session is not logged in; human sign-in required")
    target_cid = extract_chat_id(target_url)
    if target_cid and target_url and "/chat/" in target_url:
        await wait_chat_hydrated(ctx, target_cid, timeout=min(15.0, timeout_ms / 1000.0))
    return acct


async def _should_open_new_tab_for_new_chat(ctx: SiteContext) -> bool:
    if not ctx.target_id:
        await _adopt_existing_claude_tab(ctx)
    if ctx.target_id:
        href = str(await ctx.evaluate("location.href") or "")
        if is_claude_url(href):
            is_gen, has_conv = await _probe_current_tab_busy(ctx)
            return is_gen or has_conv
        return False
    return await _has_non_claude_user_tab(ctx)


async def open_clean_new_chat(
    ctx: SiteContext, *, new_tab: bool = False, incognito: bool = False, timeout_ms: int = 20000
) -> dict[str, Any]:
    target_url = CLAUDE_INCOGNITO if incognito else CLAUDE_HOME
    if ctx.pinned_target:
        return await _ensure_claude_ready(ctx, target_url=target_url, force_reload=True, timeout_ms=timeout_ms)
    if new_tab or await _should_open_new_tab_for_new_chat(ctx):
        return await _ensure_claude_ready(ctx, target_url=target_url, use_new_tab=True, timeout_ms=timeout_ms)
    return await _ensure_claude_ready(ctx, target_url=target_url, force_reload=True, timeout_ms=timeout_ms)


async def wait_chat_hydrated(
    ctx: SiteContext, cid: str, *, timeout: float = 15.0
) -> tuple[dict[str, Any], dict[str, Any]]:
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
            and load_state.get("has_input")
            and not load_state.get("loading_visible")
        ):
            return status_info, turns_probe
        if time.monotonic() >= deadline:
            return status_info, turns_probe
        await asyncio.sleep(_sleep_step(ctx, 0.35))
        status_info = await read_status(ctx)
        turns_probe = await read_turns(ctx)


async def _should_open_new_tab_for_chat(ctx: SiteContext, cid: str) -> bool:
    if not ctx.target_id:
        await _adopt_existing_claude_tab(ctx)
    if ctx.target_id:
        href = str(await ctx.evaluate("location.href") or "")
        if is_claude_url(href) and extract_chat_id(href) != cid:
            is_gen, _ = await _probe_current_tab_busy(ctx)
            return is_gen
        return False
    return await _has_non_claude_user_tab(ctx)


async def ensure_chat_target(
    ctx: SiteContext, cid: str, *, timeout_ms: int = 20000, new_tab: bool = False
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    use_new_tab = False
    if not ctx.pinned_target:
        existing_tid = None if new_tab else await _find_tab_for_chat(ctx, cid)
        if existing_tid:
            await ctx.session.adopt(existing_tid)
            ctx.target_id = existing_tid
        elif new_tab:
            use_new_tab = True
        else:
            use_new_tab = await _should_open_new_tab_for_chat(ctx, cid)

    acct = await _ensure_claude_ready(
        ctx, target_url=f"https://claude.ai/chat/{cid}", use_new_tab=use_new_tab, timeout_ms=timeout_ms
    )
    status_info, turns_probe = await wait_chat_hydrated(ctx, cid, timeout=min(15.0, timeout_ms / 1000.0))
    landed_url = str(turns_probe.get("url") or status_info.get("url") or acct.get("url") or "")
    if extract_chat_id(landed_url) != cid or (
        not turns_probe.get("turns") and status_info.get("state") == "idle"
    ):
        raise SiteError(
            "target_not_found",
            f"Claude conversation {cid!r} not found or inaccessible (landed at {landed_url})",
            details={"requested_chat_id": cid, "landed_url": landed_url},
        )
    return acct, status_info, turns_probe


async def read_status(ctx: SiteContext) -> dict[str, Any]:
    raw = await ctx.evaluate(_JS_STATUS_PROBE)
    return classify_chat_status(raw if isinstance(raw, dict) else {})


async def read_turns(ctx: SiteContext) -> dict[str, Any]:
    raw = await ctx.evaluate(_JS_TURNS_PROBE)
    return raw if isinstance(raw, dict) else {"turns": []}


# ---------------------------------------------------------------------------
# Model & Effort selection
# ---------------------------------------------------------------------------


async def _close_menus(ctx: SiteContext, presses: int = 1) -> None:
    for _ in range(max(1, presses)):
        await ctx.press_key("Escape")
        await asyncio.sleep(_sleep_step(ctx, 0.1))


async def open_model_menu(ctx: SiteContext) -> dict[str, Any]:
    await _click_located(
        ctx,
        lambda: _locate_button(ctx, testid="model-selector-dropdown", labels=("Model:",)),
        timeout=10.0,
        error_message="Claude model selector button not found on page",
    )
    deadline = time.monotonic() + 5.0
    while True:
        probe = await ctx.evaluate(_JS_MODEL_MENU_PROBE)
        if isinstance(probe, dict) and probe.get("menu_open") and probe.get("models"):
            return probe
        if time.monotonic() >= deadline:
            raise SiteError("target_not_found", "Claude model menu opened with no items")
        await asyncio.sleep(_sleep_step(ctx, 0.2))


async def _find_menu_trigger_ref(ctx: SiteContext, prefix: str) -> str | None:
    low = prefix.lower()
    nodes = await ctx.snapshot_nodes()
    ctx._cached_nodes = nodes
    for n in nodes:
        if n.get("role") in ("menuitem", "menuitemradio", "button") and n.get("ref"):
            nm = str(n.get("name") or "").strip().lower()
            if nm == low or nm.startswith(f"{low} ") or nm.startswith(f"{low}\n"):
                return str(n["ref"])
    return None


async def open_submenu(ctx: SiteContext, trigger_prefix: str) -> list[dict[str, Any]]:
    await _click_located(
        ctx,
        lambda: _find_menu_trigger_ref(ctx, trigger_prefix),
        timeout=3.5,
        error_message=f"Claude submenu trigger {trigger_prefix!r} not found",
    )
    deadline = time.monotonic() + 3.5
    while True:
        items = await ctx.evaluate(_JS_SUBMENU_PROBE)
        if isinstance(items, list) and items:
            return items
        if time.monotonic() >= deadline:
            return []
        await asyncio.sleep(_sleep_step(ctx, 0.15))


async def _close_submenu_keeping_root(ctx: SiteContext) -> None:
    await ctx.press_key("Escape")
    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline:
        if not await ctx.evaluate(_JS_SUBMENU_PROBE):
            break
        await asyncio.sleep(_sleep_step(ctx, 0.08))
    menu = await ctx.evaluate(_JS_MODEL_MENU_PROBE)
    if not (isinstance(menu, dict) and menu.get("menu_open")):
        await open_model_menu(ctx)


async def collect_models_and_effort(ctx: SiteContext) -> dict[str, Any]:
    primary = await open_model_menu(ctx)
    models = list(primary.get("models") or [])
    effort_levels: list[dict[str, Any]] = []
    if primary.get("has_more_models"):
        models.extend(await open_submenu(ctx, "More models"))
        if primary.get("has_effort"):
            await _close_submenu_keeping_root(ctx)
    if primary.get("has_effort"):
        effort_levels = await open_submenu(ctx, "Effort")
    presses = 2 if (effort_levels or (primary.get("has_more_models") and not primary.get("has_effort"))) else 1
    await _close_menus(ctx, presses=presses)
    return {"models": models, "effort_levels": effort_levels}


def _match_entry(
    entries: list[dict[str, Any]], query: str, *, kind: str, allow_substring: bool = True
) -> dict[str, Any]:
    low = query.strip().lower()
    for item in entries:
        if str(item.get("name") or "").strip().lower() == low:
            return item
    if not allow_substring:
        raise SiteError(
            "target_not_found",
            f"Claude {kind} {query!r} not found",
            details={"available": [m.get("name") for m in entries]},
        )
    sub = [
        item
        for item in entries
        if low in str(item.get("name") or "").lower()
        or low in str(item.get("description") or "").lower()
    ]
    if len(sub) == 1:
        return sub[0]
    if len(sub) > 1:
        raise SiteError(
            "invalid_params",
            f"ambiguous {kind} {query!r}",
            details={"matches": [m.get("name") for m in sub]},
        )
    raise SiteError(
        "target_not_found",
        f"Claude {kind} {query!r} not found",
        details={"available": [m.get("name") for m in entries]},
    )


def _try_match_entry(
    entries: list[dict[str, Any]], query: str, *, kind: str, allow_substring: bool = True
) -> dict[str, Any] | None:
    try:
        return _match_entry(entries, query, kind=kind, allow_substring=allow_substring)
    except SiteError as exc:
        if exc.code == "target_not_found":
            return None
        raise


def _split_mode_query(
    mode_query: str, models: list[dict[str, Any]], effort_levels: list[dict[str, Any]]
) -> tuple[str | None, str | None]:
    raw = mode_query.strip()
    if not raw:
        raise SiteError("invalid_params", "--mode must not be empty")
    if _try_match_entry(models, raw, kind="model"):
        return raw, None
    if effort_levels and _try_match_entry(effort_levels, raw, kind="effort"):
        return None, raw
    tokens = [t for t in raw.replace("/", " ").replace(":", " ").split() if t]
    for idx in range(len(tokens) - 1, 0, -1):
        m_part = " ".join(tokens[:idx])
        e_part = " ".join(tokens[idx:])
        if _try_match_entry(models, m_part, kind="model") and (
            not effort_levels or _try_match_entry(effort_levels, e_part, kind="effort")
        ):
            return m_part, e_part
    # Fallback when effort_levels list is non-empty or standard suffix matches
    if tokens and tokens[-1].lower() in {lvl.lower() for lvl in EFFORT_LEVELS} and len(tokens) >= 2:
        return " ".join(tokens[:-1]), tokens[-1]
    return raw, None


async def _find_option_ref(ctx: SiteContext, target_name: str, *, reverse: bool = False) -> str | None:
    low = target_name.strip().lower()
    nodes = await ctx.snapshot_nodes()
    ctx._cached_nodes = nodes
    seq = list(reversed(nodes)) if reverse else nodes
    for roles in (("menuitemradio", "radio", "option"), ("menuitem",)):
        for exact in (True, False):
            for n in seq:
                if n.get("role") not in roles or not n.get("ref"):
                    continue
                first = (str(n.get("name") or "").strip().splitlines() or [""])[0].strip().lower()
                if first == low if exact else low in str(n.get("name") or "").lower():
                    return str(n["ref"])
    return None


async def _click_model_item(ctx: SiteContext, chosen: dict[str, Any], *, from_more: bool) -> None:
    if chosen.get("locked") or not chosen.get("available", True):
        await _close_menus(ctx, presses=2 if from_more else 1)
        raise SiteError(
            "mode_locked",
            f"Claude model {chosen.get('name')!r} requires a higher plan",
            details={"model": chosen},
        )
    if chosen.get("selected"):
        await _close_menus(ctx, presses=2 if from_more else 1)
        return
    name = str(chosen.get("name") or "")
    try:
        await _click_located(
            ctx,
            lambda: _find_option_ref(ctx, name, reverse=from_more),
            timeout=4.0,
            error_message=f"clickable option not found for model {name!r}",
        )
    except SiteError:
        await _close_menus(ctx, presses=2 if from_more else 1)
        raise
    if step := min(0.35, max(0.0, ctx.poll_interval)):
        await asyncio.sleep(step)


async def _apply_model_choice(ctx: SiteContext, model_query: str) -> dict[str, Any]:
    primary = await open_model_menu(ctx)
    top_models = list(primary.get("models") or [])
    exact_top = _try_match_entry(top_models, model_query, kind="model", allow_substring=False)
    if exact_top is not None:
        await _click_model_item(ctx, exact_top, from_more=False)
        return exact_top
    more_models = await open_submenu(ctx, "More models") if primary.get("has_more_models") else []
    exact_more = _try_match_entry(more_models, model_query, kind="model", allow_substring=False)
    if exact_more is not None:
        await _click_model_item(ctx, exact_more, from_more=True)
        return exact_more
    all_models = [*top_models, *more_models]
    try:
        sub = _match_entry(all_models, model_query, kind="model", allow_substring=True)
    except SiteError:
        await _close_menus(ctx, presses=2 if more_models else 1)
        raise
    from_more = bool(sub.get("submenu"))
    if more_models and not from_more:
        await _close_submenu_keeping_root(ctx)
    await _click_model_item(ctx, sub, from_more=from_more)
    return sub


async def _apply_effort_choice(ctx: SiteContext, effort_query: str) -> dict[str, Any]:
    primary = await open_model_menu(ctx)
    if not primary.get("has_effort"):
        await _close_menus(ctx, presses=1)
        raise SiteError("unsupported_capability", "Claude model menu has no Effort submenu")
    levels = await open_submenu(ctx, "Effort")
    try:
        matched = _match_entry(levels, effort_query, kind="effort")
    except SiteError:
        await _close_menus(ctx, presses=2)
        raise
    if matched.get("locked") or not matched.get("available", True):
        await _close_menus(ctx, presses=2)
        raise SiteError(
            "mode_locked",
            f"Claude effort level {matched.get('name')!r} is locked",
            details={"effort": matched},
        )
    if matched.get("selected"):
        await _close_menus(ctx, presses=2)
        return matched
    name = str(matched.get("name") or "")
    try:
        await _click_located(
            ctx,
            lambda: _find_option_ref(ctx, name, reverse=True),
            timeout=4.0,
            error_message=f"clickable option not found for effort {name!r}",
        )
    except SiteError:
        await _close_menus(ctx, presses=2)
        raise
    if step := min(0.35, max(0.0, ctx.poll_interval)):
        await asyncio.sleep(step)
    return matched


async def select_model_and_effort(
    ctx: SiteContext,
    *,
    model: str = "",
    effort: str = "",
    mode: str = "",
) -> tuple[str, str]:
    """Apply requested model and/or effort (or Gemini-compatible ``--mode``)."""
    m_q = model.strip() or None
    e_q = effort.strip() or None
    if mode.strip() and not (m_q or e_q):
        catalog = await collect_models_and_effort(ctx)
        m_q, e_q = _split_mode_query(mode, catalog["models"], catalog["effort_levels"])
    chosen_model = ""
    chosen_effort = ""
    if m_q:
        res_m = await _apply_model_choice(ctx, m_q)
        chosen_model = str(res_m.get("name") or m_q)
    if e_q:
        res_e = await _apply_effort_choice(ctx, e_q)
        chosen_effort = str(res_e.get("name") or e_q)
    acct = enrich_account_info(await ctx.evaluate(_JS_ACCOUNT_PROBE))
    return str(acct.get("active_model") or chosen_model), str(acct.get("active_effort") or chosen_effort)


# ---------------------------------------------------------------------------
# Chat listing, resolution & preparation
# ---------------------------------------------------------------------------


async def collect_chats(
    ctx: SiteContext, *, limit: int = 32, query: str | None = None, include_all: bool = False
) -> tuple[list[dict[str, Any]], int]:
    probe = await ctx.evaluate(_JS_CHATS_PROBE)
    rows = list(probe.get("chats") or []) if isinstance(probe, dict) else []
    total_loaded = len(rows)
    if query:
        needle = query.strip().lower()
        rows = [
            c
            for c in rows
            if needle in str(c.get("title") or "").lower()
            or needle in str(c.get("chat_id") or "").lower()
        ]
    return (rows if include_all else rows[:limit]), total_loaded


async def resolve_chat_id(ctx: SiteContext, chat_arg: str) -> tuple[str, str]:
    if direct := extract_chat_id(chat_arg):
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
            f"multiple Claude chats match {chat_arg!r}; use exact chat_id instead",
            details={"query": chat_arg, "matches": [{"chat_id": m.get("chat_id"), "title": m.get("title")} for m in matches[:10]]},
        )
    if not matches:
        raise SiteError("target_not_found", f"no Claude chat matches {chat_arg!r}", details={"query": chat_arg})
    return str(matches[0]["chat_id"]), str(matches[0].get("title") or "")


async def resolve_or_ready_chat_id(ctx: SiteContext, chat_arg: str) -> tuple[str, str]:
    if direct := extract_chat_id(chat_arg):
        return direct, ""
    await _ensure_claude_ready(ctx, navigate_if_away=True)
    return await resolve_chat_id(ctx, chat_arg)


async def prepare_conversation(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    await apply_target_param(ctx, params)
    chat_arg = str(params.get("chat") or "").strip()
    new_chat = bool(params.get("new_chat"))
    new_tab = bool(params.get("new_tab"))
    incognito = bool(params.get("incognito")) or bool(params.get("temp"))
    if new_chat or incognito:
        acct = await open_clean_new_chat(ctx, new_tab=new_tab, incognito=incognito)
    elif chat_arg:
        cid, _ = await resolve_or_ready_chat_id(ctx, chat_arg)
        acct, _, _ = await ensure_chat_target(ctx, cid, new_tab=new_tab)
    elif new_tab and not ctx.pinned_target:
        acct = await _ensure_claude_ready(ctx, target_url=CLAUDE_HOME, use_new_tab=True)
    else:
        acct = await _ensure_claude_ready(ctx, navigate_if_away=True)
    model = str(params.get("model") or "").strip()
    effort = str(params.get("effort") or "").strip()
    mode = str(params.get("mode") or "").strip()
    if model or effort or mode:
        await select_model_and_effort(ctx, model=model, effort=effort, mode=mode)
    return acct
