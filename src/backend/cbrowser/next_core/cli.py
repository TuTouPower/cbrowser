"""Unified CLI entrypoint for cbrowser next_core control hub & token administration."""

from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
from pathlib import Path

from ..network_config import DEFAULT_HTTPS_PORT
from .asgi_app import create_asgi_app

logger = logging.getLogger("cbrowser.next_core.cli")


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


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(prog="python3 -m cbrowser.next_core.cli")
    sub = parser.add_subparsers(dest="command", required=True)

    p_serve = sub.add_parser("serve", help="Run the unified single-core ASGI server")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=DEFAULT_HTTPS_PORT)
    p_serve.add_argument("--data-root", type=Path, required=True)
    p_serve.add_argument("--admin-password-file", type=Path, required=True)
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
    p_serve.add_argument("--engine-cache-dir", type=Path, default=None)
    p_serve.add_argument("--runtime-sock-root", type=Path, default=Path(os.environ.get("CBROWSER_RUNTIME_SOCK_ROOT", "/run/cbrowser")))

    p_tok = sub.add_parser("issue-automation-token", help="Mint and persist a cbat_... automation bearer token")
    p_tok.add_argument("--data-root", type=Path, required=True)
    p_tok.add_argument("--admin-password-file", type=Path, required=True)
    p_tok.add_argument("--name", default="cli")

    args = parser.parse_args(argv)
    secret = args.admin_password_file.read_text(encoding="utf-8").strip()

    if args.command == "issue-automation-token":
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

        backend, use_macos = _build_serve_backend(args)
        use_tls = bool(args.tls_dir) and not getattr(args, "insecure_http", False)
        origin = args.allowed_origin
        if origin is None:
            scheme = "https" if use_tls else "http"
            default_origins = f"{scheme}://127.0.0.1:{args.port},{scheme}://localhost:{args.port}"
            origin = os.environ.get("CBROWSER_ALLOWED_ORIGIN", default_origins)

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
        )
        run_kwargs: dict[str, object] = {"host": args.host, "port": args.port}
        if use_tls and args.tls_dir is not None:
            cert_path, key_path = ensure_loopback_tls_cert(args.tls_dir)
            run_kwargs["ssl_certfile"] = str(cert_path)
            run_kwargs["ssl_keyfile"] = str(key_path)
        uvicorn.run(app, **run_kwargs)  # type: ignore[arg-type]
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
