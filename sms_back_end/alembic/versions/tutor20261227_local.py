"""Explicitly provisioned school credentials, separate from legacy and central users."""
from alembic import op

revision = "tutor20261227_local"
down_revision = "tutor20261226_invoices"
branch_labels = depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE tutor_local_accounts (
          user_id uuid PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
          email text UNIQUE NOT NULL CHECK(email=lower(email)),
          password_hash text,
          invite_digest text UNIQUE,
          invite_expires timestamptz,
          session_digest text UNIQUE,
          expires_at timestamptz,
          enabled boolean NOT NULL DEFAULT true
        )
    """)


def downgrade():
    op.execute("DROP TABLE tutor_local_accounts")
