"""Opt-in access to issued invoices. No payment or ledger mutations."""
from datetime import date, datetime, timezone
from io import BytesIO
from uuid import UUID
from xml.sax.saxutils import escape

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import Field
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.pagesizes import A4
from reportlab.platypus import Paragraph, SimpleDocTemplate
from sqlalchemy import text
from sqlalchemy.orm import Session

from database.session import get_db
from routes.finance_management.batches import Change, lock, log
from utils.school_context import SchoolContext, require_school_roles

router = APIRouter(prefix="/finance/family-invoices", tags=["Family invoices"])


class Access(Change):
    version: UUID | None = None
    enabled: bool = False
    include_settled: bool = False
    from_date: date | None = None
    instructions: str = Field(default="", max_length=500)
    contact: str = Field(default="", max_length=140)

    def allows(self, invoice):
        if not self.enabled or not invoice.created_at:
            return False
        if self.from_date and invoice.created_at.date() < self.from_date:
            return False
        if invoice.status == "paid":
            return self.include_settled and invoice.balance == 0
        return invoice.status in ("unpaid", "partial", "overdue") and (invoice.balance or 0) > 0


def policy(db, sid):
    row = db.execute(text("""SELECT id,data FROM fee_actions
        WHERE school_id=:sid AND kind='family_pdf' AND placement IS NULL
        ORDER BY seq DESC LIMIT 1"""), dict(sid=sid)).first()
    return Access(school_id=sid, version=row.id, **row.data) if row else Access(school_id=sid)


@router.get("")
def read(response: Response, db: Session = Depends(get_db),
         ctx: SchoolContext = Depends(require_school_roles("school_admin"))):
    response.headers["Cache-Control"] = "private, no-store"
    return policy(db, ctx.school_id)


@router.put("")
def configure(cmd: Access, db: Session = Depends(get_db),
              ctx: SchoolContext = Depends(require_school_roles("school_admin"))):
    lock(db, ctx, cmd)
    if policy(db, ctx.school_id).version != cmd.version:
        raise HTTPException(409, "Invoice access changed. Reload before saving.")
    key = log(db, ctx, "family_pdf", cmd.model_dump(exclude={"school_id", "version"}))
    db.commit()
    return cmd.model_copy(update={"version": key})


def render(db, school, invoice, learner, admission, settings):
    currency = school.currency
    if invoice.assignment_id:
        currency = db.scalar(text("""SELECT data->'summary'->>'currency' FROM fee_actions
            WHERE school_id=:sid AND id=:key"""), dict(sid=school.id, key=invoice.assignment_id))
        if not currency:
            raise HTTPException(409, "Ask the school to confirm the invoice currency.")

    output = BytesIO()
    doc = SimpleDocTemplate(output, pagesize=A4, title="Fee invoice", leftMargin=42,
                            rightMargin=42, topMargin=40, bottomMargin=40)
    blocks = []

    def line(value, size=11, bold=False, background=None, color="#103347"):
        style = ParagraphStyle("row", fontName="Helvetica-Bold" if bold else "Helvetica",
                               fontSize=size, leading=size+5, textColor=color, spaceAfter=7,
                               backColor=background, borderPadding=7 if background else 0)
        blocks.append(Paragraph(escape(str(value)).replace("\n", "<br/>"), style))

    line(school.name, 15, True, "#103347", "#ffffff")
    line(f"Fee invoice   /   {invoice.invoice_number}", 19, True)
    line(f"Issued {invoice.created_at.date()} UTC     |     Due {invoice.due_date or 'unspecified'}")
    line(f"{learner}   /   {admission or 'Admission number pending'}", 13, True)
    line(f"{invoice.description or 'School fees'}   /   {invoice.academic_year or ''}")
    if invoice.period_start and invoice.period_end:
        line(f"Period   {invoice.period_start} to {invoice.period_end}")
    line(f"Billed   {currency} {invoice.amount_due:,.2f}     |     Paid   {currency} {invoice.amount_paid or 0:,.2f}")
    line(f"Balance   {currency} {invoice.balance:,.2f}   /   {invoice.status.title()}", 15, True, "#d8f5ec")
    if settings.instructions and invoice.balance > 0:
        line("Payment instructions", 12, True)
        line(settings.instructions)
    if settings.contact:
        line("Fee enquiries", 12, True)
        line(settings.contact)
    line("Private school record   /   Balance as of " +
         datetime.now(timezone.utc).strftime("%d %b %Y %H:%M UTC"), 9)
    doc.build(blocks)
    return Response(output.getvalue(), media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="fee-invoice-{invoice.id}.pdf"',
        "Cache-Control": "private, no-store"})
