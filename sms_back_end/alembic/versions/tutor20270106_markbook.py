"""Link published coursework to assessments without importing historical grades."""
from alembic import op

revision = "tutor20270106_markbook"
down_revision = "tutor20270105_activation"
branch_labels = depends_on = None


def upgrade():
    op.execute("""ALTER TABLE assignments
        ADD COLUMN IF NOT EXISTS assessment_id uuid UNIQUE REFERENCES assessments(id),
        ADD COLUMN IF NOT EXISTS mark_date date,
        ADD COLUMN IF NOT EXISTS weight numeric(7,4) NOT NULL DEFAULT 1 CHECK (weight > 0)""")
    op.execute("ALTER TABLE assessments ADD COLUMN IF NOT EXISTS quiz_open boolean NOT NULL DEFAULT false")
    op.execute("""ALTER TABLE assessment_results ADD COLUMN IF NOT EXISTS grade_source varchar(16)
        CHECK (grade_source IN ('assignment','quiz'))""")


def downgrade():
    op.execute("ALTER TABLE assessment_results DROP COLUMN grade_source")
    op.execute("ALTER TABLE assessments DROP COLUMN quiz_open")
    op.execute("ALTER TABLE assignments DROP COLUMN assessment_id, DROP COLUMN mark_date, DROP COLUMN weight")
