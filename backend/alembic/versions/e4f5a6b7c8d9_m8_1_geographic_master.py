"""Create geographic_locations master table for M8.1 Stage 1.

Revision ID: e4f5a6b7c8d9
Revises: d3e4f5a6b7c8
Create Date: 2026-12-07 13:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e4f5a6b7c8d9"
down_revision: Union[str, Sequence[str], None] = "d3e4f5a6b7c8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "geographic_locations",
        sa.Column("geo_id", sa.String(length=64), nullable=False),
        sa.Column("official_name", sa.String(length=120), nullable=False),
        sa.Column("normalized_name", sa.String(length=120), nullable=False),
        sa.Column("aliases", sa.JSON(), nullable=False),
        sa.Column("geo_type", sa.String(length=32), nullable=False),
        sa.Column("parent_geo_id", sa.String(length=64), nullable=True),
        sa.Column("official_admin_code", sa.String(length=64), nullable=True),
        sa.Column("state", sa.String(length=60), nullable=False),
        sa.Column("district", sa.String(length=60), nullable=True),
        sa.Column("centroid_lat", sa.Float(), nullable=True),
        sa.Column("centroid_lon", sa.Float(), nullable=True),
        sa.Column("boundary_geojson", sa.JSON(), nullable=True),
        sa.Column("boundary_source", sa.String(length=160), nullable=True),
        sa.Column("boundary_verified", sa.Boolean(), nullable=False),
        sa.Column("verification_status", sa.String(length=32), nullable=False),
        sa.Column("source_reference", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["parent_geo_id"], ["geographic_locations.geo_id"]),
        sa.PrimaryKeyConstraint("geo_id"),
    )
    op.create_index("ix_geographic_locations_normalized_name", "geographic_locations", ["normalized_name"], unique=False)
    op.create_index("ix_geographic_locations_geo_type", "geographic_locations", ["geo_type"], unique=False)
    op.create_index("ix_geographic_locations_parent_geo_id", "geographic_locations", ["parent_geo_id"], unique=False)
    op.create_index("ix_geographic_locations_official_admin_code", "geographic_locations", ["official_admin_code"], unique=False)
    op.create_index("ix_geographic_locations_state", "geographic_locations", ["state"], unique=False)
    op.create_index("ix_geographic_locations_district", "geographic_locations", ["district"], unique=False)
    op.create_index("ix_geo_state_district_type", "geographic_locations", ["state", "district", "geo_type"], unique=False)
    op.create_index("ix_geo_normalized_type", "geographic_locations", ["normalized_name", "geo_type"], unique=False)

    # Controlled, idempotent seed of the 8 verified Palakkad pilot geographic nodes
    from datetime import datetime, timezone
    from alembic import context as alembic_context
    from app.services.geographic_master_service import (
        VERIFIED_PALAKKAD_PILOT_GEOGRAPHIES,
        ensure_pilot_geographies_seeded,
        normalize_geo_name,
    )

    if alembic_context.is_offline_mode():
        import json

        now = datetime.now(timezone.utc)
        geo_table = sa.table(
            "geographic_locations",
            sa.column("geo_id", sa.String(length=64)),
            sa.column("official_name", sa.String(length=120)),
            sa.column("normalized_name", sa.String(length=120)),
            sa.column("aliases", sa.Text()),
            sa.column("geo_type", sa.String(length=32)),
            sa.column("parent_geo_id", sa.String(length=64)),
            sa.column("official_admin_code", sa.String(length=64)),
            sa.column("state", sa.String(length=60)),
            sa.column("district", sa.String(length=60)),
            sa.column("centroid_lat", sa.Float()),
            sa.column("centroid_lon", sa.Float()),
            sa.column("boundary_geojson", sa.Text()),
            sa.column("boundary_source", sa.String(length=160)),
            sa.column("boundary_verified", sa.Boolean()),
            sa.column("verification_status", sa.String(length=32)),
            sa.column("source_reference", sa.String(length=255)),
            sa.column("created_at", sa.DateTime(timezone=True)),
            sa.column("updated_at", sa.DateTime(timezone=True)),
        )
        op.bulk_insert(
            geo_table,
            [
                {
                    **rec,
                    "aliases": json.dumps(rec["aliases"]),
                    "boundary_geojson": json.dumps(rec["boundary_geojson"]) if rec["boundary_geojson"] is not None else None,
                    "normalized_name": normalize_geo_name(rec["official_name"]),
                    "created_at": now,
                    "updated_at": now,
                }
                for rec in VERIFIED_PALAKKAD_PILOT_GEOGRAPHIES
            ],
        )
    else:
        from sqlalchemy.orm import Session

        seed_session = Session(bind=op.get_bind())
        ensure_pilot_geographies_seeded(seed_session)
        seed_session.flush()


def downgrade() -> None:
    op.drop_index("ix_geo_normalized_type", table_name="geographic_locations")
    op.drop_index("ix_geo_state_district_type", table_name="geographic_locations")
    op.drop_index("ix_geographic_locations_district", table_name="geographic_locations")
    op.drop_index("ix_geographic_locations_state", table_name="geographic_locations")
    op.drop_index("ix_geographic_locations_official_admin_code", table_name="geographic_locations")
    op.drop_index("ix_geographic_locations_parent_geo_id", table_name="geographic_locations")
    op.drop_index("ix_geographic_locations_geo_type", table_name="geographic_locations")
    op.drop_index("ix_geographic_locations_normalized_name", table_name="geographic_locations")
    op.drop_table("geographic_locations")
