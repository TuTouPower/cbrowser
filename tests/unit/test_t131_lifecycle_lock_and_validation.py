"""Unit tests for t131 lifecycle lock serialization and strict profile write-boundary validation.

Covers Round 1 review findings:
- t131_code_f001: ZygoteSandboxCoordinator serializes concurrent `start_profile`,
  `stop_profile`, and `apply_config_and_restart` calls per profile without leaking
  handles or clobbering the latest `bound_config_version` / `runtime_instance_id`.
- t131_code_f002: `POST /api/v1/profiles` and `PATCH /api/v1/profiles/{id}` reject
  retired (`geoip`, `include_cjk_fonts`) and unknown fields with `422 validation_error`
  instead of silently dropping them.
"""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from cbrowser.next_core import (
    AuthoritativeStateStore,
    CowSnapshotStore,
    ProfileRecord,
    SandboxRuntimeSpec,
    SealedAssetVault,
    ZygoteSandboxCoordinator,
    create_asgi_app,
)


class _ControlledAsyncBackend:
    def __init__(self) -> None:
        self.spawn_entered = asyncio.Event()
        self.release_first_spawn = asyncio.Event()
        self.stop_entered = asyncio.Event()
        self.release_stop = asyncio.Event()
        self.spawned_handles: list[str] = []
        self.stopped_handles: list[str] = []
        self._spawn_count = 0
        self.block_first_spawn = False
        self.block_stop = False

    async def spawn(
        self,
        prof: ProfileRecord,
        spec: SandboxRuntimeSpec,
        *,
        proxy_url: str | None = None,
    ) -> str:
        self._spawn_count += 1
        call_no = self._spawn_count
        handle = f"hdl_{call_no}_{spec.runtime_instance_id}_v{prof.current_config_version}"
        if call_no == 1 and self.block_first_spawn:
            self.spawn_entered.set()
            await self.release_first_spawn.wait()
        self.spawned_handles.append(handle)
        return handle

    async def stop(self, profile_id: str, handle: str, *, max_wait_sec: float = 15.0) -> None:
        if self.block_stop:
            self.stop_entered.set()
            await self.release_stop.wait()
        self.stopped_handles.append(handle)

    async def read_pending_write_bytes(self, profile_id: str, handle: str) -> int:
        return 0


class T131LifecycleLockAndWriteValidationTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _make_coordinator(
        self, backend: _ControlledAsyncBackend
    ) -> tuple[AuthoritativeStateStore, ZygoteSandboxCoordinator, str]:
        store = AuthoritativeStateStore(self.root / "state")
        snaps = CowSnapshotStore(self.root / "storage")
        vault = SealedAssetVault(self.root / "vault")
        fdir = self.root / "fonts"
        fdir.mkdir()
        (fdir / "Arial.ttf").write_bytes(b"TTF" * 32)
        f_rec = vault.import_and_seal_directory(
            asset_kind="font_set",
            source_dir=fdir,
            platform="windows",
        )
        coord = ZygoteSandboxCoordinator(store, snaps, vault, backend=backend)
        prof = store.create_profile(name="LockTarget", font_set_id=f_rec.asset_id)
        return store, coord, prof.profile_id

    def test_restart_serializes_behind_inflight_start_without_handle_leak(self) -> None:
        backend = _ControlledAsyncBackend()
        backend.block_first_spawn = True
        store, coord, pid = self._make_coordinator(backend)
        try:
            async def _scenario() -> None:
                t_start = asyncio.create_task(coord.start_profile(pid))
                await backend.spawn_entered.wait()

                # User patches config and clicks Save & Restart while first start is in-flight
                store.update_profile(pid, color_scheme="dark")
                t_restart = asyncio.create_task(coord.apply_config_and_restart(pid))
                await asyncio.sleep(0.02)
                # Restart must wait on _lifecycle_locks[pid], not double-spawn concurrently
                self.assertEqual(len(backend.spawned_handles), 0)

                backend.release_first_spawn.set()
                first_spec, restart_spec = await asyncio.gather(t_start, t_restart)
                self.assertNotEqual(first_spec.runtime_instance_id, restart_spec.runtime_instance_id)
                self.assertEqual(len(backend.spawned_handles), 2)
                self.assertEqual(backend.stopped_handles, [backend.spawned_handles[0]])
                self.assertEqual(coord.active_handles[pid], backend.spawned_handles[1])

                rt = store.profiles[pid].runtime
                self.assertEqual(rt.observed_state, "running")
                self.assertEqual(rt.runtime_instance_id, restart_spec.runtime_instance_id)
                self.assertEqual(rt.bound_config_version, store.profiles[pid].current_config_version)

            asyncio.run(_scenario())
        finally:
            store.close()

    def test_restart_serializes_behind_inflight_stop_without_clobbering_new_instance(self) -> None:
        backend = _ControlledAsyncBackend()
        store, coord, pid = self._make_coordinator(backend)
        try:
            async def _scenario() -> None:
                await coord.start_profile(pid)
                first_hdl = backend.spawned_handles[0]
                backend.block_stop = True

                t_stop = asyncio.create_task(coord.stop_profile(pid))
                await backend.stop_entered.wait()

                backend.block_stop = False
                t_restart = asyncio.create_task(coord.apply_config_and_restart(pid))
                await asyncio.sleep(0.02)
                self.assertEqual(len(backend.spawned_handles), 1)

                backend.release_stop.set()
                _, restart_spec = await asyncio.gather(t_stop, t_restart)
                self.assertEqual(backend.stopped_handles, [first_hdl])
                self.assertEqual(coord.active_handles[pid], backend.spawned_handles[1])
                rt = store.profiles[pid].runtime
                self.assertEqual(rt.observed_state, "running")
                self.assertEqual(rt.runtime_instance_id, restart_spec.runtime_instance_id)

            asyncio.run(_scenario())
        finally:
            store.close()

    def test_profile_create_and_patch_reject_retired_and_unknown_fields_with_422(self) -> None:
        origin = "http://127.0.0.1:56661"
        cred = "t131-strict-secret"
        app = create_asgi_app(
            data_root=self.root / "hub_data",
            admin_credential=cred,
            allowed_origin=origin,
        )
        try:
            async def _http(
                method: str,
                path: str,
                body: dict[str, Any],
                headers: list[tuple[bytes, bytes]],
            ) -> tuple[int, dict[str, Any], dict[str, str]]:
                raw = json.dumps(body).encode("utf-8")
                q = [{"type": "http.request", "body": raw, "more_body": False}]
                sent: list[dict[str, Any]] = []

                async def receive() -> dict[str, Any]:
                    return q.pop(0) if q else {"type": "http.disconnect"}

                async def send(msg: dict[str, Any]) -> None:
                    sent.append(msg)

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
                start = next(m for m in sent if m["type"] == "http.response.start")
                cookies = "; ".join(
                    v.decode("latin1").split(";", 1)[0]
                    for k, v in start.get("headers", [])
                    if k.lower() == b"set-cookie"
                )
                payload = json.loads(
                    b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body").decode("utf-8")
                )
                return int(start["status"]), payload, {"cookies": cookies}

            async def _scenario() -> None:
                st_login, login_body, meta = await _http(
                    "POST",
                    "/api/v1/auth/login",
                    {"password": cred},
                    [(b"origin", origin.encode("latin1"))],
                )
                self.assertEqual(st_login, 200)
                auth = [
                    (b"cookie", meta["cookies"].encode("latin1")),
                    (b"x-csrf-token", login_body["csrf_token"].encode("latin1")),
                    (b"origin", origin.encode("latin1")),
                ]

                for bad_key, bad_val in (
                    ("geoip", False),
                    ("include_cjk_fonts", True),
                    ("identity_guard", {}),
                    ("bogus_extra_field", 123),
                ):
                    st_c, err_c, _ = await _http(
                        "POST",
                        "/api/v1/profiles",
                        {"name": "RejectMe", bad_key: bad_val},
                        auth,
                    )
                    self.assertEqual(st_c, 422, bad_key)
                    self.assertEqual(err_c["error"], "validation_error")

                st_ok, ok_body, _ = await _http(
                    "POST",
                    "/api/v1/profiles",
                    {"name": "ValidProf"},
                    auth,
                )
                self.assertEqual(st_ok, 201)
                pid = ok_body["id"]

                for bad_key, bad_val in (
                    ("geoip", True),
                    ("include_cjk_fonts", False),
                    ("unknown_patch_key", "x"),
                ):
                    st_p, err_p, _ = await _http(
                        "PATCH",
                        f"/api/v1/profiles/{pid}",
                        {bad_key: bad_val},
                        auth,
                    )
                    self.assertEqual(st_p, 422, bad_key)
                    self.assertEqual(err_p["error"], "validation_error")

            asyncio.run(_scenario())
        finally:
            app.hub.store.close()


if __name__ == "__main__":
    unittest.main()
