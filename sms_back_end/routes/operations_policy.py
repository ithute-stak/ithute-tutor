"""Versioned school policies and operation events in the tenant audit journal."""
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, text

from database.multi_tenant_school_management.models.tutor_completion import (
    LibraryLoan, TransportAssignment, TransportRoute,
)
from routes.workspace_access import record


class Scoped(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    school_id: UUID

    def check(self, sid):
        if self.school_id != sid:
            raise HTTPException(409, "School changed. Reopen the service desk.")


class Policy(Scoped):
    revision: int = Field(default=0, ge=0)
    loan_limit: int | None = Field(None, ge=1)
    loan_days: int | None = Field(None, ge=1, le=3650)
    renewals: int = Field(0, ge=0)
    block_overdue: bool = False
    seats: dict[UUID, Annotated[int, Field(ge=1)]] = Field(default_factory=dict)
    reorder: int | None = Field(None, ge=0)
    stock: bool = False
    transfers: bool = False
    maintenance: bool = False


class Extension(Scoped):
    due_at: datetime


class Activity(Scoped):
    version: int = Field(ge=0)
    expected: int = Field(ge=0)
    kind: Literal["receive", "issue", "transfer", "repair", "complete"]
    reason: str = Field(min_length=1, max_length=300)
    units: int | None = Field(None, ge=1)
    destination: str | None = Field(None, min_length=1, max_length=160)
    due: date | None = None


def policy(db, sid):
    data = db.scalar(text("""
        SELECT details FROM tutor_access_log WHERE school_id=:sid AND action='operations.policy'
        ORDER BY (details->>'revision')::bigint DESC LIMIT 1
    """), {"sid": sid})
    return Policy(**data) if data else Policy(school_id=sid)


def occupancy(db, sid):
    counts = dict(db.query(TransportAssignment.route_id, func.count()).filter_by(
        school_id=sid, is_active=True).group_by(TransportAssignment.route_id).all())
    return [dict(id=r.id, name=r.name, used=counts.get(r.id, 0))
            for r in db.query(TransportRoute).filter_by(school_id=sid, is_active=True)
            .order_by(TransportRoute.name)]


def validate_due(rules, due):
    now = datetime.now(timezone.utc)
    if due.tzinfo is None or due <= now:
        raise HTTPException(422, "Select a future return date with a time zone")
    if rules.loan_days and due > now + timedelta(days=rules.loan_days):
        raise HTTPException(422, f"Return within {rules.loan_days} days")


def lending(db, sid, payload):
    rules = policy(db, sid)
    validate_due(rules, payload.due_at)
    active = db.query(LibraryLoan).filter_by(
        school_id=sid, student_id=payload.student_id, returned_at=None)
    if rules.loan_limit and active.count() >= rules.loan_limit:
        raise HTTPException(409, "Learner has reached the borrowing limit")
    if rules.block_overdue and active.filter(LibraryLoan.due_at < datetime.now(timezone.utc)).first():
        raise HTTPException(409, "Return overdue books before borrowing")


def latest(db, sid, action, item=None):
    rows = db.execute(text("""
        SELECT DISTINCT ON (details->>'item') details FROM tutor_access_log
        WHERE school_id=:sid AND action=:action AND (:all_items OR details->>'item'=:item)
        ORDER BY details->>'item', (details->>'version')::bigint DESC
    """), dict(sid=sid, action=action, all_items=item is None, item=str(item)))
    return {row["item"]: row for row in rows.scalars()}


def change(db, ctx, item, cmd):
    sid = ctx.school_id
    rules = policy(db, sid)
    last = latest(db, sid, "asset.activity", item.id).get(str(item.id), {})
    if cmd.version != last.get("version", 0) or cmd.expected != item.quantity:
        raise HTTPException(409, "Asset changed. Refresh the service desk.")
    ticket = last.get("ticket")
    kind = cmd.kind
    if ticket and kind != "complete":
        raise HTTPException(409, "Complete maintenance first")
    if kind == "complete" and not ticket:
        raise HTTPException(409, "No open maintenance")
    enabled = dict(receive=rules.stock, issue=rules.stock, transfer=rules.transfers,
                   repair=rules.maintenance, complete=True)
    if not enabled[kind]:
        raise HTTPException(403, "This action is disabled for the school")
    if ((cmd.units is not None) != (kind in ("issue", "receive"))
            or (cmd.destination is not None) != (kind == "transfer")
            or (cmd.due is not None) != (kind == "repair")):
        raise HTTPException(422, "Check the action fields")
    before = item.location
    if kind in ("issue", "receive"):
        total = item.quantity + (cmd.units if kind == "receive" else -cmd.units)
        if not 0 <= total <= 2147483647:
            raise HTTPException(409, "Check available stock and quantity")
        item.quantity = total
    elif kind == "transfer":
        if before == cmd.destination or not item.quantity:
            raise HTTPException(409, "Choose a new location for available stock")
        item.location = cmd.destination
    elif kind == "repair":
        if not item.quantity:
            raise HTTPException(409, "No units available for maintenance")
        ticket = dict(due=cmd.due.isoformat(), reason=cmd.reason)
    else:
        ticket = None
    event = dict(item=str(item.id), code=item.asset_code, kind=kind, reason=cmd.reason,
                 previous_location=before, location=item.location, previous_quantity=cmd.expected,
                 quantity=item.quantity, version=cmd.version+1, ticket=ticket)
    record(db, sid, ctx.user_id, "asset.activity", event)
    db.commit()
    return event


def lending_for_renewal(db, sid, rules, loan, due):
    validate_due(rules, due)
    if due <= loan.due_at:
        raise HTTPException(422, "Extend the current return date")
    if rules.block_overdue and db.query(LibraryLoan).filter_by(
            school_id=sid, student_id=loan.student_id, returned_at=None).filter(
            LibraryLoan.due_at < datetime.now(timezone.utc)).first():
        raise HTTPException(409, "Return overdue books before renewing")
