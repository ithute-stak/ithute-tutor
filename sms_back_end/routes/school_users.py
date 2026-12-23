"""School administrator directory and local Tutor provisioning."""
from datetime import date
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import func, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database.employee_management.model.employee import Employee
from database.multi_tenant_school_management.models import (
    Person, SchoolMembership, SchoolClass, Student, StudentEnrollment, Teacher, User,
)
from database.multi_tenant_school_management.models.academic_core import TeachingAssignment, AcademicTerm
from database.session import get_db
from routes.register import classes
from routes.service.intake_calendar import years, period, target_year
from routes.service.student_number import StudentAdmissionNumberService as Numbers
from routes.workspace_access import admins, record, lock_admins
from utils.generate_emp_number import generate_employee_number
from utils.school_context import SchoolContext
from utils.school_date import school_today

router = APIRouter(prefix="/workspace/users", tags=["School users"])
ROLES = ("student", "prefect", "teacher", "class_teacher")


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    school_id: UUID


class Registration(Request):
    role: Literal["teacher", "student"]
    first_name: str = Field(min_length=1, max_length=80)
    last_name: str = Field(min_length=1, max_length=80)
    email: EmailStr
    gender: Literal["female", "male", "other"]
    date_of_birth: date
    nationality: str = Field(min_length=1, max_length=80)
    class_id: UUID | None = None
    year_id: UUID | None = None
    send: bool = False


class Invitation(Request):
    email: EmailStr


class Access(Request):
    expected_active: bool
    active: bool
    reason: str = Field(min_length=3, max_length=400)


def check_school(payload, context):
    if payload.school_id != context.school_id:
        raise HTTPException(409, "School changed. Refresh first.")


def member(db, ctx, key):
    link = db.query(SchoolMembership).filter_by(school_id=ctx.school_id, id=key).with_for_update().first()
    if not link or link.role not in ROLES:
        raise HTTPException(404, "School user not found")
    user = db.get(User, link.user_id)
    if user.role == "super_admin" or user.id == ctx.user_id:
        raise HTTPException(403, "Protected account")
    return link, user


def eligible(user, sid):
    return (user.school_id == sid and user.role in ROLES and user.auth_user_id is None
            and user.password is None and user.channel in ("students", "local_school"))


def check_address(db, address, uid=None):
    if address.endswith("@local.tutor.ithute.co.ls") or db.query(User.id).filter(
            func.lower(User.email) == address, User.id != uid).first() or db.scalar(text(
            "SELECT 1 FROM tutor_local_accounts WHERE email=:email"), {"email": address}):
        raise HTTPException(409, "Use a unique personal email. Check existing accounts before registering.")


def create_login(db, uid, address, send):
    db.execute(text("""INSERT INTO tutor_local_accounts(user_id,email,activation_pending,activation_requested)
        VALUES (:uid,:email,:send,CASE WHEN :send THEN now() END)"""),
        dict(uid=uid, email=address, send=send))


@router.get("")
def directory(response: Response, db: Session = Depends(get_db), context: SchoolContext = Depends(admins)):
    sid = context.school_id
    response.headers["Cache-Control"] = "private, no-store"
    options = classes(db, context)
    accounts = {r.user_id: r for r in db.execute(text("""SELECT a.user_id,a.email,
        CASE WHEN NOT a.enabled THEN 'disabled' WHEN a.password_hash IS NOT NULL THEN 'activated'
        WHEN a.activation_pending THEN 'queued' WHEN a.invite_expires>now() THEN 'invited'
        WHEN a.invite_expires IS NOT NULL THEN 'expired' ELSE 'not invited' END AS state
        FROM tutor_local_accounts a JOIN users u ON u.id=a.user_id
        JOIN school_memberships m ON m.user_id=a.user_id
        WHERE m.school_id=:sid AND u.school_id=:sid AND u.channel='local_school'
        AND u.auth_user_id IS NULL AND u.role IN ('teacher','class_teacher','student','prefect')"""), {"sid": sid})}
    placements = {e.student_id: e for e in db.query(StudentEnrollment).filter(
        StudentEnrollment.school_id == sid, StudentEnrollment.is_current.is_(True) |
        (StudentEnrollment.status == "scheduled")).order_by(StudentEnrollment.is_current)}
    people = []
    for m, user, teacher, number in db.query(SchoolMembership, User, Teacher.id, Student.admission_number).join(
            User, User.id == SchoolMembership.user_id).outerjoin(Teacher,
            (Teacher.user_id == User.id) & (Teacher.school_id == sid)).outerjoin(Student, Student.id == User.id).filter(
            SchoolMembership.school_id == sid, SchoolMembership.role.in_(ROLES),
            User.role != "super_admin").order_by(User.username):
        account, place = accounts.get(user.id), placements.get(user.id)
        local = eligible(user, sid)
        address = user.email if local and not user.email.endswith("@local.tutor.ithute.co.ls") else None
        people.append(dict(id=m.id, role=m.role, active=m.is_active, name=user.username,
            email=account.email if account else address, teacher=teacher, number=number,
            state=account.state if account else "not invited" if local else "external",
            placement=None if not place else dict(id=place.id, room=place.class_id, year=place.academic_year_id,
                status=place.status, start=place.start_date)))
    return dict(people=people, rooms=options["rooms"], subjects=options["subjects"],
        years=[dict(id=y.id, name=y.name) for y in years(db, sid)],
        terms=[dict(id=t.id, year=t.academic_year_id, name=t.name) for t in db.query(AcademicTerm).filter_by(
            school_id=sid, is_closed=False).order_by(AcademicTerm.start_date)],
        assignments=[dict(id=a.id, teacher=a.teacher_id, room=a.class_id, subject=a.subject_id,
            year=a.academic_year_id, term=a.term_id, lead=a.is_class_teacher)
            for a in db.query(TeachingAssignment).filter_by(school_id=sid, is_active=True)])


def enrol(db, sid, uid, payload, today):
    if not payload.year_id or not payload.class_id:
        raise HTTPException(422, "Select the academic year and class")
    year = target_year(db, sid, payload.year_id)
    room = db.query(SchoolClass).filter_by(school_id=sid, class_id=payload.class_id).with_for_update().first()
    if not room:
        raise HTTPException(404, "Class not found in this school")
    places = db.query(StudentEnrollment).filter(StudentEnrollment.school_id == sid,
        StudentEnrollment.is_current.is_(True) | (StudentEnrollment.status == "scheduled"))
    if places.join(Person, Person.id == StudentEnrollment.student_id).filter(
            Person.date_of_birth == payload.date_of_birth, func.lower(Person.first_name) == payload.first_name.lower(),
            func.lower(Person.last_name) == payload.last_name.lower()).first():
        raise HTTPException(409, "A matching learner is already enrolled. Check the student register.")
    if places.filter(StudentEnrollment.class_id == room.class_id,
            (StudentEnrollment.academic_year_id == year.id) | StudentEnrollment.academic_year_id.is_(None)
            | (StudentEnrollment.is_current.is_(True) & (year.start_date <= today))).count() >= room.capacity:
        raise HTTPException(409, "This class is full")
    start, term = period(db, sid, year, today)
    current = start <= today
    number = Numbers.generate_admission_number(db, sid, commit=False, admission_year=year.start_date.year)
    Numbers.claim(db, sid, number, admission_year=year.start_date.year)
    db.add(Student(id=uid, admission_number=number, class_id=room.class_id if current else None))
    db.flush()
    db.add(StudentEnrollment(student_id=uid, school_id=sid, class_id=room.class_id, start_date=start,
        academic_year_id=year.id, academic_year=year.name, term_id=term.id if term else None,
        term=term.name if term else None, is_current=current, status="active" if current else "scheduled"))
    return number


@router.post("", status_code=201)
def register(payload: Registration, db: Session = Depends(get_db), context: SchoolContext = Depends(admins)):
    check_school(payload, context)
    sid, address = context.school_id, payload.email.lower()
    today = school_today(db, sid)
    if payload.date_of_birth >= today:
        raise HTTPException(422, "Enter a date of birth in the past")
    lock_admins(db, sid)
    check_address(db, address)
    try:
        user = User(username=f"{payload.first_name} {payload.last_name}", role=payload.role, school_id=sid,
                    channel="local_school", email=f"{payload.role}-{uuid4().hex}@local.tutor.ithute.co.ls")
        db.add(user)
        db.flush()
        link = SchoolMembership(user_id=user.id, school_id=sid, role=payload.role, is_active=True, is_default=True)
        db.add(link)
        db.flush()
        db.add(Person(id=user.id, first_name=payload.first_name, last_name=payload.last_name,
                      nationality=payload.nationality, gender=payload.gender, date_of_birth=payload.date_of_birth))
        db.flush()
        number = None
        if payload.role == "student":
            number = enrol(db, sid, user.id, payload, today)
        else:
            employee = Employee(school_id=sid, employee_number=generate_employee_number(db))
            db.add(employee)
            db.flush()
            db.add(Teacher(user_id=user.id, school_id=sid, employee_id=employee.id))
        create_login(db, user.id, address, payload.send)
        record(db, sid, context.user_id, "user.register", {"role": payload.role, "invite": payload.send}, user.id)
        result = dict(id=link.id, number=number, queued=payload.send)
        db.commit()
        return result
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Account or placement changed. Check existing users.") from exc


@router.post("/{key}/invite")
def invite(key: UUID, payload: Invitation, db: Session = Depends(get_db), context: SchoolContext = Depends(admins)):
    check_school(payload, context)
    link, user = member(db, context, key)
    if not link.is_active or not eligible(user, context.school_id):
        raise HTTPException(409, "Only active school-owned profiles can be invited")
    address = payload.email.lower()
    existing = db.execute(text("SELECT email FROM tutor_local_accounts WHERE user_id=:id FOR UPDATE"),
                          dict(id=user.id)).first()
    if existing:
        if existing.email != address or not db.scalar(text("""UPDATE tutor_local_accounts SET
            activation_pending=true, activation_requested=now(), invite_digest=NULL, invite_expires=NULL
            WHERE user_id=:id AND enabled AND password_hash IS NULL AND
            (activation_requested IS NULL OR activation_requested < now()-interval '1 minute')
            RETURNING true"""), dict(id=user.id)):
            raise HTTPException(409, "Check the account status and email, or wait a minute before resending.")
    else:
        if user.channel != "students" or (not user.email.endswith("@local.tutor.ithute.co.ls")
                                         and user.email.lower() != address):
            raise HTTPException(409, "Check the existing profile email")
        check_address(db, address, user.id)
        user.channel = "local_school"
        try:
            create_login(db, user.id, address, True)
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(409, "Email already in use") from exc
    record(db, context.school_id, context.user_id, "user.invite", {}, user.id)
    db.commit()
    return {"queued": True}


@router.patch("/{key}")
def access(key: UUID, payload: Access, db: Session = Depends(get_db), context: SchoolContext = Depends(admins)):
    check_school(payload, context)
    link, user = member(db, context, key)
    if link.is_active != payload.expected_active or payload.active == link.is_active:
        raise HTTPException(409, "Access changed. Refresh the directory.")
    link.is_active = payload.active
    if not payload.active:
        from routes.workspace_access import revoke_local
        link.is_default = False
        revoke_local(db, context.school_id, user.id)
    record(db, context.school_id, context.user_id, "user.access", payload.model_dump(exclude={"school_id"}), user.id)
    db.commit()
    return {"active": payload.active}
