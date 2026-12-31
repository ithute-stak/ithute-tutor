"""Loopback TLS proxy, disposable identity issuer and real Tutor ASGI middleware.

No startup seed, scheduled workers, remote dependencies or persistent key material.
"""
import json
import os
import ssl
import sys
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from uuid import uuid4

import httpx
import jwt
import uvicorn
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy.engine import make_url

from browser_recovery import RUNTIME, runtime_url

HOST = "127.0.0.1"
ORIGIN = "https://127.0.0.1:3219"
UPSTREAM = "http://127.0.0.1:3220"
ISSUER = "http://127.0.0.1:3221"
PORTS = {3217, 3219, 3220, 3221, 55432}


def loopback(event, args):
    if event == "socket.getaddrinfo" and args[0] != HOST:
        raise RuntimeError("External name lookup prohibited")
    if event == "socket.connect" and (not isinstance(args[1], tuple)
                                      or args[1][:2] not in {(HOST, p) for p in PORTS}):
        raise RuntimeError("Only isolated test endpoints are allowed")


class QuietHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def body(self):
        length = int(self.headers.get("Content-Length", "0"))
        if not 0 <= length <= 16384:
            raise ValueError("Unexpected test request size")
        return self.rfile.read(length)

    def reply(self, status, data):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Identity(QuietHandler):
    def do_GET(self):
        assert self.path == "/.well-known/jwks.json"
        self.server.lookups += 1
        self.reply(200, {"keys": [self.server.public]})

    def do_POST(self):
        data = json.loads(self.body())
        if self.path == "/v1/auth/logout":
            assert data == {"refresh_token": "rotated"}
            self.server.logouts += 1
            return self.reply(200, {})
        assert self.path == "/v1/auth/refresh" and data["client_id"] == "fixture"
        if data["refresh_token"] == "expired":
            return self.reply(401, {})
        assert data["refresh_token"] == "initial"
        if not self.server.available:
            return self.reply(503, {})
        token = jwt.encode({"iss": ISSUER, "aud": "fixture", "sub": str(uuid4()),
                            "token_use": "access", "exp": int(time.time()) + 120},
                           self.server.key, algorithm="RS256", headers={"kid": "fixture"})
        self.reply(200, {"access_token": token, "refresh_token": "rotated"})


class Proxy(QuietHandler):
    def forward(self):
        assert self.path.startswith("/api/")
        # Never copy incoming forwarding headers or use a client-controlled target.
        headers = {k: v for k, v in self.headers.items() if k.lower() in {
            "cookie", "content-type", "origin", "x-school-id", "access-control-request-method",
            "access-control-request-headers", "x-tutor-expected-actor"}}
        headers.update({"Host": "127.0.0.1:3219", "X-Forwarded-Proto": "https",
                        "X-Forwarded-For": self.client_address[0], "Accept-Encoding": "identity"})
        with httpx.Client(trust_env=False, timeout=5) as upstream:
            response = upstream.request(self.command, UPSTREAM + self.path[4:],
                                        headers=headers, content=self.body())
        # Disconnect after the upstream transaction has completed. This switch
        # belongs only to the disposable loopback proxy and is never forwarded.
        if (self.command == "POST" and self.path.endswith("/confirm")
                and self.headers.get("X-Fixture-Drop-Receipt") == "once" and response.status_code == 200):
            self.close_connection = True
            return
        self.send_response(response.status_code)
        for key, value in response.headers.multi_items():
            if key not in {"transfer-encoding", "connection", "content-length", "server", "date"}:
                if key == "location" and value.startswith(ORIGIN + "/"):
                    value = ORIGIN + "/api" + value[len(ORIGIN):]
                self.send_header(key, value)
        self.send_header("Content-Length", str(len(response.content)))
        self.end_headers()
        self.wfile.write(response.content)

    do_GET = do_POST = do_OPTIONS = do_PATCH = do_PUT = forward


@contextmanager
def listening(server):
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield
    finally:
        server.shutdown()
        thread.join(timeout=3)


@contextmanager
def application(runtime):
    from main import app
    from database.session import engine
    from database.config.config import settings

    assert engine.url == make_url(runtime)
    assert settings.auth_jwks_url == ISSUER + "/.well-known/jwks.json"
    assert settings.auth_refresh_url == ISSUER + "/v1/auth/refresh"
    assert settings.auth_logout_url == ISSUER + "/v1/auth/logout"
    assert settings.TUTOR_FRONTEND_URL == ORIGIN
    server = uvicorn.Server(uvicorn.Config(app, host=HOST, port=3220, lifespan="off",
                            proxy_headers=True, forwarded_allow_ips=HOST, access_log=False))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(.05)
        assert server.started
        yield settings
    finally:
        server.should_exit = True
        thread.join(timeout=5)
        assert not thread.is_alive()


def check_denied_workspace(client, expected):
    response = client.get("/api/schools/workspace")
    assert response.status_code == expected
    assert "x-tutor-user-id" not in response.headers
    assert "school" not in response.json()


def check_school(client):
    from browser_rooms import admin_scope
    from database.session import SessionLocal

    with SessionLocal() as db:
        _, south = admin_scope(db, "south")
    # The real redirect must use the proxy scheme and host despite caller-supplied headers.
    redirect = client.get("/api/healthz/", headers={"X-Forwarded-Proto": "http"})
    assert redirect.status_code == 307 and redirect.headers["location"] == ORIGIN + "/api/healthz"
    assert client.get(redirect.headers["location"]).status_code == 200
    check_denied_workspace(client, 401)
    preflight = {"Access-Control-Request-Method": "GET", "Access-Control-Request-Headers": "X-School-ID"}
    allowed = client.options("/api/schools/workspace", headers=preflight)
    assert allowed.status_code == 200 and allowed.headers["access-control-allow-origin"] == ORIGIN
    assert allowed.headers["access-control-allow-credentials"] == "true"
    other = {"Origin": "https://other.invalid"}
    blocked = client.options("/api/schools/workspace", headers={**preflight, **other})
    assert blocked.status_code == 400 and "access-control-allow-origin" not in blocked.headers
    login = client.post("/api/auth/school/login", json={
        "email": "north@example.org", "password": os.environ["BROWSER_PASSWORD"]})
    assert login.status_code == 200 and login.headers["cache-control"] == "no-store"
    [local] = [h.lower() for h in login.headers.get_list("set-cookie")
               if h.startswith("__Host-tutor-school-session=")]
    assert all(flag in local for flag in ("httponly", "secure", "samesite=strict", "path=/"))
    workspace = client.get("/api/schools/workspace")
    assert workspace.status_code == 200 and workspace.json()["school"]["name"] == "Fixture north"
    assert workspace.headers["cache-control"] == "private, no-store"
    assert workspace.headers["x-tutor-user-id"] == client.get("/api/auth/me").json()["id"]
    assert client.get("/api/rooms", headers={"X-School-ID": str(south)}).status_code == 403
    assert client.post("/api/auth/logout", headers=other).status_code == 403
    assert client.get("/api/auth/me").status_code == 200
    # Reuse this authenticated manager for the revocation before logout.
    # All five accounts sign in through the normal rate-limited API.


def check_restored_family(client, trust):
    """The synthetic guardian lost one link before the backup was made."""
    from sqlalchemy import text
    from browser_rooms import admin_scope
    from database.session import SessionLocal

    with SessionLocal() as db:
        _, south = admin_scope(db, "south")

    def snapshot():
        with SessionLocal() as db:
            admin, school = admin_scope(db, "north")
            def identity(name):
                return db.execute(text("SELECT id FROM users WHERE school_id=:sid AND username=:name"),
                                  dict(sid=school, name=name+"-north")).scalar_one()
            parent, removed, retained = map(identity, ("parent", "Avery", "Blake"))
            args = dict(sid=school, parent=parent)
            [row] = db.execute(text("""SELECT id, student, status FROM learner_leave
                WHERE school_id=:sid AND requester=:parent"""), args).all()
            assert row.student == removed and row.status == "withdrawn"
            audit = db.execute(text("""SELECT id, action, details FROM tutor_access_log
                WHERE school_id=:sid AND actor_id=:parent AND action LIKE 'learner_leave.%'
                ORDER BY action"""), args).all()
            assert [(e.action, e.details) for e in audit] == [
                ("learner_leave."+action, {"id":str(row.id)}) for action in ("request", "withdrawn")]
            return admin, school, parent, removed, retained, row.id, [e.id for e in audit]

    original = snapshot()
    admin, school, parent, removed, retained, _, _ = original
    scope = {"X-School-ID":str(school), "X-Tutor-Expected-Actor":str(parent)}
    access = "/api/portal/family/access"
    portal = "/api/portal/me"
    mine = "/api/learner-leave/mine?student="
    assert client.post("/api/auth/school/login", json={
        "email":"parent-north@example.org", "password":os.environ["BROWSER_PASSWORD"]}).status_code == 200
    preflight = {"Access-Control-Request-Method":"GET", "Access-Control-Request-Headers":", ".join(scope)}
    allowed = client.options(access, headers=preflight)
    assert allowed.status_code == 200 and allowed.headers["access-control-allow-origin"] == ORIGIN
    assert {h.lower() for h in scope} <= {
        h.strip().lower() for h in allowed.headers["access-control-allow-headers"].split(",")}
    # A dropped expected-actor header would let the current cookie authorize these stale reads.
    for path in (access, portal, mine+str(retained)):
        for change in ({"X-Tutor-Expected-Actor":str(admin)}, {"X-School-ID":str(south)}):
            denied = client.get(path, headers={**scope, **change})
            assert denied.status_code == 403 and "x-tutor-user-id" not in denied.headers
            assert str(retained) not in denied.text and str(removed) not in denied.text
        allowed = client.get(path, headers=scope)
        assert allowed.status_code == 200 and allowed.headers["x-tutor-user-id"] == str(parent)
        assert allowed.headers["cache-control"] == "private, no-store"
        assert str(removed) not in allowed.text and "Private family test" not in allowed.text
        if path == access:
            rights = allowed.json()
            [placement] = rights.pop("placements")
            assert len(placement) == 64 and str(retained) not in placement
            assert rights == dict(school_id=str(school), active=[str(retained)], scheduled=[])
        elif path == portal:
            assert [c["student_id"] for c in allowed.json()["children"]] == [str(retained)]
            assert allowed.json()["children"][0]["placement"] == placement
        else:
            assert not allowed.json()["enabled"] and allowed.json()["requests"] == []
    assert client.get(mine+str(removed), headers=scope).status_code == 403
    body = dict(school_id=str(school), student=str(removed), category="Trip",
                starts="2025-02-04", ends="2025-02-04")
    denied = client.post("/api/learner-leave/request", headers=scope, json=body)
    assert denied.status_code == 403 and denied.json()["detail"] == "Select a linked learner."
    with httpx.Client(base_url=ORIGIN, headers={"Origin":ORIGIN}, trust_env=False,
                      verify=trust, timeout=7) as learner:
        signed = learner.post("/api/auth/school/login", json={
            "email":"learner-north@example.org", "password":os.environ["BROWSER_PASSWORD"]})
        assert signed.status_code == 200
        term_id = check_report_receipt(client, scope, school, admin, parent, retained, removed, south, trust, learner)
        own = {**scope,"X-Tutor-Expected-Actor":str(retained)}
        assert learner.post("/api/auth/logout").status_code == 200
        assert learner.get(f"/api/academic/report-cards/{retained}/pdf",
                           params={"term_id":str(term_id)}, headers=own).status_code == 401
    assert client.post("/api/auth/logout").status_code == 200
    for path in (access, portal, mine+str(retained)):
        expired = client.get(path, headers=scope)
        assert expired.status_code == 401 and "x-tutor-user-id" not in expired.headers
    assert snapshot() == original
    print("PASS restored family through TLS, stale actor and foreign scope refused, unlink retained, no duplicate leave or audit")


def wait_for_school_lock(db, pending):
    from sqlalchemy import text

    deadline = time.monotonic()+3
    while not db.scalar(text("""SELECT EXISTS(
            SELECT 1 FROM pg_locks WHERE NOT granted AND pid<>pg_backend_pid()
            AND locktype IN ('transactionid','tuple')
            AND pg_backend_pid()=ANY(pg_blocking_pids(pid)))""")):
        assert not pending.done(), "Request returned before release"
        assert time.monotonic() < deadline, "School lock wait not observed"
        time.sleep(.02)


def check_report_receipt(client, scope, school, admin, parent, child, former, south, trust, learner):
    """Use an inert PDF fixture only on the disposable restored copy. No mail or worker."""
    from datetime import timedelta
    from hashlib import sha256
    from sqlalchemy import text
    from browser_rooms import admin_scope
    from database.session import SessionLocal
    from database.multi_tenant_school_management.models.academic_core import AcademicTerm
    from routes import report_review as review
    from utils.school_context import SchoolContext

    ctx = SchoolContext(school_id=school, role="school_admin", user_id=admin)
    with SessionLocal() as db:
        assert admin_scope(db, "north") == (admin, school)
        term = db.query(AcademicTerm).filter_by(school_id=school, name="First").one().id
        previous = review.get_style(db, ctx)
        assert not previous.reviewed and not previous.automatic
        saved = review.save_style(previous.model_copy(update={"reviewed":True}), db, ctx)
    data = b"%PDF-1.4\n% Synthetic report receipt only\n%%EOF"
    with SessionLocal() as db:
        admin_scope(db, "north")
        review.lock_school(db, school)
        assert not review.get_style(db, ctx).automatic
        stamp = review.save_pdf(db, ctx, child, term, data, sha256(data).hexdigest())
        db.commit()

    def activity():
        with SessionLocal() as db:
            admin_scope(db, "north")
            return db.execute(text("""SELECT student_id, published_at, opened_at, downloaded_at, confirmed_at
                FROM tutor_report_activity WHERE guardian_id=:parent AND school_id=:school"""),
                dict(parent=parent, school=school)).all()

    def probe(expected, headers=scope, publication=None, student=child):
        path = f"/api/academic/report-cards/{student}"
        version = dict(publication=(publication or stamp).isoformat())
        for inline in (True, False):
            response = client.get(path+"/pdf", headers=headers, params=dict(**version,term_id=str(term),inline=inline))
            assert response.status_code == expected, ("report read", response.status_code, expected)
            if expected == 200:
                assert response.content == data and response.headers["x-tutor-user-id"] == str(parent)
                assert response.headers["cache-control"] == "private, no-store"
                assert response.headers["content-disposition"].startswith("inline" if inline else "attachment")
            else:
                assert data not in response.content
        receipt = client.post(f"{path}/{term}/confirm", headers=headers, json=version)
        assert receipt.status_code == expected, ("report receipt", receipt.status_code, expected)
        if expected == 200:
            assert receipt.json() == {"confirmed":True}

    assert not activity()
    probe(403, headers={**scope,"X-Tutor-Expected-Actor":str(admin)})
    probe(403, headers={**scope,"X-School-ID":str(south)})
    probe(403, student=former)
    probe(409, publication=stamp-timedelta(seconds=1))
    assert not activity()

    # Replace the copy while a real request waits for the school row.
    # Prove contention rather than relying on sleeps or client ordering.
    from concurrent.futures import ThreadPoolExecutor
    path = f"/api/academic/report-cards/{child}"
    with ThreadPoolExecutor(max_workers=1) as pool:
        for operation in ("confirm", "open", "download", "learner"):
            old = stamp
            with SessionLocal() as db:
                admin_scope(db, "north")
                db.execute(text("SET LOCAL statement_timeout='4s'"))
                review.lock_school(db, school)
                if operation == "confirm":
                    pending = pool.submit(client.post, f"{path}/{term}/confirm", headers=scope,
                                          json=dict(publication=old.isoformat()))
                elif operation == "learner":
                    pending = pool.submit(learner.get, path+"/pdf",
                                          headers={**scope, "X-Tutor-Expected-Actor":str(child)},
                                          params=dict(term_id=str(term), publication=old.isoformat()))
                else:
                    pending = pool.submit(client.get, path+"/pdf", headers=scope,
                                          params=dict(term_id=str(term), publication=old.isoformat(),
                                                      inline=operation == "open"))
                wait_for_school_lock(db, pending)
                data = data.replace(b"%%EOF", b"% "+operation.encode("ascii")+b" replacement\n%%EOF")
                stamp = review.save_pdf(db, ctx, child, term, data, sha256(data).hexdigest())
                assert stamp > old
                db.commit()
            denied = pending.result(timeout=6)
            assert denied.status_code == 409 and denied.json()["detail"].startswith("Report changed")
            assert not activity()
    with SessionLocal() as db:
        admin_scope(db, "north")
        versions = db.execute(text("""SELECT actor_id,details->>'version' FROM tutor_access_log
            WHERE school_id=:school AND action='reports.publish'
              AND details->>'student'=:student AND details->>'term'=:term"""),
            dict(school=school,student=str(child),term=str(term))).all()
        assert len(versions) == 5 and {v.actor_id for v in versions} == {admin}
        assert len({v[1] for v in versions}) == 5
    print("PASS report replacement under lock, three guardian and one learner TLS waiters rejected, five publication audits")
    check_other_guardian(client, trust, scope, school, child, former, term, stamp, south, learner)
    assert not activity()
    probe(200)
    [first] = activity()
    assert first.student_id == child and first.published_at == stamp
    assert first.opened_at and first.downloaded_at and first.confirmed_at
    probe(200)
    assert activity() == [first]
    with SessionLocal() as db:
        admin_scope(db, "north")
        review.save_style(previous.model_copy(update={"revision":saved.revision}), db, ctx)
    probe(409)
    hidden = client.get("/api/portal/me", headers=scope)
    assert hidden.status_code == 200 and not hidden.json()["children"][0]["reports"]
    assert client.get(path+f"/{term}/receipt", params={"publication":stamp.isoformat()},
                      headers=scope).status_code == 409
    assert activity() == [first]
    own = {**scope,"X-Tutor-Expected-Actor":str(child)}
    hidden = learner.get("/api/portal/me", headers=own)
    assert hidden.status_code == 200 and not hidden.json()["reports"]
    assert learner.get(path+"/pdf", headers=own,
                       params=dict(term_id=str(term), publication=stamp.isoformat())).status_code == 409
    print("PASS report through TLS, stale account, school, link, publication and disabled review refused, one receipt")
    return term


def check_invoice_access(client, scope, other, mine, school, child, former, south):
    """Render one synthetic invoice on the disposable restore. No checkout or payments."""
    from sqlalchemy import text
    from browser_rooms import admin_scope
    from database.multi_tenant_school_management.models import FeeInvoice, School, StudentEnrollment
    from database.multi_tenant_school_management.models.academic_core import AcademicYear
    from database.session import SessionLocal
    from routes.finance_management import batches, family_invoices as invoices
    from utils.school_context import SchoolContext

    with SessionLocal() as db:
        admin, sid = admin_scope(db, "north")
        assert sid == school
        ctx = SchoolContext(school_id=school, role="school_admin", user_id=admin)
        original = invoices.policy(db, school)
        assert not original.enabled
        place = db.query(StudentEnrollment).filter_by(
            school_id=school, student_id=child, status="active", is_current=True).one()
        year = db.get(AcademicYear, place.academic_year_id)
        start = year.start_date.isoformat()
        plan = dict(state="assigned", name="Synthetic PDF", student=str(child), year=str(year.id),
                    summary=dict(currency=db.get(School, school).currency,
                                 schedule=[dict(due=start, amount="10.00")]))
        assignment = batches.log(db, ctx, "plan", plan, placement=place.id)
        [issued] = batches.issue(db, school, dict(plan=plan, student=str(child), version=str(assignment)),
                                 dict(year=year.name, start=start, end=year.end_date.isoformat()))
        invoice = issued.id
        db.commit()

    path = f"/api/portal/family/{child}/invoices/{invoice}.pdf"

    def unavailable():
        for browser, headers in ((client, scope), (other, mine)):
            denied = browser.get(path, headers=headers)
            assert denied.status_code == 404 and not denied.content.startswith(b"%PDF-")

    unavailable()
    with SessionLocal() as db:
        admin_scope(db, "north")
        enabled = invoices.configure(original.model_copy(update={"enabled":True}), db, ctx)
    for browser, headers in ((client, scope), (other, mine)):
        doc = browser.get(path, headers=headers)
        assert doc.status_code == 200 and doc.content.startswith(b"%PDF-")
        assert doc.headers["content-type"] == "application/pdf"
        assert doc.headers["cache-control"] == "private, no-store"
        assert doc.headers["x-tutor-user-id"] == headers["X-Tutor-Expected-Actor"]
        assert doc.headers["content-disposition"] == f'attachment; filename="fee-invoice-{invoice}.pdf"'
        assert browser.get(path.replace(str(child), str(former)), headers=headers).status_code == 403
    for headers in (scope, {**mine,"X-School-ID":str(south)}):
        assert other.get(path, headers=headers).status_code == 403
    # Hold the same lock as a school changing its policy. Prove that a
    # racing request waits, then observes the withdrawal and returns no PDF.
    from concurrent.futures import ThreadPoolExecutor
    from routes.workspace_access import lock_admins
    with ThreadPoolExecutor(max_workers=1) as pool:
        with SessionLocal() as db:
            admin_scope(db, "north")
            db.execute(text("SET LOCAL statement_timeout='4s'"))
            lock_admins(db, school)
            pending = pool.submit(other.get, path, headers=mine)
            wait_for_school_lock(db, pending)
            disabled = invoices.configure(original.model_copy(update={"version":enabled.version}), db, ctx)
        denied = pending.result(timeout=6)
        assert denied.status_code == 404 and not denied.content.startswith(b"%PDF-")
    unavailable()
    with SessionLocal() as db:
        admin_scope(db, "north")
        assert not invoices.policy(db, school).enabled
        row = db.get(FeeInvoice, invoice)
        assert (row.status, row.amount_due, row.amount_paid, row.balance) == ("unpaid", 10, 0, 10)
        changes = db.execute(text("""SELECT actor_id, details->>'id' FROM tutor_access_log
            WHERE school_id=:sid AND action='fees.family_pdf'
              AND details->>'id' IN (:on_id,:off_id)"""),
            dict(sid=school, on_id=str(enabled.version), off_id=str(disabled.version))).all()
        assert len(changes) == 2
        assert set(changes) == {(admin,str(enabled.version)), (admin,str(disabled.version))}
    print("PASS synthetic invoice through TLS, opt-in and withdrawal audited, racing download refused, both guardians, unchanged amounts")


@contextmanager
def ended_placement(child, school):
    """Temporary fixture change in the isolated restore. No school action is simulated as an audit."""
    from sqlalchemy import text
    from database.session import SessionLocal
    from database.multi_tenant_school_management.models import StudentEnrollment
    from browser_rooms import admin_scope
    from routes.workspace_access import lock_admins

    def placement(db):
        assert admin_scope(db, "north")[1] == school
        db.execute(text("SET LOCAL statement_timeout='3s'"))
        lock_admins(db, school)
        return db.query(StudentEnrollment).filter_by(school_id=school, student_id=child).one()

    with SessionLocal() as db:
        row = placement(db)
        assert row.is_current and row.status == "active"
        original = row.id, row.class_id, row.academic_year_id, row.start_date, row.end_date
        row.is_current, row.status, row.end_date = False, "completed", row.start_date
        db.commit()
    try:
        yield
    finally:
        with SessionLocal() as db:
            row = placement(db)
            assert not row.is_current and row.status == "completed"
            assert (row.id, row.class_id, row.academic_year_id, row.start_date) == original[:4]
            assert row.end_date == row.start_date
            row.is_current, row.status, row.end_date = True, "active", original[4]
            db.commit()


def check_browser_switch(client, other, learner, scope, mine, child, term):
    """Only the disposable TLS check can supply these short-lived local sessions."""
    import socket
    import subprocess
    from uuid import UUID

    root = Path(__file__).resolve().parents[2] / "sms-frontend"
    env = {name:os.environ[name] for name in ("PATH","HOME","RUNNER_TEMP")}
    env.update(NODE_PATH=str(Path(env["RUNNER_TEMP"])/"browser"/"node_modules"),
               NEXT_TELEMETRY_DISABLED="1", NEXT_PUBLIC_TUTOR_API_URL="/api")
    key = "__Host-tutor-school-session"
    # Only a private pipe carries the test cookies, never arguments, logs or disk.
    data = dict(before=client.cookies[key], after=other.cookies[key], learner=learner.cookies[key],
                first=scope["X-Tutor-Expected-Actor"], second=mine["X-Tutor-Expected-Actor"],
                child=str(child), term=str(term))
    with subprocess.Popen(["node","node_modules/next/dist/bin/next","start","-H",HOST,"-p","3217"],
                          cwd=root, env=env, stdout=subprocess.DEVNULL) as web:
        try:
            with httpx.Client(trust_env=False, timeout=2) as local:
                for _ in range(40):
                    assert web.poll() is None
                    try:
                        if local.get("http://127.0.0.1:3217/apply").status_code == 200:
                            break
                    except httpx.ConnectError:
                        pass
                    time.sleep(.1)
                else:
                    raise AssertionError("Local Next build unavailable")
            # Anonymous local socket only. The browser signals when its offline
            # cover is visible. Never expose a fixture control route to the app.
            control, signal = socket.socketpair()
            with control, signal:
                control.settimeout(20)
                data["syncFd"] = signal.fileno()
                with subprocess.Popen(["node","tests/isolated-browser.cjs","--guardian"], cwd=root,
                                      env=env, stdin=subprocess.PIPE, pass_fds=(signal.fileno(),)) as test:
                    signal.close()
                    deadline = time.monotonic() + 32
                    try:
                        test.stdin.write(json.dumps(data).encode())
                        test.stdin.close()
                        assert control.recv(1) == b"?"
                        with ended_placement(child, UUID(scope["X-School-ID"])):
                            # Neither a valid cookie nor the saved publication
                            # authorizes the old report after a withdrawal.
                            path = f"/api/academic/report-cards/{child}/pdf"
                            own = {**scope, "X-Tutor-Expected-Actor":str(child)}
                            space = learner.get("/api/schools/workspace", headers=own)
                            assert space.status_code == 200 and space.json()["role"] == "student"
                            assert space.json()["learner_placements"] == []
                            assert space.headers["x-tutor-user-id"] == str(child)
                            access = client.get("/api/portal/family/access", headers=scope)
                            assert access.status_code == 200 and access.json()["active"] == []
                            assert access.json()["placements"] == []
                            for session, headers in ((learner, own), (client, scope)):
                                denied = session.get(path, params={"term_id":str(term)}, headers=headers)
                                assert denied.status_code == 403 and b"%PDF-" not in denied.content
                            control.sendall(b"!")
                            assert test.wait(timeout=max(.1, deadline-time.monotonic())) == 0
                    finally:
                        if test.poll() is None:
                            test.kill()
                            test.wait(timeout=2)
            restored = learner.get("/api/portal/me", headers=own)
            assert restored.status_code == 200 and restored.json()["reports"][0]["id"] == str(term)
            print("PASS restored learner placement, both report reads denied while inactive, history retained")
        finally:
            web.terminate()
            try:
                web.wait(timeout=3)
            except subprocess.TimeoutExpired:
                web.kill()


def check_queued_unlink(browser, headers, school, uid, sibling, retained):
    """A real reviewer removes one disposable link while a family read waits."""
    from concurrent.futures import ThreadPoolExecutor
    from sqlalchemy import text
    from browser_rooms import admin_scope
    from database.session import SessionLocal
    from database.multi_tenant_school_management.models import ParentStudent, SchoolMembership
    from routes.families import unlink
    from routes.workspace_access import lock_admins
    from utils.school_context import SchoolContext

    statement = f"/api/portal/family/{sibling}/statement.pdf"
    access = "/api/portal/family/access"
    portal = "/api/portal/me"
    with ThreadPoolExecutor(max_workers=1) as pool:
        leave = f"/api/learner-leave/mine?student={sibling}"
        for count, path in enumerate((statement, access, portal, leave), 1):
            with SessionLocal() as db:
                assert admin_scope(db, "north")[1] == school
                link = uuid4()
                db.add(ParentStudent(id=link, school_id=school, parent_id=uid, student_id=sibling))
                db.commit()
            allowed = browser.get(statement, headers=headers)
            assert allowed.status_code == 200 and allowed.content.startswith(b"%PDF-")
            assert set(browser.get(access, headers=headers).json()["active"]) == {str(sibling), str(retained)}
            if path == leave:
                assert browser.get(leave, headers=headers).status_code == 200
            with SessionLocal() as db:
                reviewer, sid = admin_scope(db, "north-reviewer")
                assert sid == school
                member = db.query(SchoolMembership).filter_by(
                    user_id=reviewer, school_id=sid, role="school_admin", is_active=True).one()
                ctx = SchoolContext(school_id=sid, user_id=reviewer, role=member.role, membership_id=member.id)
                db.execute(text("SET LOCAL statement_timeout='4s'"))
                lock_admins(db, school)
                pending = pool.submit(browser.get, path, headers=headers)
                wait_for_school_lock(db, pending)
                assert unlink(link, db, ctx) == {"removed":True}
            result = pending.result(timeout=6)
            if path in (statement, leave):
                assert result.status_code == 403 and b"%PDF-" not in result.content
                if path == leave:
                    assert "requests" not in result.json() and str(sibling) not in result.text
                    assert browser.get(leave, headers=headers).status_code == 403
                    kept_leave = browser.get(f"/api/learner-leave/mine?student={retained}", headers=headers)
                    assert kept_leave.status_code == 200 and kept_leave.json()["requests"] == []
                assert "x-tutor-user-id" not in result.headers
            else:
                assert result.status_code == 200 and str(sibling) not in result.text
                assert result.headers["cache-control"] == "private, no-store"
                assert result.headers["x-tutor-user-id"] == str(uid)
                body = result.json()
                if path == access:
                    assert body["active"] == [str(retained)] and body["scheduled"] == []
                else:
                    assert [row["student_id"] for row in body["children"]] == [str(retained)]
            assert browser.get(statement, headers=headers).status_code == 403
            kept = browser.get(f"/api/portal/family/{retained}/statement.pdf", headers=headers)
            assert kept.status_code == 200 and kept.content.startswith(b"%PDF-")
            with SessionLocal() as db:
                admin_scope(db, "north")
                events = db.execute(text("""SELECT actor_id, details->>'learner' FROM tutor_access_log
                    WHERE school_id=:school AND subject_id=:uid AND action='family.remove'"""),
                    dict(school=school, uid=uid)).all()
                assert len(events) == count and set(events) == {(reviewer, str(sibling))}
    print("PASS queued statement, family access, portal and leave history through TLS, sibling preserved, four reviewer audits")


def check_other_guardian(client, trust, scope, school, child, former, term, stamp, south, learner):
    """Two real local sessions for one learner, only one missing receipt reply."""
    from datetime import timedelta
    from secrets import token_urlsafe
    from sqlalchemy import text
    from browser_rooms import admin_scope
    from database.multi_tenant_school_management.models import Parent, ParentStudent, SchoolMembership, User
    from database.session import SessionLocal
    from utils.auth.local_school import activate, digest

    uid, email, invite = uuid4(), "second-parent@example.org", token_urlsafe(32)
    with SessionLocal() as db:
        assert admin_scope(db, "north")[1] == school
        db.add(User(id=uid, username="second-parent", school_id=school, role="parent",
                    channel="local_school", email=email))
        db.flush()
        db.add(SchoolMembership(school_id=school, user_id=uid, role="parent"))
        db.add(Parent(id=uid))
        db.flush()
        db.add(ParentStudent(school_id=school, parent_id=uid, student_id=child))
        db.execute(text("""INSERT INTO tutor_local_accounts
            (user_id,email,invite_digest,invite_expires)
            VALUES (:uid,:email,:digest,now()+interval '1 hour')"""),
            dict(uid=uid, email=email, digest=digest(invite)))
        db.commit()
    with SessionLocal() as db:
        activate(db, email, invite, os.environ["BROWSER_PASSWORD"])

    def activity():
        with SessionLocal() as db:
            admin_scope(db, "north")
            return db.execute(text("""SELECT guardian_id,published_at,confirmed_at,opened_at,downloaded_at
                FROM tutor_report_activity WHERE school_id=:sid AND student_id=:student AND term_id=:term"""),
                dict(sid=school, student=child, term=term)).all()

    base = f"/api/academic/report-cards/{child}/{term}"
    version = {"publication":stamp.isoformat()}
    mine = {**scope,"X-Tutor-Expected-Actor":str(uid)}

    def check(browser, headers, expected):
        from datetime import datetime
        response = browser.get(base+"/receipt", params=version, headers=headers)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "private, no-store"
        assert response.headers["x-tutor-user-id"] == headers["X-Tutor-Expected-Actor"]
        body = response.json()
        assert datetime.fromisoformat(body.pop("publication")) == stamp
        assert body == dict(confirmed=expected,school_id=str(school),student=str(child),term=str(term))

    with httpx.Client(base_url=ORIGIN, headers={"Origin":ORIGIN}, trust_env=False,
                      verify=trust, timeout=7) as other:
        login = other.post("/api/auth/school/login", json={
            "email":email, "password":os.environ["BROWSER_PASSWORD"]})
        assert login.status_code == 200
        check(client, scope, False)
        check(other, mine, False)
        # Both cookies are valid for this learner. The prior account's
        # identifier must still be rejected, even with the same role.
        statements = f"/api/portal/family/{child}/statement.pdf"
        absent = f"/api/portal/family/{child}/invoices/{uuid4()}.pdf"
        for browser, headers in ((client, scope), (other, mine)):
            doc = browser.get(statements, headers=headers)
            assert doc.status_code == 200 and doc.content.startswith(b"%PDF-")
            assert doc.headers["cache-control"] == "private, no-store"
            assert doc.headers["x-tutor-user-id"] == headers["X-Tutor-Expected-Actor"]
            assert browser.get(absent, headers=headers).status_code == 404
            assert browser.get(f"/api/portal/family/{former}/statement.pdf", headers=headers).status_code == 403
        for browser, wrong in ((client, mine), (other, scope), (other, {**mine,"X-School-ID":str(south)})):
            for target in (statements, absent):
                rejected = browser.get(target, headers=wrong)
                assert rejected.status_code == 403 and "x-tutor-user-id" not in rejected.headers
                assert not rejected.content.startswith(b"%PDF-")
            denied = browser.get(base+"/receipt", params=version, headers=wrong)
            assert denied.status_code == 403 and "confirmed" not in denied.json()
            assert browser.post(base+"/confirm", json=version, headers=wrong).status_code == 403
        assert other.get(f"/api/academic/report-cards/{former}/{term}/receipt",
                         params=version, headers=mine).status_code == 403
        assert other.get(base+"/receipt", params={"publication":(stamp-timedelta(microseconds=1)).isoformat()},
                         headers=mine).status_code == 409
        check_invoice_access(client, scope, other, mine, school, child, former, south)
        assert not activity()
        try:
            other.post(base+"/confirm", json=version, headers={**mine,"X-Fixture-Drop-Receipt":"once"})
        except httpx.RemoteProtocolError:
            pass
        else:
            raise AssertionError("The disposable proxy did not drop the successful reply")
        [saved] = activity()
        assert (saved.guardian_id, saved.published_at) == (uid, stamp)
        assert saved.confirmed_at and not saved.opened_at and not saved.downloaded_at
        check(other, mine, True)
        check(client, scope, False)
        check(other, mine, True)
        own = {**scope, "X-Tutor-Expected-Actor":str(child)}
        path = f"/api/academic/report-cards/{child}/pdf"
        params = dict(term_id=str(term), **version)
        stale = {**params, "publication":(stamp-timedelta(microseconds=1)).isoformat()}
        for target, query, headers, expected in (
                (path, stale, own, 409), (path, params, scope, 403),
                (path, params, {**own,"X-School-ID":str(south)}, 403),
                (f"/api/academic/report-cards/{former}/pdf", params, own, 403)):
            denied = learner.get(target, params=query, headers=headers)
            assert denied.status_code == expected and b"%PDF-" not in denied.content
        assert learner.get(base+"/receipt", headers=own, params=version).status_code == 403
        assert learner.post(base+"/confirm", headers=own, json=version).status_code == 403
        check_browser_switch(client, other, learner, scope, mine, child, term)
        print("PASS learner report TLS, stale version, foreign learner, wrong school and guardian actions denied")
        assert activity() == [saved]
        check_queued_unlink(other, mine, school, uid, former, child)
        check(other, mine, True)
        check(client, scope, False)
        assert other.post("/api/auth/logout").status_code == 200
        assert other.get(base+"/receipt", params=version, headers=mine).status_code == 401
        assert other.get(statements, headers=mine).status_code == 401
        print("PASS private family PDFs through TLS, same-learner actor mismatch, foreign school, removed link and logout refused")
        assert activity() == [saved]
    print("PASS two guardians through TLS, dropped committed response, scoped reads only, unchanged timestamp and other guardian")


def check_reviewer_change(client, manager, uid, membership, admin, sid):
    """Keep the login and school active while a reviewer loses register permissions."""
    from concurrent.futures import ThreadPoolExecutor
    from sqlalchemy import text
    from browser_rooms import admin_scope
    from database.session import SessionLocal, bind_actor, bind_school
    from database.multi_tenant_school_management.models import SchoolMembership, StudentAttendance
    from routes import learner_leave
    from routes.workspace_access import AccessAction, change_access, lock_admins
    from utils.school_context import SchoolContext

    root = "/api/learner-leave/"
    register = "/api/workspace/register"
    reviewer = {"X-School-ID":str(sid), "X-Tutor-Expected-Actor":str(uid)}
    owner = {**reviewer, "X-Tutor-Expected-Actor":str(admin)}
    day = "2025-02-03"

    def read(browser, path, headers):
        result = browser.get(path, headers=headers)
        assert result.status_code == 200, (path.split("?")[0], result.status_code)
        assert result.headers["x-tutor-user-id"] == headers["X-Tutor-Expected-Actor"]
        assert result.headers["cache-control"] == "private, no-store"
        if path.startswith(root+"sheet?"):
            assert result.headers["x-tutor-report-scope"] == f"{sid}/{room}/{day[:7]}"
            assert len(result.json()["export_checksum"]) == 64
        return result.json()

    original = read(manager, root+"rules", owner)
    enabled = manager.put(root+"rules", headers=owner, json={
        **original, "learners":True, "categories":["Trip"], "attendance_detail":True, "attendance_export":True, "lessons":True})
    assert enabled.status_code == 200
    with SessionLocal() as db:
        assert admin_scope(db, "north") == (admin, sid)
        child = db.execute(text("SELECT id FROM users WHERE school_id=:sid AND username='Blake-north'"),
                           {"sid":sid}).scalar_one()
        room = db.query(StudentAttendance).filter_by(school_id=sid, student_id=child).one().classroom_id
    # Use the actual request service for fixture setup without an extra login.
    with SessionLocal() as db:
        bind_actor(db, child)
        bind_school(db, sid)
        link = db.query(SchoolMembership).filter_by(school_id=sid, user_id=child, is_active=True).one()
        assert link.role == "student"
        learner = SchoolContext(school_id=sid, role=link.role, user_id=child, membership_id=link.id)
        pending = learner_leave.request(learner_leave.Request(
            school_id=sid, student=child, starts=day, ends=day, category="Trip",
            policy_revision=enabled.json()["revision"], reason="Private reviewer check"), db, learner)
    action = {"school_id":str(sid), "id":str(pending["id"])}
    query = f"?room={room}&month={day}"
    paths = [root+"review", root+"rules", root+"report"+query, root+"sheet"+query,
             register, f"{register}/{room}?day={day}", f"/api/lesson-register?room={room}&day=2025-02-11"]
    baseline = [read(client, path, reviewer) for path in paths]
    [item] = [r for r in baseline[0] if r["id"] == action["id"]]
    assert item["status"] == "pending" and item["reason"] == "Private reviewer check"
    assert baseline[3]["detail"] and len(baseline[2]) == len(baseline[5]) == 3
    [lesson] = baseline[6]
    assert any(row["status"] == "late" for row in lesson["rows"])

    def audit():
        with SessionLocal() as db:
            admin_scope(db, "north")
            return db.execute(text("""SELECT action,actor_id FROM tutor_access_log
                WHERE school_id=:sid AND details->>'id'=:key ORDER BY action"""),
                {"sid":sid, "key":action["id"]}).all()

    assert audit() == [("learner_leave.request", child)]

    admissions = "/api/admissions/"
    applications = admissions+"applications"
    register_view = read(client, applications, reviewer)
    [pending_app] = [row for row in register_view if row["intake"]["source"] == "online"]
    assert pending_app["status"] == "submitted"
    key = pending_app["id"]
    files = admissions+"file/"+key
    docs = read(client, files, reviewer)
    assert len(docs) == 2 and all(doc["status"] == "pending" for doc in docs)
    download = files+"/"+docs[0]["id"]
    student_files = admissions+f"students/{child}/documents"
    synthetic = {"document_type":"reference", "title":"Fixture", "storage_url":"urn:synthetic:reference"}
    assert read(manager, student_files, owner) == []
    created = manager.post(student_files, headers=owner, json=synthetic)
    assert created.status_code == 200 and created.json()["status"] == "pending"
    doc_id = created.json()["id"]
    review_file = admissions+"documents/"+doc_id+"/review"
    assert read(client, student_files, reviewer) == [created.json()]
    admission_reads = [admissions+"intake", applications, applications+"/page", applications+"/"+key,
                       files, admissions+"placement/"+key, student_files]

    def admission_state():
        views = [read(client, path, reviewer) for path in admission_reads]
        document = client.get(download, headers=reviewer)
        assert document.status_code == 200 and document.content
        assert document.headers["x-tutor-user-id"] == str(uid)
        assert document.headers["cache-control"] == "private, no-store"
        with SessionLocal() as db:
            admin_scope(db, "north")
            history = db.execute(text("""SELECT id,action,actor_id,details FROM tutor_access_log
                WHERE school_id=:sid AND action LIKE 'admissions.%' ORDER BY id"""), {"sid":sid}).all()
        assert history
        return views, document.content, history

    initial_admissions = admission_state()
    for path in [*admission_reads, download]:
        wrong = client.get(path, headers=owner)
        assert wrong.status_code == 403 and "x-tutor-user-id" not in wrong.headers
    # Same school, different authenticated staff. Check the expected actor
    # separately from the membership recheck after a real school lock wait.
    intake = initial_admissions[0][0]
    [definition] = intake["registers"]
    settings = dict(school_id=str(sid), revision=intake["revision"], enabled=False,
                    checklist=["New synthetic requirement"], academic_year_id=definition["academic_year_id"])
    draft = dict(settings, revision=0, name="Synthetic closed register", grade_ids=definition["grade_ids"])
    details = dict(register_id=definition["id"], revision=definition["revision"],
                   academic_year_id=definition["academic_year_id"], desired_grade_id=definition["grade_ids"][0],
                   applicant_first_name="Queued", applicant_last_name="Fixture", date_of_birth="2020-01-02",
                   gender="female", nationality="Mosotho", guardian_name="Synthetic guardian",
                   guardian_phone="50000000", guardian_email="queued@example.org", answers=["Pending"], consent=True)
    assisted = admissions+"assisted/"+str(sid)
    def request_body(path, payload):
        if path == assisted:
            return {"data":{"details":json.dumps(payload)},
                    "files":[("documents", (name, b"%PDF-1.4 synthetic", "application/pdf"))
                             for name in ("record.pdf","letter.pdf")]}
        return {"json":payload}

    intake_writes = [("PUT", admissions+"intake", settings), ("PUT", admissions+"registers", draft),
                     ("POST", assisted, details)]
    for method, path, payload in intake_writes:
        wrong = client.request(method, path, headers=owner, **request_body(path, payload))
        assert wrong.status_code == 403 and "x-tutor-user-id" not in wrong.headers
        assert wrong.json() == {"detail":"Account changed. Reload the workspace."}
    attempts = [("GET", path, None) for path in [*paths, *admission_reads, download]]
    attempts.extend(intake_writes)
    attempts.extend([
        ("POST", root+"approve", action),
        ("POST", root+"sheet/export", {"school_id":str(sid),"room":str(room),"month":day,
                                       "revision":enabled.json()["revision"]}),
        ("POST", student_files, synthetic),
        ("PUT", review_file, {"status":"verified"}),
        ("POST", applications, {"applicant_first_name":"Stale","applicant_last_name":"Request",
                                "guardian_name":"Synthetic Guardian"}),
        ("POST", applications+"/"+key+"/enrol", {"student_id":str(child)}),
        ("PUT", download, {"status":"verified", "expected_status":"pending"}),
        ("PUT", applications+"/"+key+"/decision",
         {"expected_status":"submitted", "expected_reviewer":str(uid), "status":"under_review"}),
    ])

    # Use one waiter at a time. For every endpoint observe a real database
    # wait before committing the role change, then recover via the manager.
    with ThreadPoolExecutor(max_workers=1) as pool:
        for method, path, payload in attempts:
            with SessionLocal() as db:
                assert admin_scope(db, "north") == (admin, sid)
                member = db.query(SchoolMembership).filter_by(
                    school_id=sid, user_id=admin, role="school_admin", is_active=True).one()
                ctx = SchoolContext(school_id=sid, user_id=admin, role=member.role, membership_id=member.id)
                db.execute(text("SET LOCAL statement_timeout='4s'"))
                lock_admins(db, sid)
                waiting = pool.submit(client.request, method, path, headers=reviewer, **request_body(path, payload))
                wait_for_school_lock(db, waiting)
                changed = change_access(membership, AccessAction(
                    expected_role="principal", expected_active=True, role="hostel_master",
                    active=True, reason="Synthetic reviewer change"), db, ctx)
                assert changed["active"] and changed["role"] == "hostel_master"
            denied = waiting.result(timeout=6)
            assert denied.status_code == 403 and "x-tutor-user-id" not in denied.headers
            assert denied.json() == {"detail":"School permissions changed. Reload the workspace."}
            assert read(client, "/api/schools/workspace", reviewer)["role"] == "hostel_master"
            restored = manager.patch(f"/api/workspace/access/{membership}", json={
                "role":"principal", "active":True, "expected_role":"hostel_master",
                "expected_active":True, "reason":"Restore synthetic reviewer"})
            assert restored.status_code == 200 and restored.json()["role"] == "principal"

    assert admission_state() == initial_admissions
    verified = manager.put(review_file, headers=owner, json={"status":"verified"})
    assert verified.status_code == 200 and verified.json()["verified_by"] == str(admin)
    assert read(client, student_files, reviewer) == [verified.json()]
    with SessionLocal() as db:
        admin_scope(db, "north")
        events = db.execute(text("""SELECT action, actor_id, subject_id, details FROM tutor_access_log
            WHERE school_id=:sid AND details->>'id'=:id ORDER BY action"""), {"sid":sid,"id":doc_id}).all()
        assert events == [
            ("admissions.student_document_added",admin,child,{"id":doc_id}),
            ("admissions.student_document_reviewed",admin,child,{"id":doc_id,"from":"pending","to":"verified"}),
        ]
    print("PASS admissions TLS role changes, eight reads and nine writes denied, files, register and audit intact")
    for method, path, payload in intake_writes[:2]:
        saved = manager.put(path, headers=owner, json=payload)
        assert saved.status_code == 200 and saved.headers["x-tutor-user-id"] == str(admin)
        assert saved.headers["cache-control"] == "private, no-store"
        assert manager.put(path, headers=owner, json=payload).status_code == 409
    current = read(client, admissions+"intake", reviewer)
    assert current["checklist"] == settings["checklist"] and current["revision"] == settings["revision"]+1
    assert not current["enabled"]
    [added] = [r for r in current["registers"] if r["name"] == draft["name"]]
    assert added["revision"] == 1 and not added["active"] and not added["enabled"]
    assert definition in current["registers"] and len(current["registers"]) == 2
    prior = {row.id for row in initial_admissions[2]}
    with SessionLocal() as db:
        admin_scope(db, "north")
        changes = db.execute(text("""SELECT id,action,actor_id,details FROM tutor_access_log
            WHERE school_id=:sid AND action IN ('admissions.settings','admissions.register')
            ORDER BY action"""), {"sid":sid}).all()
        assert [tuple(row)[1:] for row in changes if row.id not in prior] == [
            ("admissions.register",admin,{"register_id":added["id"],"revision":1,"enabled":False}),
            ("admissions.settings",admin,settings)]
    print("PASS assisted and settings account denials, authorized closed register and intake, stale replay and audit")
    print("PASS authorized student document recovery, actor and subject matched, no file details in audit")
    assert [read(manager, path, owner) for path in paths] == baseline
    assert audit() == [("learner_leave.request", child)]
    assert manager.post(root+"approve", headers=owner, json=action).status_code == 200
    assert manager.post(root+"approve", headers=owner, json=action).status_code == 409
    approved = read(manager, paths[3], owner)
    [updated] = [r for r in approved["rows"] if r["id"] == str(child)]
    assert updated["excused"] == 1 and updated["absent"] == 0
    assert manager.post(root+"cancel", headers=owner, json=action).status_code == 200
    assert read(client, paths[3], reviewer) == baseline[3]
    assert audit() == [("learner_leave.approved",admin), ("learner_leave.cancelled",admin),
                       ("learner_leave.request",child)]
    reset = manager.put(root+"rules", headers=owner, json={**original, "revision":enabled.json()["revision"]})
    assert reset.status_code == 200 and reset.json() == {**original, "revision":original["revision"]+2}
    with SessionLocal() as db:
        admin_scope(db, "north")
        assert db.scalar(text("""SELECT count(*) FROM tutor_access_log
            WHERE school_id=:sid AND actor_id=:uid AND action='attendance.export_generated'"""),
            {"sid":sid,"uid":uid}) == 0
    print("PASS reviewer TLS role changes, seven reads, CSV and approval denied, no export generated, marks restored")
    return len(attempts), {"school_id":str(sid),"room":str(room),"month":day,"revision":enabled.json()["revision"]}


def check_queued_boarding(manager, admin, school):
    """Revoke admin privileges on the restored copy while each request waits."""
    from collections import Counter
    from concurrent.futures import ThreadPoolExecutor
    from sqlalchemy import text
    from browser_rooms import admin_scope
    from database.session import SessionLocal
    from database.multi_tenant_school_management.models import SchoolMembership
    from routes.workspace_access import AccessAction, change_access, lock_admins
    from utils.school_context import SchoolContext

    root = "/api/operations/boarding"
    paths = (root, root+"/access", "/api/rooms?day=2027-01-18", "/api/rooms?day=2025-02-11")
    headers = {"X-School-ID":str(school), "X-Tutor-Expected-Actor":str(admin)}
    with SessionLocal() as db:
        reviewer, sid = admin_scope(db, "north-reviewer")
        assert sid == school and reviewer != admin
        def membership(user):
            return db.query(SchoolMembership).filter_by(
                school_id=sid, user_id=user, role="school_admin", is_active=True).one().id
        ctx = SchoolContext(school_id=sid, user_id=reviewer, role="school_admin", membership_id=membership(reviewer))
        target = membership(admin)
        previous = set(db.scalars(text("SELECT id FROM tutor_access_log WHERE school_id=:sid"), {"sid":sid}))

    def snapshot():
        views = []
        for path in paths:
            result = manager.get(path, headers=headers)
            assert result.status_code == 200 and result.headers["x-tutor-user-id"] == str(admin)
            assert result.headers["cache-control"] == "private, no-store"
            if path.startswith("/api/rooms?"):
                assert result.headers["x-tutor-school-id"] == str(sid)
            views.append(result.json())
        return views

    before = snapshot()
    board, scope, calendar, lesson_day = before
    [lesson] = lesson_day["lessons"]
    occurrence = dict(school_id=str(sid), period=lesson["period"], original=lesson_day["day"])
    booking = calendar["bookings"][0]
    assert board["manage"] and scope["enabled"] and board["policy"]["billing"] == "estimate"
    assert len(board["stays"]) == 2 and len(calendar["bookings"]) == 3
    destination = "/api/rooms?day=2027-01-21&review_booking=" + booking["id"]
    def review():
        reply = manager.get(destination, headers=headers)
        assert reply.status_code == 200 and reply.headers["cache-control"] == "private, no-store"
        assert reply.headers["x-tutor-user-id"] == str(admin) and reply.headers["x-tutor-school-id"] == str(sid)
        view = reply.json()
        assert view["review_booking"] == dict(id=booking["id"], day=calendar["day"], revision=booking["revision"])
        assert view["bookings"] == []
        return view
    original = review()
    for path in (*paths, destination):
        wrong = manager.get(path, headers={**headers, "X-Tutor-Expected-Actor":str(reviewer)})
        assert wrong.status_code == 403 and "x-tutor-user-id" not in wrong.headers
        assert "x-tutor-school-id" not in wrong.headers

    def change(db, current, new):
        action = AccessAction(expected_role=current, expected_active=True, role=new,
                              active=True, reason="Synthetic boarding reviewer change")
        assert change_access(target, action, db, ctx)["role"] == new

    room = dict(school_id=str(sid), expected_actor=str(admin), hostel="North", room="Stale room", beds=["A"])
    policy = dict(board["policy"], expected_actor=str(admin), due_days=7)
    attempts = [(path, None) for path in (*paths, destination)] + [
        ("/api/rooms/booking", dict(school_id=str(sid), id=booking["id"], revision=booking["revision"],
                                   room=booking["room"], day="2027-01-21", starts="13:00", ends="14:00",
                                   size=7, purpose="Queued revision")),
        (root+"/rooms", room), (root+"/policy", policy),
        ("/api/rooms/room", dict(school_id=str(sid), name="Stale lab", capacity=8, revision=0)),
        ("/api/rooms/rules", dict(calendar["rules"], opens="07:00")),
        ("/api/rooms/skip", occurrence), ("/api/rooms/restore", occurrence),
        ("/api/rooms/cancel", dict(school_id=str(sid), id=booking["id"], revision=booking["revision"])),
    ]
    with ThreadPoolExecutor(max_workers=1) as pool:
        for path, payload in attempts:
            with SessionLocal() as db:
                assert admin_scope(db, "north-reviewer") == (reviewer, sid)
                db.execute(text("SET LOCAL statement_timeout='4s'"))
                lock_admins(db, sid)
                if payload is None:
                    waiting = pool.submit(manager.get, path, headers=headers)
                else:
                    method = manager.post if path in {"/api/rooms/skip", "/api/rooms/restore", "/api/rooms/cancel"} else manager.put
                    waiting = pool.submit(method, path, headers=headers, json=payload)
                wait_for_school_lock(db, waiting)
                change(db, "school_admin", "registrar")
            denied = waiting.result(timeout=6)
            assert denied.status_code == 403 and "x-tutor-user-id" not in denied.headers
            assert denied.json() == {"detail":"School permissions changed. Reload the workspace."}
            assert "x-tutor-school-id" not in denied.headers
            assert manager.get(root, headers=headers).status_code == 403
            with SessionLocal() as db:
                assert admin_scope(db, "north-reviewer") == (reviewer, sid)
                change(db, "registrar", "school_admin")

    assert snapshot() == before and review() == original
    with SessionLocal() as db:
        admin_scope(db, "north-reviewer")
        rows = db.execute(text("""SELECT id,action,actor_id,subject_id,details->>'expected_role',details->>'role'
            FROM tutor_access_log WHERE school_id=:sid"""), {"sid":sid}).all()
        assert previous <= {row.id for row in rows}
        assert Counter(tuple(row)[1:] for row in rows if row.id not in previous) == {
            ("staff.access",reviewer,admin,"school_admin","registrar"):len(attempts),
            ("staff.access",reviewer,admin,"registrar","school_admin"):len(attempts)}
    print("PASS queued calendar, reschedule, review, skip, restore, cancel, room settings, scheduling rules and boarding denied, original views and audit preserved")


def check_shared_session(client, trust):
    """An administrator revokes one membership during an active two-school session."""
    from secrets import token_urlsafe

    from sqlalchemy import text

    from browser_rooms import admin_scope
    from database.multi_tenant_school_management.models import SchoolMembership, User
    from database.session import SessionLocal
    from utils.auth.local_school import activate, digest

    uid, email, invite = uuid4(), "shared@example.org", token_urlsafe(32)
    with SessionLocal() as db:
        admin, north = admin_scope(db, "north")
        db.add(User(id=uid, username="shared", school_id=north, role="principal",
                    channel="local_school", email=email))
        db.flush()
        link = SchoolMembership(school_id=north, user_id=uid, role="principal")
        db.add(link)
        db.flush()
        membership_id = link.id
        db.execute(text("""INSERT INTO tutor_local_accounts
            (user_id,email,invite_digest,invite_expires)
            VALUES (:uid,:email,:digest,now()+interval '1 hour')"""),
            dict(uid=uid, email=email, digest=digest(invite)))
        db.commit()
    with SessionLocal() as db:
        _, south = admin_scope(db, "south")
        db.add(SchoolMembership(school_id=south, user_id=uid, role="registrar"))
        db.commit()
    with SessionLocal() as db:
        activate(db, email, invite, os.environ["BROWSER_PASSWORD"])

    def login(browser, address):
        response = browser.post("/api/auth/school/login", json={
            "email": address, "password": os.environ["BROWSER_PASSWORD"]})
        assert response.status_code == 200

    def select(sid, role):
        response = client.post(f"/api/schools/{sid}/activate")
        assert response.status_code == 200 and response.json()["active_school_id"] == str(sid)
        current = client.get("/api/schools/workspace")
        assert current.status_code == 200 and current.json()["school"]["id"] == str(sid)
        assert current.json()["role"] == role
        assert current.headers["x-tutor-user-id"] == str(uid)
        assert current.headers["cache-control"] == "private, no-store"

    def booking_state():
        # Counts alone cannot detect a stale edit of an existing reservation.
        # Compare whole synthetic records without logging their contents.
        snapshots = []
        for name in ("north", "south"):
            with SessionLocal() as db:
                _, sid = admin_scope(db, name)
                rows = db.scalars(text("""
                    SELECT to_jsonb(b) FROM room_bookings b
                    WHERE school_id=:sid ORDER BY id
                """), {"sid": sid}).all()
                events = db.scalars(text("""
                    SELECT to_jsonb(e) FROM tutor_access_log e
                    WHERE school_id=:sid AND action IN ('booking.save','booking.cancel','lesson.skip','lesson.restore')
                    ORDER BY id
                """), {"sid": sid}).all()
                saves, cancels = (10, 2) if name == "north" else (7, 1)
                assert len(rows) == 5 and len(events) == saves + cancels + 3
                assert sorted(event["action"] for event in events) == (
                    ["booking.cancel"] * cancels + ["booking.save"] * saves + ["lesson.restore"] * 2 + ["lesson.skip"])
                snapshots.append((rows, events))
        return snapshots

    login(client, email)
    check_denied_workspace(client, 409)
    memberships = client.get("/api/schools/mine")
    assert memberships.status_code == 200
    assert memberships.headers["cache-control"] == "private, no-store"
    assert memberships.headers["x-tutor-user-id"] == str(uid)
    assert {(m["school_id"], m["role"]) for m in memberships.json()} == {
        (str(north), "principal"), (str(south), "registrar")}
    select(south, "registrar")
    assert client.get("/api/rooms").status_code == 403
    select(north, "principal")
    calendar = "/api/rooms?day=2027-01-18"
    response = client.get(calendar)
    assert response.status_code == 200
    assert response.headers["x-tutor-school-id"] == str(north)
    assert response.headers["x-tutor-user-id"] == str(uid)
    bookings = response.json()["bookings"]
    assert len(bookings) == 3 and bookings[0]["purpose"] == "north lesson"
    saved = dict(school_id=str(north), room=bookings[0]["room"], purpose="Stale principal",
                 revision=0, size=1, day="2027-01-18", starts="14:00", ends="15:00")
    edit = dict(saved, id=bookings[0]["id"], revision=bookings[0]["revision"])
    before = booking_state()
    with httpx.Client(base_url=ORIGIN, headers={"Origin": ORIGIN}, trust_env=False,
                      verify=trust, timeout=8) as manager:
        check_school(manager)
        rounds, export_request = check_reviewer_change(client, manager, uid, membership_id, admin, north)
        check_queued_boarding(manager, admin, north)
        changed = manager.patch(f"/api/workspace/access/{membership_id}", json={
            "role": "principal", "active": False, "expected_role": "principal",
            "expected_active": True, "reason": "Synthetic one-school revocation"})
        assert changed.status_code == 200 and changed.json()["active"] is False
        assert manager.post("/api/auth/logout").status_code == 200
        assert manager.get("/api/auth/me").status_code == 401
        check_denied_workspace(manager, 401)
        print("PASS middleware HTTPS forwarding, CORS, origin, secure cookie, school isolation and logout")

    def denied_report(status):
        headers = {"X-School-ID":str(north), "X-Tutor-Expected-Actor":str(uid)}
        params = {k:export_request[k] for k in ("room","month")}
        for response in (
            client.get("/api/learner-leave/sheet", params=params, headers=headers),
            client.post("/api/learner-leave/sheet/export", json=export_request, headers=headers),
        ):
            assert response.status_code == status
            assert "x-tutor-user-id" not in response.headers and "content-disposition" not in response.headers
            assert "x-tutor-report-scope" not in response.headers
            assert response.headers["content-type"].startswith("application/json")
            assert set(response.json()) == {"detail"}
            assert response.json()["detail"] != "Attendance downloads are disabled."

    check_denied_workspace(client, 403)
    denied_report(403)
    assert client.get(calendar).status_code == 403
    stale = {"X-School-ID": str(north)}
    assert client.put("/api/rooms/booking", json=saved, headers=stale).status_code == 403
    assert client.put("/api/rooms/booking", json=edit, headers=stale).status_code == 403
    assert client.post(f"/api/schools/{north}/activate").status_code == 403
    select(south, "registrar")
    denied_report(403)
    assert client.get(calendar, headers=stale).status_code == 403
    assert client.put("/api/rooms/booking", json=edit, headers=stale).status_code == 403
    assert booking_state() == before
    remaining = client.get("/api/schools/mine")
    assert remaining.status_code == 200
    assert remaining.headers["cache-control"] == "private, no-store"
    assert remaining.headers["x-tutor-user-id"] == str(uid)
    assert [m["school_id"] for m in remaining.json()] == [str(south)]
    with SessionLocal() as db:
        admin_scope(db, "north")
        assert db.scalar(text("SELECT count(*) FROM room_bookings")) == 5
        assert db.scalar(text("SELECT count(*) FROM tutor_access_log WHERE action='booking.save'")) == 10
        assert db.scalar(text("SELECT count(*) FROM tutor_access_log WHERE action='booking.cancel'")) == 2
        from collections import Counter
        events = db.execute(text("""
            SELECT actor_id, school_id, details->>'active', details->>'expected_role', details->>'role'
            FROM tutor_access_log WHERE action='staff.access' AND subject_id=:uid
        """), {"uid": uid}).all()
        assert Counter(tuple(row) for row in events) == {
            (admin, north, "true", "principal", "hostel_master"): rounds,
            (admin, north, "true", "hostel_master", "principal"): rounds,
            (admin, north, "false", "principal", "principal"): 1,
        }
        expired = db.execute(text("""UPDATE tutor_local_accounts SET expires_at=now()-interval '1 second'
            WHERE user_id=:uid AND email=:email AND expires_at>now() RETURNING user_id"""),
            {"uid": uid, "email": email}).scalar_one()
        assert expired == uid
        db.commit()
    with SessionLocal() as db:
        admin_scope(db, "south")
        assert db.scalar(text("""
            SELECT count(*) FROM tutor_access_log WHERE action='staff.access' AND subject_id=:uid
        """), {"uid": uid}) == 0
    assert client.get("/api/auth/me").status_code == 401
    check_denied_workspace(client, 401)
    denied_report(401)
    with SessionLocal() as db:
        admin_scope(db, "north")
        assert db.scalar(text("""SELECT count(*) FROM tutor_access_log
            WHERE school_id=:sid AND actor_id=:uid AND action='attendance.export_generated'"""),
            {"sid":north,"uid":uid}) == 0
    print("PASS monthly report and CSV denied after removal, school switch and expiry with no generation event")
    assert client.post(f"/api/schools/{south}/activate").status_code == 401
    assert client.put("/api/rooms/booking", json=saved, headers=stale).status_code == 401
    assert client.put("/api/rooms/booking", json=edit, headers=stale).status_code == 401
    assert booking_state() == before
    denied = client.get("/api/schools/mine")
    assert denied.status_code == 401 and "x-tutor-user-id" not in denied.headers
    print("PASS private membership responses before revocation, after removal and at expiry")
    print("PASS stale reschedules after revocation, switch and expiry left ten bookings and all scheduling audit events intact")
    print("PASS workspace identity through TLS for both school roles, absent on 401/403/409")
    print("PASS two-school proxy selection, role isolation, scoped revocation, denied stale save, audit and expiry")


def check_renewal(client, issuer, settings):
    access, refresh = settings.AUTH_ACCESS_COOKIE_NAME, settings.AUTH_REFRESH_COOKIE_NAME
    client.cookies.set(refresh, "initial", domain=HOST, path="/")
    retry = client.post("/api/auth/refresh")
    assert retry.status_code == 503 and retry.headers["retry-after"] == "5"
    assert client.cookies[refresh] == "initial" and access not in client.cookies
    issuer.available = True
    renewed = client.post("/api/auth/refresh")
    assert renewed.status_code == 200 and renewed.headers["cache-control"] == "no-store"
    assert client.cookies[refresh] == "rotated" and client.cookies[access] == renewed.json()["access_token"]
    cookies = renewed.headers.get_list("set-cookie")
    assert len(cookies) == 2 and all("httponly" in c.lower() and "secure" in c.lower() for c in cookies)
    assert issuer.lookups == 1
    assert client.post("/api/auth/logout").status_code == 200
    assert issuer.lookups == 2 and issuer.logouts == 1
    assert refresh not in client.cookies and access not in client.cookies
    client.cookies.set(refresh, "expired", domain=HOST, path="/")
    assert client.post("/api/auth/refresh").status_code == 401
    assert refresh not in client.cookies and access not in client.cookies
    print("PASS proxy synthetic issuer outage, retry, renewal, signature validation, logout and expiry")


def check_cold_restart(client, restart):
    """Exercise the recovered runtime through TLS before and after an app restart."""
    from browser_load import DAY, SCHOOLS, snapshot

    # snapshot also verifies the entire actor/booking audit multiset under RLS.
    baseline = {name: snapshot(name) for name in SCHOOLS}
    assert len({sid for sid, _ in baseline.values()}) == len(SCHOOLS) == 2
    saved = {}
    for name in SCHOOLS:
        sid, rows = baseline[name]
        assert len(rows) == (6 if restart else 5)
        [room] = [str(r.room) for r in rows.values() if r.purpose == name + " lesson"]
        purpose = name + " recovery check"
        previous = [key for key, row in rows.items() if row.purpose == purpose]
        assert len(previous) == int(restart)
        check_denied_workspace(client, 401)
        login = client.post("/api/auth/school/login", json={
            "email": name + "@example.org", "password": os.environ["BROWSER_PASSWORD"]})
        assert login.status_code == 200
        identity = client.get("/api/auth/me")
        assert identity.status_code == 200
        actor = identity.json()["id"]
        headers = {"X-School-ID": sid, "X-Tutor-Expected-Actor": actor}
        [other] = [item[0] for key, item in baseline.items() if key != name]
        denied = client.get("/api/rooms", headers={**headers, "X-School-ID": other})
        assert denied.status_code == 403 and "bookings" not in denied.json()
        payload = dict(school_id=sid, room=room, purpose=purpose, revision=0,
                       day=DAY, starts="11:00", ends="11:01", size=1)
        reply = client.put("/api/rooms/booking", headers=headers, json=payload)
        if restart:
            assert reply.status_code == 409
            assert reply.json()["detail"] == "Room, teacher or class already reserved."
            [saved[name]] = previous
        else:
            assert reply.status_code == 200
            saved[name] = reply.json()["id"]
            assert saved[name] not in rows

        result = client.get("/api/rooms", params={"day": DAY}, headers=headers)
        assert result.status_code == 200 and result.headers["cache-control"] == "private, no-store"
        assert result.headers["x-tutor-user-id"] == actor and result.headers["x-tutor-school-id"] == sid
        visible = result.json()["bookings"]
        expected = {key for key, row in rows.items() if str(row.day) == DAY} | {saved[name]}
        assert len(visible) == len(expected) == 4 and {r["id"] for r in visible} == expected
        [created] = [r for r in visible if r["id"] == saved[name]]
        assert created["purpose"] == purpose and created["revision"] == 1
        assert client.post("/api/auth/logout").status_code == 200
        check_denied_workspace(client, 401)

    assert len(set(saved.values())) == 2
    for name, (sid, before) in baseline.items():
        school, after = snapshot(name)
        assert school == sid and set(after) == set(before) | {saved[name]}
        assert all(after[key] == row for key, row in before.items())
        row = after[saved[name]]
        assert row.purpose == name + " recovery check" and (row.revision, row.size) == (1, 1)
        assert str(row.day) == DAY and (str(row.starts), str(row.ends)) == ("11:00:00", "11:01:00")
    stage = "restart and duplicate refusal" if restart else "first writes"
    print("PASS independent cluster TLS", stage, "both calendars, actors, audits and logout matched")


def main():
    mode = sys.argv[1:]
    if mode not in ([], ["--cold-write"], ["--cold-restart"]):
        raise RuntimeError("Unexpected proxy test mode")
    runtime = runtime_url(cold=True) if mode else RUNTIME
    if (not __debug__ or os.getenv("GITHUB_ACTIONS") != "true" or not os.getenv("BROWSER_PASSWORD")
            or os.getenv("DATABASE_URL") != runtime):
        raise RuntimeError("Requires the isolated browser recovery job")
    if mode:
        PORTS.remove(55432)
        PORTS.add(55433)
    sys.addaudithook(loopback)
    os.environ.update(AUTH_ISSUER=ISSUER, AUTH_INTERNAL_BASE_URL=ISSUER, AUTH_AUDIENCE="fixture",
                      AUTH_JWKS_URL=ISSUER + "/.well-known/jwks.json", TUTOR_FRONTEND_URL=ORIGIN,
                      NO_PROXY="*", no_proxy="*")
    tmp = Path(os.environ["RUNNER_TEMP"])
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(tmp / "room.crt", tmp / "room.key")
    trust = ssl.create_default_context(cafile=str(tmp / "room.crt"))
    with ThreadingHTTPServer((HOST, 3221), Identity) as issuer, ThreadingHTTPServer((HOST, 3219), Proxy) as proxy:
        proxy.socket = tls.wrap_socket(proxy.socket, server_side=True)
        issuer.available = False
        issuer.lookups = issuer.logouts = 0
        issuer.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        issuer.public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(issuer.key.public_key()))
        issuer.public.update(kid="fixture", alg="RS256", use="sig")
        with listening(issuer), application(runtime) as settings, listening(proxy):
            with httpx.Client(base_url=ORIGIN, headers={"Origin": ORIGIN}, trust_env=False,
                              verify=trust, timeout=8) as client:
                if mode:
                    check_cold_restart(client, mode == ["--cold-restart"])
                    return
                check_restored_family(client, trust)
                check_renewal(client, issuer, settings)
                check_shared_session(client, trust)


if __name__ == "__main__":
    main()
