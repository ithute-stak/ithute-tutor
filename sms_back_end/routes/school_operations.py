from datetime import datetime, timezone
from sqlalchemy.exc import IntegrityError
from routes.workspace_access import record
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
MANAGERS = ("school_admin", "principal", "vice_principal", "registrar")
LIBRARY = (*MANAGERS, "librarian")
TRANSPORT = (*MANAGERS, "transport_manager")
INVENTORY = (*MANAGERS, "procurement_officer", "store_keeper")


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
    if not db.query(StudentEnrollment).filter_by(student_id=payload.student_id, school_id=context.school_id, is_current=True,status="active").with_for_update().first():
        raise HTTPException(404, "Student not enrolled in this school")
    book = db.query(LibraryBook).filter(LibraryBook.id == payload.book_id, LibraryBook.school_id == context.school_id).with_for_update().first()
    if not book or book.copies_available <= 0:
        raise HTTPException(status_code=409, detail="book is not available")
    if payload.due_at.tzinfo is None or payload.due_at <= datetime.now(timezone.utc):
        raise HTTPException(422, "Select a future return date with a time zone")
    if db.query(LibraryLoan).filter_by(school_id=context.school_id, student_id=payload.student_id,
                                      book_id=book.id, returned_at=None).first():
        raise HTTPException(409, "This learner already has this book")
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
    if not db.query(StudentEnrollment).filter_by(student_id=payload.student_id, school_id=context.school_id, is_current=True,status="active").with_for_update().first():
        raise HTTPException(404, "Student not enrolled in this school")
    if not db.query(TransportRoute).filter_by(id=payload.route_id, school_id=context.school_id, is_active=True).first():
        raise HTTPException(404, "Transport route not found")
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
    item = db.query(InventoryAsset).filter_by(school_id=context.school_id,id=item_id).with_for_update().first()
    if not item:
        raise HTTPException(404, "Asset not found")
    if item.quantity != payload.expected:
        raise HTTPException(409, "Stock count changed. Refresh and check the current quantity.")
    item.quantity = payload.quantity
    record(db,context.school_id,context.user_id,"asset.count",{"asset":str(item.id),**payload.model_dump()})
    db.commit()
    return {"quantity":item.quantity}
