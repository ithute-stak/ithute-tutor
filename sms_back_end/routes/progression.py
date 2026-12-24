"""Reviewed, independent follow-up actions after the school year closes."""
import json
from datetime import date
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from database.session import get_db
from database.multi_tenant_school_management.models import (
    Class, Grade, Person, School, SchoolClass, StudentEnrollment,
)
from database.multi_tenant_school_management.models.academic_core import AcademicYear
from routes import leavers, programmes
from routes.finance_management import batches
from routes.service.capacity import reserve_place
from routes.workspace_access import lock_admins, record
from utils.school_context import SchoolContext
from utils.school_date import school_today
from utils.school_policy import configuration

router = APIRouter(prefix="/academic/progression", tags=["Progression review"])
admin = leavers.admin
Label = Annotated[str, Field(min_length=1, max_length=120)]


def require(condition, detail, status=409):
    if not condition:
        raise HTTPException(status, detail)


def begin(db, ctx, cmd):
    require(ctx.school_id == cmd.school_id, "School changed. Reload.", 403)
    lock_admins(db, ctx.school_id)
    return leavers.policy(db, ctx.school_id)


def events(db, sid, kind, scope):
    rows = db.execute(text("""SELECT DISTINCT ON (item) item,revision,data FROM progression_events
        WHERE school_id=:sid AND kind=:kind AND scope=:scope ORDER BY item,revision DESC"""),
        dict(sid=sid,kind=kind,scope=scope))
    return {r.item:dict(r.data, revision=r.revision) for r in rows}


def append(db, ctx, kind, scope, item, revision, data):
    db.execute(text("""INSERT INTO progression_events(school_id,kind,scope,item,revision,actor,data)
        VALUES (:sid,:kind,:scope,:item,:rev,:actor,CAST(:data AS jsonb))"""),
        dict(sid=ctx.school_id, kind=kind, scope=scope, item=item, rev=revision+1,
             actor=ctx.user_id, data=json.dumps(data)))
    record(db, ctx.school_id, ctx.user_id, "progression."+kind,
           dict(scope=str(scope), item=str(item), revision=revision+1))
    return dict(data, revision=revision+1)


def completed(db, sid, run):
    receipt = db.scalar(text("""SELECT details FROM tutor_access_log WHERE school_id=:sid
        AND id=:run AND action='year_end.complete'"""), dict(sid=sid,run=run))
    require(receipt and "placements" in receipt, "This run has no linked next-year placements.", 404)
    return receipt


def rooms(db, sid):
    return {c.id:dict(grade=g.id, name=f"{g.name} · {c.name}") for c,g in db.query(
        Class, Grade).join(Grade, Grade.id==Class.grade_id).join(SchoolClass, SchoolClass.class_id==Class.id)
        .filter(SchoolClass.school_id==sid)}


@router.get("/runs/{run}")
def roster(run: UUID, response: Response, db: Session = Depends(get_db), ctx: SchoolContext = Depends(admin)):
    response.headers["Cache-Control"] = "private, no-store"
    sid = ctx.school_id
    rules = leavers.policy(db, sid)
    receipt = completed(db, sid, run)
    target = UUID(receipt["plan"]["target"])
    links = {UUID(v):UUID(k) for k,v in receipt["placements"].items()}
    current = events(db, sid, "row", run)
    rows = []
    for e, person in db.query(StudentEnrollment, Person).outerjoin(Person, Person.id==StudentEnrollment.student_id).filter(
            StudentEnrollment.school_id==sid, StudentEnrollment.id.in_(links),
            StudentEnrollment.academic_year_id==target).order_by(Person.last_name, StudentEnrollment.id):
        rows.append(dict(id=e.id, room=e.class_id, active=e.is_current and e.status=="active",
                         name=f"{person.first_name} {person.last_name}" if person else "Archived learner",
                         review=current.get(e.id,dict(revision=0,status="placed"))))
    drafts = db.execute(text("""SELECT DISTINCT ON (id) id,revision,plan FROM fee_drafts
        WHERE school_id=:sid ORDER BY id,revision DESC"""),dict(sid=sid)) if rules.fee_transition else []
    return dict(rows=rows, rooms=rooms(db,sid), policy=rules,
                courses=[c for c in programmes.catalog(db,sid).values() if c.year==target and not c.closed]
                        if rules.course_transition else [],
                subjects={key:name for _,_,key,name in programmes.available(db,sid)} if rules.course_transition else {},
                drafts=[dict(id=r.id, revision=r.revision, name=r.plan["name"], grade=r.plan["grade"])
                        for r in drafts if r.plan["year"]==str(target)])


def guard_dependencies(db, sid, row, year):
    dependent = db.scalar(text("""SELECT EXISTS (
        SELECT 1 FROM subject_registrations WHERE school_id=:sid AND placement=:pid
        UNION ALL SELECT 1 FROM course_requests WHERE school_id=:sid AND placement=:pid
        UNION ALL SELECT 1 FROM lesson_progress WHERE school_id=:sid AND placement=:pid
        UNION ALL SELECT 1 FROM fee_actions WHERE school_id=:sid AND placement=:pid AND kind='plan'
        UNION ALL SELECT 1 FROM student_attendance WHERE school_id=:sid AND student_id=:uid
            AND (academic_year_id=:year OR attendance_date>=:start)
        UNION ALL SELECT 1 FROM learner_leave WHERE school_id=:sid AND student=:uid AND ends>=:start
        UNION ALL SELECT 1 FROM student_transfers WHERE source_school_id=:sid AND student_id=:uid
            AND status IN ('released','under_review')
        UNION ALL SELECT 1 FROM fee_invoices WHERE school_id=:sid AND student_id=:uid
            AND (academic_year=:name OR period_end>=:start OR created_at>=:created)
        UNION ALL SELECT 1 FROM assignment_submissions WHERE school_id=:sid AND student_id=:uid AND created_at>=:created
        UNION ALL SELECT 1 FROM assessments a JOIN assessment_results r ON r.assessment_id=a.id
            WHERE a.school_id=:sid AND r.school_id=:sid AND a.academic_year_id=:year AND r.student_id=:uid
        UNION ALL SELECT 1 FROM assessments a JOIN quiz_attempts q ON q.assessment_id=a.id
            WHERE a.school_id=:sid AND q.school_id=:sid AND a.academic_year_id=:year AND q.student_id=:uid
        UNION ALL SELECT 1 FROM academic_terms t JOIN tutor_report_review r ON r.term_id=t.id
            WHERE t.school_id=:sid AND r.school_id=:sid AND t.academic_year_id=:year AND r.student_id=:uid
    )"""),dict(sid=sid,pid=row.id,uid=row.student_id,year=year.id,name=year.name,
                start=year.start_date,created=row.created_at))
    require(not dependent, "Dependent records exist. This placement cannot be changed.")


class Row(programmes.Change):
    placement: UUID
    destination: UUID | None = None
    undo: bool = False
    reason: str = Field(default="",max_length=400)
    course: UUID | None = None
    course_revision: int = 0
    electives: list[UUID] = Field(default_factory=list,max_length=300)
    draft: UUID | None = None
    draft_revision: int = 0


def move(db, sid, e, previous, cmd, receipt):
    year = db.query(AcademicYear).filter_by(id=e.academic_year_id,school_id=sid,is_current=True,
                                            is_closed=False).with_for_update().first()
    require(year, "Only the current year can be corrected.")
    require(cmd.reason and not (cmd.undo and cmd.destination), "Give one correction and a reason.",422)
    require(not cmd.undo or previous.get("undo_room"), "No correction to reverse.")
    require(not previous.get("room") or previous["room"] == str(e.class_id),
            "The placement changed outside this review.")
    dest = UUID(previous["undo_room"]) if cmd.undo else cmd.destination
    require(dest and dest != e.class_id, "Choose a different classroom.")
    old = next(UUID(k) for k,v in receipt["placements"].items() if v==str(e.id))
    source = db.query(StudentEnrollment).filter_by(id=old,school_id=sid,student_id=e.student_id,
        academic_year_id=UUID(receipt["plan"]["source"]),status="completed",is_current=False).first()
    options = rooms(db, sid)
    require(source and source.class_id in options and dest in options, "Review the original and target classes.")
    grade, next_grade = options[source.class_id]["grade"], options[dest]["grade"]
    rule = configuration(db.get(School,sid)).rules.promotion
    if rule and rule.grade_order and grade != next_grade:
        order = rule.grade_order
        require(grade in order and next_grade in order and order.index(next_grade)==order.index(grade)+1,
                "Use the same grade or the configured next grade.")
    link = db.query(SchoolClass).filter_by(school_id=sid,class_id=dest).with_for_update().one()
    reserve_place(db,sid,dest)
    used = db.query(StudentEnrollment).filter_by(school_id=sid,class_id=dest,academic_year_id=year.id).filter(
        StudentEnrollment.is_current | (StudentEnrollment.status=="scheduled")).count()
    require(used < link.capacity, "Class capacity includes reserved places.")
    guard_dependencies(db,sid,e,year)
    origin = str(e.class_id)
    e.class_id = dest
    db.flush()
    return dict(status="reversed" if cmd.undo else "corrected", reason=cmd.reason, room=str(dest),
                outcome="repeat" if grade==next_grade else "promote", undo_room=None if cmd.undo else origin)


@router.post("/runs/{run}")
def process(run: UUID, cmd: Row, db: Session = Depends(get_db), ctx: SchoolContext = Depends(admin)):
    rules = begin(db,ctx,cmd)
    sid = ctx.school_id
    receipt = completed(db,sid,run)
    require(str(cmd.placement) in receipt["placements"].values(), "Placement unavailable.",404)
    e = db.query(StudentEnrollment).filter_by(school_id=sid,id=cmd.placement,status="active",is_current=True,
        academic_year_id=UUID(receipt["plan"]["target"])).populate_existing().with_for_update().first()
    require(e, "Placement is no longer active.")
    previous = events(db,sid,"row",run).get(e.id,{})
    require(previous.get("revision",0)==cmd.revision, "Row changed. Reload before retrying.")
    correction = bool(cmd.destination or cmd.undo)
    if correction:
        require(rules.corrections and not (cmd.course or cmd.draft), "Use an enabled correction separately.",403)
    else:
        require(cmd.course or cmd.draft, "Choose a course or a fee plan.",422)
        require((not cmd.course or rules.course_transition) and (not cmd.draft or rules.fee_transition),
                "School transition settings changed.",403)
    try:
        with db.begin_nested():
            if correction:
                result = move(db,sid,e,previous,cmd,receipt)
            else:
                if cmd.course:
                    request = programmes.Approval(school_id=sid, placement=e.id, course=cmd.course,
                        course_revision=cmd.course_revision,revision=0,electives=cmd.electives)
                    snapshot = programmes.evaluate(request,db,ctx)
                    programmes.register(db,ctx,request,snapshot,"superseded",commit=False)
                if cmd.draft:
                    batches.assign_in_transaction(batches.Assignment(school_id=sid,placement=e.id,
                        state="assigned",version=None,draft=cmd.draft,revision=cmd.draft_revision),db,ctx)
                result = dict(status="assigned",course=bool(cmd.course),fee=bool(cmd.draft))
    except HTTPException as exc:
        result = dict(status="failed",error=exc.detail,undo_room=previous.get("undo_room"),
                      room=previous.get("room"), outcome=previous.get("outcome"))
    result["request"] = cmd.model_dump(mode="json")
    saved = append(db,ctx,"row",run,cmd.placement,cmd.revision,result)
    db.commit()
    return saved


class Ceremony(programmes.Change):
    id: UUID | None = None
    year: UUID
    name: Label
    venue: Label
    day: date
    capacity: int = Field(gt=0)
    guests: int = Field(ge=0)
    courses: list[UUID] = Field(default_factory=list)
    learner_docs: list[Label] = Field(default_factory=list,max_length=50)
    guest_docs: list[Label] = Field(default_factory=list,max_length=50)
    open: bool = False


class Booking(programmes.Change):
    ceremony_revision: int
    enrollment: UUID
    guests: list[Label] = Field(default_factory=list)
    documents_checked: bool = False
    cancel: bool = False


def eligibility(db, sid, event):
    registrations = programmes.latest(db,sid) if event.courses else {}
    rows = db.query(StudentEnrollment).filter_by(school_id=sid, academic_year_id=event.year,
        is_current=False,status="graduated").filter(StudentEnrollment.end_date<=school_today(db,sid),
        StudentEnrollment.end_date<=event.day,StudentEnrollment.departure_identity.isnot(None)).all()
    return {e.id:e.departure_identity for e in rows if e.departure_identity and (
        not event.courses or (e.id in registrations and registrations[e.id].course in event.courses))}


def seats(bookings, exclude=None):
    return sum(1+len(row["guests"]) for key,row in bookings.items() if key!=exclude and not row["cancel"])


@router.get("/ceremonies")
def ceremonies(response: Response, db: Session = Depends(get_db), ctx: SchoolContext = Depends(admin)):
    response.headers["Cache-Control"] = "private, no-store"
    sid = ctx.school_id
    require(leavers.policy(db,sid).ceremonies, "Ceremonies are disabled.",403)
    years = db.query(AcademicYear).filter_by(school_id=sid).order_by(AcademicYear.start_date.desc())
    return dict(years=[dict(id=y.id,name=y.name) for y in years],
                courses=[dict(id=c.id,name=c.name,programme=c.programme,year=c.year)
                         for c in programmes.catalog(db,sid).values()],
                events=list(events(db,sid,"ceremony",sid).values()))


@router.put("/ceremonies")
def save_event(cmd: Ceremony, db: Session = Depends(get_db), ctx: SchoolContext = Depends(admin)):
    require(begin(db,ctx,cmd).ceremonies, "Ceremonies are disabled.",403)
    sid = ctx.school_id
    previous = events(db,sid,"ceremony",sid).get(cmd.id)
    require((not cmd.id and not cmd.revision) or (previous and previous["revision"]==cmd.revision),
            "Event changed. Reload ceremonies.")
    year = db.query(AcademicYear).filter_by(school_id=sid,id=cmd.year).first()
    require(year and cmd.day>=year.start_date, "Choose a school year and valid ceremony date.",422)
    courses = programmes.catalog(db,sid)
    require(all(i in courses and courses[i].year==cmd.year for i in cmd.courses),
            "Choose offerings for this year and school.",422)
    key = cmd.id or uuid4()
    bookings = events(db,sid,"booking",key)
    if seats(bookings):
        require(seats(bookings)<=cmd.capacity and all(b["cancel"] or len(b["guests"])<=cmd.guests
                for b in bookings.values()), "Existing reservations exceed the proposed limits.")
        for field in ("courses","year","learner_docs","guest_docs","day"):
            require(previous[field]==cmd.model_dump(mode="json")[field],
                    "Cancel active bookings before changing eligibility, date or document lists.")
    data = cmd.model_dump(mode="json",exclude={"revision"})
    data["id"] = str(key)
    result = append(db,ctx,"ceremony",sid,key,cmd.revision,data)
    db.commit()
    return result


def event_for(db,sid,key):
    event = events(db,sid,"ceremony",sid).get(key)
    require(event, "Ceremony unavailable.",404)
    return Ceremony.model_validate(event)


@router.get("/ceremonies/{key}")
def attendees(key: UUID, response: Response, db: Session = Depends(get_db), ctx: SchoolContext = Depends(admin)):
    response.headers["Cache-Control"] = "private, no-store"
    sid = ctx.school_id
    require(leavers.policy(db,sid).ceremonies, "Ceremonies are disabled.",403)
    event = event_for(db,sid,key)
    bookings = events(db,sid,"booking",key)
    people = eligibility(db,sid,event)
    return dict(event=event,used=seats(bookings),entries=[
        dict(id=i,identity=people.get(i),booking=bookings.get(i)) for i in
        sorted(set(people)|{k for k,v in bookings.items() if not v["cancel"]},
               key=lambda k:people.get(k,{}).get("name",""))])


@router.put("/ceremonies/{key}")
def book(key: UUID, cmd: Booking, db: Session = Depends(get_db), ctx: SchoolContext = Depends(admin)):
    require(begin(db,ctx,cmd).ceremonies, "Ceremonies are disabled.",403)
    sid = ctx.school_id
    event = event_for(db,sid,key)
    bookings = events(db,sid,"booking",key)
    previous = bookings.get(cmd.enrollment,{})
    require(cmd.ceremony_revision == event.revision and previous.get("revision",0)==cmd.revision,
            "Reservation or event changed. Reload.")
    if cmd.cancel:
        require(previous and not previous["cancel"], "No active reservation.")
    else:
        require(event.open and school_today(db,sid)<=event.day,"Registration is closed.")
        require(cmd.enrollment in eligibility(db,sid,event),"Graduate is not eligible.",422)
        require(len(cmd.guests)<=event.guests,"Guest limit exceeded.",422)
        require(seats(bookings,cmd.enrollment)+1+len(cmd.guests)<=event.capacity,"Insufficient seats.")
        if event.learner_docs or (cmd.guests and event.guest_docs):
            require(cmd.documents_checked,"Confirm the required documents first.",422)
    result = append(db,ctx,"booking",key,cmd.enrollment,cmd.revision,dict(
        guests=[] if cmd.cancel else cmd.guests, cancel=cmd.cancel, ceremony_revision=event.revision,
        documents_checked=cmd.documents_checked))
    db.commit()
    return result
