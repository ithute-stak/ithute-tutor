"""Private application evidence and opt-in intake per school."""
from alembic import op

revision = "tutor20261230_admissions"
down_revision = "tutor20261229_platform"
branch_labels = depends_on = None


def upgrade():
    op.execute("ALTER TABLE admission_applications ADD COLUMN IF NOT EXISTS intake json")
    op.execute("""CREATE TABLE school_intakes (
        school_id uuid PRIMARY KEY REFERENCES schools(id), enabled boolean NOT NULL DEFAULT false,
        checklist jsonb NOT NULL, revision integer NOT NULL DEFAULT 1)""")
    op.execute("""CREATE TABLE application_evidence (
        id uuid PRIMARY KEY, school_id uuid NOT NULL REFERENCES schools(id),
        application_id uuid NOT NULL REFERENCES admission_applications(id) ON DELETE CASCADE,
        label text NOT NULL, kind text NOT NULL, content bytea NOT NULL,
        status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','verified','rejected')),
        reviewer uuid REFERENCES users(id), reviewed_at timestamptz, reason text,
        UNIQUE (school_id,application_id,label))""")
    for table in ("school_intakes", "application_evidence"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        scope = "school_id = nullif(current_setting('app.tutor_school_id',true),'')::uuid"
        op.execute(f"CREATE POLICY tutor_workspace ON {table} USING ({scope}) WITH CHECK ({scope})")


def downgrade():
    op.execute("DROP TABLE application_evidence, school_intakes")
    op.execute("ALTER TABLE admission_applications DROP COLUMN intake")
