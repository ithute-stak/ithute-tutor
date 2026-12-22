"""Application decisions only. Never include learner records or internal notes."""
from email.message import EmailMessage

from sqlalchemy import text

from database.config.config import settings
from database.session import SessionLocal, bind_school

STATES = {
    "submitted": ("Submitted", "The school has received your application."),
    "under_review": ("Under review", "The school is checking your application and documents."),
    "waitlisted": ("Waiting list", "A place is not yet confirmed. The school will update you when this changes."),
    "accepted": ("Accepted", "The school has accepted your application. Class placement is still pending."),
    "rejected": ("Not accepted", "The school could not offer a place. Please contact the school with any questions."),
    "enrolled": ("Enrolled", "A place has been allocated. Contact the school for the start date and guardian access."),
}


def deliver_status(db, sid, send):
    bind_school(db, sid)
    row = db.execute(text("""
        SELECT m.id, m.application_id, m.status, a.guardian_email, s.name
        FROM admission_mail m JOIN admission_applications a
          ON a.id=m.application_id AND a.school_id=m.school_id
        JOIN schools s ON s.id=m.school_id
        WHERE m.school_id=:sid AND m.sent_at IS NULL AND s.is_active AND s.is_registered
          AND NOT EXISTS (SELECT 1 FROM admission_mail earlier
              WHERE earlier.school_id=m.school_id AND earlier.application_id=m.application_id
                AND earlier.id<m.id AND earlier.sent_at IS NULL)
        ORDER BY m.id LIMIT 1 FOR UPDATE OF m SKIP LOCKED
    """), {"sid": sid}).first()
    if not row:
        return False
    label, detail = STATES[row.status]
    link = settings.TUTOR_FRONTEND_URL.rstrip("/") + f"/apply?school={sid}&track=1"
    message = EmailMessage()
    message["From"] = "Ithute Tutor <tutor@ithute.co.ls>"
    message["To"] = row.guardian_email
    message["Subject"] = f"School application update — {label}"
    message["Message-ID"] = f"<application-{row.id}-{row.application_id}@tutor.ithute.co.ls>"
    message.set_content(
        f"{' '.join(row.name.split())}\n\nApplication status: {label}\n{detail}\n\n"
        f"Application reference: {row.application_id}\n\n"
        f"Check the latest status with this reference and your guardian email address:\n{link}\n\n"
        "Keep this reference private. If you did not apply, please contact the school.\n",
        cte="quoted-printable")
    send(message)
    db.execute(text("UPDATE admission_mail SET sent_at=clock_timestamp() WHERE id=:id"), {"id": row.id})
    db.commit()
    return True


def deliver_pending(send):
    with SessionLocal() as db:
        schools = db.scalars(text("SELECT id FROM schools WHERE is_active AND is_registered")).all()
    for sid in schools:
        with SessionLocal() as db:
            for _ in range(25):
                if not deliver_status(db, sid, send):
                    break
