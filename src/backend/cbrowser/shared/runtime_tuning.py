"""t118 AC-007: deployment runtime tuning contract for on-demand media.

The names, units and defaults live here so compose.yaml, .env.example,
the API (automation wake wait) and the Supervisor (on-demand stream, idle
sleep and wake demand retention) cannot drift into separate defaults.
Values are fixed by the deployed release env; a rollback adopts the
target release's recorded values.
"""

from __future__ import annotations

import os

STREAM_ON_DEMAND_ENV = "CBROWSER_STREAM_ON_DEMAND"
STREAM_ON_DEMAND_DEFAULT = True
IDLE_SLEEP_ENV = "CBROWSER_IDLE_SLEEP"
IDLE_SLEEP_DEFAULT = True
IDLE_SLEEP_THRESHOLD_ENV = "CBROWSER_IDLE_SLEEP_THRESHOLD"
IDLE_SLEEP_THRESHOLD_SEC_DEFAULT = 900.0
STREAM_IDLE_GRACE_ENV = "CBROWSER_STREAM_IDLE_GRACE_SEC"
STREAM_IDLE_GRACE_SEC_DEFAULT = 30.0
WAKE_TIMEOUT_ENV = "CBROWSER_WAKE_TIMEOUT_SEC"
WAKE_TIMEOUT_SEC_DEFAULT = 45.0


def env_flag(name: str, default: bool) -> bool:
    fallback = "1" if default else "0"
    return os.environ.get(name, fallback).strip().lower() in ("1", "true")


def env_seconds(name: str, default: float) -> float:
    return float(os.environ.get(name, str(default)))


def wake_timeout_seconds() -> float:
    """Shared by the API automation wake wait and Supervisor demand retention."""
    return env_seconds(WAKE_TIMEOUT_ENV, WAKE_TIMEOUT_SEC_DEFAULT)
