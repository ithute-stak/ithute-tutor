"""School-specific rollout reviews. Decisions never enable modules or move data."""
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import Field, model_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from database.session import get_db
from routes.finance_management.planning import Fields, Label
from routes.workspace_access import lock_admins, record
from utils.school_context import SchoolContext, require_school_roles

router = APIRouter(prefix="/workspace/rollout", tags=["School rollout"])
admin = require_school_roles("school_admin")
Module = Literal["enrolment", "finance", "boarding"]
REPORTS = {
    "enrolment": ("Active enrolments", """
        WITH active AS (SELECT student_id FROM student_enrollments
            WHERE school_id=:sid AND is_current AND status='active')
        SELECT count(*) AS records, count(DISTINCT student_id) AS learners,
            count(*)-count(DISTINCT student_id) AS exceptions FROM active"""),
    "finance": ("Invoices and payment allocations", """
        WITH allocations AS (
            SELECT a.invoice_id, p.student_id, sum(a.amount_allocated) AS paid
            FROM fee_payment_allocations a JOIN fee_payments p ON p.id=a.payment_id
            WHERE p.school_id=:sid GROUP BY a.invoice_id,p.student_id)
        SELECT count(*) AS records, coalesce(sum(i.amount_due),0)::text AS billed,
            coalesce(sum(i.balance),0)::text AS outstanding,
            coalesce(sum(a.paid),0)::text AS allocated,
            count(*) FILTER (WHERE i.amount_paid IS DISTINCT FROM coalesce(a.paid,0)
              OR i.balance IS DISTINCT FROM i.amount_due-coalesce(a.paid,0)
              OR i.balance<0 OR i.amount_paid<0) AS exceptions
        FROM fee_invoices i LEFT JOIN allocations a ON i.id=a.invoice_id AND i.student_id=a.student_id
        WHERE i.school_id=:sid"""),
    "boarding": ("Boarding stays and rent links", """
        SELECT count(*) AS records, count(*) FILTER (WHERE s.status='in_house') AS occupied,
            count(s.rent_invoice) AS invoiced,
            count(*) FILTER (WHERE s.rent_error IS NOT NULL OR
                (s.rent_invoice IS NOT NULL AND i.amount_due IS DISTINCT FROM s.rent_due) OR
                (s.status='in_house' AND NOT EXISTS (SELECT 1 FROM boarding_nights n
                    WHERE n.school_id=s.school_id AND n.stay=s.id AND n.room=s.room
                    AND n.bed=s.bed AND n.student=s.student))) AS exceptions
        FROM boarding_stays s LEFT JOIN fee_invoices i
            ON i.id=s.rent_invoice AND i.school_id=s.school_id AND i.student_id=s.student
        WHERE s.school_id=:sid"""),
}


class Plan(Fields):
    school_id: UUID
    revision: int = Field(ge=0)
    modules: list[Module] = Field(max_length=len(REPORTS))
    checks: list[Label] = Field(max_length=40)

    @model_validator(mode="after")
    def unique(self):
        for values in (self.modules, self.checks):
            if len({v.casefold() for v in values}) != len(values):
                raise ValueError("Choose distinct modules and checks.")
        return self


class Review(Fields):
    school_id: UUID
    revision: int = Field(ge=0)
    decision: Literal["approve", "defer"]
    evidence: str = Field(min_length=1, max_length=600)
    confirmed: list[Label] = Field(max_length=40)
    reports: dict[Module, dict[str, int | str]]


def snapshot(db, sid):
    # The existing school-scoped, append-only audit log also stores prior decisions.
    history = db.execute(text("""SELECT actor_id, created_at, details FROM tutor_access_log
        WHERE school_id=:sid AND action='rollout.review'
        ORDER BY (details->>'revision')::int DESC LIMIT 10"""), dict(sid=sid)).mappings().all()
    last = history[0]["details"] if history else {}
    modules = last.get("modules", [])
    reports = {k:dict(db.execute(text(REPORTS[k][1]), dict(sid=sid)).mappings().one()) for k in modules}
    if "finance" in reports:
        reports["finance"]["currency"] = db.scalar(text("SELECT currency FROM schools WHERE id=:sid"), dict(sid=sid))
    state = last.get("decision", "unconfigured")
    if state == "approve" and reports != last["reports"]:
        state = "changed"
    return dict(revision=last.get("revision", 0), modules=modules, checks=last.get("checks", []),
        options={k:v[0] for k,v in REPORTS.items()}, reports=reports, state=state, history=history)


@router.get("")
def dashboard(response: Response, db: Session=Depends(get_db), ctx: SchoolContext=Depends(admin)):
    response.headers["Cache-Control"] = "private, no-store"
    return snapshot(db, ctx.school_id)


def current(cmd, db, ctx):
    if cmd.school_id != ctx.school_id:
        raise HTTPException(403, "School changed. Reload the review.")
    lock_admins(db, ctx.school_id)
    state = snapshot(db, ctx.school_id)
    if state["revision"] != cmd.revision:
        raise HTTPException(409, "Review changed. Reload before continuing.")
    return state


def save(db, ctx, state, decision, **details):
    record(db, ctx.school_id, ctx.user_id, "rollout.review", dict(revision=state["revision"]+1,
        modules=state["modules"], checks=state["checks"], decision=decision, **details))
    db.commit()
    return dict(saved=True)


@router.put("")
def configure(cmd: Plan, db: Session=Depends(get_db), ctx: SchoolContext=Depends(admin)):
    current(cmd, db, ctx)
    return save(db, ctx, cmd.model_dump(), "pending" if cmd.modules else "defer")


@router.post("")
def review(cmd: Review, db: Session=Depends(get_db), ctx: SchoolContext=Depends(admin)):
    state = current(cmd, db, ctx)
    if not state["modules"] or state["reports"] != cmd.reports:
        raise HTTPException(409, "Review the current report totals first.")
    if cmd.decision == "approve":
        if any(r["exceptions"] for r in state["reports"].values()):
            raise HTTPException(409, "Resolve reconciliation exceptions before approval.")
        if sorted(cmd.confirmed) != sorted(state["checks"]):
            raise HTTPException(409, "Complete the school checklist first.")
    elif cmd.confirmed:
        raise HTTPException(422, "Deferrals do not certify checks.")
    return save(db, ctx, state, cmd.decision, evidence=cmd.evidence, confirmed=cmd.confirmed, reports=state["reports"])
