"""Lightweight stdlib-only runtime data structures shared between host coordinator and guest daemon."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class CdpBackendBridge:
    """Bidirectional raw CDP text stream bridged into a running sandbox browser."""

    send_text: Callable[[str], Awaitable[None]]
    incoming: asyncio.Queue[dict[str, Any] | None]
    tunnel_id: str = ""


@dataclass(frozen=True)
class EgressRuleSet:
    """Per-sandbox table-level nftables firewall specification."""

    proxy_enforced: bool
    allowed_endpoints: tuple[tuple[str, int], ...]
    allow_loopback_dns: bool
    default_policy: str = "DROP"
    revision: int = 1
