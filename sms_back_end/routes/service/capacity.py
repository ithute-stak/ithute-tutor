from fastapi import HTTPException

from database.multi_tenant_school_management.models import SchoolClass, StudentEnrollment


def occupancy(db, school_id, class_id):
    return db.query(StudentEnrollment).filter_by(
        school_id=school_id, class_id=class_id, is_current=True
    ).count()


def reserve_place(db, school_id, class_id):
    # Hold the same row lock through enrolment, transfer and capacity changes.
    link = db.query(SchoolClass).filter_by(
        school_id=school_id, class_id=class_id
    ).populate_existing().with_for_update().first()
    if not link:
        raise HTTPException(404, "Class is not enabled in this school")
    if occupancy(db, school_id, class_id) >= link.capacity:
        raise HTTPException(409, "This class is full")
