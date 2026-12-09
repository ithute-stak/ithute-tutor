from typing import Literal
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.orm import Session
from slowapi import Limiter
from slowapi.util import get_remote_address
from database.session import get_db

router = APIRouter(prefix="/registration", tags=["Course registration"])
limiter = Limiter(key_func=get_remote_address)
OPEN = """i.applications_open AND c.active
 AND (i.opens_at IS NULL OR i.opens_at <= now())
 AND (i.closes_at IS NULL OR i.closes_at > now())"""


class RegistrationApplication(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    intake_id: UUID
    first_name: str = Field(min_length=1, max_length=120)
    last_name: str = Field(min_length=1, max_length=120)
    phone: str = Field(pattern=r"^\+?[0-9]{8,15}$")
    adult: Literal[True]
    consent: Literal[True]


@router.get("/intakes")
def intakes(response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    rows = db.execute(text("""SELECT i.id,i.label,c.label AS course,
        i.opens_at,i.closes_at,i.tuition_maloti
        FROM ithute_registration_intakes i
        JOIN ithute_research_courses c ON c.key=i.course_key WHERE """
        + OPEN + " ORDER BY i.label,i.id")).mappings().all()
    return {"items": [dict(row) for row in rows]}


@router.post("/applications", status_code=201)
@limiter.limit("5/hour")
def submit_application(request: Request, response: Response, payload: RegistrationApplication,
                       db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    try:
        reference = UUID(request.headers.get("Idempotency-Key", ""))
        if reference.version != 4:
            raise ValueError()
    except ValueError:
        raise HTTPException(422, "A UUIDv4 Idempotency-Key is required")
    values = {"id": str(reference), "intake": str(payload.intake_id),
              "applicant": payload.model_dump_json(exclude={"intake_id"})}
    existing = db.execute(text("""SELECT intake_id,applicant FROM
        ithute_registration_applications WHERE id=:id"""), values).mappings().first()
    if existing is None:
        opened = db.execute(text("""SELECT i.id FROM ithute_registration_intakes i
            JOIN ithute_research_courses c ON c.key=i.course_key
            WHERE i.id=:intake AND """ + OPEN + " FOR SHARE OF i,c"), values).scalar()
        if opened is None:
            raise HTTPException(409, "This intake is not accepting applications")
        db.execute(text("""INSERT INTO ithute_registration_applications
            (id,intake_id,applicant,consent_version)
            VALUES (:id,:intake,CAST(:applicant AS jsonb),'2026-12-09-v1')
            ON CONFLICT (id) DO NOTHING"""), values)
        existing = db.execute(text("""SELECT intake_id,applicant FROM
            ithute_registration_applications WHERE id=:id"""), values).mappings().one()
    if str(existing["intake_id"]) != values["intake"] or existing["applicant"] != payload.model_dump(exclude={"intake_id"}):
        db.rollback()
        raise HTTPException(409, "Submission key already used")
    db.commit()
    return {"reference": str(reference), "received": True}
