"""Integration tests for Runtime Coordinator (AC-009) and SSE (AC-006)
using real uvicorn, real SQLite, and real aiohttp Supervisor mock.
"""

from __future__ import annotations

import asyncio
import secrets
import socket
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn
from aiohttp import web
from cbrowser.api.app import create_app

from api_auth import create_auth_context
from wait import poll_until


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class MockSupervisorServer:
    """Real HTTP aiohttp server implementing the Supervisor protocol."""

    def __init__(self, token: str, api_url_getter: Any):
        self.token = token
        self.api_url_getter = api_url_getter
        self.app = web.Application()
        self.app.router.add_get("/supervisor/v1/health", self.handle_health)
        self.app.router.add_post("/supervisor/v1/profiles/start", self.handle_start)
        self.app.router.add_post("/supervisor/v1/profiles/stop", self.handle_stop)
        self.app.router.add_get(
            "/supervisor/v1/profiles/{profile_id}/status", self.handle_status
        )

        self.start_calls: list[dict[str, Any]] = []
        self.stop_calls: list[dict[str, Any]] = []
        self.should_fail: bool = False
        self.fail_status: int = 503
        self.runner: web.AppRunner | None = None
        self.site: web.TCPSite | None = None
        self.port: int = 0

    def _check_auth(self, request: web.Request) -> None:
        auth = request.headers.get("Authorization", "")
        if auth != f"Bearer {self.token}":
            raise web.HTTPUnauthorized()

    async def handle_health(self, request: web.Request) -> web.Response:
        self._check_auth(request)
        if self.should_fail:
            raise web.HTTPServiceUnavailable(text="Mock supervisor failure")
        return web.json_response({"status": "ok", "role": "supervisor"})

    async def handle_start(self, request: web.Request) -> web.Response:
        self._check_auth(request)
        if self.should_fail:
            raise web.HTTPServiceUnavailable(text="Mock supervisor failure")
        data = await request.json()
        self.start_calls.append(data)

        profile_id = data["profile_id"]
        config_version = data.get("config_version", 1)
        instance_id = f"inst_mock_{secrets.token_hex(4)}"

        # Simulate Supervisor workflow: bind runtime in API
        api_url = self.api_url_getter()
        auth_headers = {"Authorization": f"Bearer {self.token}"}
        async with httpx.AsyncClient(
            base_url=api_url, timeout=5.0, trust_env=False
        ) as client:
            bind_resp = await client.post(
                f"/api/v1/internal/supervisor/runtimes/bind?profile_id={profile_id}",
                json={
                    "runtime_instance_id": instance_id,
                    "config_version": config_version,
                },
                headers=auth_headers,
            )
            bind_resp.raise_for_status()

            obs_resp = await client.post(
                f"/api/v1/internal/supervisor/runtimes/observed?profile_id={profile_id}",
                json={
                    "runtime_instance_id": instance_id,
                    "observed_state": "running",
                    "config_version": config_version,
                },
                headers=auth_headers,
            )
            obs_resp.raise_for_status()

        return web.json_response(
            {
                "profile_id": profile_id,
                "status": "running",
                "runtime_instance_id": instance_id,
                "udp_mux_port": 30005,
                "browser_container": "browser_c",
                "stream_container": "stream_c",
            }
        )

    async def handle_stop(self, request: web.Request) -> web.Response:
        self._check_auth(request)
        if self.should_fail:
            raise web.HTTPServiceUnavailable(text="Mock supervisor failure")
        data = await request.json()
        self.stop_calls.append(data)

        profile_id = data["profile_id"]
        instance_id = data["runtime_instance_id"]

        api_url = self.api_url_getter()
        auth_headers = {"Authorization": f"Bearer {self.token}"}
        async with httpx.AsyncClient(
            base_url=api_url, timeout=5.0, trust_env=False
        ) as client:
            obs_resp = await client.post(
                f"/api/v1/internal/supervisor/runtimes/observed?profile_id={profile_id}",
                json={
                    "runtime_instance_id": instance_id,
                    "observed_state": "stopped",
                },
                headers=auth_headers,
            )
            obs_resp.raise_for_status()

        return web.json_response(
            {
                "profile_id": profile_id,
                "runtime_instance_id": instance_id,
                "status": "stopped",
            }
        )

    async def handle_status(self, request: web.Request) -> web.Response:
        self._check_auth(request)
        profile_id = request.match_info["profile_id"]
        return web.json_response(
            {
                "profile_id": profile_id,
                "runtime_instance_id": None,
                "observed_state": "stopped",
                "desired_state": "stopped",
                "udp_mux_port": None,
                "browser_container_id": None,
                "stream_container_id": None,
                "restart_blocked": False,
                "failure_count": 0,
            }
        )

    async def start(self) -> str:
        self.port = find_free_port()
        self.runner = web.AppRunner(self.app)
        await self.runner.setup()
        self.site = web.TCPSite(self.runner, "127.0.0.1", self.port)
        await self.site.start()
        return f"http://127.0.0.1:{self.port}"

    async def stop(self) -> None:
        if self.runner:
            await self.runner.cleanup()
            self.runner = None


async def start_api_server(
    *,
    db_path: Path,
    sup_token_file: Path,
    auth_dir: Path,
    sup_url: str,
    attempts: int = 5,
) -> dict[str, Any]:
    """Start a real uvicorn process on a free port, retrying transient bind races."""
    last_error: str = "unknown"
    for attempt in range(attempts):
        port = find_free_port()
        api_url = f"http://127.0.0.1:{port}"
        auth_ctx = create_auth_context(auth_dir / f"auth{attempt}")
        app = create_app(
            db_path=db_path,
            supervisor_token_file=sup_token_file,
            admin_password_file=auth_ctx.admin_password_file,
                        supervisor_url=sup_url,
        )
        server = uvicorn.Server(
            uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
        )
        task = asyncio.create_task(server.serve())
        for _ in range(100):
            if server.started:
                return {
                    "api_url": api_url,
                    "auth_ctx": auth_ctx,
                    "app": app,
                    "server": server,
                    "task": task,
                }
            if task.done():
                last_error = repr(task.exception())
                break
            await asyncio.sleep(0.05)
        server.should_exit = True
        await task
    raise RuntimeError(f"uvicorn failed to start on a free port: {last_error}")


async def stop_api_server(env: dict[str, Any]) -> None:
    env["server"].should_exit = True
    await env["task"]


@pytest.fixture
async def coord_test_env(tmp_path: Path):
    sup_token = secrets.token_urlsafe(32)
    sup_token_file = tmp_path / "supervisor_token.txt"
    sup_token_file.write_text(sup_token, encoding="utf-8")
    sup_token_file.chmod(0o600)
    sup_token_file.chmod(0o600)

    api_url_holder: dict[str, str] = {"url": ""}
    sup_mock = MockSupervisorServer(
        sup_token, api_url_getter=lambda: api_url_holder["url"]
    )
    sup_url = await sup_mock.start()

    db_path = tmp_path / "test_api_coord.db"
    env = await start_api_server(
        db_path=db_path,
        sup_token_file=sup_token_file,
        auth_dir=tmp_path / "auth",
        sup_url=sup_url,
    )
    api_url_holder["url"] = env["api_url"]

    try:
        yield {
            "api_url": env["api_url"],
            "sup_mock": sup_mock,
            "auth_ctx": env["auth_ctx"],
            "app": env["app"],
            "db_path": db_path,
            "sup_token_file": sup_token_file,
        }
    finally:
        await stop_api_server(env)
        await sup_mock.stop()
@pytest.mark.asyncio
async def test_api_startup_fails_when_supervisor_required_but_unconfigured(tmp_path):
    """Explicit 'require supervisor' mode refuses to start without credentials."""
    admin_pwd_file = tmp_path / "admin_pwd_req.txt"
    admin_pwd_file.write_text(secrets.token_urlsafe(32), encoding="utf-8")

    app = create_app(
        db_path=tmp_path / "require_sup.db",
        admin_password_file=admin_pwd_file,
                require_supervisor=True,
    )
    with pytest.raises(
        RuntimeError, match="Supervisor URL and token must be configured"
    ):
        async with app.router.lifespan_context(app):
            pass
