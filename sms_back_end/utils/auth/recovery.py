"""School-only recovery. The mail worker creates the secret just before delivery."""
import secrets
from email.message import EmailMessage

import bcrypt
from fastapi import HTTPException
from sqlalchemy import text

from database.config.config import settings
from utils.auth.local_school import digest, resolve

ELIGIBLE = """
    a.enabled AND a.password_hash IS NOT NULL AND EXISTS (
        SELECT 1 FROM users u WHERE u.id=a.user_id AND u.channel='local_school'
        AND u.auth_user_id IS NULL AND u.role::text <> 'super_admin')
"""


def request_link(db, email):
    db.execute(text(f"""UPDATE tutor_local_accounts a SET reset_pending=true, reset_requested=clock_timestamp()
        WHERE a.email=:email AND {ELIGIBLE}
        AND (reset_requested IS NULL OR reset_requested < now()-interval '5 minutes')"""),
        {"email": email.strip().lower()})
    db.commit()


def deliver_one(db, send):
    account = db.execute(text(f"""SELECT user_id,email FROM tutor_local_accounts a
        WHERE {ELIGIBLE} AND reset_requested > now()-interval '15 minutes'
        AND reset_pending
        ORDER BY reset_requested LIMIT 1 FOR UPDATE SKIP LOCKED""")).first()
    if not account:
        return False
    token = secrets.token_urlsafe(32)
    url = settings.TUTOR_FRONTEND_URL.rstrip("/") + "/forgot-password#reset=" + token
    message = EmailMessage()
    message["From"] = "Ithute Tutor <tutor@ithute.co.ls>"
    message["To"] = account.email
    message["Subject"] = "Reset your Ithute Tutor school password"
    message.set_content(
        "Use the link below to choose a new password for your Ithute Tutor school account. "
        "Enter this email address on the reset page.\n\n" + url +
        "\n\nThis private link works once and expires in 30 minutes. Do not forward it. "
        "If you did not request a reset, ignore this email. Your password is unchanged.\n",
        cte="7bit")
    db.execute(text("""UPDATE tutor_local_accounts SET reset_pending=false, reset_digest=:digest,
        reset_expires=clock_timestamp()+interval '30 minutes' WHERE user_id=:uid"""),
        {"digest": digest(token), "uid": account.user_id})
    send(message)
    db.commit()
    return True


def reset(db, email, token, password):
    if len(password.strip()) < 15 or len(password.encode()) > 72:
        raise HTTPException(422, "Choose at least 15 characters and at most 72 bytes")
    account = db.execute(text(f"""SELECT user_id,email,password_hash FROM tutor_local_accounts a
        WHERE {ELIGIBLE} AND email=:email AND reset_digest=:digest
        AND reset_expires>clock_timestamp() FOR UPDATE"""),
        {"email": email.strip().lower(), "digest": digest(token)}).first()
    resolve(db, account, channel="local_school")
    if bcrypt.checkpw(password.encode(), account.password_hash.encode()):
        raise HTTPException(409, "Choose a different password.")
    db.execute(text("""UPDATE tutor_local_accounts SET password_hash=:hashed,
        reset_digest=NULL, reset_expires=NULL, reset_pending=false,
        session_digest=NULL, expires_at=NULL WHERE user_id=:uid"""),
        {"uid": account.user_id, "hashed": bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()})
    db.commit()
