"""t0412: browser downloads become pending host deliveries instead of artifacts."""

from __future__ import annotations

import asyncio
import json
import os
import time
from contextlib import AsyncExitStack
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from cbrowser.next_core import create_asgi_app


async def _http(
    app: Any,
    method: str,
    path: str,
    *,
    cookie: str = "",
    csrf: str = "",
    origin: str = "http://127.0.0.1:56661",
    headers: list[tuple[bytes, bytes]] | None = None,
    body: bytes = b"",
    query_string: bytes = b"",
) -> tuple[int, list[tuple[bytes, bytes]], bytes]:
    sent: list[dict[str, Any]] = []
    req_sent = False

    async def receive() -> dict[str, Any]:
        nonlocal req_sent
        if not req_sent:
            req_sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(msg: dict[str, Any]) -> None:
        sent.append(msg)

    req_headers = [(b"origin", origin.encode("latin1"))]
    if cookie:
        req_headers.append((b"cookie", cookie.encode("latin1")))
    if csrf:
        req_headers.append((b"x-csrf-token", csrf.encode("latin1")))
    if body:
        req_headers.append((b"content-type", b"application/json"))
    req_headers.extend(headers or [])
    await app(
        {
            "type": "http",
            "method": method,
            "path": path,
            "query_string": query_string,
            "headers": req_headers,
        },
        receive,
        send,
    )
    start = next(m for m in sent if m["type"] == "http.response.start")
    raw = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return int(start["status"]), list(start["headers"]), raw


async def _login(app: Any, password: str) -> tuple[str, str]:
    st, hdrs, raw = await _http(
        app,
        "POST",
        "/api/v1/auth/login",
        body=json.dumps({"password": password}).encode("utf-8"),
    )
    assert st == 200
    csrf = json.loads(raw.decode("utf-8"))["csrf_token"]
    cookie = "; ".join(
        v.decode("latin1").split(";", 1)[0] for k, v in hdrs if k == b"set-cookie"
    )
    return cookie, csrf


def _seed_font(app: Any, tmp_path: Path) -> str:
    fdir = tmp_path / f"fonts_{id(app)}"
    fdir.mkdir(exist_ok=True)
    (fdir / "Segoe.ttf").write_bytes(b"TTF" * 32)
    return app.hub.vault.import_and_seal_directory(
        asset_kind="font_set", source_dir=fdir, platform="windows"
    ).asset_id


async def _running(app: Any):
    in_q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
    out_q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
    await in_q.put({"type": "lifespan.startup"})
    task = asyncio.create_task(app({"type": "lifespan"}, in_q.get, out_q.put))
    started = await asyncio.wait_for(out_q.get(), timeout=5.0)
    assert started["type"] == "lifespan.startup.complete"
    return in_q, out_q, task


async def _shutdown(in_q: Any, out_q: Any, task: Any) -> None:
    await in_q.put({"type": "lifespan.shutdown"})
    done = await asyncio.wait_for(out_q.get(), timeout=5.0)
    assert done["type"] == "lifespan.shutdown.complete"
    await asyncio.wait_for(task, timeout=5.0)


async def _wait_until(predicate, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.03)
    assert predicate()


async def _wait_sse_frame(sub_q: Any, *needles: str, timeout: float = 2.0) -> str:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            frame = await asyncio.wait_for(sub_q.get(), timeout=0.2)
        except TimeoutError:
            continue
        if all(needle in frame for needle in needles):
            return frame
    raise AssertionError(f"SSE frame not received for {needles}")


@pytest.mark.asyncio
async def test_download_becomes_pending_not_artifact_and_ack_deletes_temp_file(
    tmp_path: Path,
) -> None:
    app = create_asgi_app(
        data_root=tmp_path / "data",
        admin_credential="admin-secret-999",
        allowed_origin="http://127.0.0.1:56661",
        supervisor_tick_sec=0.05,
    )
    try:
        font_id = _seed_font(app, tmp_path)
        prof = app.hub.store.create_profile(name="PendingFlow", font_set_id=font_id)
        _, dl_dir = app.artifacts.ensure_exchange_dirs(prof.profile_id)
        cookie, csrf = await _login(app, "admin-secret-999")
        await app.hub.coordinator.start_profile(prof.profile_id)
        in_q, out_q, task = await _running(app)
        try:
            _, sub_q = app.hub.subscribe_sse()
            name = "季度报告 (1).pdf"
            content = b"%PDF-1.7-CHINESE-NAME"
            (dl_dir / name).write_bytes(content)

            deadline = time.monotonic() + 3.0
            items: list[dict[str, Any]] = []
            while time.monotonic() < deadline:
                st, _, raw = await _http(
                    app, "GET", "/api/v1/pending-downloads", cookie=cookie
                )
                assert st == 200
                items = json.loads(raw.decode("utf-8"))
                if items:
                    break
                await asyncio.sleep(0.05)
            assert len(items) == 1
            item = items[0]
            assert item["name"] == name
            assert item["profile_id"] == prof.profile_id
            assert item["state"] == "pending"
            assert "claim_token" not in item
            assert "sandbox_path" not in item
            assert "container_path" not in item
            assert "/data" not in raw.decode("utf-8")

            # No environment artifact and no cross-environment artifact list entry.
            st, _, raw = await _http(
                app,
                "GET",
                f"/api/v1/profiles/{prof.profile_id}/artifacts",
                cookie=cookie,
            )
            assert st == 200 and json.loads(raw.decode("utf-8")) == []
            st, _, raw = await _http(
                app, "GET", "/api/v1/artifacts/collection", cookie=cookie
            )
            assert st == 200 and json.loads(raw.decode("utf-8"))["items"] == []

            # Pending creation emits SSE.
            saw_pending_sse = False
            sse_deadline = time.monotonic() + 2.0
            while time.monotonic() < sse_deadline and not saw_pending_sse:
                try:
                    frame = await asyncio.wait_for(sub_q.get(), timeout=0.2)
                except TimeoutError:
                    continue
                if "event: pending_downloads_changed" in frame and prof.profile_id in frame:
                    saw_pending_sse = True
            assert saw_pending_sse

            # Claim, stream bytes, acknowledge.
            st, _, raw = await _http(
                app,
                "POST",
                f"/api/v1/pending-downloads/{item['id']}/claim",
                cookie=cookie,
                csrf=csrf,
            )
            assert st == 200
            claim = json.loads(raw.decode("utf-8"))
            token = claim["claim_token"]
            assert claim["state"] == "claimed"
            claimed_frame = await _wait_sse_frame(
                sub_q, "event: pending_downloads_changed", '"change": "claimed"'
            )
            assert item["id"] in claimed_frame

            st, hdrs, body = await _http(
                app,
                "GET",
                f"/api/v1/pending-downloads/{item['id']}/content",
                cookie=cookie,
                headers=[(b"x-download-claim", token.encode("latin1"))],
            )
            assert st == 200 and body == content
            disposition = next(v.decode("latin1") for k, v in hdrs if k == b"content-disposition")
            assert "filename*=UTF-8''" in disposition
            assert "%E5%AD%A3%E5%BA%A6%E6%8A%A5%E5%91%8A" in disposition
            assert (dl_dir / name).exists()

            st, _, raw = await _http(
                app,
                "POST",
                f"/api/v1/pending-downloads/{item['id']}/ack",
                cookie=cookie,
                csrf=csrf,
                headers=[(b"x-download-claim", token.encode("latin1"))],
            )
            assert st == 200
            assert not (dl_dir / name).exists()
            removed_frame = await _wait_sse_frame(
                sub_q, "event: pending_downloads_changed", '"change": "removed"'
            )
            assert item["id"] in removed_frame
            st, _, raw = await _http(
                app, "GET", "/api/v1/pending-downloads", cookie=cookie
            )
            assert json.loads(raw.decode("utf-8")) == []
            assert app.hub.coordinator.activities[prof.profile_id].active_downloads == 0

            # Consumed item returns unified 4xx ErrorResponse.
            st, _, raw = await _http(
                app,
                "POST",
                f"/api/v1/pending-downloads/{item['id']}/ack",
                cookie=cookie,
                csrf=csrf,
                headers=[(b"x-download-claim", token.encode("latin1"))],
            )
            assert st == 404
            payload = json.loads(raw.decode("utf-8"))
            assert payload["error"] == "download_not_found"
            assert "message" in payload and "retryable" in payload
        finally:
            await _shutdown(in_q, out_q, task)
    finally:
        app.hub.store.close()


@pytest.mark.asyncio
async def test_auth_csrf_claim_conflict_release_expiry_and_restart_persistence(
    tmp_path: Path,
) -> None:
    app = create_asgi_app(
        data_root=tmp_path / "data",
        admin_credential="admin-secret-999",
        allowed_origin="http://127.0.0.1:56661",
        supervisor_tick_sec=0.05,
    )
    try:
        font_id = _seed_font(app, tmp_path)
        prof = app.hub.store.create_profile(name="AuthAndClaims", font_set_id=font_id)
        _, dl_dir = app.artifacts.ensure_exchange_dirs(prof.profile_id)
        cookie, csrf = await _login(app, "admin-secret-999")
        (dl_dir / "data.bin").write_bytes(b"PAYLOAD")

        # Unauthenticated reads and writes fail with 401.
        st, _, _ = await _http(app, "GET", "/api/v1/pending-downloads")
        assert st == 401
        st, _, _ = await _http(
            app,
            "POST",
            "/api/v1/pending-downloads/dl_0123456789ab/claim",
            origin="http://127.0.0.1:56661",
        )
        assert st == 401

        async with AsyncExitStack():
            in_q, out_q, task = await _running(app)
            _, sub_q = app.hub.subscribe_sse()
            try:
                await _wait_until(
                    lambda: bool(app.pending_downloads.list_pending(profile_id=prof.profile_id))
                )
                item = app.pending_downloads.list_pending()[0]
                did = item["id"]
                st, _, raw = await _http(
                    app,
                    "GET",
                    f"/api/v1/pending-downloads/{did}/content",
                    headers=[(b"x-download-claim", b"anything")],
                )
                assert st == 401
                assert "claim_token" not in raw.decode("utf-8")
                assert "/data" not in raw.decode("utf-8")
                # Missing CSRF/origin rejected with unified ErrorResponse.
                st, _, raw = await _http(
                    app,
                    "POST",
                    f"/api/v1/pending-downloads/{did}/claim",
                    cookie=cookie,
                    csrf="",
                )
                assert st == 403
                assert json.loads(raw.decode("utf-8"))["error"] == "csrf_invalid"

                st, _, raw = await _http(
                    app,
                    "POST",
                    f"/api/v1/pending-downloads/{did}/claim",
                    cookie=cookie,
                    csrf=csrf,
                    origin="http://evil.example",
                )
                assert st == 403
                assert json.loads(raw.decode("utf-8"))["error"] == "origin_forbidden"

                st, _, raw = await _http(
                    app,
                    "POST",
                    f"/api/v1/pending-downloads/{did}/claim",
                    cookie=cookie,
                    csrf=csrf,
                )
                assert st == 200
                token = json.loads(raw.decode("utf-8"))["claim_token"]

                st, _, raw = await _http(
                    app,
                    "POST",
                    f"/api/v1/pending-downloads/{did}/renew",
                    cookie=cookie,
                    csrf=csrf,
                    headers=[(b"x-download-claim", token.encode("latin1"))],
                )
                assert st == 200
                assert json.loads(raw.decode("utf-8"))["claim_expires_at"]

                st, _, _ = await _http(
                    app,
                    "POST",
                    f"/api/v1/pending-downloads/{did}/renew",
                    cookie=cookie,
                    csrf=csrf,
                    headers=[(b"x-download-claim", b"wrong")],
                )
                assert st == 409

                # Second page cannot claim active lease.
                st, _, raw = await _http(
                    app,
                    "POST",
                    f"/api/v1/pending-downloads/{did}/claim",
                    cookie=cookie,
                    csrf=csrf,
                )
                assert st == 409
                assert json.loads(raw.decode("utf-8"))["error"] == "download_already_claimed"

                # Wrong token cannot read or ack.
                st, _, _ = await _http(
                    app,
                    "GET",
                    f"/api/v1/pending-downloads/{did}/content",
                    cookie=cookie,
                    headers=[(b"x-download-claim", b"wrong")],
                )
                assert st == 409

                # Release restores pending without deleting the source and emits SSE.
                st, _, _ = await _http(
                    app,
                    "POST",
                    f"/api/v1/pending-downloads/{did}/release",
                    cookie=cookie,
                    csrf=csrf,
                    headers=[(b"x-download-claim", token.encode("latin1"))],
                )
                assert st == 200
                released_frame = await _wait_sse_frame(
                    sub_q, "event: pending_downloads_changed", '"change": "released"'
                )
                assert did in released_frame
                assert (dl_dir / "data.bin").exists()
                assert app.pending_downloads.list_pending()[0]["state"] == "pending"

                # Expired claim can be reclaimed.
                app.pending_downloads.claim_ttl_seconds = 0.05
                st, _, raw = await _http(
                    app,
                    "POST",
                    f"/api/v1/pending-downloads/{did}/claim",
                    cookie=cookie,
                    csrf=csrf,
                )
                assert st == 200
                old_token = json.loads(raw.decode("utf-8"))["claim_token"]
                await asyncio.sleep(0.1)
                st, _, raw = await _http(
                    app,
                    "POST",
                    f"/api/v1/pending-downloads/{did}/claim",
                    cookie=cookie,
                    csrf=csrf,
                )
                assert st == 200
                new_token = json.loads(raw.decode("utf-8"))["claim_token"]
                st, _, raw = await _http(
                    app,
                    "POST",
                    f"/api/v1/pending-downloads/{did}/ack",
                    cookie=cookie,
                    csrf=csrf,
                    headers=[(b"x-download-claim", old_token.encode("latin1"))],
                )
                assert st == 409
                assert (dl_dir / "data.bin").exists()
                # Release new token so item survives for restart test.
                await _http(
                    app,
                    "POST",
                    f"/api/v1/pending-downloads/{did}/release",
                    cookie=cookie,
                    csrf=csrf,
                    headers=[(b"x-download-claim", new_token.encode("latin1"))],
                )
            finally:
                await _shutdown(in_q, out_q, task)

        # Restart: pending item persists and is delivered exactly once.
        app2 = create_asgi_app(
            data_root=tmp_path / "data",
            admin_credential="admin-secret-999",
            allowed_origin="http://127.0.0.1:56661",
            supervisor_tick_sec=0.05,
        )
        try:
            cookie2, csrf2 = await _login(app2, "admin-secret-999")
            in_q2, out_q2, task2 = await _running(app2)
            try:
                await _wait_until(
                    lambda: bool(app2.pending_downloads.list_pending(profile_id=prof.profile_id))
                )
                item2 = app2.pending_downloads.list_pending()[0]
                assert item2["id"] == did
                st, _, raw = await _http(
                    app2,
                    "POST",
                    f"/api/v1/pending-downloads/{did}/claim",
                    cookie=cookie2,
                    csrf=csrf2,
                )
                assert st == 200
                token2 = json.loads(raw.decode("utf-8"))["claim_token"]
                st, _, raw = await _http(
                    app2,
                    "POST",
                    f"/api/v1/pending-downloads/{did}/ack",
                    cookie=cookie2,
                    csrf=csrf2,
                    headers=[(b"x-download-claim", token2.encode("latin1"))],
                )
                assert st == 200
                assert app2.pending_downloads.list_pending() == []
            finally:
                await _shutdown(in_q2, out_q2, task2)
        finally:
            app2.hub.store.close()
    finally:
        app.hub.store.close()


@pytest.mark.asyncio
async def test_historical_artifact_is_not_auto_delivered_and_profile_delete_cleans_pending(
    tmp_path: Path,
) -> None:
    app = create_asgi_app(
        data_root=tmp_path / "data",
        admin_credential="admin-secret-999",
        allowed_origin="http://127.0.0.1:56661",
        supervisor_tick_sec=0.05,
    )
    try:
        font_id = _seed_font(app, tmp_path)
        prof = app.hub.store.create_profile(name="Historical", font_set_id=font_id)
        _, dl_dir = app.artifacts.ensure_exchange_dirs(prof.profile_id)
        # Create a historical artifact through the legacy reconciliation path.
        (dl_dir / "old.txt").write_bytes(b"OLD_ARTIFACT")
        added, _ = app.artifacts.reconcile_profile_downloads(prof.profile_id)
        assert [a.filename for a in added] == ["old.txt"]

        cookie, csrf = await _login(app, "admin-secret-999")
        await app.hub.coordinator.start_profile(prof.profile_id)
        in_q, out_q, task = await _running(app)
        try:
            app.artifacts.per_profile_quota_bytes = 30
            (dl_dir / "new.txt").write_bytes(b"NEW_DOWNLOAD")
            (dl_dir / "over_quota.bin").write_bytes(b"X" * 50)
            (dl_dir / "partial.bin.crdownload").write_bytes(b"PARTIAL")
            await _wait_until(
                lambda: any(
                    it["name"] == "new.txt" for it in app.pending_downloads.list_pending()
                )
            )
            await asyncio.sleep(0.3)
            pending = app.pending_downloads.list_pending()
            assert [it["name"] for it in pending] == ["new.txt"]
            assert (dl_dir / "over_quota.bin").exists()
            assert app.hub.coordinator.activities[prof.profile_id].active_downloads >= 2

            # Environment deletion removes pending files and records, but leaves historical artifact.
            st, _, raw = await _http(
                app,
                "POST",
                "/api/v1/profile-deletions",
                cookie=cookie,
                csrf=csrf,
                body=json.dumps({"profile_ids": [prof.profile_id]}).encode("utf-8"),
            )
            assert st == 202
            assert app.pending_downloads.list_pending() == []
            assert not (dl_dir / "new.txt").exists()
            assert not (dl_dir / "over_quota.bin").exists()
            assert not (dl_dir / "partial.bin.crdownload").exists()
            assert (dl_dir / "old.txt").exists()
            assert any(
                a.filename == "old.txt"
                for a in app.artifacts.list_for_profile(prof.profile_id)
            )
        finally:
            await _shutdown(in_q, out_q, task)
    finally:
        app.hub.store.close()


@pytest.mark.asyncio
async def test_symlink_and_path_traversal_are_rejected(tmp_path: Path) -> None:
    app = create_asgi_app(
        data_root=tmp_path / "data",
        admin_credential="admin-secret-999",
        allowed_origin="http://127.0.0.1:56661",
        supervisor_tick_sec=0.05,
    )
    try:
        font_id = _seed_font(app, tmp_path)
        prof = app.hub.store.create_profile(name="Symlink", font_set_id=font_id)
        _, dl_dir = app.artifacts.ensure_exchange_dirs(prof.profile_id)
        outside = tmp_path / "outside.txt"
        outside.write_bytes(b"SECRET")
        (dl_dir / "link.txt").symlink_to(outside)
        (dl_dir / "probe.txt").write_bytes(b"PROBE")
        cookie, csrf = await _login(app, "admin-secret-999")
        in_q, out_q, task = await _running(app)
        try:
            await _wait_until(
                lambda: any(it["name"] == "probe.txt" for it in app.pending_downloads.list_pending())
            )
            assert [it["name"] for it in app.pending_downloads.list_pending()] == ["probe.txt"]

            st, _, raw = await _http(
                app,
                "GET",
                "/api/v1/pending-downloads/..%2F..%2Fetc%2Fpasswd/content",
                cookie=cookie,
            )
            assert st == 404
            assert json.loads(raw.decode("utf-8"))["error"] == "download_not_found"

            # A tracked file replaced by a symlink is rejected without touching the target.
            probe = app.pending_downloads.list_pending()[0]
            st, _, raw = await _http(
                app,
                "POST",
                f"/api/v1/pending-downloads/{probe['id']}/claim",
                cookie=cookie,
                csrf=csrf,
            )
            assert st == 200
            token = json.loads(raw.decode("utf-8"))["claim_token"]
            (dl_dir / "probe.txt").unlink()
            (dl_dir / "probe.txt").symlink_to(outside)
            st, _, raw = await _http(
                app,
                "GET",
                f"/api/v1/pending-downloads/{probe['id']}/content",
                cookie=cookie,
                headers=[(b"x-download-claim", token.encode("latin1"))],
            )
            assert st == 409
            assert json.loads(raw.decode("utf-8"))["error"] == "download_unavailable"
            assert outside.read_bytes() == b"SECRET"
            assert app.pending_downloads.list_pending()[0]["state"] == "pending"
        finally:
            await _shutdown(in_q, out_q, task)
    finally:
        app.hub.store.close()


@pytest.mark.asyncio
async def test_claim_renew_extends_lease_across_original_expiry(tmp_path: Path) -> None:
    now = [time.time()]
    base = now[0]
    app = create_asgi_app(
        data_root=tmp_path / "data",
        admin_credential="admin-secret-999",
        allowed_origin="http://127.0.0.1:56661",
        supervisor_tick_sec=0.05,
        pending_download_clock=lambda: now[0],
    )
    try:
        font_id = _seed_font(app, tmp_path)
        prof = app.hub.store.create_profile(name="RenewLease", font_set_id=font_id)
        _, dl_dir = app.artifacts.ensure_exchange_dirs(prof.profile_id)
        (dl_dir / "renew.bin").write_bytes(b"RENEW_DATA")
        cookie, csrf = await _login(app, "admin-secret-999")
        in_q, out_q, task = await _running(app)
        try:
            await _wait_until(lambda: bool(app.pending_downloads.list_pending()))
            did = app.pending_downloads.list_pending()[0]["id"]
            app.pending_downloads.claim_ttl_seconds = 10.0
            st, _, raw = await _http(
                app,
                "POST",
                f"/api/v1/pending-downloads/{did}/claim",
                cookie=cookie,
                csrf=csrf,
            )
            assert st == 200
            claim = json.loads(raw.decode("utf-8"))
            token = claim["claim_token"]
            assert abs(
                datetime.fromisoformat(claim["claim_expires_at"]).timestamp() - (base + 10.0)
            ) < 1e-6
            now[0] = base + 5.0
            st, _, raw = await _http(
                app,
                "POST",
                f"/api/v1/pending-downloads/{did}/renew",
                cookie=cookie,
                csrf=csrf,
                headers=[(b"x-download-claim", token.encode("latin1"))],
            )
            assert st == 200
            renewed = json.loads(raw.decode("utf-8"))
            assert abs(
                datetime.fromisoformat(renewed["claim_expires_at"]).timestamp()
                - (base + 15.0)
            ) < 1e-6
            now[0] = base + 12.0  # past original expiry, inside renewed lease
            st, _, body = await _http(
                app,
                "GET",
                f"/api/v1/pending-downloads/{did}/content",
                cookie=cookie,
                headers=[(b"x-download-claim", token.encode("latin1"))],
            )
            assert st == 200 and body == b"RENEW_DATA"
            st, _, _ = await _http(
                app,
                "POST",
                f"/api/v1/pending-downloads/{did}/ack",
                cookie=cookie,
                csrf=csrf,
                headers=[(b"x-download-claim", token.encode("latin1"))],
            )
            assert st == 200
        finally:
            await _shutdown(in_q, out_q, task)
    finally:
        app.hub.store.close()


@pytest.mark.asyncio
async def test_background_expired_claim_emits_released_sse_with_download_id(
    tmp_path: Path,
) -> None:
    app = create_asgi_app(
        data_root=tmp_path / "data",
        admin_credential="admin-secret-999",
        allowed_origin="http://127.0.0.1:56661",
        supervisor_tick_sec=0.05,
    )
    try:
        font_id = _seed_font(app, tmp_path)
        prof = app.hub.store.create_profile(name="BackgroundExpiry", font_set_id=font_id)
        _, dl_dir = app.artifacts.ensure_exchange_dirs(prof.profile_id)
        (dl_dir / "expire_bg.bin").write_bytes(b"EXPIRE_BG")
        cookie, csrf = await _login(app, "admin-secret-999")
        in_q, out_q, task = await _running(app)
        try:
            _, sub_q = app.hub.subscribe_sse()
            await _wait_until(lambda: bool(app.pending_downloads.list_pending()))
            did = app.pending_downloads.list_pending()[0]["id"]
            app.pending_downloads.claim_ttl_seconds = 0.05
            st, _, raw = await _http(
                app,
                "POST",
                f"/api/v1/pending-downloads/{did}/claim",
                cookie=cookie,
                csrf=csrf,
            )
            assert st == 200
            token = json.loads(raw.decode("utf-8"))["claim_token"]
            while not sub_q.empty():
                sub_q.get_nowait()
            await asyncio.sleep(0.08)
            frame = await _wait_sse_frame(
                sub_q,
                "event: pending_downloads_changed",
                '"change": "released"',
                f'"{did}"',
                timeout=2.0,
            )
            assert token not in frame
            assert app.pending_downloads.list_pending()[0]["state"] == "pending"
        finally:
            await _shutdown(in_q, out_q, task)
    finally:
        app.hub.store.close()


@pytest.mark.asyncio
async def test_expired_claim_route_releases_and_emits_released_sse(tmp_path: Path) -> None:
    app = create_asgi_app(
        data_root=tmp_path / "data",
        admin_credential="admin-secret-999",
        allowed_origin="http://127.0.0.1:56661",
        supervisor_tick_sec=5.0,
    )
    try:
        font_id = _seed_font(app, tmp_path)
        prof = app.hub.store.create_profile(name="ExpiredRoute", font_set_id=font_id)
        _, dl_dir = app.artifacts.ensure_exchange_dirs(prof.profile_id)
        (dl_dir / "expire.bin").write_bytes(b"EXPIRE")
        cookie, csrf = await _login(app, "admin-secret-999")
        in_q, out_q, task = await _running(app)
        try:
            _, sub_q = app.hub.subscribe_sse()
            assert len(app.pending_downloads.list_pending()) == 1
            did = app.pending_downloads.list_pending()[0]["id"]
            app.pending_downloads.claim_ttl_seconds = 0.05
            st, _, raw = await _http(
                app,
                "POST",
                f"/api/v1/pending-downloads/{did}/claim",
                cookie=cookie,
                csrf=csrf,
            )
            assert st == 200
            token = json.loads(raw.decode("utf-8"))["claim_token"]
            while not sub_q.empty():
                sub_q.get_nowait()
            await asyncio.sleep(0.08)
            st, _, raw = await _http(
                app,
                "GET",
                f"/api/v1/pending-downloads/{did}/content",
                cookie=cookie,
                headers=[(b"x-download-claim", token.encode("latin1"))],
            )
            assert st == 409
            assert json.loads(raw.decode("utf-8"))["error"] == "claim_expired"
            released = await _wait_sse_frame(
                sub_q, "event: pending_downloads_changed", '"change": "released"'
            )
            assert did in released
            assert app.pending_downloads.list_pending()[0]["state"] == "pending"
        finally:
            await _shutdown(in_q, out_q, task)
    finally:
        app.hub.store.close()


@pytest.mark.asyncio
async def test_content_stream_interruption_releases_claim_and_emits_released_sse(
    tmp_path: Path,
) -> None:
    app = create_asgi_app(
        data_root=tmp_path / "data",
        admin_credential="admin-secret-999",
        allowed_origin="http://127.0.0.1:56661",
        supervisor_tick_sec=0.05,
    )
    try:
        font_id = _seed_font(app, tmp_path)
        prof = app.hub.store.create_profile(name="StreamInterrupt", font_set_id=font_id)
        _, dl_dir = app.artifacts.ensure_exchange_dirs(prof.profile_id)
        (dl_dir / "stream.bin").write_bytes(b"STREAM_PAYLOAD" * 64)
        cookie, csrf = await _login(app, "admin-secret-999")
        in_q, out_q, task = await _running(app)
        try:
            _, sub_q = app.hub.subscribe_sse()
            await _wait_until(lambda: bool(app.pending_downloads.list_pending()))
            did = app.pending_downloads.list_pending()[0]["id"]
            st, _, raw = await _http(
                app,
                "POST",
                f"/api/v1/pending-downloads/{did}/claim",
                cookie=cookie,
                csrf=csrf,
            )
            assert st == 200
            token = json.loads(raw.decode("utf-8"))["claim_token"]
            while not sub_q.empty():
                sub_q.get_nowait()

            sent: list[dict[str, Any]] = []
            disconnected = False

            async def receive() -> dict[str, Any]:
                nonlocal disconnected
                if not disconnected:
                    disconnected = True
                    return {"type": "http.request", "body": b"", "more_body": False}
                return {"type": "http.disconnect"}

            async def send(msg: dict[str, Any]) -> None:
                sent.append(msg)
                if msg["type"] == "http.response.body" and msg.get("more_body"):
                    raise ConnectionError("client disconnected")

            with pytest.raises(ConnectionError):
                await app(
                    {
                        "type": "http",
                        "method": "GET",
                        "path": f"/api/v1/pending-downloads/{did}/content",
                        "query_string": b"",
                        "headers": [
                            (b"origin", b"http://127.0.0.1:56661"),
                            (b"cookie", cookie.encode("latin1")),
                            (b"x-download-claim", token.encode("latin1")),
                        ],
                    },
                    receive,
                    send,
                )
            assert (dl_dir / "stream.bin").exists()
            released = await _wait_sse_frame(
                sub_q, "event: pending_downloads_changed", '"change": "released"'
            )
            assert did in released
            assert app.pending_downloads.list_pending()[0]["state"] == "pending"
            st, _, _ = await _http(
                app,
                "GET",
                f"/api/v1/pending-downloads/{did}/content",
                cookie=cookie,
                headers=[(b"x-download-claim", token.encode("latin1"))],
            )
            assert st == 409
            st, _, raw = await _http(
                app,
                "POST",
                f"/api/v1/pending-downloads/{did}/claim",
                cookie=cookie,
                csrf=csrf,
            )
            assert st == 200
            assert json.loads(raw.decode("utf-8"))["claim_token"]
        finally:
            await _shutdown(in_q, out_q, task)
    finally:
        app.hub.store.close()


@pytest.mark.asyncio
async def test_historical_download_hash_check_distinguishes_same_name_size_and_touch(
    tmp_path: Path,
) -> None:
    app = create_asgi_app(
        data_root=tmp_path / "data",
        admin_credential="admin-secret-999",
        allowed_origin="http://127.0.0.1:56661",
        supervisor_tick_sec=0.05,
    )
    try:
        font_id = _seed_font(app, tmp_path)
        prof = app.hub.store.create_profile(name="HistoryHash", font_set_id=font_id)
        _, dl_dir = app.artifacts.ensure_exchange_dirs(prof.profile_id)
        (dl_dir / "same.bin").write_bytes(b"OLD_CONTENT_1")
        added, _ = app.artifacts.reconcile_profile_downloads(prof.profile_id)
        assert [a.filename for a in added] == ["same.bin"]

        # Touch-only metadata change of the historical file stays excluded.
        os.utime(dl_dir / "same.bin", None)
        scan = app.pending_downloads.scan_profile(prof.profile_id)
        assert scan.pending_count == 0
        assert app.pending_downloads.list_pending() == []

        # Same name + same size with different bytes is a new download and becomes pending.
        (dl_dir / "same.bin").write_bytes(b"NEW_CONTENT_1")
        scan2 = app.pending_downloads.scan_profile(prof.profile_id)
        assert scan2.pending_count == 1
        assert [it["name"] for it in app.pending_downloads.list_pending()] == ["same.bin"]
    finally:
        app.hub.store.close()


@pytest.mark.asyncio
async def test_direct_profile_delete_intent_cleans_pending_downloads(tmp_path: Path) -> None:
    app = create_asgi_app(
        data_root=tmp_path / "data",
        admin_credential="admin-secret-999",
        allowed_origin="http://127.0.0.1:56661",
        supervisor_tick_sec=0.05,
    )
    try:
        font_id = _seed_font(app, tmp_path)
        prof = app.hub.store.create_profile(name="DirectDelete", font_set_id=font_id)
        _, dl_dir = app.artifacts.ensure_exchange_dirs(prof.profile_id)
        cookie, csrf = await _login(app, "admin-secret-999")
        in_q, out_q, task = await _running(app)
        try:
            (dl_dir / "pending.txt").write_bytes(b"PENDING")
            await _wait_until(
                lambda: any(
                    it["name"] == "pending.txt"
                    for it in app.pending_downloads.list_pending(profile_id=prof.profile_id)
                )
            )
            st, _, raw = await _http(
                app,
                "DELETE",
                f"/api/v1/profiles/{prof.profile_id}",
                cookie=cookie,
                csrf=csrf,
            )
            assert st == 202
            await _wait_until(lambda: prof.profile_id not in app.hub.store.profiles)
            await _wait_until(
                lambda: app.pending_downloads.list_pending(profile_id=prof.profile_id) == []
            )
            assert not (dl_dir / "pending.txt").exists()
        finally:
            await _shutdown(in_q, out_q, task)
    finally:
        app.hub.store.close()
