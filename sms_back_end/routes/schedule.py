"""One-off lessons and linked reservations use the existing school scheduling lock."""
from datetime import date, time, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from database.session import get_db
from database.multi_tenant_school_management.models import (
    School, Teacher, Subject, ParentStudent, StudentEnrollment, Class, Grade,
)
from database.multi_tenant_school_management.models.academic_core import (
    TimetableEntry, AcademicTerm, TeachingAssignment, Assessment,
)
from database.multi_tenant_school_management.models.tutor_completion import AdmissionApplication
from routes import rooms
from utils.registration import selected
from utils.school_context import SchoolContext, require_school_roles
from utils.school_date import school_today

router = APIRouter(prefix="/rooms", tags=["Dated schedules"])


class Rules(BaseModel):
    model_config = ConfigDict(extra="forbid")
    school_id: UUID
    revision: int = Field(ge=0)
    opens: time | None = None
    closes: time | None = None
    closed_days: set[int] = Field(default_factory=set)
    confirmed_interviews: bool = False
    show_assessments: bool = False
    show_bookings: bool = False

    @model_validator(mode="after")
    def valid(self):
        if any(t and t.tzinfo for t in (self.opens,self.closes)) or (
                self.opens and self.closes and self.opens>=self.closes):
            raise ValueError("Choose local opening and closing times in order.")
        if not self.closed_days <= set(range(1,8)):
            raise ValueError("Invalid weekday.")
        return self


def rules(db,sid):
    data=db.scalar(text("SELECT data FROM schedule_rules WHERE school_id=:sid"),dict(sid=sid))
    return Rules.model_validate(data) if data else Rules(school_id=sid,revision=0)


@router.put("/rules")
def configure(p: Rules, db: Session=Depends(get_db), context: SchoolContext=Depends(rooms.manage)):
    rooms.begin(db,context,p)
    if rules(db,p.school_id).revision!=p.revision:
        raise HTTPException(409,"Rules changed. Refresh the calendar.")
    changed=p.model_copy(update={"revision":p.revision+1})
    db.execute(text("""INSERT INTO schedule_rules VALUES (:sid,CAST(:data AS jsonb))
        ON CONFLICT(school_id) DO UPDATE SET data=excluded.data"""),dict(sid=p.school_id,data=changed.model_dump_json()))
    return rooms.commit(db,context,"schedule.configure",p.school_id)


def hours(config,weekday,start,end):
    if (weekday in config.closed_days or (config.opens and start<config.opens) or
            (config.closes and end>config.closes)):
        raise HTTPException(409,"Outside this school’s scheduling hours.")


def meetings(db,sid,first,last):
    zone=ZoneInfo(db.get(School,sid).timezone or "Africa/Maseru")
    for (data,) in db.query(AdmissionApplication.intake).filter(
            AdmissionApplication.school_id==sid,
            AdmissionApplication.status.in_(["submitted","under_review","waitlisted"]),
            AdmissionApplication.intake["interview"].as_string().isnot(None)):
        item=data["interview"]
        start=datetime.fromisoformat(item["start"]).astimezone(zone)
        end=datetime.fromisoformat(item["end"]).astimezone(zone)
        for day in sorted({start.date(),end.date()}):
            if first<=day<=last:
                a=start.time() if start.date()==day else time.min
                b=end.time() if end.date()==day else time.max
                if a<b:
                    yield dict(day=day,starts=a,ends=b,room=item["venue"],panel=item["panel"])


def check_interviews(db,sid,first,last,weekday,start,end,name,assignment):
    actor=None
    if assignment:
        actor=db.query(Teacher.user_id).filter_by(school_id=sid,id=assignment.teacher_id).scalar()
    for m in meetings(db,sid,first,last):
        if m["day"].isoweekday()==weekday and start<m["ends"] and end>m["starts"] and (
                rooms.key(name)==rooms.key(m["room"]) or (actor and str(actor) in m["panel"])):
            raise HTTPException(409,"Room or teacher reserved for an interview.")


def check_venue(db,sid,p,end):
    cfg=rules(db,sid)
    room=next((r for r in rooms.rooms(db,sid) if r.label_key==rooms.key(p.venue)),None)
    if cfg.confirmed_interviews and not room:
        raise HTTPException(422,"Choose a confirmed school room.")
    if room and room.capacity and len(p.panel)+1>room.capacity:
        raise HTTPException(422,"The interview panel and applicant exceed room capacity.")
    day=p.start.date()
    if day!=end.date() or end.time()<=p.start.time():
        raise HTTPException(422,"Choose interview times within one school day.")
    start,finish=p.start.time(),end.time()
    hours(cfg,day.isoweekday(),start,finish)
    if rooms.holiday(db,sid,day):
        raise HTTPException(409,"Choose a date outside school holidays.")
    teachers={k for k, in db.query(Teacher.id).filter(Teacher.school_id==sid,Teacher.user_id.in_(p.panel))}
    for entry,link in rooms.periods(db,sid,day).filter(TimetableEntry.start_time<finish,TimetableEntry.end_time>start):
        if rooms.key(entry.room)==rooms.key(p.venue) or link.teacher_id in teachers:
            raise HTTPException(409,"A weekly lesson conflicts with this interview.")
    rooms.conflicts(db,sid,start,finish,p.venue,None,day,day,day.isoweekday())
    if any(k in teachers for k, in db.execute(text("""SELECT teacher FROM room_bookings
        WHERE school_id=:sid AND day=:day AND starts<:finish AND ends>:start"""),
        dict(sid=sid,day=day,start=start,finish=finish))):
        raise HTTPException(409,"An interviewer is already booked.")


class Occurrence(BaseModel):
    model_config=ConfigDict(extra="forbid")
    school_id: UUID
    period: UUID
    original: date


def lesson(db,sid,period,day):
    if db.scalar(text("""SELECT 1 FROM lesson_attendance WHERE school_id=:sid AND period=:period
                       AND original=:day"""),dict(sid=sid,period=period,day=day)):
        raise HTTPException(409,"A recorded lesson cannot be rescheduled or skipped.")
    row=db.query(TimetableEntry,AcademicTerm).join(AcademicTerm,AcademicTerm.id==TimetableEntry.term_id).filter(
        TimetableEntry.school_id==sid,TimetableEntry.id==period,AcademicTerm.school_id==sid,
        AcademicTerm.is_closed.is_(False),AcademicTerm.start_date<=day,AcademicTerm.end_date>=day,
        TimetableEntry.day_of_week==day.isoweekday()).first()
    if not row:
        raise HTTPException(409,"Choose a lesson in an open term.")
    return row


@router.post("/skip")
def skip(p: Occurrence, db: Session=Depends(get_db), context: SchoolContext=Depends(rooms.manage)):
    rooms.begin(db,context,p)
    lesson(db,p.school_id,p.period,p.original)
    if not db.execute(text("""INSERT INTO lesson_changes(school_id,period,original)
        VALUES (:school_id,:period,:original) ON CONFLICT DO NOTHING"""),p.model_dump()).rowcount:
        raise HTTPException(409,"This lesson already changed.")
    return rooms.commit(db,context,"lesson.skip",p.period)


@router.post("/restore")
def restore(p: Occurrence, db: Session=Depends(get_db), context: SchoolContext=Depends(rooms.manage)):
    rooms.begin(db,context,p)
    sid,day=p.school_id,p.original
    entry,_=lesson(db,sid,p.period,day)
    rooms.conflicts(db,sid,entry.start_time,entry.end_time,entry.room,entry.teaching_assignment,
                    day,day,day.isoweekday())
    check_interviews(db,sid,day,day,day.isoweekday(),entry.start_time,entry.end_time,entry.room,
                     entry.teaching_assignment)
    if not db.execute(text("""DELETE FROM lesson_changes WHERE school_id=:school_id AND period=:period
        AND original=:original AND booking IS NULL"""),p.model_dump()).rowcount:
        raise HTTPException(409,"Only a skipped lesson can be restored.")
    return rooms.commit(db,context,"lesson.restore",p.period)


def validate_link(db,p,assignment):
    sid=p.school_id
    old=db.execute(text("""SELECT b.assessment,c.period,c.original FROM room_bookings b
        LEFT JOIN lesson_changes c ON c.school_id=b.school_id AND c.booking=b.id
        WHERE b.school_id=:sid AND b.id=:id"""),dict(sid=sid,id=p.id)).first() if p.id else None
    if old and tuple(old)!=(p.assessment,p.period,p.original):
        raise HTTPException(409,"Reservation link changed. Refresh first.")
    if bool(p.period)!=bool(p.original) or (p.period and p.assessment):
        raise HTTPException(422,"Choose one valid lesson or assessment.")
    if p.period:
        entry,term=lesson(db,sid,p.period,p.original)
        if entry.teaching_assignment_id!=p.assignment or not term.start_date<=p.day<=term.end_date:
            raise HTTPException(422,"Keep the original class, teacher and term.")
        if not old and db.scalar(text("""SELECT 1 FROM lesson_changes WHERE school_id=:school_id
                AND period=:period AND original=:original"""),p.model_dump()):
            raise HTTPException(409,"Lesson already changed.")
    if p.assessment:
        exam=db.query(Assessment).filter_by(school_id=sid,id=p.assessment).first()
        if (not exam or not assignment or exam.assessment_date!=p.day or exam.is_locked or
                exam.class_id!=assignment.class_id or exam.subject_id!=assignment.subject_id or
                exam.academic_year_id!=assignment.academic_year_id or
                assignment.term_id not in (None,exam.term_id) or exam.teacher_id not in (None,assignment.teacher_id)
                or not db.query(AcademicTerm).filter_by(id=exam.term_id,school_id=sid,is_closed=False).first()):
            raise HTTPException(422,"Choose a matching assignment on the assessment date.")
        existing=db.scalar(text("SELECT id FROM room_bookings WHERE school_id=:school_id AND assessment=:assessment"),p.model_dump())
        if existing and existing!=p.id:
            raise HTTPException(409,"Assessment already reserved.")


@router.get("/daily")
def daily(day: date | None=None, student: UUID | None=None, db: Session=Depends(get_db),
          context: SchoolContext=Depends(require_school_roles("student","prefect","guardian","parent","teacher","class_teacher"))):
    sid,uid=context.school_id,context.user_id
    day=day or school_today(db,sid)
    teacher=None
    placement=None
    allowed=None
    if context.role in {"teacher","class_teacher"}:
        teacher=db.query(Teacher).filter_by(school_id=sid,user_id=uid).first()
        if not teacher:
            raise HTTPException(403,"No teaching profile.")
    else:
        if context.role in {"student","prefect"}:
            student=uid
        elif not student or not db.query(ParentStudent).filter_by(school_id=sid,student_id=student,parent_id=uid).first():
            raise HTTPException(403,"Choose a linked learner.")
        placement=db.query(StudentEnrollment).filter_by(school_id=sid,student_id=student,status="active",is_current=True).first()
        if not placement:
            raise HTTPException(403,"An active placement is required.")
        allowed=selected(db,placement)
    cfg=rules(db,sid)
    closed=rooms.holiday(db,sid,day)
    events=[]

    def add(a,start,end,name,kind):
        if not a or not a.is_active:
            return
        if teacher:
            if a.teacher_id!=teacher.id:
                return
        elif (a.class_id!=placement.class_id or (placement.academic_year_id and a.academic_year_id!=placement.academic_year_id)
              or (allowed is not None and a.subject_id not in allowed)
              or (placement.start_date and day<placement.start_date) or (placement.end_date and day>placement.end_date)):
            return
        classroom=db.get(Class,a.class_id)
        events.append(dict(starts=start,ends=end,room=name,kind=kind,subject=db.get(Subject,a.subject_id).name,
                           classroom=classroom.name,grade=db.get(Grade,classroom.grade_id).name))

    if not closed:
        for t,a in rooms.periods(db,sid,day):
            add(a,t.start_time,t.end_time,t.room,"Lesson")
    names={r.id:r.name for r in rooms.rooms(db,sid)}
    for b in rooms.reservations(db,sid,day):
        if not b.assignment:
            continue
        if b.assessment and not cfg.show_assessments:
            continue
        if not b.assessment and not b.period and not cfg.show_bookings:
            continue
        assignment=db.query(TeachingAssignment).filter_by(id=b.assignment,school_id=sid).first()
        add(assignment,b.starts,b.ends,names[b.room],
            "Assessment" if b.assessment else "Rescheduled lesson" if b.period else "Class booking")
    return dict(day=day,holiday=closed,events=sorted(events,key=lambda e:e["starts"]))
