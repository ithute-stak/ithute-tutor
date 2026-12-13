"""Integration tests; requires a dedicated disposable PostgreSQL database."""
import os
import unittest
from types import SimpleNamespace
from uuid import UUID, uuid4
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from routes.public_registration import limiter as registration_limiter

from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import FastAPI
from fastapi.testclient import TestClient
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from database.session import get_db
from routes.market_research import router, limiter
from unittest.mock import patch
from utils.auth.password_hash_verify import hash_password
from routes.research_admin_auth import limiter as admin_limiter


@unittest.skipUnless(os.environ.get("RESEARCH_TEST_DATABASE_URL"), "requires disposable PostgreSQL")
class ResearchPostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from importlib.util import spec_from_file_location, module_from_spec
        from pathlib import Path
        spec = spec_from_file_location("market_migration", Path(__file__).resolve().parents[1] / "alembic/versions/market20261207_research.py")
        cls.migration = module_from_spec(spec)
        spec.loader.exec_module(cls.migration)
        spec = spec_from_file_location("contacts_migration", Path(__file__).resolve().parents[1] / "alembic/versions/market20261207_contacts.py")
        cls.contacts_migration = module_from_spec(spec)
        spec.loader.exec_module(cls.contacts_migration)
        spec = spec_from_file_location("sites_migration", Path(__file__).resolve().parents[1] / "alembic/versions/market20261207_sites.py")
        cls.sites_migration = module_from_spec(spec)
        spec.loader.exec_module(cls.sites_migration)
        spec = spec_from_file_location("admin_migration", Path(__file__).resolve().parents[1] / "alembic/versions/market20261207_admin.py")
        cls.admin_migration = module_from_spec(spec)
        spec.loader.exec_module(cls.admin_migration)
        spec = spec_from_file_location("catalog_migration", Path(__file__).resolve().parents[1] / "alembic/versions/market20261208_catalog.py")
        cls.catalog_migration = module_from_spec(spec)
        spec.loader.exec_module(cls.catalog_migration)
        cls.registration_migrations = []
        for name in ("market20261209_registration", "market20261212_review", "market20261213_admin_access",
                     "market20261213_staff_status"):
            spec = spec_from_file_location(name, Path(__file__).resolve().parents[1] / f"alembic/versions/{name}.py")
            migration = module_from_spec(spec)
            spec.loader.exec_module(migration)
            cls.registration_migrations.append(migration)
        cls.engine = create_engine(os.environ["RESEARCH_TEST_DATABASE_URL"])
        with cls.engine.begin() as conn:
            # Refuse to touch an existing table; this database must be disposable.
            if conn.execute(text("SELECT to_regclass('ithute_market_research')")).scalar() is not None:
                raise RuntimeError("Expected a fresh test database")
            with Operations.context(MigrationContext.configure(conn)):
                cls.migration.upgrade()
                cls.contacts_migration.upgrade()
                cls.sites_migration.upgrade()
                cls.admin_migration.upgrade()
                cls.catalog_migration.upgrade()
                for migration in cls.registration_migrations:
                    if migration.revision == "market20261213_admin_access":
                        conn.execute(text("""INSERT INTO ithute_research_admins(email, password_hash)
                            VALUES ('bootstrap@example.com', 'fixture')"""))
                    migration.upgrade()
                cls.bootstrap_access = conn.execute(text(
                    "SELECT can_manage_admins FROM ithute_research_admins"
                )).scalar_one()

    @classmethod
    def tearDownClass(cls):
        with cls.engine.begin() as conn:
            with Operations.context(MigrationContext.configure(conn)):
                for migration in reversed(cls.registration_migrations):
                    migration.downgrade()
                cls.catalog_migration.downgrade()
                cls.admin_migration.downgrade()
                cls.sites_migration.downgrade()
                cls.contacts_migration.downgrade()
                cls.migration.downgrade()
        cls.engine.dispose()

    def setUp(self):
        with self.engine.begin() as conn:
            conn.execute(text("DELETE FROM ithute_registration_history"))
            conn.execute(text("DELETE FROM ithute_registration_applications"))
            conn.execute(text("DELETE FROM ithute_registration_intakes"))
            conn.execute(text("DELETE FROM ithute_market_research"))
            conn.execute(text("DELETE FROM ithute_market_sites"))
        limiter.reset()
        admin_limiter.reset()
        registration_limiter.reset()
        with self.engine.begin() as conn:
            conn.execute(text("DELETE FROM ithute_research_admin_access_history"))
            conn.execute(text("DELETE FROM ithute_research_admins"))
        self.central = patch("routes.market_research.central_research_user", wraps=__import__("routes.market_research", fromlist=["central_research_user"]).central_research_user).start()
        self.addCleanup(patch.stopall)
        app = FastAPI()
        app.state.limiter = limiter
        app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
        app.include_router(router)
        def db():
            with Session(self.engine) as session:
                yield session
        app.dependency_overrides[get_db] = db
        self.app = app
        self.client = TestClient(app)
        self.payload = dict(district="Leribe", town="Hlotse", campus="Hlotse", courses=["AI", "Programming"], mode="hybrid", budget="200-399", schedule="weekend", device="phone", internet="limited", readiness="ready", consent=True)

    def count(self):
        with self.engine.connect() as conn:
            return conn.execute(text("SELECT count(*) FROM ithute_market_research")).scalar_one()

    reg = "/market-research/registration"
    queue = reg + "/admin/applications"
    origin = {"Origin": "https://tutor.ithute.co.ls"}

    def create_intake(self, capacity=2):
        self.central.return_value = SimpleNamespace(role="super_admin", email="reviewer@example.test")
        response = self.client.post(self.reg + "/admin/intakes", headers=self.origin, json={
            "course_key": "AI", "label": "Autumn", "capacity": capacity, "tuition_maloti": "350",
            "opens_at": "2020-01-01T00:00:00Z", "closes_at": "2099-01-01T00:00:00Z",
            "applications_open": True})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()["id"]

    def apply(self, intake, first="Kea", phone="50000001"):
        key = str(uuid4())
        response = self.client.post(self.reg + "/applications", headers={"Idempotency-Key": key},
            json={"intake_id": intake, "first_name": first, "last_name": "Test",
                  "phone": phone, "adult": True, "consent": True})
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()["reference"], key)
        return key

    def decide(self, key, status, revision=0, **extra):
        return self.client.post(f"{self.queue}/{key}/decision", headers=self.origin,
            json={"status": status, "revision": revision, **extra})

    def test_application_review_permissions_and_history(self):
        self.assertEqual(self.client.get(self.queue).status_code, 401)
        key = self.apply(self.create_intake())
        url = f"{self.queue}/{key}"
        self.central.return_value = SimpleNamespace(role="teacher")
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.decide(key, "rejected").status_code, 403)
        self.central.return_value = SimpleNamespace(role="super_admin", email="reviewer@example.test")
        body = {"status": "accepted", "revision": 0}
        self.assertEqual(self.client.post(url+"/decision", json=body).status_code, 403)
        self.assertEqual(self.client.post(url+"/decision", headers={**self.origin, "User-Agent": "iPhone"},
                                         json=body).status_code, 403)
        self.assertEqual(self.decide(key, "withdrawn").status_code, 409)
        self.assertEqual(self.decide(key, "accepted", reviewer="someone").status_code, 422)
        self.assertEqual(self.decide(key, "under_review").status_code, 200)
        self.assertEqual(self.decide(key, "rejected").status_code, 409)
        self.assertEqual(self.decide(key, "rejected", 1, note="  Wrong intake  ").status_code, 200)
        self.assertEqual(self.decide(key, "accepted", 2).status_code, 409)
        result = self.client.get(url, headers={"User-Agent": "iPhone"})
        self.assertEqual(result.headers["cache-control"], "no-store")
        item = result.json()
        self.assertEqual(item["revision"], 2)
        self.assertEqual(item["phone"], "50000001")
        self.assertEqual(item["actions"], ["under_review"])
        self.assertEqual([h["status"] for h in item["history"]], ["rejected", "under_review"])
        self.assertEqual(item["history"][0]["note"], "Wrong intake")
        self.assertEqual(item["history"][0]["reviewer"], "reviewer@example.test")
        self.assertEqual(self.count(), 0)

    def test_queue_search_duplicates_and_capacity_floor(self):
        intake = self.create_intake()
        first = self.apply(intake)
        duplicate = self.apply(intake, "KEA", "+26650000001")
        sibling = self.apply(intake, "Mpho")
        other = self.apply(self.create_intake())
        self.assertEqual(self.decide(first, "accepted").status_code, 200)
        self.assertEqual(self.decide(duplicate, "accepted").status_code, 409)
        self.assertEqual(self.client.get(f"{self.queue}/{duplicate}").json()["history"], [])
        self.assertEqual(self.decide(sibling, "accepted").status_code, 200)
        self.assertEqual(self.decide(other, "accepted").status_code, 200)
        for capacity in (None, 1):
            result = self.client.put(f"{self.reg}/admin/intakes/{intake}", headers=self.origin,
                json={"course_key": "AI", "label": "Autumn", "capacity": capacity})
            self.assertEqual(result.status_code, 409)
        for term, expected in (("kea TEST", 2), (sibling, 1), ("50000001", 3), ("%", 0)):
            response = self.client.get(self.queue, params={"q": term, "intake_id": intake})
            self.assertEqual(response.headers["cache-control"], "no-store")
            self.assertEqual(response.json()["total"], expected)
        page = self.client.get(self.queue, params={"intake_id": intake, "status": "accepted",
                                                  "limit": 1, "offset": 1}).json()
        self.assertEqual(page["total"], 2)
        self.assertEqual(page["counts"]["submitted"], 1)
        self.assertEqual(page["items"][0]["id"], sibling)
        self.assertNotIn("phone", page["items"][0])
        self.assertEqual(self.client.get(self.queue, params={"status": "bogus"}).status_code, 422)

    def test_concurrent_last_place_and_waitlist_promotion(self):
        intake = self.create_intake(1)
        keys = [self.apply(intake, name) for name in ("Mpho", "Kea")]
        barrier = Barrier(2)

        def accept(key):
            barrier.wait(timeout=10)
            return self.decide(key, "accepted").status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(accept, keys))
        self.assertEqual(sorted(results), [200, 409])
        winner, waiting = keys[results.index(200)], keys[results.index(409)]
        self.assertEqual(self.decide(waiting, "waitlisted").status_code, 200)
        self.assertEqual(self.decide(waiting, "accepted", 1).status_code, 409)
        self.assertEqual(self.decide(winner, "withdrawn", 1).status_code, 200)
        self.assertEqual(self.decide(waiting, "accepted", 1).status_code, 200)
        final = self.client.get(self.queue).json()
        self.assertEqual(final["intakes"][0]["accepted"], 1)
        self.assertEqual(final["counts"]["withdrawn"], 1)
        self.assertEqual(final["counts"]["accepted"], 1)

    def test_public_options_and_durable_submission(self):
        self.assertEqual(len(self.client.get("/market-research/options").json()["districts"]), 10)
        r = self.client.post("/market-research/responses", json=self.payload)
        self.assertEqual(r.status_code, 201, r.text)
        reference = UUID(r.json()["reference"])
        with self.engine.connect() as conn:
            row = conn.execute(text("SELECT answers, created_at FROM ithute_market_research WHERE id = :id"), {"id": reference}).one()
        self.assertEqual(row.answers, self.payload)
        self.assertIsNotNone(row.created_at)

    def test_idempotent_survey_retry(self):
        from uuid import uuid4
        headers = {"Idempotency-Key": str(uuid4())}
        first = self.client.post("/market-research/responses", json=self.payload, headers=headers)
        retry = self.client.post("/market-research/responses", json=self.payload, headers=headers)
        self.assertEqual(first.status_code, 201)
        self.assertEqual(retry.json(), first.json())
        self.assertEqual(self.count(), 1)
        conflict = self.client.post("/market-research/responses", json=self.payload | {"town": "Other town"}, headers=headers)
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(self.count(), 1)
        invalid = self.client.post("/market-research/responses", json=self.payload, headers={"Idempotency-Key": "invalid"})
        self.assertEqual(invalid.status_code, 422)
        self.assertEqual(self.count(), 1)

    def test_invalid_answers_never_persist(self):
        for change in [{"consent": False}, {"district": "Invalid"}, {"courses": ["AI", "AI"]}, {"campus": "Not applicable"}]:
            r = self.client.post("/market-research/responses", json=self.payload | change)
            self.assertEqual(r.status_code, 422, r.text)
        self.assertEqual(self.count(), 0)

    def test_summary_access_and_counts(self):
        self.assertEqual(self.client.get("/market-research/summary").status_code, 401)
        self.central.return_value = SimpleNamespace(role="teacher")
        self.assertEqual(self.client.get("/market-research/summary").status_code, 403)
        self.assertEqual(self.client.post("/market-research/responses", json=self.payload).status_code, 201)
        self.assertEqual(self.client.post("/market-research/responses", json=self.payload | {"mode": "online", "campus": "Not applicable"}).status_code, 201)
        self.central.return_value = SimpleNamespace(role="super_admin")
        r = self.client.get("/market-research/summary")
        self.assertEqual(r.status_code, 200, r.text)
        result = r.json()
        self.assertEqual(result["total"], 2)
        self.assertEqual(result["ready_campus"], {"Hlotse": 1})
        self.assertEqual(result["courses"], {"AI": 2, "Programming": 2})
        self.assertNotIn("answers", result)

    def test_account_management_permissions_and_validation(self):
        self.assertTrue(self.bootstrap_access)
        path = "/market-research/admin/accounts"
        data = {"email": "staff@example.com", "temporary_password": "initial-staff-secret"}
        self.assertEqual(self.client.get(path).status_code, 401)
        self.assertEqual(self.client.post(path, headers=self.origin, json=data).status_code, 401)
        self.central.return_value = SimpleNamespace(role="teacher")
        self.assertEqual(self.client.get(path).status_code, 403)
        self.assertEqual(self.client.post(path, headers=self.origin, json=data).status_code, 403)
        self.central.return_value = SimpleNamespace(role="super_admin", id=101)
        for headers in ({}, {"Origin": "https://example.org"},
                        self.origin | {"Sec-CH-UA-Mobile": "?1"},
                        self.origin | {"User-Agent": "iPhone"}):
            self.assertEqual(self.client.post(path, headers=headers, json=data).status_code, 403)
        for change in ({"can_manage_admins": True}, {"email": "invalid"},
                       {"temporary_password": "short"}, {"temporary_password": " " * 12},
                       {"temporary_password": "é" * 37}, {"temporary_password": None}):
            response = self.client.post(path, headers=self.origin, json=data | change)
            self.assertEqual(response.status_code, 422)
            self.assertNotIn(data["temporary_password"], response.text)
        self.assertEqual(self.client.get(path).json(), {"items": []})
        self.assertEqual(self.client.post(path, headers=self.origin, json=data).status_code, 201)
        with self.engine.connect() as conn:
            self.assertEqual(conn.execute(text(
                "SELECT created_by FROM ithute_research_admins"
            )).scalar_one(), "platform:101")

    def test_register_tutor_admin_and_first_sign_in(self):
        # Exercise the same cookie path as the production reverse proxy.
        proxy = FastAPI()
        proxy.mount("/api", self.app)
        base = "/api/market-research/admin"
        summary = "/api/market-research/summary"
        path = base + "/accounts"

        def login(email, password, must_change):
            client = TestClient(proxy, base_url="https://testserver", headers=self.origin)
            result = client.post(base + "/login", json={"email": email, "password": password})
            self.assertEqual(result.json(), {"must_change_password": must_change})
            return client

        with self.engine.begin() as conn:
            conn.execute(text("""INSERT INTO ithute_research_admins
                (email, password_hash, can_manage_admins, must_change)
                VALUES ('owner@example.com', :hash, true, false)"""),
                {"hash": hash_password("manager-test-password")})
        owner = login("owner@example.com", "manager-test-password", False)
        self.assertTrue(owner.get(summary).json()["can_manage_admins"])
        data = {"email": "  Staff@Example.COM ", "temporary_password": "initial-staff-secret"}
        created = owner.post(path, json=data)
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(created.json(), {"email": "staff@example.com",
                         "must_change_password": True, "can_manage_admins": False,
                         "access_revision": 0, "suspended": False, "history": []})
        self.assertEqual(owner.get(base + "/session").json()["email"], "owner@example.com")
        self.assertEqual(owner.post(path, json={"email": "staff@example.com",
                         "temporary_password": "other-test-secret"}).status_code, 409)
        directory = owner.get(path, headers={"Sec-CH-UA-Mobile": "?1"})
        self.assertEqual(directory.headers["cache-control"], "no-store")
        self.assertEqual(directory.json()["items"], [
            {"email": "owner@example.com", "must_change_password": False, "can_manage_admins": True,
             "access_revision": 0, "suspended": False, "history": []},
            created.json()])
        with self.engine.connect() as conn:
            row = conn.execute(text("""SELECT created_by, created_at, password_hash
                FROM ithute_research_admins WHERE email='staff@example.com'""")).one()
            self.assertEqual(row.created_by, "owner@example.com")
            self.assertIsNotNone(row.created_at)
            self.assertNotEqual(row.password_hash, data["temporary_password"])

        staff = login("staff@example.com", data["temporary_password"], True)
        self.assertEqual(staff.get(summary).status_code, 403)
        self.assertEqual(staff.get(path).status_code, 403)
        changed = staff.post(base + "/password", json={
            "current_password": data["temporary_password"], "new_password": "my-private-test-password"})
        self.assertEqual(changed.status_code, 200)
        self.assertFalse(staff.get(summary).json()["can_manage_admins"])
        self.assertEqual(staff.get(path).status_code, 403)
        self.assertEqual(staff.post(path, json=data | {"email": "third@example.com"}).status_code, 403)
        self.assertEqual(staff.post(base + "/login", json={"email": "staff@example.com",
                         "password": data["temporary_password"]}).status_code, 401)
        self.assertFalse(owner.get(path).json()["items"][1]["must_change_password"])

    def test_suspend_and_restore_revokes_all_sessions_without_affecting_manager(self):
        proxy = FastAPI()
        proxy.mount("/api", self.app)
        admin = "/api/market-research/admin"
        access = admin + "/accounts/access"
        payload = {"email": "staff@example.com", "action": "suspend", "revision": 0}
        with self.engine.begin() as conn:
            conn.execute(text("""INSERT INTO ithute_research_admins
                (email, password_hash, can_manage_admins, must_change) VALUES
                ('owner@example.com', :owner, true, false),
                ('staff@example.com', :staff, false, false)"""),
                {"owner": hash_password("manager-test-password"), "staff": hash_password("staff-test-password")})

        def sign_in(name, password):
            client = TestClient(proxy, base_url="https://testserver", headers=self.origin)
            result = client.post(admin + "/login", json={"email": name, "password": password})
            self.assertEqual(result.status_code, 200, result.text)
            return client

        owner = sign_in("owner@example.com", "manager-test-password")
        staff = sign_in("staff@example.com", "staff-test-password")
        other = sign_in("staff@example.com", "staff-test-password")
        self.assertEqual(staff.post(access, json=payload).status_code, 403)
        self.assertEqual(owner.post(access, json=payload | {"email": "owner@example.com"}).status_code, 403)
        suspended = owner.post(access, json=payload)
        self.assertEqual(suspended.status_code, 200, suspended.text)
        self.assertTrue(suspended.json()["suspended"])
        self.assertEqual(suspended.json()["access_revision"], 1)
        for client in (staff, other):
            self.assertEqual(client.get(admin + "/session").status_code, 401)
            self.assertEqual(client.get("/api/market-research/summary").status_code, 401)
        self.assertEqual(staff.post(admin + "/password", json={"current_password": "staff-test-password",
                         "new_password": "new-test-password"}).status_code, 401)
        credentials = {"email": payload["email"], "password": "staff-test-password"}
        self.assertEqual(staff.post(admin + "/login", json=credentials).status_code, 401)
        restored = owner.post(access, json=payload | {"action": "reactivate", "revision": 1})
        self.assertEqual(restored.status_code, 200)
        self.assertFalse(restored.json()["suspended"])
        self.assertFalse(restored.json()["can_manage_admins"])
        self.assertEqual(restored.json()["access_revision"], 2)
        self.assertEqual(owner.post(access, json=payload).status_code, 409)
        history = owner.get(admin + "/accounts").json()["items"][1]["history"]
        self.assertEqual([item["suspended"] for item in history], [False, True])
        self.assertTrue(all(h["changed_by"] == "owner@example.com" and h["changed_at"] for h in history))
        self.assertEqual(staff.get(admin + "/session").status_code, 401)
        self.assertEqual(other.get(admin + "/session").status_code, 401)
        self.assertEqual(staff.post(admin + "/login", json=credentials).status_code, 200)
        self.assertEqual(staff.get("/api/market-research/summary").status_code, 200)
        self.assertEqual(staff.get(admin + "/accounts").status_code, 403)

    def test_access_change_restrictions_and_concurrent_confirmations(self):
        path = "/market-research/admin/accounts/access"
        data = {"email": "staff@example.com", "action": "suspend", "revision": 0}
        self.assertEqual(self.client.post(path, json=data, headers=self.origin).status_code, 401)
        self.central.return_value = SimpleNamespace(role="super_admin", email="central@example.com")
        with self.engine.begin() as conn:
            conn.execute(text("""INSERT INTO ithute_research_admins(email, password_hash, can_manage_admins)
                VALUES ('owner@example.com','fixture', true), ('staff@example.com','fixture', false)"""))
        for headers in ({}, {"Origin": "https://example.org"}, self.origin | {"Sec-CH-UA-Mobile": "?1"},
                        self.origin | {"User-Agent": "iPhone"}):
            self.assertEqual(self.client.post(path, headers=headers, json=data).status_code, 403)
        for change, status in (({"email": "owner@example.com"}, 403), ({"email": "missing@example.com"}, 404),
                               ({"action": "reactivate"}, 409), ({"action": "delete"}, 422),
                               ({"can_manage_admins": True}, 422), ({"revision": False}, 422)):
            self.assertEqual(self.client.post(path, headers=self.origin, json=data | change).status_code, status)
        barrier = Barrier(2)

        def submit(_):
            with TestClient(self.app) as client:
                barrier.wait(timeout=10)
                return client.post(path, headers=self.origin, json=data).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(submit, range(2))), [200, 409])
        restored = self.client.post(path, headers=self.origin,
                                    json=data | {"action": "reactivate", "revision": 1}).json()
        self.assertTrue(restored["must_change_password"])
        self.assertEqual(len(restored["history"]), 2)
        self.assertNotIn("password_hash", restored)

    def test_local_admin_password_change(self):
        with self.engine.begin() as conn:
            conn.execute(text("INSERT INTO ithute_research_admins(email,password_hash) VALUES (:email,:hash)"), {"email":"admin@example.test","hash":hash_password("temporary-test-password")})
        client = TestClient(self.app, base_url="https://testserver")
        origin = {"Origin":"https://tutor.ithute.co.ls"}
        base = "/market-research/admin"
        credentials = {"email":"admin@example.test","password":"temporary-test-password"}
        self.assertEqual(client.post(base+"/login",json=credentials).status_code,403)
        self.assertTrue(client.post(base+"/login",json=credentials,headers=origin).json()["must_change_password"])
        # Production cookie path includes the reverse proxy prefix.
        token=client.cookies.get("tutor_research_admin")
        client.cookies.set("tutor_research_admin",token,path="/market-research")
        self.assertEqual(client.get("/market-research/summary").status_code,403)
        self.assertEqual(client.post(base+"/password",headers=origin,json={"current_password":credentials["password"],"new_password":"different-test-password"}).status_code,200)
        token=client.cookies.get("tutor_research_admin",path="/api/market-research")
        client.cookies.set("tutor_research_admin",token,path="/market-research")
        self.assertEqual(client.get("/market-research/summary").status_code,200)
        self.assertEqual(client.get("/market-research/reports/pdf").status_code,200)
        self.assertEqual(client.post(base+"/login",json=credentials,headers=origin).status_code,401)
        self.assertEqual(client.post(base+"/logout",headers=origin).status_code,200)
        self.assertEqual(client.get("/market-research/summary").status_code,401)
        self.assertFalse(client.post(base+"/login",json=credentials | {"password":"different-test-password"},headers=origin).json()["must_change_password"])

    def test_rate_limit(self):
        for _ in range(10):
            self.assertEqual(self.client.post("/market-research/responses", json=self.payload).status_code, 201)
        self.assertEqual(self.client.post("/market-research/responses", json=self.payload).status_code, 429)
        self.assertEqual(self.count(), 10)

    def test_contact_consent_and_exports(self):
        ref = self.client.post("/market-research/responses", json=self.payload).json()["reference"]
        payload = dict(response_id=ref, full_name="Test Student", phone="12345678", adult=True, consent=True)
        self.assertEqual(self.client.post("/market-research/contacts", json=payload | {"adult": False}).status_code, 422)
        self.assertEqual(self.client.post("/market-research/contacts", json=payload).status_code, 201)
        self.assertEqual(self.client.post("/market-research/contacts", json=payload).status_code, 201)
        self.assertEqual(self.client.post("/market-research/contacts", json=payload | {"full_name": "Other Student"}).status_code, 409)
        self.assertEqual(self.client.get("/market-research/contacts").status_code, 401)
        self.central.return_value = SimpleNamespace(role="teacher")
        self.assertEqual(self.client.get("/market-research/reports/pdf").status_code, 403)
        self.assertEqual(self.client.get("/market-research/contacts").status_code, 403)
        self.central.return_value = SimpleNamespace(role="super_admin")
        directory = self.client.get("/market-research/contacts").json()
        self.assertEqual(directory["total"], 1)
        self.assertEqual(directory["items"][0]["phone"], "+26612345678")
        for params, expected in [
            ({"q": "test STUDENT"}, 1),
            ({"q": "12345678"}, 1),
            ({"q": "%"}, 0),
            ({"district": self.payload["district"]}, 1),
            ({"district": "Unknown"}, 0),
            ({"q": "missing", "district": self.payload["district"]}, 0),
        ]:
            filtered = self.client.get("/market-research/contacts", params=params)
            self.assertEqual(filtered.status_code, 200)
            self.assertEqual(filtered.json()["total"], expected)
            self.assertEqual(len(filtered.json()["items"]), expected)
        paged = self.client.get("/market-research/contacts", params={"q": "test", "offset": 1}).json()
        self.assertEqual(paged["total"], 1)
        self.assertEqual(paged["items"], [])
        self.assertEqual(self.client.get("/market-research/summary").json()["contact_opt_ins"], 1)
        pdf = self.client.get("/market-research/reports/pdf")
        self.assertEqual(pdf.status_code, 200)
        self.assertTrue(pdf.content.startswith(b"%PDF"))
        xlsx = self.client.get("/market-research/reports/xlsx")
        self.assertEqual(xlsx.status_code, 200)
        from io import BytesIO
        from openpyxl import load_workbook
        rows = list(load_workbook(BytesIO(xlsx.content)).active.values)
        self.assertNotIn("Test Student", str(rows))
        self.assertEqual(self.client.delete(f"/market-research/contacts/{ref}").status_code, 204)
        self.assertEqual(self.client.get("/market-research/contacts").json()["total"], 0)
        self.assertEqual(self.count(), 1)


    def test_filtered_analytics(self):
        self.assertEqual(self.client.post("/market-research/responses", json=self.payload).status_code, 201)
        self.central.return_value = SimpleNamespace(role="super_admin")
        base = "/market-research/summary"
        result = self.client.get(base, params={"district": self.payload["district"]}).json()
        self.assertEqual(result["total"], 1)
        for values in result["trends"].values():
            self.assertEqual(sum(values.values()), 1)
        self.assertEqual(self.client.get(base, params={"end": "2000-01-01"}).json()["total"], 0)
        self.assertEqual(self.client.get(base, params={"start": "2026-12-08", "end": "2026-12-07"}).status_code, 422)
        self.assertEqual(self.client.get(base, params={"district": "invalid"}).status_code, 422)
        from io import BytesIO
        from openpyxl import load_workbook
        report = self.client.get("/market-research/reports/xlsx", params={"end": "2000-01-01"})
        self.assertEqual(report.status_code, 200)
        rows = list(load_workbook(BytesIO(report.content)).active.values)
        self.assertIn(("Total responses", 0), rows)
        self.assertIn(("To: 2000-01-01", None), rows)

    def test_recommendation_authorization(self):
        self.assertEqual(self.client.get("/market-research/recommendations").status_code, 401)
        self.central.return_value = SimpleNamespace(role="teacher")
        self.assertEqual(self.client.get("/market-research/recommendations").status_code, 403)
        self.central.return_value = SimpleNamespace(role="super_admin")
        self.assertEqual(self.client.get("/market-research/recommendations?demand=0&readiness=0&affordability=0").status_code, 422)
        self.assertEqual(self.client.post("/market-research/responses", json=self.payload).status_code, 201)
        result = self.client.get("/market-research/recommendations").json()
        self.assertEqual(result["physical_responses"], 1)
        self.assertEqual(result["shortlist"], [])

    def test_site_feasibility(self):
        payload = dict(campus="Hlotse", site_name="Example classroom", monthly_rent=3000, monthly_other_cost=1000, capacity=15, transport_score=4, evidence="Illustrative test quotation", observed_on="2026-12-07")
        self.assertEqual(self.client.post("/market-research/sites", json=payload).status_code, 401)
        self.central.return_value = SimpleNamespace(role="super_admin")
        self.assertEqual(self.client.post("/market-research/sites", json=payload | {"monthly_rent": -1}).status_code, 422)
        self.assertEqual(self.client.post("/market-research/sites", json=payload).status_code, 201)
        item = self.client.get("/market-research/sites?fee=300").json()["items"][0]
        self.assertEqual(item["break_even_students"], 14)
        self.assertTrue(item["capacity_sufficient"])
