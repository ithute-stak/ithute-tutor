"""School-bound applicant access. Only opaque, short-lived sessions reach the browser."""
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
import json
import secrets
from typing import Annotated
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import EmailStr, Field, model_validator
from sqlalchemy import func, text
from sqlalchemy.orm import Session

from database.session import bind_school, get_db
from database.multi_tenant_school_management.models import School, SchoolMembership, User
from database.multi_tenant_school_management.models.tutor_completion import AdmissionApplication as Application
from routes.admissions import MANAGERS
from routes.school_intake import Fields, manager, admin, limiter, _lock, _app, _settings
from routes.service.admission_register import registers
from routes.workspace_access import record
from utils.auth.local_school import digest
from utils.school_context import SchoolContext
from utils.school_date import school_today


router = APIRouter(prefix="/admissions/applicant", tags=["Applicant portal"])
Token = Annotated[str, Header(alias="X-Applicant-Session", max_length=120)]


class Policy(Fields):
    school_id: UUID
    revision: int = Field(ge=0)
    portal: bool = False
    draft_days: int | None = Field(None, gt=0, le=365)
    withdrawals: bool = False
    interviews: bool = False
    pass_mark: int | None = Field(None, ge=0, le=100)
    offer_days: int | None = Field(None, gt=0, le=365)

    @model_validator(mode="after")
    def compatible(self):
        if not self.portal and (self.draft_days or self.withdrawals):
            raise ValueError("Enable the applicant portal first.")
        if not self.interviews and self.pass_mark is not None:
            raise ValueError("Enable interviews first.")
        return self


def policy(db, sid):
    row = db.execute(text("SELECT revision,rules FROM applicant_policy WHERE school_id=:s"), {"s":sid}).first()
    return Policy(school_id=sid, revision=row.revision if row else 0, **(row.rules if row else {}))


def panel_members(db, sid):
    return db.query(User.id, User.username).join(SchoolMembership, SchoolMembership.user_id==User.id).filter(
        SchoolMembership.school_id==sid, SchoolMembership.is_active, SchoolMembership.role.in_(MANAGERS)).all()


@router.get("/settings")
def settings(db:Session=Depends(get_db), context:SchoolContext=Depends(manager)):
    sid = context.school_id
    from routes.schedule import rules
    from routes.rooms import rooms
    return dict(venues=[r.name for r in rooms(db,sid)],confirmed=rules(db,sid).confirmed_interviews,
                rules=policy(db,sid), zone=db.get(School,sid).timezone, actor=context.user_id,
                panel=[dict(id=k,name=v) for k,v in panel_members(db,sid)])


@router.put("/settings")
def configure(payload:Policy, db:Session=Depends(get_db), context:SchoolContext=Depends(admin)):
    sid = context.school_id
    if sid != payload.school_id:
        raise HTTPException(409,"School changed.")
    _lock(db,sid)
    if policy(db,sid).revision != payload.revision:
        raise HTTPException(409,"Reload the current settings.")
    data = payload.model_dump(mode="json",exclude={"revision","school_id"})
    db.execute(text("""INSERT INTO applicant_policy VALUES(:s,1,CAST(:data AS jsonb))
        ON CONFLICT(school_id) DO UPDATE SET revision=applicant_policy.revision+1,rules=excluded.rules"""),
        dict(s=sid,data=json.dumps(data)))
    if not payload.portal:
        db.execute(text("DELETE FROM applicant_access WHERE school_id=:s"),dict(s=sid))
    record(db,sid,context.user_id,"applicant.settings",data)
    result = policy(db,sid)
    db.commit()
    return result


def public_school(db,sid):
    bind_school(db,sid)
    school = db.query(School).filter_by(id=sid,is_registered=True,is_active=True).first()
    if not school:
        raise HTTPException(404,"School unavailable.")
    return school


@router.get("/{sid}/options")
def options(sid:UUID, db:Session=Depends(get_db)):
    school = public_school(db,sid)
    rules = policy(db,sid)
    return dict(name=school.name,portal=rules.portal,draft_days=rules.draft_days,withdrawals=rules.withdrawals)


class Address(Fields):
    email: EmailStr


class Verification(Address):
    code: str = Field(min_length=1,max_length=64)


def enabled(db,sid):
    public_school(db,sid)
    if not policy(db,sid).portal:
        raise HTTPException(404,"Applicant access is closed.")


@router.post("/{sid}/code")
@limiter.limit("6/minute")
def request_code(request:Request,sid:UUID,payload:Address,db:Session=Depends(get_db)):
    enabled(db,sid)
    db.execute(text("""INSERT INTO applicant_access(school_id,email,requested)
        VALUES(:s,:e,clock_timestamp()) ON CONFLICT(school_id,email) DO UPDATE SET
        requested=clock_timestamp(),pending=true,code_hash=NULL,attempts=0
        WHERE applicant_access.requested < now()-interval '1 minute'"""),dict(s=sid,e=payload.email.lower()))
    db.commit()
    return {"requested":True}


@router.post("/{sid}/verify")
@limiter.limit("12/minute")
def verify(request:Request,response:Response,sid:UUID,payload:Verification,db:Session=Depends(get_db)):
    enabled(db,sid)
    token = secrets.token_urlsafe(32)
    args = dict(s=sid,e=payload.email.lower(),code=digest(payload.code.upper()),token=digest(token))
    row = db.execute(text("""UPDATE applicant_access SET attempts=attempts+1
        WHERE school_id=:s AND email=:e AND attempts<5 AND code_until>clock_timestamp()
        RETURNING code_hash=:code"""),args).scalar()
    if not row:
        db.commit()
        raise HTTPException(400,"Check your code or request another one.")
    db.execute(text("""UPDATE applicant_access SET code_hash=NULL,code_until=NULL,
        session_hash=:token,session_until=clock_timestamp()+interval '30 minutes'
        WHERE school_id=:s AND email=:e"""),args)
    db.commit()
    response.headers["Cache-Control"]="no-store"
    return dict(token=token,email=args["e"])


def owner(db,sid,token):
    enabled(db,sid)
    email = db.scalar(text("""SELECT email FROM applicant_access WHERE school_id=:s
        AND session_hash=:token AND session_until>clock_timestamp()"""),dict(s=sid,token=digest(token)))
    if not email:
        raise HTTPException(401,"Verify your email again.")
    return email


def owned(db,sid,email):
    return db.query(Application).filter(Application.school_id==sid,func.lower(Application.guardian_email)==email,
                                         Application.intake["consent"].as_string()=="true")


@router.get("/{sid}/home")
def home(sid:UUID,token:Token,response:Response,db:Session=Depends(get_db)):
    email = owner(db,sid,token)
    response.headers["Cache-Control"]="private, no-store"
    drafts = db.execute(text("""SELECT id,revision,data,expires FROM applicant_drafts
        WHERE school_id=:s AND email=:e AND expires>now() ORDER BY expires DESC"""),dict(s=sid,e=email)).mappings().all()
    applications=[]
    for app in owned(db,sid,email).order_by(Application.created_at.desc()):
        meeting=app.intake.get("interview",{})
        status=app.status
        if status=="accepted" and app.intake.get("offer_until") and moment(app.intake["offer_until"])<=now():
            status="expired"
        applications.append(dict(id=app.id,status=status,year=app.intake.get("academic_year"),
            register=app.intake.get("register_name"),deadline=app.intake.get("offer_until") if status=="accepted" else None,
            interview={k:meeting[k] for k in ("start","minutes","venue","zone") if k in meeting}
            if app.status in ("submitted","under_review","waitlisted") else {}))
    return dict(drafts=drafts,applications=applications)


class Draft(Fields):
    id: UUID | None = None
    revision: int = Field(ge=0)
    register_id: UUID | None = None
    intake_revision: int
    fields: dict[Annotated[str,Field(pattern=r"^(applicant_first_name|applicant_last_name|date_of_birth|gender|nationality|guardian_name|guardian_phone|desired_grade_id|extra[0-9]{1,2})$")],
                 Annotated[str,Field(max_length=500)]] = Field(max_length=38)


@router.put("/{sid}/draft")
def save_draft(sid:UUID,payload:Draft,token:Token,db:Session=Depends(get_db)):
    bind_school(db,sid)
    _lock(db,sid)
    email=owner(db,sid,token)
    days=policy(db,sid).draft_days
    current=_settings(db,sid)
    if payload.register_id:
        reg=next((r for r,n in registers(db,sid) if r.id==payload.register_id and r.open_on(school_today(db,sid),n)),None)
        current=reg.model_dump() if reg else {}
    if not days or not current.get("enabled") or current.get("revision")!=payload.intake_revision:
        raise HTTPException(409,"The intake changed or draft saving is unavailable.")
    args=dict(s=sid,e=email,id=payload.id or uuid4(),rev=payload.revision,days=days,
              data=payload.model_dump_json(exclude={"id","revision"}))
    if payload.id:
        result=db.scalar(text("""UPDATE applicant_drafts SET data=CAST(:data AS jsonb),revision=revision+1,
            expires=now()+:days*interval '1 day' WHERE school_id=:s AND email=:e AND id=:id
            AND revision=:rev AND expires>now() RETURNING revision"""),args)
        if not result:
            raise HTTPException(409,"Draft changed or expired. Reopen your drafts.")
    else:
        if db.scalar(text("SELECT count(*) FROM applicant_drafts WHERE school_id=:s AND email=:e AND expires>now()"),args)>=20:
            raise HTTPException(409,"Remove an unused draft first.")
        db.execute(text("""INSERT INTO applicant_drafts VALUES(:s,:id,:e,1,CAST(:data AS jsonb),
                    now()+:days*interval '1 day')"""),args)
        result=1
    db.commit()
    return dict(id=args["id"],revision=result)


def remove_draft(db,sid,email,key,revision):
    if not db.scalar(text("""DELETE FROM applicant_drafts WHERE school_id=:s AND email=:e
        AND id=:id AND revision=:rev RETURNING id"""),dict(s=sid,e=email,id=key,rev=revision)):
        raise HTTPException(409,"Draft unavailable. Refresh your drafts.")


@router.delete("/{sid}/draft/{key}")
def discard(sid:UUID,key:UUID,revision:int,token:Token,db:Session=Depends(get_db)):
    remove_draft(db,sid,owner(db,sid,token),key,revision)
    db.commit()
    return {"discarded":True}


@router.post("/{sid}/withdraw/{key}")
def withdraw(sid:UUID,key:UUID,token:Token,db:Session=Depends(get_db)):
    bind_school(db,sid)
    _lock(db,sid)
    app=owned(db,sid,owner(db,sid,token)).filter_by(id=key).with_for_update().first()
    if not policy(db,sid).withdrawals or not app or app.status not in ("submitted","under_review","waitlisted"):
        raise HTTPException(409,"This application cannot be withdrawn.")
    app.status="withdrawn"
    db.commit()
    return {"status":"withdrawn"}


class Interview(Fields):
    start: datetime
    minutes: int = Field(gt=0,le=1440)
    venue: str = Field(min_length=1,max_length=120)
    panel: list[UUID] = Field(min_length=1,max_length=20)


def moment(value):
    return datetime.fromisoformat(value)


def now():
    return datetime.now(timezone.utc)


@router.put("/interview/{aid}")
def schedule(aid:UUID,payload:Interview,db:Session=Depends(get_db),context:SchoolContext=Depends(manager)):
    sid=context.school_id
    school=_lock(db,sid)
    app=_app(db,sid,aid)
    if not policy(db,sid).interviews or app.status not in ("submitted","under_review","waitlisted") or not (app.intake or {}).get("consent"):
        raise HTTPException(409,"Interviews are unavailable for this application.")
    if not set(payload.panel)<={k for k,_ in panel_members(db,sid)} or len(set(payload.panel))!=len(payload.panel):
        raise HTTPException(422,"Choose active admissions staff from this school.")
    school_today(db,sid)
    zone=ZoneInfo(school.timezone)
    if payload.start.tzinfo:
        raise HTTPException(422,"Use local school time.")
    start=payload.start.replace(tzinfo=zone).astimezone(timezone.utc)
    if start<=now() or start.astimezone(zone).replace(tzinfo=None)!=payload.start:
        raise HTTPException(422,"Choose a future school time.")
    end=start+timedelta(minutes=payload.minutes)
    from routes.schedule import check_venue
    from routes.rooms import key
    check_venue(db,sid,payload,end.astimezone(zone))
    item=payload.model_dump(mode="json")
    for (other,) in db.query(Application.intake).filter(Application.school_id==sid,Application.id!=aid,
            Application.status.in_(["submitted","under_review","waitlisted"]),
            Application.intake["interview"].as_string().isnot(None)):
        entry=other["interview"]
        if start<moment(entry["end"]) and moment(entry["start"])<end and (
                set(item["panel"]) & set(entry["panel"]) or key(entry["venue"])==key(payload.venue)):
            raise HTTPException(409,"A panel member or venue is already booked.")
    item.update(start=start.astimezone(zone).isoformat(),end=end.isoformat(),zone=school.timezone,
                scores={},pending=True,id=str(uuid4()))
    app.intake={**app.intake,"interview":item}
    record(db,sid,context.user_id,"admissions.interview",dict(application=str(aid),start=item["start"]))
    db.commit()
    return item


class Score(Fields):
    interview: UUID
    score: int = Field(ge=0,le=100,strict=True)


@router.put("/score/{aid}")
def score(aid:UUID,payload:Score,db:Session=Depends(get_db),context:SchoolContext=Depends(manager)):
    sid=context.school_id
    app=_app(db,sid,aid)
    item=(app.intake or {}).get("interview")
    actor=str(context.user_id)
    if not item or actor not in item["panel"]:
        raise HTTPException(403,"Only assigned interviewers can score.")
    if (not policy(db,sid).interviews or item["id"]!=str(payload.interview) or moment(item["start"])>now()
            or app.status not in ("submitted","under_review","waitlisted")):
        raise HTTPException(409,"Reload the application and check the interview time.")
    scores={**item["scores"],actor:payload.score}
    app.intake={**app.intake,"interview":{**item,"scores":scores}}
    record(db,sid,context.user_id,"admissions.score",dict(application=str(aid),interview=item["id"],score=payload.score))
    db.commit()
    return scores


def require_interview(db,app):
    mark=policy(db,app.school_id).pass_mark
    if mark is None:
        return
    item=app.intake.get("interview")
    if not item or set(item["panel"])!=set(item["scores"]) or sum(item["scores"].values())<mark*len(item["panel"]):
        raise HTTPException(409,"Complete all panel scores and meet the school interview pass mark.")


def deadline(db,app,verified):
    days=policy(db,app.school_id).offer_days if verified else None
    data=dict(app.intake)
    data.pop("offer_until",None)
    if days:
        data["offer_until"]=(now()+timedelta(days=days)).isoformat()
    app.intake=data


def expire(db,app):
    limit=(app.intake or {}).get("offer_until")
    if app.status!="accepted" or not limit or app.enrolled_student_id or now()<moment(limit):
        return False
    app.status="expired"
    db.execute(text("""UPDATE admission_mail SET code_pending=false,code_digest=NULL,code_expires=NULL
        WHERE school_id=:s AND application_id=:id AND status='accepted' AND decision IS NULL"""),
        dict(s=app.school_id,id=app.id))
    return True


def ensure_current(db,app):
    if expire(db,app):
        db.commit()
        raise HTTPException(409,"The admission offer has expired.")


def message(send,email,school,subject,body):
    msg=EmailMessage()
    msg["From"]="Ithute Tutor <tutor@ithute.co.ls>"
    msg["To"]=email
    msg["Subject"]=subject
    msg.set_content(" ".join(school.name.split())+"\n\n"+body)
    send(msg)


def process(db,sid,send):
    bind_school(db,sid)
    school=db.get(School,sid)
    db.execute(text("DELETE FROM applicant_drafts WHERE school_id=:s AND expires<=now()"),dict(s=sid))
    db.execute(text("DELETE FROM applicant_access WHERE school_id=:s AND requested<now()-interval '1 day'"),dict(s=sid))
    for app in db.query(Application).filter(Application.school_id==sid,Application.status=="accepted",
            Application.intake["offer_until"].as_string().isnot(None)).with_for_update(skip_locked=True):
        expire(db,app)
    db.commit()
    if not school.is_active or not school.is_registered:
        return
    for _ in range(25):
        email=db.scalar(text("""SELECT email FROM applicant_access WHERE school_id=:s AND pending
            AND requested>now()-interval '15 minutes' ORDER BY requested LIMIT 1 FOR UPDATE SKIP LOCKED"""),dict(s=sid))
        if not email:
            break
        code=secrets.token_hex(5).upper()
        db.execute(text("""UPDATE applicant_access SET pending=false,code_hash=:code,
            code_until=clock_timestamp()+interval '15 minutes' WHERE school_id=:s AND email=:e"""),
            dict(code=digest(code),s=sid,e=email))
        message(send,email,school,"Applicant portal verification",
                f"Sign-in code: {code}\nValid for 15 minutes. Do not share this code.")
        db.commit()
    for _ in range(25):
        app=db.query(Application).filter(Application.school_id==sid,
            Application.status.in_(["submitted","under_review","waitlisted"]),
            Application.intake["interview"]["pending"].as_string()=="true").with_for_update(skip_locked=True).first()
        if not app:
            break
        entry=app.intake["interview"]
        if moment(entry["start"])>now():
            message(send,app.guardian_email,school,"Admission interview",
                    f"Reference {app.id}\n{entry['start']} ({entry['zone']}) · {entry['minutes']} minutes\nVenue: {entry['venue']}")
        app.intake={**app.intake,"interview":{**entry,"pending":False}}
        db.commit()


@router.post("/{sid}/logout")
def logout(sid:UUID,token:Token,db:Session=Depends(get_db)):
    bind_school(db,sid)
    db.execute(text("""UPDATE applicant_access SET session_hash=NULL,session_until=NULL
       WHERE school_id=:s AND session_hash=:token"""),dict(s=sid,token=digest(token)))
    db.commit()
    return {"signed_out":True}
