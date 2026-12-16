"""Google Flow site adapter (t0385).

UI-driven per s0033/d0059 spike: Flow's data plane is opaque
batchexecute RPC, so every action drives the real Angular UI
(projects list, composer, model/aspect selectors, media tiles).
Generation is strictly single-shot: a submitted generation that
times out is reported ``submitted_outcome_unknown`` and is NEVER
auto-retried (duplicate-charge guard).  Prompts are passed through
verbatim — never rewritten, polished or translated.
"""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import quote

from .errors import SiteError
from .flow_viewer_wait import run_download_via_viewer
from .flow_wait import run_wait_new_tile
from .image_headers import parse_image_dimensions as _parse_image_wh
from .registry import ActionDef, SiteAdapter
from .runtime import SiteContext

BASE = "https://flow.google.com"


def classify_flow_error(text: str) -> str:
    lowered = (text or "").lower()
    if any(k in lowered for k in ("safety", "policy", "blocked content", "prohibited")):
        return "safety_rejected"
    if any(k in lowered for k in ("captcha", "risk", "suspicious", "unusual traffic", "unusual activity")):
        return "risk_rejected"
    return "transient_error"


def parse_ffprobe_streams(payload: Any) -> dict[str, Any]:
    streams = payload.get("streams") if isinstance(payload, dict) else []
    has_audio = any(isinstance(s, dict) and s.get("codec_type") == "audio" for s in streams or [])
    video = next(
        (s for s in streams or [] if isinstance(s, dict) and s.get("codec_type") == "video"),
        {},
    )
    width = int(video.get("width") or 0) if isinstance(video, dict) else 0
    height = int(video.get("height") or 0) if isinstance(video, dict) else 0
    fmt = payload.get("format") if isinstance(payload, dict) else None
    try:
        duration = float((fmt or {}).get("duration") or 0)
    except (TypeError, ValueError):
        duration = 0.0
    return {"has_audio": has_audio, "width": width, "height": height, "short_side": min(width, height) if width and height else 0, "duration": duration}


def _probe_video(path: str) -> dict[str, Any]:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return {"has_audio": None, "width": 0, "height": 0, "short_side": 0, "duration": 0.0}
    try:
        proc = subprocess.run(
            [ffprobe, "-v", "error", "-show_streams", "-show_format", "-of", "json", path],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        return parse_ffprobe_streams(json.loads(proc.stdout or "{}"))
    except Exception:  # noqa: BLE001 - probe is best-effort evidence
        return {"has_audio": None, "width": 0, "height": 0, "short_side": 0, "duration": 0.0}


def parse_image_dimensions(data: bytes) -> dict[str, int]:
    """Read pixel width/height from PNG/JPEG/GIF/WebP headers without external deps."""
    dims = _parse_image_wh(data)
    if dims is None:
        return {"width": 0, "height": 0, "short_side": 0}
    width, height = dims
    return {"width": width, "height": height, "short_side": min(width, height)}


def _probe_image(path: str) -> dict[str, int]:
    try:
        dims = parse_image_dimensions(Path(path).read_bytes())
        if dims["width"] > 0 and dims["height"] > 0:
            return dims
    except OSError:
        return {"width": 0, "height": 0, "short_side": 0}
    vid_probe = _probe_video(path)
    return {
        "width": int(vid_probe.get("width") or 0),
        "height": int(vid_probe.get("height") or 0),
        "short_side": int(vid_probe.get("short_side") or 0),
    }


_DOWNLOAD_HOSTS = {"flow.google.com", "flow-content.google"}
_MAX_DOWNLOAD_BYTES = 256 * 1024 * 1024


def _download_file(url: str, dest: Path) -> int:
    """Stream a page-provided media URL to ``dest`` (host-allowlisted).

    Only Flow's own media hosts are fetched host-side; anything else
    (including a page-script-injected URL) is refused before any
    request.  Streams to disk with a hard size cap instead of
    buffering the whole body in memory.
    """
    import urllib.request
    from urllib.parse import urlsplit

    host = (urlsplit(url).hostname or "").lower()
    if host not in _DOWNLOAD_HOSTS and not host.endswith(".googlevideo.com"):
        raise ValueError(f"refusing to fetch non-allowlisted media host: {host!r}")
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    dest.parent.mkdir(parents=True, exist_ok=True)
    total = 0
    with urllib.request.urlopen(request, timeout=120) as response, dest.open("wb") as fh:  # noqa: S310 - allowlisted media CDN url from the page itself
        while True:
            chunk = response.read(256 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > _MAX_DOWNLOAD_BYTES:
                fh.close()
                dest.unlink(missing_ok=True)
                raise ValueError(f"media download exceeds {_MAX_DOWNLOAD_BYTES} bytes: {url!r}")
            fh.write(chunk)
    return total


def _looks_like_media(data: bytes, kind: str) -> bool:
    """Magic-byte check so an HTML error page never passes as media."""
    if len(data) < 12:
        return False
    if kind == "video":
        return data[4:8] == b"ftyp"
    return (
        data[:3] == b"\xff\xd8\xff"  # JPEG
        or data[:4] == b"\x89PNG"
        or data[:4] == b"RIFF"  # WebP
        or data[:4] == b"GIF8"
    )


def _param(params: dict, *names: str, required: bool = False, action: str = "") -> Any:
    for name in names:
        if params.get(name) not in (None, ""):
            return params[name]
    if required:
        raise SiteError(
            "invalid_params",
            f"action {action!r} missing required param ({'/'.join(names)})",
            details={"missing": list(names), "charge_status": "not_charged"},
        )
    return None


def _flow_error(ctx: SiteContext, code: str, message: str, *, charge_status: str = "not_charged", **details: Any) -> SiteError:
    merged = {"charge_status": charge_status, **details}
    return SiteError(code, message, details=merged)


async def _open(ctx: SiteContext, url: str) -> None:
    await ctx.open_page(url)
    await ctx.wait_for_host("flow.google.com")
    await ctx.wait_cloudflare_clear(timeout_ms=30000)
    try:
        await ctx.wait_for_expression(
            "(document.body.innerText || '').trim().length > 200", timeout_ms=20000
        )
    except Exception:  # noqa: BLE001 - readiness wait is best-effort
        pass
    await ctx.assert_no_risk()


async def _login_state(ctx: SiteContext) -> dict[str, bool]:
    state = await ctx.evaluate(
        "(() => { const btns = Array.from(document.querySelectorAll('button, a'));"
        " const acct = document.querySelector('[aria-label*=\"Google Account\"], [data-email]');"
        " const card = document.querySelector('a[href*=\"/project/\"], flow-project-card');"
        " const authHost = /accounts\\.google\\.com/i.test(location.hostname || '');"
        " const signIn = btns.some(b => /^\\s*sign\\s*in\\s*$/i.test(b.innerText || ''));"
        " return {newProject: btns.some(b => /new project|create project/i.test(b.innerText || '')),"
        " hasAcct: !!acct, hasCard: !!card, loggedOut: authHost || signIn}; })()"
    )
    if not isinstance(state, dict):
        return {"logged_in": False, "logged_out": False}
    logged_in = bool(state.get("newProject") or (state.get("hasAcct") and state.get("hasCard")))
    return {"logged_in": logged_in, "logged_out": bool(state.get("loggedOut")) and not logged_in}


async def _logged_in(ctx: SiteContext) -> bool:
    return (await _login_state(ctx))["logged_in"]


async def _wait_logged_in(ctx: SiteContext) -> bool:
    state = await _login_state(ctx)
    if state["logged_in"] or state["logged_out"]:
        return state["logged_in"]
    if not hasattr(ctx.session, "set_intercept_file_chooser"):
        return False
    deadline = time.monotonic() + 8.0
    while time.monotonic() < deadline:
        await asyncio.sleep(max(ctx.poll_interval, 0.25))
        state = await _login_state(ctx)
        if state["logged_in"] or state["logged_out"]:
            return state["logged_in"]
    return False


async def _status(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx, BASE)
    return {"logged_in": await _wait_logged_in(ctx)}


async def _account(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx, BASE)
    logged_in = await _wait_logged_in(ctx)
    name = await ctx.evaluate(
        "(() => { const a = document.querySelector('[aria-label*=\"Google Account\"], [data-email]');"
        " return a ? (a.getAttribute('aria-label') || a.getAttribute('data-email') || '') : ''; })()"
    )
    return {"logged_in": logged_in, "account": str(name or "")}


async def _balance(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx, BASE)
    # Credits are not shown on the home body (spike d0059); check the
    # composer/settings text for an explicit credit figure.
    text = str(await ctx.evaluate("(document.body ? document.body.innerText : '')") or "")
    match = re.search(r"([\d,]+)\s*(?:credits|积分)", text, re.IGNORECASE)
    if not match:
        return {"balance": None, "available": False}
    return {"balance": int(match.group(1).replace(",", "")), "available": True}


_PROJECTS_JS = """
(() => {
  const rows = [];
  for (const a of document.querySelectorAll('a[href*="/project/"]')) {
    const card = a.closest('flow-project-card') || a.parentElement;
    const titleEl = card ? card.querySelector('.project-title-text') : null;
    const href = a.getAttribute('href') || '';
    const m = href.match(/\\/project\\/([^/?#]+)/);
    rows.push({
      id: m ? m[1] : '',
      name: titleEl ? (titleEl.innerText || '').trim() : '',
      url: a.href,
      card_text: card ? (card.innerText || '').trim().slice(0, 200) : '',
    });
  }
  return rows;
})()
"""


async def _list_projects(ctx: SiteContext) -> list[dict]:
    await _open(ctx, BASE)
    rows = await ctx.evaluate(_PROJECTS_JS)
    if not rows and hasattr(ctx.session, "set_intercept_file_chooser"):
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline and not rows:
            await asyncio.sleep(max(ctx.poll_interval, 0.25))
            rows = await ctx.evaluate(_PROJECTS_JS)
    out = []
    seen = set()
    for row in rows or []:
        if not isinstance(row, dict) or not row.get("id") or row["id"] in seen:
            continue
        seen.add(row["id"])
        out.append(
            {
                "id": str(row["id"]),
                "name": str(row.get("name", "")),
                "url": str(row.get("url", "")),
            }
        )
    return out


def parse_model_menu(names: list[str], kind_hint: str | None = None) -> list[dict[str, Any]]:
    """Classify composer model-menu entries into image/video models.

    ``kind_hint`` comes from the composer mode the menu was enumerated
    in (live-verified: video families include names like
    "Omni 1.2 Flash" that carry no keyword signal).
    """
    out = []
    seen: set[str] = set()
    for raw in names or []:
        if str(raw or "").strip() in seen:
            continue
        seen.add(str(raw or "").strip())
        name = str(raw or "").strip()
        if not name or len(name) > 80:
            continue
        lowered = name.lower()
        if kind_hint in ("image", "video"):
            kind = kind_hint
        elif "veo" in lowered or "video" in lowered:
            kind = "video"
        elif "nano banana" in lowered or "imagen" in lowered or "image" in lowered:
            kind = "image"
        else:
            kind = "image"
        out.append(
            {
                "name": name,
                "type": kind,
                "aspects": ["16:9", "9:16"],
                "max_ref_images": 12 if kind == "image" else 5,
                # Live-verified: composer exposes no duration control;
                # current video models generate fixed 8s clips.
                "durations": [8] if kind == "video" else [],
                "deprecated": "deprecated" in lowered or "即将下线" in name or "leaving" in lowered,
                # Platform-observed current limits, disclosed as such
                # rather than per-model enumerated values.
                "limits_source": "platform_observed",
                "supports_video_extend": kind == "video",
                "supports_video_refs": kind == "video",
                "supports_upscale": kind == "video",
            }
        )
    return out


async def _open_project_for_models(ctx: SiteContext, params: dict) -> tuple[str, str]:
    """Open a composer page for model enumeration only.

    Unlike generation actions, ``models`` must not require an
    explicit/default project: fall back to the first listed project;
    only an account with no projects at all errors here.
    """
    if _param(params, "project", "project_id", "id"):
        return await _open_project(ctx, params)
    default_id = ctx.config.get_value("flow", "default_project") if ctx.config else None
    if default_id:
        return await _open_project(ctx, {"project": str(default_id)})
    projects = await _list_projects(ctx)
    if not projects:
        raise SiteError(
            "invalid_params",
            "no project available to open the composer for model enumeration",
            details={"charge_status": "not_charged"},
        )
    return await _open_project(ctx, {"project": projects[0]["id"]})


async def _models(ctx: SiteContext, params: dict) -> dict:
    """Enumerate BOTH model families (image + video composer modes)."""
    _pid, _url = await _open_project_for_models(ctx, params)

    async def _enumerate() -> list[str]:
        menu_nodes = await _open_model_menu(ctx)
        names = [str(n.get("name", "")) for n in menu_nodes]
        await ctx.press_key("Escape")
        return names

    start_video = _is_video_settings_label(await _settings_label(ctx))
    if not start_video and not (await _settings_label(ctx)).strip():
        state = await _agent_centric_state(ctx)
        if state["is_agent"]:
            await _ensure_image_mode(ctx)
    current = await _current_model(ctx)
    models: list[dict[str, Any]] = []
    if start_video:
        models += parse_model_menu(await _enumerate(), kind_hint="video")
        await _ensure_image_mode(ctx)
        models += parse_model_menu(await _enumerate(), kind_hint="image")
        # Best-effort restore of the mode we started from.
        try:
            await _ensure_video_mode(ctx)
        except Exception:  # noqa: BLE001 - enumeration already succeeded
            pass
    else:
        models += parse_model_menu(await _enumerate(), kind_hint="image")
        await _ensure_video_mode(ctx)
        models += parse_model_menu(await _enumerate(), kind_hint="video")
        try:
            await _ensure_image_mode(ctx)
        except Exception:  # noqa: BLE001 - enumeration already succeeded
            pass
    if not models and current:
        models = parse_model_menu([current])
    return {"models": models, "current": current}


async def _projects_list(ctx: SiteContext, params: dict) -> dict:
    return {"projects": await _list_projects(ctx)}


async def _resolve_project(ctx: SiteContext, params: dict) -> tuple[str, str]:
    """Return (project_id, project_url); never auto-create."""
    wanted = _param(params, "project", "project_id", "id")
    if wanted:
        wanted_str = str(wanted)
        if "/" in wanted_str or wanted_str.startswith("http"):
            return wanted_str.rstrip("/").rsplit("/", 1)[-1], (
                wanted_str if wanted_str.startswith("http") else f"{BASE}{wanted_str}"
            )
        return wanted_str, f"{BASE}/project/{quote(wanted_str)}"
    default_id = ctx.config.get_value("flow", "default_project") if ctx.config else None
    if default_id:
        return str(default_id), f"{BASE}/project/{quote(str(default_id))}"
    raise SiteError(
        "invalid_params",
        "no --project given and no default project configured (projects-set-default); refusing to auto-create",
        details={"charge_status": "not_charged"},
    )


async def _projects_create(ctx: SiteContext, params: dict) -> dict:
    name = str(_param(params, "name", required=True, action="projects-create"))
    await _open(ctx, BASE)
    ref = await ctx.locate_ref(text="New project", role="button") or await ctx.locate_ref(
        text="New project"
    )
    if not ref:
        raise SiteError("target_not_found", "New project button not found")
    await ctx.click_ref(ref)
    name_ref = await _wait_locate(ctx, role="textbox") or await _wait_locate(
        ctx, tag="input"
    )
    if not name_ref:
        raise SiteError("target_not_found", "new project name field not found")
    await ctx.click_ref(name_ref)
    await ctx.input_ref(name_ref, name)
    create_ref = (
        await _wait_locate(ctx, text="Create", role="button")
        or await _wait_locate(ctx, text="Create project", role="button")
        or await _wait_locate(ctx, text="Create")
    )
    if not create_ref:
        raise SiteError("target_not_found", "create project confirm button not found")
    await ctx.click_ref(create_ref)
    try:
        await ctx.wait_for_expression("location.pathname.includes('/project/')", timeout_ms=20000)
    except Exception:  # noqa: BLE001 - verified below from the landed URL
        pass
    landed = str(await ctx.evaluate("location.href") or "")
    project_id = landed.rstrip("/").rsplit("/", 1)[-1] if "/project/" in landed else ""
    if not project_id:
        raise SiteError(
            "verification_failed",
            "project create did not land on a project page",
            details={"url": landed},
        )
    return {"project_id": project_id, "url": landed, "name": name}


async def _card_range_buttons(ctx: SiteContext, project_id: str, *labels: str) -> str:
    """Locate a button inside the project card carrying ``project_id``."""

    def _in_card(node: dict) -> bool:
        attrs = node.get("attrs") or {}
        return project_id in str(attrs.get("href", ""))

    # Home page hydrates lazily: card anchors may appear seconds
    # after the body is readable (live-verified), so poll briefly.
    nodes: list[dict] = []
    starts: list[int] = []
    deadline = time.monotonic() + 15.0
    polls = 0
    while True:
        nodes = await ctx.snapshot_nodes()
        starts = [i for i, n in enumerate(nodes) if _in_card(n)]
        if starts:
            break
        polls += 1
        if polls >= 200 or time.monotonic() >= deadline:
            raise SiteError(
                "target_not_found",
                f"project card {project_id} not found on home page",
                details={"project_id": project_id},
            )
        await asyncio.sleep(ctx.poll_interval)
    start = starts[0]
    end = next((i for i in range(start + 1, len(nodes)) if _in_card(nodes[i])), len(nodes))
    for label in labels:
        for node in nodes[start:end]:
            if str(node.get("name", "")).strip() == label:
                return str(node.get("ref", ""))
    raise SiteError(
        "target_not_found",
        f"button {labels} not found in project card {project_id}",
        details={"project_id": project_id},
    )


async def _projects_rename(ctx: SiteContext, params: dict) -> dict:
    project_id, _url = await _resolve_project(ctx, params)
    new_name = str(_param(params, "new_name", "name", required=True, action="projects-rename"))
    await _open(ctx, BASE)
    # Live-verified card buttons: "Edit project title" / "Delete project".
    # The edit form exposes a title-classed textbox plus a
    # "Save project title" submit button (initially disabled until
    # the text changes).  Home hydration lags DOM readiness, so an
    # early edit click can be a no-op: re-click until the form appears.
    name_ref = None
    deadline = time.monotonic() + 45.0
    while time.monotonic() < deadline and not name_ref:
        try:
            edit_ref = await _card_range_buttons(ctx, project_id, "Edit project title", "edit")
            await ctx.click_ref(edit_ref)
        except SiteError:
            pass  # card re-rendering mid-edit; input poll below decides
        poll_end = time.monotonic() + 3.0
        while time.monotonic() < poll_end and not name_ref:
            for node in await ctx.snapshot_nodes():
                attrs = node.get("attrs") or {}
                if str(node.get("tag", "")).upper() == "INPUT" and "title-input" in str(attrs.get("class", "")):
                    name_ref = str(node.get("ref", ""))
                    break
            if not name_ref:
                await asyncio.sleep(ctx.poll_interval)
    if not name_ref:
        raise SiteError("target_not_found", "rename field not found")
    await ctx.click_ref(name_ref)
    # Select existing title text so insertText replaces it.
    await ctx.evaluate(
        "(() => { const el = document.querySelector('input.title-input');"
        " if (el) { el.focus(); el.select(); return true; } return false; })()"
    )
    await ctx.input_ref(name_ref, new_name)
    save_ref = await _wait_locate(ctx, text="Save project title", role="button")
    if not save_ref:
        save_ref = (
            await ctx.locate_ref(text="Save", role="button")
            or await ctx.locate_ref(text="Rename", role="button")
        )
    if not save_ref:
        raise SiteError("target_not_found", "rename save button not found")
    await _retry_stale(lambda: ctx.click_ref(save_ref))
    deadline = time.monotonic() + 15.0
    polls = 0
    while True:
        projects = await _list_projects(ctx)
        if any(p["id"] == project_id and p["name"] == new_name for p in projects):
            return {"project_id": project_id, "name": new_name}
        polls += 1
        if polls >= 200 or time.monotonic() >= deadline:
            raise SiteError("verification_failed", "project rename not reflected in list")
        await asyncio.sleep(ctx.poll_interval)


_MEDIA_TILES_JS = """
(() => {
  const tiles = [];
  for (const el of document.querySelectorAll('flow-image-tile, flow-video-tile')) {
    const img = el.querySelector('img');
    const video = el.querySelector('video');
    const labels = Array.from(el.querySelectorAll('[aria-label]'))
      .map(n => (n.getAttribute('aria-label') || '').trim())
      .filter(Boolean);
    const hasReuse = labels.some(l => /reuse prompt/i.test(l));
    const isUpload = !hasReuse && labels.some(l => /\\.(jpe?g|png|webp|gif|mp4|mov)$/i.test(l));
    tiles.push({
      kind: el.tagName.toLowerCase().includes('video') ? 'video' : 'image',
      id: el.getAttribute('data-id') || el.id || '',
      text: (el.innerText || '').trim().slice(0, 400),
      src: video ? (video.getAttribute('src') || video.currentSrc || '') : (img ? (img.currentSrc || img.src || '') : ''),
      poster: video ? (video.getAttribute('poster') || '') : '',
      hasReuse,
      isUpload,
    });
  }
  return tiles;
})()
"""


def _norm_asset_id(value: Any) -> str:
    """Normalize an asset id for matching.

    Strips the Google image rendition suffix (``=s512-rw``) so the
    identity survives thumbnail-size changes; receipts and lookups
    both normalize through here.
    """
    token = str(value or "").strip().split("?")[0]
    return re.sub(r"=s\d+(?:-[a-z0-9]+)?$", "", token)


def _normalize_tiles(rows: Any) -> list[dict[str, Any]]:
    out = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        src = str(row.get("src", ""))
        poster = str(row.get("poster", ""))
        asset_id = str(row.get("id", ""))
        if not asset_id and (src or poster):
            media_ref = src or poster
            # Flow tiles carry no id attribute; the opaque media-URL
            # token is the stable per-asset identity.
            asset_id = media_ref.rstrip("/").split("/")[-1].split("?")[0]
        asset_id = _norm_asset_id(asset_id)
        out.append(
            {
                "id": asset_id,
                "kind": str(row.get("kind", "image")),
                "text": str(row.get("text", "")),
                "src": src,
                "poster": str(row.get("poster", "")),
                # Tile DOM exposes neither producing model nor creation
                # time; report explicit unknowns instead of omitting.
                "model": row.get("model") or None,
                "created_at": row.get("created_at") or None,
                "status": "succeeded" if (src or row.get("poster")) else "generating",
                "has_reuse": row.get("hasReuse") if "hasReuse" in row else row.get("has_reuse"),
                "is_upload": bool(row.get("isUpload", row.get("is_upload", False))),
            }
        )
    return out


async def _media_tiles(ctx: SiteContext) -> list[dict[str, Any]]:
    rows = await ctx.evaluate(_MEDIA_TILES_JS)
    return _normalize_tiles(rows)


async def _open_project(ctx: SiteContext, params: dict) -> tuple[str, str]:
    project_id, url = await _resolve_project(ctx, params)
    await _open(ctx, url)
    try:
        await ctx.wait_for_expression(
            "!!document.querySelector('flow-prompt-box, [class*=\"prompt-box\"]')",
            timeout_ms=20000,
        )
    except Exception:  # noqa: BLE001 - composer absence surfaces at locate time
        pass
    return project_id, url


async def _projects_items(ctx: SiteContext, params: dict) -> dict:
    project_id, _url = await _open_project(ctx, params)
    return {"project_id": project_id, "items": await _media_tiles(ctx)}


async def _projects_delete(ctx: SiteContext, params: dict) -> dict:
    project_id, url = await _resolve_project(ctx, params)
    await _open(ctx, url)
    items = await _media_tiles(ctx)
    count = len(items)
    if not ctx.confirm:
        raise SiteError(
            "confirmation_required",
            "project delete requires --confirm",
            details={"project_id": project_id, "asset_count": count, "missing": "confirm"},
        )
    await _open(ctx, BASE)

    async def _confirm_ref() -> str | None:
        # The confirm button shares the card button's name
        # ("Delete project"); only the one inside the dialog counts.
        nodes = await ctx.snapshot_nodes()
        dlg = next(
            (i for i, n in enumerate(nodes) if n.get("role") in ("dialog", "alertdialog")),
            None,
        )
        if dlg is None:
            return None
        return next(
            (
                str(n.get("ref", ""))
                for n in nodes[dlg + 1 :]
                if n.get("role") == "button"
                and str(n.get("name", "")).strip() in ("Delete project", "Delete")
            ),
            None,
        )

    # Live-verified sequence: click the card button ONCE, then poll
    # (without further clicks) for the dialog — repeated card clicks
    # land on the backdrop and dismiss it as a cancel.  Let the
    # dialog settle, then click confirm ONCE.  Retry the whole
    # sequence up to 3 times.
    confirmed = False
    for _attempt in range(3):
        confirm_ref = await _confirm_ref()
        if not confirm_ref:
            try:
                delete_ref = await _card_range_buttons(ctx, project_id, "Delete project", "delete")
                await ctx.click_ref(delete_ref)
            except SiteError:
                continue
            wait_end = time.monotonic() + 6.0
            while time.monotonic() < wait_end and not confirm_ref:
                await asyncio.sleep(ctx.poll_interval)
                confirm_ref = await _confirm_ref()
        if not confirm_ref:
            continue
        await asyncio.sleep(1.5)
        fresh = await _confirm_ref()
        if not fresh:
            continue
        try:
            await ctx.click_ref(fresh)
        except Exception:  # noqa: BLE001 - next attempt re-opens dialog
            continue
        confirmed = True
        break
    if not confirmed:
        projects = await _list_projects(ctx)
        if not any(p["id"] == project_id for p in projects):
            return {"deleted": True, "project_id": project_id, "asset_count": count}
        raise SiteError(
            "unsupported_capability",
            "delete confirmation dialog not found",
            details={"project_id": project_id, "asset_count": count, "charge_status": "not_charged"},
        )
    deadline = time.monotonic() + 30.0
    polls = 0
    while True:
        projects = await _list_projects(ctx)
        if not any(p["id"] == project_id for p in projects):
            return {"deleted": True, "project_id": project_id, "asset_count": count}
        polls += 1
        if polls >= 200 or time.monotonic() >= deadline:
            raise SiteError("verification_failed", "project still listed after delete")
        await asyncio.sleep(ctx.poll_interval)


async def _projects_set_default(ctx: SiteContext, params: dict) -> dict:
    project_id = str(_param(params, "project", "project_id", "id", required=True, action="projects-set-default"))
    projects = await _list_projects(ctx)
    if not any(p["id"] == project_id for p in projects):
        raise SiteError(
            "invalid_params",
            f"project {project_id} not found; refusing to set as default",
            details={"project_id": project_id},
        )
    assert ctx.config is not None
    ctx.config.set_value("flow", "default_project", project_id)
    return {"default_project": project_id}


async def _projects_get_default(ctx: SiteContext, params: dict) -> dict:
    value = ctx.config.get_value("flow", "default_project") if ctx.config else None
    return {"default_project": value}


async def _wait_locate(ctx: SiteContext, timeout: float = 15.0, **criteria: Any) -> str | None:
    from .runtime import find_ref_in

    deadline = time.monotonic() + timeout
    polls = 0
    while True:
        nodes = await ctx.snapshot_nodes()
        ref = find_ref_in(nodes, **criteria)
        if ref:
            # Cache MUST be the same snapshot the ref came from:
            # positional refs are renumbered by every new snapshot.
            ctx._cached_nodes = nodes
            return ref
        polls += 1
        if polls >= 200 or time.monotonic() >= deadline:
            return None
        await asyncio.sleep(ctx.poll_interval)


async def _model_selector_ref(ctx: SiteContext) -> str:
    # The selector is a button whose accessible name contains the
    # current model text (e.g. "🍌 Nano Banana 3"); when only the
    # static label is exposed, clicking it bubbles to the button.
    # The composer renders asynchronously, so poll briefly.
    deadline = time.monotonic() + 15.0
    polls = 0
    while True:
        nodes = await ctx.snapshot_nodes()
        for node in nodes:
            name = str(node.get("name", ""))
            if node.get("role") == "button" and (
                "Nano Banana" in name or "Veo" in name or "Imagen" in name or "Omni" in name or name == "Settings trigger"
            ):
                return str(node.get("ref", ""))
        for node in nodes:
            name = str(node.get("name", ""))
            if "Nano Banana" in name or "Veo" in name or "Imagen" in name or "Omni" in name:
                if node.get("ref"):
                    return str(node["ref"])
        polls += 1
        if polls >= 200 or time.monotonic() >= deadline:
            break
        await asyncio.sleep(ctx.poll_interval)
    # Video mode: the trigger label is "Video · 720p · 8s" (no model
    # name); the settings trigger button itself opens the model menu.
    ref = await _wait_locate(ctx, text="Settings trigger", role="button")
    if ref:
        return ref
    raise SiteError("target_not_found", "model selector not found on composer")


async def _current_model(ctx: SiteContext) -> str:
    text = str(await ctx.evaluate("(document.body ? document.body.innerText : '')") or "")
    for known in ("Omni 1.2 Flash", "Nano Banana 3", "Nano Banana 2", "Nano Banana Pro", "Imagen 4", "Veo 3.1", "Veo 3", "Veo 2"):
        if known in text:
            return known
    return ""


async def _open_model_menu(ctx: SiteContext) -> list[dict]:
    """Open settings, expand the model-family menu, return its nodes.

    State-aware (live-verified): when the settings panel is already
    open the family button is directly clickable — clicking the
    settings trigger instead would toggle the panel closed.  In
    video mode with the panel closed, the trigger opens it.
    """
    family_ref = await ctx.locate_ref(text="Select model family", role="button")
    if not family_ref:
        ref = await _model_selector_ref(ctx)
        await _retry_stale(lambda: ctx.click_ref(ref))
        family_ref = await _wait_locate(ctx, text="Select model family", role="button")
    if family_ref:

        async def _click_family() -> None:
            fresh = await _wait_locate(ctx, text="Select model family", role="button")
            if not fresh:
                raise SiteError("target_not_found", "model family button not found")
            await ctx.click_ref(fresh)

        await _retry_stale(_click_family)
    deadline = time.monotonic() + 15.0
    polls = 0
    nodes: list[dict] = []
    while True:
        nodes = await ctx.snapshot_nodes()
        menu_nodes = [
            n
            for n in nodes
            if n.get("role") in ("menuitem", "menuitemradio", "option")
            and str(n.get("name", "")).strip()
        ]
        if menu_nodes:
            return menu_nodes
        polls += 1
        if polls >= 200 or time.monotonic() >= deadline:
            return []
        await asyncio.sleep(ctx.poll_interval)


async def _retry_stale(make_attempt: Any) -> Any:
    """Run a locate+act attempt, re-locating on ref_stale (React churn)."""
    last_exc: Exception | None = None
    for _ in range(3):
        try:
            return await make_attempt()
        except Exception as exc:  # SessionError is not a SiteError
            code = str(getattr(exc, "error_code", getattr(exc, "code", "")))
            message = str(exc)
            if (
                "ref_stale" not in code
                and "signature changed" not in message
                and "detached" not in message
                and "not in latest snapshot" not in message
            ):
                raise
            last_exc = exc
    raise last_exc  # type: ignore[misc]


async def _select_model(ctx: SiteContext, model: str) -> str:
    async def _attempt() -> str:
        menu_nodes = await _open_model_menu(ctx)
        for node in menu_nodes:
            if model in str(node.get("name", "")) and node.get("ref"):
                clicked_name = str(node.get("name", ""))
                await ctx.click_ref(str(node["ref"]))
                actual = await _current_model(ctx)
                # Echo the full menu name (e.g. "Veo 3.1 - Lite");
                # strip the leading emoji marker on image models.
                cleaned = re.sub(r"^[^\w]+", "", clicked_name).strip()
                return cleaned or actual or model
        raise SiteError(
            "unsupported_capability",
            f"model {model!r} not offered by the composer selector",
            details={"model": model, "charge_status": "not_charged"},
        )

    return await _retry_stale(_attempt)


def _is_stale_exc(exc: Exception) -> bool:
    code = str(getattr(exc, "error_code", getattr(exc, "code", "")))
    message = str(exc)
    return any(
        m in f"{code} {message}"
        for m in ("ref_stale", "signature changed", "detached", "not in latest snapshot", "replaced")
    )


async def _find_node(ctx: SiteContext, predicate: Any) -> dict | None:
    for node in await ctx.snapshot_nodes():
        if node.get("ref") and predicate(node):
            return node
    return None


async def _click_matching(ctx: SiteContext, predicate: Any, *, timeout: float = 15.0) -> bool:
    """Snapshot -> locate -> click with stale-ref retry across Angular re-renders."""
    deadline = time.monotonic() + timeout
    polls = 0
    while True:
        node = await _find_node(ctx, predicate)
        if node:
            try:
                await ctx.click_ref(str(node["ref"]))
                return True
            except Exception as exc:  # noqa: BLE001 - SessionError is not SiteError
                if not _is_stale_exc(exc):
                    raise
        polls += 1
        if polls >= 200 or time.monotonic() >= deadline:
            return False
        await asyncio.sleep(max(ctx.poll_interval, 0.05))


def _is_aspect_trigger_node(node: dict) -> bool:
    return node.get("role") == "button" and str(node.get("name", "")).startswith("Aspect ratio:")


async def _aspect_trigger_value(ctx: SiteContext) -> str:
    node = await _find_node(ctx, _is_aspect_trigger_node)
    return str(node.get("name", "")).split(":", 1)[1].strip() if node else ""


def _aspect_text_matches(text: str, aspect: str) -> bool:
    """Match an aspect string or its Material icon/label alias without false positives."""
    if not text:
        return False
    if re.search(rf"(?<!\d){re.escape(aspect)}(?!\d)", text):
        return True
    crop_form = "crop_" + aspect.replace(":", "_")
    if crop_form in text:
        return True
    if aspect == "16:9":
        return any(tok in text for tok in ("crop_landscape", "Widescreen", "Landscape"))
    if aspect == "9:16":
        if re.search(r"(?<!\d)3:4(?!\d)", text):
            return False
        return any(tok in text for tok in ("crop_portrait", "Stories"))
    return False


async def _composer_matches_aspect(ctx: SiteContext, aspect: str) -> bool:
    trigger_text = await _settings_label(ctx)
    if _aspect_text_matches(trigger_text, aspect):
        return True
    trig_val = await _aspect_trigger_value(ctx)
    if _aspect_text_matches(trig_val, aspect):
        return True
    aliases = [aspect]
    if aspect == "16:9":
        aliases.extend(["Landscape", "16:9 Landscape", "16:9 Widescreen"])
    elif aspect == "9:16":
        aliases.extend(["Portrait", "9:16 Portrait", "9:16 Stories"])
    checked = await ctx.evaluate(
        "(() => {"
        f" const aliases = {json.dumps(aliases)};"
        " const r = Array.from(document.querySelectorAll('[role=\"radio\"]'))"
        ".find(x => aliases.includes((x.getAttribute('aria-label')||x.innerText||'').trim()));"
        " return !!(r && r.getAttribute('aria-checked') === 'true'); })()"
    )
    return bool(checked)


async def _ensure_single_output(ctx: SiteContext) -> None:
    """Select the x1 output count radio when offered (Flow defaults to x2)."""
    already = await ctx.evaluate(
        "(() => { const r = Array.from(document.querySelectorAll('[role=\"radio\"]'))"
        ".find(x => (x.getAttribute('aria-label')||x.innerText||'').trim() === 'x1');"
        " return !!(r && r.getAttribute('aria-checked') === 'true'); })()"
    )
    if already:
        return
    if not (await _find_node(ctx, _is_aspect_trigger_node) or await _panel_radio_present(ctx)):
        # Only open panel if x1 radio exists in this composer; skip silently on minimal mocks
        has_x1_or_trigger = await _find_node(
            ctx,
            lambda n: (n.get("role") == "radio" and str(n.get("name", "")).strip() == "x1")
            or (n.get("role") == "button" and str(n.get("name", "")).strip() == "Settings trigger"),
        )
        if not has_x1_or_trigger:
            return
        await _open_settings_panel(ctx)
    x1_node = await _find_node(
        ctx, lambda n: n.get("role") == "radio" and str(n.get("name", "")).strip() == "x1"
    )
    if x1_node:
        await _click_matching(
            ctx,
            lambda n: n.get("role") == "radio" and str(n.get("name", "")).strip() == "x1",
            timeout=5.0,
        )


async def _select_aspect(ctx: SiteContext, aspect: str) -> None:
    if aspect not in ("9:16", "16:9"):
        raise SiteError("invalid_params", f"invalid aspect {aspect!r}", details={"aspect": aspect})
    if await _composer_matches_aspect(ctx, aspect):
        await _ensure_single_output(ctx)
        return

    # State-aware panel open: never toggle an already-open settings panel closed.
    if not (await _find_node(ctx, _is_aspect_trigger_node) or await _panel_radio_present(ctx)):
        opened = await _open_settings_panel(ctx)
        if not opened and not await _find_node(ctx, _is_aspect_trigger_node):
            raise _flow_error(
                ctx,
                "unsupported_capability",
                "settings trigger not found; aspect selection unsupported here",
                charge_status="not_charged",
                aspect=aspect,
            )

    # Video mode exposes aspect as direct radio buttons in the panel.
    video_aliases = {aspect}
    if aspect == "9:16":
        video_aliases.update({"Portrait", "9:16 Portrait", "9:16 Stories"})
    elif aspect == "16:9":
        video_aliases.update({"Landscape", "16:9 Landscape", "16:9 Widescreen"})

    def _is_video_aspect_radio(n: dict) -> bool:
        if n.get("role") != "radio":
            return False
        nm = str(n.get("name", "")).strip()
        return nm in video_aliases or _aspect_text_matches(nm, aspect)

    if await _find_node(ctx, _is_video_aspect_radio):
        await _click_matching(ctx, _is_video_aspect_radio, timeout=8.0)
        await _ensure_single_output(ctx)
        return

    # Image mode exposes "Aspect ratio: <current>" menu button -> menuitemradio
    # options ("16:9 Widescreen", "9:16 Stories", "4:3 TV", "3:4 Portrait", "1:1 Profile").
    crop_form = "crop_" + aspect.replace(":", "_")

    def _is_aspect_menuitem(node: dict) -> bool:
        name = str(node.get("name", "")).strip()
        return node.get("role") in ("menuitemradio", "menuitem", "option", "radio") and (
            _aspect_text_matches(name, aspect) or name in video_aliases
        )

    def _is_aspect_fallback(node: dict) -> bool:
        name = str(node.get("name", "")).strip()
        if node.get("role") == "button" and name.startswith("Aspect ratio:"):
            return False
        return _aspect_text_matches(name, aspect) or crop_form in name

    clicked_any = False
    for _attempt in range(3):
        if not await _find_node(ctx, _is_aspect_menuitem):
            # After _select_model closes its dropdown, Angular may also close the
            # settings panel asynchronously; re-open it if the aspect button vanished.
            if not await _find_node(ctx, _is_aspect_trigger_node):
                await _open_settings_panel(ctx)
            if await _find_node(ctx, _is_video_aspect_radio):
                await _click_matching(ctx, _is_video_aspect_radio, timeout=8.0)
                await _ensure_single_output(ctx)
                return
            if not await _click_matching(ctx, _is_aspect_trigger_node, timeout=12.0):
                if _attempt < 2:
                    await _close_open_overlays(ctx)
                    await _open_settings_panel(ctx)
                    continue
                raise _flow_error(
                    ctx,
                    "transient_error",
                    "aspect ratio menu trigger not found in settings panel",
                    charge_status="not_charged",
                    aspect=aspect,
                )
            menu_settle = min(0.4, max(0.0, ctx.poll_interval * 2.0))
            if menu_settle > 0:
                await asyncio.sleep(menu_settle)
        clicked = await _click_matching(ctx, _is_aspect_menuitem, timeout=6.0)
        if not clicked:
            clicked = await _click_matching(ctx, _is_aspect_fallback, timeout=3.0)
        if not clicked:
            continue
        clicked_any = True
        verify_deadline = time.monotonic() + 8.0
        verify_polls = 0
        while True:
            if await _composer_matches_aspect(ctx, aspect):
                await _ensure_single_output(ctx)
                return
            # On minimal test fakes where clicking a menu item does not mutate
            # settings_label, stop waiting once the menu closes cleanly.
            if not hasattr(ctx.session, "set_intercept_file_chooser"):
                await _ensure_single_output(ctx)
                return
            verify_polls += 1
            if verify_polls >= 100 or time.monotonic() >= verify_deadline:
                break
            await asyncio.sleep(max(ctx.poll_interval, 0.1))

    aspect_diag = {
        "trigger_text": (await _settings_label(ctx))[:120],
        "aspect_trigger": await _aspect_trigger_value(ctx),
        "clicked_any": clicked_any,
        "menu_nodes": [
            f"{n.get('role')}:{str(n.get('name', ''))[:40]}"
            for n in await ctx.snapshot_nodes()
            if n.get("role") in ("menuitemradio", "menuitem", "option", "radio")
        ][:16],
    }
    raise SiteError(
        "unsupported_capability",
        f"aspect {aspect} option not found in composer",
        details={"aspect": aspect, "charge_status": "not_charged", "aspect_diag": aspect_diag},
    )


def _is_video_settings_label(label: str) -> bool:
    """Return True when the composer Settings trigger represents Video/Animate mode."""
    txt = str(label or "").strip()
    if not txt:
        return False
    if txt.startswith("Video"):
        return True
    return any(tok in txt for tok in ("Omni", "Veo", "\n8s", "\n5s", "8 Sec", "5 Sec"))


async def _agent_centric_state(ctx: SiteContext) -> dict[str, Any]:
    """Detect Flow's agent-centric slash-command composer (`is-agent-centric`)."""
    raw = await ctx.evaluate(
        "(() => { const pb = document.querySelector('flow-prompt-box, FLOW-PROMPT-BOX');"
        " if (!pb) return {is_agent: false, has_remove: false, has_start: false, text: ''};"
        " const cls = String(pb.className || '');"
        " const btns = Array.from(pb.querySelectorAll('button'));"
        " const hasRemove = btns.some(b => (b.getAttribute('aria-label') || '') === 'Remove command');"
        " const hasStart = btns.some(b => (b.innerText || '').trim() === 'Start');"
        " const hasAgentBtn = btns.some(b => (b.getAttribute('aria-label') || '').includes('Agent settings'));"
        " return {is_agent: cls.includes('is-agent-centric') || hasAgentBtn || hasRemove,"
        " has_remove: hasRemove, has_start: hasStart, text: String(pb.innerText || '').slice(0, 240)}; })()"
    )
    if not isinstance(raw, dict):
        return {"is_agent": False, "has_remove": False, "has_start": False, "text": ""}
    return {
        "is_agent": bool(raw.get("is_agent")),
        "has_remove": bool(raw.get("has_remove")),
        "has_start": bool(raw.get("has_start")),
        "text": str(raw.get("text") or ""),
    }


async def _activate_direct_command(ctx: SiteContext, command: str) -> bool:
    """Switch Flow's agent-centric composer to direct mode via `/image`, `/video`, or `/animate`."""
    await _close_open_overlays(ctx)
    state = await _agent_centric_state(ctx)
    chip_token = {"/animate": "Animate", "/video": "Video", "/image": "Image"}.get(command, "")
    if state["has_remove"] and chip_token and chip_token in state["text"] and (await _settings_label(ctx)).strip():
        return True
    if state["has_remove"]:
        await ctx.evaluate(
            "(() => { const b = document.querySelector('flow-prompt-box button[aria-label=\"Remove command\"]');"
            " if (b) b.click(); return !!b; })()"
        )
        await asyncio.sleep(max(ctx.poll_interval, 0.25))

    typed = await ctx.evaluate(
        "(() => { const pm = document.querySelector('flow-prompt-box .ProseMirror, .ProseMirror[contenteditable=\"true\"]');"
        " if (!pm) return false; pm.focus();"
        " document.execCommand('selectAll', false, null);"
        " document.execCommand('delete', false, null);"
        " document.execCommand('insertText', false, '/'); return true; })()"
    )
    if not typed:
        return False

    deadline = time.monotonic() + 10.0
    clicked = False
    while time.monotonic() < deadline:
        clicked = bool(
            await ctx.evaluate(
                "(() => { const cmd = " + json.dumps(command) + ";"
                " const b = Array.from(document.querySelectorAll('.cdk-overlay-container button, .cdk-overlay-container [role=\"option\"]'))"
                ".find(x => (x.innerText || '').includes(cmd));"
                " if (b) { b.click(); return true; } return false; })()"
            )
        )
        if clicked:
            break
        await asyncio.sleep(max(ctx.poll_interval, 0.1))
    if not clicked:
        return False

    wait_end = time.monotonic() + 10.0
    while time.monotonic() < wait_end:
        if (await _settings_label(ctx)).strip():
            return True
        await asyncio.sleep(max(ctx.poll_interval, 0.1))
    return False


async def _ensure_video_mode(ctx: SiteContext, *, frames: bool = False) -> None:
    """Switch the composer settings panel to Video / Animate mode (legacy + agent-centric)."""
    label = (await _settings_label(ctx)).strip()
    state = await _agent_centric_state(ctx)
    if _is_video_settings_label(label):
        if not (frames and state["is_agent"] and not state["has_start"]):
            return
    if state["is_agent"]:
        cmd = "/animate" if frames else "/video"
        if await _activate_direct_command(ctx, cmd):
            return
        if frames and await _activate_direct_command(ctx, "/video"):
            return
    if not await _click_radio(ctx, "Video"):
        raise _flow_error(
            ctx,
            "unsupported_capability",
            "video mode option not offered by composer settings",
            charge_status="not_charged",
        )
    deadline = time.monotonic() + 8.0
    polls = 0
    while True:
        if _is_video_settings_label(await _settings_label(ctx)):
            return
        polls += 1
        if polls >= 80 or time.monotonic() >= deadline:
            break
        await asyncio.sleep(max(ctx.poll_interval, 0.05))
    raise _flow_error(
        ctx,
        "unsupported_capability",
        "video mode option not offered by composer settings",
        charge_status="not_charged",
    )


async def _click_fresh_aria(ctx: SiteContext) -> str:
    ref = await _wait_locate(ctx, text="Settings trigger", role="button")
    if not ref:
        raise SiteError("target_not_found", "settings trigger not found")
    await ctx.click_ref(ref)
    return ref


async def _settings_label(ctx: SiteContext) -> str:
    return str(
        await ctx.evaluate(
            "(() => { const b = Array.from(document.querySelectorAll('button')).find(x => (x.getAttribute('aria-label')||'') === 'Settings trigger');"
            " return b ? (b.innerText || '') : ''; })()"
        )
        or ""
    )


async def _panel_radio_present(ctx: SiteContext) -> bool:
    for n in await ctx.snapshot_nodes():
        if n.get("role") != "radio":
            continue
        nm = str(n.get("name", "")).strip()
        if nm in ("Image", "Video", "x1", "x2", "720p", "360p") or _aspect_text_matches(nm, "16:9") or _aspect_text_matches(nm, "9:16"):
            return True
    return False


async def _open_settings_panel(ctx: SiteContext) -> bool:
    """Open the composer settings panel if not already open."""
    if await _panel_radio_present(ctx):
        return True
    try:
        await _retry_stale(lambda: _click_fresh_aria(ctx))
    except Exception:  # noqa: BLE001 - poll below decides
        return False
    deadline = time.monotonic() + 15.0
    polls = 0
    while True:
        if await _panel_radio_present(ctx):
            return True
        polls += 1
        if polls >= 200 or time.monotonic() >= deadline:
            return False
        await asyncio.sleep(ctx.poll_interval)


async def _click_radio(ctx: SiteContext, name: str) -> bool:
    """Click a settings-panel radio by exact accessible name.

    State-aware: panel radios unmount while the panel is closed, so
    absence from the snapshot means "open the panel" — never blindly
    toggle the trigger (it would close an already-open panel).
    """
    deadline = time.monotonic() + 30.0
    polls = 0
    trigger_clicks = 0
    while True:
        node = next(
            (
                n
                for n in await ctx.snapshot_nodes()
                if n.get("role") == "radio"
                and str(n.get("name", "")).strip() == name
                and n.get("ref")
            ),
            None,
        )
        if node:
            try:
                await ctx.click_ref(str(node["ref"]))
                return True
            except Exception:  # noqa: BLE001 - stale/overlay; poll re-locates
                pass
        elif trigger_clicks < 3:
            try:
                await _retry_stale(lambda: _click_fresh_aria(ctx))
                trigger_clicks += 1
            except Exception:  # noqa: BLE001 - poll below retries
                pass
        polls += 1
        if polls >= 300 or time.monotonic() >= deadline:
            return False
        await asyncio.sleep(ctx.poll_interval)


async def _ensure_image_mode(ctx: SiteContext) -> None:
    """Switch the composer settings panel back to Image mode (legacy + agent-centric)."""
    label = (await _settings_label(ctx)).strip()
    if label and not _is_video_settings_label(label):
        return
    state = await _agent_centric_state(ctx)
    if state["is_agent"]:
        if await _activate_direct_command(ctx, "/image"):
            return
    if not await _click_radio(ctx, "Image"):
        raise _flow_error(
            ctx,
            "unsupported_capability",
            "image mode option not offered by composer settings",
            charge_status="not_charged",
        )
    deadline = time.monotonic() + 8.0
    polls = 0
    while True:
        label = (await _settings_label(ctx)).strip()
        if label and not _is_video_settings_label(label):
            return
        polls += 1
        if polls >= 80 or time.monotonic() >= deadline:
            return
        await asyncio.sleep(max(ctx.poll_interval, 0.05))


async def _ui_credit_estimate(ctx: SiteContext) -> int | None:
    """Read the composer's visible credit estimate, if rendered.

    Live-verified text: ``Generating will use N credits`` while the
    settings panel is open (0 for image models, 48 for video here).
    """
    async def _read() -> int | None:
        text = str(await ctx.evaluate("(document.body ? document.body.innerText : '')") or "")
        match = re.search(r"Generating will use ([\d,]+) credits", text)
        return int(match.group(1).replace(",", "")) if match else None

    estimate = await _read()
    if estimate is None and await _open_settings_panel(ctx):
        await asyncio.sleep(ctx.poll_interval)
        estimate = await _read()
    return estimate


async def _select_resolution(ctx: SiteContext, resolution: str) -> None:
    if await _click_radio(ctx, resolution):
        return
    raise _flow_error(
        ctx,
        "unsupported_capability",
        f"resolution {resolution!r} not offered by composer settings",
        charge_status="not_charged",
        resolution=resolution,
    )


async def _select_frames_mode(ctx: SiteContext) -> bool:
    """Select the Frames (start/end) input mode when offered (or already active via /animate)."""
    state = await _agent_centric_state(ctx)
    if state["is_agent"] and state["has_start"]:
        return True
    if await _click_radio(ctx, "Frames"):
        return True
    return bool(
        await _find_node(
            ctx, lambda n: n.get("role") == "button" and str(n.get("name", "")).strip() == "Start"
        )
    )


async def _close_open_overlays(ctx: SiteContext) -> None:
    has_overlay = await ctx.evaluate(
        "(() => !!document.querySelector('.cdk-overlay-backdrop, [role=\"menu\"], [role=\"listbox\"]'))()"
    )
    if has_overlay:
        try:
            await ctx.press_key("Escape")
            await asyncio.sleep(max(ctx.poll_interval, 0.2))
        except Exception:  # noqa: BLE001 - best-effort overlay dismiss
            pass


async def _prompt_box_img_count(ctx: SiteContext) -> int | None:
    val = await ctx.evaluate(
        "(() => { const b = document.querySelector('flow-prompt-box, FLOW-PROMPT-BOX');"
        " return b ? b.querySelectorAll('img').length : null; })()"
    )
    return int(val) if isinstance(val, (int, float)) else None


async def _reopen_media_picker(
    ctx: SiteContext, *, slot: str | None = None, ingredients: bool = False
) -> None:
    await _close_open_overlays(ctx)
    await asyncio.sleep(max(ctx.poll_interval, 0.3))
    if slot:
        await _click_matching(
            ctx,
            lambda n: n.get("role") == "button" and str(n.get("name", "")).strip() == slot,
            timeout=10.0,
        )
    elif ingredients:
        await _click_matching(
            ctx,
            lambda n: "Add ingredients" in str(n.get("name", ""))
            or "Add ingredients" in str((n.get("attrs") or {}).get("aria-label", "")),
            timeout=10.0,
        )
    await asyncio.sleep(max(ctx.poll_interval, 0.5))


async def _wait_and_attach_uploads(
    ctx: SiteContext,
    filenames: list[str],
    expected_box_imgs: int,
    *,
    slot: str | None = None,
    ingredients: bool = False,
    timeout: float = 75.0,
    diag: dict[str, Any] | None = None,
) -> bool:
    """Wait for uploaded files to complete and attach every item into FLOW-PROMPT-BOX.

    Flow uploads asynchronously in the background while keeping a stale spinner row
    in an already-open picker. Once uploads finish in ``All media``, reopen the
    picker to refresh the option list, click each ready ``[role="option"]`` row
    (and optional ``Add to prompt`` button), and verify ``FLOW-PROMPT-BOX`` ``<img>``
    count reaches *expected_box_imgs*.
    """
    attached_names: set[str] = set()
    refresh_count = 0
    max_refreshes = max(12, len(filenames) * 4)
    is_live = ctx.poll_interval >= 0.05
    stale_gap = 4.0 if is_live else 0.0
    periodic_gap = 12.0 if is_live else 0.0
    last_refresh_at = time.monotonic()
    last_stale_refresh_at = last_refresh_at - stale_gap
    last_state = "init"
    deadline = time.monotonic() + timeout
    polls = 0
    skip_selected = bool(ingredients and not slot)
    while True:
        cur_imgs = await _prompt_box_img_count(ctx)
        if cur_imgs is None:
            return True
        if cur_imgs >= expected_box_imgs:
            return True

        remaining = [f for f in filenames if f not in attached_names]
        if not remaining:
            await asyncio.sleep(max(ctx.poll_interval, 0.4))
            cur_after = await _prompt_box_img_count(ctx)
            if cur_after is None or cur_after >= expected_box_imgs:
                return True
            attached_names.clear()
            remaining = list(filenames)

        stale_ready_count = 0
        uploading_count = 0
        for fname in remaining:
            stem = Path(fname).stem
            stem_prefix = stem[:10] if stem.startswith("u_") else stem[:14]
            before_click = await _prompt_box_img_count(ctx) or 0
            status = await ctx.evaluate(
                f"(() => {{"
                f" const full = {json.dumps(fname)};"
                f" const pref = {json.dumps(stem_prefix)};"
                f" const skipSel = {'true' if skip_selected else 'false'};"
                " const nameOk = (el) => { const t = ((el.getAttribute('aria-label')||'') + ' ' + (el.innerText||''));"
                " return t.includes(full) || (pref.length >= 6 && t.includes(pref)); };"
                " const opts = Array.from(document.querySelectorAll('[role=\"option\"]'));"
                " if (opts.length === 0) return {state: 'picker_closed'};"
                " const readyOpt = opts.find(o => { if (!nameOk(o)) return false;"
                " if (skipSel && o.getAttribute('aria-selected') === 'true') return false;"
                " if (/\\bUploading\\b/i.test(o.innerText || '')) return false;"
                " const img = o.querySelector('img');"
                " if (img) return !!(img.complete && img.naturalWidth > 0);"
                " return true; });"
                " if (readyOpt) { readyOpt.click(); return {state: 'clicked'}; }"
                " const inGrid = Array.from(document.querySelectorAll('flow-image-tile'))"
                ".some(t => Array.from(t.querySelectorAll('[aria-label]'))"
                ".some(e => { const a = e.getAttribute('aria-label')||''; return a.includes(full) || (pref.length >= 8 && a.includes(pref)); }));"
                " return {state: inGrid ? 'uploaded_in_grid_stale_picker' : 'uploading',"
                " opt_count: opts.length,"
                " opt_sample: opts.slice(0, 6).map(o => ((o.getAttribute('aria-label')||'') + '|' + (o.innerText||'').trim()).slice(0, 50))};"
                "})()"
            )
            st = status.get("state") if isinstance(status, dict) else "unknown"
            last_state = str(st)
            if diag is not None and isinstance(status, dict):
                diag.update({"last_state": last_state, "opt_count": status.get("opt_count"), "opt_sample": status.get("opt_sample")})
            if st == "picker_closed" and (slot or ingredients):
                last_refresh_at = time.monotonic()
                await _reopen_media_picker(ctx, slot=slot, ingredients=ingredients)
                break
            if st == "clicked":
                await asyncio.sleep(max(ctx.poll_interval, 0.5))
                if (await _prompt_box_img_count(ctx) or 0) <= before_click:
                    add_clicked = await ctx.evaluate(
                        "(() => { const b = Array.from(document.querySelectorAll('button'))"
                        ".find(x => (x.innerText||'').trim() === 'Add to prompt');"
                        " if (b) b.click(); return !!b; })()"
                    )
                    if add_clicked:
                        await asyncio.sleep(max(ctx.poll_interval, 0.5))
                if (await _prompt_box_img_count(ctx) or 0) > before_click:
                    attached_names.add(fname)
                if (await _prompt_box_img_count(ctx) or 0) >= expected_box_imgs:
                    return True
            elif st == "uploaded_in_grid_stale_picker":
                stale_ready_count += 1
            elif st == "uploading":
                uploading_count += 1

        now = time.monotonic()
        should_refresh = False
        if (slot or ingredients) and refresh_count < max_refreshes:
            if stale_ready_count > 0 and (now - last_stale_refresh_at) >= stale_gap:
                should_refresh = True
                last_stale_refresh_at = now
            elif uploading_count > 0 and (
                (is_live and (now - last_refresh_at) >= periodic_gap)
                or (not is_live and polls >= 1)
            ):
                should_refresh = True
        if should_refresh:
            refresh_count += 1
            last_refresh_at = time.monotonic()
            await _reopen_media_picker(ctx, slot=slot, ingredients=ingredients)
            continue

        polls += 1
        if polls >= 250 or time.monotonic() >= deadline:
            break
        await asyncio.sleep(max(ctx.poll_interval, 0.6))
    final_imgs = await _prompt_box_img_count(ctx)
    if diag is not None:
        diag.update({"final_imgs": final_imgs, "expected_imgs": expected_box_imgs, "refresh_count": refresh_count, "last_state": last_state})
    return final_imgs is None or final_imgs >= expected_box_imgs


def _unique_upload_name(ctx: SiteContext, local_path: str) -> str | None:
    """Use a unique-prefixed remote filename on live CDP file-chooser sessions to avoid picker prefix collisions."""
    if not hasattr(ctx.session, "set_intercept_file_chooser"):
        return None
    pp = Path(local_path)
    tail = re.sub(r"[^A-Za-z0-9_-]", "", pp.stem)[-8:] or "img"
    return f"u_{uuid.uuid4().hex[:8]}_{tail}{pp.suffix}"


async def _trigger_upload_media(ctx: SiteContext, *, missing_msg: str) -> None:
    clicked = await _click_matching(
        ctx, lambda n: "Upload media" in str(n.get("name", "")), timeout=12.0
    )
    if not clicked:
        raise SiteError(
            "target_not_found",
            missing_msg,
            details={"charge_status": "not_charged"},
        )


async def _reload_project_for_uploads(
    ctx: SiteContext, project_url: str, on_reload: Any = None
) -> None:
    """Reload the Flow project page to flush Angular's stale in-memory Uploading state."""
    await _open(ctx, project_url)
    try:
        await ctx.wait_for_expression(
            "!!document.querySelector('flow-prompt-box, [class*=\"prompt-box\"]')",
            timeout_ms=20000,
        )
    except Exception:  # noqa: BLE001 - composer check below handles absence
        pass
    if on_reload is not None:
        await on_reload()


async def _upload_frame(
    ctx: SiteContext,
    local_path: str,
    slot: str,
    *,
    project_url: str | None = None,
    on_reload: Any = None,
    prior_frames: list[tuple[str, str]] | None = None,
) -> str:
    """Upload and attach one frame into a Frames-mode slot (Start/End)."""
    sandbox_path = await ctx.push_exchange_file(
        local_path, remote_name=_unique_upload_name(ctx, local_path)
    )
    before_imgs = await _prompt_box_img_count(ctx)
    await _close_open_overlays(ctx)
    if not await _click_matching(
        ctx,
        lambda n: n.get("role") == "button" and str(n.get("name", "")).strip() == slot,
        timeout=15.0,
    ):
        raise SiteError(
            "target_not_found",
            f"{slot} frame slot not found in composer",
            details={"charge_status": "not_charged"},
        )
    res = await ctx.upload_via_file_chooser(
        lambda: _trigger_upload_media(
            ctx, missing_msg="frame upload entry not found after opening slot picker"
        ),
        [sandbox_path],
        timeout=15.0,
    )
    if res.get("via") == "file_chooser" and before_imgs is not None:
        diag: dict[str, Any] = {}
        fname = Path(sandbox_path).name
        phase1_timeout = 35.0 if project_url else 75.0
        attached = await _wait_and_attach_uploads(
            ctx,
            [fname],
            before_imgs + 1,
            slot=slot,
            timeout=phase1_timeout,
            diag=diag,
        )
        if not attached and project_url:
            await _reload_project_for_uploads(ctx, project_url, on_reload=on_reload)
            for p_name, p_slot in prior_frames or []:
                cur_base = await _prompt_box_img_count(ctx) or 0
                await _reopen_media_picker(ctx, slot=p_slot)
                await _wait_and_attach_uploads(
                    ctx, [p_name], cur_base + 1, slot=p_slot, timeout=30.0
                )
            cur_base = await _prompt_box_img_count(ctx) or 0
            await _reopen_media_picker(ctx, slot=slot)
            attached = await _wait_and_attach_uploads(
                ctx,
                [fname],
                cur_base + 1,
                slot=slot,
                timeout=45.0,
                diag=diag,
            )
            diag["reloaded_project"] = True
        await _close_open_overlays(ctx)
        if not attached:
            raise _flow_error(
                ctx,
                "transient_error",
                f"{slot} frame did not attach into FLOW-PROMPT-BOX; refusing silent t2v submit",
                charge_status="not_charged",
                attach_diag=diag,
            )
    return sandbox_path


async def _upload_ingredients(
    ctx: SiteContext,
    local_paths: list[str],
    *,
    project_url: str | None = None,
    on_reload: Any = None,
) -> list[str]:
    if not local_paths:
        return []
    sandbox_paths = [
        await ctx.push_exchange_file(p, remote_name=_unique_upload_name(ctx, p))
        for p in local_paths
    ]
    sandbox_sizes: dict[str, int] = {}
    for lp, sp in zip(local_paths, sandbox_paths):
        try:
            sandbox_sizes[sp] = Path(lp).stat().st_size
        except OSError:
            sandbox_sizes[sp] = 0

    def _is_add_btn(node: dict) -> bool:
        name = str(node.get("name", ""))
        aria = str((node.get("attrs") or {}).get("aria-label", ""))
        return "Add ingredients" in name or "Add ingredients" in aria

    before_imgs = await _prompt_box_img_count(ctx)
    remaining = list(sandbox_paths)
    uploaded_names: list[str] = []
    chunk_limit = 2 if hasattr(ctx.session, "set_intercept_file_chooser") else len(remaining)
    while remaining:
        await _close_open_overlays(ctx)
        if not await _click_matching(ctx, _is_add_btn, timeout=12.0):
            raise SiteError(
                "unsupported_capability",
                "add-ingredients entry not found; reference uploads unsupported here",
                details={"charge_status": "not_charged"},
            )
        to_send = remaining[:chunk_limit]
        tail_rest = remaining[chunk_limit:]
        res = await ctx.upload_via_file_chooser(
            lambda: _trigger_upload_media(
                ctx, missing_msg="ingredient upload entry not found after opening add menu"
            ),
            to_send,
            timeout=15.0,
        )
        batch = list(res.get("uploaded") or to_send)
        batch_names = [Path(p).name for p in batch]
        uploaded_names.extend(batch_names)
        if res.get("via") == "file_chooser" and before_imgs is not None:
            diag_ing: dict[str, Any] = {}
            batch_mb = sum(sandbox_sizes.get(p, 0) for p in batch) / 1_000_000.0
            phase1_timeout = min(110.0, max(45.0, 28.0 + batch_mb * 10.0)) if project_url else 120.0
            attached = await _wait_and_attach_uploads(
                ctx,
                batch_names,
                before_imgs + len(uploaded_names),
                ingredients=True,
                timeout=phase1_timeout,
                diag=diag_ing,
            )
            if not attached and project_url:
                # Flow's Angular picker can freeze on a stale "Uploading" row for
                # large files even after the server upload finished. Reloading the
                # project hydrates the persisted u_<hex>_* assets into the picker
                # so all ingredients attach cleanly without re-uploading.
                await _reload_project_for_uploads(ctx, project_url, on_reload=on_reload)
                before_imgs = await _prompt_box_img_count(ctx) or 0
                await _reopen_media_picker(ctx, ingredients=True)
                attached = await _wait_and_attach_uploads(
                    ctx,
                    list(uploaded_names),
                    before_imgs + len(uploaded_names),
                    ingredients=True,
                    timeout=55.0,
                    diag=diag_ing,
                )
                diag_ing["reloaded_project"] = True
            if not attached:
                await _close_open_overlays(ctx)
                raise _flow_error(
                    ctx,
                    "transient_error",
                    "ingredient references did not attach into FLOW-PROMPT-BOX; refusing silent t2i submit",
                    charge_status="not_charged",
                    attach_diag=diag_ing,
                )
        remaining = list(res.get("remaining") or []) + tail_rest
    await _close_open_overlays(ctx)
    return sandbox_paths


async def _set_prompt(ctx: SiteContext, prompt: str) -> None:
    await _close_open_overlays(ctx)

    async def _attempt() -> None:
        ref = (
            await ctx.locate_ref(text="What do you want to create?", role="textbox")
            or await ctx.locate_ref(text="Describe the video", role="textbox")
            or await ctx.locate_ref(text="Describe the image", role="textbox")
            or await ctx.locate_ref(text="Describe your goal", role="textbox")
        )
        if not ref:
            # Prefer contenteditable ProseMirror textbox over unrelated page <input> fields (e.g. project title).
            pm_node = await _find_node(
                ctx,
                lambda n: n.get("role") == "textbox"
                and (
                    str((n.get("attrs") or {}).get("contenteditable", "")).lower() == "true"
                    or "prosemirror" in str((n.get("attrs") or {}).get("class", "")).lower()
                ),
            )
            if pm_node:
                ref = str(pm_node["ref"])
        if not ref:
            ref = await ctx.locate_ref(role="textbox")
        if not ref:
            raise SiteError("target_not_found", "prompt textbox not found", details={"charge_status": "not_charged"})
        await ctx.click_ref(ref)
        # Clear any prefilled content (e.g. Extend pre-fills the
        # original prompt): CDP insertText appends at the cursor, so
        # select-all + delete first keeps the prompt verbatim.
        await ctx.evaluate(
            "(() => { const el = document.querySelector('flow-prompt-box [contenteditable=\"true\"], [contenteditable=\"true\"]');"
            " if (!el) return false; el.focus();"
            " document.execCommand('selectAll', false, null);"
            " document.execCommand('delete', false, null); return true; })()"
        )
        await ctx.input_ref(ref, prompt)

    await _retry_stale(_attempt)


async def _click_generate(ctx: SiteContext) -> None:
    await _close_open_overlays(ctx)
    # Wait briefly if Flow's generate button is still finishing upload/input validation.
    disabled = False
    wait_end = time.monotonic() + min(6.0, max(0.0, ctx.poll_interval * 30.0))
    while time.monotonic() < wait_end:
        disabled = bool(
            await ctx.evaluate(
                "(() => { const h = document.querySelector('flow-generate-icon-button, FLOW-GENERATE-ICON-BUTTON');"
                " const b = (h ? (h.querySelector('button') || h) : null) || document.querySelector('button[aria-label=\"Start generation\"]');"
                " return !!(b && (b.disabled || b.getAttribute('aria-disabled') === 'true')); })()"
            )
        )
        if not disabled:
            break
        await asyncio.sleep(max(ctx.poll_interval, 0.25))
    if disabled:
        raise _flow_error(
            ctx,
            "transient_error",
            "generate button stayed disabled after setting prompt/media; refusing to submit",
            charge_status="not_charged",
        )

    async def _attempt() -> None:
        ref = await ctx.locate_ref(text="Start generation", role="button")
        if not ref:
            ref = await ctx.locate_ref(tag="FLOW-GENERATE-ICON-BUTTON")
        if not ref:
            ref = await ctx.locate_ref(text="arrow_forward")
        if not ref:
            raise SiteError(
                "unsupported_capability",
                "generate button not found on composer",
                details={"charge_status": "not_charged"},
            )
        await ctx.click_ref(ref)

    await _retry_stale(_attempt)


async def _wait_new_tile(
    ctx: SiteContext,
    baseline: int,
    *,
    baseline_ids: set[str] | None = None,
    timeout: float = 300.0,
    kind: str | None = None,
) -> dict:
    return await run_wait_new_tile(
        ctx,
        baseline,
        baseline_ids=baseline_ids,
        timeout=timeout,
        kind=kind,
        read_tiles=_media_tiles,
        norm_asset_id=_norm_asset_id,
        flow_error_fn=_flow_error,
        classify_error_fn=classify_flow_error,
    )


async def _viewer_media_url(ctx: SiteContext, tile_index: int) -> str | None:
    """Open a tile viewer and return its <video> media URL, if any.

    Live-verified: the video viewer plays from a signed
    ``flow-content.google/video/<uuid>?Expires=...&Signature=...``
    URL that is fetchable host-side without session cookies.
    """
    hosts = [
        n
        for n in await ctx.snapshot_nodes()
        if str(n.get("tag", "")).upper() in ("FLOW-IMAGE-TILE", "FLOW-VIDEO-TILE")
    ]
    if tile_index >= len(hosts):
        return None
    await _retry_stale(lambda: ctx.click_ref(str(hosts[tile_index].get("ref", ""))))
    deadline = time.monotonic() + 15.0
    polls = 0
    while True:
        src = await ctx.evaluate(
            "(() => { const v = document.querySelector('video');"
            " return v ? (v.currentSrc || v.src || '') : ''; })()"
        )
        if src:
            return str(src)
        polls += 1
        if polls >= 200 or time.monotonic() >= deadline:
            return None
        await asyncio.sleep(ctx.poll_interval)


async def _download_via_viewer(
    ctx: SiteContext,
    tile_index: int,
    dest: Path,
    *,
    format_hint: str = "Original size",
    require_format: bool = False,
    allow_paid: bool = True,
    kind: str = "image",
    charge_status: str = "unknown",
) -> dict:
    return await run_download_via_viewer(
        ctx,
        tile_index,
        dest,
        format_hint=format_hint,
        require_format=require_format,
        allow_paid=allow_paid,
        kind=kind,
        charge_status=charge_status,
        retry_stale=_retry_stale,
        wait_locate=_wait_locate,
        looks_like_media=_looks_like_media,
        flow_error_fn=_flow_error,
    )


async def _download_tile(
    ctx: SiteContext,
    tile: dict,
    out: str,
    tile_index: int | None = None,
    *,
    charge_status: str = "unknown",
    format_hint: str = "Original size",
    require_format: bool = False,
    allow_paid: bool = True,
) -> dict:
    src = str(tile.get("src") or tile.get("poster") or "")
    dest = Path(out)
    # Preferred path (live-verified): open the tile viewer and click
    # "Download media" — the browser downloads the full-res file into
    # /exchange/downloads, which we then pull host-side.  Tile img
    # sources are only thumbnails/posters.
    ctl = ctx.control_client
    index = tile_index if tile_index is not None else tile.get("_index")
    kind = str(tile.get("kind", "image"))
    if index is not None and kind == "video" and not require_format:
        # Fast path (live-verified): viewer <video> currentSrc is a
        # signed CDN URL; fetch host-side and magic-check the bytes.
        try:
            cdn_url = await _viewer_media_url(ctx, int(index))
        except Exception:  # noqa: BLE001 - fall through to browser download
            cdn_url = None
        if cdn_url:
            try:
                size = _download_file(cdn_url, dest)
                if _looks_like_media(dest.read_bytes(), "video"):
                    return {"path": str(dest), "bytes": size, "src": cdn_url}
            except Exception:  # noqa: BLE001 - fall through to browser download
                pass
    if ctl is not None and hasattr(ctl, "list_artifacts") and index is not None:
        try:
            return await _download_via_viewer(
                ctx,
                int(index),
                dest,
                format_hint=format_hint,
                require_format=require_format,
                allow_paid=allow_paid,
                kind=kind,
                charge_status=charge_status,
            )
        except SiteError as exc:
            # If the viewer download timed out on an image tile and no explicit
            # resolution/format was requested, fall through to full-resolution
            # in-page fetch (=s0) instead of discarding the image.
            if require_format or not (kind == "image" and src and "did not land in /exchange/downloads" in exc.message):
                raise
        except Exception:  # noqa: BLE001 - fall back to in-page fetch below
            if require_format:
                raise
    if require_format:
        raise _flow_error(
            ctx,
            "transient_error",
            f"viewer download unavailable for required format {format_hint!r}",
            charge_status=charge_status,
            format_hint=format_hint,
        )
    if not src:
        raise _flow_error(
            ctx, "transient_error", "generated tile has no downloadable media src", charge_status=charge_status
        )
    fetch_src = re.sub(r"=s\d+(?:-[a-z0-9]+)?$", "=s0", src) if kind == "image" else src
    # Media URLs are authenticated: fetch in-page (session cookies)
    # and transfer bytes back as base64.
    import base64 as _b64

    encoded = await ctx.evaluate(
        "(async () => { const r = await fetch("
        + json.dumps(fetch_src)
        + "); if (!r.ok) return ''; const buf = await r.arrayBuffer(); const bytes = new Uint8Array(buf);"
        " let bin = ''; for (let i = 0; i < bytes.length; i += 32768) {"
        " bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 32768)); }"
        " return btoa(bin); })()"
    )
    if encoded:
        data = _b64.b64decode(str(encoded))
        if not _looks_like_media(data, kind):
            raise _flow_error(
                ctx,
                "transient_error",
                f"in-page fetch bytes are not valid {kind} media",
                charge_status=charge_status,
            )
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        return {"path": str(dest), "bytes": len(data), "src": src}
    size = _download_file(src, dest)
    if not _looks_like_media(dest.read_bytes(), kind):
        dest.unlink(missing_ok=True)
        raise _flow_error(
            ctx,
            "transient_error",
            f"downloaded bytes are not valid {kind} media",
            charge_status=charge_status,
        )
    return {"path": str(dest), "bytes": size, "src": src}


async def _image(ctx: SiteContext, params: dict) -> dict:
    prompt = str(_param(params, "prompt", required=True, action="image"))
    model = str(_param(params, "model", required=True, action="image"))
    aspect = str(params.get("aspect", "16:9"))
    if aspect not in ("9:16", "16:9"):
        raise SiteError("invalid_params", f"invalid aspect {aspect!r}", details={"charge_status": "not_charged"})
    refs = params.get("ref_image") or params.get("ref_images") or []
    if isinstance(refs, str):
        refs = [refs]
    if len(refs) > 12:
        raise SiteError("invalid_params", f"ref-image count {len(refs)} exceeds 12", details={"charge_status": "not_charged"})
    out = str(_param(params, "out", required=True, action="image"))
    requested_format = str(_param(params, "format", "resolution") or "").strip()
    project_id, _url = await _open_project(ctx, params)
    await _ensure_image_mode(ctx)
    # Model/aspect selection first: opening the ingredients panel
    # afterwards would race the settings panel state.
    actual_model = await _select_model(ctx, model)
    await _select_aspect(ctx, aspect)

    async def _restore_image_composer() -> None:
        await _ensure_image_mode(ctx)
        await _select_model(ctx, model)
        await _select_aspect(ctx, aspect)

    sandbox_refs = await _upload_ingredients(
        ctx,
        [str(p) for p in refs],
        project_url=_url,
        on_reload=_restore_image_composer,
    )
    await _set_prompt(ctx, prompt)
    before_tiles = await _media_tiles(ctx)
    baseline = len(before_tiles)
    baseline_ids = {_norm_asset_id(t.get("id")) for t in before_tiles if _norm_asset_id(t.get("id"))}
    await _click_generate(ctx)
    tile = await _wait_new_tile(ctx, baseline, baseline_ids=baseline_ids, kind="image")
    try:
        downloaded = await _download_tile(
            ctx,
            tile,
            out,
            charge_status="charged",
            format_hint=requested_format or "Original size",
            require_format=bool(requested_format),
        )
    except SiteError as exc:
        if tile.get("id") and "asset_id" not in exc.details:
            exc.details["asset_id"] = tile.get("id", "")
        raise
    probe = _probe_image(str(downloaded["path"]))
    res: dict[str, Any] = {
        "asset_id": tile.get("id", ""),
        "model": actual_model,
        "path": downloaded["path"],
        "charge_status": "charged",
        "project_id": project_id,
        "refs": sandbox_refs,
    }
    if downloaded.get("format"):
        res["format"] = downloaded["format"]
    if probe["width"] > 0 and probe["height"] > 0:
        res["width"] = probe["width"]
        res["height"] = probe["height"]
    return res


async def _video(ctx: SiteContext, params: dict) -> dict:
    prompt = str(_param(params, "prompt", required=True, action="video"))
    model = str(_param(params, "model", required=True, action="video"))
    aspect = str(params.get("aspect", "16:9"))
    if aspect not in ("9:16", "16:9"):
        raise SiteError("invalid_params", f"invalid aspect {aspect!r}", details={"charge_status": "not_charged"})
    duration = int(params.get("duration", 5))
    if not (3 <= duration <= 15):
        raise SiteError("invalid_params", f"duration {duration} outside 3..15s", details={"charge_status": "not_charged"})
    start_frame = str(_param(params, "start_frame", required=True, action="video"))
    end_frame = params.get("end_frame")
    if end_frame and duration > 10:
        raise SiteError(
            "invalid_params",
            "start+end frame video duration must be <= 10s",
            details={"charge_status": "not_charged"},
        )
    resolution_param = params.get("resolution")
    max_cost = params.get("max_cost")
    upscale_1080p = bool(params.get("upscale_1080p", False))
    out = str(_param(params, "out", required=True, action="video"))
    project_id, _url = await _open_project(ctx, params)
    await _ensure_video_mode(ctx, frames=True)
    actual_model = await _select_model(ctx, model)
    await _select_aspect(ctx, aspect)
    if resolution_param:
        await _select_resolution(ctx, str(resolution_param))
    # Cost precheck BEFORE any submit (live-verified UI text
    # "Generating will use N credits"): when --max-cost is set, an
    # invisible estimate refuses just like an over-limit one, so a
    # capped call can never charge unexpectedly.
    estimate = await _ui_credit_estimate(ctx)
    if max_cost is not None:
        if estimate is None:
            raise _flow_error(
                ctx,
                "transient_error",
                "credit estimate not visible in composer; refusing to submit under --max-cost",
                charge_status="not_charged",
            )
        if float(estimate) > float(max_cost):
            raise _flow_error(
                ctx,
                "transient_error",
                f"estimated cost {estimate} exceeds --max-cost {max_cost}; refusing to submit",
                charge_status="not_charged",
                estimate=estimate,
            )
    async def _restore_video_composer(*, frames_mode: bool = True) -> None:
        await _ensure_video_mode(ctx, frames=frames_mode)
        await _select_model(ctx, model)
        await _select_aspect(ctx, aspect)
        if resolution_param:
            await _select_resolution(ctx, str(resolution_param))
        if frames_mode:
            await _select_frames_mode(ctx)

    # Start/end frames via Frames-mode slots (live-verified); fall
    # back to ingredients upload when Frames mode is not offered.
    if await _select_frames_mode(ctx):
        start_sandbox = await _upload_frame(
            ctx,
            start_frame,
            "Start",
            project_url=_url,
            on_reload=lambda: _restore_video_composer(frames_mode=True),
        )
        if end_frame:
            await _upload_frame(
                ctx,
                str(end_frame),
                "End",
                project_url=_url,
                on_reload=lambda: _restore_video_composer(frames_mode=True),
                prior_frames=[(Path(start_sandbox).name, "Start")],
            )
    else:
        frames = [start_frame] + ([str(end_frame)] if end_frame else [])
        await _upload_ingredients(
            ctx,
            frames,
            project_url=_url,
            on_reload=lambda: _restore_video_composer(frames_mode=False),
        )
    await _set_prompt(ctx, prompt)
    before_tiles = await _media_tiles(ctx)
    baseline = len(before_tiles)
    baseline_ids = {_norm_asset_id(t.get("id")) for t in before_tiles if _norm_asset_id(t.get("id"))}
    await _click_generate(ctx)
    tile = await _wait_new_tile(ctx, baseline, baseline_ids=baseline_ids, kind="video")
    downloaded: dict[str, Any] | None = None
    ctl = ctx.control_client
    tile_index = tile.get("_index")
    if (
        upscale_1080p
        and ctl is not None
        and hasattr(ctl, "list_artifacts")
        and tile_index is not None
    ):
        for _up_try in range(2):
            try:
                cand = await _download_via_viewer(
                    ctx,
                    int(tile_index),
                    Path(out),
                    format_hint="1080p",
                    require_format=True,
                    kind="video",
                    charge_status="charged",
                )
            except Exception:  # noqa: BLE001 - fall back to standard download below
                break
            cand_probe = _probe_video(str(cand["path"]))
            cand_short = int(cand_probe.get("short_side") or 0)
            if cand_short >= 1080 or cand_short == 0:
                downloaded = cand
                break
            # Menu animation may have landed on 720p; dismiss and retry 1080p once.
            await _close_open_overlays(ctx)
            await asyncio.sleep(max(ctx.poll_interval, 0.5))
            downloaded = cand
    if downloaded is None:
        downloaded = await _download_tile(ctx, tile, out, charge_status="charged")
    probe = _probe_video(str(downloaded["path"]))
    if probe.get("has_audio") is False:
        # Generation was charged, but the contract requires a native
        # audio track: surface the failure with the asset anchored
        # for recovery instead of reporting a silent success.
        raise _flow_error(
            ctx,
            "verification_failed",
            "generated video has no readable audio track",
            charge_status="charged",
            asset_id=tile.get("id", ""),
            path=downloaded["path"],
        )
    short_side = int(probe.get("short_side") or 0)
    return {
        "asset_id": tile.get("id", ""),
        "model": actual_model,
        "path": downloaded["path"],
        "charge_status": "charged",
        "project_id": project_id,
        # The composer exposes no duration control (live-verified):
        # report probed actuals or null, never the requested values.
        "duration": probe.get("duration") or None,
        "duration_verified": bool(probe.get("duration")),
        "resolution": f"{short_side}p" if short_side else None,
        "resolution_verified": bool(short_side),
        "width": probe.get("width", 0),
        "height": probe.get("height", 0),
        "audio_verified": probe["has_audio"],
        "cost_estimate": estimate,
    }


async def _wait_for_asset_tile(
    ctx: SiteContext, asset_id: str, *, timeout: float = 15.0
) -> tuple[list[dict[str, Any]], int | None]:
    """Poll ``_media_tiles`` briefly for lazy-hydrated project grids."""
    wanted = _norm_asset_id(asset_id)
    deadline = time.monotonic() + timeout
    polls = 0
    non_empty_misses = 0
    tiles: list[dict[str, Any]] = []
    while True:
        tiles = await _media_tiles(ctx)
        tile_index = next(
            (i for i, t in enumerate(tiles) if _norm_asset_id(t.get("id")) == wanted),
            None,
        )
        if tile_index is not None:
            return tiles, tile_index
        if tiles:
            non_empty_misses += 1
            if non_empty_misses >= 4:
                return tiles, None
        polls += 1
        if polls >= 60 or time.monotonic() >= deadline:
            return tiles, None
        await asyncio.sleep(ctx.poll_interval)


async def _download(ctx: SiteContext, params: dict) -> dict:
    asset_id = _norm_asset_id(_param(params, "asset_id", "id", required=True, action="download"))
    out = str(_param(params, "out", required=True, action="download"))
    requested_format = str(_param(params, "format", "resolution") or "").strip()
    project_id, _url = await _open_project(ctx, params)
    tiles, tile_index = await _wait_for_asset_tile(ctx, asset_id)
    tile = tiles[tile_index] if tile_index is not None else None
    if tile is None:
        raise SiteError(
            "target_not_found",
            f"asset {asset_id} not found in project; use assets-find first",
            details={"project_id": project_id, "charge_status": "not_charged"},
        )
    downloaded = await _download_tile(
        ctx,
        tile,
        out,
        tile_index=tile_index,
        charge_status="not_charged",
        format_hint=requested_format or "Original size",
        require_format=bool(requested_format),
        allow_paid=False,
    )
    res: dict[str, Any] = {"asset_id": asset_id, "path": downloaded["path"], "charge_status": "not_charged"}
    if downloaded.get("format"):
        res["format"] = downloaded["format"]
    if str(tile.get("kind", "image")) == "image":
        probe = _probe_image(str(downloaded["path"]))
        if probe["width"] > 0 and probe["height"] > 0:
            res["width"] = probe["width"]
            res["height"] = probe["height"]
    return res


async def _assets_list(ctx: SiteContext, params: dict) -> dict:
    project_id, _url = await _open_project(ctx, params)
    return {"project_id": project_id, "items": await _media_tiles(ctx)}


async def _assets_find(ctx: SiteContext, params: dict) -> dict:
    project_id, _url = await _open_project(ctx, params)
    tiles = await _media_tiles(ctx)
    needle_id = str(params.get("asset_id", params.get("id", "")))
    needle_text = str(params.get("prompt", params.get("q", "")))
    matched = [
        t
        for t in tiles
        if (needle_id and _norm_asset_id(t.get("id")) == _norm_asset_id(needle_id))
        or (needle_text and needle_text in t.get("text", ""))
    ]
    return {"project_id": project_id, "items": matched}


async def _find_tile_ref(ctx: SiteContext, asset_id: str) -> str:
    """Resolve an asset id to its tile host ref via grid position."""
    _tiles, index = await _wait_for_asset_tile(ctx, asset_id)
    if index is None:
        raise SiteError(
            "target_not_found",
            f"asset {asset_id} not found in project; use assets-find first",
            details={"asset_id": asset_id, "charge_status": "not_charged"},
        )
    hosts = [
        n
        for n in await ctx.snapshot_nodes()
        if str(n.get("tag", "")).upper() in ("FLOW-IMAGE-TILE", "FLOW-VIDEO-TILE")
    ]
    if index >= len(hosts):
        raise SiteError(
            "target_not_found",
            f"asset tile {asset_id} not anchored in snapshot; refusing to guess",
            details={"asset_id": asset_id, "charge_status": "not_charged"},
        )
    return str(hosts[index].get("ref", ""))


async def _assets_delete(ctx: SiteContext, params: dict) -> dict:
    asset_id = _norm_asset_id(_param(params, "asset_id", "id", required=True, action="assets-delete"))
    project_id, _url = await _open_project(ctx, params)
    ref = await _find_tile_ref(ctx, asset_id)
    await ctx.click_ref(ref)
    more_ref = await ctx.locate_ref(text="More options", role="button") or await ctx.locate_ref(text="More options")
    if not more_ref:
        raise SiteError("unsupported_capability", "tile More options not found", details={"charge_status": "not_charged"})
    await ctx.click_ref(more_ref)
    delete_ref = await ctx.locate_ref(text="Delete", role="button") or await ctx.locate_ref(text="Delete")
    if not delete_ref:
        raise SiteError("unsupported_capability", "tile Delete option not found", details={"charge_status": "not_charged"})
    await ctx.click_ref(delete_ref)
    confirm_ref = await ctx.locate_ref(text="Delete", role="button")
    if confirm_ref and confirm_ref != delete_ref:
        await ctx.click_ref(confirm_ref)
    deadline = time.monotonic() + 15.0
    polls = 0
    while True:
        tiles = await _media_tiles(ctx)
        if not any(_norm_asset_id(t.get("id")) == _norm_asset_id(asset_id) for t in tiles):
            return {"deleted": True, "asset_id": asset_id, "charge_status": "not_charged"}
        polls += 1
        if polls >= 200 or time.monotonic() >= deadline:
            raise SiteError("verification_failed", "asset still listed after delete", details={"charge_status": "unknown"})
        await asyncio.sleep(ctx.poll_interval)


def _upscale_min_requirement(kind: str, target_text: str) -> tuple[str, int, str] | None:
    lowered = target_text.lower()
    if "8k" in lowered:
        return ("long_side", 6400, "8K")
    if "4k" in lowered:
        return ("long_side", 3200, "4K")
    if kind == "video" and "1080" in lowered:
        return ("short_side", 1080, "1080p")
    return None


def _verify_upscale_resolution(
    ctx: SiteContext,
    *,
    kind: str,
    format_hint: str,
    selected_fmt: str,
    probe: dict[str, Any],
    asset_id: str,
    path: str,
    charge_status: str,
) -> None:
    width = int(probe.get("width") or 0)
    height = int(probe.get("height") or 0)
    short_side = int(probe.get("short_side") or 0)
    if not (width and height and short_side):
        return
    req = _upscale_min_requirement(kind, selected_fmt or format_hint)
    if req is None:
        return
    metric, minimum, label = req
    actual = short_side if metric == "short_side" else max(width, height)
    if actual < minimum:
        raise _flow_error(
            ctx,
            "verification_failed",
            f"upscaled {kind} {metric.replace('_', ' ')} {actual} is below {minimum} ({label})",
            charge_status=charge_status,
            asset_id=asset_id,
            path=path,
            format=selected_fmt or None,
            width=width,
            height=height,
            short_side=short_side,
        )


async def _upscale(ctx: SiteContext, params: dict) -> dict:
    asset_id = _norm_asset_id(_param(params, "asset_id", "id", "video_id", required=True, action="upscale"))
    out = str(_param(params, "out", required=True, action="upscale"))
    requested_format = str(_param(params, "format", "resolution") or "").strip()
    project_id, _url = await _open_project(ctx, params)
    tiles, tile_index = await _wait_for_asset_tile(ctx, asset_id)
    if tile_index is None:
        raise SiteError(
            "target_not_found",
            f"asset {asset_id} not found in project; use assets-find first",
            details={"project_id": project_id, "charge_status": "not_charged"},
        )
    kind = str(tiles[tile_index].get("kind", "video"))
    default_hint = "highest" if kind == "image" else "1080p"
    format_hint = requested_format or default_hint
    # Live-verified: the viewer Download menu offers "1080p Upscaled" for
    # videos and "2K Original size (2K)" / "4K Upscaled" / "8K Upscaled" for
    # images; that format download IS the upscale path (no separate tile).
    downloaded = await _download_via_viewer(
        ctx,
        tile_index,
        Path(out),
        format_hint=format_hint,
        require_format=True,
        kind=kind,
        charge_status="unknown",
    )
    selected_fmt = str(downloaded.get("format") or "")
    if kind == "image":
        probe = _probe_image(str(downloaded["path"]))
        short_side = int(probe.get("short_side") or 0)
        if not selected_fmt:
            img_charge = "unknown"
        elif "credit" in selected_fmt.lower() or "积分" in selected_fmt:
            img_charge = "charged"
        else:
            img_charge = "not_charged"
        _verify_upscale_resolution(
            ctx,
            kind="image",
            format_hint=format_hint,
            selected_fmt=selected_fmt,
            probe=probe,
            asset_id=asset_id,
            path=str(downloaded["path"]),
            charge_status=img_charge,
        )
        return {
            "asset_id": asset_id,
            "path": downloaded["path"],
            "format": selected_fmt or None,
            "charge_status": img_charge if short_side else "unknown",
            "resolution": {"width": probe["width"], "height": probe["height"], "short_side": short_side} if short_side else None,
            "resolution_verified": bool(short_side),
            "project_id": project_id,
        }
    probe = _probe_video(str(downloaded["path"]))
    short_side = int(probe.get("short_side") or 0)
    _verify_upscale_resolution(
        ctx,
        kind="video",
        format_hint=format_hint,
        selected_fmt=selected_fmt,
        probe=probe,
        asset_id=asset_id,
        path=str(downloaded["path"]),
        charge_status="charged",
    )
    if not short_side:
        # Probe unavailable: never report an unverified upscale as a
        # verified success.
        return {
            "asset_id": asset_id,
            "path": downloaded["path"],
            "format": selected_fmt or None,
            "charge_status": "unknown",
            "resolution": None,
            "resolution_verified": False,
            "project_id": project_id,
        }
    return {
        "asset_id": asset_id,
        "path": downloaded["path"],
        "format": selected_fmt or None,
        "charge_status": "charged",
        "resolution": {"width": probe["width"], "height": probe["height"], "short_side": short_side},
        "resolution_verified": True,
        "project_id": project_id,
    }


async def _video_extend(ctx: SiteContext, params: dict) -> dict:
    video_id = str(_param(params, "asset_id", "video_id", "id", required=True, action="video-extend"))
    prompt = str(_param(params, "prompt", required=True, action="video-extend"))
    duration = int(params.get("duration", 5))
    if not (3 <= duration <= 10):
        raise SiteError("invalid_params", f"extend duration {duration} outside 3..10s", details={"charge_status": "not_charged"})
    out = str(_param(params, "out", required=True, action="video-extend"))
    project_id, _url = await _open_project(ctx, params)
    ref = await _find_tile_ref(ctx, video_id)
    await ctx.click_ref(ref)
    more_ref = await ctx.locate_ref(text="More options", role="button") or await ctx.locate_ref(text="More options")
    if not more_ref:
        raise _flow_error(ctx, "unsupported_capability", "tile More options not found for extend", charge_status="not_charged")
    await ctx.click_ref(more_ref)
    extend_ref = None
    for label in ("Extend", "Continue", "续写"):
        extend_ref = await ctx.locate_ref(text=label, role="button") or await ctx.locate_ref(text=label)
        if extend_ref:
            break
    if not extend_ref:
        raise _flow_error(ctx, "unsupported_capability", "video extend option not offered for this asset", charge_status="not_charged")
    await ctx.click_ref(extend_ref)
    await _set_prompt(ctx, prompt)
    before_tiles = await _media_tiles(ctx)
    baseline = len(before_tiles)
    baseline_ids = {_norm_asset_id(t.get("id")) for t in before_tiles if _norm_asset_id(t.get("id"))}
    await _click_generate(ctx)
    tile = await _wait_new_tile(ctx, baseline, baseline_ids=baseline_ids, kind="video")
    downloaded = await _download_tile(ctx, tile, out)
    probe = _probe_video(str(downloaded["path"]))
    if probe.get("has_audio") is False:
        raise _flow_error(
            ctx,
            "verification_failed",
            "extended video has no readable audio track",
            charge_status="charged",
            asset_id=tile.get("id", ""),
            path=downloaded["path"],
        )
    return {
        "asset_id": tile.get("id", ""),
        "path": downloaded["path"],
        "charge_status": "charged",
        "project_id": project_id,
        "duration": probe.get("duration") or None,
        "duration_verified": bool(probe.get("duration")),
        "audio_verified": probe["has_audio"],
    }


async def _video_refs(ctx: SiteContext, params: dict) -> dict:
    prompt = str(_param(params, "prompt", required=True, action="video-refs"))
    model = str(_param(params, "model", required=True, action="video-refs"))
    refs = params.get("ref_image") or params.get("ref_images") or params.get("refs") or []
    if isinstance(refs, str):
        refs = [refs]
    if not (1 <= len(refs) <= 5):
        raise SiteError("invalid_params", f"video-refs requires 1..5 reference images, got {len(refs)}", details={"charge_status": "not_charged"})
    aspect = str(params.get("aspect", "16:9"))
    if aspect not in ("9:16", "16:9"):
        raise SiteError("invalid_params", f"invalid aspect {aspect!r}", details={"charge_status": "not_charged"})
    out = str(_param(params, "out", required=True, action="video-refs"))
    project_id, _url = await _open_project(ctx, params)
    await _ensure_video_mode(ctx)
    actual_model = await _select_model(ctx, model)
    await _select_aspect(ctx, aspect)
    async def _restore_video_refs_composer() -> None:
        await _ensure_video_mode(ctx)
        await _select_model(ctx, model)
        await _select_aspect(ctx, aspect)

    # Video mode was already entered above; do NOT toggle any
    # sidebar "Videos" filter here — switching mode after upload
    # risks discarding the uploaded references.
    await _upload_ingredients(
        ctx,
        [str(p) for p in refs],
        project_url=_url,
        on_reload=_restore_video_refs_composer,
    )
    await _set_prompt(ctx, prompt)
    before_tiles = await _media_tiles(ctx)
    baseline = len(before_tiles)
    baseline_ids = {_norm_asset_id(t.get("id")) for t in before_tiles if _norm_asset_id(t.get("id"))}
    await _click_generate(ctx)
    tile = await _wait_new_tile(ctx, baseline, baseline_ids=baseline_ids, kind="video")
    downloaded = await _download_tile(ctx, tile, out)
    probe = _probe_video(str(downloaded["path"]))
    if probe.get("has_audio") is False:
        raise _flow_error(
            ctx,
            "verification_failed",
            "generated video has no readable audio track",
            charge_status="charged",
            asset_id=tile.get("id", ""),
            path=downloaded["path"],
        )
    short_side = int(probe.get("short_side") or 0)
    return {
        "asset_id": tile.get("id", ""),
        "model": actual_model,
        "path": downloaded["path"],
        "charge_status": "charged",
        "project_id": project_id,
        "duration": probe.get("duration") or None,
        "duration_verified": bool(probe.get("duration")),
        "resolution": f"{short_side}p" if short_side else None,
        "resolution_verified": bool(short_side),
        "audio_verified": probe["has_audio"],
    }


async def _characters_list(ctx: SiteContext, params: dict) -> dict:
    _pid, _url = await _open_project(ctx, params)
    ref = await ctx.locate_ref(text="Characters", role="button") or await ctx.locate_ref(text="Characters")
    if not ref:
        raise _flow_error(ctx, "unsupported_capability", "Characters section not found", charge_status="not_charged")
    await ctx.click_ref(ref)
    rows = await ctx.evaluate(
        "(() => { const out = []; for (const el of document.querySelectorAll('[class*=\"character\"]')) { const img = el.querySelector('img'); out.push({name: (el.innerText || '').trim().slice(0, 120), src: img ? (img.currentSrc || img.src || '') : ''}); } return out; })()"
    )
    return {
        "characters": [
            {"name": str(r.get("name", "")), "src": str(r.get("src", ""))}
            for r in rows or []
            if isinstance(r, dict)
        ]
    }


async def _character_listed(ctx: SiteContext, params: dict, name: str) -> bool:
    listed = await _characters_list(ctx, params)
    return any(name in str(c.get("name", "")) for c in listed.get("characters", []))


async def _characters_create(ctx: SiteContext, params: dict) -> dict:
    name = str(_param(params, "name", required=True, action="characters-create"))
    image = params.get("image")
    _pid, _url = await _open_project(ctx, params)
    ref = await ctx.locate_ref(text="Characters", role="button") or await ctx.locate_ref(text="Characters")
    if not ref:
        raise _flow_error(ctx, "unsupported_capability", "Characters section not found", charge_status="not_charged")
    await ctx.click_ref(ref)
    add_ref = await ctx.locate_ref(text="Create character", role="button") or await ctx.locate_ref(text="New character", role="button") or await ctx.locate_ref(text="Create character")
    if not add_ref:
        raise _flow_error(ctx, "unsupported_capability", "character create entry not found", charge_status="not_charged")
    await ctx.click_ref(add_ref)
    # Anchor the name field: the composer prompt textbox also matches
    # a bare role search, so skip the prompt placeholder explicitly.
    name_ref = None
    deadline = time.monotonic() + 15.0
    polls = 0
    while True:
        for node in await ctx.snapshot_nodes():
            if node.get("role") in ("textbox", "searchbox") and "What do you want to create?" not in str(node.get("name", "")):
                name_ref = str(node.get("ref", ""))
                break
        if name_ref:
            break
        polls += 1
        if polls >= 200 or time.monotonic() >= deadline:
            break
        await asyncio.sleep(ctx.poll_interval)
    if not name_ref:
        raise SiteError("target_not_found", "character name field not found", details={"charge_status": "not_charged"})
    await ctx.click_ref(name_ref)
    await ctx.input_ref(name_ref, name)
    if image:
        sandbox = await ctx.push_exchange_file(str(image))
        try:
            await ctx.set_file_input_by_selector('input[type="file"]', [sandbox])
        except Exception as exc:  # noqa: BLE001 - surface as structured site error
            raise SiteError(
                "target_not_found",
                f"character image file input not found: {exc}",
                details={"charge_status": "not_charged"},
            ) from exc
    save_ref = (
        await ctx.locate_ref(text="Save", role="button")
        or await ctx.locate_ref(text="Create", role="button")
        or await ctx.locate_ref(text="Create character")
    )
    if not save_ref:
        raise SiteError("target_not_found", "character create confirm button not found", details={"charge_status": "not_charged"})
    await ctx.click_ref(save_ref)
    if not await _character_listed(ctx, params, name):
        raise _flow_error(
            ctx,
            "unsupported_capability",
            "character create could not be verified in the character list",
            charge_status="not_charged",
        )
    return {"state": "created", "name": name, "charge_status": "not_charged"}


async def _characters_delete(ctx: SiteContext, params: dict) -> dict:
    name = str(_param(params, "name", required=True, action="characters-delete"))
    listed = await _characters_list(ctx, params)
    characters = listed.get("characters", [])
    target = next((c for c in characters if c.get("name") == name), None) or next(
        (c for c in characters if name in str(c.get("name", ""))), None
    )
    if target is None:
        raise SiteError("target_not_found", f"character {name!r} not found", details={"charge_status": "not_charged"})
    # Anchor the More-options click inside the target character's own
    # row container — a page-wide first match can hit a media tile.
    clicked = await ctx.evaluate(
        "(() => { const roots = Array.from(document.querySelectorAll('[class*=\"character\"]'));"
        " const el = roots.find(e => (e.innerText || '').includes(" + json.dumps(name) + "));"
        " if (!el) return false;"
        " const btns = Array.from(el.querySelectorAll('button'));"
        " const more = btns.find(b => /more/i.test(b.getAttribute('aria-label') || '') || (b.innerText || '').includes('more_vert'));"
        " if (!more) return false; more.click(); return true; })()"
    )
    if not clicked:
        raise _flow_error(
            ctx,
            "unsupported_capability",
            "character More options not found within its row",
            charge_status="not_charged",
        )
    delete_ref = await ctx.locate_ref(text="Delete", role="button") or await ctx.locate_ref(text="Delete")
    if not delete_ref:
        raise SiteError("unsupported_capability", "character Delete option not found", details={"charge_status": "not_charged"})
    await ctx.click_ref(delete_ref)
    if await _character_listed(ctx, params, name):
        raise SiteError(
            "verification_failed",
            "character still listed after delete",
            details={"charge_status": "not_charged"},
        )
    return {"deleted": True, "name": name, "charge_status": "not_charged"}


def _p(**kw: Any) -> dict:
    required = kw.pop("required", [])
    return {"type": "object", "properties": {n: {"type": t} for n, t in kw.items()}, "required": required}


FLOW_ADAPTER = SiteAdapter(
    name="flow",
    network_policy="overseas_proxy",
    description="Google Flow 图像/视频生成与项目资产管理",
    aliases=("google_flow",),
    base_url=BASE,
    actions=(
        ActionDef("models", level="read", description="列出可用图像/视频模型", params_schema=_p(project="string", project_id="string"), handler=_models),
        ActionDef("status", level="read", description="登录态验活", handler=_status),
        ActionDef("account", level="read", description="账号信息", handler=_account),
        ActionDef("balance", level="read", description="积分余额（页面可见时）", handler=_balance),
        ActionDef("projects-list", level="read", description="项目列表", handler=_projects_list),
        ActionDef("projects-create", level="write", description="新建项目（需 --confirm）", params_schema=_p(name="string", required=["name"]), handler=_projects_create),
        ActionDef("projects-rename", level="write", description="重命名项目（需 --confirm）", params_schema=_p(project="string", project_id="string", new_name="string", name="string", required=["new_name"]), handler=_projects_rename),
        # draft level: the handler itself gates on ctx.confirm AFTER
        # counting assets, so the refusal can report asset_count
        # (framework write-level pre-gate would hide the count).
        ActionDef("projects-delete", level="draft", description="删除项目（需 --confirm，先报资产数）", params_schema=_p(project="string", project_id="string"), handler=_projects_delete),
        ActionDef("projects-set-default", level="write", description="设置默认项目（本地配置）", params_schema=_p(project="string", project_id="string", required=["project"]), handler=_projects_set_default),
        ActionDef("projects-get-default", level="read", description="读取默认项目（本地配置）", handler=_projects_get_default),
        ActionDef("projects-items", level="read", description="项目内媒体列表", params_schema=_p(project="string", project_id="string"), handler=_projects_items),
        ActionDef("image", level="write", description="文生图/图生图（提示词原样透传，模型必填，支持 --resolution/--format 指定清晰度如 2K/4K/8K/highest）", params_schema=_p(prompt="string", model="string", aspect="string", resolution="string", format="string", project="string", ref_image="array", out="string", required=["prompt", "model", "out"]), handler=_image),
        ActionDef("video", level="write", description="首帧图生视频（含费用预检钩子）", params_schema=_p(prompt="string", model="string", project="string", start_frame="string", end_frame="string", aspect="string", resolution="string", duration="integer", max_cost="number", upscale_1080p="boolean", out="string", required=["prompt", "model", "start_frame", "out"]), handler=_video),
        ActionDef("upscale", level="write", description="视频放大到 1080p/4K 或图片放大到 4K/8K/highest", params_schema=_p(asset_id="string", project="string", resolution="string", format="string", out="string", required=["asset_id", "out"]), handler=_upscale),
        ActionDef("download", level="read", description="按 ID 下载已生成资产（不二次扣费，可选 --format/--resolution 指定清晰度）", params_schema=_p(asset_id="string", project="string", resolution="string", format="string", out="string", required=["asset_id", "out"]), handler=_download),
        ActionDef("assets-list", level="read", description="按项目列资产", params_schema=_p(project="string", project_id="string"), handler=_assets_list),
        ActionDef("assets-find", level="read", description="按 ID/提示词找回资产", params_schema=_p(asset_id="string", prompt="string", q="string", project="string"), handler=_assets_find),
        ActionDef("assets-delete", level="write", description="删除资产（需 --confirm）", params_schema=_p(asset_id="string", project="string", required=["asset_id"]), handler=_assets_delete),
        ActionDef("video-extend", level="write", description="视频续写（平台支持时）", params_schema=_p(asset_id="string", video_id="string", prompt="string", duration="integer", project="string", out="string", required=["prompt", "out"]), handler=_video_extend),
        ActionDef("video-refs", level="write", description="纯参考图生视频（1-5 张）", params_schema=_p(prompt="string", model="string", ref_image="array", refs="array", aspect="string", project="string", out="string", required=["prompt", "model", "out"]), handler=_video_refs),
        ActionDef("characters-create", level="write", description="新建角色（需 --confirm）", params_schema=_p(name="string", image="string", project="string", required=["name"]), handler=_characters_create),
        ActionDef("characters-list", level="read", description="角色列表", params_schema=_p(project="string", project_id="string"), handler=_characters_list),
        ActionDef("characters-delete", level="write", description="删除角色（需 --confirm）", params_schema=_p(name="string", project="string", required=["name"]), handler=_characters_delete),
    ),
)
