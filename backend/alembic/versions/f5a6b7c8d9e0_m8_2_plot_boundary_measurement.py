"""Add farm plot boundary and geodesic measurement columns to agricultural_plots.

Revision ID: f5a6b7c8d9e0
Revises: e4f5a6b7c8d9
Create Date: 2026-12-08 14:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f5a6b7c8d9e0"
down_revision: Union[str, Sequence[str], None] = "e4f5a6b7c8d9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("agricultural_plots", schema=None) as batch_op:
        batch_op.add_column(sa.Column("area_ha", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("area_sq_m", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("area_cents", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("perimeter_m", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("boundary_geojson", sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column("measurement_method", sa.String(length=32), nullable=True))
        batch_op.add_column(sa.Column("measurement_source", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("measured_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("gps_accuracy_metadata", sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column("calculation_version", sa.String(length=40), nullable=True))
        batch_op.add_column(
            sa.Column(
                "farmer_confirmed",
                sa.Boolean(),
                server_default=sa.false(),
                nullable=False,
            )
        )
        batch_op.add_column(sa.Column("farmer_confirmed_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("geo_id", sa.String(length=64), nullable=True))
        batch_op.add_column(
            sa.Column(
                "official_survey_verified",
                sa.Boolean(),
                server_default=sa.false(),
                nullable=False,
            )
        )
        batch_op.create_index("ix_agricultural_plots_geo_id", ["geo_id"], unique=False)
        batch_op.create_foreign_key(
            "fk_agricultural_plots_geo_id",
            "geographic_locations",
            ["geo_id"],
            ["geo_id"],
        )


def downgrade() -> None:
    with op.batch_alter_table("agricultural_plots", schema=None) as batch_op:
        batch_op.drop_constraint("fk_agricultural_plots_geo_id", type_="foreignkey")
        batch_op.drop_index("ix_agricultural_plots_geo_id")
        batch_op.drop_column("official_survey_verified")
        batch_op.drop_column("geo_id")
        batch_op.drop_column("farmer_confirmed_at")
        batch_op.drop_column("farmer_confirmed")
        batch_op.drop_column("calculation_version")
        batch_op.drop_column("gps_accuracy_metadata")
        batch_op.drop_column("measured_at")
        batch_op.drop_column("measurement_source")
        batch_op.drop_column("measurement_method")
        batch_op.drop_column("boundary_geojson")
        batch_op.drop_column("perimeter_m")
        batch_op.drop_column("area_cents")
        batch_op.drop_column("area_sq_m")
        batch_op.drop_column("area_ha")
