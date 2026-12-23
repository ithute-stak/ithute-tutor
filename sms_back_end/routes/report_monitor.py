"""Read-only overview of published copies. No draft fields or report bytes."""
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from pydantic import BaseModel, Field
from fastapi import HTTPException
from database.multi_tenant_school_management.models import School
from utils import monitor_export as exports
from fastapi import APIRouter, Depends, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from database.session import get_db
from routes.report_review import managers, get_style
from utils.report_mail import NEXT_DUE, digest
from utils.school_context import SchoolContext

router = APIRouter(prefix="/academic", tags=["Report review"])


def schedule(row, style):
    if not row.guardian:
        return "unlinked", None
    if row.confirmed or row.opened or row.downloaded:
        return "seen", None
    if not style.reviewed or not row.active:
        return "paused", None
    if not row.email:
        return "ineligible", None
    address = digest(row.email)
    if row.state == "queued" and row.manual_address == address:
        return "manual", row.due
    if row.auto_count and row.auto_count >= style.max_reminders:
        return "exhausted", None
    if not style.automatic or not row.auto_address:
        return "off", None
    if address != row.auto_address or row.state == "queued":
        return "ineligible", None
    if row.delivery not in (None,"sent","link"):
        return "blocked", None
    return "automatic", row.scheduled


@router.get("/report-monitor")
def monitor(response: Response, db: Session = Depends(get_db), context: SchoolContext = Depends(managers)):
    response.headers["Cache-Control"] = "private, no-store"
    style = get_style(db,context)
    rows = db.execute(text("""SELECT r.student_id,r.term_id,r.published_at,
        concat_ws(' ',p.first_name,p.last_name) AS learner,st.admission_number AS number,
        t.name AS term,t.start_date,c.id AS room_id,concat_ws(' · ',g.name,c.name) AS room,
        ps.parent_id AS guardian,u.username AS parent,acct.email,
        s.is_active AND s.is_registered AS active,m.state AS delivery,m.accepted_at,
        a.confirmed_at AS confirmed,a.opened_at AS opened,a.downloaded_at AS downloaded,
        a.state,a.due,a.address_digest AS manual_address,a.auto_address,
        a.requested_at,a.reminded_at,a.auto_count,a.auto_last_at,a.auto_status,a.history,
        """+NEXT_DUE+""" AS scheduled
        FROM tutor_report_review r JOIN schools s ON s.id=r.school_id
        JOIN tutor_report_style d ON d.school_id=r.school_id
        JOIN students st ON st.id=r.student_id JOIN persons p ON p.id=st.id
        JOIN academic_terms t ON t.school_id=r.school_id AND t.id=r.term_id
        LEFT JOIN LATERAL (SELECT e.class_id FROM student_enrollments e
            WHERE e.school_id=r.school_id AND e.student_id=r.student_id
            AND e.academic_year_id=t.academic_year_id AND e.start_date<=t.end_date
            AND (e.end_date IS NULL OR e.end_date>=t.start_date)
            ORDER BY e.start_date DESC,e.is_current DESC LIMIT 1) placement ON true
        LEFT JOIN school_class sc ON sc.school_id=r.school_id AND sc.class_id=placement.class_id
        LEFT JOIN classes c ON c.id=sc.class_id LEFT JOIN grades g ON g.id=c.grade_id
        LEFT JOIN parent_students ps ON ps.school_id=r.school_id AND ps.student_id=r.student_id
        LEFT JOIN users u ON u.id=ps.parent_id
        LEFT JOIN school_memberships sm ON sm.school_id=r.school_id AND sm.user_id=u.id
            AND sm.is_active AND sm.role IN ('guardian','parent')
        LEFT JOIN tutor_local_accounts acct ON acct.user_id=sm.user_id AND acct.enabled
            AND acct.password_hash IS NOT NULL AND u.channel='local_school' AND u.auth_user_id IS NULL
        LEFT JOIN tutor_report_activity a ON a.school_id=r.school_id AND a.student_id=r.student_id
            AND a.term_id=r.term_id AND a.guardian_id=ps.parent_id AND a.published_at=r.published_at
        LEFT JOIN tutor_report_mail m ON m.school_id=r.school_id AND m.student_id=r.student_id
            AND m.term_id=r.term_id AND m.guardian_id=ps.parent_id AND m.published_at=r.published_at
        WHERE r.school_id=:sid AND r.published IS NOT NULL
        ORDER BY t.start_date DESC,g.name,c.name,p.last_name,p.first_name,u.username"""),
        dict(sid=context.school_id))
    items = []
    for row in rows:
        status,due = schedule(row,style)
        item = dict(row._mapping)
        for key in ("auto_address","manual_address","active","scheduled","due"):
            item.pop(key)
        item.update(status=status,next_at=due)
        items.append(item)
    return dict(rows=items,limit=style.max_reminders,automatic=style.automatic,reviewed=style.reviewed)


class MonitorFilters(BaseModel):
    term: str = Field("", max_length=36)
    room: str = Field("", max_length=36)
    query: str = Field("", max_length=512)
    status: str = "all"


@router.post("/report-monitor/export/{kind}")
def export_monitor(kind: Literal["xlsx", "pdf"], selection: MonitorFilters,
                   db: Session = Depends(get_db), context: SchoolContext = Depends(managers)):
    if selection.status not in {"all", *exports.METRICS}:
        raise HTTPException(422, "Unknown monitoring status.")
    data = monitor(Response(), db, context)
    school = db.get(School, context.school_id)
    try:
        zone = ZoneInfo(school.timezone or "Africa/Maseru")
    except (ValueError, ZoneInfoNotFoundError):
        raise HTTPException(409, "Review the time zone in school settings.") from None
    query = selection.query.strip().lower()
    rows = [r for r in data["rows"]
            if (not selection.room or str(r["room_id"] or "none") == selection.room)
            and (not selection.term or str(r["term_id"]) == selection.term)
            and query in " ".join(str(r[k] or "") for k in ("number", "learner", "parent", "email")).lower()
            and exports.flags(r)[selection.status]]
    if not rows:
        raise HTTPException(404, "No matching reports. Refresh activity and try again.")
    rows.sort(key=lambda r: (r["next_at"] is None, r["next_at"]))
    title = f"{school.name} · Report card monitoring"
    scope = [exports.METRICS.get(selection.status, "All reports")]
    if selection.term:
        scope.append(f'{rows[0]["term"]} · {rows[0]["start_date"].year}')
    if selection.room:
        scope.append(rows[0]["room"] or "Unassigned")
    if query:
        scope.append("Search applied")
    scope.append(f"{datetime.now(zone):%Y-%m-%d %H:%M} {zone}")
    render = exports.pdf if kind == "pdf" else exports.excel
    body = render(title, "  /  ".join(scope), *exports.prepare(rows, data["limit"], zone))
    return Response(body, media_type="application/pdf" if kind == "pdf" else
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Cache-Control": "private, no-store",
                             "Content-Disposition": f'attachment; filename="report-monitor.{kind}"'})
