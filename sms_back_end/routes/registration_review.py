"""Private intake queues. No research responses or school accounts are modified."""
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database.session import get_db
from routes.research_admin_auth import same_origin

Status = Literal["submitted", "under_review", "accepted", "waitlisted", "rejected", "withdrawn"]
TRANSITIONS = {
    "submitted": ("under_review", "accepted", "waitlisted", "rejected"),
    "under_review": ("accepted", "waitlisted", "rejected"),
    "waitlisted": ("accepted", "rejected", "withdrawn"),
    "accepted": ("withdrawn",),
    "rejected": ("under_review",),
    "withdrawn": (),
}


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    revision: int = Field(ge=0, strict=True)
    status: Status
    note: str = Field(default="", max_length=500)


JOIN = """ FROM ithute_registration_applications a
    JOIN ithute_registration_intakes i ON i.id=a.intake_id
    JOIN ithute_research_courses c ON c.key=i.course_key """
FIELDS = """a.id, a.intake_id, a.status, a.revision, a.created_at,
    a.applicant->>'first_name' AS first_name, a.applicant->>'last_name' AS last_name,
    i.label AS intake, c.label AS course"""


def applications(response: Response, db: Session = Depends(get_db),
                 q: str = Query("", max_length=120), intake_id: UUID | None = None,
                 status: Status | None = None, offset: int = Query(0, ge=0),
                 limit: int = Query(20, ge=1, le=50)):
    response.headers["Cache-Control"] = "no-store"
    params = {"limit": limit, "offset": offset}
    scope = " WHERE true"
    if intake_id:
        scope += " AND i.id=:intake"
        params["intake"] = intake_id
    if q.strip():
        # Treat % and _ as ordinary input, including when searching references.
        scope += """ AND strpos(lower(concat_ws(' ', a.applicant->>'first_name',
            a.applicant->>'last_name',a.applicant->>'phone',a.id::text,c.label,i.label)),
            lower(:term)) > 0"""
        params["term"] = q.strip()
    counts = dict.fromkeys(TRANSITIONS, 0)
    counts.update(db.execute(text("SELECT a.status,count(*)" + JOIN + scope +
                                  " GROUP BY a.status"), params).all())
    total = counts[status] if status else sum(counts.values())
    if status:
        scope += " AND a.status=:status"
        params["status"] = status
    # If the last result moves to a different queue, return the previous page.
    params["offset"] = min(offset, max(0, total - 1) // limit * limit)
    rows = db.execute(text("SELECT " + FIELDS + JOIN + scope +
                           " ORDER BY a.created_at,a.id LIMIT :limit OFFSET :offset"), params)
    intakes = db.execute(text("""SELECT i.id,i.label,c.label AS course,i.capacity,
        count(a.id) AS accepted FROM ithute_registration_intakes i
        JOIN ithute_research_courses c ON c.key=i.course_key
        LEFT JOIN ithute_registration_applications a ON a.intake_id=i.id AND a.status='accepted'
        GROUP BY i.id,c.label ORDER BY c.label,i.label,i.id"""))
    return {"items": [dict(r) for r in rows.mappings()], "counts": counts, "total": total,
            "offset": params["offset"], "intakes": [dict(r) for r in intakes.mappings()]}


def details(application_id: UUID, response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    params = {"id": application_id}
    row = db.execute(text("SELECT " + FIELDS + """, a.applicant->>'phone' AS phone,
        a.applicant->'adult' AS adult, a.applicant->'consent' AS consent, a.consent_version,
        i.capacity, i.tuition_maloti,
        (SELECT count(*) FROM ithute_registration_applications b
          WHERE b.intake_id=i.id AND b.status='accepted') AS accepted""" + JOIN +
        " WHERE a.id=:id FOR SHARE OF a"), params).mappings().first()
    if not row:
        raise HTTPException(404, "Application not found")
    history = db.execute(text("""SELECT previous_status,status,reviewer,note,decided_at
        FROM ithute_registration_history WHERE application_id=:id ORDER BY revision DESC"""), params)
    return {**row, "actions": TRANSITIONS[row["status"]],
            "history": [dict(event) for event in history.mappings()]}


def record_decision(db, application_id, payload, reviewer):
    values = {"id": application_id, "reviewer": reviewer, **payload.model_dump()}
    # Serialize all place changes and course capacity edits on the same row.
    # Count in a subsequent statement so the previous lock holder's commit is visible.
    intake = db.execute(text("""SELECT i.id,i.capacity FROM ithute_registration_intakes i
        JOIN ithute_registration_applications a ON a.intake_id=i.id
        WHERE a.id=:id FOR UPDATE OF i"""), values).first()
    if intake is None:
        raise HTTPException(404, "Application not found")
    current = db.execute(text("""SELECT status,revision FROM ithute_registration_applications
        WHERE id=:id FOR UPDATE"""), values).one()
    if current.revision != payload.revision:
        raise HTTPException(409, "This application changed. Reopen it to review the latest decision.")
    if payload.status not in TRANSITIONS[current.status]:
        raise HTTPException(409, "This decision is unavailable for the current status.")
    if payload.status == "accepted":
        accepted = db.execute(text("""SELECT count(*) FROM ithute_registration_applications
            WHERE intake_id=:intake AND status='accepted'"""), {"intake": intake.id}).scalar_one()
        if intake.capacity is None:
            raise HTTPException(409, "Set the intake capacity before accepting applicants.")
        if accepted >= intake.capacity:
            raise HTTPException(409, "This intake is full. Choose the waiting list or review capacity.")
    values["previous"] = current.status
    try:
        db.execute(text("""UPDATE ithute_registration_applications
            SET status=:status,revision=revision+1 WHERE id=:id"""), values)
        db.execute(text("""INSERT INTO ithute_registration_history
            (application_id,revision,previous_status,status,reviewer,note)
            VALUES (:id,:revision+1,:previous,:status,:reviewer,:note)"""), values)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if getattr(getattr(exc.orig, "diag", None), "constraint_name", None) == "ithute_registration_accepted_once":
            raise HTTPException(409, "This name and phone number already hold a place in this intake.") from exc
        raise
    return {"status": payload.status, "revision": payload.revision + 1}


def review_router(require_admin):
    router = APIRouter(prefix="/registration/admin/applications",
                       dependencies=[Depends(require_admin)], tags=["Registration administration"])
    router.get("")(applications)
    router.get("/{application_id}")(details)

    @router.post("/{application_id}/decision")
    def decide(application_id: UUID, payload: Decision, request: Request, response: Response,
               admin=Depends(require_admin), db: Session = Depends(get_db)):
        same_origin(request)
        response.headers["Cache-Control"] = "no-store"
        reviewer = getattr(admin, "email", None) or f"Platform admin {admin.id}"
        return record_decision(db, application_id, payload, reviewer)

    return router
