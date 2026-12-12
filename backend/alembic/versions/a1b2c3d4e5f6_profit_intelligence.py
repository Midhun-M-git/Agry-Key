"""Create profit intelligence persistence tables.

Revision ID: a1b2c3d4e5f6
Revises: e4f5a6b7c8d9
Create Date: 2026-12-12 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, Sequence[str], None] = "e4f5a6b7c8d9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "profit_predictions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("farmer_profile_id", sa.Integer(), nullable=False),
        sa.Column("plot_id", sa.Integer(), nullable=True),
        sa.Column("planting_date", sa.Date(), nullable=True),
        sa.Column("season", sa.String(length=40), nullable=True),
        sa.Column("area_value", sa.Float(), nullable=False),
        sa.Column("area_unit", sa.String(length=16), nullable=False),
        sa.Column("budget_inr", sa.Numeric(14, 2), nullable=True),
        sa.Column("risk_tolerance", sa.String(length=24), nullable=True),
        sa.Column("request_snapshot_json", sa.Text(), nullable=False),
        sa.Column("results_json", sa.Text(), nullable=False),
        sa.Column("recommended_crop_name", sa.String(length=120), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("model_note", sa.String(length=160), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["farmer_profile_id"], ["farmer_profiles.id"]),
        sa.ForeignKeyConstraint(["plot_id"], ["agricultural_plots.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_profit_predictions_id", "profit_predictions", ["id"])
    op.create_index("ix_profit_predictions_farmer_profile_id", "profit_predictions", ["farmer_profile_id"])
    op.create_index("ix_profit_predictions_plot_id", "profit_predictions", ["plot_id"])
    op.create_index("ix_profit_predictions_status", "profit_predictions", ["status"])
    op.create_index("ix_profit_predictions_created_at", "profit_predictions", ["created_at"])

    op.create_table(
        "farmer_crop_outcomes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("prediction_id", sa.Integer(), nullable=True),
        sa.Column("farmer_profile_id", sa.Integer(), nullable=False),
        sa.Column("crop_name", sa.String(length=120), nullable=False),
        sa.Column("plot_id", sa.Integer(), nullable=True),
        sa.Column("actuals_json", sa.Text(), nullable=False),
        sa.Column("validation_status", sa.String(length=24), nullable=False),
        sa.Column("validation_notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["prediction_id"], ["profit_predictions.id"]),
        sa.ForeignKeyConstraint(["farmer_profile_id"], ["farmer_profiles.id"]),
        sa.ForeignKeyConstraint(["plot_id"], ["agricultural_plots.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_farmer_crop_outcomes_id", "farmer_crop_outcomes", ["id"])
    op.create_index("ix_farmer_crop_outcomes_prediction_id", "farmer_crop_outcomes", ["prediction_id"])
    op.create_index("ix_farmer_crop_outcomes_farmer_profile_id", "farmer_crop_outcomes", ["farmer_profile_id"])
    op.create_index("ix_farmer_crop_outcomes_crop_name", "farmer_crop_outcomes", ["crop_name"])
    op.create_index("ix_farmer_crop_outcomes_plot_id", "farmer_crop_outcomes", ["plot_id"])
    op.create_index("ix_farmer_crop_outcomes_validation_status", "farmer_crop_outcomes", ["validation_status"])
    op.create_index("ix_farmer_crop_outcomes_created_at", "farmer_crop_outcomes", ["created_at"])

    op.create_table(
        "regional_crop_intentions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("farmer_profile_id", sa.Integer(), nullable=False),
        sa.Column("plot_id", sa.Integer(), nullable=True),
        sa.Column("crop_id", sa.String(length=64), nullable=False),
        sa.Column("crop_name", sa.String(length=120), nullable=False),
        sa.Column("state", sa.String(length=60), nullable=True),
        sa.Column("district", sa.String(length=60), nullable=False),
        sa.Column("season", sa.String(length=40), nullable=False),
        sa.Column("area_ha", sa.Float(), nullable=True),
        sa.Column("expected_harvest_window", sa.String(length=120), nullable=True),
        sa.Column("declared_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["farmer_profile_id"], ["farmer_profiles.id"]),
        sa.ForeignKeyConstraint(["plot_id"], ["agricultural_plots.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "farmer_profile_id", "crop_id", "district", "season",
            name="uq_regional_crop_intention",
        ),
    )
    op.create_index("ix_regional_crop_intentions_id", "regional_crop_intentions", ["id"])
    op.create_index("ix_regional_crop_intentions_farmer_profile_id", "regional_crop_intentions", ["farmer_profile_id"])
    op.create_index("ix_regional_crop_intentions_crop_id", "regional_crop_intentions", ["crop_id"])
    op.create_index("ix_regional_crop_intentions_district", "regional_crop_intentions", ["district"])
    op.create_index("ix_regional_crop_intentions_season", "regional_crop_intentions", ["season"])


def downgrade() -> None:
    op.drop_table("regional_crop_intentions")
    op.drop_table("farmer_crop_outcomes")
    op.drop_table("profit_predictions")
