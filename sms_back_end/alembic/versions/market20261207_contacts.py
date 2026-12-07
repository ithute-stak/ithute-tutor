"""Optional research contact details, separated from survey answers."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = "market20261207_contacts"
down_revision = "market20261207"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table(
        "ithute_market_research_contacts",
        sa.Column("response_id", UUID(as_uuid=False), sa.ForeignKey("ithute_market_research.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("full_name", sa.String(120), nullable=False),
        sa.Column("phone", sa.String(12), nullable=False),
        sa.Column("consent_version", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

def downgrade():
    op.drop_table("ithute_market_research_contacts")
