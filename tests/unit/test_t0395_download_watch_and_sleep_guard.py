"""Unit tests for t0395 background watcher SSE push, index-only HTTP list queries, and idle sleep guard."""

from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest

from cbrowser.next_core import create_asgi_app


@asynccontextmanager
async def _running_asgi_app(app: Any):
    in_q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
    out_q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
    await in_q.put({"type": "lifespan.startup"})
    task = asyncio.create_task(app({"type": "lifespan"}, in_q.get, out_q.put))
    started = await asyncio.wait_for(out_q.get(), timeout=5.0)
    assert started["type"] == "lifespan.startup.complete", started
    try:
        yield app
    finally:
        await in_q.put({"type": "lifespan.shutdown"})
        done = await asyncio.wait_for(out_q.get(), timeout=5.0)
        assert done["type"] == "lifespan.shutdown.complete", done
        await asyncio.wait_for(task, timeout=5.0)


async def _asgi_http(
    app: Any,
    method: str,
    path: str,
    *,
    cookie: str = "",
    csrf: str = "",
    origin: str = "http://127.0.0.1:56661",
    body: bytes = b"",
    query_string: bytes = b"",
    headers: list[tuple[bytes, bytes]] | None = None,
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

    req_headers: list[tuple[bytes, bytes]] = [(b"origin", origin.encode("latin1"))]
    if cookie:
        req_headers.append((b"cookie", cookie.encode("latin1")))
    if csrf:
        req_headers.append((b"x-csrf-token", csrf.encode("latin1")))
    if body:
        req_headers.append((b"content-type", b"application/json"))
    req_headers.extend(headers or [])

    await app(
        {"type": "http", "method": method, "path": path, "query_string": query_string, "headers": req_headers},
        receive,
        send,
    )
    start = next(m for m in sent if m["type"] == "http.response.start")
    raw = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return int(start["status"]), list(start["headers"]), raw


async def _login_headers(app: Any, password: str, origin: str = "http://127.0.0.1:56661") -> tuple[str, str]:
    st, hdrs, raw = await _asgi_http(
        app,
        "POST",
        "/api/v1/auth/login",
        origin=origin,
        body=json.dumps({"password": password}).encode("utf-8"),
    )
    assert st == 200
    csrf = json.loads(raw.decode("utf-8"))["csrf_token"]
    cookie = "; ".join(v.decode("latin1").split(";", 1)[0] for k, v in hdrs if k == b"set-cookie")
    return cookie, csrf


def _seed_font(app: Any, tmp_path: Path) -> str:
    fdir = tmp_path / f"fonts_{id(app)}"
    fdir.mkdir(exist_ok=True)
    (fdir / "Segoe.ttf").write_bytes(b"TTF" * 32)
    return app.hub.vault.import_and_seal_directory(
        asset_kind="font_set", source_dir=fdir, platform="windows"
    ).asset_id


async def test_list_artifacts_reads_index_only_without_scanning_or_waiting_for_verification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = create_asgi_app(
        data_root=tmp_path / "data",
        admin_credential="admin-secret-999",
        allowed_origin="http://127.0.0.1:56661",
    )
    try:
        font_id = _seed_font(app, tmp_path)
        prof = app.hub.store.create_profile(name="IndexOnly", font_set_id=font_id)
        _, dl_dir = app.artifacts.ensure_exchange_dirs(prof.profile_id)
        (dl_dir / "unscanned_on_disk.pdf").write_bytes(b"%PDF-NOT-SCANNED-ON-GET")
        cookie, _ = await _login_headers(app, "admin-secret-999")

        orig_scandir = os.scandir
        scanned_dl_dirs: list[str] = []

        def _spy_scandir(path: Any = ".") -> Any:
            p_str = os.fspath(path)
            if "exchange/downloads" in p_str or "exchange\\downloads" in p_str:
                scanned_dl_dirs.append(p_str)
            return orig_scandir(path)

        monkeypatch.setattr(os, "scandir", _spy_scandir)

        reconcile_lock = app.artifacts._profile_reconcile_lock(prof.profile_id)
        entered = threading.Event()
        release = threading.Event()

        def _hold_reconcile() -> None:
            with reconcile_lock:
                entered.set()
                release.wait(timeout=2.0)

        holder = threading.Thread(target=_hold_reconcile, daemon=True)
        holder.start()
        assert entered.wait(timeout=1.0)
        try:
            t0 = time.monotonic()
            st, _, raw = await _asgi_http(
                app,
                "GET",
                f"/api/v1/profiles/{prof.profile_id}/artifacts",
                cookie=cookie,
            )
            elapsed = time.monotonic() - t0
            assert st == 200
            assert json.loads(raw.decode("utf-8")) == []
            assert scanned_dl_dirs == []
            assert elapsed < 0.2
        finally:
            release.set()
            holder.join(timeout=2.0)
    finally:
        app.hub.store.close()


async def test_background_auto_discovery_without_list_queries_emits_sse_and_handles_same_size_overwrite(
    tmp_path: Path,
) -> None:
    app = create_asgi_app(
        data_root=tmp_path / "data",
        admin_credential="admin-secret-999",
        allowed_origin="http://127.0.0.1:56661",
        supervisor_tick_sec=0.2,
    )
    try:
        font_id = _seed_font(app, tmp_path)
        prof = app.hub.store.create_profile(name="AutoDiscovery", font_set_id=font_id)
        _, dl_dir = app.artifacts.ensure_exchange_dirs(prof.profile_id)
        cookie, csrf = await _login_headers(app, "admin-secret-999")

        async def _wait_pending_sse(sub_q: Any) -> str:
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                try:
                    frame = await asyncio.wait_for(sub_q.get(), timeout=0.3)
                    if "event: pending_downloads_changed" in frame and prof.profile_id in frame:
                        return frame
                except TimeoutError:
                    pass
            raise AssertionError("pending_downloads_changed SSE event not received")

        async def _claim_content_release() -> bytes:
            st, _, raw = await _asgi_http(
                app, "GET", "/api/v1/pending-downloads", cookie=cookie
            )
            assert st == 200
            items = json.loads(raw.decode("utf-8"))
            assert len(items) == 1
            did = items[0]["id"]
            st, _, raw = await _asgi_http(
                app, "POST", f"/api/v1/pending-downloads/{did}/claim", cookie=cookie, csrf=csrf
            )
            assert st == 200
            token = json.loads(raw.decode("utf-8"))["claim_token"]
            st, _, body = await _asgi_http(
                app,
                "GET",
                f"/api/v1/pending-downloads/{did}/content",
                cookie=cookie,
                headers=[(b"x-download-claim", token.encode("latin1"))],
            )
            assert st == 200
            st, _, _ = await _asgi_http(
                app,
                "POST",
                f"/api/v1/pending-downloads/{did}/release",
                cookie=cookie,
                csrf=csrf,
                headers=[(b"x-download-claim", token.encode("latin1"))],
            )
            assert st == 200
            return body

        async with _running_asgi_app(app):
            _, sub_q = app.hub.subscribe_sse()
            try:
                payload_a = b"CONTENT_VERSION_AAAA_1234567890"
                (dl_dir / "payload.bin").write_bytes(payload_a)

                frame_a = await _wait_pending_sse(sub_q)
                assert prof.profile_id in frame_a

                st, _, raw = await _asgi_http(
                    app, "GET", f"/api/v1/profiles/{prof.profile_id}/artifacts", cookie=cookie
                )
                assert st == 200 and json.loads(raw.decode("utf-8")) == []
                assert await _claim_content_release() == payload_a
                while not sub_q.empty():
                    sub_q.get_nowait()

                await asyncio.sleep(0.5)
                extra_sse = []
                while not sub_q.empty():
                    frm = sub_q.get_nowait()
                    if "event: pending_downloads_changed" in frm:
                        extra_sse.append(frm)
                assert extra_sse == []

                payload_b = b"CONTENT_VERSION_BBBB_0987654321"
                assert len(payload_b) == len(payload_a)
                (dl_dir / "payload.bin").write_bytes(payload_b)
                await _wait_pending_sse(sub_q)
                assert await _claim_content_release() == payload_b
                while not sub_q.empty():
                    sub_q.get_nowait()

                payload_c = b"CONTENT_VERSION_CCCC_1122334455"
                assert len(payload_c) == len(payload_a)
                tmp_src = tmp_path / "atomic_replace.tmp"
                tmp_src.write_bytes(payload_c)
                os.replace(tmp_src, dl_dir / "payload.bin")
                await _wait_pending_sse(sub_q)
                assert await _claim_content_release() == payload_c
                while not sub_q.empty():
                    sub_q.get_nowait()

                (dl_dir / "payload.bin").write_bytes(payload_a)
                await _wait_pending_sse(sub_q)
                assert await _claim_content_release() == payload_a
                assert app.artifacts.list_for_profile(prof.profile_id) == []
            finally:
                app.hub.unsubscribe_sse(sub_q)
    finally:
        app.hub.store.close()


async def test_idle_sleep_guard_blocks_during_temp_and_pending_download_until_ack_or_cancel(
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
        prof = app.hub.store.create_profile(name="IdleGuard", font_set_id=font_id)
        app.hub.store.update_settings(idle_sleep_enabled=True, idle_sleep_minutes=1)
        await app.hub.coordinator.start_profile(prof.profile_id)
        _, dl_dir = app.artifacts.ensure_exchange_dirs(prof.profile_id)
        cookie, csrf = await _login_headers(app, "admin-secret-999")

        async with _running_asgi_app(app):
            part = dl_dir / "movie.mp4.crdownload"
            part.write_bytes(b"partial-bytes")
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                if app.hub.coordinator.activities[prof.profile_id].active_downloads == 1:
                    break
                await asyncio.sleep(0.05)
            assert app.hub.coordinator.activities[prof.profile_id].active_downloads == 1

            mono_t0 = time.monotonic()
            assert await app.hub.coordinator.evaluate_idle_sleep(mono_t0) == []
            assert app.hub.store.profiles[prof.profile_id].runtime.sleep_defer_reason == "active_download"
            assert await app.hub.coordinator.evaluate_idle_sleep(mono_t0 + 120.0) == []

            part.write_bytes(b"COMPLETED_MOVIE_BYTES")
            part.rename(dl_dir / "movie.mp4")
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                if (
                    app.pending_downloads.list_pending()
                    and app.hub.coordinator.activities[prof.profile_id].active_downloads == 1
                ):
                    break
                await asyncio.sleep(0.05)
            assert app.hub.coordinator.activities[prof.profile_id].active_downloads == 1
            assert app.artifacts.list_for_profile(prof.profile_id) == []
            mono_pending = time.monotonic()
            assert await app.hub.coordinator.evaluate_idle_sleep(mono_pending + 120.0) == []

            item = app.pending_downloads.list_pending()[0]
            st, _, raw = await _asgi_http(
                app, "POST", f"/api/v1/pending-downloads/{item['id']}/claim", cookie=cookie, csrf=csrf
            )
            assert st == 200
            token = json.loads(raw.decode("utf-8"))["claim_token"]
            st, _, _ = await _asgi_http(
                app,
                "POST",
                f"/api/v1/pending-downloads/{item['id']}/ack",
                cookie=cookie,
                csrf=csrf,
                headers=[(b"x-download-claim", token.encode("latin1"))],
            )
            assert st == 200
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                if app.hub.coordinator.activities[prof.profile_id].active_downloads == 0:
                    break
                await asyncio.sleep(0.05)
            assert app.hub.coordinator.activities[prof.profile_id].active_downloads == 0

            mono_complete = time.monotonic()
            await app.hub.coordinator.evaluate_idle_sleep(mono_complete)
            assert await app.hub.coordinator.evaluate_idle_sleep(mono_complete + 65.0) == [prof.profile_id]

            await app.hub.coordinator.start_profile(prof.profile_id)
            part2 = dl_dir / "cancelled.zip.crdownload"
            part2.write_bytes(b"partial-cancel")
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                if app.hub.coordinator.activities[prof.profile_id].active_downloads == 1:
                    break
                await asyncio.sleep(0.05)
            assert app.hub.coordinator.activities[prof.profile_id].active_downloads == 1
            mono_blocked = time.monotonic()
            assert await app.hub.coordinator.evaluate_idle_sleep(mono_blocked) == []
            assert await app.hub.coordinator.evaluate_idle_sleep(mono_blocked + 120.0) == []

            part2.unlink()
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                if app.hub.coordinator.activities[prof.profile_id].active_downloads == 0:
                    break
                await asyncio.sleep(0.05)
            assert app.hub.coordinator.activities[prof.profile_id].active_downloads == 0

            mono_t1 = time.monotonic()
            await app.hub.coordinator.evaluate_idle_sleep(mono_t1)
            assert await app.hub.coordinator.evaluate_idle_sleep(mono_t1 + 65.0) == [prof.profile_id]
            assert app.artifacts.list_for_profile(prof.profile_id) == []
    finally:
        app.hub.store.close()


async def test_out_of_order_watcher_events_and_watcher_crash_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import watchfiles

    app = create_asgi_app(
        data_root=tmp_path / "asgi_chaotic",
        admin_credential="admin-secret-999",
        allowed_origin="http://127.0.0.1:56661",
        supervisor_tick_sec=0.1,
    )
    try:
        font_id = _seed_font(app, tmp_path)
        prof = app.hub.store.create_profile(name="ChaoticWatch", font_set_id=font_id)
        _, dl_dir = app.artifacts.ensure_exchange_dirs(prof.profile_id)

        ready_to_corrupt = asyncio.Event()
        crash_done = asyncio.Event()
        calls = 0

        async def _targeted_awatch(watch_root: Path, **kwargs: Any):
            nonlocal calls
            calls += 1
            stop_ev = kwargs["stop_event"]
            target_file = watch_root / prof.profile_id / "exchange" / "downloads" / "ordered.bin"
            if calls == 1:
                await ready_to_corrupt.wait()
                yield {
                    (watchfiles.Change.deleted, str(target_file)),
                    (watchfiles.Change.added, str(target_file)),
                    (watchfiles.Change.modified, str(target_file)),
                    (watchfiles.Change.added, str(target_file.parent / "ghost_missing.bin")),
                }
                await asyncio.sleep(0.05)
                crash_done.set()
                raise RuntimeError("simulated watcher crash")
            await stop_ev.wait()

        monkeypatch.setattr(watchfiles, "awatch", _targeted_awatch)

        async with _running_asgi_app(app):
            _, sub_q = app.hub.subscribe_sse()
            try:
                (dl_dir / "ordered.bin").write_bytes(b"ORDERED_PAYLOAD")
                sse_count = 0
                deadline = time.monotonic() + 2.5
                while time.monotonic() < deadline and sse_count < 1:
                    try:
                        frame = await asyncio.wait_for(sub_q.get(), timeout=0.2)
                        if "event: pending_downloads_changed" in frame and prof.profile_id in frame:
                            sse_count += 1
                    except TimeoutError:
                        pass
                assert sse_count == 1
                assert [p["name"] for p in app.pending_downloads.list_pending()] == ["ordered.bin"]

                # Stale deleted/added/modified + ghost batch against synced file & crash watcher
                ready_to_corrupt.set()
                await asyncio.wait_for(crash_done.wait(), timeout=2.0)
                await asyncio.sleep(0.35)
                while not sub_q.empty():
                    frm = sub_q.get_nowait()
                    if "event: pending_downloads_changed" in frm and prof.profile_id in frm:
                        sse_count += 1
                assert sse_count == 1
                assert [p["name"] for p in app.pending_downloads.list_pending()] == ["ordered.bin"]

                # Compensating sync still discovers post-crash downloads and emits SSE #2
                (dl_dir / "post_crash.bin").write_bytes(b"COMPENSATED_AFTER_CRASH")
                deadline = time.monotonic() + 2.5
                while time.monotonic() < deadline and sse_count < 2:
                    try:
                        frame = await asyncio.wait_for(sub_q.get(), timeout=0.2)
                        if "event: pending_downloads_changed" in frame and prof.profile_id in frame:
                            sse_count += 1
                    except TimeoutError:
                        pass
                assert sse_count == 2
                assert sorted(p["name"] for p in app.pending_downloads.list_pending()) == [
                    "ordered.bin",
                    "post_crash.bin",
                ]
            finally:
                app.hub.unsubscribe_sse(sub_q)
    finally:
        app.hub.store.close()
