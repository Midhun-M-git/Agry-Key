"""Retain one rolling public market report per district."""
from alembic import op
import sqlalchemy as sa

revision = "da31e50bc7f8"
down_revision = "c9b0d1e2f3a4"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "district_market_reports",
        sa.Column("state", sa.Text(), primary_key=True),
        sa.Column("district", sa.Text(), primary_key=True),
        sa.Column("latest", sa.Date(), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("markets", sa.Integer(), nullable=False),
        sa.Column("commodities", sa.Integer(), nullable=False),
        sa.Column("quotes", sa.Integer(), nullable=False),
        sa.Column("rows_json", sa.Text(), nullable=False),
    )


def downgrade():
    op.drop_table("district_market_reports")
