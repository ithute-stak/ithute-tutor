"""Add anonymous Ithute School market research responses."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "market20261207"
down_revision = "tutor20260905"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table("ithute_market_research",
        sa.Column("id", UUID(as_uuid=False), primary_key=True),
        sa.Column("answers", JSONB, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()))

def downgrade():
    op.drop_table("ithute_market_research")
