"""School intake, private evidence, placement and verified family access."""
import json
import secrets
from datetime import date, datetime, timezone
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Request, Response, UploadFile
from pydantic import BaseModel, ConfigDict, EmailStr, Field, ValidationError, model_validator
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy import func, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database.config.config import settings
from database.session import bind_school, get_db
from database.multi_tenant_school_management.models import (
    Class, Grade, Parent, ParentStudent, Person, School, SchoolClass, SchoolMembership,
    Student, StudentEnrollment, User,
)
from database.multi_tenant_school_management.models.tutor_completion import AdmissionApplication as Application
from routes.admissions import MANAGERS, private_applications
from routes.service.admission_register import Register, registers
from routes.service.school_actions import check_membership_after_lock, lock_school_read, verified_roles
from routes.service.student_number import StudentAdmissionNumberService as Numbers
from routes.service.intake_calendar import years, target_year, period
from routes.workspace_access import record
from utils.auth.local_school import digest
from utils.school_context import SchoolContext
from utils.school_date import school_today

router = APIRouter(prefix="/admissions", tags=["School intake"])
limiter = Limiter(key_func=get_remote_address)
manager = verified_roles(*MANAGERS)
PLACEMENT_ROLES = ("school_admin", "principal", "vice_principal")
admin = verified_roles(*PLACEMENT_ROLES)
MAX_BYTES = 2 * 1024 * 1024
DEFAULT = ["Proof of birth", "Guardian identification"]


class Fields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Settings(Fields):
    academic_year_id: UUID | None = None
    school_id: UUID
    enabled: bool
    checklist: list[str] = Field(min_length=1, max_length=4)
    revision: int = Field(ge=0)

    @model_validator(mode="after")
    def unique(self):
        if any(not 2 <= len(v) <= 80 for v in self.checklist) or len(set(v.casefold() for v in self.checklist)) != len(self.checklist):
            raise ValueError("Use distinct document names.")
        return self


class ApplicationForm(Fields):
    draft_id: UUID | None = None
    draft_revision: int | None = None
    register_id: UUID | None = None
    answers: list[str] = Field(default_factory=list, max_length=30)
    academic_year_id: UUID | None = None
    applicant_first_name: str = Field(min_length=1,max_length=100)
    applicant_last_name: str = Field(min_length=1,max_length=100)
    date_of_birth: date
    gender: Literal["male","female","other"]
    nationality: str = Field(min_length=1,max_length=100)
    guardian_name: str = Field(min_length=2,max_length=200)
    guardian_email: EmailStr
    guardian_phone: str = Field(pattern=r"^\+?[0-9]{8,15}$")
    desired_grade_id: UUID
    revision: int
    consent: Literal[True]


class Review(Fields):
    expected_status: Literal["pending", "verified", "rejected"] | None = None
    status: Literal["verified","rejected"]
    reason: str = Field(default="",max_length=300)


class Placement(Fields):
    school_id: UUID
    verified_guardian: Literal[True]
    class_id: UUID | None = None


def _settings(db,sid):
    row = db.execute(text("SELECT enabled,checklist,revision,academic_year_id FROM school_intakes WHERE school_id=:s"),
                     {"s":sid}).mappings().first()
    return dict(row) if row else dict(enabled=False,checklist=DEFAULT,revision=0,academic_year_id=None)


def _rooms(db,sid):
    return db.query(Class,Grade).join(Grade,Class.grade_id==Grade.id).join(
        SchoolClass,SchoolClass.class_id==Class.id).filter(SchoolClass.school_id==sid)


def _options(db,school,public=False):
    grades = {g.id:g.name for _,g in _rooms(db,school.id).order_by(Grade.name)}
    config = _settings(db,school.id)
    choices = [dict(id=y.id,name=y.name,start=y.start_date,end=y.end_date) for y in years(db,school.id)]
    selected = next((y for y in choices if y["id"]==config["academic_year_id"]),None)
    today = school_today(db, school.id)
    available = {year["id"]: year for year in choices}
    entries = []
    for register, received in registers(db, school.id):
        active = (school.is_registered and school.is_active and register.academic_year_id in available
                  and register.open_on(today, received) and bool(set(register.grade_ids) & grades.keys()))
        if public and not active:
            continue
        item = register.model_dump()
        if public:
            item.pop("capacity")
            for question in item["questions"]:
                question.pop("eligibility", None)
        else:
            item.update(received=received)
        entries.append(dict(**item, active=active, year=available.get(register.academic_year_id)))
    if public and not (selected and config["enabled"]):
        if not entries:
            raise HTTPException(404, "Applications are closed or the school link is unavailable.")
        config = dict(enabled=False, checklist=[], revision=0, academic_year_id=None)
        selected = None
    if public:
        allowed = set(grades) if selected else {g for item in entries for g in item["grade_ids"]}
        grades = {k:v for k,v in grades.items() if k in allowed}
    return dict(school=school.name,year=selected,years=[] if public else choices,
                grades=[dict(id=k,name=v) for k,v in grades.items()], registers=entries, **config)


def staff_writer(authorize):
    def writer(response: Response, context: SchoolContext = Depends(authorize)) -> SchoolContext:
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Tutor-User-Id"] = str(context.user_id)
        return context
    return writer


@router.put("/registers")
def save_register(payload:Register, db:Session=Depends(get_db), context:SchoolContext=Depends(staff_writer(admin))):
    sid = context.school_id
    if payload.school_id != sid:
        raise HTTPException(409, "School changed. Reload admissions.")
    school = _lock(db, sid)
    check_membership_after_lock(db, context)
    existing = registers(db, sid)
    current = next((r for r, _ in existing if r.id == payload.id), None)
    if (payload.id and not current) or payload.revision != (current.revision if current else 0):
        raise HTTPException(409, "Register changed. Reload admissions.")
    if any(r.name.casefold() == payload.name.casefold() and r.id != payload.id for r, _ in existing):
        raise HTTPException(409, "Use a different register name.")
    if payload.enabled and not (school.is_registered and school.is_active):
        raise HTTPException(409, "Verify this school before opening a register.")
    target_year(db, sid, payload.academic_year_id)
    if not set(payload.grade_ids) <= {g.id for _, g in _rooms(db, sid)}:
        raise HTTPException(422, "Select grades with classes at this school.")
    definition = payload.model_dump_json(exclude={"id","school_id","revision"})
    params = dict(s=sid, key=payload.id or uuid4(), rev=payload.revision+1, data=definition)
    if current:
        db.execute(text("""UPDATE admission_registers SET revision=:rev, definition=CAST(:data AS jsonb)
            WHERE school_id=:s AND id=:key"""), params)
    else:
        db.execute(text("""INSERT INTO admission_registers (school_id,id,revision,definition)
            VALUES (:s,:key,:rev,CAST(:data AS jsonb))"""), params)
    record(db,sid,context.user_id,"admissions.register",
           {"register_id":str(params["key"]),"revision":params["rev"],"enabled":payload.enabled})
    result = _options(db,school)
    db.commit()
    return result


def _lock(db,sid):
    return db.query(School).filter_by(id=sid).populate_existing().with_for_update().one()


@router.get("/intake")
def intake(db:Session=Depends(get_db),context:SchoolContext=Depends(private_applications)):
    return _options(db,db.get(School,context.school_id))


@router.put("/intake")
def configure(payload:Settings,db:Session=Depends(get_db),context:SchoolContext=Depends(staff_writer(admin))):
    sid=context.school_id
    if payload.school_id!=sid:
        raise HTTPException(409,"School changed. Reload admissions.")
    school=_lock(db,sid)
    check_membership_after_lock(db, context)
    if _settings(db,sid)["revision"]!=payload.revision:
        raise HTTPException(409,"Settings changed. Reload admissions.")
    if payload.enabled and (not school.is_registered or not school.is_active or not _rooms(db,sid).first()):
        raise HTTPException(409,"Verify the school and set up classes before opening intake.")
    if payload.enabled or payload.academic_year_id:
        payload.academic_year_id = target_year(db,sid,payload.academic_year_id).id
    db.execute(text("""INSERT INTO school_intakes(school_id,enabled,checklist,academic_year_id)
        VALUES (:s,:enabled,CAST(:labels AS jsonb),:year)
        ON CONFLICT(school_id) DO UPDATE SET enabled=excluded.enabled,checklist=excluded.checklist,
        academic_year_id=excluded.academic_year_id,revision=school_intakes.revision+1"""),dict(year=payload.academic_year_id,s=sid,enabled=payload.enabled,labels=json.dumps(payload.checklist)))
    record(db,sid,context.user_id,"admissions.settings",payload.model_dump(mode="json"))
    result = _options(db,school)
    db.commit()
    return result


def _public(db,sid,lock=False):
    school=db.query(School).filter_by(id=sid,is_active=True,is_registered=True)
    item=(school.with_for_update() if lock else school).first()
    if item:
        bind_school(db,sid)
        return item
    raise HTTPException(404,"Applications are closed or the school link is unavailable.")


@router.get("/public/{school_id}")
def public_options(school_id:UUID,db:Session=Depends(get_db)):
    return _options(db,_public(db,school_id),public=True)


def _read(upload):
    data=upload.file.read(MAX_BYTES+1)
    for magic,kind in [(b"%PDF-","pdf"),(b"\x89PNG\r\n\x1a\n","png"),(b"\xff\xd8\xff","jpg")]:
        if data.startswith(magic) and len(data)<=MAX_BYTES:
            return kind,data
    raise HTTPException(422,"Use PDF, JPEG or PNG up to 2 MB per file.")


def _store(db,app,label,kind,data):
    db.execute(text("""INSERT INTO application_evidence(id,school_id,application_id,label,kind,content)
        VALUES (:id,:sid,:app,:label,:kind,:data)"""),
        dict(id=uuid4(),sid=app.school_id,app=app.id,label=label,kind=kind,data=data))


def _submit(db,sid,form,files,actor=None):
    snapshot = {}
    register = None
    if form.register_id:
        register = next((r for r, count in registers(db, sid) if r.id == form.register_id
                         and r.open_on(school_today(db, sid), count)), None)
        if not register:
            raise HTTPException(409, "Register unavailable or full. Reload admissions.")
        config = register.model_dump()
    else:
        config = _settings(db,sid)
        if form.answers or (not actor and not (config["enabled"] and config["academic_year_id"])):
            raise HTTPException(404, "Applications are closed or the school link is unavailable.")
    if form.revision!=config["revision"] or len(files)!=len(config["checklist"]):
        raise HTTPException(409,"Reload the checklist and supply every required document.")
    if form.date_of_birth>school_today(db,sid) or not _rooms(db,sid).filter(Grade.id==form.desired_grade_id).first():
        raise HTTPException(422,"Check the date of birth and selected grade.")
    year=target_year(db,sid,config["academic_year_id"])
    if form.academic_year_id != year.id:
        raise HTTPException(409,"The intake year has changed. Reload the application.")
    if register:
        flags = register.validate_answers(form, year.start_date)
        snapshot = dict(register_id=str(register.id), register_name=register.name, revision=register.revision,
                        definition=register.model_dump(mode="json"), answers=form.answers, review_questions=flags)
    duplicate=db.query(Application).filter(
        Application.school_id==sid, Application.status.notin_(["rejected","withdrawn"]),
        func.lower(Application.applicant_first_name)==form.applicant_first_name.lower(),
        func.lower(Application.applicant_last_name)==form.applicant_last_name.lower(),
        Application.date_of_birth==form.date_of_birth,
        func.lower(Application.guardian_email)==form.guardian_email.lower()).first()
    if duplicate:
        raise HTTPException(409,"Unable to submit another matching application. Contact the school.")
    fields=form.model_dump(exclude={"draft_id","draft_revision","register_id","answers","gender","nationality","revision","consent","academic_year_id"})
    fields["guardian_email"]=form.guardian_email.lower()
    app=Application(school_id=sid,**fields,intake=dict(**snapshot,academic_year_id=str(year.id),academic_year=year.name,gender=form.gender,nationality=form.nationality,
        checklist=config["checklist"],source="staff" if actor else "online",consent=True))
    db.add(app)
    db.flush()
    for label,(kind,data) in zip(config["checklist"],files):
        _store(db,app,label,kind,data)
    ref=app.id
    if actor:
        record(db,sid,actor,"admissions.received",{"application":str(ref)})
    db.commit()
    return {"reference":ref,"status":"submitted"}


def _parse(details,documents):
    try:
        form=ApplicationForm.model_validate_json(details)
    except ValidationError:
        raise HTTPException(422,"Check the learner details, guardian contact and consent.") from None
    if len(documents)>4:
        raise HTTPException(422,"Too many documents.")
    return form,[_read(f) for f in documents]


@router.post("/public/{school_id}",status_code=201)
@limiter.limit("10/hour")
def apply_online(request:Request,school_id:UUID,details:str=Form(...),
                 documents:list[UploadFile]=File(...),db:Session=Depends(get_db)):
    form,files=_parse(details,documents)
    _public(db,school_id,True)
    if form.draft_id:
        from routes.applicant import owner,remove_draft
        email=owner(db,school_id,request.headers.get("X-Applicant-Session",""))
        if email!=form.guardian_email.lower():
            raise HTTPException(409,"Use the verified email for this draft.")
        remove_draft(db,school_id,email,form.draft_id,form.draft_revision)
    return _submit(db,school_id,form,files)


@router.post("/assisted/{school_id}",status_code=201)
def assisted(school_id:UUID,details:str=Form(...),documents:list[UploadFile]=File(...),
             db:Session=Depends(get_db),context:SchoolContext=Depends(staff_writer(manager))):
    if school_id!=context.school_id:
        raise HTTPException(409,"School changed.")
    form,files=_parse(details,documents)
    _lock(db,school_id)
    check_membership_after_lock(db, context)
    return _submit(db,school_id,form,files,context.user_id)


def _app(db,sid,aid):
    app=db.query(Application).filter_by(school_id=sid,id=aid).with_for_update().first()
    if not app:
        raise HTTPException(404,"Application unavailable.")
    return app


def _files(db,app):
    return db.execute(text("""SELECT id,label,kind,status,reason,reviewed_at FROM application_evidence
        WHERE school_id=:s AND application_id=:a ORDER BY label"""),dict(s=app.school_id,a=app.id)).mappings().all()


def verified(db, app, reviewed_document_ids=None):
    files = _files(db, app)
    # The decision holds the same application row lock as review and replacement.
    # A replaced file may already have been verified again in another tab.
    if reviewed_document_ids is not None and sorted(reviewed_document_ids) != sorted(f["id"] for f in files):
        raise HTTPException(409, "Supporting documents changed. Reload and review them before approval.")
    if (not files or any(f["status"] != "verified" for f in files)
            or sorted(f["label"] for f in files) != sorted(app.intake["checklist"])):
        raise HTTPException(409,"Verify every document before approval.")


ExpectedReviewer = Annotated[UUID | None, Header(alias="X-Tutor-Expected-Reviewer")]


def check_reviewer(context, expected):
    if expected is not None and expected != context.user_id:
        raise HTTPException(403, "Reviewer account changed. Reload admissions.")


@router.get("/file/{aid}")
def evidence(aid:UUID,db:Session=Depends(get_db),context:SchoolContext=Depends(private_applications),
             expected: ExpectedReviewer = None):
    check_reviewer(context, expected)
    return _files(db,_app(db,context.school_id,aid))


@router.get("/file/{aid}/{fid}")
def download(aid:UUID,fid:UUID,db:Session=Depends(get_db),context:SchoolContext=Depends(private_applications),
             expected: ExpectedReviewer = None):
    check_reviewer(context, expected)
    row=db.execute(text("""SELECT kind,content FROM application_evidence
        WHERE school_id=:s AND application_id=:a AND id=:f"""),dict(s=context.school_id,a=aid,f=fid)).first()
    if not row:
        raise HTTPException(404,"File unavailable.")
    return Response(bytes(row.content),media_type="application/octet-stream",headers={
        "Content-Disposition":f'attachment; filename="document-{fid}.{row.kind}"',
        "Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff",
        "X-Tutor-User-Id":str(context.user_id)})


@router.put("/file/{aid}/{fid}")
def review(aid:UUID,fid:UUID,payload:Review,db:Session=Depends(get_db),context:SchoolContext=Depends(manager),
           expected: ExpectedReviewer = None):
    check_reviewer(context, expected)
    lock_school_read(db, context)
    app=_app(db,context.school_id,aid)
    if app.status not in ("submitted","under_review","waitlisted") or (
        payload.status=="rejected" and not payload.reason):
        raise HTTPException(409,"Reopen the review or supply a reason for rejection.")
    # Check the exact document under lock, including a change by another reviewer.
    if payload.expected_status is not None:
        current = db.scalar(text("""SELECT status FROM application_evidence
            WHERE id=:id AND school_id=:sid AND application_id=:aid FOR UPDATE"""),
            dict(id=fid, sid=context.school_id, aid=aid))
        if current is None:
            raise HTTPException(404, "Document unavailable.")
        if current != payload.expected_status:
            raise HTTPException(409, "Document review changed. Reload documents before deciding.")
    result=db.execute(text("""UPDATE application_evidence SET status=:status,reason=:reason,reviewer=:actor,
        reviewed_at=now() WHERE id=:id AND school_id=:s AND application_id=:a"""),
        dict(id=fid,s=context.school_id,a=aid,actor=context.user_id,status=payload.status,reason=payload.reason))
    if not result.rowcount:
        raise HTTPException(404,"Document unavailable.")
    if app.status=="submitted":
        app.status="under_review"
    record(db,context.school_id,context.user_id,"admissions.document",dict(id=str(fid),status=payload.status))
    db.commit()
    return {"status":payload.status}


@router.post("/file/{aid}/{fid}")
def replace(aid:UUID,fid:UUID,document:UploadFile=File(...),db:Session=Depends(get_db),
            context:SchoolContext=Depends(manager), expected: ExpectedReviewer = None):
    check_reviewer(context, expected)
    kind,data=_read(document)
    lock_school_read(db, context)
    app=_app(db,context.school_id,aid)
    if app.status not in ("submitted","under_review","waitlisted"):
        raise HTTPException(409,"Reopen the review first.")
    # A reviewer holding the old URL must never approve different bytes.
    replacement = uuid4()
    result = db.execute(text("""UPDATE application_evidence
        SET id=:replacement, status='pending', kind=:kind, content=:data,
            reviewer=NULL, reviewed_at=NULL, reason=NULL
        WHERE id=:id AND school_id=:s AND application_id=:a AND status='rejected'"""),
        dict(id=fid, replacement=replacement, s=context.school_id, a=aid, kind=kind, data=data))
    if not result.rowcount:
        raise HTTPException(409, "Only the current rejected document can be replaced. Reload the application.")
    record(db, context.school_id, context.user_id, "admissions.replaced",
           dict(id=str(fid), replacement=str(replacement), application=str(aid)))
    db.commit()
    return {"status": "pending", "id": replacement}


def _application_year(db,app):
    key=app.intake.get("academic_year_id") if app.intake else None
    return target_year(db,app.school_id,key or _settings(db,app.school_id)["academic_year_id"])


def _available(db,app):
    year=_application_year(db,app)
    rooms=_rooms(db,app.school_id).filter(Grade.id==app.desired_grade_id).order_by(
        Class.id).with_for_update(of=SchoolClass).all()
    available=[]
    for room,grade in rooms:
        limit=db.query(SchoolClass.capacity).filter_by(school_id=app.school_id,class_id=room.id).scalar()
        used=db.query(StudentEnrollment).filter_by(school_id=app.school_id,class_id=room.id).filter(
            (StudentEnrollment.is_current.is_(True) | (StudentEnrollment.status=="scheduled")),
            ((StudentEnrollment.academic_year_id==year.id) | StudentEnrollment.academic_year_id.is_(None))).count()
        if used<limit:
            available.append(dict(id=room.id,name=f"{grade.name} · {room.name}",free=limit-used,used=used))
    return sorted(available,key=lambda r:(r["used"],r["name"],str(r["id"])))


def approval(db, app, reviewed_document_ids=None):
    verified(db, app, reviewed_document_ids)
    if not app.intake.get("academic_year_id"):
        year=_application_year(db,app)
        app.intake={**app.intake,"academic_year_id":str(year.id),"academic_year":year.name}
    return "accepted" if _available(db,app) else "waitlisted"


# Keep the read and atomic renewal scoped to the same unclaimed school account.
# Only its expiry crosses the wire. Never return an invitation or its digest on GET.
_PENDING_GUARDIAN = """
    users u JOIN (
        SELECT school_id,parent_id,student_id FROM parent_students
        UNION ALL
        SELECT school_id,scheduled_guardian_id,student_id FROM student_enrollments WHERE status='scheduled'
    ) l ON l.parent_id=u.id
    JOIN school_memberships m ON m.user_id=u.id AND m.school_id=l.school_id
    WHERE t.user_id=u.id AND u.channel='local_school' AND u.auth_user_id IS NULL
    AND u.school_id=:s AND u.role='guardian' AND l.school_id=:s AND l.student_id=:student
    AND m.is_active AND m.role='guardian' AND t.email=:email AND t.enabled
    AND t.password_hash IS NULL AND t.invite_digest IS NOT NULL
"""


def _guardian_scope(app):
    return dict(s=app.school_id, student=app.enrolled_student_id, email=app.guardian_email)


@router.get("/placement/{aid}")
def placement(aid:UUID,db:Session=Depends(get_db),context:SchoolContext=Depends(private_applications),
              expected: ExpectedReviewer = None):
    check_reviewer(context, expected)
    app=_app(db,context.school_id,aid)
    if app.enrolled_student_id:
        e=db.query(StudentEnrollment).filter_by(school_id=app.school_id,student_id=app.enrolled_student_id).order_by(
            StudentEnrollment.start_date.desc()).first()
        student=db.get(Student,app.enrolled_student_id)
        result = dict(start=e.start_date if e else None, scheduled=bool(e and e.status=="scheduled"),
                      number=student.admission_number if student else None,
                      room=e.classroom.name if e and e.classroom else None)
        if app.intake and app.status=="enrolled" and (context.is_platform_admin or context.role in PLACEMENT_ROLES):
            expiry = db.scalar(text("SELECT t.invite_expires FROM tutor_local_accounts t, " + _PENDING_GUARDIAN),
                               _guardian_scope(app))
            if expiry is not None:
                result["invite_expires"] = expiry
        return result
    year=_application_year(db,app)
    return {"rooms":_available(db,app),"year":year.name,"start":max(school_today(db,app.school_id),year.start_date)}


def _guardian(db,app,actor):
    sid=app.school_id
    account=db.execute(text("""SELECT user_id,enabled,password_hash IS NOT NULL AS activated
        FROM tutor_local_accounts WHERE email=:email FOR UPDATE"""),{"email":app.guardian_email}).first()
    link=None
    if account:
        guardian=db.get(User,account.user_id)
        if (not account.enabled or not guardian or guardian.id==actor or
            (not account.activated and (actor or guardian.school_id != sid)) or
            guardian.channel!="local_school" or guardian.auth_user_id or guardian.role.value not in ("guardian","parent")):
            raise HTTPException(409,"Guardian address unavailable. Resolve the existing account with the school office.")
        membership=db.query(SchoolMembership).filter_by(school_id=sid,user_id=guardian.id).with_for_update().first()
        if not account.activated:
            if not membership or membership.role != "guardian":
                raise HTTPException(409,"Contact the school about your guardian invitation.")
            link=True
        if membership and (not membership.is_active or membership.role not in ("guardian","parent")):
            raise HTTPException(409,"Resolve the existing school membership first.")
    else:
        guardian=User(username=app.guardian_name,email=f"guardian-{uuid4().hex}@local.tutor.ithute.co.ls",
                      role="guardian",school_id=sid,channel="local_school")
        db.add(guardian)
        db.flush()
        token=secrets.token_urlsafe(32)
        db.execute(text("""INSERT INTO tutor_local_accounts(user_id,email,invite_digest,invite_expires)
            VALUES (:uid,:email,:invite,now()+interval '24 hours')"""),
            dict(uid=guardian.id,email=app.guardian_email,invite=digest(token)))
        link=settings.TUTOR_FRONTEND_URL.rstrip("/")+"/login#invite="+token
        membership=None
    if not membership:
        db.add(SchoolMembership(school_id=sid,user_id=guardian.id,role="guardian",is_active=True))
        db.flush()
    if not db.get(Parent,guardian.id):
        db.add(Parent(id=guardian.id))
        db.flush()
    return guardian.id,link


@router.post("/placement/{aid}")
def enrol(aid:UUID,payload:Placement,response:Response,db:Session=Depends(get_db),
          context:SchoolContext=Depends(admin), expected: ExpectedReviewer = None):
    check_reviewer(context, expected)
    sid=context.school_id
    if payload.school_id!=sid:
        raise HTTPException(409,"School changed.")
    _lock(db,sid)
    check_membership_after_lock(db, context)
    app=_app(db,sid,aid)
    return _place(db, app, response, context.user_id, payload.class_id)


def _place(db, app, response, actor, class_id=None):
    sid, aid = app.school_id, app.id
    if not app.intake or app.status!="accepted" or app.enrolled_student_id:
        raise HTTPException(409,"Approve the application before enrolling.")
    from routes.applicant import ensure_current
    ensure_current(db,app)
    verified(db,app)
    options=_available(db,app)
    if not options:
        app.status="waitlisted"
        if actor:
            record(db,sid,actor,"admissions.full",{"application":str(aid)})
        db.commit()
        return {"status":"waitlisted"}
    room=next((r for r in options if r["id"]==class_id),None) if class_id else options[0]
    if not room:
        raise HTTPException(409,"That class is full or unavailable. Refresh the available places.")
    year=_application_year(db,app)
    today=school_today(db,sid)
    start,term=period(db,sid,year,today)
    scheduled=start>today
    duplicate=db.query(StudentEnrollment).join(Person,Person.id==StudentEnrollment.student_id).filter(
        StudentEnrollment.school_id==sid, (StudentEnrollment.is_current.is_(True) | (StudentEnrollment.status=="scheduled")),
        Person.date_of_birth==app.date_of_birth,func.lower(Person.first_name)==app.applicant_first_name.lower(),
        func.lower(Person.last_name)==app.applicant_last_name.lower()).first()
    if duplicate:
        raise HTTPException(409,"A matching learner is already enrolled. Check the student register.")
    try:
        guardian,link=_guardian(db,app,actor)
        number=Numbers.generate_admission_number(db,sid,commit=False,admission_year=year.start_date.year)
        Numbers.claim(db,sid,number,admission_year=year.start_date.year)
        learner=User(username=f"{app.applicant_first_name} {app.applicant_last_name}",
            email=f"learner-{uuid4().hex}@local.tutor.ithute.co.ls",role="student",school_id=sid,channel="students")
        db.add(learner)
        db.flush()
        uid=learner.id
        db.add(SchoolMembership(user_id=uid,school_id=sid,role="student",is_active=True,is_default=True))
        db.flush()
        db.add(Person(id=uid,first_name=app.applicant_first_name,last_name=app.applicant_last_name,
            date_of_birth=app.date_of_birth,nationality=app.intake["nationality"],gender=app.intake["gender"]))
        db.add(Student(id=uid,admission_number=number,class_id=None if scheduled else room["id"]))
        db.flush()
        db.add(StudentEnrollment(scheduled_guardian_id=guardian if scheduled else None,student_id=uid,school_id=sid,class_id=room["id"],start_date=start,
            academic_year_id=year.id,academic_year=year.name,term_id=term.id if term else None,
            term=term.name if term else None,is_current=not scheduled,status="scheduled" if scheduled else "active"))
        db.flush()
        if not scheduled:
            db.add(ParentStudent(school_id=sid,parent_id=guardian,student_id=uid))
        app.status="enrolled"
        app.enrolled_student_id=uid
        if actor:
            app.reviewed_at=datetime.now(timezone.utc)
            app.reviewed_by=actor
        else:
            db.flush()
            db.execute(text("""UPDATE admission_mail SET guardian_id=:guardian,placement=:room,starts=:start
                WHERE school_id=:sid AND application_id=:aid AND status='enrolled' AND sent_at IS NULL
                RETURNING id"""), dict(sid=sid, aid=aid, guardian=guardian, room=room["name"], start=start)).scalar_one()
        record(db,sid,actor or guardian,"admissions.enrolled",dict(application=str(aid),room=str(room["id"]),
            guardian=str(guardian),verified=True,via="staff" if actor else "guardian",year=str(year.id),start=start.isoformat(),scheduled=scheduled),uid)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409,"Placement changed. Refresh the application and check the register.") from exc
    response.headers["Cache-Control"]="no-store"
    if not actor:
        return dict(status="enrolled",scheduled=scheduled,start=start,room=room["name"],activation=bool(link))
    return dict(status="enrolled",scheduled=scheduled,start=start,number=number,room=room["name"],setup=link)


@router.post("/placement/{aid}/renew")
def renew(aid:UUID,response:Response,db:Session=Depends(get_db),context:SchoolContext=Depends(admin),
          expected: ExpectedReviewer = None,
          expires: Annotated[datetime | None, Header(alias="X-Tutor-Invite-Expires")] = None):
    """Rotate only an unclaimed invitation issued by the current school."""
    check_reviewer(context, expected)
    sid=context.school_id
    lock_school_read(db, context)
    app=_app(db,sid,aid)
    if not app.intake or app.status!="enrolled":
        raise HTTPException(409,"An enrolled learner is required.")
    token=secrets.token_urlsafe(32)
    account=db.execute(text("""UPDATE tutor_local_accounts t
        SET invite_digest=:token,invite_expires=now()+interval '24 hours'
        FROM """ + _PENDING_GUARDIAN + """
        AND (CAST(:expires AS timestamptz) IS NULL OR t.invite_expires=:expires)
        RETURNING t.user_id"""), dict(**_guardian_scope(app), expires=expires, token=digest(token))).first()
    if not account:
        if expires is not None:
            raise HTTPException(412, "The pending guardian invitation changed. Check the current placement.")
        raise HTTPException(409,"There is no pending guardian invitation for this school.")
    record(db,sid,context.user_id,"admissions.invite_renewed",dict(application=str(aid)),account.user_id)
    db.commit()
    response.headers["Cache-Control"]="no-store"
    return {"setup":settings.TUTOR_FRONTEND_URL.rstrip("/")+"/login#invite="+token}


def issue_letter(db, app, verifier):
    from utils.admission_letter import render_letter

    school = db.get(School, app.school_id)
    grade = db.get(Grade, app.desired_grade_id)
    year = app.intake.get("academic_year") or _application_year(db, app).name
    pdf = render_letter(school, app, grade.name, year, school_today(db, app.school_id))
    # The AFTER trigger has already inserted this decision within our transaction.
    db.execute(text("""UPDATE admission_mail SET letter_pdf=:pdf,verified_by=:verifier
        WHERE id=(SELECT max(id) FROM admission_mail WHERE school_id=:sid
                  AND application_id=:ref AND status='accepted') AND letter_pdf IS NULL
        RETURNING id"""), dict(sid=app.school_id, ref=app.id, pdf=pdf, verifier=verifier)).scalar_one()


class Tracking(Fields):
    reference: UUID
    email: EmailStr


@router.post("/public/{school_id}/track")
@limiter.limit("15/minute")
def track(request: Request, response: Response, school_id: UUID, payload: Tracking,
          db: Session = Depends(get_db)):
    from utils.admission_mail import STATES

    row = _tracked_application(db, school_id, payload)
    response.headers["Cache-Control"] = "no-store"
    label, detail = STATES[row.status]
    result = dict(school=row.name, status=row.status, label=label, detail=detail,
                  letter_available=row.available)
    if row.status=="accepted" and row.verified_by:
        if row.deadline:
            result["deadline"]=row.deadline
        result.update(offer=True, label="Admission offered",
                      detail="Accept to request automatic class allocation, or decline to release the offer.")
    return result


def _tracked_application(db, school_id, payload, *, download=False):
    from utils.admission_mail import STATES

    # Closing this year's intake must not lock existing families out.
    headers = {"Cache-Control": "no-store"}
    bind_school(db, school_id)
    projection = "m.letter_pdf" if download else "m.letter_pdf IS NOT NULL AS available"
    row = db.execute(text(f"""
        SELECT s.name, a.status, a.intake->>'offer_until' AS deadline, m.verified_by, {projection} FROM admission_applications a JOIN schools s ON a.school_id=s.id
        LEFT JOIN LATERAL (
            SELECT letter_pdf,verified_by FROM admission_mail WHERE school_id=a.school_id AND application_id=a.id
              AND status='accepted' ORDER BY id DESC LIMIT 1
        ) m ON a.status IN ('accepted','enrolled')
        WHERE s.id=:sid AND s.is_active AND s.is_registered AND a.id=:ref
          AND lower(a.guardian_email)=:email AND a.intake->>'consent'='true'
    """), {"sid": school_id, "ref": payload.reference, "email": payload.email.lower()}).first()
    if not row or row.status not in STATES:
        raise HTTPException(404, "Check the school, reference and guardian email address.", headers=headers)
    if row.status=="accepted" and row.deadline:
        from routes.applicant import moment,now
        if moment(row.deadline)<=now():
            from types import SimpleNamespace
            return SimpleNamespace(name=row.name,status="expired",available=False,letter_pdf=None)
    return row


@router.post("/public/{school_id}/letter")
@limiter.limit("10/minute")
def download_letter(request: Request, school_id: UUID, payload: Tracking, db: Session = Depends(get_db)):
    row = _tracked_application(db, school_id, payload, download=True)
    if not row.letter_pdf:
        raise HTTPException(404, "No current admission letter.", headers={"Cache-Control": "no-store"})
    return Response(bytes(row.letter_pdf), media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="admission-{payload.reference}.pdf"',
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
    })


class OfferResponse(Tracking):
    decision: Literal["accept", "decline"]
    code: str = Field(min_length=1, max_length=64)


def _offer(db, sid, payload):
    bind_school(db, sid)
    school = db.query(School).filter_by(id=sid, is_registered=True, is_active=True).with_for_update().first()
    if school:
        app = db.query(Application).filter_by(id=payload.reference, school_id=sid, status="accepted").filter(
            func.lower(Application.guardian_email)==payload.email.lower()).with_for_update().first()
        if app and (app.intake or {}).get("consent"):
            from routes.applicant import ensure_current
            ensure_current(db,app)
            offer = db.execute(text("""SELECT id,verified_by,decision FROM admission_mail
                WHERE school_id=:sid AND application_id=:aid AND status='accepted'
                ORDER BY id DESC LIMIT 1 FOR UPDATE"""), dict(sid=sid,aid=app.id)).first()
            if offer and offer.verified_by and not offer.decision:
                return app, offer.id
    raise HTTPException(404, "Offer unavailable. Refresh your application status.")


@router.post("/public/{school_id}/offer/code")
@limiter.limit("6/minute")
def request_offer_code(request: Request, school_id: UUID, payload: Tracking, db: Session = Depends(get_db)):
    _, offer = _offer(db, school_id, payload)
    db.execute(text("""UPDATE admission_mail SET code_pending=true,code_requested=clock_timestamp()
        WHERE id=:offer AND NOT code_pending
        AND (code_requested IS NULL OR code_requested < now()-interval '2 minutes')"""), {"offer":offer})
    db.commit()
    return {"requested": True}


@router.post("/public/{school_id}/offer")
@limiter.limit("10/minute")
def respond_to_offer(request: Request, response: Response, school_id: UUID, payload: OfferResponse,
                     db: Session = Depends(get_db)):
    app, offer = _offer(db, school_id, payload)
    used = db.execute(text("""UPDATE admission_mail SET decision=:choice,decided_at=clock_timestamp(),
        code_digest=NULL,code_expires=NULL,code_pending=false WHERE id=:offer
        AND code_digest=:code AND code_expires>clock_timestamp() AND decision IS NULL RETURNING id"""),
        dict(offer=offer,choice=payload.decision,code=digest(payload.code.strip().upper()))).first()
    if not used:
        raise HTTPException(400,"Check your email code or request a new one.")
    response.headers["Cache-Control"]="no-store"
    if payload.decision=="decline":
        app.status="declined"
        db.commit()
        return {"status":"declined"}
    return _place(db, app, response, None)
