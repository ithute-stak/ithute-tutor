from datetime import date, datetime, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from database.multi_tenant_school_management.models import ParentStudent, Student, StudentEnrollment, Person
from database.multi_tenant_school_management.models.classes import Class
from database.multi_tenant_school_management.models.school_class import SchoolClass
from database.multi_tenant_school_management.models.tutor_completion import AdmissionApplication, StudentDocument
from database.session import get_db
from routes.service.school_actions import check_membership_after_lock, lock_school_read, verified_roles
from utils.school_context import SchoolContext, require_school_roles

router = APIRouter(prefix="/admissions", tags=["Admissions"])
MANAGERS = ("school_admin", "principal", "vice_principal", "registrar", "admissions_officer")


class AdmissionCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra='forbid')
    applicant_first_name: str = Field(min_length=1, max_length=120)
    applicant_last_name: str = Field(min_length=1, max_length=120)
    date_of_birth: date | None = None
    guardian_name: str = Field(min_length=1, max_length=200)
    guardian_email: str | None = Field(default=None, max_length=255)
    guardian_phone: str | None = Field(default=None, max_length=80)
    desired_grade_id: UUID | None = None
    desired_class_id: UUID | None = None
    notes: str | None = Field(default=None, max_length=4000)


class AdmissionDecision(BaseModel):
    # Bind a review to the operator and status seen when that tab opened.
    # Permissions and the recorded reviewer still come from SchoolContext.
    expected_reviewer: UUID | None = None
    expected_status: str | None = Field(default=None, min_length=1, max_length=40)
    reviewed_document_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=4)
    eligibility_reviewed: bool = Field(default=False, strict=True)
    verified_guardian: bool = False
    status: Literal["under_review", "accepted", "waitlisted", "rejected", "enrolled"]
    notes: str | None = None


class DocumentCreate(BaseModel):
    document_type: str = Field(min_length=2, max_length=80)
    title: str = Field(min_length=2, max_length=200)
    storage_url: str = Field(min_length=3)


class DocumentReview(BaseModel):
    status: Literal["pending", "verified", "rejected"]


def _student_belongs_to_school(db: Session, school_id: UUID, student_id: UUID) -> bool:
    return db.query(StudentEnrollment).filter(
        StudentEnrollment.school_id == school_id,
        StudentEnrollment.student_id == student_id,
    ).first() is not None


def _assert_document_access(db: Session, context: SchoolContext, student_id: UUID) -> None:
    if not _student_belongs_to_school(db, context.school_id, student_id):
        raise HTTPException(status_code=404, detail="student record not found in this school")
    if context.is_platform_admin or context.role in MANAGERS:
        return
    if context.role == "student" and context.user_id == student_id:
        return
    if context.role in ("parent","guardian"):
        linked = db.query(ParentStudent).filter(
            ParentStudent.school_id == context.school_id,
            ParentStudent.parent_id == context.user_id,
            ParentStudent.student_id == student_id,
        ).first()
        if linked:
            return
    raise HTTPException(status_code=403, detail="not permitted to view this learner's documents")


ADMISSION_TRANSITIONS = {
    "draft": {"submitted"},
    "submitted": {"under_review", "accepted", "waitlisted", "rejected"},
    "under_review": {"accepted", "waitlisted", "rejected"},
    "waitlisted": {"under_review", "accepted", "rejected"},
    "accepted": {"under_review"},
    "rejected": {"under_review"},
    "declined": {"under_review"},
    "expired": {"under_review"},
    "withdrawn": set(),
    "enrolled": set(),
}


def validate_admission_transition(current: str, target: str) -> None:
    if target == "enrolled" and current != "enrolled":
        raise HTTPException(409, "Enrolment requires creating a linked student record")
    if current != target and target not in ADMISSION_TRANSITIONS.get(current, set()):
        raise HTTPException(409, "Invalid admission status transition")


def private_applications(response: Response, db: Session = Depends(get_db),
                         context: SchoolContext = Depends(verified_roles(*MANAGERS))) -> SchoolContext:
    """Resolve the current reviewer under a shared lock for the duration of the request."""
    lock_school_read(db, context)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Tutor-User-Id"] = str(context.user_id)
    return context


@router.get("/applications")
def list_applications(
    status: str | None = None,
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(private_applications),
):
    query = db.query(AdmissionApplication).filter(AdmissionApplication.school_id == context.school_id)
    if status:
        query = query.filter(AdmissionApplication.status == status)
    return query.order_by(AdmissionApplication.created_at.desc()).all()


@router.get("/applications/page")
def page_applications(
    status: Literal["draft", "submitted", "under_review", "accepted", "waitlisted", "rejected", "declined", "withdrawn", "expired", "enrolled"] | None = None,
    offset: int = Query(0, ge=0, le=1000000),
    limit: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(private_applications),
):
    query = db.query(AdmissionApplication).filter(AdmissionApplication.school_id == context.school_id)
    if status:
        query = query.filter(AdmissionApplication.status == status)
    total = query.count()
    items = query.order_by(AdmissionApplication.created_at.desc(), AdmissionApplication.id.desc()).offset(offset).limit(limit).all()
    return {"items": items, "total": total, "offset": offset, "limit": limit}


@router.get("/applications/{application_id}")
def get_application(
    application_id: UUID,
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(private_applications),
):
    application = db.query(AdmissionApplication).filter(
        AdmissionApplication.id == application_id,
        AdmissionApplication.school_id == context.school_id,
    ).first()
    if application is None:
        raise HTTPException(404, "Admission application not found")
    return application


@router.post("/applications")
def create_application(
    payload: AdmissionCreate,
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(private_applications),
):
    if payload.date_of_birth and payload.date_of_birth > date.today():
        raise HTTPException(422, "Date of birth cannot be in the future")
    if payload.desired_class_id or payload.desired_grade_id:
        offered = db.query(Class).join(SchoolClass, SchoolClass.class_id == Class.id).filter(
            SchoolClass.school_id == context.school_id
        )
        if payload.desired_class_id:
            offered = offered.filter(Class.id == payload.desired_class_id)
        if payload.desired_grade_id:
            offered = offered.filter(Class.grade_id == payload.desired_grade_id)
        if offered.first() is None:
            raise HTTPException(422, "Selected grade or class is not offered in this school")
    application = AdmissionApplication(school_id=context.school_id, **payload.model_dump())
    db.add(application)
    db.commit()
    db.refresh(application)
    return application


@router.put("/applications/{application_id}/decision")
def decide_application(
    application_id: UUID,
    payload: AdmissionDecision,
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(require_school_roles(*MANAGERS)),
):
    from routes.school_intake import _lock
    if payload.expected_reviewer is not None and payload.expected_reviewer != context.user_id:
        raise HTTPException(403, "Reviewer account changed. Reload admissions.")
    _lock(db,context.school_id)
    check_membership_after_lock(db, context)
    application = db.query(AdmissionApplication).filter(
        AdmissionApplication.id == application_id,
        AdmissionApplication.school_id == context.school_id,
    ).with_for_update().first()
    if not application:
        raise HTTPException(status_code=404, detail="admission application not found")
    from routes.applicant import ensure_current, require_interview, deadline
    ensure_current(db,application)
    if payload.expected_status is not None and payload.expected_status != application.status:
        raise HTTPException(412, "Application changed. Review the current status before deciding.")
    validate_admission_transition(application.status, payload.status)
    from routes.school_intake import approval
    from routes.workspace_access import record
    if application.status == "enrolled":
        raise HTTPException(409, "Enrolled applications are final.")
    target = payload.status
    if application.intake and target == "accepted":
        # Use the submitted snapshot even when the school has changed this register.
        flags = application.intake.get("review_questions", [])
        if flags and not payload.eligibility_reviewed:
            raise HTTPException(409, "Review the flagged eligibility answers before approval.")
        require_interview(db,application)
        target = approval(db, application, payload.reviewed_document_ids)
        if flags:
            record(db, context.school_id, context.user_id, "admissions.eligibility",
                   dict(application=str(application.id), revision=application.intake.get("revision"),
                        questions=flags, outcome=target))
        if target == "accepted" and application.status != target:
            deadline(db,application,payload.verified_guardian)
    record(db, context.school_id, context.user_id, "admissions.decision",
           {"application":str(application.id),"from":application.status,"to":target})
    previous = application.status
    application.status = target
    application.notes = payload.notes if payload.notes is not None else application.notes
    application.reviewed_by = context.user_id
    application.reviewed_at = datetime.now(timezone.utc)
    if target == "accepted" and previous != target and (application.intake or {}).get("consent"):
        from routes.school_intake import issue_letter
        db.flush()
        if payload.verified_guardian and not (context.is_platform_admin or context.role in ("school_admin","principal","vice_principal")):
            raise HTTPException(403, "Only a school administrator can enable family access.")
        issue_letter(db, application, context.user_id if payload.verified_guardian else None)
    db.commit()
    db.refresh(application)
    return application


@router.get("/students/{student_id}/documents")
def list_documents(
    student_id: UUID,
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(verified_roles(*MANAGERS, "student", "parent", "guardian")),
    response: Response = None,
):
    lock_school_read(db, context)
    _assert_document_access(db, context, student_id)
    if response is not None:
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Tutor-User-Id"] = str(context.user_id)
    return db.query(StudentDocument).filter(
        StudentDocument.school_id == context.school_id,
        StudentDocument.student_id == student_id,
    ).order_by(StudentDocument.created_at.desc()).all()


@router.post("/students/{student_id}/documents")
def add_document(
    student_id: UUID,
    payload: DocumentCreate,
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(private_applications),
):
    if not db.get(Student, student_id) or not _student_belongs_to_school(db, context.school_id, student_id):
        raise HTTPException(status_code=404, detail="student not found in this school")
    document = StudentDocument(school_id=context.school_id, student_id=student_id, **payload.model_dump())
    from routes.workspace_access import record
    db.add(document)
    db.flush()
    record(db, context.school_id, context.user_id, "admissions.student_document_added",
           {"id":str(document.id)}, subject=student_id)
    db.commit()
    db.refresh(document)
    return document


@router.put("/documents/{document_id}/review")
def review_document(
    document_id: UUID,
    payload: DocumentReview,
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(private_applications),
):
    document = db.query(StudentDocument).filter(
        StudentDocument.id == document_id,
        StudentDocument.school_id == context.school_id,
    ).with_for_update().first()
    if not document:
        raise HTTPException(status_code=404, detail="student document not found")
    from routes.workspace_access import record
    record(db, context.school_id, context.user_id, "admissions.student_document_reviewed",
           {"id":str(document.id), "from":document.status, "to":payload.status},
           subject=document.student_id)
    document.status = payload.status
    if payload.status == "verified":
        document.verified_by = context.user_id
        document.verified_at = datetime.now(timezone.utc)
    else:
        document.verified_by = None
        document.verified_at = None
    db.commit()
    db.refresh(document)
    return document


class AdmissionStudentLink(BaseModel):
    student_id: UUID


@router.post("/applications/{application_id}/enrol")
def link_enrolled_student(
    application_id: UUID,
    payload: AdmissionStudentLink,
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(private_applications),
):
    application = db.query(AdmissionApplication).filter(
        AdmissionApplication.id == application_id,
        AdmissionApplication.school_id == context.school_id,
    ).with_for_update().first()
    if application is None:
        raise HTTPException(404, "Admission application not found")
    if application.enrolled_student_id and application.enrolled_student_id != payload.student_id:
        raise HTTPException(409, "Application already linked to another learner")
    if application.status not in ("accepted", "enrolled"):
        raise HTTPException(409, "Application must be accepted first")
    if getattr(application, "intake", None):
        raise HTTPException(409, "Use verified placement for online applications.")
    student = db.query(Student).join(StudentEnrollment, StudentEnrollment.student_id == Student.id).filter(
        Student.id == payload.student_id,
        StudentEnrollment.school_id == context.school_id,
        StudentEnrollment.is_current.is_(True),
        StudentEnrollment.status == "active",
    ).with_for_update(of=Student).first()
    if student is None:
        raise HTTPException(404, "Active student not found in this school")
    if application.enrolled_student_id == student.id and application.status == "enrolled":
        return {"student_id": student.id, "admission_number": student.admission_number, "status": "enrolled"}
    if application.status != "accepted":
        raise HTTPException(409, "Historical enrolment requires manual reconciliation")
    person = db.get(Person, student.id)
    if not person or (person.first_name.strip().casefold(), person.last_name.strip().casefold()) != (
        application.applicant_first_name.strip().casefold(), application.applicant_last_name.strip().casefold()
    ) or (application.date_of_birth and person.date_of_birth != application.date_of_birth):
        raise HTTPException(422, "Student identity does not match the application")
    enrollment = db.query(StudentEnrollment).filter(
        StudentEnrollment.student_id == student.id,
        StudentEnrollment.school_id == context.school_id,
        StudentEnrollment.is_current.is_(True),
        StudentEnrollment.status == "active",
    ).first()
    if application.desired_class_id and enrollment.class_id != application.desired_class_id:
        raise HTTPException(422, "Enrolled class does not match the application")
    if application.desired_grade_id:
        classroom = db.get(Class, enrollment.class_id) if enrollment.class_id else None
        if not classroom or classroom.grade_id != application.desired_grade_id:
            raise HTTPException(422, "Enrolled grade does not match the application")
    application.enrolled_student_id = student.id
    application.status = "enrolled"
    application.reviewed_by = context.user_id
    application.reviewed_at = datetime.now(timezone.utc)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Student already linked to an application in this school") from exc
    return {"student_id": student.id, "admission_number": student.admission_number, "status": "enrolled"}
