"""0022: durable proxy endpoint identity for observation currency (t118).

An observation is current only while it belongs to the proxy's present
endpoint identity.  Storing the endpoint fingerprint on the proxy row lets
every read (single, collection, geo filters) apply that identity rule in
SQL, so a late result from an old endpoint can never surface over a newer
observation of the current endpoint.

Downgrade is unsupported: cbrowser migrations only move forward.
"""

from __future__ import annotations

import hashlib

import sqlalchemy as sa
from alembic import op

revision: str = "a11800220001"
down_revision: str | None = "a11500210001"
branch_labels: str | None = None
depends_on: str | None = None


def _endpoint_fingerprint(scheme: str, host: str, port: int, username: str | None) -> str:
    material = "\0".join([scheme, host, str(port), username or ""])
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def upgrade() -> None:
    op.add_column(
        "proxies",
        sa.Column(
            "endpoint_fingerprint",
            sa.String(64),
            nullable=False,
            server_default="",
        ),
    )
    bind = op.get_bind()
    rows = bind.execute(
        sa.text("SELECT id, scheme, host, port, username FROM proxies")
    ).mappings().all()
    for row in rows:
        bind.execute(
            sa.text(
                "UPDATE proxies SET endpoint_fingerprint = :fingerprint "
                "WHERE id = :proxy_id"
            ),
            {
                "fingerprint": _endpoint_fingerprint(
                    row["scheme"], row["host"], row["port"], row["username"]
                ),
                "proxy_id": row["id"],
            },
        )
    with op.batch_alter_table("proxies") as batch_op:
        batch_op.alter_column(
            "endpoint_fingerprint", server_default=None
        )


def downgrade() -> None:
    raise RuntimeError(
        "Downgrade is not supported: cbrowser migrations only move forward. "
        "Roll back with a release rollback and a data-directory rebuild instead."
    )
