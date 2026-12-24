"""School fee planning. No invoice or payment changes."""
from alembic import op

revision = "tutor20270124_fee_drafts"
down_revision = "tutor20270123_quizzes"
branch_labels = depends_on = None


def upgrade():
    op.execute("""CREATE TABLE fee_drafts (
        school_id uuid REFERENCES schools(id), id uuid, revision integer CHECK (revision > 0),
        actor uuid NOT NULL REFERENCES users(id), saved_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        plan jsonb NOT NULL, preview jsonb NOT NULL, PRIMARY KEY(school_id,id,revision))""")
    op.execute("ALTER TABLE fee_drafts ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE fee_drafts FORCE ROW LEVEL SECURITY")
    scope = "school_id = nullif(current_setting('app.tutor_school_id',true),'')::uuid"
    op.execute(f"CREATE POLICY fee_read ON fee_drafts FOR SELECT USING ({scope})")
    op.execute(f"CREATE POLICY fee_append ON fee_drafts FOR INSERT WITH CHECK ({scope})")


def downgrade():
    op.execute("DROP TABLE fee_drafts")
