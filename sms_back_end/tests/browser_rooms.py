"""Loopback-only browser test. No main app lifespan, workers or external auth."""
import os
import sys
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from sqlalchemy.engine import make_url


def admin_scope(db, name):
    from sqlalchemy import text
    from database.session import bind_actor, bind_school

    actor = db.execute(text("SELECT user_id FROM tutor_local_accounts WHERE email=:email"),
                       {"email": f"{name}@example.org"}).scalar_one()
    bind_actor(db, actor)
    sid = db.execute(text("SELECT school_id FROM school_memberships WHERE user_id=:uid"),
                     {"uid": actor}).scalar_one()
    bind_school(db, sid)
    return actor, sid


def seed_register(name):
    from datetime import date
    from secrets import token_urlsafe
    from uuid import uuid4
    from sqlalchemy import text
    from database.session import SessionLocal
    from database.multi_tenant_school_management.models import (
        Class, Grade, Person, SchoolClass, SchoolMembership, Student, StudentEnrollment, User,
    )
    from database.multi_tenant_school_management.models.academic_core import AcademicTerm, AcademicYear
    from utils.auth.local_school import activate, digest

    address = f"learner-{name}@example.org"
    invite = token_urlsafe(32)
    with SessionLocal() as db:
        _, sid = admin_scope(db, name)
        dates = dict(start_date=date(2025, 2, 1), end_date=date(2025, 2, 28))
        year = AcademicYear(school_id=sid, name="Fixture year", **dates)
        grade = Grade(name=f"Grade {name}")
        db.add_all([year, grade])
        db.flush()
        room = Class(name="A", grade_id=grade.id)
        db.add_all([room, AcademicTerm(school_id=sid, academic_year_id=year.id, name="First", **dates)])
        db.flush()
        db.add(SchoolClass(school_id=sid, class_id=room.id, capacity=25))
        for first in ("Avery", "Blake", "Casey"):
            uid = uuid4()
            db.add(User(id=uid, username=f"{first}-{name}", school_id=sid, role="student",
                        channel="local_school", email=f"{uid}@example.org"))
            db.flush()
            db.add(SchoolMembership(school_id=sid, user_id=uid, role="student"))
            db.flush()
            db.add(Person(id=uid, first_name=first, last_name=name, gender="female",
                          date_of_birth=date(2014, 1, 1), nationality="Mosotho"))
            db.add(Student(id=uid, class_id=room.id, admission_number=f"{name}-{first}"))
            db.flush()
            db.add(StudentEnrollment(school_id=sid, student_id=uid, class_id=room.id,
                                     academic_year_id=year.id, start_date=year.start_date))
            if first == "Blake":
                db.execute(text("""INSERT INTO tutor_local_accounts
                    (user_id,email,invite_digest,invite_expires)
                    VALUES (:uid,:email,:digest,now()+interval '1 hour')"""),
                    dict(uid=uid, email=address, digest=digest(invite)))
        db.commit()
    with SessionLocal() as db:
        activate(db, address, invite, os.environ["BROWSER_PASSWORD"])


def check_records():
    from sqlalchemy import text
    from database.session import SessionLocal

    for name in ("north", "south"):
        with SessionLocal() as db:
            actor, sid = admin_scope(db, name)
            saved = db.execute(text("""
                SELECT id, purpose FROM room_bookings WHERE school_id=:sid ORDER BY starts
            """), {"sid": sid}).all()
            audited = db.execute(text("""
                SELECT actor_id, details->>'id' FROM tutor_access_log
                WHERE school_id=:sid AND action='booking.save'
            """), {"sid": sid}).all()
            assert len(saved) == len(audited) == 3
            assert [row.purpose for row in saved[:2]] == [name + " lesson", "Lab practical"]
            assert saved[2].purpose in ("Race A", "Race B")
            assert set(audited) == {(actor, str(row.id)) for row in saved}
            print("PASS booking audit", name, "three saved bookings and one matching event per booking")
            from database.multi_tenant_school_management.models import StudentAttendance
            marks = db.query(StudentAttendance).filter_by(school_id=sid).all()
            assert len(marks) == 3 and {str(m.attendance_date) for m in marks} == {"2025-02-03"}
            assert sorted(m.status for m in marks) == ["absent", "absent", "late"]
            events = db.execute(text("""SELECT action,actor_id FROM tutor_access_log
                WHERE school_id=:sid AND action IN ('attendance.record','learner_leave.approved',
                'learner_leave.cancelled','learner_leave.request')"""), {"sid": sid}).all()
            assert sorted(event.action for event in events) == [
                "attendance.record", "learner_leave.approved", "learner_leave.cancelled", "learner_leave.request"
            ]
            assert all((event.actor_id == actor) == (event.action != "learner_leave.request") for event in events)
            print("PASS attendance audit", name, "original marks restored, no fabricated marks, distinct actors")


def main():
    url = make_url(os.environ["DATABASE_URL"])
    if (os.getenv("GITHUB_ACTIONS") != "true" or url.host != "127.0.0.1"
            or url.port != 55432 or url.database != "tutor_browser_test"
            or url.username != "browser_runtime" or url.query):
        raise RuntimeError("Requires the disposable browser service and restricted login")

    from database.session import SessionLocal, engine
    from database.multi_tenant_school_management.schemas.school import SchoolCreate
    from routes import auth, learner_leave, register, rooms, school
    from scripts.provision_local_school import provision
    from utils.auth.local_school import activate

    if engine.url != url:
        raise RuntimeError("Unexpected database configuration")
    if sys.argv[1:] == ["--verify"]:
        check_records()
        return

    for name in ("north", "south"):
        email = f"{name}@example.org"
        with SessionLocal() as db:
            invite = provision(db, email, SchoolCreate(name=f"Fixture {name}", category="primary_school"))
        with SessionLocal() as db:
            activate(db, email, invite, os.environ["BROWSER_PASSWORD"])

        seed_register(name)

    # Only serve the local login, workspace and tested school endpoints. Use the actual
    # router paths under a mount so module-level school checks see /rooms.
    api = FastAPI(openapi_url=None)
    allowed = {"/auth/school/login", "/auth/me", "/auth/logout",
               "/schools/mine", "/schools/workspace", "/schools/"}
    for router in (auth.router, school.router):
        api.router.routes.extend(route for route in router.routes if route.path in allowed and
                                 (route.path != "/schools/" or "GET" in route.methods))
    api.include_router(rooms.router)
    api.include_router(register.router)
    api.include_router(learner_leave.router)
    app = FastAPI(openapi_url=None)
    app.mount("/api", api)

    @app.get("/ready")
    def ready():
        return {"ready": True}

    tmp = Path(os.environ["RUNNER_TEMP"])
    uvicorn.run(app, host="127.0.0.1", port=3218, ssl_keyfile=str(tmp / "room.key"),
                ssl_certfile=str(tmp / "room.crt"))


if __name__ == "__main__":
    main()
