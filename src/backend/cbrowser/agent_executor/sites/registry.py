"""Typed site-adapter registry and auto-discovery (t0380).

An adapter declares its name, network policy and actions.  Each action
carries a security level (``read`` / ``draft`` / ``write`` / ``auth``),
an optional JSON-schema-like ``params_schema`` (``required`` + typed
``properties``), confirmation requirements, and an async handler with
signature ``handler(ctx, params)``.  An adapter-level ``handler``
fallback receives ``handler(ctx, action_name, params)``.

Built-in adapters live in :mod:`.builtins`.  External adapters are
Python modules under ``--adapter-dir`` / ``$CBROWSER_SITE_ADAPTER_DIR``
and override built-ins with the same name or alias (t0380 AC-0003).
A module may expose ``ADAPTER``, ``ADAPTERS``, ``create_adapter()``,
``create_adapters()`` or ``register(registry)``.
"""

from __future__ import annotations

import importlib.util
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .errors import SiteError, SiteLoadError

NETWORK_POLICIES = ("domestic_direct", "overseas_proxy")
SECURITY_LEVELS = ("read", "draft", "write", "auth")

ActionHandler = Callable[..., Any]


@dataclass(frozen=True)
class ActionDef:
    name: str
    level: str = "read"
    description: str = ""
    params_schema: dict[str, Any] | None = None
    requires_confirm: bool = False
    requires_publish: bool = False
    handler: ActionHandler | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "level": self.level,
            "security_level": self.level,
            "description": self.description,
            "requires_confirm": self.requires_confirm,
            "requires_publish": self.requires_publish,
            "params": self.params_schema or {},
            "params_schema": self.params_schema or {},
        }


@dataclass(frozen=True)
class SiteAdapter:
    name: str
    network_policy: str
    description: str = ""
    actions: tuple[ActionDef, ...] = ()
    aliases: tuple[str, ...] = ()
    base_url: str = ""
    handler: ActionHandler | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def action(self, name: str) -> ActionDef | None:
        for act in self.actions:
            if act.name == name:
                return act
        return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "aliases": list(self.aliases),
            "network_policy": self.network_policy,
            "description": self.description,
            "base_url": self.base_url,
            "actions": [a.to_dict() for a in self.actions],
            "commands": [a.name for a in self.actions],
        }


class SiteRegistry:
    """Name/alias indexed adapter registry with override semantics."""

    def __init__(self) -> None:
        self._by_key: dict[str, SiteAdapter] = {}

    def register(self, adapter: SiteAdapter, *, override: bool = False) -> SiteAdapter:
        if not isinstance(adapter, SiteAdapter):
            raise SiteLoadError(
                "adapter_load_failed",
                f"expected SiteAdapter, got {type(adapter).__name__}",
            )
        if adapter.network_policy not in NETWORK_POLICIES:
            raise SiteLoadError(
                "adapter_load_failed",
                f"adapter {adapter.name!r} has unknown network_policy "
                f"{adapter.network_policy!r} (expected one of {NETWORK_POLICIES})",
            )
        keys = (adapter.name, *adapter.aliases)
        for key in keys:
            existing = self._by_key.get(key)
            if existing is not None and existing is not adapter and not override:
                raise SiteLoadError(
                    "adapter_load_failed",
                    f"adapter name/alias {key!r} already registered by "
                    f"{existing.name!r}; refusing duplicate",
                )
            if existing is not None and override:
                self._remove(existing)
        for key in keys:
            self._by_key[key] = adapter
        return adapter

    def _remove(self, adapter: SiteAdapter) -> None:
        for key in (adapter.name, *adapter.aliases):
            if self._by_key.get(key) is adapter:
                del self._by_key[key]

    def get(self, name: str) -> SiteAdapter | None:
        return self._by_key.get(name)

    def require(self, name: str) -> SiteAdapter:
        adapter = self.get(name)
        if adapter is None:
            raise SiteError(
                "site_not_found",
                f"unknown site {name!r}; registered: {sorted(self.names())}",
                details={"site": name, "available": sorted(self.names())},
            )
        return adapter

    def names(self) -> list[str]:
        return sorted({a.name for a in self._by_key.values()})

    def adapters(self) -> list[SiteAdapter]:
        by_name = {a.name: a for a in self._by_key.values()}
        return [by_name[name] for name in sorted(by_name)]

    def __len__(self) -> int:
        return len(self.adapters())

    def __contains__(self, name: object) -> bool:
        return isinstance(name, str) and name in self._by_key


def env_adapter_dirs() -> list[Path]:
    raw = os.environ.get("CBROWSER_SITE_ADAPTER_DIR", "").strip()
    if not raw:
        return []
    return [Path(p) for p in raw.split(os.pathsep) if p]


def _load_module(path: Path) -> Any:
    module_name = f"cbrowser_site_ext_{path.stem}"
    # Disambiguate same-stem modules from different dirs.
    module_name += f"_{abs(hash(str(path.resolve()))) % 10**8}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise SiteLoadError(
            "adapter_load_failed", f"cannot load adapter module {path}"
        )
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception as exc:  # noqa: BLE001 - surfaced as structured load error
        raise SiteLoadError(
            "adapter_load_failed", f"adapter module {path.name} failed to load: {exc}"
        ) from None
    return module


def _collect_from_module(module: Any, registry: SiteRegistry, source: Path) -> None:
    from cbrowser.redact import redact as _shared_redact

    try:
        collected = False
        register_fn = getattr(module, "register", None)
        if callable(register_fn):
            register_fn(registry)
            collected = True
        for attr in ("ADAPTER",):
            value = getattr(module, attr, None)
            if value is not None:
                registry.register(value, override=True)
                collected = True
        for attr in ("ADAPTERS",):
            value = getattr(module, attr, None)
            if value:
                for item in value:
                    registry.register(item, override=True)
                collected = True
        for fn_name in ("create_adapter", "create_adapters"):
            fn = getattr(module, fn_name, None)
            if callable(fn):
                produced = fn()
                items = produced if isinstance(produced, (list, tuple)) else [produced]
                for item in items:
                    registry.register(item, override=True)
                collected = True
    except SiteLoadError:
        raise
    except Exception as exc:  # noqa: BLE001 - any loader-callback failure is structured
        raise SiteLoadError(
            "adapter_load_failed",
            f"adapter module {source.name} failed during registration: "
            f"{_shared_redact(str(exc))}",
            details={"module": source.name},
        ) from None
    if not collected:
        raise SiteLoadError(
            "adapter_load_failed",
            f"adapter module {source.name} exposes no ADAPTER / ADAPTERS / "
            "create_adapter() / create_adapters() / register(registry)",
        )


def load_external_adapters(
    registry: SiteRegistry, dirs: list[Path] | tuple[Path, ...]
) -> SiteRegistry:
    for directory in dirs:
        if not directory.is_dir():
            raise SiteLoadError(
                "adapter_load_failed",
                f"adapter dir does not exist or is not a directory: {directory}",
                details={"adapter_dir": str(directory)},
            )
        for path in sorted(directory.glob("*.py")):
            if path.name == "__init__.py":
                continue
            module = _load_module(path)
            _collect_from_module(module, registry, path)
    return registry


def load_registry(
    adapter_dirs: list[Path | str] | tuple[Path | str, ...] | None = None,
    *,
    include_env: bool = True,
) -> SiteRegistry:
    """Build a registry: built-ins first, external dirs override by name/alias."""
    from .builtins import BUILTIN_ADAPTERS

    registry = SiteRegistry()
    for adapter in BUILTIN_ADAPTERS:
        registry.register(adapter)
    dirs: list[Path] = list(env_adapter_dirs()) if include_env else []
    seen = {str(d) for d in dirs}
    for entry in adapter_dirs or ():
        path = Path(entry)
        if str(path) not in seen:
            dirs.append(path)
            seen.add(str(path))
    if dirs:
        load_external_adapters(registry, dirs)
    return registry


def validate_params(action: ActionDef, params: dict[str, Any]) -> None:
    """Lightweight required/type validation against ``params_schema``."""
    schema = action.params_schema or {}
    missing = [
        key
        for key in schema.get("required", []) or []
        if params.get(key) is None or params.get(key) == ""
    ]
    if missing:
        raise SiteError(
            "invalid_params",
            f"action {action.name!r} missing required params: {missing}",
            details={"action": action.name, "missing": missing},
        )
    properties = schema.get("properties", {}) or {}
    type_checks = {
        "string": str,
        "integer": int,
        "number": (int, float),
        "boolean": bool,
        "array": list,
        "object": dict,
    }
    for key, spec in properties.items():
        if not isinstance(spec, dict) or key not in params or params.get(key) is None:
            continue
        expected = spec.get("type")
        py_type = type_checks.get(str(expected))
        if py_type is None:
            continue
        value = params[key]
        if expected == "string" and isinstance(value, (int, float)) and not isinstance(value, bool):
            # CLI token coercion turns pure-digit ids into ints; schema
            # string params accept them back as their decimal text.
            params[key] = str(value)
            continue
        if expected == "integer" and isinstance(value, bool):
            valid = False
        elif expected == "number" and isinstance(value, bool):
            valid = False
        else:
            valid = isinstance(value, py_type)
        if not valid:
            raise SiteError(
                "invalid_params",
                f"param {key!r} must be {expected}",
                details={"action": action.name, "param": key, "expected": expected},
            )
