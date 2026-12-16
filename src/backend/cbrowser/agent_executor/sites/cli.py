"""``cbrowser-agent site`` command dispatch (t0380).

Grammar::

    cbrowser-agent site list [--adapter-dir DIR]...
    cbrowser-agent site info <site> [--adapter-dir DIR]...
    cbrowser-agent site schema [site] [--adapter-dir DIR]...
    cbrowser-agent site <site> <action> --profile <selector> [params...]

``--profile`` is mandatory for every action and is never read from the
site config (AC-0002).  Unknown ``--name value`` tokens become action
params; ``--params '<json>'`` / ``--param k=v`` are also accepted.
All output is the standard ``{"ok": bool, ...}`` JSON envelope.
"""

from __future__ import annotations

import inspect
import json
import os
import sys
from pathlib import Path
from typing import Any, Callable

from cbrowser.agent_executor.control_client import (
    ControlApiError,
    ControlPlaneClient,
)
from cbrowser.redact import redact as _redact_text

from .errors import SiteError
from .registry import SiteRegistry, load_registry, validate_params
from .runtime import (
    EnvCredentialProvider,
    ProfileLock,
    SiteConfigStore,
    SiteContext,
    assert_confirmed,
    assert_network_policy,
    redact_sensitive_text,
    scrub_secrets,
)

_RESERVED_VALUE_FLAGS = {
    "--profile": "profile",
    "--adapter-dir": "adapter_dir",
    "--base-url": "base_url",
    "--token-file": "token_file",
    "--endpoint": "endpoint",
    "--runtime-instance": "runtime_instance",
    "--config": "config",
    "--site-config": "config",
    "--state-file": "state_file",
    "--lock-dir": "lock_dir",
    "--params": "params_json",
    "--params-file": "params_file",
}
_RESERVED_BOOL_FLAGS = {
    "--confirm": "confirm",
    "--publish": "publish",
    "--allow-network-policy-mismatch": "allow_network_policy_mismatch",
    "--skip-network-policy-check": "allow_network_policy_mismatch",
}
_FLOAT_FLAGS = {"--timeout", "--step-timeout"}


def _write_json(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")


def _seed_secrets() -> tuple[str, ...]:
    token = os.environ.get("CBROWSER_AGENT_TOKEN", "")
    return (token,) if token else ()


def _error_exit(exc: SiteError, secrets: tuple[str, ...] = ()) -> int:
    merged = tuple(dict.fromkeys((*_seed_secrets(), *secrets)))
    _write_json({"ok": False, "error": scrub_secrets(exc.to_dict(), merged)})
    return 1


def _coerce_value(raw: str) -> Any:
    lowered = raw.lower()
    if lowered in ("true", "false"):
        return lowered == "true"
    if lowered == "null":
        return None
    try:
        return int(raw)
    except ValueError:
        pass
    try:
        return float(raw)
    except ValueError:
        pass
    if raw[:1] in ("{", "["):
        try:
            return json.loads(raw)
        except ValueError:
            return raw
    return raw


def _parse_action_tokens(tokens: list[str]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Split reserved flags from free-form action params."""
    reserved: dict[str, Any] = {}
    params: dict[str, Any] = {}
    positionals: list[str] = []
    adapter_dirs: list[str] = []

    def add_param(key: str, value: Any) -> None:
        if key in params:
            existing = params[key]
            if isinstance(existing, list):
                existing.append(value)
            else:
                params[key] = [existing, value]
        else:
            params[key] = value

    index = 0
    while index < len(tokens):
        token = tokens[index]
        name, eq, inline = token.partition("=")
        if name in _RESERVED_VALUE_FLAGS and token.startswith("--"):
            dest = _RESERVED_VALUE_FLAGS[name]
            if eq:
                value: Any = inline
                index += 1
            elif index + 1 < len(tokens) and not tokens[index + 1].startswith("--"):
                value = tokens[index + 1]
                index += 2
            else:
                raise SiteError(
                    "invalid_params", f"flag {name} requires a value"
                )
            if dest == "adapter_dir":
                adapter_dirs.append(str(value))
            else:
                reserved[dest] = value
            continue
        if name in _FLOAT_FLAGS and token.startswith("--"):
            if eq:
                raw_value: Any = inline
                index += 1
            elif index + 1 < len(tokens) and not tokens[index + 1].startswith("--"):
                raw_value = tokens[index + 1]
                index += 2
            else:
                raise SiteError("invalid_params", f"flag {name} requires a value")
            try:
                reserved[name[2:].replace("-", "_")] = float(raw_value)
            except (TypeError, ValueError):
                reserved[name[2:].replace("-", "_")] = 30.0
            continue
        if token in _RESERVED_BOOL_FLAGS:
            dest = _RESERVED_BOOL_FLAGS[token]
            reserved[dest] = True
            index += 1
            continue
        if token == "--param":
            if index + 1 >= len(tokens):
                raise SiteError("invalid_params", "--param requires key=value")
            key, _, raw_value = tokens[index + 1].partition("=")
            add_param(key.replace("-", "_"), _coerce_value(raw_value))
            index += 2
            continue
        if token.startswith("--param="):
            key, _, raw_value = token.partition("=")[2].partition("=")
            add_param(key.replace("-", "_"), _coerce_value(raw_value))
            index += 1
            continue
        if token.startswith("--") and len(token) > 2:
            key = name[2:].replace("-", "_")
            if eq:
                add_param(key, _coerce_value(inline))
                index += 1
            elif index + 1 < len(tokens) and not tokens[index + 1].startswith("--"):
                add_param(key, _coerce_value(tokens[index + 1]))
                index += 2
            else:
                add_param(key, True)
                index += 1
            continue
        positionals.append(token)
        index += 1

    params_json = reserved.pop("params_json", None)
    if params_json:
        try:
            decoded = json.loads(params_json)
        except ValueError as exc:
            raise SiteError("invalid_params", f"--params is not JSON: {exc}") from None
        if not isinstance(decoded, dict):
            raise SiteError("invalid_params", "--params must be a JSON object")
        params = {**decoded, **params}
    params_file = reserved.pop("params_file", None)
    if params_file:
        try:
            decoded_file = json.loads(Path(params_file).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise SiteError(
                "invalid_params", f"cannot read --params-file: {exc}"
            ) from None
        if not isinstance(decoded_file, dict):
            raise SiteError("invalid_params", "--params-file must hold a JSON object")
        params = {**decoded_file, **params}
    if positionals:
        params.setdefault("_args", positionals)
        params.setdefault("args", positionals)
    reserved["adapter_dirs"] = adapter_dirs
    return reserved, params


def _extract_leading_adapter_dirs(tokens: list[str]) -> tuple[list[str], list[str]]:
    dirs: list[str] = []
    rest: list[str] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token == "--adapter-dir" and index + 1 < len(tokens):
            dirs.append(tokens[index + 1])
            index += 2
            continue
        if token.startswith("--adapter-dir="):
            dirs.append(token.partition("=")[2])
            index += 1
            continue
        rest = tokens[index:]
        break
    return dirs, rest


async def _invoke_handler(handler: Any, ctx: SiteContext, params: dict[str, Any]) -> Any:
    result = handler(ctx, params)
    if inspect.isawaitable(result):
        result = await result
    return result


async def _dispatch_action_handler(
    adapter: Any, action_name: str, action_def: Any, ctx: SiteContext, params: dict
) -> Any:
    if action_def is not None and action_def.handler is not None:
        return await _invoke_handler(action_def.handler, ctx, params)
    if adapter.handler is not None:
        result = adapter.handler(ctx, action_name, params)
        if inspect.isawaitable(result):
            result = await result
        return result
    raise SiteError(
        "invalid_params",
        f"site {adapter.name!r} action {action_name!r} has no handler",
        details={"site": adapter.name, "action": action_name},
    )


# Session/control factories are injectable for unit tests (fake CDP).
SessionFactory = Callable[..., Any]
ControlFactory = Callable[..., Any]


async def run_site_command(
    argv: list[str],
    *,
    session_factory: SessionFactory | None = None,
    control_factory: ControlFactory | None = None,
    registry_factory: Callable[[list[str]], SiteRegistry] | None = None,
) -> int:
    """Execute ``cbrowser-agent site ...`` (argv *after* the ``site`` token)."""
    try:
        return await _run_site_command(
            argv,
            session_factory=session_factory,
            control_factory=control_factory,
            registry_factory=registry_factory,
        )
    except SiteError as exc:
        return _error_exit(exc)
    except Exception as exc:  # noqa: BLE001 - top-level envelope guarantee (f0010)
        return _error_exit(
            SiteError(
                "internal_error",
                redact_sensitive_text(str(exc), _seed_secrets()),
            )
        )


def _load(argv_dirs: list[str], registry_factory: Any) -> SiteRegistry:
    if registry_factory is not None:
        return registry_factory(list(argv_dirs))
    return load_registry([Path(d) for d in argv_dirs])


async def _run_site_command(
    argv: list[str],
    *,
    session_factory: SessionFactory | None,
    control_factory: ControlFactory | None,
    registry_factory: Callable[[list[str]], SiteRegistry] | None,
) -> int:
    leading_dirs, tokens = _extract_leading_adapter_dirs(list(argv))
    if not tokens:
        raise SiteError(
            "invalid_params",
            "usage: cbrowser-agent site list|info <site>|schema [site]|<site> <action> --profile <selector>",
        )
    command = tokens[0]

    if command in ("list", "info", "schema"):
        reserved, params = _parse_action_tokens(tokens[1:])
        # --adapter-dir may also appear after the subcommand/argument.
        dirs = leading_dirs + list(reserved.get("adapter_dirs", []))
        registry = _load(dirs, registry_factory)
        if command == "list":
            _write_json(
                scrub_secrets(
                    {"ok": True, "data": {"sites": [a.to_dict() for a in registry.adapters()]}}
                )
            )
            return 0
        subject = params.get("_args", [None])[0] if params.get("_args") else None
        if command == "info":
            if not subject:
                raise SiteError("invalid_params", "site info requires a site name")
            _write_json(
                scrub_secrets({"ok": True, "data": registry.require(str(subject)).to_dict()})
            )
            return 0
        # schema
        if subject:
            _write_json(
                scrub_secrets({"ok": True, "data": registry.require(str(subject)).to_dict()})
            )
        else:
            _write_json(
                scrub_secrets(
                    {
                        "ok": True,
                        "data": {
                            "sites": [a.to_dict() for a in registry.adapters()],
                            "schema_version": 1,
                        },
                    }
                )
            )
        return 0

    # site <site> <action> ...
    if len(tokens) < 2 or tokens[1].startswith("--"):
        raise SiteError("invalid_params", "usage: site <site> <action> --profile <selector>")
    site_name, action_name = tokens[0], tokens[1]
    reserved, params = _parse_action_tokens(tokens[2:])
    dirs = leading_dirs + list(reserved.pop("adapter_dirs", []))
    registry = _load(dirs, registry_factory)
    adapter = registry.require(site_name)
    action_def = adapter.action(action_name)
    if action_def is None:
        raise SiteError(
            "action_not_found",
            f"site {adapter.name!r} has no action {action_name!r}",
            details={
                "site": adapter.name,
                "action": action_name,
                "available": [a.name for a in adapter.actions],
            },
        )

    profile_selector = reserved.get("profile") or params.get("profile")
    if not profile_selector:
        raise SiteError(
            "profile_required",
            "site actions require an explicit --profile <selector>; "
            "the profile is never read from config or guessed",
            details={"site": adapter.name, "action": action_name},
        )
    # The profile selector is a routing key, never an action param/config value.
    params.pop("profile", None)

    confirm = bool(reserved.get("confirm") or params.get("confirm"))
    publish = bool(reserved.get("publish") or params.get("publish"))
    assert_confirmed(action_def, confirm=confirm, publish=publish)
    validate_params(action_def, params)

    config = SiteConfigStore(reserved.get("config")) if reserved.get("config") else SiteConfigStore()
    base_url = reserved.get("base_url") or os.environ.get("CBROWSER_BASE_URL")
    if not base_url:
        from cbrowser.agent_executor.control_client import DEFAULT_BASE_URL

        base_url = DEFAULT_BASE_URL

    allow_mismatch = bool(reserved.get("allow_network_policy_mismatch"))
    step_timeout = float(reserved.get("step_timeout", 30.0))

    ctl: Any = None

    def _control() -> Any:
        nonlocal ctl
        if ctl is None:
            if control_factory is not None:
                ctl = control_factory(base_url=base_url)
            else:
                ctl = ControlPlaneClient(base_url=base_url, timeout=step_timeout)
        return ctl

    endpoint = reserved.get("endpoint")
    runtime_instance = reserved.get("runtime_instance")
    profile_id = str(profile_selector)
    direct_mode = bool(endpoint and runtime_instance)

    lock: ProfileLock | None = None
    session = None
    ctx: SiteContext | None = None
    try:
        # Resolve the canonical profile and run the network-policy
        # precheck before any lock/session work, on every production
        # path (t0380 code review f0002/f0005): --endpoint/--runtime-instance
        # and the mismatch override never skip resolution, and the lock
        # is always keyed by the resolved profile_id, never the raw
        # selector.  Only the explicit mismatch switch relaxes the
        # policy assertion itself.
        try:
            profile_detail = await _control().get_profile(str(profile_selector))
        except SiteError:
            raise
        except Exception as exc:  # noqa: BLE001 - surfaced structurally
            raise SiteError(
                "connection_failed",
                "cannot verify profile/network policy: "
                + redact_sensitive_text(str(exc), _seed_secrets()),
                details={"site": adapter.name},
            ) from None
        if isinstance(profile_detail, dict):
            profile_id = str(
                profile_detail.get("profile_id")
                or profile_detail.get("id")
                or profile_selector
            )
        if not allow_mismatch:
            assert_network_policy(adapter.network_policy, profile_detail or {})
        concurrent_sessions = bool((adapter.extra or {}).get("concurrent_sessions"))
        lock = ProfileLock(
            profile_id,
            reserved.get("lock_dir"),
            shared=concurrent_sessions,
        )
        lock.acquire()

        session, profile_id, runtime_instance = await _build_session(
            reserved=reserved,
            profile_selector=str(profile_selector),
            profile_id=profile_id,
            endpoint=endpoint,
            runtime_instance=runtime_instance,
            base_url=base_url,
            step_timeout=step_timeout,
            control=_control() if not direct_mode else None,
            control_factory=control_factory,
            session_factory=session_factory,
        )
        ctx = SiteContext(
            session=session,
            adapter=adapter,
            action=action_def,
            profile_selector=str(profile_selector),
            profile_id=profile_id,
            runtime_instance_id=str(runtime_instance or ""),
            base_url=base_url,
            params=params,
            confirm=confirm,
            publish=publish,
            config=config,
            credential_provider=EnvCredentialProvider(),
            control_client=_control(),
            lock_dir=reserved.get("lock_dir"),
            concurrent_sessions=concurrent_sessions,
        )
        if concurrent_sessions:
            async def _flush_concurrent_state() -> None:
                await _save_session_state(
                    session,
                    reserved,
                    profile_id,
                    runtime_instance,
                    merge=True,
                    ctx=ctx,
                )

            ctx.on_ui_unlock = _flush_concurrent_state
        for secret in _seed_secrets():
            ctx.register_secret(secret)
        try:
            data = await _dispatch_action_handler(adapter, action_name, action_def, ctx, params)
        except SiteError:
            raise
        except Exception as exc:  # noqa: BLE001 - structured failure envelope
            raise SiteError(
                "cdp_error" if _looks_like_cdp_error(exc) else "internal_error",
                redact_sensitive_text(str(exc), ctx.secrets),
                details={"site": adapter.name, "action": action_name},
            ) from None
        payload = {
            "ok": True,
            "data": scrub_secrets(data if data is not None else {}, ctx.secrets),
        }
        try:
            encoded = json.dumps(payload, ensure_ascii=False)
        except (TypeError, ValueError) as exc:
            raise SiteError(
                "internal_error",
                f"handler returned a non-JSON-serializable result: {exc}",
                details={"site": adapter.name, "action": action_name},
            ) from None
        sys.stdout.write(encoded + "\n")
        return 0
    except SiteError as exc:
        # Best-effort managed-page cleanup on failure (mirrors `run` mode),
        # skipped for concurrent-session adapters so one worker's failure or
        # timeout never closes tabs still streaming in sibling processes.
        if session is not None and not (ctx is not None and ctx.concurrent_sessions):
            try:
                await session.cleanup()
            except Exception:  # noqa: BLE001 - cleanup is best-effort
                pass
        return _error_exit(exc, ctx.secrets if ctx is not None else ())
    finally:
        if session is not None:
            try:
                await _save_session_state(
                    session,
                    reserved,
                    profile_id,
                    runtime_instance,
                    merge=bool(ctx is not None and ctx.concurrent_sessions),
                    ctx=ctx,
                )
            except Exception:  # noqa: BLE001 - state loss must not mask outcome
                pass
            try:
                await session.close()
            except Exception:  # noqa: BLE001 - close is best-effort here
                pass
        if lock is not None:
            lock.release()


def _looks_like_cdp_error(exc: Exception) -> bool:
    return exc.__class__.__name__ in ("CdpError", "CdpTimeoutError", "SessionError")


async def _build_session(
    *,
    reserved: dict[str, Any],
    profile_selector: str,
    profile_id: str,
    endpoint: str | None,
    runtime_instance: str | None,
    base_url: str,
    step_timeout: float,
    control: Any,
    control_factory: SessionFactory | None,
    session_factory: SessionFactory | None,
) -> tuple[Any, str, str | None]:
    """Create (or fake-inject) the ExecutorSession for one site action."""
    if session_factory is not None:
        session = session_factory(
            endpoint=endpoint,
            profile_id=profile_id,
            runtime_instance_id=runtime_instance,
            profile_selector=profile_selector,
        )
        if inspect.isawaitable(session):
            session = await session
        return session, profile_id, runtime_instance

    from cbrowser.agent_executor.cli import load_token
    from cbrowser.agent_executor.session import ExecutorSession
    from cbrowser.agent_executor.state import (
        bound_active_target,
        bound_state,
        decode_ledger,
        decode_snapshots,
        default_state_path,
        load_state,
    )

    class _TokenArgs:
        token_file = reserved.get("token_file")

    try:
        token = load_token(_TokenArgs(), allow_default_file=True)  # type: ignore[arg-type]
    except SystemExit as exc:  # load_token exits with a plaintext stderr message
        raise SiteError(
            "missing_token",
            redact_sensitive_text(str(exc), _seed_secrets()),
        ) from None
    except OSError as exc:  # e.g. --token-file does not exist (f0011)
        raise SiteError(
            "missing_token",
            "cannot read token file: "
            + redact_sensitive_text(str(exc), _seed_secrets()),
        ) from None
    if not endpoint or not runtime_instance:
        ctl = control
        if ctl is None:
            ctl = (
                control_factory(base_url=base_url)
                if control_factory is not None
                else ControlPlaneClient(base_url=base_url, timeout=step_timeout)
            )
        try:
            prepared = await ctl.prepare_automation_session(profile_selector, token)
        except ControlApiError as exc:
            code = "control_revoked" if exc.status_code == 403 else "connection_failed"
            raise SiteError(code, _redact_text(f"{exc.error_code}: {exc}")) from None
        profile_id = str(prepared.get("profile_id") or profile_id)
        endpoint = endpoint or str(prepared.get("endpoint", ""))
        runtime_instance = runtime_instance or str(
            prepared.get("runtime_instance_id", "")
        )
    state_path = (
        Path(reserved["state_file"])
        if reserved.get("state_file")
        else default_state_path(profile_id, str(runtime_instance))
    )
    state = load_state(state_path)
    snapshots_raw, ledger_raw = bound_state(
        state, profile_id=profile_id, runtime_instance_id=str(runtime_instance)
    )
    active_tid = bound_active_target(
        state, profile_id=profile_id, runtime_instance_id=str(runtime_instance)
    )
    session = ExecutorSession(
        endpoint=str(endpoint),
        token=token,
        profile_id=profile_id,
        runtime_instance_id=str(runtime_instance),
        step_timeout=step_timeout,
        initial_snapshots=decode_snapshots(snapshots_raw),
        initial_ledger=decode_ledger(ledger_raw),
        initial_active_target=active_tid,
    )
    try:
        await session.start()
    except Exception as exc:  # noqa: BLE001 - stable session error code
        code = getattr(exc, "error_code", None) or "connection_failed"
        raise SiteError(str(code), _redact_text(str(exc))) from None
    return session, profile_id, runtime_instance


async def _save_session_state(
    session: Any,
    reserved: dict[str, Any],
    profile_id: str,
    runtime_instance: str | None,
    *,
    merge: bool = False,
    ctx: SiteContext | None = None,
) -> None:
    export = getattr(session, "export_state", None)
    if export is None or not runtime_instance:
        return
    from cbrowser.agent_executor.state import (
        default_state_path,
        merge_save_state,
        save_state,
    )

    snapshots, ledger = export()
    state_path = (
        Path(reserved["state_file"])
        if reserved.get("state_file")
        else default_state_path(profile_id, str(runtime_instance))
    )
    if not merge:
        save_state(
            state_path,
            snapshots,
            ledger,
            profile_id=profile_id,
            runtime_instance_id=str(runtime_instance),
            active_target_id=getattr(session, "active_target_id", None),
        )
        return

    delta_fn = getattr(session, "export_target_deltas", None)
    if delta_fn is not None:
        touched_ids, closed_ids = delta_fn()
    else:
        touched_ids = set(ledger.keys())
        closed_ids = set()
    if ctx is not None and ctx.target_id and ctx.target_id not in closed_ids:
        touched_ids.add(ctx.target_id)
    live_ids: set[str] | None = None
    try:
        targets = await session.list_targets()
        if isinstance(targets, list):
            live_ids = {str(t.get("target_id") or "") for t in targets if t.get("target_id")}
    except Exception:  # noqa: BLE001 - best-effort live prune
        live_ids = None
    merge_save_state(
        state_path,
        snapshots,
        ledger,
        profile_id=profile_id,
        runtime_instance_id=str(runtime_instance),
        active_target_id=getattr(session, "active_target_id", None),
        update_active_target=not bool(ctx is not None and ctx.pinned_target),
        touched_target_ids=touched_ids,
        live_target_ids=live_ids,
        closed_target_ids=closed_ids,
    )
