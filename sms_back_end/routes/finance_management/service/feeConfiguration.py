from uuid import UUID
from fastapi import HTTPException
from database.multi_tenant_school_management.models import School, FeePlan, FeeInvoice

from sqlalchemy.orm import Session

from database.finace_management.models.feeConfigurations import SchoolFeeConfiguration
from database.finace_management.schemas.school_fee_configuration import (
    SchoolFeeConfigurationCreate,
    SchoolFeeConfigurationUpdate,
)


def create_school_fee_configuration(
    db: Session,
    payload: SchoolFeeConfigurationCreate,
    school_id: UUID,
):
    if payload.school_id != school_id or payload.year_start > payload.year_end:
        raise HTTPException(422, "Check the school and billing dates")
    db.query(School).filter_by(id=school_id).with_for_update().one()
    if db.query(SchoolFeeConfiguration).filter_by(school_id=school_id).first():
        raise HTTPException(409, "School billing is already configured")
    config = SchoolFeeConfiguration(
        **payload.model_dump(exclude={"school_id"}),
        school_id=school_id,
    )
    db.add(config)
    db.commit()
    db.refresh(config)
    return config


def get_school_fee_configurations(db: Session, school_id: UUID):
    return (
        db.query(SchoolFeeConfiguration)
        .filter(SchoolFeeConfiguration.school_id == school_id)
        .all()
    )


def get_school_fee_configuration(db: Session, config_id: UUID, school_id: UUID):
    return (
        db.query(SchoolFeeConfiguration)
        .filter(
            SchoolFeeConfiguration.id == config_id,
            SchoolFeeConfiguration.school_id == school_id,
        )
        .first()
    )


def update_school_fee_configuration(
    db: Session,
    config_id: UUID,
    payload: SchoolFeeConfigurationUpdate,
    school_id: UUID,
):
    db.query(School).filter_by(id=school_id).with_for_update().one()
    config = get_school_fee_configuration(db, config_id, school_id)
    if not config:
        return None

    for key, value in payload.model_dump(exclude_unset=True).items():
        if value is None:
            raise HTTPException(422, "Fee settings cannot be empty")
        setattr(config, key, value)
    if config.year_end < config.year_start:
        raise HTTPException(422, "Invalid billing dates")
    db.commit()
    db.refresh(config)
    return config


def delete_school_fee_configuration(db: Session, config_id: UUID, school_id: UUID):
    db.query(School).filter_by(id=school_id).with_for_update().one()
    config = get_school_fee_configuration(db, config_id, school_id)
    if not config:
        return None
    if db.query(FeePlan).filter_by(feeConfig_id=config.id).first():
        raise HTTPException(409, "This configuration has grade plans")
    if db.query(FeeInvoice).filter_by(school_id=school_id).filter(FeeInvoice.assignment_id.isnot(None)).first():
        raise HTTPException(409, "Keep the billing configuration for posted learner invoices")
    db.delete(config)
    db.commit()
    return config
