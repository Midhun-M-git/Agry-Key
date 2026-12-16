"""Add plot crop_sowed, current_crop, and sowed_at columns to agricultural_plots."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e9a1b2c3d4f5"
down_revision: Union[str, Sequence[str], None] = "4c2ea67bf910"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("agricultural_plots", schema=None) as batch_op:
        batch_op.add_column(sa.Column("crop_sowed", sa.Boolean(), nullable=True))
        batch_op.add_column(sa.Column("current_crop", sa.String(length=100), nullable=True))
        batch_op.add_column(sa.Column("sowed_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("agricultural_plots", schema=None) as batch_op:
        batch_op.drop_column("sowed_at")
        batch_op.drop_column("current_crop")
        batch_op.drop_column("crop_sowed")
