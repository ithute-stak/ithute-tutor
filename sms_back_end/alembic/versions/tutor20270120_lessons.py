"""Separate lesson marks from statutory daily attendance."""
from alembic import op

revision = "tutor20270120_lessons"
down_revision = "tutor20270119_leave"
branch_labels = depends_on = None


def upgrade():
    op.execute("""CREATE TABLE lesson_attendance (
        school_id uuid REFERENCES schools(id), period uuid, original date, student uuid REFERENCES students(id),
        day date NOT NULL, classroom uuid NOT NULL, assignment uuid NOT NULL, subject text NOT NULL,
        starts time NOT NULL, ends time NOT NULL, actor uuid NOT NULL REFERENCES users(id),
        status text NOT NULL CHECK(status IN ('present','absent','late','excused')),
        revision integer NOT NULL, updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        PRIMARY KEY(school_id,period,original,student))""")
    op.execute("CREATE INDEX lesson_register ON lesson_attendance(school_id,classroom,day)")
    op.execute("ALTER TABLE lesson_attendance ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE lesson_attendance FORCE ROW LEVEL SECURITY")
    scope = "school_id = nullif(current_setting('app.tutor_school_id',true),'')::uuid"
    op.execute(f"CREATE POLICY tutor_workspace ON lesson_attendance USING ({scope}) WITH CHECK ({scope})")


def downgrade():
    op.execute("DROP TABLE lesson_attendance")
