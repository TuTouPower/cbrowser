"""Chrome DevTools Protocol (CDP) client, proxy and download capture manager."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import uuid
from pathlib import Path
from typing import Any

import websockets
from websockets.protocol import State

from .download_reconciler import (
    _sha256_file,
    installed_download_keys,
    scan_completed_downloads,
)
from .event_storage import EventStorage
from .protocol import DownloadEventRecord

logger = logging.getLogger("cbrowser.runtime_agent.cdp_proxy")


class CdpProxyManager:
    """Manages CDP loopback connection, download behavior rearm, and client proxying."""

    def __init__(
        self,
        browser_ws_url: str,
        default_download_dir: Path | str,
        profile_id: str,
        runtime_instance_id: str,
        event_storage: EventStorage,
    ) -> None:
        self.browser_ws_url = browser_ws_url
        self.default_download_dir = str(default_download_dir)
        self.profile_id = profile_id
        self.runtime_instance_id = runtime_instance_id
        self.event_storage = event_storage

        self.agent_ws: Any = None
        self._next_cmd_id = 10000
        self.pending_cmd_futures: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self.active_downloads: dict[str, dict[str, Any]] = {}
        self._pending_completions: dict[str, dict[str, Any]] = {}
        self._reconciled_keys: set[tuple[str, str]] = installed_download_keys(
            event_storage
        )
        self.rearm_count = 0
        self._last_rearm_ok = False
        self._rearm_pending_id: int | None = None
        self._rearm_deadline: float | None = None
        self._rearm_ack_timeout_s = 5.0
        self.shutting_down = False
        self._event_listener_task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()
        self._throttled_sessions: dict[str, str] = {}
        self._saved_window_bounds: dict[int, dict[str, Any]] = {}

    @property
    def capture_alive(self) -> bool:
        """An open socket alone does not prove the event receiver is running."""
        return bool(
            not self.shutting_down
            and self.agent_ws is not None
            and self.agent_ws.state is State.OPEN
            and self._event_listener_task is not None
            and not self._event_listener_task.done()
            and self._last_rearm_ok
        )

    async def start(self) -> None:
        """Connect to loopback Chrome CDP and arm default download capture."""
        Path(self.default_download_dir).mkdir(parents=True, exist_ok=True)
        self.agent_ws = await websockets.connect(
            self.browser_ws_url,
            max_size=32 * 1024 * 1024,
            ping_interval=10,
            ping_timeout=10,
        )
        self._event_listener_task = asyncio.create_task(self._listen_events())
        await self.rearm_download_capture()
        self._last_rearm_ok = True
        logger.info("CDP proxy manager connected and armed default download capture")

    def _allocate_cmd_id(self) -> int:
        """Single allocation point for CDP command IDs.

        Synchronous on purpose: no await can interleave between the read
        and the increment, so the reconnect rearm path and send_command
        can never hand out the same ID (review t022_code_f008).
        """
        self._next_cmd_id += 1
        return self._next_cmd_id

    async def send_command(
        self, method: str, params: dict[str, Any] | None = None, timeout: float = 5.0
    ) -> dict[str, Any]:
        """Send a CDP command and strictly await response with matching ID."""
        if not self.agent_ws or self.shutting_down:
            raise RuntimeError("CDP proxy is not connected")

        async with self._lock:
            cid = self._allocate_cmd_id()

        req = {"id": cid, "method": method, "params": params or {}}
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self.pending_cmd_futures[cid] = fut

        try:
            await self.agent_ws.send(json.dumps(req))
            resp = await asyncio.wait_for(fut, timeout=timeout)
        finally:
            self.pending_cmd_futures.pop(cid, None)
            if not fut.done():
                fut.cancel()
        if "error" in resp or "result" not in resp:
            raise RuntimeError("CDP command was not acknowledged")
        return resp

    async def rearm_download_capture(self, timeout: float = 5.0) -> None:
        """Arm or restore default download capture and strictly await CDP ACK."""
        Path(self.default_download_dir).mkdir(parents=True, exist_ok=True)
        resp = await self.send_command(
            "Browser.setDownloadBehavior",
            {
                "behavior": "allowAndName",
                "downloadPath": self.default_download_dir,
                "eventsEnabled": True,
            },
            timeout=timeout,
        )
        self.rearm_count += 1
        logger.info(
            "Download capture rearmed to %s (count=%d, resp=%s)",
            self.default_download_dir,
            self.rearm_count,
            resp,
        )

    async def close_browser(self, timeout: float = 5.0) -> dict[str, Any]:
        """Request Chrome to close gracefully via CDP Browser.close."""
        logger.info("Sending CDP Browser.close command...")
        try:
            return await self.send_command("Browser.close", timeout=timeout)
        except Exception as e:  # noqa: BLE001 - graceful browser close failure returns unconfirmed status safely
            logger.warning("Browser.close was not acknowledged (%s)", type(e).__name__)
            return {"error": "close_unconfirmed"}

    def _throttled_session_map(self) -> dict[str, str]:
        sessions = getattr(self, "_throttled_sessions", None)
        if sessions is None:
            sessions = {}
            self._throttled_sessions = sessions
        return sessions

    def _saved_window_bounds_map(self) -> dict[int, dict[str, Any]]:
        bounds = getattr(self, "_saved_window_bounds", None)
        if bounds is None:
            bounds = {}
            self._saved_window_bounds = bounds
        return bounds

    async def _sync_window_visibility(self, target_ids: list[str], *, active: bool) -> None:
        """Minimize idle windows and restore bounds on consumer arrival so Blink WebContents::WasShown resumes."""
        if not target_ids:
            return
        saved_windows = self._saved_window_bounds_map()
        seen_windows: set[int] = set()
        for target_id in target_ids:
            try:
                win_resp = await self.send_command(
                    "Browser.getWindowForTarget",
                    {"targetId": target_id},
                    timeout=2.0,
                )
            except Exception:  # noqa: BLE001 - best-effort window visibility control
                continue
            result = win_resp.get("result", {}) if isinstance(win_resp, dict) else {}
            window_id = result.get("windowId")
            bounds = result.get("bounds")
            if not isinstance(window_id, int) or window_id in seen_windows:
                continue
            seen_windows.add(window_id)
            bounds_dict = bounds if isinstance(bounds, dict) else {}
            cur_state = bounds_dict.get("windowState")
            try:
                if not active:
                    if cur_state != "minimized":
                        if window_id not in saved_windows and bounds_dict:
                            saved_windows[window_id] = dict(bounds_dict)
                        await self.send_command(
                            "Browser.setWindowBounds",
                            {"windowId": window_id, "bounds": {"windowState": "minimized"}},
                            timeout=2.0,
                        )
                    continue

                saved = saved_windows.pop(window_id, None)
                if cur_state != "minimized":
                    await self.send_command(
                        "Browser.setWindowBounds",
                        {"windowId": window_id, "bounds": {"windowState": "minimized"}},
                        timeout=2.0,
                    )
                await self.send_command(
                    "Browser.setWindowBounds",
                    {"windowId": window_id, "bounds": {"windowState": "normal"}},
                    timeout=2.0,
                )
                target_state = (
                    saved.get("windowState") if isinstance(saved, dict) else cur_state
                )
                if target_state in ("maximized", "fullscreen"):
                    await self.send_command(
                        "Browser.setWindowBounds",
                        {"windowId": window_id, "bounds": {"windowState": target_state}},
                        timeout=2.0,
                    )
                elif isinstance(saved, dict):
                    restore_bounds = {
                        k: saved[k]
                        for k in ("left", "top", "width", "height")
                        if isinstance(saved.get(k), int)
                    }
                    if restore_bounds:
                        await self.send_command(
                            "Browser.setWindowBounds",
                            {"windowId": window_id, "bounds": restore_bounds},
                            timeout=2.0,
                        )
            except Exception:  # noqa: BLE001 - window bounds transition best-effort
                continue

    async def set_consumer_active(self, active: bool) -> dict[str, Any]:
        """t113 AC-008: apply or lift background tab throttling/freezing via CDP."""
        if not self.agent_ws or self.shutting_down:
            return {"status": "disconnected", "targets": 0}
        try:
            targets_resp = await self.send_command("Target.getTargets", timeout=3.0)
        except Exception as exc:  # noqa: BLE001 - best-effort lifecycle control
            return {"status": "error", "error": type(exc).__name__, "targets": 0}

        throttled_sessions = self._throttled_session_map()
        rate = 1 if active else float(os.environ.get("CBROWSER_IDLE_CPU_THROTTLING_RATE", "4"))
        page_target_ids: list[str] = []
        updated = 0
        for info in targets_resp.get("result", {}).get("targetInfos", ()):
            if info.get("type") != "page":
                continue
            target_id = info.get("targetId")
            if not isinstance(target_id, str) or not target_id:
                continue
            page_target_ids.append(target_id)
            session_id: str | None = throttled_sessions.pop(target_id, None)
            reused = session_id is not None
            try:
                if session_id is None:
                    att = await self.send_command(
                        "Target.attachToTarget",
                        {"targetId": target_id, "flatten": True},
                        timeout=3.0,
                    )
                    session_id = att.get("result", {}).get("sessionId")
                if not isinstance(session_id, str):
                    continue
                commands = (
                    ("Emulation.setFocusEmulationEnabled", {"enabled": bool(active)}),
                    ("Emulation.setCPUThrottlingRate", {"rate": rate}),
                )
                try:
                    for method, params in commands:
                        await self._send_session_command(session_id, method, params)
                except Exception:
                    if not reused:
                        raise
                    att = await self.send_command(
                        "Target.attachToTarget",
                        {"targetId": target_id, "flatten": True},
                        timeout=3.0,
                    )
                    session_id = att.get("result", {}).get("sessionId")
                    if not isinstance(session_id, str):
                        continue
                    for method, params in commands:
                        await self._send_session_command(session_id, method, params)
                if not active:
                    # Keep CDP session open so Emulation throttling persists while idle.
                    throttled_sessions[target_id] = session_id
                    session_id = None
                updated += 1
            except Exception:  # noqa: BLE001 - target may close or disallow command
                continue
            finally:
                if isinstance(session_id, str):
                    try:
                        await self.send_command(
                            "Target.detachFromTarget",
                            {"sessionId": session_id},
                            timeout=2.0,
                        )
                    except Exception:  # noqa: BLE001
                        pass
        await self._sync_window_visibility(page_target_ids, active=bool(active))
        status_val = "error" if (page_target_ids and updated == 0) else "ok"
        return {
            "status": status_val,
            "active": bool(active),
            "targets": updated,
            "throttling_rate": rate,
        }

    async def _send_session_command(
        self,
        session_id: str,
        method: str,
        params: dict[str, Any] | None = None,
        timeout: float = 3.0,
    ) -> dict[str, Any]:
        if not self.agent_ws or self.shutting_down:
            raise RuntimeError("CDP proxy is not connected")
        async with self._lock:
            cid = self._allocate_cmd_id()
        req = {
            "id": cid,
            "sessionId": session_id,
            "method": method,
            "params": params or {},
        }
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self.pending_cmd_futures[cid] = fut
        try:
            await self.agent_ws.send(json.dumps(req))
            resp = await asyncio.wait_for(fut, timeout=timeout)
            if "error" in resp or "result" not in resp:
                raise RuntimeError("CDP command was not acknowledged")
            return resp
        finally:
            self.pending_cmd_futures.pop(cid, None)
            if not fut.done():
                fut.cancel()

    async def _listen_events(self) -> None:
        """Read CDP messages, isolating bad frames and reconnecting with backoff."""
        delay = 1.0
        while not self.shutting_down:
            try:
                async for raw_msg in self.agent_ws:
                    try:
                        msg = json.loads(raw_msg)
                        msg_id = msg.get("id")
                        if (
                            self._rearm_pending_id is not None
                            and self._rearm_deadline is not None
                            and time.monotonic() > self._rearm_deadline
                        ):
                            # The rearm ACK window (aligned with the
                            # initial path's 5s timeout) has closed: a
                            # late ACK must not resurrect health for a
                            # capture state nobody can date anymore.
                            logger.warning(
                                "Reconnect rearm ACK timed out; capture "
                                "stays unhealthy"
                            )
                            self._rearm_pending_id = None
                            self._rearm_deadline = None
                        if (
                            self._rearm_pending_id is not None
                            and msg_id == self._rearm_pending_id
                        ):
                            self._rearm_pending_id = None
                            self._rearm_deadline = None
                            if "result" in msg and "error" not in msg:
                                self.rearm_count += 1
                                self._last_rearm_ok = True
                                logger.info(
                                    "Download capture rearmed after reconnect "
                                    "(count=%d)",
                                    self.rearm_count,
                                )
                            else:
                                logger.warning(
                                    "Reconnect rearm was not acknowledged "
                                    "successfully; capture stays unhealthy"
                                )
                        if msg_id in self.pending_cmd_futures:
                            fut = self.pending_cmd_futures.pop(msg_id)
                            if not fut.done():
                                fut.set_result(msg)

                        method = msg.get("method", "")
                        if method == "Browser.downloadWillBegin":
                            await self._handle_download_will_begin(
                                msg.get("params", {})
                            )
                        elif method == "Browser.downloadProgress":
                            await self._handle_download_progress(msg.get("params", {}))
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:  # noqa: BLE001 - one malformed frame must not stop the event stream
                        logger.warning(
                            "Ignored malformed CDP event frame (%s)",
                            type(exc).__name__,
                        )
                        continue
                if self.shutting_down:
                    break
                self._last_rearm_ok = False
                logger.warning("CDP event channel closed; reconnecting")
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - connection failure handled by reconnect loop
                if self.shutting_down:
                    break
                self._last_rearm_ok = False
                logger.error("CDP event listener error (%s)", type(exc).__name__)
            finally:
                for future in self.pending_cmd_futures.values():
                    if not future.done():
                        if self.shutting_down:
                            future.cancel()
                        else:
                            future.set_exception(
                                RuntimeError("CDP event channel closed")
                            )
                self.pending_cmd_futures.clear()
                self._throttled_session_map().clear()
                self._rearm_pending_id = None
                self._rearm_deadline = None

            if self.shutting_down:
                break
            await asyncio.sleep(delay)
            delay = min(delay * 2.0, 30.0)
            try:
                self.agent_ws = await websockets.connect(
                    self.browser_ws_url,
                    max_size=32 * 1024 * 1024,
                    ping_interval=10,
                    ping_timeout=10,
                )
                # This coroutine is the only reader of CDP responses; sending
                # the rearm without awaiting its ACK avoids self-deadlock. The
                # command ID is recorded and health is only restored when this
                # same reader consumes a matching successful ACK; an error
                # ACK, a missing ACK or another disconnect keeps the capture
                # unhealthy.
                self._rearm_pending_id = self._allocate_cmd_id()
                self._rearm_deadline = time.monotonic() + self._rearm_ack_timeout_s
                await self.agent_ws.send(
                    json.dumps(
                        {
                            "id": self._rearm_pending_id,
                            "method": "Browser.setDownloadBehavior",
                            "params": {
                                "behavior": "allowAndName",
                                "downloadPath": self.default_download_dir,
                                "eventsEnabled": True,
                            },
                        }
                    )
                )
                delay = 1.0
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - reconnect failure retried by backoff
                logger.error(
                    "CDP reconnect failed (%s); retrying in %.1fs",
                    type(exc).__name__,
                    delay,
                )

    async def _handle_download_will_begin(self, params: dict[str, Any]) -> None:
        guid = params.get("guid", "")
        url = params.get("url")
        suggested_filename = params.get("suggestedFilename")
        self.active_downloads[guid] = {
            "guid": guid,
            "url": url,
            "suggested_filename": suggested_filename,
            "download_path": str(Path(self.default_download_dir) / guid),
            "state": "in_progress",
            "received_bytes": 0,
            "total_bytes": 0,
        }
        event = DownloadEventRecord(
            event_id=f"dl_begin_{uuid.uuid4().hex[:16]}",
            profile_id=self.profile_id,
            runtime_instance_id=self.runtime_instance_id,
            guid=guid,
            url=url,
            suggested_filename=suggested_filename,
            download_path=self.active_downloads[guid]["download_path"],
            state="in_progress",
            received_bytes=0,
            total_bytes=0,
            size_bytes=0,
        )
        self.event_storage.save_download_event(event)

        # A terminal progress event may have arrived before will-begin (CDP
        # event reordering, e.g. when an extra CDP session is opened during
        # browser startup). Flush the held completion now that the real
        # suggested filename is known.
        pending = self._pending_completions.pop(guid, None)
        if pending is not None:
            await self._handle_download_progress(pending)

    async def _handle_download_progress(self, params: dict[str, Any]) -> None:
        guid = params.get("guid", "")
        state = params.get("state", "in_progress")
        received = int(params.get("receivedBytes", 0))
        total = int(params.get("totalBytes", 0))

        dl = self.active_downloads.get(guid)
        if dl:
            dl["received_bytes"] = received
            dl["total_bytes"] = total
            dl["state"] = state

        if state in ("completed", "canceled"):
            if dl is None:
                # downloadWillBegin has not arrived yet. Recording a
                # completion now would leave suggested_filename empty and
                # force the forwarder to name the artifact after the CDP
                # guid. Hold it until will-begin supplies the real name.
                self._pending_completions[guid] = dict(params)
                logger.info(
                    "Held download completion pending will-begin: %s", guid
                )
                return
            candidate = params.get("filePath") or (
                dl.get("download_path")
                if dl
                else str(Path(self.default_download_dir) / guid)
            )
            captured_path = None
            if candidate:
                try:
                    path = Path(candidate).resolve()
                    if (
                        path.is_relative_to(Path(self.default_download_dir).resolve())
                        and path.is_file()
                    ):
                        captured_path = str(path)
                except (OSError, ValueError):
                    pass
            size_bytes = 0
            sha256 = None
            if captured_path is not None:
                try:
                    size_bytes = Path(captured_path).stat().st_size
                    sha256 = await asyncio.to_thread(_sha256_file, Path(captured_path))
                except OSError:
                    captured_path = None
            event = DownloadEventRecord(
                event_id=f"dl_{state}_{uuid.uuid4().hex[:16]}",
                profile_id=self.profile_id,
                runtime_instance_id=self.runtime_instance_id,
                guid=guid,
                url=dl.get("url") if dl else None,
                suggested_filename=dl.get("suggested_filename") if dl else None,
                download_path=captured_path,
                state="completed" if state == "completed" else "canceled",
                received_bytes=received,
                total_bytes=total,
                size_bytes=size_bytes,
                sha256=sha256,
            )
            self.event_storage.save_download_event(event)
            if captured_path and sha256:
                self._reconciled_keys.add((captured_path, sha256))
            self.active_downloads.pop(guid, None)

    async def reconcile_downloads(self) -> None:
        """Backfill completed files that have no matching CDP completion event.

        Files still tracked by an in-flight CDP download are skipped: the
        will-begin event owns the real filename, and a scan backfill would
        race it (t035 t008 regression). After an Agent restart there are no
        in-flight CDP downloads, so genuinely orphaned files are still
        backfilled.
        """
        skip = {
            str(Path(dl["download_path"]).resolve())
            for dl in self.active_downloads.values()
            if dl.get("download_path")
        }
        await scan_completed_downloads(
            self.default_download_dir,
            self.profile_id,
            self.runtime_instance_id,
            self.event_storage,
            existing_keys=self._reconciled_keys,
            skip_paths=skip,
        )

    async def close(self) -> None:
        """Clean shutdown of CDP manager."""
        self.shutting_down = True
        if self._event_listener_task:
            self._event_listener_task.cancel()
            try:
                await self._event_listener_task
            except asyncio.CancelledError:
                pass
        if self.agent_ws:
            await self.agent_ws.close()
        for fut in self.pending_cmd_futures.values():
            if not fut.done():
                fut.cancel()
        self.pending_cmd_futures.clear()
        self._rearm_pending_id = None
        self._last_rearm_ok = False
        logger.info("CDP proxy manager closed")
