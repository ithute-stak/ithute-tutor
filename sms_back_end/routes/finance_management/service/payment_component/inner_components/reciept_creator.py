from pathlib import Path

from routes.finance_management.service.payment_component.inner_components.other.generate_reciept_pdf import generate_receipt_pdf


def receipt_path(school_id, payment_id):
    return Path("private_receipts") / str(school_id) / f"{payment_id}.pdf"


def build_payment_receipt_pdf(
        student,
        payment,
        allocation_results,
        remaining_credit,
        total_balance
):

    path = receipt_path(payment.school_id, payment.id)
    path.parent.mkdir(parents=True, exist_ok=True)
    generate_receipt_pdf(
        file_path=str(path), student=student, payment=payment,
        allocation_results=allocation_results, remaining_credit=remaining_credit,
        total_balance=total_balance,
    )
    return {
        "receipt_number": payment.payment_number,
        "receipt_file": f"/api/student-fee-payments/{payment.id}/receipt",
        "academic_year": str(payment.created_at.year),
        "receipt_sequence": payment.payment_number,
    }
