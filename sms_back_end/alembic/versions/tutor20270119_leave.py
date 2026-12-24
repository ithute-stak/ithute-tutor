"""Opt-in learner leave and reversible daily attendance changes."""
from alembic import op

revision = "tutor20270119_leave"
down_revision = "tutor20270118_schedule"
branch_labels = depends_on = None
tables = ("learner_leave_rules", "learner_leave", "leave_marks")


def upgrade():
    op.execute("""CREATE TABLE learner_leave_rules (
        school_id uuid PRIMARY KEY REFERENCES schools(id), data jsonb NOT NULL)""")
    op.execute("""CREATE TABLE learner_leave (
        school_id uuid REFERENCES schools(id), id uuid, student uuid NOT NULL REFERENCES students(id),
        requester uuid NOT NULL REFERENCES users(id), category text NOT NULL, reason text NOT NULL,
        starts date NOT NULL, ends date NOT NULL, days date[] NOT NULL, status text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(), PRIMARY KEY(school_id,id))""")
    op.execute("CREATE INDEX leave_student ON learner_leave(school_id,student,status)")
    op.execute("""CREATE TABLE leave_marks (
        school_id uuid, request uuid NOT NULL, attendance uuid REFERENCES student_attendance(id),
        restore_absence boolean NOT NULL, PRIMARY KEY(school_id,attendance),
        FOREIGN KEY(school_id,request) REFERENCES learner_leave(school_id,id))""")
    for table in tables:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        scope = "school_id = nullif(current_setting('app.tutor_school_id',true),'')::uuid"
        op.execute(f"CREATE POLICY tutor_workspace ON {table} USING ({scope}) WITH CHECK ({scope})")


def downgrade():
    for table in reversed(tables):
        op.execute(f"DROP TABLE {table}")
