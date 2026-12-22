"""Reserve a globally unique learner ID using the selected school's format."""
from datetime import datetime, timedelta, timezone
from secrets import randbelow
from uuid import uuid5

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

from database.multi_tenant_school_management.models import Student, StudentAdmissionReservation
from utils.school_date import school_today
from utils.school_policy import NumberFormat, rules_for


class StudentAdmissionNumberService:
    @staticmethod
    def generate_admission_number(db, school_id, *, commit=True, admission_year=None):
        fmt = rules_for(db, school_id).numbering
        stem = fmt.stem(admission_year or school_today(db, school_id).year)
        now = datetime.now(timezone.utc)
        db.query(StudentAdmissionReservation).filter(
            StudentAdmissionReservation.is_used.is_(False),
            StudentAdmissionReservation.expires_at < now,
        ).delete(synchronize_session=False)
        for _ in range(100):
            number = stem + str(randbelow(10 ** fmt.digits)).zfill(fmt.digits)
            if db.query(Student.id).filter_by(admission_number=number).first():
                continue
            try:
                with db.begin_nested():
                    # Namespace the reservation by school without changing the
                    # global unique constraint on the learner's identifier.
                    db.add(StudentAdmissionReservation(
                        id=uuid5(school_id, number), admission_number=number,
                        expires_at=now + timedelta(minutes=30)))
                if commit:
                    db.commit()
                return number
            except IntegrityError:
                continue
        raise HTTPException(409, "No number available. Increase the digit count or change the prefix.")

    @staticmethod
    def claim(db, school_id, number, *, admission_year=None):
        fmt = rules_for(db, school_id).numbering
        row = db.query(StudentAdmissionReservation).filter_by(
            admission_number=number).with_for_update().first()
        error = HTTPException(409, "Reserve a new admission number for this school.")
        if not number.strip() or len(number) > 255 or db.query(Student.id).filter_by(admission_number=number).first():
            raise error
        if not row:
            # Existing API integrations supply manual IDs in the default mode.
            if fmt != NumberFormat():
                raise error
            return
        stem = fmt.stem(admission_year or school_today(db, school_id).year)
        if (row.id != uuid5(school_id, number) or row.is_used
                or row.expires_at <= datetime.now(timezone.utc)
                or not number.startswith(stem) or len(number) != len(stem) + fmt.digits):
            raise error
        row.is_used = True
