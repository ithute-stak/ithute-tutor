"""Keep a separate school identity for the platform review conflict check."""
from alembic import op

revision = "tutor20261229_platform"
down_revision = "tutor20261228_review"
branch_labels = depends_on = None


def upgrade():
    op.execute("ALTER TABLE tutor_local_accounts ADD COLUMN school_identity_id uuid REFERENCES users(id)")


def downgrade():
    op.execute("ALTER TABLE tutor_local_accounts DROP COLUMN school_identity_id")
