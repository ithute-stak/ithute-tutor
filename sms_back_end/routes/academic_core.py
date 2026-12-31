from utils.registration import includes, excluded_placements
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text, and_, or_, func
from sqlalchemy.orm import Session

from database.multi_tenant_school_management.models.academic_core import (
    AcademicTerm,
    AcademicYear,
    Assessment,
    AssessmentResult,
    TeachingAssignment,
    TimetableEntry,
)
from database.multi_tenant_school_management.models import (
    Class, Grade,
    ParentStudent,
    School,
    SchoolClass,
    SchoolGradeSubject,
    Student,
    StudentEnrollment,
    Subject,
    Teacher,
)
from database.session import get_db
from routes.service.school_actions import check_membership_after_lock, lock_school_read, verified_roles
from utils.school_policy import Category, Configuration, KEY, PolicyView, ScheduledRules, local_day, configuration, rules_for
from utils.school_context import SchoolContext, get_school_context, require_school_roles

router = APIRouter(prefix="/academic", tags=["Academic Core"])

ACADEMIC_MANAGERS = ("school_admin", "principal", "vice_principal")
ACADEMIC_WRITERS = ("school_admin", "principal", "vice_principal", "teacher", "class_teacher")


class AcademicYearCreate(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    start_date: date
    end_date: date
    is_current: bool = False


class AcademicYearRead(AcademicYearCreate):
    id: UUID
    school_id: UUID
    is_closed: bool
    model_config = ConfigDict(from_attributes=True)


class AcademicTermCreate(BaseModel):
    academic_year_id: UUID
    name: str = Field(min_length=2, max_length=80)
    sequence: int = Field(ge=1, le=20)
    start_date: date
    end_date: date
    is_current: bool = False


class AcademicTermRead(AcademicTermCreate):
    id: UUID
    school_id: UUID
    is_closed: bool
    model_config = ConfigDict(from_attributes=True)


class TeachingAssignmentCreate(BaseModel):
    academic_year_id: UUID
    term_id: UUID | None = None
    teacher_id: UUID
    class_id: UUID
    subject_id: UUID
    is_class_teacher: bool = False


class TeachingAssignmentRead(TeachingAssignmentCreate):
    id: UUID
    school_id: UUID
    is_active: bool
    model_config = ConfigDict(from_attributes=True)


class TimetableEntryCreate(BaseModel):
    academic_year_id: UUID
    term_id: UUID
    teaching_assignment_id: UUID
    day_of_week: int = Field(ge=1, le=7)
    start_time: time
    end_time: time
    room: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=500)


class TimetableEntryRead(TimetableEntryCreate):
    id: UUID
    school_id: UUID
    model_config = ConfigDict(from_attributes=True)


class AssessmentCreate(BaseModel):
    academic_year_id: UUID
    term_id: UUID
    class_id: UUID
    subject_id: UUID
    teacher_id: UUID | None = None
    title: str = Field(min_length=2, max_length=160)
    assessment_type: Category = "test"
    period_template: str | None = Field(default=None, exclude=True, max_length=100)
    description: str | None = None
    assessment_date: date
    max_score: Decimal = Field(gt=0)
    weight: Decimal = Field(default=Decimal("1"), gt=0)
    is_published: bool = False


class AssessmentRead(AssessmentCreate):
    quiz_open: bool
    id: UUID
    school_id: UUID
    is_locked: bool
    model_config = ConfigDict(from_attributes=True)


class ResultUpsert(BaseModel):
    student_id: UUID
    score: Decimal | None = Field(default=None, ge=0)
    is_absent: bool = False
    is_excused: bool = False
    remarks: str | None = Field(default=None, max_length=500)


class AssessmentResultRead(ResultUpsert):
    id: UUID
    school_id: UUID
    assessment_id: UUID
    model_config = ConfigDict(from_attributes=True)


def _year(db: Session, school_id: UUID, year_id: UUID) -> AcademicYear:
    item = db.query(AcademicYear).filter(AcademicYear.id == year_id, AcademicYear.school_id == school_id).first()
    if item is None:
        raise HTTPException(404, "Academic year not found in this school")
    return item


def _term(db: Session, school_id: UUID, term_id: UUID) -> AcademicTerm:
    item = db.query(AcademicTerm).filter(AcademicTerm.id == term_id, AcademicTerm.school_id == school_id).first()
    if item is None:
        raise HTTPException(404, "Academic term not found in this school")
    return item


def _school_class(db: Session, school_id: UUID, class_id: UUID) -> Class:
    link = db.query(SchoolClass).filter(SchoolClass.school_id == school_id, SchoolClass.class_id == class_id).first()
    if link is None:
        raise HTTPException(404, "Class is not enabled in this school")
    classroom = db.get(Class, class_id)
    if classroom is None:
        raise HTTPException(404, "Class not found")
    return classroom


def _school_subject(db: Session, school_id: UUID, classroom: Class, subject_id: UUID) -> Subject:
    link = (
        db.query(SchoolGradeSubject)
        .filter(
            SchoolGradeSubject.school_id == school_id,
            SchoolGradeSubject.grade_id == classroom.grade_id,
            SchoolGradeSubject.subject_id == subject_id,
        )
        .first()
    )
    if link is None:
        raise HTTPException(404, "Subject is not offered for this class grade in this school")
    subject = db.get(Subject, subject_id)
    if subject is None:
        raise HTTPException(404, "Subject not found")
    return subject


def _teacher(db: Session, school_id: UUID, teacher_id: UUID) -> Teacher:
    item = db.query(Teacher).filter(Teacher.id == teacher_id, Teacher.school_id == school_id).first()
    if item is None:
        raise HTTPException(404, "Teacher not found in this school")
    return item


def _enrolled(db: Session, school_id: UUID, student_id: UUID, class_id: UUID | None = None) -> StudentEnrollment:
    query = db.query(StudentEnrollment).filter(
        StudentEnrollment.school_id == school_id,
        StudentEnrollment.student_id == student_id,
        StudentEnrollment.is_current.is_(True),
    )
    if class_id is not None:
        query = query.filter(StudentEnrollment.class_id == class_id)
        query = query.with_for_update()
    enrollment = query.first()
    if enrollment is None:
        raise HTTPException(404, "Student is not currently enrolled in this school/class")
    return enrollment


def _add_year(db: Session, school_id: UUID, payload: AcademicYearCreate):
    if payload.end_date < payload.start_date:
        raise HTTPException(400, "Academic year end date must be after start date")
    db.query(School).filter_by(id=school_id).with_for_update().one()
    if db.query(AcademicYear).filter_by(school_id=school_id).filter(or_(
        AcademicYear.name == payload.name,
        and_(AcademicYear.start_date <= payload.end_date, AcademicYear.end_date >= payload.start_date)
    )).first():
        raise HTTPException(409, "Academic year name or dates conflict with an existing year")
    if payload.is_current:
        db.query(AcademicTerm).filter_by(school_id=school_id).update({AcademicTerm.is_current: False})
        db.query(AcademicYear).filter(AcademicYear.school_id == school_id).update({AcademicYear.is_current: False})
    item = AcademicYear(school_id=school_id, **payload.model_dump())
    db.add(item)
    return item


class CalendarPeriod(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=2, max_length=80)
    start_date: date
    end_date: date


class CalendarCreate(CalendarPeriod):
    terms: list[CalendarPeriod] = Field(min_length=1, max_length=20)
    current_sequence: int | None = Field(default=None, ge=1, le=20, strict=True)


@router.post("/calendar", response_model=AcademicYearRead, status_code=201)
def create_calendar(payload: CalendarCreate, db: Session = Depends(get_db),
                    context: SchoolContext = Depends(require_school_roles(*ACADEMIC_MANAGERS))):
    """Create one school year and its ordered periods in one transaction."""
    from routes.workspace_access import record

    names = set()
    previous = None
    for period in payload.terms:
        if period.name.casefold() in names:
            raise HTTPException(422, "Each term needs a distinct name.")
        if not payload.start_date <= period.start_date <= period.end_date <= payload.end_date:
            raise HTTPException(422, "Enter ordered dates within the academic year for every term.")
        if previous and previous >= period.start_date:
            raise HTTPException(422, "List terms in date order without overlaps.")
        names.add(period.name.casefold())
        previous = period.end_date
    if payload.current_sequence and payload.current_sequence > len(payload.terms):
        raise HTTPException(422, "Select a term in this calendar.")

    sid = context.school_id
    year = _add_year(db, sid, AcademicYearCreate(name=payload.name, start_date=payload.start_date,
        end_date=payload.end_date, is_current=payload.current_sequence is not None))
    db.flush()
    for sequence, period in enumerate(payload.terms, 1):
        db.add(AcademicTerm(school_id=sid, academic_year_id=year.id, sequence=sequence,
                            is_current=sequence == payload.current_sequence, **period.model_dump()))
    record(db, sid, context.user_id, "calendar.created",
           {"year_id": str(year.id), **payload.model_dump(mode="json")})
    db.commit()
    db.refresh(year)
    return year


@router.post("/years", response_model=AcademicYearRead, status_code=201)
def create_academic_year(
    payload: AcademicYearCreate,
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(require_school_roles(*ACADEMIC_MANAGERS)),
):
    item = _add_year(db, context.school_id, payload)
    db.commit()
    db.refresh(item)
    return item


@router.get("/years", response_model=list[AcademicYearRead])
def list_academic_years(
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(get_school_context),
):
    return db.query(AcademicYear).filter(AcademicYear.school_id == context.school_id).order_by(AcademicYear.start_date.desc()).all()


@router.post("/years/{year_id}/close", response_model=AcademicYearRead)
def close_academic_year(
    year_id: UUID,
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(require_school_roles(*ACADEMIC_MANAGERS)),
):
    item = _year(db, context.school_id, year_id)
    db.query(AcademicYear).filter_by(id=item.id).with_for_update().one()
    if db.query(StudentEnrollment).filter_by(school_id=context.school_id,
            academic_year_id=year_id,status="scheduled").first():
        raise HTTPException(409, "Cannot close a year with scheduled admissions.")
    if db.query(Assessment).filter_by(school_id=context.school_id, academic_year_id=year_id, is_locked=False).first():
        raise HTTPException(409, "Publish and lock outstanding assessments first")
    item.is_closed = True
    item.is_current = False
    db.query(AcademicTerm).filter(AcademicTerm.school_id == context.school_id, AcademicTerm.academic_year_id == year_id).update({AcademicTerm.is_closed: True, AcademicTerm.is_current: False})
    db.commit()
    db.refresh(item)
    return item


@router.post("/terms", response_model=AcademicTermRead, status_code=201)
def create_academic_term(
    payload: AcademicTermCreate,
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(require_school_roles(*ACADEMIC_MANAGERS)),
):
    year = _year(db, context.school_id, payload.academic_year_id)
    if year.is_closed:
        raise HTTPException(409, "Academic year is closed")
    if payload.start_date < year.start_date or payload.end_date > year.end_date or payload.end_date < payload.start_date:
        raise HTTPException(400, "Term dates must fall inside the academic year")
    db.query(School).filter_by(id=context.school_id).with_for_update().one()
    if db.query(AcademicTerm).filter_by(school_id=context.school_id, academic_year_id=year.id).filter(or_(
        AcademicTerm.name == payload.name, AcademicTerm.sequence == payload.sequence,
        and_(AcademicTerm.start_date <= payload.end_date, AcademicTerm.end_date >= payload.start_date)
    )).first():
        raise HTTPException(409, "Term name, sequence or dates conflict with an existing term")
    if payload.is_current:
        db.query(AcademicYear).filter_by(school_id=context.school_id).filter(
            AcademicYear.id != year.id).update({AcademicYear.is_current: False})
        db.query(AcademicTerm).filter(AcademicTerm.school_id == context.school_id).update({AcademicTerm.is_current: False})
        year.is_current = True
    item = AcademicTerm(school_id=context.school_id, **payload.model_dump())
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


@router.get("/terms", response_model=list[AcademicTermRead])
def list_terms(
    academic_year_id: UUID | None = None,
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(get_school_context),
):
    query = db.query(AcademicTerm).filter(AcademicTerm.school_id == context.school_id)
    if academic_year_id:
        query = query.filter(AcademicTerm.academic_year_id == academic_year_id)
    return query.order_by(AcademicTerm.start_date.desc(), AcademicTerm.sequence.asc()).all()


@router.post("/assignments", response_model=TeachingAssignmentRead, status_code=201)
def create_teaching_assignment(
    payload: TeachingAssignmentCreate,
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(verified_roles(*ACADEMIC_MANAGERS)),
    current_year_only: bool = False,
):
    from routes.workspace_access import lock_admins, record
    lock_admins(db, context.school_id)
    check_membership_after_lock(db, context)
    year = db.query(AcademicYear).filter_by(
        id=payload.academic_year_id, school_id=context.school_id
    ).populate_existing().with_for_update().first()
    if year is None:
        raise HTTPException(404, "Academic year not found in this school")
    if year.is_closed:
        raise HTTPException(409, "Academic year is closed")
    if current_year_only and not year.is_current:
        raise HTTPException(409, "Current academic year changed. Reload the register.")
    if payload.term_id:
        term = _term(db, context.school_id, payload.term_id)
        if term.academic_year_id != year.id:
            raise HTTPException(400, "Term does not belong to the academic year")
    classroom = _school_class(db, context.school_id, payload.class_id)
    _school_subject(db, context.school_id, classroom, payload.subject_id)
    _teacher(db, context.school_id, payload.teacher_id)
    from routes.records import check_assignment
    check_assignment(db,context.school_id,payload.teacher_id,payload.subject_id)
    if payload.term_id and term.is_closed:
        raise HTTPException(409, "Academic term is closed")
    matches = db.query(TeachingAssignment).filter_by(
        school_id=context.school_id, academic_year_id=year.id, class_id=payload.class_id,
        teacher_id=payload.teacher_id, subject_id=payload.subject_id, is_active=True)
    if payload.term_id:
        matches = matches.filter(or_(TeachingAssignment.term_id.is_(None), TeachingAssignment.term_id == payload.term_id))
    if matches.first():
        raise HTTPException(409, "This assignment already covers the selected period")
    item = TeachingAssignment(school_id=context.school_id, **payload.model_dump())
    db.add(item)
    db.flush()
    record(db, context.school_id, context.user_id, "teaching.assign",
           dict(id=str(item.id), **payload.model_dump(mode="json")))
    db.commit()
    db.refresh(item)
    return item


@router.get("/assignments", response_model=list[TeachingAssignmentRead])
def list_teaching_assignments(
    academic_year_id: UUID | None = None,
    term_id: UUID | None = None,
    teacher_id: UUID | None = None,
    class_id: UUID | None = None,
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(get_school_context),
    response: Response = None,
    expected: Annotated[UUID | None, Header(alias="X-Tutor-Expected-Actor")] = None,
    subject_id: UUID | None = None,
):
    if expected is not None and expected != context.user_id:
        raise HTTPException(403, "Account changed. Reload the workspace.")
    if response is not None:
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Tutor-User-Id"] = str(context.user_id)
    query = db.query(TeachingAssignment).filter(TeachingAssignment.school_id == context.school_id, TeachingAssignment.is_active.is_(True))
    for column, value in ((TeachingAssignment.academic_year_id, academic_year_id), (TeachingAssignment.term_id, term_id), (TeachingAssignment.teacher_id, teacher_id), (TeachingAssignment.class_id, class_id), (TeachingAssignment.subject_id, subject_id)):
        if value:
            query = query.filter(column == value)
    return query.order_by(TeachingAssignment.created_at.desc()).all()


@router.post("/timetable", response_model=TimetableEntryRead, status_code=201)
def create_timetable_entry(
    payload: TimetableEntryCreate,
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(require_school_roles(*ACADEMIC_MANAGERS)),
):
    from routes.rooms import conflicts as dated_conflicts, key as room_key
    db.query(School).filter_by(id=context.school_id).with_for_update().one()
    if payload.end_time <= payload.start_time:
        raise HTTPException(400, "Timetable end time must be after start time")
    year = _year(db, context.school_id, payload.academic_year_id)
    term = _term(db, context.school_id, payload.term_id)
    if year.is_closed or term.is_closed:
        raise HTTPException(409, "Academic period is closed")
    if term.academic_year_id != year.id:
        raise HTTPException(400, "Term does not belong to the academic year")
    assignment = db.query(TeachingAssignment).filter(TeachingAssignment.id == payload.teaching_assignment_id, TeachingAssignment.school_id == context.school_id).first()
    if assignment is None or not assignment.is_active:
        raise HTTPException(404, "Teaching assignment not found in this school")
    if assignment.academic_year_id != year.id or (assignment.term_id and assignment.term_id != term.id):
        raise HTTPException(400, "Teaching assignment does not belong to this academic period")
    db.query(AcademicTerm).filter_by(id=term.id).with_for_update().one()
    conflicts = [TeachingAssignment.teacher_id == assignment.teacher_id, TeachingAssignment.class_id == assignment.class_id]
    if payload.room and payload.room.strip():
        conflicts.append(func.lower(func.trim(TimetableEntry.room)) == payload.room.strip().lower())
    overlap = (
        db.query(TimetableEntry)
        .join(TeachingAssignment, TeachingAssignment.id == TimetableEntry.teaching_assignment_id)
        .filter(
            TimetableEntry.school_id == context.school_id,
            TimetableEntry.term_id == term.id,
            TimetableEntry.day_of_week == payload.day_of_week,
            TimetableEntry.start_time < payload.end_time,
            TimetableEntry.end_time > payload.start_time,
            or_(*conflicts),
        )
        .first()
    )
    if overlap:
        raise HTTPException(409, "Teacher, room or class already has a timetable entry in this time slot")
    from routes.schedule import check_interviews, hours, rules
    hours(rules(db,context.school_id),payload.day_of_week,payload.start_time,payload.end_time)
    check_interviews(db,context.school_id,term.start_date,term.end_date,payload.day_of_week,
                     payload.start_time,payload.end_time,payload.room,assignment)
    dated_conflicts(db,context.school_id,payload.start_time,payload.end_time,payload.room,assignment,
                    term.start_date,term.end_date,payload.day_of_week)
    if room_key(payload.room):
        same_slot=db.query(TimetableEntry.room).filter_by(school_id=context.school_id,term_id=term.id,
            day_of_week=payload.day_of_week).filter(TimetableEntry.start_time<payload.end_time,
            TimetableEntry.end_time>payload.start_time)
        if any(room_key(name)==room_key(payload.room) for name, in same_slot):
            raise HTTPException(409,"Room already has a timetable entry.")
    item = TimetableEntry(school_id=context.school_id, **payload.model_dump())
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


@router.get("/timetable", response_model=list[TimetableEntryRead])
def list_timetable(
    term_id: UUID | None = None,
    class_id: UUID | None = None,
    teacher_id: UUID | None = None,
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(get_school_context),
):
    query = db.query(TimetableEntry).join(TeachingAssignment).filter(TimetableEntry.school_id == context.school_id)
    if term_id:
        query = query.filter(TimetableEntry.term_id == term_id)
    if class_id:
        query = query.filter(TeachingAssignment.class_id == class_id)
    if teacher_id:
        query = query.filter(TeachingAssignment.teacher_id == teacher_id)
    return query.order_by(TimetableEntry.day_of_week.asc(), TimetableEntry.start_time.asc()).all()


def assessment_teacher(db, context, assessment):
    if context.is_platform_admin or context.role in ACADEMIC_MANAGERS:
        return assessment.teacher_id
    link = db.query(TeachingAssignment).join(Teacher).filter(
        TeachingAssignment.school_id == context.school_id, Teacher.school_id == context.school_id,
        TeachingAssignment.is_active.is_(True), Teacher.user_id == context.user_id,
        TeachingAssignment.academic_year_id == assessment.academic_year_id,
        TeachingAssignment.subject_id == assessment.subject_id,
        TeachingAssignment.class_id == assessment.class_id,
        or_(TeachingAssignment.term_id.is_(None), TeachingAssignment.term_id == assessment.term_id)
    ).first()
    if not link or assessment.teacher_id not in (None, link.teacher_id):
        raise HTTPException(403, "An active teaching assignment for this class and subject is required")
    return link.teacher_id


def editable_assessment(db, context, assessment_id):
    assessment = db.query(Assessment).filter_by(
        id=assessment_id, school_id=context.school_id
    ).populate_existing().with_for_update().first()
    if assessment is None:
        raise HTTPException(404, "Assessment not found in this school")
    if (_year(db, context.school_id, assessment.academic_year_id).is_closed
            or _term(db, context.school_id, assessment.term_id).is_closed):
        raise HTTPException(409, "Academic period is closed")
    return assessment


@router.post("/assessments", response_model=AssessmentRead, status_code=201)
def create_assessment(
    payload: AssessmentCreate,
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(require_school_roles(*ACADEMIC_WRITERS)),
):
    item = prepare_assessment(payload, db, context)
    db.commit()
    db.refresh(item)
    return item


def period_options(policy, term):
    options = []
    for p in policy.periods:
        if p.last_day > (term.end_date-term.start_date).days+1:
            continue
        start = term.start_date + timedelta(days=p.first_day-1)
        end = term.start_date + timedelta(days=p.last_day-1)
        for offset in range((end-start).days+1):
            day = start + timedelta(days=offset)
            if policy.uses_exam_days(p.category) and day.isoweekday() not in policy.exam_days:
                continue
            if policy.restrict_holiday_assessments and any(h.start<=day<=h.end for h in policy.holidays):
                continue
            options.append(dict(name=p.name,category=p.category,starts=start,ends=end,suggested=day,
                                max_score=str(p.max_score),weight=str(p.weight)))
            break
    return options


@router.get("/assessment-options")
def assessment_options(term_id: UUID, db: Session=Depends(get_db),
                       context: SchoolContext=Depends(require_school_roles(*ACADEMIC_WRITERS))):
    term = _term(db,context.school_id,term_id)
    policy = rules_for(db,context.school_id)
    return dict(categories=policy.available_categories(),periods=period_options(policy,term))


def prepare_assessment(payload, db, context):
    db.query(School).filter_by(id=context.school_id).with_for_update().one()
    year = _year(db, context.school_id, payload.academic_year_id)
    term = _term(db, context.school_id, payload.term_id)
    if year.is_closed or term.is_closed:
        raise HTTPException(409, "Academic period is closed")
    if term.academic_year_id != year.id:
        raise HTTPException(400, "Term does not belong to the academic year")
    classroom = _school_class(db, context.school_id, payload.class_id)
    _school_subject(db, context.school_id, classroom, payload.subject_id)
    if payload.teacher_id:
        _teacher(db, context.school_id, payload.teacher_id)
    if not term.start_date <= payload.assessment_date <= term.end_date:
        raise HTTPException(422, "Assessment date is outside the selected term")
    policy = rules_for(db, context.school_id)
    policy.check_day(payload.assessment_date)
    if payload.assessment_type not in policy.available_categories():
        raise HTTPException(422,"Choose an active assessment category in this school.")
    if payload.period_template:
        window = next((p for p in period_options(policy,term) if p["name"]==payload.period_template),None)
        if not window or window["category"]!=payload.assessment_type or not window["starts"]<=payload.assessment_date<=window["ends"]:
            raise HTTPException(422,"Check the selected template, category and date.")
    if policy.uses_exam_days(payload.assessment_type) and payload.assessment_date.isoweekday() not in policy.exam_days:
        raise HTTPException(422, "Exams are disabled for this weekday in School Configurations.")
    if payload.is_published and policy.gradebook.moderation!="off":
        raise HTTPException(409,"Create a draft and moderate the marks before publication.")
    if payload.is_published and not context.is_platform_admin and context.role not in ACADEMIC_MANAGERS:
        raise HTTPException(403, "Only academic managers can publish results")
    teacher_id = assessment_teacher(db, context, payload)
    item = Assessment(school_id=context.school_id, teacher_id=teacher_id,
                      **payload.model_dump(exclude={"teacher_id"}))
    db.add(item)
    db.flush()
    return item


def linked_source(db, assessment):
    from database.multi_tenant_school_management.models.tutor_completion import Assignment
    if assessment.quiz_open:
        return "quiz"
    if assessment.assessment_type == "assignment" and db.query(Assignment.id).filter_by(
            school_id=assessment.school_id, assessment_id=assessment.id).first():
        return "assignment"
    return None


def sync_grade(db, assessment, student_id, score, source):
    """Caller holds the assessment row lock until both records commit."""
    if assessment.is_locked:
        raise HTTPException(409, "Assessment results are locked")
    enrollment = _enrolled(db, assessment.school_id, student_id, assessment.class_id)
    if not includes(db, enrollment, assessment.subject_id):
        raise HTTPException(409, "Learner is outside this subject roster")
    if enrollment.academic_year_id and enrollment.academic_year_id != assessment.academic_year_id:
        raise HTTPException(409, "Learner belongs to a different academic year")
    if score is None or not 0 <= score <= assessment.max_score:
        raise HTTPException(422, "Invalid coursework score")
    keys = dict(school_id=assessment.school_id, assessment_id=assessment.id, student_id=student_id)
    result = db.query(AssessmentResult).filter_by(**keys).one_or_none()
    if result is None:
        result = AssessmentResult(**keys, grade_source=source)
        db.add(result)
    elif result.grade_source != source:
        raise HTTPException(409, "An existing mark or absence conflicts with this grade")
    result.score = score
    result.is_absent = result.is_excused = False


@router.get("/assessments", response_model=list[AssessmentRead])
def list_assessments(
    term_id: UUID | None = None,
    class_id: UUID | None = None,
    subject_id: UUID | None = None,
    published_only: bool = False,
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(get_school_context),
):
    query = db.query(Assessment).filter(Assessment.school_id == context.school_id)
    if context.role in {"teacher", "class_teacher"}:
        query = query.filter(db.query(TeachingAssignment).join(Teacher).filter(
            Teacher.user_id == context.user_id, TeachingAssignment.school_id == context.school_id,
            TeachingAssignment.is_active.is_(True), TeachingAssignment.class_id == Assessment.class_id,
            TeachingAssignment.subject_id == Assessment.subject_id,
            TeachingAssignment.academic_year_id == Assessment.academic_year_id,
            or_(TeachingAssignment.term_id.is_(None), TeachingAssignment.term_id == Assessment.term_id),
            or_(Assessment.teacher_id.is_(None), Assessment.teacher_id == Teacher.id)
        ).exists())
    for column, value in ((Assessment.term_id, term_id), (Assessment.class_id, class_id), (Assessment.subject_id, subject_id)):
        if value:
            query = query.filter(column == value)
    if published_only or (not context.is_platform_admin and context.role not in ACADEMIC_WRITERS):
        query = query.filter(Assessment.is_published.is_(True))
    return query.order_by(Assessment.assessment_date.desc()).all()


@router.put("/assessments/{assessment_id}/results", response_model=AssessmentResultRead)
def upsert_assessment_result(
    assessment_id: UUID,
    payload: ResultUpsert,
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(require_school_roles(*ACADEMIC_WRITERS)),
):
    assessment = editable_assessment(db, context, assessment_id)
    assessment_teacher(db, context, assessment)
    if payload.is_absent and payload.is_excused:
        raise HTTPException(422, "Choose one absence status")
    if payload.score is None and not (payload.is_absent or payload.is_excused):
        raise HTTPException(422, "Enter a score or an absence status")
    if payload.score is not None and (payload.is_absent or payload.is_excused):
        raise HTTPException(422, "Remove the score for absent or excused learners")
    if assessment.is_locked:
        raise HTTPException(409, "Assessment results are locked")
    placement = _enrolled(db, context.school_id, payload.student_id, assessment.class_id)
    if not includes(db, placement, assessment.subject_id):
        raise HTTPException(409, "Learner is outside this subject roster")
    if payload.score is not None and payload.score > assessment.max_score:
        raise HTTPException(400, "Score cannot exceed assessment maximum")
    item = db.query(AssessmentResult).filter_by(school_id=context.school_id, assessment_id=assessment.id,
                                               student_id=payload.student_id).one_or_none()
    if assessment.quiz_open and (payload.is_absent or payload.is_excused):
        from database.multi_tenant_school_management.models.tutor_assessment import QuizAttempt
        if db.query(QuizAttempt).filter_by(school_id=context.school_id, assessment_id=assessment_id,
                student_id=payload.student_id).filter(QuizAttempt.status.in_(("in_progress", "needs_review"))).first():
            raise HTTPException(409, "Cannot mark a learner absent during a quiz or pending review")
    if item is None and payload.score is not None and linked_source(db, assessment):
        raise HTTPException(409, "Enter the score in the original assignment or quiz")
    if item is None:
        item = AssessmentResult(school_id=context.school_id, assessment_id=assessment.id, **payload.model_dump())
        db.add(item)
        if rules_for(db,context.school_id).gradebook.moderation!="off":
            from routes.gradebook import event
            event(db,context,assessment,"entered","Initial manual mark",
                  dict(student=str(payload.student_id),number=db.get(Student,payload.student_id).admission_number,
                       before="Unmarked",after="absent" if item.is_absent else "excused" if item.is_excused else str(item.score)))
    else:
        if item.grade_source:
            raise HTTPException(409, "Correct this grade in the original assignment or quiz")
        from routes.gradebook import event
        if (context.is_platform_admin or context.role in ACADEMIC_MANAGERS) and item.score!=payload.score and payload.score is not None and rules_for(db,context.school_id).gradebook.overrides:
            raise HTTPException(409,"Use Moderation and history to replace a saved score with a reason.")
        before = "absent" if item.is_absent else "excused" if item.is_excused else str(item.score)
        after = "absent" if payload.is_absent else "excused" if payload.is_excused else str(payload.score)
        if (item.score,item.is_absent,item.is_excused,item.remarks)!=(payload.score,payload.is_absent,payload.is_excused,payload.remarks):
            event(db,context,assessment,"edit","Mark sheet update",dict(student=str(payload.student_id),
                number=db.get(Student,payload.student_id).admission_number,before=before,after=after))
        for key, value in payload.model_dump().items():
            setattr(item, key, value)
    db.commit()
    db.refresh(item)
    return item


@router.post("/assessments/{assessment_id}/publish", response_model=AssessmentRead)
def publish_assessment(
    assessment_id: UUID,
    lock: bool = Query(default=False),
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(require_school_roles(*ACADEMIC_MANAGERS)),
):
    from routes.gradebook import guard_publication, event, sheet_for
    from routes.workspace_access import lock_admins
    lock_admins(db,context.school_id)
    assessment = editable_assessment(db, context, assessment_id)
    guard_publication(db,context,assessment,lock)
    if assessment.quiz_open:
        from database.multi_tenant_school_management.models.tutor_assessment import QuizAttempt
        if db.query(QuizAttempt).filter_by(school_id=context.school_id, assessment_id=assessment_id).filter(
                QuizAttempt.status.in_(("in_progress", "needs_review"))).first():
            raise HTTPException(409, "Finish marking and submitting open attempts before publication")
    if lock:
        from database.multi_tenant_school_management.models.tutor_completion import Assignment, AssignmentSubmission
        from database.multi_tenant_school_management.models.tutor_assessment import QuizAttempt
        pending = db.query(AssignmentSubmission).join(Assignment).filter(
            Assignment.school_id == context.school_id, Assignment.assessment_id == assessment_id,
            AssignmentSubmission.status == "submitted").first()
        if pending or db.query(QuizAttempt).filter_by(school_id=context.school_id,
                assessment_id=assessment_id, status="needs_review").first():
            raise HTTPException(409, "Finish marking submitted work before locking")
        sheet = mark_sheet(assessment_id, db, context)
        if not sheet or any(not r["saved"] or (r["state"] == "score" and not r["score"]) for r in sheet):
            raise HTTPException(409, "Complete scores or absence statuses for all current learners before locking")
    event(db,context,assessment,"published","Published marks",dict(sheet=sheet_for(db,context,assessment)))
    assessment.is_published = True
    if lock:
        assessment.is_locked = True
    db.commit()
    db.refresh(assessment)
    return assessment


def report_enrollment(db, sid, student_id, term):
    # After rollover the current placement belongs to another year (or none).
    enrollment = db.query(StudentEnrollment).filter_by(
        school_id=sid, student_id=student_id, academic_year_id=term.academic_year_id
    ).filter(StudentEnrollment.start_date <= term.end_date,
             or_(StudentEnrollment.end_date.is_(None), StudentEnrollment.end_date >= term.start_date)
    ).order_by(StudentEnrollment.start_date.desc(), StudentEnrollment.is_current.desc()).first()
    if not enrollment:
        enrollment = _enrolled(db, sid, student_id)
    return enrollment


@router.get("/report-cards/{student_id}")
def report_card(
    student_id: UUID,
    term_id: UUID,
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(get_school_context),
):
    if not context.is_platform_admin and context.role not in ACADEMIC_WRITERS:
        lock_school_read(db, context)
        own = context.role in {"student", "prefect"} and context.user_id == student_id
        linked = context.role in {"parent", "guardian"} and db.query(ParentStudent).filter_by(
            school_id=context.school_id, student_id=student_id, parent_id=context.user_id).first()
        if not own and not linked:
            raise HTTPException(403, "Report card access denied")
        # An old term's placement is needed for its grading policy. It does
        # not by itself authorize a learner or family after withdrawal.
        if not db.query(StudentEnrollment.id).filter_by(
                school_id=context.school_id, student_id=student_id,
                is_current=True, status="active").first():
            raise HTTPException(403, "Report card access denied")
    term = _term(db, context.school_id, term_id)
    enrollment = report_enrollment(db, context.school_id, student_id, term)
    grade_id = db.get(Class, enrollment.class_id).grade_id if enrollment.class_id else None
    student = db.get(Student, student_id)
    rows = (
        db.query(AssessmentResult, Assessment, Subject)
        .join(Assessment, Assessment.id == AssessmentResult.assessment_id)
        .join(Subject, Subject.id == Assessment.subject_id)
        .filter(
            AssessmentResult.school_id == context.school_id,
            AssessmentResult.student_id == student_id,
            Assessment.school_id == context.school_id,
            Assessment.term_id == term.id,
            Assessment.is_published.is_(True),
        )
        .all()
    )
    school_rules = rules_for(db, context.school_id)
    policy = school_rules.for_grade(grade_id)
    expected = []
    if policy.promotion:
        # A published subject with no result must not silently disappear from eligibility.
        expected = db.query(Subject).join(Assessment, Assessment.subject_id == Subject.id).filter(
            Assessment.school_id == context.school_id, Assessment.term_id == term.id,
            Assessment.class_id == enrollment.class_id, Assessment.is_published.is_(True)
        ).all()
    if policy.promotion and policy.promotion.all_subjects:
        expected = curriculum(db, context.school_id).get(grade_id, [])
    subject_results, overall = summarize_results(rows, expected, policy)
    if policy.gradebook.gpa or policy.gradebook.credits:
        excused = {str(a.subject_id) for r,a,_ in rows if r.is_excused}
        excused -= {str(a.subject_id) for r,a,_ in rows if not r.is_excused}
        for entry in subject_results:
            if entry["subject_id"] in excused:
                entry["exempt"] = True
    from utils.term_indicators import enrich
    overall, indicators = enrich(db,context.school_id,enrollment,term.id,policy,subject_results,overall)
    if policy.gradebook.gpa:
        from utils.registration import selected
        registered = selected(db, enrollment)
        published = db.query(Assessment.id,Assessment.subject_id).filter_by(
            school_id=context.school_id,class_id=enrollment.class_id,term_id=term.id,is_published=True)
        complete = {a.id for r,a,_ in rows if r.score is not None or r.is_excused}
        if any(key not in complete for key,subject in published if registered is None or subject in registered):
            indicators["gpa"] = None
    recommendation = promotion_outcome(policy, subject_results, overall)
    progression_average = None
    if policy.promotion and policy.promotion.basis == "annual":
        terms = db.query(AcademicTerm).filter_by(school_id=context.school_id,
            academic_year_id=term.academic_year_id).order_by(AcademicTerm.start_date).all()
        recommendation = None
        if term.id == terms[-1].id:
            progression_average, recommendation = progression_scores(db, context.school_id, terms, school_rules,
                {enrollment.class_id: grade_id}, student_id)(enrollment)
    for subject_result in subject_results:
        subject_result["grade"] = policy.grade(subject_result["percentage"])
    return {
        **indicators,
        "template": policy.template,
        "signature": policy.signature,
        "promotion": recommendation,
        "annual_average": progression_average,
        "report_title": policy.report_title,
        "report_note": policy.report_note,
        "overall_grade": policy.grade(overall),
        "school_id": str(context.school_id),
        "student_id": str(student_id),
        "student": getattr(getattr(student, "user", None), "username", None) if student else None,
        "class_id": str(enrollment.class_id) if enrollment.class_id else None,
        "academic_year_id": str(term.academic_year_id),
        "term_id": str(term.id),
        "term": term.name,
        "subjects": subject_results,
        "overall_percentage": overall,
    }


def curriculum(db, sid):
    subjects = {}
    for grade, subject in db.query(SchoolGradeSubject.grade_id, Subject).join(
        Subject, Subject.id == SchoolGradeSubject.subject_id
    ).filter(SchoolGradeSubject.school_id == sid):
        subjects.setdefault(grade, []).append(subject)
    return subjects


def promotion_outcome(policy, subjects, mean):
    by_subject = {s["subject_id"]: s["percentage"] for s in subjects}
    return policy.recommendation(list(by_subject.values()), mean, by_subject)


def progression_scores(db, sid, terms, rules, room_grades, student_id=None):
    """Use a single batch of published marks for the roster or a single report."""
    policies = {grade: rules.for_grade(grade) for grade in set(room_grades.values())}
    annual = any(p.promotion and p.promotion.basis == "annual" for p in policies.values())
    ids = [term.id for term in (terms if annual else terms[-1:])]
    expected, results = defaultdict(list), defaultdict(list)
    filters = (Assessment.school_id == sid, Assessment.term_id.in_(ids), Assessment.is_published.is_(True))
    courses = curriculum(db, sid) if any(p.promotion and p.promotion.all_subjects for p in policies.values()) else {}
    if any(not p.promotion or not p.promotion.all_subjects for p in policies.values()):
        for room, term, subject in db.query(Assessment.class_id, Assessment.term_id, Subject).join(
            Subject, Subject.id == Assessment.subject_id
        ).filter(*filters):
            expected[room, term].append(subject)
    query = db.query(AssessmentResult, Assessment, Subject).join(
        Assessment, Assessment.id == AssessmentResult.assessment_id
    ).join(Subject, Subject.id == Assessment.subject_id).filter(*filters, AssessmentResult.school_id == sid)
    if student_id:
        query = query.filter(AssessmentResult.student_id == student_id)
    for row in query:
        results[row[0].student_id, row[1].term_id].append(row)

    def score(enrollment):
        totals = defaultdict(list)
        means = []
        room = enrollment.class_id
        policy = policies[room_grades[room]]
        full = policy.promotion and policy.promotion.all_subjects
        selected = ids if policy.promotion and policy.promotion.basis == "annual" else ids[-1:]
        for term in selected:
            required = courses.get(room_grades[room], []) if full else expected[room, term]
            subjects, mean = summarize_results(results[enrollment.student_id, term], required, policy)
            from utils.term_indicators import attendance_mean
            mean,_ = attendance_mean(db,sid,enrollment.student_id,term,policy,mean)
            if not policy.promotion:
                return mean, None
            if mean is None or any(s["percentage"] is None for s in subjects):
                return None, "Incomplete"
            means.append(Decimal(str(mean)))
            for subject in subjects:
                totals[subject["subject_id"]].append(Decimal(str(subject["percentage"])))
        if any(len(values) != len(selected) for values in totals.values()):
            return None, "Incomplete"
        mean = float(round(sum(means) / len(selected), 2))
        marks = {key: float(round(sum(values) / len(selected), 2)) for key, values in totals.items()}
        return mean, policy.recommendation(list(marks.values()), mean, marks)
    return score


def summarize_results(rows, expected, policy):
    """Used for both individual reports and batch year-end recommendations."""
    subjects: dict[str, dict] = {}
    for result, assessment, subject in rows:
        bucket = subjects.setdefault(str(subject.id), {"subject_id": str(subject.id), "subject": subject.name, "categories": {}, "items": 0})
        if result.score is not None and not result.is_absent and not result.is_excused:
            weight = Decimal(str(assessment.weight))
            group = bucket["categories"].setdefault(assessment.assessment_type, [Decimal(0), Decimal(0)])
            group[0] += (Decimal(str(result.score)) / Decimal(str(assessment.max_score))) * weight
            group[1] += weight
            bucket["items"] += 1
    if policy.promotion:
        for subject in expected:
            subjects.setdefault(str(subject.id), {"subject_id": str(subject.id), "subject": subject.name,
                                                 "categories": {}, "items": 0})
    subject_results = []
    total = Decimal("0")
    count = 0
    for bucket in subjects.values():
        percentage = policy.percentage(bucket["categories"])
        if percentage is not None:
            total += percentage
            count += 1
        subject_results.append({
            "subject_id": bucket["subject_id"],
            "subject": bucket["subject"],
            "percentage": round(float(percentage), 2) if percentage is not None else None,
            "assessments_count": bucket["items"],
        })
    overall = round(float(total / count), 2) if count else None
    return subject_results, overall


@router.get("/overview")
def academic_overview(
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(get_school_context),
):
    current_year = db.query(AcademicYear).filter(AcademicYear.school_id == context.school_id, AcademicYear.is_current.is_(True)).first()
    current_term = db.query(AcademicTerm).filter(AcademicTerm.school_id == context.school_id, AcademicTerm.is_current.is_(True)).first()
    return {
        "school_id": str(context.school_id),
        "current_year": AcademicYearRead.model_validate(current_year).model_dump(mode="json") if current_year else None,
        "current_term": AcademicTermRead.model_validate(current_term).model_dump(mode="json") if current_term else None,
        "teaching_assignments": db.query(TeachingAssignment).filter(TeachingAssignment.school_id == context.school_id, TeachingAssignment.is_active.is_(True)).count(),
        "assessments": db.query(Assessment).filter(Assessment.school_id == context.school_id).count(),
        "published_assessments": db.query(Assessment).filter(Assessment.school_id == context.school_id, Assessment.is_published.is_(True)).count(),
    }


@router.get("/assessments/{assessment_id}/results")
def mark_sheet(assessment_id: UUID, db: Session = Depends(get_db),
               context: SchoolContext = Depends(require_school_roles(*ACADEMIC_WRITERS))):
    from database.multi_tenant_school_management.models import Person
    assessment = db.query(Assessment).filter_by(id=assessment_id, school_id=context.school_id).first()
    if not assessment:
        raise HTTPException(404, "Assessment not found")
    assessment_teacher(db, context, assessment)
    rows = db.query(StudentEnrollment, Person, Student, AssessmentResult).join(
        Person, Person.id == StudentEnrollment.student_id
    ).join(Student, Student.id == Person.id).outerjoin(AssessmentResult, and_(
        AssessmentResult.student_id == Student.id, AssessmentResult.school_id == context.school_id,
        AssessmentResult.assessment_id == assessment.id
    )).filter(StudentEnrollment.school_id == context.school_id, StudentEnrollment.class_id == assessment.class_id,
              StudentEnrollment.is_current.is_(True)).order_by(Person.last_name, Person.first_name)
    rows = rows.all()
    excluded = excluded_placements(db, context.school_id, [e.id for e, *_ in rows], assessment.subject_id)
    linked = linked_source(db, assessment)
    return [dict(id=s.id, name=f"{p.first_name} {p.last_name}", number=s.admission_number,
                 linked=linked, source=r.grade_source if r else None, score=str(r.score) if r and r.score is not None else "",
                 state="absent" if r and r.is_absent else "excused" if r and r.is_excused else "score",
                 remarks=r.remarks or "" if r else "", saved=bool(r)) for e, p, s, r in rows if e.id not in excluded]


@router.get("/report-cards/{student_id}/pdf")
def report_pdf(student_id: UUID, term_id: UUID, db: Session = Depends(get_db),
               context: SchoolContext = Depends(get_school_context), school_id: UUID | None = None, inline: bool = False,
               expected: Annotated[UUID | None, Header(alias="X-Tutor-Expected-Actor")] = None,
               publication: datetime | None = None):
    from utils.school_pdf import document
    from database.multi_tenant_school_management.models import Person
    if school_id is not None and school_id != context.school_id:
        raise HTTPException(409, "School changed. Reopen the selected school.")
    if expected is not None and expected != context.user_id:
        raise HTTPException(403, "Account changed. Reload the workspace.")
    from routes.report_review import download, lock_school
    if context.role in ("parent", "guardian"):
        # A tracked open or download can stop reminders. Recheck access
        # after waiting for any concurrent unlink or publication.
        lock_school(db, context.school_id)
        check_membership_after_lock(db, context)
    card = report_card(student_id, term_id, db, context)
    published = download(db, context, student_id, term_id, inline, publication)
    if published is not None:
        published.headers["X-Tutor-User-Id"] = str(context.user_id)
        return published
    person = db.get(Person, student_id)
    name = f"{person.first_name} {person.last_name}" if person else card["student"]
    year = _year(db, context.school_id, card["academic_year_id"])
    def percent(value, grade):
        suffix = f" / {grade}" if grade else ""
        return f"{value:.2f}%{suffix}" if value is not None else "No score"
    lines = [(name, db.get(Student, student_id).admission_number)]
    if card["template"] == "detailed":
        lines.append(("Admission number", db.get(Student, student_id).admission_number))
        lines[0] = (name, "Learner")
        lines.append(("Subjects reported", len(card["subjects"])))
    for subject in card["subjects"] if card["template"] != "summary" else []:
        lines.append((f'{subject["subject"]} ({subject["assessments_count"]} scored)',
                      percent(subject["percentage"], subject["grade"])))
    from utils.term_indicators import lines as indicator_lines
    lines.append(("Term average" if "attendance_contribution" in card else "Mean across scored subjects",
                  percent(card["overall_percentage"], card["overall_grade"])))
    lines.extend(indicator_lines(card))
    if card["annual_average"] is not None:
        lines.append(("Annual average", percent(card["annual_average"], None)))
    if card["promotion"]:
        lines.append(("Promotion recommendation", card["promotion"]))
    if card["report_note"]:
        lines.append((card["report_note"], ""))
    if card["signature"]:
        lines.append((card["signature"], "_____________________"))
    pdf = document(db.get(School, context.school_id), card["report_title"], f'{year.name} / {card["term"]}',
                   lines, f"report-{student_id}-{term_id}")
    pdf.headers["X-Tutor-User-Id"] = str(context.user_id)
    return pdf


@router.delete("/timetable/{entry_id}")
def remove_period(entry_id: UUID, db: Session = Depends(get_db),
                  context: SchoolContext = Depends(require_school_roles(*ACADEMIC_MANAGERS))):
    from routes.workspace_access import record
    db.query(School).filter_by(id=context.school_id).with_for_update().one()
    if db.scalar(text("SELECT 1 FROM lesson_attendance WHERE school_id=:sid AND period=:id"),
                 dict(sid=context.school_id,id=entry_id)):
        raise HTTPException(409,"This period has recorded attendance.")
    if db.scalar(text("SELECT 1 FROM lesson_changes WHERE school_id=:sid AND period=:id"),dict(sid=context.school_id,id=entry_id)):
        raise HTTPException(409,"Restore individual lesson changes first.")
    entry = db.query(TimetableEntry).filter_by(id=entry_id, school_id=context.school_id).with_for_update().first()
    if not entry:
        raise HTTPException(404, "Period not found")
    if _term(db, context.school_id, entry.term_id).is_closed:
        raise HTTPException(409, "Term is closed")
    record(db, context.school_id, context.user_id, "timetable.remove", {"entry": str(entry.id)})
    db.delete(entry)
    db.commit()
    return {"removed": True}


@router.post("/terms/{term_id}/{action}")
def change_term(term_id: UUID, action: Literal["activate", "close"], db: Session = Depends(get_db),
                context: SchoolContext = Depends(require_school_roles(*ACADEMIC_MANAGERS))):
    from routes.workspace_access import record
    sid = context.school_id
    db.query(School).filter_by(id=sid).with_for_update().one()
    term = _term(db, sid, term_id)
    year = _year(db, sid, term.academic_year_id)
    if term.is_closed or year.is_closed:
        raise HTTPException(409, "Academic period is closed")
    if action == "activate":
        db.query(AcademicYear).filter_by(school_id=sid).update({AcademicYear.is_current: False})
        db.query(AcademicTerm).filter_by(school_id=sid).update({AcademicTerm.is_current: False})
        year.is_current = term.is_current = True
    else:
        if db.query(Assessment).filter_by(school_id=sid, term_id=term.id, is_locked=False).first():
            raise HTTPException(409, "Publish and lock the outstanding assessments before closing.")
        term.is_closed, term.is_current = True, False
    record(db, sid, context.user_id, "term." + action, {"term": str(term.id)})
    db.commit()
    return {"term": term_id, "action": action}


@router.get("/holidays")
def holidays(db: Session = Depends(get_db), context: SchoolContext = Depends(get_school_context)):
    return sorted(rules_for(db, context.school_id).holidays, key=lambda h: h.start)


def progression_catalog(db, sid):
    grades = db.query(Grade).join(Class, Class.grade_id == Grade.id).join(
        SchoolClass, SchoolClass.class_id == Class.id
    ).filter(SchoolClass.school_id == sid).order_by(Grade.name, Grade.id).all()
    offered = {g.id: set() for g in grades}
    names = {}
    for grade, subject in db.query(SchoolGradeSubject.grade_id, Subject).join(
        Subject, Subject.id == SchoolGradeSubject.subject_id
    ).filter(SchoolGradeSubject.school_id == sid):
        if grade in offered:
            offered[grade].add(subject.id)
            names[subject.id] = subject.name
    common = set.intersection(*offered.values()) if offered else set()
    def options(ids):
        return [dict(id=k, name=names[k]) for k in sorted(ids, key=names.get)]

    return dict(grades=[dict(id=g.id, name=g.name, subjects=options(offered[g.id])) for g in grades],
                subjects=options(common),
                minimum_courses=min(map(len, offered.values()), default=0))


@router.get("/configuration/progression")
def progression_options(db: Session = Depends(get_db),
                        context: SchoolContext = Depends(require_school_roles(*ACADEMIC_MANAGERS))):
    return progression_catalog(db, context.school_id)


def validate_progression(db, sid, rules):
    rule = rules.promotion
    if not rules.grade_rules and not (rule and (rule.compulsory or rule.grade_order or rule.all_subjects)):
        return
    catalog = progression_catalog(db, sid)
    grades = {g["id"]: g for g in catalog["grades"]}
    for grade_id, override in rules.grade_rules.items():
        grade = grades.get(grade_id)
        if not grade:
            raise HTTPException(422, "Choose a grade offered by this school.")
        custom = override.promotion
        if custom and custom != "manual":
            subjects = {s["id"] for s in grade["subjects"]}
            if not set(custom.compulsory) <= subjects:
                raise HTTPException(422, f"Compulsory subjects must be offered in {grade['name']}.")
            if custom.subjects > len(subjects):
                raise HTTPException(422, f"Too many required passes for {grade['name']}.")
    if not rule or not (rule.compulsory or rule.grade_order or rule.all_subjects):
        return
    if rule.grade_order and set(rule.grade_order) != {g["id"] for g in catalog["grades"]}:
        raise HTTPException(422, "Include every grade in this school in progression order.")
    if not set(rule.compulsory) <= {s["id"] for s in catalog["subjects"]}:
        raise HTTPException(422, "Compulsory subjects must be offered in every grade.")
    if rule.subjects > catalog["minimum_courses"]:
        raise HTTPException(422, "The required pass count exceeds the subjects in a grade.")


@router.get("/configuration", response_model=PolicyView)
def get_configuration(db: Session = Depends(get_db),
                      context: SchoolContext = Depends(require_school_roles(*ACADEMIC_MANAGERS))):
    return configuration(db.get(School, context.school_id))


class PolicyChange(Configuration):
    pending: None = None
    effective_on: date | None = None


class CancelPolicy(BaseModel):
    school_id: UUID
    revision: int = Field(strict=True, ge=0)


@router.get("/configuration/history")
def configuration_history(before: int | None = None, db: Session = Depends(get_db),
                          context: SchoolContext = Depends(require_school_roles(*ACADEMIC_MANAGERS))):
    return db.execute(text("""
        SELECT actor_id, created_at, action, details FROM tutor_access_log
        WHERE school_id=:sid AND action IN
          ('configuration.update','configuration.schedule','configuration.cancel')
          AND (CAST(:before AS integer) IS NULL OR (details->>'revision')::integer < :before)
        ORDER BY (details->>'revision')::integer DESC LIMIT 10
    """), {"sid": context.school_id, "before": before}).mappings().all()


def locked_policy(payload, db, context):
    if payload.school_id != context.school_id:
        raise HTTPException(409, "School changed. Reload the school configuration.")
    school = db.query(School).filter_by(id=context.school_id).populate_existing().with_for_update().one()
    current = configuration(school)
    if payload.revision != current.revision:
        raise HTTPException(409, "Rules changed. Reload before editing.")
    return school, current


@router.post("/configuration/cancel", response_model=PolicyView)
def cancel_configuration(payload: CancelPolicy, db: Session = Depends(get_db),
                         context: SchoolContext = Depends(require_school_roles(*ACADEMIC_MANAGERS))):
    from routes.workspace_access import record
    school, current = locked_policy(payload, db, context)
    if not current.pending:
        raise HTTPException(409, "No scheduled changes remain.")
    updated = dict(revision=current.revision + 1, rules=current.rules.model_dump(mode="json"))
    school.settings_json = {**school.settings_json, KEY: updated}
    record(db, school.id, context.user_id, "configuration.cancel",
           {"revision": updated["revision"], "effective_on": current.pending.effective_on.isoformat()})
    result = configuration(school)
    db.commit()
    return result


@router.put("/configuration", response_model=PolicyView)
def save_configuration(payload: PolicyChange, db: Session = Depends(get_db),
                       context: SchoolContext = Depends(require_school_roles(*ACADEMIC_MANAGERS))):
    from routes.workspace_access import record

    school, current = locked_policy(payload, db, context)
    if current.pending:
        raise HTTPException(409, "Cancel the scheduled change before making another one.")
    if any(getattr(current.rules, key) != getattr(payload.rules, key) for key in
           set(type(current.rules).model_fields) - payload.rules.model_fields_set):
        raise HTTPException(409, "New settings are available. Reload before saving.")
    for key, override in payload.rules.grade_rules.items():
        previous = current.rules.grade_rules.get(key)
        if previous and any(getattr(previous, field) != getattr(override, field) for field in
                            set(type(override).model_fields) - override.model_fields_set):
            raise HTTPException(409, "New grade settings are available. Reload before saving.")
    if {c.name for c in current.rules.categories} - {c.name for c in payload.rules.categories}:
        raise HTTPException(422,"Retire saved categories to preserve historical marks.")
    credits=payload.rules.gradebook.credits
    if credits and credits.subjects:
        offered={r[0] for r in db.query(SchoolGradeSubject.subject_id).filter_by(school_id=school.id)}
        if not set(credits.subjects)<=offered:
            raise HTTPException(422,"Choose credit values for subjects offered by this school.")
    validate_progression(db, school.id, payload.rules)
    previous = current.rules.model_dump(mode="json")
    proposed = payload.rules.model_dump(mode="json")
    updated = dict(revision=current.revision + 1, rules=proposed)
    details = dict(revision=updated["revision"], previous=previous,
                   fields=[k for k in previous if previous[k] != proposed[k]])
    action = "configuration.update"
    effective = getattr(payload, "effective_on", None)
    if effective:
        if effective <= local_day(school.timezone):
            raise HTTPException(422, "Choose a future school date or apply immediately.")
        action = "configuration.schedule"
        updated["rules"] = previous
        updated["pending"] = ScheduledRules(
            effective_on=effective, zone=school.timezone, rules=payload.rules).model_dump(mode="json")
        details.update(effective_on=effective.isoformat(), zone=school.timezone)
    school.settings_json = {**(school.settings_json or {}), KEY: updated}
    record(db, school.id, context.user_id, action, details)
    result = configuration(school)
    db.commit()
    return result
