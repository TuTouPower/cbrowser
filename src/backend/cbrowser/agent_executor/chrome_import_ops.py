"""Unified host Chrome import orchestration shared by ``cbrowser-agent`` and CLI wrappers.

Handles pre-flight combination validation (before Keychain or snapshot access),
loopback URL validation, target resolution by ``#N`` / ``prf_`` / unique name
with stopped-state precheck via ``ControlPlaneClient``, ``ExportOptions`` construction,
session reuse on bundle upload, and terminal job polling.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.parse
from pathlib import Path
from typing import Any, Callable

import httpx

from cbrowser.chrome_exporter import (
    DEFAULT_CONTROL_URL,
    DEFAULT_IMPORT_URL,
    ExporterError,
    ExportOptions,
    prompt_interactive_profile,
    resolve_selected_types,
    run_export,
)
from cbrowser.chrome_host_snapshot import ChromeSnapshotError, discover_chrome_profiles
from cbrowser.next_core.chrome_import_bundle import (
    TYPE_COOKIES,
    TYPE_PASSWORDS,
    ImportJobStatus,
)

from .control_client import (
    ControlApiError,
    ControlPlaneClient,
    _load_cached_session,
    default_admin_session_cache_path,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
_REL_PASSWORD_FILE = Path("config") / "deploy" / "secrets" / "admin_password"
DEFAULT_PASSWORD_FILE = REPO_ROOT / _REL_PASSWORD_FILE
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


class ImportCliError(Exception):
    """Sanitized CLI error carrying a stable machine-readable reason code."""

    def __init__(self, message: str, *, reason: str) -> None:
        super().__init__(message)
        self.reason = reason


def validate_loopback_url(url: str) -> urllib.parse.SplitResult:
    parsed = urllib.parse.urlsplit(url)
    host = (parsed.hostname or "").strip().lower()
    if parsed.scheme not in {"http", "https"} or host not in _LOOPBACK_HOSTS or not parsed.port:
        raise ImportCliError(
            "control/import URL must target loopback http(s)://<loopback>:<port>/...",
            reason="invalid_source",
        )
    return parsed


def default_password_file(explicit: Path | None) -> Path | None:
    if explicit is not None:
        return explicit
    env_file = os.environ.get("CBROWSER_ADMIN_PASSWORD_FILE", "").strip()
    if env_file and Path(env_file).is_file():
        return Path(env_file)
    for cand in (Path.cwd() / _REL_PASSWORD_FILE, DEFAULT_PASSWORD_FILE):
        if cand.is_file():
            return cand
    return None


def resolve_effective_target(args: Any) -> str:
    explicit = getattr(args, "target", None)
    if explicit in {"existing", "new"}:
        return str(explicit)
    if getattr(args, "env_selector", None) or getattr(args, "profile_id", None):
        return "existing"
    return "new"


def resolve_effective_control_url(args: Any) -> str:
    raw = (
        getattr(args, "base_url", None)
        or getattr(args, "control_url", None)
        or os.environ.get("CBROWSER_BASE_URL")
        or DEFAULT_CONTROL_URL
    )
    return str(raw).strip().rstrip("/")


def validate_combinations(args: Any, selected_types: tuple[str, ...]) -> None:
    """Fail fast locally before any profile snapshot, control-plane call, or Keychain access."""
    if TYPE_COOKIES in selected_types and not getattr(args, "confirm_keychain", False):
        raise ImportCliError(
            "cookies will be exported but Keychain access is not confirmed; "
            "pass --confirm-keychain or --no-cookies",
            reason="invalid_args",
        )
    if TYPE_PASSWORDS in selected_types and not getattr(args, "confirm_passwords", False):
        raise ImportCliError(
            "passwords will be exported but not separately confirmed; "
            "pass --confirm-passwords (with --include-passwords) or drop passwords",
            reason="invalid_args",
        )
    target = resolve_effective_target(args)
    if target == "existing" and not (getattr(args, "env_selector", None) or getattr(args, "profile_id", None)):
        raise ImportCliError(
            "--env (or --profile-id) is required when --target existing",
            reason="invalid_args",
        )
    if target == "new" and not getattr(args, "proxy_id", None) and not getattr(args, "direct_egress_confirmed", False):
        raise ImportCliError(
            "new environment requires --direct-egress-confirmed or --proxy-id",
            reason="invalid_args",
        )


def _match_profile_candidates(items: list[dict[str, Any]], raw: str) -> list[dict[str, Any]]:
    by_id = [p for p in items if str(p.get("id") or p.get("profile_id") or "") == raw]
    if by_id:
        return by_id
    num_str = raw[1:] if raw.startswith("#") else ""
    if num_str.isdigit():
        num = int(num_str)
        return [p for p in items if p.get("display_number") == num]
    return [p for p in items if str(p.get("name") or "") == raw]


def resolve_stopped_profile_from_items(items: list[dict[str, Any]], env_selector: str) -> dict[str, Any]:
    """Match an environment by exact ``prf_`` id, ``#<display_number>``, or unique display name."""
    raw = env_selector.strip()
    matches = _match_profile_candidates(items, raw)
    if not matches:
        raise ImportCliError(f"environment not found: {env_selector}", reason="target_not_found")
    if len(matches) > 1:
        listing = ", ".join(str(p.get("id") or p.get("profile_id")) for p in matches)
        raise ImportCliError(
            f"ambiguous environment name: {env_selector} ({listing}); pass the prf_ id",
            reason="ambiguous_target",
        )
    target = dict(matches[0])
    observed = target.get("observed_state")
    if observed is not None and str(observed) != "stopped":
        raise ImportCliError(
            f"target environment must be stopped before import (observed_state={observed})",
            reason="target_not_stopped",
        )
    target["profile_id"] = str(target.get("profile_id") or target.get("id"))
    return target


def find_job_id(payload: Any) -> str | None:
    if isinstance(payload, dict):
        if payload.get("job_id"):
            return str(payload["job_id"])
        for v in payload.values():
            found = find_job_id(v)
            if found:
                return found
    elif isinstance(payload, list):
        for v in payload:
            found = find_job_id(v)
            if found:
                return found
    return None


def find_status(payload: Any) -> str | None:
    return str(payload["status"]) if isinstance(payload, dict) and payload.get("status") else None


_CONTROL_ERROR_REASONS = {
    "not_found": "target_not_found",
    "ambiguous_profile_name": "ambiguous_target",
    "target_not_stopped": "target_not_stopped",
    "auth_required": "key_denied",
    "password_file_not_found": "key_denied",
    "unauthorized": "key_denied",
    "invalid_credentials": "key_denied",
    "connection_failed": "invalid_source",
    "invalid_base_url": "invalid_source",
}


def _translate_control_error(exc: ControlApiError) -> ImportCliError:
    return ImportCliError(str(exc), reason=_CONTROL_ERROR_REASONS.get(exc.error_code, "invalid_source"))


def _can_authenticate(
    password_file: Path | None,
    control_url: str,
    session_cache_path: Path | None,
) -> bool:
    if (
        password_file is not None
        or os.environ.get("CBROWSER_ADMIN_PASSWORD_FILE", "").strip()
        or os.environ.get("CBROWSER_PASSWORD", "").strip()
    ):
        return True
    cache = session_cache_path or default_admin_session_cache_path()
    return _load_cached_session(cache, control_url) is not None


def _resolve_chrome_selector(
    args: argparse.Namespace,
    discover_fn: Callable[[Path | None], list[Any]],
) -> str:
    selector = getattr(args, "profile_selector", None)
    if not selector and getattr(args, "interactive", False) and sys.stdin.isatty():
        profiles = discover_fn(getattr(args, "chrome_user_data_dir", None))
        selector = prompt_interactive_profile(profiles)
    if not selector:
        raise ImportCliError(
            "--profile is required (see: discover), or pass --interactive on a TTY",
            reason="invalid_args",
        )
    return str(selector)


async def _prepare_export_auth_and_target(
    args: argparse.Namespace,
    *,
    target: str,
    control_url: str,
    password_file: Path | None,
    submit: bool,
    transport: httpx.AsyncBaseTransport | None,
    session_cache_path: Path | None,
    legacy_login_fn: Callable[[str, Path | None], dict[str, Any]] | None,
    legacy_resolve_target_fn: Callable[[dict[str, Any], str], dict[str, Any]] | None,
) -> tuple[str | None, tuple[str, str, str] | None, ControlPlaneClient | None, dict[str, Any] | None]:
    token_file = getattr(args, "import_token_file", None)
    if legacy_login_fn is not None or legacy_resolve_target_fn is not None:
        session: dict[str, Any] | None = None
        profile_id: str | None = None
        if target == "existing":
            env_sel = str(getattr(args, "env_selector", None) or getattr(args, "profile_id", None))
            if env_sel.startswith("prf_") and token_file is not None:
                profile_id = env_sel
            else:
                if legacy_login_fn is None or legacy_resolve_target_fn is None:
                    raise ImportCliError("missing legacy login/target hook", reason="invalid_source")
                session = legacy_login_fn(control_url, password_file)
                profile_id = str(legacy_resolve_target_fn(session, env_sel)["profile_id"])
        return profile_id, None, None, session

    client = ControlPlaneClient(
        base_url=control_url,
        password_file=password_file,
        session_cache_path=session_cache_path,
        transport=transport,
    )
    session_hdrs: tuple[str, str, str] | None = None
    profile_id = None
    try:
        if target == "existing":
            env_sel = str(getattr(args, "env_selector", None) or getattr(args, "profile_id", None))
            if env_sel.startswith("prf_") and token_file is not None:
                return env_sel, None, None, None
            resolved = await client.resolve_stopped_profile(env_sel)
            profile_id = str(resolved["profile_id"])
            session_hdrs = await client.session_headers() if token_file is None else None
            return profile_id, session_hdrs, client, None
        if token_file is None and submit and _can_authenticate(password_file, control_url, session_cache_path):
            session_hdrs = await client.session_headers()
            return None, session_hdrs, client, None
    except ControlApiError as exc:
        raise _translate_control_error(exc) from exc
    return None, None, None, None


async def _await_import_job_result(
    result: dict[str, Any],
    args: argparse.Namespace,
    *,
    control_url: str,
    password_file: Path | None,
    client: ControlPlaneClient | None,
    legacy_session: dict[str, Any] | None,
    legacy_login_fn: Callable[[str, Path | None], dict[str, Any]] | None,
    legacy_wait_fn: Callable[..., dict[str, Any]] | None,
    transport: httpx.AsyncBaseTransport | None,
    session_cache_path: Path | None,
) -> None:
    job_id = find_job_id(result.get("response"))
    if not job_id:
        return
    timeout_s = float(getattr(args, "wait_timeout", 600.0))
    if legacy_wait_fn is not None or legacy_login_fn is not None:
        if legacy_session is None and password_file is not None and legacy_login_fn is not None:
            try:
                legacy_session = legacy_login_fn(control_url, password_file)
            except Exception:
                legacy_session = None
        if legacy_session is None or legacy_wait_fn is None:
            result["job_id"] = job_id
            result["job_wait"] = "skipped_no_session"
            return
        final = legacy_wait_fn(legacy_session, job_id, timeout_seconds=timeout_s)
    else:
        if client is None and _can_authenticate(password_file, control_url, session_cache_path):
            client = ControlPlaneClient(
                base_url=control_url,
                password_file=password_file,
                session_cache_path=session_cache_path,
                transport=transport,
            )
        if client is None:
            result["job_id"] = job_id
            result["job_wait"] = "skipped_no_session"
            return
        try:
            final = await client.wait_for_import_job(job_id, timeout_seconds=timeout_s)
        except ControlApiError:
            result["job_id"] = job_id
            result["job_wait"] = "skipped_no_session"
            return

    result["job_id"] = job_id
    result["job_final"] = final
    if final.get("_wait") == "timeout":
        result["job_wait"] = "timeout"
    elif find_status(final) in {ImportJobStatus.FAILED, ImportJobStatus.CANCELLED}:
        result["submitted"] = False


async def execute_chrome_import_command(
    args: argparse.Namespace,
    *,
    discover_fn: Callable[[Path | None], list[Any]] = discover_chrome_profiles,
    resolve_types_fn: Callable[[argparse.Namespace], tuple[str, ...]] = resolve_selected_types,
    validate_fn: Callable[[Any, tuple[str, ...]], None] = validate_combinations,
    run_export_fn: Callable[..., dict[str, Any]] = run_export,
    transport: httpx.AsyncBaseTransport | None = None,
    session_cache_path: Path | None = None,
    keychain_provider: Any = None,
    prompt_confirm: Callable[[str], bool] | None = None,
    legacy_login_fn: Callable[[str, Path | None], dict[str, Any]] | None = None,
    legacy_resolve_target_fn: Callable[[dict[str, Any], str], dict[str, Any]] | None = None,
    legacy_wait_fn: Callable[..., dict[str, Any]] | None = None,
) -> int:
    """Execute unified ``chrome-import`` discover/export orchestration and write JSON/text to stdout."""
    cmd = getattr(args, "command", None)
    try:
        if cmd == "discover":
            profiles = discover_fn(getattr(args, "chrome_user_data_dir", None))
            if getattr(args, "json", False):
                sys.stdout.write(
                    json.dumps({"profiles": [p.to_dict() for p in profiles]}, ensure_ascii=False, indent=2) + "\n"
                )
            else:
                for p in profiles:
                    sys.stdout.write(f"{p.profile_identifier}\t{p.display_name}\t{p.chrome_version}\n")
            return 0
        if cmd != "export":
            return 2

        selected_types = resolve_types_fn(args)
        validate_fn(args, selected_types)
        control_url = resolve_effective_control_url(args)
        import_url = str(getattr(args, "import_url", None) or DEFAULT_IMPORT_URL)
        dry_run = bool(getattr(args, "dry_run", False)) or bool(getattr(args, "no_submit", False))
        submit = not dry_run
        validate_loopback_url(control_url)
        if submit:
            validate_loopback_url(import_url)

        selector = _resolve_chrome_selector(args, discover_fn)
        target = resolve_effective_target(args)
        password_file = default_password_file(getattr(args, "password_file", None))
        profile_id, session_hdrs, client, legacy_session = await _prepare_export_auth_and_target(
            args,
            target=target,
            control_url=control_url,
            password_file=password_file,
            submit=submit,
            transport=transport,
            session_cache_path=session_cache_path,
            legacy_login_fn=legacy_login_fn,
            legacy_resolve_target_fn=legacy_resolve_target_fn,
        )
        options = ExportOptions(
            user_data_dir=getattr(args, "chrome_user_data_dir", None),
            profile_selector=selector,
            selected_types=selected_types,
            target=target,
            profile_id=profile_id,
            name=getattr(args, "name", None),
            group_id=getattr(args, "group_id", None),
            proxy_id=getattr(args, "proxy_id", None),
            direct_egress_confirmed=bool(getattr(args, "direct_egress_confirmed", False)),
            platform=str(getattr(args, "platform", "macos") or "macos"),
            font_set_id=getattr(args, "font_set_id", None),
            binding_policy=str(getattr(args, "binding_policy", "reject")),
            idempotency_key=getattr(args, "idempotency_key", None),
            confirm_keychain=bool(getattr(args, "confirm_keychain", False)),
            confirm_passwords=bool(getattr(args, "confirm_passwords", False)),
            interactive=bool(getattr(args, "interactive", False)),
            import_url=import_url,
            control_url=control_url,
            import_token_file=getattr(args, "import_token_file", None),
            password_file=password_file,
            session_headers=session_hdrs,
            submit=submit,
        )
        result = (
            run_export_fn(options, keychain_provider=keychain_provider, prompt_confirm=prompt_confirm)
            if (keychain_provider is not None or prompt_confirm is not None)
            else run_export_fn(options)
        )
        should_wait = getattr(args, "wait_for_job", None) is not False and not bool(getattr(args, "no_wait", False))
        if result.get("submitted") and should_wait:
            await _await_import_job_result(
                result,
                args,
                control_url=control_url,
                password_file=password_file,
                client=client,
                legacy_session=legacy_session,
                legacy_login_fn=legacy_login_fn,
                legacy_wait_fn=legacy_wait_fn,
                transport=transport,
                session_cache_path=session_cache_path,
            )
        sys.stdout.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        return 0 if (dry_run or result.get("submitted")) else 1
    except (ImportCliError, ChromeSnapshotError, ExporterError) as exc:
        sys.stdout.write(json.dumps({"error": exc.reason, "detail": str(exc)}, ensure_ascii=False) + "\n")
        return 2
