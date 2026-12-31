"""Bind school actions to the displayed account, including across a lock wait."""
from hashlib import sha256
from uuid import UUID

from fastapi import Depends, Header, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from database.multi_tenant_school_management.models import School, StudentEnrollment
from utils.school_context import SchoolContext, require_school_roles


def verified_roles(*roles: str):
    authorize = require_school_roles(*roles)

    def verify(context: SchoolContext = Depends(authorize),
               expected: UUID | None = Header(default=None, alias="X-Tutor-Expected-Actor")) -> SchoolContext:
        # Never use a client-supplied identity for authorization or attribution.
        if expected is not None and expected != context.user_id:
            raise HTTPException(403, "Account changed. Reload the workspace.")
        return context

    return verify


def check_membership_after_lock(db: Session, ctx: SchoolContext) -> None:
    # Access changes use this same lock. The membership loaded by the request
    # dependency may have changed while this request waited for the school.
    if ctx.membership_id is not None and not db.scalar(text("""
        SELECT 1 FROM school_memberships
        WHERE id=:membership AND school_id=:school AND user_id=:actor AND is_active AND role=:role
    """), dict(membership=ctx.membership_id, school=ctx.school_id, actor=ctx.user_id, role=ctx.role)):
        raise HTTPException(403, "School permissions changed. Reload the workspace.")


def placement_key(placement: StudentEnrollment) -> str:
    """Comparable server snapshot for browser revalidation, never an access grant."""
    # Do not add raw enrolment IDs or dates to reserved-place access checks.
    fields = "|".join(str(value) if value is not None else "" for value in (
        placement.school_id, placement.student_id, placement.id, placement.status, placement.class_id,
        placement.academic_year_id, placement.start_date, placement.end_date))
    return sha256(fields.encode()).hexdigest()


def lock_school_read(db: Session, ctx: SchoolContext) -> None:
    # Reads may proceed together. Wait for pending school changes and
    # recheck the membership before loading any restricted records.
    if db.query(School.id).filter_by(id=ctx.school_id).with_for_update(read=True).first() is None:
        raise HTTPException(403, "School access required")
    check_membership_after_lock(db, ctx)
