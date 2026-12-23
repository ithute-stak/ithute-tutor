"""Tenant-scoped outbox for reviewed class publications."""
from alembic import op

revision = "tutor20270108_report_mail"
down_revision = "tutor20270107_reports"
branch_labels = depends_on = None


def upgrade():
    op.execute("""CREATE TABLE tutor_report_mail (
        school_id uuid NOT NULL, student_id uuid NOT NULL, term_id uuid NOT NULL,
        guardian_id uuid REFERENCES users(id) ON DELETE CASCADE,
        published_at timestamptz NOT NULL, address_digest text NOT NULL,
        state text NOT NULL DEFAULT 'queued', attempts integer NOT NULL DEFAULT 0,
        due timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (school_id,student_id,term_id,guardian_id,published_at),
        FOREIGN KEY (school_id,student_id,term_id) REFERENCES tutor_report_review ON DELETE CASCADE)""")
    op.execute("CREATE INDEX tutor_report_pending ON tutor_report_mail(school_id,due) WHERE state='queued'")
    op.execute("ALTER TABLE tutor_report_mail ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE tutor_report_mail FORCE ROW LEVEL SECURITY")
    scope = "school_id = nullif(current_setting('app.tutor_school_id',true),'')::uuid"
    op.execute(f"CREATE POLICY tutor_workspace ON tutor_report_mail USING ({scope}) WITH CHECK ({scope})")


def downgrade():
    op.execute("DROP TABLE tutor_report_mail")
