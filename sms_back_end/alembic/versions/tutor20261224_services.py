"""School subscriptions and support correspondence."""
from alembic import op

revision = "tutor20261224_services"
down_revision = "tutor20261223_isolation"
branch_labels = depends_on = None


def upgrade():
    op.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS uq_tutor_register_school_day
            ON student_attendance(school_id, student_id, attendance_date);
        CREATE TABLE tutor_services (
            school_id uuid PRIMARY KEY REFERENCES schools(id) ON DELETE CASCADE,
            package text NOT NULL, expires date, modules text[] NOT NULL,
            version integer NOT NULL
        );
        CREATE TABLE tutor_tickets (
            id uuid PRIMARY KEY, school_id uuid NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
            author uuid NOT NULL REFERENCES users(id), message text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(), reply text, answered_at timestamptz,
            responder uuid REFERENCES users(id)
        );
        CREATE INDEX tutor_ticket_queue ON tutor_tickets(school_id, created_at DESC)
    """)
    for table in ("tutor_services", "tutor_tickets"):
        op.execute(f"""
            ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
            ALTER TABLE {table} FORCE ROW LEVEL SECURITY;
            CREATE POLICY school_scope ON {table}
            USING (school_id = nullif(current_setting('app.tutor_school_id', true),'')::uuid)
        """)


def downgrade():
    op.execute("DROP INDEX IF EXISTS uq_tutor_register_school_day")
    op.execute("DROP TABLE tutor_tickets, tutor_services")
