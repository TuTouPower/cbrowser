"""Shared E2E prerequisite and freshness gates."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from e2e_prerequisites import enforce_e2e_prerequisites

REPO_ROOT = Path(__file__).resolve().parents[2]

_PROXY_ENV = (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
)


@pytest.fixture(scope="session", autouse=True)
def _loopback_tests_ignore_proxy_environment():
    """The suite talks to loopback only; an inherited desktop proxy makes
    websockets/httpx route localhost through it (and break header APIs)."""
    for name in _PROXY_ENV:
        os.environ.pop(name, None)


_DIST_CONSUMER_MARKERS = (
    "verify_frontend_build_freshness",
    "src/frontend/dist",
)


def _item_consumes_dist(item) -> bool:
    """True when the item's suite actually copies/serves the frontend dist
    (it drives one of the probe harnesses), regardless of the suite's
    filename (t024 AC-003/A24).  Suites that never touch dist do not gate
    on its freshness (t024 AC-011/A33: prerequisites stay scoped to what a
    suite actually needs)."""
    try:
        source = Path(str(item.fspath)).read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False
    return any(marker in source for marker in _DIST_CONSUMER_MARKERS)


def pytest_collection_modifyitems(config, items):
    """Frontend-dist freshness gate (pure: reads no E2E session state).

    Enforced at collection for suites that consume dist, and again at copy
    time inside the harnesses themselves.  E2E required-mode prerequisites
    are a separate concern, enforced only in ``pytest_collection_finish`` so a
    non-E2E collection can never be affected by ``CBROWSER_E2E_REQUIRED``.
    """
    dist = REPO_ROOT / "src" / "frontend" / "dist"
    if items and dist.is_dir() and any(_item_consumes_dist(item) for item in items):
        from scripts.verify_frontend_dist import verify_frontend_build_freshness

        verify_frontend_build_freshness(
            dist,
            REPO_ROOT / "src" / "frontend",
        )


def pytest_collection_finish(session) -> None:
    """E2E-session prerequisite gate (t044 AC-005).

    This conftest is scoped to ``tests/e2e/``; the gate additionally verifies
    the collected content/config is an E2E session before enforcing, so a
    mixed/non-E2E collection can never be hijacked by the required-mode switch.
    """
    enforce_e2e_prerequisites(session.config, session.items)
