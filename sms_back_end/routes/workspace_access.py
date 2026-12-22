"""Platform school controls and school-specific access management."""
import json
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from database.multi_tenant_school_management.models import School, SchoolMembership, User
from database.multi_tenant_school_management.models.enum.user_role import UserRole
from database.session import bind_school, get_db
from utils.auth.tokens import get_current_user
from utils.school_context import SchoolContext, require_school_roles

router = APIRouter(tags=["School access"])
admins = require_school_roles("school_admin")
IDENTITY_ROLES = {"student", "parent", "guardian", "prefect"}
STAFF_ROLES = sorted(r.value for r in UserRole if r.value not in IDENTITY_ROLES | {"super_admin"})


def platform(user: User = Depends(get_current_user)):
    if user.role != UserRole.super_admin:
        raise HTTPException(403, "Platform administrator required")
    return user


def record(db, school, actor, action, details, subject=None):
    db.execute(text("""INSERT INTO tutor_access_log
        (id,school_id,actor_id,subject_id,action,details)
        VALUES (:id,:school,:actor,:subject,:action,CAST(:details AS jsonb))"""),
        dict(id=uuid4(), school=school, actor=actor, subject=subject,
             action=action, details=json.dumps(details)))


def school_row(school):
    return dict(id=school.id, name=school.name, code=school.school_code,
                category=school.category, active=school.is_active, verified=school.is_registered)


@router.get("/platform/schools")
def registry(db: Session = Depends(get_db), user: User = Depends(platform)):
    return [school_row(s) for s in db.query(School).order_by(School.name, School.id)]


class SchoolAction(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    active: bool
    verified: bool
    expected_active: bool
    expected_verified: bool
    reason: str = Field(min_length=3, max_length=400)


@router.patch("/platform/schools/{school_id}")
def change_school(school_id: UUID, payload: SchoolAction, db: Session = Depends(get_db),
                  user: User = Depends(platform)):
    school = db.query(School).filter_by(id=school_id).with_for_update().first()
    if not school:
        raise HTTPException(404, "School not found")
    if (school.is_active, school.is_registered) != (payload.expected_active, payload.expected_verified):
        raise HTTPException(409, "School changed. Reload before saving.")
    bind_school(db, school_id)
    school.is_active, school.is_registered = payload.active, payload.verified
    record(db, school_id, user.id, "school.status", payload.model_dump())
    db.commit()
    return school_row(school)


@router.get("/platform/schools/{school_id}/history")
def school_history(school_id: UUID, db: Session = Depends(get_db), user: User = Depends(platform)):
    bind_school(db, school_id)
    return history(db, school_id)


def history(db, school_id):
    return db.execute(text("""SELECT action, actor_id, subject_id, created_at, details
        FROM tutor_access_log WHERE school_id=:school
        ORDER BY created_at DESC, id DESC LIMIT 50"""), {"school": school_id}).mappings().all()


@router.get("/workspace/access")
def directory(db: Session = Depends(get_db), context: SchoolContext = Depends(admins)):
    rows = db.query(SchoolMembership, User.username).join(User, User.id == SchoolMembership.user_id).filter(
        SchoolMembership.school_id == context.school_id, SchoolMembership.role.in_(STAFF_ROLES),
        User.role != UserRole.super_admin).order_by(User.username, SchoolMembership.id)
    return {"roles": STAFF_ROLES, "members": [
        dict(id=m.id, user_id=m.user_id, name=name, role=m.role, active=m.is_active, self=m.user_id == context.user_id)
        for m, name in rows], "history": history(db, context.school_id)}


class AccessAction(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    role: UserRole
    active: bool
    expected_role: str
    expected_active: bool
    reason: str = Field(min_length=3, max_length=400)


def lock_admins(db, school_id):
    # Serialize changes that could remove the last administrator.
    db.query(School).filter_by(id=school_id).with_for_update().one()


def guard_admin(db, membership):
    if membership.is_active and membership.role == "school_admin":
        another = db.query(SchoolMembership).filter(
            SchoolMembership.school_id == membership.school_id,
            SchoolMembership.id != membership.id, SchoolMembership.is_active.is_(True),
            SchoolMembership.role == "school_admin").first()
        if not another:
            raise HTTPException(409, "Keep at least one active school administrator")


@router.patch("/workspace/access/{membership_id}")
def change_access(membership_id: UUID, payload: AccessAction, db: Session = Depends(get_db),
                  context: SchoolContext = Depends(admins)):
    lock_admins(db, context.school_id)
    link = db.query(SchoolMembership).filter_by(id=membership_id, school_id=context.school_id).with_for_update().first()
    if not link:
        raise HTTPException(404, "Membership not found")
    if link.user_id == context.user_id or db.get(User, link.user_id).role == UserRole.super_admin:
        raise HTTPException(403, "Protected membership")
    if link.role not in STAFF_ROLES or payload.role.value not in STAFF_ROLES:
        raise HTTPException(403, "Only school staff roles may be assigned here")
    if (link.is_active, link.role) != (payload.expected_active, payload.expected_role):
        raise HTTPException(409, "Access changed. Reload before saving.")
    if not payload.active or payload.role != UserRole.school_admin:
        guard_admin(db, link)
    link.role, link.is_active = payload.role.value, payload.active
    if not link.is_active:
        link.is_default = False
    record(db, context.school_id, context.user_id, "staff.access", payload.model_dump(mode="json"), link.user_id)
    db.commit()
    return {"id": link.id, "active": link.is_active, "role": link.role}
