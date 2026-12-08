"""Integration tests; requires a dedicated disposable PostgreSQL database."""
import os
import unittest
from types import SimpleNamespace
from uuid import UUID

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

    @classmethod
    def tearDownClass(cls):
        with cls.engine.begin() as conn:
            with Operations.context(MigrationContext.configure(conn)):
                cls.catalog_migration.downgrade()
                cls.admin_migration.downgrade()
                cls.sites_migration.downgrade()
                cls.contacts_migration.downgrade()
                cls.migration.downgrade()
        cls.engine.dispose()

    def setUp(self):
        with self.engine.begin() as conn:
            conn.execute(text("DELETE FROM ithute_market_research"))
            conn.execute(text("DELETE FROM ithute_market_sites"))
        limiter.reset()
        admin_limiter.reset()
        with self.engine.begin() as conn:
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
