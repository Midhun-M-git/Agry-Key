"""Track live matured forecast accuracy."""
from alembic import op
import sqlalchemy as sa

revision="d8479c02aa13"
down_revision="ca847b160c93"
branch_labels=None
depends_on=None

def upgrade():
    op.add_column("forecast_model_versions",sa.Column("matured_forecasts",sa.Integer(),nullable=False,server_default="0"))
    op.add_column("forecast_model_versions",sa.Column("observed_mae",sa.Float(),nullable=True))

def downgrade():
    op.drop_column("forecast_model_versions","observed_mae")
    op.drop_column("forecast_model_versions","matured_forecasts")
