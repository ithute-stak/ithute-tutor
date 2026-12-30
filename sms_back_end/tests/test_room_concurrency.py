"""Real competing transactions in the disposable, migrated Tutor test DB."""
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from queue import Queue
from time import monotonic, sleep
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from database.multi_tenant_school_management.models import School
from routes import rooms
from utils.school_context import SchoolContext


@pytest.fixture
def reservation_store():
    url = os.getenv("TUTOR_TEST_DATABASE_URL")
    if not url:
        pytest.skip("requires disposable Tutor PostgreSQL database")
    engine = create_engine(url, pool_size=2, max_overflow=0, pool_timeout=5,
                           connect_args={"connect_timeout": 5})
    schema = "booking_" + uuid4().hex
    # Both writers need committed fixtures. Keep all writes outside public.
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql("SET LOCAL statement_timeout = '10s'")
            conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
            for table in ("schools", "school_rooms", "room_bookings", "tutor_access_log"):
                conn.exec_driver_sql(
                    f"CREATE TABLE {schema}.{table} (LIKE public.{table} INCLUDING ALL)"
                )
        try:
            yield engine, schema
        finally:
            with engine.begin() as conn:
                conn.exec_driver_sql("SET LOCAL statement_timeout = '10s'")
                conn.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
    finally:
        engine.dispose()


def scope(conn, schema):
    conn.exec_driver_sql("SET LOCAL statement_timeout = '10s'")
    conn.exec_driver_sql(f"SET LOCAL search_path TO {schema}, public")
    assert conn.scalar(text("SELECT current_schema()")) == schema


def race_for_reservation(engine, schema, first, second, message, *, expected_status=409):
    backend = Queue()

    def compete():
        with engine.begin() as conn:
            scope(conn, schema)
            backend.put(conn.scalar(text("SELECT pg_backend_pid()")))
            with Session(bind=conn, join_transaction_mode="create_savepoint") as db:
                second(db)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with engine.begin() as owner:
            scope(owner, schema)
            with Session(bind=owner, join_transaction_mode="create_savepoint") as db:
                winner = first(db)
            # The handler released its savepoint. Keep its outer transaction open
            # until PostgreSQL confirms the other backend is actually waiting.
            rival = pool.submit(compete)
            pid = backend.get(timeout=6)
            deadline = monotonic() + 5
            waiting = text("SELECT pg_backend_pid() = ANY(pg_blocking_pids(:pid))")
            while not owner.scalar(waiting, {"pid": pid}):
                if rival.done():
                    rival.result()
                    pytest.fail("overlapping booking was accepted before commit")
                if monotonic() >= deadline:
                    pytest.fail("second writer never waited for the first")
                sleep(0.02)
        with pytest.raises(HTTPException, match=message) as rejected:
            rival.result(timeout=12)
        assert rejected.value.status_code == expected_status
    return winner


@pytest.mark.parametrize("operation", ["booking", "correction", "lesson", "daily", "move", "capacity", "assignment", "leave_settings"])
def test_role_change_while_waiting_for_school_lock(reservation_store, operation):
    from routes import lesson_register, register
    from database.multi_tenant_school_management.models import SchoolMembership, User
    from routes.workspace_access import AccessAction, change_access

    engine, schema = reservation_store
    sid = uuid4()
    owner = SchoolContext(sid, "school_admin", uuid4(), uuid4())
    previous = SchoolContext(sid, "school_admin", uuid4(), uuid4())
    with engine.begin() as conn:
        scope(conn, schema)
        for table in ("users", "school_memberships"):
            conn.exec_driver_sql(f"CREATE TABLE {schema}.{table} (LIKE public.{table} INCLUDING ALL)")
        with Session(bind=conn, join_transaction_mode="create_savepoint") as db:
            db.add(School(id=sid, name=schema, category="primary_school"))
            db.flush()
            for actor in (owner, previous):
                db.add(User(id=actor.user_id, username=str(actor.user_id), role="school_admin", school_id=sid,
                            channel="local_school", email=f"{actor.user_id}@example.org"))
                db.flush()
                db.add(SchoolMembership(id=actor.membership_id, school_id=sid, user_id=actor.user_id,
                                        role=actor.role, is_active=True))
            db.flush()
            room_id = rooms.save_room(rooms.Room(school_id=sid, name="Studio", revision=0), db, owner)["id"]

    change = AccessAction(role="registrar", active=True, expected_role="school_admin",
                          expected_active=True, reason="Synthetic permission change during " + operation)
    draft = rooms.Booking(school_id=sid, revision=0, room=room_id, day=date(2027, 1, 4),
                          starts="11:00", ends="12:00", size=1, purpose="Stale role")

    def submit(db):
        # Normal authorization still sees the old role before the other
        # transaction commits. Keep this identity-map entry alive across the wait.
        member = db.get(SchoolMembership, previous.membership_id)
        assert member.is_active and member.role == "school_admin"
        if operation == "leave_settings":
            from routes import learner_leave
            rules = learner_leave.Rules(school_id=sid, revision=0, lessons=True)
            return learner_leave.configure(rules, db, previous)
        if operation == "capacity":
            from routes import school_classes
            return school_classes.update_capacity(room_id, 20, db, previous, expected_capacity=25)
        if operation == "assignment":
            from routes import academic_core
            new = academic_core.TeachingAssignmentCreate(academic_year_id=uuid4(), teacher_id=uuid4(),
                                                         class_id=room_id, subject_id=uuid4())
            return academic_core.create_teaching_assignment(new, db, previous, current_year_only=True)
        if operation == "move":
            transfer = register.Move(enrollment=uuid4(), destination=uuid4())
            return register.move(room_id, transfer, db, previous)
        if operation == "daily":
            attendance = register.Roll(day=date(2025, 2, 3), marks={uuid4(): "present"})
            return register.mark(room_id, attendance, db, previous)
        if operation == "correction":
            correction = register.Correction(school_id=sid, day=date(2025, 2, 3), student=uuid4(),
                                             previous="absent", status="late")
            return register.correct(room_id, correction, db, previous)
        if operation == "lesson":
            roll = lesson_register.Roll(school_id=sid, room=room_id, day=date(2025, 2, 4),
                                        original=date(2025, 2, 4), period=uuid4(), assignment=uuid4(),
                                        marks={uuid4(): dict(status="present", revision=0)})
            return lesson_register.save(roll, db, previous)
        rooms.book(draft, db, previous)

    race_for_reservation(engine, schema,
                         lambda db: change_access(previous.membership_id, change, db, owner),
                         submit, "permissions changed", expected_status=403)
    with engine.begin() as conn:
        scope(conn, schema)
        assert conn.scalar(text("SELECT role FROM school_memberships WHERE id=:id"),
                           {"id": previous.membership_id}) == "registrar"
        assert conn.scalar(text("SELECT count(*) FROM room_bookings")) == 0
        assert conn.scalar(text("""SELECT count(*) FROM tutor_access_log
            WHERE action IN ('booking.save', 'attendance.correction', 'attendance.lesson',
                             'attendance.record', 'student.move', 'class.capacity', 'teaching.assign',
                             'learner_leave.configure')""")) == 0
        event = conn.execute(text("SELECT actor_id, subject_id FROM tutor_access_log WHERE action='staff.access'")).one()
        assert tuple(event) == (owner.user_id, previous.user_id)


def test_contending_room_writers_recheck_after_commit(reservation_store):
    engine, schema = reservation_store
    ctx = SchoolContext(uuid4(), "school_admin", uuid4())
    with engine.begin() as conn:
        scope(conn, schema)
        with Session(bind=conn, join_transaction_mode="create_savepoint") as db:
            db.add(School(id=ctx.school_id, name=schema, category="primary_school"))
            db.flush()
            room = rooms.save_room(rooms.Room(
                school_id=ctx.school_id, revision=0, name="Studio", capacity=8
            ), db, ctx)["id"]

    request = rooms.Booking(school_id=ctx.school_id, revision=0, room=room,
                            day=date(2027, 1, 4), starts="09:00", ends="10:00",
                            size=8, purpose="Workshop")

    winner = race_for_reservation(
        engine, schema, lambda db: rooms.book(request, db, ctx)["id"],
        lambda db: rooms.book(request.model_copy(update={"purpose": "Meeting"}), db, ctx),
        "already reserved",
    )

    with engine.begin() as conn:
        scope(conn, schema)
        assert conn.execute(text("SELECT id, purpose FROM room_bookings")).all() == [
            (winner, "Workshop")
        ]
        assert conn.scalar(text(
            "SELECT count(*) FROM tutor_access_log WHERE action = 'booking.save'"
        )) == 1
        with Session(bind=conn, join_transaction_mode="create_savepoint") as db:
            for end in ("09:00", "08:59"):
                invalid = rooms.Booking(**{**request.model_dump(), "ends": end})
                with pytest.raises(HTTPException, match="later end time") as denied:
                    rooms.book(invalid, db, ctx)
                assert denied.value.status_code == 422
            adjacent = rooms.Booking(**{**request.model_dump(), "starts": "10:00", "ends": "11:00"})
            rooms.book(adjacent, db, ctx)
        assert conn.scalar(text("SELECT count(*) FROM room_bookings")) == 2


@pytest.mark.parametrize("conflict", ["bed", "learner", "reference"])
def test_concurrent_boarding_reservations(reservation_store, monkeypatch, conflict):
    from database.multi_tenant_school_management.models import Person, Student, StudentEnrollment
    from database.multi_tenant_school_management.models.academic_core import AcademicYear, AcademicTerm
    from routes import boarding

    engine, schema = reservation_store
    sid = uuid4()
    ctx = SchoolContext(sid, "school_admin", uuid4())
    day = date(2027, 1, 4)
    end = date(2027, 1, 31)
    monkeypatch.setattr(boarding, "school_today", lambda *_: day)
    ids = [uuid4(), uuid4()]
    with engine.begin() as conn:
        scope(conn, schema)
        # Separate tables keep both sessions on synthetic data. LIKE preserves
        # the real unique indexes on learner-night and room-bed-night.
        tables = [model.__table__.name for model in
                  (Person, Student, StudentEnrollment, AcademicYear, AcademicTerm)]
        for name in tables + ["boarding_policy", "boarding_rooms", "boarding_stays", "boarding_nights"]:
            conn.exec_driver_sql(f'CREATE TABLE {schema}."{name}" (LIKE public."{name}" INCLUDING ALL)')
        with Session(bind=conn, join_transaction_mode="create_savepoint") as db:
            school = School(id=sid, name=schema, category="primary_school")
            year = AcademicYear(school_id=sid, name="Year", start_date=day, end_date=end)
            db.add_all([school, year])
            db.flush()
            term = AcademicTerm(school_id=sid, academic_year_id=year.id, name="Term",
                                start_date=day, end_date=end)
            db.add(term)
            for uid in ids:
                db.add(Person(id=uid, first_name="Example", last_name="Boarder", gender="female",
                              date_of_birth=date(2013, 1, 1), nationality="Mosotho"))
                db.add(Student(id=uid, admission_number=uid.hex[:10]))
                db.add(StudentEnrollment(school_id=sid, student_id=uid, start_date=day,
                                         academic_year_id=year.id))
            db.flush()
            rules = boarding.configure(boarding.Policy(school_id=sid, enabled=True), db, ctx)
            room = boarding.save_room(boarding.Room(school_id=sid, hostel="East", room="One",
                                                     beds=["A", "B"]), db, ctx)
            request = boarding.Reservation(
                school_id=sid, room=room.id, bed="A", student=ids[0], term=term.id,
                arrival=day, departure=date(2027, 1, 7), currency=school.currency,
                policy_revision=rules.revision, room_revision=room.revision,
            )

    # The reference case uses different learners AND beds. Only the shared
    # request reference can prevent a second commit once the school lock clears.
    if conflict == "reference":
        request.reservation_ref = uuid4()
        request.expected_actor = ctx.user_id
    contender = request.model_copy(update=dict(
        student=ids[0] if conflict == "learner" else ids[1],
        bed="A" if conflict == "bed" else "B",
        arrival=date(2027, 1, 6), departure=date(2027, 1, 9),
    ))
    winner = race_for_reservation(
        engine, schema, lambda db: boarding.reserve(request, db, ctx)["id"],
        lambda db: boarding.reserve(contender, db, ctx),
        "already processed" if conflict == "reference" else "already has a reservation",
    )
    with engine.begin() as conn:
        scope(conn, schema)
        assert conn.scalars(text("SELECT id FROM boarding_stays")).all() == [winner]
        assert conn.scalars(text("SELECT stay FROM boarding_nights")).all() == [winner] * 3
        assert conn.scalar(text(
            "SELECT count(*) FROM tutor_access_log WHERE action='boarding.reserve'"
        )) == 1
