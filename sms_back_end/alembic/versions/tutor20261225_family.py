"""Scope family links to their verifying school and isolate practice evidence."""
from alembic import op

revision = "tutor20261225_family"
down_revision = "tutor20261224_services"
branch_labels = depends_on = None

SID = "nullif(current_setting('app.tutor_school_id', true),'')::uuid"
CURRENT = f"""EXISTS (SELECT 1 FROM student_enrollments e WHERE e.school_id={SID}
    AND e.student_id=parent_students.student_id AND e.is_current AND e.status='active')"""


def upgrade():
    # Backfill only one unambiguous common school. Unresolved links stay invisible.
    op.execute(f"""
        ALTER TABLE parent_students ADD COLUMN school_id uuid REFERENCES schools(id);
        ALTER TABLE parent_students DROP CONSTRAINT uix_parent_student;
        ALTER TABLE parent_students ADD CONSTRAINT uix_parent_student UNIQUE (school_id,parent_id,student_id);
        ALTER TABLE parent_students NO FORCE ROW LEVEL SECURITY;
        ALTER TABLE student_enrollments NO FORCE ROW LEVEL SECURITY;
        ALTER TABLE school_memberships NO FORCE ROW LEVEL SECURITY;
        UPDATE parent_students p SET school_id=(
            SELECT (array_agg(DISTINCT e.school_id))[1] FROM student_enrollments e
            JOIN school_memberships m ON m.school_id=e.school_id AND m.user_id=p.parent_id
            WHERE e.student_id=p.student_id AND e.is_current AND e.status='active' AND m.is_active
                AND m.role IN ('guardian','parent')
                AND NOT EXISTS (SELECT 1 FROM student_enrollments h
                    WHERE h.student_id=e.student_id AND h.school_id<>e.school_id)
            HAVING count(DISTINCT e.school_id)=1);
        ALTER TABLE student_enrollments FORCE ROW LEVEL SECURITY;
        ALTER TABLE school_memberships FORCE ROW LEVEL SECURITY;
        ALTER TABLE parent_students FORCE ROW LEVEL SECURITY;
        ALTER POLICY tutor_workspace ON parent_students USING (school_id={SID} AND {CURRENT})
            WITH CHECK (school_id={SID} AND {CURRENT});
        CREATE TABLE tutor_practice (
            school_id uuid NOT NULL REFERENCES schools(id),
            student_id uuid NOT NULL REFERENCES students(id),
            question_id uuid NOT NULL REFERENCES question_bank_items(id) ON DELETE CASCADE,
            practice_day date NOT NULL, correct boolean NOT NULL,
            PRIMARY KEY(school_id,student_id,question_id,practice_day)
        );
        ALTER TABLE tutor_practice ENABLE ROW LEVEL SECURITY;
        ALTER TABLE tutor_practice FORCE ROW LEVEL SECURITY;
        CREATE POLICY tutor_workspace ON tutor_practice USING (school_id={SID});
    """)


def downgrade():
    raise RuntimeError("Restore the pre-migration backup to avoid merging school-specific family permissions.")
