"""Workspace balances, billing and salary administration."""
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from database.multi_tenant_school_management.models import (
    Class, Employee, EmployeePayment, EmployeePayroll, EmployeeSalaryStructure,
    FeeInvoice, FeePayment, FeePlan, Grade, Person, School, SchoolClass, SchoolFeeConfiguration,
    Student, StudentCredit, StudentEnrollment, Teacher, EmployeeCredit,
)
from database.session import get_db
from routes.finance_management.service.create_fee_payment import billing_context, issue, outstanding, apply_credit
from routes.finance_management.employee_managemen.service.payrol_service import employee_lock, EmployeePayrollService
from routes.workspace_access import record
from .service.plan_guard import managed, policy
from utils.school_context import SchoolContext, require_school_roles
from utils.school_pdf import document

router = APIRouter(prefix="/finance", tags=["School finance"])
FEES = ("school_admin", "bursar", "accountant", "cashier")
PAYROLL = ("school_admin", "payroll_officer", "accountant", "hr_manager")
Amount = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]


class Salary(BaseModel):
    model_config = ConfigDict(extra="forbid")
    basic_salary: Amount
    housing_allowance: Amount = Decimal(0)
    medical_allowance: Amount = Decimal(0)
    transport_allowance: Amount = Decimal(0)
    overtime_allowance: Amount = Decimal(0)
    other_allowance: Amount = Decimal(0)
    tax_percentage: Amount
    pension_percentage: Amount
    expected: UUID | None


@router.get("/fees")
def fees(db: Session = Depends(get_db), context: SchoolContext = Depends(require_school_roles(*FEES))):
    sid = context.school_id
    config = db.query(SchoolFeeConfiguration).filter_by(school_id=sid).first()
    grades = db.query(Grade).join(Class).join(SchoolClass).filter(SchoolClass.school_id == sid)
    learners = db.query(Student, Person, Class).join(Person, Person.id == Student.id).join(
        StudentEnrollment, StudentEnrollment.student_id == Student.id
    ).join(Class, Class.id == StudentEnrollment.class_id).filter(
        StudentEnrollment.school_id == sid, StudentEnrollment.is_current.is_(True),
        StudentEnrollment.status == "active").order_by(Person.last_name)
    return dict(config=config, grades=[dict(id=g.id, name=g.name) for g in grades],
        plans=db.query(FeePlan).filter_by(feeConfig_id=config.id).all() if config else [],
        learners=[dict(id=s.id, name=f"{p.first_name} {p.last_name} · {s.admission_number}",
                       grade=c.grade_id) for s,p,c in learners],
        invoices=db.query(FeeInvoice).filter_by(school_id=sid).order_by(FeeInvoice.period_start).all(),
        payments=db.query(FeePayment).filter_by(school_id=sid).order_by(FeePayment.created_at.desc()).all(),
        credits=db.query(StudentCredit).join(FeePayment).filter(FeePayment.school_id==sid, StudentCredit.amount>0).all())


@router.post("/fees/{student_id}/bill")
def bill(student_id: UUID, db: Session = Depends(get_db),
         context: SchoolContext = Depends(require_school_roles("school_admin", "bursar", "accountant"))):
    school, config, grade = billing_context(db, student_id)
    if managed(db, school.id, student_id, config.year_start, config.year_end):
        raise HTTPException(409, "Review the assigned plan or hold in Learner billing")
    count = issue(db, student_id, config, grade)
    if not count:
        raise HTTPException(409, "Invoices already exist in this billing period")
    bills = outstanding(db, school.id, student_id)
    if policy(db, school.id)["credit"] == "manual":
        bills = [i for i in bills if not i.assignment_id]
    apply_credit(db, school.id, student_id, bills)
    record(db, school.id, context.user_id, "finance.bill", {"count":count}, student_id)
    db.commit()
    return {"created":count}


def employee_name(db, employee):
    person = db.query(Person).join(Teacher, Teacher.user_id == Person.id).filter(
        Teacher.employee_id == employee.id, Teacher.school_id == employee.school_id).first()
    number = employee.employee_number or str(employee.id)
    return f"{person.first_name} {person.last_name} · {number}" if person else number


@router.get("/payroll")
def payroll(db: Session = Depends(get_db), context: SchoolContext = Depends(require_school_roles(*PAYROLL))):
    sid = context.school_id
    def rows(model):
        return db.query(model).join(Employee, Employee.id == model.employee_id).filter(
            Employee.school_id == sid).order_by(model.created_at.desc()).all()
    return dict(employees=[dict(id=e.id, name=employee_name(db,e)) for e in db.query(Employee).filter_by(school_id=sid)],
        salaries=[s for s in rows(EmployeeSalaryStructure) if s.active], payrolls=rows(EmployeePayroll),
        payments=rows(EmployeePayment), credits=[c for c in rows(EmployeeCredit) if c.amount>0])


@router.put("/payroll/{employee_id}/salary")
def salary(employee_id: UUID, payload: Salary, db: Session = Depends(get_db),
           context: SchoolContext = Depends(require_school_roles("school_admin", "hr_manager", "payroll_officer"))):
    employee_lock(db, employee_id)
    active = db.query(EmployeeSalaryStructure).filter_by(employee_id=employee_id, active=True).all()
    if len(active)>1 or (active[0].id if active else None) != payload.expected:
        raise HTTPException(409, "Salary structure changed. Review before saving.")
    if active:
        active[0].active = False
    item = EmployeeSalaryStructure(employee_id=employee_id, active=True, **payload.model_dump(exclude={"expected"}))
    summary = EmployeePayrollService.calculate_salary(item)
    db.add(item)
    db.flush()
    record(db, context.school_id, context.user_id, "payroll.salary", {"structure":str(item.id)})
    db.commit()
    return summary


@router.get("/payroll/{payroll_id}/payslip")
def payslip(payroll_id: UUID, db: Session = Depends(get_db),
            context: SchoolContext = Depends(require_school_roles(*PAYROLL))):
    row = db.query(EmployeePayroll, Employee).join(Employee).filter(
        Employee.school_id==context.school_id, EmployeePayroll.id==payroll_id).first()
    if not row:
        raise HTTPException(404, "Payroll record not found")
    pay, employee = row
    school = db.get(School, context.school_id)
    lines = [(employee_name(db, employee), school.currency)]
    for key in ("basic_salary","allowances","gross_salary","deductions","net_salary","amount_paid","balance"):
        lines.append((key.replace("_"," ").capitalize(), f"{getattr(pay,key):,.2f}"))
    return document(school, "Payslip", f"{pay.payroll_year} / {pay.payroll_month}   ·   {pay.status}",
                    lines, f"payslip-{pay.id}")
