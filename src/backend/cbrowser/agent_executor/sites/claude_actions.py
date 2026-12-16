"""Upload, prompt submission, stop & chat mutation flows for Claude Web (t0407)."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

from .claude_dom import (
    _click_located,
    _locate_button,
    _retry_stale,
    _sleep_step,
    collect_chats,
    read_status,
)
from .claude_probes import (
    _JS_UPLOAD_PREVIEW,
    classify_claude_error,
    extract_chat_id,
    looks_like_image,
)
from .errors import SiteError
from .runtime import SiteContext

_UPLOAD_SELECTOR = 'input[data-testid="file-upload"], input[type="file"]'
_SEND_LABELS = ("Send message", "Send", "发送")
_STOP_LABELS = ("Stop response", "Stop", "停止")


def _validate_local_file(raw: str, *, require_images: bool) -> Path:
    p = Path(raw).expanduser()
    if not p.is_file():
        raise SiteError("invalid_params", f"file does not exist: {raw}", details={"path": raw})
    with p.open("rb") as fh:
        head = fh.read(64)
    if not head:
        raise SiteError("invalid_params", f"file is empty: {raw}", details={"path": raw})
    if require_images and not looks_like_image(head):
        raise SiteError(
            "invalid_params",
            f"file is not a supported image (PNG/JPEG/GIF/WebP): {raw}",
            details={"path": raw},
        )
    return p


def normalize_file_paths(
    params: dict[str, Any], *, require_images: bool = False, require_any: bool = True
) -> list[Path]:
    raw_items: list[str] = []
    for key in ("image", "images", "file", "files"):
        val = params.get(key)
        if isinstance(val, str) and val.strip():
            raw_items.append(val)
        elif isinstance(val, list):
            raw_items.extend(str(x) for x in val if str(x).strip())
    if not raw_items:
        if not require_any:
            return []
        flag = "--image" if require_images else "--file"
        raise SiteError("invalid_params", f"at least one {flag} path is required")
    return [_validate_local_file(raw, require_images=require_images) for raw in raw_items]


async def upload_files_to_composer(
    ctx: SiteContext, local_paths: list[Path], *, wait_timeout: float, require_images: bool = False
) -> list[str]:
    sandbox_paths = [
        await ctx.push_exchange_file(
            str(p), remote_name=p.name if len(local_paths) == 1 else f"{idx:02d}_{p.name}"
        )
        for idx, p in enumerate(local_paths)
    ]
    await ctx.wait_for_expression(
        f"document.querySelectorAll({json.dumps(_UPLOAD_SELECTOR)}).length > 0", timeout_ms=10000
    )
    await ctx.set_file_input_by_selector(_UPLOAD_SELECTOR, sandbox_paths)
    deadline = time.monotonic() + min(wait_timeout, 25.0)
    while True:
        prev = await ctx.evaluate(_JS_UPLOAD_PREVIEW) or {}
        if err := str(prev.get("upload_error") or "").strip():
            raise SiteError(classify_claude_error(err), err, details=prev)
        ready_count = int(prev.get("ready_count") or 0)
        spinner_count = int(prev.get("spinner_count") or 0)
        img_ok = not require_images or int(prev.get("img_ready") or 0) >= len(sandbox_paths)
        if ready_count >= len(sandbox_paths) and spinner_count == 0 and img_ok:
            return sandbox_paths
        if time.monotonic() >= deadline:
            raise SiteError(
                "upload_failed",
                f"uploaded {len(sandbox_paths)} file(s), preview/upload timed out (ready={ready_count}, spinners={spinner_count})",
                details={"expected": len(sandbox_paths), **prev},
            )
        await asyncio.sleep(_sleep_step(ctx, 0.3))


async def _locate_textbox(ctx: SiteContext) -> str:
    nodes = await ctx.snapshot_nodes()
    ctx._cached_nodes = nodes
    for n in nodes:
        if n.get("ref") and (n.get("attrs") or {}).get("data-testid") == "chat-input":
            return str(n["ref"])
    tbs = [n for n in nodes if n.get("role") == "textbox" and n.get("ref")]
    if tbs:
        return str(tbs[-1]["ref"])
    raise SiteError("target_not_found", "Claude prompt textbox not found on page")


async def input_textbox(ctx: SiteContext, prompt: str) -> None:
    async def _attempt() -> Any:
        tb_ref = await _locate_textbox(ctx)
        await ctx.click_ref(tb_ref)
        return await ctx.input_ref(tb_ref, prompt)

    await _retry_stale(_attempt)


async def submit_composer(ctx: SiteContext) -> None:
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        enabled = await ctx.evaluate(
            "(() => { const b = document.querySelector('[data-testid=\"chat-input-send\"]'); return !!b && !b.disabled; })()"
        )
        if enabled:
            break
        await asyncio.sleep(_sleep_step(ctx, 0.15))

    async def _click_send() -> bool:
        ref = await _locate_button(
            ctx, testid="chat-input-send", dom_selector='button[data-testid="chat-input-send"]', labels=_SEND_LABELS
        )
        if not ref:
            return False
        await ctx.click_ref(ref)
        return True

    if not await _retry_stale(_click_send):
        await ctx.press_key("Enter")


async def stop_generation_flow(ctx: SiteContext, *, wait_timeout: float = 15.0) -> dict[str, Any]:
    st = await read_status(ctx)
    if st.get("state") != "generating" or not st.get("has_stop_button"):
        return {"stopped": False, "reason": f"not actively generating (state={st.get('state')})", **st}
    await _click_located(
        ctx,
        lambda: _locate_button(
            ctx, testid="chat-input-stop", dom_selector='button[data-testid="chat-input-stop"]', labels=_STOP_LABELS
        ),
        timeout=min(wait_timeout, 5.0),
        error_message="Claude stop button not found",
    )
    deadline = time.monotonic() + max(2.0, wait_timeout)
    while time.monotonic() < deadline:
        cur = await read_status(ctx)
        if not cur.get("has_stop_button") and not cur.get("is_streaming"):
            return {"stopped": True, **cur}
        await asyncio.sleep(_sleep_step(ctx, 0.25))
    return {"stopped": False, "reason": "stop clicked but stream remained active", **(await read_status(ctx))}


async def _open_title_menu_item(ctx: SiteContext, item_testid: str, *, labels: tuple[str, ...]) -> None:
    await _click_located(
        ctx,
        lambda: _locate_button(
            ctx, testid="chat-title-menu", dom_selector='button[data-testid="chat-title-menu"]', labels=("More options for",)
        ),
        timeout=6.0,
        error_message="Claude conversation options menu not found",
    )
    await asyncio.sleep(_sleep_step(ctx, 0.3))

    async def _find_item() -> str | None:
        nodes = await ctx.snapshot_nodes()
        ctx._cached_nodes = nodes
        for n in nodes:
            if n.get("ref") and (n.get("attrs") or {}).get("data-testid") == item_testid:
                return str(n["ref"])
        for n in nodes:
            if n.get("role") in ("menuitem", "button") and any(lbl in str(n.get("name") or "") for lbl in labels):
                return str(n["ref"])
        return None

    try:
        await _click_located(ctx, _find_item, timeout=4.0, error_message=f"menu option {item_testid} not found")
    except SiteError:
        await ctx.press_key("Escape")
        raise


async def rename_conversation_flow(
    ctx: SiteContext, cid: str, new_title: str, *, wait_timeout: float = 15.0
) -> dict[str, Any]:
    await _open_title_menu_item(ctx, "rename-session-trigger", labels=("Rename", "重命名"))
    await ctx.wait_for_expression(
        "!!document.querySelector('[data-testid=\"name-chat\"], [role=\"dialog\"] input, header input')",
        timeout_ms=5000,
    )
    await ctx.evaluate(
        "(() => { const el = document.querySelector('[data-testid=\"name-chat\"], [role=\"dialog\"] input, header input'); "
        "if (el) { el.focus(); el.select(); } return !!el; })()"
    )
    await ctx.press_key("Backspace")

    async def _fill_title() -> Any:
        nodes = await ctx.snapshot_nodes()
        for n in nodes:
            if (n.get("attrs") or {}).get("data-testid") == "name-chat" or (
                n.get("role") == "textbox" and str(n.get("tag") or "").upper() == "INPUT"
            ):
                await ctx.input_ref(str(n["ref"]), new_title)
                await ctx.press_key("Enter")
                return True
        raise SiteError("target_not_found", "Claude rename input not found")

    await _retry_stale(_fill_title)
    deadline = time.monotonic() + max(2.0, wait_timeout)
    while time.monotonic() < deadline:
        rows, _ = await collect_chats(ctx, limit=50)
        hit = next((c for c in rows if c.get("chat_id") == cid), None)
        if hit and str(hit.get("title") or "").strip() == new_title:
            return {"renamed": True, "chat_id": cid, "title": new_title}
        page_title = str(await ctx.evaluate("document.title") or "")
        if new_title in page_title:
            return {"renamed": True, "chat_id": cid, "title": new_title}
        await asyncio.sleep(_sleep_step(ctx, 0.3))
    raise SiteError("verification_failed", f"failed to confirm rename of Claude chat {cid}", details={"chat_id": cid})


async def pin_conversation_flow(
    ctx: SiteContext, cid: str, *, unpin: bool = False, wait_timeout: float = 15.0
) -> dict[str, Any]:
    rows, _ = await collect_chats(ctx, limit=200, include_all=True)
    current = next((c for c in rows if c.get("chat_id") == cid), None)
    was_pinned = bool(current and current.get("pinned"))
    want_pinned = not unpin
    if current is not None and was_pinned == want_pinned:
        return {"pinned": want_pinned, "changed": False, "chat_id": cid}
    await _open_title_menu_item(ctx, "pin-session-trigger", labels=("Pin", "Unpin", "置顶"))
    deadline = time.monotonic() + max(2.0, wait_timeout)
    while time.monotonic() < deadline:
        rows_after, _ = await collect_chats(ctx, limit=200, include_all=True)
        hit = next((c for c in rows_after if c.get("chat_id") == cid), None)
        if hit is not None and bool(hit.get("pinned")) == want_pinned:
            return {"pinned": want_pinned, "changed": True, "chat_id": cid}
        await asyncio.sleep(_sleep_step(ctx, 0.3))
    raise SiteError("verification_failed", f"failed to verify pin={want_pinned} for chat {cid}", details={"chat_id": cid})


async def delete_conversation_flow(
    ctx: SiteContext, cid: str, *, wait_timeout: float = 15.0
) -> dict[str, Any]:
    await _open_title_menu_item(ctx, "delete-session-trigger", labels=("Delete", "删除"))
    await ctx.wait_for_expression("!!document.querySelector('[role=\"alertdialog\"], [role=\"dialog\"]')", timeout_ms=5000)
    await asyncio.sleep(_sleep_step(ctx, 0.35))

    async def _find_confirm() -> str | None:
        nodes = await ctx.snapshot_nodes()
        ctx._cached_nodes = nodes
        for n in nodes:
            if n.get("role") == "button" and str(n.get("name") or "").strip() in ("Delete", "删除"):
                return str(n["ref"])
        return None

    await _click_located(ctx, _find_confirm, timeout=4.0, error_message=f"delete confirmation button not found for {cid}")
    deadline = time.monotonic() + max(3.0, wait_timeout)
    while time.monotonic() < deadline:
        cur_url = str(await ctx.evaluate("location.href") or "")
        rows, _ = await collect_chats(ctx, limit=200, include_all=True)
        still_present = any(c.get("chat_id") == cid for c in rows)
        if extract_chat_id(cur_url) != cid and not still_present:
            return {"deleted": True, "chat_id": cid, "url": cur_url}
        await asyncio.sleep(_sleep_step(ctx, 0.3))
    raise SiteError("verification_failed", f"failed to confirm deletion of Claude chat {cid}", details={"chat_id": cid})
