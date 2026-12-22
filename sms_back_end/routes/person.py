from typing import List

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from uuid import UUID

from database.session import get_db
from utils.school_context import SchoolContext, require_school_roles
from database.multi_tenant_school_management.models import Person, SchoolMembership
from database.multi_tenant_school_management.schemas.person import PersonCreate, PersonRead, PersonUpdate

router = APIRouter(prefix="/persons", tags=["Persons"])


directory = require_school_roles("school_admin", "principal", "registrar", "hr_manager")


def records(db, context):
    return db.query(Person).join(SchoolMembership, Person.id == SchoolMembership.user_id).filter(
        SchoolMembership.school_id == context.school_id, SchoolMembership.is_active.is_(True)
    )


@router.post("/", response_model=List[PersonRead])
def get_all_person(db: Session = Depends(get_db),
                   context: SchoolContext = Depends(directory)):
    return records(db, context).all()


@router.get("/{person_id}", response_model=PersonRead)
def get_person(person_id: UUID, db: Session = Depends(get_db),
                   context: SchoolContext = Depends(directory)):
    person = records(db, context).filter(Person.id == person_id).first()
    if not person:
        raise HTTPException(404, "Person not found")
    return person


@router.put("/{person_id}", response_model=PersonRead)
def update_person(person_id: UUID, payload: PersonUpdate, db: Session = Depends(get_db),
                   context: SchoolContext = Depends(directory)):
    person = records(db, context).filter(Person.id == person_id).first()
    if not person:
        raise HTTPException(404, "Person not found")

    if not context.is_platform_admin and context.user_id != person_id:
        raise HTTPException(403, "Shared identity changes require the account holder")
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(person, key, value)

    db.commit()
    db.refresh(person)
    return person


@router.delete("/{person_id}")
def delete_person(person_id: UUID, db: Session = Depends(get_db),
                   context: SchoolContext = Depends(directory)):
    person = records(db, context).filter(Person.id == person_id).first()
    if not person:
        raise HTTPException(404, "Person not found")

    if not context.is_platform_admin:
        raise HTTPException(403, "Remove the school membership instead")
    db.delete(person)
    db.commit()
    return {"message": "Deleted"}