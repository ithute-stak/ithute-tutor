"""Campus feasibility evidence, independent from survey responses."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
revision = "market20261207_sites"
down_revision = "market20261207_contacts"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table("ithute_market_sites",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("assessment", JSONB, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))

def downgrade():
    op.drop_table("ithute_market_sites")
