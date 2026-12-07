"""Add total_nitrogen_cg_per_kg and total_nitrogen_unit to soil_spatial_estimates.

Revision ID: c2d3e4f5a6b7
Revises: b1e2c3d4e5f6
Create Date: 2026-12-07 10:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c2d3e4f5a6b7"
down_revision: Union[str, Sequence[str], None] = "b1e2c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("soil_spatial_estimates", schema=None) as batch_op:
        batch_op.add_column(sa.Column("total_nitrogen_cg_per_kg", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("total_nitrogen_unit", sa.String(length=24), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("soil_spatial_estimates", schema=None) as batch_op:
        batch_op.drop_column("total_nitrogen_unit")
        batch_op.drop_column("total_nitrogen_cg_per_kg")
