"""Application decisions only. Never include learner records or internal notes."""
import secrets
from email.message import EmailMessage
from utils.auth.local_school import digest

from sqlalchemy import text

from database.config.config import settings
from database.session import SessionLocal, bind_school

STATES = {
    "expired": ("Offer expired", "The offer period ended before acceptance. Contact the school for further review."),
    "withdrawn": ("Application withdrawn", "The guardian withdrew this application."),
    "declined": ("Offer declined", "You declined the admission offer. Contact the school if this was a mistake."),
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
        SELECT m.id, m.application_id, m.status, a.guardian_email, s.name, m.letter_pdf, m.verified_by, m.guardian_id, m.placement, m.starts, a.status AS current_status, a.intake->>'offer_until' AS deadline,
               a.status IN ('accepted','enrolled') AND NOT EXISTS (
                   SELECT 1 FROM admission_mail newer WHERE newer.school_id=m.school_id
                   AND newer.application_id=m.application_id AND newer.status='accepted'
                   AND newer.id>m.id) AS current_offer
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
    if row.letter_pdf and row.current_offer:
        detail = "Your admission letter is attached. You can also download it from application tracking."
        if row.verified_by and row.current_status == "accepted":
            detail += " Open application tracking below to accept or decline the offer."
            if row.deadline:
                detail += " Respond before " + row.deadline + " (UTC)."
    elif row.status == "accepted" and not row.current_offer:
        detail = "This earlier decision has changed. Check the latest status before taking action."
        label = "Decision updated"
    link = settings.TUTOR_FRONTEND_URL.rstrip("/") + f"/apply?school={sid}&track=1"
    if row.status == "enrolled" and row.guardian_id:
        detail = placement_details(db, sid, row)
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
    if row.letter_pdf and row.current_offer:
        message.add_attachment(bytes(row.letter_pdf), maintype="application", subtype="pdf",
                               filename=f"admission-{row.application_id}.pdf")
    send(message)
    db.execute(text("UPDATE admission_mail SET sent_at=clock_timestamp() WHERE id=:id"), {"id": row.id})
    db.commit()
    return True


def placement_details(db, sid, row):
    detail = f"Class: {row.placement}\nStart date: {row.starts}\n"
    login = settings.TUTOR_FRONTEND_URL.rstrip("/") + "/login"
    token = secrets.token_urlsafe(32)
    account = db.execute(text("""UPDATE tutor_local_accounts t SET invite_digest=:digest,
        invite_expires=clock_timestamp()+interval '24 hours'
        FROM users u JOIN school_memberships m ON m.user_id=u.id
        WHERE t.user_id=:guardian AND t.email=:email AND t.enabled AND t.password_hash IS NULL
        AND t.invite_digest IS NOT NULL AND u.id=t.user_id AND u.channel='local_school'
        AND u.auth_user_id IS NULL AND u.school_id=:sid AND u.role='guardian'
        AND m.school_id=:sid AND m.is_active AND m.role='guardian' RETURNING t.user_id"""),
        dict(digest=digest(token), guardian=row.guardian_id, email=row.guardian_email, sid=sid)).first()
    if account:
        return detail + "Activate your guardian account within 24 hours. Do not forward this link.\n" + login + "#invite=" + token
    return detail + "Use your existing guardian account to sign in.\n" + login


def deliver_code(db, sid, send):
    bind_school(db, sid)
    row = db.execute(text("""SELECT m.id, m.application_id, a.guardian_email, s.name,
        a.status='accepted' AND m.verified_by IS NOT NULL AND m.decision IS NULL
        AND s.is_active AND s.is_registered AND NOT EXISTS (
            SELECT FROM admission_mail newer WHERE newer.school_id=m.school_id
            AND newer.application_id=m.application_id AND newer.id>m.id) AS valid
        FROM admission_mail m JOIN admission_applications a ON a.school_id=m.school_id AND a.id=m.application_id
        JOIN schools s ON s.id=m.school_id
        WHERE m.school_id=:sid AND m.code_pending AND m.status='accepted'
        ORDER BY m.id LIMIT 1 FOR UPDATE OF m SKIP LOCKED"""), {"sid":sid}).first()
    if not row:
        return False
    db.execute(text("UPDATE admission_mail SET code_pending=false WHERE id=:id"), {"id":row.id})
    if row.valid:
        code = secrets.token_hex(6).upper()
        db.execute(text("""UPDATE admission_mail SET code_digest=:digest,
            code_expires=clock_timestamp()+interval '15 minutes' WHERE id=:id"""),
            dict(id=row.id,digest=digest(code)))
        message = EmailMessage()
        message["From"] = "Ithute Tutor <tutor@ithute.co.ls>"
        message["To"] = row.guardian_email
        message["Subject"] = "Your admission offer verification code"
        message.set_content(f"{row.name}\nApplication reference: {row.application_id}\n\n"
            f"Offer code: {code}\n\nEnter this code on the application tracking page within 15 minutes. "
            "Do not share it. If you did not request this code, ignore this email.")
        send(message)
    db.commit()
    return True


def deliver_pending(send):
    from routes.applicant import process
    with SessionLocal() as db:
        schools = db.scalars(text("SELECT id FROM schools")).all()
    for sid in schools:
        with SessionLocal() as db:
            process(db,sid,send)
            for _ in range(25):
                if not deliver_code(db, sid, send):
                    break
            for _ in range(25):
                if not deliver_status(db, sid, send):
                    break
