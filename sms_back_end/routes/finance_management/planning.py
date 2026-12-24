"""Versioned fee proposals. These operations cannot issue invoices."""
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
import json
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from database.multi_tenant_school_management.models import Class, Grade, School, SchoolClass
from database.multi_tenant_school_management.models.academic_core import AcademicYear
from database.session import get_db
from routes.workspace_access import record
from utils.school_context import SchoolContext, require_school_roles

router = APIRouter(prefix="/finance/planning", tags=["Fee planning"])
planner = require_school_roles("school_admin", "bursar", "accountant")
Money = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]
Label = Annotated[str, Field(min_length=1, max_length=120)]
CENT = Decimal("0.01")


class Fields(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class Item(Fields):
    name: Label
    amount: Money
    kind: Literal["fixed", "percent"]
    discount: Money

    @model_validator(mode="after")
    def discount_limit(self):
        if self.discount > (self.amount if self.kind == "fixed" else 100):
            raise ValueError("Discount exceeds the item amount or 100 percent")
        return self


class Instalment(Fields):
    due: date
    weight: int = Field(gt=0, le=1000000, strict=True)


class Plan(Fields):
    school_id: UUID
    year: UUID
    grade: UUID
    name: Label
    items: list[Item] = Field(min_length=1)
    schedule: list[Instalment] = Field(min_length=1)
    id: UUID | None = None
    revision: int = Field(ge=0, default=0)

    @model_validator(mode="after")
    def consistent(self):
        if bool(self.id) != bool(self.revision):
            raise ValueError("Provide both draft ID and revision when editing")
        if len({i.name.casefold() for i in self.items}) != len(self.items):
            raise ValueError("Each fee item needs a distinct name")
        dates = [p.due for p in self.schedule]
        if dates != sorted(set(dates)):
            raise ValueError("Due dates must be distinct and in ascending order")
        return self


def calculate(plan, currency, reduction=Decimal("0.00")):
    gross = sum(i.amount for i in plan.items)
    discount = sum(i.discount if i.kind == "fixed" else
                   (i.amount * i.discount / 100).quantize(CENT, rounding=ROUND_HALF_UP)
                   for i in plan.items)
    discount += reduction
    net = gross - discount
    # Allocate whole cents, then residual cents by largest remainder, earlier dates first.
    total = sum(p.weight for p in plan.schedule)
    shares = [divmod(int(net * 100) * p.weight, total) for p in plan.schedule]
    amounts = [q for q, _ in shares]
    residual = int(net * 100) - sum(amounts)
    for i in sorted(range(len(shares)), key=lambda i: -shares[i][1])[:residual]:
        amounts[i] += 1
    return dict(currency=currency, gross=f"{gross:.2f}", discount=f"{discount:.2f}", net=f"{net:.2f}",
                schedule=[dict(due=p.due.isoformat(), amount=f"{cents * CENT:.2f}")
                          for p, cents in zip(plan.schedule, amounts)])


def grades(db, sid):
    return db.query(Grade).join(Class, Class.grade_id == Grade.id).join(
        SchoolClass, SchoolClass.class_id == Class.id).filter(SchoolClass.school_id == sid)


@router.get("")
def catalog(db: Session = Depends(get_db), ctx: SchoolContext = Depends(planner)):
    sid = ctx.school_id
    years = db.query(AcademicYear).filter_by(school_id=sid).order_by(AcademicYear.start_date.desc())
    drafts = db.execute(text("""SELECT * FROM (
        SELECT DISTINCT ON (id) id,revision,plan,preview,saved_at FROM fee_drafts
        WHERE school_id=:sid ORDER BY id, revision DESC
        ) latest ORDER BY saved_at DESC"""), dict(sid=sid)).mappings().all()
    return dict(currency=db.get(School, sid).currency, drafts=drafts,
                grades=[dict(id=g.id, name=g.name) for g in grades(db, sid).order_by(Grade.name)],
                years=[dict(id=y.id, name=y.name, start=y.start_date, end=y.end_date, closed=y.is_closed)
                       for y in years])


@router.post("/preview")
def preview(plan: Plan, db: Session = Depends(get_db), ctx: SchoolContext = Depends(planner)):
    if plan.school_id != ctx.school_id:
        raise HTTPException(403, "School changed. Reload fee planning.")
    year = db.query(AcademicYear).filter_by(school_id=ctx.school_id, id=plan.year, is_closed=False).first()
    if not year or not grades(db, ctx.school_id).filter(Grade.id == plan.grade).first():
        raise HTTPException(422, "Select an open school year and a grade with a class at this school")
    if any(not year.start_date <= p.due <= year.end_date for p in plan.schedule):
        raise HTTPException(422, "Choose due dates within the academic year")
    return calculate(plan, db.get(School, ctx.school_id).currency)


@router.post("/save")
def save(plan: Plan, db: Session = Depends(get_db), ctx: SchoolContext = Depends(planner)):
    result = preview(plan, db, ctx)
    key = plan.id or uuid4()
    args = dict(sid=ctx.school_id, key=key, rev=plan.revision, actor=ctx.user_id,
                plan=plan.model_dump_json(exclude={"id","revision"}), preview=json.dumps(result))
    inserted = db.execute(text("""INSERT INTO fee_drafts(school_id,id,revision,actor,plan,preview)
        SELECT :sid,:key,:rev+1,:actor,CAST(:plan AS jsonb),CAST(:preview AS jsonb)
        WHERE :rev=COALESCE((SELECT max(revision) FROM fee_drafts WHERE school_id=:sid AND id=:key),0)
        ON CONFLICT DO NOTHING RETURNING revision"""), args).scalar()
    if not inserted:
        raise HTTPException(409, "Draft changed or unavailable. Reload before editing.")
    record(db, ctx.school_id, ctx.user_id, "finance.plan", dict(id=str(key), revision=inserted))
    db.commit()
    return dict(id=key, revision=inserted, preview=result)
