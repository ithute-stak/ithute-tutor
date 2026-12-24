from sqlalchemy import text
from .plan_guard import managed
from uuid import UUID

from sqlalchemy.orm import Session

from fastapi import HTTPException
from uuid import uuid4
from routes.finance_management.service.create_fee_payment import billing_context, money
from database.multi_tenant_school_management.models import FeePlan, FeePaymentAllocation

from database.finace_management.models.feeInvoice import FeeInvoice
from database.finace_management.schemas.feeInvoice import FeeInvoiceCreate, FeeInvoiceUpdate


def create_fee_invoice(db: Session, payload: FeeInvoiceCreate, school_id: UUID):
    data = payload.model_dump(exclude={"school_id"})
    data["school_id"] = school_id
    _, config, grade = billing_context(db, payload.student_id)
    if managed(db, school_id, payload.student_id, payload.period_start, payload.period_end):
        raise HTTPException(409, "Review this learner in fee batches")
    if not db.query(FeePlan).filter_by(id=payload.fee_plan_id, grade_id=grade, feeConfig_id=config.id).first():
        raise HTTPException(422, "The fee plan does not match this learner's grade")
    if payload.amount_paid or payload.status != "unpaid" or payload.period_start > payload.period_end:
        raise HTTPException(422, "Create an unpaid invoice with valid dates and record payments separately")
    if db.query(FeeInvoice).filter_by(school_id=school_id, student_id=payload.student_id,
            fee_plan_id=payload.fee_plan_id,period_start=payload.period_start,period_end=payload.period_end).first():
        raise HTTPException(409, "This period is already invoiced")
    data["balance"] = data["amount_due"] = money(payload.amount_due)
    if not data["balance"]:
        raise HTTPException(422, "Enter a positive invoice amount")
    invoice = FeeInvoice(invoice_number="INV-"+uuid4().hex[:16], **data)
    db.add(invoice)
    db.commit()
    db.refresh(invoice)
    return invoice


def get_fee_invoices(db: Session, school_id: UUID):
    return db.query(FeeInvoice).filter(FeeInvoice.school_id == school_id).all()


def get_fee_invoice(db: Session, invoice_id: UUID, school_id: UUID):
    return (
        db.query(FeeInvoice)
        .filter(FeeInvoice.id == invoice_id, FeeInvoice.school_id == school_id)
        .first()
    )


def editable_invoice(db, invoice_id, school_id):
    invoice = db.query(FeeInvoice).filter_by(id=invoice_id, school_id=school_id).with_for_update().first()
    if invoice and invoice.assignment_id:
        raise HTTPException(409, "Posted learner plan invoices cannot be edited or deleted")
    if invoice and db.scalar(text("SELECT 1 FROM course_bills WHERE school_id=:sid AND invoice=:id"), dict(sid=school_id,id=invoice_id)):
        raise HTTPException(409, "Posted registration invoices cannot be edited or deleted")
    if invoice and (invoice.amount_paid or db.query(FeePaymentAllocation).filter_by(invoice_id=invoice.id).first()):
        raise HTTPException(409, "Invoices with payments are immutable")
    return invoice


def update_fee_invoice(
    db: Session,
    invoice_id: UUID,
    payload: FeeInvoiceUpdate,
    school_id: UUID,
):
    from routes.workspace_access import lock_admins
    lock_admins(db, school_id)
    invoice = editable_invoice(db, invoice_id, school_id)
    if not invoice:
        return None
    changes = payload.model_dump(exclude_unset=True)
    if changes.keys() & {"amount_paid", "status", "balance"}:
        raise HTTPException(422, "Balances are calculated from receipts")
    for key, value in changes.items():
        setattr(invoice, key, value)
    if (not invoice.period_start or not invoice.period_end or invoice.period_start > invoice.period_end
            or not invoice.amount_due):
        raise HTTPException(422, "Check the invoice dates and amount")
    if managed(db, school_id, invoice.student_id, invoice.period_start, invoice.period_end):
        raise HTTPException(409, "Review this learner in fee batches")
    invoice.balance = invoice.amount_due = money(invoice.amount_due)
    db.commit()
    db.refresh(invoice)
    return invoice


def delete_fee_invoice(db: Session, invoice_id: UUID, school_id: UUID):
    invoice = editable_invoice(db, invoice_id, school_id)
    if not invoice:
        return None
    db.delete(invoice)
    db.commit()
    return invoice
