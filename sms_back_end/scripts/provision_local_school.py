"""Operator-only provisioning. Send the returned single-use URL privately to its recipient."""
import argparse
import secrets

from pydantic import EmailStr, TypeAdapter
from sqlalchemy import text
from database.config.config import settings
from database.session import SessionLocal, bind_actor
from database.multi_tenant_school_management.models import User
from database.multi_tenant_school_management.models.enum.user_role import UserRole
from database.multi_tenant_school_management.schemas.school import SchoolCreate
from routes.service.layer.school import create_school_service
from utils.auth.local_school import digest


def provision(db, email, school):
    address = str(TypeAdapter(EmailStr).validate_python(email)).lower()
    if db.scalar(text("SELECT 1 FROM tutor_local_accounts WHERE email=:email"), {"email": address}):
        raise ValueError("Address already exists. No identities were merged.")
    # Keep the unique users.email namespace available for central platform identities.
    internal = "school-" + secrets.token_hex(16) + "@local.tutor.ithute.co.ls"
    user = User(email=internal, username="School Administrator", role=UserRole.school_admin,
                channel="local_school", password=None)
    db.add(user)
    db.flush()
    bind_actor(db, user.id)
    invite = secrets.token_urlsafe(32)
    db.execute(text("""
        INSERT INTO tutor_local_accounts(user_id,email,invite_digest,invite_expires)
        VALUES (:uid,:email,:digest,now()+interval '24 hours')
    """), dict(uid=user.id, email=address, digest=digest(invite)))
    create_school_service(db, school, user)
    return invite


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("email")
    parser.add_argument("name")
    parser.add_argument("category")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    import os
    with os.fdopen(os.open(args.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as target:
        with SessionLocal() as db:
            token = provision(db, args.email, SchoolCreate(name=args.name, category=args.category))
            target.write(settings.TUTOR_FRONTEND_URL.rstrip("/") + "/login#invite=" + token)
