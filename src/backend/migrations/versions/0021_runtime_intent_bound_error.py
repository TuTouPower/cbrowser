"""0021: intent-bound runtime error (t115).

An error is a domain fact of the intent that produced it, stored on the
runtime row together with its intent generation and target config version.
A new intent invalidates it by construction; no independent error store or
clear path remains.

Downgrade is unsupported (t056 A60): forward-only schema chain.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "a11500210001"
down_revision: str | None = "a11300200001"
branch_labels: str | None = None
depends_on: str | None = None

_UNSUPPORTED_DOWNGRADE = (
    "Downgrade is not supported: cbrowser migrations only move forward. "
    "Roll back with a release rollback and a data-directory rebuild instead."
)


def upgrade() -> None:
    op.add_column(
        "profile_runtimes",
        sa.Column("last_error", sa.String(length=1024), nullable=True),
    )
    op.add_column(
        "profile_runtimes",
        sa.Column("last_error_intent_generation", sa.Integer(), nullable=True),
    )
    op.add_column(
        "profile_runtimes",
        sa.Column("last_error_config_version", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    raise RuntimeError(_UNSUPPORTED_DOWNGRADE)
