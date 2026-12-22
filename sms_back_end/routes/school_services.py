from datetime import date
from decimal import Decimal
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
    invoices = db.execute(text("""SELECT id,package,currency,amount::text AS amount,starts,ends,due,
        status,created_at,resolved_at FROM tutor_subscription_invoices
        WHERE school_id=:id ORDER BY created_at DESC"""), {"id":school_id}).mappings().all()
    members = db.query(SchoolMembership).filter_by(school_id=school_id, is_active=True)
    receipts = Path("private_receipts") / str(school_id)
    return dict(plan=plan or dict(package="Complete", modules=PACKAGES["Complete"], expires=None, version=0),
                packages=PACKAGES, tickets=tickets, invoices=invoices, currency=db.get(School,school_id).currency, members=members.count(),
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


class Invoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    starts: date
    ends: date
    due: date
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    version: int = Field(ge=1)
    currency: str


def lock_billing(db, school_id):
    bind_school(db,school_id)
    school = db.query(School).filter_by(id=school_id).with_for_update().first()
    if not school:
        raise HTTPException(404,"School not found")
    return school


@router.post("/platform/schools/{school_id}/services/invoices", status_code=201)
def issue_invoice(school_id: UUID, payload: Invoice, db: Session = Depends(get_db),
                  user: User = Depends(platform)):
    school = lock_billing(db,school_id)
    if payload.ends < payload.starts:
        raise HTTPException(422,"The service period must end on or after its start")
    plan = db.execute(text("SELECT package,version FROM tutor_services WHERE school_id=:sid"),
                      {"sid":school_id}).mappings().first()
    if not plan or payload.version != plan.version or school.currency != payload.currency:
        raise HTTPException(409,"Confirm the saved package and school currency before issuing")
    if db.scalar(text("""SELECT 1 FROM tutor_subscription_invoices WHERE school_id=:sid
            AND status <> 'void' AND starts <= :ends AND ends >= :starts LIMIT 1"""),
            {"sid":school_id,"starts":payload.starts,"ends":payload.ends}):
        raise HTTPException(409,"This period overlaps an existing subscription invoice")
    invoice_id = uuid4()
    db.execute(text("""INSERT INTO tutor_subscription_invoices
        (id,school_id,package,version,currency,starts,ends,due,amount)
        VALUES (:id,:sid,:package,:version,:currency,:starts,:ends,:due,:amount)"""),
        dict(id=invoice_id,sid=school_id,package=plan.package,**payload.model_dump()))
    record(db,school_id,user.id,"subscription.issue",dict(invoice=str(invoice_id),**payload.model_dump(mode="json")))
    db.commit()
    return {"id":invoice_id}


class Resolution(BaseModel):
    model_config = ConfigDict(extra="forbid",str_strip_whitespace=True)
    status: Literal["paid","void"]
    reference: str = Field(min_length=3,max_length=160)


@router.post("/platform/schools/{school_id}/services/invoices/{invoice_id}")
def resolve_invoice(school_id: UUID, invoice_id: UUID, payload: Resolution, db: Session = Depends(get_db),
                    user: User = Depends(platform)):
    lock_billing(db,school_id)
    if payload.status=="paid" and db.scalar(text("""SELECT 1 FROM tutor_subscription_invoices
            WHERE school_id=:sid AND status='paid' AND lower(resolution)=lower(:reference)"""),
            {"sid":school_id,"reference":payload.reference}):
        raise HTTPException(409,"This payment reference has already been recorded")
    updated = db.execute(text("""UPDATE tutor_subscription_invoices
        SET status=:status,resolution=:reference,resolved_at=now()
        WHERE id=:id AND school_id=:sid AND status='open'"""),
        dict(id=invoice_id,sid=school_id,**payload.model_dump()))
    if not updated.rowcount:
        raise HTTPException(409,"Open invoice unavailable. Refresh the register.")
    record(db,school_id,user.id,"subscription."+payload.status,{"invoice":str(invoice_id)})
    db.commit()
    return {"status":payload.status}
