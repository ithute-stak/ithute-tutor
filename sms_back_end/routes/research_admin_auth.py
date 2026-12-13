"""Research-only administrator credentials; never grant central platform roles."""
import hashlib
import secrets
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session
from database.session import get_db
from utils.auth.password_hash_verify import hash_password, verify_password
from slowapi import Limiter
from slowapi.util import get_remote_address

router = APIRouter(prefix="/admin")
limiter = Limiter(key_func=get_remote_address)
COOKIE = "tutor_research_admin"
ORIGIN = "https://tutor.ithute.co.ls"

class Login(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=72)

class Change(BaseModel):
    current_password: str = Field(min_length=1, max_length=72)
    new_password: str = Field(min_length=12, max_length=72)

def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()

def same_origin(request):
    if request.headers.get("origin") != ORIGIN:
        raise HTTPException(403, "Invalid origin")

def session_account(request, db):
    token = request.cookies.get(COOKIE)
    if not token or len(token) > 128:
        return None
    return db.execute(text("""SELECT a.email, a.password_hash, a.must_change, a.can_manage_admins, a.access_revision
        FROM ithute_research_admin_sessions s JOIN ithute_research_admins a ON a.email=s.email
        WHERE s.token_hash=:token AND s.expires_at>now() AND NOT a.suspended"""), {"token": digest(token)}).mappings().first()

def issue(response, db, email):
    token = secrets.token_urlsafe(32)
    db.execute(text("DELETE FROM ithute_research_admin_sessions WHERE expires_at<=now()"))
    db.execute(text("""INSERT INTO ithute_research_admin_sessions(token_hash,email,expires_at)
        VALUES (:token,:email,now()+interval '8 hours')"""), {"token":digest(token),"email":email})
    db.commit()
    response.set_cookie(COOKIE, token, httponly=True, secure=True, samesite="strict",
                        path="/api/market-research", max_age=28800)
    response.headers["Cache-Control"]="no-store"

@router.post("/login")
@limiter.limit("5/minute")
def login(request: Request, response: Response, payload: Login, db: Session=Depends(get_db)):
    same_origin(request)
    email=payload.email.strip().lower()
    # Lock through session issuance so a concurrent suspension revokes this login too.
    row = db.execute(text("""SELECT password_hash, must_change FROM ithute_research_admins
        WHERE email=:email AND NOT suspended FOR UPDATE"""), {"email": email}).mappings().first()
    if len(payload.password.encode())>72 or not row or not verify_password(payload.password,row["password_hash"]):
        raise HTTPException(401,"Invalid credentials")
    issue(response,db,email)
    return {"must_change_password":row["must_change"]}

@router.get("/session")
def session(request: Request,response: Response,db: Session=Depends(get_db)):
    response.headers["Cache-Control"]="no-store"
    row=session_account(request,db)
    if not row:
        raise HTTPException(401,"Login required")
    return {"email":row["email"],"must_change_password":row["must_change"]}

@router.post("/password")
@limiter.limit("5/minute")
def change(request: Request,response: Response,payload: Change,db: Session=Depends(get_db)):
    same_origin(request)
    row=session_account(request,db)
    if not row or len(payload.current_password.encode())>72 or not verify_password(payload.current_password,row["password_hash"]):
        raise HTTPException(401,"Invalid credentials")
    if len(payload.new_password.encode())>72 or verify_password(payload.new_password,row["password_hash"]):
        raise HTTPException(422,"Choose a different password of 12 to 72 bytes")
    result=db.execute(text("""UPDATE ithute_research_admins SET password_hash=:new,must_change=false
        WHERE email=:email AND password_hash=:old AND NOT suspended AND access_revision=:revision"""),
        {"new": hash_password(payload.new_password), "email": row["email"],
         "old": row["password_hash"], "revision": row["access_revision"]})
    if result.rowcount!=1:
        db.rollback()
        raise HTTPException(409,"Account changed. Sign in again.")
    db.execute(text("DELETE FROM ithute_research_admin_sessions WHERE email=:email"),{"email":row["email"]})
    issue(response,db,row["email"])
    return {"must_change_password":False}

@router.post("/logout")
def logout(request: Request,response: Response,db: Session=Depends(get_db)):
    same_origin(request)
    token=request.cookies.get(COOKIE)
    if token:
        db.execute(text("DELETE FROM ithute_research_admin_sessions WHERE token_hash=:token"),{"token":digest(token)})
        db.commit()
    response.delete_cookie(COOKIE,path="/api/market-research",secure=True,httponly=True,samesite="strict")
    response.headers["Cache-Control"]="no-store"
    return {"status":"logged_out"}
