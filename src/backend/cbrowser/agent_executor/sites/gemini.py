"""Google Gemini web (gemini.google.com) site adapter (t0402)."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any

from .errors import SiteError
from .gemini_dom import (
    _click_located,
    _ensure_gemini_ready,
    _locate_button,
    _sleep_step,
    collect_chats,
    delete_conversation_flow,
    enable_image_create_tool,
    ensure_chat_target,
    input_textbox,
    normalize_image_paths,
    open_mode_menu,
    prepare_conversation,
    read_status,
    read_turns,
    resolve_chat_id,
    select_mode,
    submit_composer,
    upload_images_to_composer,
)
from .gemini_probes import (
    GEMINI_HOME,
    _JS_ACCOUNT_PROBE,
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
    polls = 0
    no_img_since: float | None = None
    while True:
        status_info = await read_status(ctx)
        state = status_info.get("state")
        if state == "error":
            raise SiteError(
                str(status_info.get("error_code") or "generation_failed"),
                str(status_info.get("error_message") or "Gemini generation failed"),
                details=status_info,
            )
        turns_advanced = int(status_info.get("user_turns") or 0) > pre_count
        if state == "completed" and (turns_advanced or pre_count == 0):
            settled, no_img_since = await _check_image_expectation(
                ctx, status_info, expect_image=expect_image, no_img_since=no_img_since, deadline=deadline
            )
            if settled:
                return status_info
            polls += 1
            continue
        no_img_since = None
        polls += 1
        if time.monotonic() >= deadline or polls >= 1200:
            raise SiteError(
                "submitted_outcome_unknown",
                f"prompt submitted cleanly, but Gemini did not finish within {timeout:.2f}s (latest state={state!r})",
                details={
                    "chat_id": status_info.get("chat_id"),
                    "url": status_info.get("url"),
                    "state": state,
                    "user_turns": status_info.get("user_turns"),
                    "model_turns": status_info.get("model_turns"),
                    "prompt_preview": prompt_preview[:120],
                },
            )
        await asyncio.sleep(_sleep_step(ctx, 0.5))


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
    acct = await _ensure_gemini_ready(ctx, navigate_if_away=True)
    chat_arg = str(params.get("chat") or "").strip()
    if not chat_arg:
        return acct, acct.get("chat_id")
    cid, _ = await resolve_chat_id(ctx, chat_arg)
    acct, _status_info, _turns_probe = await ensure_chat_target(
        ctx, cid, timeout_ms=int(timeout * 1000)
    )
    return acct, cid


async def _status(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    del params
    acct = await _ensure_gemini_ready(ctx, navigate_if_away=True)
    status_info = await read_status(ctx)
    return {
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
    del params
    acct = await _ensure_gemini_ready(ctx, navigate_if_away=True)
    modes = await open_mode_menu(ctx)
    await ctx.press_key("Escape")
    return {"active_mode": acct.get("active_mode") or "", "count": len(modes), "models": modes}


async def _new_chat(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    wait_timeout = float(params.get("wait_timeout") or 20.0)
    temp = bool(params.get("temp"))
    acct = await _ensure_gemini_ready(
        ctx, target_url=GEMINI_HOME, force_reload=True, timeout_ms=int(wait_timeout * 1000)
    )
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
    mode = str(params.get("mode") or "").strip()
    selected_mode = str((await select_mode(ctx, mode)).get("name") or mode) if mode else str(acct.get("active_mode") or "")
    acct_after = await ctx.evaluate(_JS_ACCOUNT_PROBE) or {}
    status_info = await read_status(ctx)
    return {
        "chat_id": acct_after.get("chat_id"),
        "url": acct_after.get("url") or GEMINI_HOME,
        "mode": acct_after.get("active_mode") or selected_mode,
        "temp": temp,
        "state": status_info.get("state") or "idle",
    }


async def _chats(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    await _ensure_gemini_ready(ctx, navigate_if_away=True)
    raw_limit = params.get("limit")
    limit = 32 if raw_limit is None else int(raw_limit)
    if limit < 1:
        raise SiteError("invalid_params", "--limit must be >= 1")
    query = str(params.get("query") or "").strip() or None
    rows, total_loaded = await collect_chats(
        ctx, limit=limit, query=query, include_all=bool(params.get("include_all"))
    )
    return {"count": len(rows), "total_loaded": total_loaded, "query": query, "chats": rows}


async def _select_chat(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    chat_arg = str(params.get("chat") or "").strip()
    if not chat_arg:
        raise SiteError("invalid_params", "--chat is required")
    wait_timeout = float(params.get("wait_timeout") or 20.0)
    await _ensure_gemini_ready(ctx, navigate_if_away=True)
    cid, resolved_title = await resolve_chat_id(ctx, chat_arg)
    _acct, status_info, turns_probe = await ensure_chat_target(
        ctx, cid, timeout_ms=int(wait_timeout * 1000)
    )
    landed_url = str(turns_probe.get("url") or status_info.get("url") or "")
    turns = list(turns_probe.get("turns") or [])
    return {
        "chat_id": cid,
        "url": landed_url or f"{GEMINI_HOME}/{cid}",
        "title": turns_probe.get("title") or resolved_title,
        "state": status_info.get("state") or "idle",
        "turn_count": len(turns),
        "turns": turns,
    }


async def _chat_status(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    await _switch_to_chat_param(ctx, params)
    return await read_status(ctx)


async def _settle_after_input(ctx: SiteContext) -> None:
    """Brief pause letting the composer render its send button after input."""
    if step := min(0.25, max(0.0, ctx.poll_interval)):
        await asyncio.sleep(step)


def _completed_turn_payload(
    turns_probe: dict[str, Any],
    final_status: dict[str, Any],
    prompt: str,
    *,
    extra: dict[str, Any] | None = None,
    include_generated: bool = False,
) -> dict[str, Any]:
    """Build the synchronous send/send-image success payload from the latest turn."""
    turns = list(turns_probe.get("turns") or [])
    latest = turns[-1] if turns else {}
    payload: dict[str, Any] = {
        "submitted": True,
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
    turn_count: int,
    all_turns: bool,
    turns: list[dict[str, Any]],
) -> dict[str, Any]:
    """Assemble the reply payload, surfacing top-level errors when present."""
    payload: dict[str, Any] = {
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
    await prepare_conversation(ctx, params)
    pre_count = len((await read_turns(ctx)).get("turns") or [])
    await input_textbox(ctx, prompt)
    await _settle_after_input(ctx)
    await submit_composer(ctx)
    ack = await _wait_for_submission_ack(ctx, pre_count=pre_count)
    if no_wait:
        return _finish_no_wait(ack, prompt, pre_count)
    final_status = await _wait_turn_completed(ctx, pre_count=pre_count, timeout=wait_timeout, prompt_preview=prompt)
    turns_probe = await read_turns(ctx)
    return _completed_turn_payload(turns_probe, final_status, prompt, include_generated=True)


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
        raise SiteError("target_not_found", "no conversation turns found on active Gemini page", details={"url": turns_probe.get("url") or status_info.get("url")})
    resolved_idx, selected = _resolve_selected_turn(params, turns)
    return _build_reply_payload(
        turns_probe, status_info, selected, resolved_idx,
        turn_count=len(turns), all_turns=all_turns, turns=turns,
    )


async def _send_image(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    local_paths = normalize_image_paths(params)
    prompt = str(params.get("prompt") or "")
    no_wait = bool(params.get("no_wait")) or params.get("wait") is False
    wait_timeout = float(params.get("wait_timeout") or 120.0)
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
        return _finish_no_wait(ack, prompt, pre_count, **extra)
    final_status = await _wait_turn_completed(ctx, pre_count=pre_count, timeout=wait_timeout, prompt_preview=prompt)
    turns_probe = await read_turns(ctx)
    return _completed_turn_payload(turns_probe, final_status, prompt, extra=extra)


async def _create_image(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    prompt, dest, ref_paths, wait_timeout = _validate_create_params(params)
    await prepare_conversation(ctx, params)
    await enable_image_create_tool(ctx)
    if ref_paths:
        await upload_images_to_composer(ctx, ref_paths, wait_timeout=wait_timeout)
    pre_count = len((await read_turns(ctx)).get("turns") or [])
    await input_textbox(ctx, prompt)
    await _settle_after_input(ctx)
    await submit_composer(ctx)
    final_status = await _wait_turn_completed(ctx, pre_count=pre_count, timeout=wait_timeout, prompt_preview=prompt, expect_image=True)
    turns_probe = await read_turns(ctx)
    resolved_idx, latest, turns = _require_generated_turn(turns_probe, final_status)
    dl = await download_generated_image(ctx, turns=turns, turn_index=resolved_idx, image_index=0, dest=dest, timeout=min(wait_timeout, 45.0))
    return {"chat_id": turns_probe.get("chat_id") or final_status.get("chat_id"), "url": turns_probe.get("url") or final_status.get("url"), "state": "completed", "reply": latest.get("reply") or "", **dl}


async def _download_image(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    out_raw = str(params.get("out") or "").strip()
    if not out_raw:
        raise SiteError("invalid_params", "--out is required")
    dest = Path(out_raw).expanduser()
    wait_timeout = float(params.get("wait_timeout") or 45.0)
    image_index = int(params.get("image_index") or 0)
    raw_turn = params.get("turn_index") if params.get("turn_index") is not None else params.get("turn")
    turn_index = None if raw_turn is None else int(raw_turn)
    acct, _ = await _switch_to_chat_param(ctx, params)
    turns_probe = await read_turns(ctx)
    dl = await download_generated_image(ctx, turns=list(turns_probe.get("turns") or []), turn_index=turn_index, image_index=image_index, dest=dest, timeout=wait_timeout)
    return {"chat_id": turns_probe.get("chat_id") or acct.get("chat_id"), "url": turns_probe.get("url") or acct.get("url"), **dl}


async def _delete_chat(ctx: SiteContext, params: dict[str, Any]) -> dict[str, Any]:
    wait_timeout = float(params.get("wait_timeout") or 15.0)
    _, cid = await _switch_to_chat_param(ctx, params)
    if not cid:
        raise SiteError("invalid_params", "no active conversation open; specify --chat <id|title>")
    return await delete_conversation_flow(ctx, cid, wait_timeout=wait_timeout)


def _schema(props: dict[str, dict[str, Any]], *, required: list[str] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"type": "object", "properties": props}
    if required:
        out["required"] = list(required)
    return out


GEMINI_ADAPTER = SiteAdapter(
    name="gemini",
    aliases=("google_gemini",),
    network_policy="overseas_proxy",
    base_url=GEMINI_HOME,
    description=(
        "Google Gemini Web (gemini.google.com): sessions/models, chat lifecycle, "
        "streaming status, image upload recognition, and AI image generation/download"
    ),
    actions=(
        ActionDef("status", level="read", description="检验 Google 登录态、订阅等级（Pro/Ultra）、当前模式与活跃对话状态", params_schema=_schema({}), handler=_status),
        ActionDef("models", level="read", description="列出可用 Gemini 模式/模型（含可用性与锁定状态）", params_schema=_schema({}), handler=_models),
        ActionDef("new-chat", level="read", description="新建空白对话并可选切换模式（--mode）或临时对话（--temp）", params_schema=_schema({"mode": {"type": "string"}, "temp": {"type": "boolean"}, "wait_timeout": {"type": "number"}}), handler=_new_chat),
        ActionDef("chats", level="read", description="列出侧边栏历史对话（支持滚动加载、--query 过滤与 --limit）", params_schema=_schema({"query": {"type": "string"}, "limit": {"type": "integer"}, "include_all": {"type": "boolean"}}), handler=_chats),
        ActionDef("select-chat", level="read", description="按 chat_id、URL 或唯一标题切换并加载已有对话", params_schema=_schema({"chat": {"type": "string"}, "wait_timeout": {"type": "number"}}, required=["chat"]), handler=_select_chat),
        ActionDef("chat-status", level="read", description="查询对话实时状态（idle / generating / completed / error 及诊断信息）", params_schema=_schema({"chat": {"type": "string"}}), handler=_chat_status),
        ActionDef("send", level="write", description="发送文本消息（需 --confirm；默认等完成，--no-wait 立即返回）", params_schema=_schema({"prompt": {"type": "string"}, "chat": {"type": "string"}, "mode": {"type": "string"}, "new_chat": {"type": "boolean"}, "no_wait": {"type": "boolean"}, "wait_timeout": {"type": "number"}}, required=["prompt"]), handler=_send),
        ActionDef("reply", level="read", description="获取当前或指定对话的最新/指定轮次回复正文（可选 --wait / --all-turns / --turn）", params_schema=_schema({"chat": {"type": "string"}, "turn": {"type": "integer"}, "turn_index": {"type": "integer"}, "all": {"type": "boolean"}, "all_turns": {"type": "boolean"}, "wait": {"type": "boolean"}, "wait_timeout": {"type": "number"}}), handler=_reply),
        ActionDef("send-image", level="write", description="上传本地图片随消息发送并等预览就绪后提交（需 --confirm；支持多张）", params_schema=_schema({"image": {"oneOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]}, "images": {"type": "array", "items": {"type": "string"}}, "prompt": {"type": "string"}, "chat": {"type": "string"}, "mode": {"type": "string"}, "new_chat": {"type": "boolean"}, "no_wait": {"type": "boolean"}, "wait_timeout": {"type": "number"}}), handler=_send_image),
        ActionDef("create-image", level="write", description="启用“制作图片”工具生成 AI 图片并自动拉取保存原图到 --out（需 --confirm；可选 --ref-image）", params_schema=_schema({"prompt": {"type": "string"}, "out": {"type": "string"}, "ref_image": {"oneOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]}, "ref_images": {"type": "array", "items": {"type": "string"}}, "chat": {"type": "string"}, "mode": {"type": "string"}, "new_chat": {"type": "boolean"}, "wait_timeout": {"type": "number"}}, required=["prompt", "out"]), handler=_create_image),
        ActionDef("download-image", level="read", description="对已生成图片触发官方下载按钮并拉取校验原图到 --out（不重跑生成）", params_schema=_schema({"out": {"type": "string"}, "chat": {"type": "string"}, "turn": {"type": "integer"}, "turn_index": {"type": "integer"}, "image_index": {"type": "integer"}, "wait_timeout": {"type": "number"}}, required=["out"]), handler=_download_image),
        ActionDef("delete-chat", level="write", description="删除当前或指定 --chat 对话（需 --confirm）", params_schema=_schema({"chat": {"type": "string"}, "wait_timeout": {"type": "number"}}), handler=_delete_chat),
    ),
)
