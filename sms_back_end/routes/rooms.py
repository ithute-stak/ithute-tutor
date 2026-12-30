"""Local dates and wall times. All scheduling writers take the school lock first."""
from datetime import date, time
from uuid import UUID, uuid4
import json

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from database.session import get_db
from database.multi_tenant_school_management.models.academic_core import (
    AcademicTerm, AcademicYear, TeachingAssignment, TimetableEntry,
)
from routes.workspace_access import lock_admins, record
from utils.school_context import SchoolContext, require_school_roles
from utils.school_policy import rules_for
from utils.school_date import school_today

router = APIRouter(prefix="/rooms", tags=["Rooms and scheduling"])
_room_admin = require_school_roles("school_admin", "principal", "vice_principal")


def manage(context: SchoolContext = Depends(_room_admin),
           expected: UUID | None = Header(default=None, alias="X-Tutor-Expected-Actor")) -> SchoolContext:
    # The cookie can change between the browser session check and this request.
    # Never use a client-supplied identity to authorize or attribute a change.
    if expected is not None and expected != context.user_id:
        raise HTTPException(403, "Account changed. Reload the calendar.")
    return context


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    school_id: UUID
    id: UUID | None = None
    revision: int = Field(ge=0)


class Room(Change):
    name: str = Field(min_length=1,max_length=120)
    capacity: int | None = Field(default=None,gt=0,le=2147483647)
    facilities: list[str] = Field(default_factory=list,max_length=100)


class Booking(Change):
    room: UUID
    purpose: str = Field(min_length=1,max_length=150)
    size: int = Field(gt=0,le=2147483647)
    day: date
    starts: time
    ends: time
    assignment: UUID | None = None
    assessment: UUID | None = None
    period: UUID | None = None
    original: date | None = None


def key(name):
    return " ".join((name or "").casefold().split())


def begin(db,ctx,p):
    if ctx.school_id != p.school_id:
        raise HTTPException(403,"School changed.")
    lock_admins(db,ctx.school_id)
    # Access changes use this same lock. The membership loaded by the request
    # dependency may have changed while this write waited for the school.
    if ctx.membership_id is not None and not db.scalar(text("""
        SELECT 1 FROM school_memberships
        WHERE id=:membership AND school_id=:school AND user_id=:actor AND is_active AND role=:role
    """), dict(membership=ctx.membership_id, school=ctx.school_id, actor=ctx.user_id, role=ctx.role)):
        raise HTTPException(403, "School permissions changed. Reload the calendar.")


def commit(db,ctx,action,identity):
    record(db,ctx.school_id,ctx.user_id,action,dict(id=str(identity)))
    db.commit()
    return dict(id=identity)


def rooms(db,sid):
    return db.execute(text("""SELECT id,name,label_key,capacity,facilities,revision FROM school_rooms
        WHERE school_id=:sid ORDER BY label_key"""),dict(sid=sid)).mappings().all()


def periods(db,sid,day):
    exceptions=list(db.scalars(text("SELECT period FROM lesson_changes WHERE school_id=:sid AND original=:day"),
                               dict(sid=sid,day=day)))
    return db.query(TimetableEntry,TeachingAssignment).join(
        TeachingAssignment,TeachingAssignment.id==TimetableEntry.teaching_assignment_id
    ).join(AcademicTerm,AcademicTerm.id==TimetableEntry.term_id).filter(
        TimetableEntry.id.notin_(exceptions),AcademicTerm.school_id==sid,TeachingAssignment.school_id==sid,TimetableEntry.school_id==sid,
        AcademicTerm.start_date<=day,AcademicTerm.end_date>=day,TimetableEntry.day_of_week==day.isoweekday())


def holiday(db,sid,day):
    return next((h.name for h in rules_for(db,sid).holidays if h.start<=day<=h.end),None)


@router.get("")
def calendar(day: date | None = None, db: Session=Depends(get_db), context: SchoolContext=Depends(manage),
             response: Response = None):
    if response is not None:
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Tutor-User-Id"] = str(context.user_id)
    sid=context.school_id
    day=day or school_today(db,sid)
    directory=rooms(db,sid)
    known={r.label_key for r in directory}
    names={r.id:r.name for r in directory}
    labels=db.query(TimetableEntry.room).filter_by(school_id=sid).distinct()
    legacy=sorted({name.strip() for name, in labels if key(name) and key(name) not in known})
    closed=holiday(db,sid,day)
    lessons=[] if closed else [dict(period=p.id,room=p.room,starts=p.start_time,ends=p.end_time,assignment=a.id)
        for p,a in periods(db,sid,day).order_by(TimetableEntry.start_time)]
    from routes.schedule import rules, meetings
    from database.multi_tenant_school_management.models.academic_core import Assessment
    rows=reservations(db,sid,day)
    skipped=db.execute(text("""SELECT c.period,t.room,t.start_time AS starts,t.end_time AS ends,
        t.teaching_assignment_id AS assignment,b.day AS moved_to
        FROM lesson_changes c JOIN timetable_entries t ON t.id=c.period AND t.school_id=c.school_id
        LEFT JOIN room_bookings b ON b.id=c.booking AND b.school_id=c.school_id
        WHERE c.school_id=:sid AND c.original=:day"""),dict(sid=sid,day=day)).mappings().all()
    exams=[dict(id=x.id,title=x.title,subject=x.subject_id,class_id=x.class_id,teacher=x.teacher_id,
                year=x.academic_year_id,term=x.term_id) for x in db.query(Assessment).filter_by(
                    school_id=sid,assessment_date=day,is_locked=False)]
    return dict(day=day,rooms=directory,unconfirmed=legacy,holiday=closed,lessons=lessons,
                bookings=[dict(r,name=names[r.room]) for r in rows],changes=skipped,assessments=exams,
                rules=rules(db,sid),interviews=[dict(room=m["room"],starts=m["starts"],ends=m["ends"])
                    for m in meetings(db,sid,day,day)])


def reservations(db,sid,day):
    return db.execute(text("""SELECT b.id,b.room,b.day,b.starts,b.ends,b.purpose,b.size,b.assignment,b.revision,
        b.assessment,c.period,c.original FROM room_bookings b LEFT JOIN lesson_changes c
        ON c.school_id=b.school_id AND c.booking=b.id
        WHERE b.school_id=:sid AND b.day=:day ORDER BY b.starts"""),dict(sid=sid,day=day)).mappings().all()


@router.put("/room")
def save_room(p: Room, db: Session=Depends(get_db), context: SchoolContext=Depends(manage)):
    begin(db,context,p)
    sid=p.school_id
    current=rooms(db,sid)
    old=next((r for r in current if r.id==p.id),None)
    if (p.id and not old) or p.revision!=(old.revision if old else 0):
        raise HTTPException(409,"Room changed. Refresh and try again.")
    if old and old.label_key!=key(p.name):
        raise HTTPException(409,"Room names identify existing timetable entries. Create a separate room.")
    if any(r.label_key==key(p.name) and r.id!=p.id for r in current):
        raise HTTPException(409,"This room already exists.")
    if any(not x or len(x)>100 for x in p.facilities) or len(set(map(key,p.facilities)))!=len(p.facilities):
        raise HTTPException(422,"Use distinct facility names.")
    if old and p.capacity and db.scalar(text("""SELECT 1 FROM room_bookings
        WHERE school_id=:sid AND room=:room AND size>:cap LIMIT 1"""),dict(sid=sid,room=p.id,cap=p.capacity)):
        raise HTTPException(409,"Existing reservations exceed this capacity.")
    identity=p.id or uuid4()
    db.execute(text("""INSERT INTO school_rooms(school_id,id,name,label_key,capacity,facilities,revision)
        VALUES (:sid,:id,:name,:key,:cap,CAST(:items AS jsonb),:rev)
        ON CONFLICT(school_id,id) DO UPDATE SET capacity=excluded.capacity,facilities=excluded.facilities,
        revision=excluded.revision"""),dict(sid=sid,id=identity,name=p.name,key=key(p.name),
        cap=p.capacity,items=json.dumps(p.facilities),rev=p.revision+1))
    return commit(db,context,"room.save",identity)


def conflicts(db,sid,start,end,room,assignment,first,last,weekday,ignore=None):
    rows=db.execute(text("""SELECT b.id,b.day,b.teacher,b.classroom,r.label_key FROM room_bookings b
        JOIN school_rooms r ON r.id=b.room AND r.school_id=b.school_id
        WHERE b.school_id=:sid AND b.day BETWEEN :first AND :last AND b.starts<:end AND b.ends>:start"""),
        dict(sid=sid,first=first,last=last,start=start,end=end))
    for row in rows:
        if row.id==ignore or row.day.isoweekday()!=weekday:
            continue
        if row.label_key==key(room) or (assignment and (
                row.teacher==assignment.teacher_id or row.classroom==assignment.class_id)):
            raise HTTPException(409,"Room, teacher or class already reserved.")


@router.put("/booking")
def book(p: Booking, db: Session=Depends(get_db), context: SchoolContext=Depends(manage)):
    begin(db,context,p)
    sid=p.school_id
    old=db.scalar(text("SELECT revision FROM room_bookings WHERE school_id=:sid AND id=:id"),
                  dict(sid=sid,id=p.id)) if p.id else 0
    if old!=p.revision:
        raise HTTPException(409,"Reservation changed. Refresh and try again.")
    if p.starts.tzinfo or p.ends.tzinfo or p.ends<=p.starts:
        raise HTTPException(422,"Choose a later end time using local school time.")
    if holiday(db,sid,p.day):
        raise HTTPException(409,"This date is a school holiday.")
    room=next((r for r in rooms(db,sid) if r.id==p.room),None)
    if not room:
        raise HTTPException(404,"Room unavailable.")
    if room.capacity and p.size>room.capacity:
        raise HTTPException(422,"Attendance exceeds room capacity.")
    a=None
    if p.assignment:
        a=db.query(TeachingAssignment).join(AcademicYear,AcademicYear.id==TeachingAssignment.academic_year_id).filter(
            TeachingAssignment.id==p.assignment,TeachingAssignment.school_id==sid,TeachingAssignment.is_active.is_(True),
            AcademicYear.school_id==sid,AcademicYear.is_closed.is_(False),AcademicYear.start_date<=p.day,
            AcademicYear.end_date>=p.day).first()
        if not a or (a.term_id and not db.query(AcademicTerm).filter_by(id=a.term_id,school_id=sid,is_closed=False).filter(
                AcademicTerm.start_date<=p.day,AcademicTerm.end_date>=p.day).first()):
            raise HTTPException(422,"Choose a teaching assignment valid for this date.")
    from routes.schedule import validate_link, rules, hours, check_interviews
    hours(rules(db,sid),p.day.isoweekday(),p.starts,p.ends)
    validate_link(db,p,a)
    check_interviews(db,sid,p.day,p.day,p.day.isoweekday(),p.starts,p.ends,room.name,a)
    for entry,link in periods(db,sid,p.day).filter(TimetableEntry.start_time<p.ends,TimetableEntry.end_time>p.starts):
        if entry.id==p.period and p.original==p.day:
            continue
        if key(entry.room)==room.label_key or (a and (a.teacher_id==link.teacher_id or a.class_id==link.class_id)):
            raise HTTPException(409,"Weekly period already uses this room, teacher or class.")
    conflicts(db,sid,p.starts,p.ends,room.name,a,p.day,p.day,p.day.isoweekday(),p.id)
    identity=p.id or uuid4()
    db.execute(text("""INSERT INTO room_bookings(school_id,id,room,day,starts,ends,purpose,size,assignment,teacher,classroom,revision,assessment)
        VALUES (:school_id,:id,:room,:day,:starts,:ends,:purpose,:size,:assignment,:teacher,:classroom,:revision,:assessment)
        ON CONFLICT(school_id,id) DO UPDATE SET room=excluded.room,day=excluded.day,starts=excluded.starts,
        ends=excluded.ends,purpose=excluded.purpose,size=excluded.size,assignment=excluded.assignment,
        teacher=excluded.teacher,classroom=excluded.classroom,revision=excluded.revision"""),
        {**p.model_dump(),"id":identity,"revision":p.revision+1,"teacher":a.teacher_id if a else None,
         "classroom":a.class_id if a else None})
    if p.period and not p.id:
        db.execute(text("INSERT INTO lesson_changes(school_id,period,original,booking) VALUES (:sid,:period,:day,:booking)"),
                   dict(sid=sid,period=p.period,day=p.original,booking=identity))
    return commit(db,context,"booking.save",identity)


@router.post("/cancel")
def cancel(p: Change, db: Session=Depends(get_db), context: SchoolContext=Depends(manage)):
    begin(db,context,p)
    if db.scalar(text("""SELECT 1 FROM lesson_changes c JOIN lesson_attendance l
            USING(school_id,period,original) WHERE c.school_id=:school_id AND c.booking=:id"""),p.model_dump()):
        raise HTTPException(409,"Attendance already recorded for this lesson.")
    db.execute(text("""UPDATE lesson_changes SET booking=NULL WHERE school_id=:school_id AND booking=:id
        AND EXISTS (SELECT 1 FROM room_bookings WHERE school_id=:school_id AND id=:id AND revision=:revision)"""),p.model_dump())
    if not db.execute(text("""DELETE FROM room_bookings WHERE school_id=:school_id AND id=:id
            AND revision=:revision"""),p.model_dump()).rowcount:
        raise HTTPException(409,"Reservation changed. Refresh and try again.")
    return commit(db,context,"booking.cancel",p.id)
