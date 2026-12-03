"""Unified CLI entrypoint for cbrowser next_core control hub & token administration."""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

from .asgi_app import create_asgi_app

logger = logging.getLogger("cbrowser.next_core.cli")


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(prog="python3 -m cbrowser.next_core.cli")
    sub = parser.add_subparsers(dest="command", required=True)

    p_serve = sub.add_parser("serve", help="Run the unified single-core ASGI server")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8443)
    p_serve.add_argument("--data-root", type=Path, required=True)
    p_serve.add_argument("--admin-password-file", type=Path, required=True)

    p_tok = sub.add_parser("issue-automation-token", help="Mint a cbat_... automation bearer token")
    p_tok.add_argument("--data-root", type=Path, required=True)
    p_tok.add_argument("--admin-password-file", type=Path, required=True)

    args = parser.parse_args(argv)
    secret = args.admin_password_file.read_text(encoding="utf-8").strip()

    if args.command == "issue-automation-token":
        app = create_asgi_app(data_root=args.data_root, admin_credential=secret)
        try:
            plaintext, record = app.automation.issue_token()
            logger.info(
                json.dumps(
                    {
                        "token_id": record.token_id,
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

        app = create_asgi_app(data_root=args.data_root, admin_credential=secret)
        uvicorn.run(app, host=args.host, port=args.port)
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
