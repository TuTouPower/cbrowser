"""t0376 regression tests: standalone desktop retirement & legacy allow_lan_access tolerance."""

from __future__ import annotations

import asyncio
import importlib
import json
import zlib
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest

from cbrowser.next_core import (
    AuthoritativeStateStore,
    CowSnapshotStore,
    SealedAssetVault,
    SingleCoreControlHub,
    ZygoteSandboxCoordinator,
    cli,
    create_asgi_app,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_hub(root: Path) -> tuple[SingleCoreControlHub, str, str, str]:
    store = AuthoritativeStateStore(root / "state")
    snaps = CowSnapshotStore(root / "storage")
    vault = SealedAssetVault(root / "vault")
    fdir_win = root / "fonts_win"
    fdir_win.mkdir()
    (fdir_win / "arial.ttf").write_bytes(b"WIN" * 16)
    fdir_mac = root / "fonts_mac"
    fdir_mac.mkdir()
    (fdir_mac / "sf.ttf").write_bytes(b"MAC" * 16)
    vault.import_and_seal_directory(asset_kind="font_set", source_dir=fdir_win, platform="windows")
    vault.import_and_seal_directory(asset_kind="font_set", source_dir=fdir_mac, platform="macos")
    coordinator = ZygoteSandboxCoordinator(store, snaps, vault, container_mode=True)
    secret = "t0376-admin-secret"
    hub = SingleCoreControlHub(
        store=store,
        snapshots=snaps,
        vault=vault,
        coordinator=coordinator,
        admin_password=secret,
    )
    _, login = hub.login(secret)
    return hub, login["session_token"], login["csrf_token"], "http://127.0.0.1:56661"


def test_retired_desktop_assets_and_modules_are_absent() -> None:
    retired_paths = [
        REPO_ROOT / "src" / "desktop",
        REPO_ROOT / "scripts" / "build_desktop_app.py",
        REPO_ROOT / "scripts" / "desktop_app.py",
        REPO_ROOT / "scripts" / "migrate_docker_to_desktop.py",
        REPO_ROOT / "src" / "backend" / "cbrowser" / "next_core" / "host_macos_backend.py",
        REPO_ROOT / "src" / "backend" / "cbrowser" / "next_core" / "desktop_runtime.py",
        REPO_ROOT / "src" / "backend" / "cbrowser" / "next_core" / "local_proxy_bridge.py",
        REPO_ROOT / "src" / "backend" / "cbrowser" / "next_core" / "docker_desktop_migration.py",
        REPO_ROOT / "src" / "backend" / "cbrowser" / "next_core" / "docker_desktop_source.py",
        REPO_ROOT / "src" / "backend" / "cbrowser" / "next_core" / "docker_desktop_staging.py",
        REPO_ROOT / "src" / "backend" / "cbrowser" / "next_core" / "migrated_profile_repair.py",
        REPO_ROOT / "src" / "frontend" / "src" / "features" / "desktop",
        REPO_ROOT / "src" / "frontend" / "src" / "features" / "settings" / "LanAccessSettingsSection.tsx",
        REPO_ROOT / "docs" / "guides" / "desktop_app.md",
    ]
    for path in retired_paths:
        assert not path.exists(), f"retired desktop path still exists: {path}"
    next_core = importlib.import_module("cbrowser.next_core")
    assert not hasattr(next_core, "UnsupportedPlatformError")


@pytest.mark.parametrize("flag", ["--desktop", "--macos-backend"])
def test_cli_rejects_retired_desktop_flags(
    flag: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pw = tmp_path / "pw"
    pw.write_text("admin-pass-1234", encoding="utf-8")

    def _forbid_network(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("retired flag was accepted instead of rejected at CLI parse")

    monkeypatch.setattr("cbrowser.engine_artifacts.ensure_verified_engine_cache", _forbid_network)
    monkeypatch.setattr(cli, "create_asgi_app", _forbid_network)
    with pytest.raises(SystemExit) as exc_info:
        cli.main(["serve", flag, "--data-root", str(tmp_path), "--admin-password-file", str(pw)])
    assert exc_info.value.code != 0


def test_state_store_ignores_and_strips_legacy_allow_lan_access_in_checkpoint_and_wal(
    tmp_path: Path,
) -> None:
    state_dir = tmp_path / "state"
    store1 = AuthoritativeStateStore(state_dir)
    try:
        grp = store1.create_group(name="Legacy Group", color="blue")
        prx = store1.upsert_proxy(
            name="Legacy Proxy",
            scheme="http",
            host="127.0.0.1",
            port=8088,
            username=None,
            password=None,
        )
        prof_win = store1.create_profile(
            name="Win Profile",
            group_id=grp.group_id,
            proxy_id=prx.proxy_id,
            fingerprint_platform="windows",
        )
        store1.update_settings(theme="light", locale="en", idle_sleep_enabled=False, idle_sleep_minutes=30)
        store1.write_checkpoint()
    finally:
        store1.close()

    ckpt_path = state_dir / "state_checkpoint.json"
    ckpt = json.loads(ckpt_path.read_text(encoding="utf-8"))
    ckpt["settings"]["allow_lan_access"] = False
    ckpt_path.write_text(json.dumps(ckpt, ensure_ascii=False, indent=2), encoding="utf-8")

    # Append a legacy WAL frame containing allow_lan_access alongside an updated locale.
    wal_path = state_dir / "state_wal.jsonl"
    legacy_frame = {
        "seq": ckpt["seq"] + 1,
        "op": "update_settings",
        "payload": {
            "theme": "light",
            "locale": "zh",
            "idle_sleep_enabled": False,
            "idle_sleep_minutes": 45,
            "allow_lan_access": False,
            "revision": ckpt["settings"]["revision"] + 1,
        },
    }
    body = json.dumps(legacy_frame, ensure_ascii=False, sort_keys=True).encode("utf-8")
    envelope = json.dumps(
        {"crc32": zlib.crc32(body) & 0xFFFFFFFF, "frame": legacy_frame},
        ensure_ascii=False,
        sort_keys=True,
    )
    wal_path.write_text(envelope + "\n", encoding="utf-8")

    store2 = AuthoritativeStateStore(state_dir)
    try:
        assert not hasattr(store2.settings, "allow_lan_access")
        assert "allow_lan_access" not in asdict(store2.settings)
        assert store2.settings.theme == "light"
        assert store2.settings.locale == "zh"
        assert store2.settings.idle_sleep_enabled is False
        assert store2.settings.idle_sleep_minutes == 45
        assert grp.group_id in store2.groups
        assert prx.proxy_id in store2.proxies
        assert prof_win.profile_id in store2.profiles

        store2.write_checkpoint()
        reloaded = json.loads(ckpt_path.read_text(encoding="utf-8"))
        assert "allow_lan_access" not in reloaded["settings"]
        exported = json.loads(store2.export_checkpoint_bytes().decode("utf-8"))
        assert "allow_lan_access" not in exported["settings"]
    finally:
        store2.close()


def test_hub_drops_desktop_endpoints_and_profile_unrunnable_fields(tmp_path: Path) -> None:
    async def _run() -> None:
        hub, sess, csrf, origin = _make_hub(tmp_path)
        try:
            code_win, win = await hub.handle_request(
                "POST",
                "/api/v1/profiles",
                session_token=sess,
                csrf_token=csrf,
                origin=origin,
                body={"name": "Win", "fingerprint_platform": "windows"},
            )
            code_mac, mac = await hub.handle_request(
                "POST",
                "/api/v1/profiles",
                session_token=sess,
                csrf_token=csrf,
                origin=origin,
                body={"name": "Mac", "fingerprint_platform": "macos"},
            )
            assert code_win == 201 and code_mac == 201
            for payload in (win, mac):
                assert "unrunnable_on_host" not in payload
                assert "unrunnable_reason" not in payload

            c_list, listed = await hub.handle_request("GET", "/api/v1/profiles", session_token=sess)
            assert c_list == 200
            for item in listed:
                assert "unrunnable_on_host" not in item
                assert "unrunnable_reason" not in item

            c_col, col = await hub.handle_request("GET", "/api/v1/profiles/collection", session_token=sess)
            assert c_col == 200
            for item in col["items"]:
                assert "unrunnable_on_host" not in item
                assert "unrunnable_reason" not in item

            c_caps, err_caps = await hub.handle_request(
                "GET", "/api/v1/system/capabilities", session_token=sess
            )
            assert c_caps == 404
            assert err_caps["error"] == "not_found"

            c_act, err_act = await hub.handle_request(
                "POST",
                f"/api/v1/profiles/{mac['id']}/activate",
                session_token=sess,
                csrf_token=csrf,
                origin=origin,
            )
            assert c_act == 404
            assert err_act["error"] == "not_found"

            c_set, set_payload = await hub.handle_request(
                "PATCH",
                "/api/v1/settings",
                session_token=sess,
                csrf_token=csrf,
                origin=origin,
                body={"theme": "dark", "allow_lan_access": False},
            )
            assert c_set == 200
            assert "allow_lan_access" not in set_payload

            # Both platforms start cleanly without UnsupportedPlatformError.
            await hub.coordinator.start_profile(win["id"])
            await hub.coordinator.start_profile(mac["id"])
            assert hub.store.profiles[win["id"]].runtime.observed_state == "running"
            assert hub.store.profiles[mac["id"]].runtime.observed_state == "running"
        finally:
            hub.store.close()

    asyncio.run(_run())


def test_asgi_app_does_not_expose_desktop_mode_and_allows_surface_stream(tmp_path: Path) -> None:
    secret_file = tmp_path / "admin_password"
    secret_file.write_text("t0376-asgi-secret\n", encoding="utf-8")
    origin = "http://127.0.0.1:56661"
    app = create_asgi_app(
        data_root=tmp_path / "data",
        admin_credential=secret_file.read_text(encoding="utf-8").strip(),
        allowed_origin=origin,
    )
    try:
        assert not hasattr(app.hub.coordinator, "desktop_mode")
        assert not hasattr(app.hub.coordinator, "remote_display_supported")
        assert not hasattr(app.hub, "runtime_capabilities")
        assert not hasattr(app.hub.coordinator, "activate_profile_window")

        for plat, fname in (("windows", "arial.ttf"), ("macos", "sf.ttf")):
            fdir = tmp_path / f"fonts_{plat}"
            fdir.mkdir()
            (fdir / fname).write_bytes(b"TTF" * 16)
            app.hub.vault.import_and_seal_directory(asset_kind="font_set", source_dir=fdir, platform=plat)

        async def _verify_asgi_http_and_ws() -> None:
            # 1. Observable HTTP /api/v1/health response
            http_msgs: list[dict] = []

            async def _recv_empty() -> dict:
                return {"type": "http.request", "body": b"", "more_body": False}

            async def _send_http(msg: dict) -> None:
                http_msgs.append(msg)

            await app(
                {
                    "type": "http",
                    "method": "GET",
                    "path": "/api/v1/health",
                    "raw_path": b"/api/v1/health",
                    "query_string": b"",
                    "headers": [(b"host", b"127.0.0.1:56661")],
                },
                _recv_empty,
                _send_http,
            )
            start = next(m for m in http_msgs if m["type"] == "http.response.start")
            assert start["status"] == 200
            body = json.loads(b"".join(m.get("body", b"") for m in http_msgs if m["type"] == "http.response.body"))
            assert body["status"] == "ok"

            # 2. Authenticate and verify both windows & macos support WebSocket /stream/{id}/surface
            code, auth = await app.hub.handle_request("POST", "/api/v1/auth/login", body={"password": "t0376-asgi-secret"})
            assert code == 200
            sess = auth["session_token"]
            csrf = auth["csrf_token"]

            for plat in ("windows", "macos"):
                c_p, prof = await app.hub.handle_request(
                    "POST",
                    "/api/v1/profiles",
                    session_token=sess,
                    csrf_token=csrf,
                    origin=origin,
                    body={"name": f"Stream-{plat}", "fingerprint_platform": plat},
                )
                assert c_p == 201
                pid = prof["id"]
                in_q: asyncio.Queue[dict] = asyncio.Queue()
                out_msgs: list[dict] = []
                ready = asyncio.Event()

                async def _send_ws(msg: dict) -> None:
                    out_msgs.append(msg)
                    if msg.get("type") == "websocket.send" and msg.get("text"):
                        ready.set()

                ws_task = asyncio.create_task(
                    app(
                        {
                            "type": "websocket",
                            "path": f"/stream/{pid}/surface",
                            "headers": [
                                (b"cookie", f"cbrowser_session={sess}".encode("latin1")),
                                (b"origin", origin.encode("latin1")),
                            ],
                        },
                        in_q.get,
                        _send_ws,
                    )
                )
                await asyncio.wait_for(ready.wait(), timeout=2.0)
                await in_q.put({"type": "websocket.disconnect", "code": 1000})
                await ws_task

                assert any(m["type"] == "websocket.accept" for m in out_msgs)
                info = next(
                    json.loads(m["text"])
                    for m in out_msgs
                    if m["type"] == "websocket.send" and m.get("text")
                )
                assert info["type"] == "surface_info"
                assert info["width"] == prof["screen_width"]
                assert info["height"] == prof["screen_height"]

        asyncio.run(_verify_asgi_http_and_ws())
    finally:
        app.hub.store.close()
