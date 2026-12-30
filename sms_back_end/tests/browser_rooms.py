"""Loopback-only browser test. No main app lifespan, workers or external auth."""
import os
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from sqlalchemy.engine import make_url


def serve():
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
               "/schools/mine", "/schools/workspace"}
    for router in (auth.router, school.router):
        api.router.routes.extend(route for route in router.routes if route.path in allowed)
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
    serve()
