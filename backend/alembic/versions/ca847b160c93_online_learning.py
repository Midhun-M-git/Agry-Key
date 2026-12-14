"""Persistent online model snapshots and idempotent learning events."""
from alembic import op
import sqlalchemy as sa

revision = "ca847b160c93"
down_revision = "f5a6b7c8d9e0"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("agrykey_online_models",
                    sa.Column("scope", sa.String(220), primary_key=True),
                    sa.Column("state", sa.JSON(), nullable=False), if_not_exists=True)
    op.create_table("agrykey_learning_observations",
                    sa.Column("event_id", sa.String(128), primary_key=True),
                    sa.Column("scope", sa.String(220), nullable=False),
                    sa.Column("payload", sa.JSON(), nullable=False),
                    sa.Column("prediction_before", sa.Float(), nullable=True),
                    sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False), if_not_exists=True)
    op.create_index("ix_agrykey_learning_observations_scope", "agrykey_learning_observations", ["scope"], if_not_exists=True)


def downgrade():
    op.drop_table("agrykey_learning_observations")
    op.drop_table("agrykey_online_models")
