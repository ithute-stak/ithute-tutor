"""Operator-only creation of a new, unactivated Tutor platform administrator."""
import argparse
import os
import secrets

from pydantic import EmailStr, TypeAdapter
from sqlalchemy import text

from database.config.config import settings
from database.multi_tenant_school_management.models import User
from database.multi_tenant_school_management.models.enum.user_role import UserRole
from database.session import SessionLocal
from utils.auth.local_school import digest


def provision(db, email, name, school_email=None):
    address = str(TypeAdapter(EmailStr).validate_python(email)).lower()
    if not name.strip() or len(name) > 120:
        raise ValueError("Provide the administrator's name")
    if db.scalar(text("""SELECT EXISTS(SELECT FROM users WHERE lower(email)=:email
        UNION ALL SELECT FROM tutor_local_accounts WHERE email=:email)"""), {"email": address}):
        raise ValueError("Use a separate administrator email. No accounts were changed.")
    school_id = None
    if school_email:
        school_id = db.scalar(text("""SELECT a.user_id FROM tutor_local_accounts a
            JOIN users u ON u.id=a.user_id WHERE a.email=:email AND u.channel='local_school'"""),
            {"email": str(TypeAdapter(EmailStr).validate_python(school_email)).lower()})
        if school_id is None:
            raise ValueError("School identity not found")
    user = User(username=name.strip(), email="platform-" + secrets.token_hex(16) + "@local.tutor.ithute.co.ls",
                role=UserRole.super_admin, channel="local_platform", password=None)
    db.add(user)
    db.flush()
    token = secrets.token_urlsafe(32)
    db.execute(text("""INSERT INTO tutor_local_accounts
        (user_id,email,invite_digest,invite_expires,school_identity_id)
        VALUES (:uid,:email,:digest,now()+interval '24 hours',:school_identity)"""),
        {"uid": user.id, "email": address, "digest": digest(token), "school_identity": school_id})
    return token


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("email")
    parser.add_argument("name")
    parser.add_argument("--out", required=True)
    parser.add_argument("--school-email", help="Existing school login belonging to the same person")
    args = parser.parse_args()
    with SessionLocal() as db:
        invite = provision(db, args.email, args.name, args.school_email)
        with os.fdopen(os.open(args.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as target:
            target.write(settings.TUTOR_FRONTEND_URL.rstrip("/") + "/login?account=platform#invite=" + invite)
        db.commit()
