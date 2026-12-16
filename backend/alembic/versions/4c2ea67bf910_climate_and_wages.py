"""Separate short climate windows from 20-year normals and hourly from daily wages."""
from alembic import op
import sqlalchemy as sa

revision = "4c2ea67bf910"
down_revision = "9fa21c40e7b3"
branch_labels = depends_on = None

TABLES = (
    ("historical_climate_data", ("avg_rainfall_mm_20yr", "drought_risk_score"), "summary_key", {
        "avg_monthly_rainfall_mm": sa.Float(), "source_name": sa.String(120),
        "period_start": sa.Date(), "period_end": sa.Date(), "observation_count": sa.Integer(),
    }),
    ("labour_rate_index", ("rate_per_day_inr",), "floor_key", {
        "rate_per_hour_inr": sa.Float(), "classification": sa.String(40),
        "notification": sa.String(100), "effective_from": sa.Date(),
    }),
)


def upgrade():
    for table, legacy, key, columns in TABLES:
        with op.batch_alter_table(table) as batch:
            for name in legacy:
                batch.alter_column(name, existing_type=sa.Float(), nullable=True)
            for name, kind in columns.items():
                batch.add_column(sa.Column(name, kind))
            batch.add_column(sa.Column(key, sa.String(128)))
            batch.create_unique_constraint(f"uq_{key}", [key])


def downgrade():
    # Refuse a lossy downgrade while imported observations still depend on this schema.
    for table, _, key, _ in TABLES:
        if op.get_bind().execute(sa.text(f"SELECT 1 FROM {table} WHERE {key} IS NOT NULL LIMIT 1")).first():
            raise RuntimeError(f"Archive and remove imported rows in {table} before downgrade")
    for table, legacy, key, columns in TABLES:
        with op.batch_alter_table(table) as batch:
            batch.drop_constraint(f"uq_{key}", type_="unique")
            for name in [key, *columns]:
                batch.drop_column(name)
            for name in legacy:
                batch.alter_column(name, existing_type=sa.Float(), nullable=False)
