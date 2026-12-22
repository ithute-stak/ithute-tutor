from calendar import month_name, month_abbr
from decimal import Decimal, ROUND_HALF_UP

from fastapi import HTTPException

from database.multi_tenant_school_management.models import (
    Employee, EmployeeCredit, EmployeePaymentAllocation, EmployeePayroll, EmployeeSalaryStructure
)
from routes.workspace_access import record


def month_number(value):
    key = str(value).strip().lower()
    for i in range(1, 13):
        if key in (str(i), f"{i:02d}", month_name[i].lower(), month_abbr[i].lower()):
            return i
    raise HTTPException(422, "Invalid payroll month")


def employee_lock(db, employee_id):
    employee = db.query(Employee).filter_by(id=employee_id, school_id=db.info["school_id"]).with_for_update().first()
    if not employee:
        raise HTTPException(404, "Employee not found in this school")
    return employee


class EmployeePayrollService:
    @staticmethod
    def calculate_salary(structure):
        basic = structure.basic_salary or Decimal(0)
        allowances = sum(getattr(structure, name + "_allowance") or Decimal(0)
                         for name in ("housing", "transport", "medical", "overtime", "other"))
        gross = basic + allowances
        rates = [structure.tax_percentage or Decimal(0), structure.pension_percentage or Decimal(0)]
        if gross <= 0 or gross >= 10**10 or min(rates) < 0 or sum(rates) > 100:
            raise HTTPException(422, "Review gross pay and deduction rates")
        deductions = (gross * sum(rates) / 100).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
        return dict(basic_salary=basic, allowances=allowances, gross_salary=gross,
                    deductions=deductions, net_salary=gross-deductions)

    @staticmethod
    def generate_payroll(db, employee_id, payroll_month, payroll_year):
        employee_lock(db, employee_id)
        month = month_number(payroll_month)
        if not 1900 <= payroll_year <= 9999:
            raise HTTPException(422, "Invalid payroll year")
        for existing in db.query(EmployeePayroll).filter_by(employee_id=employee_id, payroll_year=payroll_year):
            if month_number(existing.payroll_month) == month:
                return existing
        active = db.query(EmployeeSalaryStructure).filter_by(employee_id=employee_id, active=True).all()
        if len(active) != 1:
            raise HTTPException(409, "Configure one active salary structure for this employee")
        salary = EmployeePayrollService.calculate_salary(active[0])
        payroll = EmployeePayroll(employee_id=employee_id, payroll_month=f"{month:02d}",
            payroll_year=payroll_year, **salary, amount_paid=Decimal(0), balance=salary["net_salary"])
        db.add(payroll)
        db.flush()
        credits = db.query(EmployeeCredit).filter_by(employee_id=employee_id).filter(
            EmployeeCredit.amount > 0, EmployeeCredit.source_payment_id.isnot(None)
        ).order_by(EmployeeCredit.created_at).with_for_update().all()
        for credit in credits:
            if not payroll.balance:
                break
            applied = min(credit.amount, payroll.balance)
            db.add(EmployeePaymentAllocation(payment_id=credit.source_payment_id, payroll_id=payroll.id,
                                              amount_allocated=applied))
            credit.amount -= applied
            payroll.balance -= applied
            payroll.amount_paid += applied
        payroll.status = "paid" if not payroll.balance else "partial" if payroll.amount_paid else "unpaid"
        record(db, db.info["school_id"], db.info["actor"], "payroll.generate", {"payroll":str(payroll.id)})
        db.commit()
        return payroll
