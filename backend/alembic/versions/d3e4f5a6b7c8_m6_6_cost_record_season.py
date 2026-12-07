"""Add optional season column to cultivation_cost_records.

Revision ID: d3e4f5a6b7c8
Revises: c2d3e4f5a6b7
Create Date: 2026-12-07 10:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d3e4f5a6b7c8"
down_revision: Union[str, Sequence[str], None] = "c2d3e4f5a6b7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("cultivation_cost_records", schema=None) as batch_op:
        batch_op.add_column(sa.Column("season", sa.String(length=40), nullable=True))
        batch_op.create_index("ix_cultivation_cost_records_season", ["season"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("cultivation_cost_records", schema=None) as batch_op:
        batch_op.drop_index("ix_cultivation_cost_records_season")
        batch_op.drop_column("season")
