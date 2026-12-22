"""Pin the intake to a school calendar. Never infer a year from the server clock."""
from alembic import op

revision = "tutor20270101_intake_year"
down_revision = "tutor20261231_recovery"
branch_labels = depends_on = None


def upgrade():
    op.execute("ALTER TABLE student_enrollments ADD COLUMN scheduled_guardian_id uuid REFERENCES parents(id)")
    op.execute("ALTER TABLE school_intakes ADD COLUMN academic_year_id uuid REFERENCES academic_years(id)")
    op.execute("""CREATE INDEX ix_tutor_scheduled ON student_enrollments(school_id,start_date)
                  WHERE status='scheduled'""")
    op.execute("""DO $$
    DECLARE sid uuid;
    BEGIN
      FOR sid IN SELECT id FROM schools LOOP
        PERFORM set_config('app.tutor_school_id',sid::text,true);
        UPDATE school_intakes SET academic_year_id=(
            SELECT id FROM academic_years WHERE school_id=sid AND NOT is_closed LIMIT 1)
        WHERE school_id=sid AND (SELECT count(*) FROM academic_years
            WHERE school_id=sid AND NOT is_closed)=1;
      END LOOP;
      PERFORM set_config('app.tutor_school_id','',true);
    END $$""")


def downgrade():
    op.execute("ALTER TABLE student_enrollments DROP COLUMN scheduled_guardian_id")
    op.execute("DROP INDEX ix_tutor_scheduled")
    op.execute("ALTER TABLE school_intakes DROP COLUMN academic_year_id")
