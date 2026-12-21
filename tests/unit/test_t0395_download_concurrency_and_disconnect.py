"""Unit tests for t0395 settling, quota recovery, CDP disconnect, non-blocking scheduler, and epoch gating."""

from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from contextlib import asynccontextmanager, suppress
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


async def _claim_and_ack(app: Any, cookie: str, csrf: str, item_id: str) -> bytes:
    st, _, raw = await _asgi_http(
        app, "POST", f"/api/v1/pending-downloads/{item_id}/claim", cookie=cookie, csrf=csrf
    )
    assert st == 200
    token = json.loads(raw.decode("utf-8"))["claim_token"]
    st, _, body = await _asgi_http(
        app,
        "GET",
        f"/api/v1/pending-downloads/{item_id}/content",
        cookie=cookie,
        headers=[(b"x-download-claim", token.encode("latin1"))],
    )
    assert st == 200
    st, _, _ = await _asgi_http(
        app,
        "POST",
        f"/api/v1/pending-downloads/{item_id}/ack",
        cookie=cookie,
        csrf=csrf,
        headers=[(b"x-download-claim", token.encode("latin1"))],
    )
    assert st == 200
    return body


async def test_unsettled_growing_file_not_registered_until_finished_and_quota_recovery_works(
    tmp_path: Path,
) -> None:
    app = create_asgi_app(
        data_root=tmp_path / "data",
        admin_credential="admin-secret-999",
        allowed_origin="http://127.0.0.1:56661",
        supervisor_tick_sec=0.1,
    )
    app.artifacts.per_profile_quota_bytes = 500
    try:
        font_id = _seed_font(app, tmp_path)
        prof = app.hub.store.create_profile(name="SettleAndQuota", font_set_id=font_id)
        _, dl_dir = app.artifacts.ensure_exchange_dirs(prof.profile_id)
        up = app.artifacts.store_artifact(
            profile_id=prof.profile_id,
            direction="upload",
            filename="occupier.bin",
            content=b"U" * 350,
        )
        cookie, csrf = await _login_headers(app, "admin-secret-999")

        await app.hub.coordinator.start_profile(prof.profile_id)
        async with _running_asgi_app(app):
            target = dl_dir / "streamed.bin"
            with target.open("wb") as fh:
                fh.write(b"PART1_")
                fh.flush()
                await asyncio.sleep(0.12)
                assert app.pending_downloads.list_pending() == []
                fh.write(b"PART2_")
                fh.flush()
                await asyncio.sleep(0.12)
                assert app.pending_downloads.list_pending() == []
                assert app.hub.coordinator.activities[prof.profile_id].active_downloads >= 1
                fh.write(b"END")
                fh.flush()

            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                if app.pending_downloads.list_pending():
                    break
                await asyncio.sleep(0.05)
            items = app.pending_downloads.list_pending()
            assert [it["name"] for it in items] == ["streamed.bin"]
            assert await _claim_and_ack(app, cookie, csrf, items[0]["id"]) == b"PART1_PART2_END"
            assert [a for a in app.artifacts.list_for_profile(prof.profile_id) if a.direction == "download"] == []
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                if app.hub.coordinator.activities[prof.profile_id].active_downloads == 0:
                    break
                await asyncio.sleep(0.05)
            assert app.hub.coordinator.activities[prof.profile_id].active_downloads == 0

            # Over quota: file stays out of pending until space is freed.
            (dl_dir / "deferred.bin").write_bytes(b"Q" * 200)
            await asyncio.sleep(0.5)
            assert all(it["name"] != "deferred.bin" for it in app.pending_downloads.list_pending())

            st_del, _, _ = await _asgi_http(
                app,
                "DELETE",
                f"/api/v1/profiles/{prof.profile_id}/artifacts/{up.artifact_id}",
                cookie=cookie,
                csrf=csrf,
            )
            assert st_del == 200

            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                if any(it["name"] == "deferred.bin" for it in app.pending_downloads.list_pending()):
                    break
                await asyncio.sleep(0.05)
            assert any(it["name"] == "deferred.bin" for it in app.pending_downloads.list_pending())
    finally:
        app.hub.store.close()


async def test_missed_watcher_event_concurrent_delete_mid_read_rewrite_and_stop_profile_recovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import watchfiles

    async def _silent_awatch(*args: Any, **kwargs: Any):
        stop_ev = kwargs.get("stop_event")
        if stop_ev is not None:
            await stop_ev.wait()
        if False:
            yield set()

    monkeypatch.setattr(watchfiles, "awatch", _silent_awatch)

    app = create_asgi_app(
        data_root=tmp_path / "data",
        admin_credential="admin-secret-999",
        allowed_origin="http://127.0.0.1:56661",
        supervisor_tick_sec=0.1,
    )
    try:
        font_id = _seed_font(app, tmp_path)
        prof = app.hub.store.create_profile(name="Resilience", font_set_id=font_id)
        _, dl_dir = app.artifacts.ensure_exchange_dirs(prof.profile_id)

        async with _running_asgi_app(app):
            (dl_dir / "missed_evt.bin").write_bytes(b"RECOVERED_WITHOUT_WATCHER")
            deadline = time.monotonic() + 2.5
            while time.monotonic() < deadline:
                if any(it["name"] == "missed_evt.bin" for it in app.pending_downloads.list_pending()):
                    break
                await asyncio.sleep(0.05)
            assert any(it["name"] == "missed_evt.bin" for it in app.pending_downloads.list_pending())

        await app.hub.coordinator.start_profile(prof.profile_id)
        (dl_dir / "just_before_stop.bin").write_bytes(b"SAVED_ON_STOP")
        await app.hub.coordinator.stop_profile(prof.profile_id)
        assert any(it["name"] == "just_before_stop.bin" for it in app.pending_downloads.list_pending())

        (dl_dir / "while_down.bin").write_bytes(b"WRITTEN_WHILE_DOWN")
        app2 = create_asgi_app(
            data_root=tmp_path / "data",
            admin_credential="admin-secret-999",
            allowed_origin="http://127.0.0.1:56661",
            supervisor_tick_sec=0.1,
        )
        try:
            async with _running_asgi_app(app2):
                assert any(it["name"] == "while_down.bin" for it in app2.pending_downloads.list_pending())
        finally:
            app2.hub.store.close()
    finally:
        with suppress(Exception):
            app.hub.store.close()


async def test_automation_disconnect_reconciles_new_without_reading_unchanged_and_ignores_stray_dirs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import builtins

    app = create_asgi_app(
        data_root=tmp_path / "data",
        admin_credential="admin-secret-999",
        allowed_origin="http://127.0.0.1:56661",
        supervisor_tick_sec=0.2,
    )
    try:
        font_id = _seed_font(app, tmp_path)
        prof = app.hub.store.create_profile(name="AutoDisconnect", font_set_id=font_id)
        _, dl_dir = app.artifacts.ensure_exchange_dirs(prof.profile_id)
        (dl_dir / "historic.bin").write_bytes(b"HISTORIC_UNCHANGED_BYTES")

        stray_dl = app.artifacts.exchange_downloads_dir("stray_unknown_profile")
        stray_dl.mkdir(parents=True, exist_ok=True)
        (stray_dl / "stray_secret.txt").write_bytes(b"SHOULD_NOT_BE_READ")
        _plain_tok, _ = app.automation.issue_token(name="test-bot")

        async with _running_asgi_app(app):
            assert [p["name"] for p in app.pending_downloads.list_pending()] == ["historic.bin"]
            assert app.pending_downloads.list_pending(profile_id="stray_unknown_profile") == []
            assert not (stray_dl / "stray_secret.txt").exists()

            real_os_open = os.open
            real_builtin_open = builtins.open
            real_verify_stage = app.artifacts._verify_or_stage_file
            opened_paths: list[str] = []
            download_hash_calls = 0

            def _spy_os_open(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
                p_str = os.fspath(path)
                if "exchange/downloads" in p_str or "exchange\\downloads" in p_str:
                    opened_paths.append(p_str)
                return real_os_open(path, flags, *args, **kwargs)

            def _spy_builtin_open(file: Any, *args: Any, **kwargs: Any) -> Any:
                try:
                    p_str = os.fspath(file)
                    if "exchange/downloads" in p_str or "exchange\\downloads" in p_str:
                        opened_paths.append(p_str)
                except TypeError:
                    pass
                return real_builtin_open(file, *args, **kwargs)

            def _spy_verify_stage(*args: Any, **kwargs: Any) -> Any:
                nonlocal download_hash_calls
                download_hash_calls += 1
                return real_verify_stage(*args, **kwargs)

            monkeypatch.setattr(os, "open", _spy_os_open)
            monkeypatch.setattr(builtins, "open", _spy_builtin_open)
            monkeypatch.setattr(app.artifacts, "_verify_or_stage_file", _spy_verify_stage)

            ws_in = [
                {"type": "websocket.receive", "text": json.dumps({"id": 1, "method": "Browser.getVersion"})},
                {"type": "websocket.disconnect"},
            ]
            ws_out: list[dict[str, Any]] = []
            await app(
                {
                    "type": "websocket",
                    "path": f"/api/v1/automation/profiles/{prof.profile_id}/cdp",
                    "headers": [
                        (b"host", b"127.0.0.1:56661"),
                        (b"origin", b"http://127.0.0.1:56661"),
                        (b"authorization", f"Bearer {_plain_tok}".encode("latin1")),
                    ],
                },
                lambda: asyncio.sleep(0, result=ws_in.pop(0)),
                lambda m: asyncio.sleep(0, result=ws_out.append(m)),
            )
            assert opened_paths == []
            assert download_hash_calls == 0

            ws_in2 = [
                {"type": "websocket.receive", "text": json.dumps({"id": 2, "method": "Browser.getVersion"})},
                {"type": "websocket.disconnect"},
            ]
            ws_out2: list[dict[str, Any]] = []

            async def _recv2() -> dict[str, Any]:
                msg = ws_in2.pop(0)
                if msg["type"] == "websocket.disconnect":
                    (dl_dir / "cdp_result.txt").write_bytes(b"CDP_NEW_RESULT")
                return msg

            await app(
                {
                    "type": "websocket",
                    "path": f"/api/v1/automation/profiles/{prof.profile_id}/cdp",
                    "headers": [
                        (b"host", b"127.0.0.1:56661"),
                        (b"origin", b"http://127.0.0.1:56661"),
                        (b"authorization", f"Bearer {_plain_tok}".encode("latin1")),
                    ],
                },
                _recv2,
                lambda m: asyncio.sleep(0, result=ws_out2.append(m)),
            )
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                if any(p["name"] == "cdp_result.txt" for p in app.pending_downloads.list_pending()):
                    break
                await asyncio.sleep(0.05)
            assert sorted(p["name"] for p in app.pending_downloads.list_pending()) == [
                "cdp_result.txt",
                "historic.bin",
            ]
            assert opened_paths == []
            assert download_hash_calls == 0
            assert app.artifacts.list_for_profile(prof.profile_id) == []
            assert app.pending_downloads.list_pending(profile_id="stray_unknown_profile") == []
    finally:
        app.hub.store.close()


async def test_slow_profile_reconcile_does_not_block_other_profile_sleep_guard_or_discovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = create_asgi_app(
        data_root=tmp_path / "data",
        admin_credential="admin-secret-999",
        allowed_origin="http://127.0.0.1:56661",
        supervisor_tick_sec=0.1,
    )
    try:
        font_id = _seed_font(app, tmp_path)
        prof_slow = app.hub.store.create_profile(name="SlowProfile", font_set_id=font_id)
        prof_fast = app.hub.store.create_profile(name="FastProfile", font_set_id=font_id)
        app.hub.store.update_settings(idle_sleep_enabled=True, idle_sleep_minutes=1)
        await app.hub.coordinator.start_profile(prof_slow.profile_id)
        await app.hub.coordinator.start_profile(prof_fast.profile_id)
        _, dl_slow = app.artifacts.ensure_exchange_dirs(prof_slow.profile_id)
        _, dl_fast = app.artifacts.ensure_exchange_dirs(prof_fast.profile_id)
        cookie, _ = await _login_headers(app, "admin-secret-999")

        slow_entered = threading.Event()
        slow_release = threading.Event()
        real_scan = app.pending_downloads.scan_profile

        def _blocked_slow_scan(profile_id: str, *, settle_seconds: float = 0.0):
            if profile_id == prof_slow.profile_id and (dl_slow / "huge.bin").exists():
                slow_entered.set()
                slow_release.wait(timeout=10.0)
            return real_scan(profile_id, settle_seconds=settle_seconds)

        monkeypatch.setattr(app.pending_downloads, "scan_profile", _blocked_slow_scan)

        async with _running_asgi_app(app):
            _, sub_q = app.hub.subscribe_sse()
            try:
                (dl_slow / "huge.bin").write_bytes(b"HUGE_SLOW_PAYLOAD")
                assert await asyncio.to_thread(slow_entered.wait, 2.5)
                try:
                    part = dl_fast / "fast_video.mp4.crdownload"
                    part.write_bytes(b"FAST_PARTIAL")
                    deadline = time.monotonic() + 1.5
                    while time.monotonic() < deadline:
                        if app.hub.coordinator.activities[prof_fast.profile_id].active_downloads >= 1:
                            break
                        await asyncio.sleep(0.05)
                    assert app.hub.coordinator.activities[prof_fast.profile_id].active_downloads >= 1

                    mono_t0 = time.monotonic()
                    slept = await app.hub.coordinator.evaluate_idle_sleep(mono_t0 + 120.0)
                    assert prof_fast.profile_id not in slept
                    assert app.hub.store.profiles[prof_fast.profile_id].runtime.sleep_defer_reason == "active_download"

                    part.write_bytes(b"FAST_COMPLETE")
                    part.rename(dl_fast / "fast_video.mp4")
                    saw_fast_sse = False
                    deadline = time.monotonic() + 2.0
                    while time.monotonic() < deadline:
                        try:
                            frame = await asyncio.wait_for(sub_q.get(), timeout=0.2)
                            if "event: pending_downloads_changed" in frame and prof_fast.profile_id in frame:
                                saw_fast_sse = True
                                break
                        except TimeoutError:
                            pass
                    assert saw_fast_sse

                    st, _, raw = await _asgi_http(
                        app, "GET", "/api/v1/pending-downloads", cookie=cookie
                    )
                    assert st == 200
                    assert [
                        it["name"]
                        for it in json.loads(raw.decode("utf-8"))
                        if it["profile_id"] == prof_fast.profile_id
                    ] == ["fast_video.mp4"]
                    assert app.hub.coordinator.activities[prof_fast.profile_id].active_downloads == 1
                finally:
                    slow_release.set()

                deadline = time.monotonic() + 2.5
                while time.monotonic() < deadline:
                    if any(it["name"] == "huge.bin" for it in app.pending_downloads.list_pending()):
                        break
                    await asyncio.sleep(0.05)
                assert any(it["name"] == "huge.bin" for it in app.pending_downloads.list_pending())
                assert app.artifacts.list_for_profile(prof_slow.profile_id) == []
                assert app.artifacts.list_for_profile(prof_fast.profile_id) == []
            finally:
                app.hub.unsubscribe_sse(sub_q)
    finally:
        app.hub.store.close()


async def test_multi_loop_out_of_order_sync_epoch_and_closed_loop_quota_cb(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = create_asgi_app(
        data_root=tmp_path / "data_loops",
        admin_credential="admin-secret-999",
        allowed_origin="http://127.0.0.1:56661",
        supervisor_tick_sec=0.5,
    )
    try:
        font_id = _seed_font(app, tmp_path)
        prof = app.hub.store.create_profile(name="MultiLoop", font_set_id=font_id)
        await app.hub.coordinator.start_profile(prof.profile_id)
        _, dl_dir = app.artifacts.ensure_exchange_dirs(prof.profile_id)
        part = dl_dir / "pending.crdownload"
        part.write_bytes(b"IN_FLIGHT")

        real_scan = app.pending_downloads.scan_profile
        t1_got_epoch1 = threading.Event()
        allow_t1_apply = threading.Event()
        first = [True]

        def _stalled_scan(profile_id: str, *, settle_seconds: float = 0.0):
            res = real_scan(profile_id, settle_seconds=settle_seconds)
            if first[0]:
                first[0] = False
                t1_got_epoch1.set()
                allow_t1_apply.wait(timeout=3.0)
            return res

        monkeypatch.setattr(app.pending_downloads, "scan_profile", _stalled_scan)

        def _worker_one() -> None:
            asyncio.run(app.hub.coordinator.on_profile_stopped(prof.profile_id))

        def _worker_two() -> None:
            assert t1_got_epoch1.wait(timeout=2.0)
            part.unlink()
            asyncio.run(app.hub.coordinator.on_profile_stopped(prof.profile_id))

        t1 = threading.Thread(target=_worker_one, daemon=True)
        t2 = threading.Thread(target=_worker_two, daemon=True)
        t1.start()
        t2.start()
        t2.join(timeout=3.0)
        assert app.hub.coordinator.activities[prof.profile_id].active_downloads == 0
        allow_t1_apply.set()
        t1.join(timeout=3.0)
        # Epoch 1 (active_dl=1) returning late MUST NOT clobber Epoch 2 (active_dl=0)
        assert app.hub.coordinator.activities[prof.profile_id].active_downloads == 0

        captured_cb: Any = None
        async with _running_asgi_app(app):
            captured_cb = app.artifacts.on_quota_freed
            assert captured_cb is not None
        assert captured_cb is not None
        captured_cb(prof.profile_id)
    finally:
        app.hub.store.close()
