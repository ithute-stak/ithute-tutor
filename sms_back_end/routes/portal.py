from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from database.multi_tenant_school_management.models import ParentStudent, Person, SchoolClass, StudentEnrollment, Teacher
from database.multi_tenant_school_management.models.academic_core import AcademicYear, Assessment, AssessmentResult, TeachingAssignment
from database.multi_tenant_school_management.models.tutor_completion import Assignment, AssignmentSubmission, MasteryRecord, StudyPlan
from database.session import get_db
from database.multi_tenant_school_management.models import StudentAttendance, FeeInvoice, School
from database.multi_tenant_school_management.models.academic_core import AcademicTerm
from sqlalchemy import func
from database.multi_tenant_school_management.models import Notification, Subject
from database.multi_tenant_school_management.models.academic_core import TimetableEntry
from database.multi_tenant_school_management.models.tutor_completion import Lesson
from utils.school_context import module_enabled
from utils.school_context import SchoolContext, get_school_context

router = APIRouter(prefix="/portal", tags=["Role Portals"])


def _schedule(db, sid, *, room=None, teacher=None):
    query = db.query(TimetableEntry, Subject.name).join(
        TeachingAssignment, TeachingAssignment.id == TimetableEntry.teaching_assignment_id
    ).join(Subject, Subject.id == TeachingAssignment.subject_id).join(
        AcademicTerm, AcademicTerm.id == TimetableEntry.term_id
    ).filter(TimetableEntry.school_id == sid, AcademicTerm.school_id == sid,
             TeachingAssignment.school_id == sid, TeachingAssignment.is_active.is_(True),
             AcademicTerm.is_current.is_(True), AcademicTerm.is_closed.is_(False))
    if teacher:
        query = query.filter(TeachingAssignment.teacher_id == teacher)
    elif room:
        query = query.filter(TeachingAssignment.class_id == room)
    else:
        return []
    days = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
    return [dict(day=days[t.day_of_week-1], time=f"{t.start_time:%H:%M}–{t.end_time:%H:%M}",
                 subject=name, room=t.room) for t,name in query.order_by(
                    TimetableEntry.day_of_week, TimetableEntry.start_time)]


def _student_snapshot(db: Session, context: SchoolContext, student_id):
    enrollment = db.query(StudentEnrollment).filter(
        StudentEnrollment.school_id == context.school_id,
        StudentEnrollment.student_id == student_id,
        StudentEnrollment.is_current.is_(True),
        StudentEnrollment.status == "active",
    ).first()
    if not enrollment:
        raise HTTPException(404, "No active enrolment for this learner")
    person = db.get(Person, student_id)
    assignments = []
    learning = module_enabled(db, context.school_id, "learning")
    lessons = []
    if learning and enrollment.class_id:
        lessons = db.query(Lesson).filter_by(school_id=context.school_id, class_id=enrollment.class_id,
            status="published").order_by(Lesson.sequence,Lesson.created_at.desc()).limit(30).all()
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
        "schedule": _schedule(db,context.school_id,room=enrollment.class_id),
        "lessons": lessons,
        "reports": [dict(id=t.id, name=t.name, start=t.start_date) for t in periods],
        "attendance": dict(attendance),
        "fee_balance": str(due or "0.00"),
        "currency": db.get(School,context.school_id).currency,
        "student_id": student_id,
        "name": f"{person.first_name} {person.last_name}" if person else None,
        "enrollment": enrollment,
        "assignments": assignments,
        "submissions": [] if not learning else db.query(AssignmentSubmission).filter(
            AssignmentSubmission.school_id == context.school_id,
            AssignmentSubmission.student_id == student_id,
        ).order_by(AssignmentSubmission.created_at.desc()).limit(20).all(),
        "results": db.query(AssessmentResult).join(Assessment, Assessment.id == AssessmentResult.assessment_id).filter(
            Assessment.school_id == context.school_id,
            Assessment.is_published.is_(True),
            AssessmentResult.school_id == context.school_id,
            AssessmentResult.student_id == student_id,
        ).order_by(AssessmentResult.created_at.desc()).limit(20).all(),
        "mastery": [] if not learning else db.query(MasteryRecord).filter(
            MasteryRecord.school_id == context.school_id,
            MasteryRecord.student_id == student_id,
        ).order_by(MasteryRecord.mastery_score.asc()).limit(30).all(),
        "study_plans": [] if not learning else db.query(StudyPlan).filter(
            StudyPlan.school_id == context.school_id,
            StudyPlan.student_id == student_id,
            StudyPlan.status == "active",
        ).order_by(StudyPlan.created_at.desc()).all(),
    }


@router.get("/me")
def my_portal(db: Session = Depends(get_db), context: SchoolContext = Depends(get_school_context)):
    result = _portal(db, context)
    notices = db.query(Notification).filter_by(school_id=context.school_id, user_id=context.user_id
        ).order_by(Notification.created_at.desc()).limit(30).all()
    if notices:
        result["notices"] = [dict(id=n.id,title=n.title,message=n.message,is_read=n.is_read,
                                  created_at=n.created_at) for n in notices]
    return result


def _portal(db, context):
    if context.role in {"student", "prefect"}:
        return {"portal": "student", **_student_snapshot(db, context, context.user_id)}

    if context.role in {"parent", "guardian"}:
        links = db.query(ParentStudent).join(StudentEnrollment,
            StudentEnrollment.student_id == ParentStudent.student_id).filter(
            ParentStudent.school_id == context.school_id, ParentStudent.parent_id == context.user_id,
            StudentEnrollment.school_id == context.school_id, StudentEnrollment.is_current.is_(True),
            StudentEnrollment.status == "active").all()
        upcoming = db.query(StudentEnrollment, Person).join(
            Person, Person.id == StudentEnrollment.student_id).filter(
            StudentEnrollment.scheduled_guardian_id == context.user_id,
            StudentEnrollment.school_id == context.school_id, StudentEnrollment.status == "scheduled").all()
        return {
            "portal": "parent",
            "scheduled": [dict(name=f"{person.first_name} {person.last_name}", year=e.academic_year,
                               start=e.start_date, student_id=e.student_id) for e,person in upcoming],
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
            "schedule": _schedule(db,context.school_id,teacher=teacher.id),
            "teaching_assignments": assignments,
            "pending_marking": [] if not module_enabled(db,context.school_id,"learning") else db.query(AssignmentSubmission).join(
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
