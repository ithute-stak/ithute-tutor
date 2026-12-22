"""Protect private school records using the existing schools.id identity.

Shared learning, transfer history, identity and financial tables have separate
access rules and are intentionally outside this initial group.
"""
from alembic import op

revision = "tutor20261222_school_rls"
down_revision = ("admission20261208_link", "market20261213_staff_status")
branch_labels = None
depends_on = None

TABLES = (
    "admission_applications", "student_documents", "student_health_records",
    "discipline_incidents", "school_calendar_events", "library_books",
    "library_loans", "transport_routes", "transport_assignments", "inventory_assets",
    "staff_leave_requests", "suppliers", "purchase_orders", "school_expenses",
    "lessons", "assignments", "assignment_submissions", "question_bank_items",
    "mastery_records", "study_plans", "quiz_attempts", "teaching_assignments",
    "timetable_entries",
)


def upgrade():
    predicate = "school_id = NULLIF(current_setting('app.tutor_school_id', true), '')::uuid"
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tutor_workspace ON {table} FOR ALL "
                   f"USING ({predicate}) WITH CHECK ({predicate})")


def downgrade():
    for table in reversed(TABLES):
        op.execute(f"DROP POLICY tutor_workspace ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
