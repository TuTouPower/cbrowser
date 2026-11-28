"""0020: profile runtime desired_state_source (t113 AC-005).

Adds ``profile_runtimes.desired_state_source`` (``manual`` / ``idle_sleep`` /
``wake``) so automatic idle sleep never masquerades as or overrides an explicit
manual stop/start, and only ``idle_sleep``-stopped profiles may auto-wake on
consumer demand.

Downgrade is unsupported (t056 A60): forward-only schema chain.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "a11300200001"
down_revision: str | None = "f112a00190001"
branch_labels: str | None = None
depends_on: str | None = None

_UNSUPPORTED_DOWNGRADE = (
    "Downgrade is not supported: cbrowser migrations only move forward. "
    "Roll back with a release rollback and a data-directory rebuild instead."
)


def upgrade() -> None:
    op.add_column(
        "profile_runtimes",
        sa.Column(
            "desired_state_source",
            sa.String(length=32),
            nullable=False,
            server_default="manual",
        ),
    )


def downgrade() -> None:
    raise RuntimeError(_UNSUPPORTED_DOWNGRADE)
