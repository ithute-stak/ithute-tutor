"""Public Ithute School research, isolated from admissions and school records."""
import json
from datetime import date, timedelta
from collections import Counter
from typing import Literal
from uuid import UUID, uuid4
from fastapi import APIRouter, Depends, HTTPException, Request, Response, Query
from sqlalchemy import text
from sqlalchemy.orm import Session
from database.session import get_db
from utils.auth.tokens import get_current_user
from slowapi import Limiter
from slowapi.util import get_remote_address

from routes.market_research_schema import Survey, DISTRICTS, COURSES, CAMPUSES, aggregate, ContactOptIn

from routes.research_course_catalog import catalog, CourseEdit, save_course

router = APIRouter(prefix="/market-research", tags=["Market research"])
limiter = Limiter(key_func=get_remote_address)
from routes.research_admin_accounts import account_router, can_manage_accounts
from routes.research_admin_auth import router as admin_router, session_account, same_origin
router.include_router(admin_router)

@router.get("/options")
def options(response: Response, db: Session = Depends(get_db)):
    from routes.research_course_catalog import catalog
    response.headers["Cache-Control"] = "no-store"
    courses = catalog(db, True)
    return {"districts": DISTRICTS, "courses": [c["key"] for c in courses], "course_details": {c["key"]: c for c in courses}, "campuses": CAMPUSES}

@router.post("/responses", status_code=201)
@limiter.limit("10/hour")
def submit(request: Request, payload: Survey, db: Session = Depends(get_db)):
    if payload.district not in DISTRICTS or payload.campus not in CAMPUSES or not set(payload.courses).issubset({c["key"] for c in catalog(db)}) or len(set(payload.courses)) != len(payload.courses):
        raise HTTPException(422, "Invalid survey selections")
    if payload.mode != "online" and payload.campus == "Not applicable":
        raise HTTPException(422, "Choose a preferred campus")
    if payload.mode == "online" and payload.campus != "Not applicable":
        raise HTTPException(422, "Online-only responses must not select a physical campus")
    key = request.headers.get('Idempotency-Key')
    try:
        reference = str(UUID(key, version=None)) if key else str(uuid4())
        if key and UUID(reference).version != 4:
            raise ValueError('Expected UUIDv4')
    except ValueError:
        raise HTTPException(422, 'Invalid idempotency key')
    values = {'id': reference, 'answers': json.dumps(payload.model_dump())}
    db.execute(text('INSERT INTO ithute_market_research (id, answers) VALUES (:id, CAST(:answers AS JSONB)) ON CONFLICT (id) DO NOTHING'), values)
    saved = db.execute(text('SELECT answers FROM ithute_market_research WHERE id=:id'), values).scalar_one()
    if saved != payload.model_dump():
        db.rollback()
        raise HTTPException(409, 'Submission key already used for different answers')
    db.commit()
    return {"reference": reference}

def central_research_user(request: Request, db: Session = Depends(get_db)):
    return get_current_user(request, db)


def require_research_admin(request: Request, db: Session = Depends(get_db)):
    if request.method not in ('GET', 'HEAD', 'OPTIONS'):
        ua = request.headers.get('user-agent', '').lower()
        if request.headers.get('sec-ch-ua-mobile') == '?1' or any(marker in ua for marker in ('android','iphone','ipad','ipod','mobile','windows phone')):
            raise HTTPException(403, 'Use a computer to make administrative changes')
    local = session_account(request, db)
    if local:
        if local["must_change"]:
            raise HTTPException(403, "Password change required")
        if request.method not in ("GET", "HEAD"):
            same_origin(request)
        return local
    user = central_research_user(request, db)
    if getattr(user.role, "value", str(user.role)) != "super_admin":
        raise HTTPException(403, "Platform administrator required")
    return user

def filtered_summary(response: Response, db: Session, start: date | None, end: date | None, district: str | None):
    if start and end and start > end:
        raise HTTPException(422, "Start date must not follow end date")
    if district and district not in DISTRICTS:
        raise HTTPException(422, "Invalid district")
    response.headers["Cache-Control"] = "no-store"
    clauses, params = [], {}
    local_day = "(r.created_at AT TIME ZONE 'Africa/Maseru')::date"
    if start:
        clauses.append(local_day + " >= :start")
        params["start"] = start
    if end:
        clauses.append(local_day + " <= :end")
        params["end"] = end
    if district:
        clauses.append("r.answers->>'district' = :district")
        params["district"] = district
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    rows = db.execute(text("SELECT r.answers, " + local_day + " AS day, c.response_id IS NOT NULL AS opted_in FROM ithute_market_research r LEFT JOIN ithute_market_research_contacts c ON c.response_id=r.id" + where), params).mappings().all()
    trends = {key: Counter() for key in ("daily", "weekly", "monthly")}
    for row in rows:
        day = row["day"]
        trends["daily"][day.isoformat()] += 1
        trends["weekly"][(day - timedelta(days=day.weekday())).isoformat()] += 1
        trends["monthly"][day.strftime("%Y-%m")] += 1
    return {**aggregate([row["answers"] for row in rows]),
            "contact_opt_ins": sum(row["opted_in"] for row in rows),
            "filters": {"start": start.isoformat() if start else None, "end": end.isoformat() if end else None, "district": district},
            "trends": {key: dict(sorted(value.items())) for key, value in trends.items()}}


@router.get("/summary")
def summary(response: Response, admin=Depends(require_research_admin), db: Session = Depends(get_db), start: date | None = None, end: date | None = None, district: str | None = None):
    return {**filtered_summary(response, db, start, end, district),
            "can_manage_admins": can_manage_accounts(admin)}


@router.post("/contacts", status_code=201)
@limiter.limit("10/hour")
def opt_in(request: Request, payload: ContactOptIn, db: Session = Depends(get_db)):
    reference = str(payload.response_id)
    if not db.execute(text("SELECT 1 FROM ithute_market_research WHERE id=:id"), {"id": reference}).scalar():
        raise HTTPException(404, "Survey reference not found")
    values = {"id": reference, "name": payload.full_name, "phone": payload.phone, "version": "2026-12-07-v1"}
    db.execute(text("""INSERT INTO ithute_market_research_contacts (response_id, full_name, phone, consent_version)
    VALUES (:id, :name, :phone, :version) ON CONFLICT (response_id) DO NOTHING"""), values)
    saved = db.execute(text("SELECT full_name, phone FROM ithute_market_research_contacts WHERE response_id=:id"), values).one()
    if saved.full_name != payload.full_name or saved.phone != payload.phone:
        db.rollback()
        raise HTTPException(409, "Contact details have already been registered")
    db.commit()
    return {"status": "registered"}


@router.get("/contacts", dependencies=[Depends(require_research_admin)])
def contacts(response: Response, db: Session = Depends(get_db), limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0),
             q: str = Query("", max_length=120), district: str = Query("", max_length=100)):
    response.headers["Cache-Control"] = "no-store"
    params = {"limit": limit, "offset": offset, "q": q.strip().lower(), "district": district.strip()}
    source = """ FROM ithute_market_research_contacts c JOIN ithute_market_research r ON r.id=c.response_id
      WHERE (:q = '' OR strpos(lower(c.full_name), :q) > 0 OR strpos(c.phone, :q) > 0)
        AND (:district = '' OR r.answers->>'district' = :district)"""
    rows = db.execute(text("""SELECT c.response_id, c.full_name, c.phone, c.created_at,
      r.answers->>'district' AS district, r.answers->>'campus' AS campus""" + source +
      " ORDER BY c.created_at DESC, c.response_id LIMIT :limit OFFSET :offset"), params).mappings().all()
    return {"items": [dict(row) for row in rows], "total": db.execute(text("SELECT count(*)" + source), params).scalar_one()}


@router.delete("/contacts/{response_id}", dependencies=[Depends(require_research_admin)], status_code=204)
def remove_contact(response_id: UUID, db: Session = Depends(get_db)):
    db.execute(text("DELETE FROM ithute_market_research_contacts WHERE response_id=:id"), {"id": str(response_id)})
    db.commit()
    return Response(status_code=204)


@router.get("/reports/{kind}", dependencies=[Depends(require_research_admin)])
def report(kind: Literal["pdf", "xlsx"], response: Response, db: Session = Depends(get_db), start: date | None = None, end: date | None = None, district: str | None = None):
    from routes.market_research_reports import export
    return export(filtered_summary(response, db, start, end, district), kind)


@router.get("/recommendations", dependencies=[Depends(require_research_admin)])
def recommendations(response: Response, db: Session = Depends(get_db),
                    demand: int = Query(30, ge=0, le=100),
                    readiness: int = Query(25, ge=0, le=100),
                    affordability: int = Query(20, ge=0, le=100),
                    fee: int = Query(400, ge=1, le=1000)):
    from routes.market_research_ranking import rank_campuses
    if not demand + readiness + affordability:
        raise HTTPException(422, "At least one weight must be positive")
    response.headers["Cache-Control"] = "no-store"
    rows = db.execute(text("SELECT answers FROM ithute_market_research")).scalars().all()
    return rank_campuses(rows, demand, readiness, affordability, fee)


from routes.market_research_sites import SiteAssessment, feasibility

@router.post("/sites", dependencies=[Depends(require_research_admin)], status_code=201)
def add_site(payload: SiteAssessment, db: Session = Depends(get_db)):
    reference = str(uuid4())
    db.execute(text("INSERT INTO ithute_market_sites (id, assessment) VALUES (:id, CAST(:assessment AS JSONB))"),
               {"id": reference, "assessment": payload.model_dump_json()})
    db.commit()
    return {"id": reference}

@router.get("/sites", dependencies=[Depends(require_research_admin)])
def list_sites(response: Response, db: Session = Depends(get_db),
               fee: int = Query(400, ge=1, le=10000), offset: int = Query(0, ge=0)):
    response.headers["Cache-Control"] = "no-store"
    rows = db.execute(text("SELECT id, assessment FROM ithute_market_sites ORDER BY created_at DESC, id LIMIT 25 OFFSET :offset"), {"offset": offset}).mappings().all()
    total = db.execute(text("SELECT count(*) FROM ithute_market_sites")).scalar_one()
    return {"fee": fee, "total": total, "items": [{"id": r["id"], **r["assessment"], **feasibility(r["assessment"], fee)} for r in rows]}


@router.get("/course-catalog", dependencies=[Depends(require_research_admin)])
def admin_courses(response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    return {"items": catalog(db)}

@router.post("/course-catalog", dependencies=[Depends(require_research_admin)], status_code=201)
def create_course(payload: CourseEdit, request: Request, db: Session = Depends(get_db)):
    same_origin(request)
    return save_course(db,payload)

@router.put("/course-catalog/{key}", dependencies=[Depends(require_research_admin)])
def edit_course(key: str, payload: CourseEdit, request: Request, db: Session = Depends(get_db)):
    same_origin(request)
    return save_course(db,payload,key)


from routes.public_registration import router as registration_router
router.include_router(registration_router)

from routes.registration_admin import router as registration_admin_router
router.include_router(registration_admin_router, dependencies=[Depends(require_research_admin)])

from routes.registration_review import review_router
router.include_router(review_router(require_research_admin))
router.include_router(account_router(require_research_admin))
