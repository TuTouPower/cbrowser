"""Unified CLI entrypoint for cbrowser next_core control hub & token administration."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import logging
import os
import signal
import subprocess
from pathlib import Path

from ..network_config import DEFAULT_HTTPS_PORT
from . import desktop_runtime
from .asgi_app import create_asgi_app
from .cdp_automation import DEFAULT_IMPORT_PORT

logger = logging.getLogger("cbrowser.next_core.cli")


def _read_admin_secret(path: Path) -> str:
    try:
        value = path.read_text(encoding="utf-8").strip()
    except OSError:
        raise SystemExit(f"cannot read administrator password file: {path}") from None
    if not value:
        raise SystemExit("administrator password file is empty")
    return value


def ensure_loopback_tls_cert(tls_dir: Path) -> tuple[Path, Path]:
    """Generate a self-signed loopback TLS certificate + key if not already present."""
    tls_dir.mkdir(parents=True, exist_ok=True)
    cert_path = tls_dir / "loopback.crt"
    key_path = tls_dir / "loopback.key"
    if cert_path.is_file() and key_path.is_file():
        return cert_path, key_path
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-sha256",
            "-days",
            "825",
            "-nodes",
            "-keyout",
            str(key_path),
            "-out",
            str(cert_path),
            "-subj",
            "/CN=127.0.0.1",
            "-addext",
            "subjectAltName=IP:127.0.0.1,IP:::1,DNS:localhost",
        ],
        check=True,
        capture_output=True,
    )
    os.chmod(key_path, 0o600)
    return cert_path, key_path


def ensure_desktop_engine_cache(cache_dir: Path) -> bool:
    """Make the pinned macOS engine available before serving the desktop app.

    A fresh install has an empty engine cache.  The desktop shell blocks until
    the backend prints its ready port, so downloading here gives the user one
    predictable first-run wait instead of a Start action that fails with
    ``missing_engine_binary``.  A failed download never blocks the control
    plane; the profile start path still reports the concrete engine error.
    """
    from ..engine_artifacts import ensure_verified_engine_cache

    try:
        result = ensure_verified_engine_cache(cache_dir)
    except Exception as exc:  # noqa: BLE001 - startup must survive offline/failed fetch
        reason = getattr(exc, "code", None) or getattr(exc, "reason", None) or type(exc).__name__
        logger.error("desktop engine cache unavailable (%s): %s", reason, exc)
        return False
    logger.info(
        "desktop engine ready: build=%s chromium=%s binary=%s",
        result.engine_build,
        result.chromium_version,
        result.binary_path,
    )
    return True


def _build_serve_backend(args: argparse.Namespace) -> tuple[object, bool]:
    use_docker = bool(args.docker_backend or os.environ.get("CBROWSER_DOCKER_BACKEND") == "1")
    use_macos = bool(args.macos_backend or os.environ.get("CBROWSER_MACOS_BACKEND") == "1")
    if use_docker and use_macos:
        raise SystemExit("cannot combine --docker-backend and --macos-backend")
    if use_docker:
        from .docker_backend import DockerSandboxBackend

        if not args.zygote_image:
            raise SystemExit("--zygote-image or CBROWSER_ZYGOTE_IMAGE is required with --docker-backend")
        return (
            DockerSandboxBackend(
                zygote_image=args.zygote_image,
                runtime_sock_root=args.runtime_sock_root,
                storage_volume=args.storage_volume,
                vault_volume=args.vault_volume,
                runtime_volume=args.runtime_volume,
                artifacts_volume=args.artifacts_volume,
                artifacts_root=args.data_root / "artifacts",
                engine_cache_volume=args.engine_cache_volume,
                compose_project=args.compose_project,
            ),
            False,
        )
    if use_macos:
        from .host_macos_backend import HostMacosSandboxBackend

        env_cache_dir = os.environ.get("CBROWSER_ENGINE_CACHE_DIR")
        cache_dir = (
            args.engine_cache_dir
            or (Path(env_cache_dir) if env_cache_dir else (args.data_root / "engine-cache"))
        )
        return (
            HostMacosSandboxBackend(
                engine_cache_dir=cache_dir,
                artifacts_root=args.data_root / "artifacts",
            ),
            True,
        )
    return None, False


def _resolve_container_mode(backend: object, *, use_macos: bool) -> bool | None:
    if use_macos:
        return False
    if (
        backend is not None
        or os.environ.get("CBROWSER_CONTAINER_MODE", "").strip().lower() in {"1", "true", "yes"}
        or Path("/.dockerenv").exists()
    ):
        return True
    return None


def _import_listener_app(app: object) -> object:
    """Wrap the ASGI app so the second listener never re-runs lifespan startup."""

    async def wrapped(scope: dict, receive, send) -> None:
        if scope["type"] == "lifespan":
            while True:
                message = await receive()
                if message["type"] == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                elif message["type"] == "lifespan.shutdown":
                    await send({"type": "lifespan.shutdown.complete"})
                    return
        else:
            await app(scope, receive, send)  # type: ignore[operator]

    return wrapped


async def _run_listener(server, label: str) -> bool:
    """Run one uvicorn server, reporting whether it exited cleanly.

    uvicorn turns a bind failure into ``sys.exit(1)``; catching ``BaseException``
    here keeps the sibling listener alive long enough for an orderly stop and
    lets the process report a non-zero exit instead of silently exiting 0
    (f0024).
    """
    try:
        await server.serve()
    except (KeyboardInterrupt, GeneratorExit):
        raise
    except BaseException as exc:  # noqa: BLE001 - uvicorn exits via SystemExit
        logger.error("%s listener failed: %s", label, exc)
        return False
    return True


async def _serve_dual(main_server, import_server) -> int:
    """Run the main and dedicated import listeners on one loop with shared shutdown."""
    loop = asyncio.get_running_loop()
    for server in (main_server, import_server):
        # uvicorn's signal capture is process-global; own it once for both servers.
        server.capture_signals = contextlib.nullcontext

    def _request_stop() -> None:
        main_server.should_exit = True
        import_server.should_exit = True

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _request_stop)
        except (NotImplementedError, RuntimeError):
            pass

    tasks = [
        asyncio.create_task(_run_listener(main_server, "main")),
        asyncio.create_task(_run_listener(import_server, "import")),
    ]
    done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    failed = False
    for task in done:
        try:
            if not task.result():
                failed = True
        except BaseException:  # noqa: BLE001 - treat any listener crash as failure
            failed = True
    main_server.should_exit = True
    import_server.should_exit = True
    await asyncio.gather(*pending, return_exceptions=True)
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(prog="python3 -m cbrowser.next_core.cli")
    sub = parser.add_subparsers(dest="command", required=True)

    p_serve = sub.add_parser("serve", help="Run the unified single-core ASGI server")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=DEFAULT_HTTPS_PORT)
    p_serve.add_argument("--import-port", type=int, default=None)
    p_serve.add_argument("--data-root", type=Path, default=None)
    p_serve.add_argument("--admin-password-file", type=Path, default=None)
    p_serve.add_argument(
        "--desktop",
        action="store_true",
        help="Run as the macOS desktop bundle: user data root, bootstrap credential, loopback dynamic port",
    )
    p_serve.add_argument("--allowed-origin", default=None)
    p_serve.add_argument("--session-ttl-seconds", default=None)
    p_serve.add_argument("--geoip-db", type=Path, default=None)
    p_serve.add_argument("--static-dir", type=Path, default=None)
    p_serve.add_argument("--tls-dir", type=Path, default=None)
    p_serve.add_argument("--insecure-http", action="store_true")
    p_serve.add_argument("--docker-backend", action="store_true")
    p_serve.add_argument("--macos-backend", action="store_true")
    p_serve.add_argument("--zygote-image", default=os.environ.get("CBROWSER_ZYGOTE_IMAGE"))
    p_serve.add_argument("--storage-volume", default=os.environ.get("CBROWSER_STORAGE_VOLUME"))
    p_serve.add_argument("--vault-volume", default=os.environ.get("CBROWSER_VAULT_VOLUME"))
    p_serve.add_argument("--runtime-volume", default=os.environ.get("CBROWSER_RUNTIME_VOLUME"))
    p_serve.add_argument("--artifacts-volume", default=os.environ.get("CBROWSER_ARTIFACTS_VOLUME"))
    p_serve.add_argument("--engine-cache-volume", default=os.environ.get("CBROWSER_ENGINE_CACHE_VOLUME"))
    p_serve.add_argument("--compose-project", default=os.environ.get("CBROWSER_COMPOSE_PROJECT") or "cbrowser")
    p_serve.add_argument("--engine-cache-dir", type=Path, default=None)
    p_serve.add_argument("--runtime-sock-root", type=Path, default=Path(os.environ.get("CBROWSER_RUNTIME_SOCK_ROOT", "/run/cbrowser")))

    p_tok = sub.add_parser("issue-automation-token", help="Mint and persist a cbat_... automation bearer token")
    p_tok.add_argument("--data-root", type=Path, required=True)
    p_tok.add_argument("--admin-password-file", type=Path, required=True)
    p_tok.add_argument("--name", default="cli")

    args = parser.parse_args(argv)

    if args.command == "issue-automation-token":
        if args.admin_password_file is None:
            raise SystemExit("--admin-password-file is required")
        secret = _read_admin_secret(args.admin_password_file)
        app = create_asgi_app(data_root=args.data_root, admin_credential=secret)
        try:
            plaintext, record = app.automation.issue_token(name=args.name)
            app.hub.store.write_checkpoint()
            logger.info(
                json.dumps(
                    {
                        "token_id": record.token_id,
                        "name": record.name,
                        "bearer_token": plaintext,
                        "created_at": record.created_at,
                    },
                    ensure_ascii=False,
                )
            )
            return 0
        finally:
            app.hub.store.close()

    if args.command == "serve":
        import uvicorn

        if args.desktop:
            if args.docker_backend:
                raise SystemExit("desktop mode does not support --docker-backend")
            with contextlib.suppress(Exception):
                # Repair logs must reach the persistent desktop log; configure
                # the file handler before bootstrap runs migrated-profile repair.
                desktop_runtime.configure_desktop_logging(
                    args.data_root or desktop_runtime.desktop_data_root()
                )
            try:
                bootstrap = desktop_runtime.bootstrap_desktop(
                    args.data_root,
                    preferred_port=args.port,
                    preferred_import_port=args.import_port or desktop_runtime.DEFAULT_IMPORT_PORT,
                    password_file=args.admin_password_file,
                )
            except (RuntimeError, ValueError) as exc:
                raise SystemExit(str(exc)) from None
            args.host = desktop_runtime.resolve_desktop_host(
                args.host, allow_lan_access=bootstrap.allow_lan_access
            )
            args.data_root = bootstrap.root
            args.port = bootstrap.ports.port
            args.import_port = bootstrap.ports.import_port
            args.macos_backend = True
            env_cache = (os.environ.get("CBROWSER_ENGINE_CACHE_DIR") or "").strip()
            engine_cache_dir = args.engine_cache_dir or (
                Path(env_cache) if env_cache else args.data_root / "engine-cache"
            )
            args.engine_cache_dir = engine_cache_dir
            ensure_desktop_engine_cache(engine_cache_dir)
            secret = bootstrap.credential.secret
            if args.allowed_origin is None:
                args.allowed_origin = bootstrap.allowed_origins
            desktop_runtime.write_runtime_descriptor(
                bootstrap.root,
                app_version=os.environ.get("CBROWSER_APP_VERSION", "dev"),
                port=bootstrap.ports.port,
                import_port=bootstrap.ports.import_port,
                allowed_origins=args.allowed_origin,
                host=args.host,
            )
            logger.info(
                "desktop runtime: data=%s port=%d import_port=%d credential=%s",
                bootstrap.root,
                bootstrap.ports.port,
                bootstrap.ports.import_port,
                bootstrap.credential.source,
            )
        else:
            if args.data_root is None:
                raise SystemExit("--data-root is required")
            if args.admin_password_file is None:
                raise SystemExit("--admin-password-file is required")
            secret = _read_admin_secret(args.admin_password_file)

        backend, use_macos = _build_serve_backend(args)
        use_tls = bool(args.tls_dir) and not getattr(args, "insecure_http", False)
        origin = args.allowed_origin
        if origin is None:
            scheme = "https" if use_tls else "http"
            default_origins = f"{scheme}://127.0.0.1:{args.port},{scheme}://localhost:{args.port}"
            origin = os.environ.get("CBROWSER_ALLOWED_ORIGIN", default_origins)
        import_port = args.import_port
        if import_port is None:
            try:
                import_port = int(os.environ.get("CBROWSER_IMPORT_PORT") or DEFAULT_IMPORT_PORT)
            except ValueError:
                import_port = DEFAULT_IMPORT_PORT

        app = create_asgi_app(
            data_root=args.data_root,
            admin_credential=secret,
            allowed_origin=origin,
            geoip_db_path=args.geoip_db,
            static_dir=args.static_dir,
            sandbox_backend=backend,  # type: ignore[arg-type]
            session_ttl_seconds=args.session_ttl_seconds,
            desktop_mode=(True if use_macos else None),
            container_mode=_resolve_container_mode(backend, use_macos=use_macos),
            import_port=import_port,
        )
        tls_kwargs: dict[str, object] = {}
        if use_tls and args.tls_dir is not None:
            cert_path, key_path = ensure_loopback_tls_cert(args.tls_dir)
            tls_kwargs["ssl_certfile"] = str(cert_path)
            tls_kwargs["ssl_keyfile"] = str(key_path)
        if args.desktop:
            # The native window shell blocks on this line to learn the port.
            print(desktop_runtime.DESKTOP_READY_PREFIX + str(args.port), flush=True)
        if import_port and import_port != args.port:
            main_server = uvicorn.Server(
                uvicorn.Config(app, host=args.host, port=args.port, **tls_kwargs)
            )
            import_server = uvicorn.Server(
                uvicorn.Config(
                    _import_listener_app(app),
                    host=args.host,
                    port=import_port,
                    **tls_kwargs,
                )
            )
            return asyncio.run(_serve_dual(main_server, import_server))
        else:
            uvicorn.run(app, host=args.host, port=args.port, **tls_kwargs)  # type: ignore[arg-type]
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
