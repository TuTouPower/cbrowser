"""0019: profile runtime intent generation (t112).

Adds ``profile_runtimes.intent_generation``: a per-Profile counter that
advances only when the user writes a desired state. Unlike
``state_revision`` (which also advances on observed reports, binds and
event consumption), this counter is a stable fence for the business-
level convergence deadline — an authority report of "starting" cannot
reset a deadline that began at the intent write.

Downgrade is unsupported (t056 A60): migrations only move forward; roll
back with a release rollback + data-directory rebuild instead.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "f112a00190001"
down_revision: str | None = "b2c3d4e5f601"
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
            "intent_generation",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )


def downgrade() -> None:
    raise RuntimeError(_UNSUPPORTED_DOWNGRADE)
