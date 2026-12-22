from __future__ import annotations

import base64
import hashlib
import secrets
import uuid
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, EmailStr
from sqlalchemy.orm import Session

from database.config.config import settings
from database.multi_tenant_school_management.models import School, SchoolMembership, User
from database.multi_tenant_school_management.schemas.user import UserLogin, UserRead, UserUpdate
from database.session import get_db, bind_actor
from utils.auth.password_hash_verify import hash_password, verify_password
from slowapi import Limiter
from slowapi.util import get_remote_address
from utils.auth import local_school, recovery
from utils.auth.tokens import authenticate_user, get_current_user
from utils.central_auth import (
    CentralAuthError,
    project_platform_owner,
    require_central_claims,
    validate_central_access_token,
)
from utils.school_context import (
    SCHOOL_WORKSPACE_COOKIE,
    SchoolContext,
    get_school_context,
    require_school_roles,
)


router = APIRouter(prefix="/auth", tags=["Auth"])


class LegacyLinkRequest(BaseModel):
    email: EmailStr
    password: str


def _pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _cookie_kwargs(max_age: int) -> dict[str, object]:
    return {
        "max_age": max_age,
        "httponly": True,
        "secure": settings.AUTH_COOKIE_SECURE,
        "samesite": settings.AUTH_COOKIE_SAMESITE,
        "path": "/",
    }


def _set_session_cookies(response, access_token: str, refresh_token: str) -> None:
    response.set_cookie(
        settings.AUTH_ACCESS_COOKIE_NAME,
        access_token,
        **_cookie_kwargs(60 * 15),
    )
    response.set_cookie(
        settings.AUTH_REFRESH_COOKIE_NAME,
        refresh_token,
        **_cookie_kwargs(settings.AUTH_COOKIE_MAX_AGE_SECONDS),
    )


def _clear_session_cookies(response) -> None:
    for name in (
        settings.AUTH_ACCESS_COOKIE_NAME,
        settings.AUTH_REFRESH_COOKIE_NAME,
        settings.AUTH_OIDC_STATE_COOKIE_NAME,
        settings.AUTH_OIDC_NONCE_COOKIE_NAME,
        settings.AUTH_OIDC_VERIFIER_COOKIE_NAME,
        "tutor_mobile_login",
        SCHOOL_WORKSPACE_COOKIE,
    ):
        response.delete_cookie(name, path="/")


def _no_store(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return response


def _auth_json(
    payload: dict[str, object],
    *,
    status_code: int = 200,
    clear_session: bool = False,
) -> JSONResponse:
    response = JSONResponse(payload, status_code=status_code)
    if clear_session:
        _clear_session_cookies(response)
    return _no_store(response)


def _role_value(user: User) -> str:
    return getattr(user.role, "value", str(user.role))


def _membership_for_school(
    db: Session,
    user_id: uuid.UUID,
    school_id: uuid.UUID,
) -> SchoolMembership | None:
    return (
        db.query(SchoolMembership)
        .filter(
            SchoolMembership.user_id == user_id,
            SchoolMembership.school_id == school_id,
            SchoolMembership.is_active.is_(True),
        )
        .first()
    )


def _user_belongs_to_school(db: Session, user: User, school_id: uuid.UUID) -> bool:
    return _membership_for_school(db, user.id, school_id) is not None


def _begin_authorization(*, mobile: bool, inline: bool):
    verifier = secrets.token_urlsafe(64)[:96]
    state_value = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    fields = {
        "response_type": "code",
        "client_id": settings.AUTH_AUDIENCE,
        "redirect_uri": settings.AUTH_OIDC_REDIRECT_URI,
        "code_challenge": _pkce_challenge(verifier),
        "code_challenge_method": "S256",
        "scope": "openid profile email phone",
        "state": state_value,
        "nonce": nonce,
    }
    if inline:
        response = JSONResponse(fields)
    else:
        response = RedirectResponse(f"{settings.auth_authorization_url}?{urlencode(fields)}", status_code=303)
    short_cookie = _cookie_kwargs(600)
    response.set_cookie("tutor_mobile_login", "1" if mobile else "0", **short_cookie)
    response.set_cookie(settings.AUTH_OIDC_STATE_COOKIE_NAME, state_value, **short_cookie)
    response.set_cookie(settings.AUTH_OIDC_NONCE_COOKIE_NAME, nonce, **short_cookie)
    response.set_cookie(settings.AUTH_OIDC_VERIFIER_COOKIE_NAME, verifier, **short_cookie)
    return _no_store(response)


@router.get("/oidc/login")
def oidc_login(mobile: bool = False) -> RedirectResponse:
    return _begin_authorization(mobile=mobile, inline=False)


@router.post("/oidc/prepare")
def prepare_login(request: Request) -> JSONResponse:
    """Prepare the same OIDC flow for the form that posts directly to Ithute Auth."""
    if request.headers.get("origin") != settings.TUTOR_FRONTEND_URL.rstrip("/"):
        raise HTTPException(403, "Invalid origin")
    return _begin_authorization(mobile=False, inline=True)


@router.get("/oidc/callback")
def oidc_callback(
    request: Request,
    code: str = Query(..., min_length=1),
    state_value: str = Query(..., alias="state", min_length=1),
    db: Session = Depends(get_db),
):
    expected_state = request.cookies.get(settings.AUTH_OIDC_STATE_COOKIE_NAME)
    nonce = request.cookies.get(settings.AUTH_OIDC_NONCE_COOKIE_NAME)
    verifier = request.cookies.get(settings.AUTH_OIDC_VERIFIER_COOKIE_NAME)
    if not expected_state or not nonce or not verifier or not secrets.compare_digest(expected_state, state_value):
        raise HTTPException(status_code=400, detail="invalid OIDC state")

    try:
        token_response = httpx.post(
            settings.auth_token_url,
            data={
                "grant_type": "authorization_code",
                "client_id": settings.AUTH_AUDIENCE,
                "code": code,
                "redirect_uri": settings.AUTH_OIDC_REDIRECT_URI,
                "code_verifier": verifier,
            },
            timeout=10.0,
        )
        token_response.raise_for_status()
        token_data = token_response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(status_code=502, detail="central Auth token exchange failed") from exc

    access_token = str(token_data.get("access_token") or "")
    refresh_token = str(token_data.get("refresh_token") or "")
    id_token = str(token_data.get("id_token") or "")
    if not access_token or not refresh_token or not id_token:
        raise HTTPException(status_code=502, detail="central Auth returned an incomplete token response")

    claims = validate_central_access_token(access_token)
    try:
        signing_key = jwt.PyJWKClient(settings.auth_jwks_url).get_signing_key_from_jwt(id_token).key
        id_claims = jwt.decode(
            id_token,
            signing_key,
            algorithms=["RS256"],
            issuer=settings.auth_issuer,
            audience=settings.AUTH_AUDIENCE,
            options={"require": ["exp", "iss", "aud", "sub", "nonce"]},
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail="invalid central Auth ID token") from exc

    if id_claims.get("nonce") != nonce or id_claims.get("sub") != claims.get("sub"):
        raise HTTPException(status_code=401, detail="central Auth OIDC validation failed")

    subject = uuid.UUID(str(claims["sub"]))
    if claims.get("is_platform_admin") is True:
        linked_user = project_platform_owner(db, claims)
    else:
        linked_user = db.query(User).filter(User.auth_user_id == subject).first()

    if linked_user is None:
        destination = "/login?link_required=1"
    elif claims.get("is_platform_admin") is True:
        destination = "/platform"
    else:
        bind_actor(db, linked_user.id)
        has_membership = (
            db.query(SchoolMembership)
            .join(School, School.id == SchoolMembership.school_id)
            .filter(
                School.is_active.is_(True),
                SchoolMembership.user_id == linked_user.id,
                SchoolMembership.is_active.is_(True),
            )
            .first()
            is not None
        )
        destination = "/dashboard" if has_membership else "/onboarding/school"

    if destination in ("/platform", "/dashboard") and request.cookies.get("tutor_mobile_login") == "1":
        destination = "/research/?view=school"
    response = RedirectResponse(f"{settings.TUTOR_FRONTEND_URL.rstrip('/')}{destination}", status_code=303)
    response.delete_cookie(local_school.COOKIE, path="/", secure=True)
    _set_session_cookies(response, access_token, refresh_token)
    for name in (
        settings.AUTH_OIDC_STATE_COOKIE_NAME,
        settings.AUTH_OIDC_NONCE_COOKIE_NAME,
        settings.AUTH_OIDC_VERIFIER_COOKIE_NAME,
        "tutor_mobile_login",
    ):
        response.delete_cookie(name, path="/")
    return _no_store(response)


@router.post("/link-central")
def link_existing_tutor_profile(
    payload: LegacyLinkRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """Link only after proving control of both central and legacy identities."""
    claims = require_central_claims(request)
    subject = uuid.UUID(str(claims["sub"]))

    existing_subject = db.query(User).filter(User.auth_user_id == subject).first()
    if existing_subject is not None:
        return {"linked": True, "user_id": str(existing_subject.id)}

    user = db.query(User).filter(User.email == str(payload.email).strip().lower()).first()
    if user is None or not user.password or not verify_password(payload.password, str(user.password)):
        raise HTTPException(status_code=401, detail="legacy Tutor credentials are invalid")
    if user.auth_user_id is not None and user.auth_user_id != subject:
        raise HTTPException(status_code=409, detail="Tutor profile is already linked to another !thute account")

    user.auth_user_id = subject
    db.commit()
    return {"linked": True, "user_id": str(user.id), "auth_user_id": str(subject)}


@router.get("/me", response_model=UserRead)
def me(current_user: User = Depends(get_current_user)):
    if getattr(current_user, "local_login_email", None):
        return UserRead.model_validate(current_user).model_copy(update={"email": current_user.local_login_email})
    return current_user


@router.post("/refresh")
def refresh(request: Request):
    refresh_token = request.cookies.get(settings.AUTH_REFRESH_COOKIE_NAME)
    if not refresh_token:
        # A missing/expired local refresh cookie is a definite ended session.
        # Clear any stale access/workspace cookies so the browser cannot loop on
        # the same invalid state during the next bootstrap.
        return _auth_json(
            {"detail": "missing central refresh token"},
            status_code=status.HTTP_401_UNAUTHORIZED,
            clear_session=True,
        )

    try:
        auth_response = httpx.post(
            settings.auth_refresh_url,
            json={"client_id": settings.AUTH_AUDIENCE, "refresh_token": refresh_token},
            timeout=10.0,
        )
    except httpx.RequestError:
        # A central Auth/network outage is not proof that the user's refresh
        # token expired. Preserve the session cookies and let the UI retry.
        response = _auth_json(
            {"detail": "central Auth is temporarily unavailable"},
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
        response.headers["Retry-After"] = "5"
        return response

    if auth_response.status_code in (400, 401, 403):
        return _auth_json(
            {"detail": "central Auth session expired"},
            status_code=status.HTTP_401_UNAUTHORIZED,
            clear_session=True,
        )

    if auth_response.status_code >= 500:
        response = _auth_json(
            {"detail": "central Auth is temporarily unavailable"},
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
        response.headers["Retry-After"] = "5"
        return response

    if not 200 <= auth_response.status_code < 300:
        return _auth_json(
            {"detail": "central Auth refresh failed"},
            status_code=status.HTTP_502_BAD_GATEWAY,
        )

    try:
        token_data = auth_response.json()
    except ValueError:
        return _auth_json(
            {"detail": "central Auth returned an invalid refresh response"},
            status_code=status.HTTP_502_BAD_GATEWAY,
        )

    access_token = str(token_data.get("access_token") or "")
    new_refresh = str(token_data.get("refresh_token") or "")
    if not access_token or not new_refresh:
        return _auth_json(
            {"detail": "central Auth refresh response incomplete"},
            status_code=status.HTTP_502_BAD_GATEWAY,
        )

    try:
        validate_central_access_token(access_token)
    except CentralAuthError:
        return _auth_json(
            {"detail": "central Auth returned an invalid access token"},
            status_code=status.HTTP_502_BAD_GATEWAY,
        )

    response = _auth_json({"access_token": access_token, "token_type": "bearer"})
    _set_session_cookies(response, access_token, new_refresh)
    return response


@router.post("/logout")
def logout(request: Request, db: Session = Depends(get_db)):
    if local_school.COOKIE in request.cookies:
        local_school.revoke(request, db)
        response = _auth_json({"message": "Logged out successfully"})
        response.delete_cookie(local_school.COOKIE, path="/", secure=True)
        _clear_session_cookies(response)
        return response
    refresh_token = request.cookies.get(settings.AUTH_REFRESH_COOKIE_NAME)
    if refresh_token:
        try:
            httpx.post(
                settings.auth_logout_url,
                json={"refresh_token": refresh_token},
                timeout=5.0,
            )
        except httpx.HTTPError:
            pass
    response = _auth_json({"message": "Logged out successfully"})
    _clear_session_cookies(response)
    return response


@router.post("/login")
def legacy_login(payload: UserLogin, db: Session = Depends(get_db)):
    if not settings.LEGACY_AUTH_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="Tutor local login is disabled; use central !thute Auth",
        )

    user = db.query(User).filter(User.email == payload.email).first()
    if user is None or not user.password or not verify_password(payload.password, str(user.password)):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    return {
        "access_token": authenticate_user(user),
        "token_type": "bearer",
        "user": {
            "id": str(user.id),
            "channel": user.channel,
            "email": user.email,
            "name": user.username,
            "role": user.role,
            "school_id": str(user.school_id) if user.school_id else None,
        },
    }


@router.get("/users", response_model=list[UserRead])
def get_users(
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(
        require_school_roles(
            "school_admin",
            "principal",
            "vice_principal",
            "registrar",
            "hr_manager",
            "ict_manager",
            "system_administrator",
        )
    ),
):
    user_ids = [
        row[0]
        for row in db.query(SchoolMembership.user_id)
        .filter(
            SchoolMembership.school_id == context.school_id,
            SchoolMembership.is_active.is_(True),
        )
        .all()
    ]
    query = db.query(User).filter(User.id.in_(user_ids))
    return query.order_by(User.username.asc()).all()


@router.get("/users/{user_id}", response_model=UserRead)
def get_user(
    user_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    context: SchoolContext = Depends(get_school_context),
):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    if user.id != current_user.id and not (context.is_platform_admin or context.role in {
        "school_admin", "principal", "hr_manager", "system_administrator"
    }):
        raise HTTPException(403, "Access limited to your profile")
    if user.id != current_user.id and not _user_belongs_to_school(db, user, context.school_id):
        raise HTTPException(status_code=404, detail="User not found in this school")
    return user


@router.put("/users/{user_id}", response_model=UserRead)
def update_user(
    user_id: uuid.UUID,
    payload: UserUpdate,
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(
        require_school_roles("school_admin", "principal", "hr_manager", "system_administrator")
    ),
):
    user = db.get(User, user_id)
    if user is None or not _user_belongs_to_school(db, user, context.school_id):
        raise HTTPException(status_code=404, detail="User not found in this school")

    if not context.is_platform_admin and user.id != context.user_id:
        raise HTTPException(403, "Only the account holder can edit shared identity details")
    update_data = payload.model_dump(exclude_unset=True)
    if "password" in update_data:
        if not settings.LEGACY_AUTH_ENABLED:
            raise HTTPException(status_code=400, detail="local Tutor passwords are migration-only")
        update_data["password"] = hash_password(update_data["password"])

    if user.channel in ("local_school", "local_platform") and ("email" in update_data or "password" in update_data):
        raise HTTPException(403, "Local credentials cannot be changed here")
    if "email" in update_data and user.auth_user_id is not None and update_data["email"] != user.email:
        raise HTTPException(status_code=400, detail="central account email is managed by !thute Auth")

    for key, value in update_data.items():
        setattr(user, key, value)

    db.commit()
    db.refresh(user)
    return user


@router.delete("/users/{user_id}")
def remove_user_from_school(
    user_id: uuid.UUID,
    db: Session = Depends(get_db),
    context: SchoolContext = Depends(require_school_roles("school_admin", "principal", "system_administrator")),
):
    user = db.get(User, user_id)
    if user is None or not _user_belongs_to_school(db, user, context.school_id):
        raise HTTPException(status_code=404, detail="User not found in this school")

    if user.id == context.user_id and not context.is_platform_admin:
        raise HTTPException(status_code=400, detail="You cannot remove your own active school membership")

    from routes.workspace_access import lock_admins, guard_admin, record
    lock_admins(db, context.school_id)
    membership = _membership_for_school(db, user.id, context.school_id)
    if membership is not None:
        if membership.role == "school_admin" and not context.is_platform_admin and context.role != "school_admin":
            raise HTTPException(403, "School administrator required")
        guard_admin(db, membership)
        record(db, context.school_id, context.user_id, "staff.removed", {"role": membership.role}, user.id)
        membership.is_active = False
        membership.is_default = False

    if user.school_id == context.school_id:
        replacement = (
            db.query(SchoolMembership)
            .filter(
                SchoolMembership.user_id == user.id,
                SchoolMembership.school_id != context.school_id,
                SchoolMembership.is_active.is_(True),
            )
            .order_by(SchoolMembership.is_default.desc(), SchoolMembership.created_at.asc())
            .first()
        )
        user.school_id = replacement.school_id if replacement is not None else None

    db.commit()
    return {
        "message": "User removed from this school workspace",
        "user_id": str(user.id),
        "school_id": str(context.school_id),
    }

school_limiter = Limiter(key_func=get_remote_address)


@router.post("/school/login")
@school_limiter.limit("5/minute")
def school_login(request: Request, payload: UserLogin, db: Session = Depends(get_db)):
    local_school.same_origin(request)
    response = _auth_json({"signed_in": True})
    _clear_session_cookies(response)
    local_school.start(db, str(payload.email), payload.password, response)
    return response


class SchoolActivation(UserLogin):
    invite: str


@router.post("/school/activate")
@school_limiter.limit("5/minute")
def activate_school_login(request: Request, payload: SchoolActivation, db: Session = Depends(get_db)):
    local_school.same_origin(request)
    local_school.activate(db, str(payload.email), payload.invite, payload.password)
    return _auth_json({"activated": True})


@router.post("/platform/login")
@school_limiter.limit("5/minute")
def platform_login(request: Request, payload: UserLogin, db: Session = Depends(get_db)):
    local_school.same_origin(request)
    response = _auth_json({"signed_in": True})
    _clear_session_cookies(response)
    local_school.start(db, str(payload.email), payload.password, response, channel="local_platform")
    return response


@router.post("/platform/activate")
@school_limiter.limit("5/minute")
def activate_platform_login(request: Request, payload: SchoolActivation, db: Session = Depends(get_db)):
    local_school.same_origin(request)
    local_school.activate(db, str(payload.email), payload.invite, payload.password, channel="local_platform")
    return _auth_json({"activated": True})


class RecoveryRequest(BaseModel):
    email: EmailStr


class RecoveryReset(UserLogin):
    token: str


@router.post("/school/forgot-password")
@school_limiter.limit("5/minute")
def forgot_password(request: Request, payload: RecoveryRequest, db: Session = Depends(get_db)):
    local_school.same_origin(request)
    recovery.request_link(db, str(payload.email))
    return _auth_json({"accepted": True}, status_code=202)


@router.post("/school/reset-password")
@school_limiter.limit("10/minute")
def reset_password(request: Request, payload: RecoveryReset, db: Session = Depends(get_db)):
    local_school.same_origin(request)
    recovery.reset(db, str(payload.email), payload.token, payload.password)
    return _auth_json({"changed": True})
