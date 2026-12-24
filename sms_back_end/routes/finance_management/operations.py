"""School payment controls. Sandbox events never enter the receipt ledger."""
import csv
import logging
from datetime import datetime, timedelta
from decimal import Decimal
from io import StringIO
from typing import Annotated, Literal
from uuid import UUID, uuid4, uuid5
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import Field, model_validator
from sqlalchemy import text, func
from sqlalchemy.orm import Session

from database.session import SessionLocal, bind_school, get_db
from database.multi_tenant_school_management.models import (
    FeeInvoice, FeePayment, Notification, ParentStudent, School, SchoolMembership, StudentEnrollment,
)
from routes.finance_management.batches import Change, lock, log
from routes.finance_management.family_invoices import policy as invoice_policy
from routes.workspace_access import lock_admins, record
from utils.school_context import SchoolContext, get_school_context, require_school_roles

router = APIRouter(prefix="/finance/operations", tags=["Payment operations"])
admin = require_school_roles("school_admin")
Name = Annotated[str, Field(min_length=1, max_length=60, pattern=r"^[^\x00-\x1f]+$")]
Offset = Annotated[int, Field(ge=-365, le=365)]


class Settings(Change):
    version: UUID | None = None
    providers: list[Name] = Field(default_factory=list, max_length=20)
    sandbox: bool = False
    automatic: bool = False
    offsets: list[Offset] = Field(default_factory=list, max_length=24)
    hour: int = Field(default=9, ge=0, le=23)
    message: str = Field(default="", max_length=250)
    export: bool = False
    statements: bool = False
    debit: str = Field(default="", max_length=40)
    credit: str = Field(default="", max_length=40)

    @model_validator(mode="after")
    def check(self):
        if (self.sandbox or self.statements) and not self.providers:
            raise ValueError("Add a provider.")
        if len(set(p.casefold() for p in self.providers)) != len(self.providers):
            raise ValueError("Use distinct provider names.")
        if self.export and (not self.debit or not self.credit or self.debit.casefold() == self.credit.casefold()):
            raise ValueError("Choose different debit and credit accounts.")
        self.offsets = sorted(set(self.offsets))
        return self


def settings(db, sid):
    row = db.execute(text("""SELECT id,data FROM fee_actions WHERE school_id=:sid
        AND kind='payment_settings' ORDER BY seq DESC LIMIT 1"""), {"sid": sid}).first()
    return Settings(school_id=sid, version=row.id, **row.data) if row else Settings(school_id=sid)


@router.put("")
def configure(cmd: Settings, db: Session = Depends(get_db), ctx: SchoolContext = Depends(admin)):
    lock(db, ctx, cmd)
    if cmd.version != settings(db, ctx.school_id).version:
        raise HTTPException(409, "Settings changed. Reload before saving.")
    key = log(db, ctx, "payment_settings", cmd.model_dump(exclude={"school_id", "version"}))
    db.commit()
    return cmd.model_copy(update={"version": key})


def payable(invoice):
    return invoice.status in ("unpaid", "partial", "overdue") and (invoice.balance or 0) > 0


def currency(db, sid, invoice):
    if not invoice.assignment_id:
        return db.get(School, sid).currency
    return db.scalar(text("""SELECT data->'summary'->>'currency' FROM fee_actions
        WHERE school_id=:sid AND id=:id"""), dict(sid=sid, id=invoice.assignment_id))


def offer(db, config, invoice):
    if config.sandbox and payable(invoice):
        code = currency(db, config.school_id, invoice)
        if code:
            return dict(providers=config.providers, currency=code, version=config.version)


class Checkout(Change):
    request: UUID
    version: UUID
    student: UUID
    invoice: UUID
    provider: Name
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    currency: Name
    scenario: Literal["approved", "declined", "cancelled", "mismatch"]


def reconcile(db, ctx, key, item):
    invoice = db.query(FeeInvoice).filter_by(school_id=ctx.school_id, id=UUID(item["invoice"]),
                                             student_id=UUID(item["student"])).first()
    match = (invoice and payable(invoice) and item["reported"] == item["amount"]
             and invoice.balance == Decimal(item["amount"])
             and currency(db, ctx.school_id, invoice) == item["currency"])
    status = "matched" if match else "exception"
    log(db, ctx, "sandbox_review", {"status": status}, placement=key)
    return status


def status_for(db, sid, key, item):
    return db.scalar(text("""SELECT data->>'status' FROM fee_actions WHERE school_id=:sid
        AND kind='sandbox_review' AND placement=:key ORDER BY seq DESC LIMIT 1"""),
        dict(sid=sid, key=key)) or item["status"]


@router.post("/checkout")
def checkout(cmd: Checkout, db: Session = Depends(get_db), ctx: SchoolContext = Depends(get_school_context)):
    from routes.portal import _require_family
    lock(db, ctx, cmd)
    sid = ctx.school_id
    _require_family(db, ctx, cmd.student)
    invoice = db.query(FeeInvoice).filter_by(school_id=sid, student_id=cmd.student, id=cmd.invoice).first()
    if not invoice or not invoice_policy(db, sid).allows(invoice):
        raise HTTPException(404, "Invoice unavailable")
    payload = cmd.model_dump(mode="json")
    request_key = uuid5(sid, f"sandbox/{ctx.user_id}/{cmd.request}")
    payload["amount"] = f"{cmd.amount:.2f}"
    prior = db.execute(text("""SELECT id,actor,kind,data FROM fee_actions
        WHERE school_id=:sid AND request=:request"""), dict(sid=sid, request=request_key)).first()
    if prior:
        if prior.kind != "sandbox" or prior.actor != ctx.user_id or any(
                prior.data.get(k) != v for k, v in payload.items()):
            raise HTTPException(409, "Request already used.")
        return dict(id=prior.id, status=status_for(db, sid, prior.id, prior.data))
    config = settings(db, sid)
    if not config.sandbox or config.version != cmd.version or cmd.provider not in config.providers:
        raise HTTPException(409, "Checkout settings changed. Refresh the portal.")
    if not payable(invoice) or cmd.amount != invoice.balance or cmd.currency != currency(db, sid, invoice):
        raise HTTPException(409, "Balance changed. Refresh the portal.")
    pending = cmd.scenario in ("approved", "mismatch")
    item = dict(payload, number=invoice.invoice_number, reference="TEST-" + uuid4().hex,
                status="pending" if pending else cmd.scenario,
                reported=payload["amount"] if cmd.scenario == "approved" else "0.00")
    key = log(db, ctx, "sandbox", item, request=request_key)
    status = reconcile(db, ctx, key, item) if pending and config.automatic else item["status"]
    db.commit()
    return dict(id=key, status=status)


@router.post("/{key}/reconcile")
def review(key: UUID, cmd: Change, db: Session = Depends(get_db), ctx: SchoolContext = Depends(admin)):
    lock(db, ctx, cmd)
    item = db.scalar(text("""SELECT data FROM fee_actions WHERE school_id=:sid
        AND id=:key AND kind='sandbox'"""), dict(sid=ctx.school_id, key=key))
    if not item:
        raise HTTPException(404, "Transaction unavailable")
    status = status_for(db, ctx.school_id, key, item)
    if status == "pending":
        status = reconcile(db, ctx, key, item)
        db.commit()
    return {"status": status}


@router.get("")
def dashboard(response: Response, before: int | None = None, db: Session = Depends(get_db),
              ctx: SchoolContext = Depends(admin)):
    response.headers["Cache-Control"] = "private, no-store"
    rows = db.execute(text("""SELECT t.id,t.seq,t.saved_at,t.data,
        (SELECT r.data->>'status' FROM fee_actions r WHERE r.school_id=t.school_id
         AND r.kind='sandbox_review' AND r.placement=t.id ORDER BY r.seq DESC LIMIT 1) AS review
        FROM fee_actions t WHERE t.school_id=:sid AND t.kind='sandbox'
        AND t.seq < coalesce(CAST(:before AS bigint),9223372036854775807)
        ORDER BY t.seq DESC LIMIT 51"""), dict(sid=ctx.school_id, before=before)).all()
    return dict(settings=settings(db, ctx.school_id), before=rows[49].seq if len(rows)>50 else None,
                transactions=[dict(r.data, id=r.id, at=r.saved_at, status=r.review or r.data["status"])
                              for r in rows[:50]])


def safe(value):
    s = str(value or "")
    return "'" + s if s.lstrip().startswith(("=", "-", "+", "@")) or s.startswith(("\t","\r","\n")) else s


@router.get("/receipts.csv")
def ledger(db: Session = Depends(get_db), ctx: SchoolContext = Depends(admin)):
    sid = ctx.school_id
    config = settings(db, sid)
    if not config.export:
        raise HTTPException(403, "Ledger exports are disabled.")
    out = StringIO()
    writer = csv.writer(out)
    writer.writerow(["Timestamp", "Receipt", "Reference", "Method", "Currency", "Account", "Debit", "Credit"])
    code = db.get(School, sid).currency
    payments = db.query(FeePayment).filter_by(school_id=sid).order_by(FeePayment.created_at, FeePayment.id)
    count = 0
    for p in payments.yield_per(500):
        row = [p.created_at.isoformat(), safe(p.payment_number), safe(p.reference), safe(p.payment_method), safe(code)]
        writer.writerow(row + [safe(config.debit), p.amount_paid, ""])
        writer.writerow(row + [safe(config.credit), "", p.amount_paid])
        count += 1
    record(db, sid, ctx.user_id, "fees.ledger_export", {"receipts": count, "version": str(config.version)})
    db.commit()
    return Response(out.getvalue(), media_type="text/csv", headers={"Cache-Control":"private, no-store",
                    "Content-Disposition":'attachment; filename="receipt-ledger.csv"'})


def remind(db, sid, now=None):
    config = settings(db, sid)
    if not config.offsets:
        return
    now = now or datetime.now(ZoneInfo(db.get(School, sid).timezone or "UTC"))
    if now.hour < config.hour:
        return
    lock_admins(db, sid)
    if settings(db, sid).version != config.version:
        return
    dates = [now.date() - timedelta(days=n) for n in config.offsets]
    targets = db.query(FeeInvoice, ParentStudent.parent_id).join(
        ParentStudent, ParentStudent.student_id == FeeInvoice.student_id).join(
        StudentEnrollment, StudentEnrollment.student_id == FeeInvoice.student_id).join(
        SchoolMembership, SchoolMembership.user_id == ParentStudent.parent_id).filter(
        FeeInvoice.school_id == sid, FeeInvoice.balance > 0, FeeInvoice.due_date.in_(dates),
        FeeInvoice.status.in_(("unpaid", "partial", "overdue")), ParentStudent.school_id == sid,
        StudentEnrollment.school_id == sid, StudentEnrollment.status == "active", StudentEnrollment.is_current,
        SchoolMembership.school_id == sid, SchoolMembership.is_active,
        SchoolMembership.role.in_(("parent", "guardian"))).all()
    # A cleared notification must stay cleared when another worker runs.
    # Attribute the scheduled dispatch to the policy that authorised it.
    for invoice, parent in targets:
        key = uuid5(sid, f"reminder/{invoice.id}/{parent}/{now.date()}")
        claimed = db.scalar(text("""INSERT INTO fee_actions(school_id,id,actor,kind,placement,data)
            SELECT school_id,:key,actor,'scheduled_reminder',id,jsonb_build_object('day',CAST(:day AS date))
            FROM fee_actions WHERE school_id=:sid AND id=:policy AND kind='payment_settings'
            ON CONFLICT (school_id,id) DO NOTHING RETURNING id"""),
            dict(sid=sid, key=key, day=now.date(), policy=config.version))
        if not claimed:
            continue
        db.add(Notification(id=key, school_id=sid, user_id=parent, channel="finance",
                            title="School fee reminder", event="fee_reminder",
                            message=f"An invoice is due on {invoice.due_date}. Check Fees for your current balance. {config.message}".strip()))
    db.commit()


def remind_schools():
    with SessionLocal() as db:
        ids = db.scalars(text("SELECT id FROM schools WHERE is_active")).all()
    for sid in ids:
        try:
            with SessionLocal() as db:
                bind_school(db, sid)
                remind(db, sid)
        except Exception:
            logging.exception("Fee reminder unavailable for school %s", sid)


class Statement(Change):
    provider: Name
    rows: str = Field(min_length=1, max_length=100000)


@router.post("/statement")
def compare(cmd: Statement, db: Session = Depends(get_db), ctx: SchoolContext = Depends(admin)):
    """Compare CSV to recorded receipts. Never infer a payment from a statement."""
    from collections import Counter, defaultdict
    from decimal import InvalidOperation
    import re

    sid = ctx.school_id
    lock(db, ctx, cmd)
    config = settings(db, sid)
    if not config.statements or cmd.provider not in config.providers:
        raise HTTPException(403, "Statement comparison is disabled for this provider.")
    try:
        rows = list(csv.reader(StringIO(cmd.rows.strip().lstrip("\ufeff")), strict=True))
        if not 2 <= len(rows) <= 1001 or rows[0] != ["reference", "amount", "currency"]:
            raise ValueError
        items = []
        for ref, amount, code in rows[1:]:
            if not ref.strip() or not code.strip() or not re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,2})?", amount):
                raise ValueError
            if Decimal(amount) <= 0:
                raise ValueError
            items.append((ref.strip().lower(), Decimal(amount), code.strip().upper()))
    except (csv.Error, ValueError, InvalidOperation):
        raise HTTPException(422, "Use reference,amount,currency and 1–1000 positive payment rows.") from None
    counts = Counter(ref for ref, _, _ in items)
    receipts = defaultdict(list)
    for p in db.query(FeePayment).filter(FeePayment.school_id == sid,
            func.lower(func.trim(FeePayment.reference)).in_(list(counts))):
        receipts[p.reference.strip().lower()].append(p)
    school_currency = db.get(School, sid).currency.upper()
    results = []
    for ref, amount, code in items:
        matches = receipts[ref]
        if counts[ref] > 1 or len(matches) > 1:
            status = "duplicate"
        elif not matches:
            status = "missing"
        elif (matches[0].payment_method or "").strip().casefold() != cmd.provider.casefold():
            status = "provider mismatch"
        elif code != school_currency or amount != matches[0].amount_paid:
            status = "amount or currency mismatch"
        else:
            status = "matched"
        results.append(dict(reference=ref, status=status,
                            receipt=matches[0].payment_number if status == "matched" else None))
    record(db, sid, ctx.user_id, "fees.statement_check",
           {"provider": cmd.provider, "counts": dict(Counter(r["status"] for r in results))})
    db.commit()
    return results
