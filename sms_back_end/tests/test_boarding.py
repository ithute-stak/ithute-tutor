from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi import HTTPException, Response
from sqlalchemy import text

from database.multi_tenant_school_management.models import (
    User, SchoolMembership, Person, Student, StudentEnrollment, FeeInvoice,
)
from database.multi_tenant_school_management.models.academic_core import AcademicYear, AcademicTerm
from routes import boarding as board
from test_school_postgres import workspace, select_school
from utils.school_context import SchoolContext


def setup_stays(db, ctx, today):
    sid = ctx.school_id
    dates = dict(start_date=today,end_date=today+timedelta(days=29))
    year = AcademicYear(school_id=sid,name="Year",**dates)
    db.add(year)
    db.flush()
    term = AcademicTerm(school_id=sid,academic_year_id=year.id,name="First",**dates)
    db.add(term)
    ids = [uuid4(),uuid4()]
    for uid in ids:
        db.add(User(id=uid,school_id=sid,username=str(uid),email=f"{uid}@example.org",role="student"))
        db.flush()
        db.add(SchoolMembership(school_id=sid,user_id=uid,role="student"))
        db.flush()
        db.add(Person(id=uid,first_name="Boarding",last_name="Learner",gender="female",
                      date_of_birth=date(2013,1,1),nationality="Mosotho"))
        db.add(Student(id=uid,admission_number=uuid4().hex[:10]))
        db.flush()
        db.add(StudentEnrollment(school_id=sid,student_id=uid,start_date=today,academic_year_id=year.id))
    db.commit()
    saved = board.configure(board.Policy(school_id=sid,enabled=True,proration="per_night",rent="1000.00"),db,ctx)
    room = board.save_room(board.Room(school_id=sid,hostel="West",room="Suite",beds=["A","B","C"],holds=["C"]),db,ctx)
    data = board.dashboard(Response(),db,ctx)
    assert data["summary"]["available"]==2
    cmd = board.Reservation(school_id=sid,room=room.id,room_revision=room.revision,bed="A",
        policy_revision=saved.revision,student=ids[0],term=term.id,arrival=today,
        departure=today+timedelta(days=7),currency=data["currency"])
    return cmd,ids,room,saved


def test_checkout_rejects_changed_billing_before_releasing_bed(workspace, monkeypatch):
    db, user, (_, school), _ = workspace
    ctx = select_school(db, user, school)
    sid = ctx.school_id
    today = date(2027, 1, 1)
    monkeypatch.setattr(board, "school_today", lambda *_: today)
    cmd, _, _, original = setup_stays(db, ctx, today)
    key = board.reserve(cmd, db, ctx)["id"]
    board.change(key, board.Action(school_id=sid, action="check_in"), db, ctx)
    today += timedelta(days=1)
    changed = board.configure(original.model_copy(update={"billing": "checkout"}), db, ctx)
    monkeypatch.setattr(board, "issue_rent", lambda *_: pytest.fail("Unexpected billing attempt"))

    def depart(revision):
        action = board.Action(school_id=sid, action="check_out", policy_revision=revision)
        board.change(key, action, db, ctx)

    def rejected(revision):
        with pytest.raises(HTTPException, match="Boarding settings changed") as refusal:
            depart(revision)
        assert refusal.value.status_code == 409
        db.rollback()
        data = board.dashboard(Response(), db, ctx)
        assert data["stays"][0]["status"] == "in_house" and data["summary"]["occupied"] == 1
        assert db.scalar(text("SELECT count(*) FROM boarding_nights WHERE school_id=:sid AND stay=:key"),
                         {"sid": sid, "key": key}) == 7
        assert not db.scalar(text("""SELECT count(*) FROM tutor_access_log
            WHERE school_id=:sid AND action='boarding.check_out'"""), {"sid": sid})
        assert not db.query(FeeInvoice).filter_by(school_id=sid).count()

    rejected(original.revision)
    rejected(None)  # A pre-update tab never confirmed automatic invoicing.
    current = board.configure(changed.model_copy(update={"billing": "estimate"}), db, ctx)
    rejected(original.revision)  # Restoring an old value does not restore its revision.
    depart(current.revision)
    assert board.dashboard(Response(), db, ctx)["stays"][0]["status"] == "departed"
    assert db.scalar(text("""SELECT count(*) FROM tutor_access_log
        WHERE school_id=:sid AND action='boarding.check_out'"""), {"sid": sid}) == 1


def test_boarding_configuration_checks_current_actor_without_saving_identity(workspace, monkeypatch):
    db, user, (_, school), _ = workspace
    ctx = select_school(db, user, school)
    today = date(2027, 1, 1)
    monkeypatch.setattr(board, "school_today", lambda *_: today)
    _, _, room, policy = setup_stays(db, ctx, today)
    sid = ctx.school_id
    stale = uuid4()
    for command, save in ((policy, board.configure), (room, board.save_room)):
        command.expected_actor = stale
        with pytest.raises(HTTPException, match="Account changed") as denied:
            save(command, db, ctx)
        assert denied.value.status_code == 403
        command.expected_actor = ctx.user_id
        updated = save(command, db, ctx)
        assert updated.revision == command.revision + 1
        assert "expected_actor" not in updated.model_dump()
    for table in ("boarding_rooms", "boarding_policy"):
        data = db.scalar(text(f"SELECT data FROM {table} WHERE school_id=:sid"), {"sid": sid})
        assert "expected_actor" not in data
    entries = db.execute(text("""SELECT actor_id, details FROM tutor_access_log
        WHERE school_id=:sid AND action IN ('boarding.room','boarding.policy')"""), {"sid": sid}).all()
    assert len(entries) == 4
    assert all(event.actor_id == ctx.user_id and "expected_actor" not in event.details for event in entries)
    with pytest.raises(HTTPException, match="Account changed"):
        board.post_rent(uuid4(), board.Approval(school_id=sid, revision=policy.revision,
            expected_actor=stale, amount=1, currency="LSL"), db, ctx)
    assert db.query(FeeInvoice).filter_by(school_id=sid).count() == 0


def test_reservation_receipt_is_actor_and_school_scoped(workspace, monkeypatch):
    db, user, (other, school), _ = workspace
    ctx = select_school(db, user, school)
    today = date(2027, 1, 1)
    monkeypatch.setattr(board, "school_today", lambda *_: today)
    cmd, _, _, _ = setup_stays(db, ctx, today)
    ref = uuid4()
    cmd.reservation_ref = ref
    cmd.expected_actor = uuid4()
    with pytest.raises(HTTPException, match="Account changed") as mismatch:
        board.reserve(cmd, db, ctx)
    assert mismatch.value.status_code == 403
    assert board.dashboard(Response(), db, ctx, ref)["confirmed_stay"] is None
    assert not board.dashboard(Response(), db, ctx)["stays"]
    cmd.expected_actor = ctx.user_id
    key = board.reserve(cmd, db, ctx)["id"]
    response = Response()
    assert str(board.dashboard(response, db, ctx, ref)["confirmed_stay"]) == str(key)
    assert response.headers["X-Tutor-User-Id"] == str(ctx.user_id)
    assert response.headers["Cache-Control"] == "private, no-store"
    assert "confirmed_stay" not in board.dashboard(Response(), db, ctx)
    assert board.dashboard(Response(), db, ctx, uuid4())["confirmed_stay"] is None
    reviewer = SchoolContext(ctx.school_id, "school_admin", uuid4())
    assert board.dashboard(Response(), db, reviewer, ref)["confirmed_stay"] is None
    assert board.reservation_receipt(db, SchoolContext(other.id, "school_admin", ctx.user_id), ref) is None
    cancel = board.Action(school_id=ctx.school_id, action="cancel", expected_actor=ctx.user_id)
    with pytest.raises(HTTPException, match="Account changed"):
        board.change(key, cancel, db, reviewer)
    board.change(key, cancel, db, ctx)
    # The bed is free again, but this request has already been committed.
    with pytest.raises(HTTPException, match="already processed"):
        board.reserve(cmd, db, ctx)
    assert db.scalar(text("""SELECT count(*) FROM tutor_access_log
        WHERE school_id=:sid AND action='boarding.reserve'"""), {"sid": ctx.school_id}) == 1
    assert board.dashboard(Response(), db, ctx, ref)["stays"][0]["status"] == "cancelled"


def test_boarding_lifecycle(workspace,monkeypatch):
    db,user,(a,b),_ = workspace
    ctx = select_school(db,user,b)
    today = date(2027,1,1)
    monkeypatch.setattr(board,"school_today",lambda *_:today)
    assert not board.dashboard(Response(),db,ctx)["policy"].enabled
    with pytest.raises(HTTPException,match="School changed"):
        board.configure(board.Policy(school_id=a.id,enabled=True),db,ctx)
    cmd,ids,room,policy = setup_stays(db,ctx,today)
    assert not board.policy(db,a.id).enabled and not board.inventory(db,a.id)
    with pytest.raises(HTTPException,match="disabled"):
        board.dashboard(Response(),db,SchoolContext(b.id,"hostel_master",user.id))
    with pytest.raises(HTTPException,match="unavailable"):
        board.reserve(cmd.model_copy(update=dict(bed="C")),db,ctx)
    with pytest.raises(HTTPException,match="night"):
        board.reserve(cmd.model_copy(update=dict(departure=today)),db,ctx)
    first = board.reserve(cmd,db,ctx)
    assert first["estimate"]=="233.33"
    for changes in [dict(student=ids[1]),dict(bed="B")]:
        with pytest.raises(HTTPException,match="already"):
            board.reserve(cmd.model_copy(update=changes),db,ctx)
    with pytest.raises(HTTPException,match="held"):
        board.save_room(room.model_copy(update=dict(holds=["A"])),db,ctx)
    with pytest.raises(HTTPException,match="open stays"):
        board.configure(policy.model_copy(update=dict(enabled=False)),db,ctx)
    def change(action):
        return board.change(first["id"],board.Action(school_id=b.id,action=action),db,ctx)
    with pytest.raises(HTTPException,match="before checking out"):
        change("check_out")
    change("check_in")
    with pytest.raises(HTTPException,match="cancelled"):
        change("cancel")
    assert board.dashboard(Response(),db,ctx)["summary"]["occupied"]==1
    updated = board.configure(policy.model_copy(update=dict(proration="full_term",rent=Decimal("900.00"))),db,ctx)
    today += timedelta(days=3)
    change("check_out")
    view = board.dashboard(Response(),db,ctx)
    assert view["stays"][0]["estimate"]=="100.00" and view["summary"]["available"]==2
    cmd.arrival,cmd.policy_revision=today,updated.revision
    second = board.reserve(cmd,db,ctx)
    assert second["estimate"]=="900.00"
    board.change(second["id"],board.Action(school_id=b.id,action="cancel"),db,ctx)
    assert db.scalar(text("SELECT count(*) FROM boarding_nights WHERE school_id=:sid"),dict(sid=b.id))==3
    assert not db.query(FeeInvoice).filter_by(school_id=b.id).count()


@pytest.mark.parametrize("mode,nights", [("checkout", 3), ("checkout", 9), ("manual", 3), ("checkout", 0)])
def test_rent(workspace, monkeypatch, mode, nights):
    db, user, (a, b), _ = workspace
    ctx = select_school(db, user, b)
    today = date(2027, 1, 1)
    monkeypatch.setattr(board, "school_today", lambda *_: today)
    cmd, ids, room, rules = setup_stays(db, ctx, today)
    rules = board.configure(rules.model_copy(update=dict(billing=mode, due_days=5, allow_bursar=True)), db, ctx)
    cmd.policy_revision = rules.revision
    key = board.reserve(cmd, db, ctx)["id"]
    board.change(key, board.Action(school_id=b.id, action="check_in"), db, ctx)
    today += timedelta(days=nights)
    board.change(key, board.Action(school_id=b.id, action="check_out", policy_revision=rules.revision), db, ctx)
    def report():
        return board.dashboard(Response(), db, ctx)["stays"][0]["rent"]
    rows = db.query(FeeInvoice).filter_by(school_id=b.id)
    assert rows.count() == int(mode == "checkout" and nights == 3)
    if not nights:
        assert report()["amount"] == "0.00"
        return
    approval = board.Approval(school_id=b.id, revision=rules.revision, amount=100*nights//3, currency=cmd.currency)
    with pytest.raises(HTTPException, match="disabled"):
        board.post_rent(key, approval, db, SchoolContext(b.id, "bursar", user.id))
    with pytest.raises(HTTPException, match="School changed"):
        board.post_rent(key, approval.model_copy(update=dict(school_id=a.id)), db, ctx)
    if nights > 7:
        assert "Overstay" in report()["issue"]
        assert board.post_rent(key, approval, db, ctx)["error"]
        approval.approve_overstay = True
    result = board.post_rent(key, approval, db, ctx)
    assert result == board.post_rent(key, approval, db, ctx)
    item = rows.one()
    assert item.id == result["invoice"] and item.amount_due == approval.amount
    assert item.due_date == today+timedelta(days=5) and not report()["issue"]
    item.amount_paid = 20
    item.balance -= 20
    db.flush()
    assert "mismatch" in report()["issue"]
    payment = board.FeePayment(school_id=b.id, student_id=ids[0], amount_paid=20, payment_number=uuid4().hex[:15])
    db.add(payment)
    db.flush()
    db.add(board.FeePaymentAllocation(payment_id=payment.id, invoice_id=item.id, amount_allocated=20))
    db.flush()
    assert not report()["issue"] and report()["paid"] == "20.00"


def test_rent_retry_and_term_limit(workspace, monkeypatch):
    db, user, (_, b), _ = workspace
    ctx = select_school(db, user, b)
    today = date(2027, 1, 1)
    monkeypatch.setattr(board, "school_today", lambda *_: today)
    cmd, _, _, rules = setup_stays(db, ctx, today)
    rules = board.configure(rules.model_copy(update=dict(billing="checkout", proration="full_term",
        allow_bursar=True, allow_bursar_post=True)), db, ctx)
    cmd.policy_revision = rules.revision
    def stay():
        nonlocal today
        cmd.arrival = today
        key = board.reserve(cmd, db, ctx)["id"]
        board.change(key, board.Action(school_id=b.id, action="check_in"), db, ctx)
        today += timedelta(days=1)
        board.change(key, board.Action(school_id=b.id, action="check_out", policy_revision=rules.revision), db, ctx)
        return key
    with monkeypatch.context() as m:
        def fail(*args, **kwargs):
            raise board.IntegrityError("test", {}, None)
        m.setattr(board, "fee_action", fail)
        first = stay()
    data = board.dashboard(Response(), db, ctx)
    assert data["summary"]["available"] == 2 and data["stays"][0]["rent"]["issue"]
    approval = board.Approval(school_id=b.id, revision=rules.revision, amount=1000, currency=cmd.currency)
    assert board.post_rent(first, approval, db, SchoolContext(b.id, "bursar", user.id))["invoice"]
    stay()
    assert "already invoiced" in board.dashboard(Response(), db, ctx)["stays"][0]["rent"]["issue"]
    assert db.query(FeeInvoice).filter_by(school_id=b.id).count() == 1

    # Boarding must not consume the tuition invoice slot for the same year.
    from database.multi_tenant_school_management.models import Grade, SchoolFeeConfiguration, FeePlan
    from routes.finance_management.service.create_fee_payment import issue
    grade = Grade(name=uuid4().hex)
    config = SchoolFeeConfiguration(school_id=b.id, year_start=date(2027,1,1),
        year_end=date(2027,12,31), fee_structure="QUARTERLY")
    db.add_all([grade, config])
    db.flush()
    db.add(FeePlan(feeConfig_id=config.id, grade_id=grade.id, name="Tuition",
        first_quarter=100, second_quarter=100, third_quarter=100, fourth_quarter=100))
    db.commit()
    db.refresh(config)
    assert issue(db, cmd.student, config, grade.id) == 4
    db.flush()
    assert issue(db, cmd.student, config, grade.id) == 0


def test_occupancy_scopes_handover_and_early_checkout(workspace, monkeypatch):
    db, user, (other, school), _ = workspace
    ctx = select_school(db, user, school)
    sid = school.id
    today = date(2027, 1, 1)
    monkeypatch.setattr(board, "school_today", lambda *_: today)
    assert "occupancy" not in board.dashboard(Response(), db, ctx)
    cmd, ids, room, policy = setup_stays(db, ctx, today)
    policy = board.configure(policy.model_copy(update={"allow_wardens": True}), db, ctx)
    cmd.policy_revision = policy.revision
    board.save_room(board.Room(school_id=sid, campus="Annex", hostel="East",
                               room="Suite", beds=["A"], holds=["A"]), db, ctx)
    board.save_room(board.Room(school_id=sid, hostel="West", room="Closed",
                               beds=["A"], active=False), db, ctx)
    warden = SchoolContext(sid, "hostel_master", uuid4())
    assert board.dashboard(Response(), db, warden)["occupancy"] == []
    with pytest.raises(HTTPException, match="Room unavailable"):
        board.reserve(cmd, db, warden)
    with pytest.raises(HTTPException, match="disabled"):
        board.dashboard(Response(), db, SchoolContext(sid, "bursar", user.id))

    def current():
        rows = board.dashboard(Response(), db, ctx)["occupancy"]
        assert len(rows) == 2
        for row in rows:
            assert row["beds"] == sum(row[k] for k in ("occupied", "reserved", "held", "available"))
            assert not {"student", "name", "rent", "warden"}.intersection(row)
        assert next(r for r in rows if r["campus"] == "Annex")["held"] == 1
        return next(r for r in rows if r["id"] == room.id)

    first = board.reserve(cmd, db, ctx)["id"]
    assert current()["reserved"] == 1
    second = board.reserve(cmd.model_copy(update=dict(
        arrival=cmd.departure, departure=cmd.departure + timedelta(days=3), student=ids[1]
    )), db, ctx)["id"]

    def act(key, action):
        board.change(key, board.Action(school_id=sid, action=action), db, ctx)

    act(first, "check_in")
    assert current()["conflicts"] == 0
    today = cmd.departure
    row = current()
    assert (row["occupied"], row["conflicts"], row["reserved"], row["available"]) == (1, 1, 0, 1)
    with pytest.raises(HTTPException, match="previous occupant"):
        act(second, "check_in")
    act(first, "check_out")
    row = current()
    assert (row["occupied"], row["conflicts"], row["reserved"]) == (0, 0, 1)
    act(second, "check_in")
    act(second, "check_out")
    assert current()["available"] == 2
    assert not db.query(FeeInvoice).filter_by(school_id=sid).count()


def test_warden_occupancy_and_stays_follow_room_assignment(workspace, monkeypatch):
    db, user, (_, school), _ = workspace
    admin = select_school(db, user, school)
    sid = school.id
    today = date(2027, 1, 1)
    monkeypatch.setattr(board, "school_today", lambda *_: today)
    cmd, students, room, policy = setup_stays(db, admin, today)
    warden = SchoolContext(sid, "hostel_master", uuid4())
    uid = warden.user_id
    db.add(User(id=uid, school_id=sid, username=str(uid), email=f"{uid}@example.invalid", role=warden.role))
    db.flush()
    db.add(SchoolMembership(school_id=sid, user_id=uid, role=warden.role, is_active=True))
    db.commit()
    cmd.policy_revision = board.configure(policy.model_copy(update={"allow_wardens": True}), db, admin).revision
    assigned = board.save_room(room.model_copy(update={"warden": uid}), db, admin)
    cmd.room_revision = assigned.revision
    other = board.save_room(board.Room(school_id=sid, hostel="East", room="Suite", beds=["A"]), db, admin)
    hidden = board.reserve(cmd.model_copy(update={
        "room": other.id, "room_revision": other.revision, "student": students[1]
    }), db, admin)["id"]
    cmd.reservation_ref = uuid4()
    visible = board.reserve(cmd, db, warden)["id"]
    assert board.dashboard(Response(), db, warden, cmd.reservation_ref)["confirmed_stay"] == visible
    arrival = board.Action(school_id=sid, action="check_in")
    with pytest.raises(HTTPException, match="Stay unavailable") as denied:
        board.change(hidden, arrival, db, warden)
    assert denied.value.status_code == 404
    db.rollback()
    board.change(visible, arrival, db, warden)
    response = Response()
    assert board.boarding_access(response, db, warden) == {
        "school_id": str(sid), "enabled": True, "can_bill": False, "assigned_rooms": [str(assigned.id)]
    }
    assert response.headers["Cache-Control"] == "private, no-store"
    assert response.headers["X-Tutor-User-Id"] == str(uid)
    view = board.dashboard(Response(), db, warden)
    assert not view["finance"] and not view["manage"] and not view["can_bill"]
    assert [r.id for r in view["rooms"]] == [assigned.id]
    assert [s["id"] for s in view["stays"]] == [visible]
    assert [row["id"] for row in view["occupancy"]] == [assigned.id]
    assert view["occupancy"][0]["occupied"] == 1
    assert view["summary"]["reserved"] == 0
    assert board.dashboard(Response(), db, admin)["summary"]["reserved"] == 1

    # Revoking the assignment removes the report and access to the outstanding stay.
    board.save_room(assigned.model_copy(update={"warden": None}), db, admin)
    assert board.boarding_access(Response(), db, warden)["assigned_rooms"] == []
    revoked = board.dashboard(Response(), db, warden, cmd.reservation_ref)
    assert revoked["confirmed_stay"] is None
    assert revoked["rooms"] == revoked["stays"] == revoked["occupancy"] == revoked["students"] == []
    with pytest.raises(HTTPException, match="Stay unavailable"):
        board.change(visible, board.Action(school_id=sid, action="check_out"), db, warden)
    db.rollback()
    assert board.dashboard(Response(), db, admin)["summary"]["occupied"] == 1
    board.configure(policy.model_copy(update={"revision": cmd.policy_revision, "allow_wardens": False}), db, admin)
    with pytest.raises(HTTPException) as denied:
        board.boarding_access(Response(), db, warden)
    assert denied.value.status_code == 403


def test_arrival_rechecks_remaining_nights_after_school_date_changes(workspace, monkeypatch):
    db, user, (_, school), _ = workspace
    ctx = select_school(db, user, school)
    sid = school.id
    today = date(2027, 1, 1)
    monkeypatch.setattr(board, "school_today", lambda *_: today)
    cmd, _, _, _ = setup_stays(db, ctx, today)
    key = board.reserve(cmd, db, ctx)["id"]
    arrival = board.Action(school_id=sid, action="check_in")
    enrollment = db.query(StudentEnrollment).filter_by(school_id=sid, student_id=cmd.student).one()
    term = db.get(AcademicTerm, cmd.term)
    last_night = cmd.departure - timedelta(days=1)

    def denied():
        db.commit()
        with pytest.raises(HTTPException, match="term and active enrolment") as error:
            board.change(key, arrival, db, ctx)
        assert error.value.status_code == 409
        db.rollback()
        assert board.dashboard(Response(), db, ctx)["stays"][0]["status"] == "reserved"
        assert db.scalar(text("SELECT count(*) FROM boarding_nights WHERE school_id=:sid AND stay=:key"),
                         {"sid": sid, "key": key}) == 7
        assert not db.scalar(text("""SELECT count(*) FROM tutor_access_log
            WHERE school_id=:sid AND action='boarding.check_in'"""), {"sid": sid})

    enrollment.start_date = today + timedelta(days=1)
    denied()
    today += timedelta(days=1)
    enrollment.end_date = last_night - timedelta(days=1)
    denied()
    enrollment.end_date = last_night
    term.end_date = last_night - timedelta(days=1)
    denied()
    # A delayed arrival may still use the remaining nights up to both inclusive ends.
    term.end_date = last_night
    db.commit()
    board.change(key, arrival, db, ctx)
    stay = board.dashboard(Response(), db, ctx)["stays"][0]
    assert stay["status"] == "in_house" and stay["checked_in"] == today
