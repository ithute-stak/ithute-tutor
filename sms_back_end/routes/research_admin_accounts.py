"""Provision local Tutor dashboard access without granting platform roles."""
from collections.abc import Mapping

from email_validator import EmailNotValidError, validate_email
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from database.session import get_db
from routes.research_admin_auth import same_origin
from utils.auth.password_hash_verify import hash_password


def can_manage_accounts(admin):
    if isinstance(admin, Mapping):
        return admin.get("can_manage_admins") is True
    role = getattr(admin, "role", None)
    return getattr(role, "value", role) == "super_admin"


def account_router(require_research_admin):
    router = APIRouter(prefix="/admin/accounts")

    def manager(admin=Depends(require_research_admin)):
        if not can_manage_accounts(admin):
            raise HTTPException(403, "Administrator management permission required")
        if isinstance(admin, Mapping):
            return admin["email"]
        return getattr(admin, "email", None) or f"platform:{admin.id}"

    @router.get("")
    def accounts(response: Response, actor=Depends(manager), db: Session = Depends(get_db)):
        response.headers["Cache-Control"] = "no-store"
        rows = db.execute(text("""SELECT email, must_change AS must_change_password,
                can_manage_admins FROM ithute_research_admins
            ORDER BY can_manage_admins DESC, email""")).mappings().all()
        return {"items": [dict(row) for row in rows]}

    @router.post("", status_code=201)
    def register(request: Request, response: Response, payload: dict,
                 actor=Depends(manager), db: Session = Depends(get_db)):
        same_origin(request)
        response.headers["Cache-Control"] = "no-store"
        # Validate explicitly so no validation detail echoes the submitted password.
        if set(payload) != {"email", "temporary_password"}:
            raise HTTPException(422, "Provide only email and temporary password")
        email, password = payload["email"], payload["temporary_password"]
        if not isinstance(email, str) or len(email.strip()) > 254:
            raise HTTPException(422, "Enter a valid email address")
        try:
            email = validate_email(email.strip(), check_deliverability=False,
                                   allow_smtputf8=False).normalized.lower()
        except EmailNotValidError:
            raise HTTPException(422, "Enter a valid email address") from None
        if (not isinstance(password, str) or len(password.strip()) < 12
                or len(password.encode()) > 72 or "\x00" in password):
            raise HTTPException(422, "Use at least 12 characters and at most 72 bytes")
        row = db.execute(text("""INSERT INTO ithute_research_admins
                (email, password_hash, must_change, can_manage_admins, created_by, created_at)
            VALUES (:email, :password_hash, true, false, :actor, now())
            ON CONFLICT DO NOTHING
            RETURNING email, must_change AS must_change_password, can_manage_admins"""),
            {"email": email, "password_hash": hash_password(password), "actor": actor}
        ).mappings().first()
        if not row:
            db.rollback()
            raise HTTPException(409, "An administrator already uses this email")
        db.commit()
        return dict(row)

    return router
