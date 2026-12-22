"""One revocable, server-side session per explicitly enrolled school user."""
import hashlib
import secrets

import bcrypt
from fastapi import HTTPException
from sqlalchemy import text

from database.config.config import settings
from database.multi_tenant_school_management.models import School, SchoolMembership, User
from database.multi_tenant_school_management.models.enum.user_role import UserRole
from database.session import bind_actor

COOKIE = "__Host-tutor-school-session"
DUMMY = bcrypt.hashpw(secrets.token_bytes(32), bcrypt.gensalt())


def same_origin(request):
    if request.headers.get("origin") != settings.TUTOR_FRONTEND_URL.rstrip("/"):
        raise HTTPException(403, "Invalid origin")


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def resolve(db, account):
    if account:
        user = db.get(User, account.user_id)
        if (user and user.auth_user_id is None and user.role != UserRole.super_admin
                and user.channel == "local_school"):
            bind_actor(db, user.id)
            membership = (db.query(SchoolMembership).join(School)
                          .filter(SchoolMembership.user_id == user.id,
                                  SchoolMembership.is_active.is_(True),
                                  SchoolMembership.role != "super_admin",
                                  School.is_active.is_(True)).first())
            if membership:
                user.local_login_email = account.email
                return user
    raise HTTPException(401, "School sign-in required")


def current(request, db):
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        same_origin(request)
    account = db.execute(text("""
        SELECT user_id,email FROM tutor_local_accounts
        WHERE session_digest=:digest AND enabled AND expires_at>now()
    """), {"digest": digest(request.cookies[COOKIE])}).first()
    return resolve(db, account)


def start(db, email, password, response):
    account = db.execute(text("""
        SELECT user_id,email,password_hash FROM tutor_local_accounts
        WHERE email=:email AND enabled AND password_hash IS NOT NULL FOR UPDATE
    """), {"email": email.strip().lower()}).first()
    raw = password.encode()
    if len(raw)>72 or not bcrypt.checkpw(raw, account.password_hash.encode() if account else DUMMY) or not account:
        raise HTTPException(401, "Invalid school credentials")
    resolve(db, account)
    token = secrets.token_urlsafe(32)
    db.execute(text("""
        UPDATE tutor_local_accounts SET session_digest=:digest,expires_at=now()+interval '8 hours'
        WHERE user_id=:uid
    """), {"digest": digest(token), "uid": account.user_id})
    db.commit()
    response.set_cookie(COOKIE, token, path="/", httponly=True, secure=True, samesite="strict", max_age=28800)


def revoke(request, db):
    same_origin(request)
    db.execute(text("""
        UPDATE tutor_local_accounts SET session_digest=NULL,expires_at=NULL WHERE session_digest=:digest
    """), {"digest": digest(request.cookies[COOKIE])})
    db.commit()


def activate(db, email, invite, password):
    if not 15 <= len(password.strip()) or len(password.encode()) > 72:
        raise HTTPException(422, "Choose at least 15 characters and at most 72 bytes")
    account = db.execute(text("""
        SELECT user_id,email FROM tutor_local_accounts
        WHERE email=:email AND invite_digest=:invite AND enabled
          AND invite_expires>now() AND password_hash IS NULL FOR UPDATE
    """), {"email": email.strip().lower(), "invite": digest(invite)}).first()
    resolve(db, account)
    db.execute(text("""
        UPDATE tutor_local_accounts SET password_hash=:hashed,invite_digest=NULL,invite_expires=NULL
        WHERE user_id=:uid
    """), {"hashed": bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode(), "uid": account.user_id})
    db.commit()
