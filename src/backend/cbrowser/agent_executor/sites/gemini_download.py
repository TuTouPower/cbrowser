"""Generated-image download retrieval for Gemini Web (t0402)."""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from .errors import SiteError
from .gemini_dom import _detect_dom_control_hints, _retry_stale, _sleep_step
from .gemini_probes import classify_gemini_error, looks_like_image, parse_image_dimensions
from .runtime import SiteContext


def _fresh_download_names(listing: dict[str, Any], before_keys: set[tuple[str, str]]) -> list[str]:
    out: list[str] = []
    for item in listing.get("items") or []:
        if str(item.get("direction") or "download") != "download":
            continue
        aid = str(item.get("artifact_id") or item.get("id") or "")
        name = str(item.get("name") or item.get("filename") or "")
        if name and (aid, name) not in before_keys:
            out.append(name)
    return out


def _resolve_target_image(
    turns: list[dict[str, Any]], turn_index: int | None, image_index: int
) -> tuple[int, dict[str, Any], int]:
    if turn_index is None:
        candidates = [idx for idx, t in enumerate(turns) if t.get("generated_images")]
        if not candidates:
            raise SiteError("target_not_found", "no generated images found in current conversation", details={"turn_count": len(turns)})
        resolved_turn = candidates[-1]
    else:
        try:
            resolved_turn = list(range(len(turns)))[turn_index]
        except IndexError as exc:
            raise SiteError("invalid_params", f"turn_index {turn_index} out of range (turns={len(turns)})") from exc
    gen_imgs = list(turns[resolved_turn].get("generated_images") or [])
    if not gen_imgs:
        raise SiteError("target_not_found", f"turn {resolved_turn} contains no generated images", details={"turn_index": resolved_turn})
    if image_index < 0 or image_index >= len(gen_imgs):
        raise SiteError("invalid_params", f"image_index {image_index} out of range (available={len(gen_imgs)})")
    target_img = gen_imgs[image_index]
    if target_img.get("error"):
        raise SiteError(classify_gemini_error(str(target_img["error"])), str(target_img["error"]), details={"turn_index": resolved_turn, "image_index": image_index})
    flat_idx = sum(1 for t in turns[:resolved_turn] for g in (t.get("generated_images") or []) if g.get("has_download_button", True)) + image_index
    return resolved_turn, target_img, flat_idx


async def _find_download_buttons(ctx: SiteContext) -> list[dict[str, Any]]:
    dom_hints = await _detect_dom_control_hints(
        ctx, '[data-test-id="download-generated-image-button"] button, button[data-test-id="download-generated-image-button"]'
    )
    hints = tuple(dict.fromkeys((*dom_hints, "下载完整尺寸的图片", "Download full size")))
    nodes = await ctx.snapshot_nodes()
    ctx._cached_nodes = nodes
    result: list[dict[str, Any]] = []
    for n in nodes:
        if not n.get("ref"):
            continue
        is_btn = n.get("role") == "button" or str(n.get("tag") or "").upper() == "BUTTON"
        name = str(n.get("name") or "")
        aria = str((n.get("attrs") or {}).get("aria-label") or "")
        if is_btn and any(h in name or h in aria for h in hints if h):
            result.append(n)
    return result


async def _await_fresh_artifact_name(
    ctx: SiteContext,
    *,
    before_keys: set[tuple[str, str]],
    deadline: float,
    retry_after: float,
    click_again: Callable[[], Awaitable[None]],
    error_details: dict[str, Any],
) -> str:
    """Poll ``/exchange/downloads`` for the clicked download, re-clicking once."""
    ctl = ctx.control_client
    retried = False
    while True:
        fresh = _fresh_download_names(await ctl.list_artifacts(ctx.profile_selector), before_keys)
        if fresh:
            return fresh[-1]
        now = time.monotonic()
        if now >= deadline:
            raise SiteError(
                "download_failed",
                "clicked download button, but no image arrived in /exchange/downloads",
                details=error_details,
            )
        if not retried and now >= retry_after:
            retried = True
            await _retry_stale(click_again)
        await asyncio.sleep(_sleep_step(ctx, 0.35))


def _artifact_keys(listing: dict[str, Any]) -> set[tuple[str, str]]:
    return {
        (str(i.get("artifact_id") or i.get("id") or ""), str(i.get("name") or i.get("filename") or ""))
        for i in (listing.get("items") or [])
        if str(i.get("direction") or "download") == "download"
    }


def _make_download_clicker(ctx: SiteContext, flat_dl_idx: int) -> Callable[[], Awaitable[None]]:
    async def _click_dl() -> None:
        fresh_nodes = await _find_download_buttons(ctx)
        if flat_dl_idx >= len(fresh_nodes):
            raise SiteError("target_not_found", f"download button #{flat_dl_idx} disappeared before click")
        await ctx.click_ref(str(fresh_nodes[flat_dl_idx]["ref"]))

    return _click_dl


async def _locate_download_button(
    ctx: SiteContext, flat_dl_idx: int, timeout: float, resolved_turn: int, image_index: int
) -> None:
    """Scroll the target generated image into view and wait for its download button."""
    await ctx.evaluate(
        f"(() => {{ const hosts = document.querySelectorAll('single-image.generated-image'); "
        f"const els = hosts.length ? hosts : document.querySelectorAll('generated-image'); "
        f"const t = els[{flat_dl_idx}]; if (t && t.scrollIntoView) t.scrollIntoView({{block: 'center'}}); }})()"
    )
    locate_deadline = time.monotonic() + min(15.0, max(3.0, float(timeout)))
    dl_nodes = await _find_download_buttons(ctx)
    while flat_dl_idx >= len(dl_nodes) and time.monotonic() < locate_deadline:
        await asyncio.sleep(_sleep_step(ctx, 0.35))
        dl_nodes = await _find_download_buttons(ctx)
    if flat_dl_idx >= len(dl_nodes):
        raise SiteError("target_not_found", f"download button #{flat_dl_idx} not found in snapshot (found {len(dl_nodes)})", details={"turn_index": resolved_turn, "image_index": image_index})


async def _pull_and_validate_image(
    ctx: SiteContext, fresh_name: str, dest: Path, target_img: dict[str, Any], resolved_turn: int, image_index: int
) -> dict[str, Any]:
    """Pull the downloaded artifact locally and verify it holds real image bytes."""
    ctl = ctx.control_client
    await ctl.pull_artifact(ctx.profile_selector, fresh_name, dest)
    raw = dest.read_bytes() if dest.is_file() else b""
    if not raw or not looks_like_image(raw):
        dest.unlink(missing_ok=True)
        raise SiteError("download_failed", f"pulled artifact {fresh_name!r} is not valid image data ({len(raw)} bytes)", details={"artifact": fresh_name, "bytes": len(raw)})
    dims = parse_image_dimensions(raw)
    return {
        "path": str(dest),
        "bytes": len(raw),
        "width": dims[0] if dims else target_img.get("width") or 0,
        "height": dims[1] if dims else target_img.get("height") or 0,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "sandbox_artifact": fresh_name,
        "alt": target_img.get("alt") or "",
        "turn_index": resolved_turn,
        "image_index": image_index,
    }


async def download_generated_image(
    ctx: SiteContext,
    *,
    turns: list[dict[str, Any]],
    turn_index: int | None,
    image_index: int,
    dest: Path,
    timeout: float,
) -> dict[str, Any]:
    """Trigger Gemini's official download button and pull & validate image bytes."""
    ctl = ctx.control_client
    if ctl is None or not hasattr(ctl, "list_artifacts"):
        raise SiteError("connection_failed", "control_client artifact bridge is required to pull downloaded images")
    if dest.exists() and dest.is_dir():
        raise SiteError("invalid_params", f"--out points to an existing directory: {dest}", details={"out": str(dest)})
    resolved_turn, target_img, flat_dl_idx = _resolve_target_image(turns, turn_index, image_index)
    await _locate_download_button(ctx, flat_dl_idx, timeout, resolved_turn, image_index)
    before_keys = _artifact_keys(await ctl.list_artifacts(ctx.profile_selector))
    click_dl = _make_download_clicker(ctx, flat_dl_idx)
    await _retry_stale(click_dl)
    fresh_name = await _await_fresh_artifact_name(
        ctx,
        before_keys=before_keys,
        deadline=time.monotonic() + max(5.0, float(timeout)),
        retry_after=time.monotonic() + 12.0,
        click_again=click_dl,
        error_details={"turn_index": resolved_turn, "image_index": image_index},
    )
    return await _pull_and_validate_image(ctx, fresh_name, dest, target_img, resolved_turn, image_index)
