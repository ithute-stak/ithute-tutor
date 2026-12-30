from routes.finance_management import family_invoices, operations
from utils.registration import selected
from decimal import Decimal
from uuid import UUID
from database.multi_tenant_school_management.models import Grade, Class, Student, FeePayment
from utils.school_pdf import document
from typing import Annotated
from fastapi import APIRouter, Depends, Header, HTTPException, Response
from routes.service.school_actions import check_membership_after_lock, verified_roles
from sqlalchemy.orm import Session

from database.multi_tenant_school_management.models import ParentStudent, Person, SchoolClass, StudentEnrollment, Teacher
from database.multi_tenant_school_management.models.academic_core import AcademicYear, Assessment, AssessmentResult, TeachingAssignment
from database.multi_tenant_school_management.models.tutor_completion import Assignment, AssignmentSubmission, MasteryRecord, StudyPlan
from database.session import get_db
from database.multi_tenant_school_management.models import StudentAttendance, FeeInvoice, School
from database.multi_tenant_school_management.models.academic_core import AcademicTerm
from sqlalchemy import func, text
from database.multi_tenant_school_management.models import Notification, Subject
from database.multi_tenant_school_management.models.academic_core import TimetableEntry
from database.multi_tenant_school_management.models.tutor_completion import Lesson
from utils.school_context import module_enabled
from utils.school_context import SchoolContext, get_school_context

router = APIRouter(prefix="/portal", tags=["Role Portals"])


def _schedule(db, sid, *, room=None, teacher=None, subjects=None):
    query = db.query(TimetableEntry, Subject.name).join(
        TeachingAssignment, TeachingAssignment.id == TimetableEntry.teaching_assignment_id
    ).join(Subject, Subject.id == TeachingAssignment.subject_id).join(
        AcademicTerm, AcademicTerm.id == TimetableEntry.term_id
    ).filter(TimetableEntry.school_id == sid, AcademicTerm.school_id == sid,
             TeachingAssignment.school_id == sid, TeachingAssignment.is_active.is_(True),
             AcademicTerm.is_current.is_(True), AcademicTerm.is_closed.is_(False))
    if subjects is not None:
        query = query.filter(TeachingAssignment.subject_id.in_(subjects))
    if teacher:
        query = query.filter(TeachingAssignment.teacher_id == teacher)
    elif room:
        query = query.filter(TeachingAssignment.class_id == room)
    else:
        return []
    days = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
    return [dict(day=days[t.day_of_week-1], time=f"{t.start_time:%H:%M}–{t.end_time:%H:%M}",
                 subject=name, room=t.room, assignment_id=t.teaching_assignment_id) for t,name in query.order_by(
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
    learner = context.role in {"student", "prefect"}
    subjects = selected(db, enrollment)
    lessons = []
    if learning and enrollment.class_id:
        lessons = db.query(Lesson).filter_by(school_id=context.school_id, class_id=enrollment.class_id,
            status="published").filter(True if subjects is None else Lesson.subject_id.in_(subjects)).order_by(Lesson.sequence,Lesson.created_at.desc()).limit(None if learner else 30).all()
        assignments = db.query(Assignment).filter(
            Assignment.school_id == context.school_id,
            Assignment.class_id == enrollment.class_id,
            Assignment.status == "published",
            True if subjects is None else Assignment.subject_id.in_(subjects),
        ).order_by(Assignment.due_at.asc().nullslast()).limit(None if learner else 20).all()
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
        "schedule": _schedule(db,context.school_id,room=enrollment.class_id,subjects=subjects),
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
        ).order_by(AssignmentSubmission.created_at.desc()).limit(None if learner else 20).all(),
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


def _profile(db, sid, enrollment):
    room = db.query(Class.name, Grade.name).join(Grade, Grade.id == Class.grade_id).join(
        SchoolClass, SchoolClass.class_id == Class.id).filter(
        SchoolClass.school_id == sid, Class.id == enrollment.class_id).first()
    year = db.query(AcademicYear.name).filter_by(school_id=sid, id=enrollment.academic_year_id).scalar()
    return dict(admission_number=db.query(Student.admission_number).filter_by(id=enrollment.student_id).scalar(),
                grade=room[1] if room else None, classroom=room[0] if room else None,
                year=year or enrollment.academic_year, start=enrollment.start_date)


def _statement(db, sid, student):
    access = family_invoices.policy(db, sid)
    config = operations.settings(db, sid)
    invoices = db.query(FeeInvoice).filter_by(school_id=sid, student_id=student).order_by(
        FeeInvoice.created_at.desc(), FeeInvoice.id).all()
    payments = db.query(FeePayment).filter_by(school_id=sid, student_id=student).order_by(
        FeePayment.created_at.desc(), FeePayment.id).all()
    return dict(
        invoices=[dict(pdf_id=i.id if access.allows(i) else None,
                       checkout=operations.offer(db, config, i) if access.allows(i) else None,
                       number=i.invoice_number, description=i.description, year=i.academic_year,
                       due=i.due_date, billed=str(i.amount_due or 0), paid=str(i.amount_paid or 0),
                       balance=str(i.balance or 0), status=i.status) for i in invoices],
        payments=[dict(number=p.payment_number, date=p.created_at.date(), amount=str(p.amount_paid))
                  for p in payments],
        balance=str(sum((i.balance or 0 for i in invoices), Decimal("0.00"))))


def _academic_snapshot(db, context, student):
    sid = context.school_id
    data = _student_snapshot(db, context, student)
    data.update(_profile(db, sid, data["enrollment"]))
    data["attendance_days"] = [dict(date=day, status=status) for day, status in db.query(
        StudentAttendance.attendance_date, StudentAttendance.status).filter_by(
        school_id=sid, student_id=student).order_by(StudentAttendance.attendance_date.desc()).all()]
    results = db.query(AssessmentResult, Assessment, Subject, AcademicTerm.name).join(
        Assessment, Assessment.id == AssessmentResult.assessment_id).join(
        Subject, Subject.id == Assessment.subject_id).join(AcademicTerm, AcademicTerm.id == Assessment.term_id).filter(
        Assessment.school_id == sid, AcademicTerm.school_id == sid, AssessmentResult.school_id == sid,
        AssessmentResult.student_id == student, Assessment.is_published.is_(True)
    ).order_by(Assessment.assessment_date.desc(), Assessment.id).all()
    data["results"] = [dict(id=r.id, title=a.title, subject=subject.name, term=term, date=a.assessment_date,
                            score=r.score, maximum=a.max_score, absent=r.is_absent, excused=r.is_excused)
                       for r, a, subject, term in results]
    from routes.academic_core import report_enrollment, summarize_results
    from utils.school_policy import rules_for
    from routes.report_review import enabled
    reviewed = enabled(db, sid)
    published = set(db.scalars(text("""SELECT term_id FROM tutor_report_review
        WHERE school_id=:sid AND student_id=:student AND published IS NOT NULL"""),
        {"sid": sid, "student": student})) if reviewed else set()
    activity = {}
    if reviewed and context.role in ("parent","guardian"):
        activity = {r.term_id:r for r in db.execute(text("""SELECT r.term_id,r.published_at,a.confirmed_at
            FROM tutor_report_review r LEFT JOIN tutor_report_activity a
            ON a.school_id=r.school_id AND a.student_id=r.student_id AND a.term_id=r.term_id
            AND a.published_at=r.published_at AND a.guardian_id=:guardian
            WHERE r.school_id=:sid AND r.student_id=:student AND r.published IS NOT NULL"""),
            dict(sid=sid,student=student,guardian=context.user_id))}
    # A reviewed PDF can be published without any published marks. Include
    # only this guardian's linked learner's released terms, never draft results.
    missing = activity.keys() - {report["id"] for report in data["reports"]}
    if missing:
        terms = db.query(AcademicTerm).filter(
            AcademicTerm.school_id == sid, AcademicTerm.id.in_(missing)).all()
        data["reports"].extend(dict(id=t.id, name=t.name, start=t.start_date) for t in terms)
        data["reports"].sort(key=lambda item: item["start"], reverse=True)
    defaults = rules_for(db, sid)
    for report in data["reports"]:
        if report["id"] in activity:
            entry = activity[report["id"]]
            report.update(publication=entry.published_at, confirmed=bool(entry.confirmed_at))
        report["available"] = not reviewed or report["id"] in published
        book = defaults.gradebook
        if book.gpa or book.credits or book.attendance:
            from routes.academic_core import report_card
            card = report_card(student,report["id"],db,context)
            report.update(average=card["overall_percentage"],grade=card["overall_grade"],subjects=card["subjects"])
            for name in ("gpa","credits","attendance_contribution"):
                if name in card:
                    report[name]=card[name]
            continue
        policy = defaults
        if defaults.grade_rules:
            placement = report_enrollment(db, sid, student, db.get(AcademicTerm, report["id"]))
            if placement.class_id:
                policy = defaults.for_grade(db.get(Class, placement.class_id).grade_id)
        rows = [(r, a, subject) for r, a, subject, _ in results if a.term_id == report["id"]]
        subjects, average = summarize_results(rows, [], policy)
        report.update(average=average, grade=policy.grade(average),
                      subjects=[dict(item, grade=policy.grade(item["percentage"])) for item in subjects])
    return data


def _family_snapshot(db, context, student):
    data = _academic_snapshot(db, context, student)
    data["statement"] = _statement(db, context.school_id, student)
    return data


def _learner_portal(db, context):
    sid, uid = context.school_id, context.user_id
    # A current placement takes priority over a future reservation.
    places = db.query(StudentEnrollment).filter_by(school_id=sid, student_id=uid)
    if not places.filter_by(is_current=True, status="active").first():
        reserved = places.filter_by(is_current=False, status="scheduled").order_by(
            StudentEnrollment.start_date, StudentEnrollment.id).first()
        if not reserved:
            raise HTTPException(404, "No active enrolment for this learner")
        person = db.get(Person, uid)
        return dict(portal="student", status="scheduled", student_id=uid,
                    name=f"{person.first_name} {person.last_name}", **_profile(db, sid, reserved))
    data = _academic_snapshot(db, context, uid)
    subject_ids = {item.subject_id for item in data["assignments"] + data["lessons"]}
    subjects = {str(key): name for key, name in db.query(Subject.id, Subject.name).filter(
        Subject.id.in_(subject_ids)).all()} if subject_ids else {}
    return dict(data, portal="student", subjects=subjects,
                learning=module_enabled(db, context.school_id, "learning"))


def _check_family_scope(db, context):
    sid = context.school_id
    # Policy and membership changes take the school row for update. Let
    # family readers run together, but recheck access after a pending edit.
    if db.query(School.id).filter_by(id=sid).with_for_update(read=True).first() is None:
        raise HTTPException(403, "Family access required")
    check_membership_after_lock(db, context)


def _require_family(db, context, student_id):
    _check_family_scope(db, context)
    sid = context.school_id
    if context.role not in ("parent", "guardian") or not db.query(ParentStudent).filter_by(
            school_id=sid, student_id=student_id, parent_id=context.user_id).first():
        raise HTTPException(403, "Family access required")
    enrollment = db.query(StudentEnrollment).filter_by(
        school_id=sid, student_id=student_id, status="active", is_current=True).first()
    if not enrollment:
        raise HTTPException(404, "No active enrolment")
    return enrollment


@router.get("/family/{student_id}/invoices/{invoice_id}.pdf")
def family_invoice(student_id: UUID, invoice_id: UUID, db: Session = Depends(get_db),
                   context: SchoolContext = Depends(verified_roles("parent", "guardian"))):
    _require_family(db, context, student_id)
    sid = context.school_id
    invoice = db.query(FeeInvoice).filter_by(school_id=sid, student_id=student_id, id=invoice_id).first()
    access = family_invoices.policy(db, sid)
    if not invoice or not access.allows(invoice):
        raise HTTPException(404, "Invoice unavailable")
    person = db.get(Person, student_id)
    name = f"{person.first_name} {person.last_name}" if person else "Learner"
    pdf = family_invoices.render(db, db.get(School, sid), invoice, name,
                                 db.get(Student, student_id).admission_number, access)
    pdf.headers["X-Tutor-User-Id"] = str(context.user_id)
    return pdf


@router.get("/family/{student_id}/statement.pdf")
def family_statement(student_id: UUID, db: Session = Depends(get_db),
                     context: SchoolContext = Depends(verified_roles("parent", "guardian"))):
    sid = context.school_id
    enrollment = _require_family(db, context, student_id)
    school = db.get(School, sid)
    person = db.get(Person, student_id)
    statement = _statement(db, sid, student_id)
    profile = _profile(db, sid, enrollment)
    lines = [("Admission number", profile["admission_number"] or "Pending"),
             ("Total outstanding", f"{school.currency} {statement['balance']}")]
    for i in statement["invoices"]:
        lines.append((f"Invoice {i['number']}   |   Due {i['due'] or 'unspecified'}", f"Balance {i['balance']}"))
        lines.append((f"Billed {i['billed']}   |   Paid {i['paid']}", i['status']))
    for payment in statement["payments"]:
        lines.append((f"Payment {payment['number']}   |   {payment['date']}", payment["amount"]))
    name = f"{person.first_name} {person.last_name}" if person else "Learner"
    pdf = document(school, "Fee statement", name, lines, "fee-statement")
    pdf.headers["X-Tutor-User-Id"] = str(context.user_id)
    return pdf


@router.get("/me")
def my_portal(db: Session = Depends(get_db), context: SchoolContext = Depends(get_school_context),
              response: Response = None,
              expected: Annotated[UUID | None, Header(alias="X-Tutor-Expected-Actor")] = None):
    if expected is not None and expected != context.user_id:
        raise HTTPException(403, "Account changed. Reload the workspace.")
    if response is not None:
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Tutor-User-Id"] = str(context.user_id)
    result = _portal(db, context)
    if result.get("status") == "scheduled":
        return result
    notices = db.query(Notification).filter_by(school_id=context.school_id, user_id=context.user_id
        ).order_by(Notification.created_at.desc()).limit(30).all()
    if notices:
        result["notices"] = [dict(id=n.id,title=n.title,message=n.message,is_read=n.is_read,
                                  created_at=n.created_at) for n in notices]
    return result


def _teacher_portal(db, context, teacher):
    from utils.learning_access import assignment_query
    from utils.school_date import school_today

    sid = context.school_id
    courses = db.query(TeachingAssignment, Class.name, Grade.name, Subject.name, AcademicYear).join(
        Class, Class.id == TeachingAssignment.class_id
    ).join(SchoolClass, SchoolClass.class_id == Class.id).join(Grade, Grade.id == Class.grade_id).join(
        Subject, Subject.id == TeachingAssignment.subject_id
    ).join(AcademicYear, AcademicYear.id == TeachingAssignment.academic_year_id).filter(
        TeachingAssignment.school_id == sid, SchoolClass.school_id == sid, AcademicYear.school_id == sid,
        TeachingAssignment.teacher_id == teacher.id, TeachingAssignment.is_active.is_(True),
        AcademicYear.is_closed.is_(False)
    ).order_by(AcademicYear.is_current.desc(), AcademicYear.start_date.desc(), Grade.name, Class.name, Subject.name).all()
    terms = db.query(AcademicTerm).filter_by(school_id=sid, is_closed=False).order_by(AcademicTerm.start_date).all()
    current = assignment_query(db, context)
    active = {link.id for link in current}
    learning = module_enabled(db, sid, "learning")
    assignments = []
    for link, classroom, grade, subject, year in courses:
        choices = [dict(id=t.id, name=t.name, start=t.start_date, end=t.end_date, current=t.is_current)
                   for t in terms if t.academic_year_id == year.id and link.term_id in (None, t.id)]
        if link.term_id and not choices:
            continue
        assignments.append(dict(id=link.id, class_id=link.class_id, subject_id=link.subject_id,
            academic_year_id=year.id, teacher_id=teacher.id, term_id=link.term_id,
            grade=grade, classroom=classroom, subject=subject, year=year.name, terms=choices,
            is_class_teacher=link.is_class_teacher, current=link.id in active))
    pending = []
    if learning:
        pending = db.query(AssignmentSubmission.id, Assignment.class_id, Assignment.subject_id).join(
            Assignment, Assignment.id == AssignmentSubmission.assignment_id
        ).filter(AssignmentSubmission.school_id == sid, Assignment.school_id == sid,
                 Assignment.teacher_id == teacher.id, AssignmentSubmission.status == "submitted",
                 current.filter(TeachingAssignment.class_id == Assignment.class_id,
                                TeachingAssignment.subject_id == Assignment.subject_id).exists()).all()
    from routes.learner_leave import config
    return dict(portal="teacher", lessons=config(db,sid).lessons, today=school_today(db, sid), learning=learning,
                schedule=_schedule(db, sid, teacher=teacher.id), teaching_assignments=assignments,
                pending_marking=[dict(id=i, class_id=c, subject_id=s) for i,c,s in pending])


def _family_queries(db, context):
    _check_family_scope(db, context)
    links = db.query(ParentStudent).join(StudentEnrollment,
        StudentEnrollment.student_id == ParentStudent.student_id).filter(
        ParentStudent.school_id == context.school_id, ParentStudent.parent_id == context.user_id,
        StudentEnrollment.school_id == context.school_id, StudentEnrollment.is_current.is_(True),
        StudentEnrollment.status == "active")
    upcoming = db.query(StudentEnrollment, Person).join(
        Person, Person.id == StudentEnrollment.student_id).filter(
        StudentEnrollment.scheduled_guardian_id == context.user_id,
        StudentEnrollment.school_id == context.school_id, StudentEnrollment.status == "scheduled")
    return links, upcoming


@router.get("/family/access")
def family_access(response: Response, db: Session = Depends(get_db),
                  context: SchoolContext = Depends(verified_roles("parent", "guardian"))):
    """Recheck every cached learner, without loading grades, leave reasons or statements."""
    if context.role not in {"parent", "guardian"}:
        raise HTTPException(403, "A family workspace is required.")
    links, upcoming = _family_queries(db, context)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Tutor-User-Id"] = str(context.user_id)
    return dict(school_id=context.school_id,
                active=sorted({row[0] for row in links.with_entities(ParentStudent.student_id).all()}),
                scheduled=sorted({row[0] for row in upcoming.with_entities(StudentEnrollment.student_id).all()}))


def _portal(db, context):
    if context.role in {"student", "prefect"}:
        return _learner_portal(db, context)

    if context.role in {"parent", "guardian"}:
        links, upcoming = _family_queries(db, context)
        return {
            "portal": "parent",
            "scheduled": [dict(name=f"{person.first_name} {person.last_name}", student_id=e.student_id,
                               **_profile(db, context.school_id, e)) for e,person in upcoming.all()],
            "children": [_family_snapshot(db, context, link.student_id) for link in links.all()],
        }

    if context.role in {"teacher", "class_teacher"}:
        teacher = db.query(Teacher).filter(
            Teacher.user_id == context.user_id,
            Teacher.school_id == context.school_id,
        ).first()
        if not teacher:
            raise HTTPException(status_code=403, detail="teacher profile is not linked to this school workspace")
        return _teacher_portal(db, context, teacher)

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
