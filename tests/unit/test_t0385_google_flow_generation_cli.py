"""t0385: Google Flow site adapter (generation CLI)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from cbrowser.agent_executor.sites import flow as flow_mod
from cbrowser.agent_executor.sites.cli import run_site_command
from cbrowser.agent_executor.sites.errors import SiteError
from cbrowser.agent_executor.sites.flow import (
    FLOW_ADAPTER,
    _looks_like_media,
    _norm_asset_id,
    _normalize_tiles,
    _resolve_project,
    _wait_new_tile,
    classify_flow_error,
    parse_ffprobe_streams,
    parse_model_menu,
)
from cbrowser.agent_executor.sites.registry import load_registry
from cbrowser.agent_executor.sites.runtime import EnvCredentialProvider, SiteContext


def _node(ref: str, role: str, name: str, tag: str = "button", attrs: dict | None = None) -> dict:
    return {"ref": ref, "role": role, "name": name, "tag": tag, "attrs": attrs or {}}


class FakeSession:
    """Stateful fake CDP session mirroring the Flow composer UI."""

    def __init__(self) -> None:
        self.profile_id = "prf_fake"
        self.runtime_instance_id = "rt-1"
        self.active_target_id: str | None = None
        self.url = "about:blank"
        self.title = ""
        self.body = ""
        self.calls: list[tuple[str, Any]] = []
        self.clicked_names: list[str] = []
        self.inputs: list[str] = []
        self.selector_files: list[list[str]] = []
        self.nodes: list[dict] = []
        self.settings_label = ""
        self.project_rows: list[dict] = []
        self.tile_queue: list[list[dict]] = []
        self.viewer_video_src = ""
        self.logged_in = False
        self.character_rows: list[dict] = []

    # -- harness surface -------------------------------------------------
    async def list_targets(self) -> list[dict]:
        return [{"target_id": "t-1", "url": self.url}]

    async def new_page(self, url: str | None = None) -> dict:
        self.calls.append(("new_page", url))
        self.active_target_id = "t-1"
        if url:
            self.url = url
        return {"target_id": "t-1"}

    async def adopt(self, target_id: str) -> dict:
        self.calls.append(("adopt", target_id))
        self.active_target_id = target_id
        return {"target_id": target_id}

    async def navigate(self, target_id: str, url: str) -> dict:
        self.calls.append(("navigate", url))
        self.url = url
        return {}

    async def wait_for(self, target_id: str, expression: str, timeout_ms: int) -> dict:
        self.calls.append(("wait_for", expression))
        return {"value": True}

    async def wait_for_target_count(self, count: int, timeout_ms: int) -> dict:
        return {}

    async def snapshot(self, target_id: str) -> dict:
        self.calls.append(("snapshot", target_id))
        return {"target_id": target_id, "nodes": [dict(n) for n in self.nodes]}

    def _add(self, node: dict) -> None:
        if not any(n.get("ref") == node["ref"] for n in self.nodes):
            self.nodes.append(node)

    def _remove_menuitems(self) -> None:
        self.nodes = [n for n in self.nodes if n.get("role") != "menuitem"]

    async def click(self, target_id: str, ref: str) -> dict:
        node = next((n for n in self.nodes if n.get("ref") == ref), None)
        name = str(node.get("name", "")) if node else ""
        self.calls.append(("click", ref))
        self.clicked_names.append(name)
        if ref == "confirm-del":
            self.nodes = [n for n in self.nodes if n.get("ref") not in ("dlg", "confirm-del")]
            self.project_rows = [r for r in self.project_rows if not str(r.get("id", "")).endswith("proj-1")]
        elif ref == "card-del":
            self._add(_node("dlg", "dialog", "Are you sure you want to delete this project?", tag="MAT-DIALOG-CONTAINER"))
            self._add(_node("confirm-del", "button", "Delete project"))
        elif ref == "np-create":
            self.url = "https://flow.google.com/project/created-123"
        elif name == "Save project title":
            if self.inputs:
                for row in self.project_rows:
                    if str(row.get("id", "")).endswith("proj-1"):
                        row["name"] = self.inputs[-1]
        elif name == "Edit project title":
            self._add(_node("title-in", "textbox", "", tag="INPUT", attrs={"class": "title-input"}))
            self._add(_node("save-title", "button", "Save project title"))
        elif name == "New project":
            self._add(_node("np-name", "textbox", "", tag="input"))
            self._add(_node("np-create", "button", "Create"))
        elif name == "Download media":
            self._add(_node("fmt-720", "menuitem", "720p Original size"))
            self._add(_node("fmt-1080", "menuitem", "1080p Upscaled"))
        elif name == "More options":
            self._add(_node("extend-btn", "button", "Extend"))
        elif name == "Create character":
            self._add(_node("char-name", "textbox", "Character name", tag="input"))
            self._add(_node("char-save", "button", "Save"))
        elif ref == "char-save":
            self.character_rows.append(
                {"name": self.inputs[-1] if self.inputs else "Hero", "src": ""}
            )
        elif name == "Delete" and node is not None and node.get("role") == "button":
            self.character_rows = []
        elif name == "Select model family":
            self._remove_menuitems()
            if self.settings_label.strip().startswith("Video"):
                self._add(_node("mi-omni", "menuitem", "Omni 1.2 Flash"))
                self._add(_node("mi-veo", "menuitem", "Veo 3.1 - Lite"))
                self._add(_node("mi-veo-lp", "menuitem", "Veo 3.1 - Lite [Lower Priority]"))
            else:
                self._add(_node("mi-nano-pro", "menuitem", "\U0001f34c Nano Banana Pro Leaving Dec 22"))
                self._add(_node("mi-nano", "menuitem", "\U0001f34c Nano Banana 3"))
        elif node is not None and node.get("role") == "menuitem":
            self._remove_menuitems()
            if "Nano Banana" in name:
                self.settings_label = f"{name}\ncrop_9_16\nx2"
                self.body = f"{name}\ncrop_9_16\nx2 What do you want to create?"
            elif "Veo" in name:
                self.body = f"{self.body} {name}"
        elif name == "Video" and node is not None and node.get("role") == "radio":
            self.settings_label = "Video \u00b7 720p \u00b7 8s\ncrop_9_16\nx2"
        elif name in ("Add ingredients to the prompt box", "Start"):
            self._add(_node("upload-media", "button", "Upload media"))
        elif node is not None and str(node.get("tag", "")).upper() in ("FLOW-IMAGE-TILE", "FLOW-VIDEO-TILE"):
            self._add(_node("dl-media", "button", "Download media"))
        return {"x": 1, "y": 2}

    async def input_text(self, target_id: str, ref: str, text: str) -> dict:
        self.calls.append(("input", (ref, text)))
        self.inputs.append(text)
        return {}

    async def press_key(self, target_id: str, key: str, ref: str | None = None) -> dict:
        self.calls.append(("press_key", key))
        if key == "Escape":
            self._remove_menuitems()
        return {"key": key}

    async def set_input_files(self, target_id: str, ref: str, files: list[str]) -> dict:
        self.calls.append(("set_input_files", (ref, list(files))))
        return {}

    async def set_input_files_by_selector(self, target_id: str, selector: str, files: list[str]) -> dict:
        self.calls.append(("set_input_files_by_selector", (selector, list(files))))
        self.selector_files.append(list(files))
        return {}

    async def extract(self, target_id: str, expression: str) -> dict:
        self.calls.append(("extract", expression))
        if expression.startswith("location.href ="):
            self.url = json.loads(expression.split("=", 1)[1].strip())
            return {"value": self.url}
        if expression == "location.href":
            return {"value": self.url}
        if expression == "document.title":
            return {"value": self.title}
        if "newProject" in expression:
            return {"value": {"newProject": self.logged_in}}
        if '[class*="character"]' in expression:
            return {"value": list(self.character_rows)}
        if "const v = document.querySelector('video')" in expression:
            return {"value": self.viewer_video_src}
        if "'Settings trigger'" in expression:
            return {"value": self.settings_label}
        if "flow-project-card" in expression:
            return {"value": list(self.project_rows)}
        if "flow-image-tile, flow-video-tile" in expression:
            if len(self.tile_queue) > 1:
                return {"value": self.tile_queue.pop(0)}
            return {"value": list(self.tile_queue[-1]) if self.tile_queue else []}
        if "location.href +" in expression:
            return {"value": f"{self.url}\n{self.title}\n{self.body[:2000]}"}
        if "innerText.slice(0, 500)" in expression:
            return {"value": self.body[:500]}
        if expression == "(document.body ? document.body.innerText : '')":
            return {"value": self.body}
        return {"value": None}

    async def cleanup(self) -> dict:
        return {}

    async def close(self) -> None:
        return None


class FakeControl:
    def __init__(self) -> None:
        self.pushed: list[tuple[str, str]] = []
        self.artifacts_queue: list[dict] = [{"items": []}]
        self.pulled: list[str] = []
        self.pull_bytes = b"\xff\xd8\xff\xe0fakejpegpayload"

    async def get_profile(self, selector: str) -> dict:
        return {"profile_id": "prf_fake", "proxy_id": "prx_1"}

    async def push_artifact(self, selector: str, path: Any, remote_name: str | None = None) -> dict:
        name = remote_name or Path(str(path)).name
        self.pushed.append((selector, name))
        return {"sandbox_path": f"/exchange/uploads/{name}"}

    async def list_artifacts(self, selector: str) -> dict:
        if len(self.artifacts_queue) > 1:
            return self.artifacts_queue.pop(0)
        return self.artifacts_queue[-1]

    async def pull_artifact(self, selector: str, name: str, out_path: Any) -> dict:
        dest = Path(out_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(self.pull_bytes)
        self.pulled.append(name)
        return {"bytes": len(self.pull_bytes)}


class FakeConfig:
    def __init__(self) -> None:
        self.values: dict[tuple[str, str], str] = {}

    def get_value(self, site: str, key: str) -> str | None:
        return self.values.get((site, key))

    def set_value(self, site: str, key: str, value: str) -> None:
        self.values[(site, key)] = value


def _ctx(session: FakeSession, action_name: str, *, control: Any = None, **kw: Any) -> SiteContext:
    action = FLOW_ADAPTER.action(action_name)
    assert action is not None
    kw.setdefault("credential_provider", EnvCredentialProvider())
    return SiteContext(
        session=session,
        adapter=FLOW_ADAPTER,
        action=action,
        profile_selector="Demo",
        profile_id="prf_fake",
        runtime_instance_id="rt-1",
        base_url="https://flow.google.com",
        control_client=control or FakeControl(),
        poll_interval=0.01,
        **kw,
    )


def _handler(name: str):
    action = FLOW_ADAPTER.action(name)
    assert action is not None and action.handler is not None
    return action.handler


def _image_composer(session: FakeSession) -> None:
    session.settings_label = "\U0001f34c Nano Banana 3\ncrop_9_16\nx2"
    session.body = "What do you want to create?"
    session.nodes = [
        _node("fam", "button", "Select model family"),
        _node("prompt", "textbox", "What do you want to create?", tag="div"),
        _node("gen", "button", "Start generation", tag="FLOW-GENERATE-ICON-BUTTON"),
        _node("host0", "none", "", tag="FLOW-IMAGE-TILE"),
    ]


def _video_composer(session: FakeSession, *, credit_line: str = "Generating will use 48 credits") -> None:
    session.settings_label = "\U0001f34c Nano Banana 3\ncrop_16_9\nx1"
    session.body = f"What do you want to create? {credit_line}"
    session.nodes = [
        _node("trig", "button", "Settings trigger"),
        _node("r-image", "radio", "Image"),
        _node("r-video", "radio", "Video"),
        _node("r-frames", "radio", "Frames"),
        _node("r-ingredients", "radio", "Ingredients"),
        _node("r-720", "radio", "720p"),
        _node("fam", "button", "Select model family"),
        _node("prompt", "textbox", "What do you want to create?", tag="div"),
        _node("gen", "button", "Start generation", tag="FLOW-GENERATE-ICON-BUTTON"),
        _node("slot-start", "button", "Start"),
        _node("host0", "none", "", tag="FLOW-VIDEO-TILE"),
    ]


def _fresh_image_row() -> dict:
    return {
        "kind": "image",
        "id": "",
        "text": "Red cube on white background",
        "src": "https://flow.google.com/asb/TOKIMG123=s512-rw",
        "poster": "",
    }


# ----------------------------------------------------------------------
# Registry / schema
# ----------------------------------------------------------------------


def test_registry_policy_alias_and_actions() -> None:
    registry = load_registry(include_env=False)
    adapter = registry.require("flow")
    assert adapter.network_policy == "overseas_proxy"
    assert "google_flow" in adapter.aliases
    assert {a.name for a in adapter.actions} == {
        "models", "status", "account", "balance",
        "projects-list", "projects-create", "projects-rename", "projects-delete",
        "projects-set-default", "projects-get-default", "projects-items",
        "image", "video", "upscale", "download",
        "assets-list", "assets-find", "assets-delete",
        "video-extend", "video-refs",
        "characters-create", "characters-list", "characters-delete",
    }


async def test_schema_lists_flow_actions(capsys: pytest.CaptureFixture[str]) -> None:
    code = await run_site_command(["schema", "flow"])
    payload = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert {a["name"] for a in payload["data"]["actions"]} == {a.name for a in FLOW_ADAPTER.actions}


async def test_cli_requires_profile_and_confirm(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = await run_site_command(
        ["flow", "status"],
        session_factory=lambda **kw: FakeSession(),
        control_factory=lambda **kw: FakeControl(),
    )
    payload = json.loads(capsys.readouterr().out.strip())
    assert code != 0 and payload["error"]["code"] == "profile_required"

    code = await run_site_command(
        ["flow", "image", "--profile", "Demo", "--lock-dir", str(tmp_path / "l")],
        session_factory=lambda **kw: FakeSession(),
        control_factory=lambda **kw: FakeControl(),
    )
    payload = json.loads(capsys.readouterr().out.strip())
    assert code != 0 and payload["error"]["code"] == "confirmation_required"

    code = await run_site_command(
        ["flow", "projects-delete", "--profile", "Demo", "--project", "p1", "--lock-dir", str(tmp_path / "l")],
        session_factory=lambda **kw: FakeSession(),
        control_factory=lambda **kw: FakeControl(),
    )
    payload = json.loads(capsys.readouterr().out.strip())
    assert code != 0 and payload["error"]["code"] == "confirmation_required"
    # Handler-gated (draft level): refusal carries the asset count.
    assert payload["error"]["details"]["asset_count"] == 0


# ----------------------------------------------------------------------
# Pure helpers
# ----------------------------------------------------------------------


def test_classify_flow_error() -> None:
    assert classify_flow_error("blocked by safety policy") == "safety_rejected"
    assert classify_flow_error("Prohibited content") == "safety_rejected"
    assert classify_flow_error("solve the captcha") == "risk_rejected"
    assert classify_flow_error("Unusual traffic detected") == "risk_rejected"
    assert classify_flow_error("network timeout") == "transient_error"
    assert classify_flow_error("") == "transient_error"


def test_parse_ffprobe_streams() -> None:
    parsed = parse_ffprobe_streams(
        {
            "streams": [
                {"codec_type": "video", "codec_name": "h264", "width": 720, "height": 1280},
                {"codec_type": "audio", "codec_name": "aac"},
            ],
            "format": {"duration": "8.042667"},
        }
    )
    assert parsed["has_audio"] is True
    assert parsed["width"] == 720 and parsed["height"] == 1280
    assert parsed["short_side"] == 720
    assert parsed["duration"] == pytest.approx(8.042667)

    silent = parse_ffprobe_streams({"streams": [{"codec_type": "video", "width": 10, "height": 10}]})
    assert silent["has_audio"] is False and silent["duration"] == 0.0
    assert parse_ffprobe_streams({})["short_side"] == 0
    assert parse_ffprobe_streams(None)["has_audio"] is False  # type: ignore[arg-type]


def test_parse_model_menu_hints_and_deprecated() -> None:
    videos = parse_model_menu(
        ["Omni 1.2 Flash", "Veo 3.1 - Lite", "Veo 3.1 - Lite"], kind_hint="video"
    )
    assert [m["name"] for m in videos] == ["Omni 1.2 Flash", "Veo 3.1 - Lite"]
    assert all(m["type"] == "video" and m["durations"] == [8] for m in videos)

    images = parse_model_menu(
        ["\U0001f34c Nano Banana Pro Leaving Dec 22", "Nano Banana 3"], kind_hint="image"
    )
    assert images[0]["deprecated"] is True
    assert images[1]["deprecated"] is False
    assert images[0]["max_ref_images"] == 12
    assert all(m["aspects"] == ["16:9", "9:16"] for m in videos + images)
    assert all(m["limits_source"] == "platform_observed" for m in videos + images)
    assert all(m["supports_upscale"] and m["supports_video_extend"] for m in videos)
    assert not any(m["supports_upscale"] for m in images)

    # No hint: keyword classification still works.
    assert parse_model_menu(["Veo 3"])[0]["type"] == "video"
    assert parse_model_menu(["Nano Banana 2"])[0]["type"] == "image"


def test_norm_asset_id_and_tile_derivation() -> None:
    assert _norm_asset_id("TOK123=s512-rw") == "TOK123"
    assert _norm_asset_id("TOK123=s1024") == "TOK123"
    assert _norm_asset_id("VIDTOKEN?Expires=1&Signature=x") == "VIDTOKEN"
    assert _norm_asset_id("  VIDTOKEN  ") == "VIDTOKEN"
    assert _norm_asset_id("") == ""

    rows = _normalize_tiles(
        [
            {"kind": "image", "id": "", "text": "", "src": "https://flow.google.com/asb/TOK9=s512-rw", "poster": ""},
            {"kind": "video", "id": "", "text": "play_circle", "src": "", "poster": ""},
            "junk",
        ]
    )
    assert rows[0]["id"] == "TOK9"
    assert rows[0]["status"] == "succeeded"
    assert rows[1]["id"] == "" and rows[1]["status"] == "generating"


def test_looks_like_media() -> None:
    assert _looks_like_media(b"\x00\x00\x00\x18ftypmp42xxxx", "video") is True
    assert _looks_like_media(b"<html>not media", "video") is False
    assert _looks_like_media(b"\xff\xd8\xff\xe0jpegdata", "image") is True
    assert _looks_like_media(b"\x89PNG\r\n\x1a\ndata", "image") is True
    assert _looks_like_media(b"RIFF\x00\x00\x00\x00WEBP", "image") is True
    assert _looks_like_media(b"\xff\xd8\xff\xe0jpegdata", "video") is False
    assert _looks_like_media(b"short", "image") is False


# ----------------------------------------------------------------------
# Parameter gates (no session interaction before validation)
# ----------------------------------------------------------------------


async def test_image_param_gates_touch_no_session() -> None:
    session = FakeSession()
    ctx = _ctx(session, "image")
    handler = _handler("image")

    with pytest.raises(SiteError) as exc:
        await handler(ctx, {"prompt": "x", "model": "Nano Banana 3", "aspect": "1:1", "out": "o.jpg"})
    assert exc.value.code == "invalid_params"

    with pytest.raises(SiteError) as exc:
        await handler(
            ctx,
            {
                "prompt": "x",
                "model": "Nano Banana 3",
                "ref_image": [f"r{i}.png" for i in range(13)],
                "out": "o.jpg",
            },
        )
    assert exc.value.code == "invalid_params"

    with pytest.raises(SiteError) as exc:
        await handler(ctx, {"model": "Nano Banana 3", "out": "o.jpg"})
    assert exc.value.code == "invalid_params"
    assert exc.value.details["charge_status"] == "not_charged"
    assert session.calls == []


async def test_video_param_gates_touch_no_session() -> None:
    session = FakeSession()
    ctx = _ctx(session, "video")
    handler = _handler("video")
    base = {"prompt": "p", "model": "Veo 3.1", "start_frame": "s.png", "out": "o.mp4"}

    with pytest.raises(SiteError) as exc:
        await handler(ctx, {**base, "duration": 2})
    assert exc.value.code == "invalid_params"

    with pytest.raises(SiteError) as exc:
        await handler(ctx, {**base, "duration": 16})
    assert exc.value.code == "invalid_params"

    with pytest.raises(SiteError) as exc:
        await handler(ctx, {**base, "duration": 12, "end_frame": "e.png"})
    assert exc.value.code == "invalid_params"
    assert "10" in exc.value.message

    with pytest.raises(SiteError) as exc:
        await handler(ctx, {**base, "aspect": "4:3"})
    assert exc.value.code == "invalid_params"
    assert session.calls == []


async def test_video_refs_and_extend_gates() -> None:
    session = FakeSession()
    refs_ctx = _ctx(session, "video-refs")
    with pytest.raises(SiteError) as exc:
        await _handler("video-refs")(refs_ctx, {"prompt": "p", "model": "Veo 3.1", "out": "o.mp4"})
    assert exc.value.code == "invalid_params"

    with pytest.raises(SiteError) as exc:
        await _handler("video-refs")(
            refs_ctx,
            {
                "prompt": "p",
                "model": "Veo 3.1",
                "ref_image": [f"r{i}.png" for i in range(6)],
                "out": "o.mp4",
            },
        )
    assert exc.value.code == "invalid_params"

    extend_ctx = _ctx(session, "video-extend")
    with pytest.raises(SiteError) as exc:
        await _handler("video-extend")(
            extend_ctx,
            {"asset_id": "v1", "prompt": "p", "duration": 11, "out": "o.mp4"},
        )
    assert exc.value.code == "invalid_params"
    assert session.calls == []


async def test_resolve_project_never_auto_creates() -> None:
    session = FakeSession()
    ctx = _ctx(session, "image")
    with pytest.raises(SiteError) as exc:
        await _resolve_project(ctx, {})
    assert exc.value.code == "invalid_params"
    assert exc.value.details.get("charge_status") == "not_charged"

    config = FakeConfig()
    config.set_value("flow", "default_project", "proj-9")
    ctx2 = _ctx(session, "image", config=config)
    project_id, url = await _resolve_project(ctx2, {})
    assert project_id == "proj-9"
    assert url.endswith("/project/proj-9")


# ----------------------------------------------------------------------
# Generation flows (stateful fake composer)
# ----------------------------------------------------------------------


async def test_image_text_to_image_verbatim_prompt_and_receipt(tmp_path: Path) -> None:
    session = FakeSession()
    _image_composer(session)
    fresh = _fresh_image_row()
    session.tile_queue = [[], [fresh], [fresh]]
    control = FakeControl()
    control.artifacts_queue = [
        {"items": []},
        {"items": [{"name": "Red_cube.jpg", "direction": "download"}]},
    ]
    ctx = _ctx(session, "image", control=control)
    prompt = 'a "quoted" cube \u2014 caf\u00e9\nsecond line'
    data = await _handler("image")(
        ctx,
        {
            "prompt": prompt,
            "model": "Nano Banana 3",
            "aspect": "9:16",
            "project": "proj-1",
            "out": str(tmp_path / "out.jpg"),
        },
    )
    assert session.inputs == [prompt]  # prompt passed through verbatim
    assert data["model"] == "Nano Banana 3"
    assert data["asset_id"] == "TOKIMG123"  # rendition suffix normalized
    assert data["charge_status"] == "charged"
    assert Path(data["path"]).read_bytes().startswith(b"\xff\xd8\xff")


async def test_image_with_reference_uploads_via_exchange(tmp_path: Path) -> None:
    session = FakeSession()
    _image_composer(session)
    session.nodes.append(_node("add-ing", "button", "Add ingredients to the prompt box"))
    fresh = _fresh_image_row()
    session.tile_queue = [[], [fresh], [fresh]]
    control = FakeControl()
    control.artifacts_queue = [
        {"items": []},
        {"items": [{"name": "Red_cube.jpg", "direction": "download"}]},
    ]
    ctx = _ctx(session, "image", control=control)
    data = await _handler("image")(
        ctx,
        {
            "prompt": "make it blue",
            "model": "Nano Banana 3",
            "aspect": "9:16",
            "project": "proj-1",
            "ref_image": ["ref.png"],
            "out": str(tmp_path / "out.jpg"),
        },
    )
    assert control.pushed == [("Demo", "ref.png")]
    assert session.selector_files == [["/exchange/uploads/ref.png"]]
    assert data["refs"] == ["/exchange/uploads/ref.png"]


async def test_video_max_cost_refusal_never_submits() -> None:
    session = FakeSession()
    _video_composer(session)
    control = FakeControl()
    ctx = _ctx(session, "video", control=control)
    with pytest.raises(SiteError) as exc:
        await _handler("video")(
            ctx,
            {
                "prompt": "push in",
                "model": "Veo 3.1",
                "aspect": "9:16",
                "duration": 4,
                "resolution": "720p",
                "max_cost": 1,
                "start_frame": "start.png",
                "project": "proj-1",
                "out": "o.mp4",
            },
        )
    assert exc.value.code == "transient_error"
    assert exc.value.details["charge_status"] == "not_charged"
    assert exc.value.details["estimate"] == 48
    # Refusal happens before any upload or generate click.
    assert "Start generation" not in session.clicked_names
    assert control.pushed == []


async def test_video_max_cost_refusal_when_estimate_invisible() -> None:
    session = FakeSession()
    _video_composer(session, credit_line="")
    ctx = _ctx(session, "video")
    with pytest.raises(SiteError) as exc:
        await _handler("video")(
            ctx,
            {
                "prompt": "push in",
                "model": "Veo 3.1",
                "aspect": "9:16",
                "max_cost": 100,
                "start_frame": "start.png",
                "project": "proj-1",
                "out": "o.mp4",
            },
        )
    assert exc.value.code == "transient_error"
    assert "not visible" in exc.value.message
    assert exc.value.details["charge_status"] == "not_charged"
    assert "Start generation" not in session.clicked_names


def _fake_mp4_download(url: str, dest: Path) -> int:
    payload = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(payload)
    return len(payload)


def _video_happy_params(tmp_path: Path) -> dict:
    return {
        "prompt": "slow push in",
        "model": "Veo 3.1",
        "aspect": "9:16",
        "duration": 4,
        "resolution": "720p",
        "max_cost": 100,
        "start_frame": "start.png",
        "project": "proj-1",
        "out": str(tmp_path / "vid.mp4"),
    }


def _setup_video_success(session: FakeSession) -> None:
    _video_composer(session)
    session.viewer_video_src = "https://flow-content.google/video/uuid-1?Expires=1&Signature=x"
    fresh = {
        "kind": "video",
        "id": "",
        "text": "play_circle",
        "src": "https://flow.google.com/asb/VIDTOK9",
        "poster": "",
    }
    session.tile_queue = [[], [fresh], [fresh]]


_PROBE_OK = {
    "has_audio": True,
    "width": 720,
    "height": 1280,
    "short_side": 720,
    "duration": 8.042667,
}


async def test_video_frames_happy_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = FakeSession()
    _setup_video_success(session)
    monkeypatch.setattr(flow_mod, "_download_file", _fake_mp4_download)
    monkeypatch.setattr(flow_mod, "_probe_video", lambda path: dict(_PROBE_OK))
    control = FakeControl()
    ctx = _ctx(session, "video", control=control)
    data = await _handler("video")(ctx, _video_happy_params(tmp_path))
    assert data["model"] == "Veo 3.1 - Lite"  # full effective menu name
    assert data["asset_id"] == "VIDTOK9"
    assert data["charge_status"] == "charged"
    assert data["cost_estimate"] == 48
    # Receipt reports PROBED actuals (platform-fixed 8s), not the
    # requested duration/resolution.
    assert data["duration"] == 8.042667
    assert data["duration_verified"] is True
    assert data["resolution"] == "720p"
    assert data["resolution_verified"] is True
    assert data["audio_verified"] is True
    assert session.inputs == ["slow push in"]  # prompt verbatim on video path too
    assert session.selector_files == [["/exchange/uploads/start.png"]]
    assert "Frames" in session.clicked_names
    assert (tmp_path / "vid.mp4").read_bytes()[4:8] == b"ftyp"


async def test_video_no_audio_track_fails_with_charged_anchor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = FakeSession()
    _setup_video_success(session)
    monkeypatch.setattr(flow_mod, "_download_file", _fake_mp4_download)
    monkeypatch.setattr(
        flow_mod, "_probe_video", lambda path: {**_PROBE_OK, "has_audio": False}
    )
    ctx = _ctx(session, "video")
    with pytest.raises(SiteError) as exc:
        await _handler("video")(ctx, _video_happy_params(tmp_path))
    assert exc.value.code == "verification_failed"
    assert exc.value.details["charge_status"] == "charged"
    assert exc.value.details["asset_id"] == "VIDTOK9"


async def test_wait_new_tile_outcomes() -> None:
    # Timeout with no new media -> submitted_outcome_unknown, never retry.
    session = FakeSession()
    session.tile_queue = [[]]
    ctx = _ctx(session, "video")
    with pytest.raises(SiteError) as exc:
        await _wait_new_tile(ctx, 0, timeout=0.5, kind="video")
    assert exc.value.code == "submitted_outcome_unknown"
    assert exc.value.details["charge_status"] == "unknown"

    # Risk signal in page body.
    session2 = FakeSession()
    session2.tile_queue = [[]]
    session2.body = "Please complete the captcha; unusual traffic detected"
    ctx2 = _ctx(session2, "video")
    with pytest.raises(SiteError) as exc2:
        await _wait_new_tile(ctx2, 0, timeout=5.0, kind="video")
    assert exc2.value.code == "risk_rejected"

    # Safety signal in page body.
    session3 = FakeSession()
    session3.tile_queue = [[]]
    session3.body = "Content blocked: safety policy violation"
    ctx3 = _ctx(session3, "video")
    with pytest.raises(SiteError) as exc3:
        await _wait_new_tile(ctx3, 0, timeout=5.0, kind="video")
    assert exc3.value.code == "safety_rejected"
    assert exc3.value.details["charge_status"] == "not_charged"


# ----------------------------------------------------------------------
# Download / find / projects
# ----------------------------------------------------------------------


async def test_download_normalizes_suffixed_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = FakeSession()
    session.nodes = [_node("host0", "none", "", tag="FLOW-VIDEO-TILE")]
    session.viewer_video_src = "https://flow-content.google/video/uuid-2?Expires=1&Signature=y"
    session.tile_queue = [
        [
            {
                "kind": "video",
                "id": "",
                "text": "play_circle",
                "src": "https://flow.google.com/asb/VIDTOK9=s512-rw",
                "poster": "",
            }
        ]
    ]

    def _fake_download(url: str, dest: Path) -> int:
        payload = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 32
        dest.write_bytes(payload)
        return len(payload)

    monkeypatch.setattr(flow_mod, "_download_file", _fake_download)
    ctx = _ctx(session, "download")
    data = await _handler("download")(
        ctx,
        {
            "asset_id": "VIDTOK9=s512-rw",
            "project": "proj-1",
            "out": str(tmp_path / "v.mp4"),
        },
    )
    assert data["asset_id"] == "VIDTOK9"
    assert data["charge_status"] == "not_charged"
    assert (tmp_path / "v.mp4").read_bytes()[4:8] == b"ftyp"


async def test_assets_find_matches_suffixed_id() -> None:
    session = FakeSession()
    session.tile_queue = [
        [
            {
                "kind": "image",
                "id": "",
                "text": "Red cube",
                "src": "https://flow.google.com/asb/TOK77=s512-rw",
                "poster": "",
            }
        ]
    ]
    ctx = _ctx(session, "assets-find")
    data = await _handler("assets-find")(
        ctx, {"asset_id": "TOK77=s512-rw", "project": "proj-1"}
    )
    assert len(data["items"]) == 1
    assert data["items"][0]["id"] == "TOK77"


async def test_assets_delete_via_viewer_menu() -> None:
    session = FakeSession()
    session.nodes = [
        _node("host0", "none", "", tag="FLOW-IMAGE-TILE"),
        _node("more", "button", "More options"),
        _node("del", "button", "Delete"),
    ]
    row = _fresh_image_row()
    session.tile_queue = [[row], []]
    ctx = _ctx(session, "assets-delete", confirm=True)
    data = await _handler("assets-delete")(ctx, {"asset_id": "TOKIMG123", "project": "proj-1"})
    assert data["deleted"] is True
    assert data["asset_id"] == "TOKIMG123"
    assert data["charge_status"] == "not_charged"
    assert "More options" in session.clicked_names
    assert "Delete" in session.clicked_names


async def test_projects_delete_handler_reports_count_without_confirm() -> None:
    session = FakeSession()
    session.tile_queue = [[_fresh_image_row(), _fresh_image_row()]]
    ctx = _ctx(session, "projects-delete", confirm=False)
    with pytest.raises(SiteError) as exc:
        await _handler("projects-delete")(ctx, {"project": "proj-1"})
    assert exc.value.code == "confirmation_required"
    assert exc.value.details["asset_count"] == 2
    assert exc.value.details["project_id"] == "proj-1"


async def test_projects_set_and_get_default() -> None:
    session = FakeSession()
    session.project_rows = [
        {"id": "proj-1", "name": "One", "url": "https://flow.google.com/project/proj-1", "card_text": ""},
    ]
    config = FakeConfig()
    set_ctx = _ctx(session, "projects-set-default", config=config)
    data = await _handler("projects-set-default")(set_ctx, {"project": "proj-1"})
    assert data == {"default_project": "proj-1"}
    assert config.get_value("flow", "default_project") == "proj-1"

    get_ctx = _ctx(session, "projects-get-default", config=config)
    assert await _handler("projects-get-default")(get_ctx, {}) == {"default_project": "proj-1"}

    with pytest.raises(SiteError) as exc:
        await _handler("projects-set-default")(set_ctx, {"project": "missing"})
    assert exc.value.code == "invalid_params"


async def test_status_and_balance() -> None:
    session = FakeSession()
    session.body = "Welcome to Flow"
    ctx = _ctx(session, "status")
    status = await _handler("status")(ctx, {})
    assert status["logged_in"] is False

    session.logged_in = True
    status2 = await _handler("status")(_ctx(session, "status"), {})
    assert status2["logged_in"] is True

    bal_ctx = _ctx(session, "balance")
    balance = await _handler("balance")(bal_ctx, {})
    assert balance == {"balance": None, "available": False}

    session.body = "You have 1,234 credits remaining"
    balance2 = await _handler("balance")(_ctx(session, "balance"), {})
    assert balance2 == {"balance": 1234, "available": True}


# ----------------------------------------------------------------------
# Projects CRUD / assets / secondary capabilities (review round 1)
# ----------------------------------------------------------------------


def _project_rows() -> list[dict]:
    return [
        {"id": "proj-1", "name": "One", "url": "https://flow.google.com/project/proj-1", "card_text": ""},
        {"id": "proj-2", "name": "Two", "url": "https://flow.google.com/project/proj-2", "card_text": ""},
    ]


async def test_projects_list_and_items() -> None:
    session = FakeSession()
    session.project_rows = _project_rows()
    listed = await _handler("projects-list")(_ctx(session, "projects-list"), {})
    assert [p["id"] for p in listed["projects"]] == ["proj-1", "proj-2"]
    assert listed["projects"][0]["name"] == "One"

    session.tile_queue = [[_fresh_image_row(), _fresh_image_row()]]
    items = await _handler("projects-items")(
        _ctx(session, "projects-items"), {"project": "proj-1"}
    )
    assert items["project_id"] == "proj-1"
    assert len(items["items"]) == 2
    assert items["items"][0]["id"] == "TOKIMG123"


async def test_projects_create_lands_on_project_page() -> None:
    session = FakeSession()
    session.nodes = [_node("np-btn", "button", "New project")]
    data = await _handler("projects-create")(
        _ctx(session, "projects-create", confirm=True), {"name": "Fresh One"}
    )
    assert data["project_id"] == "created-123"
    assert data["name"] == "Fresh One"
    assert session.inputs == ["Fresh One"]


async def test_projects_rename_via_card_edit() -> None:
    session = FakeSession()
    session.project_rows = _project_rows()
    session.nodes = [
        _node("a1", "link", "Open project", tag="a", attrs={"href": "/project/proj-1"}),
        _node("edit1", "button", "Edit project title"),
        _node("a2", "link", "Open project", tag="a", attrs={"href": "/project/proj-2"}),
    ]
    data = await _handler("projects-rename")(
        _ctx(session, "projects-rename", confirm=True),
        {"project": "proj-1", "new_name": "Renamed One"},
    )
    assert data == {"project_id": "proj-1", "name": "Renamed One"}
    assert session.inputs == ["Renamed One"]


async def test_projects_delete_confirm_success_path() -> None:
    session = FakeSession()
    session.project_rows = _project_rows()
    session.nodes = [
        _node("a1", "link", "Open project", tag="a", attrs={"href": "/project/proj-1"}),
        _node("card-del", "button", "Delete project"),
    ]
    session.tile_queue = [[_fresh_image_row()]]
    data = await _handler("projects-delete")(
        _ctx(session, "projects-delete", confirm=True), {"project": "proj-1"}
    )
    assert data["deleted"] is True
    assert data["asset_count"] == 1
    assert [r["id"] for r in session.project_rows] == ["proj-2"]


async def test_assets_list_returns_tiles() -> None:
    session = FakeSession()
    session.tile_queue = [[_fresh_image_row()]]
    data = await _handler("assets-list")(_ctx(session, "assets-list"), {"project": "proj-1"})
    assert data["project_id"] == "proj-1"
    assert [i["id"] for i in data["items"]] == ["TOKIMG123"]


async def test_upscale_success_and_not_found(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = FakeSession()
    session.nodes = [_node("host0", "none", "", tag="FLOW-VIDEO-TILE")]
    row = {
        "kind": "video",
        "id": "",
        "text": "play_circle",
        "src": "https://flow.google.com/asb/VIDTOK9",
        "poster": "",
    }
    session.tile_queue = [[row]]
    ctx = _ctx(session, "upscale", confirm=True)
    with pytest.raises(SiteError) as exc:
        await _handler("upscale")(
            ctx,
            {"asset_id": "missing", "project": "proj-1", "out": str(tmp_path / "u.mp4")},
        )
    assert exc.value.code == "target_not_found"

    control = FakeControl()
    control.pull_bytes = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64
    control.artifacts_queue = [
        {"items": []},
        {"items": []},
        {"items": [{"name": "clip_1080p.mp4", "direction": "download"}]},
    ]
    monkeypatch.setattr(
        flow_mod,
        "_probe_video",
        lambda path: {
            "has_audio": True,
            "width": 1080,
            "height": 1920,
            "short_side": 1080,
            "duration": 8.04,
        },
    )
    ctx2 = _ctx(session, "upscale", control=control, confirm=True)
    data = await _handler("upscale")(
        ctx2,
        {"asset_id": "VIDTOK9", "project": "proj-1", "out": str(tmp_path / "u.mp4")},
    )
    assert data["asset_id"] == "VIDTOK9"
    assert data["charge_status"] == "charged"
    assert data["resolution"] == {"width": 1080, "height": 1920, "short_side": 1080}
    assert data["resolution_verified"] is True
    assert "1080p Upscaled" in session.clicked_names


async def test_characters_list_and_unsupported_branches() -> None:
    # Unsupported: no Characters entry in the sidebar.
    session = FakeSession()
    session.nodes = [_node("x", "button", "Home")]
    ctx = _ctx(session, "characters-list")
    with pytest.raises(SiteError) as exc:
        await _handler("characters-list")(ctx, {"project": "proj-1"})
    assert exc.value.code == "unsupported_capability"
    assert exc.value.details["charge_status"] == "not_charged"

    # Success: entry present, rows extracted.
    session2 = FakeSession()
    session2.nodes = [_node("chars", "button", "Characters")]
    session2.character_rows = [{"name": "Hero", "src": "https://img/hero.jpg"}]
    data = await _handler("characters-list")(
        _ctx(session2, "characters-list"), {"project": "proj-1"}
    )
    assert data["characters"] == [{"name": "Hero", "src": "https://img/hero.jpg"}]

    # Create entry missing -> unsupported_capability (never fake success).
    session3 = FakeSession()
    session3.nodes = [_node("chars", "button", "Characters")]
    with pytest.raises(SiteError) as exc3:
        await _handler("characters-create")(
            _ctx(session3, "characters-create", confirm=True),
            {"name": "Hero", "project": "proj-1"},
        )
    assert exc3.value.code == "unsupported_capability"

    # Delete of an unknown character -> target_not_found.
    session4 = FakeSession()
    session4.nodes = [_node("chars", "button", "Characters")]
    session4.character_rows = []
    with pytest.raises(SiteError) as exc4:
        await _handler("characters-delete")(
            _ctx(session4, "characters-delete", confirm=True),
            {"name": "Ghost", "project": "proj-1"},
        )
    assert exc4.value.code == "target_not_found"


async def test_video_extend_unsupported_without_option() -> None:
    session = FakeSession()
    session.nodes = [_node("host0", "none", "", tag="FLOW-VIDEO-TILE")]
    row = {
        "kind": "video",
        "id": "",
        "text": "play_circle",
        "src": "https://flow.google.com/asb/VIDTOK9",
        "poster": "",
    }
    session.tile_queue = [[row]]
    ctx = _ctx(session, "video-extend", confirm=True)
    with pytest.raises(SiteError) as exc:
        await _handler("video-extend")(
            ctx,
            {
                "asset_id": "VIDTOK9",
                "prompt": "continue",
                "duration": 5,
                "project": "proj-1",
                "out": "o.mp4",
            },
        )
    assert exc.value.code == "unsupported_capability"
    assert exc.value.details["charge_status"] == "not_charged"


async def test_video_extend_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = FakeSession()
    session.nodes = [
        _node("host0", "none", "", tag="FLOW-VIDEO-TILE"),
        _node("more", "button", "More options"),
        _node("prompt", "textbox", "What do you want to create?", tag="div"),
        _node("gen", "button", "Start generation", tag="FLOW-GENERATE-ICON-BUTTON"),
    ]
    session.viewer_video_src = "https://flow-content.google/video/uuid-3?Expires=1&Signature=z"
    old_row = {
        "kind": "video",
        "id": "",
        "text": "play_circle",
        "src": "https://flow.google.com/asb/VIDTOK9",
        "poster": "",
    }
    fresh = {
        "kind": "video",
        "id": "",
        "text": "play_circle",
        "src": "https://flow.google.com/asb/VIDTOK10",
        "poster": "",
    }
    session.tile_queue = [[old_row], [], [fresh], [fresh]]
    monkeypatch.setattr(flow_mod, "_download_file", _fake_mp4_download)
    monkeypatch.setattr(flow_mod, "_probe_video", lambda path: dict(_PROBE_OK))
    data = await _handler("video-extend")(
        _ctx(session, "video-extend", confirm=True),
        {
            "asset_id": "VIDTOK9",
            "prompt": "continue the push in",
            "duration": 5,
            "project": "proj-1",
            "out": str(tmp_path / "ext.mp4"),
        },
    )
    assert data["asset_id"] == "VIDTOK10"
    assert data["charge_status"] == "charged"
    assert data["duration"] == 8.042667
    assert data["duration_verified"] is True
    assert "Extend" in session.clicked_names


async def test_video_refs_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = FakeSession()
    _video_composer(session)
    session.nodes.append(_node("add-ing", "button", "Add ingredients to the prompt box"))
    session.viewer_video_src = "https://flow-content.google/video/uuid-4?Expires=1&Signature=w"
    fresh = {
        "kind": "video",
        "id": "",
        "text": "play_circle",
        "src": "https://flow.google.com/asb/VIDTOK11",
        "poster": "",
    }
    session.tile_queue = [[], [fresh], [fresh]]
    monkeypatch.setattr(flow_mod, "_download_file", _fake_mp4_download)
    monkeypatch.setattr(flow_mod, "_probe_video", lambda path: dict(_PROBE_OK))
    control = FakeControl()
    data = await _handler("video-refs")(
        _ctx(session, "video-refs", control=control, confirm=True),
        {
            "prompt": "cube dance",
            "model": "Veo 3.1",
            "aspect": "9:16",
            "ref_image": ["ref.png"],
            "project": "proj-1",
            "out": str(tmp_path / "refs.mp4"),
        },
    )
    assert data["asset_id"] == "VIDTOK11"
    assert data["charge_status"] == "charged"
    assert data["audio_verified"] is True
    assert session.selector_files == [["/exchange/uploads/ref.png"]]


async def test_recovery_find_then_download_without_regeneration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = FakeSession()
    session.nodes = [_node("host0", "none", "", tag="FLOW-VIDEO-TILE")]
    session.viewer_video_src = "https://flow-content.google/video/uuid-5?Expires=1&Signature=v"
    session.tile_queue = [
        [
            {
                "kind": "video",
                "id": "",
                "text": "play_circle",
                "src": "https://flow.google.com/asb/VIDTOK9=s512-rw",
                "poster": "",
            }
        ]
    ]
    monkeypatch.setattr(flow_mod, "_download_file", _fake_mp4_download)

    found = await _handler("assets-find")(
        _ctx(session, "assets-find"),
        {"asset_id": "VIDTOK9=s512-rw", "project": "proj-1"},
    )
    assert len(found["items"]) == 1
    recovered_id = found["items"][0]["id"]

    session.clicked_names.clear()
    data = await _handler("download")(
        _ctx(session, "download"),
        {
            "asset_id": recovered_id,
            "project": "proj-1",
            "out": str(tmp_path / "recovered.mp4"),
        },
    )
    assert data["charge_status"] == "not_charged"
    # Recovery chain never submits a new generation.
    assert "Start generation" not in session.clicked_names
    assert (tmp_path / "recovered.mp4").read_bytes()[4:8] == b"ftyp"


async def test_models_handler_enumerates_both_families() -> None:
    session = FakeSession()
    _video_composer(session)  # starts in image mode
    session.project_rows = _project_rows()
    # No --project and no configured default: falls back to first project.
    data = await _handler("models")(_ctx(session, "models"), {})
    by_type = {}
    for model in data["models"]:
        by_type.setdefault(model["type"], []).append(model)
    assert {m["name"] for m in by_type["image"]} == {
        "\U0001f34c Nano Banana Pro Leaving Dec 22",
        "\U0001f34c Nano Banana 3",
    }
    assert {m["name"] for m in by_type["video"]} == {
        "Omni 1.2 Flash",
        "Veo 3.1 - Lite",
        "Veo 3.1 - Lite [Lower Priority]",
    }
    assert all(m["aspects"] == ["16:9", "9:16"] for m in data["models"])
    assert by_type["image"][0]["deprecated"] is True


async def test_video_probe_unavailable_receipt_nulls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = FakeSession()
    _setup_video_success(session)
    monkeypatch.setattr(flow_mod, "_download_file", _fake_mp4_download)
    monkeypatch.setattr(
        flow_mod,
        "_probe_video",
        lambda path: {
            "has_audio": None,
            "width": 0,
            "height": 0,
            "short_side": 0,
            "duration": 0.0,
        },
    )
    data = await _handler("video")(
        _ctx(session, "video"), _video_happy_params(tmp_path)
    )
    # Unprobed fields are explicit nulls, never requested values.
    assert data["duration"] is None
    assert data["duration_verified"] is False
    assert data["resolution"] is None
    assert data["resolution_verified"] is False
    assert data["audio_verified"] is None


def _upscale_fake() -> tuple[FakeSession, FakeControl]:
    session = FakeSession()
    session.nodes = [_node("host0", "none", "", tag="FLOW-VIDEO-TILE")]
    session.tile_queue = [
        [
            {
                "kind": "video",
                "id": "",
                "text": "play_circle",
                "src": "https://flow.google.com/asb/VIDTOK9",
                "poster": "",
            }
        ]
    ]
    control = FakeControl()
    control.pull_bytes = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64
    control.artifacts_queue = [
        {"items": []},
        {"items": []},
        {"items": [{"name": "clip_1080p.mp4", "direction": "download"}]},
    ]
    return session, control


async def test_upscale_short_side_below_1080_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session, control = _upscale_fake()
    monkeypatch.setattr(
        flow_mod,
        "_probe_video",
        lambda path: {
            "has_audio": True,
            "width": 720,
            "height": 1280,
            "short_side": 720,
            "duration": 8.04,
        },
    )
    with pytest.raises(SiteError) as exc:
        await _handler("upscale")(
            _ctx(session, "upscale", control=control, confirm=True),
            {"asset_id": "VIDTOK9", "project": "proj-1", "out": str(tmp_path / "u.mp4")},
        )
    assert exc.value.code == "verification_failed"
    assert exc.value.details["charge_status"] == "charged"
    assert exc.value.details["short_side"] == 720


async def test_upscale_probe_unavailable_is_unverified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session, control = _upscale_fake()
    monkeypatch.setattr(
        flow_mod,
        "_probe_video",
        lambda path: {
            "has_audio": None,
            "width": 0,
            "height": 0,
            "short_side": 0,
            "duration": 0.0,
        },
    )
    data = await _handler("upscale")(
        _ctx(session, "upscale", control=control, confirm=True),
        {"asset_id": "VIDTOK9", "project": "proj-1", "out": str(tmp_path / "u.mp4")},
    )
    assert data["charge_status"] == "unknown"
    assert data["resolution"] is None
    assert data["resolution_verified"] is False


async def test_download_rejects_non_media_bytes(tmp_path: Path) -> None:
    session = FakeSession()
    session.nodes = [_node("host0", "none", "", tag="FLOW-IMAGE-TILE")]
    session.tile_queue = [[_fresh_image_row()]]
    control = FakeControl()
    control.pull_bytes = b"<html>please sign in to continue</html>"
    control.artifacts_queue = [
        {"items": []},
        {"items": [{"name": "Red_cube.jpg", "direction": "download"}]},
    ]
    ctx = _ctx(session, "download", control=control)
    out = tmp_path / "o.jpg"
    with pytest.raises(SiteError) as exc:
        await _handler("download")(
            ctx, {"asset_id": "TOKIMG123", "project": "proj-1", "out": str(out)}
        )
    assert exc.value.code == "transient_error"
    assert exc.value.details["charge_status"] == "not_charged"
    assert not out.exists()


def test_download_file_host_allowlist(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="allowlist"):
        flow_mod._download_file("https://example.com/x.mp4", tmp_path / "x.mp4")
    with pytest.raises(ValueError, match="allowlist"):
        flow_mod._download_file("https://127.0.0.1/x.mp4", tmp_path / "x.mp4")


async def test_characters_create_verified_in_list() -> None:
    session = FakeSession()
    session.nodes = [
        _node("chars", "button", "Characters"),
        _node("create-entry", "button", "Create character"),
    ]
    data = await _handler("characters-create")(
        _ctx(session, "characters-create", confirm=True),
        {"name": "Hero", "project": "proj-1"},
    )
    assert data["state"] == "created"
    assert data["name"] == "Hero"
    assert session.inputs == ["Hero"]


async def test_characters_delete_anchored_and_verified() -> None:
    session = FakeSession()
    session.nodes = [
        _node("chars", "button", "Characters"),
        _node("del-char", "button", "Delete"),
    ]
    session.character_rows = [{"name": "Hero", "src": "https://img/hero.jpg"}]
    data = await _handler("characters-delete")(
        _ctx(session, "characters-delete", confirm=True),
        {"name": "Hero", "project": "proj-1"},
    )
    assert data["deleted"] is True
    assert session.character_rows == []


# ----------------------------------------------------------------------
# Live-hardened fixes (native CDP file chooser, virtual scroll, x1 lock,
# in-session 1080p upscale, lazy tile hydration, unusual activity risk)
# ----------------------------------------------------------------------


def test_classify_flow_error_unusual_activity() -> None:
    msg = (
        "We noticed some unusual activity. Note that browser extensions that "
        "modify the page may cause issues."
    )
    assert classify_flow_error(msg) == "risk_rejected"


async def test_executor_session_file_chooser_interception() -> None:
    from cbrowser.agent_executor.session import ExecutorSession

    sent: list[tuple[str, dict, str | None]] = []

    class _StubCdp:
        async def send(
            self,
            method: str,
            params: dict | None = None,
            *,
            session_id: str | None = None,
            timeout: float = 30.0,
        ) -> dict:
            sent.append((method, dict(params or {}), session_id))
            return {}

    sess = ExecutorSession("ws://127.0.0.1:1", "tok", "prf_1", "rt-1")
    sess._client = _StubCdp()  # type: ignore[assignment]
    sess._target_sessions["t-1"] = "s-1"
    sess._session_targets["s-1"] = "t-1"

    await sess.set_intercept_file_chooser("t-1", True)
    sess._handle_event(
        {
            "method": "Page.fileChooserOpened",
            "sessionId": "s-1",
            "params": {"frameId": "f-1", "mode": "selectSingle", "backendNodeId": 42},
        }
    )
    evt = await sess.wait_file_chooser("t-1", timeout=2.0)
    assert evt["backendNodeId"] == 42
    assert evt["mode"] == "selectSingle"

    await sess.set_input_files_by_backend_id("t-1", 42, ["/exchange/uploads/start.jpg"])
    await sess.set_intercept_file_chooser("t-1", False)

    assert sent == [
        ("Page.setInterceptFileChooserDialog", {"enabled": True}, "s-1"),
        (
            "DOM.setFileInputFiles",
            {"backendNodeId": 42, "files": ["/exchange/uploads/start.jpg"]},
            "s-1",
        ),
        ("Page.setInterceptFileChooserDialog", {"enabled": False}, "s-1"),
    ]


async def test_select_aspect_state_aware_menuitemradio_and_x1_lock() -> None:
    class _AspectSession(FakeSession):
        def __init__(self) -> None:
            super().__init__()
            self.aspect_current = "9:16"
            self.x1_checked = False
            self.settings_label = "Nano Banana 3\ncrop_9_16\nx2"
            self.nodes = [
                _node("trig", "button", "Settings trigger"),
                _node("r-img", "radio", "Image"),
                _node("r-vid", "radio", "Video"),
                _node("asp-btn", "button", "Aspect ratio: 9:16"),
                _node("r-x1", "radio", "x1"),
                _node("r-x2", "radio", "x2"),
            ]

        async def click(self, target_id: str, ref: str) -> dict:
            node = next((n for n in self.nodes if n.get("ref") == ref), None)
            name = str(node.get("name", "")) if node else ""
            res = await super().click(target_id, ref)
            if name.startswith("Aspect ratio:"):
                self._add(_node("mi-16-9", "menuitemradio", "16:9 Widescreen"))
                self._add(_node("mi-9-16", "menuitemradio", "9:16 Stories"))
            elif name == "16:9 Widescreen":
                self.aspect_current = "16:9"
                self.settings_label = "Nano Banana 3\ncrop_16_9\nx2"
                self.nodes = [
                    n for n in self.nodes if n.get("role") != "menuitemradio"
                ]
                for n in self.nodes:
                    if n["ref"] == "asp-btn":
                        n["name"] = "Aspect ratio: 16:9"
            elif name == "x1":
                self.x1_checked = True
            return res

        async def extract(self, target_id: str, expression: str) -> dict:
            if "=== 'x1'" in expression:
                return {"value": self.x1_checked}
            return await super().extract(target_id, expression)

    session = _AspectSession()
    ctx = _ctx(session, "image")
    await flow_mod._select_aspect(ctx, "16:9")

    # Must NOT blindly click Settings trigger when panel is already open.
    assert "Settings trigger" not in session.clicked_names
    assert "Aspect ratio: 9:16" in session.clicked_names
    assert "16:9 Widescreen" in session.clicked_names
    assert "x1" in session.clicked_names
    assert session.x1_checked is True


async def test_wait_new_tile_virtual_scroll_baseline_ids_and_skips_uploads() -> None:
    session = FakeSession()
    old_a = {"kind": "image", "id": "", "src": "https://flow.google.com/asb/OLD1=s512-rw", "poster": "", "hasReuse": True, "isUpload": False}
    old_b = {"kind": "image", "id": "", "src": "https://flow.google.com/asb/OLD2=s512-rw", "poster": "", "hasReuse": True, "isUpload": False}
    uploaded_ref = {"kind": "image", "id": "", "src": "https://flow.google.com/asb/UPREF1=s512-rw", "poster": "", "hasReuse": False, "isUpload": True}
    generated = {"kind": "image", "id": "", "src": "https://flow.google.com/asb/NEWGEN1=s512-rw", "poster": "", "hasReuse": True, "isUpload": False}
    # Virtual scroll caps DOM tile list at 3 items even after new items prepend.
    after_frame = [uploaded_ref, generated, old_a]
    session.tile_queue = [after_frame, after_frame]
    ctx = _ctx(session, "image")
    tile = await _wait_new_tile(
        ctx,
        baseline=3,
        baseline_ids={"OLD1", "OLD2", "OLD3"},
        timeout=5.0,
        kind="image",
    )
    assert tile["id"] == "NEWGEN1"
    assert tile["_index"] == 1


class _FileChooserFakeSession(FakeSession):
    """FakeSession exposing native CDP file-chooser interception."""

    def __init__(self, *, attach_after_reopen: bool) -> None:
        super().__init__()
        self.attach_after_reopen = attach_after_reopen
        self.intercept_calls: list[bool] = []
        self.backend_uploads: list[tuple[int, list[str]]] = []
        self.prompt_box_imgs = 0
        self.reopened = False
        self.start_clicks = 0

    async def set_intercept_file_chooser(self, target_id: str, enabled: bool) -> dict:
        self.intercept_calls.append(enabled)
        return {"enabled": enabled}

    async def wait_file_chooser(self, target_id: str, *, timeout: float | None = None) -> dict:
        return {"frameId": "f-1", "mode": "selectSingle", "backendNodeId": 77}

    async def set_input_files_by_backend_id(
        self, target_id: str, backend_node_id: int, files: list[str]
    ) -> dict:
        self.backend_uploads.append((backend_node_id, list(files)))
        return {}

    async def click(self, target_id: str, ref: str) -> dict:
        node = next((n for n in self.nodes if n.get("ref") == ref), None)
        if node and node.get("name") == "Start":
            self.start_clicks += 1
            if self.start_clicks >= 2:
                self.reopened = True
        return await super().click(target_id, ref)

    async def extract(self, target_id: str, expression: str) -> dict:
        if "FLOW-PROMPT-BOX" in expression:
            return {"value": self.prompt_box_imgs}
        if "uploaded_in_grid_stale_picker" in expression:
            if not self.attach_after_reopen:
                return {"value": {"state": "uploading"}}
            if not self.reopened:
                return {"value": {"state": "uploaded_in_grid_stale_picker"}}
            self.prompt_box_imgs = 1
            return {"value": {"state": "clicked"}}
        if "cdk-overlay-backdrop" in expression:
            return {"value": False}
        return await super().extract(target_id, expression)


async def test_upload_frame_file_chooser_refuses_silent_t2v(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _FileChooserFakeSession(attach_after_reopen=False)
    session.nodes = [_node("slot-start", "button", "Start")]
    ctx = _ctx(session, "video")

    async def _fast_wait(*args: Any, **kwargs: Any) -> bool:
        return False

    monkeypatch.setattr(flow_mod, "_wait_and_attach_uploads", _fast_wait)
    with pytest.raises(SiteError) as exc:
        await flow_mod._upload_frame(ctx, "start.jpg", "Start")
    assert exc.value.code == "transient_error"
    assert exc.value.details["charge_status"] == "not_charged"
    assert "refusing silent t2v" in exc.value.message
    assert session.intercept_calls == [True, False]
    assert len(session.backend_uploads) == 1 and session.backend_uploads[0][0] == 77


async def test_upload_frame_file_chooser_attaches_after_stale_picker_reopen() -> None:
    session = _FileChooserFakeSession(attach_after_reopen=True)
    session.nodes = [_node("slot-start", "button", "Start")]
    ctx = _ctx(session, "video")
    sandbox_path = await flow_mod._upload_frame(ctx, "start.jpg", "Start")
    assert sandbox_path.startswith("/exchange/uploads/u_") and sandbox_path.endswith("_start.jpg")
    assert session.intercept_calls == [True, False]
    assert len(session.backend_uploads) == 1 and session.backend_uploads[0][0] == 77
    assert session.start_clicks == 2  # reopened stale picker once
    assert session.prompt_box_imgs == 1


async def test_video_in_session_upscale_1080p_retries_after_720p_miss(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = FakeSession()
    _setup_video_success(session)
    control = FakeControl()
    control.pull_bytes = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64
    control.artifacts_queue = [
        {"items": []},
        {"items": [{"name": "clip_720.mp4", "direction": "download"}]},
        {"items": [{"name": "clip_720.mp4", "direction": "download"}]},
        {
            "items": [
                {"name": "clip_720.mp4", "direction": "download"},
                {"name": "clip_1080.mp4", "direction": "download"},
            ]
        },
    ]
    probes = [
        {"has_audio": True, "width": 720, "height": 1280, "short_side": 720, "duration": 8.0},
        {"has_audio": True, "width": 1080, "height": 1920, "short_side": 1080, "duration": 8.0},
        {"has_audio": True, "width": 1080, "height": 1920, "short_side": 1080, "duration": 8.0},
    ]
    monkeypatch.setattr(flow_mod, "_probe_video", lambda path: probes.pop(0) if len(probes) > 1 else probes[0])
    ctx = _ctx(session, "video", control=control)
    params = {**_video_happy_params(tmp_path), "upscale_1080p": True}
    data = await _handler("video")(ctx, params)
    assert data["resolution"] == "1080p"
    assert data["width"] == 1080 and data["height"] == 1920
    assert data["resolution_verified"] is True
    assert control.pulled == ["clip_720.mp4", "clip_1080.mp4"]


async def test_download_and_upscale_wait_for_lazy_tile_hydration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    video_row = {
        "kind": "video",
        "id": "",
        "text": "play_circle",
        "src": "https://flow.google.com/asb/VIDLAZY9",
        "poster": "",
    }
    session = FakeSession()
    session.nodes = [_node("host0", "none", "", tag="FLOW-VIDEO-TILE")]
    session.viewer_video_src = "https://flow-content.google/video/uuid-lazy?Expires=1&Signature=a"
    session.tile_queue = [[], [], [video_row]]
    monkeypatch.setattr(flow_mod, "_download_file", _fake_mp4_download)
    dl = await _handler("download")(
        _ctx(session, "download"),
        {"asset_id": "VIDLAZY9", "project": "proj-1", "out": str(tmp_path / "dl.mp4")},
    )
    assert dl["asset_id"] == "VIDLAZY9"
    assert (tmp_path / "dl.mp4").read_bytes()[4:8] == b"ftyp"

    session2, control2 = _upscale_fake()
    session2.tile_queue = [[], [], [video_row]]
    monkeypatch.setattr(
        flow_mod,
        "_probe_video",
        lambda path: {
            "has_audio": True,
            "width": 1080,
            "height": 1920,
            "short_side": 1080,
            "duration": 8.0,
        },
    )
    up = await _handler("upscale")(
        _ctx(session2, "upscale", control=control2, confirm=True),
        {"asset_id": "VIDLAZY9", "project": "proj-1", "out": str(tmp_path / "up.mp4")},
    )
    assert up["asset_id"] == "VIDLAZY9"
    assert up["resolution_verified"] is True


async def test_select_aspect_reopens_panel_when_model_select_closes_it() -> None:
    class _PanelAutoCloseSession(FakeSession):
        def __init__(self) -> None:
            super().__init__()
            self.panel_open = False
            self.settings_label = "Nano Banana 3\ncrop_16_9\nx1"
            # Panel starts closed right after model dropdown closed it.
            self.nodes = [_node("trig", "button", "Settings trigger")]

        async def click(self, target_id: str, ref: str) -> dict:
            node = next((n for n in self.nodes if n.get("ref") == ref), None)
            name = str(node.get("name", "")) if node else ""
            res = await super().click(target_id, ref)
            if name == "Settings trigger":
                self.panel_open = not self.panel_open
                if self.panel_open:
                    self._add(_node("r-img", "radio", "Image"))
                    self._add(_node("r-vid", "radio", "Video"))
                    self._add(_node("asp-btn", "button", "Aspect ratio: 16:9"))
                    self._add(_node("r-x1", "radio", "x1"))
            elif name.startswith("Aspect ratio:"):
                self._add(_node("mi-9-16", "menuitemradio", "9:16 Stories"))
            elif name == "9:16 Stories":
                self.settings_label = "Nano Banana 3\ncrop_9_16\nx1"
                self.nodes = [n for n in self.nodes if n.get("role") != "menuitemradio"]
            return res

        async def extract(self, target_id: str, expression: str) -> dict:
            if "=== 'x1'" in expression:
                return {"value": True}
            return await super().extract(target_id, expression)

    session = _PanelAutoCloseSession()
    await flow_mod._select_aspect(_ctx(session, "image"), "9:16")
    assert "Settings trigger" in session.clicked_names
    assert "9:16 Stories" in session.clicked_names


async def test_image_download_falls_back_to_full_res_s0_fetch_on_viewer_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import base64

    fetched_urls: list[str] = []
    jpeg_bytes = b"\xff\xd8\xff\xe0\x00\x10JFIF" + b"\x00" * 32

    class _FetchSession(FakeSession):
        async def extract(self, target_id: str, expression: str) -> dict:
            if "await fetch(" in expression:
                fetched_urls.append(expression)
                return {"value": base64.b64encode(jpeg_bytes).decode("ascii")}
            return await super().extract(target_id, expression)

    async def _timeout_viewer(*args: Any, **kwargs: Any) -> dict:
        raise SiteError(
            "transient_error",
            "viewer download did not land in /exchange/downloads",
            details={"charge_status": "unknown"},
        )

    monkeypatch.setattr(flow_mod, "_download_via_viewer", _timeout_viewer)
    session = _FetchSession()
    ctx = _ctx(session, "image")
    out = tmp_path / "fallback.jpg"
    tile = {
        "id": "TOKFB1",
        "kind": "image",
        "src": "https://flow.google.com/asb/TOKFB1=s512-rw",
        "poster": "",
        "_index": 0,
    }
    res = await flow_mod._download_tile(ctx, tile, str(out))
    assert out.read_bytes() == jpeg_bytes
    assert res["bytes"] == len(jpeg_bytes)
    assert fetched_urls and "=s0" in fetched_urls[0]


async def test_wait_and_attach_uploads_periodically_reopens_stale_uploading_picker() -> None:
    """When Flow keeps a stale Uploading row and flow-image-tile lacks the filename, periodic reopen still attaches."""

    class _PeriodicRefreshSession(_FileChooserFakeSession):
        def __init__(self) -> None:
            super().__init__(attach_after_reopen=True)
            self.add_clicks = 0

        async def click(self, target_id: str, ref: str) -> dict:
            node = next((n for n in self.nodes if n.get("ref") == ref), None)
            if node and "Add ingredients" in str(node.get("name", "")):
                self.add_clicks += 1
            return await super().click(target_id, ref)

        async def extract(self, target_id: str, expression: str) -> dict:
            if "FLOW-PROMPT-BOX" in expression:
                return {"value": self.prompt_box_imgs}
            if "uploaded_in_grid_stale_picker" in expression:
                # Never reports uploaded_in_grid_stale_picker; only becomes ready after periodic picker reopen.
                if self.add_clicks < 1:
                    return {"value": {"state": "uploading", "opt_count": 4, "opt_sample": ["|Uploading\nu_12345678_cat.jpg"]}}
                self.prompt_box_imgs = 1
                return {"value": {"state": "clicked"}}
            if "cdk-overlay-backdrop" in expression:
                return {"value": False}
            return await super().extract(target_id, expression)

    session = _PeriodicRefreshSession()
    session.nodes = [_node("add-ing", "button", "Add ingredients")]
    ctx = _ctx(session, "image")
    diag: dict[str, Any] = {}
    ok = await flow_mod._wait_and_attach_uploads(
        ctx,
        ["u_12345678_cat.jpg"],
        1,
        ingredients=True,
        timeout=5.0,
        diag=diag,
    )
    assert ok is True
    assert session.add_clicks == 1
    assert session.prompt_box_imgs == 1


async def test_upload_ingredients_reloads_project_to_flush_stale_uploading_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When Angular keeps a stale Uploading row in-memory, reloading the project hydrates & attaches persisted uploads."""

    class _ReloadFlushSession(_FileChooserFakeSession):
        def __init__(self) -> None:
            super().__init__(attach_after_reopen=False)
            self.reloaded_urls: list[str] = []

        async def wait_file_chooser(self, target_id: str, *, timeout: float | None = None) -> dict:
            return {"frameId": "f-1", "mode": "selectMultiple", "backendNodeId": 88}

        async def navigate(self, target_id: str, url: str) -> dict:
            self.reloaded_urls.append(url)
            self.url = url
            return {"url": url}

        async def extract(self, target_id: str, expression: str) -> dict:
            if "FLOW-PROMPT-BOX" in expression:
                return {"value": self.prompt_box_imgs}
            if "uploaded_in_grid_stale_picker" in expression:
                if not self.reloaded_urls:
                    return {"value": {"state": "uploading", "opt_count": 2, "opt_sample": ["|Uploading\nu_deadbeef_cat.jpg"]}}
                self.prompt_box_imgs += 1
                return {"value": {"state": "clicked"}}
            if "cdk-overlay-backdrop" in expression:
                return {"value": False}
            return await super().extract(target_id, expression)

    session = _ReloadFlushSession()
    session.nodes = [
        _node("add-ing", "button", "Add ingredients"),
        _node("upload-media", "button", "Upload media"),
    ]
    ctx = _ctx(session, "image")
    real_wait = flow_mod._wait_and_attach_uploads
    calls = 0

    async def _fast_phase1_wait(*args: Any, **kwargs: Any) -> bool:
        nonlocal calls
        calls += 1
        if calls == 1:
            return False
        kwargs["timeout"] = 5.0
        return await real_wait(*args, **kwargs)

    monkeypatch.setattr(flow_mod, "_wait_and_attach_uploads", _fast_phase1_wait)
    restored: list[bool] = []

    async def _on_reload() -> None:
        restored.append(True)

    url = "https://flow.google.com/project/p-reload"
    paths = await flow_mod._upload_ingredients(
        ctx,
        ["cat_portrait.jpg", "cat_body.jpg"],
        project_url=url,
        on_reload=_on_reload,
    )
    assert len(paths) == 2
    assert session.reloaded_urls == [url]
    assert restored == [True]
    assert len(session.backend_uploads) == 1  # uploaded once; zero re-upload after reload
    assert session.prompt_box_imgs == 2


async def test_select_aspect_16_9_matches_crop_landscape_and_widescreen_trigger() -> None:
    class _LandscapeSession(FakeSession):
        def __init__(self) -> None:
            super().__init__()
            self.settings_label = "Nano Banana 3\ncrop_9_16\nx1"
            self.nodes = [
                _node("btn-set", "button", "Settings trigger"),
                _node("r-img", "radio", "Image"),
                _node("r-vid", "radio", "Video"),
                _node("asp-btn", "button", "Aspect ratio: 9:16 Stories"),
                _node("r-x1", "radio", "x1"),
            ]

        async def click(self, target_id: str, ref: str) -> dict:
            res = await super().click(target_id, ref)
            name = self.clicked_names[-1]
            if name.startswith("Aspect ratio:"):
                self._add(_node("mi-16-9", "menuitemradio", "crop_landscape 16:9 Widescreen"))
            elif "16:9 Widescreen" in name:
                self.settings_label = "Nano Banana 3\ncrop_landscape\nx1"
                self.nodes = [
                    n for n in self.nodes if n.get("role") != "menuitemradio" and n.get("ref") != "asp-btn"
                ]
                self._add(_node("asp-btn", "button", "Aspect ratio: 16:9 Widescreen"))
            return res

        async def extract(self, target_id: str, expression: str) -> dict:
            if "=== 'x1'" in expression:
                return {"value": True}
            return await super().extract(target_id, expression)

    session = _LandscapeSession()
    await flow_mod._select_aspect(_ctx(session, "image"), "16:9")
    assert any("16:9 Widescreen" in n for n in session.clicked_names)


async def test_upload_ingredients_chunks_large_batches_to_two_per_upload() -> None:
    class _ChunkSession(_FileChooserFakeSession):
        async def wait_file_chooser(self, target_id: str, *, timeout: float | None = None) -> dict:
            return {"frameId": "f-1", "mode": "selectMultiple", "backendNodeId": 99}

        async def extract(self, target_id: str, expression: str) -> dict:
            if "FLOW-PROMPT-BOX" in expression:
                return {"value": self.prompt_box_imgs}
            if "uploaded_in_grid_stale_picker" in expression:
                self.prompt_box_imgs += 1
                return {"value": {"state": "clicked"}}
            if "cdk-overlay-backdrop" in expression:
                return {"value": False}
            return await super().extract(target_id, expression)

    session = _ChunkSession(attach_after_reopen=True)
    session.nodes = [
        _node("add-ing", "button", "Add ingredients"),
        _node("upload-media", "button", "Upload media"),
    ]
    ctx = _ctx(session, "image")
    paths = await flow_mod._upload_ingredients(
        ctx, ["a.jpg", "b.jpg", "c.jpg", "d.jpg", "e.jpg"]
    )
    assert len(paths) == 5
    assert [len(files) for _bid, files in session.backend_uploads] == [2, 2, 1]
    assert session.prompt_box_imgs == 5


async def test_agent_centric_composer_switches_via_slash_commands() -> None:
    class _AgentCentricSession(FakeSession):
        def __init__(self) -> None:
            super().__init__()
            self.settings_label = ""
            self.mode_chip = ""
            self.has_start = False
            self.slash_open = False
            self.activated_commands: list[str] = []
            self.nodes = [
                _node("btn-set", "button", "Settings trigger"),
            ]

        async def extract(self, target_id: str, expression: str) -> dict:
            if "is-agent-centric" in expression:
                return {
                    "value": {
                        "is_agent": True,
                        "has_remove": bool(self.mode_chip),
                        "has_start": self.has_start,
                        "text": f"{self.mode_chip}\n{self.settings_label}",
                    }
                }
            if 'Remove command' in expression:
                self.mode_chip = ""
                self.has_start = False
                self.settings_label = ""
                self.nodes = [n for n in self.nodes if n.get("name") != "Start"]
                return {"value": True}
            if "insertText', false, '/'" in expression:
                self.slash_open = True
                return {"value": True}
            if ".cdk-overlay-container button" in expression and "includes(cmd)" in expression:
                for cmd, chip, lbl, start in (
                    ("/animate", "Animate", "Omni 1.2 Flash\ncrop_16_9\n8s\nx1", True),
                    ("/video", "Video", "Omni 1.2 Flash\ncrop_16_9\n8s\nx1", False),
                    ("/image", "Image", "Nano Banana 3\ncrop_16_9\nx1", False),
                ):
                    if f'"{cmd}"' in expression:
                        self.activated_commands.append(cmd)
                        self.mode_chip = chip
                        self.settings_label = lbl
                        self.has_start = start
                        if start and not any(n.get("name") == "Start" for n in self.nodes):
                            self._add(_node("btn-start", "button", "Start"))
                        return {"value": True}
                return {"value": False}
            return await super().extract(target_id, expression)

    session = _AgentCentricSession()
    ctx = _ctx(session, "video")
    await flow_mod._ensure_video_mode(ctx, frames=True)
    assert session.activated_commands == ["/animate"]
    assert await flow_mod._select_frames_mode(ctx) is True

    # Switching back to image mode clicks Remove command and selects /image
    await flow_mod._ensure_image_mode(ctx)
    assert session.activated_commands == ["/animate", "/image"]
    assert flow_mod._is_video_settings_label(session.settings_label) is False


async def test_select_aspect_matches_crop_prefixed_video_radio() -> None:
    session = FakeSession()
    session.settings_label = "Omni 1.2 Flash\ncrop_9_16\n8s\nx1"
    session.nodes = [
        _node("trig", "button", "Settings trigger"),
        _node("r-16-9", "radio", "crop_16_9\n16:9"),
        _node("r-9-16", "radio", "crop_9_16\n9:16"),
        _node("r-720", "radio", "720p"),
        _node("r-x1", "radio", "x1"),
    ]
    ctx = _ctx(session, "video")
    assert await flow_mod._panel_radio_present(ctx) is True
    await flow_mod._select_aspect(ctx, "16:9")
    assert "crop_16_9\n16:9" in session.clicked_names


async def test_set_prompt_targets_describe_the_video_over_unrelated_title_input() -> None:
    session = FakeSession()
    session.nodes = [
        _node("title-input", "textbox", "Editable text", tag="INPUT", attrs={"class": "editable-text-input"}),
        _node(
            "prompt-box",
            "textbox",
            "Describe the video",
            tag="DIV",
            attrs={"class": "ProseMirror", "contenteditable": "true"},
        ),
    ]
    ctx = _ctx(session, "video")
    await flow_mod._set_prompt(ctx, "camera push in")
    assert "Describe the video" in session.clicked_names
    assert "Editable text" not in session.clicked_names
    assert session.inputs == ["camera push in"]


async def test_parse_image_dimensions_supports_png_jpeg_webp_and_gif() -> None:
    import struct

    png_hdr = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", 5440, 3060)
    assert flow_mod.parse_image_dimensions(png_hdr) == {"width": 5440, "height": 3060, "short_side": 3060}
    bad_png = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"XXXX" + struct.pack(">II", 5440, 3060)
    assert flow_mod.parse_image_dimensions(bad_png) == {"width": 0, "height": 0, "short_side": 0}

    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    sof0_payload = b"\x08" + struct.pack(">HH", 4320, 7680) + b"\x03\x01\x22\x00\x02\x11\x01\x03\x11\x01"
    sof0 = b"\xff\xc0" + struct.pack(">H", len(sof0_payload) + 2) + sof0_payload
    jpeg_hdr = b"\xff\xd8" + app0 + sof0
    assert flow_mod.parse_image_dimensions(jpeg_hdr) == {"width": 7680, "height": 4320, "short_side": 4320}

    gif87 = b"GIF87a" + struct.pack("<HH", 640, 480)
    gif89 = b"GIF89a" + struct.pack("<HH", 1280, 720)
    assert flow_mod.parse_image_dimensions(gif87) == {"width": 640, "height": 480, "short_side": 480}
    assert flow_mod.parse_image_dimensions(gif89) == {"width": 1280, "height": 720, "short_side": 720}

    vp8x = b"RIFF" + struct.pack("<I", 22) + b"WEBP" + b"VP8X" + struct.pack("<I", 10) + b"\x00\x00\x00\x00" + (3840 - 1).to_bytes(3, "little") + (2160 - 1).to_bytes(3, "little")
    assert flow_mod.parse_image_dimensions(vp8x) == {"width": 3840, "height": 2160, "short_side": 2160}

    vp8 = b"RIFF" + struct.pack("<I", 22) + b"WEBP" + b"VP8 " + struct.pack("<I", 10) + b"\x00\x00\x00\x9d\x01\x2a" + struct.pack("<HH", 1920, 1080)
    assert flow_mod.parse_image_dimensions(vp8) == {"width": 1920, "height": 1080, "short_side": 1080}

    # Short 25-byte WebP VP8L header (must not require >= 30 bytes).
    vp8l_bits = ((4096 - 1) & 0x3FFF) | (((2048 - 1) & 0x3FFF) << 14)
    vp8l = b"RIFF" + struct.pack("<I", 17) + b"WEBP" + b"VP8L" + struct.pack("<I", 5) + b"\x2f" + struct.pack("<I", vp8l_bits)
    assert len(vp8l) == 25
    assert flow_mod.parse_image_dimensions(vp8l) == {"width": 4096, "height": 2048, "short_side": 2048}


async def test_image_and_upscale_select_highest_8k_format_and_skip_s0_fallback(
    tmp_path: Path,
) -> None:
    import struct

    class _HiResImageSession(FakeSession):
        async def click(self, target_id: str, ref: str) -> dict:
            node = next((n for n in self.nodes if n.get("ref") == ref), None)
            name = str(node.get("name", "")) if node else ""
            if name == "Download media":
                self.calls.append(("click", ref))
                self.clicked_names.append(name)
                self._add(_node("fmt-2k", "menuitem", "2K Original size (2K)"))
                self._add(_node("fmt-4k", "menuitem", "4K Upscaled"))
                self._add(_node("fmt-8k", "menuitem", "8K Upscaled"))
                return {"x": 1, "y": 2}
            return await super().click(target_id, ref)

    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    sof0_payload = b"\x08" + struct.pack(">HH", 10880, 6120) + b"\x03\x01\x22\x00\x02\x11\x01\x03\x11\x01"
    sof0 = b"\xff\xc0" + struct.pack(">H", len(sof0_payload) + 2) + sof0_payload
    jpg_8k = b"\xff\xd8" + app0 + sof0

    session = _HiResImageSession()
    _image_composer(session)
    fresh = _fresh_image_row()
    session.tile_queue = [[], [fresh], [fresh]]
    control = FakeControl()
    control.pull_bytes = jpg_8k
    control.artifacts_queue = [
        {"items": []},
        {"items": []},
        {"items": [{"name": "studio_8k.jpg", "direction": "download"}]},
    ]
    data = await _handler("image")(
        _ctx(session, "image", control=control),
        {
            "prompt": "modern walnut bookshelf",
            "model": "Nano Banana 3",
            "aspect": "9:16",
            "resolution": "highest",
            "project": "proj-1",
            "out": str(tmp_path / "bg_8k.jpg"),
        },
    )
    assert "8K Upscaled" in session.clicked_names
    assert data["format"] == "8K Upscaled"
    assert data["width"] == 6120 and data["height"] == 10880

    # Independent image upscale action defaults to highest (8K > 4K > 2K) and preserves zero-credit status.
    session2 = _HiResImageSession()
    session2.nodes = [_node("host0", "none", "", tag="FLOW-IMAGE-TILE")]
    session2.tile_queue = [[fresh]]
    control2 = FakeControl()
    control2.pull_bytes = jpg_8k
    control2.artifacts_queue = [
        {"items": []},
        {"items": []},
        {"items": [{"name": "up_8k.jpg", "direction": "download"}]},
    ]
    up = await _handler("upscale")(
        _ctx(session2, "upscale", control=control2, confirm=True),
        {"asset_id": "TOKIMG123", "project": "proj-1", "out": str(tmp_path / "up_8k.jpg")},
    )
    assert up["format"] == "8K Upscaled"
    assert up["charge_status"] == "not_charged"
    assert up["resolution"] == {"width": 6120, "height": 10880, "short_side": 6120}
    assert up["resolution_verified"] is True


async def test_image_explicit_format_timeout_does_not_silently_downgrade_to_s0(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _timeout_viewer(*args: Any, **kwargs: Any) -> dict:
        raise SiteError(
            "transient_error",
            "viewer download did not land in /exchange/downloads",
            details={"charge_status": "charged"},
        )

    monkeypatch.setattr(flow_mod, "_download_via_viewer", _timeout_viewer)
    session = FakeSession()
    tile = {
        "id": "TOKHI1",
        "kind": "image",
        "src": "https://flow.google.com/asb/TOKHI1=s512-rw",
        "poster": "",
        "_index": 0,
    }
    with pytest.raises(SiteError) as exc:
        await flow_mod._download_tile(
            _ctx(session, "image"),
            tile,
            str(tmp_path / "strict_8k.jpg"),
            format_hint="8K",
            require_format=True,
        )
    assert exc.value.code == "transient_error"
    assert not (tmp_path / "strict_8k.jpg").exists()

    # Also fail closed when viewer download is unavailable (no control client or no tile index).
    ctx_no_ctl = _ctx(session, "image", control=None)
    ctx_no_ctl.control_client = None
    with pytest.raises(SiteError) as exc_no_ctl:
        await flow_mod._download_tile(
            ctx_no_ctl,
            tile,
            str(tmp_path / "strict_8k_no_ctl.jpg"),
            format_hint="8K",
            require_format=True,
        )
    assert exc_no_ctl.value.code == "transient_error"
    assert not (tmp_path / "strict_8k_no_ctl.jpg").exists()


async def test_pick_download_menuitem_skips_disabled_from_real_snapshot_and_ranks_highest() -> None:
    from cbrowser.agent_executor.refs import build_snapshot
    from cbrowser.agent_executor.sites.flow_viewer_wait import (
        _download_budget_sec,
        _pick_download_menuitem,
    )

    # Real build_snapshot output must propagate aria-disabled and HTML disabled.
    entries = build_snapshot(
        target_id="t-1",
        frames=[("f0", "l0")],
        dom_nodes={
            1: ("BUTTON", {}, 0),
            2: ("BUTTON", {"disabled": ""}, 0),
            3: ("BUTTON", {"aria-disabled": "true"}, 0),
        },
        ax_nodes=[
            {"backendDOMNodeId": 1, "frameId": "", "role": {"value": "menuitem"}, "name": {"value": "2K Original size (2K)"}},
            {"backendDOMNodeId": 2, "frameId": "", "role": {"value": "menuitem"}, "name": {"value": "4K Upscaled"}},
            {"backendDOMNodeId": 3, "frameId": "", "role": {"value": "menuitem"}, "name": {"value": "8K Upscaled"}},
        ],
        runtime_instance_id="rt-1",
    )
    items = [e.to_dict() for e in entries]
    picked = _pick_download_menuitem(items, format_hint="highest", kind="image", require_format=True)
    assert picked is not None and picked["name"] == "2K Original size (2K)"
    # Explicit format_hint also skips disabled menuitems.
    assert _pick_download_menuitem(items, format_hint="8K", kind="image", require_format=True) is None
    assert _pick_download_menuitem(items, format_hint="4K", kind="image", require_format=True) is None
    # When all items are disabled, highest returns None rather than clicking a disabled item.
    all_disabled = [{**it, "attrs": {"aria-disabled": "true"}} for it in items]
    assert _pick_download_menuitem(all_disabled, format_hint="highest", kind="image", require_format=True) is None

    # Enable 8K -> highest selects 8K.
    items[2]["attrs"] = {}
    picked2 = _pick_download_menuitem(items, format_hint="highest", kind="image", require_format=True)
    assert picked2 is not None and picked2["name"] == "8K Upscaled"

    # Budget ordering is monotonic: default image < 2K/Original < 1080p/4K < 8K/highest.
    assert (
        _download_budget_sec("image", "Original size", False)
        < _download_budget_sec("image", "2K", True)
        < _download_budget_sec("video", "1080p", True)
        < _download_budget_sec("image", "8K", True)
    )


async def test_download_with_format_blocks_paid_credit_items_and_skips_paid_under_highest(
    tmp_path: Path,
) -> None:
    class _VideoMenuSession(FakeSession):
        async def click(self, target_id: str, ref: str) -> dict:
            node = next((n for n in self.nodes if n.get("ref") == ref), None)
            name = str(node.get("name", "")) if node else ""
            if name == "Download media":
                self.calls.append(("click", ref))
                self.clicked_names.append(name)
                self._add(_node("fmt-720", "menuitem", "720p Original size"))
                self._add(_node("fmt-1080", "menuitem", "1080p Upscaled"))
                self._add(_node("fmt-4k-paid", "menuitem", "4K Upscaled · 50 credits"))
                return {"x": 1, "y": 2}
            return await super().click(target_id, ref)

    video_tile = {
        "kind": "video",
        "id": "",
        "text": "play_circle",
        "src": "https://flow.google.com/asb/VIDPAID1",
        "poster": "",
    }
    mp4_bytes = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64

    # 1. Explicit paid format via read-only `download` must fail fast with confirmation_required and zero click.
    s_block = _VideoMenuSession()
    s_block.nodes = [_node("host0", "none", "", tag="FLOW-VIDEO-TILE")]
    s_block.tile_queue = [[video_tile]]
    ctl_block = FakeControl()
    with pytest.raises(SiteError) as exc_paid:
        await _handler("download")(
            _ctx(s_block, "download", control=ctl_block),
            {"asset_id": "VIDPAID1", "project": "proj-1", "format": "4K", "out": str(tmp_path / "paid.mp4")},
        )
    assert exc_paid.value.code == "confirmation_required"
    assert exc_paid.value.details["charge_status"] == "not_charged"
    assert "4K Upscaled · 50 credits" not in s_block.clicked_names

    # 2. `download --format highest` skips paid 4K and downloads free 1080p Upscaled.
    s_free = _VideoMenuSession()
    s_free.nodes = [_node("host0", "none", "", tag="FLOW-VIDEO-TILE")]
    s_free.tile_queue = [[video_tile]]
    ctl_free = FakeControl()
    ctl_free.pull_bytes = mp4_bytes
    ctl_free.artifacts_queue = [
        {"items": []},
        {"items": []},
        {"items": [{"name": "clip_1080p.mp4", "direction": "download"}]},
    ]
    res = await _handler("download")(
        _ctx(s_free, "download", control=ctl_free),
        {"asset_id": "VIDPAID1", "project": "proj-1", "format": "highest", "out": str(tmp_path / "free.mp4")},
    )
    assert res["format"] == "1080p Upscaled"
    assert res["charge_status"] == "not_charged"
    assert "1080p Upscaled" in s_free.clicked_names
    assert "4K Upscaled · 50 credits" not in s_free.clicked_names


async def test_upscale_verifies_4k_video_and_8k_image_resolutions_and_empty_format_charge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import struct

    # 1. Video 4K upscale that actually lands as 1080p must raise verification_failed.
    session, control = _upscale_fake()
    async def _fake_4k_video_dl(*args: Any, **kwargs: Any) -> dict:
        dest = Path(args[2])
        dest.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 32)
        return {"path": str(dest), "bytes": 40, "src": "", "format": "4K Upscaled · 50 credits"}

    monkeypatch.setattr(flow_mod, "_download_via_viewer", _fake_4k_video_dl)
    monkeypatch.setattr(
        flow_mod,
        "_probe_video",
        lambda path: {"has_audio": True, "width": 1080, "height": 1920, "short_side": 1080, "duration": 8.0},
    )
    with pytest.raises(SiteError) as exc_v4k:
        await _handler("upscale")(
            _ctx(session, "upscale", control=control, confirm=True),
            {"asset_id": "VIDTOK9", "project": "proj-1", "resolution": "4K", "out": str(tmp_path / "v4k.mp4")},
        )
    assert exc_v4k.value.code == "verification_failed"
    assert "4K" in exc_v4k.value.message

    # 2. Image 8K upscale that actually lands as 2K must raise verification_failed.
    png_2k = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", 1530, 2720)
    s_img = FakeSession()
    s_img.nodes = [_node("host0", "none", "", tag="FLOW-IMAGE-TILE")]
    s_img.tile_queue = [[_fresh_image_row()]]

    async def _fake_8k_img_bad(*args: Any, **kwargs: Any) -> dict:
        dest = Path(args[2])
        dest.write_bytes(png_2k)
        return {"path": str(dest), "bytes": len(png_2k), "src": "", "format": "8K Upscaled"}

    monkeypatch.setattr(flow_mod, "_download_via_viewer", _fake_8k_img_bad)
    with pytest.raises(SiteError) as exc_i8k:
        await _handler("upscale")(
            _ctx(s_img, "upscale", control=FakeControl(), confirm=True),
            {"asset_id": "TOKIMG123", "project": "proj-1", "resolution": "8K", "out": str(tmp_path / "i8k.png")},
        )
    assert exc_i8k.value.code == "verification_failed"
    assert "8K" in exc_i8k.value.message

    # 3. Image upscale with empty selected format must report charge_status='unknown', not 'not_charged'.
    async def _fake_img_empty_fmt(*args: Any, **kwargs: Any) -> dict:
        dest = Path(args[2])
        dest.write_bytes(png_2k)
        return {"path": str(dest), "bytes": len(png_2k), "src": ""}

    monkeypatch.setattr(flow_mod, "_download_via_viewer", _fake_img_empty_fmt)
    up_unknown = await _handler("upscale")(
        _ctx(s_img, "upscale", control=FakeControl(), confirm=True),
        {"asset_id": "TOKIMG123", "project": "proj-1", "resolution": "2K", "out": str(tmp_path / "i2k.png")},
    )
    assert up_unknown["charge_status"] == "unknown"


async def test_status_single_eval_and_immediate_logged_out_exit() -> None:
    class _LoginStateSession(FakeSession):
        def __init__(self, state_payload: dict[str, bool]) -> None:
            super().__init__()
            self.state_payload = state_payload
            self.login_evals = 0

        async def set_intercept_file_chooser(self, target_id: str, enabled: bool) -> dict:
            return {}

        async def extract(self, target_id: str, expression: str) -> dict:
            if "newProject" in expression:
                self.login_evals += 1
                return {"value": dict(self.state_payload)}
            return await super().extract(target_id, expression)

    # 1. Logged-in via hasAcct + hasCard fallback executes a single evaluation.
    s_in = _LoginStateSession({"newProject": False, "hasAcct": True, "hasCard": True, "loggedOut": False})
    res_in = await _handler("status")(_ctx(s_in, "status"), {})
    assert res_in == {"logged_in": True}
    assert s_in.login_evals == 1

    # 2. Explicit loggedOut signal exits immediately without an 8s hydration stall.
    s_out = _LoginStateSession({"newProject": False, "hasAcct": False, "hasCard": False, "loggedOut": True})
    res_out = await _handler("status")(_ctx(s_out, "status"), {})
    assert res_out == {"logged_in": False}
    assert s_out.login_evals == 1


