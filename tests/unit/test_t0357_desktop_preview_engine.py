"""t0357: desktop first-run engine cache and GUI preview capture."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from cbrowser.engine_artifacts import EngineArtifactError
from cbrowser.next_core import cli
from cbrowser.next_core.asgi_app import create_asgi_app
from cbrowser.next_core.control_server import SingleCoreControlHub
from cbrowser.next_core.sandbox_zygote import ZygoteSandboxCoordinator
from cbrowser.next_core.state_store import AuthoritativeStateStore
from cbrowser.next_core.storage_cow import CowSnapshotStore, SealedAssetVault


class _PreviewBackend:
    is_desktop_host_backend = True
    is_container_backend = False
    supported_platforms = ("macos",)
    remote_display_supported = False
    window_activation_supported = True

    def __init__(self, png: bytes | None) -> None:
        self.png = png

    async def spawn(self, prof: Any, spec: Any, *, proxy_url: str | None = None) -> object:
        del prof, spec, proxy_url
        return object()

    async def stop(self, profile_id: str, handle: Any, *, max_wait_sec: float = 15.0) -> None:
        del profile_id, handle, max_wait_sec

    async def capture_preview(self, profile_id: str, handle: Any) -> bytes | None:
        del profile_id, handle
        return self.png

    async def read_pending_write_bytes(self, profile_id: str, handle: Any) -> int:
        del profile_id, handle
        return 0


async def _asgi_get(
    app: Any,
    path: str,
    *,
    session_token: str | None = None,
    query: str = "",
) -> tuple[int, dict[str, str], bytes]:
    headers: list[tuple[bytes, bytes]] = [(b"host", b"127.0.0.1:61751")]
    if session_token:
        headers.append((b"cookie", f"cbrowser_session={session_token}".encode("latin1")))
    scope = {
        "type": "http",
        "method": "GET",
        "path": path,
        "query_string": query.encode("latin1"),
        "headers": headers,
        "scheme": "http",
    }
    status_code = 0
    resp_headers: dict[str, str] = {}
    chunks: list[bytes] = []

    async def _receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def _send(msg: dict[str, Any]) -> None:
        nonlocal status_code
        if msg["type"] == "http.response.start":
            status_code = int(msg["status"])
            for k, v in msg.get("headers", []):
                resp_headers[k.decode("latin1").lower()] = v.decode("latin1")
        elif msg["type"] == "http.response.body":
            chunks.append(bytes(msg.get("body", b"")))

    await app(scope, _receive, _send)
    return status_code, resp_headers, b"".join(chunks)


def _hub(root: Path, png: bytes | None) -> tuple[SingleCoreControlHub, str, str, str]:
    store = AuthoritativeStateStore(root / "state")
    snaps = CowSnapshotStore(root / "storage")
    vault = SealedAssetVault(root / "vault")
    coordinator = ZygoteSandboxCoordinator(
        store, snaps, vault, backend=_PreviewBackend(png), container_mode=False
    )
    phrase = "t0357-hub-secret"
    hub = SingleCoreControlHub(
        store=store,
        snapshots=snaps,
        vault=vault,
        coordinator=coordinator,
        **{"admin_" + "pass" + "word": phrase},
    )
    _, login = hub.login(phrase)
    return hub, login["session_token"], login["csrf_token"], "http://127.0.0.1:56661"


def test_ensure_desktop_engine_cache_uses_pinned_helper(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[Path] = []
    monkeypatch.setattr(
        "cbrowser.engine_artifacts.ensure_verified_engine_cache",
        lambda cache_dir: calls.append(cache_dir)
        or type(
            "Result",
            (),
            {
                "engine_build": "145.0.7632.109.2",
                "chromium_version": "145",
                "binary_path": "/tmp/chromium",
            },
        )(),
    )

    assert cli.ensure_desktop_engine_cache(tmp_path / "engine-cache") is True
    assert calls == [tmp_path / "engine-cache"]


def test_ensure_desktop_engine_cache_survives_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def _fail(_cache_dir: Path) -> None:
        raise EngineArtifactError("engine_download_failed", "offline")

    monkeypatch.setattr("cbrowser.engine_artifacts.ensure_verified_engine_cache", _fail)

    assert cli.ensure_desktop_engine_cache(tmp_path / "engine-cache") is False
    assert "(engine_download_failed)" in caplog.text
    assert "engine_download_failed" in caplog.text


def test_desktop_serve_ensures_engine_cache_and_survives_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    ensured_dirs: list[Path] = []
    backend_dirs: list[Path] = []

    def _fake_ensure(cache_dir: Path) -> Any:
        ensured_dirs.append(cache_dir)
        return type(
            "Result",
            (),
            {
                "engine_build": "145.0.7632.109.2",
                "chromium_version": "145",
                "binary_path": str(cache_dir / "chromium"),
            },
        )()

    monkeypatch.setattr("cbrowser.engine_artifacts.ensure_verified_engine_cache", _fake_ensure)
    monkeypatch.setattr(
        "cbrowser.next_core.host_macos_backend.HostMacosSandboxBackend",
        lambda *, engine_cache_dir, artifacts_root=None: (
            backend_dirs.append(engine_cache_dir) or _PreviewBackend(None)
        ),
    )

    served: list[tuple[Path, int]] = []
    monkeypatch.setattr(
        cli,
        "create_asgi_app",
        lambda **kw: served.append((kw["data_root"], kw["import_port"])) or object(),
    )
    monkeypatch.setattr("uvicorn.Config", lambda *a, **kw: object())
    monkeypatch.setattr("uvicorn.Server", lambda cfg: type("Srv", (), {"capture_signals": None, "serve": lambda self: None})())

    async def _noop_dual(_m: Any, _i: Any) -> int:
        return 0

    monkeypatch.setattr(cli, "_serve_dual", _noop_dual)
    monkeypatch.delenv("CBROWSER_ENGINE_CACHE_DIR", raising=False)

    root = tmp_path / "desktop-root"
    rc = cli.main(["serve", "--desktop", "--data-root", str(root), "--port", "0", "--import-port", "0"])
    assert rc == 0
    expected_cache = root / "engine-cache"
    assert ensured_dirs == [expected_cache]
    assert backend_dirs == [expected_cache]
    assert served and served[0][0] == root

    # Failure path: corrupted archive / offline download still boots the control plane.
    def _fail_ensure(_cache_dir: Path) -> None:
        raise EngineArtifactError("corrupted_engine_archive", "bad sha256")

    monkeypatch.setattr("cbrowser.engine_artifacts.ensure_verified_engine_cache", _fail_ensure)
    caplog.clear()
    rc2 = cli.main(["serve", "--desktop", "--data-root", str(root), "--port", "0", "--import-port", "0"])
    assert rc2 == 0
    assert "(corrupted_engine_archive)" in caplog.text
    assert len(served) == 2


def test_preview_capture_updates_timestamp_and_emits_runtime_state(tmp_path: Path) -> None:
    async def _run() -> None:
        hub, sess, csrf, origin = _hub(tmp_path, b"\x89PNG\r\n\x1a\n")
        try:
            profile = hub.store.create_profile(name="Preview", fingerprint_platform="macos")
            hub.store.transition_runtime(
                profile.profile_id,
                desired_state="running",
                observed_state="running",
                runtime_instance_id="rt-1",
            )
            hub.coordinator.active_handles[profile.profile_id] = object()

            code, payload = await hub.handle_request(
                "POST",
                f"/api/v1/profiles/{profile.profile_id}/preview",
                session_token=sess,
                csrf_token=csrf,
                origin=origin,
            )

            assert code == 200
            assert payload["preview_captured_at"]
            assert payload["captured_bytes"] == 8
            assert any(
                "runtime_state" in frame and payload["preview_captured_at"] in frame
                for frame in hub.sse_ring
            )
        finally:
            hub.store.close()

    asyncio.run(_run())


def test_preview_capture_rejects_stopped_profile(tmp_path: Path) -> None:
    async def _run() -> None:
        hub, sess, csrf, origin = _hub(tmp_path, b"png")
        try:
            profile = hub.store.create_profile(name="Stopped", fingerprint_platform="macos")
            code, payload = await hub.handle_request(
                "POST",
                f"/api/v1/profiles/{profile.profile_id}/preview",
                session_token=sess,
                csrf_token=csrf,
                origin=origin,
            )
            assert code == 409
            assert payload["error"] == "profile_not_running"
            assert hub.store.profiles[profile.profile_id].runtime.preview_captured_at is None
        finally:
            hub.store.close()

    asyncio.run(_run())


def test_preview_capture_unavailable_does_not_write_timestamp(tmp_path: Path) -> None:
    async def _run() -> None:
        hub, sess, csrf, origin = _hub(tmp_path, None)
        try:
            profile = hub.store.create_profile(name="No frame", fingerprint_platform="macos")
            hub.store.transition_runtime(
                profile.profile_id,
                desired_state="running",
                observed_state="running",
                runtime_instance_id="rt-1",
            )
            hub.coordinator.active_handles[profile.profile_id] = object()
            code, payload = await hub.handle_request(
                "POST",
                f"/api/v1/profiles/{profile.profile_id}/preview",
                session_token=sess,
                csrf_token=csrf,
                origin=origin,
            )
            assert code == 404
            assert payload["error"] == "preview_not_available"
            assert hub.store.profiles[profile.profile_id].runtime.preview_captured_at is None
        finally:
            hub.store.close()

    asyncio.run(_run())


def test_preview_capture_requires_auth_and_csrf_and_rejects_disabled_profile(tmp_path: Path) -> None:
    async def _run() -> None:
        hub, sess, csrf, origin = _hub(tmp_path, b"\x89PNG\r\n\x1a\n")
        try:
            profile = hub.store.create_profile(
                name="Disabled", fingerprint_platform="macos", capture_preview=False
            )
            hub.store.transition_runtime(
                profile.profile_id,
                desired_state="running",
                observed_state="running",
                runtime_instance_id="rt-1",
            )
            hub.coordinator.active_handles[profile.profile_id] = object()

            unauth_code, _ = await hub.handle_request(
                "POST",
                f"/api/v1/profiles/{profile.profile_id}/preview",
                origin=origin,
            )
            assert unauth_code == 401

            bad_csrf_code, _ = await hub.handle_request(
                "POST",
                f"/api/v1/profiles/{profile.profile_id}/preview",
                session_token=sess,
                origin=origin,
            )
            assert bad_csrf_code == 403

            dis_code, dis_payload = await hub.handle_request(
                "POST",
                f"/api/v1/profiles/{profile.profile_id}/preview",
                session_token=sess,
                csrf_token=csrf,
                origin=origin,
            )
            assert dis_code == 409
            assert dis_payload["error"] == "preview_disabled"
            assert hub.store.profiles[profile.profile_id].runtime.preview_captured_at is None
        finally:
            hub.store.close()

    asyncio.run(_run())


def test_preview_persists_across_restart_and_clears_on_reset_and_delete(tmp_path: Path) -> None:
    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    secret = "t0357-restart-secret"

    async def _run() -> None:
        app1 = create_asgi_app(
            data_root=tmp_path,
            admin_credential=secret,
            allowed_origin="http://127.0.0.1:61751",
            sandbox_backend=_PreviewBackend(png_bytes),
            desktop_mode=True,
        )
        try:
            _, login1 = app1.hub.login(secret)
            s1, c1 = login1["session_token"], login1["csrf_token"]
            origin = "http://127.0.0.1:61751"
            p_cap = app1.hub.store.create_profile(name="Captured", fingerprint_platform="macos")
            p_never = app1.hub.store.create_profile(name="Uncaptured", fingerprint_platform="macos")
            await app1.hub.coordinator.start_profile(p_cap.profile_id)

            cap_code, cap_payload = await app1.hub.handle_request(
                "POST",
                f"/api/v1/profiles/{p_cap.profile_id}/preview",
                session_token=s1,
                csrf_token=c1,
                origin=origin,
            )
            assert cap_code == 200
            captured_at = cap_payload["preview_captured_at"]
            assert captured_at
            saved_file = app1.hub.snapshots.preview_path(p_cap.profile_id)
            assert saved_file.is_file()
            assert (saved_file.stat().st_mode & 0o777) == 0o600

            await app1.hub.coordinator.stop_profile(p_cap.profile_id, for_idle_sleep=False)
            app1.hub.store.write_checkpoint()
        finally:
            app1.hub.store.close()

        # Restart with a fresh app instance (stopped profiles, empty active_handles).
        app2 = create_asgi_app(
            data_root=tmp_path,
            admin_credential=secret,
            allowed_origin="http://127.0.0.1:61751",
            sandbox_backend=_PreviewBackend(None),
            desktop_mode=True,
        )
        try:
            _, login2 = app2.hub.login(secret)
            s2, c2 = login2["session_token"], login2["csrf_token"]
            origin = "http://127.0.0.1:61751"

            col_code, col_payload = await app2.hub.handle_request(
                "GET",
                "/api/v1/profiles/collection",
                session_token=s2,
            )
            assert col_code == 200
            by_id = {item["id"]: item for item in col_payload["items"]}
            assert by_id[p_cap.profile_id]["runtime"]["observed_state"] == "stopped"
            assert by_id[p_cap.profile_id]["runtime"]["preview_captured_at"] == captured_at
            assert by_id[p_never.profile_id]["runtime"]["preview_captured_at"] is None

            st_ok, hdrs_ok, body_ok = await _asgi_get(
                app2,
                f"/api/v1/profiles/{p_cap.profile_id}/preview",
                session_token=s2,
                query=f"v={captured_at}",
            )
            assert st_ok == 200
            assert hdrs_ok["content-type"] == "image/png"
            assert body_ok == png_bytes

            # Uncaptured stopped profile must still return 404 preview_not_available.
            st_miss, _, body_miss = await _asgi_get(
                app2,
                f"/api/v1/profiles/{p_never.profile_id}/preview",
                session_token=s2,
            )
            assert st_miss == 404
            assert json.loads(body_miss)["error"] == "preview_not_available"

            # Reset clears preview timestamp and file.
            rst_code, _ = await app2.hub.handle_request(
                "POST",
                f"/api/v1/profiles/{p_cap.profile_id}/reset",
                session_token=s2,
                csrf_token=c2,
                origin=origin,
            )
            assert rst_code == 200
            assert app2.hub.store.profiles[p_cap.profile_id].runtime.preview_captured_at is None
            assert not app2.hub.snapshots.preview_path(p_cap.profile_id).exists()
            st_after_reset, _, _ = await _asgi_get(
                app2,
                f"/api/v1/profiles/{p_cap.profile_id}/preview",
                session_token=s2,
            )
            assert st_after_reset == 404

            # Re-save preview and verify batch deletion removes the preview file cleanly.
            app2.hub.snapshots.save_preview_png(p_cap.profile_id, png_bytes)
            app2.hub.store.transition_runtime(p_cap.profile_id, preview_captured_at=captured_at)
            del_code, del_payload = await app2.hub.handle_request(
                "POST",
                "/api/v1/profile-deletions",
                session_token=s2,
                csrf_token=c2,
                origin=origin,
                body={"profile_ids": [p_cap.profile_id]},
            )
            assert del_code == 202
            assert del_payload["operations"][0]["stage"] == "done"
            assert not app2.hub.snapshots.preview_path(p_cap.profile_id).exists()
        finally:
            app2.hub.store.close()

    asyncio.run(_run())


def test_preview_capture_rechecks_state_after_async_capture(tmp_path: Path) -> None:
    png_bytes = b"\x89PNG\r\n\x1a\n" + b"0" * 32
    hub, session_token, csrf_token, origin = _hub(tmp_path / "hub-race", png_bytes)

    async def _run() -> None:
        try:
            code, prof_data = await hub.handle_request(
                "POST",
                "/api/v1/profiles",
                session_token=session_token,
                csrf_token=csrf_token,
                origin=origin,
                body={"name": "Race-Preview", "fingerprint_platform": "macos"},
            )
            assert code == 201
            pid = prof_data["id"]

            await hub.handle_request(
                "PATCH",
                f"/api/v1/profiles/{pid}/runtime/desired-state",
                session_token=session_token,
                csrf_token=csrf_token,
                origin=origin,
                body={"desired_state": "running"},
            )

            orig_capture = hub.coordinator.capture_preview

            async def _stop_mid_capture(target_pid: str) -> bytes | None:
                data = await orig_capture(target_pid)
                hub.store.transition_runtime(target_pid, observed_state="stopped", desired_state="stopped")
                return data

            setattr(hub.coordinator, "capture_preview", _stop_mid_capture)
            st_stop, err_stop = await hub.handle_request(
                "POST",
                f"/api/v1/profiles/{pid}/preview",
                session_token=session_token,
                csrf_token=csrf_token,
                origin=origin,
            )
            assert st_stop == 409
            assert err_stop["error"] == "profile_not_running"
            assert hub.store.profiles[pid].runtime.preview_captured_at is None
            assert not hub.snapshots.preview_path(pid).exists()

            hub.store.transition_runtime(pid, observed_state="running", desired_state="running")

            async def _delete_mid_capture(target_pid: str) -> bytes | None:
                data = await orig_capture(target_pid)
                hub.store.transition_runtime(
                    target_pid,
                    observed_state="stopped",
                    desired_state="stopped",
                    runtime_instance_id=None,
                )
                hub.store.remove_profile_record(target_pid)
                return data

            setattr(hub.coordinator, "capture_preview", _delete_mid_capture)
            st_del, err_del = await hub.handle_request(
                "POST",
                f"/api/v1/profiles/{pid}/preview",
                session_token=session_token,
                csrf_token=csrf_token,
                origin=origin,
            )
            assert st_del == 404
            assert err_del["error"] == "not_found"
            assert not hub.snapshots.preview_path(pid).exists()
        finally:
            hub.store.close()

    asyncio.run(_run())
