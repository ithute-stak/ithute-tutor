from fastapi import HTTPException
from utils.school_date import school_today

from database.multi_tenant_school_management.models import SchoolClass, StudentEnrollment


def occupancy(db, school_id, class_id):
    return db.query(StudentEnrollment).filter_by(
        school_id=school_id, class_id=class_id, is_current=True
    ).count()


def peak_occupancy(db, school_id, class_id):
    from collections import Counter
    totals = Counter(year for (year,) in db.query(StudentEnrollment.academic_year_id).filter(
        StudentEnrollment.school_id == school_id, StudentEnrollment.class_id == class_id,
        StudentEnrollment.is_current.is_(True) | (StudentEnrollment.status == "scheduled")))
    unassigned = totals.pop(None, 0)
    return max(occupancy(db, school_id, class_id), unassigned + max(totals.values(), default=0))


def reserve_place(db, school_id, class_id):
    # Hold the same row lock through enrolment, transfer and capacity changes.
    link = db.query(SchoolClass).filter_by(
        school_id=school_id, class_id=class_id
    ).populate_existing().with_for_update().first()
    if not link:
        raise HTTPException(404, "Class is not enabled in this school")
    # Include seats due today even if the activation worker has not run yet.
    due = db.query(StudentEnrollment).filter_by(
        school_id=school_id, class_id=class_id, status="scheduled"
    ).filter(StudentEnrollment.start_date <= school_today(db, school_id)).count()
    if occupancy(db, school_id, class_id) + due >= link.capacity:
        raise HTTPException(409, "This class is full")
