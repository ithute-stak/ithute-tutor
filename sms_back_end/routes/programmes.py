"""School-defined programme catalogue, course cohorts and subject approvals."""
import json
from datetime import date
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from database.session import get_db
from database.multi_tenant_school_management.models import (
    Class, Grade, Person, SchoolClass, SchoolGradeSubject, Student, StudentEnrollment, Subject,
)
from database.multi_tenant_school_management.models.academic_core import AcademicYear
from database.multi_tenant_school_management.models.academic_core import Assessment
from database.multi_tenant_school_management.models.tutor_completion import Assignment, AssignmentSubmission
from database.multi_tenant_school_management.models.tutor_assessment import QuizAttempt
from routes.workspace_access import lock_admins, record
from utils.school_context import SchoolContext, require_school_roles

router = APIRouter(prefix="/programmes", tags=["Subject registration"])
manage = require_school_roles("school_admin", "principal", "vice_principal")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Unit(Strict):
    subject: UUID
    core: bool
    credits: int = Field(ge=0, le=100000)


class Change(Strict):
    school_id: UUID
    revision: int = Field(ge=0)


class Course(Change):
    id: UUID | None = None
    programme: str = Field(min_length=1, max_length=120)
    name: str = Field(min_length=1, max_length=120)
    level: str = Field(default="", max_length=100)
    department: str = Field(default="", max_length=120)
    cohort: str = Field(default="", max_length=100)
    year: UUID
    grade: UUID
    start: date
    end: date
    capacity: int | None = Field(default=None, gt=0)
    min_credits: int = Field(ge=0)
    max_credits: int | None = Field(default=None, ge=0)
    min_choices: int = Field(ge=0)
    max_choices: int | None = Field(default=None, ge=0)
    units: list[Unit] = Field(min_length=1, max_length=300)
    closed: bool = False

    @model_validator(mode="after")
    def bounds(self):
        if len({u.subject for u in self.units}) != len(self.units):
            raise ValueError("Repeated subject")
        optional = sorted(u.credits for u in self.units if not u.core)
        base = sum(u.credits for u in self.units if u.core)
        high = len(optional) if self.max_choices is None else self.max_choices
        low = max(self.min_choices, int(len(optional) == len(self.units)))
        if not low <= high <= len(optional):
            raise ValueError("Check elective limits")
        if self.max_credits is not None and self.max_credits < max(self.min_credits, base + sum(optional[:low])):
            raise ValueError("Check maximum credits")
        if base + sum(sorted(optional, reverse=True)[:high]) < self.min_credits:
            raise ValueError("Minimum credits exceed the available load")
        return self


class Approval(Change):
    placement: UUID
    course: UUID | None
    course_revision: int
    electives: list[UUID] = Field(max_length=300)


def catalog(db, sid):
    return {r.id: Course.model_validate(r.data) for r in db.execute(text(
        "SELECT id,data FROM course_offerings WHERE school_id=:sid"), dict(sid=sid))}


def available(db, sid):
    return db.query(SchoolGradeSubject.grade_id, Grade.name, Subject.id, Subject.name).join(
        Grade, Grade.id == SchoolGradeSubject.grade_id).join(
        Subject, Subject.id == SchoolGradeSubject.subject_id).filter(
        SchoolGradeSubject.school_id == sid).order_by(Grade.name, Subject.name).all()


def placements(db, sid):
    return db.query(StudentEnrollment, Class.grade_id, Class.name, Person.first_name,
                    Person.last_name, Student.admission_number).select_from(StudentEnrollment).join(
        Class, Class.id == StudentEnrollment.class_id).join(SchoolClass, SchoolClass.class_id == Class.id).join(
        Student, Student.id == StudentEnrollment.student_id).join(Person, Person.id == Student.id).join(
        AcademicYear, AcademicYear.id == StudentEnrollment.academic_year_id).filter(
        SchoolClass.school_id == sid, StudentEnrollment.school_id == sid,
        AcademicYear.school_id == sid, AcademicYear.is_closed.is_(False),
        ((StudentEnrollment.status == "active") & StudentEnrollment.is_current.is_(True)) |
        (StudentEnrollment.status == "scheduled"))


def latest(db, sid):
    return {r.placement: r for r in db.execute(text("""SELECT DISTINCT ON (placement)
        placement,course,revision,snapshot FROM subject_registrations WHERE school_id=:sid
        ORDER BY placement,revision DESC"""), dict(sid=sid))}


@router.get("")
def directory(db: Session = Depends(get_db), context: SchoolContext = Depends(manage)):
    sid = context.school_id
    grades = {}
    for grade, label, key, name in available(db, sid):
        grades.setdefault(str(grade), dict(name=label, subjects={}))["subjects"][str(key)] = name
    years = {str(y.id): dict(name=y.name, start=y.start_date, end=y.end_date)
             for y in db.query(AcademicYear).filter_by(school_id=sid, is_closed=False)}
    current = latest(db, sid)
    learners = []
    for e, grade, room, first, last, number in placements(db, sid).order_by(Person.last_name, Person.first_name):
        row = current.get(e.id)
        learners.append(dict(id=e.id, name=f"{first} {last} · {number} · {room}", grade=grade,
                             year=e.academic_year_id, revision=row.revision if row else 0,
                             registration=row.snapshot if row else None))
    return dict(school_id=sid, grades=grades, years=years, courses=list(catalog(db, sid).values()), learners=learners)


def prepare(db, context, change):
    if context.school_id != change.school_id:
        raise HTTPException(403, "School changed")
    lock_admins(db, context.school_id)
    return catalog(db, context.school_id)


def validate_course(db, c):
    year = db.query(AcademicYear).filter_by(school_id=c.school_id, id=c.year, is_closed=False).first()
    if not year or not year.start_date <= c.start <= c.end <= year.end_date:
        raise HTTPException(422, "Choose dates within an open school year.")
    subjects = {key: name for grade, _, key, name in available(db, c.school_id) if grade == c.grade}
    if any(u.subject not in subjects for u in c.units):
        raise HTTPException(422, "Choose subjects offered for this grade.")
    return subjects


def seats(db, sid, key):
    return placements(db, sid).filter(StudentEnrollment.id.in_(
        [pid for pid, r in latest(db, sid).items() if r.course == key])).count()


@router.put("/course")
def save_course(payload: Course, db: Session = Depends(get_db), context: SchoolContext = Depends(manage)):
    courses = prepare(db, context, payload)
    sid = context.school_id
    old = courses.get(payload.id)
    if (payload.id and not old) or payload.revision != (old.revision if old else 0):
        raise HTTPException(409, "Reload the course catalogue.")
    if old and (old.year, old.grade) != (payload.year, payload.grade):
        raise HTTPException(409, "Create a separate offering for another grade or year.")
    validate_course(db, payload)
    def identity(c):
        return (c.programme.casefold(), c.name.casefold(), c.level.casefold(), c.cohort.casefold(), c.year, c.grade)
    if any(identity(c) == identity(payload) and c.id != payload.id for c in courses.values()):
        raise HTTPException(409, "This course already exists for this cohort.")
    if old and payload.capacity and seats(db, sid, old.id) > payload.capacity:
        raise HTTPException(409, "Capacity is below current registrations.")
    c = payload.model_copy(update=dict(id=payload.id or uuid4(), revision=payload.revision + 1))
    db.execute(text("""INSERT INTO course_offerings(school_id,id,revision,data)
        VALUES (:sid,:id,:rev,CAST(:data AS jsonb)) ON CONFLICT (school_id,id)
        DO UPDATE SET data=excluded.data,revision=excluded.revision"""),
        dict(sid=sid, id=c.id, rev=c.revision, data=c.model_dump_json()))
    record(db, sid, context.user_id, "course.save", dict(course=str(c.id), revision=c.revision))
    db.commit()
    return c


@router.post("/approve")
def approve(payload: Approval, db: Session = Depends(get_db), context: SchoolContext = Depends(manage)):
    courses = prepare(db, context, payload)
    sid = context.school_id
    pid = payload.placement
    place = placements(db, sid).filter(StudentEnrollment.id == pid).with_for_update(of=StudentEnrollment).first()
    if not place:
        raise HTTPException(404, "Placement unavailable")
    previous = latest(db, sid).get(pid)
    if payload.revision != (previous.revision if previous else 0):
        raise HTTPException(409, "Registration changed. Reload before approving.")
    snapshot = dict(course=None)
    if payload.course:
        c = courses.get(payload.course)
        if not c or c.closed or c.revision != payload.course_revision:
            raise HTTPException(409, "Course changed or closed. Reload the catalogue.")
        e, grade = place[:2]
        if grade != c.grade or e.academic_year_id != c.year or (e.start_date and e.start_date > c.end) or (e.end_date and e.end_date < c.start):
            raise HTTPException(422, "Course does not match this placement.")
        names = validate_course(db, c)
        choices = set(payload.electives)
        if len(choices) != len(payload.electives) or not choices <= {u.subject for u in c.units if not u.core}:
            raise HTTPException(422, "Choose distinct electives from this course.")
        units = [u for u in c.units if u.core or u.subject in choices]
        total = sum(u.credits for u in units)
        if (not units or len(choices) < c.min_choices or (c.max_choices is not None and len(choices) > c.max_choices)
                or total < c.min_credits or (c.max_credits is not None and total > c.max_credits)):
            raise HTTPException(422, "Check elective count and credit load.")
        if c.capacity and (not previous or previous.course != c.id) and seats(db, sid, c.id) >= c.capacity:
            raise HTTPException(409, "This course is full.")
        retained = [u.subject for u in units]
        pending = db.query(AssignmentSubmission).join(Assignment, Assignment.id == AssignmentSubmission.assignment_id).filter(
            Assignment.school_id == sid, Assignment.class_id == e.class_id, Assignment.subject_id.notin_(retained),
            AssignmentSubmission.school_id == sid, AssignmentSubmission.student_id == e.student_id,
            AssignmentSubmission.status == "submitted").first()
        quiz = db.query(QuizAttempt).join(Assessment, Assessment.id == QuizAttempt.assessment_id).filter(
            Assessment.school_id == sid, Assessment.class_id == e.class_id, Assessment.academic_year_id == c.year,
            Assessment.subject_id.notin_(retained), QuizAttempt.school_id == sid,
            QuizAttempt.student_id == e.student_id, QuizAttempt.status != "graded").first()
        if pending or quiz:
            raise HTTPException(409, "Finish outstanding work before removing a subject.")
        snapshot = dict(course=c.model_dump(mode="json"), credits=total,
                        subjects={str(u.subject): names[u.subject] for u in units})
    elif not previous or not previous.course or payload.electives:
        raise HTTPException(422, "No registration to release.")
    if previous and previous.snapshot == snapshot:
        raise HTTPException(409, "Registration unchanged.")
    db.execute(text("""INSERT INTO subject_registrations(school_id,placement,revision,course,snapshot,actor)
        VALUES (:sid,:pid,:rev,:course,CAST(:data AS jsonb),:actor)"""),
        dict(sid=sid, pid=pid, rev=payload.revision+1, course=payload.course,
             data=json.dumps(snapshot), actor=context.user_id))
    record(db, sid, context.user_id, "subjects.approve", dict(placement=str(pid), revision=payload.revision+1))
    db.commit()
    return snapshot
