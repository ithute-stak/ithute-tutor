"""Isolate school records and permit only supervised learner handovers."""
from alembic import op

revision = "tutor20261223_isolation"
down_revision = "tutor20261222_roles"
branch_labels = None
depends_on = None

SCHOOL = "nullif(current_setting('app.tutor_school_id', true), '')::uuid"
ACTOR = "nullif(current_setting('app.tutor_actor', true), '')::uuid"
TRANSFER = "nullif(current_setting('app.tutor_transfer', true), '')::uuid"
CLAIM = "nullif(current_setting('app.tutor_claim', true), '')"
ACCEPT = "current_setting('app.tutor_operation', true) = 'accept'"
LOCAL = f"school_id = {SCHOOL}"
DIRECT = (
    "employees", "teachers", "principals", "vice_principals", "school_admins",
    "school_class", "school_grade_subjects", "school_fee_configuration",
    "fee_invoices", "fee_payments", "notifications", "feed_posts",
    "school_contact_persons", "school_proprietors", "mpesa_transactions",
)
CHILDREN = {
    "fee_plans": ('school_fee_configuration', '"feeConfig_id"'),
    "student_credits": ("fee_payments", "source_payment_id"),
    "employee_payments": ("employees", "employee_id"),
    "employee_payrolls": ("employees", "employee_id"),
    "employee_salary_structures": ("employees", "employee_id"),
    "employee_credits": ("employees", "employee_id"),
    "feed_comments": ("feed_posts", "post_id"),
    "feed_likes": ("feed_posts", "post_id"),
    "feed_shares": ("feed_posts", "post_id"),
    "quiz_responses": ("quiz_attempts", "attempt_id"),
    "student_transfer_events": ("student_transfers", "transfer_id"),
}


def protect(table, predicate, check=None):
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tutor_workspace ON {table} USING ({predicate}) "
               f"WITH CHECK ({check or predicate})")


def allow(table, command, predicate, check=None):
    sql = f"CREATE POLICY tutor_{command.lower()} ON {table} FOR {command} USING ({predicate})"
    if check:
        sql += f" WITH CHECK ({check})"
    op.execute(sql)


def upgrade():
    # Run the legacy compatibility backfills before enforcing row policies.
    from scripts import (ensure_central_auth_schema, ensure_academic_core_schema,
                         ensure_learning_exchange_schema, ensure_student_transfer_schema)
    for module in (ensure_central_auth_schema, ensure_academic_core_schema,
                   ensure_learning_exchange_schema, ensure_student_transfer_schema):
        module.ensure_schema(op.get_bind())
    op.execute("ALTER TABLE mpesa_transactions ADD COLUMN IF NOT EXISTS school_id uuid REFERENCES schools(id)")
    op.execute("""CREATE TABLE IF NOT EXISTS tutor_access_log (
        id uuid PRIMARY KEY, school_id uuid NOT NULL REFERENCES schools(id),
        actor_id uuid NOT NULL REFERENCES users(id), subject_id uuid,
        action varchar(60) NOT NULL, details jsonb NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now())""")
    op.execute("CREATE INDEX IF NOT EXISTS ix_tutor_access_log ON tutor_access_log(school_id, created_at)")
    protect("tutor_access_log", LOCAL)
    platform = f"EXISTS (SELECT 1 FROM users u WHERE u.id={ACTOR} AND u.role='super_admin')"
    peer = f"""EXISTS (SELECT 1 FROM school_memberships m WHERE m.school_id={SCHOOL}
        AND m.user_id={ACTOR} AND m.is_active AND m.role IN ('school_admin','principal','vice_principal'))"""
    protect("learning_materials", f"{LOCAL} OR {platform}")
    allow("learning_materials", "SELECT", f"""{SCHOOL} IS NOT NULL AND visibility='public'
        AND is_active AND (moderation_status='approved' OR (moderation_status='pending' AND {peer}))""")
    allow("learning_materials", "UPDATE",
          f"visibility='public' AND moderation_status='pending' AND is_active AND {peer}",
          f"visibility='public' AND moderation_status='approved' AND approval_source='peer' AND {peer}")
    material = "EXISTS (SELECT 1 FROM learning_materials m WHERE m.id=learning_material_approvals.material_id)"
    protect("learning_material_approvals", f"({LOCAL} AND {material}) OR {platform}")
    allow("learning_material_approvals", "SELECT", material)
    allow("learning_material_approvals", "DELETE", f"""EXISTS (SELECT 1 FROM learning_materials m
        WHERE m.id=learning_material_approvals.material_id AND m.school_id={SCHOOL})""")
    protect("parent_students", f"""EXISTS (SELECT 1 FROM student_enrollments e
        WHERE e.school_id={SCHOOL} AND e.student_id=parent_students.student_id AND e.is_current)""")
    for table in DIRECT:
        protect(table, LOCAL)

    party = f"{SCHOOL} IN (source_school_id, destination_school_id)"
    claim = f"""({SCHOOL} IS NOT NULL AND code_hash = {CLAIM} AND
        destination_school_id IS NULL AND status = 'released' AND consent_confirmed)"""
    protect("student_transfers", party)
    op.execute(f"CREATE POLICY tutor_claim ON student_transfers FOR SELECT USING ({claim})")
    allow("student_transfers", "UPDATE", claim, f"{party} OR status = 'expired'")
    # Earlier accepted legs are visible only for this learner's authorized history.
    # The route derives the cutoff and learner from a verified receiving transfer.
    allow("student_transfers", "SELECT", f"""{SCHOOL} IS NOT NULL AND status='accepted'
        AND student_id = nullif(current_setting('app.tutor_history_learner',true),'')::uuid
        AND accepted_at <= nullif(current_setting('app.tutor_cutoff',true),'')::timestamp""")
    for table, (parent, key) in CHILDREN.items():
        protect(table, f"EXISTS (SELECT 1 FROM {parent} p WHERE p.id={table}.{key})")
    for table, payment, target, key in (
        ("fee_payment_allocations", "fee_payments", "fee_invoices", "invoice_id"),
        ("employee_payment_allocations", "employee_payments", "employee_payrolls", "payroll_id"),
    ):
        protect(table, f"""EXISTS (SELECT 1 FROM {payment} p WHERE p.id={table}.payment_id)
            AND EXISTS (SELECT 1 FROM {target} t WHERE t.id={table}.{key})""")

    for table in ("student_enrollments", "student_attendance", "academic_years",
                  "academic_terms", "assessments", "assessment_results", "school_memberships"):
        protect(table, LOCAL)
    transfer = f"""t.id={TRANSFER} AND t.destination_school_id={SCHOOL}
        AND t.status IN ('under_review','accepted') AND t.consent_confirmed"""
    for table in ("student_enrollments", "student_attendance", "academic_years",
                  "academic_terms", "assessments", "assessment_results", "school_memberships"):
        key = "user_id" if table == "school_memberships" else "student_id"
        student = f"t.student_id={table}.{key}"
        if table in ("academic_years", "academic_terms"):
            student = "t.status='accepted'"
        if table == "assessments":
            student = f"""{table}.is_published AND EXISTS (SELECT 1 FROM assessment_results r
                WHERE r.assessment_id=assessments.id AND r.student_id=t.student_id)"""
        source = f"t.source_school_id={table}.school_id"
        history = f"""(t.status='accepted' AND EXISTS (SELECT 1 FROM student_transfers h
            WHERE h.student_id=t.student_id AND h.status='accepted'
            AND h.accepted_at<=t.accepted_at AND h.source_school_id={table}.school_id))"""
        read = f"EXISTS (SELECT 1 FROM student_transfers t WHERE {transfer} AND {student} AND ({source} OR {history}))"
        if table == "school_memberships":
            read = f"user_id={ACTOR} OR ({ACCEPT} AND {read})"
        allow(table, "SELECT", read)
        if table in ("student_enrollments", "school_memberships"):
            write = f"""{ACCEPT} AND EXISTS (SELECT 1 FROM student_transfers t
                WHERE {transfer} AND t.status='under_review' AND {student} AND {source})"""
            closed = "NOT is_active AND role='student'" if table == "school_memberships" else "NOT is_current AND status='transferred'"
            allow(table, "UPDATE", write, f"{write} AND {closed}")

    for table in ("persons", "students"):
        member = f"""EXISTS (SELECT 1 FROM school_memberships m WHERE m.user_id={table}.id
                     AND m.school_id={SCHOOL} AND m.is_active)"""
        # Inserts precede membership creation inside student/staff registration.
        new = f"EXISTS (SELECT 1 FROM users u WHERE u.id={table}.id AND u.school_id={SCHOOL})"
        protect(table, member, member)
        op.execute(f"CREATE POLICY tutor_insert ON {table} FOR INSERT WITH CHECK ({new})")
        handover = f"EXISTS (SELECT 1 FROM student_transfers t WHERE {transfer} AND t.student_id={table}.id)"
        allow(table, "SELECT", f"{table}.id={ACTOR} OR {handover}")
        if table == "students":
            allow(table, "UPDATE", f"{ACCEPT} AND {handover}", f"{ACCEPT} AND {handover}")


def downgrade():
    for table in ("learning_material_approvals", "learning_materials", "parent_students", *CHILDREN, *DIRECT, "fee_payment_allocations", "employee_payment_allocations",
                  "student_transfers", "student_enrollments", "student_attendance", "academic_years",
                  "academic_terms", "assessments", "assessment_results", "school_memberships",
                  "persons", "students"):
        for name in ("workspace", "select", "update", "insert", "claim", "delete"):
            op.execute(f"DROP POLICY IF EXISTS tutor_{name} ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    # Preserve the private audit log and payment ownership on rollback.
    op.execute("DROP POLICY tutor_workspace ON tutor_access_log")
