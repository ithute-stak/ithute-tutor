"""Optional period registers. Never aggregate lesson marks into learner days."""
from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from database.session import get_db
from database.multi_tenant_school_management.models import Person, Student, Teacher, Subject, StudentEnrollment
from database.multi_tenant_school_management.models.academic_core import TeachingAssignment
from routes import learner_leave as leave, register, rooms
from routes.service.school_actions import check_membership_after_lock, lock_school_read
from routes.workspace_access import record
from utils.registration import excluded_placements
from utils.school_context import SchoolContext
from utils.school_policy import check_attendance

router = APIRouter(prefix="/lesson-register", tags=["Lesson attendance"])


class Mark(BaseModel):
    status: Literal["present","absent","late","excused"]
    revision: int = Field(ge=0)


class Roll(leave.Scoped):
    day: date
    room: UUID
    period: UUID
    original: date
    assignment: UUID
    marks: dict[UUID, Mark] = Field(min_length=1)


def sessions(db, ctx, room, day):
    sid=ctx.school_id
    term,year=register.open_period(db,sid,day)
    check_attendance(db,sid,day)
    teacher=None
    if ctx.role in register.TEACHERS:
        teacher=db.query(Teacher).filter_by(school_id=sid,user_id=ctx.user_id).first()
        if not teacher:
            raise HTTPException(403,"No teaching profile.")
    lessons=[]

    def add(period,original,a,start,end):
        if (not a or not a.is_active or a.class_id!=room or a.academic_year_id!=year.id
                or a.term_id not in (None,term.id) or (teacher and teacher.id!=a.teacher_id)):
            return
        lessons.append(dict(period=period,original=original,assignment=a.id,subject_id=a.subject_id,
                            subject=db.get(Subject,a.subject_id).name,starts=start,ends=end))

    for t,a in rooms.periods(db,sid,day):
        add(t.id,day,a,t.start_time,t.end_time)
    for b in rooms.reservations(db,sid,day):
        if b.period:
            a=db.query(TeachingAssignment).filter_by(school_id=sid,id=b.assignment).first()
            add(b.period,b.original,a,b.starts,b.ends)
    return sorted(lessons,key=lambda x:x["starts"])


def sheet(db,ctx,room,day,item):
    sid=ctx.school_id
    people=register.enrolments(db,ctx,room,day).filter_by(is_current=True,status="active").add_columns(
        Person,Student).join(Person,Person.id==StudentEnrollment.student_id).join(
        Student,Student.id==Person.id).order_by(Person.last_name,Person.first_name).all()
    excluded=excluded_placements(db,sid,[e.id for e,_,_ in people],item["subject_id"])
    marks={r.student:r for r in db.execute(text("""SELECT student,status,revision FROM lesson_attendance
        WHERE school_id=:sid AND period=:period AND original=:original AND day=:day AND classroom=:room
        AND assignment=:assignment"""),dict(sid=sid,day=day,room=room,**item))}
    approved=leave.approved(db,sid,day)
    rows=[]
    for e,p,s in people:
        if e.id in excluded:
            continue
        mark=marks.get(s.id)
        rows.append(dict(id=s.id,name=f"{p.first_name} {p.last_name}",number=s.admission_number,
                         revision=mark.revision if mark else 0,on_leave=s.id in approved,
                         status="excused" if s.id in approved else mark.status if mark else None))
    return rows


@router.get("")
def read(room: UUID, day: date, assignment: UUID | None=None, db: Session=Depends(get_db),
         context: SchoolContext=Depends(register.readers), response: Response = None):
    lock_school_read(db, context)
    if response is not None:
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Tutor-User-Id"] = str(context.user_id)
    if not leave.config(db,context.school_id).lessons:
        return None
    return [dict(item,rows=sheet(db,context,room,day,item))
            for item in sessions(db,context,room,day) if assignment is None or item["assignment"]==assignment]


@router.post("")
def save(p: Roll, db: Session=Depends(get_db), context: SchoolContext=Depends(register.readers)):
    leave.begin(db,context,p)
    check_membership_after_lock(db,context)
    sid=p.school_id
    cfg=leave.config(db,sid)
    if not cfg.lessons:
        raise HTTPException(409,"Lesson attendance is disabled.")
    leave.unlocked(cfg,p.day,db,p.room,context,"lesson")
    item=next((i for i in sessions(db,context,p.room,p.day)
               if (i["period"],i["original"],i["assignment"])==(p.period,p.original,p.assignment)),None)
    if not item:
        raise HTTPException(409,"Lesson changed or unavailable.")
    rows={r["id"]:r for r in sheet(db,context,p.room,p.day,item)}
    for student,mark in p.marks.items():
        row=rows.get(student)
        if not row or row["revision"]!=mark.revision or row["on_leave"]:
            raise HTTPException(409,"Register or leave changed. Reload the lesson.")
    for student,mark in p.marks.items():
        args=dict(sid=sid,room=p.room,student=student,day=p.day,actor=context.user_id,**item,**mark.model_dump())
        if not db.execute(text("""INSERT INTO lesson_attendance
            (school_id,period,original,student,day,classroom,assignment,subject,starts,ends,actor,status,revision)
            VALUES (:sid,:period,:original,:student,:day,:room,:assignment,:subject,:starts,:ends,:actor,:status,1)
            ON CONFLICT(school_id,period,original,student) DO UPDATE SET
            status=excluded.status,actor=excluded.actor,updated_at=clock_timestamp(),revision=lesson_attendance.revision+1
            WHERE lesson_attendance.revision=:revision AND lesson_attendance.day=:day
              AND lesson_attendance.classroom=:room AND lesson_attendance.assignment=:assignment"""),args).rowcount:
            raise HTTPException(409,"Lesson changed. Reload before saving.")
    record(db,sid,context.user_id,"attendance.lesson",dict(period=str(p.period),day=str(p.day),
           changes={str(k):[rows[k]["status"],v.status] for k,v in p.marks.items()}))
    db.commit()
    return dict(recorded=len(p.marks))
