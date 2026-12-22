from sqlalchemy import Column, String, Float, ForeignKey, UUID
from database.base import Base

class MpesaTransaction(Base):
    __tablename__ = "mpesa_transactions"

    school_id = Column(UUID(as_uuid=True), ForeignKey("schools.id"))
    student_id = Column(String, nullable=False)
    conversation_id = Column(String, unique=True, nullable=False)
    transaction_reference = Column(String, unique=True, nullable=False)

    amount = Column(Float, nullable=False)
    phone = Column(String, nullable=False)

    status = Column(String, default="PENDING")
    mpesa_transaction_id = Column(String, nullable=True)


