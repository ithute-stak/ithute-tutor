"""Manager-only class review, with publication bound to each PDF and recipient list."""
from base64 import b64encode
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from database.session import get_db
from database.multi_tenant_school_management.models import Class, Grade, Person, Student, StudentEnrollment
from routes import report_review as rr
from routes import academic_core as ac
from utils.report_mail import digest, recipients
from utils.school_context import SchoolContext

router = APIRouter(prefix="/academic/class-reports", tags=["Report review"])


@router.get("/classes")
def classes(db: Session = Depends(get_db), context: SchoolContext = Depends(rr.managers)):
    return [dict(id=r.id, name=f"{g.name} · {r.name}") for r,g in db.query(Class,Grade).join(
        Grade, Grade.id == Class.grade_id).join(ac.SchoolClass, ac.SchoolClass.class_id == Class.id)
        .filter(ac.SchoolClass.school_id == context.school_id).order_by(Grade.name,Class.name)]


def eligible(db, sid, room, term):
    if not rr.enabled(db, sid):
        raise HTTPException(409, "Enable reviewed publication in School Configurations first.")
    ac._school_class(db, sid, room)
    period = ac._term(db, sid, term)
    e = StudentEnrollment
    return db.query(e.student_id).filter(e.school_id == sid, e.class_id == room,
        e.academic_year_id == period.academic_year_id, e.status.in_(["active","completed","graduated"]),
        e.start_date <= period.end_date, (e.end_date == None) | (e.end_date >= period.start_date)).distinct()


@router.get("/{room}/{term}")
def roster(room: UUID, term: UUID, db: Session = Depends(get_db), context: SchoolContext = Depends(rr.managers)):
    sid = context.school_id
    ids = eligible(db, sid, room, term)
    rows = db.query(Student, Person).join(Person, Person.id == Student.id).filter(
        Student.id.in_(ids)).order_by(Person.last_name, Person.first_name)
    counts = {}
    for student,state,n in db.execute(text("""SELECT q.student_id,q.state,count(*) FROM tutor_report_mail q
        JOIN tutor_report_review r USING(school_id,student_id,term_id,published_at)
        WHERE q.school_id=:sid AND q.term_id=:term GROUP BY q.student_id,q.state"""),dict(sid=sid,term=term)):
        counts.setdefault(student,{})[state] = n
    return [dict(id=s.id, name=f"{p.first_name} {p.last_name}",number=s.admission_number,
                 delivery=counts.get(s.id,{})) for s,p in rows]


def prepare(db, context, room, term, student):
    sid = context.school_id
    if ac.report_enrollment(db,sid,student,ac._term(db,sid,term)).class_id != room:
        raise HTTPException(409, "Class changed during this term. Review individually.")
    pdf, version = rr.generate(db,context,student,term)
    contacts = recipients(db,sid,student)
    token = digest(f"{room}:{version}:{sorted(contacts.items())}")
    old = db.scalar(text(f"SELECT published FROM tutor_report_review WHERE {rr.WHERE}"),
                    rr.keys(sid,student,term))
    return pdf, token, contacts, bool(old and bytes(old)==pdf)


@router.post("/{room}/{term}/preview/{student}")
def preview(room: UUID, term: UUID, student: UUID, db: Session = Depends(get_db),
            context: SchoolContext = Depends(rr.managers)):
    if not eligible(db,context.school_id,room,term).filter(StudentEnrollment.student_id==student).first():
        raise HTTPException(409, "Learner is no longer in this class.")
    pdf,token,contacts,unchanged = prepare(db,context,room,term,student)
    return dict(pdf=b64encode(pdf).decode(), preview=token, recipients=len(contacts), unchanged=unchanged)


class Item(rr.Approval):
    student: UUID


class Batch(rr.Fields):
    reports: list[Item] = Field(min_length=1,max_length=20)


@router.post("/{room}/{term}/publish")
def publish(room: UUID, term: UUID, payload: Batch, db: Session = Depends(get_db),
            context: SchoolContext = Depends(rr.managers)):
    sid = context.school_id
    rr.lock_school(db,sid)
    allowed = {row[0] for row in eligible(db,sid,room,term)}
    prepared = []
    for item in payload.reports:
        if item.student not in allowed:
            raise HTTPException(409, "Roster changed. Generate fresh previews.")
        allowed.remove(item.student)
        pdf,token,contacts,unchanged = prepare(db,context,room,term,item.student)
        if token != item.preview or unchanged:
            raise HTTPException(409, "Report or guardian list changed. Generate fresh previews.")
        prepared.append((item.student,pdf,token,contacts))
    queued = 0
    for student,pdf,token,contacts in prepared:
        stamp = rr.save_pdf(db,context,student,term,pdf,token)
        for guardian,address in contacts.items():
            db.execute(text("""INSERT INTO tutor_report_mail
                (school_id,student_id,term_id,guardian_id,published_at,address_digest)
                VALUES (:sid,:student,:term,:guardian,:stamp,:address)"""),
                dict(sid=sid,student=student,term=term,guardian=guardian,stamp=stamp,address=digest(address)))
            queued += 1
    db.commit()
    return dict(published=len(prepared),queued=queued)
