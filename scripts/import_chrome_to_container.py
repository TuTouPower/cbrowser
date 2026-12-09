#!/usr/bin/env python3
"""Export macOS Google Chrome data into a cbrowser container environment.

This is a thin orchestration layer over the existing read-only host exporter
(``cbrowser.chrome_exporter``, t0352/t0353): consistent snapshot, macOS
Keychain v10 decryption, ImportBundle construction and the loopback-only
submit path all stay in the exporter/engine. This script adds the parts a
skill/automation caller needs around it:

- target resolution by environment name or ``prf_`` id against the running
  control plane, with a fail-fast stopped-state precheck;
- combination validation *before* any snapshot or Keychain access
  (cookies require ``--confirm-keychain``; passwords require both
  ``--include-passwords`` and ``--confirm-passwords``; a new environment
  requires ``--direct-egress-confirmed`` or ``--proxy-id``);
- a default admin password file (``config/deploy/secrets/admin_password``)
  for the resolution login, with all loopback API calls made through an
  opener that ignores environment proxies;
- optional waiting for the import job's terminal state.

Examples (Docker deployment on this Mac, control plane 56661 / import 56662):

    python3 scripts/import_chrome_to_container.py discover --json
    python3 scripts/import_chrome_to_container.py export \
        --profile Default --env "US-Shop-01" --confirm-keychain
    python3 scripts/import_chrome_to_container.py export \
        --profile Default --target new --name Chrome-Default \
        --direct-egress-confirmed --confirm-keychain
    python3 scripts/import_chrome_to_container.py export \
        --profile Default --env "US-Shop-01" --dry-run

Secrets (admin password, import token, Keychain material) are never accepted
as command-line values and never printed; use files and the explicit
confirmation flags. Exit codes: 0 ok, 1 submit/job failed, 2 validation or
exporter error (JSON ``{"error": ..., "detail": ...}`` on stdout).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src" / "backend"))

from cbrowser.chrome_exporter import (
    DEFAULT_CONTROL_URL,
    DEFAULT_IMPORT_URL,
    DEFAULT_SELECTED_TYPES,
    EXPORTABLE_TYPES,
    ExporterError,
    ExportOptions,
    run_export,
)
from cbrowser.chrome_host_snapshot import (
    ChromeSnapshotError,
    discover_chrome_profiles,
)
from cbrowser.next_core.chrome_import_bundle import (
    BINDING_POLICIES,
    BINDING_POLICY_REJECT,
    TYPE_BOOKMARKS,
    TYPE_COOKIES,
    TYPE_HISTORY,
    TYPE_INDEXED_DB,
    TYPE_LOCAL_STORAGE,
    TYPE_PASSWORDS,
    TYPE_PREFERENCES,
    ImportJobStatus,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PASSWORD_FILE = REPO_ROOT / "config" / "deploy" / "secrets" / "admin_password"
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


class ScriptError(Exception):
    """Sanitized script error carrying a stable failure reason code."""

    def __init__(self, message: str, *, reason: str) -> None:
        super().__init__(message)
        self.reason = reason


def _emit_error(reason: str, detail: str) -> int:
    sys.stdout.write(
        json.dumps({"error": reason, "detail": detail}, ensure_ascii=False) + "\n"
    )
    return 2


def _validate_loopback_url(url: str) -> urllib.parse.SplitResult:
    parsed = urllib.parse.urlsplit(url)
    host = (parsed.hostname or "").strip().lower()
    if (
        parsed.scheme not in {"http", "https"}
        or host not in _LOOPBACK_HOSTS
        or not parsed.port
    ):
        raise ScriptError(
            "control/import URL must target loopback http(s)://<loopback>:<port>/...",
            reason="invalid_source",
        )
    return parsed


def _default_password_file(explicit: Path | None) -> Path | None:
    if explicit is not None:
        return explicit
    return DEFAULT_PASSWORD_FILE if DEFAULT_PASSWORD_FILE.is_file() else None


def _login(control_url: str, password_file: Path | None) -> dict[str, Any]:
    """Log in to the loopback control plane; returns session material (never secrets in output)."""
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
        raise ScriptError(
            f"cannot read password file: {password_file}", reason="key_denied"
        ) from exc
    if not password:
        raise ScriptError(
            f"admin password file is empty: {password_file}", reason="key_denied"
        )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(
        f"{origin}/api/v1/auth/login",
        data=json.dumps({"password": password}).encode("utf-8"),
        headers={"Content-Type": "application/json", "Origin": origin},
        method="POST",
    )
    try:
        with opener.open(req, timeout=15.0) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            cookies = "; ".join(
                c.split(";", 1)[0] for c in (resp.headers.get_all("Set-Cookie") or [])
            )
            return {
                "opener": opener,
                "origin": origin,
                "cookie": cookies,
                "csrf_token": str(payload.get("csrf_token") or ""),
            }
    except Exception as exc:
        raise ScriptError("control-plane login failed", reason="key_denied") from exc


def _api_get_json(session: dict[str, Any], path: str) -> Any:
    req = urllib.request.Request(
        f"{session['origin']}{path}",
        headers={"Cookie": session["cookie"], "Origin": session["origin"]},
        method="GET",
    )
    with session["opener"].open(req, timeout=30.0) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _profile_items(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, dict):
        items = payload.get("items")
        if isinstance(items, list):
            return [i for i in items if isinstance(i, dict)]
        return []
    if isinstance(payload, list):
        return [i for i in payload if isinstance(i, dict)]
    return []


def resolve_existing_target(
    session: dict[str, Any], env_selector: str
) -> dict[str, Any]:
    """Resolve an environment by exact ``prf_`` id or unique display name; require stopped."""
    try:
        payload = _api_get_json(session, "/api/v1/profiles")
    except Exception as exc:
        raise ScriptError(
            "failed to list profiles from control plane", reason="invalid_source"
        ) from exc
    items = _profile_items(payload)
    by_id = [
        p
        for p in items
        if str(p.get("id") or p.get("profile_id") or "") == env_selector
    ]
    matches = by_id or [p for p in items if str(p.get("name") or "") == env_selector]
    if not matches:
        raise ScriptError(
            f"environment not found: {env_selector}", reason="target_not_found"
        )
    if len(matches) > 1:
        listing = ", ".join(str(p.get("id") or p.get("profile_id")) for p in matches)
        raise ScriptError(
            f"ambiguous environment name: {env_selector} ({listing}); pass the prf_ id",
            reason="ambiguous_target",
        )
    target = matches[0]
    observed = target.get("observed_state")
    if observed is not None and str(observed) != "stopped":
        raise ScriptError(
            f"target environment must be stopped before import (observed_state={observed})",
            reason="target_not_stopped",
        )
    target["profile_id"] = str(target.get("profile_id") or target.get("id"))
    return target


def resolve_selected_types(args: argparse.Namespace) -> tuple[str, ...]:
    if getattr(args, "types", None):
        chosen = list(args.types)
    else:
        chosen = list(DEFAULT_SELECTED_TYPES)
    for flag, tname in (
        ("no_cookies", TYPE_COOKIES),
        ("no_local_storage", TYPE_LOCAL_STORAGE),
        ("no_indexed_db", TYPE_INDEXED_DB),
        ("no_bookmarks", TYPE_BOOKMARKS),
        ("no_preferences", TYPE_PREFERENCES),
    ):
        if getattr(args, flag, False) and tname in chosen:
            chosen.remove(tname)
    if getattr(args, "include_history", False) and TYPE_HISTORY not in chosen:
        chosen.append(TYPE_HISTORY)
    if getattr(args, "include_passwords", False) and TYPE_PASSWORDS not in chosen:
        chosen.append(TYPE_PASSWORDS)
    return tuple(chosen)


def validate_combinations(
    args: argparse.Namespace, selected_types: tuple[str, ...]
) -> None:
    """Fail fast locally, before any profile snapshot or Keychain access."""
    if TYPE_COOKIES in selected_types and not args.confirm_keychain:
        raise ScriptError(
            "cookies will be exported but Keychain access is not confirmed; "
            "pass --confirm-keychain or --no-cookies",
            reason="invalid_args",
        )
    if TYPE_PASSWORDS in selected_types and not args.confirm_passwords:
        raise ScriptError(
            "passwords will be exported but not separately confirmed; "
            "pass --confirm-passwords (with --include-passwords) or drop passwords",
            reason="invalid_args",
        )
    if args.target == "existing" and not getattr(args, "env_selector", None):
        raise ScriptError(
            "--env is required when --target existing", reason="invalid_args"
        )
    if args.target == "new" and not args.proxy_id and not args.direct_egress_confirmed:
        raise ScriptError(
            "new environment requires --direct-egress-confirmed or --proxy-id",
            reason="invalid_args",
        )


def _find_job_id(payload: Any) -> str | None:
    if isinstance(payload, dict):
        for key in ("job_id",):
            value = payload.get(key)
            if value:
                return str(value)
        for value in payload.values():
            found = _find_job_id(value)
            if found:
                return found
    elif isinstance(payload, list):
        for value in payload:
            found = _find_job_id(value)
            if found:
                return found
    return None


def _find_status(payload: Any) -> str | None:
    if isinstance(payload, dict):
        value = payload.get("status")
        if value:
            return str(value)
    return None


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
            body = _api_get_json(
                session, f"/api/v1/import-jobs/{urllib.parse.quote(job_id, safe='')}"
            )
            if isinstance(body, dict):
                last = body
        except Exception:
            pass
        status = _find_status(last)
        if status in ImportJobStatus.TERMINAL:
            return last
        if monotonic() >= deadline:
            return {**last, "_wait": "timeout"}
        sleep(poll_interval)


def _prompt_interactive_profile(profiles: list[Any]) -> str:
    sys.stderr.write("Available Chrome profiles:\n")
    for idx, prof in enumerate(profiles, start=1):
        marker = " (last used)" if prof.last_used else ""
        sys.stderr.write(
            f"  [{idx}] {prof.profile_identifier}: {prof.display_name}{marker}\n"
        )
    sys.stderr.write("Select profile index or name [1]: ")
    sys.stderr.flush()
    raw = sys.stdin.readline().strip() or "1"
    if raw.isdigit():
        i = int(raw)
        if 1 <= i <= len(profiles):
            return profiles[i - 1].profile_identifier
    return raw


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="import_chrome_to_container.py",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_disc = sub.add_parser(
        "discover", help="List macOS Google Chrome profiles (read-only, no Keychain)"
    )
    p_disc.add_argument(
        "--chrome-user-data-dir",
        type=Path,
        help="Override Google Chrome User Data path",
    )
    p_disc.add_argument("--json", action="store_true", help="Emit JSON output")

    p_exp = sub.add_parser(
        "export", help="Export one Chrome profile into a container environment"
    )
    p_exp.add_argument(
        "--chrome-user-data-dir",
        type=Path,
        help="Override Google Chrome User Data path",
    )
    p_exp.add_argument(
        "--profile",
        dest="profile_selector",
        help="Chrome profile directory or display name",
    )
    p_exp.add_argument(
        "--interactive", action="store_true", help="Prompt for profile selection on TTY"
    )
    p_exp.add_argument(
        "--types",
        nargs="+",
        choices=EXPORTABLE_TYPES,
        help="Data types (default: cookies local_storage indexed_db bookmarks preferences)",
    )
    p_exp.add_argument(
        "--include-history", action="store_true", help="Include Chrome history URLs"
    )
    p_exp.add_argument(
        "--include-passwords",
        action="store_true",
        help="Include saved passwords (requires --confirm-passwords)",
    )
    p_exp.add_argument("--no-cookies", action="store_true")
    p_exp.add_argument("--no-local-storage", action="store_true")
    p_exp.add_argument("--no-indexed-db", action="store_true")
    p_exp.add_argument("--no-bookmarks", action="store_true")
    p_exp.add_argument("--no-preferences", action="store_true")
    p_exp.add_argument(
        "--confirm-keychain",
        action="store_true",
        help="Explicitly confirm reading the macOS Keychain (cookies/passwords)",
    )
    p_exp.add_argument(
        "--confirm-passwords",
        action="store_true",
        help="Separate confirmation for exporting saved passwords",
    )
    p_exp.add_argument(
        "--target",
        choices=("existing", "new"),
        default="existing",
        help="existing=write into one stopped environment; new=create one",
    )
    p_exp.add_argument(
        "--env",
        dest="env_selector",
        help="Target environment name or prf_ id (--target existing)",
    )
    p_exp.add_argument("--name", help="New environment name (--target new)")
    p_exp.add_argument("--group-id")
    p_exp.add_argument("--proxy-id")
    p_exp.add_argument(
        "--direct-egress-confirmed",
        action="store_true",
        help="Confirm the new environment may use direct egress",
    )
    p_exp.add_argument(
        "--platform", default="macos", help="Fingerprint platform for a new environment"
    )
    p_exp.add_argument("--font-set-id", help="Sealed font set id for a new environment")
    p_exp.add_argument(
        "--binding-policy",
        choices=sorted(BINDING_POLICIES),
        default=BINDING_POLICY_REJECT,
    )
    p_exp.add_argument("--idempotency-key")
    p_exp.add_argument(
        "--control-url", default=DEFAULT_CONTROL_URL, help="Loopback control plane URL"
    )
    p_exp.add_argument(
        "--import-url", default=DEFAULT_IMPORT_URL, help="Loopback import endpoint URL"
    )
    p_exp.add_argument(
        "--password-file",
        type=Path,
        help="Admin password file (default: repo config/deploy/secrets/admin_password)",
    )
    p_exp.add_argument(
        "--import-token-file",
        type=Path,
        help="Single-use cimp_ import token file (skips password login on submit)",
    )
    p_exp.add_argument(
        "--dry-run",
        action="store_true",
        help="Snapshot/extract/validate only; do not submit",
    )
    p_exp.add_argument(
        "--no-wait",
        action="store_true",
        help="Do not wait for the import job to reach a terminal state",
    )
    p_exp.add_argument(
        "--wait-timeout",
        type=float,
        default=600.0,
        help="Seconds to wait for job completion (default 600)",
    )
    return parser


def _handle_discover(args: argparse.Namespace) -> int:
    try:
        profiles = discover_chrome_profiles(getattr(args, "chrome_user_data_dir", None))
    except ChromeSnapshotError as exc:
        return _emit_error(exc.reason, str(exc))
    if getattr(args, "json", False):
        sys.stdout.write(
            json.dumps(
                {"profiles": [p.to_dict() for p in profiles]},
                ensure_ascii=False,
                indent=2,
            )
            + "\n"
        )
    else:
        for p in profiles:
            sys.stdout.write(
                f"{p.profile_identifier}\t{p.display_name}\t{p.chrome_version}\n"
            )
    return 0


def _handle_export(args: argparse.Namespace) -> int:
    selected_types = resolve_selected_types(args)
    validate_combinations(args, selected_types)

    selector = getattr(args, "profile_selector", None)
    if not selector and getattr(args, "interactive", False) and sys.stdin.isatty():
        profiles = discover_chrome_profiles(getattr(args, "chrome_user_data_dir", None))
        selector = _prompt_interactive_profile(profiles)
    if not selector:
        raise ScriptError(
            "--profile is required (see: discover), or pass --interactive on a TTY",
            reason="invalid_args",
        )

    password_file = _default_password_file(getattr(args, "password_file", None))
    session: dict[str, Any] | None = None
    profile_id: str | None = None
    token_file = getattr(args, "import_token_file", None)

    if args.target == "existing":
        env_selector = str(args.env_selector)
        if env_selector.startswith("prf_") and token_file is not None:
            profile_id = env_selector
        else:
            session = _login(args.control_url, password_file)
            profile_id = resolve_existing_target(session, env_selector)["profile_id"]

    options = ExportOptions(
        user_data_dir=getattr(args, "chrome_user_data_dir", None),
        profile_selector=selector,
        selected_types=selected_types,
        target=args.target,
        profile_id=profile_id,
        name=getattr(args, "name", None),
        group_id=getattr(args, "group_id", None),
        proxy_id=getattr(args, "proxy_id", None),
        direct_egress_confirmed=bool(args.direct_egress_confirmed),
        platform=args.platform,
        font_set_id=getattr(args, "font_set_id", None),
        binding_policy=args.binding_policy,
        idempotency_key=getattr(args, "idempotency_key", None),
        confirm_keychain=bool(args.confirm_keychain),
        confirm_passwords=bool(args.confirm_passwords),
        interactive=bool(args.interactive),
        import_url=args.import_url,
        control_url=args.control_url,
        import_token_file=token_file,
        password_file=password_file,
        submit=not bool(args.dry_run),
    )
    result = run_export(options)

    if result.get("submitted") and not args.no_wait:
        job_id = _find_job_id(result.get("response"))
        if job_id:
            if session is None and password_file is not None:
                try:
                    session = _login(args.control_url, password_file)
                except ScriptError:
                    session = None
            if session is not None:
                final = wait_for_job(
                    session, job_id, timeout_seconds=float(args.wait_timeout)
                )
                result["job_id"] = job_id
                result["job_final"] = final
                if final.get("_wait") == "timeout":
                    result["job_wait"] = "timeout"
                elif _find_status(final) == ImportJobStatus.FAILED:
                    result["submitted"] = False
            else:
                result["job_id"] = job_id
                result["job_wait"] = "skipped_no_session"

    sys.stdout.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    return 0 if (args.dry_run or result.get("submitted")) else 1


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "discover":
            return _handle_discover(args)
        return _handle_export(args)
    except ScriptError as exc:
        return _emit_error(exc.reason, str(exc))
    except (ChromeSnapshotError, ExporterError) as exc:
        return _emit_error(exc.reason, str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
