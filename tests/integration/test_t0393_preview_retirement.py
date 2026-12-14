"""t0393: capture-preview retirement is locked by negative assertions.

Endpoints return 404, serialized profiles carry neither preview field,
and the retired guest/coordinator surface stays gone.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from cbrowser.next_core.asgi_app import create_asgi_app
from cbrowser.next_core.sandbox_zygote import ZygoteSandboxCoordinator


class _FakeBackend:
    is_container_backend = True

    async def spawn(self, prof: Any, spec: Any, *, proxy_url: str | None = None) -> object:
        del prof, spec, proxy_url
        return object()

    async def stop(self, profile_id: str, handle: Any, *, max_wait_sec: float = 15.0) -> None:
        del profile_id, handle, max_wait_sec

    async def read_pending_write_bytes(self, profile_id: str, handle: Any) -> int:
        del profile_id, handle
        return 0

    def subscribe_frames(self, profile_id: str) -> asyncio.Queue[bytes]:
        del profile_id
        return asyncio.Queue()

    def unsubscribe_frames(self, profile_id: str, queue: Any) -> None:
        del profile_id, queue


def test_preview_endpoints_and_fields_are_retired(tmp_path: Path) -> None:
    async def _run() -> None:
        app = create_asgi_app(
            data_root=tmp_path,
            admin_credential="retire-secret",
            allowed_origin="http://127.0.0.1:56661",
            sandbox_backend=_FakeBackend(),  # type: ignore[arg-type]
        )
        try:
            hub = app.hub
            assert not hasattr(hub.coordinator, "capture_preview")
            assert not hasattr(ZygoteSandboxCoordinator, "capture_preview")
            fdir = tmp_path / "fonts"
            fdir.mkdir(parents=True, exist_ok=True)
            (fdir / "font.ttf").write_bytes(b"FONT" * 16)
            sealed = hub.vault.import_and_seal_directory(
                asset_kind="font_set", source_dir=fdir, platform="macos"
            )
            prof = hub.store.create_profile(
                name="Retired", fingerprint_platform="macos", font_set_id=sealed.asset_id
            )
            _code, auth = await hub.handle_request(
                "POST", "/api/v1/auth/login", body={"password": "retire-secret"}
            )
            sess, csrf = auth["session_token"], auth["csrf_token"]
            origin = "http://127.0.0.1:56661"

            code, detail = await hub.handle_request(
                "GET", f"/api/v1/profiles/{prof.profile_id}", session_token=sess, origin=origin
            )
            assert code == 200
            assert "capture_preview" not in detail
            assert "preview_captured_at" not in detail
            assert "preview_captured_at" not in detail.get("runtime", {})

            code, coll = await hub.handle_request(
                "GET", "/api/v1/profiles/collection", session_token=sess, origin=origin
            )
            assert code == 200
            row = coll["items"][0]
            assert "capture_preview" not in row
            assert "preview_captured_at" not in row.get("runtime", {})

            post_code, _payload = await hub.handle_request(
                "POST",
                f"/api/v1/profiles/{prof.profile_id}/preview",
                session_token=sess,
                csrf_token=csrf,
                origin=origin,
            )
            assert post_code == 404

            status_holder = {"status": 0}

            async def _receive() -> dict[str, Any]:
                return {"type": "http.request", "body": b"", "more_body": False}

            async def _send(msg: dict[str, Any]) -> None:
                if msg["type"] == "http.response.start":
                    status_holder["status"] = msg["status"]

            scope = {
                "type": "http",
                "method": "GET",
                "path": f"/api/v1/profiles/{prof.profile_id}/preview",
                "query_string": b"",
                "headers": [
                    (b"host", b"127.0.0.1:56661"),
                    (b"cookie", f"cbrowser_session={sess}".encode("latin1")),
                    (b"origin", b"http://127.0.0.1:56661"),
                ],
                "scheme": "http",
            }
            await app(scope, _receive, _send)
            assert status_holder["status"] == 404
        finally:
            app.hub.store.close()

    asyncio.run(_run())
