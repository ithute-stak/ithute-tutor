from datetime import date
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from database.multi_tenant_school_management.models import School, SchoolMembership, User
from database.multi_tenant_school_management.models.enum.user_role import UserRole
from database.session import bind_school, get_db
from routes.workspace_access import admins, platform, record
from utils.school_context import SchoolContext, MODULES

router = APIRouter(tags=["School services"])
PACKAGES = {"Core": [], "Complete": sorted(MODULES)}


def services(db, school_id):
    plan = db.execute(text("""SELECT package, modules, expires, version
        FROM tutor_services WHERE school_id=:id"""), {"id": school_id}).mappings().first()
    tickets = db.execute(text("""SELECT id, created_at, message, reply, answered_at
        FROM tutor_tickets WHERE school_id=:id
        ORDER BY answered_at IS NULL DESC, created_at DESC"""), {"id": school_id}).mappings().all()
    members = db.query(SchoolMembership).filter_by(school_id=school_id, is_active=True)
    receipts = Path("private_receipts") / str(school_id)
    return dict(plan=plan or dict(package="Complete", modules=PACKAGES["Complete"], expires=None, version=0),
                packages=PACKAGES, tickets=tickets, members=members.count(),
                administrators=members.filter_by(role="school_admin").count(),
                receipt_bytes=sum(p.stat().st_size for p in receipts.glob("*.pdf") if p.is_file()))


@router.get("/workspace/services")
def school_services(db: Session = Depends(get_db), context: SchoolContext = Depends(admins)):
    return services(db, context.school_id)


@router.get("/platform/schools/{school_id}/services")
def platform_services(school_id: UUID, db: Session = Depends(get_db), user: User = Depends(platform)):
    if not db.get(School, school_id):
        raise HTTPException(404, "School not found")
    bind_school(db, school_id)
    return services(db, school_id)


class Subscription(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    package: Literal["Core", "Complete", "Custom"]
    modules: set[str]
    expires: date | None
    version: int = Field(ge=0)
    reason: str = Field(min_length=3, max_length=400)


@router.put("/platform/schools/{school_id}/services")
def subscribe(school_id: UUID, payload: Subscription, db: Session = Depends(get_db),
              user: User = Depends(platform)):
    if payload.modules - MODULES.keys() or (
        payload.package in PACKAGES and sorted(payload.modules) != PACKAGES[payload.package]
    ):
        raise HTTPException(422, "Invalid package selection")
    bind_school(db, school_id)
    if not db.query(School).filter_by(id=school_id).with_for_update().first():
        raise HTTPException(404, "School not found")
    version = db.execute(text("SELECT version FROM tutor_services WHERE school_id=:id"),
                         {"id": school_id}).scalar() or 0
    if version != payload.version:
        raise HTTPException(409, "Subscription changed. Reload before editing.")
    db.execute(text("""INSERT INTO tutor_services (school_id,package,expires,modules,version)
        VALUES (:id,:package,:expires,:modules,:version)
        ON CONFLICT (school_id) DO UPDATE SET package=excluded.package, expires=excluded.expires,
        modules=excluded.modules, version=excluded.version"""),
        dict(id=school_id, package=payload.package, expires=payload.expires,
             modules=sorted(payload.modules), version=version + 1))
    record(db, school_id, user.id, "school.subscription", payload.model_dump(mode="json"))
    db.commit()
    return {"version": version + 1}


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    message: str = Field(min_length=3, max_length=1500)


@router.post("/workspace/services/tickets", status_code=201)
def request_support(payload: Message, db: Session = Depends(get_db), context: SchoolContext = Depends(admins)):
    ticket = uuid4()
    db.execute(text("""INSERT INTO tutor_tickets (id,school_id,author,message)
        VALUES (:id,:school,:author,:message)"""),
        dict(id=ticket, school=context.school_id, author=context.user_id, message=payload.message))
    record(db, context.school_id, context.user_id, "support.open", {"ticket": str(ticket)})
    db.commit()
    return {"id": ticket}


@router.post("/platform/schools/{school_id}/services/tickets/{ticket}")
def answer(school_id: UUID, ticket: UUID, payload: Message, db: Session = Depends(get_db),
           user: User = Depends(platform)):
    bind_school(db, school_id)
    result = db.execute(text("""UPDATE tutor_tickets SET responder=:actor, reply=:reply, answered_at=now()
        WHERE id=:id AND school_id=:school AND reply IS NULL"""),
        dict(id=ticket, school=school_id, actor=user.id, reply=payload.message))
    if not result.rowcount:
        raise HTTPException(409, "No open request found")
    record(db, school_id, user.id, "support.reply", {"ticket": str(ticket)})
    db.commit()
    return {"id": ticket}


class Appointment(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    auth_user_id: UUID
    email: str = Field(min_length=3, max_length=254)
    reason: str = Field(min_length=3, max_length=400)


@router.post("/platform/schools/{school_id}/services/administrators", status_code=201)
def appoint(school_id: UUID, payload: Appointment, db: Session = Depends(get_db),
            user: User = Depends(platform)):
    """Grant a new workspace membership to an already linked central identity."""
    bind_school(db, school_id)
    if not db.query(School).filter_by(id=school_id, is_active=True).with_for_update().first():
        raise HTTPException(404, "Active school not found")
    target = db.query(User).filter_by(auth_user_id=payload.auth_user_id).first()
    if (not target or target.email.casefold() != payload.email.casefold()
            or target.role == UserRole.super_admin or target.id == user.id):
        raise HTTPException(422, "Confirm the central account ID and email of an eligible Tutor user.")
    if db.query(SchoolMembership).filter_by(school_id=school_id, user_id=target.id).first():
        raise HTTPException(409, "Existing membership. Review the school staff directory.")
    link = SchoolMembership(school_id=school_id, user_id=target.id, role="school_admin",
                            title="School Administrator", is_default=False, is_active=True)
    db.add(link)
    record(db, school_id, user.id, "admin.appoint", {"reason": payload.reason}, target.id)
    db.commit()
    return {"id": link.id}
