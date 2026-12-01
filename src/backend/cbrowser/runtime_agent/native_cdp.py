"""Minimal native CDP client for Browser initialization and lifecycle (t113 AC-006).

Replaces the Playwright Node driver completely. A single browser-level
WebSocket connection manages page creation, JS evaluation with
``awaitPromise``, ``Browser.getVersion``, credentialed HTTP proxy auth via
``Fetch.authRequired``, and CloakBrowser license denial propagation without
spawning any Node process.
"""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import itertools
import json
import logging
import os
import signal
import subprocess
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

import websockets
from cloakbrowser.browser import _denial_license_error

logger = logging.getLogger("cbrowser.runtime_agent.native_cdp")

# The CDP Fetch domain has no request-finished event: authRequired and
# requestPaused are the only request events (Chromium 146). Auth state is
# therefore removed by the explicit terminal signals we do receive
# (requestPaused after auth, a repeated auth challenge, target destroy or
# detach) and is additionally bounded/TTL-expired so a request without a
# follow-up event cannot grow the set forever.
_AUTH_ATTEMPT_MAX = 1024
_AUTH_CANCELLED_MAX = 256
_AUTH_STATE_TTL_SECONDS = 300.0
_SESSION_TOMBSTONE_MAX = 1024
_SESSION_TOMBSTONE_TTL_SECONDS = 300.0


@dataclass
class CdpResult:
    value: Any
    exception: str | None = None


@dataclass(frozen=True)
class ConsoleMessage:
    text: str
    type: str = "log"


def _format_console_args(args: Any) -> str:
    parts: list[str] = []
    if not isinstance(args, list):
        return ""
    for item in args:
        if not isinstance(item, dict):
            parts.append(str(item))
        elif "value" in item:
            parts.append(str(item["value"]))
        elif "description" in item:
            parts.append(str(item["description"]))
        elif "type" in item:
            parts.append(str(item["type"]))
    return " ".join(parts)


def _build_eval_expression(expression: str, arg: Any = None) -> str:
    """Wrap a JS expression or function literal to behave like Playwright evaluate."""
    cleaned = expression.strip()
    if cleaned.endswith(";") and not cleaned.startswith("{"):
        cleaned = cleaned[:-1].strip()
    arg_invocation = f"({json.dumps(arg)})" if arg is not None else "()"
    return (
        "(async () => {\n"
        f"  const __target = ({cleaned});\n"
        f"  return typeof __target === 'function' ? await __target{arg_invocation} : await __target;\n"
        "})()"
    )


class NativeCdpPage:
    """A single CDP target implementing the Page surface used by BrowserRunner."""

    def __init__(self, ctx: "NativeCdpContext", session_id: str, target_id: str) -> None:
        self._ctx = ctx
        self._session = session_id
        self._target = target_id
        self._listeners: dict[str, list[Any]] = {}
        self._listener_tasks: set[asyncio.Task[Any]] = set()
        self._dom_loaded = asyncio.Event()
        self._load_event = asyncio.Event()
        self._runtime_enabled = False
        self._runtime_enable_task: asyncio.Task[Any] | None = None

    async def _send(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        return await self._ctx._send(method, params, session_id=self._session)

    async def _ensure_runtime_enabled(self) -> None:
        if self._runtime_enabled:
            return
        await self._send("Runtime.enable")
        self._runtime_enabled = True

    def on(self, event: str, handler: Any) -> None:
        """Register an event callback matching Playwright's ``page.on(...)``."""
        handlers = self._listeners.setdefault(event, [])
        if handler not in handlers:
            handlers.append(handler)
        if event == "console" and not self._runtime_enabled and self._runtime_enable_task is None:
            with contextlib.suppress(RuntimeError):
                loop = asyncio.get_running_loop()
                task = loop.create_task(self._ensure_runtime_enabled())
                self._runtime_enable_task = task
                self._listener_tasks.add(task)
                task.add_done_callback(self._listener_tasks.discard)

    def remove_listener(self, event: str, handler: Any) -> None:
        """Remove a previously registered callback."""
        handlers = self._listeners.get(event)
        if not handlers:
            return
        self._listeners[event] = [h for h in handlers if h is not handler]

    def _on_cdp_event(self, method: str, params: dict[str, Any]) -> None:
        if method == "Page.domContentEventFired":
            self._dom_loaded.set()
            return
        if method == "Page.loadEventFired":
            self._load_event.set()
            return
        if method == "Runtime.consoleAPICalled":
            callbacks = list(self._listeners.get("console", ()))
            if not callbacks:
                return
            msg = ConsoleMessage(
                text=_format_console_args(params.get("args")),
                type=str(params.get("type") or "log"),
            )
            for cb in callbacks:
                try:
                    res = cb(msg)
                    if inspect.isawaitable(res):
                        task = asyncio.create_task(res)
                        self._listener_tasks.add(task)
                        task.add_done_callback(self._listener_tasks.discard)
                except Exception:  # noqa: BLE001 - listener errors never break CDP recv
                    logger.debug("Native CDP listener failed", exc_info=True)

    async def goto(
        self,
        url: str,
        *,
        wait_until: str | None = None,
        timeout: float | None = 30000,
    ) -> None:
        if self._runtime_enable_task is not None:
            with contextlib.suppress(Exception):
                await self._runtime_enable_task
            self._runtime_enable_task = None
        if self._listeners.get("console") and not self._runtime_enabled:
            await self._ensure_runtime_enabled()
        await self._send("Page.enable")
        self._dom_loaded.clear()
        self._load_event.clear()
        nav = await self._send("Page.navigate", {"url": url})
        error_text = nav.get("errorText")
        if error_text:
            raise RuntimeError(f"Page.navigate failed: {error_text}")
        if wait_until in (None, "commit"):
            return
        timeout_sec = 30.0 if timeout is None else max(0.05, float(timeout) / 1000.0)
        if wait_until == "domcontentloaded":
            await asyncio.wait_for(self._dom_loaded.wait(), timeout=timeout_sec)
        elif wait_until in ("load", "networkidle"):
            await asyncio.wait_for(self._load_event.wait(), timeout=timeout_sec)
        else:
            raise ValueError(f"Unsupported wait_until={wait_until!r}")

    async def wait_for_timeout(self, timeout_ms: float) -> None:
        await asyncio.sleep(max(0.0, float(timeout_ms) / 1000.0))

    async def evaluate(self, expression: str, arg: Any = None) -> Any:
        if self._runtime_enable_task is not None:
            with contextlib.suppress(Exception):
                await self._runtime_enable_task
            self._runtime_enable_task = None
        result = await self._send(
            "Runtime.evaluate",
            {
                "expression": _build_eval_expression(expression, arg),
                "awaitPromise": True,
                "returnByValue": True,
                "userGesture": True,
            },
        )
        if result.get("exceptionDetails"):
            exc = result["exceptionDetails"].get("text", "CDP evaluate exception")
            raise RuntimeError(exc)
        return result.get("result", {}).get("value")

    async def send(self, method: str, params: dict[str, Any] | None = None) -> Any:
        """Send a CDP command on this page's session."""
        return await self._send(method, params)

    async def detach(self) -> None:
        """Detach helper matching Playwright CDPSession contract."""
        return None

    async def close(self) -> None:
        for task in list(self._listener_tasks):
            task.cancel()
        if self._listener_tasks:
            await asyncio.gather(*self._listener_tasks, return_exceptions=True)
        self._ctx._remove_page(self._target)
        try:
            await self._ctx._send("Target.closeTarget", {"targetId": self._target})
        except Exception:  # noqa: BLE001 - target may already be gone
            pass


def _signal_process_tree(proc: Any, sig: signal.Signals) -> None:
    """Signal the detached Chrome process group when isolated, else the process."""
    pid = getattr(proc, "pid", None)
    if isinstance(pid, int) and pid > 0:
        with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
            pgid = os.getpgid(pid)
            if pgid > 0 and pgid != os.getpgrp():
                os.killpg(pgid, sig)
                return
    method_name = "terminate" if sig == signal.SIGTERM else "kill"
    method = getattr(proc, method_name, None)
    if callable(method):
        with contextlib.suppress(ProcessLookupError):
            method()


class NativeCdpContext:
    """Browser-level CDP connection replacing Playwright's BrowserContext."""

    def __init__(
        self,
        ws: Any,
        *,
        chrome_proc: asyncio.subprocess.Process | subprocess.Popen[Any] | None = None,
        denial_path: str | None = None,
        proxy_auth: tuple[str, str] | None = None,
    ) -> None:
        self._ws = ws
        self._chrome_proc = chrome_proc
        self._denial_path = denial_path
        self._proxy_auth = proxy_auth
        self._ids = itertools.count(1)
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._pages: list[NativeCdpPage] = []
        self._attached_sessions: set[str] = set()
        self._fetch_enabled: set[str] = set()
        self._session_targets: dict[str, str] = {}
        self._dead_sessions: OrderedDict[str, float] = OrderedDict()
        self._dead_targets: OrderedDict[str, float] = OrderedDict()
        self._auth_attempted: OrderedDict[tuple[str, str], float] = OrderedDict()
        self._auth_cancelled: OrderedDict[tuple[str, str], float] = OrderedDict()
        self._background_tasks: set[asyncio.Task[Any]] = set()
        self._recv_task: asyncio.Task[None] = asyncio.create_task(
            self._recv_loop(), name="native_cdp_recv"
        )

    @property
    def pages(self) -> list[NativeCdpPage]:
        return list(self._pages)

    def _prune_dead_state(self, now: float) -> None:
        for store in (self._dead_sessions, self._dead_targets):
            expired = [key for key, deadline in store.items() if deadline <= now]
            for key in expired:
                store.pop(key, None)
            while len(store) > _SESSION_TOMBSTONE_MAX:
                store.popitem(last=False)

    def _mark_dead(
        self,
        *,
        session_id: str | None = None,
        target_id: str | None = None,
    ) -> None:
        now = time.monotonic()
        if session_id is not None:
            self._dead_sessions[session_id] = now + _SESSION_TOMBSTONE_TTL_SECONDS
            self._dead_sessions.move_to_end(session_id)
        if target_id is not None:
            self._dead_targets[target_id] = now + _SESSION_TOMBSTONE_TTL_SECONDS
            self._dead_targets.move_to_end(target_id)
        self._prune_dead_state(now)

    def _forget_session(
        self, session_id: str, *, dead: bool = False
    ) -> None:
        self._attached_sessions.discard(session_id)
        self._fetch_enabled.discard(session_id)
        self._session_targets.pop(session_id, None)
        for store in (self._auth_attempted, self._auth_cancelled):
            for state_key in [key for key in store if key[0] == session_id]:
                store.pop(state_key, None)
        if dead:
            self._mark_dead(session_id=session_id)

    def _remove_page(self, target_id: str) -> None:
        removed = [p for p in self._pages if p._target == target_id]
        self._pages = [p for p in self._pages if p._target != target_id]
        for page in removed:
            self._forget_session(page._session, dead=True)
        for session_id, mapped_target in list(self._session_targets.items()):
            if mapped_target == target_id:
                self._forget_session(session_id, dead=True)
        self._mark_dead(target_id=target_id)

    def _detach_session(self, session_id: str) -> None:
        self._pages = [p for p in self._pages if p._session != session_id]
        self._forget_session(session_id, dead=True)

    def _track_session(
        self,
        session_id: str,
        target_id: str | None = None,
        *,
        allow_revive: bool = False,
    ) -> bool:
        now = time.monotonic()
        self._prune_dead_state(now)
        if allow_revive:
            self._dead_sessions.pop(session_id, None)
            if target_id is not None:
                self._dead_targets.pop(target_id, None)
        if session_id in self._dead_sessions:
            return False
        if target_id is not None and target_id in self._dead_targets:
            return False
        self._attached_sessions.add(session_id)
        if target_id is not None:
            self._session_targets[session_id] = target_id
        return True

    def _prune_auth_state(self, now: float) -> None:
        for store, limit in (
            (self._auth_attempted, _AUTH_ATTEMPT_MAX),
            (self._auth_cancelled, _AUTH_CANCELLED_MAX),
        ):
            expired = [
                state_key for state_key, deadline in store.items() if deadline <= now
            ]
            for state_key in expired:
                store.pop(state_key, None)
            while len(store) > limit:
                store.popitem(last=False)

    def _check_license_denial(self) -> None:
        if self._denial_path:
            lic = _denial_license_error(self._denial_path)
            if lic is not None:
                raise lic

    async def _initialize(self) -> None:
        if self._proxy_auth is not None:
            await self._send(
                "Target.setAutoAttach",
                {"autoAttach": True, "waitForDebuggerOnStart": False, "flatten": True},
            )
        targets = await self._send("Target.getTargets")
        for info in targets.get("targetInfos", ()):
            if info.get("type") == "page" and info.get("targetId"):
                await self._attach_target(info["targetId"])

    async def _attach_target(self, target_id: str) -> NativeCdpPage:
        for page in self._pages:
            if page._target == target_id:
                return page
        attached = await self._send(
            "Target.attachToTarget", {"targetId": target_id, "flatten": True}
        )
        session_id = attached["sessionId"]
        page = NativeCdpPage(self, session_id, target_id)
        self._pages.append(page)
        # An explicit attach command is authoritative: Chrome never reuses a
        # target/session id, but tests and reconnect paths may model reuse.
        # Late auto-attach events still cannot revive a retired session.
        self._track_session(session_id, target_id, allow_revive=True)
        await self._enable_proxy_fetch(session_id)
        return page

    async def _enable_proxy_fetch(self, session_id: str) -> None:
        if self._proxy_auth is None:
            return
        if session_id not in self._attached_sessions:
            return
        if session_id in self._fetch_enabled:
            return
        self._fetch_enabled.add(session_id)
        with contextlib.suppress(Exception):
            await self._send(
                "Fetch.enable",
                {"patterns": [{"urlPattern": "*"}], "handleAuthRequests": True},
                session_id=session_id,
            )

    async def _handle_event(self, payload: dict[str, Any]) -> None:
        method = payload.get("method")
        params = payload.get("params") or {}
        session_id = payload.get("sessionId")
        if method == "Target.targetDestroyed":
            target_id = params.get("targetId")
            if isinstance(target_id, str):
                self._remove_page(target_id)
            return
        if method == "Target.detachedFromTarget":
            detached_id = params.get("sessionId")
            if isinstance(detached_id, str):
                self._detach_session(detached_id)
            return
        if self._proxy_auth is None:
            return
        if method == "Target.attachedToTarget":
            sid = params.get("sessionId")
            target_id = (params.get("targetInfo") or {}).get("targetId")
            if isinstance(sid, str) and self._track_session(
                sid, target_id if isinstance(target_id, str) else None
            ):
                await self._enable_proxy_fetch(sid)
        elif method == "Fetch.authRequired":
            request_id = params.get("requestId")
            if isinstance(request_id, str) and isinstance(session_id, str):
                if session_id not in self._attached_sessions:
                    return
                now = time.monotonic()
                state_key = (session_id, request_id)
                self._prune_auth_state(now)
                if state_key in self._auth_cancelled:
                    self._auth_cancelled[state_key] = now + _AUTH_STATE_TTL_SECONDS
                    self._auth_cancelled.move_to_end(state_key)
                    auth_response = {"response": "CancelAuth"}
                elif state_key in self._auth_attempted:
                    self._auth_attempted.pop(state_key, None)
                    self._auth_cancelled[state_key] = now + _AUTH_STATE_TTL_SECONDS
                    self._auth_cancelled.move_to_end(state_key)
                    auth_response = {"response": "CancelAuth"}
                else:
                    self._auth_attempted[state_key] = now + _AUTH_STATE_TTL_SECONDS
                    self._auth_attempted.move_to_end(state_key)
                    username, password = self._proxy_auth
                    auth_response = {
                        "response": "ProvideCredentials",
                        "username": username,
                        "password": password,
                    }
                self._prune_auth_state(now)
                with contextlib.suppress(Exception):
                    await self._send(
                        "Fetch.continueWithAuth",
                        {"requestId": request_id, "authChallengeResponse": auth_response},
                        session_id=session_id,
                    )
        elif method == "Fetch.requestPaused":
            request_id = params.get("requestId")
            if isinstance(request_id, str) and isinstance(session_id, str):
                if session_id not in self._attached_sessions:
                    return
                state_key = (session_id, request_id)
                if state_key in self._auth_attempted:
                    now = time.monotonic()
                    self._auth_attempted.pop(state_key, None)
                    self._auth_cancelled[state_key] = now + _AUTH_STATE_TTL_SECONDS
                    self._auth_cancelled.move_to_end(state_key)
                    self._prune_auth_state(now)
                with contextlib.suppress(Exception):
                    await self._send(
                        "Fetch.continueRequest",
                        {"requestId": request_id},
                        session_id=session_id,
                    )

    async def _recv_loop(self) -> None:
        try:
            while True:
                raw = await self._ws.recv()
                payload = json.loads(raw)
                msg_id = payload.get("id")
                if msg_id is not None:
                    fut = self._pending.pop(msg_id, None)
                    if fut is not None and not fut.done():
                        fut.set_result(payload)
                elif "method" in payload:
                    method = payload.get("method")
                    session_id = payload.get("sessionId")
                    params = payload.get("params") or {}
                    if isinstance(session_id, str) and isinstance(method, str):
                        for page in self._pages:
                            if page._session == session_id:
                                page._on_cdp_event(method, params)
                                break
                    if method == "Target.targetDestroyed":
                        target_id = params.get("targetId")
                        if isinstance(target_id, str):
                            self._remove_page(target_id)
                    elif method == "Target.detachedFromTarget":
                        detached_id = params.get("sessionId")
                        if isinstance(detached_id, str):
                            self._detach_session(detached_id)
                    elif (
                        method == "Target.attachedToTarget"
                        and self._proxy_auth is not None
                    ):
                        sid = params.get("sessionId")
                        target_id = (params.get("targetInfo") or {}).get("targetId")
                        if isinstance(sid, str) and self._track_session(
                            sid, target_id if isinstance(target_id, str) else None
                        ):
                            task = asyncio.create_task(self._handle_event(payload))
                            self._background_tasks.add(task)
                            task.add_done_callback(self._background_tasks.discard)
                    elif self._proxy_auth is not None:
                        task = asyncio.create_task(self._handle_event(payload))
                        self._background_tasks.add(task)
                        task.add_done_callback(self._background_tasks.discard)
        except Exception as exc:  # noqa: BLE001 - unblock pending CDP waiters on WS close
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(RuntimeError(f"CDP connection closed: {type(exc).__name__}"))
            self._pending.clear()

    async def _send(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        self._check_license_denial()
        msg_id = next(self._ids)
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending[msg_id] = fut
        body: dict[str, Any] = {"id": msg_id, "method": method, "params": params or {}}
        if session_id is not None:
            body["sessionId"] = session_id
        try:
            await self._ws.send(json.dumps(body))
            payload = await asyncio.wait_for(fut, timeout=30)
        except Exception as exc:
            self._pending.pop(msg_id, None)
            self._check_license_denial()
            raise exc
        self._check_license_denial()
        if "error" in payload:
            raise RuntimeError(f"CDP {method} failed: {payload['error']}")
        return payload.get("result", {})

    async def new_page(self) -> NativeCdpPage:
        target = await self._send("Target.createTarget", {"url": "about:blank"})
        return await self._attach_target(target["targetId"])

    async def new_cdp_session(self, page: Any) -> NativeCdpPage:
        return page

    async def version(self) -> dict[str, Any]:
        return await self._send("Browser.getVersion")

    async def close(self) -> None:
        proc = self._chrome_proc
        self._chrome_proc = None
        if not self._recv_task.done() and proc is not None and proc.returncode is None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self._send("Browser.close"), timeout=3.0)
        for task in list(self._background_tasks):
            task.cancel()
        if self._background_tasks:
            await asyncio.gather(*self._background_tasks, return_exceptions=True)
        for page in list(self._pages):
            for ltask in list(page._listener_tasks):
                ltask.cancel()
            if page._listener_tasks:
                await asyncio.gather(*page._listener_tasks, return_exceptions=True)
        if not self._recv_task.done():
            self._recv_task.cancel()
            await asyncio.gather(self._recv_task, return_exceptions=True)
        with contextlib.suppress(Exception):
            await self._ws.close()
        if proc is not None and proc.returncode is None:
            wait_fn = getattr(proc, "wait", None)
            if callable(wait_fn):
                with contextlib.suppress(TimeoutError, subprocess.TimeoutExpired, Exception):
                    res = wait_fn() if inspect.iscoroutinefunction(wait_fn) else None
                    if res is not None:
                        await asyncio.wait_for(res, timeout=5.0)
                    else:
                        await asyncio.to_thread(proc.wait, 5.0)
            if proc.returncode is None:
                _signal_process_tree(proc, signal.SIGTERM)
                if callable(wait_fn):
                    try:
                        res = wait_fn() if inspect.iscoroutinefunction(wait_fn) else None
                        if res is not None:
                            await asyncio.wait_for(res, timeout=3.0)
                        else:
                            await asyncio.to_thread(proc.wait, 3.0)
                    except (TimeoutError, subprocess.TimeoutExpired):
                        _signal_process_tree(proc, signal.SIGKILL)
                        with contextlib.suppress(Exception):
                            if inspect.iscoroutinefunction(wait_fn):
                                await asyncio.wait_for(proc.wait(), timeout=2.0)
                            else:
                                await asyncio.to_thread(proc.wait, 2.0)


async def connect_native_cdp(
    browser_ws_url: str,
    *,
    chrome_proc: asyncio.subprocess.Process | subprocess.Popen[Any] | None = None,
    denial_path: str | None = None,
    proxy_auth: tuple[str, str] | None = None,
) -> NativeCdpContext:
    """Connect to Chrome's browser-level WebSocket debugger endpoint."""
    ws = await websockets.connect(
        browser_ws_url,
        max_size=None,
        open_timeout=10,
        ping_interval=None,
    )
    ctx = NativeCdpContext(
        ws,
        chrome_proc=chrome_proc,
        denial_path=denial_path,
        proxy_auth=proxy_auth,
    )
    await ctx._initialize()
    return ctx
