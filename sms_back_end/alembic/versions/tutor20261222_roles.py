"""Bring PostgreSQL userrole in line with the school application roles."""
from alembic import op

revision = "tutor20261222_roles"
down_revision = "tutor20261222_school_rls"
branch_labels = None
depends_on = None

ROLES = (
    "accountant", "admissions_officer", "bursar", "cashier", "class_teacher",
    "counselor", "driver", "employee", "guardian", "head_of_department",
    "hostel_master", "hostel_matron", "hr_manager", "ict_manager", "lab_assistant",
    "librarian", "nurse", "payroll_officer", "prefect", "principal",
    "procurement_officer", "registrar", "security_officer", "store_keeper",
    "support_officer", "system_administrator", "transport_manager", "vice_principal",
)


def upgrade():
    for role in ROLES:
        op.execute(f"ALTER TYPE userrole ADD VALUE IF NOT EXISTS '{role}'")


def downgrade():
    # Keep enum values so existing users remain readable after rollback.
    pass
