"""Public Ithute School research, isolated from admissions and school records."""
import json
from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import text
from sqlalchemy.orm import Session
from database.session import get_db
from utils.auth.tokens import get_current_user
from slowapi import Limiter
from slowapi.util import get_remote_address

from routes.market_research_schema import Survey, DISTRICTS, COURSES, CAMPUSES, aggregate

router = APIRouter(prefix="/market-research", tags=["Market research"])
limiter = Limiter(key_func=get_remote_address)

@router.get("/options")
def options():
    return {"districts": DISTRICTS, "courses": COURSES, "campuses": CAMPUSES}

@router.post("/responses", status_code=201)
@limiter.limit("10/hour")
def submit(request: Request, payload: Survey, db: Session = Depends(get_db)):
    if payload.district not in DISTRICTS or payload.campus not in CAMPUSES or not set(payload.courses).issubset(COURSES) or len(set(payload.courses)) != len(payload.courses):
        raise HTTPException(422, "Invalid survey selections")
    if payload.mode != "online" and payload.campus == "Not applicable":
        raise HTTPException(422, "Choose a preferred campus")
    if payload.mode == "online" and payload.campus != "Not applicable":
        raise HTTPException(422, "Online-only responses must not select a physical campus")
    reference = str(uuid4())
    db.execute(text("INSERT INTO ithute_market_research (id, answers) VALUES (:id, CAST(:answers AS JSONB))"), {"id": reference, "answers": json.dumps(payload.model_dump())})
    db.commit()
    return {"reference": reference}

def require_research_admin(user=Depends(get_current_user)):
    if getattr(user.role, "value", str(user.role)) != "super_admin":
        raise HTTPException(403, "Platform administrator required")
    return user

@router.get("/summary", dependencies=[Depends(require_research_admin)])
def summary(db: Session = Depends(get_db)):
    rows = db.execute(text("SELECT answers FROM ithute_market_research")).scalars().all()
    return aggregate(rows)
