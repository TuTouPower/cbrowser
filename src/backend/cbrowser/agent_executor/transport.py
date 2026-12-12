"""Agent executor CDP transport facade backed by shared ``cbrowser.next_core.cdp_rpc``."""

from __future__ import annotations

from cbrowser.next_core.cdp_rpc import (
    CdpClient,
    CdpDisconnectedError,
    CdpError,
    CdpTimeoutError,
    TunnelRejectedError,
)

__all__ = [
    "CdpClient",
    "CdpDisconnectedError",
    "CdpError",
    "CdpTimeoutError",
    "TunnelRejectedError",
]
