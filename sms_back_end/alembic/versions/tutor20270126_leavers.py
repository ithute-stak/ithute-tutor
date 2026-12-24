"""Preserve a school-local identity at departure, before learner access closes."""
from alembic import op

revision = "tutor20270126_leavers"
down_revision = "tutor20270125_fee_runs"
branch_labels = depends_on = None


def upgrade():
    op.execute("ALTER TABLE student_enrollments ADD COLUMN IF NOT EXISTS departure_identity jsonb")


def downgrade():
    op.execute("SET LOCAL row_security = off")
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM student_enrollments WHERE departure_identity IS NOT NULL) THEN
            RAISE EXCEPTION 'Preserve departure identities before downgrade';
        END IF;
    END $$""")
    op.execute("ALTER TABLE student_enrollments DROP COLUMN departure_identity")
