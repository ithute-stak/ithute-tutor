"""Capture delivery rules at opening and keep resumable, school-scoped attempts."""
from alembic import op

revision = "tutor20270123_quizzes"
down_revision = "tutor20270122_paths"
branch_labels = depends_on = None


def upgrade():
    op.execute("ALTER TABLE assessments ADD COLUMN IF NOT EXISTS quiz_policy json")
    op.execute("""ALTER TABLE quiz_attempts ADD COLUMN IF NOT EXISTS deadline timestamptz,
        ADD COLUMN IF NOT EXISTS draft json, ADD COLUMN IF NOT EXISTS draft_version integer NOT NULL DEFAULT 0,
        ADD COLUMN IF NOT EXISTS timed_out boolean NOT NULL DEFAULT false,
        ADD COLUMN IF NOT EXISTS grade_score numeric(10,2), ADD COLUMN IF NOT EXISTS passed boolean""")
    op.execute("""CREATE INDEX quiz_expiry ON quiz_attempts(school_id,deadline)
                  WHERE status='in_progress' AND deadline IS NOT NULL""")


def downgrade():
    op.execute("DROP INDEX quiz_expiry")
    op.execute("""ALTER TABLE quiz_attempts DROP COLUMN deadline, DROP COLUMN draft,
        DROP COLUMN draft_version, DROP COLUMN timed_out, DROP COLUMN grade_score, DROP COLUMN passed""")
    op.execute("ALTER TABLE assessments DROP COLUMN quiz_policy")
