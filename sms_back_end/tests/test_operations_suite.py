from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException, Response
from database.multi_tenant_school_management.models import User, School
from routes import administration, operations_suite as s, school_operations as desk, operations_policy as ops
from test_school_postgres import workspace, select_school
from test_boarding import setup_stays


@pytest.fixture
def site(workspace, monkeypatch):
    db, user, (a, b), _ = workspace
    ctx = select_school(db, user, b)
    sid = ctx.school_id
    today = date(2027, 1, 1)
    monkeypatch.setattr("routes.boarding.school_today", lambda *_: today)
    monkeypatch.setattr(s, "school_today", lambda *_: today)
    _, ids, _, _ = setup_stays(db, ctx, today)
    rules = desk.configure(ops.Policy(school_id=sid, stock=True, labels="QR", trips=["Bus A"],
        hold_days=2, hold_limit=1, renewals=1, purchasing=True, preventive=True,
        depreciation=True, custody=True, reports=True), db, ctx)
    key = desk.add_asset(desk.AssetCreate(asset_code="A", name="Scanner"), db, ctx).id
    return db, ctx, ids, key, rules


def test_holds_labels_and_register(site, monkeypatch):
    db, ctx, ids, key, rules = site
    sid = ctx.school_id
    book = desk.add_book(desk.BookCreate(title="Science"), db, ctx).id
    cmd = s.Hold(school_id=sid, learner=ids[0], book=book)
    with pytest.raises(HTTPException, match="School changed"):
        s.reserve(cmd.model_copy(update=dict(school_id=uuid4())), db, ctx)
    hold = s.reserve(cmd, db, ctx)
    with pytest.raises(HTTPException, match="Already reserved"):
        s.reserve(cmd, db, ctx)
    def checkout(i):
        return desk.borrow_book(desk.LoanCreate(book_id=book, student_id=ids[i],
            due_at=datetime.now(timezone.utc)+timedelta(days=1)), db, ctx)
    with pytest.raises(HTTPException, match="reserved"):
        checkout(1)
    checkout(0)
    assert not s.waiting(db, sid, book)
    second = s.reserve(s.Hold(school_id=sid, learner=ids[1], book=book), db, ctx)
    s.cancel(UUID(second["item"]), s.Revision(school_id=sid, version=1), db, ctx)
    s.reserve(s.Hold(school_id=sid, learner=ids[1], book=book), db, ctx)
    monkeypatch.setattr(s, "school_today", lambda *_:date(2027,1,3))
    assert not s.waiting(db, sid, book)
    assert s.label("book", book, db, ctx).body.startswith(b"%PDF")
    with pytest.raises(HTTPException, match="unavailable"):
        s.label("asset", key, db, replace(ctx, role="librarian"))
    desk.configure(rules.model_copy(update={"labels":"Code128"}), db, ctx)
    assert s.label("asset", key, db, ctx).body.startswith(b"%PDF")
    route = desk.add_route(desk.RouteCreate(name="East"), db, ctx).id
    assignment = desk.assign_transport(desk.TransportAssign(route_id=route, student_id=ids[0]), db, ctx).id
    register = s.Register(school_id=sid, route=route, trip="Bus A", day=date(2027,1,3),
                          version=0, marks={ids[0]:"aboard"})
    with pytest.raises(HTTPException, match="passenger"):
        s.register(register.model_copy(update={"marks":{ids[1]:"absent"}}), db, ctx)
    s.register(register, db, ctx)
    with pytest.raises(HTTPException, match="changed"):
        s.register(register, db, ctx)
    desk.remove_passenger(assignment, db, ctx)
    s.register(register.model_copy(update={"marks":{ids[0]:"excused"},"version":1}), db, ctx)
    data = desk.desk(Response(), db, replace(ctx, role="transport_manager"))["suite"]
    assert data["registers"][0]["marks"][str(ids[0])] == "excused"
    assert "orders" not in data and "books" not in data


def test_delivery_is_atomic(site):
    db, ctx, _, key, rules = site
    sid = ctx.school_id
    currency = db.get(School, sid).currency
    vendor = s.supplier(s.Vendor(school_id=sid, name="Tools"), db, ctx)["id"]
    order = s.order(s.Order(school_id=sid, supplier=vendor, asset=key, reference="ONE",
                    units=4, price="2.50", tax=1, currency=currency), db, ctx)
    assert Decimal(order["amount"]) == 11
    po = UUID(order["item"])
    def move(status, version, actor=ctx):
        return s.advance(po, s.Decision(school_id=sid, status=status, version=version), db, actor)
    with pytest.raises(HTTPException, match="different approver"):
        move("approved", 1)
    with pytest.raises(HTTPException, match="service desk"):
        administration.update_purchase_order(po, administration.PurchaseOrderStatus(status="received"), db, ctx)
    uid = uuid4()
    db.add(User(id=uid, school_id=sid, username=str(uid), email=f"{uid}@example.org", role="principal"))
    db.flush()
    move("approved", 1, replace(ctx, user_id=uid, role="principal"))
    move("ordered", 2)
    saved = desk.configure(rules.model_copy(update={"stock":False}), db, ctx)
    with pytest.raises(HTTPException, match="disabled"):
        move("received", 3)
    assert s.asset(db, sid, key).quantity == 1
    desk.configure(saved.model_copy(update={"stock":True}), db, ctx)
    move("received", 3)
    with pytest.raises(HTTPException, match="Refresh"):
        move("received", 3)
    assert s.asset(db, sid, key).quantity == 5
    assert desk.desk(Response(), db, ctx)["suite"]["orders"][0]["status"] == "received"


def test_maintenance_and_value(site):
    db, ctx, _, key, rules = site
    sid = ctx.school_id
    s.assign(key, s.Custody(school_id=sid, holder="Library", notes="Loan", version=0), db, ctx)
    with pytest.raises(HTTPException, match="Return"):
        ops.check_units(db, sid, key, 0)
    s.assign(key, s.Custody(school_id=sid, holder=None, notes="Returned", version=1), db, ctx)
    row = s.basis(key, s.Basis(school_id=sid, version=0, acquired=date(2026,1,31), cost="130",
        residual="10", months=12, currency=db.get(School,sid).currency), db, ctx)
    assert s.values(row,date(2026,2,28))["carrying"] == "120.00"
    assert s.values(row,date(2029,3,1))["carrying"] == "10.00"
    with pytest.raises(HTTPException, match="valuation"):
        ops.check_units(db, sid, key, 3)
    s.schedule(key, s.Schedule(school_id=sid, version=0, due=date(2027,1,1), work="Inspect", days=30), db, ctx)
    note = s.Note(school_id=sid, version=1, notes="Checked")
    assert s.service(key, "complete", note, db, ctx)["due"] == "2027-01-31"
    with pytest.raises(HTTPException, match="changed"):
        s.service(key, "complete", note, db, ctx)
    s.retire(key, note, db, ctx)
    with pytest.raises(HTTPException, match="schedule"):
        ops.check_units(db, sid, key, 0)
    s.service(key, "retire", note.model_copy(update={"version":2}), db, ctx)
    ops.check_units(db, sid, key, 0)
    data = desk.desk(Response(), db, replace(ctx, role="store_keeper"))["suite"]
    assert "valuations" not in data and "orders" not in data


def test_school_rules_and_permissions(site, workspace):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from database.session import get_db
    from utils.school_context import get_school_context
    from routes.school_services import Subscription, subscribe

    db, ctx, ids, key, rules = site
    _, user, (other, school), _ = workspace
    app = FastAPI()
    app.include_router(desk.router)
    app.dependency_overrides[get_db] = lambda: db
    actor = replace(ctx, role="teacher")
    app.dependency_overrides[get_school_context] = lambda: actor
    client = TestClient(app)
    assert client.get("/operations/controls").status_code == 403
    actor = replace(ctx, role="librarian")
    assert client.get(f"/operations/suite/labels/asset/{key}").status_code == 403
    assert client.post("/operations/suite/suppliers", json={
        "school_id": str(ctx.school_id), "name": "Example"}).status_code == 403
    actor = ctx
    assert client.put("/operations/controls", json={
        **rules.model_dump(mode="json"), "trips": ["East", "east"]}).status_code == 422
    assert client.post("/operations/suite/suppliers", json={
        "school_id": str(other.id), "name": "Example"}).status_code == 409
    subscribe(school.id, Subscription(package="Custom", modules={"operations"},
              version=0, expires=None, reason="test package"), db, user)
    assert not client.get("/operations/controls").json()["suite"]["reports"]
    desk.configure(ops.Policy(school_id=ctx.school_id, revision=rules.revision), db, ctx)
    assert client.get(f"/operations/suite/labels/asset/{key}").status_code == 403
    assert client.post("/operations/suite/holds", json={"school_id":str(ctx.school_id),
        "book":str(uuid4()), "learner":str(ids[0])}).status_code == 403
    assert client.put(f"/operations/suite/assets/{key}/schedule", json={
        "school_id":str(ctx.school_id), "work":"Check", "due":"2027-01-01",
        "version":0, "days":30}).status_code == 403
