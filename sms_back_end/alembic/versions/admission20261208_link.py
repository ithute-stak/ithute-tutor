"""Link admissions to enrolled students without rewriting historical applications."""
from alembic import op
revision = "admission20261208_link"
down_revision = "b304b0cb7e2c"
branch_labels = None
depends_on = None

def upgrade():
    op.execute("ALTER TABLE admission_applications ADD COLUMN enrolled_student_id uuid REFERENCES students(id) ON DELETE RESTRICT")
    op.execute("ALTER TABLE admission_applications ADD CONSTRAINT uq_admission_school_student UNIQUE (school_id, enrolled_student_id)")
    op.execute("CREATE INDEX ix_admission_applications_enrolled_student_id ON admission_applications(enrolled_student_id)")

def downgrade():
    op.execute("ALTER TABLE admission_applications DROP COLUMN enrolled_student_id")
