"""School-controlled term report review. Draft artwork never enters public school settings."""
from base64 import b64decode, b64encode
from collections import Counter, defaultdict
from hashlib import sha256
from io import BytesIO
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from database.session import get_db
from database.multi_tenant_school_management.models import (
    Class, Grade, Person, School, Student, StudentAttendance, Subject, Teacher)
from database.multi_tenant_school_management.models.academic_core import Assessment, AssessmentResult, TeachingAssignment
from routes import academic_core as ac
from routes.workspace_access import record
from utils.review_pdf import render
from utils.school_context import SchoolContext, require_school_roles
from utils.school_policy import rules_for

router = APIRouter(prefix="/academic/reports", tags=["Report review"])
managers = require_school_roles(*ac.ACADEMIC_MANAGERS)
writers = require_school_roles(*ac.ACADEMIC_WRITERS)


class Fields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def artwork(value):
    if not value:
        return ""
    try:
        with Image.open(BytesIO(b64decode(value, validate=True)), formats=["JPEG", "PNG"]) as image:
            if image.width * image.height > 4000000 or getattr(image, "is_animated", False):
                raise ValueError()
            clean = ImageOps.exif_transpose(image).convert("RGBA")
            clean.thumbnail((450, 450))
            clean.info.clear()
            buf = BytesIO()
            clean.save(buf, "PNG")
            return b64encode(buf.getvalue()).decode()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("Use a single PNG or JPEG up to four megapixels.") from exc


class Style(Fields):
    revision: int = Field(ge=0, default=0)
    reviewed: bool = False
    automatic: bool = False
    first_days: int = Field(default=3, ge=1, le=365, strict=True)
    interval_days: int = Field(default=7, ge=1, le=365, strict=True)
    max_reminders: int = Field(default=3, ge=1, le=30, strict=True)
    primary: str = Field(default="#103347", pattern="^#[0-9a-fA-F]{6}$")
    accent: str = Field(default="#19bda5", pattern="^#[0-9a-fA-F]{6}$")
    attendance: bool = False
    position: bool = False
    logo: str = Field(default="", max_length=1100000)
    clean_logo = field_validator("logo")(artwork)


class Sign(Fields):
    name: str = Field(default="", max_length=80, pattern=r"^[^\r\n]*$")
    comment: str = Field(default="", max_length=600)
    image: str = Field(default="", max_length=1100000)
    clean_image = field_validator("image")(artwork)


class Draft(Fields):
    teacher: Sign = Field(default_factory=Sign)
    principal: Sign = Field(default_factory=Sign)


class Edit(Fields):
    revision: int = Field(ge=0)
    teacher: Sign
    principal: Sign | None = None


class Approval(Fields):
    preview: str = Field(pattern="^[0-9a-f]{64}$")


def lock_school(db, sid):
    db.query(School).filter_by(id=sid).with_for_update().one()


def enabled(db, sid):
    return bool(db.scalar(text("SELECT (style->>'reviewed')::boolean FROM tutor_report_style WHERE school_id=:sid"),
                          {"sid": sid}))


@router.get("/style")
def get_style(db: Session = Depends(get_db), context: SchoolContext = Depends(managers)):
    data = db.scalar(text("SELECT style FROM tutor_report_style WHERE school_id=:sid"), {"sid": context.school_id})
    return Style.model_validate(data or {})


@router.put("/style")
def save_style(payload: Style, db: Session = Depends(get_db), context: SchoolContext = Depends(managers)):
    sid = context.school_id
    lock_school(db, sid)
    if payload.automatic and not payload.reviewed:
        raise HTTPException(422, "Automatic reminders require reviewed publication.")
    previous = get_style(db, context)
    if previous.revision != payload.revision:
        raise HTTPException(409, "Report settings changed. Reload before saving.")
    saved = payload.model_copy(update={"revision": payload.revision+1})
    db.execute(text("""INSERT INTO tutor_report_style VALUES (:sid,:rev,CAST(:data AS jsonb))
        ON CONFLICT (school_id) DO UPDATE SET style=excluded.style,revision=excluded.revision"""),
        dict(sid=sid, rev=saved.revision, data=saved.model_dump_json()))
    if previous.automatic and not saved.automatic:
        db.execute(text("""UPDATE tutor_report_activity SET auto_address=NULL
            WHERE school_id=:sid AND auto_address IS NOT NULL"""),dict(sid=sid))
    record(db, sid, context.user_id, "reports.style", saved.model_dump(include={
        "revision","reviewed","automatic","first_days","interval_days","max_reminders"}))
    db.commit()
    return saved


def scope(db, ctx, student, term):
    period = ac._term(db, ctx.school_id, term)
    enrollment = ac.report_enrollment(db, ctx.school_id, student, period)
    manager = ctx.is_platform_admin or ctx.role in ac.ACADEMIC_MANAGERS
    if not manager:
        link = db.query(TeachingAssignment).join(Teacher).filter(
            TeachingAssignment.school_id == ctx.school_id, Teacher.school_id == ctx.school_id,
            Teacher.user_id == ctx.user_id, TeachingAssignment.is_active.is_(True),
            TeachingAssignment.is_class_teacher.is_(True), TeachingAssignment.class_id == enrollment.class_id,
            TeachingAssignment.academic_year_id == period.academic_year_id,
            (TeachingAssignment.term_id == term) | TeachingAssignment.term_id.is_(None)).first()
        if not link:
            raise HTTPException(403, "Only the assigned class teacher can edit these comments.")
    return manager


def keys(sid, student, term):
    return dict(sid=sid, student=student, term=term)


WHERE = "school_id=:sid AND student_id=:student AND term_id=:term"


def read(db, params):
    row = db.execute(text(f"SELECT revision,draft,published_at FROM tutor_report_review WHERE {WHERE}"),
                     params).mappings().first()
    if not row:
        return 0, Draft(), None
    return row.revision, Draft.model_validate(row.draft), row.published_at


@router.get("/{student}/{term}")
def get_draft(student: UUID, term: UUID, db: Session = Depends(get_db), context: SchoolContext = Depends(writers)):
    manager = scope(db, context, student, term)
    revision, draft, published = read(db, keys(context.school_id, student, term))
    return dict(revision=revision, teacher=draft.teacher, principal=draft.principal if manager else None,
                reviewed=enabled(db, context.school_id), published=published)


@router.put("/{student}/{term}")
def edit(student: UUID, term: UUID, payload: Edit, db: Session = Depends(get_db),
         context: SchoolContext = Depends(writers)):
    sid = context.school_id
    lock_school(db, sid)
    manager = scope(db, context, student, term)
    if payload.principal and not manager:
        raise HTTPException(403, "Principal comments require an academic manager.")
    params = keys(sid, student, term)
    revision, draft, _ = read(db, params)
    if revision != payload.revision:
        raise HTTPException(409, "The draft changed. Reload before editing.")
    draft.teacher = payload.teacher
    if payload.principal:
        draft.principal = payload.principal
    db.execute(text("""INSERT INTO tutor_report_review(school_id,student_id,term_id,revision,draft)
        VALUES (:sid,:student,:term,:rev,CAST(:data AS jsonb))
        ON CONFLICT (school_id,student_id,term_id) DO UPDATE SET draft=excluded.draft,revision=excluded.revision"""),
        dict(**params, rev=revision+1, data=draft.model_dump_json()))
    record(db, sid, context.user_id, "reports.edit", dict(student=str(student), term=str(term), revision=revision+1))
    result = get_draft(student, term, db, context)
    db.commit()
    return result


def class_position(db, sid, room, term, student):
    policy = rules_for(db, sid).for_grade(room.grade_id)
    grouped, expected = defaultdict(list), {}
    for assessment, subject, result in db.query(Assessment, Subject, AssessmentResult).join(
            Subject, Subject.id == Assessment.subject_id).outerjoin(AssessmentResult,
            (AssessmentResult.assessment_id == Assessment.id) & (AssessmentResult.school_id == sid)
    ).filter(Assessment.school_id == sid, Assessment.class_id == room.id,
             Assessment.term_id == term, Assessment.is_published.is_(True)):
        expected[subject.id] = subject
        if result:
            grouped[result.student_id].append((result, assessment, subject))
    if policy.promotion and policy.promotion.all_subjects:
        expected.update({s.id: s for s in ac.curriculum(db, sid).get(room.grade_id, [])})
    means = {}
    for uid, rows in grouped.items():
        subjects, mean = ac.summarize_results(rows, expected.values(), policy)
        from utils.term_indicators import attendance_mean
        mean,_=attendance_mean(db,sid,uid,term,policy,mean)
        if mean is not None and len(subjects) == len(expected) and all(s["percentage"] is not None for s in subjects):
            means[uid] = mean
    if student not in means:
        return "Incomplete"
    rank = 1 + sum(value > means[student] for value in means.values())
    return f"{rank} of {len(means)} ranked"


def generate(db, context, student, term):
    sid = context.school_id
    card = ac.report_card(student, term, db, context)
    if not card["subjects"]:
        raise HTTPException(409, "Publish assessment marks before previewing a report.")
    period = ac._term(db, sid, term)
    year = ac._year(db, sid, period.academic_year_id)
    if not card["class_id"]:
        raise HTTPException(409, "This learner has no class for the selected term.")
    room = ac._school_class(db, sid, UUID(card["class_id"]))
    grade = db.get(Grade, room.grade_id)
    style = get_style(db, context)
    revision, draft, _ = read(db, keys(sid, student, term))
    attendance = None
    if style.attendance:
        attendance = Counter(status for status, in db.query(StudentAttendance.status).filter(
            StudentAttendance.school_id == sid, StudentAttendance.student_id == student,
            StudentAttendance.attendance_date.between(period.start_date, period.end_date)))
    position = class_position(db, sid, room, term, student) if style.position else None
    person = db.get(Person, student)
    identity = (f"{person.first_name} {person.last_name}", db.get(Student, student).admission_number or "")
    pdf = render(db.get(School, sid).name, card, identity,
                 f"{year.name} / {period.name} / {grade.name} {room.name}", style, draft, attendance, position)
    version = f"{context.user_id}:{sid}:{student}:{term}:{revision}:{style.revision}:".encode()
    return pdf, sha256(version + pdf).hexdigest()


@router.post("/{student}/{term}/preview")
def preview(student: UUID, term: UUID, db: Session = Depends(get_db), context: SchoolContext = Depends(managers)):
    pdf, token = generate(db, context, student, term)
    return dict(pdf=b64encode(pdf).decode(), preview=token)


@router.post("/{student}/{term}/publish")
def publish(student: UUID, term: UUID, payload: Approval, db: Session = Depends(get_db),
            context: SchoolContext = Depends(managers)):
    sid = context.school_id
    lock_school(db, sid)
    if not enabled(db, sid):
        raise HTTPException(409, "Enable reviewed publication in School Configurations.")
    pdf, token = generate(db, context, student, term)
    if token != payload.preview:
        raise HTTPException(409, "Report changed. Preview the latest version before publishing.")
    save_pdf(db, context, student, term, pdf, token)
    db.commit()
    return {"published": True}


def save_pdf(db, context, student, term, pdf, token):
    sid = context.school_id
    stamp = db.scalar(text("""INSERT INTO tutor_report_review(school_id,student_id,term_id,published,published_at,published_by,revision)
        VALUES (:sid,:student,:term,:pdf,now(),:actor,1)
        ON CONFLICT (school_id,student_id,term_id) DO UPDATE SET published=excluded.published,
        published_by=excluded.published_by,published_at=now(),revision=tutor_report_review.revision+1 RETURNING published_at"""),
        dict(**keys(sid, student, term), pdf=pdf, actor=context.user_id))
    if get_style(db,context).automatic:
        from utils.report_mail import digest, recipients
        for guardian,address in recipients(db,sid,student).items():
            db.execute(text("""INSERT INTO tutor_report_activity
                (school_id,student_id,term_id,guardian_id,published_at,auto_address)
                VALUES (:sid,:student,:term,:guardian,:stamp,:address)"""),
                dict(**keys(sid,student,term),guardian=guardian,stamp=stamp,address=digest(address)))
    record(db, sid, context.user_id, "reports.publish", dict(student=str(student), term=str(term), version=token))
    return stamp


def download(db, ctx, student, term, inline=False, publication=None):
    if not enabled(db, ctx.school_id):
        if publication is not None:
            raise HTTPException(409, "Report settings changed. Refresh the report list.")
        return None
    if not ctx.is_platform_admin and ctx.role not in (*ac.ACADEMIC_MANAGERS, "student", "prefect", "parent", "guardian"):
        raise HTTPException(403, "Published reports are restricted to families and academic managers.")
    row = db.execute(text(f"SELECT published,published_at FROM tutor_report_review WHERE {WHERE}"), keys(ctx.school_id, student, term)).first()
    pdf = row.published if row else None
    if not pdf:
        raise HTTPException(404, "Report awaiting publication")
    if publication is not None and row.published_at != publication:
        raise HTTPException(409, "Report changed. Refresh the report list.")
    if ctx.role in ("parent","guardian") and not ctx.is_platform_admin:
        from utils.report_activity import mark
        mark(db,ctx,student,term,row.published_at,"open" if inline else "download")
    disposition = "inline" if inline else "attachment"
    return Response(bytes(pdf), media_type="application/pdf", headers={"Cache-Control": "private, no-store",
        "Content-Disposition": f'{disposition}; filename="report-{student}-{term}.pdf"'})
