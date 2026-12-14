"""Download-ready render-wait orchestration for Flow tile viewer (t0396)."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from .flow_wait import _exit_wait_safely, _set_wait_mode, _sleep


def _fresh_download_names(listing: dict[str, Any], before_keys: set[tuple[str, str]]) -> list[str]:
    return [
        str(i.get("name") or i.get("filename") or "")
        for i in listing.get("items") or []
        if str(i.get("direction") or "download") == "download"
        and (
            str(i.get("artifact_id") or i.get("id") or ""),
            str(i.get("name") or i.get("filename") or ""),
        )
        not in before_keys
    ]


async def _pull_verified_download(
    ctx: Any,
    ctl: Any,
    filename: str,
    dest: Path,
    *,
    kind: str,
    charge_status: str,
    looks_like_media: Callable[[bytes, str], bool],
    flow_error_fn: Callable[..., Exception],
) -> dict[str, Any]:
    pulled = await ctl.pull_artifact(ctx.profile_selector, filename, dest)
    if not looks_like_media(dest.read_bytes(), kind):
        dest.unlink(missing_ok=True)
        raise flow_error_fn(
            ctx,
            "transient_error",
            f"viewer download bytes are not valid {kind} media",
            charge_status=charge_status,
        )
    return {"path": str(dest), "bytes": int(pulled.get("bytes") or 0), "src": ""}


async def _open_viewer_download_menu(
    ctx: Any,
    tile_index: int,
    *,
    charge_status: str,
    retry_stale: Callable[[Any], Awaitable[Any]],
    wait_locate: Callable[..., Awaitable[str | None]],
    flow_error_fn: Callable[..., Exception],
) -> None:
    hosts = [
        n
        for n in await ctx.snapshot_nodes()
        if str(n.get("tag", "")).upper() in ("FLOW-IMAGE-TILE", "FLOW-VIDEO-TILE")
    ]
    if tile_index >= len(hosts):
        raise flow_error_fn(
            ctx,
            "transient_error",
            f"tile index {tile_index} out of range ({len(hosts)} tiles)",
            charge_status=charge_status,
        )
    viewer_just_opened = False
    download_ref = await ctx.locate_ref(text="Download media", role="button")
    if not download_ref:
        await retry_stale(lambda: ctx.click_ref(str(hosts[tile_index].get("ref", ""))))
        download_ref = await wait_locate(ctx, text="Download media", role="button")
        viewer_just_opened = True
    if not download_ref:
        raise flow_error_fn(
            ctx,
            "unsupported_capability",
            "Download media button not found in tile viewer",
            charge_status=charge_status,
        )
    if viewer_just_opened and (open_settle := min(0.8, max(0.0, ctx.poll_interval * 4.0))) > 0:
        await _sleep(open_settle)
    await retry_stale(lambda: ctx.click_ref(download_ref))
    if (settle := min(1.0, max(0.0, ctx.poll_interval * 5.0))) > 0:
        await _sleep(settle)


def _download_budget_sec(kind: str, format_hint: str, require_format: bool) -> float:
    if kind == "image" and not require_format:
        return 40.0
    if "1080p" in format_hint or "4K" in format_hint:
        return 95.0
    return 120.0


def _pick_download_menuitem(
    menuitems: list[dict[str, Any]],
    *,
    format_hint: str,
    kind: str,
    require_format: bool,
) -> dict[str, Any] | None:
    picked = next((n for n in menuitems if format_hint in str(n.get("name", ""))), None)
    if picked is not None or kind != "image" or require_format:
        return picked
    return next(
        (
            n
            for n in menuitems
            if "credit" not in str(n.get("name", "")).lower()
            and any(
                k in str(n.get("name", "")).lower()
                for k in ("original", "1k", "2k", "download", "jpg", "png")
            )
        ),
        None,
    )


def _find_toast_download_btn(nodes: list[dict[str, Any]]) -> dict[str, Any] | None:
    return next(
        (
            n
            for n in nodes
            if n.get("role") == "button" and str(n.get("name", "")).strip() == "Download" and n.get("ref")
        ),
        None,
    )


async def _try_click_ref(ctx: Any, ref: str) -> bool:
    try:
        await ctx.click_ref(ref)
        return True
    except Exception:  # noqa: BLE001 - stale ref retried on next poll
        return False


async def _handle_download_timeout(
    ctx: Any,
    ctl: Any,
    before_keys: set[tuple[str, str]],
    dest: Path,
    *,
    format_hint: str,
    require_format: bool,
    format_clicked: bool,
    picked_name: str,
    seen_menu_names: list[str],
    toast_download_clicked: bool,
    kind: str,
    charge_status: str,
    looks_like_media: Callable[[bytes, str], bool],
    flow_error_fn: Callable[..., Exception],
) -> dict[str, Any]:
    if require_format and not format_clicked:
        raise flow_error_fn(
            ctx,
            "unsupported_capability",
            f"viewer format {format_hint!r} not offered for this asset",
            charge_status="not_charged",
            seen_menu=seen_menu_names,
        )
    fresh_after = _fresh_download_names(await ctl.list_artifacts(ctx.profile_selector), before_keys)
    if fresh_after:
        return await _pull_verified_download(
            ctx,
            ctl,
            fresh_after[-1],
            dest,
            kind=kind,
            charge_status=charge_status,
            looks_like_media=looks_like_media,
            flow_error_fn=flow_error_fn,
        )
    body_tail = str(await ctx.evaluate("(document.body ? document.body.innerText : '')") or "")[-400:]
    raise flow_error_fn(
        ctx,
        "transient_error",
        "viewer download did not land in /exchange/downloads",
        charge_status=charge_status,
        format_clicked=format_clicked,
        picked_name=picked_name,
        seen_menu=seen_menu_names,
        toast_download_clicked=toast_download_clicked,
        body_tail=body_tail,
    )


async def _exit_viewer_wait(ctx: Any, state: dict[str, Any]) -> None:
    if state["wait_entered"]:
        await _set_wait_mode(ctx, False, phase="download_ready")
        state["wait_entered"] = False


async def _sync_viewer_wait(ctx: Any, state: dict[str, Any], *, should_wait: bool) -> None:
    if should_wait and not state["wait_entered"]:
        state["wait_entered"] = await _set_wait_mode(ctx, True, phase="download_ready")
    elif not should_wait:
        await _exit_viewer_wait(ctx, state)


async def _click_after_wait_exit(ctx: Any, state: dict[str, Any], ref: str) -> bool:
    await _exit_viewer_wait(ctx, state)
    return await _try_click_ref(ctx, ref)


async def _retry_download_menu_if_needed(ctx: Any, state: dict[str, Any], polls: int) -> None:
    if state["format_clicked"] or polls not in (8, 18):
        return
    if (retry_dl := await ctx.locate_ref(text="Download media", role="button")):
        await _click_after_wait_exit(ctx, state, retry_dl)


async def _process_viewer_nodes(
    ctx: Any,
    nodes: list[dict[str, Any]],
    *,
    polls: int,
    format_hint: str,
    kind: str,
    require_format: bool,
    state: dict[str, Any],
) -> bool:
    """Process menu/toast/retry clicks; returns True if download-ready wait is eligible."""
    menuitems = [n for n in nodes if n.get("role") == "menuitem" and n.get("ref")]
    if menuitems and not state["seen_menu_names"]:
        state["seen_menu_names"] = [str(n.get("name", "")) for n in menuitems[:8]]
    picked = _pick_download_menuitem(menuitems, format_hint=format_hint, kind=kind, require_format=require_format)
    if picked is not None:
        state["picked_name"] = str(picked.get("name", ""))
        if await _click_after_wait_exit(ctx, state, str(picked["ref"])):
            state["format_clicked"] = True
    elif state["format_clicked"] and not state["toast_clicked"]:
        if (toast_btn := _find_toast_download_btn(nodes)) is not None:
            state["toast_clicked"] = await _click_after_wait_exit(ctx, state, str(toast_btn["ref"]))
    else:
        await _retry_download_menu_if_needed(ctx, state, polls)
    return bool(state["format_clicked"] and not menuitems and not state["toast_clicked"])


async def _run_viewer_poll_loop(
    ctx: Any,
    ctl: Any,
    before_keys: set[tuple[str, str]],
    dest: Path,
    *,
    format_hint: str,
    require_format: bool,
    kind: str,
    charge_status: str,
    looks_like_media: Callable[[bytes, str], bool],
    flow_error_fn: Callable[..., Exception],
    state: dict[str, Any],
) -> dict[str, Any]:
    deadline = time.monotonic() + _download_budget_sec(kind, format_hint, require_format)
    polls = 0
    while True:
        fresh = _fresh_download_names(await ctl.list_artifacts(ctx.profile_selector), before_keys)
        if fresh:
            await _exit_viewer_wait(ctx, state)
            return await _pull_verified_download(
                ctx, ctl, fresh[-1], dest, kind=kind, charge_status=charge_status,
                looks_like_media=looks_like_media, flow_error_fn=flow_error_fn,
            )
        nodes = await ctx.snapshot_nodes()
        should_wait = await _process_viewer_nodes(
            ctx, nodes, polls=polls, format_hint=format_hint, kind=kind,
            require_format=require_format, state=state,
        )
        polls += 1
        if polls >= 240 or time.monotonic() >= deadline:
            await _exit_viewer_wait(ctx, state)
            return await _handle_download_timeout(
                ctx, ctl, before_keys, dest, format_hint=format_hint, require_format=require_format,
                format_clicked=state["format_clicked"], picked_name=state["picked_name"],
                seen_menu_names=state["seen_menu_names"], toast_download_clicked=state["toast_clicked"],
                kind=kind, charge_status=charge_status, looks_like_media=looks_like_media,
                flow_error_fn=flow_error_fn,
            )
        await _sync_viewer_wait(ctx, state, should_wait=should_wait)
        await _sleep(max(ctx.poll_interval, 1.0))


async def run_download_via_viewer(
    ctx: Any,
    tile_index: int,
    dest: Path,
    *,
    format_hint: str = "Original size",
    require_format: bool = False,
    kind: str = "image",
    charge_status: str = "unknown",
    retry_stale: Callable[[Any], Awaitable[Any]],
    wait_locate: Callable[..., Awaitable[str | None]],
    looks_like_media: Callable[[bytes, str], bool],
    flow_error_fn: Callable[..., Exception],
) -> dict[str, Any]:
    """Download from a Flow tile viewer using wait mode only while waiting on download-ready."""
    ctl = ctx.control_client
    assert ctl is not None
    listing = await ctl.list_artifacts(ctx.profile_selector)
    before_keys = {
        (str(i.get("artifact_id") or i.get("id") or ""), str(i.get("name") or i.get("filename") or ""))
        for i in listing.get("items") or []
        if str(i.get("direction") or "download") == "download"
    }
    await _open_viewer_download_menu(
        ctx, tile_index, charge_status=charge_status, retry_stale=retry_stale,
        wait_locate=wait_locate, flow_error_fn=flow_error_fn,
    )
    state: dict[str, Any] = {
        "format_clicked": False,
        "picked_name": "",
        "seen_menu_names": [],
        "toast_clicked": False,
        "wait_entered": False,
    }
    body_exc: BaseException | None = None
    try:
        return await _run_viewer_poll_loop(
            ctx, ctl, before_keys, dest, format_hint=format_hint, require_format=require_format,
            kind=kind, charge_status=charge_status, looks_like_media=looks_like_media,
            flow_error_fn=flow_error_fn, state=state,
        )
    except BaseException as exc:
        body_exc = exc
        raise
    finally:
        await _exit_wait_safely(
            ctx,
            phase="download_ready",
            wait_entered=state["wait_entered"],
            timed_out=False,
            body_exc=body_exc,
        )
