"""School-local learner leave. A future approval never creates a future mark."""
import csv
from hashlib import sha256
from io import StringIO
from calendar import monthrange
from datetime import date, timedelta
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from database.session import get_db
from database.multi_tenant_school_management.models import (
    ParentStudent, Person, StudentAttendance, StudentEnrollment, SchoolClass, Student,
)
from database.multi_tenant_school_management.models.academic_core import AcademicTerm, AcademicYear
from routes.workspace_access import lock_admins, record
from routes.service.school_actions import check_membership_after_lock, lock_school_read, verified_roles
from utils.school_context import SchoolContext, require_school_roles
from utils.school_date import school_today
from utils.school_policy import rules_for

router = APIRouter(prefix="/learner-leave", tags=["Learner leave"])
REVIEWERS = ("school_admin","principal","vice_principal")
manage = require_school_roles(*REVIEWERS)
family = verified_roles("parent","guardian","student","prefect")


class Scoped(BaseModel):
    model_config = ConfigDict(extra="forbid",str_strip_whitespace=True)
    school_id: UUID


class ExceptionWindow(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    room: UUID
    day: date
    scope: Literal["daily", "lesson"]
    through: date
    reason: str = Field(min_length=1, max_length=500)
    teachers: bool = False


class Rules(Scoped):
    attendance_detail: bool = False
    attendance_export: bool = Field(default=False, strict=True)
    lessons: bool = False
    exceptions: list[ExceptionWindow] = Field(default_factory=list)
    revision: int = Field(ge=0)
    guardians: bool = False
    learners: bool = False
    categories: list[str] = Field(default_factory=list,max_length=100)
    maximum: int | None = Field(default=None,gt=0)
    backdate: int | None = Field(default=None,ge=0)
    reason_required: bool = False
    locked_through: date | None = None

    @model_validator(mode="after")
    def valid(self):
        if (self.guardians or self.learners) and not self.categories:
            raise ValueError("Add leave categories before enabling requests.")
        if any(not x or len(x)>100 for x in self.categories) or len(set(x.casefold() for x in self.categories))!=len(self.categories):
            raise ValueError("Use distinct category names.")
        return self


class Request(Scoped):
    student: UUID
    policy_revision: int | None = Field(default=None, ge=0)
    starts: date
    ends: date
    category: str = Field(min_length=1,max_length=100)
    reason: str = Field(default="",max_length=1000)


class Action(Scoped):
    id: UUID


def begin(db,ctx,p):
    if p.school_id!=ctx.school_id:
        raise HTTPException(403,"School changed.")
    lock_admins(db,ctx.school_id)


def config(db,sid):
    data=db.scalar(text("SELECT data FROM learner_leave_rules WHERE school_id=:sid"),dict(sid=sid))
    return Rules.model_validate(data) if data else Rules(school_id=sid,revision=0)


def finish(db,ctx,event,key):
    record(db,ctx.school_id,ctx.user_id,"learner_leave."+event,dict(id=str(key)))
    db.commit()
    return dict(id=key)


@router.get("/rules")
def settings(db: Session=Depends(get_db), context: SchoolContext=Depends(verified_roles(*REVIEWERS)),
             response: Response = None):
    lock_school_read(db, context)
    if response is not None:
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Tutor-User-ID"] = str(context.user_id)
    return config(db,context.school_id)


@router.put("/rules")
def configure(p: Rules, db: Session=Depends(get_db), context: SchoolContext=Depends(verified_roles(*REVIEWERS))):
    begin(db,context,p)
    check_membership_after_lock(db,context)
    previous = config(db,p.school_id)
    if previous.revision != p.revision:
        raise HTTPException(409,"Settings changed. Reload before saving.")
    if "attendance_export" not in p.model_fields_set:
        # Older settings forms do not know about the school export policy.
        p = p.model_copy(update={"attendance_export":previous.attendance_export})
    existing = previous.exceptions
    if previous.locked_through != p.locked_through:
        record(db,p.school_id,context.user_id,"attendance.lock",
               dict(before=str(previous.locked_through),after=str(p.locked_through)))
        p = p.model_copy(update={"exceptions":[w for w in p.exceptions
                          if w not in existing or (p.locked_through and w.day <= p.locked_through)]})
    keys = set()
    for w in p.exceptions:
        key = (w.room,w.day,w.scope)
        if key in keys or w.through < w.day:
            raise HTTPException(422,"Use one valid window per class, date and register.")
        keys.add(key)
        if w not in existing:
            today = school_today(db,p.school_id)
            if not p.locked_through or w.day > p.locked_through or not w.day <= today <= w.through:
                raise HTTPException(422,"Choose a locked date up to today and a current or future expiry.")
            if not db.query(SchoolClass).filter_by(school_id=p.school_id,class_id=w.room).first():
                raise HTTPException(422,"Choose a class in this school.")
    if p.exceptions != existing:
        record(db,p.school_id,context.user_id,"attendance.exceptions",
               dict(before=[w.model_dump(mode="json") for w in existing],
                    after=[w.model_dump(mode="json") for w in p.exceptions]))
    if previous.attendance_detail != p.attendance_detail:
        record(db, p.school_id, context.user_id, "attendance.detail",
               dict(before=previous.attendance_detail, after=p.attendance_detail))
    new=p.model_copy(update={"revision":p.revision+1})
    db.execute(text("""INSERT INTO learner_leave_rules VALUES (:sid,CAST(:data AS jsonb))
        ON CONFLICT(school_id) DO UPDATE SET data=excluded.data"""),dict(sid=p.school_id,data=new.model_dump_json(exclude=set() if new.attendance_export else {"attendance_export"})))
    # Retain the original event and school key. Exclude free-text values
    # from this revision summary, including categories and exception reasons.
    changed = sorted(key for key in Rules.model_fields if getattr(previous,key) != getattr(p,key))
    record(db, p.school_id, context.user_id, "learner_leave.configure",
           dict(id=str(p.school_id), before=previous.revision, after=new.revision, changed=changed))
    db.commit()
    return new


def exception_allowed(cfg,day,db,room,ctx=None,scope="daily"):
    if cfg.locked_through and day <= cfg.locked_through:
        for w in cfg.exceptions:
            if (w.room,w.day,w.scope) != (room,day,scope) or w.through < school_today(db,cfg.school_id):
                continue
            if ctx is None or ctx.is_platform_admin or ctx.role in {"school_admin","principal","vice_principal"}:
                return True
            if w.teachers and ctx.role in {"teacher","class_teacher"}:
                return True
    return False


def unlocked(cfg,day,db,room,ctx=None,scope="daily"):
    if cfg.locked_through and day <= cfg.locked_through and not exception_allowed(cfg,day,db,room,ctx,scope):
        raise HTTPException(409,"This attendance date is locked by the school.")


def active(db,sid,student):
    row=db.query(StudentEnrollment).filter_by(school_id=sid,student_id=student,is_current=True,status="active").first()
    if not row or not row.class_id or not row.academic_year_id:
        raise HTTPException(409,"An active placement with an academic year is required.")
    return row


def access(db,ctx,student):
    if ctx.role in {"parent","guardian"}:
        if not db.query(ParentStudent).filter_by(school_id=ctx.school_id,parent_id=ctx.user_id,student_id=student).first():
            raise HTTPException(403,"Select a linked learner.")
    elif ctx.role not in {"student","prefect"} or student!=ctx.user_id:
        raise HTTPException(403,"Select your own record.")
    return active(db,ctx.school_id,student)


def enabled(cfg,ctx):
    return cfg.guardians if ctx.role in {"parent","guardian"} else cfg.learners


def school_days(db,cfg,e,start,end):
    sid=cfg.school_id
    year=db.query(AcademicYear).filter_by(id=e.academic_year_id,school_id=sid,is_closed=False).first()
    if (not year or not year.start_date<=start<=end<=year.end_date or
            (e.start_date and start<e.start_date) or (e.end_date and end>e.end_date)):
        raise HTTPException(422,"Choose dates within this active placement and open year.")
    rules=rules_for(db,sid)
    terms=db.query(AcademicTerm).filter_by(academic_year_id=year.id,school_id=sid).all()
    days={}
    for i in range((end-start).days+1):
        d=start+timedelta(days=i)
        if d.isoweekday() not in rules.attendance_days or any(h.start<=d<=h.end for h in rules.holidays):
            continue
        matches=[t for t in terms if t.start_date<=d<=t.end_date]
        if not matches:
            continue
        if len(matches)!=1 or matches[0].is_closed:
            raise HTTPException(409,"Each leave day must belong to one open term.")
        unlocked(cfg,d,db,e.class_id)
        days[d]=matches[0].id
    if not days or (cfg.maximum and len(days)>cfg.maximum):
        raise HTTPException(422,"Select at least one school day within the leave limit.")
    return days


def history(db,ctx,student=None):
    sid=ctx.school_id
    params=dict(sid=sid)
    scope=""
    if student:
        scope=" AND student=:student AND requester=:actor"
        params.update(student=student,actor=ctx.user_id)
    rows=db.execute(text("""SELECT id,student,starts,ends,category,reason,status,days FROM learner_leave
        WHERE school_id=:sid"""+scope+" ORDER BY created_at DESC"),params).mappings().all()
    if student:
        return rows
    names={id:f"{first} {last} · {number}" for id,first,last,number in db.query(
        Student.id,Person.first_name,Person.last_name,Student.admission_number).join(
        Person,Person.id==Student.id).filter(Student.id.in_([r.student for r in rows]))}
    return [dict(r,name=names.get(r.student,"Former learner")) for r in rows]


@router.get("/review")
def review(db: Session=Depends(get_db), context: SchoolContext=Depends(verified_roles(*REVIEWERS)),
           response: Response = None):
    lock_school_read(db, context)
    if response is not None:
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Tutor-User-ID"] = str(context.user_id)
    return history(db,context)


@router.get("/mine")
def mine(student: UUID, db: Session=Depends(get_db), context: SchoolContext=Depends(family),
         response: Response = None):
    # Wait for a pending guardian unlink or access change before reading
    # the policy and private leave history for the displayed learner.
    lock_school_read(db,context)
    access(db,context,student)
    if response is not None:
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Tutor-User-ID"] = str(context.user_id)
    cfg=config(db,context.school_id)
    return dict(enabled=enabled(cfg,context),revision=cfg.revision,categories=cfg.categories,maximum=cfg.maximum,
                reason_required=cfg.reason_required,requests=history(db,context,student))


@router.post("/request")
def request(p: Request, db: Session=Depends(get_db), context: SchoolContext=Depends(family)):
    begin(db,context,p)
    check_membership_after_lock(db,context)
    sid=context.school_id
    e=access(db,context,p.student)
    cfg=config(db,sid)
    if not enabled(cfg,context):
        raise HTTPException(403,"Leave requests are disabled.")
    if p.policy_revision is not None and p.policy_revision != cfg.revision:
        raise HTTPException(409,"Leave settings changed. Review the current policy before submitting.")
    if p.category not in cfg.categories or (cfg.reason_required and not p.reason):
        raise HTTPException(422,"Check the category and reason.")
    if cfg.backdate is not None and (school_today(db,sid)-p.starts).days>cfg.backdate:
        raise HTTPException(422,"This request starts too far in the past.")
    days=list(school_days(db,cfg,e,p.starts,p.ends))
    if db.scalar(text("""SELECT 1 FROM learner_leave WHERE school_id=:sid AND student=:student
        AND status IN ('pending','approved') AND days && CAST(:days AS date[])"""),
        dict(sid=sid,student=p.student,days=days)):
        raise HTTPException(409,"Leave already requested for one of these school days.")
    key=uuid4()
    db.execute(text("""INSERT INTO learner_leave(school_id,id,student,requester,category,reason,starts,ends,days,status)
        VALUES (:school_id,:id,:student,:actor,:category,:reason,:starts,:ends,:days,'pending')"""),
        dict(**p.model_dump(exclude={"policy_revision"}),id=key,actor=context.user_id,days=days))
    return finish(db,context,"request",key)


def approved(db,sid,day):
    return {r.student:r.id for r in db.execute(text("""SELECT student,id FROM learner_leave
        WHERE school_id=:sid AND status='approved' AND :day=ANY(days)"""),dict(sid=sid,day=day))}


def link(db,sid,request_id,mark,restore=False):
    db.flush()
    db.execute(text("INSERT INTO leave_marks(school_id,request,attendance,restore_absence) VALUES (:sid,:id,:mark,:restore)"),
               dict(sid=sid,id=request_id,mark=mark.id,restore=restore))


def protect(db,sid,mark,ctx):
    unlocked(config(db,sid),mark.attendance_date,db,mark.classroom_id,ctx)
    if mark.student_id in approved(db,sid,mark.attendance_date) or db.scalar(text("SELECT 1 FROM leave_marks WHERE school_id=:sid AND attendance=:id"),dict(sid=sid,id=mark.id)):
        raise HTTPException(409,"Cancel approved leave before changing this mark.")


def apply(db,sid,row):
    cfg=config(db,sid)
    e=active(db,sid,row.student)
    days=school_days(db,cfg,e,row.starts,row.ends)
    if list(days)!=row.days:
        raise HTTPException(409,"School days changed. Decline and request the revised dates.")
    today=school_today(db,sid)
    existing={m.attendance_date:m for m in db.query(StudentAttendance).filter_by(
        school_id=sid,student_id=row.student).filter(StudentAttendance.attendance_date.in_(list(days))).with_for_update()}
    if any(m.status in ("present","late") or m.classroom_id!=e.class_id for m in existing.values()):
        raise HTTPException(409,"Attendance conflicts with this request. Review the register first.")
    if db.scalar(text("""SELECT 1 FROM lesson_attendance WHERE school_id=:sid AND student=:student
            AND day=ANY(:days) AND status IN ('present','late')"""),
            dict(sid=sid,student=row.student,days=list(days))):
        raise HTTPException(409,"Lesson attendance conflicts with this request.")
    for day,term in days.items():
        if day>today:
            continue
        mark=existing.get(day)
        if mark and mark.status=="excused":
            continue
        if not mark:
            mark=StudentAttendance(school_id=sid,student_id=row.student,classroom_id=e.class_id,
                attendance_date=day,academic_year_id=e.academic_year_id,term_id=term)
            db.add(mark)
        mark.status="excused"
        link(db,sid,row.id,mark,day in existing)


def undo(db,sid,row):
    from routes.register import open_period
    cfg=config(db,sid)
    owned=db.execute(text("SELECT attendance,restore_absence FROM leave_marks WHERE school_id=:sid AND request=:id"),
                     dict(sid=sid,id=row.id)).all()
    marks=[]
    for key,restore in owned:
        mark=db.query(StudentAttendance).filter_by(school_id=sid,id=key,student_id=row.student).with_for_update().one()
        unlocked(cfg,mark.attendance_date,db,mark.classroom_id)
        open_period(db,sid,mark.attendance_date)
        if mark.status!="excused":
            raise HTTPException(409,"Attendance has changed. Review the register.")
        marks.append((mark,restore))
    db.execute(text("DELETE FROM leave_marks WHERE school_id=:sid AND request=:id"),dict(sid=sid,id=row.id))
    for mark,restore in marks:
        if restore:
            mark.status="absent"
        else:
            db.delete(mark)


@router.post("/{decision}")
def decide(decision: Literal["approve","decline","cancel","withdraw"], p: Action, db: Session=Depends(get_db),
           context: SchoolContext=Depends(verified_roles(*REVIEWERS,"parent","guardian","student","prefect"))):
    begin(db,context,p)
    check_membership_after_lock(db,context)
    sid=context.school_id
    row=db.execute(text("SELECT * FROM learner_leave WHERE school_id=:school_id AND id=:id FOR UPDATE"),p.model_dump()).first()
    if not row or row.status!=("approved" if decision=="cancel" else "pending"):
        raise HTTPException(409,"Request unavailable or already changed.")
    if decision=="withdraw":
        access(db,context,row.student)
        if row.requester!=context.user_id:
            raise HTTPException(403,"Only the requester may withdraw.")
    else:
        manage(context)
        if decision=="approve":
            apply(db,sid,row)
        if decision=="cancel":
            undo(db,sid,row)
    status={"approve":"approved","decline":"declined","withdraw":"withdrawn","cancel":"cancelled"}[decision]
    db.execute(text("UPDATE learner_leave SET status=:status WHERE school_id=:school_id AND id=:id"),
               dict(**p.model_dump(),status=status))
    return finish(db,context,status,p.id)


@router.get("/report")
def monthly(room: UUID, month: date, db: Session=Depends(get_db),
            context: SchoolContext=Depends(verified_roles(*REVIEWERS)), response: Response = None):
    lock_school_read(db, context)
    if response is not None:
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Tutor-User-ID"] = str(context.user_id)
    return _monthly_totals(db, context.school_id, room, month)


def _monthly_totals(db, sid, room, month):
    if not db.query(SchoolClass).filter_by(school_id=sid,class_id=room).first():
        raise HTTPException(404,"Class unavailable.")
    first=month.replace(day=1)
    last=month.replace(day=monthrange(month.year,month.month)[1])
    rows=db.query(StudentAttendance,Person,Student).join(Person,Person.id==StudentAttendance.student_id).join(
        Student,Student.id==Person.id).filter(StudentAttendance.school_id==sid,StudentAttendance.classroom_id==room,
        StudentAttendance.attendance_date.between(first,last)).order_by(Person.last_name,Person.first_name,Student.id)
    totals={}
    for m,p,s in rows:
        item=totals.setdefault(s.id,dict(id=s.id,name=f"{p.first_name} {p.last_name} · {s.admission_number}",
                                        present=0,absent=0,excused=0,late=0))
        if m.status in ("present","absent","excused","late"):
            item[m.status]+=1
    return list(totals.values())


def _report_scope(school_id, room, month):
    return f"{school_id}/{room}/{month.isoformat()[:7]}"


@router.get("/sheet")
def sheet(room: UUID, month: date, db: Session = Depends(get_db),
          context: SchoolContext = Depends(verified_roles(*REVIEWERS)), response: Response = None):
    """Class history through the school-local date. Never create missing marks."""
    lock_school_read(db, context)
    if response is not None:
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Tutor-User-ID"] = str(context.user_id)
    policy = config(db, context.school_id)
    report = _sheet(db, context.school_id, room, month, policy.attendance_detail)
    if response is not None:
        response.headers["X-Tutor-Report-Scope"] = _report_scope(context.school_id, room, month)
    if policy.attendance_export:
        report["export_revision"] = policy.revision
        # A correction or leave decision can change the rows without changing policy.
        report["export_checksum"] = sha256(_sheet_csv(report)).hexdigest()
    return report


def _sheet(db, sid, room, month, detail):
    if not detail:
        return dict(detail=False, rows=_monthly_totals(db, sid, room, month), dates=[])
    if not db.query(SchoolClass).filter_by(school_id=sid, class_id=room).first():
        raise HTTPException(404, "Class unavailable.")
    first = month.replace(day=1)
    last = min(month.replace(day=monthrange(month.year, month.month)[1]), school_today(db, sid))
    if last < first:
        return dict(detail=True, rows=[], dates=[])

    policy = rules_for(db, sid)
    dates = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    calendar = {}
    for day in dates:
        if policy.restrict_holiday_attendance and any(h.start <= day <= h.end for h in policy.holidays):
            calendar[day] = "holiday"
        elif day.isoweekday() not in policy.attendance_days:
            calendar[day] = "off"
        else:
            calendar[day] = "unmarked"

    rows = {}

    def learner(student, person):
        return rows.setdefault(student.id, dict(
            id=student.id, name=f"{person.first_name} {person.last_name} · {student.admission_number}",
            present=0, late=0, absent=0, excused=0, days={},
        ))

    # Read dated placements, not the student's current class after a transfer.
    e = StudentEnrollment
    placements = db.query(e, Person, Student, AcademicYear).join(
        Person, Person.id == e.student_id
    ).join(Student, Student.id == Person.id).join(
        AcademicYear, AcademicYear.id == e.academic_year_id
    ).filter(e.school_id == sid, e.class_id == room, AcademicYear.school_id == sid,
             e.start_date <= last, (e.end_date >= first) | (e.end_date.is_(None) & e.is_current.is_(True)))
    for placement, person, student, year in placements:
        if (not placement.is_current and placement.status == "completed"
                and placement.start_date == placement.end_date):
            continue
        start = max(placement.start_date, year.start_date, first)
        end = min(placement.end_date or last, year.end_date, last)
        if start <= end:
            learner(student, person)["days"].update({
                day.isoformat(): calendar[day] for day in dates if start <= day <= end
            })

    # Preserve recorded history even when a placement or calendar was revised.
    m = StudentAttendance
    marks = db.query(m, Person, Student).join(Person, Person.id == m.student_id).join(
        Student, Student.id == Person.id
    ).filter(m.school_id == sid, m.classroom_id == room, m.attendance_date.between(first, last))
    for mark, person, student in marks:
        if mark.status in ("present", "late", "absent", "excused"):
            item = learner(student, person)
            item["days"][mark.attendance_date.isoformat()] = mark.status
            item[mark.status] += 1

    # An approved day may still have no mark. Display it separately without
    # manufacturing an excused mark or exposing the applicant's reasons.
    if rows:
        approved_days = db.execute(text("""
            SELECT DISTINCT l.student, d.day
            FROM learner_leave l CROSS JOIN LATERAL unnest(l.days) AS d(day)
            WHERE l.school_id = :sid AND l.status = 'approved'
              AND l.student = ANY(CAST(:students AS uuid[])) AND d.day BETWEEN :first AND :last
        """), dict(sid=sid, students=list(rows), first=first, last=last))
        for student_id, day in approved_days:
            item = rows[student_id]
            key = day.isoformat()
            status = item["days"].get(key)
            if status is None or status in ("present", "late"):
                continue
            if status == "absent":
                item["absent"] -= 1
            item["days"][key] = "leave" if status != "excused" else "leave_excused"

    return dict(detail=True, dates=dates,
                rows=sorted(rows.values(), key=lambda row: (row["name"].casefold(), str(row["id"]))))

class SheetExport(Scoped):
    room: UUID
    month: date
    revision: int = Field(ge=0)


def _sheet_csv(report):
    labels = {"present":"Present", "absent":"Absent", "late":"Late", "excused":"Excused",
              "leave":"Approved leave", "leave_excused":"Approved leave (excused)",
              "off":"Non-attendance day", "holiday":"Holiday", "unmarked":"Unmarked"}
    dates = [day.isoformat() for day in report["dates"]] if report["detail"] else []
    output = StringIO(newline="")
    writer = csv.writer(output, quoting=csv.QUOTE_ALL)
    writer.writerow(["Learner", "Present", "Late", "Absent", "Excused", *dates])
    for row in report["rows"]:
        # Keep a name on one line and prevent spreadsheet formula evaluation.
        name = " ".join(row["name"].split()).lstrip("\ufeff").lstrip()
        if name.startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠")):
            name = "'" + name
        days = row.get("days", {})
        writer.writerow([name, row["present"], row["late"], row["absent"], row["excused"],
                         *(labels[days[d]] if d in days else "" for d in dates)])
    return output.getvalue().encode("utf-8-sig")


@router.post("/sheet/export", response_class=Response, responses={200:{"content":{"text/csv":{}}}})
def export_sheet(p: SheetExport, expected: UUID = Header(alias="X-Tutor-Expected-Actor"),
                 db: Session = Depends(get_db), context: SchoolContext = Depends(manage)):
    if p.school_id != context.school_id or expected != context.user_id:
        raise HTTPException(403, "Account or school changed. Reload the workspace.")
    lock_school_read(db, context)
    policy = config(db, context.school_id)
    if not policy.attendance_export:
        raise HTTPException(403, "Attendance downloads are disabled.")
    if p.revision != policy.revision:
        raise HTTPException(409, "Settings changed. Reload the report.")
    report = _sheet(db, context.school_id, p.room, p.month, policy.attendance_detail)
    content = _sheet_csv(report)
    period = p.month.isoformat()[:7]
    record(db, context.school_id, context.user_id, "attendance.export_generated",
           dict(room=str(p.room), month=period, revision=policy.revision,
                detail=policy.attendance_detail, rows=len(report["rows"])))
    db.commit()
    return Response(content, media_type="text/csv", headers={
        "Cache-Control":"private, no-store", "X-Content-Type-Options":"nosniff",
        "X-Tutor-User-Id":str(context.user_id),
        "X-Tutor-Report-Scope":_report_scope(context.school_id, p.room, p.month),
        "Content-Disposition":f'attachment; filename="attendance-{period}.csv"'})
