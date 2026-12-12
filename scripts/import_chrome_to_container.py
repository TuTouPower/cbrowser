#!/usr/bin/env python3
"""Thin compatible forwarding wrapper for Chrome import into cbrowser containers.

Canonical interface is ``cbrowser-agent chrome-import ...`` (implemented by
``cbrowser.agent_executor.chrome_import_ops``). This wrapper preserves the legacy
``scripts/import_chrome_to_container.py`` entrypoint and hook surface.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src" / "backend"))

from cbrowser.agent_executor.chrome_import_ops import (  # noqa: E402
    ImportCliError as ScriptError,
    execute_chrome_import_command,
    find_status as _find_status,
    resolve_stopped_profile_from_items,
    validate_combinations,
    validate_loopback_url as _validate_loopback_url,
)
from cbrowser.chrome_exporter import (  # noqa: E402
    add_chrome_exporter_subparsers,
    resolve_selected_types,
    run_export,
)
from cbrowser.chrome_host_snapshot import (  # noqa: E402
    ChromeSnapshotError,
    discover_chrome_profiles,
)
from cbrowser.next_core.chrome_import_bundle import ImportJobStatus  # noqa: E402


def _emit_error(reason: str, detail: str) -> int:
    sys.stdout.write(json.dumps({"error": reason, "detail": detail}, ensure_ascii=False) + "\n")
    return 2


def _login(control_url: str, password_file: Path | None) -> dict[str, Any]:
    parsed = _validate_loopback_url(control_url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    if password_file is None:
        raise ScriptError(
            "missing admin password file (pass --password-file or keep the repo default)",
            reason="key_denied",
        )
    try:
        password = password_file.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise ScriptError(f"cannot read password file: {password_file}", reason="key_denied") from exc
    if not password:
        raise ScriptError(f"admin password file is empty: {password_file}", reason="key_denied")
    try:
        with httpx.Client(base_url=origin, timeout=15.0, trust_env=False) as client:
            resp = client.post("/api/v1/auth/login", json={"password": password}, headers={"Origin": origin})
            resp.raise_for_status()
            payload = resp.json()
            cookies = "; ".join(c.split(";", 1)[0] for c in resp.headers.get_list("set-cookie"))
            return {"origin": origin, "cookie": cookies, "csrf_token": str(payload.get("csrf_token") or "")}
    except Exception as exc:
        raise ScriptError("control-plane login failed", reason="key_denied") from exc


def _api_get_json(session: dict[str, Any], path: str) -> Any:
    with httpx.Client(base_url=session["origin"], timeout=30.0, trust_env=False) as client:
        resp = client.get(path, headers={"Cookie": session["cookie"], "Origin": session["origin"]})
        resp.raise_for_status()
        return resp.json()


def resolve_existing_target(session: dict[str, Any], env_selector: str) -> dict[str, Any]:
    try:
        payload = _api_get_json(session, "/api/v1/profiles")
    except Exception as exc:
        raise ScriptError("failed to list profiles from control plane", reason="invalid_source") from exc
    if isinstance(payload, dict):
        items = [i for i in (payload.get("items") or []) if isinstance(i, dict)]
    elif isinstance(payload, list):
        items = [i for i in payload if isinstance(i, dict)]
    else:
        items = []
    return resolve_stopped_profile_from_items(items, env_selector)


def wait_for_job(
    session: dict[str, Any],
    job_id: str,
    *,
    timeout_seconds: float = 600.0,
    poll_interval: float = 3.0,
    monotonic: Any = time.monotonic,
    sleep: Any = time.sleep,
) -> dict[str, Any]:
    deadline = monotonic() + timeout_seconds
    last: dict[str, Any] = {}
    while True:
        try:
            body = _api_get_json(session, f"/api/v1/import-jobs/{quote(job_id, safe='')}")
            if isinstance(body, dict):
                last = body
        except Exception:
            pass
        if _find_status(last) in ImportJobStatus.TERMINAL:
            return last
        if monotonic() >= deadline:
            return {**last, "_wait": "timeout"}
        sleep(poll_interval)


_DEFAULT_LOGIN = _login
_DEFAULT_RESOLVE_TARGET = resolve_existing_target
_DEFAULT_WAIT_FOR_JOB = wait_for_job


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="import_chrome_to_container.py",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    add_chrome_exporter_subparsers(parser.add_subparsers(dest="command", required=True))
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    use_legacy_hooks = (
        _login is not _DEFAULT_LOGIN
        or resolve_existing_target is not _DEFAULT_RESOLVE_TARGET
        or wait_for_job is not _DEFAULT_WAIT_FOR_JOB
    )
    try:
        return asyncio.run(
            execute_chrome_import_command(
                args,
                discover_fn=discover_chrome_profiles,
                resolve_types_fn=resolve_selected_types,
                validate_fn=validate_combinations,
                run_export_fn=run_export,
                legacy_login_fn=_login if use_legacy_hooks else None,
                legacy_resolve_target_fn=resolve_existing_target if use_legacy_hooks else None,
                legacy_wait_fn=wait_for_job if use_legacy_hooks else None,
            )
        )
    except (ScriptError, ChromeSnapshotError) as exc:
        return _emit_error(exc.reason, str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
