"""School-controlled departures, alumni and leaving certificates."""
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import or_, text
from sqlalchemy.orm import Session, undefer

from database.session import get_db
from database.multi_tenant_school_management.models import FeeInvoice, Person, School, Student, StudentEnrollment
from routes.academic_core import ACADEMIC_MANAGERS
from routes.workspace_access import record
from utils.school_context import SchoolContext, require_school_roles
from utils.school_date import school_today
from utils.school_pdf import document

router = APIRouter(prefix="/academic/leavers", tags=["Leavers"])
readers = require_school_roles(*ACADEMIC_MANAGERS, "registrar")
admin = require_school_roles("school_admin")


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    school_id: UUID
    revision: int = Field(default=0, ge=0)
    allow_departure: bool = False
    corrections: bool = False
    course_transition: bool = False
    fee_transition: bool = False
    ceremonies: bool = False
    alumni: bool = False
    leavers: bool = False
    registrar: bool = False
    balances: bool = False
    certificates: bool = False
    title: str = Field(default="School leaving certificate", min_length=1, max_length=40)
    signatory: str = Field(default="", max_length=80)
    note: str = Field(default="", max_length=300)


def policy(db, sid):
    data = db.scalar(text("""SELECT details FROM tutor_access_log WHERE school_id=:sid
        AND action='leavers.policy' ORDER BY (details->>'revision')::bigint DESC LIMIT 1"""), {"sid": sid})
    return Policy(school_id=sid, **(data or {}))


def access(db, ctx):
    rules = policy(db, ctx.school_id)
    if ctx.role == "registrar" and not ctx.is_platform_admin and not rules.registrar:
        raise HTTPException(403, "Registrar access is disabled for this school.")
    return rules


@router.put("/policy")
def configure(cmd: Policy, db: Session = Depends(get_db), ctx: SchoolContext = Depends(admin)):
    sid = ctx.school_id
    if cmd.school_id != sid:
        raise HTTPException(409, "School changed. Reload the register.")
    db.query(School).filter_by(id=sid).with_for_update().one()
    if policy(db, sid).revision != cmd.revision:
        raise HTTPException(409, "Settings changed. Reload the register.")
    if cmd.certificates and not (cmd.leavers or cmd.alumni):
        raise HTTPException(422, "Enable a register before enabling certificates.")
    saved = cmd.model_copy(update={"revision": cmd.revision + 1})
    record(db, sid, ctx.user_id, "leavers.policy", saved.model_dump(exclude={"school_id"}))
    db.commit()
    return saved


def capture(db, enrollment):
    """Read only the identity already visible to the closing transaction."""
    row = db.query(Student, Person).join(Person, Person.id == Student.id).filter(
        Student.id == enrollment.student_id).first()
    if row:
        student, person = row
        enrollment.departure_identity = dict(name=f"{person.first_name} {person.last_name}",
                                             number=student.admission_number)


def closed(db, rules):
    statuses = (["graduated"] if rules.alumni else []) + (["withdrawn", "transferred"] if rules.leavers else [])
    return db.query(StudentEnrollment).options(undefer(StudentEnrollment.departure_identity)).filter(
        StudentEnrollment.school_id == rules.school_id, StudentEnrollment.is_current.is_(False),
        StudentEnrollment.end_date <= school_today(db, rules.school_id), StudentEnrollment.status.in_(statuses))


@router.get("")
def register(response: Response, q: str = "", page: int = 0, db: Session = Depends(get_db),
             ctx: SchoolContext = Depends(readers)):
    rules = access(db, ctx)
    response.headers["Cache-Control"] = "private, no-store"
    if page < 0 or page > 100000 or len(q) > 100:
        raise HTTPException(422, "Check the page or search text.")
    query = closed(db, rules)
    if q.strip():
        query = query.filter(or_(StudentEnrollment.departure_identity["number"].astext.icontains(q.strip(), autoescape=True),
                                StudentEnrollment.departure_identity["name"].astext.icontains(q.strip(), autoescape=True)))
    rows = query.order_by(StudentEnrollment.end_date.desc(), StudentEnrollment.id).offset(page*40).limit(41).all()
    return dict(policy=rules, more=len(rows)>40, entries=[
        dict(id=e.id, name=(e.departure_identity or {}).get("name", "Identity review needed"),
             number=(e.departure_identity or {}).get("number", str(e.id)), verified=bool(e.departure_identity),
             status=e.status, year=e.academic_year, end=e.end_date) for e in rows[:40]])


@router.get("/{enrollment}/certificate.pdf")
def certificate(enrollment: UUID, db: Session = Depends(get_db), ctx: SchoolContext = Depends(readers)):
    rules = access(db, ctx)
    if not rules.certificates:
        raise HTTPException(403, "Leaving certificates are disabled.")
    row = closed(db, rules).filter(StudentEnrollment.id == enrollment).first()
    if not row:
        raise HTTPException(404, "School departure unavailable.")
    e = row
    if not e.departure_identity:
        raise HTTPException(409, "Verify the archived identity before issuing a certificate.")
    school = db.get(School, ctx.school_id)
    lines = [(e.departure_identity["name"], "Learner"),
             (e.departure_identity["number"], "Admission number"),
             (e.academic_year or "Unspecified", "Academic year"),
             (e.start_date or "Unspecified", "Enrolled"), (e.end_date, "Left school"),
             (e.status.title(), "Outcome"), (str(e.id), "Record reference")]
    if rules.note:
        lines.append((rules.note, ""))
    lines.extend([(rules.signatory or "Authorised school representative", "Signatory"),
                  ("________________________________", "Signature and date")])
    return document(school, rules.title, f"School record issued {school_today(db, school.id)}",
                    lines, f"leaving-{e.id}")


@router.get("/{enrollment}/balances")
def balances(enrollment: UUID, response: Response, db: Session = Depends(get_db),
             ctx: SchoolContext = Depends(admin)):
    sid = ctx.school_id
    response.headers["Cache-Control"] = "private, no-store"
    rules = policy(db, sid)
    if not rules.balances:
        raise HTTPException(403, "Balance display is disabled.")
    row = closed(db, rules).filter(StudentEnrollment.id == enrollment).first()
    if not row:
        raise HTTPException(404, "School departure unavailable.")
    if not row.departure_identity:
        raise HTTPException(409, "Verify the archived identity before checking invoices.")
    from routes.finance_management.operations import currency
    totals = {}
    for invoice in db.query(FeeInvoice).filter_by(school_id=sid, student_id=row.student_id).filter(
            FeeInvoice.status.in_(["partial","overdue","unpaid"]), FeeInvoice.balance > 0):
        code = currency(db, sid, invoice) or "Unverified currency"
        totals[code] = totals.get(code, 0) + invoice.balance
    return {code: f"{value:.2f}" for code, value in totals.items()}
