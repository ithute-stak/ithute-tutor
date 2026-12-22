from uuid import UUID
from fastapi import HTTPException
from database.multi_tenant_school_management.models import School, Class, SchoolClass, FeeInvoice
from routes.finance_management.service.create_fee_payment import money

from sqlalchemy.orm import Session

from database.finace_management.models.feeConfigurations import SchoolFeeConfiguration
from database.finace_management.models.feePlan import FeePlan
from database.finace_management.schemas.feePlan import FeePlanCreate, FeePlanUpdate


def _school_plan_query(db: Session, school_id: UUID):
    return (
        db.query(FeePlan)
        .join(SchoolFeeConfiguration, SchoolFeeConfiguration.id == FeePlan.feeConfig_id)
        .filter(SchoolFeeConfiguration.school_id == school_id)
    )


def validate(db, plan, school_id):
    if not db.query(Class).join(SchoolClass).filter(SchoolClass.school_id == school_id,
                                                   Class.grade_id == plan.grade_id).first():
        raise HTTPException(422, "Choose a grade offered at this school")
    existing = db.query(FeePlan).filter_by(feeConfig_id=plan.feeConfig_id, grade_id=plan.grade_id)
    if plan.id:
        existing = existing.filter(FeePlan.id != plan.id)
    if existing.first():
        raise HTTPException(409, "This grade already has a fee plan")
    if not plan.name or not plan.name.strip() or not sum(money(n) for n in (
            plan.first_quarter, plan.second_quarter, plan.third_quarter, plan.fourth_quarter)):
        raise HTTPException(422, "Enter a plan name and at least one positive amount")


def create_fee_plan(db: Session, payload: FeePlanCreate, school_id: UUID):
    db.query(School).filter_by(id=school_id).with_for_update().one()
    config = (
        db.query(SchoolFeeConfiguration)
        .filter(
            SchoolFeeConfiguration.id == payload.feeConfig_id,
            SchoolFeeConfiguration.school_id == school_id,
        )
        .first()
    )
    if config is None:
        return None
    plan = FeePlan(**payload.model_dump())
    validate(db, plan, school_id)
    db.add(plan)
    db.commit()
    db.refresh(plan)
    return plan


def get_fee_plans(db: Session, school_id: UUID):
    return _school_plan_query(db, school_id).all()


def get_fee_plan(db: Session, plan_id: UUID, school_id: UUID):
    return _school_plan_query(db, school_id).filter(FeePlan.id == plan_id).first()


def update_fee_plan(db: Session, plan_id: UUID, payload: FeePlanUpdate, school_id: UUID):
    db.query(School).filter_by(id=school_id).with_for_update().one()
    plan = get_fee_plan(db, plan_id, school_id)
    if not plan:
        return None
    for key, value in payload.model_dump(exclude_unset=True).items():
        if value is None and key != "description":
            raise HTTPException(422, "Plan fields cannot be empty")
        setattr(plan, key, value)
    validate(db, plan, school_id)
    db.commit()
    db.refresh(plan)
    return plan


def delete_fee_plan(db: Session, plan_id: UUID, school_id: UUID):
    db.query(School).filter_by(id=school_id).with_for_update().one()
    plan = get_fee_plan(db, plan_id, school_id)
    if not plan:
        return None
    if db.query(FeeInvoice).filter_by(fee_plan_id=plan.id).first():
        raise HTTPException(409, "This plan has invoices")
    db.delete(plan)
    db.commit()
    return plan
