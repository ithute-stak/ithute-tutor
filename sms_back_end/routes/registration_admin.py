from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, AwareDatetime, model_validator
from sqlalchemy import text
from sqlalchemy.orm import Session
from database.session import get_db
from routes.research_admin_auth import same_origin

router = APIRouter(prefix="/registration/admin", tags=["Registration administration"])


class IntakeEdit(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    course_key: str = Field(min_length=1, max_length=120)
    label: str = Field(min_length=2, max_length=160)
    applications_open: bool = False
    opens_at: AwareDatetime | None = None
    closes_at: AwareDatetime | None = None
    capacity: int | None = Field(default=None, gt=0, le=100000)
    tuition_maloti: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)

    @model_validator(mode="after")
    def validate_intake(self):
        if self.opens_at and self.closes_at and self.opens_at >= self.closes_at:
            raise ValueError("Closing date must follow opening date")
        if self.applications_open and (self.capacity is None or self.tuition_maloti is None
                                       or self.opens_at is None or self.closes_at is None):
            raise ValueError("Set capacity, tuition and both dates before opening applications")
        return self


@router.get("/intakes")
def list_intakes(response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    rows = db.execute(text("""SELECT i.*,c.label AS course_label,c.active AS course_active
        FROM ithute_registration_intakes i JOIN ithute_research_courses c ON c.key=i.course_key
        ORDER BY i.label,i.id""")).mappings().all()
    return {"items": [dict(row) for row in rows]}


def save_intake(db, payload: IntakeEdit, intake_id: UUID | None = None):
    course = db.execute(text("SELECT active FROM ithute_research_courses WHERE key=:key FOR SHARE"),
                        {"key": payload.course_key}).first()
    if course is None:
        raise HTTPException(422, "Course not found")
    if payload.applications_open and not course[0]:
        raise HTTPException(422, "Cannot open an inactive course")
    values = {**payload.model_dump(), "id": str(intake_id or uuid4())}
    if intake_id is None:
        db.execute(text("""INSERT INTO ithute_registration_intakes
            (id,course_key,label,applications_open,opens_at,closes_at,capacity,tuition_maloti)
            VALUES (:id,:course_key,:label,:applications_open,:opens_at,:closes_at,:capacity,:tuition_maloti)"""), values)
    else:
        current = db.execute(text("SELECT course_key FROM ithute_registration_intakes WHERE id=:id FOR UPDATE"), values).first()
        if current is None:
            raise HTTPException(404, "Intake not found")
        if current[0] != payload.course_key:
            raise HTTPException(409, "An intake's course cannot be changed")
        occupied = db.execute(text("""SELECT count(*) FROM ithute_registration_applications
            WHERE intake_id=:id AND status='accepted'"""), values).scalar_one()
        if occupied and (payload.capacity is None or payload.capacity < occupied):
            raise HTTPException(409, f"Capacity cannot be less than {occupied} accepted places.")
        db.execute(text("""UPDATE ithute_registration_intakes SET label=:label,
            applications_open=:applications_open,opens_at=:opens_at,closes_at=:closes_at,
            capacity=:capacity,tuition_maloti=:tuition_maloti WHERE id=:id"""), values)
    db.commit()
    return {"id": values["id"]}


@router.post("/intakes", status_code=201)
def create_intake(payload: IntakeEdit, request: Request, db: Session = Depends(get_db)):
    same_origin(request)
    return save_intake(db, payload)


@router.put("/intakes/{intake_id}")
def edit_intake(intake_id: UUID, payload: IntakeEdit, request: Request, db: Session = Depends(get_db)):
    same_origin(request)
    return save_intake(db, payload, intake_id)
