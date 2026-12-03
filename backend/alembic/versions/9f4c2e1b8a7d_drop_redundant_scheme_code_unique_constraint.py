"""drop_redundant_scheme_code_unique_constraint

Revision ID: 9f4c2e1b8a7d
Revises: d2aca55c32fa
Create Date: 2026-12-03 21:05:00.000000

"""
from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "9f4c2e1b8a7d"
down_revision: Union[str, Sequence[str], None] = "d2aca55c32fa"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Drop redundant unnamed PostgreSQL unique constraint on government_schemes.code.

    Uniqueness of government_schemes.code remains strictly enforced by unique index
    ix_government_schemes_code across both SQLite and PostgreSQL.
    """
    conn = op.get_bind()
    if conn.dialect.name != "postgresql":
        return

    if context.is_offline_mode():
        op.drop_constraint("government_schemes_code_key", "government_schemes", type_="unique")
        return

    inspector = sa.inspect(conn)
    uc_names = {uc.get("name") for uc in inspector.get_unique_constraints("government_schemes")}
    if "government_schemes_code_key" in uc_names:
        op.drop_constraint("government_schemes_code_key", "government_schemes", type_="unique")


def downgrade() -> None:
    """Restore PostgreSQL government_schemes_code_key unique constraint if missing."""
    conn = op.get_bind()
    if conn.dialect.name != "postgresql":
        return

    if context.is_offline_mode():
        op.create_unique_constraint("government_schemes_code_key", "government_schemes", ["code"])
        return

    inspector = sa.inspect(conn)
    uc_names = {uc.get("name") for uc in inspector.get_unique_constraints("government_schemes")}
    if "government_schemes_code_key" not in uc_names:
        op.create_unique_constraint("government_schemes_code_key", "government_schemes", ["code"])
