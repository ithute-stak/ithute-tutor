"""Reversible access controls for Tutor dashboard staff."""
from alembic import op

revision = "market20261213_staff_status"
down_revision = "market20261213_admin_access"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""ALTER TABLE ithute_research_admins
        ADD COLUMN suspended boolean NOT NULL DEFAULT false,
        ADD COLUMN access_revision integer NOT NULL DEFAULT 0,
        ADD CONSTRAINT ck_tutor_manager_active CHECK (NOT (suspended AND can_manage_admins))""")
    op.execute("""CREATE TABLE ithute_research_admin_access_history (
        email varchar(254) NOT NULL REFERENCES ithute_research_admins(email),
        revision integer NOT NULL,
        suspended boolean NOT NULL,
        changed_by text NOT NULL,
        changed_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (email, revision)
    )""")


def downgrade():
    op.execute("DROP TABLE ithute_research_admin_access_history")
    op.execute("""ALTER TABLE ithute_research_admins
        DROP CONSTRAINT ck_tutor_manager_active,
        DROP COLUMN access_revision, DROP COLUMN suspended""")
