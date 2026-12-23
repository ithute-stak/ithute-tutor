from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from utils.school_policy import KEY
from sqlalchemy.orm import Session

from database.multi_tenant_school_management.models import School
from database.multi_tenant_school_management.schemas.school import SchoolCreate, SchoolUpdate


def create_school(db: Session, data: SchoolCreate) -> School:
    payload = data.model_dump()
    if KEY in payload["settings_json"]:
        raise HTTPException(422, "Use School Configurations to set school rules.")

    for field_name in ("name", "school_code", "registration_number", "slug"):
        value = payload.get(field_name)
        if not value:
            continue
        existing = db.execute(select(School).where(getattr(School, field_name) == value)).scalar_one_or_none()
        if existing:
            raise HTTPException(status_code=409, detail=f"{field_name.replace('_', ' ').title()} already exists")

    # Registration is an independently verified platform status. Supplying a
    # registration number does not self-certify the school.
    payload["is_registered"] = False
    payload["is_active"] = True

    school = School(**payload)
    db.add(school)
    db.flush()
    return school


def get_school(db: Session, school_id: UUID) -> School | None:
    return db.query(School).filter(School.id == school_id).first()


def get_schools(db: Session) -> list[School]:
    return db.query(School).order_by(School.name.asc()).all()


def update_school(db: Session, school: School, data: SchoolUpdate) -> School:
    if "settings_json" in data.model_fields_set:
        school = db.query(School).filter_by(id=school.id).populate_existing().with_for_update().one()
    for key, value in data.model_dump(exclude_unset=True).items():
        if key == "settings_json":
            if KEY in (value or {}):
                raise HTTPException(422, "Use School Configurations to change school rules.")
            value = {**(value or {}), **{k: v for k, v in (school.settings_json or {}).items() if k == KEY}}
        setattr(school, key, value)
    db.commit()
    db.refresh(school)
    return school


def delete_school(db: Session, school: School):
    db.delete(school)
    db.commit()
