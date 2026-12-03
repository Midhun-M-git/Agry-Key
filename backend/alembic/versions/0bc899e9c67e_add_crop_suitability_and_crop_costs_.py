"""add_crop_suitability_and_crop_costs_tables

Revision ID: 0bc899e9c67e
Revises: 3c59462803f9
Create Date: 2026-10-29 14:29:31.646669

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0bc899e9c67e'
down_revision: Union[str, Sequence[str], None] = '3c59462803f9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'crop_suitability',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('crop_name', sa.String(length=100), nullable=False),
        sa.Column('state', sa.String(length=100), nullable=False),
        sa.Column('district', sa.String(length=100), nullable=False),
        sa.Column('soil_type', sa.String(length=50), nullable=False),
        sa.Column('water_source', sa.String(length=50), nullable=False),
        sa.Column('min_ph', sa.Numeric(precision=4, scale=2), nullable=True),
        sa.Column('max_ph', sa.Numeric(precision=4, scale=2), nullable=True),
        sa.Column('growing_season', sa.String(length=50), nullable=True),
        sa.Column('source_reference', sa.String(length=255), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_crop_suitability_id'), 'crop_suitability', ['id'], unique=False)
    op.create_index(op.f('ix_crop_suitability_crop_name'), 'crop_suitability', ['crop_name'], unique=False)
    op.create_index(op.f('ix_crop_suitability_state'), 'crop_suitability', ['state'], unique=False)
    op.create_index(op.f('ix_crop_suitability_district'), 'crop_suitability', ['district'], unique=False)

    op.create_table(
        'crop_costs',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('crop_name', sa.String(length=100), nullable=False),
        sa.Column('state', sa.String(length=100), nullable=False),
        sa.Column('district', sa.String(length=100), nullable=False),
        sa.Column('seed_cost_per_acre', sa.Numeric(precision=10, scale=2), nullable=False, server_default='0.00'),
        sa.Column('fertilizer_cost_per_acre', sa.Numeric(precision=10, scale=2), nullable=False, server_default='0.00'),
        sa.Column('labor_cost_per_acre', sa.Numeric(precision=10, scale=2), nullable=False, server_default='0.00'),
        sa.Column('irrigation_cost_per_acre', sa.Numeric(precision=10, scale=2), nullable=False, server_default='0.00'),
        sa.Column('expected_yield_quintals_per_acre', sa.Numeric(precision=8, scale=2), nullable=False, server_default='0.00'),
        sa.Column('source_reference', sa.String(length=255), nullable=True),
        sa.Column('last_updated', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_crop_costs_id'), 'crop_costs', ['id'], unique=False)
    op.create_index(op.f('ix_crop_costs_crop_name'), 'crop_costs', ['crop_name'], unique=False)
    op.create_index(op.f('ix_crop_costs_state'), 'crop_costs', ['state'], unique=False)
    op.create_index(op.f('ix_crop_costs_district'), 'crop_costs', ['district'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_crop_costs_district'), table_name='crop_costs')
    op.drop_index(op.f('ix_crop_costs_state'), table_name='crop_costs')
    op.drop_index(op.f('ix_crop_costs_crop_name'), table_name='crop_costs')
    op.drop_index(op.f('ix_crop_costs_id'), table_name='crop_costs')
    op.drop_table('crop_costs')

    op.drop_index(op.f('ix_crop_suitability_district'), table_name='crop_suitability')
    op.drop_index(op.f('ix_crop_suitability_state'), table_name='crop_suitability')
    op.drop_index(op.f('ix_crop_suitability_crop_name'), table_name='crop_suitability')
    op.drop_index(op.f('ix_crop_suitability_id'), table_name='crop_suitability')
    op.drop_table('crop_suitability')
