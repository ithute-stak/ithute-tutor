"""Send a single current report per active, linked guardian through Tutor's private relay."""
from email.message import EmailMessage
from hashlib import sha256

from sqlalchemy import text
from database.config.config import settings
from database.session import SessionLocal, bind_school


def digest(value):
    return sha256(value.encode()).hexdigest()


def recipients(db, sid, student):
    rows = db.execute(text("""SELECT p.parent_id,a.email FROM parent_students p
        JOIN school_memberships m ON m.school_id=p.school_id AND m.user_id=p.parent_id
        JOIN tutor_local_accounts a ON a.user_id=p.parent_id
        JOIN users u ON u.id=p.parent_id
        JOIN schools s ON s.id=p.school_id
        WHERE p.school_id=:sid AND p.student_id=:student AND s.is_active AND s.is_registered
        AND m.is_active AND m.role IN ('parent','guardian') AND a.enabled AND a.password_hash IS NOT NULL
        AND u.channel='local_school' AND u.auth_user_id IS NULL
        ORDER BY p.parent_id"""), dict(sid=sid, student=student))
    return dict(rows.all())


def message_for(row, address):
    message = EmailMessage()
    message["From"] = "Ithute Tutor <tutor@ithute.co.ls>"
    message["To"] = address
    message["Subject"] = "Your learner’s term report is available"
    key = digest(f"{row.school_id}:{row.student_id}:{row.term_id}:{row.guardian_id}:{row.published_at}")
    message["Message-ID"] = f"<report-{key}@tutor.ithute.co.ls>"
    link = settings.TUTOR_FRONTEND_URL.rstrip("/") + "/dashboard?family=results"
    message.set_content(f"{row.name}\n\nA term report has been published. Sign in to the parent portal "
                        f"and open Results to view the latest copy.\n{link}\n\nPlease keep this report private.")
    message.add_attachment(bytes(row.published), maintype="application", subtype="pdf", filename="term-report.pdf")
    if len(message.as_bytes()) > 512 * 1024:
        # The relay rejects the entire stream if any message exceeds this size.
        message.set_payload(message.get_payload()[:1])
    return message


def deliver(db, sid, send):
    bind_school(db, sid)
    row = db.execute(text("""SELECT q.*,r.published,r.published_at AS current_stamp,s.name,
            (d.style->>'reviewed')::boolean AS reviewed
        FROM tutor_report_mail q JOIN tutor_report_review r USING(school_id,student_id,term_id)
        JOIN tutor_report_style d USING(school_id) JOIN schools s ON s.id=q.school_id
        WHERE q.school_id=:sid AND q.state='queued' AND q.due<=clock_timestamp()
        ORDER BY q.due LIMIT 1 FOR UPDATE OF q SKIP LOCKED"""), dict(sid=sid)).first()
    if not row:
        return False
    address = recipients(db, sid, row.student_id).get(row.guardian_id)
    state = "cancelled"
    error = None
    if (row.reviewed and row.published_at == row.current_stamp and address
            and digest(address) == row.address_digest):
        try:
            message = message_for(row, address)
            send(message)
            state = "sent" if any(message.iter_attachments()) else "link"
        except Exception as exc:
            state = "failed" if row.attempts >= 4 else "queued"
            error = exc
    db.execute(text("""UPDATE tutor_report_mail SET state=:state,attempts=attempts+1,
        accepted_at=CASE WHEN :state IN ('sent','link') THEN clock_timestamp() END,
        due=clock_timestamp()+interval '5 minutes'*(attempts+1)
        WHERE school_id=:sid AND student_id=:student AND term_id=:term
        AND published_at=:stamp AND guardian_id=:guardian"""),
        dict(state=state,sid=sid,student=row.student_id,term=row.term_id,
             stamp=row.published_at,guardian=row.guardian_id))
    db.commit()
    if error:
        raise error
    return True


def deliver_reports(send):
    with SessionLocal() as db:
        schools = db.scalars(text("SELECT id FROM schools WHERE is_active AND is_registered")).all()
    for sid in schools:
        with SessionLocal() as db:
            for _ in range(25):
                if not deliver(db, sid, send):
                    break
            for _ in range(25):
                if not deliver_reminder(db,sid,send):
                    break
            for _ in range(25):
                if not deliver_automatic(db,sid,send):
                    break


def deliver_reminder(db,sid,send):
    bind_school(db,sid)
    item = db.execute(text("""SELECT a.*,s.name,r.published_at AS current_stamp,
        (d.style->>'reviewed')::boolean AS reviewed FROM tutor_report_activity a
        JOIN tutor_report_review r USING(school_id,student_id,term_id)
        JOIN tutor_report_style d USING(school_id) JOIN schools s ON s.id=a.school_id
        WHERE a.school_id=:sid AND a.state='queued' AND a.due<=clock_timestamp()
        ORDER BY a.due LIMIT 1 FOR UPDATE OF a SKIP LOCKED"""),dict(sid=sid)).first()
    if not item:
        return False
    address = recipients(db,sid,item.student_id).get(item.guardian_id)
    state = "cancelled"
    error = None
    if (address and digest(address)==item.address_digest and item.reviewed
            and item.published_at==item.current_stamp
            and not (item.opened_at or item.downloaded_at or item.confirmed_at)):
        key = digest(f"{sid}:{item.student_id}:{item.term_id}:{item.guardian_id}:{item.requested_at}")
        message = reminder_message(item.name,address,key)
        try:
            send(message)
            state = "sent"
        except Exception as exc:
            error = exc
            state = "failed" if item.attempts>=4 else "queued"
    db.execute(text("""UPDATE tutor_report_activity SET state=:state,attempts=attempts+1,
        reminded_at=CASE WHEN :state='sent' THEN clock_timestamp() ELSE reminded_at END,
        due=clock_timestamp()+interval '5 minutes'*(attempts+1)
        WHERE school_id=:sid AND student_id=:student AND term_id=:term
        AND guardian_id=:guardian AND published_at=:stamp"""),
        dict(state=state,sid=sid,student=item.student_id,term=item.term_id,
             guardian=item.guardian_id,stamp=item.published_at))
    db.commit()
    if error:
        raise error
    return True


def reminder_message(name,address,key):
    message = EmailMessage()
    message["From"] = "Ithute Tutor <tutor@ithute.co.ls>"
    message["To"] = address
    message["Message-ID"] = f"<reminder-{key}@tutor.ithute.co.ls>"
    message["Subject"] = "Reminder to review a school report"
    link = settings.TUTOR_FRONTEND_URL.rstrip("/")+"/dashboard?family=results"
    message.set_content(f"{name}\n\nPlease sign in and open Results to review your learner’s report. "
                        f"If you already read the attachment, you can confirm receipt in Tutor.\n{link}")
    return message


# Shared by the delivery worker and the manager dashboard. PostgreSQL greatest
# ignores NULL values, so the first delay applies even without an email.
NEXT_DUE = """greatest(
    greatest(r.published_at,m.accepted_at) + interval '24 hours'*(d.style->>'first_days')::integer,
    greatest(a.auto_last_at,a.requested_at,a.reminded_at) + interval '24 hours'*(d.style->>'interval_days')::integer
)"""


def deliver_automatic(db,sid,send):
    """Claim one due parent/report. Each relay attempt consumes one scheduled slot."""
    bind_school(db,sid)
    item = db.execute(text("""SELECT a.*,s.name FROM tutor_report_activity a
        JOIN tutor_report_review r USING(school_id,student_id,term_id,published_at)
        JOIN tutor_report_style d USING(school_id)
        JOIN schools s ON s.id=a.school_id
        LEFT JOIN tutor_report_mail m USING(school_id,student_id,term_id,published_at,guardian_id)
        WHERE a.school_id=:sid AND a.auto_address IS NOT NULL
        AND a.confirmed_at IS NULL AND a.opened_at IS NULL AND a.downloaded_at IS NULL
        AND (d.style->>'automatic')::boolean AND (d.style->>'reviewed')::boolean
        AND r.published IS NOT NULL AND s.is_registered AND s.is_active
        AND (m.state IS NULL OR m.state IN ('sent','link')) AND a.state IS DISTINCT FROM 'queued'
        AND a.auto_count < (d.style->>'max_reminders')::integer
        AND """ + NEXT_DUE + """ <= now()
        ORDER BY a.published_at,a.student_id,a.guardian_id LIMIT 1 FOR UPDATE OF a SKIP LOCKED"""),
        dict(sid=sid)).first()
    if not item:
        return False
    address = recipients(db,sid,item.student_id).get(item.guardian_id)
    params = dict(sid=sid,student=item.student_id,term=item.term_id,guardian=item.guardian_id,
                  stamp=item.published_at)
    where = """WHERE school_id=:sid AND student_id=:student AND term_id=:term
        AND guardian_id=:guardian AND published_at=:stamp"""
    if not address or digest(address)!=item.auto_address:
        db.execute(text("UPDATE tutor_report_activity SET auto_address=NULL,auto_status='cancelled' "+where),params)
        db.commit()
        return True
    key = digest(f"auto:{sid}:{item.student_id}:{item.term_id}:{item.guardian_id}:{item.published_at}:{item.auto_count}")
    state = "sent"
    error = None
    try:
        send(reminder_message(item.name,address,key))
    except Exception as exc:
        state = "failed"
        error = exc
    db.execute(text("""UPDATE tutor_report_activity SET auto_count=auto_count+1,
        auto_last_at=clock_timestamp(),auto_status=:state,
        reminded_at=CASE WHEN :state='sent' THEN clock_timestamp() ELSE reminded_at END
        """+where),dict(**params,state=state))
    db.commit()
    if error:
        raise error
    return True
