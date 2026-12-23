"""Class archives and explicit retries for current published reports only."""
from io import BytesIO
import re
from typing import Literal
from uuid import UUID
from zipfile import ZipFile, ZIP_DEFLATED

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import Field
from pypdf import PdfWriter
from sqlalchemy import text
from sqlalchemy.orm import Session

from database.session import get_db
from routes import academic_core as ac, report_review as rr
from routes.class_reports import roster
from routes.workspace_access import record
from utils.report_mail import digest, recipients
from utils.school_context import SchoolContext

router = APIRouter(prefix="/academic/class-reports", tags=["Report review"])


def published(db, ctx, room, term):
    sid = ctx.school_id
    students = roster(room, term, db, ctx)
    period = ac._term(db, sid, term)
    stamps = dict(db.execute(text("""SELECT student_id,published_at FROM tutor_report_review
        WHERE school_id=:sid AND term_id=:term AND published IS NOT NULL"""),
        dict(sid=sid,term=term)).all())
    # Transfers may overlap the same term. Follow the report generator's placement.
    rows = [dict(s,stamp=stamps[s["id"]]) for s in students if s["id"] in stamps
            and ac.report_enrollment(db,sid,s["id"],period).class_id == room]
    return rows, len(students)


def failure_list(db, sid, term, rows, lock=False):
    failures = []
    query = """SELECT q.student_id,q.guardian_id,q.published_at,q.address_digest
        FROM tutor_report_mail q JOIN tutor_report_review r USING(school_id,student_id,term_id,published_at)
        WHERE q.school_id=:sid AND q.term_id=:term AND q.state='failed'
        AND q.student_id=ANY(CAST(:ids AS uuid[])) ORDER BY q.student_id,q.guardian_id"""
    if lock:
        query += " FOR UPDATE OF q"
    names = {r["id"]:r for r in rows}
    for item in db.execute(text(query),dict(sid=sid,term=term,ids=list(names))):
        student = names[item.student_id]
        email = recipients(db,sid,item.student_id).get(item.guardian_id)
        if not email or digest(email) != item.address_digest:
            continue
        key = digest(f"{sid}:{term}:{item.student_id}:{item.guardian_id}:{item.published_at}:{item.address_digest}")
        failures.append(dict(key=key,student=item.student_id,guardian=item.guardian_id,stamp=item.published_at,
                             learner=student["name"],number=student["number"],address=email))
    return failures


@router.get("/{room}/{term}/published")
def summary(room: UUID, term: UUID, response: Response, db: Session = Depends(get_db),
            context: SchoolContext = Depends(rr.managers)):
    response.headers["Cache-Control"] = "private, no-store"
    rows,total = published(db,context,room,term)
    failures = failure_list(db,context.school_id,term,rows)
    from routes.report_tracking import activity
    return dict(total=total,count=len(rows),activity=activity(db,context.school_id,term,rows),failed=sum(r["delivery"].get("failed",0) for r in rows),
                retries=[{k:f[k] for k in ("key","learner","number","address")} for f in failures])


class Retry(rr.Fields):
    keys: list[str] = Field(min_length=1)


@router.post("/{room}/{term}/retry")
def retry(room: UUID, term: UUID, payload: Retry, db: Session = Depends(get_db),
          context: SchoolContext = Depends(rr.managers)):
    sid = context.school_id
    rr.lock_school(db,sid)
    rows,_ = published(db,context,room,term)
    failures = {item["key"]:item for item in failure_list(db,sid,term,rows,lock=True)}
    keys = set(payload.keys)
    if not keys.issubset(failures):
        raise HTTPException(409,"Delivery or guardian access changed. Refresh before retrying.")
    for key in keys:
        f = failures[key]
        result = db.execute(text("""UPDATE tutor_report_mail SET state='queued', attempts=0,due=clock_timestamp()
            WHERE school_id=:sid AND student_id=:student AND term_id=:term AND guardian_id=:guardian
            AND published_at=:stamp AND state='failed'"""),
            dict(sid=sid,student=f["student"],term=term,guardian=f["guardian"],stamp=f["stamp"]))
        if result.rowcount != 1:
            raise HTTPException(409,"Delivery status changed. Refresh before retrying.")
    record(db,sid,context.user_id,"reports.retry",dict(room=str(room),term=str(term),keys=sorted(keys)))
    db.commit()
    return dict(queued=len(keys))


def safe_name(value):
    return re.sub(r"[^A-Za-z0-9_-]+","-",str(value or "")).strip("-")[:70]


@router.get("/{room}/{term}/export/{kind}")
def export(room: UUID, term: UUID, kind: Literal["pdf","zip"], db: Session = Depends(get_db),
           context: SchoolContext = Depends(rr.managers)):
    sid = context.school_id
    rows,_ = published(db,context,room,term)
    if not rows:
        raise HTTPException(404,"No published report cards for this class and term.")

    def copies():
        for index,row in enumerate(rows,1):
            pdf = db.scalar(text(f"SELECT published FROM tutor_report_review WHERE {rr.WHERE} AND published_at=:stamp"),
                            dict(**rr.keys(sid,row["id"],term),stamp=row["stamp"]))
            if not pdf:
                raise HTTPException(409,"Reports changed. Refresh and download again.")
            yield f'{index:03d}-{safe_name(row["number"])}-{safe_name(row["name"])}',bytes(pdf)

    output = BytesIO()
    if kind == "zip":
        with ZipFile(output,"w",ZIP_DEFLATED) as archive:
            for name,pdf in copies():
                archive.writestr(name+".pdf",pdf)
    else:
        writer = PdfWriter()
        for name,pdf in copies():
            writer.append(BytesIO(pdf),outline_item=name)
        writer.write(output)
        writer.close()
    record(db,sid,context.user_id,"reports.export",dict(room=str(room),term=str(term),kind=kind,count=len(rows)))
    db.commit()
    return Response(output.getvalue(),media_type="application/"+kind,headers={
        "Content-Disposition": f'attachment; filename="reports-{room}-{term}.{kind}"',
        "Cache-Control":"private, no-store","X-Report-Count":str(len(rows))})
