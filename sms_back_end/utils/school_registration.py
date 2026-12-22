"""Registration transitions share the school's row lock with profile and status changes."""
import json
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import text

from database.multi_tenant_school_management.models import School
from database.session import bind_school

IDENTITY = ("name", "category", "registration_number", "school_code", "address", "email", "phone")


def locked_school(db, school_id):
    school = (db.query(School).filter_by(id=school_id).populate_existing()
              .with_for_update().first())
    if school is None:
        raise HTTPException(404, "School not found")
    return school


def snapshot(school):
    return {k: getattr(school, k) for k in IDENTITY}


def transition(db, school, actor, status, reason, *, single_admin=False):
    bind_school(db, school.id)
    now = datetime.now(timezone.utc).isoformat()
    previous = school.registration_review or {}
    review = dict(status=status, revision=str(uuid4()), reason=reason, updated_at=now)
    if status == "pending":
        review.update(submitted_by=str(actor), submitted_at=now, profile=snapshot(school))
    elif status != "draft":
        for key in ("submitted_at", "submitted_by", "profile"):
            if key in previous:
                review[key] = previous[key]
    if single_admin:
        review["single_admin_approval"] = True
    details = {**review, "previous_status": school.verification_status,
               "previous_revision": previous.get("revision")}
    db.execute(text("""INSERT INTO tutor_access_log
        (id, school_id, actor_id, action, details, created_at)
        VALUES (:id,:school,:actor,:action,CAST(:details AS jsonb),clock_timestamp())"""),
        dict(id=uuid4(), school=school.id, actor=actor, action="registration."+status,
             details=json.dumps(details)))
    school.is_registered = status == "verified"
    school.registration_review = review
