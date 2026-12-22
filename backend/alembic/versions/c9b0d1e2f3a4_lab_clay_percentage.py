"""Retain optional plot laboratory clay measurements without backfilling estimates."""
from alembic import op
import sqlalchemy as sa


revision = "c9b0d1e2f3a4"
down_revision = "b8a9c0d1e2f3"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("farmer_soil_health_cards", sa.Column("clay_percent", sa.Float(), nullable=True))


def downgrade():
    op.drop_column("farmer_soil_health_cards", "clay_percent")
