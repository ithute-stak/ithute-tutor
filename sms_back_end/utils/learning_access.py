from fastapi import HTTPException
from sqlalchemy import or_

from database.multi_tenant_school_management.models import ParentStudent, StudentEnrollment, Teacher
from database.multi_tenant_school_management.models.academic_core import AcademicYear, AcademicTerm, TeachingAssignment
from routes.academic_core import _school_class, _school_subject

TEACHERS = {"teacher","class_teacher"}
LEARNERS = {"student","prefect"}
FAMILY = {"parent","guardian"}
LEADERS = {"principal","school_admin","vice_principal"}


def assignment_query(db, context):
    return db.query(TeachingAssignment).join(Teacher).join(
        AcademicYear, AcademicYear.id == TeachingAssignment.academic_year_id
    ).outerjoin(AcademicTerm, AcademicTerm.id == TeachingAssignment.term_id).filter(
        Teacher.school_id == context.school_id, Teacher.user_id == context.user_id,
        TeachingAssignment.school_id == context.school_id, TeachingAssignment.is_active.is_(True),
        AcademicYear.school_id == context.school_id, AcademicYear.is_current.is_(True), AcademicYear.is_closed.is_(False),
        or_(TeachingAssignment.term_id.is_(None), (AcademicTerm.school_id == context.school_id) &
            AcademicTerm.is_current.is_(True) & AcademicTerm.is_closed.is_(False))
    )


def require_course(db, context, room, subject):
    classroom = _school_class(db,context.school_id,room)
    _school_subject(db,context.school_id,classroom,subject)
    if context.role in TEACHERS and not assignment_query(db,context).filter(
        TeachingAssignment.class_id == room, TeachingAssignment.subject_id == subject
    ).first():
        raise HTTPException(403, "This class and subject are not assigned to you")


def learner_access(db, context, student_id):
    placement = db.query(StudentEnrollment).filter_by(
        school_id=context.school_id, student_id=student_id, is_current=True, status="active"
    ).first()
    if placement:
        if context.is_platform_admin or context.role in LEADERS:
            return placement
        if context.role in LEARNERS and context.user_id == student_id:
            return placement
        if context.role in FAMILY and db.query(ParentStudent).filter_by(
            parent_id=context.user_id,school_id=context.school_id,student_id=student_id
        ).first():
            return placement
        if context.role in TEACHERS and assignment_query(db,context).filter(
            TeachingAssignment.class_id == placement.class_id
        ).first():
            return placement
    raise HTTPException(403, "Learner unavailable in this workspace")
