"""School-defined programme catalogue, course cohorts and subject approvals."""
import json
from decimal import Decimal
from utils.school_date import school_today
from utils.school_pdf import document
from utils.school_policy import rules_for
from routes.academic_core import summarize_results
from database.multi_tenant_school_management.models import School, FeePlan, SchoolFeeConfiguration, FeeInvoice
from database.multi_tenant_school_management.models.academic_core import AssessmentResult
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


class Policy(Strict):
    self_service: bool = False
    opens: date | None = None
    closes: date | None = None
    prerequisite: UUID | None = None
    pass_mark: Decimal | None = Field(default=None, ge=0, le=100, decimal_places=2)
    minimum: int = Field(default=0, ge=0)
    require_core: bool = False
    plan: UUID | None = None
    fixed: Decimal = Field(default=Decimal(0), ge=0, max_digits=12, decimal_places=2)
    per_credit: Decimal = Field(default=Decimal(0), ge=0, max_digits=12, decimal_places=2)
    due: date | None = None


class Course(Change):
    policy: Policy = Field(default_factory=Policy)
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
    states = activities(db,sid,[x["id"] for x in learners])
    for item in learners:
        item.update(states[item["id"]])
    return dict(plans=plans(db,sid) if can_bill(context) else [], billing=can_bill(context),
                currency=db.get(School,sid).currency, school_id=sid, grades=grades, years=years, courses=list(catalog(db, sid).values()), learners=learners)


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
    check_policy(db, context, payload, old, courses)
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


def evaluate(payload, db, context, requesting=False):
    courses = prepare(db, context, payload)
    sid = context.school_id
    pid = payload.placement
    place = placements(db, sid).filter(StudentEnrollment.id == pid).with_for_update(of=StudentEnrollment).first()
    if not place:
        raise HTTPException(404, "Placement unavailable")
    if requesting and place[0].student_id != context.user_id:
        raise HTTPException(404, "Placement unavailable")
    if activity(db, sid, pid)["award"]:
        raise HTTPException(409, "This placement has a final credit decision.")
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
        if requesting and not accepting(c, school_today(db, sid)):
            raise HTTPException(409, "Self-registration is closed.")
        if not eligible(db, sid, e.student_id, c):
            raise HTTPException(409, "Complete the prerequisite course first.")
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
        if c.policy.pass_mark is not None and total < c.policy.minimum:
            raise HTTPException(422, "Select enough credits for completion.")
        if c.policy.plan:
            charge = c.policy.fixed + total*c.policy.per_credit
            if charge > Decimal("9999999999.99"):
                raise HTTPException(422, "Registration charge exceeds invoice limits.")
            snapshot["charge"] = str(charge)
            snapshot["currency"] = db.get(School,sid).currency
    elif requesting or not previous or not previous.course or payload.electives:
        raise HTTPException(422, "No registration to release.")
    if previous and previous.snapshot == snapshot:
        raise HTTPException(409, "Registration unchanged.")
    if activity(db,sid,pid)["invoice"]:
        if not payload.course or previous.course != payload.course or previous.snapshot.get("charge") != snapshot.get("charge") or previous.snapshot["course"]["revision"] != payload.course_revision:
            raise HTTPException(409, "An invoice is already posted. Only same-price selections within this offering are allowed.")
    return snapshot


@router.post("/approve")
def approve(payload: Approval, db: Session = Depends(get_db), context: SchoolContext = Depends(manage)):
    snapshot = evaluate(payload, db, context)
    return register(db, context, payload, snapshot, "superseded")


def register(db, context, payload, snapshot, status, *, commit=True):
    sid, pid = context.school_id, payload.placement
    db.execute(text("""UPDATE course_requests SET status=:status WHERE school_id=:sid AND placement=:pid
                       AND status='pending'"""), dict(sid=sid, pid=pid, status=status))
    db.execute(text("""INSERT INTO subject_registrations(school_id,placement,revision,course,snapshot,actor)
        VALUES (:sid,:pid,:rev,:course,CAST(:data AS jsonb),:actor)"""),
        dict(sid=sid, pid=pid, rev=payload.revision+1, course=payload.course,
             data=json.dumps(snapshot), actor=context.user_id))
    record(db, sid, context.user_id, "subjects.approve", dict(placement=str(pid), revision=payload.revision+1))
    if commit:
        db.commit()
    return snapshot


learners_only = require_school_roles("student", "prefect")


def can_bill(ctx):
    return ctx.role == "school_admin" or ctx.is_platform_admin


def plans(db, sid):
    return [dict(id=p.id, grade=p.grade_id, name=p.name) for p in db.query(FeePlan).join(
        SchoolFeeConfiguration, SchoolFeeConfiguration.id == FeePlan.feeConfig_id
    ).filter(SchoolFeeConfiguration.school_id == sid)]


def check_policy(db, ctx, c, old, courses):
    p = c.policy
    if p.opens and p.closes and p.closes < p.opens:
        raise HTTPException(422, "Registration closes before it opens.")
    seen = {c.id}
    key = p.prerequisite
    while key:
        if key in seen or key not in courses or courses[key].policy.pass_mark is None:
            raise HTTPException(422, "Choose an assessed prerequisite without a cycle.")
        seen.add(key)
        key = courses[key].policy.prerequisite
    if old and p.pass_mark is None and any(x.policy.prerequisite == c.id for x in courses.values()):
        raise HTTPException(409, "Another course requires this credit decision.")
    if p.pass_mark is not None and p.minimum == 0 and not (p.require_core and any(u.core for u in c.units)):
        raise HTTPException(422, "Require positive earned credits or passing compulsory subjects for a credit decision.")
    core = sum(u.credits for u in c.units if u.core)
    optional = sorted((u.credits for u in c.units if not u.core), reverse=True)
    if p.pass_mark is not None and (p.minimum > core + sum(optional[:c.max_choices]) or
            (c.max_credits is not None and p.minimum > c.max_credits)):
        raise HTTPException(422, "Completion requires more credits than this course permits.")
    if (p.plan or (old and old.policy.plan)) and not can_bill(ctx):
        raise HTTPException(403, "A school administrator must edit a billed offering.")
    if not p.plan and (p.fixed or p.per_credit or p.due):
        raise HTTPException(422, "Select a fee plan or clear all charges.")
    if p.plan:
        if not p.due or not (p.fixed or p.per_credit) or not any(
                x["id"] == p.plan and x["grade"] == c.grade for x in plans(db, ctx.school_id)):
            raise HTTPException(422, "Choose a matching school fee plan, a positive rate and a due date.")


def eligible(db, sid, student, course):
    key = course.policy.prerequisite
    if not key:
        return True
    return bool(db.scalar(text("""SELECT 1 FROM course_awards a
        JOIN student_enrollments e ON e.id=a.placement AND e.school_id=a.school_id
        JOIN subject_registrations r ON r.school_id=a.school_id AND r.placement=a.placement AND r.revision=a.revision
        WHERE a.school_id=:sid AND e.student_id=:student AND r.course=:key
        AND (a.data->>'passed')::boolean LIMIT 1"""), dict(sid=sid,student=student,key=key)))


def accepting(c, today):
    p = c.policy
    return p.self_service and not c.closed and (not p.opens or today >= p.opens) and (not p.closes or today <= p.closes)


def activities(db, sid, ids):
    if not ids:
        return {}
    return {r.placement: dict(request=r.request, award=r.award, invoice=r.number) for r in db.execute(text("""
        SELECT e.id AS placement,a.data AS award,i.invoice_number AS number,
        (SELECT jsonb_build_object('id',q.id,'status',q.status,'data',q.data) FROM course_requests q
         WHERE q.school_id=e.school_id AND q.placement=e.id ORDER BY q.created_at DESC LIMIT 1) AS request
        FROM student_enrollments e
        LEFT JOIN course_awards a ON a.placement=e.id AND a.school_id=e.school_id
        LEFT JOIN course_bills b ON b.placement=e.id AND b.school_id=e.school_id
        LEFT JOIN fee_invoices i ON i.id=b.invoice AND i.school_id=e.school_id
        WHERE e.school_id=:sid AND e.id=ANY(:ids)"""), dict(sid=sid,ids=ids))}


def activity(db, sid, pid):
    return activities(db, sid, [pid])[pid]


@router.get("/mine")
def mine(db: Session = Depends(get_db), context: SchoolContext = Depends(learners_only)):
    sid, uid = context.school_id, context.user_id
    today = school_today(db, sid)
    courses = catalog(db, sid)
    result = []
    for e, grade, room, *_ in placements(db, sid).filter(StudentEnrollment.student_id == uid):
        current = db.execute(text("""SELECT revision,snapshot FROM subject_registrations
            WHERE school_id=:sid AND placement=:pid ORDER BY revision DESC LIMIT 1"""),
            dict(sid=sid,pid=e.id)).first()
        state = activity(db,sid,e.id)
        names = {str(k):name for g,_,k,name in available(db,sid) if g == grade}
        options = []
        for c in courses.values():
            if state["award"] or c.grade != grade or c.year != e.academic_year_id or not accepting(c,today):
                continue
            if not eligible(db,sid,uid,c) or any(str(u.subject) not in names for u in c.units):
                continue
            data = c.model_dump(mode="json")
            data["policy"].pop("plan")
            options.append(data)
        snap = current.snapshot if current else {}
        result.append(dict(id=e.id,room=room,year=db.get(AcademicYear,e.academic_year_id).name,
                           revision=current.revision if current else 0,subjects=names,options=options,
                           registered=snap.get("subjects",{}), **state))
    return dict(places=result, currency=db.get(School,sid).currency, awards=history(db,sid,uid))


@router.post("/request")
def request_course(payload: Approval, db: Session = Depends(get_db), context: SchoolContext = Depends(learners_only)):
    snap = evaluate(payload, db, context, True)
    sid, pid = context.school_id, payload.placement
    state = activity(db,sid,pid)["request"]
    if state and state["status"] == "pending":
        raise HTTPException(409, "Withdraw your pending request before changing it.")
    key = uuid4()
    data = dict(selection=payload.model_dump(mode="json"), subjects=snap["subjects"],
                name=snap["course"]["name"], credits=snap["credits"], charge=snap.get("charge"))
    db.execute(text("""INSERT INTO course_requests(school_id,id,placement,course,data)
        VALUES (:sid,:id,:pid,:course,CAST(:data AS jsonb))"""),
        dict(sid=sid,id=key,pid=pid,course=payload.course,data=json.dumps(data)))
    record(db,sid,context.user_id,"course.request",dict(id=str(key)))
    db.commit()
    return dict(id=key)


class Decision(Strict):
    school_id: UUID
    id: UUID


def pending(db, context, payload):
    prepare(db, context, payload)
    row = db.execute(text("""SELECT q.data,e.student_id FROM course_requests q
        JOIN student_enrollments e ON e.school_id=q.school_id AND e.id=q.placement
        WHERE q.school_id=:sid AND q.id=:key AND q.status='pending' FOR UPDATE OF q"""),
        dict(sid=context.school_id,key=payload.id)).first()
    if not row:
        raise HTTPException(409,"Request no longer available.")
    return row


def resolve(db, ctx, payload, status):
    db.execute(text("UPDATE course_requests SET status=:status WHERE school_id=:sid AND id=:key"),
               dict(sid=ctx.school_id,key=payload.id,status=status))
    record(db,ctx.school_id,ctx.user_id,"course."+status,dict(id=str(payload.id)))
    db.commit()
    return dict(status=status)


@router.post("/withdraw")
def withdraw(payload: Decision, db: Session = Depends(get_db), context: SchoolContext = Depends(learners_only)):
    if pending(db,context,payload).student_id != context.user_id:
        raise HTTPException(404,"Request unavailable")
    return resolve(db,context,payload,"withdrawn")


@router.post("/review")
def review(payload: Decision, accept: bool, db: Session = Depends(get_db), context: SchoolContext = Depends(manage)):
    row = pending(db,context,payload)
    if not accept:
        return resolve(db,context,payload,"declined")
    choice = Approval.model_validate(row.data["selection"])
    snap = evaluate(choice,db,context)
    record(db,context.school_id,context.user_id,"course.accepted",dict(id=str(payload.id)))
    return register(db,context,choice,snap,"approved")


class Action(Change):
    placement: UUID


def registration(db, ctx, payload):
    prepare(db,ctx,payload)
    sid = ctx.school_id
    e = db.query(StudentEnrollment).filter_by(school_id=sid,id=payload.placement).with_for_update().first()
    current = latest(db,sid).get(payload.placement)
    if not e or not current or not current.course or current.revision != payload.revision:
        raise HTTPException(409,"Registration changed. Refresh before continuing.")
    course = Course.model_validate(current.snapshot["course"])
    if e.academic_year_id != course.year or not e.class_id or db.get(Class,e.class_id).grade_id != course.grade:
        raise HTTPException(409, "Placement has changed. Review the course before proceeding.")
    return e, course, current.snapshot


def calculate(db, ctx, payload):
    e,c,snap = registration(db,ctx,payload)
    sid = ctx.school_id
    p = c.policy
    if p.pass_mark is None or e.status not in {"active", "completed", "graduated"}:
        raise HTTPException(409,"Credit assessment is unavailable.")
    state = activity(db,sid,e.id)
    if state["award"] or (state["request"] and state["request"]["status"] == "pending"):
        raise HTTPException(409,"Check the existing decision or pending request.")
    units = {u.subject:u for u in c.units if str(u.subject) in snap["subjects"]}
    exams = db.query(Assessment).filter_by(school_id=sid,class_id=e.class_id,academic_year_id=c.year).filter(
        Assessment.subject_id.in_(list(units))).with_for_update().all()
    if not exams or any(not x.is_locked or not x.is_published for x in exams):
        raise HTTPException(409,"Publish and lock all assessments for these subjects first.")
    rows = db.query(AssessmentResult,Assessment,Subject).join(
        Assessment,Assessment.id==AssessmentResult.assessment_id).join(Subject,Subject.id==Assessment.subject_id).filter(
        AssessmentResult.school_id==sid,AssessmentResult.student_id==e.student_id,
        Assessment.id.in_([x.id for x in exams])).all()
    if len(rows) != len(exams):
        raise HTTPException(409,"Complete the learner’s marks first.")
    scores = summarize_results(rows,[],rules_for(db,sid).for_grade(c.grade))[0]
    if len(scores)!=len(units) or any(x["percentage"] is None for x in scores):
        raise HTTPException(409,"Every registered subject needs a weighted published result.")
    lines = []
    for x in sorted(scores,key=lambda item:item["subject_id"]):
        unit = units[UUID(x["subject_id"])]
        passed = Decimal(str(x["percentage"])) >= p.pass_mark
        lines.append(dict(name=snap["subjects"][x["subject_id"]],score=x["percentage"],passed=passed,
                          credits=unit.credits, earned=unit.credits if passed else 0,core=unit.core))
    earned = sum(x["earned"] for x in lines)
    passed = earned >= p.minimum and all(x["passed"] for x in lines if p.require_core and x["core"])
    return dict(programme=c.programme,name=c.name,level=c.level,year=db.get(AcademicYear,c.year).name,
                attempted=snap["credits"],earned=earned,passed=passed,subjects=lines,minimum=p.minimum,
                pass_mark=str(p.pass_mark),require_core=p.require_core)


@router.post("/preview")
def preview(payload: Action, db: Session = Depends(get_db), context: SchoolContext = Depends(manage)):
    return calculate(db,context,payload)


class Final(Action):
    preview: dict


@router.post("/award")
def award(payload: Final, db: Session = Depends(get_db), context: SchoolContext = Depends(manage)):
    result = calculate(db,context,payload)
    if result != payload.preview:
        raise HTTPException(409,"Marks changed. Preview again.")
    db.execute(text("""INSERT INTO course_awards(school_id,placement,revision,actor,data)
        VALUES (:sid,:pid,:rev,:actor,CAST(:data AS jsonb))"""),
        dict(sid=context.school_id,pid=payload.placement,rev=payload.revision,actor=context.user_id,
             data=json.dumps(result)))
    record(db,context.school_id,context.user_id,"course.award",dict(placement=str(payload.placement)))
    db.commit()
    return result


def history(db,sid,uid):
    return list(db.scalars(text("""SELECT a.data FROM course_awards a JOIN student_enrollments e
        ON e.school_id=a.school_id AND e.id=a.placement WHERE a.school_id=:sid AND e.student_id=:uid
        ORDER BY a.created_at,a.placement"""),dict(sid=sid,uid=uid)))


@router.get("/transcript")
def transcript(placement: UUID | None = None, db: Session = Depends(get_db),
               context: SchoolContext = Depends(require_school_roles("student","prefect","school_admin","principal","vice_principal"))):
    sid,uid = context.school_id,context.user_id
    if placement:
        manage(context)
        place = db.query(StudentEnrollment).filter_by(school_id=sid,id=placement).first()
        if not place:
            raise HTTPException(404,"Unknown placement")
        uid = place.student_id
    awards = history(db,sid,uid)
    if not awards:
        raise HTTPException(404,"No published credits yet.")
    person = db.get(Person,uid)
    lines = []
    for a in awards:
        lines.append((" · ".join(filter(None,[a["year"],a["programme"],a["name"],a["level"]])),
                      "Passed" if a["passed"] else "Not passed"))
        lines.extend((x["name"],f'{x["score"]}%   {x["earned"]}/{x["credits"]} credits') for x in a["subjects"])
        lines.append(("Course credits",f'{a["earned"]}/{a["attempted"]}'))
    lines.append(("Total credits earned",sum(a["earned"] for a in awards)))
    return document(db.get(School,sid),"Credit transcript",
                    f"{person.first_name} {person.last_name} · {db.get(Student,uid).admission_number}",
                    lines,"credit-transcript")


@router.post("/invoice")
def invoice(payload: Action, db: Session = Depends(get_db), context: SchoolContext = Depends(require_school_roles("school_admin"))):
    e,c,snap = registration(db,context,payload)
    sid = context.school_id
    issued = activity(db,sid,e.id)["invoice"]
    if issued:
        return dict(number=issued)
    if not c.policy.plan or not snap.get("charge") or Decimal(snap["charge"])<=0:
        raise HTTPException(409,"No billable registration.")
    if e.status not in {"active","scheduled"} or e.academic_year_id != c.year or db.get(School,sid).currency != snap["currency"]:
        raise HTTPException(409,"Review the placement and school currency.")
    if not any(x["id"]==c.policy.plan and x["grade"]==c.grade for x in plans(db,sid)):
        raise HTTPException(409,"Review the fee plan.")
    if db.query(FeeInvoice).filter_by(school_id=sid,student_id=e.student_id,fee_plan_id=c.policy.plan).filter(
            FeeInvoice.period_start <= c.end, FeeInvoice.period_end >= c.start).first():
        raise HTTPException(409,"Another invoice overlaps this fee plan and period.")
    amount = Decimal(snap["charge"])
    number = "INV-"+uuid4().hex[:16]
    item = FeeInvoice(school_id=sid,student_id=e.student_id,fee_plan_id=c.policy.plan,invoice_number=number,
                      amount_due=amount,balance=amount,amount_paid=0,period_start=c.start,period_end=c.end,
                      due_date=c.policy.due,academic_year=db.get(AcademicYear,c.year).name,status="unpaid",
                      description=f"{c.programme} · {c.name} · {snap['credits']} credits")
    db.add(item)
    db.flush()
    db.execute(text("""INSERT INTO course_bills(school_id,placement,revision,actor,invoice)
        VALUES (:sid,:pid,:rev,:actor,:invoice)"""),dict(sid=sid,pid=e.id,rev=payload.revision,
        actor=context.user_id,invoice=item.id))
    record(db,sid,context.user_id,"course.invoice",dict(number=number))
    db.commit()
    return dict(number=number)
