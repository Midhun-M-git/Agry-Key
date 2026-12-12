"""widen profit_predictions.model_note to Text

The enriched model provenance note (engine list + forecast model versions)
exceeds the original VARCHAR(160) on PostgreSQL, which enforces length
(SQLite does not). Widening to Text keeps the immutable snapshot writable.

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-12-12
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b2c3d4e5f6a7"
down_revision: Union[str, Sequence[str], None] = "a1b2c3d4e5f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("profit_predictions") as batch_op:
        batch_op.alter_column(
            "model_note",
            existing_type=sa.String(length=160),
            type_=sa.Text(),
            existing_nullable=True,
        )


def downgrade() -> None:
    with op.batch_alter_table("profit_predictions") as batch_op:
        batch_op.alter_column(
            "model_note",
            existing_type=sa.Text(),
            type_=sa.String(length=160),
            existing_nullable=True,
        )
