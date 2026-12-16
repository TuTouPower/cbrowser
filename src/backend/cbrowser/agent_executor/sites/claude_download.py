"""Session Files / Artifacts listing and download retrieval for Claude Web (t0407)."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from .claude_dom import _click_located, _locate_button, _retry_stale, _sleep_step
from .claude_probes import (
    _JS_FILES_PROBE,
    build_wiggle_download_js,
    extract_chat_id,
    looks_like_image,
)
from .errors import SiteError
from .runtime import SiteContext

_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}


def _artifact_keys(listing: dict[str, Any]) -> set[tuple[str, str]]:
    return {
        (str(i.get("artifact_id") or i.get("id") or ""), str(i.get("name") or i.get("filename") or ""))
        for i in (listing.get("items") or [])
        if str(i.get("direction") or "download") == "download"
    }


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


async def _click_if_present(ctx: SiteContext, locate_fn: Callable[[], Awaitable[str | None]]) -> bool:
    async def _attempt() -> bool:
        ref = await locate_fn()
        if not ref:
            return False
        await ctx.click_ref(ref)
        return True

    return bool(await _retry_stale(_attempt))


async def list_session_files(ctx: SiteContext) -> dict[str, Any]:
    """Enumerate files and artifacts attached to or produced in the current Claude chat."""
    probe = await ctx.evaluate(_JS_FILES_PROBE)
    data = probe if isinstance(probe, dict) else {"files": [], "sources": []}
    files = list(data.get("files") or [])
    if not files:
        pressed = await ctx.evaluate(
            "document.querySelector('[data-testid=\"wiggle-controls-actions-toggle\"]')?.getAttribute('aria-pressed')"
        )
        async def _locate_toggle() -> str | None:
            return await _locate_button(
                ctx, testid="wiggle-controls-actions-toggle", labels=("Files",)
            )

        if pressed != "true" and await _click_if_present(ctx, _locate_toggle):
            await asyncio.sleep(_sleep_step(ctx, 0.5))
            probe2 = await ctx.evaluate(_JS_FILES_PROBE)
            if isinstance(probe2, dict) and probe2.get("files"):
                files = list(probe2.get("files") or [])
            await _click_if_present(ctx, _locate_toggle)
    indexed = [{**item, "index": idx} for idx, item in enumerate(files)]
    return {"chat_id": data.get("chat_id"), "count": len(indexed), "files": indexed}


def _select_target_file(
    files: list[dict[str, Any]], *, file_query: str, index: int | None
) -> dict[str, Any]:
    if not files:
        raise SiteError("target_not_found", "no files or artifacts found in active Claude conversation")
    if file_query:
        low = file_query.strip().lower()
        exact = [
            f
            for f in files
            if str(f.get("name") or "").lower() == low or str(f.get("path") or "").lower() == low
        ]
        matches = exact or [
            f
            for f in files
            if low in str(f.get("name") or "").lower() or low in str(f.get("path") or "").lower()
        ]
        if len(matches) > 1:
            raise SiteError(
                "invalid_params",
                f"multiple session files match {file_query!r}; specify exact name or --index",
                details={"matches": [{"index": m.get("index"), "name": m.get("name"), "path": m.get("path")} for m in matches]},
            )
        if not matches:
            raise SiteError("target_not_found", f"session file {file_query!r} not found", details={"available": [f.get("name") for f in files]})
        return matches[0]
    if index is not None:
        try:
            return files[index]
        except IndexError as exc:
            raise SiteError("invalid_params", f"file --index {index} out of range (count={len(files)})") from exc
    outputs = [f for f in files if f.get("kind") in ("output", "artifact")]
    if outputs:
        return outputs[-1]
    cards = [f for f in files if f.get("kind") in ("inline_card", "drawer_file")]
    return cards[-1] if cards else files[-1]


def _matches_file_label(label: str, target_name: str) -> bool:
    low_lbl = label.lower()
    low_name = target_name.lower()
    stem = Path(target_name).stem.lower().replace("_", " ").replace("-", " ")
    return low_name in low_lbl or (bool(stem) and stem in low_lbl.replace("_", " ").replace("-", " "))


async def _find_download_trigger_ref(
    ctx: SiteContext, target_name: str, *, allow_generic_single: bool = False
) -> str | None:
    nodes = await ctx.snapshot_nodes()
    ctx._cached_nodes = nodes
    dl_btns = [
        n
        for n in nodes
        if n.get("ref")
        and n.get("role") == "button"
        and "download" in str(n.get("name") or "").lower()
    ]
    for n in dl_btns:
        if _matches_file_label(str(n.get("name") or ""), target_name):
            return str(n["ref"])
    if allow_generic_single and len(dl_btns) == 1:
        if str(dl_btns[0].get("name") or "").strip().lower() == "download":
            return str(dl_btns[0]["ref"])
    return None


async def _open_card_for_file(ctx: SiteContext, target_name: str) -> bool:
    async def _locate_card() -> str | None:
        nodes = await ctx.snapshot_nodes()
        ctx._cached_nodes = nodes
        for n in nodes:
            if not n.get("ref"):
                continue
            testid = (n.get("attrs") or {}).get("data-testid")
            nm = str(n.get("name") or "")
            if (testid == "file-card-open" or n.get("role") == "button") and _matches_file_label(nm, target_name):
                if "download" not in nm.lower() and "remove" not in nm.lower():
                    return str(n["ref"])
        return None

    if not await _click_if_present(ctx, _locate_card):
        return False
    await asyncio.sleep(_sleep_step(ctx, 0.45))
    return True


async def _trigger_sidepane_more_download(ctx: SiteContext) -> bool:
    async def _locate_more() -> str | None:
        nodes = await ctx.snapshot_nodes()
        ctx._cached_nodes = nodes
        return next(
            (
                str(n["ref"])
                for n in reversed(nodes)
                if n.get("ref")
                and n.get("role") == "button"
                and str(n.get("name") or "").strip() == "More options"
            ),
            None,
        )

    if not await _click_if_present(ctx, _locate_more):
        return False
    await asyncio.sleep(_sleep_step(ctx, 0.3))

    async def _find_dl_item() -> str | None:
        m_nodes = await ctx.snapshot_nodes()
        for roles in (("menuitem", "menuitemradio"), ("button",)):
            for n in reversed(m_nodes):
                if n.get("ref") and n.get("role") in roles and "download" in str(n.get("name") or "").lower():
                    return str(n["ref"])
        return None

    try:
        await _click_located(ctx, _find_dl_item, timeout=3.0, error_message="Download menu item not found")
        return True
    except SiteError:
        await ctx.press_key("Escape")
        return False


async def _poll_new_download(
    ctx: SiteContext, before_keys: set[tuple[str, str]], *, wait_s: float, step_s: float
) -> str | None:
    ctl = ctx.control_client
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        fresh = _fresh_download_names(await ctl.list_artifacts(ctx.profile_selector), before_keys)
        if fresh:
            return fresh[-1]
        await asyncio.sleep(_sleep_step(ctx, step_s))
    return None


async def _try_ui_download(
    ctx: SiteContext, target: dict[str, Any], *, before_keys: set[tuple[str, str]], timeout: float
) -> str | None:
    target_name = str(target.get("name") or "")
    if await _click_if_present(ctx, lambda: _find_download_trigger_ref(ctx, target_name)):
        if found := await _poll_new_download(ctx, before_keys, wait_s=min(4.0, timeout), step_s=0.3):
            return found
    if target.get("kind") == "upload" and str(target.get("path") or "").startswith("/"):
        return None
    if not await _open_card_for_file(ctx, target_name):
        return None
    if await _click_if_present(ctx, lambda: _find_download_trigger_ref(ctx, target_name, allow_generic_single=True)):
        if found := await _poll_new_download(ctx, before_keys, wait_s=min(4.0, timeout), step_s=0.3):
            return found
    if await _trigger_sidepane_more_download(ctx):
        return await _poll_new_download(ctx, before_keys, wait_s=min(12.0, timeout), step_s=0.35)
    return None


async def _fetch_wiggle_file_bytes(ctx: SiteContext, cid: str, remote_path: str) -> bytes | None:
    res = await ctx.evaluate(build_wiggle_download_js(cid, remote_path))
    if not isinstance(res, dict) or not res.get("ok") or not res.get("b64"):
        return None
    return base64.b64decode(str(res["b64"]))


def _validate_and_finalize(dest: Path, raw: bytes, target: dict[str, Any], *, via: str, artifact_name: str = "") -> dict[str, Any]:
    if not raw:
        dest.unlink(missing_ok=True)
        raise SiteError("download_failed", "downloaded file is empty (0 bytes)", details={"file": target})
    exts = {Path(str(target.get("name") or "")).suffix.lower(), dest.suffix.lower()}
    if (exts & _IMAGE_EXTS) and not looks_like_image(raw):
        dest.unlink(missing_ok=True)
        raise SiteError("download_failed", f"downloaded image file {dest.name!r} failed image magic validation", details={"bytes": len(raw)})
    return {
        "path": str(dest),
        "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "name": target.get("name") or dest.name,
        "remote_path": target.get("path") or "",
        "via": via,
        **({"sandbox_artifact": artifact_name} if artifact_name else {}),
    }


async def download_session_file(
    ctx: SiteContext,
    *,
    file_query: str = "",
    index: int | None = None,
    dest: Path,
    timeout: float = 45.0,
) -> dict[str, Any]:
    """Download a session file or Artifact via UI/``/exchange/downloads`` (or wiggle API fallback)."""
    ctl = ctx.control_client
    if ctl is None or not hasattr(ctl, "list_artifacts"):
        raise SiteError("connection_failed", "control_client artifact bridge is required for download-file")
    if dest.exists() and dest.is_dir():
        raise SiteError("invalid_params", f"--out points to an existing directory: {dest}", details={"out": str(dest)})
    listing = await list_session_files(ctx)
    target = _select_target_file(list(listing.get("files") or []), file_query=file_query, index=index)
    before_keys = _artifact_keys(await ctl.list_artifacts(ctx.profile_selector))
    fresh_name = await _try_ui_download(ctx, target, before_keys=before_keys, timeout=timeout)
    if fresh_name:
        await ctl.pull_artifact(ctx.profile_selector, fresh_name, dest)
        raw = dest.read_bytes() if dest.is_file() else b""
        return _validate_and_finalize(dest, raw, target, via="exchange_downloads", artifact_name=fresh_name)

    cid = str(listing.get("chat_id") or extract_chat_id(str(await ctx.evaluate("location.href") or "")) or "")
    remote_path = str(target.get("path") or "")
    if cid and remote_path.startswith("/"):
        raw = await _fetch_wiggle_file_bytes(ctx, cid, remote_path)
        if raw:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(raw)
            return _validate_and_finalize(dest, raw, target, via="wiggle_api")

    raise SiteError(
        "download_failed",
        f"failed to download Claude file {target.get('name')!r}",
        details={"target": target, "chat_id": cid},
    )
