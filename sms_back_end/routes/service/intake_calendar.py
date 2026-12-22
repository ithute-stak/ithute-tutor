"""School-local admission periods and idempotent activation of reserved places."""
import logging
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text
from database.multi_tenant_school_management.models import School, Student, StudentEnrollment, ParentStudent
from database.multi_tenant_school_management.models.academic_core import AcademicYear, AcademicTerm
from database.session import SessionLocal, bind_school
from utils.school_date import school_today

log = logging.getLogger(__name__)


def years(db, sid):
    return db.query(AcademicYear).filter_by(school_id=sid, is_closed=False).filter(
        AcademicYear.end_date >= school_today(db, sid)).order_by(AcademicYear.start_date)


def target_year(db, sid, key):
    choices = years(db, sid)
    if key:
        choices = choices.filter_by(id=UUID(str(key)))
    options = choices.with_for_update(read=True).limit(2).all()
    if len(options) != 1:
        raise HTTPException(409, "Select an open academic year in Online intake.")
    return options[0]


def period(db, sid, year, today):
    start = max(year.start_date, today)
    term = db.query(AcademicTerm).filter_by(
        school_id=sid, academic_year_id=year.id, is_closed=False
    ).filter(AcademicTerm.end_date >= start).order_by(AcademicTerm.start_date).first()
    return start, term


def activate_due(db, sid):
    today = school_today(db, sid)
    due = db.query(StudentEnrollment).filter_by(
        school_id=sid, status="scheduled", is_current=False
    ).filter(StudentEnrollment.start_date <= today)
    if not due.first():
        return 0
    school = db.query(School).filter_by(id=sid, is_active=True).with_for_update().first()
    if not school:
        return 0
    count = 0
    for row in due.order_by(StudentEnrollment.id).with_for_update().all():
        year = db.query(AcademicYear).filter_by(
            school_id=sid, id=row.academic_year_id, is_closed=False).first()
        if not year or not year.start_date <= today <= year.end_date:
            continue
        if db.query(StudentEnrollment).filter_by(
                school_id=sid, student_id=row.student_id, is_current=True).first():
            log.warning("Conflicting current enrolment for scheduled place %s", row.id)
            continue
        student = db.get(Student, row.student_id)
        if not student:
            continue
        student.class_id = row.class_id
        row.status, row.is_current = "active", True
        guardian = row.scheduled_guardian_id
        row.scheduled_guardian_id = None
        db.flush()
        if guardian:
            db.add(ParentStudent(school_id=sid, student_id=row.student_id, parent_id=guardian))
            db.flush()
        count += 1
    return count


def activate_schools():
    with SessionLocal() as db:
        ids = db.scalars(text("SELECT id FROM schools WHERE is_active")).all()
    for sid in ids:
        try:
            with SessionLocal() as db:
                bind_school(db, sid)
                count = activate_due(db, sid)
                db.commit()
                if count:
                    log.info("Activated %s scheduled enrolments for school %s", count, sid)
        except Exception:
            log.exception("Scheduled activation failed for school %s", sid)
