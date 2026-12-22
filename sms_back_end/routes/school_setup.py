"""Configure a school's calendar and class offerings as one transaction."""
from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database.multi_tenant_school_management.models import (
    Class, Grade, School, SchoolClass, SchoolGradeSubject, Subject,
)
from database.multi_tenant_school_management.models.academic_core import AcademicTerm, AcademicYear
from database.session import get_db
from routes.workspace_access import admins, record
from utils.school_date import school_today
from utils.school_context import SchoolContext

router = APIRouter(prefix="/workspace/setup", tags=["School setup"])


class Fields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Period(Fields):
    name: str = Field(min_length=2, max_length=80)
    start_date: date
    end_date: date


class Calendar(Period):
    terms: list[Period] = Field(min_length=1, max_length=20)


class Offering(Fields):
    grade_id: UUID
    name: str = Field(min_length=1, max_length=50)
    capacity: int = Field(ge=1, le=10000)
    subjects: set[UUID] = Field(min_length=1)


class Setup(Fields):
    school_id: UUID
    calendar: Calendar | None = None
    classes: list[Offering] = Field(min_length=1, max_length=100)


@router.get("")
def options(db: Session = Depends(get_db), context: SchoolContext = Depends(admins)):
    def catalogue(model):
        return [dict(id=r.id, name=r.name) for r in db.query(model).order_by(model.name)]
    year = db.query(AcademicYear).filter_by(school_id=context.school_id, is_current=True).first()
    return dict(grades=catalogue(Grade), subjects=catalogue(Subject), current=year.name if year else None)


def install_calendar(db, school_id, cal):
    years = db.query(AcademicYear).filter_by(school_id=school_id)
    if years.filter_by(is_current=True).first() or years.filter(
        AcademicYear.start_date <= cal.end_date, AcademicYear.end_date >= cal.start_date
    ).first():
        raise HTTPException(409, "Calendar already configured or dates overlap. Review Academics.")
    previous = None
    names = set()
    for term in cal.terms:
        if (not cal.start_date <= term.start_date <= term.end_date <= cal.end_date
                or previous and previous >= term.start_date or term.name.casefold() in names):
            raise HTTPException(422, "Use distinct terms in date order within the year, without overlaps.")
        previous = term.end_date
        names.add(term.name.casefold())
    year = AcademicYear(school_id=school_id, is_current=True, **cal.model_dump(exclude={"terms"}))
    db.add(year)
    db.flush()
    today = school_today(db, school_id)
    for i, term in enumerate(cal.terms, 1):
        db.add(AcademicTerm(school_id=school_id, academic_year_id=year.id, sequence=i,
                            is_current=term.start_date <= today <= term.end_date, **term.model_dump()))


@router.post("", status_code=201)
def configure(payload: Setup, db: Session = Depends(get_db), context: SchoolContext = Depends(admins)):
    sid = context.school_id
    if payload.school_id != sid:
        raise HTTPException(409, "Active school changed. Refresh before continuing.")
    db.query(School).filter_by(id=sid).with_for_update().one()
    try:
        if payload.calendar:
            install_calendar(db, sid, payload.calendar)
        for item in payload.classes:
            if not db.get(Grade, item.grade_id) or db.query(Subject).filter(
                Subject.id.in_(item.subjects)
            ).count() != len(item.subjects):
                raise HTTPException(422, "Choose a valid grade and subjects.")
            room = db.query(Class).filter_by(grade_id=item.grade_id, name=item.name).first()
            if not room:
                room = Class(grade_id=item.grade_id, name=item.name)
                db.add(room)
                db.flush()
            if db.query(SchoolClass).filter_by(school_id=sid, class_id=room.id).first():
                raise HTTPException(409, f"Class {item.name} already enabled for this grade.")
            db.add(SchoolClass(school_id=sid, class_id=room.id, capacity=item.capacity))
            for subject in item.subjects:
                keys = dict(school_id=sid, grade_id=item.grade_id, subject_id=subject)
                if not db.query(SchoolGradeSubject).filter_by(**keys).first():
                    db.add(SchoolGradeSubject(**keys, daily_credit_hours=1, weekly_credit_hours=5))
            db.flush()
        record(db, sid, context.user_id, "school.setup", payload.model_dump(mode="json"))
        db.commit()
    except (HTTPException, IntegrityError) as exc:
        db.rollback()
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(409, "Class or calendar changed. Refresh before continuing.") from exc
    return {"created": len(payload.classes)}
