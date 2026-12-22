"""Run only on an explicitly selected disposable, migrated PostgreSQL database."""
import asyncio
import os
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.exc import ProgrammingError
from starlette.requests import Request

from database.session import SessionLocal
from database.multi_tenant_school_management.models import School, SchoolMembership, User
from routes.service.layer.school import get_school_service, get_schools_service
from utils.school_context import get_school_context, require_school_roles


@pytest.fixture
def workspace():
    url = os.getenv("TUTOR_TEST_DATABASE_URL")
    if not url:
        pytest.skip("requires disposable Tutor database")
    engine = create_engine(url, pool_size=1, max_overflow=0)
    role = "tutor_test_" + uuid4().hex
    with engine.connect() as conn:
        tx = conn.begin()
        try:
            conn.execute(text(f"CREATE ROLE {role} NOLOGIN NOSUPERUSER NOBYPASSRLS"))
            conn.execute(text(f"GRANT USAGE ON SCHEMA public TO {role}"))
            conn.execute(text(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {role}"))
            conn.execute(text(f"SET LOCAL ROLE {role}"))
            with SessionLocal(bind=conn, join_transaction_mode="create_savepoint") as db:
                schools = [School(name=str(uuid4()), category="primary_school") for _ in range(2)]
                db.add_all(schools)
                db.flush()
                user = User(username="Test", email=f"{uuid4()}@example.org", role="teacher",
                            school_id=schools[0].id)
                db.add(user)
                db.flush()
                links = [SchoolMembership(user_id=user.id, school_id=s.id, role=r)
                         for s, r in zip(schools, ("teacher", "school_admin"))]
                db.add_all(links)
                db.flush()
                yield db, user, schools, links
        finally:
            tx.rollback()
    engine.dispose()


def select_school(db, user, school=None):
    headers = [] if school is None else [(b"x-school-id", str(school.id).encode())]
    request = Request({"type": "http", "headers": headers})
    return asyncio.run(get_school_context(request, db, user))


def test_inactive_membership_cannot_use_profile_default(workspace):
    db, user, (a, b), links = workspace
    links[0].is_active = False
    db.flush()
    with pytest.raises(HTTPException) as denied:
        select_school(db, user, a)
    assert denied.value.status_code == 403
    with pytest.raises(PermissionError):
        get_school_service(db, a.id, user)
    assert get_schools_service(db, user) == [b]
    assert select_school(db, user).school_id == b.id


def test_suspended_school_and_role_permissions(workspace):
    db, user, (a, b), links = workspace
    with pytest.raises(HTTPException) as ambiguous:
        select_school(db, user)
    assert ambiguous.value.status_code == 409
    b.is_active = False
    db.flush()
    with pytest.raises(HTTPException) as suspended:
        select_school(db, user, b)
    assert suspended.value.status_code == 404
    context = select_school(db, user)
    assert context.school_id == a.id
    with pytest.raises(HTTPException) as denied:
        require_school_roles("school_admin")(context)
    assert denied.value.status_code == 403


def test_calendar_rls_without_context_and_cross_school_writes(workspace):
    db, user, (a, b), _ = workspace
    insert = text("""INSERT INTO school_calendar_events
        (id, school_id, title, category, starts_at, audience)
        VALUES (:id, :school, 'Test', 'school', now(), 'all')""")
    for school in (a, b):
        db.execute(text("SELECT set_config('app.tutor_school_id', :value, true)"),
                   {"value": str(school.id)})
        db.execute(insert, {"id": uuid4(), "school": school.id})
    db.execute(text("SELECT set_config('app.tutor_school_id', '', true)"))
    rows = text("SELECT school_id FROM school_calendar_events")
    assert not db.scalars(rows).all()
    select_school(db, user, a)
    assert db.scalars(rows).all() == [a.id]
    assert db.execute(text("DELETE FROM school_calendar_events WHERE school_id=:b"),
                      {"b": b.id}).rowcount == 0
    with pytest.raises(ProgrammingError) as blocked, db.begin_nested():
        db.execute(insert, {"id": uuid4(), "school": b.id})
    assert getattr(blocked.value.orig, "sqlstate", None) == "42501" or blocked.value.orig.pgcode == "42501"
    with pytest.raises(ProgrammingError), db.begin_nested():
        db.execute(text("UPDATE school_calendar_events SET school_id=:b"), {"b": b.id})


def test_connection_return_clears_context_and_commit_restores_it():
    url = os.getenv("TUTOR_TEST_DATABASE_URL")
    if not url:
        pytest.skip("requires disposable Tutor database")
    from database.session import bind_school

    engine = create_engine(url, pool_size=1, max_overflow=0)
    key = uuid4()
    setting = text("SELECT nullif(current_setting('app.tutor_school_id', true), '')")
    with SessionLocal(bind=engine) as db:
        bind_school(db, key)
        db.commit()
        assert db.scalar(setting) == str(key)
        db.rollback()
        assert db.scalar(setting) == str(key)
        with pytest.raises(RuntimeError):
            bind_school(db, uuid4())
    with SessionLocal(bind=engine) as other:
        assert other.scalar(setting) is None
    engine.dispose()


def test_all_user_roles_are_available(workspace):
    from database.multi_tenant_school_management.schemas.user import UserRole
    db, *_ = workspace
    available = db.scalars(text("SELECT unnest(enum_range(NULL::userrole))::text"))
    assert {role.value for role in UserRole} <= set(available)


@pytest.mark.parametrize("path,role,expected", [
    ("/student-attendance/", "parent", 403),
    ("/student-attendance/", "teacher", 200),
    ("/student-fee-payments/", "student", 403),
    ("/student-fee-payments/", "cashier", 200),
    ("/fee-invoices/", "teacher", 403),
    ("/fee-invoices/", "bursar", 200),
    ("/principals/", "teacher", 403),
    ("/vice-principals/", "teacher", 403),
    ("/principals/", "school_admin", 200),
    ("/vice-principals/", "school_admin", 200),
])
def test_school_register_permissions(workspace, path, role, expected):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from database.session import get_db
    from routes import student_attendance
    from routes.finance_management import feeInvoice, feePayment
    from routes.finance_management.employee_managemen import school_principal, school_vice_principal
    from utils.auth.tokens import get_current_user

    db, user, (a, b), links = workspace
    links[0].role = role
    db.flush()
    app = FastAPI()
    for module in (student_attendance, feeInvoice, feePayment, school_principal, school_vice_principal):
        app.include_router(module.router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: user
    with TestClient(app) as client:
        response = client.get(path, headers={"X-School-ID": str(a.id)})
        assert response.status_code == expected
        if expected == 200:
            assert response.json() == []


def test_independent_school_onboarding_and_suspension(workspace):
    from database.multi_tenant_school_management.schemas.school import SchoolCreate, SchoolUpdate
    from routes.service.layer.school import create_school_service, update_school_service

    db, _, _, _ = workspace
    owners = [User(username="Owner", email=f"{uuid4()}@example.org", role="school_admin")
              for _ in range(2)]
    platform = User(username="Platform", email=f"{uuid4()}@example.org", role="super_admin")
    db.add_all([*owners, platform])
    db.flush()
    a, b = [create_school_service(db, SchoolCreate(name=f"School {uuid4()}",
                                                   category="primary_school"), owner)
            for owner in owners]
    assert get_schools_service(db, owners[0]) == [a]
    assert get_schools_service(db, owners[1]) == [b]
    assert not a.is_registered and not b.is_registered
    with pytest.raises(PermissionError):
        update_school_service(db, b.id, SchoolUpdate(name="Wrong school"), owners[0])
    with pytest.raises(PermissionError):
        update_school_service(db, a.id, SchoolUpdate(is_registered=True), owners[0])
    update_school_service(db, a.id, SchoolUpdate(is_active=False), platform)
    assert not get_schools_service(db, owners[0])
    with pytest.raises(HTTPException) as denied:
        select_school(db, owners[0])
    assert denied.value.status_code == 403
    assert select_school(db, owners[1], b).role == "school_admin"
