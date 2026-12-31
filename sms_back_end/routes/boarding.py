"""Term accommodation and school-controlled rent invoicing."""
import json
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import Field, model_validator
from sqlalchemy import func, text
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session

from database.session import get_db
from database.multi_tenant_school_management.models import (
    FeeInvoice, FeePayment, FeePaymentAllocation, Person, School, SchoolMembership, Student, StudentEnrollment, User,
)
from database.multi_tenant_school_management.models.academic_core import AcademicTerm, AcademicYear
from routes.finance_management.batches import log as fee_action
from routes.finance_management.planning import Fields, Label, Money
from routes.service.school_actions import check_membership_after_lock, lock_school_read, verified_roles
from routes.workspace_access import lock_admins, record
from utils.school_context import SchoolContext, require_school_roles
from utils.school_date import school_today

router = APIRouter(prefix="/operations/boarding", tags=["Accommodation"])
admin = require_school_roles("school_admin")
staff = verified_roles("school_admin", "hostel_master", "hostel_matron", "bursar")
operators = require_school_roles("school_admin", "hostel_master", "hostel_matron")


class Change(Fields):
    school_id: UUID
    # Compare the original tab with the authenticated caller. The supplied ID
    # never grants privileges or becomes part of saved policy or room data.
    expected_actor: UUID | None = Field(default=None, exclude=True)


class Policy(Change):
    revision: int = Field(default=0, ge=0)
    enabled: bool = False
    allow_wardens: bool = False
    allow_bursar: bool = False
    allow_bursar_post: bool = False
    billing: Literal["estimate", "manual", "checkout"] = "estimate"
    due_days: int = Field(default=0, ge=0, le=365)
    proration: Literal["full_term", "per_night"] = "full_term"
    rent: Money = Decimal("0.00")


class Room(Change):
    id: UUID | None = None
    revision: int = Field(default=0, ge=0)
    campus: str = Field(default="", max_length=120)
    hostel: Label
    room: Label
    warden: UUID | None = None
    beds: list[Label] = Field(min_length=1)
    holds: list[Label] = Field(default_factory=list)
    rent: Money | None = None
    active: bool = True

    @model_validator(mode="after")
    def unique(self):
        if len(set(b.casefold() for b in self.beds)) != len(self.beds) or not set(self.holds)<=set(self.beds):
            raise ValueError("Use distinct beds and hold only listed beds.")
        return self


class Reservation(Change):
    reservation_ref: UUID | None = None
    room: UUID
    bed: Label
    student: UUID
    term: UUID
    arrival: date
    departure: date
    room_revision: int
    policy_revision: int
    currency: Label


class Action(Change):
    action: Literal["check_in", "check_out", "cancel"]
    policy_revision: int | None = Field(default=None, ge=0, strict=True)


def check(ok, detail, status=409):
    if not ok:
        raise HTTPException(status, detail)


def policy(db, sid):
    data = db.scalar(text("SELECT data FROM boarding_policy WHERE school_id=:sid"),dict(sid=sid))
    return Policy.model_validate(data) if data else Policy(school_id=sid)


def access(db, ctx, cmd=None):
    sid = ctx.school_id
    if cmd:
        check(cmd.school_id==sid, "School changed. Reload boarding.",403)
        if cmd.expected_actor is not None:
            check(cmd.expected_actor == ctx.user_id, "Account changed. Reload boarding.", 403)
        lock_admins(db,sid)
        check_membership_after_lock(db,ctx)
    else:
        lock_school_read(db,ctx)
    rules = policy(db,sid)
    if not ctx.is_platform_admin and ctx.role!="school_admin":
        allowed = rules.allow_bursar if ctx.role=="bursar" else rules.allow_wardens
        check(rules.enabled and allowed,"Boarding access is disabled.",403)
    return rules


def inventory(db,sid):
    return {row.id:Room.model_validate(row.data) for row in db.execute(
        text("SELECT id,data FROM boarding_rooms WHERE school_id=:sid ORDER BY data->>'hostel',data->>'room'"),
        dict(sid=sid))}


def wardens(db,sid):
    return dict(db.query(User.id,User.username).join(SchoolMembership, SchoolMembership.user_id==User.id)
                .filter(SchoolMembership.school_id==sid,SchoolMembership.is_active,
                        SchoolMembership.role.in_(("hostel_master","hostel_matron"))).all())


def allowed_room(ctx, room):
    return ctx.is_platform_admin or ctx.role in ("school_admin","bursar") or room.warden==ctx.user_id


def terms(db,sid):
    return db.query(AcademicTerm).join(AcademicYear, AcademicYear.id==AcademicTerm.academic_year_id).filter(
        AcademicTerm.school_id==sid, AcademicYear.school_id==sid, AcademicTerm.is_closed.is_(False),
        AcademicYear.is_closed.is_(False))


def learners(db,sid):
    return db.query(StudentEnrollment,Person,Student.admission_number).join(
        Person,Person.id==StudentEnrollment.student_id).join(Student,Student.id==StudentEnrollment.student_id).filter(
        StudentEnrollment.school_id==sid,StudentEnrollment.is_current,StudentEnrollment.status=="active")


def enrolled_for_stay(db, sid, student, term, arrival, departure):
    # Departure is exclusive. Recheck the remaining nights on arrival because
    # an enrolment may have been shortened since the reservation was made.
    enrollment = StudentEnrollment
    last_night = departure - timedelta(days=1)
    return learners(db, sid).filter(
        enrollment.student_id == student, enrollment.academic_year_id == term.academic_year_id,
        enrollment.start_date.is_(None) | (enrollment.start_date <= arrival),
        enrollment.end_date.is_(None) | (enrollment.end_date >= last_night),
    ).with_for_update(of=enrollment).first() is not None


def estimate(snapshot, arrival, departure):
    amount = Decimal(snapshot["rent"])
    if snapshot["proration"]=="per_night":
        amount = amount * (departure-arrival).days / snapshot["nights"]
    return str(amount.quantize(Decimal("0.01"),rounding=ROUND_HALF_UP))


@router.put("/policy")
def configure(cmd: Policy, db: Session=Depends(get_db), ctx: SchoolContext=Depends(admin)):
    current = access(db,ctx,cmd)
    check(not cmd.allow_bursar_post or cmd.allow_bursar, "Enable bursar access before granting posting rights.", 422)
    check(current.revision==cmd.revision, "Settings changed. Reload boarding.")
    if not cmd.enabled:
        check(not db.scalar(text("""SELECT 1 FROM boarding_stays WHERE school_id=:sid
              AND status IN ('reserved','in_house') LIMIT 1"""),dict(sid=ctx.school_id)),
              "Close or cancel open stays before disabling boarding.")
    saved = cmd.model_copy(update={"revision":cmd.revision+1})
    db.execute(text("""INSERT INTO boarding_policy(school_id,data) VALUES (:sid,CAST(:data AS jsonb))
        ON CONFLICT(school_id) DO UPDATE SET data=excluded.data"""),
        dict(sid=ctx.school_id,data=saved.model_dump_json()))
    record(db,ctx.school_id,ctx.user_id,"boarding.policy",saved.model_dump(mode="json"))
    db.commit()
    return saved


@router.put("/rooms")
def save_room(cmd: Room, db: Session=Depends(get_db), ctx: SchoolContext=Depends(admin)):
    check(access(db,ctx,cmd).enabled, "Enable boarding first.",403)
    sid = ctx.school_id
    current = inventory(db,sid)
    old = current.get(cmd.id)
    check((not cmd.id and not cmd.revision) or (old and old.revision==cmd.revision),
          "Room changed or unavailable. Reload boarding.")
    check(not cmd.warden or cmd.warden in wardens(db,sid),"Choose a current school warden.",422)
    key = cmd.id or uuid4()
    used = set(db.scalars(text("""SELECT bed FROM boarding_stays WHERE school_id=:sid
        AND room=:room AND status IN ('reserved','in_house')"""),dict(sid=sid,room=key)))
    check(not used or (cmd.active and used<=set(cmd.beds)-set(cmd.holds)),
          "A reserved or occupied bed cannot be removed or held.")
    saved = cmd.model_copy(update=dict(id=key,revision=cmd.revision+1))
    try:
        db.execute(text("""INSERT INTO boarding_rooms(school_id,id,data) VALUES (:sid,:id,CAST(:data AS jsonb))
            ON CONFLICT(school_id,id) DO UPDATE SET data=excluded.data"""),
            dict(sid=sid,id=key,data=saved.model_dump_json()))
    except IntegrityError:
        db.rollback()
        raise HTTPException(409,"This hostel already has a room with that name.") from None
    record(db,sid,ctx.user_id,"boarding.room",saved.model_dump(mode="json"))
    db.commit()
    return saved


def reservation_receipt(db, ctx, reference):
    # Only a committed event by the same actor in this school can confirm
    # a lost response. Never infer success from a matching bed or name.
    if reference is None:
        return None
    return db.scalar(text("""SELECT details->>'id' FROM tutor_access_log
        WHERE school_id=:sid AND actor_id=:actor AND action='boarding.reserve'
          AND details->>'reservation_ref'=:reference LIMIT 1"""),
        dict(sid=ctx.school_id, actor=ctx.user_id, reference=str(reference)))


@router.post("/stays")
def reserve(cmd: Reservation, db: Session=Depends(get_db), ctx: SchoolContext=Depends(operators)):
    sid = ctx.school_id
    rules = access(db,ctx,cmd)
    check(rules.enabled, "Boarding is disabled.",403)
    room = inventory(db,sid).get(cmd.room)
    check(room and allowed_room(ctx,room), "Room unavailable.",404)
    # access() holds the school lock until the stay and audit commit.
    check(reservation_receipt(db, ctx, cmd.reservation_ref) is None,
          "Reservation already processed. Refresh the register.")
    check(room.active and cmd.bed in room.beds and cmd.bed not in room.holds,"Bed unavailable.")
    code = db.get(School,sid).currency
    check((rules.revision,room.revision,code)==(cmd.policy_revision,cmd.room_revision,cmd.currency),
          "Room or rent settings changed. Reload boarding.")
    term = terms(db,sid).filter(AcademicTerm.id==cmd.term).with_for_update(of=AcademicTerm).first()
    check(term and max(term.start_date,school_today(db,sid))<=cmd.arrival<cmd.departure<=term.end_date+timedelta(days=1),
          "Use at least one night within an open term, starting today or later.",422)
    check(enrolled_for_stay(db, sid, cmd.student, term, cmd.arrival, cmd.departure),
          "Select an enrolled learner for this academic year.",422)
    snapshot = dict(currency=code, rent=str(room.rent if room.rent is not None else rules.rent),
                    proration=rules.proration,nights=(term.end_date-term.start_date).days+1,
                    hostel=room.hostel,room=room.room,term=term.name)
    key = uuid4()
    args = dict(sid=sid,id=key,room=room.id,bed=cmd.bed,student=cmd.student,term=cmd.term,
                arrival=cmd.arrival,departure=cmd.departure,terms=json.dumps(snapshot))
    try:
        db.execute(text("""INSERT INTO boarding_stays(school_id,id,room,bed,student,term,arrival,departure,status,terms)
            VALUES(:sid,:id,:room,:bed,:student,:term,:arrival,:departure,'reserved',CAST(:terms AS jsonb))"""),args)
        db.execute(text("""INSERT INTO boarding_nights(school_id,stay,room,bed,student,night)
            SELECT :sid,:id,:room,:bed,:student,CAST(:arrival AS date)+n
            FROM generate_series(0,CAST(:departure AS date)-CAST(:arrival AS date)-1) AS n"""),args)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409,"This bed or learner already has a reservation for these dates.") from None
    details = dict(id=str(key))
    if cmd.reservation_ref is not None:
        details["reservation_ref"] = str(cmd.reservation_ref)
    record(db, sid, ctx.user_id, "boarding.reserve", details)
    db.commit()
    return dict(id=key,estimate=estimate(snapshot,cmd.arrival,cmd.departure),currency=code)


class Approval(Change):
    revision: int
    amount: Money
    currency: Label
    approve_overstay: bool = False


def can_post(ctx, rules):
    return rules.enabled and rules.billing != "estimate" and (
        ctx.is_platform_admin or ctx.role == "school_admin" or
        (ctx.role == "bursar" and rules.allow_bursar and rules.allow_bursar_post))


def charge(row):
    return Decimal(estimate(row.terms, row.checked_in, row.checked_out)) if row.checked_out > row.checked_in else Decimal("0.00")


def issue_rent(db, ctx, rules, key, approval=None):
    sid = ctx.school_id
    args = dict(sid=sid, key=key)
    row = db.execute(text("SELECT * FROM boarding_stays WHERE school_id=:sid AND id=:key FOR UPDATE"), args).first()
    check(row and row.status == "departed", "Select a completed stay.", 404)
    if row.rent_invoice:
        return dict(invoice=row.rent_invoice)
    amount = charge(row)
    if approval:
        check((approval.amount, approval.currency) == (amount, row.terms["currency"]), "Review the current rent.")
    if not amount:
        return dict(invoice=None)

    def defer(reason):
        db.execute(text("UPDATE boarding_stays SET rent_error=:reason WHERE school_id=:sid AND id=:key"),
                   dict(**args, reason=reason))
        record(db, sid, ctx.user_id, "boarding.rent_exception", dict(id=str(key), reason=reason))
        return dict(error=reason)

    if row.checked_out > row.departure and not (approval and approval.approve_overstay):
        return defer("Overstay requires approval of the actual stay.")
    if db.get(School, sid).currency != row.terms["currency"]:
        return defer("School currency differs from the reservation.")
    term = terms(db, sid).filter(AcademicTerm.id == row.term).with_for_update(of=[AcademicTerm, AcademicYear]).first()
    if not term:
        return defer("Review the closed term or academic year.")
    if not learners(db, sid).filter(StudentEnrollment.student_id == row.student,
            StudentEnrollment.academic_year_id == term.academic_year_id).with_for_update(of=StudentEnrollment).first():
        return defer("Review the learner’s enrolment for this year.")
    if db.scalar(text("""SELECT 1 FROM boarding_stays
            WHERE school_id=:sid AND student=:student AND term=:term AND rent_invoice IS NOT NULL
            AND (:full_term OR terms->>'proration'='full_term') LIMIT 1"""),
            dict(sid=sid, student=row.student, term=row.term, full_term=row.terms["proration"]=="full_term")):
        return defer("Rent already invoiced for this term. Review in Finance.")
    invoice = FeeInvoice(school_id=sid, student_id=row.student, academic_year=term.academic_year.name,
        invoice_number="INV-"+uuid4().hex[:16], description=f"Boarding rent · {row.terms['term']} · {row.terms['hostel']}",
        period_start=row.checked_in, period_end=row.checked_out-timedelta(days=1),
        due_date=school_today(db, sid)+timedelta(days=rules.due_days), amount_due=amount,
        amount_paid=0, balance=amount, status="unpaid")
    try:
        with db.begin_nested():
            invoice.assignment_id = fee_action(db, ctx, "boarding", dict(stay=key,
                summary=dict(currency=row.terms["currency"], amount=str(amount))), request=key)
            db.add(invoice)
            db.flush()
            db.execute(text("""UPDATE boarding_stays SET rent_invoice=:invoice, rent_due=:amount, rent_error=NULL
                WHERE school_id=:sid AND id=:key"""), dict(**args, invoice=invoice.id, amount=amount))
    except (IntegrityError, DataError):
        return defer("Invoice could not be saved. Review the charge before retrying.")
    record(db, sid, ctx.user_id, "boarding.invoice", dict(id=str(key), invoice=str(invoice.id),
           amount=str(amount), currency=row.terms["currency"], automatic=approval is None,
           overstay=row.checked_out > row.departure))
    return dict(invoice=invoice.id)


@router.post("/stays/{key}/invoice")
def post_rent(key: UUID, cmd: Approval, db: Session=Depends(get_db),
              ctx: SchoolContext=Depends(require_school_roles("school_admin", "bursar"))):
    rules = access(db, ctx, cmd)
    check(can_post(ctx, rules), "Rent posting is disabled.", 403)
    check(rules.revision == cmd.revision, "Settings changed. Review rent again.")
    result = issue_rent(db, ctx, rules, key, cmd)
    db.commit()
    return result


def ledger(db, sid):
    linked = text("SELECT rent_invoice FROM boarding_stays WHERE school_id=:sid AND rent_invoice IS NOT NULL").bindparams(sid=sid)
    invoices = {i.id:i for i in db.query(FeeInvoice).filter(FeeInvoice.school_id == sid, FeeInvoice.id.in_(linked))}
    a = FeePaymentAllocation
    payments = dict(db.query(a.invoice_id, func.sum(a.amount_allocated)).join(FeePayment, FeePayment.id == a.payment_id)
        .join(FeeInvoice, FeeInvoice.id == a.invoice_id).filter(FeePayment.school_id == sid,
        FeeInvoice.school_id == sid, FeePayment.student_id == FeeInvoice.student_id,
        a.invoice_id.in_(linked)).group_by(a.invoice_id).all())
    return invoices, payments


def reconcile(row, invoices, payments):
    amount = charge(row)
    data = dict(amount=str(amount), issue=row.rent_error, posted=bool(row.rent_invoice))
    if not row.rent_invoice:
        if row.checked_out > row.departure and amount and not row.rent_error:
            data["issue"] = "Review overstay."
        return data
    item = invoices.get(row.rent_invoice)
    if not item or item.student_id != row.student:
        return dict(data, issue="Review invoice link.")
    paid = payments.get(item.id, Decimal("0.00"))
    if (amount != row.rent_due or amount != item.amount_due or paid != item.amount_paid or
            item.balance != amount-paid or paid < 0 or paid > amount):
        data["issue"] = "Invoice or payment mismatch. Review in Finance."
    return dict(data, invoice=item.invoice_number, due=item.due_date, paid=str(paid), balance=str(item.balance))


@router.post("/stays/{key}")
def change(key: UUID, cmd: Action, db: Session=Depends(get_db), ctx: SchoolContext=Depends(operators)):
    sid = ctx.school_id
    rules = access(db,ctx,cmd)
    check(rules.enabled,"Boarding is disabled.",403)
    today = school_today(db,sid)
    args = dict(sid=sid,key=key,today=today)
    row = db.execute(text("""SELECT * FROM boarding_stays WHERE school_id=:sid AND id=:key FOR UPDATE"""),args).first()
    check(row and allowed_room(ctx,inventory(db,sid)[row.room]),"Stay unavailable.",404)
    # Read the policy under the same school lock as configure(). A checkout
    # confirmed in estimate mode must never silently start issuing invoices.
    # Older clients without a revision can still perform non-billing actions.
    if cmd.policy_revision is not None or (cmd.action == "check_out" and rules.billing == "checkout"):
        check(cmd.policy_revision == rules.revision, "Boarding settings changed. Refresh and review the stay.")
    if cmd.action=="check_in":
        check(row.status=="reserved" and row.arrival<=today<row.departure,"Check in during the reservation.")
        term = terms(db, sid).filter(AcademicTerm.id == row.term).with_for_update(of=AcademicTerm).first()
        check(term and term.start_date <= today and row.departure - timedelta(days=1) <= term.end_date
              and enrolled_for_stay(db, sid, row.student, term, today, row.departure),
              "Check the term and active enrolment before arrival.")
        check(not db.scalar(text("""SELECT 1 FROM boarding_stays WHERE school_id=:sid AND status='in_house'
            AND (student=:student OR (room=:room AND bed=:bed)) LIMIT 1"""),
            dict(sid=sid,student=row.student,room=row.room,bed=row.bed)),
            "Check out the previous occupant or stay first.")
        db.execute(text("""UPDATE boarding_stays SET checked_in=:today,status='in_house'
            WHERE school_id=:sid AND id=:key"""),args)
    elif cmd.action=="cancel":
        check(row.status=="reserved","Only a reservation can be cancelled.")
        db.execute(text("DELETE FROM boarding_nights WHERE school_id=:sid AND stay=:key"),args)
        db.execute(text("UPDATE boarding_stays SET status='cancelled' WHERE school_id=:sid AND id=:key"),args)
    else:
        check(row.status=="in_house" and today>=row.checked_in,"Check in before checking out.")
        db.execute(text("""DELETE FROM boarding_nights WHERE school_id=:sid AND stay=:key AND night>=:today"""),args)
        db.execute(text("""UPDATE boarding_stays SET checked_out=:today,status='departed'
            WHERE school_id=:sid AND id=:key"""),args)
        if rules.billing == "checkout":
            issue_rent(db, ctx, rules, key)
    record(db,sid,ctx.user_id,"boarding."+cmd.action,dict(id=str(key),day=str(today)))
    db.commit()
    return dict(id=key)


def room_occupancy(rooms, occupied, reserved):
    """Partition beds in the caller's active rooms for the current school day."""
    rows = []
    for room in rooms:
        if not room.active:
            continue
        beds = {(room.id, label) for label in room.beds}
        held = {(room.id, label) for label in room.holds}
        in_house = beds & occupied
        booked = beds & reserved
        # A guest due out can still be in a bed reserved for tonight.
        # Count the bed once and flag the handover separately.
        rows.append(dict(
            id=room.id, campus=room.campus, hostel=room.hostel, room=room.room,
            beds=len(beds), held=len(held - in_house - booked), occupied=len(in_house),
            reserved=len(booked - in_house), conflicts=len(in_house & booked),
            available=len(beds - held - in_house - booked),
        ))
    return rows


@router.get("/access")
def boarding_access(response: Response, db: Session=Depends(get_db), ctx: SchoolContext=Depends(staff)):
    """Revalidate a mounted register without reading learner or rent records."""
    rules = access(db, ctx)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Tutor-User-Id"] = str(ctx.user_id)
    assigned = None
    if not ctx.is_platform_admin and ctx.role in ("hostel_master", "hostel_matron"):
        assigned = sorted(str(r.id) for r in inventory(db, ctx.school_id).values() if allowed_room(ctx, r))
    return dict(school_id=str(ctx.school_id), enabled=rules.enabled,
                can_bill=can_post(ctx, rules), assigned_rooms=assigned)


@router.get("")
def dashboard(response: Response, db: Session=Depends(get_db), ctx: SchoolContext=Depends(staff),
              reservation_ref: UUID | None = None):
    response.headers["X-Tutor-User-Id"] = str(ctx.user_id)
    response.headers["Cache-Control"] = "private, no-store"
    sid = ctx.school_id
    rules = access(db,ctx)
    today = school_today(db,sid)
    manage = ctx.is_platform_admin or ctx.role=="school_admin"
    operate = manage or ctx.role in ("hostel_master","hostel_matron")
    data = dict(policy=rules,manage=manage,operate=operate,today=today,currency=db.get(School,sid).currency)
    if not rules.enabled:
        return data
    rooms = {k:r for k,r in inventory(db,sid).items() if allowed_room(ctx,r)}
    available = {(r.id,b) for r in rooms.values() if r.active for b in r.beds if b not in r.holds}
    active = learners(db,sid).order_by(Person.last_name,Person.first_name).all()
    names = {e.student_id:f"{p.first_name} {p.last_name}" for e,p,_ in active}
    finance = manage or ctx.role == "bursar"
    if finance:
        invoices, payments = ledger(db, sid)
    stays, occupied, reserved = [], set(), set()
    for r in db.execute(text("""SELECT * FROM boarding_stays WHERE school_id=:sid
            ORDER BY arrival DESC,id"""),dict(sid=sid)):
        if r.room not in rooms:
            continue
        if r.status=="in_house":
            occupied.add((r.room,r.bed))
        if r.status=="reserved" and r.arrival<=today<r.departure:
            reserved.add((r.room,r.bed))
        start,end = r.checked_in or r.arrival,r.checked_out or r.departure
        overdue = (r.checked_out and r.checked_out>r.departure) or (r.status=="in_house" and today>r.departure)
        amount = None if overdue else ("0.00" if r.status=="cancelled" or start==end else estimate(r.terms,start,end))
        stays.append(dict(id=r.id,room_id=r.room,rent=reconcile(r,invoices,payments) if finance and r.status=="departed" else None,status=r.status,name=names.get(r.student,"Closed enrolment"),
                          hostel=r.terms["hostel"],room=r.terms["room"],bed=r.bed,arrival=r.arrival,
                          departure=r.departure,checked_in=r.checked_in,checked_out=r.checked_out,
                          estimate=amount,currency=r.terms["currency"],term=r.terms["term"]))
    if reservation_ref is not None:
        receipt = reservation_receipt(db, ctx, reservation_ref)
        # A prior assignment cannot restore access to a withdrawn room.
        data["confirmed_stay"] = next((s["id"] for s in stays if str(s["id"]) == receipt), None)
    return dict(**data,finance=finance,can_bill=can_post(ctx,rules),rooms=list(rooms.values()),wardens=wardens(db,sid) if manage else {},
        students=[dict(id=e.student_id,name=names[e.student_id],number=number,year=e.academic_year_id)
                  for e,_,number in active if e.academic_year_id] if operate and (rooms or manage) else [],
        terms=[dict(id=t.id,name=t.name,year=t.academic_year_id,start=t.start_date,end=t.end_date)
               for t in terms(db,sid).filter(AcademicTerm.end_date>=today).order_by(AcademicTerm.start_date)],
        occupancy=room_occupancy(rooms.values(), occupied, reserved),
        stays=stays,summary=dict(occupied=len(occupied),reserved=len(reserved),
            conflicts=len(occupied & reserved),available=len(available-occupied-reserved),
            held=sum(len(r.holds) for r in rooms.values() if r.active),capacity=len(available)))
