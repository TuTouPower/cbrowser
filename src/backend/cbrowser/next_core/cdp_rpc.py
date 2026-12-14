"""Shared lightweight CDP WebSocket and JSON-RPC transport helpers.

Kept strictly free of heavy core imports (uses only stdlib and lazy ``websockets``)
so ``guest_daemon``, ``agent_executor.transport``, ``chrome_import_cdp``, and the
ASGI CDP tunnel share one wire protocol implementation safely across both containers.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Callable

DEFAULT_CDP_WS_MAX_SIZE = 32 * 1024 * 1024
DEFAULT_CDP_WS_PING_INTERVAL = 10
DEFAULT_CDP_WS_PING_TIMEOUT = 10
_DISCONNECT_MESSAGE = "CDP transport disconnected"


class CdpError(Exception):
    def __init__(self, message: str, code: int | None = None) -> None:
        super().__init__(message)
        self.code = code


class TunnelRejectedError(CdpError):
    """The tunnel filter refused a command (stable cbrowser error)."""


class CdpTimeoutError(CdpError):
    """A CDP command did not answer within its timeout."""


class CdpDisconnectedError(CdpError):
    pass


def decode_cdp_json_text(raw: Any) -> dict[str, Any] | None:
    """Parse a JSON-RPC text/bytes/dict payload, returning None when malformed or non-dict."""
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, (str, bytes)):
        return None
    try:
        parsed = json.loads(raw)
    except (UnicodeDecodeError, ValueError, TypeError):
        return None
    return parsed if isinstance(parsed, dict) else None


def extract_bridge_cdp_payload(event: Any) -> dict[str, Any] | None:
    """Extract a decoded CDP JSON-RPC frame from a coordinator bridge event.

    Raises ``CdpDisconnectedError`` when the bridge closes or signals ``cdp_closed``.
    """
    if event is None:
        raise CdpDisconnectedError("cdp tunnel closed unexpectedly")
    if not isinstance(event, dict):
        return None
    kind = event.get("event")
    if kind == "cdp_closed":
        raise CdpDisconnectedError("cdp tunnel closed")
    if kind == "cdp_message":
        return decode_cdp_json_text(event.get("data"))
    if "id" in event:
        # Tolerate bare JSON-RPC frames from direct in-memory test bridges.
        return event
    return None


async def open_cdp_websocket(
    ws_url: str,
    *,
    headers: dict[str, str] | None = None,
    max_size: int = DEFAULT_CDP_WS_MAX_SIZE,
    ping_interval: int | None = DEFAULT_CDP_WS_PING_INTERVAL,
    ping_timeout: int | None = DEFAULT_CDP_WS_PING_TIMEOUT,
) -> Any:
    """Connect directly to a CDP WebSocket endpoint without inheriting proxy env vars."""
    import websockets

    kwargs: dict[str, Any] = {
        "max_size": max_size,
        "ping_interval": ping_interval,
        "ping_timeout": ping_timeout,
        "proxy": None,
    }
    if headers:
        kwargs["additional_headers"] = headers
    return await websockets.connect(ws_url, **kwargs)


async def bridge_cdp_call(
    bridge: Any,
    request_id: int,
    method: str,
    params: dict[str, Any] | None = None,
    session_id: str | None = None,
    *,
    timeout: float = 15.0,
) -> dict[str, Any]:
    """Execute one sequential JSON-RPC CDP command across a ``CdpBackendBridge``."""
    message: dict[str, Any] = {"id": request_id, "method": method, "params": params or {}}
    if session_id is not None:
        message["sessionId"] = session_id
    await bridge.send_text(json.dumps(message))
    while True:
        try:
            event = await asyncio.wait_for(bridge.incoming.get(), timeout=timeout)
        except TimeoutError as exc:
            raise CdpTimeoutError(f"CDP command {method} timed out after {timeout}s") from exc
        data = extract_bridge_cdp_payload(event)
        if data is None or data.get("id") != request_id:
            continue
        err = CdpClient.response_error(data)
        if err is not None:
            raise err
        return data.get("result") or {}


async def ws_cdp_call(
    ws: Any,
    request_id: int,
    method: str,
    params: dict[str, Any] | None = None,
    *,
    timeout: float = 1.0,
) -> dict[str, Any]:
    """Send a single-connection sequential CDP RPC request on an open WebSocket."""
    await ws.send(json.dumps({"id": request_id, "method": method, "params": params or {}}))
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise CdpTimeoutError(f"CDP command {method} timed out after {timeout}s")
        try:
            raw_resp = await asyncio.wait_for(ws.recv(), timeout=remaining)
        except TimeoutError as exc:
            raise CdpTimeoutError(f"CDP command {method} timed out after {timeout}s") from exc
        resp = decode_cdp_json_text(raw_resp)
        if resp is not None and resp.get("id") == request_id:
            return resp


def _consume_future_exception(fut: asyncio.Future[Any]) -> None:
    if not fut.cancelled():
        fut.exception()


class CdpClient:
    """Minimal concurrent async CDP client: one websocket, one reader task."""

    def __init__(
        self,
        ws_url: str,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.ws_url = ws_url
        self.headers = headers or {}
        self._ws: Any = None
        self._next_id = 0
        self._pending: dict[tuple[str | None, int], asyncio.Future[Any]] = {}
        self._handlers: list[Callable[[dict[str, Any]], None]] = []
        self._reader_task: asyncio.Task[None] | None = None

    def on_event(self, handler: Callable[[dict[str, Any]], None]) -> None:
        self._handlers.append(handler)

    async def connect(self) -> None:
        self._ws = await open_cdp_websocket(self.ws_url, headers=self.headers)
        self._reader_task = asyncio.create_task(self._read_loop())

    def _settle_pending(self) -> None:
        pending = list(self._pending.values())
        self._pending.clear()
        for fut in pending:
            if fut.done():
                continue
            fut.set_exception(CdpDisconnectedError(_DISCONNECT_MESSAGE))
            fut.add_done_callback(_consume_future_exception)

    async def _read_loop(self) -> None:
        try:
            async for raw in self._ws:
                msg = decode_cdp_json_text(raw)
                if msg is None:
                    continue
                msg_id = msg.get("id")
                if isinstance(msg_id, int):
                    key = (msg.get("sessionId"), msg_id)
                    fut = self._pending.pop(key, None)
                    if fut is None:
                        for pending_key in list(self._pending):
                            if pending_key[1] == msg_id:
                                fut = self._pending.pop(pending_key)
                                break
                    if fut is not None and not fut.done():
                        fut.set_result(msg)
                        continue
                if "method" in msg:
                    for handler in list(self._handlers):
                        try:
                            handler(msg)
                        except Exception:  # noqa: BLE001 - handler must not kill reader
                            continue
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - reader death surfaces on next send
            pass
        finally:
            self._settle_pending()

    async def send_request(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        session_id: str | None = None,
    ) -> tuple[tuple[str | None, int], asyncio.Future[Any]]:
        """Send a command without awaiting its response."""
        if self._ws is None:
            raise CdpError("CDP client is not connected")
        self._next_id += 1
        msg_id = self._next_id
        msg: dict[str, Any] = {"id": msg_id, "method": method}
        if params:
            msg["params"] = params
        if session_id is not None:
            msg["sessionId"] = session_id
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[Any] = loop.create_future()
        key = (session_id, msg_id)
        self._pending[key] = fut
        try:
            await self._ws.send(json.dumps(msg))
        except Exception as exc:
            self._settle_pending()
            raise CdpDisconnectedError(_DISCONNECT_MESSAGE) from exc
        return key, fut

    def drop_pending(self, key: tuple[str | None, int]) -> None:
        """Forget a pending command; its late response is ignored."""
        self._pending.pop(key, None)

    @staticmethod
    def response_error(resp: dict[str, Any]) -> Exception | None:
        """Map a command response to an error, or None on success."""
        if "error" not in resp:
            return None
        error = resp["error"] or {}
        message = str(error.get("message", "CDP error"))
        if message.startswith("cbrowser tunnel:"):
            return TunnelRejectedError(message, error.get("code"))
        return CdpError(message, error.get("code"))

    async def send(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        session_id: str | None = None,
        timeout: float = 30.0,
    ) -> dict[str, Any]:
        key, fut = await self.send_request(method, params, session_id)
        try:
            resp = await asyncio.wait_for(fut, timeout=timeout)
        except asyncio.TimeoutError:
            self._pending.pop(key, None)
            raise CdpTimeoutError(f"CDP command {method} timed out after {timeout}s") from None
        error = self.response_error(resp)
        if error is not None:
            raise error
        return resp.get("result", {})

    async def close(self) -> None:
        if self._reader_task is not None:
            self._reader_task.cancel()
            try:
                await self._reader_task
            except asyncio.CancelledError:
                pass
            self._reader_task = None
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:  # noqa: BLE001 - best-effort close
                pass
            self._ws = None
        self._settle_pending()


WAIT_SAFE_CDP_METHODS: frozenset[str] = frozenset(
    {
        "Accessibility.enable",
        "Accessibility.getFullAXTree",
        "Browser.getVersion",
        "DOM.enable",
        "DOM.getDocument",
        "Page.enable",
        "Page.getFrameTree",
        "Runtime.callFunctionOn",
        "Runtime.enable",
        "Runtime.evaluate",
        "Target.attachToTarget",
        "Target.getTargets",
        "Target.setDiscoverTargets",
    }
)


def is_wait_safe_cdp_method(method: str | None) -> bool:
    """Return True iff *method* may run in occluded wait mode without restore."""
    return isinstance(method, str) and method in WAIT_SAFE_CDP_METHODS


def extract_cdp_method(msg: Any) -> str | None:
    """Extract the CDP JSON-RPC ``method`` string from raw text or parsed dict."""
    if isinstance(msg, str):
        parsed = decode_cdp_json_text(msg)
    elif isinstance(msg, dict):
        parsed = msg
    else:
        return None
    if parsed is None:
        return None
    method = parsed.get("method")
    return method if isinstance(method, str) else None


def cdp_requires_window_restore(msg: Any, *, wait_mode: bool) -> bool:
    """Return True unless *wait_mode* is active and *msg* is a wait-safe CDP method."""
    if not wait_mode:
        return True
    return not is_wait_safe_cdp_method(extract_cdp_method(msg))


__all__ = [
    "CdpClient",
    "CdpDisconnectedError",
    "CdpError",
    "CdpTimeoutError",
    "DEFAULT_CDP_WS_MAX_SIZE",
    "DEFAULT_CDP_WS_PING_INTERVAL",
    "DEFAULT_CDP_WS_PING_TIMEOUT",
    "TunnelRejectedError",
    "WAIT_SAFE_CDP_METHODS",
    "bridge_cdp_call",
    "cdp_requires_window_restore",
    "decode_cdp_json_text",
    "extract_bridge_cdp_payload",
    "extract_cdp_method",
    "is_wait_safe_cdp_method",
    "open_cdp_websocket",
    "ws_cdp_call",
]
