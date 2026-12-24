"""School service desk. Serialize decisions with policy changes and journal each revision."""
from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import Field
from reportlab.graphics.barcode import createBarcodeDrawing
from reportlab.pdfgen.canvas import Canvas
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database.multi_tenant_school_management.models import School, StudentEnrollment
from database.multi_tenant_school_management.models.administration import PurchaseOrder, Supplier
from database.multi_tenant_school_management.models.tutor_completion import (
    InventoryAsset, LibraryBook, LibraryLoan, TransportAssignment, TransportRoute,
)
from database.session import get_db
from routes import operations_policy as ops
from routes.finance_management.planning import Label, Money
from routes.workspace_access import lock_admins, record
from utils.school_context import SchoolContext, module_enabled, require_school_roles
from utils.school_date import school_today

router = APIRouter(prefix="/suite")
LEADS = ("school_admin", "principal", "vice_principal")
MANAGERS = (*LEADS, "registrar")
LIBRARY = (*MANAGERS, "librarian")
TRANSPORT = (*MANAGERS, "transport_manager")
STORES = (*MANAGERS, "store_keeper", "procurement_officer")
BUYERS = (*LEADS, "procurement_officer")


def allowed(ctx, roles):
    return ctx.is_platform_admin or ctx.role in roles


def check(ok, message, code=409):
    if not ok:
        raise HTTPException(code, message)


def start(db, ctx, cmd):
    cmd.check(ctx.school_id)
    lock_admins(db, ctx.school_id)
    return ops.policy(db, ctx.school_id)


def get(db, sid, action, key):
    return ops.latest(db, sid, action, key).get(str(key), {})


def write(db, ctx, action, key, version, **data):
    current = get(db, ctx.school_id, action, key)
    check(current.get("version", 0) == version, "Record changed. Refresh the service desk.")
    event = dict(data, item=str(key), version=version+1)
    record(db, ctx.school_id, ctx.user_id, action, event)
    return event


def asset(db, sid, key):
    row = db.query(InventoryAsset).filter_by(school_id=sid, id=key).with_for_update().first()
    check(row, "Asset not found", 404)
    return row


class Revision(ops.Scoped):
    version: int = Field(ge=0)


class Hold(ops.Scoped):
    book: UUID
    learner: UUID


def queue(db, sid):
    today = school_today(db, sid).isoformat()
    rows = ops.latest(db, sid, "library.hold")
    return sorted((r for r in rows.values() if r["state"] == "waiting" and r["until"] >= today),
                  key=lambda r: r["sequence"])


def waiting(db, sid, book):
    return [r for r in queue(db, sid) if r["book"] == str(book)]


@router.post("/holds")
def reserve(cmd: Hold, db: Session = Depends(get_db),
            context: SchoolContext = Depends(require_school_roles(*LIBRARY))):
    rules = start(db, context, cmd)
    sid = context.school_id
    check(rules.hold_days, "Reservations disabled", 403)
    check(db.query(LibraryBook).filter_by(school_id=sid, id=cmd.book).first(), "Book not found", 404)
    check(db.query(StudentEnrollment).filter_by(school_id=sid, student_id=cmd.learner,
          is_current=True, status="active").first(), "Active learner not found", 404)
    check(not db.query(LibraryLoan).filter_by(school_id=sid, student_id=cmd.learner,
          book_id=cmd.book, returned_at=None).first(), "Already borrowed")
    pending = queue(db, sid)
    mine = [r for r in pending if r["learner"] == str(cmd.learner)]
    check(not any(r["book"] == str(cmd.book) for r in mine), "Already reserved")
    check(not rules.hold_limit or len(mine) < rules.hold_limit, "Reservation limit reached")
    until = school_today(db, sid) + timedelta(days=rules.hold_days-1)
    event = write(db, context, "library.hold", uuid4(), 0, book=str(cmd.book), learner=str(cmd.learner),
                  sequence=pending[-1]["sequence"]+1 if pending else 1, until=until.isoformat(), state="waiting")
    db.commit()
    return event


def finish_hold(db, ctx, row, state):
    return write(db, ctx, "library.hold", row["item"], row["version"], state=state,
                 **{k: row[k] for k in ("book", "learner", "sequence", "until")})


@router.put("/holds/{key}/cancel")
def cancel(key: UUID, cmd: Revision, db: Session = Depends(get_db),
           context: SchoolContext = Depends(require_school_roles(*LIBRARY))):
    start(db, context, cmd)
    row = get(db, context.school_id, "library.hold", key)
    check(row.get("state") == "waiting" and row["version"] == cmd.version, "Reservation unavailable")
    finish_hold(db, context, row, "cancelled")
    db.commit()
    return {"cancelled": True}


def claim(db, ctx, book, student):
    rows = waiting(db, ctx.school_id, book.id)
    mine = next((r for r in rows if r["learner"] == str(student)), None)
    if ops.policy(db, ctx.school_id).hold_days:
        check(book.copies_available > len(rows) or mine in rows[:book.copies_available],
              "Remaining copies reserved for earlier borrowers")
    if mine:
        finish_hold(db, ctx, mine, "collected")


class Register(Revision):
    route: UUID
    day: date
    trip: Label
    marks: dict[UUID, Literal["aboard", "absent", "excused"]]


def passengers(db, sid, route):
    return {r.student_id for r in db.query(TransportAssignment).filter_by(
        school_id=sid, route_id=route, is_active=True)}


@router.put("/attendance")
def register(cmd: Register, db: Session = Depends(get_db),
             context: SchoolContext = Depends(require_school_roles(*TRANSPORT))):
    rules = start(db, context, cmd)
    sid = context.school_id
    check(cmd.trip in rules.trips, "Trip not enabled", 403)
    check(cmd.day <= school_today(db, sid), "Cannot record future attendance", 422)
    check(db.query(TransportRoute).filter_by(school_id=sid, id=cmd.route, is_active=True).first(),
          "Route not found", 404)
    key = f"{cmd.route}/{cmd.day}/{cmd.trip}"
    old = get(db, sid, "transport.trip", key)
    roster = {UUID(i) for i in old["marks"]} if old else passengers(db, sid, cmd.route)
    check(roster and set(cmd.marks) == roster, "Mark each passenger on this trip exactly once")
    event = write(db, context, "transport.trip", key, cmd.version, route=str(cmd.route),
                  day=str(cmd.day), trip=cmd.trip, marks=cmd.model_dump(mode="json")["marks"])
    db.commit()
    return event


class Vendor(ops.Scoped):
    name: Label
    phone: str | None = Field(None, max_length=80)


@router.post("/suppliers")
def supplier(cmd: Vendor, db: Session = Depends(get_db),
             context: SchoolContext = Depends(require_school_roles(*BUYERS))):
    check(start(db, context, cmd).purchasing, "Purchasing disabled", 403)
    row = Supplier(**cmd.model_dump())
    db.add(row)
    try:
        db.flush()
        key = row.id
        record(db, context.school_id, context.user_id, "supply.vendor", {"item": str(key)})
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Check the supplier name") from exc
    return {"id": key}


class Order(ops.Scoped):
    supplier: UUID
    asset: UUID
    reference: str = Field(min_length=1, max_length=80)
    units: int = Field(ge=1, le=2147483647)
    price: Money
    tax: Money
    currency: Label


@router.post("/orders")
def order(cmd: Order, db: Session = Depends(get_db),
          context: SchoolContext = Depends(require_school_roles(*BUYERS))):
    rules = start(db, context, cmd)
    sid = context.school_id
    check(rules.purchasing, "Purchasing disabled", 403)
    check(db.get(School, sid).currency == cmd.currency, "School currency changed")
    vendor = db.query(Supplier).filter_by(school_id=sid, id=cmd.supplier, status="active").first()
    check(vendor, "Supplier not found", 404)
    row = asset(db, sid, cmd.asset)
    subtotal = cmd.price * cmd.units
    check(cmd.price > 0 and subtotal+cmd.tax < 10**12, "Check order amount", 422)
    line = dict(asset=str(row.id), code=row.asset_code, units=cmd.units, price=str(cmd.price),
                currency=cmd.currency)
    po = PurchaseOrder(school_id=sid, supplier_id=vendor.id, order_number=cmd.reference,
                       items=[line], subtotal=subtotal, tax_amount=cmd.tax, total_amount=subtotal+cmd.tax)
    db.add(po)
    try:
        db.flush()
        event = write(db, context, "supply.order", po.id, 0, order=cmd.reference,
                      supplier=vendor.name, requester=str(context.user_id), status="draft",
                      separate=rules.separate_approval, amount=str(po.total_amount), **line)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Check the order reference") from exc
    return event


class Decision(Revision):
    status: Literal["approved", "ordered", "received", "cancelled"]


@router.put("/orders/{key}")
def advance(key: UUID, cmd: Decision, db: Session = Depends(get_db),
            context: SchoolContext = Depends(require_school_roles(*BUYERS))):
    rules = start(db, context, cmd)
    sid = context.school_id
    po = db.query(PurchaseOrder).filter_by(school_id=sid, id=key).with_for_update().first()
    row = get(db, sid, "supply.order", key)
    check(po and row, "Stock order not found", 404)
    check(row["version"] == cmd.version and po.status == row["status"], "Refresh the order")
    transitions = {"draft": ("approved", "cancelled"), "approved": ("ordered", "cancelled"),
                   "ordered": ("received", "cancelled")}
    check(cmd.status in transitions.get(po.status, ()), "Invalid order transition")
    if cmd.status != "cancelled":
        check(rules.purchasing, "Purchasing disabled", 403)
        check(db.get(School, sid).currency == row["currency"], "School currency changed")
    if cmd.status == "approved":
        check(allowed(context, LEADS), "School leadership approval required", 403)
        if row["separate"] or rules.separate_approval:
            check(row["requester"] != str(context.user_id), "A different approver is required", 403)
        po.approved_by = context.user_id
    if cmd.status == "ordered":
        po.ordered_on = school_today(db, sid)
    if cmd.status == "received":
        item = asset(db, sid, UUID(row["asset"]))
        state = get(db, sid, "asset.activity", item.id)
        ops.change(db, context, item, ops.Activity(school_id=sid, version=state.get("version", 0),
                   expected=item.quantity, kind="receive", units=row["units"],
                   reason=f"Purchase order {po.order_number}"), commit=False)
    po.status = row["status"] = cmd.status
    event = write(db, context, "supply.order", key, cmd.version,
                  **{k: v for k, v in row.items() if k not in ("item", "version")})
    db.commit()
    return event


class Basis(Revision):
    cost: Money
    residual: Money
    months: int = Field(ge=1, le=1200)
    acquired: date
    currency: Label


def values(row, on):
    start_day = date.fromisoformat(row["acquired"])
    elapsed = (on.year-start_day.year)*12 + on.month-start_day.month
    elapsed -= int(on.day < min(start_day.day, monthrange(on.year, on.month)[1]))
    months = min(row["months"], max(0, elapsed))
    cost = Decimal(row["cost"])
    used = ((cost-Decimal(row["residual"]))*months/row["months"]).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP)
    return dict(**row, elapsed=months, depreciation=str(used), carrying=str(cost-used))


@router.put("/assets/{key}/basis")
def basis(key: UUID, cmd: Basis, db: Session = Depends(get_db),
          context: SchoolContext = Depends(require_school_roles(*LEADS))):
    rules = start(db, context, cmd)
    sid = context.school_id
    check(rules.depreciation, "Depreciation disabled", 403)
    check(cmd.currency == db.get(School, sid).currency, "School currency changed")
    check(cmd.cost > cmd.residual and cmd.acquired <= school_today(db, sid), "Check dates and costs", 422)
    row = asset(db, sid, key)
    check(row.quantity == 1, "Use one asset code per depreciating unit")
    event = write(db, context, "asset.basis", key, cmd.version,
                  **cmd.model_dump(mode="json", exclude={"school_id", "version"}))
    db.commit()
    return event


class Schedule(Revision):
    work: Label
    due: date
    days: int = Field(ge=1, le=36500)


class Note(Revision):
    notes: Label


@router.put("/assets/{key}/schedule")
def schedule(key: UUID, cmd: Schedule, db: Session = Depends(get_db),
             context: SchoolContext = Depends(require_school_roles(*STORES))):
    check(start(db, context, cmd).preventive, "Preventive maintenance disabled", 403)
    check(asset(db, context.school_id, key).quantity > 0, "No units available")
    event = write(db, context, "asset.schedule", key, cmd.version,
                  work=cmd.work, due=str(cmd.due), days=cmd.days, active=True)
    db.commit()
    return event


@router.put("/assets/{key}/schedule/{action}")
def service(key: UUID, action: Literal["complete", "retire"], cmd: Note, db: Session = Depends(get_db),
            context: SchoolContext = Depends(require_school_roles(*STORES))):
    rules = start(db, context, cmd)
    sid = context.school_id
    row = get(db, sid, "asset.schedule", key)
    check(row.get("active"), "No active schedule")
    today = school_today(db, sid)
    if action == "complete":
        check(rules.preventive, "Preventive maintenance disabled", 403)
        check(asset(db, sid, key).quantity > 0, "No units available")
    event = write(db, context, "asset.schedule", key, cmd.version, active=action=="complete",
                  work=row["work"], days=row["days"], previous=row["due"], notes=cmd.notes,
                  last=str(today), due=str(today+timedelta(days=row["days"])))
    db.commit()
    return event


class Custody(Revision):
    holder: Label | None
    notes: Label


@router.put("/assets/{key}/custody")
def assign(key: UUID, cmd: Custody, db: Session = Depends(get_db),
           context: SchoolContext = Depends(require_school_roles(*STORES))):
    rules = start(db, context, cmd)
    sid = context.school_id
    old = get(db, sid, "asset.custody", key)
    if cmd.holder:
        check(rules.custody, "Asset assignment disabled", 403)
        check(asset(db, sid, key).quantity == 1 and not old.get("holder"), "Return or separate the asset first")
        check(not get(db, sid, "asset.activity", key).get("ticket"), "Complete maintenance first")
    else:
        check(old.get("holder"), "No assignment to return")
    event = write(db, context, "asset.custody", key, cmd.version, holder=cmd.holder,
                  notes=cmd.notes, day=str(school_today(db, sid)))
    db.commit()
    return event


@router.put("/assets/{key}/retire")
def retire(key: UUID, cmd: Note, db: Session = Depends(get_db),
           context: SchoolContext = Depends(require_school_roles(*LEADS))):
    start(db, context, cmd)
    sid = context.school_id
    row = get(db, sid, "asset.basis", key)
    check(row and not row.get("retired"), "No active valuation")
    event = write(db, context, "asset.basis", key, cmd.version, retired=True,
                  notes=cmd.notes, day=str(school_today(db, sid)))
    db.commit()
    return event


@router.get("/labels/{kind}/{key}")
def label(kind: Literal["asset", "book"], key: UUID, db: Session = Depends(get_db),
          context: SchoolContext = Depends(require_school_roles(*LIBRARY, *STORES))):
    sid = context.school_id
    fmt = ops.policy(db, sid).labels
    check(fmt != "off" and allowed(context, LIBRARY if kind == "book" else STORES),
          "Labels unavailable", 403)
    model = LibraryBook if kind == "book" else InventoryAsset
    row = db.query(model).filter_by(school_id=sid, id=key).first()
    check(row, "Record not found", 404)
    value = kind[0].upper()+key.hex
    pdf = BytesIO()
    paper = Canvas(pdf, pagesize=(360, 162))
    name = row.title if kind == "book" else row.name
    paper.setFont("Helvetica-Bold", 11)
    paper.drawCentredString(180, 141, name[:44])
    dimensions = dict(width=105, height=105) if fmt == "QR" else dict(width=338, height=72)
    barcode = createBarcodeDrawing(fmt, value=value, **dimensions)
    barcode.drawOn(paper, (360-barcode.width)/2, 28)
    paper.setFont("Courier", 10)
    paper.drawCentredString(180, 12, value)
    paper.save()
    return Response(pdf.getvalue(), media_type="application/pdf",
                    headers={"Cache-Control":"private, no-store",
                             "Content-Disposition":f'attachment; filename="{value}.pdf"'})


def overview(db, ctx, rules, desk, learners):
    sid = ctx.school_id
    today = school_today(db, sid)
    data = dict(today=today, reports=rules.reports and module_enabled(db, sid, "reports"), labels=rules.labels)
    if "loans" in desk or "routes" in desk:
        data["learners"] = learners
    if "loans" in desk:
        data["books"] = [dict(id=b.id, title=b.title, isbn=b.isbn, available=b.copies_available,
                              total=b.copies_total) for b in db.query(LibraryBook).filter_by(
                              school_id=sid).order_by(LibraryBook.title)]
        data["holds"] = queue(db, sid)
        data["hold_days"] = rules.hold_days
    if "routes" in desk:
        data["trips"] = rules.trips
        data["registers"] = list(ops.latest(db, sid, "transport.trip").values())
        roster = {}
        for r in db.query(TransportAssignment).filter_by(school_id=sid, is_active=True):
            roster.setdefault(str(r.route_id), []).append(r.student_id)
        data["roster"] = roster
    if "assets" in desk:
        data.update(preventive=rules.preventive, custody=rules.custody,
                    schedules=ops.latest(db, sid, "asset.schedule"),
                    holders=ops.latest(db, sid, "asset.custody"))
        if allowed(ctx, BUYERS):
            data.update(currency=db.get(School, sid).currency, purchasing=rules.purchasing,
                        vendors=[dict(id=v.id, name=v.name) for v in db.query(Supplier).filter_by(
                            school_id=sid, status="active").order_by(Supplier.name)],
                        orders=list(ops.latest(db, sid, "supply.order").values()))
            for row in data["orders"]:
                row["approve"] = allowed(ctx, LEADS) and (not (rules.separate_approval or row["separate"])
                                 or row["requester"] != str(ctx.user_id))
                del row["requester"]
        if allowed(ctx, LEADS):
            data.update(depreciation=rules.depreciation, valuations={
                k: r if r.get("retired") else values(r, today)
                for k, r in ops.latest(db, sid, "asset.basis").items()})
    return data
