"""Deliver explicitly requested Tutor invitations using the existing private relay."""
import secrets
from email.message import EmailMessage

from sqlalchemy import text
from database.config.config import settings
from database.session import bind_school
from utils.auth.local_school import digest


def deliver_invitation(db, send):
    row = db.execute(text("""SELECT a.user_id, a.email, u.school_id
        FROM tutor_local_accounts a JOIN users u ON u.id=a.user_id
        WHERE a.activation_pending AND a.enabled AND a.password_hash IS NULL
          AND u.channel='local_school' AND u.auth_user_id IS NULL
          AND u.role IN ('teacher','class_teacher','student','prefect') AND u.school_id IS NOT NULL
        ORDER BY activation_requested LIMIT 1 FOR UPDATE OF a SKIP LOCKED""")).first()
    if not row:
        return False
    bind_school(db, row.school_id)
    valid = db.scalar(text("""SELECT EXISTS (SELECT 1 FROM school_memberships m
        JOIN schools s ON s.id=m.school_id WHERE s.id=:sid AND s.is_active
        AND m.user_id=:uid AND m.is_active AND m.role IN ('teacher','class_teacher','student','prefect'))"""),
        dict(sid=row.school_id, uid=row.user_id))
    token = secrets.token_urlsafe(32)
    db.execute(text("""UPDATE tutor_local_accounts SET activation_pending=false, invite_digest=:value,
        invite_expires=CASE WHEN :valid THEN clock_timestamp()+interval '24 hours' END
        WHERE user_id=:uid"""), dict(uid=row.user_id, valid=valid, value=digest(token) if valid else None))
    if valid:
        message = EmailMessage()
        message["From"] = "Ithute Tutor <tutor@ithute.co.ls>"
        message["To"] = row.email
        message["Subject"] = "Activate your Ithute Tutor school account"
        link = settings.TUTOR_FRONTEND_URL.rstrip("/") + "/login#invite=" + token
        message.set_content(
            "Your school has invited you to Ithute Tutor. Enter this email address and choose your own password.\n\n"
            + link + "\n\nThis private link works once and expires in 24 hours. Do not forward it. "
            "If you were not expecting this invitation, contact your school office.\n", cte="7bit")
        send(message)
    db.commit()
    return True
