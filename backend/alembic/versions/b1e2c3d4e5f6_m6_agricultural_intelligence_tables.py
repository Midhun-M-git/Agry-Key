"""M6 agricultural intelligence tables and fuel provenance columns.

Revision ID: b1e2c3d4e5f6
Revises: 9f4c2e1b8a7d
Create Date: 2026-12-07 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b1e2c3d4e5f6"
down_revision: Union[str, Sequence[str], None] = "9f4c2e1b8a7d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "soil_spatial_estimates",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=60), nullable=True),
        sa.Column("district", sa.String(length=60), nullable=True),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("depth_cm", sa.String(length=20), nullable=False, server_default="0-5cm"),
        sa.Column("ph_level", sa.Float(), nullable=True),
        sa.Column("organic_carbon_percent", sa.Float(), nullable=True),
        sa.Column("nitrogen_kg_per_hectare", sa.Float(), nullable=True),
        sa.Column("clay_percent", sa.Float(), nullable=True),
        sa.Column("sand_percent", sa.Float(), nullable=True),
        sa.Column("soil_texture", sa.String(length=50), nullable=True),
        sa.Column("official_source", sa.String(length=100), nullable=False, server_default="SoilGrids v2.0"),
        sa.Column("spatial_resolution", sa.String(length=32), nullable=False, server_default="250m"),
        sa.Column("data_quality", sa.String(length=24), nullable=False, server_default="ESTIMATED"),
        sa.Column("validation_status", sa.String(length=20), nullable=False, server_default="VALID"),
        sa.Column("dedupe_key", sa.String(length=128), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_soil_spatial_estimates_id", "soil_spatial_estimates", ["id"], unique=False)
    op.create_index("ix_soil_spatial_estimates_state", "soil_spatial_estimates", ["state"], unique=False)
    op.create_index("ix_soil_spatial_estimates_district", "soil_spatial_estimates", ["district"], unique=False)
    op.create_index("ix_soil_spatial_estimates_data_quality", "soil_spatial_estimates", ["data_quality"], unique=False)
    op.create_index("ix_soil_spatial_estimates_validation_status", "soil_spatial_estimates", ["validation_status"], unique=False)
    op.create_index("ix_soil_spatial_estimates_dedupe_key", "soil_spatial_estimates", ["dedupe_key"], unique=True)
    op.create_index("ix_soil_spatial_lat_lon_depth", "soil_spatial_estimates", ["latitude", "longitude", "depth_cm"], unique=False)

    op.create_table(
        "district_crop_productions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=60), nullable=False),
        sa.Column("district", sa.String(length=60), nullable=False),
        sa.Column("crop_name", sa.String(length=100), nullable=False),
        sa.Column("season", sa.String(length=40), nullable=False),
        sa.Column("agricultural_year", sa.String(length=20), nullable=False),
        sa.Column("cultivated_area_ha", sa.Float(), nullable=False),
        sa.Column("production_tonnes", sa.Float(), nullable=False),
        sa.Column("reported_yield_t_ha", sa.Float(), nullable=True),
        sa.Column("calculated_yield_t_ha", sa.Float(), nullable=False),
        sa.Column("yield_unit", sa.String(length=32), nullable=False, server_default="tonnes/hectare"),
        sa.Column("official_source", sa.String(length=150), nullable=False),
        sa.Column("source_record_id", sa.String(length=100), nullable=True),
        sa.Column("publication_date", sa.Date(), nullable=True),
        sa.Column("data_quality", sa.String(length=24), nullable=False, server_default="HISTORICAL"),
        sa.Column("validation_status", sa.String(length=20), nullable=False, server_default="VALID"),
        sa.Column("validation_notes", sa.Text(), nullable=True),
        sa.Column("dedupe_key", sa.String(length=128), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_district_crop_productions_id", "district_crop_productions", ["id"], unique=False)
    op.create_index("ix_district_crop_productions_state", "district_crop_productions", ["state"], unique=False)
    op.create_index("ix_district_crop_productions_district", "district_crop_productions", ["district"], unique=False)
    op.create_index("ix_district_crop_productions_crop_name", "district_crop_productions", ["crop_name"], unique=False)
    op.create_index("ix_district_crop_productions_season", "district_crop_productions", ["season"], unique=False)
    op.create_index("ix_district_crop_productions_agricultural_year", "district_crop_productions", ["agricultural_year"], unique=False)
    op.create_index("ix_district_crop_productions_official_source", "district_crop_productions", ["official_source"], unique=False)
    op.create_index("ix_district_crop_productions_publication_date", "district_crop_productions", ["publication_date"], unique=False)
    op.create_index("ix_district_crop_productions_data_quality", "district_crop_productions", ["data_quality"], unique=False)
    op.create_index("ix_district_crop_productions_validation_status", "district_crop_productions", ["validation_status"], unique=False)
    op.create_index("ix_district_crop_productions_dedupe_key", "district_crop_productions", ["dedupe_key"], unique=True)
    op.create_index("ix_crop_prod_crop_dist_year", "district_crop_productions", ["crop_name", "district", "agricultural_year"], unique=False)

    with op.batch_alter_table("fuel_price_index", schema=None) as batch_op:
        batch_op.add_column(sa.Column("effective_date", sa.Date(), nullable=True))
        batch_op.add_column(sa.Column("source_record_id", sa.String(length=100), nullable=True))
        batch_op.add_column(sa.Column("data_quality", sa.String(length=24), nullable=False, server_default="HISTORICAL"))
        batch_op.add_column(sa.Column("dedupe_key", sa.String(length=128), nullable=True))
        batch_op.create_index("ix_fuel_price_index_effective_date", ["effective_date"], unique=False)
        batch_op.create_index("ix_fuel_price_index_data_quality", ["data_quality"], unique=False)
        batch_op.create_index("ix_fuel_price_index_dedupe_key", ["dedupe_key"], unique=True)


def downgrade() -> None:
    with op.batch_alter_table("fuel_price_index", schema=None) as batch_op:
        batch_op.drop_index("ix_fuel_price_index_dedupe_key")
        batch_op.drop_index("ix_fuel_price_index_data_quality")
        batch_op.drop_index("ix_fuel_price_index_effective_date")
        batch_op.drop_column("dedupe_key")
        batch_op.drop_column("data_quality")
        batch_op.drop_column("source_record_id")
        batch_op.drop_column("effective_date")

    op.drop_table("district_crop_productions")
    op.drop_table("soil_spatial_estimates")
