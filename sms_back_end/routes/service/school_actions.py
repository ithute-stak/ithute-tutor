"""Bind school actions to the displayed account, including across a lock wait."""
from uuid import UUID

from fastapi import Depends, Header, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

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
    # dependency may have changed while this write waited for the school.
    if ctx.membership_id is not None and not db.scalar(text("""
        SELECT 1 FROM school_memberships
        WHERE id=:membership AND school_id=:school AND user_id=:actor AND is_active AND role=:role
    """), dict(membership=ctx.membership_id, school=ctx.school_id, actor=ctx.user_id, role=ctx.role)):
        raise HTTPException(403, "School permissions changed. Reload the workspace.")
