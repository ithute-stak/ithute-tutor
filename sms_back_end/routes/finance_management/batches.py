"""Reviewed learner billing. All writes serialize with the school's receipts."""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
import json
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import Field
from sqlalchemy import text, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database.session import get_db
from database.multi_tenant_school_management.models import (
    Class, Grade, Person, Student, StudentEnrollment, School, SchoolClass,
    SchoolFeeConfiguration, FeeInvoice, FeePayment, FeePaymentAllocation, StudentCredit,
)
from database.multi_tenant_school_management.models.academic_core import AcademicYear
from routes.workspace_access import lock_admins, record
from routes.finance_management.planning import Fields, Plan, Money, planner, calculate
from routes.finance_management.service.create_fee_payment import apply_credit
from routes.finance_management.service.plan_guard import policy
from utils.school_context import SchoolContext, require_school_roles
from utils.school_date import school_today

router = APIRouter(prefix="/finance/batches", tags=["Learner billing"])
ZERO = Decimal("0.00")


class Change(Fields):
    school_id: UUID


class Settings(Change):
    version: UUID | None
    enabled: bool
    scheduled: bool
    strict: bool = False
    credit: Literal["manual", "automatic"]


class Assignment(Change):
    placement: UUID
    version: UUID | None
    state: Literal["assigned", "held", "released"]
    draft: UUID | None = None
    revision: int = Field(default=0, ge=0)
    reduction: Money = ZERO
    reason: str = Field(default="", max_length=400)


class Selection(Change):
    year: UUID
    placements: list[UUID] = Field(min_length=1)
    operation: Literal["invoice", "credit"]


class Confirm(Change):
    preview: UUID


def lock(db, ctx, cmd):
    if cmd.school_id != ctx.school_id:
        raise HTTPException(403, "School changed. Reload billing.")
    lock_admins(db, ctx.school_id)


def log(db, ctx, kind, data, placement=None, request=None):
    key = uuid4()
    db.execute(text("""INSERT INTO fee_actions(school_id,id,actor,kind,placement,request,data)
        VALUES (:sid,:id,:actor,:kind,:placement,:request,CAST(:data AS jsonb))"""),
        dict(sid=ctx.school_id, id=key, actor=ctx.user_id, kind=kind, placement=placement,
             request=request, data=json.dumps(jsonable_encoder(data))))
    record(db, ctx.school_id, ctx.user_id, "fees."+kind, dict(id=str(key)))
    return key


@router.put("/policy")
def configure(cmd: Settings, db: Session = Depends(get_db),
              ctx: SchoolContext = Depends(require_school_roles("school_admin"))):
    lock(db, ctx, cmd)
    if policy(db, ctx.school_id)["version"] != (str(cmd.version) if cmd.version else None):
        raise HTTPException(409, "Policy changed. Reload before saving.")
    log(db, ctx, "policy", cmd.model_dump(exclude={"school_id","version"}))
    db.commit()
    return policy(db, ctx.school_id)


def year_for(db, sid, year, writing=False):
    query = db.query(AcademicYear).filter_by(school_id=sid, id=year)
    item = query.with_for_update().first() if writing else query.first()
    if not item:
        raise HTTPException(404, "Academic year unavailable")
    return item


@router.put("/plan")
def assign(cmd: Assignment, db: Session = Depends(get_db), ctx: SchoolContext = Depends(planner)):
    result = assign_in_transaction(cmd, db, ctx)
    db.commit()
    return result


def assign_in_transaction(cmd, db, ctx):
    lock(db, ctx, cmd)
    sid = ctx.school_id
    e = db.query(StudentEnrollment).filter_by(id=cmd.placement, school_id=sid).with_for_update().first()
    if not e:
        raise HTTPException(404, "Placement unavailable")
    year = year_for(db, sid, e.academic_year_id, True)
    current = db.execute(text("""SELECT id FROM fee_actions WHERE school_id=:sid
        AND placement=:key AND kind='plan' ORDER BY seq DESC LIMIT 1"""), dict(sid=sid,key=e.id)).scalar()
    if current != cmd.version:
        raise HTTPException(409, "Plan changed. Reload before saving.")
    if current and db.query(FeeInvoice).filter_by(school_id=sid, assignment_id=current).first():
        raise HTTPException(409, "Issued plans cannot be changed")
    if (cmd.state != "assigned" or cmd.reduction) and not cmd.reason:
        raise HTTPException(422, "Record a reason for this adjustment")
    data = dict(state=cmd.state, reason=cmd.reason, year=str(year.id), student=str(e.student_id))
    if cmd.state == "assigned":
        if year.is_closed or e.status not in ("active","scheduled") or (e.status=="active" and not e.is_current):
            raise HTTPException(409, "Select an active or reserved placement in an open year")
        row = db.execute(text("""SELECT revision,plan,preview FROM fee_drafts
            WHERE school_id=:sid AND id=:id ORDER BY revision DESC LIMIT 1"""),
            dict(sid=sid, id=cmd.draft)).first()
        if not row or row.revision != cmd.revision:
            raise HTTPException(409, "Draft unavailable or revised. Reload before assigning.")
        plan = Plan.model_validate(row.plan)
        room = db.query(Class).join(SchoolClass).filter(SchoolClass.school_id==sid, Class.id==e.class_id).first()
        if not room or plan.year != year.id or plan.grade != room.grade_id or plan.school_id != sid:
            raise HTTPException(422, "Choose a draft for this grade and year")
        if row.preview["currency"] != db.get(School,sid).currency:
            raise HTTPException(409, "Review the fee draft in the current currency")
        if cmd.reduction > Decimal(row.preview["net"]):
            raise HTTPException(422, "The individual discount exceeds the fee total")
        result = calculate(plan, row.preview["currency"], cmd.reduction)
        data.update(draft=str(cmd.draft), revision=row.revision, grade=str(plan.grade), name=plan.name,
                    reduction=str(cmd.reduction), summary=result)
    key = log(db, ctx, "plan", data, placement=e.id)
    return dict(version=key)


def account_rows(db, sid, year, selection=None):
    rules = policy(db,sid)
    school = db.get(School,sid)
    config = db.query(SchoolFeeConfiguration).filter_by(school_id=sid).first()
    query = db.query(StudentEnrollment,Person,Student,Class,Grade).join(
        Student, Student.id==StudentEnrollment.student_id).join(Person,Person.id==Student.id
        ).outerjoin(Class,Class.id==StudentEnrollment.class_id).outerjoin(Grade,Grade.id==Class.grade_id
        ).filter(StudentEnrollment.school_id==sid, StudentEnrollment.academic_year_id==year.id)
    if selection:
        query = query.filter(StudentEnrollment.id.in_(selection)).with_for_update(of=StudentEnrollment)
    roster = query.order_by(Person.last_name, Person.first_name, StudentEnrollment.id).all()
    if selection and len(roster)!=len(selection):
        raise HTTPException(422, "Select distinct placements in this school and year")
    students = [e.student_id for e,*_ in roster]
    if selection and len(students)!=len(set(students)):
        raise HTTPException(422, "Select one placement per learner")
    actions = db.execute(text("""SELECT DISTINCT ON (placement) placement,id,data FROM fee_actions
        WHERE school_id=:sid AND kind='plan' AND placement=ANY(:ids) ORDER BY placement,seq DESC"""),
        dict(sid=sid, ids=[e.id for e,*_ in roster])).all() if roster else []
    plans = {r.placement:r for r in actions}
    credits = dict(db.query(StudentCredit.student_id,func.sum(StudentCredit.amount)).join(
        FeePayment,FeePayment.id==StudentCredit.source_payment_id).filter(FeePayment.school_id==sid,
        StudentCredit.student_id==FeePayment.student_id, StudentCredit.amount>0,
        StudentCredit.student_id.in_(students)).group_by(StudentCredit.student_id).all())
    invoices = defaultdict(list)
    for inv in db.query(FeeInvoice).filter(FeeInvoice.school_id==sid,FeeInvoice.student_id.in_(students),
            FeeInvoice.period_start<=year.end_date, FeeInvoice.period_end>=year.start_date
            ).order_by(FeeInvoice.due_date,FeeInvoice.id):
        invoices[inv.student_id].append(inv)
    extras = set(db.scalars(text("""SELECT invoice FROM course_bills WHERE school_id=:sid
        UNION ALL SELECT rent_invoice FROM boarding_stays WHERE school_id=:sid AND rent_invoice IS NOT NULL"""),
        dict(sid=sid)))
    rooms = {r.class_id for r in db.query(SchoolClass).filter_by(school_id=sid)}
    rows = []
    for e,person,student,room,grade in roster:
        action = plans.get(e.id)
        plan = action.data if action else {}
        summary = plan.get("summary",{})
        schedule = summary.get("schedule",[])
        bills = invoices[e.student_id]
        posted = bool(action and any(i.assignment_id==action.id for i in bills))
        issue = ""
        if posted:
            issue = "Issued"
        elif year.is_closed:
            issue = "Academic year closed"
        elif plan.get("state")=="held":
            issue = "On hold"
        elif e.status=="scheduled" and not rules["scheduled"]:
            issue = "Reserved places excluded"
        elif e.status not in ("active","scheduled") or (e.status=="active" and not e.is_current):
            issue = "Inactive placement"
        elif not grade or e.class_id not in rooms:
            issue = "Missing school class"
        elif any(i.id not in extras for i in bills):
            issue = "Existing invoice in period"
        elif not summary:
            issue = "No assigned plan"
        elif plan["grade"]!=str(grade.id) or plan["student"]!=str(e.student_id):
            issue = "Placement changed"
        elif summary["currency"]!=school.currency:
            issue = "Currency changed"
        elif not config:
            issue = "Configure the school billing period"
        elif any(not year.start_date<=date.fromisoformat(p["due"])<=year.end_date for p in schedule):
            issue = "Due dates outside year"
        elif any(Decimal(p["amount"])>=10**10 for p in schedule):
            issue = "Instalment exceeds invoice limit"
        elif not Decimal(summary["net"]):
            issue = "Fully discounted"
        rows.append(dict(placement=str(e.id), name=f"{person.first_name} {person.last_name}",
            number=student.admission_number, student=str(e.student_id), status=e.status,
            room=room.name if room else None, grade=grade.name if grade else None,
            grade_id=str(grade.id) if grade else None, plan=plan, version=str(action.id) if action else None,
            issue=issue, credit=str(credits.get(e.student_id,ZERO)),
            outstanding=str(sum((i.balance for i in bills),ZERO)),
            open=[dict(id=str(i.id), number=i.invoice_number, balance=str(i.balance), due=i.due_date)
                  for i in bills if i.balance>0]))
    return dict(policy=rules, currency=school.currency, year=year.name, start=year.start_date,
                end=year.end_date, closed=year.is_closed, rows=rows)


@router.get("")
def accounts(year: UUID, db: Session = Depends(get_db), ctx: SchoolContext = Depends(planner)):
    sid = ctx.school_id
    data = account_rows(db, sid, year_for(db,sid,year))
    data["history"] = db.execute(text("""SELECT id,saved_at,data FROM fee_actions
        WHERE school_id=:sid AND kind='posted' AND data->>'year'=:year ORDER BY seq DESC"""),
        dict(sid=sid,year=str(year))).mappings().all()
    return data


def review(db, ctx, cmd):
    year = year_for(db, ctx.school_id, cmd.year, True)
    data = account_rows(db,ctx.school_id,year,cmd.placements)
    rules = data["policy"]
    for row in data["rows"]:
        if cmd.operation=="credit":
            row["issue"] = "" if row["open"] and Decimal(row["credit"]) else "No credit or open balance"
            if row["status"] not in ("active","scheduled") or row["issue"]=="Inactive placement":
                row["issue"] = "Inactive placement"
            if row["status"]=="scheduled" and not rules["scheduled"]:
                row["issue"] = "Reserved places excluded"
            if row["plan"].get("state")=="held":
                row["issue"] = "On hold"
            total = Decimal(row["outstanding"])
        else:
            total = Decimal(row["plan"].get("summary",{}).get("net","0"))
        if row["issue"]:
            total = ZERO
        use = cmd.operation=="credit" or rules["credit"]=="automatic"
        row["amount"] = str(total)
        row["apply"] = str(min(total,Decimal(row["credit"])) if use else ZERO)
    data["eligible"] = sum(not r["issue"] for r in data["rows"])
    data["total"] = str(sum((Decimal(r["amount"]) for r in data["rows"]),ZERO))
    data["applied"] = str(sum((Decimal(r["apply"]) for r in data["rows"]),ZERO))
    return jsonable_encoder(data)


@router.post("/preview")
def preview(cmd: Selection, db: Session = Depends(get_db), ctx: SchoolContext = Depends(planner)):
    lock(db,ctx,cmd)
    data = review(db,ctx,cmd)
    key = log(db,ctx,"preview",dict(selection=cmd.model_dump(mode="json"), snapshot=data))
    db.commit()
    return dict(id=key, **data)


def issue(db, sid, row, data):
    schedule = row["plan"]["summary"]["schedule"]
    invoices = []
    for i, part in enumerate(schedule):
        amount = Decimal(part["amount"])
        if not amount:
            continue
        start = data["start"] if i==0 else part["due"]
        end = (date.fromisoformat(schedule[i+1]["due"])-timedelta(days=1)
               if i+1<len(schedule) else date.fromisoformat(data["end"]))
        inv = FeeInvoice(school_id=sid, student_id=UUID(row["student"]), assignment_id=UUID(row["version"]),
            academic_year=data["year"], invoice_number="INV-"+uuid4().hex[:16],
            quarter=f"{i+1} / {len(schedule)}", description=row["plan"]["name"],
            period_start=date.fromisoformat(start), period_end=end, due_date=date.fromisoformat(part["due"]),
            amount_due=amount, amount_paid=ZERO, balance=amount, status="unpaid")
        invoices.append(inv)
        db.add(inv)
    db.flush()
    return invoices


@router.post("/post")
def post(cmd: Confirm, db: Session = Depends(get_db), ctx: SchoolContext = Depends(planner)):
    lock(db,ctx,cmd)
    sid = ctx.school_id
    source = db.execute(text("""SELECT data FROM fee_actions WHERE school_id=:sid AND id=:key
        AND kind='preview' AND actor=:actor"""), dict(sid=sid,key=cmd.preview,actor=ctx.user_id)).scalar()
    if not source:
        raise HTTPException(404, "Preview unavailable")
    previous = db.execute(text("SELECT data FROM fee_actions WHERE school_id=:sid AND request=:key"),
                          dict(sid=sid,key=cmd.preview)).scalar()
    if previous:
        return previous
    selection = Selection.model_validate(source["selection"])
    data = review(db,ctx,selection)
    if data != source["snapshot"]:
        raise HTTPException(409, "Billing changed. Preview again before posting.")
    if not data["policy"]["enabled"]:
        raise HTTPException(409, "Enable batch posting in this school first")
    strict = data["policy"]["strict"]
    if strict and any(r["issue"] for r in data["rows"]):
        raise HTTPException(409, "Resolve or deselect exceptions before posting this batch")
    if not any(not r["issue"] for r in data["rows"]):
        raise HTTPException(409, "No eligible learners in this preview")
    outcomes = []
    for row in data["rows"]:
        result = dict(placement=row["placement"], name=row["name"], number=row["number"], issue=row["issue"])
        outcomes.append(result)
        if row["issue"]:
            continue
        try:
            with db.begin_nested():
                student = UUID(row["student"])
                if selection.operation=="invoice":
                    bills = issue(db,sid,row,data)
                else:
                    ids = [UUID(i["id"]) for i in row["open"]]
                    bills = db.query(FeeInvoice).filter(FeeInvoice.school_id==sid,
                        FeeInvoice.student_id==student, FeeInvoice.id.in_(ids)
                        ).order_by(FeeInvoice.due_date,FeeInvoice.id).with_for_update().all()
                applied = apply_credit(db,sid,student,bills) if Decimal(row["apply"]) else []
                if sum((Decimal(a["allocated"]) for a in applied),ZERO)!=Decimal(row["apply"]):
                    raise HTTPException(409, "Credit changed. Review this learner again.")
                db.flush()
                posted = dict(invoices=[i.invoice_number for i in bills], allocated=applied,
                              amount=row["amount"], credit=row["apply"])
            result.update(posted)
        except IntegrityError:
            result["issue"] = "Invoice conflict. Review existing bills before retrying."
        except HTTPException as exc:
            result["issue"] = exc.detail
        if strict and result["issue"]:
            db.rollback()
            raise HTTPException(409, "Nothing posted. " + result["issue"])
    summary = dict(year=str(selection.year), operation=selection.operation, rows=outcomes, currency=data["currency"])
    log(db,ctx,"posted",summary,request=cmd.preview)
    db.commit()
    return summary


@router.get("/collections")
def collections(start: date, end: date, db: Session = Depends(get_db), ctx: SchoolContext = Depends(planner)):
    """Current position of bills due in the range, separate from cash received in that range."""
    from zoneinfo import ZoneInfo
    from datetime import datetime, time, timezone
    if end < start or end == date.max:
        raise HTTPException(422, "Check the reporting dates")
    sid = ctx.school_id
    school = db.get(School, sid)
    today = school_today(db, sid)
    zone = ZoneInfo(school.timezone or "Africa/Maseru")
    invoices = db.query(FeeInvoice, Person, Student).join(Student,Student.id==FeeInvoice.student_id
        ).join(Person,Person.id==Student.id).filter(
            FeeInvoice.school_id==sid, func.coalesce(FeeInvoice.due_date,FeeInvoice.period_end).between(start,end)
        ).order_by(FeeInvoice.due_date, FeeInvoice.invoice_number).all()
    credit = dict(db.query(FeePaymentAllocation.invoice_id,func.sum(FeePaymentAllocation.amount_allocated))
        .join(FeePayment,FeePayment.id==FeePaymentAllocation.payment_id).filter(
            FeePayment.school_id==sid, FeePaymentAllocation.allocation_kind=="credit",
            FeePaymentAllocation.invoice_id.in_([i.id for i,_,_ in invoices])
        ).group_by(FeePaymentAllocation.invoice_id).all())
    def midnight(day):
        return datetime.combine(day,time.min,zone).astimezone(timezone.utc).replace(tzinfo=None)
    received = db.query(func.sum(FeePayment.amount_paid)).filter(FeePayment.school_id==sid,
        FeePayment.created_at>=midnight(start),
        FeePayment.created_at<midnight(end+timedelta(days=1))).scalar() or ZERO
    totals = dict(billed=ZERO,allocated=ZERO,credits=ZERO,balance=ZERO,overdue=ZERO)
    rows = []
    for i,p,s in invoices:
        due = i.due_date or i.period_end
        amounts = dict(billed=i.amount_due, allocated=i.amount_paid, credits=credit.get(i.id,ZERO),
                       balance=i.balance, overdue=i.balance if due<today else ZERO)
        for key,value in amounts.items():
            totals[key] += value
        rows.append(dict(invoice=i.invoice_number,number=s.admission_number,name=f"{p.first_name} {p.last_name}",
                         due=due,status=i.status,**{k:str(v) for k,v in amounts.items()}))
    return dict(today=today, currency=school.currency, received=str(received), rows=rows,
                totals={k:str(v) for k,v in totals.items()})
