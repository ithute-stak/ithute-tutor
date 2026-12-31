from uuid import uuid4
from decimal import Decimal

from sqlalchemy import Column, Numeric, ForeignKey, DateTime, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from datetime import datetime, timezone

from database.base import Base


def _utc_timestamp():
    # Existing student_credits.created_at stores UTC without a timezone offset.
    return datetime.now(timezone.utc).replace(tzinfo=None)


class StudentCredit(Base):
    __tablename__ = "student_credits"
    academic_year = Column(String(255))
    student_id = Column(UUID(as_uuid=True), ForeignKey("students.id"))
    source_payment_id = Column(UUID(as_uuid=True), ForeignKey("fee_payments.id"))

    amount = Column(Numeric(12,2))

    created_at = Column(DateTime, default=_utc_timestamp)

    student = relationship("Student", back_populates="credits")
    source_payment = relationship("FeePayment", back_populates="credits")
