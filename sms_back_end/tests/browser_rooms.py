"""Loopback-only browser test. No main app lifespan, workers or external auth."""
import os
import sys
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from sqlalchemy.engine import make_url


def check_bookings():
    from sqlalchemy import text
    from database.session import SessionLocal, bind_actor, bind_school

    for name in ("north", "south"):
        with SessionLocal() as db:
            actor = db.execute(text("SELECT user_id FROM tutor_local_accounts WHERE email=:email"),
                               {"email": f"{name}@example.org"}).scalar_one()
            bind_actor(db, actor)
            sid = db.execute(text("SELECT school_id FROM school_memberships WHERE user_id=:uid"),
                             {"uid": actor}).scalar_one()
            bind_school(db, sid)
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


def main():
    url = make_url(os.environ["DATABASE_URL"])
    if (os.getenv("GITHUB_ACTIONS") != "true" or url.host != "127.0.0.1"
            or url.port != 55432 or url.database != "tutor_browser_test"
            or url.username != "browser_runtime" or url.query):
        raise RuntimeError("Requires the disposable browser service and restricted login")

    from database.session import SessionLocal, engine
    from database.multi_tenant_school_management.schemas.school import SchoolCreate
    from routes import auth, rooms, school
    from scripts.provision_local_school import provision
    from utils.auth.local_school import activate

    if engine.url != url:
        raise RuntimeError("Unexpected database configuration")
    if sys.argv[1:] == ["--verify"]:
        check_bookings()
        return

    for name in ("north", "south"):
        email = f"{name}@example.org"
        with SessionLocal() as db:
            invite = provision(db, email, SchoolCreate(name=f"Fixture {name}", category="primary_school"))
        with SessionLocal() as db:
            activate(db, email, invite, os.environ["BROWSER_PASSWORD"])

    # Only serve the local login, workspace, and room endpoints. Use the actual
    # router paths under a mount so module-level school checks see /rooms.
    api = FastAPI(openapi_url=None)
    allowed = {"/auth/school/login", "/auth/me", "/auth/logout",
               "/schools/mine", "/schools/workspace", "/schools/"}
    for router in (auth.router, school.router):
        api.router.routes.extend(route for route in router.routes if route.path in allowed and
                                 (route.path != "/schools/" or "GET" in route.methods))
    api.include_router(rooms.router)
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
