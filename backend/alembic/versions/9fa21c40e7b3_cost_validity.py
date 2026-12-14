"""Inclusive validity dates for cultivation cost observations."""
from alembic import op
import sqlalchemy as sa

revision = "9fa21c40e7b3"
down_revision = "d8479c02aa13"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("cultivation_cost_records") as batch:
        batch.add_column(sa.Column("effective_from", sa.Date(), nullable=True))
        batch.add_column(sa.Column("effective_to", sa.Date(), nullable=True))
        batch.create_check_constraint(
            "ck_cost_effective_window",
            "effective_to IS NULL OR effective_to >= COALESCE(effective_from, effective_date)",
        )
    op.execute("UPDATE cultivation_cost_records SET effective_from = effective_date WHERE effective_from IS NULL")


def downgrade():
    with op.batch_alter_table("cultivation_cost_records") as batch:
        batch.drop_constraint("ck_cost_effective_window", type_="check")
        batch.drop_column("effective_to")
        batch.drop_column("effective_from")
