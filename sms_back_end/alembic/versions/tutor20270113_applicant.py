"""Private applicant sessions and drafts, school policy, and terminal offer states."""
from alembic import op

revision = "tutor20270113_applicant"
down_revision = "tutor20270112_registers"
branch_labels = depends_on = None

tables = ("applicant_policy", "applicant_access", "applicant_drafts")


def statuses(extra):
    op.execute(f"""ALTER TABLE admission_applications DROP CONSTRAINT ck_admission_application_status,
        ADD CONSTRAINT ck_admission_application_status CHECK (status IN
        ('draft','submitted','under_review','accepted','waitlisted','rejected','enrolled','declined'{extra}))""")


def upgrade():
    statuses(",'expired','withdrawn'")
    op.execute("""CREATE TABLE applicant_policy (
        school_id uuid PRIMARY KEY REFERENCES schools(id), revision integer NOT NULL, rules jsonb NOT NULL)""")
    op.execute("""CREATE TABLE applicant_access (
        school_id uuid REFERENCES schools(id), email text, requested timestamptz NOT NULL,
        pending boolean NOT NULL DEFAULT true, code_hash text, code_until timestamptz,
        attempts integer NOT NULL DEFAULT 0, session_hash text, session_until timestamptz,
        PRIMARY KEY(school_id,email), UNIQUE(school_id,session_hash))""")
    op.execute("""CREATE TABLE applicant_drafts (
        school_id uuid REFERENCES schools(id), id uuid, email text NOT NULL, revision integer NOT NULL,
        data jsonb NOT NULL, expires timestamptz NOT NULL, PRIMARY KEY(school_id,id))""")
    for table in tables:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        scope = "school_id = nullif(current_setting('app.tutor_school_id',true),'')::uuid"
        op.execute(f"CREATE POLICY tutor_workspace ON {table} USING ({scope}) WITH CHECK ({scope})")


def downgrade():
    statuses("")
    for table in reversed(tables):
        op.execute(f"DROP TABLE {table}")
