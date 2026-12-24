"""School dashboard presentation. Destinations are resolved by the existing portals."""
from datetime import timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import Field, model_validator
from sqlalchemy import text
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


class Layout(Fields):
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
    attendance: bool = False
    days: int = Field(default=14,ge=1,le=90)
    show_motto: bool = True
    show_logo: bool = False

    @model_validator(mode="after")
    def validate_layouts(self):
        if set(self.layouts)!=set(OPTIONS) or not all(valid(v.priority,k) for k,v in self.layouts.items()):
            raise ValueError("Check the dashboard roles and their shortcuts.")
        return self


class Pins(Fields):
    school_id: UUID
    revision: int
    audience: Audience
    version: int = Field(ge=0)
    pins: list[str] = Field(max_length=20)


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
def view(response: Response,db: Session=Depends(get_db),ctx: SchoolContext=Depends(get_school_context)):
    response.headers["Cache-Control"]="private, no-store"
    policy = latest(db,ctx.school_id)
    key = audience(ctx)
    layout = policy.layouts[key]
    saved = personal(db,ctx) if layout.pins_enabled else dict(version=0,pins=[])
    today = school_today(db,ctx.school_id)
    trend = None
    if key=="admin" and policy.attendance:
        trend = db.execute(text("""SELECT attendance_date AS day, count(*) AS total,
             count(*) FILTER (WHERE status='present') AS present,
             count(*) FILTER (WHERE status='late') AS late,
             count(*) FILTER (WHERE status='excused') AS excused,
             count(*) FILTER (WHERE status='absent') AS absent
             FROM student_attendance WHERE school_id=:sid AND attendance_date BETWEEN :start AND :today
             GROUP BY attendance_date ORDER BY attendance_date"""),
             dict(sid=ctx.school_id,start=today-timedelta(days=policy.days-1),today=today)).mappings().all()
    return dict(audience=key,layout=layout,revision=policy.revision,today=today,trend=trend,
                days=policy.days,show_logo=policy.show_logo,show_motto=policy.show_motto,
                pins=saved["pins"],version=saved["version"])
