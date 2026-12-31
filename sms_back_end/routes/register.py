"""School class lists, placement changes and the daily register."""
from datetime import date, timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database.multi_tenant_school_management.models import (
    Class, Grade, Person, SchoolClass, SchoolGradeSubject, Student, StudentAttendance,
    StudentEnrollment, Subject, Teacher,
)
from database.multi_tenant_school_management.models.academic_core import AcademicTerm, AcademicYear, TeachingAssignment
from database.session import get_db
from routes.service.capacity import reserve_place
from routes.students import EnrollmentCreate, STUDENT_MANAGERS, _open_enrollment
from routes.workspace_access import lock_admins, record
from utils.school_date import school_today
from utils.school_context import SchoolContext
from routes.service.school_actions import check_membership_after_lock, lock_school_read, verified_roles

router = APIRouter(prefix="/workspace/register", tags=["Class register"])
TEACHERS = ("teacher", "class_teacher")
readers = verified_roles("school_admin", "principal", "vice_principal", "registrar", *TEACHERS)


def assigned(db, context, day):
    return db.query(TeachingAssignment.class_id).join(Teacher).join(
        AcademicYear, AcademicYear.id == TeachingAssignment.academic_year_id
    ).outerjoin(AcademicTerm, AcademicTerm.id == TeachingAssignment.term_id).filter(
        TeachingAssignment.school_id == context.school_id, Teacher.school_id == context.school_id,
        Teacher.user_id == context.user_id, TeachingAssignment.is_active.is_(True),
        AcademicYear.start_date <= day, AcademicYear.end_date >= day,
        or_(TeachingAssignment.term_id.is_(None),
            (AcademicTerm.start_date <= day) & (AcademicTerm.end_date >= day))
    )


@router.get("")
def classes(db: Session = Depends(get_db), context: SchoolContext = Depends(readers),
            response: Response = None):
    lock_school_read(db, context)
    if response is not None:
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Tutor-User-Id"] = str(context.user_id)
    sid = context.school_id
    rooms = db.query(Class, SchoolClass, Grade.name).join(
        SchoolClass, SchoolClass.class_id == Class.id
    ).join(Grade, Grade.id == Class.grade_id).filter(SchoolClass.school_id == sid)
    if context.role in TEACHERS:
        rooms = rooms.filter(Class.id.in_(assigned(db, context, school_today(db, context.school_id))))
    teachers = db.query(Teacher, Person).join(Person, Person.id == Teacher.user_id).filter(Teacher.school_id == sid)
    subjects = db.query(SchoolGradeSubject, Subject).join(Subject).filter(SchoolGradeSubject.school_id == sid)
    year = db.query(AcademicYear).filter_by(school_id=sid, is_current=True, is_closed=False).first()
    from routes.learner_leave import config
    return dict(lessons=config(db,sid).lessons, rooms=[dict(id=r.id, link=l.id, name=f"{grade} · {r.name}", capacity=l.capacity,
                            grade=r.grade_id) for r, l, grade in rooms.order_by(Grade.name, Class.name)],
                year=year.id if year else None,
                teachers=[] if context.role in TEACHERS else [
                    dict(id=t.id, name=f"{p.first_name} {p.last_name}") for t, p in teachers],
                subjects=[dict(id=s.id, name=s.name, grade=l.grade_id) for l, s in subjects])


def enrolments(db, context, room, day):
    sid = context.school_id
    if context.role in TEACHERS and not assigned(db, context, day).filter(
        TeachingAssignment.class_id == room
    ).first():
        raise HTTPException(403, "This class is not assigned to you for that day")
    return db.query(StudentEnrollment).filter_by(school_id=sid, class_id=room).filter(
        StudentEnrollment.start_date <= day,
        or_(StudentEnrollment.is_current.is_(True), StudentEnrollment.end_date >= day),
        or_(StudentEnrollment.end_date >= day, StudentEnrollment.end_date.is_(None)),
        # Same-day corrections can leave a zero-duration historical placement.
        or_(StudentEnrollment.is_current.is_(True), StudentEnrollment.status != "completed",
            StudentEnrollment.start_date < StudentEnrollment.end_date)
    )


@router.get("/{room}/access")
def teacher_access(room: UUID, assignment: UUID, day: date, response: Response,
                   db: Session = Depends(get_db), context: SchoolContext = Depends(verified_roles(*TEACHERS))):
    """Confirm the displayed course without returning any learner information."""
    lock_school_read(db, context)
    allowed = assigned(db, context, day).filter(
        TeachingAssignment.id == assignment, TeachingAssignment.class_id == room,
        AcademicYear.school_id == context.school_id, AcademicYear.is_closed.is_(False),
        or_(TeachingAssignment.term_id.is_(None),
            (AcademicTerm.school_id == context.school_id) & AcademicTerm.is_closed.is_(False)),
        db.query(SchoolClass.id).filter_by(school_id=context.school_id, class_id=room).exists(),
    )
    if not allowed.first():
        raise HTTPException(403, "This teaching assignment is unavailable.")
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Tutor-User-Id"] = str(context.user_id)
    return dict(school_id=context.school_id, room=room, assignment=assignment, day=day)


@router.get("/{room}")
def roster(room: UUID, day: date, db: Session = Depends(get_db), context: SchoolContext = Depends(readers),
           response: Response = None):
    from routes.learner_leave import approved,config,exception_allowed
    lock_school_read(db, context)
    if response is not None:
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Tutor-User-Id"] = str(context.user_id)
    correction=exception_allowed(config(db,context.school_id),day,db,room,context)
    leave=approved(db,context.school_id,day)
    rows = enrolments(db, context, room, day).add_columns(Person, Student, StudentAttendance.status).join(
        Person, Person.id == StudentEnrollment.student_id
    ).join(Student, Student.id == Person.id).outerjoin(StudentAttendance, (
        (StudentAttendance.school_id == context.school_id) & (StudentAttendance.student_id == Student.id)
        & (StudentAttendance.attendance_date == day) & (StudentAttendance.classroom_id == room)
    )).order_by(Person.last_name, Person.first_name)
    return [dict(id=s.id, enrollment=e.id, name=f"{p.first_name} {p.last_name}", current=e.is_current,
                 number=s.admission_number, status=status, on_leave=s.id in leave,
                 correctable=bool(correction and status and e.is_current and s.id not in leave)) for e, p, s, status in rows]


class Move(BaseModel):
    destination: UUID
    enrollment: UUID
    expected_day: date | None = None


@router.post("/{room}/move")
def move(room: UUID, payload: Move, db: Session = Depends(get_db),
         context: SchoolContext = Depends(verified_roles(*STUDENT_MANAGERS))):
    sid = context.school_id
    # Match the daily register's lock order. Access and attendance can
    # change while the move is waiting, before the placement is locked.
    lock_admins(db, sid)
    check_membership_after_lock(db, context)
    old = db.query(StudentEnrollment).filter_by(
        school_id=sid, class_id=room, id=payload.enrollment, is_current=True
    ).with_for_update().first()
    today = school_today(db, context.school_id)
    if payload.expected_day is not None and payload.expected_day != today:
        raise HTTPException(409, "The school date changed. Reload the register before moving learners.")
    if not old or payload.destination == room or old.start_date > today:
        raise HTTPException(409, "Choose a current placement and a different class")
    if db.query(StudentAttendance).filter_by(school_id=sid, student_id=old.student_id,
                                              attendance_date=today).first():
        raise HTTPException(409, "Today's attendance was recorded. Move the learner on the next school day.")
    reserve_place(db, sid, payload.destination)
    old.is_current, old.status = False, "completed"
    old.end_date = today - timedelta(days=1) if old.start_date < today else today
    db.flush()
    try:
        _open_enrollment(db, old.student_id, sid, EnrollmentCreate(class_id=payload.destination, start_date=today))
        db.get(Student, old.student_id).class_id = payload.destination
        record(db, sid, context.user_id, "student.move",
               {"from": str(room), "to": str(payload.destination)}, old.student_id)
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    return {"moved": True}


class Roll(BaseModel):
    day: date
    marks: dict[UUID, Literal["present", "absent", "late", "excused"]] = Field(min_length=1)


@router.post("/{room}/attendance")
def mark(room: UUID, payload: Roll, db: Session = Depends(get_db), context: SchoolContext = Depends(readers)):
    from routes import learner_leave as leave
    sid, day = context.school_id, payload.day
    leave.lock_admins(db,sid)
    check_membership_after_lock(db, context)
    leave.unlocked(leave.config(db,sid),day,db,room,context)
    requests=leave.approved(db,sid,day)
    if any(k in requests and v!="excused" for k,v in payload.marks.items()):
        raise HTTPException(409,"Approved leave must be recorded as excused. Reload the register.")
    rows = enrolments(db, context, room, day).filter(
        StudentEnrollment.is_current.is_(True), StudentEnrollment.student_id.in_(payload.marks)
    ).order_by(StudentEnrollment.id).with_for_update().all()
    if {e.student_id for e in rows} != payload.marks.keys():
        raise HTTPException(409, "Class list changed. Reload before saving.")
    if db.query(StudentAttendance).filter_by(school_id=sid, attendance_date=day).filter(
        StudentAttendance.student_id.in_(payload.marks)
    ).first():
        raise HTTPException(409, "Attendance changed. Reload the register.")
    from utils.school_policy import check_attendance
    check_attendance(db, sid, day)
    term, year = open_period(db, sid, day)
    for student, status in payload.marks.items():
        entry=StudentAttendance(school_id=sid, classroom_id=room, student_id=student,
                                 attendance_date=day, status=status, academic_year_id=year.id, term_id=term.id)
        db.add(entry)
        if student in requests:
            leave.link(db,sid,requests[student],entry)
    record(db, sid, context.user_id, "attendance.record", dict(room=str(room), day=str(day), count=len(rows)))
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Attendance changed. Reload the register.") from exc
    return {"recorded": len(rows)}


def open_period(db, sid, day):
    if day > school_today(db, sid):
        raise HTTPException(422, "Cannot record future attendance")
    period = db.query(AcademicTerm, AcademicYear).join(AcademicYear).filter(
        AcademicTerm.school_id == sid, AcademicYear.school_id == sid,
        AcademicTerm.start_date <= day, AcademicTerm.end_date >= day,
        AcademicYear.start_date <= day, AcademicYear.end_date >= day
    ).all()
    if len(period) != 1 or period[0][0].is_closed or period[0][1].is_closed:
        raise HTTPException(409, "Choose a date in one open academic term.")
    return period[0]


class Correction(BaseModel):
    school_id: UUID
    day: date
    student: UUID
    previous: str
    status: Literal["present","absent","late","excused"]


@router.post("/{room}/correct")
def correct(room: UUID, p: Correction, db: Session=Depends(get_db), context: SchoolContext=Depends(readers)):
    from routes import learner_leave as leave
    from utils.school_policy import check_attendance
    leave.begin(db,context,p)
    check_membership_after_lock(db, context)
    sid=context.school_id
    if not leave.exception_allowed(leave.config(db,sid),p.day,db,room,context):
        raise HTTPException(409,"A current daily exception is required.")
    open_period(db,sid,p.day)
    check_attendance(db,sid,p.day)
    if not enrolments(db,context,room,p.day).filter_by(is_current=True,student_id=p.student).with_for_update().first():
        raise HTTPException(409,"Placement changed.")
    entry=db.query(StudentAttendance).filter_by(school_id=sid,classroom_id=room,student_id=p.student,
                                               attendance_date=p.day).with_for_update().first()
    if not entry or entry.status!=p.previous:
        raise HTTPException(409,"Attendance changed. Reload the register.")
    leave.protect(db,sid,entry,context)
    entry.status=p.status
    record(db,sid,context.user_id,"attendance.correction",
           dict(room=str(room),day=str(p.day),previous=p.previous,status=p.status),p.student)
    db.commit()
    return dict(status=p.status)
