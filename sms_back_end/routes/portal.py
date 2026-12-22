from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from database.multi_tenant_school_management.models import ParentStudent, Person, SchoolClass, StudentEnrollment, Teacher
from database.multi_tenant_school_management.models.academic_core import AcademicYear, Assessment, AssessmentResult, TeachingAssignment
from database.multi_tenant_school_management.models.tutor_completion import Assignment, AssignmentSubmission, MasteryRecord, StudyPlan
from database.session import get_db
from database.multi_tenant_school_management.models import StudentAttendance, FeeInvoice, School
from database.multi_tenant_school_management.models.academic_core import AcademicTerm
from sqlalchemy import func
from utils.school_context import SchoolContext, get_school_context

router = APIRouter(prefix="/portal", tags=["Role Portals"])


def _student_snapshot(db: Session, context: SchoolContext, student_id):
    enrollment = db.query(StudentEnrollment).filter(
        StudentEnrollment.school_id == context.school_id,
        StudentEnrollment.student_id == student_id,
        StudentEnrollment.is_current.is_(True),
    ).first()
    if not enrollment:
        raise HTTPException(404, "No active enrolment for this learner")
    person = db.get(Person, student_id)
    assignments = []
    if enrollment and enrollment.class_id:
        assignments = db.query(Assignment).filter(
            Assignment.school_id == context.school_id,
            Assignment.class_id == enrollment.class_id,
            Assignment.status == "published",
        ).order_by(Assignment.due_at.asc().nullslast()).limit(20).all()
    periods = db.query(AcademicTerm).join(Assessment, Assessment.term_id == AcademicTerm.id).join(
        AssessmentResult, AssessmentResult.assessment_id == Assessment.id
    ).filter(AcademicTerm.school_id == context.school_id, Assessment.school_id == context.school_id,
             AssessmentResult.school_id == context.school_id, Assessment.is_published.is_(True),
             AssessmentResult.student_id == student_id).order_by(AcademicTerm.start_date.desc()).all()
    attendance = db.query(StudentAttendance.status,func.count(StudentAttendance.id)).filter_by(
        school_id=context.school_id,student_id=student_id).group_by(StudentAttendance.status).all()
    due = db.query(func.sum(FeeInvoice.balance)).filter_by(
        school_id=context.school_id,student_id=student_id).scalar()
    return {
        "reports": [dict(id=t.id, name=t.name, start=t.start_date) for t in periods],
        "attendance": dict(attendance),
        "fee_balance": str(due or "0.00"),
        "currency": db.get(School,context.school_id).currency,
        "student_id": student_id,
        "name": f"{person.first_name} {person.last_name}" if person else None,
        "enrollment": enrollment,
        "assignments": assignments,
        "submissions": db.query(AssignmentSubmission).filter(
            AssignmentSubmission.school_id == context.school_id,
            AssignmentSubmission.student_id == student_id,
        ).order_by(AssignmentSubmission.created_at.desc()).limit(20).all(),
        "results": db.query(AssessmentResult).join(Assessment, Assessment.id == AssessmentResult.assessment_id).filter(
            Assessment.school_id == context.school_id,
            Assessment.is_published.is_(True),
            AssessmentResult.school_id == context.school_id,
            AssessmentResult.student_id == student_id,
        ).order_by(AssessmentResult.created_at.desc()).limit(20).all(),
        "mastery": db.query(MasteryRecord).filter(
            MasteryRecord.school_id == context.school_id,
            MasteryRecord.student_id == student_id,
        ).order_by(MasteryRecord.mastery_score.asc()).limit(30).all(),
        "study_plans": db.query(StudyPlan).filter(
            StudyPlan.school_id == context.school_id,
            StudyPlan.student_id == student_id,
            StudyPlan.status == "active",
        ).order_by(StudyPlan.created_at.desc()).all(),
    }


@router.get("/me")
def my_portal(db: Session = Depends(get_db), context: SchoolContext = Depends(get_school_context)):
    if context.role in {"student", "prefect"}:
        return {"portal": "student", **_student_snapshot(db, context, context.user_id)}

    if context.role in {"parent", "guardian"}:
        links = db.query(ParentStudent).filter(ParentStudent.parent_id == context.user_id).all()
        return {
            "portal": "parent",
            "children": [_student_snapshot(db, context, link.student_id) for link in links],
        }

    if context.role in {"teacher", "class_teacher"}:
        teacher = db.query(Teacher).filter(
            Teacher.user_id == context.user_id,
            Teacher.school_id == context.school_id,
        ).first()
        if not teacher:
            raise HTTPException(status_code=403, detail="teacher profile is not linked to this school workspace")
        assignments = db.query(TeachingAssignment).filter(
            TeachingAssignment.school_id == context.school_id,
            TeachingAssignment.teacher_id == teacher.id,
            TeachingAssignment.is_active.is_(True),
        ).all()
        return {
            "portal": "teacher",
            "teaching_assignments": assignments,
            "pending_marking": db.query(AssignmentSubmission).join(
                Assignment, Assignment.id == AssignmentSubmission.assignment_id
            ).filter(
                AssignmentSubmission.school_id == context.school_id,
                Assignment.teacher_id == teacher.id,
                AssignmentSubmission.status == "submitted",
            ).order_by(AssignmentSubmission.submitted_at.asc()).limit(50).all(),
        }

    if not context.is_platform_admin and context.role not in {
        "school_admin", "principal", "vice_principal", "registrar", "head_of_department"
    }:
        return {"portal": "staff", "role": context.role}
    year = db.query(AcademicYear).filter_by(school_id=context.school_id, is_current=True).first()
    return {
        "portal": "management",
        "academic_year": year.name if year else None,
        "classes": db.query(SchoolClass).filter_by(school_id=context.school_id).count(),
        "teachers": db.query(Teacher).filter_by(school_id=context.school_id).count(),
        "role": context.role,
        "school_id": context.school_id,
        "active_students": db.query(StudentEnrollment).filter(
            StudentEnrollment.school_id == context.school_id,
            StudentEnrollment.is_current.is_(True),
        ).count(),
        "pending_submissions": db.query(AssignmentSubmission).filter(
            AssignmentSubmission.school_id == context.school_id,
            AssignmentSubmission.status == "submitted",
        ).count(),
    }
