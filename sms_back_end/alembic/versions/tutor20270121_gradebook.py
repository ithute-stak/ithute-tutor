"""School-local, append-only mark reviews and term snapshots."""
from alembic import op

revision = "tutor20270121_gradebook"
down_revision = "tutor20270120_lessons"
branch_labels = depends_on = None


def upgrade():
    op.execute("""CREATE TABLE grade_events (
        school_id uuid REFERENCES schools(id), id uuid, actor uuid NOT NULL REFERENCES users(id),
        classroom uuid NOT NULL, term uuid NOT NULL, assessment uuid, kind text NOT NULL,
        note text NOT NULL, data jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        PRIMARY KEY(school_id,id))""")
    op.execute("CREATE INDEX grade_reviews ON grade_events(school_id,assessment,created_at DESC)")
    op.execute("CREATE INDEX grade_versions ON grade_events(school_id,classroom,term,created_at DESC)")
    op.execute("ALTER TABLE grade_events ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE grade_events FORCE ROW LEVEL SECURITY")
    scope = "school_id = nullif(current_setting('app.tutor_school_id',true),'')::uuid"
    op.execute(f"CREATE POLICY grade_read ON grade_events FOR SELECT USING ({scope})")
    op.execute(f"CREATE POLICY grade_append ON grade_events FOR INSERT WITH CHECK ({scope})")


def downgrade():
    op.execute("DROP TABLE grade_events")
