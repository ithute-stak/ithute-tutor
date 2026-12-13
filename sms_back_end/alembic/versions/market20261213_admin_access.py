"""Allow the original Tutor administrator to enrol other dashboard staff."""
from alembic import op

revision = "market20261213_admin_access"
down_revision = "market20261212_review"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""ALTER TABLE ithute_research_admins
        ADD COLUMN can_manage_admins boolean NOT NULL DEFAULT false,
        ADD COLUMN created_by text,
        ADD COLUMN created_at timestamptz""")
    # Only an unambiguous, pre-existing bootstrap account inherits this right.
    # Empty and multi-account installations require a platform super admin.
    op.execute("""UPDATE ithute_research_admins SET can_manage_admins = true
        WHERE (SELECT count(*) FROM ithute_research_admins) = 1""")
    op.execute("""CREATE UNIQUE INDEX uq_research_admin_email_normalized
        ON ithute_research_admins (lower(btrim(email)))""")


def downgrade():
    op.execute("DROP INDEX uq_research_admin_email_normalized")
    op.execute("""ALTER TABLE ithute_research_admins
        DROP COLUMN created_at, DROP COLUMN created_by, DROP COLUMN can_manage_admins""")
