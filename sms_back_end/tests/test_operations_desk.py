from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi import HTTPException, Response

from routes import school_operations as app, operations_policy as ops
from test_boarding import setup_stays
from test_school_postgres import workspace, select_school


def test_school_desk(workspace, monkeypatch):
    db, user, (a, b), _ = workspace
    ctx = select_school(db, user, b)
    today = date(2027, 1, 1)
    monkeypatch.setattr("routes.boarding.school_today", lambda *_: today)
    _, ids, _, _ = setup_stays(db, ctx, today)
    route = app.add_route(app.RouteCreate(name="West"), db, ctx)
    seat = route.id
    sid = ctx.school_id
    def save(**values):
        return app.configure(ops.Policy(school_id=sid, **values), db, ctx)

    with pytest.raises(HTTPException, match="active routes"):
        save(seats={uuid4(): 1})
    save(seats={seat: 1}, loan_days=7, loan_limit=1, renewals=1, block_overdue=True)
    with pytest.raises(HTTPException, match="Settings changed"):
        save()
    for i in range(2):
        assignment = app.TransportAssign(route_id=seat, student_id=ids[i])
        if i == 0:
            first = app.assign_transport(assignment, db, ctx).id
        else:
            with pytest.raises(HTTPException, match="No seats"):
                app.assign_transport(assignment, db, ctx)
    app.remove_passenger(first, db, ctx)
    app.assign_transport(assignment, db, ctx)
    book = app.add_book(app.BookCreate(title="Travel", copies_total=2), db, ctx)
    due = datetime.now(timezone.utc) + timedelta(days=2)
    def borrow(when):
        return app.borrow_book(app.LoanCreate(book_id=book.id, student_id=ids[0], due_at=when), db, ctx)

    with pytest.raises(HTTPException, match="within"):
        borrow(due + timedelta(days=8))
    loan = borrow(due)
    with pytest.raises(HTTPException, match="borrowing limit"):
        borrow(due)
    ext = ops.Extension(school_id=sid, due_at=due+timedelta(days=1))
    app.renew(loan.id, ext, db, ctx)
    with pytest.raises(HTTPException, match="No renewals"):
        app.renew(loan.id, ext, db, ctx)
    desk = app.desk(Response(), db, replace(ctx, role="librarian"))
    assert desk["loans"][0]["remaining"] == 0 and desk["policy"] is None
    assert not {"routes", "assets", "history"}.intersection(desk)
    save(revision=1, block_overdue=True)
    loan.due_at = due-timedelta(days=3)
    db.commit()
    with pytest.raises(HTTPException, match="overdue"):
        borrow(due)


def test_asset_lifecycle(workspace):
    db, user, (a, b), _ = workspace
    ctx = select_school(db, user, b)
    sid = ctx.school_id
    item = app.add_asset(app.AssetCreate(asset_code="P1", name="Printer"), db, ctx).id
    def act(version, expected, kind, **kw):
        return app.activity(item, ops.Activity(school_id=sid, version=version,
            expected=expected, kind=kind, reason="Lab", **kw), db, ctx)

    with pytest.raises(HTTPException, match="disabled"):
        act(0, 1, "receive", units=2)
    app.configure(ops.Policy(school_id=sid, reorder=1, stock=True, transfers=True, maintenance=True), db, ctx)
    act(0, 1, "receive", units=2)
    with pytest.raises(HTTPException, match="changed"):
        act(0, 1, "receive", units=2)
    with pytest.raises(HTTPException, match="available stock"):
        act(1, 3, "issue", units=4)
    act(1, 3, "issue", units=2)
    act(2, 1, "transfer", destination="Hall")
    act(3, 1, "repair", due=date(2027, 2, 1))
    with pytest.raises(HTTPException, match="maintenance"):
        act(4, 1, "issue", units=1)
    with pytest.raises(HTTPException, match="maintenance"):
        app.count_asset(item, app.StockCount(expected=1, quantity=0, reason="Test count"), db, ctx)
    data = app.desk(Response(), db, ctx)
    assert data["assets"][0]["low"] and data["assets"][0]["location"] == "Hall"
    assert len(data["history"]) == 4
    app.configure(ops.Policy(school_id=sid, revision=1), db, ctx)
    assert act(4, 1, "complete")["ticket"] is None
    from database.session import SessionLocal, bind_school, bind_actor
    other = replace(ctx, school_id=a.id)
    conn = db.get_bind()
    db.close()
    with SessionLocal(bind=conn, join_transaction_mode="create_savepoint") as second:
        bind_actor(second, other.user_id)
        bind_school(second, other.school_id)
        assert not ops.latest(second, other.school_id, "asset.activity")
        assert ops.policy(second, other.school_id).revision == 0
        with pytest.raises(HTTPException, match="School changed"):
            app.configure(ops.Policy(school_id=sid), second, other)
        with pytest.raises(HTTPException, match="Asset not found"):
            app.activity(item, ops.Activity(school_id=other.school_id, version=5,
                expected=1, kind="complete", reason="Test"), second, other)
