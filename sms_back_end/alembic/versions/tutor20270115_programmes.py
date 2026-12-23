"""Opt-in course offerings and immutable registration snapshots."""
from alembic import op

revision = "tutor20270115_programmes"
down_revision = "tutor20270114_records"
branch_labels = depends_on = None
tables = ("course_offerings", "subject_registrations")


def upgrade():
    op.execute("""CREATE TABLE course_offerings (
        school_id uuid REFERENCES schools(id), id uuid, revision integer NOT NULL,
        data jsonb NOT NULL, PRIMARY KEY(school_id,id))""")
    op.execute("""CREATE TABLE subject_registrations (
        school_id uuid NOT NULL, placement uuid REFERENCES student_enrollments(id),
        revision integer NOT NULL, course uuid, snapshot jsonb NOT NULL,
        actor uuid NOT NULL REFERENCES users(id), approved_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY(school_id,placement,revision),
        FOREIGN KEY(school_id,course) REFERENCES course_offerings(school_id,id))""")
    for table in tables:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        scope = "school_id = nullif(current_setting('app.tutor_school_id',true),'')::uuid"
        op.execute(f"CREATE POLICY tutor_workspace ON {table} USING ({scope}) WITH CHECK ({scope})")


def downgrade():
    for table in reversed(tables):
        op.execute(f"DROP TABLE {table}")
