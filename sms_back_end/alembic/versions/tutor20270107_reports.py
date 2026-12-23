"""Private school report artwork, review notes and published PDF snapshots."""
from alembic import op

revision = "tutor20270107_reports"
down_revision = "tutor20270106_markbook"
branch_labels = depends_on = None


def upgrade():
    op.execute("""CREATE TABLE tutor_report_style (
        school_id uuid PRIMARY KEY REFERENCES schools(id) ON DELETE CASCADE,
        revision integer NOT NULL, style jsonb NOT NULL)""")
    op.execute("""CREATE TABLE tutor_report_review (
        school_id uuid REFERENCES schools(id) ON DELETE CASCADE,
        student_id uuid REFERENCES students(id) ON DELETE CASCADE,
        term_id uuid REFERENCES academic_terms(id) ON DELETE CASCADE,
        revision integer NOT NULL DEFAULT 0, draft jsonb NOT NULL DEFAULT '{}',
        published bytea, published_at timestamptz, published_by uuid REFERENCES users(id),
        PRIMARY KEY(school_id,student_id,term_id))""")
    scope = "school_id = nullif(current_setting('app.tutor_school_id',true),'')::uuid"
    for table in ("tutor_report_style", "tutor_report_review"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tutor_workspace ON {table} USING ({scope}) WITH CHECK ({scope})")


def downgrade():
    op.execute("DROP TABLE tutor_report_review")
    op.execute("DROP TABLE tutor_report_style")
