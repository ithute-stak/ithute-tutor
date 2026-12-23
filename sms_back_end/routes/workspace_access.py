"""Platform school controls and school-specific access management."""
import json
from typing import Literal
from utils.school_registration import locked_school, snapshot, transition
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy.exc import OperationalError
from sqlalchemy import text
from sqlalchemy.orm import Session

from database.config.config import settings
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
    entry_id = uuid4()
    db.execute(text("""INSERT INTO tutor_access_log
        (id,school_id,actor_id,subject_id,action,details)
        VALUES (:id,:school,:actor,:subject,:action,CAST(:details AS jsonb))"""),
        dict(id=entry_id, school=school, actor=actor, subject=subject,
             action=action, details=json.dumps(details)))
    return entry_id


def school_row(school):
    return dict(id=school.id, name=school.name, code=school.school_code,
                category=school.category, active=school.is_active, verified=school.is_registered,
                review=review_data(school))


@router.get("/platform/schools")
def registry(db: Session = Depends(get_db), user: User = Depends(platform)):
    rows = []
    for school in db.query(School).order_by(School.name, School.id):
        row = school_row(school)
        if single_admin_allowed(db, school, user):
            row["review"]["allow_single_admin"] = True
        rows.append(row)
    return rows


class SchoolAction(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    active: bool
    expected_active: bool
    expected_verified: bool
    reason: str = Field(min_length=3, max_length=400)


@router.patch("/platform/schools/{school_id}")
def change_school(school_id: UUID, payload: SchoolAction, db: Session = Depends(get_db),
                  user: User = Depends(platform)):
    school = locked_school(db, school_id)
    if (school.is_active, school.is_registered) != (payload.expected_active, payload.expected_verified):
        raise HTTPException(409, "School changed. Reload before saving.")
    bind_school(db, school_id)
    school.is_active = payload.active
    record(db, school_id, user.id, "school.status", payload.model_dump())
    db.commit()
    return school_row(school)


@router.get("/platform/schools/{school_id}/history")
def school_history(school_id: UUID, db: Session = Depends(get_db), user: User = Depends(platform)):
    bind_school(db, school_id)
    return history(db, school_id)


def history(db, school_id):
    return db.execute(text("""SELECT action, actor_id, subject_id, created_at,
        CASE WHEN action LIKE 'configuration.%' THEN details - 'previous' ELSE details END AS details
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


def revoke_local(db, sid, uid):
    db.execute(text("""UPDATE tutor_local_accounts a SET session_digest=NULL, expires_at=NULL,
        invite_digest=NULL, invite_expires=NULL, activation_pending=false, reset_digest=NULL,
        reset_pending=false, reset_expires=NULL FROM users u
        WHERE a.user_id=:uid AND u.id=a.user_id AND u.school_id=:sid AND u.channel='local_school'
        AND u.role IN ('teacher','class_teacher','student','prefect')"""), dict(uid=uid, sid=sid))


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
        revoke_local(db, context.school_id, link.user_id)
    record(db, context.school_id, context.user_id, "staff.access", payload.model_dump(mode="json"), link.user_id)
    db.commit()
    return {"id": link.id, "active": link.is_active, "role": link.role}


class Submission(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    note: str = Field(default="", max_length=400)
    expected_revision: UUID | None


class ReviewDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    decision: Literal["verified", "changes_requested", "revoked"]
    acknowledge_self_review: StrictBool = False
    reason: str = Field(min_length=3, max_length=400)
    expected_revision: UUID | None


def review_data(school):
    return {**(school.registration_review or {}), "status": school.verification_status}


def single_admin_allowed(db, school, user, *, deciding=False):
    review = school.registration_review or {}
    revision = review.get("revision")
    if (not revision or not review.get("submitted_by") or not school.is_active
            or school.verification_status != "pending"
            or settings.TUTOR_SINGLE_ADMIN_APPROVAL != f"{school.id}:{revision}:{user.id}"
            or user.channel != "local_platform" or user.auth_user_id is not None
            or not getattr(user, "local_login_email", None)
            or review.get("profile") != snapshot(school)):
        return False
    if deciding:
        # Prevent an admin creation, promotion or identity change racing the count.
        try:
            db.execute(text("LOCK TABLE users, tutor_local_accounts IN SHARE MODE NOWAIT"))
        except OperationalError as exc:
            if getattr(exc.orig, "pgcode", None) != "55P03":
                raise
            raise HTTPException(409, "Account updates in progress. Refresh and retry.") from exc
    return db.scalar(text("""SELECT EXISTS (
        SELECT FROM users u JOIN tutor_local_accounts a ON a.user_id=u.id
        WHERE u.id=:reviewer AND u.role='super_admin' AND u.channel='local_platform'
          AND u.auth_user_id IS NULL AND a.enabled AND a.password_hash IS NOT NULL
          AND a.school_identity_id=:submitter AND u.id<>a.school_identity_id
          AND NOT EXISTS (SELECT FROM users other WHERE other.role='super_admin' AND other.id<>u.id)
    )"""), {"reviewer": user.id, "submitter": review["submitted_by"]})


def check_revision(school, revision):
    if (school.registration_review or {}).get("revision") != (str(revision) if revision else None):
        raise HTTPException(409, "Registration changed. Reload before continuing.")


@router.get("/workspace/registration")
def registration(db: Session = Depends(get_db), context: SchoolContext = Depends(admins)):
    return review_data(db.get(School, context.school_id))


@router.post("/workspace/registration")
def submit_registration(payload: Submission, db: Session = Depends(get_db),
                        context: SchoolContext = Depends(admins)):
    if context.is_platform_admin:
        raise HTTPException(403, "A school administrator must submit the profile")
    school = locked_school(db, context.school_id)
    check_revision(school, payload.expected_revision)
    if not school.is_active or school.verification_status in ("pending", "verified"):
        raise HTTPException(409, "This school cannot submit another request")
    if not (school.name.strip() and (school.address or "").strip()
            and ((school.phone or "").strip() or school.email)):
        raise HTTPException(422, "Save the school name, address and a phone number or email first.")
    if not (school.registration_number or "").strip() and not payload.note:
        raise HTTPException(422, "Provide a registration number or a supporting reference for review.")
    transition(db, school, context.user_id, "pending", payload.note)
    db.commit()
    return review_data(school)


@router.post("/platform/schools/{school_id}/registration")
def decide_registration(school_id: UUID, payload: ReviewDecision, db: Session = Depends(get_db),
                        user: User = Depends(platform)):
    school = locked_school(db, school_id)
    check_revision(school, payload.expected_revision)
    review = review_data(school)
    single_admin = payload.acknowledge_self_review
    if single_admin and (payload.decision != "verified" or not single_admin_allowed(db, school, user, deciding=True)):
        raise HTTPException(403, "Single-administrator approval unavailable. Refresh the directory.")
    if payload.decision == "revoked":
        if not school.is_registered:
            raise HTTPException(409, "Only a verified school can have verification revoked")
    elif not single_admin:
        if not school.is_active or review["status"] != "pending" or review.get("profile") != snapshot(school):
            raise HTTPException(409, "An active school with an unchanged pending submission is required")
        # A central and a local login can represent the same mailbox.
        submitter = review.get("submitted_by")
        submitter_email = db.scalar(text("""SELECT lower(coalesce(a.email,u.email))
            FROM users u LEFT JOIN tutor_local_accounts a ON a.user_id=u.id
            WHERE u.id=:uid"""), {"uid": submitter})
        reviewer_email = getattr(user, "local_login_email", None) or user.email
        related = db.scalar(text("""SELECT school_identity_id FROM tutor_local_accounts
            WHERE user_id=:reviewer"""), {"reviewer": user.id})
        if (not submitter_email or submitter == str(user.id) or submitter_email == reviewer_email.lower()
                or (related and str(related) == submitter)):
            raise HTTPException(403, "An independent platform reviewer is required")
    transition(db, school, user.id, payload.decision, payload.reason, single_admin=single_admin)
    db.commit()
    return school_row(school)
