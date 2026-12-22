"""Link admissions to enrolled students without rewriting historical applications."""
from alembic import op
revision = "admission20261208_link"
down_revision = "b304b0cb7e2c"
branch_labels = None
depends_on = "tutor20260905"

def upgrade():
    op.execute("ALTER TABLE admission_applications ADD COLUMN IF NOT EXISTS enrolled_student_id uuid REFERENCES students(id) ON DELETE RESTRICT")
    # Fresh installations already include the link from Tutor model metadata.
    op.execute("""
    DO $$ BEGIN
        IF NOT EXISTS (SELECT 1 FROM pg_constraint
                       WHERE conrelid = 'admission_applications'::regclass
                         AND conname = 'uq_admission_school_student') THEN
            ALTER TABLE admission_applications ADD CONSTRAINT uq_admission_school_student UNIQUE (school_id, enrolled_student_id);
        END IF;
    END $$;
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_admission_applications_enrolled_student_id ON admission_applications(enrolled_student_id)")

def downgrade():
    op.execute("ALTER TABLE admission_applications DROP COLUMN enrolled_student_id")
