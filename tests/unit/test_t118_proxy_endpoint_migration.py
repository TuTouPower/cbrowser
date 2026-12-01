"""t118 AC-004: migration 0022 backfills durable proxy endpoint identity."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from alembic import command

from cbrowser.adapters.database.migrations import get_alembic_config
from cbrowser.domain.proxy_endpoint import ProxyEndpoint

REVISION_0021 = "a11500210001"


def test_migration_0022_backfills_endpoint_fingerprint(tmp_path: Path) -> None:
    db = tmp_path / "proxy_identity.db"
    cfg = get_alembic_config(db)
    command.upgrade(cfg, REVISION_0021)
    now = "2026-12-01T00:00:00+00:00"
    conn = sqlite3.connect(db)
    try:
        conn.execute(
            "INSERT INTO proxies ("
            "id, name, scheme, host, port, username, password,"
            " credential_revision, region_label, notes, created_at, updated_at"
            ") VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "proxy-1",
                "px",
                "http",
                "proxy.example.com",
                8080,
                "user",
                "secret",
                2,
                None,
                None,
                now,
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()

    command.upgrade(cfg, "head")

    expected = ProxyEndpoint(
        scheme="http",
        host="proxy.example.com",
        port=8080,
        username="user",
    ).fingerprint
    conn = sqlite3.connect(db)
    try:
        fingerprint = conn.execute(
            "SELECT endpoint_fingerprint FROM proxies WHERE id = 'proxy-1'"
        ).fetchone()[0]
    finally:
        conn.close()
    assert fingerprint == expected
