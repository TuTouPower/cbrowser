"""Render-wait lifecycle orchestration for Google Flow tile polling loops (t0396)."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any


async def _sleep(seconds: float) -> None:
    await asyncio.sleep(seconds)


async def _set_wait_mode(ctx: Any, enabled: bool, *, phase: str) -> bool:
    setter = getattr(ctx, "set_render_wait", None)
    if setter is None:
        return False
    return bool(await setter(enabled, phase=phase))


def _collect_fresh_pairs(
    tiles: list[dict[str, Any]],
    *,
    baseline: int,
    baseline_ids: set[str] | None,
    norm_asset_id: Callable[[Any], str],
) -> list[tuple[int, dict[str, Any]]]:
    if baseline_ids is not None:
        return [
            (offset, tile)
            for offset, tile in enumerate(tiles[:12])
            if (tid := norm_asset_id(tile.get("id"))) and tid not in baseline_ids
        ]
    if len(tiles) > baseline:
        return list(enumerate(tiles[: len(tiles) - baseline]))
    return []


def _is_candidate_tile(tile: dict[str, Any], *, kind: str | None) -> bool:
    if kind and tile.get("kind") != kind:
        return False
    if tile.get("is_upload"):
        return False
    if kind == "image" and tile.get("has_reuse") is False:
        return False
    return bool(tile.get("src") or tile.get("poster"))


def _match_fresh_tile(
    tiles: list[dict[str, Any]],
    *,
    baseline: int,
    baseline_ids: set[str] | None,
    kind: str | None,
    norm_asset_id: Callable[[Any], str],
    candidate_key: tuple[str, str, str] | None,
    candidate_seen: int,
) -> tuple[dict[str, Any] | None, tuple[str, str, str] | None, int]:
    fresh_pairs = _collect_fresh_pairs(
        tiles,
        baseline=baseline,
        baseline_ids=baseline_ids,
        norm_asset_id=norm_asset_id,
    )
    for offset, tile in fresh_pairs:
        if not _is_candidate_tile(tile, kind=kind):
            continue
        key = (
            str(tile.get("id", "")),
            str(tile.get("src", "")),
            str(tile.get("poster", "")),
        )
        candidate_seen = candidate_seen + 1 if key == candidate_key else 1
        candidate_key = key
        if candidate_seen >= 2:
            matched = dict(tile)
            matched["_index"] = offset
            return matched, candidate_key, candidate_seen
        break
    return None, candidate_key, candidate_seen


async def _check_page_errors(
    ctx: Any,
    *,
    flow_error_fn: Callable[..., Exception],
    classify_error_fn: Callable[[str], str],
) -> None:
    body = str(await ctx.evaluate("(document.body ? document.body.innerText : '')") or "")
    classified = classify_error_fn(body)
    if classified == "risk_rejected":
        raise flow_error_fn(ctx, "risk_rejected", "generation risk signal detected", charge_status="unknown")
    if classified == "safety_rejected":
        raise flow_error_fn(
            ctx,
            "safety_rejected",
            "generation safety rejection detected",
            charge_status="not_charged",
        )


async def _exit_wait_safely(
    ctx: Any,
    *,
    phase: str,
    wait_entered: bool,
    timed_out: bool,
    body_exc: BaseException | None,
) -> bool:
    if not wait_entered:
        return True
    try:
        await _set_wait_mode(ctx, False, phase=phase)
        return True
    except asyncio.CancelledError:
        raise
    except BaseException:
        if body_exc is None and not timed_out:
            raise
        return False


async def _post_restore_recheck(
    ctx: Any,
    *,
    baseline: int,
    baseline_ids: set[str] | None,
    kind: str | None,
    read_tiles: Callable[[Any], Awaitable[list[dict[str, Any]]]],
    norm_asset_id: Callable[[Any], str],
    candidate_key: tuple[str, str, str] | None,
    candidate_seen: int,
    flow_error_fn: Callable[..., Exception],
    classify_error_fn: Callable[[str], str],
) -> dict[str, Any] | None:
    tiles = await read_tiles(ctx)
    matched, candidate_key, candidate_seen = _match_fresh_tile(
        tiles,
        baseline=baseline,
        baseline_ids=baseline_ids,
        kind=kind,
        norm_asset_id=norm_asset_id,
        candidate_key=candidate_key,
        candidate_seen=candidate_seen,
    )
    if matched is not None:
        return matched
    if candidate_seen == 1:
        await _sleep(min(max(ctx.poll_interval, 0.25), 0.5))
        tiles = await read_tiles(ctx)
        matched, _k, _s = _match_fresh_tile(
            tiles,
            baseline=baseline,
            baseline_ids=baseline_ids,
            kind=kind,
            norm_asset_id=norm_asset_id,
            candidate_key=candidate_key,
            candidate_seen=candidate_seen,
        )
        if matched is not None:
            return matched
    await _check_page_errors(ctx, flow_error_fn=flow_error_fn, classify_error_fn=classify_error_fn)
    return None


async def run_wait_new_tile(
    ctx: Any,
    baseline: int,
    *,
    baseline_ids: set[str] | None = None,
    timeout: float = 300.0,
    kind: str | None = None,
    read_tiles: Callable[[Any], Awaitable[list[dict[str, Any]]]],
    norm_asset_id: Callable[[Any], str],
    flow_error_fn: Callable[..., Exception],
    classify_error_fn: Callable[[str], str],
) -> dict[str, Any]:
    """Poll for a newly generated Flow tile under reduced wait rendering."""
    deadline = time.monotonic() + timeout
    polls = 0
    candidate_key: tuple[str, str, str] | None = None
    candidate_seen = 0
    wait_entered = await _set_wait_mode(ctx, True, phase="generation")
    body_exc: BaseException | None = None
    timed_out = False
    restored_cleanly = True
    try:
        while True:
            tiles = await read_tiles(ctx)
            matched, candidate_key, candidate_seen = _match_fresh_tile(
                tiles,
                baseline=baseline,
                baseline_ids=baseline_ids,
                kind=kind,
                norm_asset_id=norm_asset_id,
                candidate_key=candidate_key,
                candidate_seen=candidate_seen,
            )
            if matched is not None:
                return matched
            await _check_page_errors(ctx, flow_error_fn=flow_error_fn, classify_error_fn=classify_error_fn)
            polls += 1
            if polls >= 400 or time.monotonic() >= deadline:
                timed_out = True
                break
            await _sleep(max(ctx.poll_interval, 2.0))
    except BaseException as exc:
        body_exc = exc
        raise
    finally:
        restored_cleanly = await _exit_wait_safely(
            ctx,
            phase="generation",
            wait_entered=wait_entered,
            timed_out=timed_out,
            body_exc=body_exc,
        )

    if not restored_cleanly:
        raise flow_error_fn(
            ctx,
            "submitted_outcome_unknown",
            "generation submitted and exit-wait restore failed; refusing to auto-retry",
            charge_status="unknown",
            restore_failed=True,
            hint="use assets-find/download to recover the asset without re-submitting",
        )
    rescued = await _post_restore_recheck(
        ctx,
        baseline=baseline,
        baseline_ids=baseline_ids,
        kind=kind,
        read_tiles=read_tiles,
        norm_asset_id=norm_asset_id,
        candidate_key=candidate_key,
        candidate_seen=candidate_seen,
        flow_error_fn=flow_error_fn,
        classify_error_fn=classify_error_fn,
    )
    if rescued is not None:
        return rescued
    raise flow_error_fn(
        ctx,
        "submitted_outcome_unknown",
        "generation submitted but no new media appeared; refusing to auto-retry",
        charge_status="unknown",
        hint="use assets-find/download to recover the asset without re-submitting",
    )
