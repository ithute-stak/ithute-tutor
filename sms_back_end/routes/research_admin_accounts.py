"""Provision local Tutor dashboard access without granting platform roles."""
from collections.abc import Mapping
from typing import Literal

from email_validator import EmailNotValidError, validate_email
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from database.session import get_db
from routes.research_admin_auth import same_origin
from utils.auth.password_hash_verify import hash_password


class AccessChange(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    email: str = Field(min_length=3, max_length=254)
    action: Literal["suspend", "reactivate"]
    revision: int = Field(ge=0, strict=True)


# Send only staff directory fields and the ten most recent changes per account.
# The full audit record stays in PostgreSQL.
DIRECTORY = """SELECT a.email, a.must_change AS must_change_password, a.can_manage_admins,
    a.suspended, a.access_revision,
    ARRAY(SELECT json_build_object('suspended', h.suspended, 'changed_by', h.changed_by,
                                   'changed_at', h.changed_at)
        FROM ithute_research_admin_access_history h WHERE h.email=a.email
        ORDER BY h.revision DESC LIMIT 10) AS history
    FROM ithute_research_admins a"""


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
        rows = db.execute(text(DIRECTORY + " ORDER BY a.can_manage_admins DESC, a.email")).mappings()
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
            RETURNING email, must_change AS must_change_password, can_manage_admins,
                suspended, access_revision"""),
            {"email": email, "password_hash": hash_password(password), "actor": actor}
        ).mappings().first()
        if not row:
            db.rollback()
            raise HTTPException(409, "An administrator already uses this email")
        db.commit()
        return {**row, "history": []}

    @router.post("/access")
    def access(request: Request, response: Response, payload: AccessChange,
               actor=Depends(manager), db: Session = Depends(get_db)):
        same_origin(request)
        response.headers["Cache-Control"] = "no-store"
        email = payload.email.lower()
        params = {"email": email, "actor": actor, "suspend": payload.action == "suspend"}
        # Serialize managers acting on the same account. An old confirmation must
        # never undo a newer decision, even after a suspend/reactivate cycle.
        account = db.execute(text("""SELECT can_manage_admins, suspended, access_revision
            FROM ithute_research_admins WHERE email=:email FOR UPDATE"""), params).mappings().first()
        if not account:
            raise HTTPException(404, "Administrator not found")
        if account["can_manage_admins"] or actor.lower() == email:
            raise HTTPException(403, "This account is protected")
        if account["access_revision"] != payload.revision or account["suspended"] == params["suspend"]:
            raise HTTPException(409, "Access changed. Refresh the staff list")
        db.execute(text("""WITH changed AS (
                UPDATE ithute_research_admins SET suspended=:suspend, access_revision=access_revision+1
                WHERE email=:email RETURNING email, access_revision, suspended)
            INSERT INTO ithute_research_admin_access_history(email, revision, suspended, changed_by)
            SELECT email, access_revision, suspended, :actor FROM changed"""), params)
        db.execute(text("DELETE FROM ithute_research_admin_sessions WHERE email=:email"), params)
        updated = db.execute(text(DIRECTORY + " WHERE a.email=:email"), params).mappings().one()
        db.commit()
        return dict(updated)

    return router
