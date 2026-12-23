"""Queue school user invitations without storing activation tokens in plain text."""
from alembic import op

revision = "tutor20270105_activation"
down_revision = "tutor20270104_offers"
branch_labels = depends_on = None


def upgrade():
    op.execute("""ALTER TABLE tutor_local_accounts
        ADD COLUMN activation_pending boolean NOT NULL DEFAULT false,
        ADD COLUMN activation_requested timestamptz""")


def downgrade():
    op.execute("ALTER TABLE tutor_local_accounts DROP COLUMN activation_pending, DROP COLUMN activation_requested")
