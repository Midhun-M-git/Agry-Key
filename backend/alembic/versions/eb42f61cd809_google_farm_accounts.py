"""Allow a verified Google identity instead of a phone number."""
import sqlalchemy as sa
from alembic import op

revision = "eb42f61cd809"
down_revision = "da31e50bc7f8"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("users") as batch:
        batch.alter_column("phone_number", existing_type=sa.String(20), nullable=True)
        batch.add_column(sa.Column("google_subject", sa.String(255), nullable=True))
        batch.create_index("ix_users_google_subject", ["google_subject"], unique=True)
        batch.create_check_constraint("ck_users_identity", "phone_number IS NOT NULL OR google_subject IS NOT NULL")


def downgrade():
    if op.get_bind().execute(sa.text("SELECT 1 FROM users WHERE google_subject IS NOT NULL LIMIT 1")).first():
        raise RuntimeError("Migrate linked Google accounts before removing their sign-in method")
    with op.batch_alter_table("users") as batch:
        batch.drop_constraint("ck_users_identity", type_="check")
        batch.drop_index("ix_users_google_subject")
        batch.drop_column("google_subject")
        batch.alter_column("phone_number", existing_type=sa.String(20), nullable=False)
