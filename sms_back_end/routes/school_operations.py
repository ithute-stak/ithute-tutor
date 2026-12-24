from datetime import datetime, timezone
from sqlalchemy.exc import IntegrityError
from routes.workspace_access import record, lock_admins
from routes import operations_policy as ops, operations_suite as suite
from sqlalchemy import text
from fastapi import Response
from utils.school_date import school_today
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database.multi_tenant_school_management.models.tutor_completion import (
    InventoryAsset,
    LibraryBook,
    LibraryLoan,
    SchoolCalendarEvent,
    TransportAssignment,
    TransportRoute,
)
from database.multi_tenant_school_management.models import StudentEnrollment, Student, Person
from database.session import get_db
from utils.school_context import SchoolContext, get_school_context, require_school_roles

router = APIRouter(prefix="/operations", tags=["School Operations"])
MANAGERS = suite.MANAGERS
LIBRARY = suite.LIBRARY
TRANSPORT = suite.TRANSPORT
INVENTORY = suite.STORES


class CalendarCreate(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    description: str | None = None
    category: str = "school"
    starts_at: datetime
    ends_at: datetime | None = None
    audience: str = "all"


class BookCreate(BaseModel):
    isbn: str | None = None
    title: str = Field(min_length=1, max_length=240)
    author: str | None = None
    category: str | None = None
    copies_total: int = Field(default=1, ge=0)


class LoanCreate(BaseModel):
    book_id: UUID
    student_id: UUID
    due_at: datetime


class RouteCreate(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    driver_name: str | None = None
    driver_phone: str | None = None
    vehicle_registration: str | None = None
    stops: list[dict] = Field(default_factory=list)


class TransportAssign(BaseModel):
    route_id: UUID
    student_id: UUID
    pickup_stop: str | None = None
    dropoff_stop: str | None = None


class AssetCreate(BaseModel):
    asset_code: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=200)
    category: str | None = None
    quantity: int = Field(default=1, ge=0)
    location: str | None = None


@router.get("/calendar")
def calendar(db: Session = Depends(get_db), context: SchoolContext = Depends(get_school_context)):
    return db.query(SchoolCalendarEvent).filter(SchoolCalendarEvent.school_id == context.school_id).order_by(SchoolCalendarEvent.starts_at.asc()).all()


@router.post("/calendar")
def add_calendar_event(payload: CalendarCreate, db: Session = Depends(get_db), context: SchoolContext = Depends(require_school_roles(*MANAGERS))):
    event = SchoolCalendarEvent(school_id=context.school_id, **payload.model_dump())
    db.add(event); db.commit(); db.refresh(event); return event


@router.get("/library/books")
def books(db: Session = Depends(get_db), context: SchoolContext = Depends(get_school_context)):
    return db.query(LibraryBook).filter(LibraryBook.school_id == context.school_id).order_by(LibraryBook.title.asc()).all()


@router.post("/library/books")
def add_book(payload: BookCreate, db: Session = Depends(get_db), context: SchoolContext = Depends(require_school_roles(*LIBRARY))):
    book = LibraryBook(school_id=context.school_id, copies_available=payload.copies_total, **payload.model_dump())
    db.add(book); db.commit(); db.refresh(book); return book


@router.post("/library/loans")
def borrow_book(payload: LoanCreate, db: Session = Depends(get_db), context: SchoolContext = Depends(require_school_roles(*LIBRARY))):
    lock_admins(db, context.school_id)
    if not db.query(StudentEnrollment).filter_by(student_id=payload.student_id, school_id=context.school_id, is_current=True,status="active").with_for_update().first():
        raise HTTPException(404, "Student not enrolled in this school")
    book = db.query(LibraryBook).filter(LibraryBook.id == payload.book_id, LibraryBook.school_id == context.school_id).with_for_update().first()
    if not book or book.copies_available <= 0:
        raise HTTPException(status_code=409, detail="book is not available")
    ops.lending(db, context.school_id, payload)
    if db.query(LibraryLoan).filter_by(school_id=context.school_id, student_id=payload.student_id,
                                      book_id=book.id, returned_at=None).first():
        raise HTTPException(409, "This learner already has this book")
    suite.claim(db, context, book, payload.student_id)
    book.copies_available -= 1
    loan = LibraryLoan(
        school_id=context.school_id,
        book_id=payload.book_id,
        student_id=payload.student_id,
        borrowed_at=datetime.now(timezone.utc),
        due_at=payload.due_at,
    )
    db.add(loan); db.commit(); db.refresh(loan); return loan


@router.put("/library/loans/{loan_id}/return")
def return_book(loan_id: UUID, db: Session = Depends(get_db), context: SchoolContext = Depends(require_school_roles(*LIBRARY))):
    loan = db.query(LibraryLoan).filter(LibraryLoan.id == loan_id, LibraryLoan.school_id == context.school_id).with_for_update().first()
    if not loan:
        raise HTTPException(status_code=404, detail="loan not found")
    if loan.returned_at is None:
        book = db.query(LibraryBook).filter_by(id=loan.book_id, school_id=context.school_id).with_for_update().one()
        loan.returned_at = datetime.now(timezone.utc)
        loan.status = "returned"
        if book:
            book.copies_available = min(book.copies_total, book.copies_available + 1)
    db.commit(); db.refresh(loan); return loan


@router.get("/transport/routes")
def routes(db: Session = Depends(get_db), context: SchoolContext = Depends(require_school_roles(*TRANSPORT))):
    return db.query(TransportRoute).filter(TransportRoute.school_id == context.school_id, TransportRoute.is_active.is_(True)).all()


@router.post("/transport/routes")
def add_route(payload: RouteCreate, db: Session = Depends(get_db), context: SchoolContext = Depends(require_school_roles(*TRANSPORT))):
    route = TransportRoute(school_id=context.school_id, **payload.model_dump())
    db.add(route); db.commit(); db.refresh(route); return route


@router.post("/transport/assignments")
def assign_transport(payload: TransportAssign, db: Session = Depends(get_db), context: SchoolContext = Depends(require_school_roles(*TRANSPORT))):
    lock_admins(db, context.school_id)
    if not db.query(StudentEnrollment).filter_by(student_id=payload.student_id, school_id=context.school_id, is_current=True,status="active").with_for_update().first():
        raise HTTPException(404, "Student not enrolled in this school")
    if not db.query(TransportRoute).filter_by(id=payload.route_id, school_id=context.school_id, is_active=True).first():
        raise HTTPException(404, "Transport route not found")
    limit = ops.policy(db, context.school_id).seats.get(payload.route_id)
    if limit and db.query(TransportAssignment).filter_by(
            school_id=context.school_id, route_id=payload.route_id, is_active=True).count() >= limit:
        raise HTTPException(409, "No seats available on this route")
    item = db.query(TransportAssignment).filter_by(school_id=context.school_id,route_id=payload.route_id,
                                                  student_id=payload.student_id).with_for_update().first()
    if item:
        if item.is_active:
            raise HTTPException(409, "Learner already on this route")
        item.is_active = True
        item.pickup_stop, item.dropoff_stop = payload.pickup_stop, payload.dropoff_stop
    else:
        item = TransportAssignment(school_id=context.school_id, **payload.model_dump())
    db.add(item); db.commit(); db.refresh(item); return item


@router.get("/assets")
def assets(db: Session = Depends(get_db), context: SchoolContext = Depends(require_school_roles(*INVENTORY))):
    return db.query(InventoryAsset).filter(InventoryAsset.school_id == context.school_id).order_by(InventoryAsset.name.asc()).all()


@router.post("/assets")
def add_asset(payload: AssetCreate, db: Session = Depends(get_db), context: SchoolContext = Depends(require_school_roles(*INVENTORY))):
    asset = InventoryAsset(school_id=context.school_id, **payload.model_dump())
    db.add(asset)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Check the asset code for duplicates") from exc
    db.refresh(asset)
    return asset


@router.get("/learners")
def learners(db: Session = Depends(get_db), context: SchoolContext = Depends(require_school_roles(*LIBRARY,*TRANSPORT))):
    rows = db.query(Student,Person).join(Person,Person.id==Student.id).join(
        StudentEnrollment,StudentEnrollment.student_id==Student.id).filter(
        StudentEnrollment.school_id==context.school_id,StudentEnrollment.status=="active",
        StudentEnrollment.is_current.is_(True)).order_by(Person.last_name)
    return [dict(id=s.id,name=f"{p.first_name} {p.last_name} · {s.admission_number}") for s,p in rows]


@router.get("/library/loans")
def loans(db: Session = Depends(get_db), context: SchoolContext = Depends(require_school_roles(*LIBRARY))):
    return db.query(LibraryLoan).filter_by(school_id=context.school_id,returned_at=None).order_by(LibraryLoan.due_at).all()


@router.get("/transport/assignments")
def passengers(db: Session = Depends(get_db), context: SchoolContext = Depends(require_school_roles(*TRANSPORT))):
    return db.query(TransportAssignment).filter_by(school_id=context.school_id,is_active=True).all()


@router.delete("/transport/assignments/{item_id}")
def remove_passenger(item_id: UUID, db: Session = Depends(get_db),
                     context: SchoolContext = Depends(require_school_roles(*TRANSPORT))):
    item = db.query(TransportAssignment).filter_by(school_id=context.school_id,id=item_id).with_for_update().first()
    if not item:
        raise HTTPException(404, "Assignment not found")
    item.is_active = False
    db.commit()
    return {"removed":True}


class StockCount(BaseModel):
    expected: int = Field(ge=0)
    quantity: int = Field(ge=0)
    reason: str = Field(min_length=3,max_length=200)


@router.put("/assets/{item_id}/count")
def count_asset(item_id: UUID, payload: StockCount, db: Session = Depends(get_db),
                context: SchoolContext = Depends(require_school_roles(*INVENTORY))):
    lock_admins(db, context.school_id)
    item = db.query(InventoryAsset).filter_by(school_id=context.school_id,id=item_id).with_for_update().first()
    if not item:
        raise HTTPException(404, "Asset not found")
    if ops.latest(db, context.school_id, "asset.activity", item_id).get(str(item_id), {}).get("ticket"):
        raise HTTPException(409, "Complete maintenance before recounting")
    if item.quantity != payload.expected:
        raise HTTPException(409, "Stock count changed. Refresh and check the current quantity.")
    ops.check_units(db, context.school_id, item_id, payload.quantity)
    item.quantity = payload.quantity
    record(db,context.school_id,context.user_id,"asset.count",{"asset":str(item.id),**payload.model_dump()})
    db.commit()
    return {"quantity":item.quantity}


@router.put("/controls")
def configure(payload: ops.Policy, db: Session = Depends(get_db),
              context: SchoolContext = Depends(require_school_roles("school_admin"))):
    sid = context.school_id
    payload.check(sid)
    lock_admins(db, sid)
    if ops.policy(db, sid).revision != payload.revision:
        raise HTTPException(409, "Settings changed. Refresh the service desk.")
    used = {r["id"]: r["used"] for r in ops.occupancy(db, sid)}
    if any(k not in used or used[k] > v for k, v in payload.seats.items()):
        raise HTTPException(422, "Check active routes and occupied seats")
    if len(set(t.casefold() for t in payload.trips)) != len(payload.trips):
        raise HTTPException(422, "Trip names must be unique")
    saved = payload.model_copy(update={"revision": payload.revision+1})
    record(db, sid, context.user_id, "operations.policy", saved.model_dump(mode="json"))
    db.commit()
    return saved


@router.get("/controls")
def desk(response: Response, db: Session = Depends(get_db),
         context: SchoolContext = Depends(require_school_roles(*LIBRARY, *TRANSPORT, *INVENTORY))):
    response.headers["Cache-Control"] = "private, no-store"
    sid = context.school_id
    rules = ops.policy(db, sid)
    admin = context.is_platform_admin or context.role == "school_admin"
    result = {"policy": rules if admin else None, "school_id": sid}
    roster = learners(db, context) if admin or context.role in (*LIBRARY, *TRANSPORT) else []
    if admin or context.role in TRANSPORT:
        result["routes"] = [dict(**r, seats=rules.seats.get(r["id"])) for r in ops.occupancy(db, sid)]
    if admin or context.role in LIBRARY:
        versions = ops.latest(db, sid, "library.renew")
        names = {s["id"]: s["name"] for s in roster}
        titles = {b.id: b.title for b in books(db, context)}
        result["loans"] = [
            dict(id=l.id, title=titles.get(l.book_id), learner=names.get(l.student_id),
                 due=l.due_at, remaining=max(0, rules.renewals-versions.get(str(l.id), {}).get("version", 0)))
            for l in loans(db, context)]
    if admin or context.role in INVENTORY:
        state = ops.latest(db, sid, "asset.activity")
        result["actions"] = [k for k, enabled in dict(receive=rules.stock, issue=rules.stock,
                             transfer=rules.transfers, repair=rules.maintenance).items() if enabled]
        result["today"] = school_today(db, sid)
        result["assets"] = []
        for item in assets(db, context):
            last = state.get(str(item.id), {})
            result["assets"].append(dict(id=item.id, code=item.asset_code, name=item.name,
                location=item.location, quantity=item.quantity, version=last.get("version", 0),
                low=rules.reorder is not None and item.quantity <= rules.reorder,
                ticket=last.get("ticket")))
        result["history"] = [dict(at=at, **event) for at, event in db.execute(text("""
            SELECT created_at, details FROM tutor_access_log
            WHERE school_id=:sid AND action='asset.activity' ORDER BY created_at DESC, id DESC LIMIT 25
        """), {"sid": sid})]
    result["suite"] = suite.overview(db, context, rules, result, roster)
    return result


@router.put("/library/loans/{loan_id}/renew")
def renew(loan_id: UUID, payload: ops.Extension, db: Session = Depends(get_db),
          context: SchoolContext = Depends(require_school_roles(*LIBRARY))):
    sid = context.school_id
    payload.check(sid)
    lock_admins(db, sid)
    rules = ops.policy(db, sid)
    loan = db.query(LibraryLoan).filter_by(
        school_id=sid, id=loan_id, returned_at=None).with_for_update().first()
    if not loan or not db.query(StudentEnrollment).filter_by(
            school_id=sid, student_id=loan.student_id, status="active", is_current=True).first():
        raise HTTPException(404, "Active loan or enrolment not found")
    version = ops.latest(db, sid, "library.renew", loan_id).get(str(loan_id), {}).get("version", 0)
    if version >= rules.renewals:
        raise HTTPException(409, "No renewals available")
    if rules.hold_days and suite.waiting(db, sid, loan.book_id):
        raise HTTPException(409, "A learner is waiting for this title")
    ops.lending_for_renewal(db, sid, rules, loan, payload.due_at)
    record(db, sid, context.user_id, "library.renew", dict(item=str(loan_id), version=version+1,
           previous=loan.due_at.isoformat(), due=payload.due_at.isoformat()))
    loan.due_at = payload.due_at
    db.commit()
    return {"due": payload.due_at}


@router.post("/assets/{item_id}/activity")
def activity(item_id: UUID, payload: ops.Activity, db: Session = Depends(get_db),
             context: SchoolContext = Depends(require_school_roles(*INVENTORY))):
    payload.check(context.school_id)
    lock_admins(db, context.school_id)
    item = db.query(InventoryAsset).filter_by(school_id=context.school_id, id=item_id).with_for_update().first()
    if not item:
        raise HTTPException(404, "Asset not found")
    return ops.change(db, context, item, payload)


router.include_router(suite.router)
