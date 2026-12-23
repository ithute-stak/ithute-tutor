"""Private guardian activity and queued report reminders per published version."""
from alembic import op

revision = "tutor20270109_tracking"
down_revision = "tutor20270108_report_mail"
branch_labels = depends_on = None


def upgrade():
    op.execute("ALTER TABLE tutor_report_mail ADD COLUMN accepted_at timestamptz")
    op.execute("""CREATE TABLE tutor_report_activity (
        school_id uuid NOT NULL, student_id uuid NOT NULL, term_id uuid NOT NULL,
        guardian_id uuid REFERENCES users(id) ON DELETE CASCADE,
        published_at timestamptz NOT NULL, confirmed_at timestamptz, opened_at timestamptz,
        downloaded_at timestamptz, requested_at timestamptz, reminded_at timestamptz,
        address_digest text, state text, attempts integer DEFAULT 0 NOT NULL, due timestamptz,
        PRIMARY KEY(school_id,student_id,term_id,guardian_id,published_at),
        FOREIGN KEY(school_id,student_id,term_id) REFERENCES tutor_report_review ON DELETE CASCADE)""")
    op.execute("CREATE INDEX tutor_reminders ON tutor_report_activity(school_id,due) WHERE state='queued'")
    op.execute("ALTER TABLE tutor_report_activity ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE tutor_report_activity FORCE ROW LEVEL SECURITY")
    scope = "school_id = nullif(current_setting('app.tutor_school_id',true),'')::uuid"
    op.execute(f"CREATE POLICY tutor_workspace ON tutor_report_activity USING ({scope}) WITH CHECK ({scope})")


def downgrade():
    op.execute("DROP TABLE tutor_report_activity")
    op.execute("ALTER TABLE tutor_report_mail DROP COLUMN accepted_at")
