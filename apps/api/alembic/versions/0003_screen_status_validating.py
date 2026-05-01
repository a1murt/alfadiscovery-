"""extend screen_status enum with `validating`

Revision ID: 0003_screen_status_validating
Revises: 0002_compound_validation_json
Create Date: 2026-05-01

Postgres enum types are write-once: ALTER TABLE ... ALTER COLUMN TYPE
to a new enum is the alternative, but ``ALTER TYPE ... ADD VALUE`` is
cleaner and ships in 9.1+. We add the new value before any worker tries
to write it; without this migration the screen worker's validating phase
crashes with ``invalid input value for enum screen_status: "validating"``.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0003_screen_status_validating"
down_revision: str | None = "0002_compound_validation_json"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        # ALTER TYPE ADD VALUE can't run inside a transaction block on
        # Postgres < 12; commit + autocommit so it works on 11+ too.
        with op.get_context().autocommit_block():
            op.execute(
                "ALTER TYPE screen_status ADD VALUE IF NOT EXISTS 'validating' BEFORE 'done'"
            )


def downgrade() -> None:
    # Postgres has no DROP VALUE; downgrade would require recreating the
    # enum and rewriting every column that uses it. Leaving it dangling is
    # safe — the value is only ever set transiently during a screen run.
    pass
