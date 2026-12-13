"""Unified host CLI ``cbrowser-agent`` for ``cbrowser`` control plane & privacy browser execution.

Supports two complementary surfaces:
1. **Control Plane Subcommands** (``status``, ``profiles``, ``proxies``, ``tokens``, ``artifacts``):
   manage isolated privacy profiles, proxy exit-IPs, ``cbat_`` tokens, X11 previews, and
   host <-> sandbox ``/exchange`` file transfers over the single-core HTTP API.
2. **Privacy Browser Action Executor** (``run`` subcommand, or top-level ``--profile`` flags):
   reads a ``version: 1`` JSON action program from ``stdin`` (or ``--program-file``), runs it
   over the fenced ``WS /api/v1/automation/profiles/{id}/cdp`` tunnel, persists snapshot ``ref``s
   and page ownership ledger across invocations, and writes structured JSON to ``stdout``.
3. **Self-Contained Guide** (``cbrowser-agent skill``):
   prints the built-in CLI & JSON action-program manual matching the installed version.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import stat
import sys
from pathlib import Path
from typing import Any

from cbrowser.chrome_exporter import add_chrome_exporter_subparsers

from .chrome_import_ops import execute_chrome_import_command
from .control_client import (
    DEFAULT_BASE_URL,
    ControlApiError,
    ControlPlaneClient,
    default_agent_token_path,
)
from .session import ExecutorSession, SessionError
from .skill_guide import SKILL_GUIDE_TEXT
from .state import (
    bound_active_target,
    bound_state,
    decode_ledger,
    decode_snapshots,
    default_state_path,
    load_state,
    save_state,
)
from .transport import CdpError, CdpTimeoutError, TunnelRejectedError

PROGRAM_VERSION = 1

_SUBCOMMANDS = frozenset(
    {
        "skill",
        "schema",
        "status",
        "profiles",
        "proxies",
        "tokens",
        "artifacts",
        "chrome-import",
        "run",
        "site",
    }
)


def _redact(text: str, token: str) -> str:
    if token:
        return text.replace(token, "[redacted-token]")
    return text


def _step_error_code(exc: Exception) -> str:
    if isinstance(exc, SessionError):
        return exc.error_code
    if isinstance(exc, TunnelRejectedError):
        return "tunnel_rejected"
    if isinstance(exc, CdpTimeoutError):
        return "step_timeout"
    if isinstance(exc, CdpError):
        return "cdp_error"
    if isinstance(exc, asyncio.TimeoutError):
        return "step_timeout"
    return "internal_error"


def _req_str(step: dict, field: str, *, allow_empty: bool = False) -> str:
    value = step.get(field)
    if not isinstance(value, str) or (not allow_empty and not value):
        raise SessionError("invalid_program", f"step needs a string {field!r}")
    return value


def _req_int(step: dict, field: str, default: int | None = None) -> int:
    value = step.get(field, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise SessionError("invalid_program", f"step needs an integer {field!r}")
    return value


def _resolve_target_id(session: ExecutorSession, step: dict) -> str:
    if "targetId" in step and step["targetId"] is not None:
        raw = step["targetId"]
        if not isinstance(raw, str) or not raw:
            raise SessionError("invalid_program", "step needs a string 'targetId'")
        if raw == "@active":
            if not session.active_target_id:
                raise SessionError(
                    "invalid_program",
                    "targetId '@active' requires a prior new_page or adopt in this session",
                )
            return session.active_target_id
        return raw
    if session.active_target_id:
        return session.active_target_id
    raise SessionError("invalid_program", "step needs a string 'targetId'")


async def _run_step(session: ExecutorSession, step: dict) -> dict:
    action = step.get("action")
    if action == "targets":
        return {"targets": await session.list_targets()}
    if action == "new_page":
        url = step.get("url")
        if url is not None and not isinstance(url, str):
            raise SessionError("invalid_program", "url must be a string")
        return await session.new_page(url)
    if action == "adopt":
        return await session.adopt(_req_str(step, "targetId"))
    if action == "snapshot":
        return await session.snapshot(_resolve_target_id(session, step))
    if action == "click":
        return await session.click(
            _resolve_target_id(session, step), _req_str(step, "ref")
        )
    if action == "input":
        return await session.input_text(
            _resolve_target_id(session, step),
            _req_str(step, "ref"),
            _req_str(step, "text", allow_empty=True),
        )
    if action == "press_key":
        ref_opt = step.get("ref")
        if ref_opt is not None and (not isinstance(ref_opt, str) or not ref_opt):
            raise SessionError("invalid_program", "ref must be a non-empty string")
        return await session.press_key(
            _resolve_target_id(session, step),
            _req_str(step, "key"),
            ref_opt,
        )
    if action == "navigate":
        return await session.navigate(
            _resolve_target_id(session, step), _req_str(step, "url")
        )
    if action == "wait_for":
        return await session.wait_for(
            _resolve_target_id(session, step),
            _req_str(step, "expression"),
            _req_int(step, "timeoutMs", 10000),
        )
    if action == "extract":
        return await session.extract(
            _resolve_target_id(session, step), _req_str(step, "expression")
        )
    if action == "screenshot":
        full_page = step.get("fullPage", False)
        if not isinstance(full_page, bool):
            raise SessionError("invalid_program", "fullPage must be a boolean")
        return await session.screenshot(
            _resolve_target_id(session, step),
            _req_str(step, "path"),
            full_page=full_page,
        )
    if action == "dialog_answer":
        answer = step.get("answer")
        if answer is not None and not isinstance(answer, str):
            raise SessionError("invalid_program", "answer must be a string")
        prompt_text = step.get("promptText")
        if prompt_text is not None and not isinstance(prompt_text, str):
            raise SessionError("invalid_program", "promptText must be a string")
        return await session.dialog_answer(
            _resolve_target_id(session, step),
            answer,
            prompt_text,
        )
    if action == "dialog_wait":
        return await session.dialog_wait(
            _resolve_target_id(session, step), _req_int(step, "timeoutMs", 10000)
        )
    if action == "set_input_files":
        files = step.get("files")
        if not isinstance(files, list) or not files:
            raise SessionError("invalid_program", "set_input_files needs files")
        return await session.set_input_files(
            _resolve_target_id(session, step),
            _req_str(step, "ref"),
            [str(f) for f in files],
        )
    if action == "permission":
        return await session.permission(
            _resolve_target_id(session, step), _req_str(step, "kind")
        )
    if action == "wait_for_target_count":
        return await session.wait_for_target_count(
            _req_int(step, "count"), _req_int(step, "timeoutMs", 10000)
        )
    if action == "cleanup":
        return await session.cleanup()
    raise SessionError("invalid_program", f"unknown action: {action!r}")


async def run_program(
    session: ExecutorSession,
    program: dict,
    program_timeout: float,
    token: str,
) -> tuple[dict, int]:
    """Run all steps. Returns (output, exit)."""
    steps = program.get("steps")
    if not isinstance(steps, list):
        raise SessionError("invalid_program", "program.steps must be a list")
    results: list[dict] = []
    error: dict | None = None

    async def _steps() -> None:
        for index, step in enumerate(steps):
            if not isinstance(step, dict):
                raise SessionError("invalid_program", f"step {index} is not an object")
            try:
                result = await _run_step(session, step)
            except Exception as exc:  # noqa: BLE001 - per-step error taxonomy
                nonlocal_error = {
                    "code": _step_error_code(exc),
                    "message": _redact(str(exc), token),
                    "step": index,
                    "action": step.get("action"),
                }
                results.append({"action": step.get("action"), "error": nonlocal_error})
                raise _StepFailed(nonlocal_error) from None
            results.append({"action": step.get("action"), "result": result})

    try:
        await asyncio.wait_for(_steps(), timeout=program_timeout)
    except _StepFailed as failed:
        error = failed.error
    except asyncio.TimeoutError:
        error = {
            "code": "step_timeout",
            "message": f"program exceeded {program_timeout}s",
            "step": len(results),
        }
    except asyncio.CancelledError:
        error = {"code": "cancelled", "message": "program cancelled"}
    except SessionError as exc:
        error = {"code": exc.error_code, "message": _redact(str(exc), token)}

    cleanup_result: dict = {}
    if error is not None:
        try:
            cleanup_result = await session.cleanup()
        except Exception as exc:  # noqa: BLE001 - cleanup failure is reported
            cleanup_result = {
                "error": {
                    "code": _step_error_code(exc),
                    "message": _redact(str(exc), token),
                }
            }
    await session.close()

    output: dict[str, Any] = {
        "ok": error is None,
        "results": results,
        "cleanup": cleanup_result,
    }
    if error is not None:
        output["error"] = error
    return output, 0 if error is None else 1


class _StepFailed(Exception):
    def __init__(self, error: dict) -> None:
        super().__init__(error["code"])
        self.error = error


def _read_token_file(path: Path) -> str:
    mode = stat.S_IMODE(path.stat().st_mode)
    if mode != 0o600:
        sys.stderr.write(
            f"cbrowser-agent: warning: token file {path} has mode {mode:03o}, expected 0600\n"
        )
    return path.read_text(encoding="utf-8").strip()


def load_token(args: argparse.Namespace, *, allow_default_file: bool = False) -> str:
    if getattr(args, "token_file", None):
        return _read_token_file(Path(args.token_file))
    token = os.environ.get("CBROWSER_AGENT_TOKEN", "").strip()
    if token:
        return token
    if allow_default_file:
        default_file = default_agent_token_path()
        if default_file.is_file():
            tok = _read_token_file(default_file)
            if tok:
                return tok
    raise SystemExit(
        "cbrowser-agent: no token: pass --token-file, set CBROWSER_AGENT_TOKEN, "
        "or issue one via `cbrowser-agent tokens issue --save-to ~/.config/cbrowser/agent_token`"
    )


def _add_run_arguments(parser: argparse.ArgumentParser, *, require_profile: bool = True) -> None:
    parser.add_argument(
        "--profile",
        required=require_profile,
        help="Profile id, #<display_number>, or unique profile name",
    )
    parser.add_argument(
        "--endpoint",
        help="Automation WS URL (auto-discovered from --base-url when omitted)",
    )
    parser.add_argument(
        "--runtime-instance",
        help="Runtime instance id (auto-woken and discovered when omitted)",
    )
    parser.add_argument(
        "--base-url",
        help=f"cbrowser control plane HTTP URL (default: $CBROWSER_BASE_URL or {DEFAULT_BASE_URL})",
    )
    parser.add_argument("--token-file", help="File holding the cbat_ token (mode 0600)")
    parser.add_argument(
        "--program-file",
        help="JSON action program file (reads stdin when omitted)",
    )
    parser.add_argument(
        "--state-file",
        help="Session state file (refs + page ledger). Defaults to "
        "~/.cache/cbrowser/agent-executor/<profile>_<runtime>.json",
    )
    parser.add_argument(
        "--timeout", type=float, default=120.0, help="Program timeout seconds"
    )
    parser.add_argument(
        "--step-timeout", type=float, default=30.0, help="Per-step timeout seconds"
    )


def _add_control_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--base-url",
        help=f"cbrowser control plane URL (default: $CBROWSER_BASE_URL or {DEFAULT_BASE_URL})",
    )
    parser.add_argument(
        "--password-file",
        help="Admin password file (fallback: $CBROWSER_ADMIN_PASSWORD_FILE / $CBROWSER_PASSWORD / ./config/deploy/secrets/admin_password)",
    )


def build_legacy_run_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cbrowser-agent",
        description=(
            "cbrowser unified CLI: manage privacy browser profiles/proxies/tokens/artifacts "
            "or run JSON action programs over the fenced CDP tunnel.\n\n"
            "Subcommands:\n"
            "  skill      Print the self-contained CLI & JSON step guide\n"
            "  status     Check cbrowser hub health, running profile count & resources\n"
            "  profiles   List, get, create, update, start, stop, restart, delete, or preview profiles\n"
            "  proxies    List, add, probe, or delete proxies\n"
            "  tokens     List, issue (with 0600 file custody), or revoke cbat_ tokens\n"
            "  artifacts  List, push (/exchange/uploads), pull (/exchange/downloads), or delete files\n"
            "  chrome-import  Read-only host macOS Chrome discovery & ImportBundle exporter\n"
            "  run        Execute a version:1 browser action program (auto-wakes profile)"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    _add_run_arguments(parser, require_profile=True)
    return parser


def build_subcommand_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="cbrowser-agent")
    sub = parser.add_subparsers(dest="subcmd", required=True)

    sub.add_parser("skill", help="Print the built-in CLI & JSON step reference guide")
    sub.add_parser("schema", help="Alias for skill")

    p_status = sub.add_parser("status", help="Check service health and active profile summary")
    _add_control_common(p_status)

    p_run = sub.add_parser("run", help="Run a JSON browser action program on a profile")
    _add_run_arguments(p_run, require_profile=True)

    # -- profiles --
    p_prof = sub.add_parser("profiles", help="Manage isolated privacy browser profiles")
    prof_sub = p_prof.add_subparsers(dest="prof_cmd", required=True)

    p_pl = prof_sub.add_parser("list", help="List profiles")
    _add_control_common(p_pl)
    p_pl.add_argument("--status", help="Filter status (e.g. running_exact, stopped, sleeping)")
    p_pl.add_argument("--search", help="Search by profile name")
    p_pl.add_argument("--proxy-id", help="Filter by proxy_id")
    p_pl.add_argument("--group-id", help="Filter by group_id")
    p_pl.add_argument("--sort", help="Sort order")
    p_pl.add_argument("--limit", type=int, default=50, help="Page size (1..200)")
    p_pl.add_argument("--page", type=int, default=1, help="Page number")

    p_pg = prof_sub.add_parser("get", help="Get profile detail & automation status")
    _add_control_common(p_pg)
    p_pg.add_argument("profile", help="Profile id, #<display_number>, or unique name")

    p_pc = prof_sub.add_parser("create", help="Create a new isolated privacy profile")
    _add_control_common(p_pc)
    p_pc.add_argument("--name", required=True, help="Profile name")
    p_pc.add_argument("--proxy", help="Proxy id to bind (or 'none' for direct)")
    p_pc.add_argument(
        "--os",
        dest="fingerprint_platform",
        choices=("windows", "macos"),
        default="windows",
        help="Anti-fingerprint OS platform",
    )
    p_pc.add_argument("--locale", default="en-US", help="Browser locale (e.g. en-US, zh-CN)")
    p_pc.add_argument("--timezone", help="Explicit IANA timezone or 'auto' to follow proxy/host")
    p_pc.add_argument("--color-scheme", choices=("light", "dark"), default="light")
    p_pc.add_argument("--notes", default="", help="Profile notes")
    p_pc.add_argument("--disable-idle-sleep", action="store_true", help="Exempt profile from auto idle sleep")

    p_pu = prof_sub.add_parser("update", help="Update an existing profile")
    _add_control_common(p_pu)
    p_pu.add_argument("profile", help="Profile id, #<display_number>, or unique name")
    p_pu.add_argument("--name", help="New profile name")
    p_pu.add_argument("--proxy", help="Proxy id or 'none' to unbind")
    p_pu.add_argument("--locale", help="Locale (e.g. en-US, zh-CN)")
    p_pu.add_argument("--timezone", help="Explicit IANA timezone or 'auto'")
    p_pu.add_argument("--notes", help="Notes")
    p_pu.add_argument("--disable-idle-sleep", choices=("true", "false"))

    for act_name, act_help in (
        ("start", "Start/wake profile sandbox"),
        ("stop", "Gracefully stop profile sandbox"),
        ("restart", "Stop and restart profile sandbox with latest config"),
        ("delete", "Delete profile and its isolated data"),
    ):
        p_act = prof_sub.add_parser(act_name, help=act_help)
        _add_control_common(p_act)
        p_act.add_argument("profile", help="Profile id, #<display_number>, or unique name")

    p_prev = prof_sub.add_parser("preview", help="Capture live X11 PNG screenshot of sandbox")
    _add_control_common(p_prev)
    p_prev.add_argument("profile", help="Profile id, #<display_number>, or unique name")
    p_prev.add_argument("--out", required=True, type=Path, help="Destination PNG file path")

    # -- proxies --
    p_prx = sub.add_parser("proxies", help="Manage proxy pool and exit-IP probing")
    prx_sub = p_prx.add_subparsers(dest="prx_cmd", required=True)

    p_xl = prx_sub.add_parser("list", help="List proxies")
    _add_control_common(p_xl)
    p_xl.add_argument("--search", help="Search proxy name/host")
    p_xl.add_argument("--status", help="Filter observation status (ok, failed, unknown)")
    p_xl.add_argument("--country", help="Filter ISO country code")
    p_xl.add_argument("--scheme", help="Filter scheme (http, https, socks5)")
    p_xl.add_argument("--sort", help="Sort order (latency, status, name, used_by)")
    p_xl.add_argument("--limit", type=int, default=50)
    p_xl.add_argument("--page", type=int, default=1)

    p_xa = prx_sub.add_parser("add", help="Add a proxy")
    _add_control_common(p_xa)
    p_xa.add_argument("--name", required=True, help="Proxy label")
    p_xa.add_argument("--url", required=True, help="Proxy URL (http/https/socks5://[user:pass@]host:port)")
    p_xa.add_argument("--notes", default="", help="Optional notes")

    p_xp = prx_sub.add_parser("probe", help="Probe proxy connectivity, exit IP, GeoIP & latency")
    _add_control_common(p_xp)
    p_xp.add_argument("proxy_ids", nargs="*", help="Proxy IDs to probe")
    p_xp.add_argument("--all", action="store_true", help="Probe all proxies")
    p_xp.add_argument("--wait", type=float, default=15.0, help="Seconds to wait for probe completion")

    p_xd = prx_sub.add_parser("delete", help="Delete an unused proxy")
    _add_control_common(p_xd)
    p_xd.add_argument("proxy_id", help="Proxy ID")

    # -- tokens --
    p_tok = sub.add_parser("tokens", help="Manage cbat_ automation Bearer tokens")
    tok_sub = p_tok.add_subparsers(dest="tok_cmd", required=True)

    p_tl = tok_sub.add_parser("list", help="List active token metadata (no plaintext)")
    _add_control_common(p_tl)

    p_ti = tok_sub.add_parser("issue", help="Mint a new cbat_ token")
    _add_control_common(p_ti)
    p_ti.add_argument("--name", default="agent", help="Token label")
    p_ti.add_argument(
        "--save-to",
        type=Path,
        help="Write plaintext token atomically with 0600 permissions (omits token from stdout)",
    )

    p_tr = tok_sub.add_parser("revoke", help="Revoke a cbat_ token by token_id")
    _add_control_common(p_tr)
    p_tr.add_argument("token_id", help="Token ID (tok_...)")

    # -- artifacts --
    p_art = sub.add_parser("artifacts", help="Bridge files between host and sandbox /exchange")
    art_sub = p_art.add_subparsers(dest="art_cmd", required=True)

    p_al = art_sub.add_parser("list", help="Reconcile downloads and list profile exchange files")
    _add_control_common(p_al)
    p_al.add_argument("profile", help="Profile id, #<display_number>, or unique name")

    p_apush = art_sub.add_parser("push", help="Upload a host file into /exchange/uploads/<name>")
    _add_control_common(p_apush)
    p_apush.add_argument("profile", help="Profile id, #<display_number>, or unique name")
    p_apush.add_argument("file", type=Path, help="Local file path to upload")
    p_apush.add_argument("--name", help="Override filename inside /exchange/uploads/")

    p_apull = art_sub.add_parser("pull", help="Download a file from sandbox exchange to host")
    _add_control_common(p_apull)
    p_apull.add_argument("profile", help="Profile id, #<display_number>, or unique name")
    p_apull.add_argument("artifact", help="Artifact ID or filename (e.g. report.pdf)")
    p_apull.add_argument("--out", required=True, type=Path, help="Local output file path")

    p_adel = art_sub.add_parser("delete", help="Delete an artifact from profile exchange")
    _add_control_common(p_adel)
    p_adel.add_argument("profile", help="Profile id, #<display_number>, or unique name")
    p_adel.add_argument("artifact_id", help="Artifact ID")

    # -- chrome-import --
    p_ci = sub.add_parser(
        "chrome-import",
        help="Read-only macOS Google Chrome discovery and ImportBundle exporter",
    )
    ci_sub = p_ci.add_subparsers(dest="command", required=True)
    add_chrome_exporter_subparsers(ci_sub)

    # -- site (t0380): dispatched by sites.cli before argparse sees it
    p_site = sub.add_parser(
        "site",
        help="Run a typed site adapter action (list|info|schema|<site> <action>)",
    )
    p_site.add_argument("args", nargs=argparse.REMAINDER)

    return parser


def _write_json(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")


async def _run_action_mode(args: argparse.Namespace) -> int:
    auto_mode = not (args.endpoint and args.runtime_instance)
    token = load_token(args, allow_default_file=auto_mode)

    if getattr(args, "program_file", None):
        try:
            raw = Path(args.program_file).read_text(encoding="utf-8")
        except OSError as exc:
            _write_json(
                {
                    "ok": False,
                    "error": {"code": "invalid_program", "message": f"cannot read program file: {exc}"},
                    "results": [],
                    "cleanup": {},
                }
            )
            return 2
    else:
        raw = sys.stdin.read()

    try:
        program = json.loads(raw)
    except ValueError:
        _write_json(
            {
                "ok": False,
                "error": {"code": "invalid_program", "message": "stdin is not JSON"},
                "results": [],
                "cleanup": {},
            }
        )
        return 2

    if not isinstance(program, dict) or program.get("version") != PROGRAM_VERSION:
        _write_json(
            {
                "ok": False,
                "error": {
                    "code": "invalid_program",
                    "message": f"program.version must be {PROGRAM_VERSION}",
                },
                "results": [],
                "cleanup": {},
            }
        )
        return 2

    endpoint = args.endpoint
    profile_id = args.profile
    runtime_instance = args.runtime_instance

    if not endpoint or not runtime_instance:
        try:
            ctl = ControlPlaneClient(base_url=args.base_url, timeout=args.step_timeout)
            prepared = await ctl.prepare_automation_session(args.profile, token)
            profile_id = str(prepared["profile_id"])
            endpoint = endpoint or str(prepared["endpoint"])
            runtime_instance = runtime_instance or str(prepared["runtime_instance_id"])
        except ControlApiError as exc:
            code = "control_revoked" if exc.status_code == 403 else "connection_failed"
            _write_json(
                {
                    "ok": False,
                    "error": {
                        "code": code,
                        "message": _redact(f"{exc.error_code}: {exc}", token),
                    },
                    "results": [],
                    "cleanup": {},
                }
            )
            return 1

    state_path = (
        Path(args.state_file)
        if args.state_file
        else default_state_path(profile_id, runtime_instance)
    )
    state = load_state(state_path)
    snapshots_raw, ledger_raw = bound_state(
        state,
        profile_id=profile_id,
        runtime_instance_id=runtime_instance,
    )
    active_tid = bound_active_target(
        state,
        profile_id=profile_id,
        runtime_instance_id=runtime_instance,
    )
    session = ExecutorSession(
        endpoint=endpoint,
        token=token,
        profile_id=profile_id,
        runtime_instance_id=runtime_instance,
        step_timeout=args.step_timeout,
        initial_snapshots=decode_snapshots(snapshots_raw),
        initial_ledger=decode_ledger(ledger_raw),
        initial_active_target=active_tid,
    )
    try:
        await session.start()
    except SessionError as exc:
        _write_json(
            {
                "ok": False,
                "error": {
                    "code": exc.error_code,
                    "message": _redact(str(exc), token),
                },
                "results": [],
                "cleanup": {},
            }
        )
        await session.close()
        return 1

    output, code = await run_program(session, program, args.timeout, token)
    try:
        snapshots, ledger = session.export_state()
        save_state(
            state_path,
            snapshots,
            ledger,
            profile_id=profile_id,
            runtime_instance_id=runtime_instance,
            active_target_id=session.active_target_id,
        )
    except Exception as exc:  # noqa: BLE001 - state loss warns, never fails the run
        sys.stderr.write(f"cbrowser-agent: warning: cannot save state: {exc}\n")
    _write_json(output)
    return code


def _build_profile_update_patch(args: argparse.Namespace) -> dict[str, Any]:
    patch: dict[str, Any] = {}
    if args.name is not None:
        patch["name"] = args.name
    if args.proxy is not None:
        patch["proxy_id"] = None if args.proxy.lower() == "none" else args.proxy
    if args.locale is not None:
        patch["locale"] = args.locale
    if args.timezone is not None:
        patch["timezone"] = None if args.timezone.lower() == "auto" else args.timezone
    if args.notes is not None:
        patch["notes"] = args.notes
    if args.disable_idle_sleep is not None:
        patch["disable_idle_sleep"] = args.disable_idle_sleep == "true"
    return patch


async def _dispatch_profiles(ctl: ControlPlaneClient, args: argparse.Namespace) -> Any:
    cmd = args.prof_cmd
    if cmd == "list":
        return await ctl.list_profiles(
            status=args.status,
            search=args.search,
            proxy_id=args.proxy_id,
            group_id=args.group_id,
            sort=args.sort,
            page=args.page,
            page_size=args.limit,
        )
    if cmd == "get":
        return await ctl.get_profile(args.profile)
    if cmd == "create":
        proxy_val = None if (not args.proxy or args.proxy.lower() == "none") else args.proxy
        tz_val = None if (not args.timezone or args.timezone.lower() == "auto") else args.timezone
        return await ctl.create_profile(
            {
                "name": args.name,
                "proxy_id": proxy_val,
                "fingerprint_platform": args.fingerprint_platform,
                "locale": args.locale,
                "timezone": tz_val,
                "color_scheme": args.color_scheme,
                "notes": args.notes,
                "disable_idle_sleep": bool(args.disable_idle_sleep),
            }
        )
    if cmd == "update":
        return await ctl.update_profile(args.profile, _build_profile_update_patch(args))
    lifecycle_map = {
        "start": ctl.start_profile,
        "stop": ctl.stop_profile,
        "restart": ctl.restart_profile,
        "delete": ctl.delete_profile,
    }
    if cmd in lifecycle_map:
        return await lifecycle_map[cmd](args.profile)
    if cmd == "preview":
        return await ctl.save_preview(args.profile, args.out)
    raise AssertionError(f"unhandled profiles subcommand: {cmd}")


async def _dispatch_proxies(ctl: ControlPlaneClient, args: argparse.Namespace) -> Any:
    cmd = args.prx_cmd
    if cmd == "list":
        return await ctl.list_proxies(
            search=args.search,
            status=args.status,
            country_code=args.country,
            scheme=args.scheme,
            sort=args.sort,
            page=args.page,
            page_size=args.limit,
        )
    if cmd == "add":
        return await ctl.add_proxy(name=args.name, proxy_url=args.url, notes=args.notes)
    if cmd == "probe":
        if not args.all and not args.proxy_ids:
            raise ControlApiError(400, "missing_targets", "pass one or more proxy_ids or --all")
        pids = None if args.all else list(args.proxy_ids)
        return await ctl.probe_proxies(pids, wait_sec=args.wait)
    if cmd == "delete":
        return await ctl.delete_proxy(args.proxy_id)
    raise AssertionError(f"unhandled proxies subcommand: {cmd}")


async def _dispatch_tokens(ctl: ControlPlaneClient, args: argparse.Namespace) -> Any:
    cmd = args.tok_cmd
    if cmd == "list":
        return await ctl.list_tokens()
    if cmd == "issue":
        return await ctl.issue_token(name=args.name, save_to=args.save_to)
    if cmd == "revoke":
        return await ctl.revoke_token(args.token_id)
    raise AssertionError(f"unhandled tokens subcommand: {cmd}")


async def _dispatch_artifacts(ctl: ControlPlaneClient, args: argparse.Namespace) -> Any:
    cmd = args.art_cmd
    if cmd == "list":
        return await ctl.list_artifacts(args.profile)
    if cmd == "push":
        return await ctl.push_artifact(args.profile, args.file, remote_name=args.name)
    if cmd == "pull":
        return await ctl.pull_artifact(args.profile, args.artifact, args.out)
    if cmd == "delete":
        return await ctl.delete_artifact(args.profile, args.artifact_id)
    raise AssertionError(f"unhandled artifacts subcommand: {cmd}")


async def _run_control_subcommand(args: argparse.Namespace) -> int:
    if args.subcmd in {"skill", "schema"}:
        sys.stdout.write(SKILL_GUIDE_TEXT)
        return 0
    if args.subcmd == "chrome-import":
        return await execute_chrome_import_command(args)
    if args.subcmd == "run":
        return await _run_action_mode(args)
    if args.subcmd == "site":
        from .sites.cli import run_site_command

        return await run_site_command(list(getattr(args, "args", []) or []))

    ctl = ControlPlaneClient(
        base_url=getattr(args, "base_url", None),
        password_file=getattr(args, "password_file", None),
    )
    try:
        dispatchers = {
            "profiles": _dispatch_profiles,
            "proxies": _dispatch_proxies,
            "tokens": _dispatch_tokens,
            "artifacts": _dispatch_artifacts,
        }
        if args.subcmd == "status":
            data = await ctl.status()
        elif args.subcmd in dispatchers:
            data = await dispatchers[args.subcmd](ctl, args)
        else:
            raise AssertionError(f"unhandled subcommand: {args.subcmd}")
    except ControlApiError as exc:
        err_obj: dict[str, Any] = {
            "code": exc.error_code,
            "message": str(exc),
            "status": exc.status_code,
        }
        if exc.details:
            err_obj["details"] = exc.details
        _write_json({"ok": False, "error": err_obj})
        return 1

    _write_json({"ok": True, "data": data})
    return 0


async def amain(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    if raw_argv and raw_argv[0] == "site":
        from .sites.cli import run_site_command

        return await run_site_command(raw_argv[1:])
    if raw_argv and raw_argv[0] in _SUBCOMMANDS:
        args = build_subcommand_parser().parse_args(raw_argv)
        return await _run_control_subcommand(args)
    args = build_legacy_run_parser().parse_args(raw_argv)
    return await _run_action_mode(args)


def main(argv: list[str] | None = None) -> int:
    try:
        return asyncio.run(amain(argv))
    except KeyboardInterrupt:
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
