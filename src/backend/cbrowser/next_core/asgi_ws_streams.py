"""WebSocket (CDP tunnel + binary CBSF/CBAU surface stream) and SSE handlers."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
from collections.abc import Callable
from contextlib import suppress
from typing import Any
from urllib.parse import unquote

from .asgi_http_io import extract_cookie, extract_header, send_json
from .cdp_automation import AutomationController, CdpTunnelFilter, resolve_profile_selector
from .cdp_rpc import decode_cdp_json_text, is_wait_safe_cdp_method
from .control_server import SingleCoreControlHub
from .sandbox_zygote import ZygoteSandboxCoordinator
from .serializers import format_error_response
from .state_store import AuthoritativeStateStore
from .surface_stream import (
    ClipboardMode,
    DirtyRect,
    InputEventFrame,
    InputKind,
    SurfaceSessionController,
    encode_audio_packet,
    encode_surface_packet,
)

logger = logging.getLogger("cbrowser.next_core.asgi_ws_streams")


def _cdp_rpc_result(req: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    payload: dict[str, Any] = {"id": req.get("id"), "result": result}
    if "sessionId" in req:
        payload["sessionId"] = req["sessionId"]
    return payload


def _cdp_rpc_error(req: dict[str, Any], code: int, message: str) -> dict[str, Any]:
    payload: dict[str, Any] = {"id": req.get("id"), "error": {"code": code, "message": message}}
    if "sessionId" in req:
        payload["sessionId"] = req["sessionId"]
    return payload


def _parse_render_wait_params(
    parsed: dict[str, Any],
) -> tuple[tuple[bool, int | None, str] | None, dict[str, Any] | None]:
    params = parsed.get("params")
    params_dict: dict[str, Any]
    if params is None:
        params_dict = {}
    elif isinstance(params, dict):
        params_dict = params
    else:
        return None, _cdp_rpc_error(parsed, -32602, "params must be object")
    enabled = params_dict.get("enabled")
    if not isinstance(enabled, bool):
        return None, _cdp_rpc_error(parsed, -32602, "enabled must be boolean")
    seq = params_dict.get("seq")
    if seq is not None and (isinstance(seq, bool) or not isinstance(seq, int) or seq < 0):
        return None, _cdp_rpc_error(parsed, -32602, "seq must be non-negative int")
    return (enabled, seq, str(params_dict.get("phase") or "")), None


async def _handle_set_render_wait(
    send: Any,
    *,
    parsed: dict[str, Any],
    coordinator: ZygoteSandboxCoordinator,
    profile_id: str,
    tunnel_id: str,
) -> None:
    parsed_args, err_obj = _parse_render_wait_params(parsed)
    if err_obj is not None or parsed_args is None:
        if "id" in parsed and err_obj is not None:
            await send({"type": "websocket.send", "text": json.dumps(err_obj)})
        return
    enabled, seq, phase = parsed_args
    res = await coordinator.set_cdp_tunnel_wait(
        profile_id,
        tunnel_id,
        enabled=enabled,
        seq=seq,
        phase=phase,
    )
    if "id" not in parsed:
        return
    payload = (
        _cdp_rpc_error(parsed, -32000, str(res.get("error") or "render_wait_failed"))
        if not res.get("ok", True)
        else _cdp_rpc_result(parsed, res)
    )
    await send({"type": "websocket.send", "text": json.dumps(payload)})


def _extract_ws_text(ws_msg: dict[str, Any]) -> str:
    raw_text = ws_msg.get("text")
    if raw_text is None and ws_msg.get("bytes") is not None:
        return bytes(ws_msg["bytes"]).decode("utf-8", errors="replace")
    return str(raw_text or "")


async def _dispatch_client_cdp_message(
    raw_text: str,
    *,
    send: Any,
    bridge: Any,
    coordinator: ZygoteSandboxCoordinator,
    profile_id: str,
    tunnel_filter: CdpTunnelFilter,
) -> None:
    parsed = decode_cdp_json_text(raw_text)
    if parsed is None:
        return
    if parsed.get("method") == "Cbrowser.setRenderWait":
        await _handle_set_render_wait(
            send,
            parsed=parsed,
            coordinator=coordinator,
            profile_id=profile_id,
            tunnel_id=bridge.tunnel_id,
        )
        return
    decision, err_resp = tunnel_filter.filter_outgoing(parsed)
    if decision == "reject":
        if err_resp is not None:
            await send({"type": "websocket.send", "text": json.dumps(err_resp)})
        return
    method = parsed.get("method")
    if not is_wait_safe_cdp_method(method if isinstance(method, str) else None):
        if not await coordinator.clear_cdp_tunnel_wait_if_active(profile_id, bridge.tunnel_id):
            if "id" in parsed:
                await send({"type": "websocket.send", "text": json.dumps(_cdp_rpc_error(parsed, -32000, "restore_failed"))})
            return
    await bridge.send_text(raw_text)


async def handle_cdp_websocket(
    receive: Any,
    send: Any,
    *,
    store: AuthoritativeStateStore,
    coordinator: ZygoteSandboxCoordinator,
    automation: AutomationController,
    headers: list[tuple[bytes, bytes]],
    ws_origin: str | None,
    path: str,
) -> None:
    parts = path.strip("/").split("/")
    if len(parts) != 6:
        await send({"type": "websocket.close", "code": 4404})
        return
    try:
        prof_rec = resolve_profile_selector(store, unquote(parts[4]))
    except (KeyError, ValueError):
        await send({"type": "websocket.close", "code": 4404})
        return

    profile_id = prof_rec.profile_id
    auth_header = extract_header(headers, "authorization")
    host_header = extract_header(headers, "host") or ""
    try:
        async with automation.open_cdp_session(
            profile_id,
            authorization=auth_header,
            host_header=host_header,
            origin_header=ws_origin,
        ):
            tunnel_filter = CdpTunnelFilter()
            if coordinator.has_cdp_tunnel(profile_id):
                await _relay_bridge_cdp(
                    receive, send, coordinator=coordinator, profile_id=profile_id, tunnel_filter=tunnel_filter
                )
            else:
                await _serve_stub_cdp(receive, send, tunnel_filter=tunnel_filter)
    except PermissionError:
        await send({"type": "websocket.close", "code": 4403})


async def _pump_cdp_client_to_browser(
    receive: Any,
    send: Any,
    *,
    bridge: Any,
    coordinator: ZygoteSandboxCoordinator,
    profile_id: str,
    tunnel_filter: CdpTunnelFilter,
) -> None:
    while True:
        ws_msg = await receive()
        if ws_msg["type"] == "websocket.disconnect":
            break
        if ws_msg["type"] != "websocket.receive":
            continue
        raw_text = _extract_ws_text(ws_msg)
        if raw_text:
            await _dispatch_client_cdp_message(
                raw_text,
                send=send,
                bridge=bridge,
                coordinator=coordinator,
                profile_id=profile_id,
                tunnel_filter=tunnel_filter,
            )


async def _pump_cdp_browser_to_client(
    send: Any,
    *,
    bridge: Any,
    tunnel_filter: CdpTunnelFilter,
) -> None:
    while True:
        ev = await bridge.incoming.get()
        if ev is None or ev.get("event") == "cdp_closed":
            with suppress(Exception):
                await send({"type": "websocket.close", "code": 1001})
            break
        if ev.get("event") == "cdp_message":
            data_text = str(ev.get("data") or "")
            parsed_in = decode_cdp_json_text(data_text)
            if parsed_in is not None:
                tunnel_filter.observe_incoming(parsed_in)
            await send({"type": "websocket.send", "text": data_text})


async def _relay_bridge_cdp(
    receive: Any,
    send: Any,
    *,
    coordinator: ZygoteSandboxCoordinator,
    profile_id: str,
    tunnel_filter: CdpTunnelFilter,
) -> None:
    try:
        tunnel_cm = coordinator.open_cdp_tunnel(profile_id)
        bridge = await tunnel_cm.__aenter__()
    except Exception:  # noqa: BLE001
        await send({"type": "websocket.close", "code": 1011})
        return
    try:
        await send({"type": "websocket.accept"})
        c2b = asyncio.create_task(
            _pump_cdp_client_to_browser(
                receive,
                send,
                bridge=bridge,
                coordinator=coordinator,
                profile_id=profile_id,
                tunnel_filter=tunnel_filter,
            )
        )
        b2c = asyncio.create_task(
            _pump_cdp_browser_to_client(send, bridge=bridge, tunnel_filter=tunnel_filter)
        )
        try:
            done, pending = await asyncio.wait(
                {c2b, b2c},
                return_when=asyncio.FIRST_COMPLETED,
            )
            for p_task in pending:
                p_task.cancel()
                with suppress(asyncio.CancelledError, Exception):
                    await p_task
            for d_task in done:
                with suppress(asyncio.CancelledError, Exception):
                    await d_task
        finally:
            for cleanup_cmd in tunnel_filter.disconnect_cleanup_commands():
                with suppress(Exception):
                    await bridge.send_text(json.dumps(cleanup_cmd))
    finally:
        await tunnel_cm.__aexit__(None, None, None)


async def _serve_stub_cdp(
    receive: Any,
    send: Any,
    *,
    tunnel_filter: CdpTunnelFilter,
) -> None:
    await send({"type": "websocket.accept"})
    while True:
        ws_msg = await receive()
        if ws_msg["type"] == "websocket.disconnect":
            break
        if ws_msg["type"] == "websocket.receive" and ws_msg.get("text"):
            req = decode_cdp_json_text(ws_msg["text"])
            if req is None:
                continue
            if req.get("method") == "Cbrowser.setRenderWait":
                params = req.get("params") if isinstance(req.get("params"), dict) else {}
                await send(
                    {
                        "type": "websocket.send",
                        "text": json.dumps(
                            _cdp_rpc_result(
                                req,
                                {
                                    "ok": True,
                                    "enabled": bool(params.get("enabled", False)),
                                    "applied": False,
                                    "occluded": False,
                                    "waitMode": False,
                                    "stub": True,
                                },
                            )
                        ),
                    }
                )
                continue
            decision, err_resp = tunnel_filter.filter_outgoing(req)
            if decision == "reject":
                if err_resp is not None:
                    await send({"type": "websocket.send", "text": json.dumps(err_resp)})
                continue
            if req.get("method") == "Browser.getVersion":
                await send(
                    {
                        "type": "websocket.send",
                        "text": json.dumps(
                            {
                                "id": req.get("id"),
                                "result": {
                                    "protocolVersion": "1.3",
                                    "product": "CloakBrowser/next-core",
                                },
                            }
                        ),
                    }
                )
            elif "id" in req:
                await send(
                    {
                        "type": "websocket.send",
                        "text": json.dumps(
                            {
                                "id": req["id"],
                                "error": {
                                    "code": -32000,
                                    "message": "cbrowser: sandbox browser CDP backend is not attached",
                                },
                            }
                        ),
                    }
                )


async def _forward_viewer_events(
    coordinator: ZygoteSandboxCoordinator,
    profile_id: str,
    events: list[InputEventFrame],
) -> None:
    for ev in events:
        await coordinator.forward_input(profile_id, ev)


async def _dispatch_surface_command(
    cmd: dict[str, Any],
    *,
    send: Any,
    store: AuthoritativeStateStore,
    coordinator: ZygoteSandboxCoordinator,
    profile_id: str,
    viewer_id: str,
    surf: SurfaceSessionController,
    audio_enabled: bool,
    audio_seq_local: int,
) -> tuple[bool, int]:
    action = cmd.get("action")
    prof_rec = store.profiles.get(profile_id)
    if action == "focus":
        await _forward_viewer_events(coordinator, profile_id, surf.focus_viewer(viewer_id))
    elif action == "blur":
        await _forward_viewer_events(coordinator, profile_id, surf.blur_viewer(viewer_id))
    elif action == "clipboard_mode":
        requested = ClipboardMode(str(cmd["mode"]))
        if prof_rec is None or prof_rec.clipboard_mode == "isolated":
            surf.clipboard_mode = ClipboardMode.ISOLATED
        else:
            surf.clipboard_mode = requested
    elif action == "audio_control":
        return bool(cmd.get("enabled", True)), audio_seq_local
    elif action == "input":
        # Paste requires the dedicated gesture and profile gate below.
        if cmd.get("kind") == InputKind.PASTE.value:
            return audio_enabled, audio_seq_local
        ev = InputEventFrame(
            viewer_id=viewer_id,
            kind=InputKind(str(cmd["kind"])),
            code=str(cmd.get("code", "")),
            key=str(cmd.get("key", "")),
            text=str(cmd.get("text", "")),
            x=int(cmd.get("x", 0)),
            y=int(cmd.get("y", 0)),
            delta_x=float(cmd.get("delta_x", 0.0)),
            delta_y=float(cmd.get("delta_y", 0.0)),
        )
        if surf.handle_input(ev):
            await coordinator.forward_input(profile_id, ev)
    elif action == "paste":
        if prof_rec is None or prof_rec.clipboard_mode == "isolated":
            return audio_enabled, audio_seq_local
        text = str(cmd.get("text", ""))
        if surf.explicit_paste_from_host(viewer_id, text):
            await coordinator.forward_input(
                profile_id,
                InputEventFrame(viewer_id=viewer_id, kind=InputKind.PASTE, text=text),
            )
    elif action == "push_damage":
        rects = [
            DirtyRect(
                x=int(r["x"]),
                y=int(r["y"]),
                width=int(r["width"]),
                height=int(r["height"]),
                raw_rgba=base64.b64decode(r["rgba_b64"]),
            )
            for r in cmd.get("rects", [])
        ]
        pkt = surf.compose_next_frame(
            rects,
            scroll_dx=int(cmd.get("scroll_dx", 0)),
            scroll_dy=int(cmd.get("scroll_dy", 0)),
        )
        if pkt is not None:
            await send({"type": "websocket.send", "bytes": encode_surface_packet(pkt)})
    elif action == "push_audio":
        audio_seq_local += 1
        raw_pcm = base64.b64decode(str(cmd.get("pcm_b64", "")))
        wire_cbau, _ = encode_audio_packet(
            seq=int(cmd.get("seq", audio_seq_local)),
            pcm_s16le=raw_pcm,
            sample_rate=int(cmd.get("sample_rate", 24000)),
            channels=int(cmd.get("channels", 1)),
        )
        coordinator.publish_audio_frame(profile_id, wire_cbau)
    return audio_enabled, audio_seq_local


async def handle_surface_websocket(
    scope: dict[str, Any],
    receive: Any,
    send: Any,
    *,
    hub: SingleCoreControlHub,
    store: AuthoritativeStateStore,
    coordinator: ZygoteSandboxCoordinator,
    allowed_origins: frozenset[str],
    get_surface: Callable[[str], SurfaceSessionController],
    headers: list[tuple[bytes, bytes]],
    ws_origin: str | None,
    path: str,
) -> None:
    sess = extract_cookie(headers, "cbrowser_session")
    if hub.verify_session(sess) is None or not ws_origin or ws_origin not in allowed_origins or not path.startswith("/stream/"):
        await send({"type": "websocket.close", "code": 4401})
        return
    parts = path.strip("/").split("/")
    if len(parts) != 3 or parts[2] != "surface":
        await send({"type": "websocket.close", "code": 4404})
        return
    profile_id = parts[1]
    if profile_id not in store.profiles:
        await send({"type": "websocket.close", "code": 4404})
        return

    await coordinator.start_profile(profile_id)
    viewer_id = f"vw_{id(scope):x}"
    surf = get_surface(profile_id)
    surf.attach_viewer(viewer_id)
    # Everything after attach lives inside the try/finally below: a client
    # that vanishes mid-handshake (accept/surface_info/keyframe) must still
    # detach, otherwise the viewer count leaks and capture never reclaims.
    frame_q: asyncio.Queue[bytes] | None = None
    audio_q: asyncio.Queue[bytes] | None = None
    clipboard_q: asyncio.Queue[str] | None = None
    pump_task: asyncio.Task[None] | None = None
    audio_task: asyncio.Task[None] | None = None
    clipboard_task: asyncio.Task[None] | None = None
    audio_enabled = True
    audio_seq_local = 0
    try:
        await coordinator.set_viewer_count(profile_id, len(surf.active_viewers))
        frame_q = coordinator.subscribe_surface_frames(profile_id)
        audio_q = coordinator.subscribe_audio_frames(profile_id)
        clipboard_q = coordinator.subscribe_clipboard(profile_id)
        frame_q_local, audio_q_local, clipboard_q_local = frame_q, audio_q, clipboard_q
        await send({"type": "websocket.accept"})
        await send(
            {
                "type": "websocket.send",
                "text": json.dumps(
                    {
                        "type": "surface_info",
                        "width": surf.remote_width,
                        "height": surf.remote_height,
                    }
                ),
            }
        )
        if (
            coordinator.backend is not None
            and hasattr(coordinator.backend, "request_keyframe")
            and profile_id in coordinator.active_handles
        ):
            try:
                keyframe_ok = await coordinator.backend.request_keyframe(
                    profile_id, coordinator.active_handles[profile_id]
                )
                if keyframe_ok is False:
                    logger.warning("keyframe request refused by guest profile=%s (restore failed?)", profile_id)
            except Exception:
                logger.warning("keyframe request failed profile=%s", profile_id, exc_info=True)

        async def _pump_frames() -> None:
            while True:
                packet_bytes = await frame_q_local.get()
                await send({"type": "websocket.send", "bytes": packet_bytes})

        async def _pump_audio() -> None:
            while True:
                audio_bytes = await audio_q_local.get()
                prof_rec = store.profiles.get(profile_id)
                if audio_enabled and (prof_rec is None or not prof_rec.mute_audio):
                    await send({"type": "websocket.send", "bytes": audio_bytes})

        async def _pump_clipboard() -> None:
            while True:
                clip_text = await clipboard_q_local.get()
                prof_rec = store.profiles.get(profile_id)
                if prof_rec is None or prof_rec.clipboard_mode != "seamless":
                    continue
                if surf.receive_sandbox_clipboard(viewer_id, clip_text):
                    await send(
                        {
                            "type": "websocket.send",
                            "text": json.dumps({"type": "clipboard_update", "text": clip_text}),
                        }
                    )

        pump_task = asyncio.create_task(_pump_frames())
        audio_task = asyncio.create_task(_pump_audio())
        clipboard_task = asyncio.create_task(_pump_clipboard())
        while True:
            ws_msg = await receive()
            if ws_msg["type"] == "websocket.disconnect":
                break
            if ws_msg["type"] == "websocket.receive" and ws_msg.get("text"):
                cmd = json.loads(ws_msg["text"])
                audio_enabled, audio_seq_local = await _dispatch_surface_command(
                    cmd,
                    send=send,
                    store=store,
                    coordinator=coordinator,
                    profile_id=profile_id,
                    viewer_id=viewer_id,
                    surf=surf,
                    audio_enabled=audio_enabled,
                    audio_seq_local=audio_seq_local,
                )
    finally:
        # Detach is guaranteed by the inner finally: a pump that already
        # died with a send error must not interrupt viewer cleanup and
        # leak the viewer count (capture would then never reclaim).
        try:
            for task in (pump_task, audio_task, clipboard_task):
                if task is not None:
                    task.cancel()
            for task in (pump_task, audio_task, clipboard_task):
                if task is not None:
                    # CancelledError derives from BaseException on current
                    # Python, so it needs naming alongside Exception.
                    with suppress(asyncio.CancelledError, Exception):
                        await task
            if frame_q is not None:
                coordinator.unsubscribe_surface_frames(profile_id, frame_q)
            if audio_q is not None:
                coordinator.unsubscribe_audio_frames(profile_id, audio_q)
            if clipboard_q is not None:
                coordinator.unsubscribe_clipboard(profile_id, clipboard_q)
        finally:
            for ev in surf.detach_viewer(viewer_id):
                with suppress(Exception):
                    await coordinator.forward_input(profile_id, ev)
            if profile_id in coordinator.activities:
                await coordinator.set_viewer_count(profile_id, len(surf.active_viewers))


async def handle_events_sse(
    receive: Any,
    send: Any,
    *,
    hub: SingleCoreControlHub,
    headers: list[tuple[bytes, bytes]],
    query: dict[str, Any],
    sess: str | None,
) -> None:
    if hub.verify_session(sess) is None:
        await send_json(send, 401, format_error_response("unauthorized", "请先登录"))
        return

    last_id = extract_header(headers, "last-event-id")
    oneshot = query.get("oneshot") == "1"
    replay, sub_q = hub.subscribe_sse(last_event_id=last_id)
    try:
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [
                    (b"content-type", b"text/event-stream; charset=utf-8"),
                    (b"cache-control", b"no-cache"),
                    (b"x-accel-buffering", b"no"),
                ],
            }
        )
        if replay:
            await send(
                {
                    "type": "http.response.body",
                    "body": "".join(replay).encode("utf-8"),
                    "more_body": not oneshot,
                }
            )
        if oneshot:
            if not replay:
                await send({"type": "http.response.body", "body": b"", "more_body": False})
            return

        disconnect_task = asyncio.create_task(receive())
        try:
            while True:
                get_task = asyncio.create_task(sub_q.get())
                done, _pending = await asyncio.wait(
                    {disconnect_task, get_task},
                    timeout=15.0,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if disconnect_task in done:
                    get_task.cancel()
                    with suppress(asyncio.CancelledError):
                        await get_task
                    ev = disconnect_task.result()
                    if ev.get("type") == "http.disconnect":
                        break
                    disconnect_task = asyncio.create_task(receive())
                    continue
                if get_task in done:
                    frame = get_task.result()
                    await send(
                        {
                            "type": "http.response.body",
                            "body": frame.encode("utf-8"),
                            "more_body": True,
                        }
                    )
                else:
                    get_task.cancel()
                    with suppress(asyncio.CancelledError):
                        await get_task
                    await send(
                        {
                            "type": "http.response.body",
                            "body": b": keepalive\n\n",
                            "more_body": True,
                        }
                    )
        finally:
            if not disconnect_task.done():
                disconnect_task.cancel()
                with suppress(asyncio.CancelledError):
                    await disconnect_task
        await send({"type": "http.response.body", "body": b"", "more_body": False})
    finally:
        hub.unsubscribe_sse(sub_q)
