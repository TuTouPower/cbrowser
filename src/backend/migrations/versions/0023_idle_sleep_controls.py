"""0023: per-profile disable_idle_sleep runtime exemption (t119).

Adds ``profiles.disable_idle_sleep`` (BOOLEAN NOT NULL, default False / 0)
while preserving all existing rows and config version snapshots. Global
idle-sleep settings (``runtime.idle_sleep_enabled``,
``runtime.idle_sleep_minutes``, ``runtime.idle_sleep_revision``) live in the
existing key-value ``settings`` table with authoritative code defaults when
absent.

Downgrade is unsupported: cbrowser migrations only move forward.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "a11900230001"
down_revision: str | None = "a11800220001"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    with op.batch_alter_table("profiles", recreate="always") as batch_op:
        batch_op.add_column(
            sa.Column(
                "disable_idle_sleep",
                sa.Boolean(),
                nullable=False,
                server_default="0",
            )
        )


def downgrade() -> None:
    raise RuntimeError(
        "Downgrade is not supported: cbrowser migrations only move forward. "
        "Roll back with a release rollback and a data-directory rebuild instead."
    )
