"""School-owned profile definitions and records. No backfill of shared identities."""
from alembic import op

revision = "tutor20270114_records"
down_revision = "tutor20270113_applicant"
branch_labels = depends_on = None

tables = ("record_settings", "school_records", "learner_siblings", "learner_journal")


def upgrade():
    op.execute("""CREATE TABLE record_settings (
        school_id uuid PRIMARY KEY REFERENCES schools(id), revision integer NOT NULL, settings jsonb NOT NULL)""")
    op.execute("""CREATE TABLE school_records (
        school_id uuid NOT NULL REFERENCES schools(id), kind text NOT NULL,
        target uuid NOT NULL, revision integer NOT NULL, data jsonb NOT NULL,
        PRIMARY KEY(school_id,kind,target))""")
    op.execute("""CREATE TABLE learner_siblings (
        school_id uuid NOT NULL REFERENCES schools(id), first_id uuid REFERENCES students(id),
        second_id uuid REFERENCES students(id), CHECK(first_id<second_id),
        PRIMARY KEY(school_id,first_id,second_id))""")
    op.execute("""CREATE TABLE learner_journal (
        school_id uuid NOT NULL REFERENCES schools(id), learner uuid REFERENCES students(id),
        id uuid PRIMARY KEY, actor uuid NOT NULL REFERENCES users(id), day date NOT NULL,
        entry text NOT NULL, created_at timestamptz NOT NULL DEFAULT now())""")
    op.execute("CREATE INDEX learner_journal_by_school ON learner_journal(school_id,learner,day)")
    for table in tables:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        scope = "school_id = nullif(current_setting('app.tutor_school_id',true),'')::uuid"
        op.execute(f"CREATE POLICY tutor_workspace ON {table} USING ({scope}) WITH CHECK ({scope})")


def downgrade():
    for table in reversed(tables):
        op.execute(f"DROP TABLE {table}")
