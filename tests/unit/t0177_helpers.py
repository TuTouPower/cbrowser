"""Shared fixtures for t0177 Chrome import unit tests."""

from __future__ import annotations

import asyncio
import hashlib
import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from cbrowser.next_core import (
    AuthoritativeStateStore,
    CowSnapshotStore,
    SealedAssetVault,
    ZygoteSandboxCoordinator,
)
from cbrowser.next_core.chrome_import import (
    ChromeImportEngine,
    TypeOutcome,
    encode_bundle,
)

HEADER = {
    "format": "cbrowser.chrome-import",
    "version": 1,
    "source": {
        "browser": "chrome",
        "profile_identifier": "Default",
        "platform": "macos",
        "chrome_version": "158.0.8127.108",
    },
}


class FakeInjector:
    def __init__(self, *, block: asyncio.Event | None = None, done: asyncio.Event | None = None) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.block = block
        self.done = done
        self.fail_with: Exception | None = None

    async def apply(self, profile_id: str, record_type: str, records):
        if self.done is not None:
            self.done.set()
        if self.block is not None:
            await self.block.wait()
        outcome = TypeOutcome()
        for record in records:
            if self.fail_with is not None:
                raise self.fail_with
            self.calls.append((record_type, record))
            outcome.ok()
        return outcome


class _FakeBridge:
    def __init__(self, responder) -> None:
        self.incoming: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        self.responder = responder
        self.sent: list[dict[str, Any]] = []
        self.last_origin = ""
        self.cookies: list[dict[str, Any]] = []

    async def send_text(self, text: str) -> None:
        message = json.loads(text)
        self.sent.append(message)
        await self.responder(message, self)


async def _default_responder(message: dict[str, Any], bridge: _FakeBridge) -> None:
    method = message.get("method")
    request_id = message.get("id")
    params = message.get("params") or {}
    if method == "Browser.close":
        await bridge.incoming.put({"event": "cdp_closed"})
        return
    result: dict[str, Any] = {}
    if method == "Storage.setCookies":
        bridge.cookies.extend(params.get("cookies") or [])
        result = {}
    elif method == "Storage.getCookies":
        result = {"cookies": [dict(cookie) for cookie in bridge.cookies]}
    elif method in {"Page.enable", "Target.closeTarget"}:
        result = {}
    elif method == "Target.createTarget":
        result = {"targetId": "target-1"}
    elif method == "Target.attachToTarget":
        result = {"sessionId": "session-1"}
    elif method == "Page.navigate":
        bridge.last_origin = str(params.get("url") or "").rstrip("/")
        result = {"frameId": "frame-1"}
    elif method == "Runtime.evaluate":
        expression = str(params.get("expression") or "")
        if "document.readyState" in expression:
            result = {"result": {"type": "string", "value": f"{bridge.last_origin}|complete"}}
        else:
            result = {"result": {"type": "boolean", "value": True}}
    await bridge.incoming.put(
        {"event": "cdp_message", "data": json.dumps({"id": request_id, "result": result})}
    )


class _StubHandle:
    pass


class _StubBackend:
    is_container_backend = True

    def __init__(self, responder=_default_responder) -> None:
        self.responder = responder
        self.stopped: list[str] = []
        self.handles: dict[str, _StubHandle] = {}

    async def spawn(self, prof, spec, *, proxy_url=None):
        handle = _StubHandle()
        self.handles[prof.profile_id] = handle
        return handle

    async def stop(self, profile_id, handle, *, max_wait_sec: float = 15.0) -> None:
        self.stopped.append(profile_id)

    async def refresh_egress(self, profile_id, handle, rules) -> None:
        return None

    async def forward_input(self, profile_id, handle, event) -> None:
        return None

    async def capture_preview(self, profile_id, handle):
        return None

    async def read_pending_write_bytes(self, profile_id, handle) -> int:
        return 0

    def subscribe_frames(self, profile_id):
        return asyncio.Queue()

    def unsubscribe_frames(self, profile_id, queue) -> None:
        return None

    @asynccontextmanager
    async def open_cdp_tunnel(self, profile_id, handle):
        yield _FakeBridge(self.responder)


class StubCdpCoordinator:
    def __init__(self, responder=_default_responder) -> None:
        self.responder = responder
        self.active_sandboxes: dict[str, Any] = {}

    async def start_profile_for_import(self, profile_id: str) -> None:
        self.active_sandboxes[profile_id] = object()

    async def stop_profile_for_import(self, profile_id: str) -> None:
        self.active_sandboxes.pop(profile_id, None)

    @asynccontextmanager
    async def open_cdp_tunnel(self, profile_id: str):
        yield _FakeBridge(self.responder)


def make_env(tmp_path: Path, backend=None):
    store = AuthoritativeStateStore(tmp_path / "state")
    snapshots = CowSnapshotStore(tmp_path / "storage")
    vault = SealedAssetVault(tmp_path / "vault")
    fonts = tmp_path / "fonts"
    fonts.mkdir(exist_ok=True)
    (fonts / "Font.ttf").write_bytes(b"TTF" * 8)
    font_rec = vault.import_and_seal_directory(
        asset_kind="font_set", source_dir=fonts, platform="macos"
    )
    coordinator = ZygoteSandboxCoordinator(
        store, snapshots, vault, backend=backend, container_mode=True
    )
    engine = ChromeImportEngine(store, snapshots, coordinator, vault=vault, container_mode=True)
    return store, snapshots, vault, font_rec, coordinator, engine


def bundle(tmp_path: Path, records, name: str = "bundle.ndjson") -> Path:
    path = tmp_path / name
    path.write_bytes(encode_bundle(HEADER, records))
    return path


def recording_injector(engine: ChromeImportEngine, calls: list[tuple[str, dict]]) -> None:
    class Injector:
        async def apply(self, profile_id, record_type, records):
            outcome = TypeOutcome()
            for record in records:
                calls.append((record_type, record))
                outcome.ok()
            return outcome

    engine.injector = Injector()


def dir_fingerprint(root: Path) -> dict[str, str]:
    if not root.exists():
        return {}
    result: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            result[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


FakeBridge = _FakeBridge
default_responder = _default_responder
StubBackend = _StubBackend
