"""Serialize billing and receipts per school, keeping allocations and credits balanced."""
import logging
from .plan_guard import managed, policy
from decimal import Decimal
from uuid import uuid4

from dateutil.relativedelta import relativedelta
from fastapi import HTTPException
from sqlalchemy import func, text

from database.multi_tenant_school_management.models import (
    Class, FeeInvoice, FeePayment, FeePaymentAllocation, FeePlan, School,
    SchoolFeeConfiguration, Student, StudentCredit, StudentEnrollment,
)
from database.multi_tenant_school_management.schemas.notification import NotificationRead
from routes.finance_management.service.payment_component.generate_payment_number import generate_receipt_number
from routes.finance_management.service.payment_component.inner_components.reciept_creator import receipt_path
from routes.service.notifications import create_notification
from routes.workspace_access import record
from utils.school_date import school_today
from utils.school_pdf import document
from ws.broadcasting.stundent_payment import student_payment_socket


def money(value):
    amount = Decimal(str(value))
    if not amount.is_finite() or amount < 0 or amount >= 10**10 or amount != amount.quantize(Decimal(".01")):
        raise HTTPException(422, "Use non-negative amounts with at most two decimal places")
    return amount.quantize(Decimal(".01"))


def billing_context(db, student_id):
    sid = db.info["school_id"]
    school = db.query(School).filter_by(id=sid).with_for_update().one()
    enrollment = db.query(StudentEnrollment).filter_by(
        student_id=student_id, school_id=sid, is_current=True, status="active"
    ).with_for_update().first()
    if not enrollment or not enrollment.class_id:
        raise HTTPException(404, "No active class placement in this school")
    config = db.query(SchoolFeeConfiguration).filter_by(school_id=sid).first()
    if not config:
        raise HTTPException(409, "Configure school fees before billing")
    return school, config, db.get(Class, enrollment.class_id).grade_id


def issue(db, student_id, config, grade_id):
    if managed(db, config.school_id, student_id, config.year_start, config.year_end):
        return 0
    plans = db.query(FeePlan).filter_by(feeConfig_id=config.id, grade_id=grade_id).all()
    if len(plans) != 1:
        raise HTTPException(409, "Configure exactly one fee plan for this grade")
    plan = plans[0]
    start, end = config.year_start, config.year_end
    if end < start:
        raise HTTPException(422, "Invalid fee dates")
    if db.query(FeeInvoice).filter_by(school_id=config.school_id, student_id=student_id).filter(
        FeeInvoice.period_start <= end, FeeInvoice.period_end >= start,
        text("""NOT EXISTS (SELECT 1 FROM boarding_stays s
            WHERE s.school_id=fee_invoices.school_id AND s.rent_invoice=fee_invoices.id)""")
    ).first():
        return 0
    quarters = [money(v) for v in (plan.first_quarter, plan.second_quarter, plan.third_quarter, plan.fourth_quarter)]
    if not sum(quarters):
        raise HTTPException(422, "This plan has no charges")
    frequency = config.fee_structure.value
    if frequency == "quarterly":
        starts = [start + relativedelta(months=i*3) for i in range(4)]
        amounts = quarters
    elif frequency == "annual":
        starts, amounts = [start], [money(sum(quarters))]
    else:
        starts = [start + relativedelta(months=i) for i in range(12)]
        if end != start + relativedelta(months=12, days=-1):
            raise HTTPException(422, "Monthly fees require a full twelve-month billing period")
        amounts = []
        for amount in quarters:
            cents, extra = divmod(int(amount*100), 3)
            amounts.extend(Decimal(cents + (i < extra))/100 for i in range(3))
    if starts[-1] > end:
        raise HTTPException(422, "The configured year is too short for the fee schedule")
    created = 0
    for i, (first, amount) in enumerate(zip(starts, amounts)):
        if not amount:
            continue
        last = starts[i+1] - relativedelta(days=1) if i+1 < len(starts) else end
        label = {"annual":"Annual", "monthly":first.strftime("%b %Y"), "quarterly":f"Q{i+1}"}[frequency]
        db.add(FeeInvoice(student_id=student_id, school_id=config.school_id, fee_plan_id=plan.id,
            invoice_number="INV-" + uuid4().hex[:16], academic_year=str(start.year), quarter=label,
            description=plan.name, period_start=first, period_end=last, due_date=last,
            amount_due=amount, amount_paid=0, balance=amount, status="unpaid"))
        created += 1
    db.flush()
    return created


def outstanding(db, sid, student_id):
    return db.query(FeeInvoice).filter_by(school_id=sid, student_id=student_id).filter(
        FeeInvoice.balance > 0
    ).order_by(FeeInvoice.period_start, FeeInvoice.id).with_for_update().all()


def allocate(db, invoices, payment_id, amount, kind, partial=True):
    applied = []
    for inv in invoices:
        if not inv.balance or amount <= 0:
            continue
        if not partial and amount < inv.balance:
            raise HTTPException(422, "This school requires full invoice payments")
        used = min(amount, inv.balance)
        inv.amount_paid += used
        inv.balance -= used
        inv.status = "partial" if inv.balance else "paid"
        amount -= used
        db.add(FeePaymentAllocation(payment_id=payment_id, invoice_id=inv.id, amount_allocated=used, allocation_kind=kind))
        applied.append(dict(type=kind, quarter=inv.quarter, invoice=inv.invoice_number,
                            allocated=str(used), balance=str(inv.balance), status=inv.status))
    return amount, applied


def apply_credit(db, sid, student_id, invoices):
    allocations = []
    credits = db.query(StudentCredit).join(FeePayment).filter(
        StudentCredit.student_id == student_id, FeePayment.school_id == sid,
        FeePayment.student_id == student_id, StudentCredit.amount > 0
    ).order_by(StudentCredit.created_at, StudentCredit.id).with_for_update().all()
    for credit in credits:
        credit.amount, used = allocate(db, invoices, credit.source_payment_id, credit.amount, "credit")
        allocations.extend(used)
    return allocations


async def create_student_payment_nit(db, payLoad):
    learner = payLoad.student_id
    school, config, grade = billing_context(db, learner)
    sid = school.id
    amount = money(payLoad.amount_paid)
    ref = payLoad.reference.strip()
    method = payLoad.payment_method.strip()
    if not amount or not ref or not method:
        raise HTTPException(422, "Enter a positive payment, method and unique reference")
    if db.query(FeePayment).filter_by(school_id=sid).filter(
        func.lower(func.trim(FeePayment.reference)) == ref.lower()
    ).first():
        raise HTTPException(409, "This payment reference is already recorded")
    if not outstanding(db, sid, learner):
        issue(db, learner, config, grade)
    invoices = outstanding(db, sid, learner)
    # Managed plans can reserve credits for an explicit finance review.
    eligible = invoices if policy(db, sid)["credit"] == "automatic" else [
        i for i in invoices if i.assignment_id is None]
    credits = apply_credit(db, sid, learner, eligible)
    if not config.allow_late_payments and any(
        i.balance and i.due_date and i.due_date < school_today(db, sid) for i in invoices
    ):
        raise HTTPException(409, "Late payments are disabled for this school")
    payment = FeePayment(school_id=sid, student_id=learner, amount_paid=amount, reference=ref,
                         payment_method=method, payment_number=generate_receipt_number(db))
    db.add(payment)
    db.flush()
    remaining, applied = allocate(db, invoices, payment.id, amount, "payment", config.allow_partial_payments)
    if remaining:
        db.add(StudentCredit(student_id=learner, source_payment_id=payment.id,
                             amount=remaining, academic_year=str(config.year_start.year)))
    total = sum((inv.balance for inv in invoices), Decimal("0.00"))
    student = db.get(Student, learner)
    person = student.user.person
    name = f"{person.first_name} {person.last_name}" if person else student.admission_number
    lines = [(name, student.admission_number), ("Reference", ref[:28]), ("Method", method[:25]),
             ("Received", f"{school.currency} {amount:,.2f}")]
    lines.extend((row["invoice"], row["allocated"]) for row in applied)
    lines.extend([("New credit", f"{remaining:,.2f}"), ("Outstanding", f"{total:,.2f}")])
    pdf = document(school, "Fee receipt", f"{payment.payment_number} / {school_today(db,sid)}",
                   lines, payment.payment_number)
    path = receipt_path(sid, payment.id)
    path.parent.mkdir(parents=True, exist_ok=True)
    record(db, sid, db.info["actor"], "finance.receipt", {"payment":str(payment.id)}, learner)
    path.write_bytes(pdf.body)
    db.commit()
    response = dict(message="Payment processed successfully",
        payment=dict(payment_id=str(payment.id), student_id=str(learner), amount_paid=str(amount),
                     payment_method=method, reference=ref, created_at=payment.created_at.isoformat()),
        allocation_summary=dict(total_allocated=str(amount-remaining), total_invoices_affected=len(applied),
            fully_paid_invoices=sum(a["status"] == "paid" for a in applied),
            partially_paid_invoices=sum(a["status"] == "partial" for a in applied)),
        allocations=applied, prior_credit_allocations=credits,
        credit=dict(remaining_credit=str(remaining), credit_created=remaining > 0),
        student_snapshot=dict(student_id=str(learner), total_outstanding_after_payment=str(total),
                              status="partial" if total else "fully_paid"),
        receipt=dict(receipt_number=payment.payment_number, receipt_sequence=payment.payment_number,
                     academic_year=str(config.year_start.year),
                     receipt_file=f"/api/student-fee-payments/{payment.id}/receipt"))
    try:
        notice = create_notification(db, "finance", "Payment received", payment.payment_number,
                                     "PAYMENT_COMPLETED", school_id=sid)
        await student_payment_socket(notification=NotificationRead.model_validate(notice).model_dump(), data=response)
    except Exception:
        logging.exception("Notification failed after receipt was committed")
        db.rollback()
    return response
