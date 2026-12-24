"""School dashboard presentation. Destinations are resolved by the existing portals."""
from datetime import timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import Field, model_validator
from sqlalchemy import text, or_
from database.multi_tenant_school_management.models import Notification, StudentEnrollment, ParentStudent
from sqlalchemy.orm import Session

from database.session import get_db
from routes.finance_management.planning import Fields
from routes.workspace_access import admins, lock_admins, record
from utils.school_context import SchoolContext, get_school_context
from utils.school_date import school_today

router = APIRouter(prefix="/workspace/dashboard", tags=["Dashboards"])
Audience = Literal["admin","teacher","student","family","staff"]
# Only identifiers, never user-supplied paths or markup.
OPTIONS = {
    "admin": "admissions students/attendance timetable results report-monitor payments access settings",
    "teacher": "attendance assessments marks timetable assignments paths skills notices",
    "student": "community courses assignments submissions quizzes practice attendance results timetable materials notices",
    "family": "attendance results fees timetable classwork notices",
    "staff": "",
}


Theme = Literal["light","dark","system"]
WIDGETS = {
    "admin": ["metrics","attendance","analysis","admissions","shortcuts","inbox"],
    "teacher": ["metrics","shortcuts","inbox"],
    "student": ["shortcuts","inbox"],
    "family": ["shortcuts","inbox"],
    "staff": ["metrics","inbox"],
}


class Layout(Fields):
    widgets: list[str] | None = Field(default=None,max_length=10)
    mobile: bool = True
    notifications: bool = True
    message: str = Field(default="",max_length=180)
    compact: bool = False
    pins_enabled: bool = True
    priority: list[str] = Field(default_factory=list,max_length=20)


def valid(items, audience):
    return len(items)==len(set(items)) and set(items)<=set(OPTIONS[audience].split())


class Settings(Fields):
    school_id: UUID
    revision: int = Field(ge=0)
    layouts: dict[Audience,Layout]
    theme: Theme = "system"
    personal_theme: bool = True
    analysis: bool = False
    admissions: bool = False
    attendance: bool = False
    days: int = Field(default=14,ge=1,le=90)
    show_motto: bool = True
    show_logo: bool = False

    @model_validator(mode="after")
    def validate_layouts(self):
        if set(self.layouts)!=set(OPTIONS) or not all(valid(v.priority,k) for k,v in self.layouts.items()):
            raise ValueError("Check the dashboard roles and their shortcuts.")
        for k,layout in self.layouts.items():
            items = layout.widgets
            if items is not None and (len(set(items))!=len(items) or not set(items)<=set(WIDGETS[k])):
                raise ValueError("Choose widgets for this portal.")
        return self


class Pins(Fields):
    school_id: UUID
    revision: int
    audience: Audience
    version: int = Field(ge=0)
    pins: list[str] = Field(max_length=20)


class Appearance(Fields):
    school_id: UUID
    revision: int
    theme: Theme | None


def audience(ctx):
    if ctx.is_platform_admin or ctx.role=="school_admin":
        return "admin"
    if ctx.role in ("parent","guardian"):
        return "family"
    if ctx.role in ("teacher","class_teacher"):
        return "teacher"
    if ctx.role in ("student","prefect"):
        return "student"
    return "staff"


def latest(db,sid):
    raw = db.scalar(text("""SELECT details FROM tutor_access_log WHERE school_id=:sid
        AND action='dashboard.settings' ORDER BY (details->>'revision')::int DESC LIMIT 1"""),dict(sid=sid))
    return Settings.model_validate(raw) if raw else Settings(school_id=sid,revision=0,layouts={k:Layout() for k in OPTIONS})


def personal(db,ctx):
    return db.scalar(text("""SELECT details FROM tutor_access_log WHERE school_id=:sid
        AND actor_id=:actor AND action='dashboard.pins' AND details->>'audience'=:audience
        ORDER BY (details->>'version')::int DESC LIMIT 1"""),
        dict(sid=ctx.school_id,actor=ctx.user_id,audience=audience(ctx))) or dict(version=0,pins=[])


def writable(db,ctx,cmd):
    if ctx.school_id!=cmd.school_id:
        raise HTTPException(403,"School changed. Reload this page.")
    lock_admins(db,ctx.school_id)
    policy = latest(db,ctx.school_id)
    if policy.revision!=cmd.revision:
        raise HTTPException(409,"Dashboard settings changed. Refresh before saving.")
    return policy


@router.get("/settings")
def settings(response: Response,db: Session=Depends(get_db),ctx: SchoolContext=Depends(admins)):
    response.headers["Cache-Control"]="private, no-store"
    return latest(db,ctx.school_id)


@router.put("/settings")
def configure(cmd: Settings,db: Session=Depends(get_db),ctx: SchoolContext=Depends(admins)):
    writable(db,ctx,cmd)
    saved = cmd.model_copy(update=dict(revision=cmd.revision+1))
    record(db,ctx.school_id,ctx.user_id,"dashboard.settings",saved.model_dump(mode="json"))
    db.commit()
    return saved


@router.put("/pins")
def pin(cmd: Pins,db: Session=Depends(get_db),ctx: SchoolContext=Depends(get_school_context)):
    policy = writable(db,ctx,cmd)
    key = audience(ctx)
    if key!=cmd.audience or not policy.layouts[key].pins_enabled or not valid(cmd.pins,key):
        raise HTTPException(403,"These pins are unavailable for your portal.")
    if personal(db,ctx)["version"]!=cmd.version:
        raise HTTPException(409,"Your pins changed. Refresh before saving.")
    data = dict(version=cmd.version+1,pins=cmd.pins,audience=key)
    record(db,ctx.school_id,ctx.user_id,"dashboard.pins",data)
    db.commit()
    return data


@router.get("")
def view(response: Response,db: Session=Depends(get_db),ctx: SchoolContext=Depends(get_school_context),summary: bool=True):
    response.headers["Cache-Control"]="private, no-store"
    policy = latest(db,ctx.school_id)
    key = audience(ctx)
    layout = policy.layouts[key]
    saved = personal(db,ctx) if layout.pins_enabled else dict(version=0,pins=[])
    if key=="student" and not enrolled(db,ctx):
        layout = layout.model_copy(update={"notifications":False, "pins_enabled":False})
        saved = dict(version=0,pins=[])
    if key=="family" and saved["pins"] and not db.query(ParentStudent.id).join(
            StudentEnrollment,StudentEnrollment.student_id==ParentStudent.student_id).filter(
            ParentStudent.school_id==ctx.school_id, ParentStudent.parent_id==ctx.user_id,
            StudentEnrollment.school_id==ctx.school_id, StudentEnrollment.is_current,
            StudentEnrollment.status=="active").first():
        saved = dict(saved,pins=[k for k in saved["pins"] if k=="notices"])
    today = school_today(db,ctx.school_id)
    trend = None
    widgets = WIDGETS[key] if layout.widgets is None else layout.widgets
    if summary and key=="admin" and policy.attendance and "attendance" in widgets:
        trend = db.execute(text("""SELECT attendance_date AS day, count(*) AS total,
             count(*) FILTER (WHERE status='present') AS present,
             count(*) FILTER (WHERE status='late') AS late,
             count(*) FILTER (WHERE status='excused') AS excused,
             count(*) FILTER (WHERE status='absent') AS absent
             FROM student_attendance WHERE school_id=:sid AND attendance_date BETWEEN :start AND :today
             GROUP BY attendance_date ORDER BY attendance_date"""),
             dict(sid=ctx.school_id,start=today-timedelta(days=policy.days-1),today=today)).mappings().all()
    analysis = None
    if summary and key=="admin" and policy.analysis and "analysis" in widgets:
        analysis = compare(db,ctx.school_id,today,policy.days)
    theme = db.scalar(text("""SELECT details->>'theme' FROM tutor_access_log
        WHERE school_id=:sid AND actor_id=:uid AND action='dashboard.theme'
        ORDER BY created_at DESC,id DESC LIMIT 1"""),dict(sid=ctx.school_id,uid=ctx.user_id)) if policy.personal_theme else None
    admissions = None
    if summary and key=="admin" and policy.admissions and "admissions" in widgets:
        admissions = dict(db.execute(text("""SELECT status,count(*) FROM admission_applications
            WHERE school_id=:sid GROUP BY status ORDER BY count(*) DESC,status"""),
            dict(sid=ctx.school_id)).all())
    return dict(audience=key,layout=layout,admissions=admissions,widgets=widgets,revision=policy.revision,today=today,trend=trend,
                theme=policy.theme,override=theme,personal_theme=policy.personal_theme,analysis=analysis,
                days=policy.days,show_logo=policy.show_logo,show_motto=policy.show_motto,
                pins=saved["pins"],version=saved["version"])


def compare(db,sid,today,days):
    # Include only recorded daily marks. Missing register days are not absences.
    rows = db.execute(text('''SELECT attendance_date>=:start AS current_period,
        count(*) AS marks, count(DISTINCT student_id) AS learners,
        count(DISTINCT attendance_date) AS days,
        count(*) FILTER (WHERE status='absent') AS absent,
        count(*) FILTER (WHERE status='late') AS late,
        count(*) FILTER (WHERE status='present') AS present,
        count(*) FILTER (WHERE status='excused') AS excused
        FROM student_attendance WHERE school_id=:sid AND attendance_date BETWEEN :prior AND :today
        GROUP BY 1'''),dict(sid=sid,start=today-timedelta(days=days-1),
                          prior=today-timedelta(days=2*days-1),today=today)).mappings()
    result = {}
    for row in rows:
        values = dict(row)
        name = "current" if values.pop("current_period") else "previous"
        result[name] = values
    return result


@router.put("/theme")
def appearance(cmd: Appearance,db: Session=Depends(get_db),ctx: SchoolContext=Depends(get_school_context)):
    policy = writable(db,ctx,cmd)
    if not policy.personal_theme:
        raise HTTPException(403,"This school manages appearance.")
    record(db,ctx.school_id,ctx.user_id,"dashboard.theme",dict(theme=cmd.theme))
    db.commit()
    return dict(override=cmd.theme)


def enrolled(db,ctx):
    return db.query(StudentEnrollment.id).filter_by(
        school_id=ctx.school_id,student_id=ctx.user_id,is_current=True,status="active").first()


def inbox(db,ctx):
    sid = ctx.school_id
    if not latest(db,sid).layouts[audience(ctx)].notifications:
        raise HTTPException(403,"This portal's notification centre is disabled.")
    if audience(ctx)=="student" and not db.query(StudentEnrollment.id).filter_by(
            school_id=sid,student_id=ctx.user_id,is_current=True,status="active").first():
        raise HTTPException(403,"An active enrolment is required.")
    return db.query(Notification).filter_by(school_id=sid,user_id=ctx.user_id)


@router.get("/inbox")
def messages(response: Response, search: str="", unread: bool=False, page: int=0,
             db: Session=Depends(get_db),ctx: SchoolContext=Depends(get_school_context)):
    response.headers["Cache-Control"]="private, no-store"
    if len(search)>100 or not 0<=page<=100000:
        raise HTTPException(422,"Check the search term or page.")
    query = inbox(db,ctx)
    count = query.filter(Notification.is_read.is_(False)).count()
    if unread:
        query = query.filter(Notification.is_read.is_(False))
    if search.strip():
        query = query.filter(or_(Notification.title.icontains(search.strip(),autoescape=True),
                                 Notification.message.icontains(search.strip(),autoescape=True)))
    rows = query.order_by(Notification.created_at.desc(),Notification.id.desc()).offset(page*20).limit(21).all()
    return dict(unread=count,more=len(rows)>20,items=[dict(id=n.id,title=n.title,message=n.message,
                read=n.is_read,created=n.created_at) for n in rows[:20]])


class Read(Fields):
    school_id: UUID
    ids: list[UUID] = Field(min_length=1,max_length=20)
    read: bool


@router.put("/inbox")
def change_read(cmd: Read,db: Session=Depends(get_db),ctx: SchoolContext=Depends(get_school_context)):
    if cmd.school_id!=ctx.school_id:
        raise HTTPException(403,"School changed. Reload the inbox.")
    rows = inbox(db,ctx).filter(Notification.id.in_(cmd.ids)).order_by(Notification.id).with_for_update().all()
    if len(rows)!=len(set(cmd.ids)):
        raise HTTPException(404,"Notification unavailable.")
    for row in rows:
        row.is_read = cmd.read
    db.commit()
    return dict(updated=len(rows))
