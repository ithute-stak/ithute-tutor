from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from database.multi_tenant_school_management.models import StudentAttendance, StudentEnrollment
from routes import learner_leave as leave
from routes.register import TEACHERS, assigned, open_period
from database.multi_tenant_school_management.schemas.student_attendance import (
    StudentAttendanceCreate,
    StudentAttendanceResponse,
    StudentAttendanceUpdate,
)
from database.session import get_db
from routes.service.crud.student_attendance import create_attendance, delete_attendance
from routes.service.student_attendance_kpi import build_student_attendance_kpi
from utils.school_context import SchoolContext, require_school_roles

READ_ROLES = ("school_admin", "principal", "vice_principal", "teacher", "class_teacher", "registrar")

router = APIRouter(prefix="/student-attendance", tags=["Student Attendance"])


def _school_records(db, context):
    # Attendance ownership is persisted on the record, even after a transfer.
    school_id = context.school_id
    rows = db.query(StudentAttendance).filter(StudentAttendance.school_id == school_id)
    if context.role in TEACHERS:
        rows = rows.filter(StudentAttendance.classroom_id.in_(
            assigned(db, context, StudentAttendance.attendance_date).correlate(StudentAttendance)
        ))
    return rows


def _school_record(db, attendance_id, context):
    return _school_records(db, context).filter(StudentAttendance.id == attendance_id).first()


@router.get("/kpi")
def attendance_dashboard_kpi(
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(require_school_roles(*READ_ROLES)),
):
    return build_student_attendance_kpi(_school_records(db, context).all())


@router.post("/", response_model=StudentAttendanceResponse)
def create_student_attendance(
    payload: StudentAttendanceCreate,
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(
        require_school_roles("school_admin", "principal", "vice_principal", "teacher", "class_teacher", "registrar")
    ),
):
    leave.lock_admins(db,context.school_id)
    request_id=leave.approved(db,context.school_id,payload.attendance_date).get(payload.student_id)
    if request_id and payload.status!="excused":
        raise HTTPException(409,"Approved leave must be recorded as excused.")
    enrollment = (
        db.query(StudentEnrollment)
        .filter(
            StudentEnrollment.student_id == payload.student_id,
            StudentEnrollment.school_id == context.school_id,
            StudentEnrollment.is_current.is_(True),
            StudentEnrollment.start_date <= payload.attendance_date,
        )
        .with_for_update().first()
    )
    if enrollment is None:
        raise HTTPException(status_code=404, detail="Student is not enrolled in this school")
    leave.unlocked(leave.config(db,context.school_id),payload.attendance_date,db,enrollment.class_id,context)
    if payload.classroom_id is not None and enrollment.class_id != payload.classroom_id:
        raise HTTPException(status_code=400, detail="Student is not enrolled in the selected class")

    existing = (
        db.query(StudentAttendance)
        .filter(
            StudentAttendance.school_id == context.school_id,
            StudentAttendance.student_id == payload.student_id,
            StudentAttendance.attendance_date == payload.attendance_date,
        )
        .first()
    )
    if existing:
        raise HTTPException(status_code=409, detail="Attendance is already recorded for this student on this date")

    if context.role in TEACHERS and (enrollment.class_id,) not in assigned(db, context, payload.attendance_date).all():
        raise HTTPException(403, "Class not assigned")
    if payload.status not in {"present", "late", "absent", "excused"}:
        raise HTTPException(422, "Invalid attendance status")
    from utils.school_policy import check_attendance
    check_attendance(db, context.school_id, payload.attendance_date)
    term, year = open_period(db, context.school_id, payload.attendance_date)
    attendance = create_attendance(db, payload, context.school_id)
    attendance.school_id = context.school_id
    attendance.academic_year_id = year.id if year else None
    attendance.term_id = term.id if term else None
    if attendance.classroom_id is None:
        attendance.classroom_id = enrollment.class_id
    if request_id:
        leave.link(db,context.school_id,request_id,attendance)
    db.commit()
    db.refresh(attendance)
    return attendance


@router.get("/", response_model=list[StudentAttendanceResponse])
def get_all_student_attendance(
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(require_school_roles(*READ_ROLES)),
):
    return _school_records(db, context).order_by(StudentAttendance.attendance_date.desc()).all()


@router.get("/{attendance_id}", response_model=StudentAttendanceResponse)
def get_single_student_attendance(
    attendance_id: UUID,
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(require_school_roles(*READ_ROLES)),
):
    attendance = _school_record(db, attendance_id, context)
    if not attendance:
        raise HTTPException(status_code=404, detail="Attendance record not found in this school")
    return attendance


@router.put("/{attendance_id}", response_model=StudentAttendanceResponse)
def update_student_attendance(
    attendance_id: UUID,
    payload: StudentAttendanceUpdate,
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(
        require_school_roles("school_admin", "principal", "vice_principal", "teacher", "class_teacher", "registrar")
    ),
):
    leave.lock_admins(db,context.school_id)
    attendance = _school_record(db, attendance_id, context)
    if attendance is None:
        raise HTTPException(status_code=404, detail="Attendance record not found in this school")

    leave.protect(db,context.school_id,attendance,context)
    open_period(db, context.school_id, attendance.attendance_date)
    if payload.status is not None and payload.status not in {"present", "late", "absent", "excused"}:
        raise HTTPException(422, "Invalid attendance status")
    if (payload.classroom_id not in (None, attendance.classroom_id)
            or payload.attendance_date not in (None, attendance.attendance_date)):
        raise HTTPException(409, "The register date and placement are fixed. Ask an administrator to correct the entry.")
    for key, value in payload.model_dump(exclude_unset=True).items():
        if key == "remarks" or (key == "status" and value is not None):
            setattr(attendance, key, value)
    db.commit()
    db.refresh(attendance)
    return attendance


@router.delete("/{attendance_id}")
def delete_student_attendance_route(
    attendance_id: UUID,
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(
        require_school_roles("school_admin", "principal", "vice_principal", "registrar")
    ),
):
    leave.lock_admins(db,context.school_id)
    entry = _school_record(db, attendance_id, context)
    if entry is None:
        raise HTTPException(status_code=404, detail="Attendance record not found in this school")
    leave.protect(db,context.school_id,entry,context)
    open_period(db, context.school_id, entry.attendance_date)
    attendance = delete_attendance(db, attendance_id)
    if not attendance:
        raise HTTPException(status_code=404, detail="Attendance record not found")
    return {"message": "Attendance deleted successfully"}
