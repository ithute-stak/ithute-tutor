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
                conn.execute(text(f"SET LOCAL ROLE {role}"))
                from database.session import bind_actor
                bind_actor(db, user.id)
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
    db.execute(text("SELECT set_config('app.tutor_school_id', :school, true)"), {"school": str(a.id)})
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
    db.execute(text("SELECT set_config('app.tutor_school_id', :school, true)"), {"school": str(a.id)})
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
    from database.session import bind_actor
    def as_owner(owner):
        db.info.pop("actor", None)
        bind_actor(db, owner.id)
    as_owner(owners[0])
    assert get_schools_service(db, owners[0]) == [a]
    as_owner(owners[1])
    assert get_schools_service(db, owners[1]) == [b]
    assert not a.is_registered and not b.is_registered
    as_owner(owners[0])
    with pytest.raises(PermissionError):
        update_school_service(db, b.id, SchoolUpdate(name="Wrong school"), owners[0])
    with pytest.raises(PermissionError):
        update_school_service(db, a.id, SchoolUpdate(is_registered=True), owners[0])
    update_school_service(db, a.id, SchoolUpdate(is_active=False), platform)
    assert not get_schools_service(db, owners[0])
    with pytest.raises(HTTPException) as denied:
        select_school(db, owners[0])
    assert denied.value.status_code == 403
    as_owner(owners[1])
    assert select_school(db, owners[1], b).role == "school_admin"


def test_real_transfer_preserves_finance_and_attendance(workspace):
    from datetime import date
    from uuid import UUID
    from database.multi_tenant_school_management.models import (
        Class, Grade, SchoolClass, Student, StudentAttendance, StudentEnrollment, FeePayment, Person,
    )
    from database.session import bind_school
    from routes import student_transfers as transfers
    from utils.school_context import SchoolContext

    db, user, (a, b), _ = workspace
    source, destination, actor = a.id, b.id, user.id
    bind_school(db, source)
    user_id = uuid4()
    db.add(User(id=user_id, username="Learner", email=f"{user_id}@example.org",
                role="student", school_id=source))
    db.flush()
    db.add(SchoolMembership(school_id=source, user_id=user_id, role="student"))
    db.flush()
    db.add(Person(id=user_id, first_name="Test", last_name="Learner", gender="female",
                  date_of_birth=date(2010, 1, 1), nationality="Mosotho"))
    db.add(Student(id=user_id, admission_number=uuid4().hex[:10]))
    grade = Grade(name=uuid4().hex[:10])
    db.add(grade)
    db.flush()
    classroom = Class(name=uuid4().hex[:10], grade_id=grade.id)
    db.add(classroom)
    db.flush()
    class_id = classroom.id
    db.add(StudentEnrollment(school_id=source, student_id=user_id, start_date=date.today()))
    db.add(StudentAttendance(school_id=source, student_id=user_id, attendance_date=date.today()))
    db.add(FeePayment(school_id=source, student_id=user_id, amount_paid=100,
                      payment_number=uuid4().hex[:14]))
    db.flush()
    issuing = SchoolContext(source, "registrar", actor)
    release = transfers.issue_transfer_code(user_id, transfers.TransferIssue(
        consent_confirmed=True, transfer_reason="Relocation"), db, issuing)
    transfer_id = UUID(release["transfer_id"])
    connection = db.get_bind()
    db.close()
    with SessionLocal(bind=connection, join_transaction_mode="create_savepoint") as receiving:
        bind_school(receiving, destination)
        ctx = SchoolContext(destination, "school_admin", actor)
        receiving.add(SchoolClass(school_id=destination, class_id=class_id, capacity=30))
        receiving.flush()
        assert receiving.get(Student, user_id) is None
        assert receiving.get(Person, user_id) is None
        assert receiving.query(StudentAttendance).count() == 0
        assert receiving.query(FeePayment).count() == 0
        transfers.claim_transfer(transfers.TransferClaim(code=release["code"]), receiving, ctx)
        packet = transfers.review_transfer_packet(transfer_id, receiving, ctx)
        assert packet["attendance_summary"]["records_reviewed"] == 1
        assert receiving.query(FeePayment).count() == 0
        transfers.accept_transfer(transfer_id, transfers.TransferAccept(
            class_id=class_id, records_verified=True), receiving, ctx)
        assert receiving.query(StudentEnrollment).filter_by(is_current=True).one().school_id == destination
        assert receiving.query(FeePayment).count() == 0
        records = transfers.transferred_learner_records(transfer_id, receiving, ctx)
        assert records["attendance"][0]["school_id"] == str(source)
        assert receiving.query(FeePayment).count() == 0
    with SessionLocal(bind=connection, join_transaction_mode="create_savepoint") as original:
        bind_school(original, source)
        assert original.query(FeePayment).one().amount_paid == 100
        assert not original.query(StudentEnrollment).one().is_current
        assert not original.query(SchoolMembership).filter_by(user_id=user_id).one().is_active


def test_access_guardrails_and_audit(workspace):
    from routes.workspace_access import AccessAction, change_access, directory, guard_admin
    db, user, (a, b), links = workspace
    ctx = select_school(db, user, b)
    target = User(username="Staff", email=f"{uuid4()}@example.org", role="teacher", school_id=b.id)
    db.add(target)
    db.flush()
    membership = SchoolMembership(user_id=target.id, school_id=b.id, role="teacher")
    db.add(membership)
    db.flush()
    action = AccessAction(role="registrar", active=False, expected_active=True,
                          expected_role="teacher", reason="Job change")
    with pytest.raises(HTTPException, match="administrator"):
        guard_admin(db, links[1])
    with pytest.raises(HTTPException, match="Protected"):
        change_access(links[1].id, action, db, ctx)
    with pytest.raises(HTTPException, match="Membership not found"):
        change_access(links[0].id, action, db, ctx)
    with pytest.raises(HTTPException, match="Only school staff"):
        change_access(membership.id, AccessAction(**{**action.model_dump(), "role":"super_admin"}), db, ctx)
    assert change_access(membership.id, action, db, ctx)["active"] is False
    with pytest.raises(HTTPException, match="Access changed"):
        change_access(membership.id, action, db, ctx)
    changes = directory(db, ctx)["history"]
    assert len(changes) == 1 and changes[0]["subject_id"] == target.id
    assert changes[0]["details"]["reason"] == "Job change"


def test_platform_status_api_and_audit(workspace):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routes.workspace_access import router
    from database.session import get_db
    from utils.auth.tokens import get_current_user
    db, user, (a, b), _ = workspace
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: user
    base = f"/platform/schools/{a.id}"
    data = dict(active=False, verified=True, expected_active=True, expected_verified=False,
                reason="Registration confirmed, pending opening")
    with TestClient(app) as client:
        assert client.get("/platform/schools").status_code == 403
        assert client.patch(base, json=data).status_code == 403
        user.role = "super_admin"
        db.flush()
        assert client.get("/platform/schools").status_code == 200
        assert client.patch(base, json=data).json()["active"] is False
        assert client.patch(base, json=data).status_code == 409
        changes = client.get(base + "/history").json()
        assert changes[0]["details"]["reason"] == data["reason"]
        assert b.is_active


def test_websocket_sends_only_to_authorized_workspace():
    from unittest.mock import AsyncMock
    from utils.convex import current_school_id
    from utils.school_context import SchoolContext
    from ws.connection_manager import ConnectionManager
    manager = ConnectionManager()
    a, b = uuid4(), uuid4()
    allowed, other, unauthorized = AsyncMock(), AsyncMock(), AsyncMock()
    for socket, school, role in [(allowed, a, "bursar"), (other, b, "bursar"), (unauthorized, a, "teacher")]:
        asyncio.run(manager.connect(socket, SchoolContext(school, role, uuid4())))
    token = current_school_id.set(str(a))
    try:
        asyncio.run(manager.broadcast({"event":"PAYMENT_COMPLETED", "channel":"finance", "data":{"student":"private"}}))
    finally:
        current_school_id.reset(token)
    allowed.send_json.assert_awaited_once_with({"event":"PAYMENT_COMPLETED", "channel":"finance"})
    other.send_json.assert_not_awaited()
    unauthorized.send_json.assert_not_awaited()


def test_private_materials_and_school_scoped_payroll(workspace):
    from database.multi_tenant_school_management.models import LearningMaterial, Employee
    from database.session import bind_school
    db, user, (a, b), _ = workspace
    source, other = a.id, b.id
    bind_school(db, source)
    db.add(Employee(school_id=source, employee_number=uuid4().hex[:10]))
    db.add(LearningMaterial(school_id=source, body="Lesson content", title="Private"))
    db.add(LearningMaterial(school_id=source, body="Lesson content", title="Shared", visibility="public", moderation_status="approved"))
    db.commit()
    assert db.query(Employee).count() == 1
    conn = db.get_bind()
    db.close()
    with SessionLocal(bind=conn, join_transaction_mode="create_savepoint") as second:
        bind_school(second, other)
        assert second.query(Employee).count() == 0
        assert second.query(LearningMaterial).one().title == "Shared"


def test_no_unprotected_school_owned_tables(workspace):
    db, *_ = workspace
    # users.school_id is a legacy profile preference. Users, schools and the
    # grade catalog are shared. Membership is the source of school permissions.
    unprotected = db.scalars(text("""
        SELECT c.relname FROM pg_class c JOIN pg_attribute a ON a.attrelid=c.oid
        WHERE c.relnamespace='public'::regnamespace AND c.relkind='r'
        AND a.attname IN ('school_id', 'source_school_id', 'destination_school_id')
        AND c.relname <> 'users'
        AND NOT (c.relforcerowsecurity AND row_security_active(c.oid))
    """)).all()
    assert unprotected == []
    tables = db.scalars(text("""SELECT relname FROM pg_class
        WHERE relnamespace='public'::regnamespace AND relforcerowsecurity""")).all()
    assert {"persons", "students", "student_enrollments", "student_attendance",
            "fee_payments", "fee_invoices", "employee_payrolls", "student_transfers",
            "school_memberships", "tutor_access_log"}.issubset(tables)
    for table in tables:
        # Compile each policy on the restricted connection to detect circular policies.
        db.execute(text('SELECT 1 FROM "' + table.replace('"', '""') + '" LIMIT 1'))


def test_report_card_rejects_unrelated_learner(workspace):
    from routes.academic_core import report_card
    from utils.school_context import SchoolContext
    db, user, (a, b), _ = workspace
    with pytest.raises(HTTPException) as denied:
        report_card(uuid4(), uuid4(), db, SchoolContext(a.id, "student", user.id))
    assert denied.value.status_code == 403


def test_database_rejects_cross_school_write_and_missing_context(workspace):
    db, user, (a, b), _ = workspace
    with pytest.raises(ProgrammingError), db.begin_nested():
        db.execute(text("INSERT INTO employees (id,school_id,employee_number) VALUES (:id,:school,'fixture')"),
                   {"id":uuid4(),"school":a.id})
    select_school(db, user, a)
    with pytest.raises(ProgrammingError), db.begin_nested():
        db.execute(text("INSERT INTO employees (id,school_id,employee_number) VALUES (:id,:school,'other')"),
                   {"id":uuid4(),"school":b.id})


def test_dashboard_counts_use_selected_school(workspace):
    from routes.portal import my_portal
    from utils.school_context import SchoolContext
    db, user, (a, b), _ = workspace
    context = select_school(db, user, b)
    overview = my_portal(db, context)
    assert overview["portal"] == "management"
    assert overview["school_id"] == b.id
    assert overview["teachers"] == overview["classes"] == overview["active_students"] == 0
    assert my_portal(db, SchoolContext(b.id, "cashier", user.id)) == {"portal":"staff","role":"cashier"}
    with pytest.raises(HTTPException, match="No active enrolment"):
        my_portal(db, SchoolContext(b.id, "student", user.id))


def test_school_registration_flows_and_wrong_workspace(workspace):
    from database.multi_tenant_school_management.models import Grade
    from database.multi_tenant_school_management.schemas.class_schema import ClassCreate
    from routes.class_route import create_class
    from database.multi_tenant_school_management.schemas.student import StudentCreate
    from database.multi_tenant_school_management.schemas.teacher import TeacherCreate
    from routes.students import create_student
    from routes.teacher import create_teacher
    from routes.portal import my_portal
    from utils.school_context import SchoolContext
    db, user, (a, b), _ = workspace
    ctx = select_school(db, user, b)
    grade = Grade(name=uuid4().hex[:9])
    db.add(grade)
    db.flush()
    payload = ClassCreate(name=uuid4().hex[:9], grade_id=grade.id, school_id=b.id)
    with pytest.raises(HTTPException) as conflict:
        asyncio.run(create_class(payload.model_copy(update={"school_id":a.id}), db, ctx))
    assert conflict.value.status_code == 409
    room = asyncio.run(create_class(payload, db, ctx))

    def profile(role):
        return dict(username=role, email=f"{uuid4()}@example.org", role=role, password="",
                    school_id=b.id, person=dict(first_name="Test", last_name=role,
                    gender="female", date_of_birth="2000-02-02", nationality="Mosotho"))
    teacher = TeacherCreate(school_id=b.id, user=profile("teacher"))
    with pytest.raises(HTTPException) as denied:
        asyncio.run(create_teacher(teacher.model_copy(update={"school_id":a.id}), db, ctx))
    assert denied.value.status_code == 409
    created = asyncio.run(create_teacher(teacher, db, ctx))
    assert created.user.person.first_name == "Test"
    student = StudentCreate(admission_number=uuid4().hex[:9], class_id=room.id, user=profile("student"))
    learner = create_student(student, db, ctx)
    assert my_portal(db, ctx)["active_students"] == 1
    assert my_portal(db, ctx)["teachers"] == 1
    assert my_portal(db, SchoolContext(b.id, "student", learner.id))["name"] == "Test student"
