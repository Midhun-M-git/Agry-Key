"""Create order_reviews table for verified post-delivery buyer reviews."""

from alembic import op
import sqlalchemy as sa


revision = "a7c4e9f2b1d8"
down_revision = "9fa21c40e7b3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "order_reviews",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("order_id", sa.Integer(), nullable=False),
        sa.Column("buyer_id", sa.Integer(), nullable=False),
        sa.Column("farmer_id", sa.Integer(), nullable=False),
        sa.Column("rating", sa.Integer(), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("rating >= 1 AND rating <= 5", name="ck_order_reviews_rating_range"),
        sa.CheckConstraint("buyer_id != farmer_id", name="ck_order_reviews_distinct_parties"),
        sa.ForeignKeyConstraint(["buyer_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["farmer_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_order_reviews_id", "order_reviews", ["id"], unique=False)
    op.create_index("ix_order_reviews_order_id", "order_reviews", ["order_id"], unique=True)
    op.create_index("ix_order_reviews_buyer_id", "order_reviews", ["buyer_id"], unique=False)
    op.create_index("ix_order_reviews_farmer_id", "order_reviews", ["farmer_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_order_reviews_farmer_id", table_name="order_reviews")
    op.drop_index("ix_order_reviews_buyer_id", table_name="order_reviews")
    op.drop_index("ix_order_reviews_order_id", table_name="order_reviews")
    op.drop_index("ix_order_reviews_id", table_name="order_reviews")
    op.drop_table("order_reviews")
