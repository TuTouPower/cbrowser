"""Claude Web (claude.ai) site adapter (t0407)."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .claude_dom import (
    _ensure_claude_ready,
    _find_tab_for_chat,
    _sleep_step,
    apply_target_param,
    collect_chats,
    collect_models_and_effort,
    enrich_account_info,
    ensure_chat_target,
    is_claude_url,
    open_clean_new_chat,
    prepare_conversation,
    read_status,
    read_turns,
    resolve_or_ready_chat_id,
    select_model_and_effort,
)
from .claude_actions import (
    delete_conversation_flow,
    input_textbox,
    normalize_file_paths,
    pin_conversation_flow,
    rename_conversation_flow,
    stop_generation_flow,
    submit_composer,
    upload_files_to_composer,
)
from .claude_download import download_session_file, list_session_files
from .claude_probes import (
    CLAUDE_HOME,
    _JS_ACCOUNT_PROBE,
    _JS_STATUS_PROBE,
    classify_chat_status,
    extract_chat_id,
)
from .errors import SiteError
from .registry import ActionDef, SiteAdapter
from .runtime import SiteContext

__all__ = [
    "CLAUDE_ADAPTER",
    "CLAUDE_HOME",
    "classify_chat_status",
    "extract_chat_id",
]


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
    except Exception:  # noqa: BLE001 - best-effort unthrottle
        return None


def _ack_confirmed(status_ack: dict[str, Any], pre_count: int) -> bool:
    if int(status_ack.get("user_turns") or 0) > pre_count:
        return True
    if status_ack.get("state") == "generating" and (
        status_ack.get("has_stop_button") or status_ack.get("is_streaming")
    ):
        return True
    return pre_count == 0 and status_ack.get("state") in ("generating", "completed")


async def _wait_for_submission_ack(
    ctx: SiteContext, *, pre_count: int, timeout: float = 10.0
) -> dict[str, Any]:
    deadline = time.monotonic() + min(timeout, 12.0)
    last_status = await read_status(ctx)
    while True:
        if _ack_confirmed(last_status, pre_count) or last_status.get("state") == "error":
            return last_status
        if time.monotonic() >= deadline:
            return last_status
        await asyncio.sleep(_sleep_step(ctx, 0.25))
        last_status = await read_status(ctx)


def _raise_if_status_error(status_info: dict[str, Any]) -> None:
    if status_info.get("state") == "error":
        raise SiteError(
            str(status_info.get("error_code") or "generation_failed"),
            str(status_info.get("error_message") or "Claude generation failed"),
            details=status_info,
        )


def _is_post_stream_stalled(status_info: dict[str, Any]) -> bool:
    return (
        not status_info.get("has_stop_button")
        and bool(status_info.get("is_streaming"))
        and not status_info.get("has_message_actions")
        and not status_info.get("stopped_by_user")
    )


async def _handle_generating_poll(
    ctx: SiteContext, status_info: dict[str, Any], tracker: _TurnStallTracker, *, timeout: float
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
            "Claude generation stream stalled after Stop disappeared without finalizing response",
            details={**status_info, "target_id": ctx.target_id},
        )


async def _wait_turn_completed(
    ctx: SiteContext, *, pre_count: int, timeout: float, prompt_preview: str = ""
) -> dict[str, Any]:
    deadline = time.monotonic() + max(0.01, float(timeout))
    tracker = _TurnStallTracker(last_activate_at=time.monotonic())
    while True:
        status_info = await read_status(ctx)
        state = status_info.get("state")
        _raise_if_status_error(status_info)
        turns_advanced = int(status_info.get("user_turns") or 0) > pre_count
        if state == "completed" and (turns_advanced or pre_count == 0):
            return status_info
        if state == "generating":
            await _handle_generating_poll(ctx, status_info, tracker, timeout=timeout)
        else:
            tracker.reset()
        if time.monotonic() >= deadline:
            raise SiteError(
                "submitted_outcome_unknown",
                f"prompt submitted cleanly, but Claude did not finish within {timeout:.2f}s (latest state={state!r})",
                details={
                    "target_id": ctx.target_id,
                    "chat_id": status_info.get("chat_id"),
                    "url": status_info.get("url"),
                    "state": state,
                    "user_turns": status_info.get("user_turns"),
                    "assistant_turns": status_info.get("assistant_turns"),
                    "prompt_preview": prompt_preview[:120],
                },
            )
        await asyncio.sleep(_sleep_step(ctx, 1.0 if float(timeout) > 60.0 else 0.5))


def _finish_no_wait(
    status_ack: dict[str, Any], prompt: str, pre_count: int, **extra: Any
) -> dict[str, Any]:
    _raise_if_status_error(status_ack)
    if not _ack_confirmed(status_ack, pre_count):
        raise SiteError(
            "submitted_outcome_unknown",
            "prompt was sent but Claude did not register the new turn in time; "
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
                acct = await _ensure_claude_ready(
                    ctx, target_url=CLAUDE_HOME, use_new_tab=True, navigate_if_away=True
                )
                return acct, acct.get("chat_id")
        acct = await _ensure_claude_ready(ctx, navigate_if_away=True)
        return acct, acct.get("chat_id")
    direct_cid = extract_chat_id(chat_arg)
    if direct_cid and not new_tab and not ctx.pinned_target:
        existing_tid = await _find_tab_for_chat(ctx, direct_cid)
        if existing_tid:
            await ctx.session.adopt(existing_tid)
            ctx.target_id = existing_tid
            acct, _, _ = await ensure_chat_target(ctx, direct_cid, timeout_ms=int(timeout * 1000))
            return acct, direct_cid
    async with ctx.ui_lock(timeout=max(30.0, timeout)):
        cid, _ = await resolve_or_ready_chat_id(ctx, chat_arg)
        acct, _, _ = await ensure_chat_target(
            ctx, cid, timeout_ms=int(timeout * 1000), new_tab=new_tab
        )
    return acct, cid


async def _status(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    await apply_target_param(ctx, params)
    acct = await _ensure_claude_ready(ctx, navigate_if_away=True)
    status_info = await read_status(ctx)
    return {
        "target_id": ctx.target_id,
        "logged_in": True,
        "account": acct.get("account") or "",
        "plan": acct.get("plan") or "",
        "active_model": acct.get("active_model") or "",
        "active_effort": acct.get("active_effort") or "",
        "incognito": bool(acct.get("incognito")),
        "url": acct.get("url") or CLAUDE_HOME,
        "chat_id": acct.get("chat_id"),
        "has_textbox": bool(acct.get("has_textbox")),
        "state": status_info.get("state") or "idle",
    }


async def _models(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    await apply_target_param(ctx, params)
    async with ctx.ui_lock():
        acct = await _ensure_claude_ready(ctx, navigate_if_away=True)
        catalog = await collect_models_and_effort(ctx)
    models = catalog["models"]
    effort_levels = catalog["effort_levels"]
    return {
        "target_id": ctx.target_id,
        "active_model": acct.get("active_model") or "",
        "active_effort": acct.get("active_effort") or "",
        "count": len(models),
        "models": models,
        "effort_levels": effort_levels,
    }


async def _new_chat(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    wait_timeout = float(params.get("wait_timeout") or 20.0)
    incognito = bool(params.get("incognito")) or bool(params.get("temp"))
    new_tab = bool(params.get("new_tab"))
    model = str(params.get("model") or "").strip()
    effort = str(params.get("effort") or "").strip()
    mode = str(params.get("mode") or "").strip()
    async with ctx.ui_lock(timeout=max(30.0, wait_timeout)):
        await apply_target_param(ctx, params)
        acct = await open_clean_new_chat(
            ctx, new_tab=new_tab, incognito=incognito, timeout_ms=int(wait_timeout * 1000)
        )
        if model or effort or mode:
            await select_model_and_effort(ctx, model=model, effort=effort, mode=mode)
        acct_after = enrich_account_info(await ctx.evaluate(_JS_ACCOUNT_PROBE))
        status_info = await read_status(ctx)
    return {
        "target_id": ctx.target_id,
        "chat_id": acct_after.get("chat_id"),
        "url": acct_after.get("url") or CLAUDE_HOME,
        "model": acct_after.get("active_model") or acct.get("active_model") or "",
        "effort": acct_after.get("active_effort") or acct.get("active_effort") or "",
        "incognito": bool(acct_after.get("incognito")) or incognito,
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
        await _ensure_claude_ready(ctx, navigate_if_away=True)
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
        _, status_info, turns_probe = await ensure_chat_target(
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
        "url": landed_url or f"https://claude.ai/chat/{cid}",
        "title": turns_probe.get("title") or resolved_title,
        "state": status_info.get("state") or "idle",
        "turn_count": len(turns),
        "turns": turns,
    }


async def _chat_status(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    await _switch_to_chat_param(ctx, params)
    return {"target_id": ctx.target_id, **(await read_status(ctx))}


async def _settle_after_input(ctx: SiteContext) -> None:
    if step := min(0.25, max(0.0, ctx.poll_interval)):
        await asyncio.sleep(step)


def _completed_turn_payload(
    turns_probe: dict[str, Any],
    final_status: dict[str, Any],
    prompt: str,
    *,
    target_id: str | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    turns = list(turns_probe.get("turns") or [])
    latest = turns[-1] if turns else {}
    return {
        "submitted": True,
        "target_id": target_id,
        **(extra or {}),
        "chat_id": turns_probe.get("chat_id") or final_status.get("chat_id"),
        "url": turns_probe.get("url") or final_status.get("url"),
        "state": "completed",
        "turn_index": len(turns) - 1 if turns else 0,
        "user_prompt": latest.get("user_prompt") or prompt,
        "reply": latest.get("reply") or "",
        "thinking": latest.get("thinking") or "",
        "turn_statuses": latest.get("turn_statuses") or [],
        "artifacts": latest.get("artifacts") or [],
        "stopped_by_user": bool(latest.get("stopped_by_user") or final_status.get("stopped_by_user")),
    }


async def _submit_message_flow(
    ctx: SiteContext,
    params: dict[str, Any],
    *,
    prompt: str,
    local_paths: list[Path],
    require_images: bool,
) -> dict[str, Any]:
    no_wait = bool(params.get("no_wait")) or params.get("wait") is False
    wait_timeout = float(params.get("wait_timeout") or 120.0)
    async with ctx.ui_lock(timeout=max(45.0, min(wait_timeout, 120.0))):
        await prepare_conversation(ctx, params)
        pre_count = len((await read_turns(ctx)).get("turns") or [])
        if local_paths:
            await upload_files_to_composer(
                ctx, local_paths, wait_timeout=wait_timeout, require_images=require_images
            )
        if prompt.strip():
            await input_textbox(ctx, prompt)
            await _settle_after_input(ctx)
        await submit_composer(ctx)
        ack = await _wait_for_submission_ack(ctx, pre_count=pre_count)
    extra = (
        {"uploaded_count": len(local_paths), "uploaded_files": [str(p) for p in local_paths]}
        if local_paths
        else {}
    )
    if no_wait:
        return _finish_no_wait(ack, prompt, pre_count, target_id=ctx.target_id, **extra)
    final_status = await _wait_turn_completed(ctx, pre_count=pre_count, timeout=wait_timeout, prompt_preview=prompt)
    turns_probe = await read_turns(ctx)
    return _completed_turn_payload(turns_probe, final_status, prompt, target_id=ctx.target_id, extra=extra)


async def _send(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    prompt = str(params.get("prompt") or "")
    local_paths = normalize_file_paths(params, require_images=False, require_any=False)
    if not prompt.strip() and not local_paths:
        raise SiteError("invalid_params", "--prompt must not be empty")
    return await _submit_message_flow(ctx, params, prompt=prompt, local_paths=local_paths, require_images=False)


async def _send_image(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    local_paths = normalize_file_paths(params, require_images=True, require_any=True)
    prompt = str(params.get("prompt") or "")
    return await _submit_message_flow(ctx, params, prompt=prompt, local_paths=local_paths, require_images=True)


async def _send_file(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    local_paths = normalize_file_paths(params, require_images=False, require_any=True)
    prompt = str(params.get("prompt") or "")
    return await _submit_message_flow(ctx, params, prompt=prompt, local_paths=local_paths, require_images=False)


async def _stop(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    wait_timeout = float(params.get("wait_timeout") or 15.0)
    async with ctx.ui_lock(timeout=max(20.0, wait_timeout)):
        await _switch_to_chat_param(ctx, params)
        res = await stop_generation_flow(ctx, wait_timeout=wait_timeout)
        return {"target_id": ctx.target_id, **res}


def _resolve_selected_turn(params: dict[str, Any], turns: list[dict[str, Any]]) -> tuple[int, dict[str, Any]]:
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
        "thinking": selected.get("thinking") or "",
        "turn_statuses": selected.get("turn_statuses") or [],
        "uploaded_files": selected.get("uploaded_files") or [],
        "uploaded_images": selected.get("uploaded_images") or [],
        "artifacts": selected.get("artifacts") or [],
        "stopped_by_user": bool(selected.get("stopped_by_user") or status_info.get("stopped_by_user")),
    }
    if status_info.get("state") == "error":
        payload["error_code"] = status_info.get("error_code") or "generation_failed"
        payload["error_message"] = status_info.get("error_message") or ""
    if all_turns:
        payload["turns"] = turns
    return payload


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
        raise SiteError(
            "target_not_found",
            "no conversation turns found on active Claude page",
            details={"target_id": ctx.target_id, "url": turns_probe.get("url") or status_info.get("url")},
        )
    resolved_idx, selected = _resolve_selected_turn(params, turns)
    return _build_reply_payload(
        turns_probe,
        status_info,
        selected,
        resolved_idx,
        target_id=ctx.target_id,
        turn_count=len(turns),
        all_turns=all_turns,
        turns=turns,
    )


async def _files(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    async with ctx.ui_lock(timeout=30.0):
        acct, cid = await _switch_to_chat_param(ctx, params)
        listing = await list_session_files(ctx)
    return {
        "target_id": ctx.target_id,
        "chat_id": listing.get("chat_id") or cid,
        "url": acct.get("url") or "",
        "count": listing.get("count", 0),
        "files": listing.get("files") or [],
    }


async def _download_file(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    out_raw = str(params.get("out") or "").strip()
    if not out_raw:
        raise SiteError("invalid_params", "--out is required")
    dest = Path(out_raw).expanduser()
    file_query = str(params.get("file") or params.get("name") or "").strip()
    raw_idx = params.get("index")
    index = None if raw_idx is None else int(raw_idx)
    wait_timeout = float(params.get("wait_timeout") or 45.0)
    async with ctx.ui_lock(timeout=max(30.0, min(wait_timeout, 60.0))):
        acct, cid = await _switch_to_chat_param(ctx, params)
        dl = await download_session_file(
            ctx, file_query=file_query, index=index, dest=dest, timeout=wait_timeout
        )
    return {
        "target_id": ctx.target_id,
        "chat_id": cid or acct.get("chat_id"),
        "url": acct.get("url") or "",
        **dl,
    }


async def _rename_chat(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    new_title = str(params.get("title") or "").strip()
    if not new_title:
        raise SiteError("invalid_params", "--title must not be empty")
    wait_timeout = float(params.get("wait_timeout") or 15.0)
    async with ctx.ui_lock(timeout=max(30.0, wait_timeout)):
        _, cid = await _switch_to_chat_param(ctx, params)
        if not cid:
            raise SiteError("invalid_params", "no active conversation open; specify --chat <id|title>")
        res = await rename_conversation_flow(ctx, cid, new_title, wait_timeout=wait_timeout)
        return {"target_id": ctx.target_id, **res}


async def _pin_chat(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    unpin = bool(params.get("unpin"))
    wait_timeout = float(params.get("wait_timeout") or 15.0)
    async with ctx.ui_lock(timeout=max(30.0, wait_timeout)):
        _, cid = await _switch_to_chat_param(ctx, params)
        if not cid:
            raise SiteError("invalid_params", "no active conversation open; specify --chat <id|title>")
        res = await pin_conversation_flow(ctx, cid, unpin=unpin, wait_timeout=wait_timeout)
        return {"target_id": ctx.target_id, **res}


async def _delete_chat(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    wait_timeout = float(params.get("wait_timeout") or 15.0)
    async with ctx.ui_lock(timeout=max(30.0, wait_timeout)):
        _, cid = await _switch_to_chat_param(ctx, params)
        if not cid:
            raise SiteError("invalid_params", "no active conversation open; specify --chat <id|title>")
        res = await delete_conversation_flow(ctx, cid, wait_timeout=wait_timeout)
        return {"target_id": ctx.target_id, **res}


async def _probe_claude_tab(ctx: SiteContext, row: dict[str, Any]) -> None:
    tid = row["target_id"]
    try:
        st_raw = await ctx.session.extract(tid, _JS_STATUS_PROBE)
        st = classify_chat_status((st_raw or {}).get("value") or {})
        acct_raw = await ctx.session.extract(tid, _JS_ACCOUNT_PROBE)
        acct = enrich_account_info((acct_raw or {}).get("value") or {})
        row.update(
            {
                "state": st.get("state"),
                "user_turns": st.get("user_turns"),
                "assistant_turns": st.get("assistant_turns"),
                "active_model": acct.get("active_model") or "",
                "active_effort": acct.get("active_effort") or "",
                "incognito": bool(acct.get("incognito")),
                "chat_id": st.get("chat_id") or row.get("chat_id"),
            }
        )
    except Exception as exc:  # noqa: BLE001 - best-effort tab probe
        row["probe_error"] = str(exc)


async def _tabs(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    inspect_live = params.get("inspect", True) is not False
    targets = await ctx.session.list_targets()
    rows: list[dict[str, Any]] = []
    claude_rows: list[dict[str, Any]] = []
    for item in targets or []:
        tid = str(item.get("target_id") or "")
        url = str(item.get("url") or "")
        is_claude = is_claude_url(url)
        row: dict[str, Any] = {
            "target_id": tid,
            "url": url,
            "title": str(item.get("title") or ""),
            "chat_id": extract_chat_id(url) if is_claude else None,
            "is_claude": is_claude,
            "active": bool(item.get("active"))
            or (tid != "" and tid == getattr(ctx.session, "active_target_id", None)),
            "cleanable": bool(item.get("cleanable")),
        }
        rows.append(row)
        if is_claude and inspect_live and tid:
            claude_rows.append(row)
    if claude_rows:
        await asyncio.gather(*(_probe_claude_tab(ctx, r) for r in claude_rows))
    return {"count": len(rows), "claude_count": sum(1 for r in rows if r["is_claude"]), "tabs": rows}


async def _close_tab(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    target = str(params.get("target") or params.get("tab") or "").strip()
    chat_arg = str(params.get("chat") or "").strip()
    if not target and not chat_arg:
        raise SiteError("invalid_params", "--target or --chat is required for close-tab")
    if not target and chat_arg:
        cid = extract_chat_id(chat_arg)
        if not cid:
            raise SiteError("invalid_params", "--chat must be a chat_id or /chat/<uuid> URL for close-tab")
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


_TARGET_PROPS: dict[str, dict[str, Any]] = {"target": {"type": "string"}, "tab": {"type": "string"}}
_NEW_TAB_PROPS: dict[str, dict[str, Any]] = {**_TARGET_PROPS, "new_tab": {"type": "boolean"}}
_MODEL_PROPS: dict[str, dict[str, Any]] = {"model": {"type": "string"}, "effort": {"type": "string"}, "mode": {"type": "string"}}
_CHAT_SWITCH_PROPS: dict[str, dict[str, Any]] = {"chat": {"type": "string"}, "wait_timeout": {"type": "number"}, **_NEW_TAB_PROPS}

CLAUDE_ADAPTER = SiteAdapter(
    name="claude",
    aliases=("claude_ai", "anthropic_claude"),
    network_policy="overseas_proxy",
    base_url=CLAUDE_HOME,
    description=(
        "Claude Web (claude.ai): multi-tab concurrent sessions, models & Effort levels, "
        "chat lifecycle (new/select/rename/pin/delete), streaming status/stop, image & file upload, and Files download"
    ),
    extra={"concurrent_sessions": True},
    actions=(
        ActionDef("status", level="read", description="核验 Claude 登录态、套餐等级、当前模型、思考强度（Effort）与活跃对话状态", params_schema=_schema({**_TARGET_PROPS}), handler=_status),
        ActionDef("models", level="read", description="列出全部可用/锁定模型（含 More models）及 Effort 思考强度档位", params_schema=_schema({**_TARGET_PROPS}), handler=_models),
        ActionDef("tabs", level="read", description="列出当前全部标签页及 Claude 会话状态（支持多标签并发观测）", params_schema=_schema({"inspect": {"type": "boolean"}}), handler=_tabs),
        ActionDef("close-tab", level="read", description="安全关闭一个由 agent 创建的标签页（保护用户原标签与末标签）", params_schema=_schema({**_TARGET_PROPS, "chat": {"type": "string"}}), handler=_close_tab),
        ActionDef("new-chat", level="read", description="新建空白对话并可选切换 --model/--effort/--mode、--incognito 无痕或 --new-tab", params_schema=_schema({**_MODEL_PROPS, "incognito": {"type": "boolean"}, "temp": {"type": "boolean"}, "wait_timeout": {"type": "number"}, **_NEW_TAB_PROPS}), handler=_new_chat),
        ActionDef("chats", level="read", description="列出历史与置顶会话（支持 --query 过滤、--limit 与 --include-all）", params_schema=_schema({"query": {"type": "string"}, "limit": {"type": "integer"}, "include_all": {"type": "boolean"}, **_TARGET_PROPS}), handler=_chats),
        ActionDef("select-chat", level="read", description="按 chat_id、URL 或唯一标题切换/聚焦对话并返回轮次摘要", params_schema=_schema({"chat": {"type": "string"}, "wait_timeout": {"type": "number"}, **_NEW_TAB_PROPS}, required=["chat"]), handler=_select_chat),
        ActionDef("rename-chat", level="write", description="重命名当前或 --chat 指定对话（需 --confirm）", params_schema=_schema({"title": {"type": "string"}, **_CHAT_SWITCH_PROPS}, required=["title"]), handler=_rename_chat),
        ActionDef("pin-chat", level="write", description="置顶或取消置顶（--unpin）当前或 --chat 指定对话（需 --confirm）", params_schema=_schema({"unpin": {"type": "boolean"}, **_CHAT_SWITCH_PROPS}), handler=_pin_chat),
        ActionDef("delete-chat", level="write", description="删除当前或 --chat 指定对话并确认移除（需 --confirm）", params_schema=_schema({**_CHAT_SWITCH_PROPS}), handler=_delete_chat),
        ActionDef("chat-status", level="read", description="诊断当前或 --chat 对话四态（idle / generating / completed / error）", params_schema=_schema({"chat": {"type": "string"}, **_NEW_TAB_PROPS}), handler=_chat_status),
        ActionDef("send", level="write", description="发送文本消息（可选附带 --image/--file、--model/--effort/--mode 与 --no-wait；需 --confirm）", params_schema=_schema({"prompt": {"type": "string"}, "image": {"oneOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]}, "images": {"type": "array", "items": {"type": "string"}}, "file": {"oneOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]}, "files": {"type": "array", "items": {"type": "string"}}, "chat": {"type": "string"}, **_MODEL_PROPS, "new_chat": {"type": "boolean"}, "incognito": {"type": "boolean"}, "temp": {"type": "boolean"}, "no_wait": {"type": "boolean"}, "wait_timeout": {"type": "number"}, **_NEW_TAB_PROPS}, required=["prompt"]), handler=_send),
        ActionDef("stop", level="write", description="停止当前或 --chat 对话正在进行的生成（需 --confirm）", params_schema=_schema({**_CHAT_SWITCH_PROPS}), handler=_stop),
        ActionDef("reply", level="read", description="读取当前或 --chat 对话最新/指定轮次答复正文、思考摘要、附件与产物列表", params_schema=_schema({"chat": {"type": "string"}, "turn": {"type": "integer"}, "turn_index": {"type": "integer"}, "all": {"type": "boolean"}, "all_turns": {"type": "boolean"}, "wait": {"type": "boolean"}, "wait_timeout": {"type": "number"}, **_NEW_TAB_PROPS}), handler=_reply),
        ActionDef("send-image", level="write", description="上传 1 张或多张本地图片随可选 --prompt 发送（需 --confirm）", params_schema=_schema({"image": {"oneOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]}, "images": {"type": "array", "items": {"type": "string"}}, "prompt": {"type": "string"}, "chat": {"type": "string"}, **_MODEL_PROPS, "new_chat": {"type": "boolean"}, "incognito": {"type": "boolean"}, "temp": {"type": "boolean"}, "no_wait": {"type": "boolean"}, "wait_timeout": {"type": "number"}, **_NEW_TAB_PROPS}), handler=_send_image),
        ActionDef("send-file", level="write", description="上传 1 个或多个人工/工程本地文件（文档/代码/压缩包/图片等）随可选 --prompt 发送（需 --confirm）", params_schema=_schema({"file": {"oneOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]}, "files": {"type": "array", "items": {"type": "string"}}, "image": {"oneOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]}, "images": {"type": "array", "items": {"type": "string"}}, "prompt": {"type": "string"}, "chat": {"type": "string"}, **_MODEL_PROPS, "new_chat": {"type": "boolean"}, "incognito": {"type": "boolean"}, "temp": {"type": "boolean"}, "no_wait": {"type": "boolean"}, "wait_timeout": {"type": "number"}, **_NEW_TAB_PROPS}), handler=_send_file),
        ActionDef("files", level="read", description="列出当前或 --chat 会话的 Files 面板及 Artifacts 文件清单", params_schema=_schema({"chat": {"type": "string"}, **_NEW_TAB_PROPS}), handler=_files),
        ActionDef("download-file", level="read", description="下载当前或 --chat 会话中的指定产出文件或 Artifact 到本地 --out", params_schema=_schema({"out": {"type": "string"}, "file": {"type": "string"}, "name": {"type": "string"}, "index": {"type": "integer"}, "chat": {"type": "string"}, "wait_timeout": {"type": "number"}, **_NEW_TAB_PROPS}, required=["out"]), handler=_download_file),
    ),
)
