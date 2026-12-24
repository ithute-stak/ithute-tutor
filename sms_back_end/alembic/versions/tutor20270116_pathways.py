"""Learner requests, credit decisions and invoicing links."""
from alembic import op

revision = "tutor20270116_pathways"
down_revision = "tutor20270115_programmes"
branch_labels = depends_on = None
tables = ("course_requests", "course_awards", "course_bills")


def upgrade():
    op.execute("""CREATE TABLE course_requests (
        school_id uuid NOT NULL, id uuid NOT NULL, placement uuid NOT NULL REFERENCES student_enrollments(id),
        course uuid NOT NULL, data jsonb NOT NULL, status text NOT NULL DEFAULT 'pending',
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(), PRIMARY KEY(school_id,id),
        FOREIGN KEY(school_id,course) REFERENCES course_offerings(school_id,id))""")
    op.execute("""CREATE UNIQUE INDEX pending_course_request ON course_requests(school_id,placement)
        WHERE status='pending'""")
    for name in ("course_awards", "course_bills"):
        extra = "invoice uuid UNIQUE NOT NULL REFERENCES fee_invoices(id)" if name == "course_bills" else "data jsonb NOT NULL"
        op.execute(f"""CREATE TABLE {name} (
            school_id uuid NOT NULL, placement uuid NOT NULL, revision integer NOT NULL,
            actor uuid NOT NULL REFERENCES users(id), created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            {extra}, PRIMARY KEY(school_id,placement),
            FOREIGN KEY(school_id,placement,revision) REFERENCES subject_registrations(school_id,placement,revision))""")
    for table in tables:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        scope = "school_id = nullif(current_setting('app.tutor_school_id',true),'')::uuid"
        op.execute(f"CREATE POLICY tutor_workspace ON {table} USING ({scope}) WITH CHECK ({scope})")


def downgrade():
    for table in reversed(tables):
        op.execute(f"DROP TABLE {table}")
