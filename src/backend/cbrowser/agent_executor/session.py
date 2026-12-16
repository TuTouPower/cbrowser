"""Executor session: one CLI run over one authenticated CDP tunnel.

Transport is raw CDP over the automation websocket (no Playwright in the
production path: Playwright does not expose targetId, which is the
identity primitive for adopt, ledger and ref validation).  Trusted input
goes through the CDP Input domain only (t029 adopted input path); no
synthetic-event fallback, no global probe variables.

Dialog listeners are attached at attach time, before any action on the
page, and dialog answers travel on their own command ids, so a pending
trigger command can never block its own dialog answer (p032).
"""

from __future__ import annotations

import asyncio
import base64
import logging
import time
from pathlib import Path
from typing import Any

from .dialogs import DialogRecord, DialogTracker, permission_needs_human_payload
from .ledger import PageLedger, PageRecord
from .refs import (
    RefEntry,
    RefStaleError,
    build_snapshot,
    find_frame as _find_frame,
    map_iframe_frames,
    validate_ref,
    walk_dom_tree as _walk_dom_tree,
    walk_frame_tree as _walk_frame_tree,
    walk_frame_urls as _walk_frame_urls,
)
from .transport import CdpClient, CdpDisconnectedError, CdpError, CdpTimeoutError

logger = logging.getLogger(__name__)


class SessionError(CdpError):
    """Executor session failure with a stable CLI error code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.error_code = code


_KEY_SPECS: dict[str, tuple[str, str, int, str | None]] = {
    "Enter": ("Enter", "Enter", 13, "\r"),
    "Tab": ("Tab", "Tab", 9, None),
    "Escape": ("Escape", "Escape", 27, None),
    "Backspace": ("Backspace", "Backspace", 8, None),
    "Delete": ("Delete", "Delete", 46, None),
    "Space": (" ", "Space", 32, " "),
    " ": (" ", "Space", 32, " "),
    "ArrowUp": ("ArrowUp", "ArrowUp", 38, None),
    "ArrowDown": ("ArrowDown", "ArrowDown", 40, None),
    "ArrowLeft": ("ArrowLeft", "ArrowLeft", 37, None),
    "ArrowRight": ("ArrowRight", "ArrowRight", 39, None),
    "Home": ("Home", "Home", 36, None),
    "End": ("End", "End", 35, None),
    "PageUp": ("PageUp", "PageUp", 33, None),
    "PageDown": ("PageDown", "PageDown", 34, None),
}


class ExecutorSession:
    def __init__(
        self,
        endpoint: str,
        token: str,
        profile_id: str,
        runtime_instance_id: str,
        step_timeout: float = 30.0,
        initial_snapshots: dict[str, dict[str, RefEntry]] | None = None,
        initial_ledger: dict[str, PageRecord] | None = None,
        initial_active_target: str | None = None,
    ) -> None:
        self.endpoint = endpoint
        self.token = token
        self.profile_id = profile_id
        self.runtime_instance_id = runtime_instance_id
        self.step_timeout = step_timeout
        self.session_id = f"exec-{int(time.time() * 1000)}"
        self.ledger = PageLedger(profile_id, runtime_instance_id)
        self.dialogs = DialogTracker()
        self._client = CdpClient(
            endpoint, headers={"Authorization": f"Bearer {token}"}
        )
        self._target_sessions: dict[str, str] = {}  # target_id -> sessionId
        self._session_targets: dict[str, str] = {}  # sessionId -> target_id
        self._snapshots: dict[str, dict[str, RefEntry]] = {}
        self._file_choosers: dict[str, asyncio.Queue[dict[str, Any]]] = {}
        self._attach_tasks: set[asyncio.Task] = set()
        self._initial_snapshots = initial_snapshots or {}
        self._initial_ledger = initial_ledger or {}
        self._initial_active_target = initial_active_target
        self.active_target_id: str | None = None
        self._render_wait_active = False
        self._render_wait_seq = 0
        self._render_wait_lock = asyncio.Lock()
        self._activated_target_id: str | None = None
        self._touched_targets: set[str] = set()
        self._closed_targets: set[str] = set()

    def export_state(self) -> tuple[dict[str, dict[str, dict]], dict[str, dict]]:
        """Serialize snapshots + ledger for the state file (no secrets)."""
        snapshots = {
            target_id: {ref: entry.to_dict() for ref, entry in refs.items()}
            for target_id, refs in self._snapshots.items()
        }
        ledger = {
            record.target_id: {
                "origin": record.origin,
                "manageable": record.manageable,
                "cleanable": record.cleanable,
                "opener_id": record.opener_id,
            }
            for record in self.ledger.all()
        }
        return snapshots, ledger

    def export_target_deltas(self) -> tuple[set[str], set[str]]:
        """Return target IDs created/adopted/snapshotted vs closed in this session."""
        return set(self._touched_targets), set(self._closed_targets)

    def invalidate_activation(self) -> None:
        """Clear in-process foreground cache after lock boundaries or focus loss."""
        self._activated_target_id = None

    def _drop_target_state(self, target_id: str) -> None:
        self.ledger.record_closed(target_id)
        session_id = self._target_sessions.pop(target_id, None)
        if session_id is not None:
            self._session_targets.pop(session_id, None)
        self._snapshots.pop(target_id, None)
        self._file_choosers.pop(target_id, None)
        self._touched_targets.discard(target_id)
        self._closed_targets.add(target_id)
        if self.active_target_id == target_id:
            self.active_target_id = None
        if self._activated_target_id == target_id:
            self._activated_target_id = None

    # -- lifecycle -----------------------------------------------------------

    async def set_render_wait(self, enabled: bool, *, phase: str = "") -> bool:
        """Toggle coordinator-arbitrated background render-wait mode over CDP."""
        async with self._render_wait_lock:
            target = bool(enabled)
            if target == self._render_wait_active:
                return False
            self._render_wait_seq += 1
            try:
                res = await self._client.send(
                    "Cbrowser.setRenderWait",
                    {"enabled": target, "seq": self._render_wait_seq, "phase": phase},
                    timeout=self.step_timeout,
                )
            except CdpDisconnectedError:
                if not target:
                    self._render_wait_active = False
                    return False
                raise
            except CdpError as exc:
                if exc.code == -32601:
                    self._render_wait_active = False
                    return False
                raise
            applied = bool(res.get("applied", True))
            if applied:
                self._render_wait_active = target
            elif res.get("stale") and isinstance(res.get("enabled"), bool):
                self._render_wait_active = bool(res["enabled"])
            return applied

    async def _exit_render_wait(self) -> None:
        if self._render_wait_active:
            await self.set_render_wait(False)

    async def start(self) -> None:
        try:
            await self._client.connect()
        except Exception as exc:  # noqa: BLE001 - connect failure is a stable CLI error
            close_code = getattr(getattr(exc, "rcvd", None), "code", None)
            if close_code == 4403:
                raise SessionError(
                    "control_revoked",
                    "control was taken over; an explicit human restore "
                    "is required before this agent may connect again",
                ) from None
            raise SessionError(
                "connection_failed", f"cannot connect to automation endpoint: {exc}"
            ) from None
        self._client.on_event(self._handle_event)
        try:
            # Baseline FIRST: enabling discovery replays targetCreated
            # for pre-existing targets, and those must stay "user", not
            # fall through to the mid-session "unknown" path.
            targets = await self._client.send("Target.getTargets")
        except CdpError as exc:
            raise SessionError("connection_failed", str(exc)) from None
        page_ids = [
            str(t.get("targetId", ""))
            for t in targets.get("targetInfos", [])
            if t.get("type") == "page"
        ]
        self.ledger.baseline(page_ids)
        # Resume the previous invocation's session: persisted ledger
        # records win over the baseline for live targets (otherwise an
        # agent page created by an earlier call would look like a user
        # page), and persisted snapshots are kept for live targets only.
        # Restored pages sort by saved order (monotonic offsets), so the
        # last-tab guard keeps a stable newest page.
        live = set(page_ids)
        restore_base = time.monotonic()
        for index, (target_id, record) in enumerate(
            self._initial_ledger.items()
        ):
            if target_id in live:
                record.created_at = restore_base + index * 0.001
                self.ledger.restore(record)
        for target_id, refs in self._initial_snapshots.items():
            if target_id in live:
                self._snapshots[target_id] = dict(refs)
        if self._initial_active_target and self._initial_active_target in live:
            self.active_target_id = self._initial_active_target
        try:
            await self._client.send("Target.setDiscoverTargets", {"discover": True})
        except CdpError as exc:
            raise SessionError("connection_failed", str(exc)) from None

    async def close(self) -> None:
        """Safe disconnect: detach sessions, never close pages or browser."""
        try:
            await self._exit_render_wait()
        except Exception:  # noqa: BLE001 - server cleanup also clears tunnel wait
            self._render_wait_active = False
        for target_id, session_id in list(self._target_sessions.items()):
            try:
                await self._client.send(
                    "Target.detachFromTarget", {"sessionId": session_id}
                )
            except Exception:  # noqa: BLE001 - best-effort detach
                pass
        self._target_sessions.clear()
        self._session_targets.clear()
        await self._client.close()

    # -- events ---------------------------------------------------------------

    def _handle_event(self, msg: dict) -> None:
        method = msg.get("method", "")
        params = msg.get("params", {}) or {}
        if method == "Target.targetCreated":
            info = params.get("targetInfo", {}) or {}
            target_id = str(info.get("targetId", ""))
            if info.get("type") != "page" or not target_id:
                return
            record = self.ledger.record_observed(
                target_id, opener_id=info.get("openerId")
            )
            if record.origin == "agent":
                self._touched_targets.add(target_id)
                self._closed_targets.discard(target_id)
                task = asyncio.create_task(self._attach_safe(target_id))
                self._attach_tasks.add(task)
                task.add_done_callback(self._attach_tasks.discard)
        elif method == "Target.targetDestroyed":
            target_id = str(params.get("targetId", ""))
            self._drop_target_state(target_id)
        elif method == "Page.javascriptDialogOpening":
            session_id = msg.get("sessionId")
            target_id = self._session_targets.get(session_id) if session_id else None
            if target_id is None:
                return
            self.dialogs.record_opening(
                DialogRecord(
                    target_id=target_id,
                    dialog_type=str(params.get("type", "")),
                    message=str(params.get("message", "")),
                    url=str(params.get("url", "")),
                    has_browser_handler=bool(params.get("hasBrowserHandler", False)),
                )
            )
        elif method == "Page.javascriptDialogClosed":
            session_id = msg.get("sessionId")
            target_id = self._session_targets.get(session_id) if session_id else None
            if target_id is not None:
                self.dialogs.record_closed(target_id)
        elif method == "Page.fileChooserOpened":
            session_id = msg.get("sessionId")
            target_id = self._session_targets.get(session_id) if session_id else None
            if target_id is not None:
                queue = self._file_choosers.setdefault(target_id, asyncio.Queue())
                queue.put_nowait(dict(params))

    async def _attach_safe(self, target_id: str) -> None:
        try:
            await self.attach(target_id)
        except Exception:  # noqa: BLE001 - auto-attach is best-effort; explicit steps re-attach
            pass

    # -- target sessions --------------------------------------------------------

    async def attach(self, target_id: str) -> str:
        if target_id in self._target_sessions:
            return self._target_sessions[target_id]
        result = await self._client.send(
            "Target.attachToTarget",
            {"targetId": target_id, "flatten": True},
            timeout=self.step_timeout,
        )
        session_id = str(result.get("sessionId", ""))
        if not session_id:
            raise SessionError("target_not_found", f"cannot attach to {target_id}")
        self._target_sessions[target_id] = session_id
        self._session_targets[session_id] = target_id
        for method in ("Page.enable", "Runtime.enable", "DOM.enable"):
            await self._client.send(
                method, session_id=session_id, timeout=self.step_timeout
            )
        return session_id

    async def _live_page_ids(self) -> list[str]:
        targets = await self._client.send(
            "Target.getTargets", timeout=self.step_timeout
        )
        return [
            str(t.get("targetId", ""))
            for t in targets.get("targetInfos", [])
            if t.get("type") == "page"
        ]

    # -- steps ------------------------------------------------------------------

    async def list_targets(self) -> list[dict]:
        meta_by_id: dict[str, dict[str, str]] = {}
        try:
            raw = await self._client.send(
                "Target.getTargets", timeout=self.step_timeout
            )
            for info in raw.get("targetInfos", []) or []:
                if isinstance(info, dict) and info.get("type") == "page":
                    tid = str(info.get("targetId", ""))
                    if tid:
                        meta_by_id[tid] = {
                            "url": str(info.get("url", "")),
                            "title": str(info.get("title", "")),
                        }
        except Exception:  # noqa: BLE001
            pass
        return [
            {
                "target_id": r.target_id,
                "url": meta_by_id.get(r.target_id, {}).get("url", ""),
                "title": meta_by_id.get(r.target_id, {}).get("title", ""),
                "origin": r.origin,
                "manageable": r.manageable,
                "cleanable": r.cleanable,
                "active": r.target_id == self.active_target_id,
            }
            for r in self.ledger.all()
        ]

    async def new_page(self, url: str | None = None) -> dict:
        await self._exit_render_wait()
        params: dict[str, Any] = {}
        if url:
            params["url"] = url
        result = await self._client.send(
            "Target.createTarget", params, timeout=self.step_timeout
        )
        target_id = str(result.get("targetId", ""))
        if not target_id:
            raise SessionError("target_not_found", "Target.createTarget gave no id")
        self.ledger.record_created(target_id)
        self._touched_targets.add(target_id)
        self._closed_targets.discard(target_id)
        await self.attach(target_id)
        self.active_target_id = target_id
        return {"target_id": target_id}

    async def adopt(self, target_id: str) -> dict:
        live = await self._live_page_ids()
        if target_id not in live:
            raise SessionError("target_not_found", f"target {target_id} not live")
        record = self.ledger.adopt(target_id)
        self._touched_targets.add(target_id)
        self._closed_targets.discard(target_id)
        await self.attach(target_id)
        self.active_target_id = target_id
        return {
            "target_id": target_id,
            "origin": record.origin,
            "manageable": record.manageable,
            "cleanable": record.cleanable,
        }

    async def activate(self, target_id: str, *, force: bool = False) -> dict:
        """Bring ``target_id`` to the foreground so Chrome renders overlays & focus cleanly."""
        await self._exit_render_wait()
        session_id = await self.attach(target_id)
        if not force and self._activated_target_id == target_id:
            return {"target_id": target_id}
        try:
            await self._client.send(
                "Target.activateTarget",
                {"targetId": target_id},
                timeout=self.step_timeout,
            )
        except CdpError:
            pass
        try:
            await self._client.send(
                "Page.bringToFront",
                session_id=session_id,
                timeout=self.step_timeout,
            )
        except CdpError:
            pass
        self._activated_target_id = target_id
        return {"target_id": target_id}

    async def snapshot(self, target_id: str) -> dict:
        session_id = await self.attach(target_id)
        frame_tree = await self._client.send(
            "Page.getFrameTree", session_id=session_id, timeout=self.step_timeout
        )
        frames: list[tuple[str, str]] = []
        _walk_frame_tree(frame_tree.get("frameTree", {}), frames)
        frame_urls: list[str] = []
        _walk_frame_urls(frame_tree.get("frameTree", {}), frame_urls)
        dom = await self._client.send(
            "DOM.getDocument",
            {"depth": -1, "pierce": True},
            session_id=session_id,
            timeout=self.step_timeout,
        )
        dom_slots: dict[int, tuple[str, dict[str, str], int]] = {}
        iframe_docs: list[tuple[int, str | None]] = []
        _walk_dom_tree(dom.get("root", {}), dom_slots, 0, iframe_docs)
        # Map iframe document slots to child frames (URL match, else order
        # zip); unmapped slots stay None and their nodes are excluded from
        # the snapshot rather than guessed into a frame.
        mapping = map_iframe_frames(
            frame_urls[1:], [url for _, url in iframe_docs]
        )
        slot_to_frame: dict[int, int | None] = {0: 0}
        for (slot, _), mapped in zip(iframe_docs, mapping):
            slot_to_frame[slot] = mapped + 1 if mapped is not None else None
        dom_nodes: dict[int, tuple[str, dict[str, str], int | None]] = {
            backend: (name, attrs, slot_to_frame[slot])
            for backend, (name, attrs, slot) in dom_slots.items()
        }
        ax = await self._client.send(
            "Accessibility.getFullAXTree",
            session_id=session_id,
            timeout=self.step_timeout,
        )
        entries = build_snapshot(
            target_id=target_id,
            frames=frames,
            dom_nodes=dom_nodes,
            ax_nodes=ax.get("nodes", []),
            runtime_instance_id=self.runtime_instance_id,
        )
        self._snapshots[target_id] = {e.ref: e for e in entries}
        self._touched_targets.add(target_id)
        return {
            "target_id": target_id,
            "nodes": [
                {
                    "ref": e.ref,
                    "role": e.role,
                    "name": e.name,
                    "frame_id": e.frame_id,
                    "tag": e.tag,
                    "attrs": e.attrs,
                    # Stable cross-snapshot node identity (refs are
                    # positional per snapshot and must never be compared
                    # across snapshots; t0381 review f0014).
                    "backend_node_id": e.backend_node_id,
                    "signature": e.signature,
                }
                for e in entries
            ],
        }

    async def _validated_entry(self, target_id: str, ref: str) -> RefEntry:
        snapshot = self._snapshots.get(target_id, {})
        entry = snapshot.get(ref)
        if entry is None:
            raise SessionError(
                "ref_stale", f"ref {ref} not in latest snapshot for {target_id}"
            )
        session_id = await self.attach(target_id)
        try:
            live_ids = await self._live_page_ids()
            frame_tree = await self._client.send(
                "Page.getFrameTree",
                session_id=session_id,
                timeout=self.step_timeout,
            )
            live_frame = _find_frame(
                frame_tree.get("frameTree", {}), entry.frame_id
            )
            resolved = await self._client.send(
                "DOM.resolveNode",
                {"backendNodeId": entry.backend_node_id},
                session_id=session_id,
                timeout=self.step_timeout,
            )
            object_id = ((resolved.get("object") or {}).get("objectId"))
            signature = None
            if object_id:
                # A replaced node still resolves and (when cloned) keeps an
                # identical tag+attributes signature, so resolve+describe
                # alone cannot tell it apart.  isConnected is the decisive
                # liveness signal: a detached node is a stale ref even
                # when its signature matches.
                connected = await self._client.send(
                    "Runtime.callFunctionOn",
                    {
                        "objectId": object_id,
                        "functionDeclaration": (
                            "function() { return this.isConnected; }"
                        ),
                        "returnByValue": True,
                    },
                    session_id=session_id,
                    timeout=self.step_timeout,
                )
                if connected.get("result", {}).get("value") is False:
                    raise SessionError(
                        "ref_stale",
                        "node is detached from document; snapshot again",
                    )
            if object_id:
                described = await self._client.send(
                    "DOM.describeNode",
                    {"objectId": object_id},
                    session_id=session_id,
                    timeout=self.step_timeout,
                )
                node = described.get("node", {}) or {}
                attrs_list = node.get("attributes", [])
                attrs = {
                    attrs_list[i]: attrs_list[i + 1]
                    for i in range(0, len(attrs_list) - 1, 2)
                }
                from .refs import describe_signature

                signature = describe_signature(str(node.get("nodeName", "")), attrs)
        except CdpError as exc:
            raise SessionError("ref_stale", f"ref validation failed: {exc}") from None
        try:
            validate_ref(
                entry,
                live_runtime_instance_id=self.runtime_instance_id,
                live_target_ids=live_ids,
                live_frame=live_frame,
                resolved_signature=signature,
            )
        except RefStaleError as exc:
            raise SessionError("ref_stale", str(exc)) from None
        return entry

    async def click(self, target_id: str, ref: str) -> dict:
        await self._exit_render_wait()
        await self.activate(target_id)
        entry = await self._validated_entry(target_id, ref)
        session_id = await self.attach(target_id)
        resolved = await self._client.send(
            "DOM.resolveNode",
            {"backendNodeId": entry.backend_node_id},
            session_id=session_id,
            timeout=self.step_timeout,
        )
        object_id = (resolved.get("object") or {}).get("objectId")
        if not object_id:
            raise SessionError("ref_stale", "node no longer resolves")
        try:
            await self._client.send(
                "DOM.scrollIntoViewIfNeeded",
                {"objectId": object_id},
                session_id=session_id,
                timeout=self.step_timeout,
            )
        except CdpError as exc:
            # A node detached between validation and action is stale,
            # not a protocol failure.
            if "detached" in str(exc):
                raise SessionError(
                    "ref_stale",
                    "node is detached from document; snapshot again",
                ) from None
            raise
        quads = await self._client.send(
            "DOM.getContentQuads",
            {"objectId": object_id},
            session_id=session_id,
            timeout=self.step_timeout,
        )
        quad = (quads.get("quads") or [None])[0]
        if not quad or len(quad) < 8:
            raise SessionError("ref_stale", "node has no content quad")
        x = sum(quad[0::2]) / 4
        y = sum(quad[1::2]) / 4
        # Open the popup attribution window before the input lands, so a
        # popup opened by this click is attributable to this session.
        self.ledger.expect_popup([target_id])
        for kind in ("mousePressed", "mouseReleased"):
            dialog = await self._dispatch_mouse_event(
                session_id, kind, x, y, target_id
            )
            if dialog is not None:
                # The press/release opened a modal dialog: the renderer
                # is blocked until it is answered, so the click returns
                # now with the dialog surfaced; the caller answers it
                # with dialog_answer (which unblocks the pending dispatch,
                # whose late response is dropped).  The click never
                # answers anything itself.
                #
                # When the dialog opened on mousePressed, mouseReleased
                # was never sent: the press is uncompleted and the click
                # did not happen.  Report that explicitly instead of
                # letting the caller assume a complete click.
                result: dict[str, Any] = {"x": x, "y": y, "dialog": dialog}
                if kind == "mousePressed":
                    result["release_skipped"] = True
                return result
        return {"x": x, "y": y}

    async def _dispatch_mouse_event(
        self,
        session_id: str,
        kind: str,
        x: float,
        y: float,
        target_id: str,
    ) -> dict | None:
        """Dispatch one mouse event, returning early if it opens a dialog.

        A modal dialog blocks the renderer, so the dispatch response
        never arrives until the dialog is answered.  Awaiting the full
        step timeout would deadlock the program: the answer step runs
        after click, but click would never return.  Poll the dialog
        tracker while waiting instead; on a dialog, drop the pending
        command and return the dialog at once.  Returns None when the
        dispatch completed normally.
        """
        key, fut = await self._client.send_request(
            "Input.dispatchMouseEvent",
            {
                "type": kind,
                "x": x,
                "y": y,
                "button": "left",
                "clickCount": 1,
            },
            session_id,
        )
        deadline = time.monotonic() + self.step_timeout
        while True:
            record = self.dialogs.open_for(target_id)
            if record is not None:
                self._client.drop_pending(key)
                return {"type": record.dialog_type, "message": record.message}
            if fut.done():
                error = self._client.response_error(fut.result())
                if error is not None:
                    raise error
                return None
            if time.monotonic() >= deadline:
                self._client.drop_pending(key)
                raise CdpTimeoutError(
                    f"CDP command Input.dispatchMouseEvent timed out "
                    f"after {self.step_timeout}s"
                )
            await asyncio.sleep(0.05)

    async def input_text(self, target_id: str, ref: str, text: str) -> dict:
        await self._exit_render_wait()
        await self.activate(target_id)
        entry = await self._validated_entry(target_id, ref)
        session_id = await self.attach(target_id)
        await self._client.send(
            "DOM.focus",
            {"backendNodeId": entry.backend_node_id},
            session_id=session_id,
            timeout=self.step_timeout,
        )
        await self._client.send(
            "Input.insertText",
            {"text": text},
            session_id=session_id,
            timeout=self.step_timeout,
        )
        return {}

    async def press_key(
        self, target_id: str, key: str, ref: str | None = None
    ) -> dict:
        await self._exit_render_wait()
        await self.activate(target_id)
        if ref is not None:
            entry = await self._validated_entry(target_id, ref)
            session_id = await self.attach(target_id)
            await self._client.send(
                "DOM.focus",
                {"backendNodeId": entry.backend_node_id},
                session_id=session_id,
                timeout=self.step_timeout,
            )
        else:
            session_id = await self.attach(target_id)

        spec = _KEY_SPECS.get(key)
        if spec is not None:
            key_val, code_val, vk_code, text_val = spec
        elif len(key) == 1:
            upper = key.upper()
            code_val = f"Key{upper}" if upper.isalpha() else (f"Digit{key}" if key.isdigit() else "")
            key_val, vk_code, text_val = key, ord(upper), key
        else:
            raise SessionError("invalid_program", f"unsupported key: {key!r}")

        self.ledger.expect_popup([target_id])
        for ev_type in ("keyDown", "keyUp"):
            payload: dict[str, Any] = {
                "type": ev_type,
                "key": key_val,
                "windowsVirtualKeyCode": vk_code,
                "nativeVirtualKeyCode": vk_code,
            }
            if code_val:
                payload["code"] = code_val
            if ev_type == "keyDown" and text_val is not None:
                payload["text"] = text_val
                payload["unmodifiedText"] = text_val
            req_key, fut = await self._client.send_request(
                "Input.dispatchKeyEvent",
                payload,
                session_id,
            )
            deadline = time.monotonic() + self.step_timeout
            while True:
                record = self.dialogs.open_for(target_id)
                if record is not None:
                    self._client.drop_pending(req_key)
                    out: dict[str, Any] = {
                        "key": key_val,
                        "dialog": {"type": record.dialog_type, "message": record.message},
                    }
                    if ev_type == "keyDown":
                        out["release_skipped"] = True
                    return out
                if fut.done():
                    err = self._client.response_error(fut.result())
                    if err is not None:
                        raise err
                    break
                if time.monotonic() >= deadline:
                    self._client.drop_pending(req_key)
                    raise CdpTimeoutError(
                        f"CDP command Input.dispatchKeyEvent timed out after {self.step_timeout}s"
                    )
                await asyncio.sleep(0.05)
        return {"key": key_val}

    async def screenshot(
        self, target_id: str, path: str, *, full_page: bool = False
    ) -> dict:
        await self._exit_render_wait()
        session_id = await self.attach(target_id)
        params: dict[str, Any] = {
            "format": "png",
            "captureBeyondViewport": bool(full_page),
        }
        res = await self._client.send(
            "Page.captureScreenshot",
            params,
            session_id=session_id,
            timeout=self.step_timeout,
        )
        b64 = str(res.get("data") or "")
        if not b64:
            raise SessionError("cdp_error", "Page.captureScreenshot returned empty data")
        png_bytes = base64.b64decode(b64)
        dest = Path(path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(png_bytes)
        return {"path": str(dest), "bytes": len(png_bytes)}

    async def navigate(self, target_id: str, url: str) -> dict:
        await self._exit_render_wait()
        session_id = await self.attach(target_id)
        await self._client.send(
            "Page.navigate",
            {"url": url},
            session_id=session_id,
            timeout=self.step_timeout,
        )
        return {}

    async def wait_for(
        self, target_id: str, expression: str, timeout_ms: int
    ) -> dict:
        session_id = await self.attach(target_id)
        deadline = time.monotonic() + timeout_ms / 1000.0
        while True:
            result = await self._client.send(
                "Runtime.evaluate",
                {
                    "expression": expression,
                    "returnByValue": True,
                    "awaitPromise": True,
                },
                session_id=session_id,
                timeout=self.step_timeout,
            )
            value = (result.get("result") or {}).get("value")
            if value:
                return {"value": value}
            if time.monotonic() >= deadline:
                raise SessionError(
                    "step_timeout",
                    f"wait_for expression not truthy within {timeout_ms}ms",
                )
            await asyncio.sleep(0.2)

    async def extract(self, target_id: str, expression: str) -> dict:
        session_id = await self.attach(target_id)
        result = await self._client.send(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": True,
            },
            session_id=session_id,
            timeout=self.step_timeout,
        )
        if "exceptionDetails" in result:
            detail = result["exceptionDetails"] or {}
            text = ((detail.get("exception") or {}).get("description")) or "evaluate failed"
            raise SessionError("cdp_error", f"evaluate failed: {text}")
        return {"value": (result.get("result") or {}).get("value")}

    async def extract_in_child_frames(
        self, target_id: str, expression: str
    ) -> list[Any]:
        """Evaluate ``expression`` in every child frame of the page.

        Cross-frame widgets (chat panes, embedded players) render inside
        iframes whose DOM is invisible to a main-frame evaluate. Each child
        frame is entered through its own isolated world so page scripts
        cannot observe or tamper with the probe. A frame that is gone or
        raises is skipped: one broken frame never discards the others or
        the main-frame result.
        """
        await self._exit_render_wait()
        session_id = await self.attach(target_id)
        frame_tree = await self._client.send(
            "Page.getFrameTree", session_id=session_id, timeout=self.step_timeout
        )
        frames: list[tuple[str, str]] = []
        _walk_frame_tree(frame_tree.get("frameTree", {}), frames)
        results: list[Any] = []
        for frame_id, _ in frames[1:]:
            if not frame_id:
                continue
            try:
                world = await self._client.send(
                    "Page.createIsolatedWorld",
                    {"frameId": frame_id, "worldName": "cbrowser-child-frame"},
                    session_id=session_id,
                    timeout=self.step_timeout,
                )
                context_id = world.get("executionContextId")
                if context_id is None:
                    logger.debug(
                        "child frame %s has no isolated world context", frame_id
                    )
                    continue
                result = await self._client.send(
                    "Runtime.evaluate",
                    {
                        "expression": expression,
                        "contextId": context_id,
                        "returnByValue": True,
                        "awaitPromise": True,
                    },
                    session_id=session_id,
                    timeout=self.step_timeout,
                )
            except CdpError as exc:
                logger.debug("child frame %s evaluate skipped: %s", frame_id, exc)
                continue
            if "exceptionDetails" in result:
                logger.debug(
                    "child frame %s evaluate raised in page context", frame_id
                )
                continue
            value = (result.get("result") or {}).get("value")
            if value is None:
                logger.debug("child frame %s evaluate returned null", frame_id)
                continue
            results.append(value)
        return results

    async def dialog_answer(
        self,
        target_id: str,
        answer: str | None = None,
        prompt_text: str | None = None,
    ) -> dict:
        await self._exit_render_wait()
        session_id = await self.attach(target_id)
        try:
            action, text = self.dialogs.decide(target_id, answer, prompt_text)
        except KeyError:
            raise SessionError(
                "dialog_not_open", f"no dialog open on target {target_id}"
            ) from None
        except ValueError as exc:
            raise SessionError("invalid_program", str(exc)) from None
        params: dict[str, Any] = {"accept": action == "accept"}
        if text is not None:
            params["promptText"] = text
        await self._client.send(
            "Page.handleJavaScriptDialog",
            params,
            session_id=session_id,
            timeout=self.step_timeout,
        )
        self.dialogs.record_closed(target_id)
        return {"action": action}

    async def dialog_wait(self, target_id: str, timeout_ms: int) -> dict:
        await self.attach(target_id)
        deadline = time.monotonic() + timeout_ms / 1000.0
        while True:
            record = self.dialogs.open_for(target_id)
            if record is not None:
                return {
                    "type": record.dialog_type,
                    "message": record.message,
                }
            if time.monotonic() >= deadline:
                raise SessionError(
                    "dialog_timeout",
                    f"no dialog opened on {target_id} within {timeout_ms}ms",
                )
            await asyncio.sleep(0.05)

    async def set_input_files(
        self, target_id: str, ref: str, files: list[str]
    ) -> dict:
        await self._exit_render_wait()
        entry = await self._validated_entry(target_id, ref)
        session_id = await self.attach(target_id)
        # pushNodesByBackendIdsToFrontend requires the document to have
        # been requested on THIS session first; a snapshot taken in an
        # earlier invocation used a different session, so request it
        # here (depth 0: only the document node itself is needed).
        await self._client.send(
            "DOM.getDocument",
            {"depth": 0},
            session_id=session_id,
            timeout=self.step_timeout,
        )
        pushed = await self._client.send(
            "DOM.pushNodesByBackendIdsToFrontend",
            {"backendNodeIds": [entry.backend_node_id]},
            session_id=session_id,
            timeout=self.step_timeout,
        )
        node_ids = pushed.get("nodeIds", [])
        if not node_ids:
            raise SessionError("ref_stale", "node has no frontend id")
        await self._client.send(
            "DOM.setFileInputFiles",
            {"nodeId": node_ids[0], "files": files},
            session_id=session_id,
            timeout=self.step_timeout,
        )
        return {}

    async def set_input_files_by_selector(
        self, target_id: str, selector: str, files: list[str]
    ) -> dict:
        """Set files on the unique element matching a CSS selector.

        For hidden ``input[type=file]`` elements that never enter the
        AX snapshot (no ref exists to validate).  Uses CDP
        ``DOM.getDocument`` + ``DOM.querySelectorAll`` +
        ``DOM.setFileInputFiles`` over the same fenced tunnel — no
        extra protocol surface.  Requires exactly one match so files
        can never silently land on the wrong upload entry.
        """
        await self._exit_render_wait()
        session_id = await self.attach(target_id)
        document = await self._client.send(
            "DOM.getDocument",
            {"depth": 0},
            session_id=session_id,
            timeout=self.step_timeout,
        )
        root_id = int(((document.get("root") or {}).get("nodeId") or 0))
        found = await self._client.send(
            "DOM.querySelectorAll",
            {"nodeId": root_id, "selector": selector},
            session_id=session_id,
            timeout=self.step_timeout,
        )
        node_ids = found.get("nodeIds") or []
        if len(node_ids) != 1:
            raise SessionError(
                "target_not_found",
                f"selector {selector!r} matched {len(node_ids)} elements, expected exactly 1",
            )
        node_id = node_ids[0]
        await self._client.send(
            "DOM.setFileInputFiles",
            {"nodeId": node_id, "files": list(files)},
            session_id=session_id,
            timeout=self.step_timeout,
        )
        return {}

    async def set_intercept_file_chooser(
        self, target_id: str, enabled: bool
    ) -> dict:
        """Suppress native OS file dialogs via CDP Page.setInterceptFileChooserDialog.

        Zero page-JS or DOM mutation: Chromium intercepts the file chooser inside
        Blink and emits ``Page.fileChooserOpened`` with ``backendNodeId`` + ``mode``.
        """
        await self._exit_render_wait()
        session_id = await self.attach(target_id)
        if enabled:
            queue = self._file_choosers.setdefault(target_id, asyncio.Queue())
            while not queue.empty():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    break
        await self._client.send(
            "Page.setInterceptFileChooserDialog",
            {"enabled": bool(enabled)},
            session_id=session_id,
            timeout=self.step_timeout,
        )
        return {"enabled": bool(enabled)}

    async def wait_file_chooser(
        self, target_id: str, *, timeout: float | None = None
    ) -> dict[str, Any]:
        """Await the next ``Page.fileChooserOpened`` event for *target_id*."""
        queue = self._file_choosers.setdefault(target_id, asyncio.Queue())
        wait_s = self.step_timeout if timeout is None else max(0.1, float(timeout))
        try:
            return await asyncio.wait_for(queue.get(), timeout=wait_s)
        except asyncio.TimeoutError:
            raise SessionError(
                "step_timeout",
                f"file chooser did not open within {wait_s:.1f}s",
            ) from None

    async def set_input_files_by_backend_id(
        self, target_id: str, backend_node_id: int, files: list[str]
    ) -> dict:
        """Set files directly on a file input identified by CDP ``backendNodeId``."""
        await self._exit_render_wait()
        session_id = await self.attach(target_id)
        await self._client.send(
            "DOM.setFileInputFiles",
            {"backendNodeId": int(backend_node_id), "files": list(files)},
            session_id=session_id,
            timeout=self.step_timeout,
        )
        return {}

    async def permission(self, target_id: str, kind: str) -> dict:
        return permission_needs_human_payload(
            profile_id=self.profile_id,
            runtime_instance_id=self.runtime_instance_id,
            target_id=target_id,
            kind=kind,
            session_id=self.session_id,
        )

    async def wait_for_target_count(self, count: int, timeout_ms: int) -> dict:
        """Wait until at least ``count`` live page targets exist."""
        deadline = time.monotonic() + timeout_ms / 1000.0
        while True:
            live = await self._live_page_ids()
            if len(live) >= count:
                return {"count": len(live), "targets": live}
            if time.monotonic() >= deadline:
                raise SessionError(
                    "step_timeout",
                    f"only {len(live)} page targets after {timeout_ms}ms",
                )
            await asyncio.sleep(0.2)

    async def cleanup(self) -> dict:
        await self._exit_render_wait()
        live = await self._live_page_ids()
        closable, refused = self.ledger.cleanup_plan(live)
        closed: list[str] = []
        for target_id in closable:
            await self._client.send(
                "Target.closeTarget",
                {"targetId": target_id},
                timeout=self.step_timeout,
            )
            self._drop_target_state(target_id)
            closed.append(target_id)
        return {"closed": closed, "refused": refused}

    async def close_target(self, target_id: str) -> dict:
        """Close one agent-managed tab while protecting user and last remaining tabs."""
        await self._exit_render_wait()
        live = await self._live_page_ids()
        if target_id not in live:
            return {"closed": False, "target_id": target_id, "reason": "not_found"}
        if len(live) <= 1:
            return {"closed": False, "target_id": target_id, "reason": "last_tab_protected"}
        rec = self.ledger.get(target_id)
        if rec is None or not rec.cleanable:
            return {"closed": False, "target_id": target_id, "reason": "user_tab_protected"}
        await self._client.send(
            "Target.closeTarget",
            {"targetId": target_id},
            timeout=self.step_timeout,
        )
        self._drop_target_state(target_id)
        return {"closed": True, "target_id": target_id}
