"""t0410 cross-profile artifact query, batch operations, ZIP archive, and idempotency tests."""

from __future__ import annotations

import asyncio
import io
import json
import os
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import pytest

import cbrowser.next_core.artifact_transfer as artifact_transfer_module
from cbrowser.next_core import create_asgi_app

ORIGIN = "http://127.0.0.1:56661"
PASSWORD = "admin-secret-t0410"


async def _asgi_http(
    app: Any,
    method: str,
    path: str,
    *,
    query_string: bytes = b"",
    headers: list[tuple[bytes, bytes]] | None = None,
    body: bytes = b"",
) -> tuple[int, list[tuple[bytes, bytes]], bytes]:
    sent: list[dict[str, Any]] = []
    delivered = False

    async def receive() -> dict[str, Any]:
        nonlocal delivered
        if not delivered:
            delivered = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(msg: dict[str, Any]) -> None:
        sent.append(msg)

    await app(
        {
            "type": "http",
            "method": method,
            "path": path,
            "query_string": query_string,
            "headers": headers or [],
        },
        receive,
        send,
    )
    start = next(msg for msg in sent if msg["type"] == "http.response.start")
    raw = b"".join(msg.get("body", b"") for msg in sent if msg["type"] == "http.response.body")
    return int(start["status"]), list(start["headers"]), raw


async def _asgi_http_disconnect_on_body(
    app: Any,
    method: str,
    path: str,
    *,
    headers: list[tuple[bytes, bytes]],
    body: bytes,
) -> bool:
    delivered = False
    started = False

    async def receive() -> dict[str, Any]:
        nonlocal delivered
        if not delivered:
            delivered = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(msg: dict[str, Any]) -> None:
        nonlocal started
        if msg["type"] == "http.response.start":
            started = True
            return
        if msg["type"] == "http.response.body" and msg.get("body"):
            raise ConnectionError("client disconnected")

    await app(
        {
            "type": "http",
            "method": method,
            "path": path,
            "query_string": b"",
            "headers": headers,
        },
        receive,
        send,
    )
    return started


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


async def _login(
    app: Any,
) -> tuple[str, str, list[tuple[bytes, bytes]], str]:
    st, hdrs, raw = await _asgi_http(
        app,
        "POST",
        "/api/v1/auth/login",
        body=json.dumps({"password": PASSWORD}).encode("utf-8"),
    )
    assert st == 200
    csrf = json.loads(raw.decode("utf-8"))["csrf_token"]
    cookie = "; ".join(v.decode("latin1").split(";", 1)[0] for k, v in hdrs if k == b"set-cookie")
    token = cookie.split("cbrowser_session=", 1)[1].split(";", 1)[0]
    mut_headers = [
        (b"cookie", cookie.encode("latin1")),
        (b"x-csrf-token", csrf.encode("latin1")),
        (b"origin", ORIGIN.encode("latin1")),
        (b"content-type", b"application/json"),
    ]
    return cookie, csrf, mut_headers, token


def _json_post(headers: list[tuple[bytes, bytes]], payload: Any, *, idem: str | None = None) -> list[tuple[bytes, bytes]]:
    result = list(headers)
    if idem is not None:
        result.append((b"idempotency-key", idem.encode("latin1")))
    return result


async def _post_json(
    app: Any,
    path: str,
    headers: list[tuple[bytes, bytes]],
    payload: Any,
    *,
    idem: str | None = None,
) -> tuple[int, list[tuple[bytes, bytes]], bytes]:
    return await _asgi_http(
        app,
        "POST",
        path,
        headers=_json_post(headers, payload, idem=idem),
        body=json.dumps(payload).encode("utf-8"),
    )


async def _get_json(
    app: Any,
    path: str,
    cookie: str,
    *,
    query: str = "",
) -> tuple[int, Any]:
    st, _hdrs, raw = await _asgi_http(
        app,
        "GET",
        path,
        query_string=query.encode("utf-8"),
        headers=[(b"cookie", cookie.encode("latin1"))],
    )
    payload = json.loads(raw.decode("utf-8")) if raw else None
    return st, payload


def _new_app(tmp_path: Path) -> Any:
    return create_asgi_app(
        data_root=tmp_path / "data",
        admin_credential=PASSWORD,
        allowed_origin=ORIGIN,
    )


def _profile(app: Any, name: str) -> str:
    return app.hub.store.create_profile(name=name).profile_id


def _artifact(app: Any, profile_id: str, name: str, content: bytes, direction: str = "upload") -> Any:
    return app.artifacts.store_artifact(
        profile_id=profile_id,
        direction=direction,
        filename=name,
        content=content,
    )


def _download_exchange_file(app: Any, profile_id: str, name: str, content: bytes) -> None:
    _, downloads = app.artifacts.ensure_exchange_dirs(profile_id)
    (downloads / name).write_bytes(content)


def _content_disposition_value(headers: list[tuple[bytes, bytes]]) -> str:
    return next(v for k, v in headers if k == b"content-disposition").decode("ascii")


def _parse_filename_star(value: str) -> str:
    marker = "filename*=UTF-8''"
    start = value.index(marker) + len(marker)
    encoded = value[start:].split(";", 1)[0]
    return unquote(encoded, encoding="utf-8", errors="strict")


def _assert_no_stage_files(app: Any) -> None:
    for path in app.artifacts.artifacts_root.rglob("*"):
        assert not path.name.startswith(".stage_"), path
        assert not path.name.startswith(".batch_zip_"), path


def _sse_events(frames: list[str], event_name: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for frame in frames:
        lines = frame.strip().splitlines()
        if f"event: {event_name}" not in lines:
            continue
        data_line = next(line for line in lines if line.startswith("data: "))
        events.append(json.loads(data_line[len("data: ") :]))
    return events


async def test_global_collection_filters_paginates_and_reads_index_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = _new_app(tmp_path)
    try:
        p1 = _profile(app, "Alpha Env")
        p2 = _profile(app, "Beta Env")
        a1 = _artifact(app, p1, "Alpha Report.md", b"one")
        a2 = _artifact(app, p1, "beta.PDF", b"two", direction="download")
        a3 = _artifact(app, p2, "中文 文档.md", b"three")
        _download_exchange_file(app, p1, "untracked.txt", b"not-indexed")

        st, _hdrs, raw = await _asgi_http(app, "GET", "/api/v1/artifacts/collection")
        assert st == 401
        assert json.loads(raw)["error"] == "unauthorized"

        cookie, _csrf, _mut, _token = await _login(app)
        original_scandir = os.scandir

        def _no_artifact_scan(path: Any = ".") -> Any:
            if "exchange" in os.fspath(path):
                raise AssertionError(f"collection query scanned exchange dir: {path}")
            return original_scandir(path)

        monkeypatch.setattr(os, "scandir", _no_artifact_scan)
        st, page = await _get_json(app, "/api/v1/artifacts/collection", cookie)
        assert st == 200
        assert page["total"] == 3
        assert {item["id"] for item in page["items"]} == {a1.artifact_id, a2.artifact_id, a3.artifact_id}
        by_id = {item["id"]: item for item in page["items"]}
        assert by_id[a1.artifact_id]["profile_name"] == "Alpha Env"
        assert by_id[a1.artifact_id]["profile_display_number"] >= 1
        assert by_id[a1.artifact_id]["name"] == "Alpha Report.md"
        assert by_id[a1.artifact_id]["kind"] == "upload"
        assert by_id[a1.artifact_id]["size"] == len(b"one")
        assert isinstance(by_id[a1.artifact_id]["created_at"], str)
        assert by_id[a1.artifact_id]["created_at"]

        st, filtered = await _get_json(app, "/api/v1/artifacts/collection", cookie, query="profile_id=" + p1)
        assert st == 200 and {i["id"] for i in filtered["items"]} == {a1.artifact_id, a2.artifact_id}

        st, uploads = await _get_json(app, "/api/v1/artifacts/collection", cookie, query="kind=upload")
        assert st == 200 and {i["id"] for i in uploads["items"]} == {a1.artifact_id, a3.artifact_id}

        st, searched = await _get_json(app, "/api/v1/artifacts/collection", cookie, query="search=REPORT")
        assert st == 200 and [i["id"] for i in searched["items"]] == [a1.artifact_id]

        st, searched_cn = await _get_json(app, "/api/v1/artifacts/collection", cookie, query="search=" + "中文")
        assert st == 200 and [i["id"] for i in searched_cn["items"]] == [a3.artifact_id]

        st, first = await _get_json(app, "/api/v1/artifacts/collection", cookie, query="page=1&page_size=1")
        st2, second = await _get_json(app, "/api/v1/artifacts/collection", cookie, query="page=2&page_size=1")
        st3, tail = await _get_json(app, "/api/v1/artifacts/collection", cookie, query="page=9&page_size=1")
        assert (st, st2, st3) == (200, 200, 200)
        assert first["total"] == second["total"] == tail["total"] == 3
        combined = [first["items"][0]["id"], second["items"][0]["id"]]
        assert len(set(combined)) == 2
        assert combined == [item["id"] for item in page["items"][:2]]
        assert tail["items"] == []

        for bad_query in ("page=abc", "kind=other"):
            st, err = await _get_json(app, "/api/v1/artifacts/collection", cookie, query=bad_query)
            assert st == 422
            assert set(err) >= {"error", "message", "retryable"}
    finally:
        app.hub.store.close()


async def test_batch_delete_partial_errors_removes_files_emits_sse_and_blocks_resurrection(
    tmp_path: Path,
) -> None:
    app = _new_app(tmp_path)
    try:
        p1 = _profile(app, "Delete One")
        p2 = _profile(app, "Delete Two")
        up = _artifact(app, p1, "upload.txt", b"upload-data")
        _download_exchange_file(app, p1, "download.txt", b"download-data")
        app.artifacts.reconcile_profile_downloads(p1, settle_seconds=0.0)
        downloads = app.artifacts.list_for_profile(p1)
        dl = next(a for a in downloads if a.direction == "download")
        p2_up = _artifact(app, p2, "p2.txt", b"p2-data")
        cookie, _csrf, mut, _token = await _login(app)
        _replay, queue = app.hub.subscribe_sse()
        try:
            st, _hdrs, raw = await _post_json(
                app,
                "/api/v1/artifacts/batch-delete",
                mut,
                {"artifact_ids": [up.artifact_id, "art_missing", dl.artifact_id, p2_up.artifact_id]},
            )
        finally:
            app.hub.unsubscribe_sse(queue)
        assert st == 200
        result = json.loads(raw)
        assert result["succeeded"] == 3
        assert result["failed"] == 1
        assert result["skipped"] == 0
        statuses = {item["artifact_id"]: item for item in result["items"]}
        missing = statuses["art_missing"]
        assert missing["status"] == "failed"
        assert missing["error"]["error"] == "artifact_not_found"
        assert missing["error"]["retryable"] is False
        assert statuses[up.artifact_id]["source_profile_id"] == p1
        assert statuses[p2_up.artifact_id]["source_profile_id"] == p2

        assert app.artifacts.list_for_profile(p1) == []
        assert app.artifacts.list_for_profile(p2) == []
        assert not app.artifacts.exchange_uploads_dir(p1).joinpath("upload.txt").exists()
        assert not app.artifacts.exchange_downloads_dir(p1).joinpath("download.txt").exists()
        for aid in (up.artifact_id, p2_up.artifact_id):
            with pytest.raises(KeyError):
                app.artifacts.read_artifact_bytes(p1 if aid == up.artifact_id else p2, aid)

        app.artifacts.reconcile_profile_downloads(p1, settle_seconds=0.0)
        assert app.artifacts.list_for_profile(p1) == []

        frames: list[str] = []
        while not queue.empty():
            frames.append(queue.get_nowait())
        events = _sse_events(frames, "artifacts_changed")
        assert len(events) == 2
        assert {event["profile_id"]: event["count"] for event in events} == {p1: 2, p2: 1}

        missing_result = await _post_json(
            app,
            "/api/v1/artifacts/batch-delete",
            mut,
            {"artifact_ids": ["art_missing_1", "art_missing_2"]},
        )
        assert missing_result[0] == 200
        missing_body = json.loads(missing_result[2])
        assert missing_body["succeeded"] == 0 and missing_body["failed"] == 2
        assert app.artifacts.list_for_profile(p1) == []
        assert app.artifacts.list_for_profile(p2) == []
        assert queue.empty()
    finally:
        app.hub.store.close()


async def test_batch_delete_releases_quota_and_reconciles_deferred_download(tmp_path: Path) -> None:
    app = create_asgi_app(
        data_root=tmp_path / "data",
        admin_credential=PASSWORD,
        allowed_origin=ORIGIN,
        supervisor_tick_sec=0.05,
    )
    try:
        pid = _profile(app, "Quota Delete")
        app.artifacts.per_profile_quota_bytes = 10
        upload = _artifact(app, pid, "fill.txt", b"123456")
        _download_exchange_file(app, pid, "extra.bin", b"12345678")
        _download_exchange_file(app, pid, "probe.bin", b"x")
        async with _running_asgi_app(app):
            cookie, _csrf, mut, _token = await _login(app)
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                if any(it["name"] == "probe.bin" for it in app.pending_downloads.list_pending()):
                    break
                await asyncio.sleep(0.05)
            assert any(it["name"] == "probe.bin" for it in app.pending_downloads.list_pending())
            assert all(it["name"] != "extra.bin" for it in app.pending_downloads.list_pending())
            assert [a.filename for a in app.artifacts.list_for_profile(pid)] == ["fill.txt"]
            st, _hdrs, raw = await _post_json(
                app,
                "/api/v1/artifacts/batch-delete",
                mut,
                {"artifact_ids": [upload.artifact_id]},
            )
            assert st == 200 and json.loads(raw)["succeeded"] == 1
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                if any(it["name"] == "extra.bin" for it in app.pending_downloads.list_pending()):
                    break
                await asyncio.sleep(0.05)
            pending_names = {it["name"] for it in app.pending_downloads.list_pending()}
            assert "extra.bin" in pending_names
            assert app.artifacts.list_for_profile(pid) == []
    finally:
        app.hub.store.close()


async def test_batch_copy_preserves_metadata_renames_skips_same_profile_and_enforces_quota(
    tmp_path: Path,
) -> None:
    app = _new_app(tmp_path)
    try:
        p1 = _profile(app, "Source One")
        p2 = _profile(app, "Source Two")
        target = _profile(app, "Target Env")
        up1 = _artifact(app, p1, "报告.md", b"alpha")
        up2 = _artifact(app, p2, "报告.md", b"beta")
        down = _artifact(app, p1, "archive.bin", b"download-data", direction="download")
        existing = _artifact(app, target, "报告.md", b"existing")
        cookie, _csrf, mut, _token = await _login(app)

        st, _hdrs, raw = await _post_json(
            app,
            "/api/v1/artifacts/batch-copy",
            mut,
            {
                "artifact_ids": [up1.artifact_id, up2.artifact_id, down.artifact_id],
                "target_profile_id": target,
            },
            idem="copy-key-1",
        )
        assert st == 200
        result = json.loads(raw)
        assert result["succeeded"] == 3 and result["failed"] == 0 and result["skipped"] == 0
        by_source = {item["artifact_id"]: item for item in result["items"]}
        names = {by_source[a.artifact_id]["target_name"] for a in (up1, up2)}
        assert names == {"报告_1.md", "报告_2.md"}
        assert by_source[down.artifact_id]["target_name"] == "archive.bin"

        assert len(app.artifacts.list_for_profile(p1)) == 2
        assert len(app.artifacts.list_for_profile(p2)) == 1
        target_metas = app.artifacts.list_for_profile(target)
        assert len(target_metas) == 4
        assert existing.filename in {m.filename for m in target_metas}
        assert {m.filename for m in target_metas} == {"报告.md", "报告_1.md", "报告_2.md", "archive.bin"}
        target_by_name = {m.filename: m for m in target_metas}
        assert app.artifacts.read_artifact_bytes(target, target_by_name["报告.md"].artifact_id)[1] == b"existing"
        copy_contents = {
            app.artifacts.read_artifact_bytes(target, target_by_name["报告_1.md"].artifact_id)[1],
            app.artifacts.read_artifact_bytes(target, target_by_name["报告_2.md"].artifact_id)[1],
        }
        assert copy_contents == {b"alpha", b"beta"}
        for name in ("报告_1.md", "报告_2.md"):
            meta = target_by_name[name]
            assert meta.direction == "upload" and meta.size_bytes in {4, 5}
            assert app.artifacts.exchange_uploads_dir(target).joinpath(name).is_file()
        down_copy = target_by_name["archive.bin"]
        assert down_copy.direction == "download" and down_copy.sha256 == down.sha256
        assert app.artifacts.read_artifact_bytes(target, down_copy.artifact_id)[1] == b"download-data"
        assert app.artifacts.exchange_downloads_dir(target).joinpath("archive.bin").read_bytes() == b"download-data"

        app.artifacts.reconcile_profile_downloads(target, settle_seconds=0.0)
        assert len(app.artifacts.list_for_profile(target)) == 4

        st, _hdrs, raw = await _post_json(
            app,
            "/api/v1/artifacts/batch-copy",
            mut,
            {"artifact_ids": [up1.artifact_id], "target_profile_id": p1},
        )
        same = json.loads(raw)
        assert st == 200 and same["skipped"] == 1 and same["items"][0]["reason"] == "same_profile"
        assert len(app.artifacts.list_for_profile(p1)) == 2

        st, _hdrs, raw = await _post_json(
            app,
            "/api/v1/artifacts/batch-copy",
            mut,
            {"artifact_ids": [up1.artifact_id, up2.artifact_id, down.artifact_id], "target_profile_id": target},
            idem="copy-key-1",
        )
        assert st == 200 and json.loads(raw) == result
        assert len(app.artifacts.list_for_profile(target)) == 4

        st, _hdrs, raw = await _post_json(
            app,
            "/api/v1/artifacts/batch-copy",
            mut,
            {"artifact_ids": [up1.artifact_id], "target_profile_id": target},
            idem="copy-key-1",
        )
        assert st == 409 and json.loads(raw)["error"] == "idempotency_key_conflict"

        used = app.artifacts.profile_used_bytes(target)
        small = _artifact(app, p2, "small.txt", b"abc")
        big = _artifact(app, p2, "big.txt", b"abcdef")
        app.artifacts.per_profile_quota_bytes = used + 3
        st, _hdrs, raw = await _post_json(
            app,
            "/api/v1/artifacts/batch-copy",
            mut,
            {"artifact_ids": [small.artifact_id, big.artifact_id], "target_profile_id": target},
        )
        quota = json.loads(raw)
        assert st == 200
        quota_by_source = {item["artifact_id"]: item for item in quota["items"]}
        assert quota_by_source[small.artifact_id]["status"] == "succeeded"
        assert quota_by_source[big.artifact_id]["status"] == "failed"
        assert quota_by_source[big.artifact_id]["error"]["error"] == "artifact_quota_exceeded"
        assert len(app.artifacts.list_for_profile(target)) == 5
        assert all(not p.name.startswith(".stage_") for p in app.artifacts.artifacts_root.rglob("*"))

        broken = _profile(app, "Broken Copy Target")
        broken_root = app.artifacts.artifacts_root / broken
        broken_root.mkdir()
        (broken_root / "exchange").write_text("not-a-directory", encoding="utf-8")
        app.artifacts.per_profile_quota_bytes = 10 * 1024 * 1024
        st, _hdrs, raw = await _post_json(
            app,
            "/api/v1/artifacts/batch-copy",
            mut,
            {"artifact_ids": [small.artifact_id], "target_profile_id": broken},
        )
        broken_result = json.loads(raw)
        assert st == 200 and broken_result["failed"] == 1
        assert broken_result["items"][0]["error"]["error"] == "target_unavailable"
        assert len(app.artifacts.list_for_profile(p2)) == 3
        assert app.artifacts.read_artifact_bytes(p2, small.artifact_id)[1] == b"abc"
        _assert_no_stage_files(app)
    finally:
        app.hub.store.close()


async def test_batch_copy_idempotency_survives_restart(tmp_path: Path) -> None:
    app = _new_app(tmp_path)
    try:
        p1 = _profile(app, "Idem Source")
        target = _profile(app, "Idem Target")
        art = _artifact(app, p1, "idem.txt", b"idem-data")
        cookie, _csrf, mut, _token = await _login(app)
        payload = {"artifact_ids": [art.artifact_id], "target_profile_id": target}
        st, _hdrs, raw = await _post_json(
            app, "/api/v1/artifacts/batch-copy", mut, payload, idem="persist-key"
        )
        assert st == 200
        first = json.loads(raw)
        assert first["succeeded"] == 1
        app.hub.store.write_checkpoint()
    finally:
        app.hub.store.close()

    app2 = _new_app(tmp_path)
    try:
        cookie2, _csrf2, mut2, _token2 = await _login(app2)
        st, _hdrs, raw = await _post_json(
            app2, "/api/v1/artifacts/batch-copy", mut2, payload, idem="persist-key"
        )
        assert st == 200
        assert json.loads(raw) == first
        assert len(app2.artifacts.list_for_profile(payload["target_profile_id"])) == 1
    finally:
        app2.hub.store.close()


async def test_batch_move_removes_source_only_after_commit_and_keeps_source_on_failure(
    tmp_path: Path,
) -> None:
    app = _new_app(tmp_path)
    try:
        source = _profile(app, "Move Source")
        target = _profile(app, "Move Target")
        other = _profile(app, "Move Other")
        existing_doc = _artifact(app, target, "doc.txt", b"target-existing")
        up = _artifact(app, source, "doc.txt", b"doc-bytes")
        _download_exchange_file(app, source, "dl.bin", b"dl-bytes")
        app.artifacts.reconcile_profile_downloads(source, settle_seconds=0.0)
        dl = next(a for a in app.artifacts.list_for_profile(source) if a.direction == "download")
        cookie, _csrf, mut, _token = await _login(app)

        st, _hdrs, raw = await _post_json(
            app,
            "/api/v1/artifacts/batch-move",
            mut,
            {"artifact_ids": [up.artifact_id, dl.artifact_id], "target_profile_id": target},
        )
        assert st == 200
        result = json.loads(raw)
        assert result["succeeded"] == 2
        by_source = {item["artifact_id"]: item for item in result["items"]}
        assert by_source[up.artifact_id]["target_name"] == "doc_1.txt"
        assert app.artifacts.list_for_profile(source) == []
        assert not app.artifacts.exchange_uploads_dir(source).joinpath("doc.txt").exists()
        assert not app.artifacts.exchange_downloads_dir(source).joinpath("dl.bin").exists()
        app.artifacts.reconcile_profile_downloads(source, settle_seconds=0.0)
        assert app.artifacts.list_for_profile(source) == []
        target_names = {m.filename: m for m in app.artifacts.list_for_profile(target)}
        assert set(target_names) == {"doc.txt", "doc_1.txt", "dl.bin"}
        assert app.artifacts.read_artifact_bytes(target, target_names["doc.txt"].artifact_id)[1] == b"target-existing"
        assert app.artifacts.read_artifact_bytes(target, target_names["doc_1.txt"].artifact_id)[1] == b"doc-bytes"
        assert app.artifacts.read_artifact_bytes(target, target_names["dl.bin"].artifact_id)[1] == b"dl-bytes"
        assert app.artifacts.exchange_uploads_dir(target).joinpath("doc_1.txt").is_file()
        assert app.artifacts.exchange_downloads_dir(target).joinpath("dl.bin").is_file()
        app.artifacts.reconcile_profile_downloads(target, settle_seconds=0.0)
        assert len(app.artifacts.list_for_profile(target)) == 3

        blocked = _artifact(app, other, "blocked.txt", b"too-large-for-target")
        app.artifacts.per_profile_quota_bytes = app.artifacts.profile_used_bytes(target) + 2
        st, _hdrs, raw = await _post_json(
            app,
            "/api/v1/artifacts/batch-move",
            mut,
            {"artifact_ids": [blocked.artifact_id], "target_profile_id": target},
        )
        failed = json.loads(raw)
        assert st == 200 and failed["failed"] == 1
        assert failed["items"][0]["error"]["error"] == "artifact_quota_exceeded"
        assert [m.artifact_id for m in app.artifacts.list_for_profile(other)] == [blocked.artifact_id]
        assert app.artifacts.read_artifact_bytes(other, blocked.artifact_id)[1] == b"too-large-for-target"
        assert app.artifacts.exchange_uploads_dir(other).joinpath("blocked.txt").is_file()

        broken = _profile(app, "Broken Move Target")
        broken_root = app.artifacts.artifacts_root / broken
        broken_root.mkdir()
        (broken_root / "exchange").write_text("not-a-directory", encoding="utf-8")
        st, _hdrs, raw = await _post_json(
            app,
            "/api/v1/artifacts/batch-move",
            mut,
            {"artifact_ids": [blocked.artifact_id], "target_profile_id": broken},
        )
        broken_result = json.loads(raw)
        assert st == 200 and broken_result["failed"] == 1
        assert broken_result["items"][0]["error"]["error"] == "target_unavailable"
        assert app.artifacts.read_artifact_bytes(other, blocked.artifact_id)[1] == b"too-large-for-target"
        assert app.artifacts.exchange_uploads_dir(other).joinpath("blocked.txt").is_file()
    finally:
        app.hub.store.close()


async def test_batch_move_source_cleanup_failure_never_loses_both_copies(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = _new_app(tmp_path)
    try:
        source = _profile(app, "Cleanup Source")
        target = _profile(app, "Cleanup Target")
        art = _artifact(app, source, "persist.txt", b"persist-data")
        original_save = app.artifacts._save
        fail_once = {"armed": True}

        def _fail_after_source_removed() -> None:
            if fail_once["armed"] and art.artifact_id not in app.artifacts._items:
                fail_once["armed"] = False
                raise OSError("simulated persistence failure")
            original_save()

        monkeypatch.setattr(app.artifacts, "_save", _fail_after_source_removed)
        cookie, _csrf, mut, _token = await _login(app)
        st, _hdrs, raw = await _post_json(
            app,
            "/api/v1/artifacts/batch-move",
            mut,
            {"artifact_ids": [art.artifact_id], "target_profile_id": target},
        )
        result = json.loads(raw)
        assert st == 200 and result["succeeded"] == 1
        assert app.artifacts.list_for_profile(source) == []
        target_meta = app.artifacts.list_for_profile(target)[0]
        assert app.artifacts.read_artifact_bytes(target, target_meta.artifact_id)[1] == b"persist-data"
        assert not app.artifacts.artifacts_root.joinpath(source, "uploads").joinpath(
            f"{art.artifact_id}_persist.txt"
        ).exists()
        persisted = json.loads(app.artifacts._index_path.read_text(encoding="utf-8"))
        persisted_ids = {item["artifact_id"] for item in persisted["items"]}
        assert art.artifact_id not in persisted_ids
        assert target_meta.artifact_id in persisted_ids

        source2 = _profile(app, "Rollback Source")
        target2 = _profile(app, "Rollback Target")
        art2 = _artifact(app, source2, "rollback.txt", b"rollback-data")
        original_delete = app.artifacts.delete_artifact

        def _fail_source_delete(profile_id: str, artifact_id: str) -> None:
            if profile_id == source2:
                raise OSError("source delete unavailable")
            original_delete(profile_id, artifact_id)

        monkeypatch.setattr(app.artifacts, "delete_artifact", _fail_source_delete)
        st, _hdrs, raw = await _post_json(
            app,
            "/api/v1/artifacts/batch-move",
            mut,
            {"artifact_ids": [art2.artifact_id], "target_profile_id": target2},
        )
        failed = json.loads(raw)
        assert st == 200 and failed["failed"] == 1
        assert failed["items"][0]["error"]["error"] == "source_remove_failed"
        assert [m.artifact_id for m in app.artifacts.list_for_profile(source2)] == [art2.artifact_id]
        assert app.artifacts.read_artifact_bytes(source2, art2.artifact_id)[1] == b"rollback-data"
        assert app.artifacts.list_for_profile(target2) == []

        source3 = _profile(app, "Rollback Fail Source")
        target3 = _profile(app, "Rollback Fail Target")
        art3 = _artifact(app, source3, "rollback-fail.txt", b"rollback-fail-data")

        def _fail_both_deletes(profile_id: str, artifact_id: str) -> None:
            if profile_id in {source3, target3}:
                raise OSError("delete unavailable")
            original_delete(profile_id, artifact_id)

        monkeypatch.setattr(app.artifacts, "delete_artifact", _fail_both_deletes)
        _replay, queue = app.hub.subscribe_sse()
        try:
            payload3 = {"artifact_ids": [art3.artifact_id], "target_profile_id": target3}
            st, _hdrs, raw = await _post_json(
                app,
                "/api/v1/artifacts/batch-move",
                mut,
                payload3,
                idem="rollback-fail-idem",
            )
            failed_both = json.loads(raw)
            assert st == 200 and failed_both["failed"] == 1
            assert "回滚失败" in failed_both["items"][0]["error"]["message"]
            retained = app.artifacts.list_for_profile(target3)
            assert len(retained) == 1
            assert failed_both["items"][0]["target_artifact_id"] == retained[0].artifact_id
            assert failed_both["items"][0]["target_name"] == "rollback-fail.txt"
            frames: list[str] = []
            while not queue.empty():
                frames.append(queue.get_nowait())
            events = _sse_events(frames, "artifacts_changed")
            assert {event["profile_id"]: event["count"] for event in events} == {target3: 1}
            st, _hdrs, raw = await _post_json(
                app,
                "/api/v1/artifacts/batch-move",
                mut,
                payload3,
                idem="rollback-fail-idem",
            )
            assert st == 200 and json.loads(raw) == failed_both
            assert queue.empty()
            assert app.artifacts.read_artifact_bytes(source3, art3.artifact_id)[1] == b"rollback-fail-data"
        finally:
            app.hub.unsubscribe_sse(queue)
    finally:
        app.hub.store.close()


async def test_batch_move_concurrent_requests_do_not_duplicate_or_lose_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = _new_app(tmp_path)
    try:
        source = _profile(app, "Race Source")
        target_a = _profile(app, "Race A")
        target_b = _profile(app, "Race B")
        art = _artifact(app, source, "race.txt", b"race-data")
        cookie, _csrf, mut, _token = await _login(app)
        original_verify = artifact_transfer_module.stream_verify_and_copy

        def _slow_verify(*args: Any, **kwargs: Any) -> Any:
            time.sleep(0.05)
            return original_verify(*args, **kwargs)

        monkeypatch.setattr(artifact_transfer_module, "stream_verify_and_copy", _slow_verify)
        barrier = threading.Barrier(2)

        def _send_move(target_profile_id: str, idem: str) -> tuple[int, list[tuple[bytes, bytes]], bytes]:
            barrier.wait(timeout=5)
            return asyncio.run(
                _post_json(
                    app,
                    "/api/v1/artifacts/batch-move",
                    mut,
                    {"artifact_ids": [art.artifact_id], "target_profile_id": target_profile_id},
                    idem=idem,
                )
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            future_a = pool.submit(_send_move, target_a, "race-a")
            future_b = pool.submit(_send_move, target_b, "race-b")
            (st_a, _, raw_a) = future_a.result(timeout=10)
            (st_b, _, raw_b) = future_b.result(timeout=10)
        assert (st_a, st_b) == (200, 200)
        results = [json.loads(raw_a), json.loads(raw_b)]
        assert sum(r["succeeded"] for r in results) == 1
        assert sum(r["failed"] for r in results) == 1
        locations = [
            m
            for pid in (source, target_a, target_b)
            for m in app.artifacts.list_for_profile(pid)
        ]
        assert len(locations) == 1
        assert locations[0].sha256 == art.sha256
        assert app.artifacts.list_for_profile(source) == []
    finally:
        app.hub.store.close()


async def test_batch_download_zip_single_multi_env_missing_and_cleanup(tmp_path: Path) -> None:
    app = _new_app(tmp_path)
    try:
        p1 = _profile(app, "Env One")
        p2 = _profile(app, "Env Two")
        up = _artifact(app, p1, "报告.md", b"report-up")
        down = _artifact(app, p1, "报告.md", b"report-down", direction="download")
        plain = _artifact(app, p1, "plain.txt", b"plain-data")
        other = _artifact(app, p2, "其他.txt", b"other-data")
        cookie, _csrf, mut, _token = await _login(app)

        st, hdrs, raw = await _post_json(
            app,
            "/api/v1/artifacts/batch-download",
            mut,
            {"artifact_ids": [up.artifact_id, down.artifact_id, plain.artifact_id]},
        )
        assert st == 200
        assert next(v for k, v in hdrs if k == b"content-type") == b"application/zip"
        disposition = _content_disposition_value(hdrs)
        assert "attachment;" in disposition
        assert _parse_filename_star(disposition).startswith("cbrowser-files-")
        assert _parse_filename_star(disposition).endswith(".zip")
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            names = archive.namelist()
            assert names == ["报告.md", "报告_1.md", "plain.txt"]
            assert sorted(archive.read(name) for name in names) == sorted(
                [b"report-up", b"report-down", b"plain-data"]
            )
        _assert_no_stage_files(app)
        assert app.artifacts.read_artifact_bytes(p1, up.artifact_id)[1] == b"report-up"
        assert app.artifacts.read_artifact_bytes(p1, down.artifact_id)[1] == b"report-down"

        st, hdrs, raw = await _post_json(
            app,
            "/api/v1/artifacts/batch-download",
            mut,
            {"artifact_ids": [up.artifact_id, other.artifact_id]},
        )
        assert st == 200
        assert next(v for k, v in hdrs if k == b"content-type") == b"application/zip"
        dir_one = f"{app.hub.store.profiles[p1].display_number:04d}_Env One"
        dir_two = f"{app.hub.store.profiles[p2].display_number:04d}_Env Two"
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            assert archive.namelist() == [f"{dir_one}/报告.md", f"{dir_two}/其他.txt"]
            assert archive.read(f"{dir_one}/报告.md") == b"report-up"
            assert archive.read(f"{dir_two}/其他.txt") == b"other-data"
        _assert_no_stage_files(app)
        assert len(app.artifacts.list_for_profile(p1)) == 3
        assert len(app.artifacts.list_for_profile(p2)) == 1

        p3 = _profile(app, "Env/Three")
        slash_art = _artifact(app, p3, "slash.txt", b"slash-data")
        st, _hdrs, raw = await _post_json(
            app,
            "/api/v1/artifacts/batch-download",
            mut,
            {"artifact_ids": [up.artifact_id, slash_art.artifact_id]},
        )
        assert st == 200
        dir_three = f"{app.hub.store.profiles[p3].display_number:04d}_Three"
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            assert archive.namelist() == [f"{dir_one}/报告.md", f"{dir_three}/slash.txt"]
            assert archive.read(f"{dir_three}/slash.txt") == b"slash-data"

        st, _hdrs, raw = await _post_json(
            app,
            "/api/v1/artifacts/batch-download",
            mut,
            {"artifact_ids": [plain.artifact_id, "art_missing"]},
        )
        assert st == 404
        missing = json.loads(raw)
        assert missing["error"] == "artifact_not_found"
        assert missing["details"]["artifact_id"] == "art_missing"
        _assert_no_stage_files(app)

        unreadable = _artifact(app, p1, "missing-file.txt", b"gone")
        unreadable_path = (
            app.artifacts.artifacts_root
            / p1
            / "uploads"
            / f"{unreadable.artifact_id}_missing-file.txt"
        )
        unreadable_path.unlink()
        st, _hdrs, raw = await _post_json(
            app,
            "/api/v1/artifacts/batch-download",
            mut,
            {"artifact_ids": [plain.artifact_id, unreadable.artifact_id]},
        )
        assert st == 409
        assert json.loads(raw)["error"] == "artifact_unavailable"
        _assert_no_stage_files(app)

        started = await _asgi_http_disconnect_on_body(
            app,
            "POST",
            "/api/v1/artifacts/batch-download",
            headers=_json_post(mut, {}),
            body=json.dumps({"artifact_ids": [plain.artifact_id]}).encode("utf-8"),
        )
        assert started is True
        _assert_no_stage_files(app)
    finally:
        app.hub.store.close()


async def test_batch_delete_concurrent_with_reconcile_does_not_resurrect_or_leave_residue(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = _new_app(tmp_path)
    try:
        pid = _profile(app, "Concurrent Delete")
        _download_exchange_file(app, pid, "concurrent.bin", b"concurrent-data")
        app.artifacts.reconcile_profile_downloads(pid, settle_seconds=0.0)
        artifact_meta = app.artifacts.list_for_profile(pid)[0]
        app.artifacts._sync_state.pop(pid, None)
        original_verify = app.artifacts._verify_or_stage_file

        def _slow_verify(*args: Any, **kwargs: Any) -> Any:
            time.sleep(0.08)
            return original_verify(*args, **kwargs)

        monkeypatch.setattr(app.artifacts, "_verify_or_stage_file", _slow_verify)
        cookie, _csrf, mut, _token = await _login(app)
        barrier = threading.Barrier(2)

        def _send_delete() -> tuple[int, list[tuple[bytes, bytes]], bytes]:
            barrier.wait(timeout=5)
            return asyncio.run(
                _post_json(
                    app,
                    "/api/v1/artifacts/batch-delete",
                    mut,
                    {"artifact_ids": [artifact_meta.artifact_id]},
                )
            )

        def _reconcile() -> Any:
            barrier.wait(timeout=5)
            return app.artifacts.reconcile_profile_downloads(pid, settle_seconds=0.0)

        with ThreadPoolExecutor(max_workers=2) as pool:
            delete_future = pool.submit(_send_delete)
            reconcile_future = pool.submit(_reconcile)
            st, _hdrs, raw = delete_future.result(timeout=10)
            reconcile_future.result(timeout=10)
        assert st == 200 and json.loads(raw)["succeeded"] == 1
        app.artifacts.reconcile_profile_downloads(pid, settle_seconds=0.0)
        assert app.artifacts.list_for_profile(pid) == []
        assert not app.artifacts.exchange_downloads_dir(pid).joinpath("concurrent.bin").exists()
        assert not app.artifacts.artifacts_root.joinpath(pid, "downloads").joinpath(
            f"{artifact_meta.artifact_id}_concurrent.bin"
        ).exists()
    finally:
        app.hub.store.close()


async def test_batch_delete_and_move_idempotency_replay_suppresses_duplicate_sse(
    tmp_path: Path,
) -> None:
    app = _new_app(tmp_path)
    try:
        source = _profile(app, "Idem Source")
        target = _profile(app, "Idem Target")
        delete_art = _artifact(app, source, "delete-me.txt", b"delete-data")
        move_art = _artifact(app, source, "move-me.txt", b"move-data")
        cookie, _csrf, mut, _token = await _login(app)
        _replay, queue = app.hub.subscribe_sse()
        try:
            delete_payload = {"artifact_ids": [delete_art.artifact_id]}
            st, _hdrs, raw = await _post_json(
                app,
                "/api/v1/artifacts/batch-delete",
                mut,
                delete_payload,
                idem="delete-idem",
            )
            assert st == 200
            deleted = json.loads(raw)
            delete_frames: list[str] = []
            while not queue.empty():
                delete_frames.append(queue.get_nowait())
            delete_events = _sse_events(delete_frames, "artifacts_changed")
            assert {event["profile_id"]: event["count"] for event in delete_events} == {source: 1}
            st, _hdrs, raw = await _post_json(
                app,
                "/api/v1/artifacts/batch-delete",
                mut,
                delete_payload,
                idem="delete-idem",
            )
            assert st == 200 and json.loads(raw) == deleted
            assert queue.empty()

            move_payload = {
                "artifact_ids": [move_art.artifact_id],
                "target_profile_id": target,
            }
            st, _hdrs, raw = await _post_json(
                app,
                "/api/v1/artifacts/batch-move",
                mut,
                move_payload,
                idem="move-idem",
            )
            assert st == 200
            moved = json.loads(raw)
            move_frames: list[str] = []
            while not queue.empty():
                move_frames.append(queue.get_nowait())
            move_events = _sse_events(move_frames, "artifacts_changed")
            assert {event["profile_id"]: event["count"] for event in move_events} == {
                source: 1,
                target: 1,
            }
            st, _hdrs, raw = await _post_json(
                app,
                "/api/v1/artifacts/batch-move",
                mut,
                move_payload,
                idem="move-idem",
            )
            assert st == 200 and json.loads(raw) == moved
            assert queue.empty()
        finally:
            app.hub.unsubscribe_sse(queue)
        assert app.artifacts.list_for_profile(source) == []
        assert len(app.artifacts.list_for_profile(target)) == 1
    finally:
        app.hub.store.close()


async def test_batch_security_validation_and_error_contract(tmp_path: Path) -> None:
    app = _new_app(tmp_path)
    try:
        source = _profile(app, "Guard Source")
        target = _profile(app, "Guard Target")
        art = _artifact(app, source, "guard.txt", b"guard")
        cookie, _csrf, mut, _token = await _login(app)

        st, _hdrs, raw = await _asgi_http(
            app,
            "POST",
            "/api/v1/artifacts/batch-delete",
            headers=[(b"content-type", b"application/json")],
            body=json.dumps({"artifact_ids": [art.artifact_id]}).encode(),
        )
        assert st == 401 and json.loads(raw)["error"] == "unauthorized"

        no_csrf = [
            (b"cookie", cookie.encode("latin1")),
            (b"origin", ORIGIN.encode("latin1")),
            (b"content-type", b"application/json"),
        ]
        st, _hdrs, raw = await _post_json(
            app,
            "/api/v1/artifacts/batch-delete",
            no_csrf,
            {"artifact_ids": [art.artifact_id]},
        )
        assert st == 403 and json.loads(raw)["error"] == "csrf_invalid"

        bad_origin = [
            (b"cookie", cookie.encode("latin1")),
            (b"x-csrf-token", _csrf.encode("latin1")),
            (b"origin", b"http://evil.example"),
            (b"content-type", b"application/json"),
        ]
        st, _hdrs, raw = await _post_json(
            app,
            "/api/v1/artifacts/batch-delete",
            bad_origin,
            {"artifact_ids": [art.artifact_id]},
        )
        assert st == 403 and json.loads(raw)["error"] == "origin_forbidden"

        for path in (
            "/api/v1/artifacts/batch-copy",
            "/api/v1/artifacts/batch-move",
            "/api/v1/artifacts/batch-download",
        ):
            payload = {"artifact_ids": [art.artifact_id]}
            if path != "/api/v1/artifacts/batch-download":
                payload["target_profile_id"] = target
            st, _hdrs, raw = await _post_json(app, path, no_csrf, payload)
            assert st == 403 and json.loads(raw)["error"] == "csrf_invalid"
            st, _hdrs, raw = await _post_json(app, path, bad_origin, payload)
            assert st == 403 and json.loads(raw)["error"] == "origin_forbidden"

        st, _hdrs, raw = await _asgi_http(
            app,
            "POST",
            "/api/v1/artifacts/batch-delete",
            headers=mut,
            body=b"{",
        )
        invalid_json = json.loads(raw)
        assert st == 400 and invalid_json["error"] == "invalid_json"
        assert set(invalid_json) >= {"error", "message", "retryable"}

        invalid_payloads = [
            ("/api/v1/artifacts/batch-delete", {}),
            ("/api/v1/artifacts/batch-delete", {"artifact_ids": []}),
            ("/api/v1/artifacts/batch-delete", {"artifact_ids": [1]}),
            ("/api/v1/artifacts/batch-delete", {"artifact_ids": ["a"], "extra": True}),
            ("/api/v1/artifacts/batch-copy", {"artifact_ids": [art.artifact_id], "target_profile_id": "missing"}),
            ("/api/v1/artifacts/batch-move", {"artifact_ids": [art.artifact_id]}),
            ("/api/v1/artifacts/batch-download", {"artifact_ids": []}),
        ]
        for path, payload in invalid_payloads:
            st, _hdrs, raw = await _post_json(app, path, mut, payload)
            assert st == 422, (path, payload, st, raw)
            body = json.loads(raw)
            assert set(body) >= {"error", "message", "retryable"}

        st, _hdrs, raw = await _post_json(
            app,
            "/api/v1/artifacts/batch-download",
            mut,
            {"artifact_ids": [art.artifact_id, "art_missing"]},
        )
        assert st == 404
        assert json.loads(raw)["error"] == "artifact_not_found"
        assert [m.artifact_id for m in app.artifacts.list_for_profile(source)] == [art.artifact_id]

        st, _hdrs, raw = await _post_json(
            app,
            "/api/v1/artifacts/batch-copy",
            mut,
            {"artifact_ids": [art.artifact_id], "target_profile_id": target},
        )
        assert st == 200 and json.loads(raw)["succeeded"] == 1
        target_meta = app.artifacts.list_for_profile(target)[0]
        st, hdrs, raw = await _asgi_http(
            app,
            "GET",
            f"/api/v1/profiles/{target}/artifacts/{target_meta.artifact_id}",
            headers=[(b"cookie", cookie.encode("latin1"))],
        )
        assert st == 200 and raw == b"guard"
        assert "guard.txt" in _parse_filename_star(_content_disposition_value(hdrs))

        symlink_target = _profile(app, "Symlink Target")
        outside = tmp_path / "outside"
        outside.mkdir()
        (app.artifacts.artifacts_root / symlink_target).symlink_to(outside)
        st, _hdrs, raw = await _post_json(
            app,
            "/api/v1/artifacts/batch-copy",
            mut,
            {"artifact_ids": [art.artifact_id], "target_profile_id": symlink_target},
        )
        assert st == 200
        symlink_result = json.loads(raw)
        assert symlink_result["failed"] == 1
        assert symlink_result["items"][0]["error"]["error"] == "target_unavailable"
        assert list(outside.iterdir()) == []
    finally:
        app.hub.store.close()
