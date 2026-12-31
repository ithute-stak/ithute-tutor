"""Report tracking and manager-initiated reminders. No tracking pixels."""
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from database.session import get_db
from routes import report_review as rr
from routes.workspace_access import record
from utils.report_activity import mark
from utils.report_mail import digest, recipients
from routes.service.school_actions import check_membership_after_lock, verified_roles
from utils.school_context import SchoolContext

router = APIRouter(prefix="/academic",tags=["Report review"])


class Receipt(rr.Fields):
    publication: datetime


def _current_copy(db, context, student, term, publication):
    sid = context.school_id
    if context.role not in ("guardian","parent") or context.is_platform_admin:
        raise HTTPException(403,"Only linked guardians can confirm receipt.")
    # Publication, guardian unlink and membership changes take the same school lock.
    rr.lock_school(db, sid)
    check_membership_after_lock(db, context)
    rr.ac.report_card(student,term,db,context)
    stamp = db.scalar(text(f"""SELECT published_at FROM tutor_report_review
        WHERE {rr.WHERE} AND published IS NOT NULL"""),rr.keys(sid,student,term))
    if not stamp or stamp != publication or not rr.enabled(db,sid):
        raise HTTPException(409,"Report changed. Refresh before confirming.")
    return stamp


@router.get("/report-cards/{student}/{term}/receipt")
def receipt_status(student: UUID, term: UUID, publication: datetime, response: Response,
                   db: Session = Depends(get_db),
                   context: SchoolContext = Depends(verified_roles("parent", "guardian"))):
    """Read only this guardian's confirmation. Never mark a download or stop reminders."""
    stamp = _current_copy(db, context, student, term, publication)
    confirmed = db.scalar(text(f"""SELECT EXISTS (
        SELECT 1 FROM tutor_report_activity WHERE {rr.WHERE}
        AND guardian_id=:guardian AND published_at=:stamp AND confirmed_at IS NOT NULL
    )"""), dict(**rr.keys(context.school_id, student, term), guardian=context.user_id, stamp=stamp))
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Tutor-User-Id"] = str(context.user_id)
    return dict(confirmed=confirmed, school_id=context.school_id, student=student,
                term=term, publication=stamp)


@router.post("/report-cards/{student}/{term}/confirm")
def confirm(student: UUID,term: UUID,payload: Receipt,db: Session = Depends(get_db),
            context: SchoolContext = Depends(verified_roles("parent","guardian")),
            response: Response = None):
    stamp = _current_copy(db, context, student, term, payload.publication)
    if response is not None:
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Tutor-User-Id"] = str(context.user_id)
    mark(db,context,student,term,stamp,"confirm")
    return {"confirmed":True}


def activity(db,sid,term,rows):
    if not rows:
        return []
    events = db.execute(text("""SELECT p.student_id,p.parent_id,u.username,m.state AS mail,m.accepted_at,
        m.address_digest,a.confirmed_at,a.opened_at,a.downloaded_at,a.reminded_at,a.state,a.auto_count,a.auto_last_at,a.auto_status,
        coalesce(greatest(a.requested_at,a.reminded_at)+interval '24 hours' > now(),false) AS cooldown
        FROM parent_students p JOIN users u ON u.id=p.parent_id
        JOIN tutor_report_review r ON r.school_id=p.school_id AND r.student_id=p.student_id
        LEFT JOIN tutor_report_activity a ON a.school_id=r.school_id AND a.student_id=r.student_id
          AND a.term_id=r.term_id AND a.guardian_id=p.parent_id AND a.published_at=r.published_at
        LEFT JOIN tutor_report_mail m ON m.school_id=r.school_id AND m.student_id=r.student_id
          AND m.term_id=r.term_id AND m.guardian_id=p.parent_id AND m.published_at=r.published_at
        WHERE p.school_id=:sid AND r.term_id=:term AND r.published IS NOT NULL
          AND p.student_id=ANY(CAST(:ids AS uuid[])) ORDER BY u.username"""),
        dict(sid=sid,term=term,ids=[r["id"] for r in rows]))
    learners = {r["id"]:r for r in rows}
    result = []
    contacts = {}
    for event in events:
        student = event.student_id
        learner = learners[student]
        if student not in contacts:
            contacts[student] = recipients(db,sid,student)
        guardian = event.parent_id
        address = contacts[student].get(guardian)
        valid = address and (not event.address_digest or digest(address)==event.address_digest)
        seen = bool(event.opened_at or event.downloaded_at or event.confirmed_at)
        allowed = (valid and not seen and not event.cooldown and event.state!="queued"
                   and event.mail in (None,"sent","link"))
        stamp = learner["stamp"]
        key = digest(f"{sid}:{student}:{term}:{stamp}:{guardian}:{address}")
        result.append(dict(key=key,guardian=guardian,student=student,stamp=stamp,learner=learner["name"],
            number=learner["number"],parent=event.username,address=address if valid else None,
            mail=event.mail,accepted=event.accepted_at,confirmed=event.confirmed_at,opened=event.opened_at,
            downloaded=event.downloaded_at,reminder=event.state,reminded=event.reminded_at,
            automatic_count=event.auto_count or 0,automatic_last=event.auto_last_at,automatic_state=event.auto_status,
            cooldown=event.cooldown,eligible=bool(allowed)))
    return result


class Selection(rr.Fields):
    keys: list[str] = Field(min_length=1)


@router.post("/class-reports/{room}/{term}/remind")
def remind(room: UUID,term: UUID,payload: Selection,db: Session = Depends(get_db),
           context: SchoolContext = Depends(rr.managers)):
    from routes.class_exports import published
    sid = context.school_id
    rr.lock_school(db,sid)
    rows,_ = published(db,context,room,term)
    selected = set(payload.keys)
    queued = 0
    for item in activity(db,sid,term,rows):
        if not item["eligible"] or item["key"] not in selected:
            continue
        result = db.execute(text("""INSERT INTO tutor_report_activity AS a
            (school_id,student_id,term_id,guardian_id,published_at,address_digest,state,requested_at,due)
            VALUES (:sid,:student,:term,:guardian,:stamp,:address,'queued',now(),now())
            ON CONFLICT (school_id,student_id,term_id,guardian_id,published_at)
            DO UPDATE SET state='queued',requested_at=now(),due=now(),attempts=0,address_digest=excluded.address_digest
            WHERE a.confirmed_at IS NULL AND a.opened_at IS NULL AND a.downloaded_at IS NULL
            AND a.state IS DISTINCT FROM 'queued'
            AND coalesce(greatest(a.requested_at,a.reminded_at)<=now()-interval '24 hours',true)"""),
            dict(sid=sid,term=term,student=item["student"],guardian=item["guardian"],
                 stamp=item["stamp"],address=digest(item["address"])))
        queued += result.rowcount
    if queued:
        record(db,sid,context.user_id,"reports.remind",dict(room=str(room),term=str(term),queued=queued))
    db.commit()
    return dict(queued=queued,skipped=len(selected)-queued)
