"""School password recovery is separate from invitation and login."""
from alembic import op

revision = "tutor20261231_recovery"
down_revision = "tutor20261230_admissions"
branch_labels = depends_on = None


def upgrade():
    op.execute("""ALTER TABLE tutor_local_accounts
        ADD COLUMN reset_pending boolean NOT NULL DEFAULT false,
        ADD COLUMN reset_requested timestamptz,
        ADD COLUMN reset_digest text UNIQUE,
        ADD COLUMN reset_expires timestamptz""")


def downgrade():
    op.execute("""ALTER TABLE tutor_local_accounts DROP COLUMN reset_pending, DROP COLUMN reset_requested,
        DROP COLUMN reset_digest, DROP COLUMN reset_expires""")
