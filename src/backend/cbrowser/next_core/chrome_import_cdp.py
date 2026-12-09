"""Controlled CDP injection for Chrome import and one-time scoped import tokens."""

from __future__ import annotations

import asyncio
import hashlib
import json
import secrets
import time
from datetime import datetime, timezone
from typing import Any, Callable, Iterator, Protocol

from .chrome_import_bundle import (
    CDP_RECORD_TYPES,
    DEFAULT_IMPORT_TOKEN_TTL_SECONDS,
    IMPORT_TOKEN_PREFIX,
    REASON_DB_LOCKED,
    REASON_INJECT_FAILED,
    REASON_INVALID_SOURCE,
    REASON_UNSUPPORTED_TYPE,
    TYPE_COOKIES,
    TYPE_LOCAL_STORAGE,
    ImportAbort,
    RecordError,
    TypeOutcome,
)
from .chrome_import_offline import _cookie_row
from .sandbox_zygote import ZygoteSandboxCoordinator


class ImportInjector(Protocol):
    async def apply(
        self,
        profile_id: str,
        record_type: str,
        records: Iterator[dict[str, Any]],
    ) -> TypeOutcome: ...


class CoordinatorCdpInjector:
    """Short-lived CDP injection that never nests the Profile lifecycle lock."""

    def __init__(self, coordinator: ZygoteSandboxCoordinator, *, command_timeout: float = 15.0) -> None:
        self.coordinator = coordinator
        self.command_timeout = command_timeout
        self._next_id = 1000

    async def apply(
        self,
        profile_id: str,
        record_type: str,
        records: Iterator[dict[str, Any]],
    ) -> TypeOutcome:
        outcome = TypeOutcome()
        if record_type not in CDP_RECORD_TYPES and record_type != TYPE_COOKIES:
            raise RecordError(f"unsupported CDP record type: {record_type}", reason=REASON_UNSUPPORTED_TYPE)
        await self._start_for_import(profile_id)
        try:
            async with self.coordinator.open_cdp_tunnel(profile_id) as bridge:
                if record_type == TYPE_COOKIES:
                    await self._inject_cookies(bridge, records, outcome)
                elif record_type == TYPE_LOCAL_STORAGE:
                    await self._inject_local_storage(bridge, records, outcome)
                else:
                    await self._inject_indexed_db(bridge, records, outcome)
        finally:
            await self._close_browser(profile_id)
        return outcome

    async def _start_for_import(self, profile_id: str) -> None:
        starter = getattr(self.coordinator, "start_profile_for_import", None)
        if starter is not None:
            await starter(profile_id)
        else:
            await self.coordinator.start_profile(profile_id)

    async def _send(
        self,
        bridge: Any,
        method: str,
        params: dict[str, Any] | None = None,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        self._next_id += 1
        request_id = self._next_id
        message: dict[str, Any] = {"id": request_id, "method": method, "params": params or {}}
        if session_id is not None:
            message["sessionId"] = session_id
        await bridge.send_text(json.dumps(message))
        while True:
            try:
                event = await asyncio.wait_for(bridge.incoming.get(), timeout=self.command_timeout)
            except TimeoutError as exc:
                raise ImportAbort("cdp command timed out", reason=REASON_DB_LOCKED) from exc
            if event is None:
                raise ImportAbort("cdp tunnel closed unexpectedly", reason=REASON_DB_LOCKED)
            if not isinstance(event, dict):
                continue
            kind = event.get("event")
            if kind == "cdp_closed":
                raise ImportAbort("cdp tunnel closed", reason=REASON_DB_LOCKED)
            if kind == "cdp_message":
                raw_data = event.get("data")
                if isinstance(raw_data, (str, bytes)):
                    try:
                        data = json.loads(raw_data)
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        continue
                elif isinstance(raw_data, dict):
                    data = raw_data
                else:
                    continue
            elif "id" in event:
                # Tolerate a bare CDP frame from direct test bridges.
                data = event
            else:
                continue
            if not isinstance(data, dict) or data.get("id") != request_id:
                continue
            if "error" in data:
                raise ImportAbort("cdp command rejected", reason=REASON_INVALID_SOURCE)
            return data.get("result") or {}

    async def _inject_cookies(
        self, bridge: Any, records: Iterator[dict[str, Any]], outcome: TypeOutcome
    ) -> None:
        # ``open_cdp_tunnel`` is a browser-level endpoint: page-scoped commands
        # such as ``Network.setCookie`` return -32601 there. ``Storage.setCookies``
        # is the browser-level equivalent and is available without a page session.
        # Chrome returns ``{}`` both on success and on a silent rejection, so read
        # the cookie jar once after the batch and verify host/name/path locally.
        rows: list[dict[str, Any]] = []
        for raw in records:
            try:
                row = _cookie_row(raw)
            except RecordError as exc:
                outcome.fail(exc.reason)
                continue
            try:
                result = await self._send(
                    bridge, "Storage.setCookies", {"cookies": [_cookie_param(row)]}
                )
            except ImportAbort as exc:
                outcome.fail(exc.reason)
                continue
            if result.get("success") is False:
                outcome.fail(REASON_INJECT_FAILED)
                continue
            rows.append(row)
        if not rows:
            return
        try:
            listing = await self._send(bridge, "Storage.getCookies", {})
        except ImportAbort as exc:
            outcome.fail(exc.reason, len(rows))
            return
        present = {
            (
                str(cookie.get("domain") or "").lstrip("."),
                cookie.get("name"),
                cookie.get("path"),
            )
            for cookie in listing.get("cookies") or ()
            if isinstance(cookie, dict)
        }
        for row in rows:
            key = (str(row["host_key"]).lstrip("."), row["name"], row["path"])
            if key in present:
                outcome.ok()
            else:
                outcome.fail(REASON_INJECT_FAILED)

    async def _inject_local_storage(
        self, bridge: Any, records: Iterator[dict[str, Any]], outcome: TypeOutcome
    ) -> None:
        groups: dict[str, list[dict[str, Any]]] = {}
        for raw in records:
            origin = str(raw.get("origin") or "").strip().rstrip("/")
            key = raw.get("key")
            if not origin or key is None:
                outcome.fail(REASON_INVALID_SOURCE)
                continue
            groups.setdefault(origin, []).append(raw)
        if not groups:
            return
        try:
            target_id, session_id = await self._open_page_session(bridge)
        except ImportAbort as exc:
            outcome.fail(exc.reason, sum(len(v) for v in groups.values()))
            return
        try:
            for origin, items in groups.items():
                if not await self._navigate_and_wait(bridge, session_id, origin):
                    outcome.fail(REASON_INJECT_FAILED, len(items))
                    continue
                for raw in items:
                    try:
                        result = await self._send(
                            bridge,
                            "Runtime.evaluate",
                            {
                                "expression": _local_storage_script(raw),
                                "returnByValue": True,
                            },
                            session_id=session_id,
                        )
                    except ImportAbort as exc:
                        outcome.fail(exc.reason)
                        continue
                    if result.get("exceptionDetails"):
                        outcome.fail(REASON_INJECT_FAILED)
                    else:
                        outcome.ok()
        finally:
            await self._close_page(bridge, target_id)

    async def _inject_indexed_db(
        self, bridge: Any, records: Iterator[dict[str, Any]], outcome: TypeOutcome
    ) -> None:
        pending: list[tuple[dict[str, Any], str, str]] = []
        for raw in records:
            origin = str(raw.get("origin") or "").strip().rstrip("/")
            db_name = str(raw.get("name") or raw.get("database") or "").strip()
            store = str(raw.get("store") or raw.get("object_store") or "").strip()
            if not origin or not db_name or not store:
                outcome.fail(REASON_INVALID_SOURCE)
                continue
            key_path = await asyncio.to_thread(_resolve_key_path, raw)
            if key_path is None:
                outcome.fail(REASON_UNSUPPORTED_TYPE)
                continue
            pending.append((raw, origin, key_path))
        if not pending:
            return
        try:
            target_id, session_id = await self._open_page_session(bridge)
        except ImportAbort as exc:
            outcome.fail(exc.reason, len(pending))
            return
        try:
            ready_origins: set[str] = set()
            for raw, origin, key_path in pending:
                if origin not in ready_origins:
                    if not await self._navigate_and_wait(bridge, session_id, origin):
                        outcome.fail(REASON_INJECT_FAILED)
                        continue
                    ready_origins.add(origin)
                try:
                    result = await self._send(
                        bridge,
                        "Runtime.evaluate",
                        {"expression": _indexed_db_script(raw, key_path), "awaitPromise": True},
                        session_id=session_id,
                    )
                except ImportAbort as exc:
                    outcome.fail(exc.reason)
                    continue
                if result.get("exceptionDetails"):
                    outcome.fail(REASON_INJECT_FAILED)
                else:
                    outcome.ok()
        finally:
            await self._close_page(bridge, target_id)

    async def _open_page_session(self, bridge: Any) -> tuple[str, str]:
        created = await self._send(bridge, "Target.createTarget", {"url": "about:blank"})
        target_id = str(created.get("targetId") or "")
        if not target_id:
            raise ImportAbort("cdp target creation failed", reason=REASON_INJECT_FAILED)
        attached = await self._send(
            bridge, "Target.attachToTarget", {"targetId": target_id, "flatten": True}
        )
        session_id = str(attached.get("sessionId") or "")
        if not session_id:
            raise ImportAbort("cdp session attach failed", reason=REASON_INJECT_FAILED)
        return target_id, session_id

    async def _navigate_and_wait(self, bridge: Any, session_id: str, origin: str) -> bool:
        expected = origin.rstrip("/")
        try:
            await self._send(bridge, "Page.enable", {}, session_id=session_id)
            await self._send(
                bridge, "Page.navigate", {"url": f"{expected}/"}, session_id=session_id
            )
        except ImportAbort:
            return False
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.command_timeout
        while loop.time() < deadline:
            try:
                result = await self._send(
                    bridge,
                    "Runtime.evaluate",
                    {
                        "expression": "location.origin + '|' + document.readyState",
                        "returnByValue": True,
                    },
                    session_id=session_id,
                )
            except ImportAbort:
                await asyncio.sleep(0.05)
                continue
            if result.get("exceptionDetails"):
                return False
            value = (result.get("result") or {}).get("value")
            if isinstance(value, str):
                got_origin, _, state = value.partition("|")
                if got_origin.rstrip("/") == expected and state == "complete":
                    return True
            await asyncio.sleep(0.05)
        return False

    async def _close_page(self, bridge: Any, target_id: str) -> None:
        try:
            await self._send(bridge, "Target.closeTarget", {"targetId": target_id})
        except ImportAbort:
            pass

    async def _close_browser(self, profile_id: str) -> None:
        try:
            async with self.coordinator.open_cdp_tunnel(profile_id) as bridge:
                self._next_id += 1
                await bridge.send_text(
                    json.dumps({"id": self._next_id, "method": "Browser.close", "params": {}})
                )
        except Exception:  # noqa: BLE001 - closing is best effort
            pass
        try:
            stopper = getattr(self.coordinator, "stop_profile_for_import", None)
            if stopper is not None:
                await stopper(profile_id)
            else:
                await self.coordinator.stop_profile(profile_id, for_idle_sleep=False)
        except Exception:  # noqa: BLE001
            pass


def _cookie_param(row: dict[str, Any]) -> dict[str, Any]:
    host = row["host_key"]
    scheme = "https" if row["source_scheme"] == 2 else "http"
    param: dict[str, Any] = {
        "name": row["name"],
        "value": row["value"],
        "path": row["path"],
        "secure": bool(row["is_secure"]),
        "httpOnly": bool(row["is_httponly"]),
    }
    if host.startswith("."):
        # Chrome stores domain cookies with a leading dot; keep the wider scope.
        param["domain"] = host
    else:
        # A leading-dot-less host_key is host-only. Passing ``domain`` would
        # widen it to subdomains, so derive scope from the request URL instead
        # (f0023).
        param["url"] = f"{scheme}://{host}{row['path']}"
    param["sourceScheme"] = "Secure" if row["source_scheme"] == 2 else "NonSecure"
    param["sourcePort"] = int(row["source_port"])
    if row["samesite"] >= 0:
        param["sameSite"] = {0: "None", 1: "Lax", 2: "Strict"}[row["samesite"]]
    if row["has_expires"]:
        param["expires"] = row["expires_utc"] / 1_000_000 - 11644473600
    return param


def _local_storage_script(raw: dict[str, Any]) -> str:
    key = json.dumps(str(raw.get("key")), ensure_ascii=False)
    value = json.dumps(str(raw.get("value", "")), ensure_ascii=False)
    return f"localStorage.setItem({key}, {value}); true"


def _resolve_key_path(raw: dict[str, Any]) -> str | None:
    explicit = raw.get("key_path") or raw.get("keyPath")
    if isinstance(explicit, str) and explicit:
        return explicit
    records = raw.get("records")
    if records is None and "value" in raw:
        records = [raw["value"]]
    if isinstance(records, list) and records and isinstance(records[0], dict) and "id" in records[0]:
        return "id"
    return None


def _indexed_db_script(raw: dict[str, Any], key_path: str) -> str:
    db_name = json.dumps(str(raw.get("name") or raw.get("database") or ""))
    store = json.dumps(str(raw.get("store") or raw.get("object_store") or ""))
    key_path_json = json.dumps(key_path)
    records = raw.get("records")
    if records is None and "value" in raw:
        records = [raw["value"]]
    payload = json.dumps(records or [], ensure_ascii=False)
    return (
        "new Promise((resolve, reject) => {"
        f"const req = indexedDB.open({db_name});"
        "req.onupgradeneeded = () => { req.result.createObjectStore(" + store + ", {keyPath: " + key_path_json + "}); };"
        "req.onerror = () => reject(req.error);"
        "req.onsuccess = () => {"
        "const db = req.result;"
        "const tx = db.transaction(" + store + ", 'readwrite');"
        "const os = tx.objectStore(" + store + ");"
        f"const rows = {payload};"
        "for (const row of rows) { os.put(row); }"
        "tx.oncomplete = () => { db.close(); resolve(true); };"
        "tx.onerror = () => reject(tx.error);"
        "};"
        "})"
    )


class ImportTokenStore:
    """In-memory, single-use, expiring tokens scoped only to import submission."""

    def __init__(self, *, clock: Callable[[], float] | None = None) -> None:
        self._clock = clock or time.time
        self._tokens: dict[str, float] = {}

    def issue(self, *, ttl_seconds: int = DEFAULT_IMPORT_TOKEN_TTL_SECONDS) -> tuple[str, str]:
        self._prune()
        plaintext = f"{IMPORT_TOKEN_PREFIX}{secrets.token_urlsafe(32)}"
        digest = hashlib.sha256(plaintext.encode("utf-8")).hexdigest()
        expires_at = self._clock() + max(1, ttl_seconds)
        self._tokens[digest] = expires_at
        return plaintext, _iso_from_epoch(expires_at)

    def is_valid(self, raw: str | None) -> bool:
        if not raw:
            return False
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        expires_at = self._tokens.get(digest)
        if expires_at is None:
            return False
        if expires_at < self._clock():
            self._tokens.pop(digest, None)
            return False
        return True

    def consume(self, raw: str | None) -> bool:
        if not raw:
            return False
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        expires_at = self._tokens.pop(digest, None)
        if expires_at is None or expires_at < self._clock():
            return False
        return True

    def _prune(self) -> None:
        now = self._clock()
        for digest, expires_at in list(self._tokens.items()):
            if expires_at < now:
                self._tokens.pop(digest, None)


def _iso_from_epoch(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat().replace("+00:00", "Z")


__all__ = [
    "CoordinatorCdpInjector",
    "ImportInjector",
    "ImportTokenStore",
    "_indexed_db_script",
]
