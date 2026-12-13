"""Built-in site adapters (filled by per-site tasks t0381-t0385)."""

from __future__ import annotations

from .registry import SiteAdapter

BUILTIN_ADAPTERS: tuple[SiteAdapter, ...] = ()

__all__ = ["BUILTIN_ADAPTERS"]
