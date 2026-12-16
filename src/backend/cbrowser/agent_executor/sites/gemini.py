"""Google Gemini web (gemini.google.com) site adapter (t0402)."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .errors import SiteError
from .gemini_dom import (
    _click_located,
    _close_menus,
    _ensure_gemini_ready,
    _find_tab_for_chat,
    _locate_button,
    _sleep_step,
    apply_target_param,
    collect_chats,
    delete_conversation_flow,
    enable_image_create_tool,
    ensure_chat_target,
    input_textbox,
    is_gemini_url,
    normalize_image_paths,
    open_clean_new_chat,
    open_mode_menu,
    open_thinking_levels,
    prepare_conversation,
    read_status,
    read_turns,
    resolve_or_ready_chat_id,
    select_mode,
    submit_composer,
    upload_images_to_composer,
)
from .gemini_probes import (
    GEMINI_HOME,
    _JS_ACCOUNT_PROBE,
    _JS_STATUS_PROBE,
    classify_chat_status,
    classify_gemini_error,
    extract_chat_id,
    looks_like_image,
    parse_image_dimensions,
)
from .gemini_download import download_generated_image
from .registry import ActionDef, SiteAdapter
from .runtime import SiteContext

__all__ = [
    "GEMINI_ADAPTER",
    "GEMINI_HOME",
    "classify_chat_status",
    "classify_gemini_error",
    "extract_chat_id",
    "looks_like_image",
    "parse_image_dimensions",
]


async def _wait_for_submission_ack(
    ctx: SiteContext, *, pre_count: int, timeout: float = 10.0
) -> dict[str, Any]:
    """Wait until Gemini registers a newly submitted turn (never matching prior completed turns)."""
    deadline = time.monotonic() + min(timeout, 12.0)
    last_status = await read_status(ctx)
    while True:
        turns_advanced = int(last_status.get("user_turns") or 0) > pre_count
        state = last_status.get("state")
        if turns_advanced or (pre_count == 0 and state in ("generating", "completed", "error")):
            return last_status
        if state == "generating" and (
            last_status.get("has_stop_button") or last_status.get("has_busy_markdown")
        ):
            return last_status
        if time.monotonic() >= deadline:
            return last_status
        await asyncio.sleep(_sleep_step(ctx, 0.25))
        last_status = await read_status(ctx)


@dataclass
class _TurnStallTracker:
    post_stream_polls: int = 0
    stuck_since: float | None = None
    stuck_text_len: int | None = None
    last_activate_at: float = 0.0

    def reset(self) -> None:
        self.post_stream_polls = 0
        self.stuck_since = None
        self.stuck_text_len = None


async def _nudge_background_tab(ctx: SiteContext, *, hold_for_flush: float = 0.0) -> float | None:
    activator = getattr(ctx.session, "activate", None)
    if activator is None or not ctx.target_id:
        return None
    try:
        async with ctx.ui_lock(timeout=3.0):
            await activator(ctx.target_id, force=True)
            if hold_for_flush > 0:
                await asyncio.sleep(min(hold_for_flush, 0.5))
            return time.monotonic()
    except Exception:  # noqa: BLE001 - best-effort tab unthrottle/flush
        return None


def _is_post_stream_stalled(status_info: dict[str, Any]) -> bool:
    image_pending = bool(status_info.get("last_image_loading")) or (
        bool(status_info.get("last_has_generated_image"))
        and not bool(status_info.get("last_image_ready"))
    )
    return (
        not status_info.get("has_stop_button")
        and bool(status_info.get("has_busy_markdown"))
        and not status_info.get("last_has_actions")
        and not image_pending
    )


async def _handle_generating_poll(
    ctx: SiteContext,
    status_info: dict[str, Any],
    tracker: _TurnStallTracker,
    *,
    timeout: float,
) -> None:
    now = time.monotonic()
    if not _is_post_stream_stalled(status_info):
        tracker.reset()
        if ctx.concurrent_sessions and float(timeout) > 15.0 and (now - tracker.last_activate_at) >= 18.0:
            if nudged := await _nudge_background_tab(ctx):
                tracker.last_activate_at = nudged
        return

    tracker.post_stream_polls += 1
    cur_len = len(str(status_info.get("last_text") or ""))
    if tracker.stuck_since is None or tracker.stuck_text_len != cur_len:
        tracker.stuck_since = now
        tracker.stuck_text_len = cur_len
    if tracker.post_stream_polls in (3, 10, 20):
        if nudged := await _nudge_background_tab(ctx, hold_for_flush=0.4):
            tracker.last_activate_at = nudged
    elif (
        float(timeout) >= 60.0
        and tracker.post_stream_polls >= 30
        and tracker.stuck_since is not None
        and (now - tracker.stuck_since) >= 45.0
    ):
        raise SiteError(
            "generation_failed",
            "Gemini generation stream stalled after Stop disappeared without finalizing response",
            details={**status_info, "target_id": ctx.target_id},
        )


def _raise_if_status_error(status_info: dict[str, Any]) -> None:
    if status_info.get("state") == "error":
        raise SiteError(
            str(status_info.get("error_code") or "generation_failed"),
            str(status_info.get("error_message") or "Gemini generation failed"),
            details=status_info,
        )


async def _wait_turn_completed(
    ctx: SiteContext,
    *,
    pre_count: int,
    timeout: float,
    prompt_preview: str = "",
    expect_image: bool = False,
) -> dict[str, Any]:
    """Poll Gemini until generation completes or fails; never auto-retry on timeout.

    Do not enter ``ctx.render_wait`` here: suspending compositor timers delays
    Angular's post-stream markdown fade-out, keeping ``aria-busy="true"`` active.
    """
    deadline = time.monotonic() + max(0.01, float(timeout))
    tracker = _TurnStallTracker(last_activate_at=time.monotonic())
    no_img_since: float | None = None
    while True:
        status_info = await read_status(ctx)
        state = status_info.get("state")
        _raise_if_status_error(status_info)
        turns_advanced = int(status_info.get("user_turns") or 0) > pre_count
        if state == "completed" and (turns_advanced or pre_count == 0):
            settled, no_img_since = await _check_image_expectation(
                ctx, status_info, expect_image=expect_image, no_img_since=no_img_since, deadline=deadline
            )
            if settled:
                return status_info
            continue
        no_img_since = None
        if state == "generating":
            await _handle_generating_poll(ctx, status_info, tracker, timeout=timeout)
        else:
            tracker.reset()
        if time.monotonic() >= deadline:
            raise SiteError(
                "submitted_outcome_unknown",
                f"prompt submitted cleanly, but Gemini did not finish within {timeout:.2f}s (latest state={state!r})",
                details={
                    "target_id": ctx.target_id,
                    "chat_id": status_info.get("chat_id"),
                    "url": status_info.get("url"),
                    "state": state,
                    "user_turns": status_info.get("user_turns"),
                    "model_turns": status_info.get("model_turns"),
                    "prompt_preview": prompt_preview[:120],
                },
            )
        await asyncio.sleep(_sleep_step(ctx, 1.0 if float(timeout) > 60.0 else 0.5))


async def _check_image_expectation(
    ctx: SiteContext,
    status_info: dict[str, Any],
    *,
    expect_image: bool,
    no_img_since: float | None,
    deadline: float,
) -> tuple[bool, float | None]:
    if not expect_image or status_info.get("last_has_generated_image"):
        return True, no_img_since
    reply_txt = str(status_info.get("last_text") or "").strip()
    if reply_txt and classify_gemini_error(reply_txt) != "generation_failed":
        return True, no_img_since
    now = time.monotonic()
    started = no_img_since if no_img_since is not None else now
    settle_limit = 2.5 if reply_txt else 12.0
    if now - started < settle_limit and now < deadline:
        await asyncio.sleep(_sleep_step(ctx, 0.5))
        return False, started
    return True, started


def _ack_confirmed(status_ack: dict[str, Any], pre_count: int) -> bool:
    """True only when the ack proves *this* submission registered."""
    if int(status_ack.get("user_turns") or 0) > pre_count:
        return True
    if status_ack.get("state") == "generating" and (
        status_ack.get("has_stop_button") or status_ack.get("has_busy_markdown")
    ):
        return True
    return pre_count == 0 and status_ack.get("state") in ("generating", "completed")


def _finish_no_wait(
    status_ack: dict[str, Any], prompt: str, pre_count: int, **extra: Any
) -> dict[str, Any]:
    if status_ack.get("state") == "error":
        raise SiteError(
            str(status_ack.get("error_code") or "generation_failed"),
            str(status_ack.get("error_message") or "Gemini generation failed"),
            details=status_ack,
        )
    if not _ack_confirmed(status_ack, pre_count):
        raise SiteError(
            "submitted_outcome_unknown",
            "prompt was sent but Gemini did not register the new turn in time; "
            "check chat-status before resending (never auto-retried)",
            details={
                "target_id": extra.get("target_id"),
                "prompt_preview": prompt[:120],
                "pre_count": pre_count,
                "state": status_ack.get("state"),
                "user_turns": status_ack.get("user_turns"),
                "chat_id": status_ack.get("chat_id"),
                "url": status_ack.get("url"),
            },
        )
    user_turns = int(status_ack.get("user_turns") or 0)
    return {
        "submitted": True,
        "chat_id": status_ack.get("chat_id"),
        "url": status_ack.get("url"),
        "state": status_ack.get("state") or "generating",
        "user_prompt": prompt,
        "turn_count": user_turns if user_turns > pre_count else pre_count + 1,
        **extra,
    }


async def _switch_to_chat_param(
    ctx: SiteContext, params: dict[str, Any], *, timeout: float = 20.0
) -> tuple[dict[str, Any], str | None]:
    await apply_target_param(ctx, params)
    chat_arg = str(params.get("chat") or "").strip()
    new_tab = bool(params.get("new_tab"))
    if not chat_arg:
        if new_tab and not ctx.pinned_target:
            async with ctx.ui_lock(timeout=max(30.0, timeout)):
                acct = await _ensure_gemini_ready(
                    ctx, target_url=GEMINI_HOME, use_new_tab=True, navigate_if_away=True
                )
                return acct, acct.get("chat_id")
        acct = await _ensure_gemini_ready(ctx, navigate_if_away=True)
        return acct, acct.get("chat_id")
    # Fast lock-free path when an open tab already holds the exact chat_id.
    direct_cid = extract_chat_id(chat_arg)
    if direct_cid and not new_tab and not ctx.pinned_target:
        existing_tid = await _find_tab_for_chat(ctx, direct_cid)
        if existing_tid:
            await ctx.session.adopt(existing_tid)
            ctx.target_id = existing_tid
            acct, _status_info, _turns_probe = await ensure_chat_target(
                ctx, direct_cid, timeout_ms=int(timeout * 1000)
            )
            return acct, direct_cid
    async with ctx.ui_lock(timeout=max(30.0, timeout)):
        cid, _ = await resolve_or_ready_chat_id(ctx, chat_arg)
        acct, _status_info, _turns_probe = await ensure_chat_target(
            ctx, cid, timeout_ms=int(timeout * 1000), new_tab=new_tab
        )
    return acct, cid


async def _status(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    await apply_target_param(ctx, params)
    acct = await _ensure_gemini_ready(ctx, navigate_if_away=True)
    status_info = await read_status(ctx)
    return {
        "target_id": ctx.target_id,
        "logged_in": True,
        "account": acct.get("account") or "",
        "plan": acct.get("plan") or "",
        "active_mode": acct.get("active_mode") or "",
        "url": acct.get("url") or GEMINI_HOME,
        "chat_id": acct.get("chat_id"),
        "has_textbox": bool(acct.get("has_textbox")),
        "state": status_info.get("state") or "idle",
    }


async def _models(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    await apply_target_param(ctx, params)
    async with ctx.ui_lock():
        acct = await _ensure_gemini_ready(ctx, navigate_if_away=True)
        modes = await open_mode_menu(ctx)
        levels = await open_thinking_levels(ctx)
        await _close_menus(ctx, presses=2 if levels else 1)
    out: dict[str, Any] = {
        "target_id": ctx.target_id,
        "active_mode": acct.get("active_mode") or "",
        "count": len(modes),
        "models": modes,
    }
    if levels:
        out["thinking_levels"] = levels
    return out


async def _new_chat(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    wait_timeout = float(params.get("wait_timeout") or 20.0)
    temp = bool(params.get("temp"))
    new_tab = bool(params.get("new_tab"))
    mode = str(params.get("mode") or "").strip()
    async with ctx.ui_lock(timeout=max(30.0, wait_timeout)):
        await apply_target_param(ctx, params)
        acct = await open_clean_new_chat(ctx, new_tab=new_tab, timeout_ms=int(wait_timeout * 1000))
        if temp:
            await _click_located(
                ctx,
                lambda: _locate_button(
                    ctx,
                    dom_selector=(
                        'button:has(mat-icon[fonticon="gemini_chat_temp"]), '
                        'button:has(mat-icon[data-mat-icon-name="gemini_chat_temp"])'
                    ),
                    labels=("开启临时对话", "Temporary chat"),
                ),
                timeout=5.0,
                error_message="temporary chat toggle button not found on Gemini page",
            )
            if step := min(0.4, max(0.0, ctx.poll_interval)):
                await asyncio.sleep(step)
        selected_mode = (
            str((await select_mode(ctx, mode)).get("name") or mode)
            if mode
            else str(acct.get("active_mode") or "")
        )
        acct_after = await ctx.evaluate(_JS_ACCOUNT_PROBE) or {}
        status_info = await read_status(ctx)
    return {
        "target_id": ctx.target_id,
        "chat_id": acct_after.get("chat_id"),
        "url": acct_after.get("url") or GEMINI_HOME,
        "mode": acct_after.get("active_mode") or selected_mode,
        "temp": temp,
        "state": status_info.get("state") or "idle",
    }


async def _chats(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    await apply_target_param(ctx, params)
    raw_limit = params.get("limit")
    limit = 32 if raw_limit is None else int(raw_limit)
    if limit < 1:
        raise SiteError("invalid_params", "--limit must be >= 1")
    query = str(params.get("query") or "").strip() or None
    async with ctx.ui_lock():
        await _ensure_gemini_ready(ctx, navigate_if_away=True)
        rows, total_loaded = await collect_chats(
            ctx, limit=limit, query=query, include_all=bool(params.get("include_all"))
        )
    return {"target_id": ctx.target_id, "count": len(rows), "total_loaded": total_loaded, "query": query, "chats": rows}


async def _select_chat(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    chat_arg = str(params.get("chat") or "").strip()
    if not chat_arg:
        raise SiteError("invalid_params", "--chat is required")
    wait_timeout = float(params.get("wait_timeout") or 20.0)
    new_tab = bool(params.get("new_tab"))
    async with ctx.ui_lock(timeout=max(30.0, wait_timeout)):
        await apply_target_param(ctx, params)
        cid, resolved_title = await resolve_or_ready_chat_id(ctx, chat_arg)
        _acct, status_info, turns_probe = await ensure_chat_target(
            ctx, cid, timeout_ms=int(wait_timeout * 1000), new_tab=new_tab
        )
        activator = getattr(ctx.session, "activate", None)
        if activator is not None and ctx.target_id:
            await activator(ctx.target_id)
    landed_url = str(turns_probe.get("url") or status_info.get("url") or "")
    turns = list(turns_probe.get("turns") or [])
    return {
        "target_id": ctx.target_id,
        "chat_id": cid,
        "url": landed_url or f"{GEMINI_HOME}/{cid}",
        "title": turns_probe.get("title") or resolved_title,
        "state": status_info.get("state") or "idle",
        "turn_count": len(turns),
        "turns": turns,
    }


async def _chat_status(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    await _switch_to_chat_param(ctx, params)
    info = await read_status(ctx)
    return {"target_id": ctx.target_id, **info}


async def _settle_after_input(ctx: SiteContext) -> None:
    """Brief pause letting the composer render its send button after input."""
    if step := min(0.25, max(0.0, ctx.poll_interval)):
        await asyncio.sleep(step)


def _completed_turn_payload(
    turns_probe: dict[str, Any],
    final_status: dict[str, Any],
    prompt: str,
    *,
    target_id: str | None = None,
    extra: dict[str, Any] | None = None,
    include_generated: bool = False,
) -> dict[str, Any]:
    """Build the synchronous send/send-image success payload from the latest turn."""
    turns = list(turns_probe.get("turns") or [])
    latest = turns[-1] if turns else {}
    payload: dict[str, Any] = {
        "submitted": True,
        "target_id": target_id,
        **(extra or {}),
        "chat_id": turns_probe.get("chat_id") or final_status.get("chat_id"),
        "url": turns_probe.get("url") or final_status.get("url"),
        "state": "completed",
        "turn_index": len(turns) - 1 if turns else 0,
        "user_prompt": latest.get("user_prompt") or prompt,
        "reply": latest.get("reply") or "",
    }
    if include_generated:
        payload["generated_images"] = latest.get("generated_images") or []
    return payload


def _resolve_selected_turn(params: dict[str, Any], turns: list[dict[str, Any]]) -> tuple[int, dict[str, Any]]:
    """Resolve ``--turn``/``--turn-index`` (default latest) to ``(index, turn)``."""
    raw_idx = params.get("turn_index") if params.get("turn_index") is not None else params.get("turn")
    turn_idx = -1 if raw_idx is None else int(raw_idx)
    try:
        resolved_idx = list(range(len(turns)))[turn_idx]
    except IndexError as exc:
        raise SiteError("invalid_params", f"turn_index {turn_idx} out of range (turns={len(turns)})") from exc
    return resolved_idx, turns[resolved_idx]


def _build_reply_payload(
    turns_probe: dict[str, Any],
    status_info: dict[str, Any],
    selected: dict[str, Any],
    resolved_idx: int,
    *,
    target_id: str | None = None,
    turn_count: int,
    all_turns: bool,
    turns: list[dict[str, Any]],
) -> dict[str, Any]:
    """Assemble the reply payload, surfacing top-level errors when present."""
    payload: dict[str, Any] = {
        "target_id": target_id,
        "chat_id": turns_probe.get("chat_id") or status_info.get("chat_id"),
        "url": turns_probe.get("url") or status_info.get("url"),
        "title": turns_probe.get("title") or "",
        "state": status_info.get("state") or "completed",
        "turn_count": turn_count,
        "turn_index": resolved_idx,
        "user_prompt": selected.get("user_prompt") or "",
        "reply": selected.get("reply") or "",
        "uploaded_images": selected.get("uploaded_images") or [],
        "generated_images": selected.get("generated_images") or [],
    }
    if status_info.get("state") == "error":
        payload["error_code"] = status_info.get("error_code") or "generation_failed"
        payload["error_message"] = status_info.get("error_message") or ""
    if all_turns:
        payload["turns"] = turns
    return payload


def _validate_create_params(params: dict[str, Any]) -> tuple[str, Path, list[Path], float]:
    """Validate create-image prompt/out/ref-image params before touching the page."""
    prompt = str(params.get("prompt") or "")
    out_raw = str(params.get("out") or "").strip()
    if not prompt.strip():
        raise SiteError("invalid_params", "--prompt must not be empty")
    if not out_raw:
        raise SiteError("invalid_params", "--out is required")
    dest = Path(out_raw).expanduser()
    if dest.exists() and dest.is_dir():
        raise SiteError("invalid_params", f"--out is an existing directory: {out_raw}")
    ref_paths = (
        normalize_image_paths({"image": params.get("ref_image"), "images": params.get("ref_images")})
        if (params.get("ref_image") or params.get("ref_images"))
        else []
    )
    return prompt, dest, ref_paths, float(params.get("wait_timeout") or 180.0)


def _require_generated_turn(
    turns_probe: dict[str, Any], final_status: dict[str, Any]
) -> tuple[int, dict[str, Any], list[dict[str, Any]]]:
    """Return ``(index, latest_turn, turns)`` or raise the diagnosed generation error."""
    turns = list(turns_probe.get("turns") or [])
    if not turns:
        raise SiteError("generation_failed", "Gemini finished without returning a response turn")
    resolved_idx = len(turns) - 1
    latest = turns[resolved_idx]
    if not list(latest.get("generated_images") or []):
        reply_text = str(latest.get("reply") or "")
        raise SiteError(
            classify_gemini_error(reply_text),
            f"Gemini did not generate an image: {reply_text[:240] or 'empty response'}",
            details={"chat_id": turns_probe.get("chat_id") or final_status.get("chat_id"), "url": turns_probe.get("url") or final_status.get("url"), "reply": reply_text},
        )
    return resolved_idx, latest, turns


async def _send(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    prompt = str(params.get("prompt") or "")
    if not prompt.strip():
        raise SiteError("invalid_params", "--prompt must not be empty")
    no_wait = bool(params.get("no_wait")) or params.get("wait") is False
    wait_timeout = float(params.get("wait_timeout") or 120.0)
    async with ctx.ui_lock(timeout=max(45.0, min(wait_timeout, 120.0))):
        await prepare_conversation(ctx, params)
        pre_count = len((await read_turns(ctx)).get("turns") or [])
        await input_textbox(ctx, prompt)
        await _settle_after_input(ctx)
        await submit_composer(ctx)
        ack = await _wait_for_submission_ack(ctx, pre_count=pre_count)
    if no_wait:
        return _finish_no_wait(ack, prompt, pre_count, target_id=ctx.target_id)
    final_status = await _wait_turn_completed(ctx, pre_count=pre_count, timeout=wait_timeout, prompt_preview=prompt)
    turns_probe = await read_turns(ctx)
    return _completed_turn_payload(turns_probe, final_status, prompt, target_id=ctx.target_id, include_generated=True)


async def _reply(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    wait_flag = bool(params.get("wait"))
    wait_timeout = float(params.get("wait_timeout") or 120.0)
    all_turns = bool(params.get("all_turns")) or bool(params.get("all"))
    await _switch_to_chat_param(ctx, params, timeout=wait_timeout)
    status_info = await read_status(ctx)
    if wait_flag and status_info.get("state") == "generating":
        pre_done = max(0, int(status_info.get("user_turns") or 1) - 1)
        status_info = await _wait_turn_completed(ctx, pre_count=pre_done, timeout=wait_timeout)
    turns_probe = await read_turns(ctx)
    turns = list(turns_probe.get("turns") or [])
    if not turns:
        raise SiteError("target_not_found", "no conversation turns found on active Gemini page", details={"target_id": ctx.target_id, "url": turns_probe.get("url") or status_info.get("url")})
    resolved_idx, selected = _resolve_selected_turn(params, turns)
    return _build_reply_payload(
        turns_probe, status_info, selected, resolved_idx,
        target_id=ctx.target_id, turn_count=len(turns), all_turns=all_turns, turns=turns,
    )


async def _send_image(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    local_paths = normalize_image_paths(params)
    prompt = str(params.get("prompt") or "")
    no_wait = bool(params.get("no_wait")) or params.get("wait") is False
    wait_timeout = float(params.get("wait_timeout") or 120.0)
    async with ctx.ui_lock(timeout=max(45.0, min(wait_timeout, 120.0))):
        await prepare_conversation(ctx, params)
        pre_count = len((await read_turns(ctx)).get("turns") or [])
        await upload_images_to_composer(ctx, local_paths, wait_timeout=wait_timeout)
        if prompt.strip():
            await input_textbox(ctx, prompt)
            await _settle_after_input(ctx)
        await submit_composer(ctx)
        ack = await _wait_for_submission_ack(ctx, pre_count=pre_count)
    extra = {"uploaded_count": len(local_paths), "uploaded_files": [str(p) for p in local_paths]}
    if no_wait:
        return _finish_no_wait(ack, prompt, pre_count, target_id=ctx.target_id, **extra)
    final_status = await _wait_turn_completed(ctx, pre_count=pre_count, timeout=wait_timeout, prompt_preview=prompt)
    turns_probe = await read_turns(ctx)
    return _completed_turn_payload(turns_probe, final_status, prompt, target_id=ctx.target_id, extra=extra)


async def _create_image(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    prompt, dest, ref_paths, wait_timeout = _validate_create_params(params)
    async with ctx.ui_lock(timeout=max(45.0, min(wait_timeout, 120.0))):
        await prepare_conversation(ctx, params)
        await enable_image_create_tool(ctx)
        if ref_paths:
            await upload_images_to_composer(ctx, ref_paths, wait_timeout=wait_timeout)
        pre_count = len((await read_turns(ctx)).get("turns") or [])
        await input_textbox(ctx, prompt)
        await _settle_after_input(ctx)
        await submit_composer(ctx)
        await _wait_for_submission_ack(ctx, pre_count=pre_count)
    final_status = await _wait_turn_completed(ctx, pre_count=pre_count, timeout=wait_timeout, prompt_preview=prompt, expect_image=True)
    turns_probe = await read_turns(ctx)
    resolved_idx, latest, turns = _require_generated_turn(turns_probe, final_status)
    async with ctx.ui_lock(timeout=max(30.0, min(wait_timeout, 60.0))):
        dl = await download_generated_image(ctx, turns=turns, turn_index=resolved_idx, image_index=0, dest=dest, timeout=min(wait_timeout, 45.0))
    return {"target_id": ctx.target_id, "chat_id": turns_probe.get("chat_id") or final_status.get("chat_id"), "url": turns_probe.get("url") or final_status.get("url"), "state": "completed", "reply": latest.get("reply") or "", **dl}


async def _download_image(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    out_raw = str(params.get("out") or "").strip()
    if not out_raw:
        raise SiteError("invalid_params", "--out is required")
    dest = Path(out_raw).expanduser()
    wait_timeout = float(params.get("wait_timeout") or 45.0)
    image_index = int(params.get("image_index") or 0)
    raw_turn = params.get("turn_index") if params.get("turn_index") is not None else params.get("turn")
    turn_index = None if raw_turn is None else int(raw_turn)
    async with ctx.ui_lock(timeout=max(30.0, min(wait_timeout, 60.0))):
        acct, _ = await _switch_to_chat_param(ctx, params)
        turns_probe = await read_turns(ctx)
        dl = await download_generated_image(ctx, turns=list(turns_probe.get("turns") or []), turn_index=turn_index, image_index=image_index, dest=dest, timeout=wait_timeout)
    return {"target_id": ctx.target_id, "chat_id": turns_probe.get("chat_id") or acct.get("chat_id"), "url": turns_probe.get("url") or acct.get("url"), **dl}


async def _delete_chat(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    wait_timeout = float(params.get("wait_timeout") or 15.0)
    async with ctx.ui_lock(timeout=max(30.0, wait_timeout)):
        _, cid = await _switch_to_chat_param(ctx, params)
        if not cid:
            raise SiteError("invalid_params", "no active conversation open; specify --chat <id|title>")
        res = await delete_conversation_flow(ctx, cid, wait_timeout=wait_timeout)
        return {"target_id": ctx.target_id, **res}


async def _tabs(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    inspect_live = params.get("inspect", True) is not False
    targets = await ctx.session.list_targets()
    rows: list[dict[str, Any]] = []
    gemini_indices: list[int] = []
    for item in targets or []:
        tid = str(item.get("target_id") or "")
        url = str(item.get("url") or "")
        is_gem = is_gemini_url(url)
        row: dict[str, Any] = {
            "target_id": tid,
            "url": url,
            "title": str(item.get("title") or ""),
            "chat_id": extract_chat_id(url) if is_gem else None,
            "is_gemini": is_gem,
            "active": bool(item.get("active"))
            or (tid != "" and tid == getattr(ctx.session, "active_target_id", None)),
            "cleanable": bool(item.get("cleanable")),
        }
        if is_gem and inspect_live and tid:
            gemini_indices.append(len(rows))
        rows.append(row)

    async def _probe_one(idx: int) -> None:
        tid = rows[idx]["target_id"]
        try:
            st_raw = await ctx.session.extract(tid, _JS_STATUS_PROBE)
            st = classify_chat_status((st_raw or {}).get("value") or {})
            acct_raw = await ctx.session.extract(tid, _JS_ACCOUNT_PROBE)
            acct = (acct_raw or {}).get("value") or {}
            rows[idx].update(
                {
                    "state": st.get("state"),
                    "user_turns": st.get("user_turns"),
                    "model_turns": st.get("model_turns"),
                    "active_mode": acct.get("active_mode") or "",
                    "chat_id": st.get("chat_id") or rows[idx].get("chat_id"),
                }
            )
        except Exception as exc:  # noqa: BLE001 - best-effort per-tab probe
            rows[idx]["probe_error"] = str(exc)

    if gemini_indices:
        await asyncio.gather(*(_probe_one(i) for i in gemini_indices))
    return {
        "count": len(rows),
        "gemini_count": sum(1 for r in rows if r["is_gemini"]),
        "tabs": rows,
    }


async def _close_tab(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    target = str(params.get("target") or params.get("tab") or "").strip()
    chat_arg = str(params.get("chat") or "").strip()
    if not target and not chat_arg:
        raise SiteError("invalid_params", "--target or --chat is required for close-tab")
    if not target and chat_arg:
        cid = extract_chat_id(chat_arg)
        if not cid:
            raise SiteError("invalid_params", "--chat must be a chat_id or /app/<id> URL for close-tab")
        target = await _find_tab_for_chat(ctx, cid) or ""
        if not target:
            raise SiteError("target_not_found", f"no open tab found for chat {cid!r}", details={"chat_id": cid})
    closer = getattr(ctx.session, "close_target", None)
    if closer is None:
        raise SiteError("unsupported_capability", "current session does not support closing individual tabs")
    res = await closer(target)
    if not res.get("closed"):
        reason = str(res.get("reason") or "close_failed")
        code = "target_not_found" if reason == "not_found" else "tab_protected"
        raise SiteError(code, f"cannot close tab {target}: {reason}", details=res)
    if ctx.target_id == target:
        ctx.target_id = None
    return res


def _schema(props: dict[str, dict[str, Any]], *, required: list[str] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"type": "object", "properties": props}
    if required:
        out["required"] = list(required)
    return out


_TARGET_PROPS: dict[str, dict[str, Any]] = {
    "target": {"type": "string"},
    "tab": {"type": "string"},
}
_NEW_TAB_PROPS: dict[str, dict[str, Any]] = {
    **_TARGET_PROPS,
    "new_tab": {"type": "boolean"},
}


GEMINI_ADAPTER = SiteAdapter(
    name="gemini",
    aliases=("google_gemini",),
    network_policy="overseas_proxy",
    base_url=GEMINI_HOME,
    description=(
        "Google Gemini Web (gemini.google.com): multi-tab concurrent sessions/models, "
        "chat lifecycle, streaming status, image upload recognition, and AI image generation/download"
    ),
    extra={"concurrent_sessions": True},
    actions=(
        ActionDef("status", level="read", description="检验 Google 登录态、订阅等级（Pro/Ultra）、当前模式与活跃对话状态", params_schema=_schema({**_TARGET_PROPS}), handler=_status),
        ActionDef("models", level="read", description="列出可用 Gemini 模式/模型及思考程度（含可用性与锁定状态）", params_schema=_schema({**_TARGET_PROPS}), handler=_models),
        ActionDef("tabs", level="read", description="列出当前打开的全部标签页及其 Gemini 会话状态（支持并发多会话观测）", params_schema=_schema({"inspect": {"type": "boolean"}}), handler=_tabs),
        ActionDef("close-tab", level="read", description="安全关闭一个由 agent 创建的标签页（保护用户原标签与最后一个标签）", params_schema=_schema({**_TARGET_PROPS, "chat": {"type": "string"}}), handler=_close_tab),
        ActionDef("new-chat", level="read", description="新建空白对话并可选切换模式（--mode）或独立标签页（--new-tab）/临时对话（--temp）", params_schema=_schema({"mode": {"type": "string"}, "temp": {"type": "boolean"}, "wait_timeout": {"type": "number"}, **_NEW_TAB_PROPS}), handler=_new_chat),
        ActionDef("chats", level="read", description="列出侧边栏历史对话（支持滚动加载、--query 过滤与 --limit）", params_schema=_schema({"query": {"type": "string"}, "limit": {"type": "integer"}, "include_all": {"type": "boolean"}, **_TARGET_PROPS}), handler=_chats),
        ActionDef("select-chat", level="read", description="按 chat_id、URL 或唯一标题切换/聚焦对话并返回轮次摘要（优先复用已开标签）", params_schema=_schema({"chat": {"type": "string"}, "wait_timeout": {"type": "number"}, **_NEW_TAB_PROPS}, required=["chat"]), handler=_select_chat),
        ActionDef("chat-status", level="read", description="查询对话实时状态（idle / generating / completed / error 及诊断信息）", params_schema=_schema({"chat": {"type": "string"}, **_NEW_TAB_PROPS}), handler=_chat_status),
        ActionDef("send", level="write", description="发送文本消息（需 --confirm；支持多标签并发与 --mode 含 Thinking level；--no-wait 立即返回）", params_schema=_schema({"prompt": {"type": "string"}, "chat": {"type": "string"}, "mode": {"type": "string"}, "new_chat": {"type": "boolean"}, "no_wait": {"type": "boolean"}, "wait_timeout": {"type": "number"}, **_NEW_TAB_PROPS}, required=["prompt"]), handler=_send),
        ActionDef("reply", level="read", description="获取当前/指定对话或标签页的最新/指定轮次回复正文（可选 --wait / --all-turns / --turn）", params_schema=_schema({"chat": {"type": "string"}, "turn": {"type": "integer"}, "turn_index": {"type": "integer"}, "all": {"type": "boolean"}, "all_turns": {"type": "boolean"}, "wait": {"type": "boolean"}, "wait_timeout": {"type": "number"}, **_NEW_TAB_PROPS}), handler=_reply),
        ActionDef("send-image", level="write", description="上传本地图片随消息发送并等预览就绪后提交（需 --confirm；支持多张）", params_schema=_schema({"image": {"oneOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]}, "images": {"type": "array", "items": {"type": "string"}}, "prompt": {"type": "string"}, "chat": {"type": "string"}, "mode": {"type": "string"}, "new_chat": {"type": "boolean"}, "no_wait": {"type": "boolean"}, "wait_timeout": {"type": "number"}, **_NEW_TAB_PROPS}), handler=_send_image),
        ActionDef("create-image", level="write", description="启用“制作图片”工具生成 AI 图片并自动拉取保存原图到 --out（需 --confirm；可选 --ref-image）", params_schema=_schema({"prompt": {"type": "string"}, "out": {"type": "string"}, "ref_image": {"oneOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]}, "ref_images": {"type": "array", "items": {"type": "string"}}, "chat": {"type": "string"}, "mode": {"type": "string"}, "new_chat": {"type": "boolean"}, "wait_timeout": {"type": "number"}, **_NEW_TAB_PROPS}, required=["prompt", "out"]), handler=_create_image),
        ActionDef("download-image", level="read", description="对已生成图片触发官方下载按钮并拉取校验原图到 --out（不重跑生成）", params_schema=_schema({"out": {"type": "string"}, "chat": {"type": "string"}, "turn": {"type": "integer"}, "turn_index": {"type": "integer"}, "image_index": {"type": "integer"}, "wait_timeout": {"type": "number"}, **_NEW_TAB_PROPS}, required=["out"]), handler=_download_image),
        ActionDef("delete-chat", level="write", description="删除当前或指定 --chat 对话（需 --confirm）", params_schema=_schema({"chat": {"type": "string"}, "wait_timeout": {"type": "number"}, **_NEW_TAB_PROPS}), handler=_delete_chat),
    ),
)
