"""Version forecast actual-price evaluation provenance."""

from alembic import op
import sqlalchemy as sa


revision = "b8a9c0d1e2f3"
down_revision = "e9a1b2c3d4f5"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "price_forecast_history",
        sa.Column("actual_evaluation_version", sa.String(length=32), nullable=True),
    )
    # Existing persisted actuals were matched to exact dates. Mark them unverified
    # so the period-based evaluator can recompute them before they affect metrics.
    op.execute(
        sa.text(
            "UPDATE price_forecast_history "
            "SET actual_evaluation_version = 'legacy_unverified' "
            "WHERE actual_price IS NOT NULL"
        )
    )
    with op.batch_alter_table("price_forecast_history") as batch_op:
        batch_op.create_check_constraint(
            "ck_price_forecast_actual_evaluation_pair",
            "(actual_price IS NULL AND actual_evaluation_version IS NULL) OR "
            "(actual_price IS NOT NULL AND actual_evaluation_version IS NOT NULL)",
        )
    # Previously reported live metrics may include those legacy exact-date labels.
    op.execute(
        sa.text(
            "UPDATE forecast_model_versions "
            "SET matured_forecasts = 0, observed_mae = NULL"
        )
    )


def downgrade():
    with op.batch_alter_table("price_forecast_history") as batch_op:
        batch_op.drop_constraint(
            "ck_price_forecast_actual_evaluation_pair", type_="check"
        )
        batch_op.drop_column("actual_evaluation_version")
