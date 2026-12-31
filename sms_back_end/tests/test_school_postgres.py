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
        assert original.query(StudentEnrollment).one().departure_identity["name"] == "Test Learner"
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
    data = dict(active=False, expected_active=True, expected_verified=False,
                reason="Temporary suspension")
    with TestClient(app) as client:
        assert client.get("/platform/schools").status_code == 403
        assert client.patch(base, json=data).status_code == 403
        user.role = "super_admin"
        db.flush()
        assert client.get("/platform/schools").status_code == 200
        assert client.patch(base, json=dict(data, verified=True)).status_code == 422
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


def test_packages_support_and_expiry(workspace):
    from routes.school_services import (Subscription, subscribe, Message, request_support, answer, services)
    db, user, (a, b), _ = workspace
    ctx = select_school(db, user, b)
    sub = Subscription(package="Custom", modules={"reports"}, version=0, expires=None, reason="test package")
    assert subscribe(b.id, sub, db, user)["version"] == 1
    with pytest.raises(HTTPException, match="changed"):
        subscribe(b.id, sub, db, user)

    def visit(path):
        req = Request(dict(type="http", path=path, headers=[(b"x-school-id", str(b.id).encode())]))
        asyncio.run(get_school_context(req, db, user))

    visit("/reports/export")
    with pytest.raises(HTTPException, match="subscription"):
        visit("/lms/classes")
    subscribe(b.id, Subscription(package="Complete", modules={"reports", "learning", "operations"},
                                 version=1, expires="2020-01-01", reason="expiry"), db, user)
    with pytest.raises(HTTPException, match="subscription"):
        visit("/reports/export")
    ticket = request_support(Message(message="Help with setup"), db, ctx)["id"]
    assert not services(db, a.id)["tickets"]
    answer(b.id, ticket, Message(message="Resolved"), db, user)
    assert services(db, b.id)["tickets"][0]["reply"] == "Resolved"
    with pytest.raises(HTTPException, match="No open"):
        answer(b.id, ticket, Message(message="Duplicate"), db, user)


def test_calendar_roster_capacity_and_roll(workspace, monkeypatch):
    from datetime import date
    from decimal import Decimal
    from routes.school_setup import configure, Setup, options
    from routes.register import classes, roster, mark, Roll, move, Move
    from routes.academic_core import TeachingAssignmentCreate, create_teaching_assignment
    from routes.students import create_student
    from routes.teacher import create_teacher
    from database.multi_tenant_school_management.schemas.student import StudentCreate
    from database.multi_tenant_school_management.schemas.teacher import TeacherCreate
    from database.multi_tenant_school_management.models import Grade, Subject
    from utils.school_context import SchoolContext
    db, user, (a, b), _ = workspace
    ctx = select_school(db, user, b)
    db.add_all([Grade(name=uuid4().hex), Subject(name=uuid4().hex)])
    db.flush()
    catalog = options(db, ctx)
    from utils.school_date import school_today
    today = school_today(db, b.id)
    dates = dict(start_date=today.replace(month=1, day=1), end_date=today.replace(month=12, day=31))
    config = Setup(school_id=b.id, calendar=dict(name="Year", **dates, terms=[dict(name="First", **dates)]),
                   classes=[dict(grade_id=catalog["grades"][0]["id"], name=uuid4().hex,
                                 capacity=1, subjects=[catalog["subjects"][0]["id"]]) for _ in range(2)])
    with pytest.raises(HTTPException, match="changed"):
        configure(config.model_copy(update={"school_id": a.id}), db, ctx)
    configure(config, db, ctx)
    data = classes(db, ctx)
    src, dest = [r["id"] for r in data["rooms"]]

    def profile(role):
        return dict(username=role, email=f"{uuid4()}@example.org", role=role, password="",
                    school_id=b.id, person=dict(first_name="Test", last_name=role,
                    gender="female", date_of_birth="2000-02-02", nationality="Mosotho"))
    teacher = asyncio.run(create_teacher(TeacherCreate(school_id=b.id, user=profile("teacher")), db, ctx))
    assignment = TeachingAssignmentCreate(teacher_id=teacher.id, class_id=dest,
        subject_id=data["subjects"][0]["id"], academic_year_id=data["year"])
    from routes import records
    faculty = records.Settings(school_id=b.id,revision=0,restrict_teaching=True,
                                departments={"Sciences":[assignment.subject_id]})
    records.configure(faculty,db,ctx)
    with pytest.raises(HTTPException,match="department"):
        create_teaching_assignment(assignment,db,ctx)
    records.save("teacher",teacher.id,records.Profile(school_id=b.id,revision=0,settings_revision=1,
                 values={},departments=["Sciences"],subjects=[assignment.subject_id]),db,ctx)
    classes_assignment = create_teaching_assignment(assignment, db, ctx)
    with pytest.raises(HTTPException, match="already"):
        create_teaching_assignment(assignment, db, ctx)
    staff = SchoolContext(b.id, "teacher", teacher.user_id)
    from routes.portal import my_portal
    for role in ("teacher","class_teacher"):
        home = my_portal(db, SchoolContext(b.id, role, teacher.user_id))
        assert home["portal"] == "teacher"
        course, = home["teaching_assignments"]
        assert course["class_id"] == dest and course["subject_id"] == assignment.subject_id
        assert course["terms"][0]["name"] == "First"
    assert [r["id"] for r in classes(db, staff)["rooms"]] == [dest]
    with pytest.raises(HTTPException, match="assigned"):
        roster(src, today, db, staff)
    from routes.academic_core import get_configuration, save_configuration
    from routes.service.student_number import StudentAdmissionNumberService as Numbers
    from utils.school_policy import NumberFormat, Holiday, Promotion
    config = get_configuration(db, ctx)
    config.rules.numbering = NumberFormat(prefix="ICT-", year=False, digits=5)
    save_configuration(config, db, ctx)
    number = Numbers.generate_admission_number(db, b.id)
    assert number.startswith("ICT-") and len(number) == 9
    with pytest.raises(HTTPException, match="Reserve"):
        Numbers.claim(db, a.id, number)
    with pytest.raises(HTTPException, match="Reserve"):
        Numbers.claim(db, b.id, "OTHER")
    def enrol():
        return create_student(StudentCreate(admission_number=number, class_id=src,
                                            user=profile("student")), db, ctx)
    student = enrol()
    assert student.admission_number == number
    with pytest.raises(HTTPException, match="Reserve"):
        Numbers.claim(db, b.id, number)
    with pytest.raises(HTTPException, match="full"):
        enrol()
    row = roster(src, today, db, ctx)[0]
    move(src, Move(destination=dest, enrollment=row["enrollment"]), db, ctx)
    assert roster(src, today, db, ctx) == []
    with pytest.raises(HTTPException, match="changed"):
        mark(dest, Roll(day=today, marks={student.id:"present", uuid4():"absent"}), db, staff)
    roll = Roll(day=today, marks={student.id:"late"})
    from routes.academic_core import save_configuration, get_configuration
    policy = get_configuration(db, ctx)
    excluded = [d for d in range(1, 8) if d != today.isoweekday()]
    policy.rules.attendance_days = excluded
    policy.rules.exam_days = excluded
    from utils.school_policy import Band
    policy.rules.grades = [Band(minimum=0, label="Developing"), Band(minimum=90, label="Excellent")]
    policy.rules.report_title = "Progress"
    policy = save_configuration(policy, db, ctx)
    with pytest.raises(HTTPException, match="weekday"):
        mark(dest, roll, db, staff)
    policy.rules.attendance_days = [today.isoweekday()]
    policy.rules.holidays = [Holiday(name="Founders Day", start=today, end=today)]
    policy = save_configuration(policy, db, ctx)
    from routes.academic_core import holidays
    assert holidays(db, staff)[0].name == "Founders Day"
    with pytest.raises(HTTPException, match="Founders Day"):
        mark(dest, roll, db, staff)
    policy.rules.holidays = []
    save_configuration(policy, db, ctx)
    assert mark(dest, roll, db, staff)["recorded"] == 1
    assert roster(dest, today, db, staff)[0]["status"] == "late"
    with pytest.raises(HTTPException, match="changed"):
        mark(dest, roll, db, staff)
    from routes.student_attendance import get_all_student_attendance, attendance_dashboard_kpi
    from routes.academic_core import (AssessmentCreate, ResultUpsert, create_assessment,
        publish_assessment, upsert_assessment_result, report_card, AcademicTerm)
    assert len(get_all_student_attendance(db, staff)) == 1
    assert attendance_dashboard_kpi(db, staff)["summary"]["late"] == 1
    outsider = SchoolContext(b.id, "teacher", user.id)
    assert not get_all_student_attendance(db, outsider)
    term = db.query(AcademicTerm).filter_by(school_id=b.id).one()
    test = AssessmentCreate(academic_year_id=data["year"], term_id=term.id, class_id=dest,
        subject_id=assignment.subject_id, title="Exam", max_score=50, assessment_date=today)
    with pytest.raises(HTTPException, match="publish"):
        create_assessment(test.model_copy(update={"is_published":True}), db, staff)
    with pytest.raises(HTTPException, match="weekday"):
        create_assessment(test.model_copy(update={"assessment_type":"exam"}), db, staff)
    exam = create_assessment(test, db, staff)
    score = ResultUpsert(student_id=student.id, score=45)
    with pytest.raises(HTTPException, match="assignment"):
        upsert_assessment_result(exam.id, score, db, outsider)
    upsert_assessment_result(exam.id, score, db, staff)
    assert report_card(student.id, term.id, db, ctx)["overall_percentage"] is None
    from routes.academic_core import (report_pdf, mark_sheet, change_term, list_assessments,
        TimetableEntryCreate, create_timetable_entry, remove_period)
    assert mark_sheet(exam.id,db,staff)[0]["score"] == "45.00"
    assert list_assessments(db=db,context=outsider)==[]
    with pytest.raises(HTTPException,match="outstanding"):
        change_term(term.id,"close",db,ctx)
    slot = TimetableEntryCreate(academic_year_id=data["year"],term_id=term.id,
        teaching_assignment_id=classes_assignment.id,day_of_week=1,start_time="08:00",end_time="09:00",room="Lab")
    from routes import rooms
    from datetime import timedelta
    monday = term.start_date + timedelta(days=(-term.start_date.weekday()) % 7)
    period = create_timetable_entry(slot,db,ctx)
    assert "Lab" in rooms.calendar(monday,db,ctx)["unconfirmed"]
    lab = rooms.save_room(rooms.Room(school_id=b.id,name="LAB",revision=0,capacity=10,facilities=["Sink"]),db,ctx)["id"]
    other_room = rooms.save_room(rooms.Room(school_id=b.id,name="Library",revision=0),db,ctx)["id"]
    assert not rooms.calendar(monday,db,ctx)["unconfirmed"]
    with pytest.raises(HTTPException):
        rooms.save_room(rooms.Room(school_id=a.id,name="Wrong school",revision=0),db,ctx)
    with pytest.raises(HTTPException):
        rooms.manage(staff)
    reserve = rooms.Booking(school_id=b.id,revision=0,day=monday,starts="08:00",ends="09:00",
                            room=lab,size=10,purpose="Interview")
    with pytest.raises(HTTPException,match="Weekly"):
        rooms.book(reserve,db,ctx)
    with pytest.raises(HTTPException,match="Weekly"):
        rooms.book(reserve.model_copy(update=dict(room=other_room,assignment=classes_assignment.id)),db,ctx)
    later = rooms.Booking(**{**reserve.model_dump(),"starts":"09:00","ends":"10:00"})
    with pytest.raises(HTTPException,match="capacity"):
        rooms.book(later.model_copy(update=dict(size=11)),db,ctx)
    booking=rooms.book(later,db,ctx)["id"]
    assert rooms.calendar(monday,db,ctx)["bookings"][0]["id"] == booking
    with pytest.raises(HTTPException,match="reserved"):
        rooms.book(later,db,ctx)
    with pytest.raises(HTTPException,match="reserved"):
        create_timetable_entry(slot.model_copy(update=dict(start_time=later.starts,end_time=later.ends)),db,ctx)
    moved = later.model_copy(update=dict(id=booking,revision=1,day=monday+timedelta(days=1)))
    rooms.book(moved,db,ctx)
    assert not rooms.calendar(monday,db,ctx)["bookings"]
    with pytest.raises(HTTPException,match="changed"):
        rooms.book(moved,db,ctx)
    rooms.cancel(rooms.Change(id=booking,revision=2,school_id=b.id),db,ctx)
    with pytest.raises(HTTPException,match="already"):
        create_timetable_entry(slot,db,ctx)
    from routes.portal import _family_snapshot
    snapshot = _family_snapshot(db, ctx, student.id)
    assert snapshot["attendance_days"] == [{"date":today, "status":"late"}]
    assert snapshot["results"] == []
    from routes import schedule
    occurrence=schedule.Occurrence(school_id=b.id,period=period.id,original=monday)
    change=later.model_copy(update=dict(period=period.id,original=monday,assignment=classes_assignment.id,
                                        day=monday+timedelta(days=1)))
    moved_id=rooms.book(change,db,ctx)["id"]
    assert not schedule.daily(monday,None,db,staff)["events"]
    assert schedule.daily(change.day,None,db,staff)["events"][0]["kind"]=="Rescheduled lesson"
    assert schedule.daily(monday+timedelta(days=7),None,db,staff)["events"][0]["kind"]=="Lesson"
    with pytest.raises(HTTPException):
        rooms.book(change,db,ctx)
    with pytest.raises(HTTPException):
        remove_period(period.id,db,ctx)
    rooms.cancel(rooms.Change(school_id=b.id,id=moved_id,revision=1),db,ctx)
    blocked=rooms.book(reserve,db,ctx)["id"]
    with pytest.raises(HTTPException,match="reserved"):
        schedule.restore(occurrence,db,ctx)
    rooms.cancel(rooms.Change(school_id=b.id,id=blocked,revision=1),db,ctx)
    schedule.restore(occurrence,db,ctx)
    schedule.skip(occurrence,db,ctx)
    assert not rooms.calendar(monday,db,ctx)["lessons"]
    schedule.restore(occurrence,db,ctx)
    config=schedule.Rules(school_id=b.id,revision=0,show_assessments=True)
    schedule.configure(config,db,ctx)
    with pytest.raises(HTTPException):
        schedule.configure(config,db,ctx)
    test_slot=later.model_copy(update=dict(assessment=exam.id,assignment=classes_assignment.id,day=today))
    reserved_id=rooms.book(test_slot,db,ctx)["id"]
    with pytest.raises(HTTPException,match="already reserved"):
        rooms.book(test_slot,db,ctx)
    assert any(x["kind"]=="Assessment" for x in schedule.daily(today,None,db,staff)["events"])
    with pytest.raises(HTTPException):
        schedule.daily(today,student.id,db,SchoolContext(b.id,"guardian",user.id))
    from database.multi_tenant_school_management.models import ParentStudent, Parent
    from database.session import bind_school
    with db.begin_nested() as tx:
        guardian=User(username="Family",email=f"{uuid4()}@example.org",role="parent",school_id=b.id)
        db.add(guardian)
        db.flush()
        db.add(Parent(id=guardian.id))
        db.flush()
        link=ParentStudent(school_id=b.id,parent_id=guardian.id,student_id=student.id)
        db.add(link)
        db.flush()
        parent_ctx=SchoolContext(b.id,"parent",guardian.id)
        child_ctx=SchoolContext(b.id,"student",student.id)
        events=schedule.daily(today,student.id,db,parent_ctx)["events"]
        assert events==schedule.daily(today,None,db,child_ctx)["events"]
        assert any(x["kind"]=="Assessment" for x in events)
        assert all("title" not in x and "purpose" not in x for x in events)
        db.delete(link)
        db.flush()
        with pytest.raises(HTTPException):
            schedule.daily(today,student.id,db,parent_ctx)
        tx.rollback()
    rooms.cancel(rooms.Change(school_id=b.id,id=reserved_id,revision=1),db,ctx)
    with SessionLocal(bind=db.get_bind(),join_transaction_mode="create_savepoint") as separate:
        bind_school(separate,a.id)
        assert not schedule.rules(separate,a.id).show_assessments
        assert not separate.scalar(text("SELECT count(*) FROM schedule_rules"))
        assert not separate.scalar(text("SELECT count(*) FROM school_rooms"))
    remove_period(period.id,db,ctx)
    from routes import learner_leave as leave, lesson_register as lessons
    assert lessons.read(dest,today,None,db,staff) is None
    first,second=[create_timetable_entry(slot.model_copy(update=dict(
        day_of_week=today.isoweekday(),start_time=later.starts.replace(hour=h),
        end_time=later.ends.replace(hour=h+1))),db,ctx) for h in (10,11)]
    cfg=leave.configure(leave.Rules(school_id=b.id,revision=0,locked_through=today,lessons=True,attendance_detail=True),db,ctx)
    assert len(lessons.read(dest,today,None,db,staff))==2
    def roll_for(t):
        return lessons.Roll(school_id=b.id,original=today,period=t.id,day=today,room=dest,
            assignment=classes_assignment.id,marks={student.id:dict(status="present",revision=0)})
    w=leave.ExceptionWindow(room=dest,day=today,scope="lesson",through=today,reason="Late submission")
    cfg.exceptions=[w]
    cfg=leave.configure(cfg,db,ctx)
    with pytest.raises(HTTPException,match="locked"):
        lessons.save(roll_for(first),db,staff)
    cfg.exceptions[0].teachers=True
    cfg=leave.configure(cfg,db,ctx)
    with pytest.raises(HTTPException,match="locked"):
        mark(dest,roll,db,staff)
    with pytest.raises(HTTPException):
        lessons.save(roll_for(first),db,outsider)
    for t in (first,second):
        assert lessons.save(roll_for(t),db,staff)["recorded"]==1
    with pytest.raises(HTTPException,match="changed"):
        lessons.save(roll_for(first),db,staff)
    assert len(get_all_student_attendance(db,staff))==1
    assert leave.monthly(dest,today,db,ctx)[0]["late"]==1
    assert leave.sheet(dest,today,db,ctx)["rows"][0]["days"][str(today)] == "late"
    assert all(str(today) not in row["days"] for row in leave.sheet(src,today,db,ctx)["rows"]
               if row["id"] == student.id)
    assert all(i["rows"][0]["status"]=="present" for i in lessons.read(dest,today,None,db,staff))
    with pytest.raises(HTTPException,match="recorded"):
        remove_period(first.id,db,ctx)
    with SessionLocal(bind=db.get_bind(),join_transaction_mode="create_savepoint") as separate:
        bind_school(separate,a.id)
        assert not separate.scalar(text("SELECT count(*) FROM lesson_attendance"))
    assert classes(db,staff)["lessons"] and my_portal(db,staff)["lessons"]
    with pytest.raises(HTTPException,match="locked"):
        leave.unlocked(cfg,today,db,src,staff,"lesson")
    with monkeypatch.context() as m:
        m.setattr(leave,"school_today",lambda *_:today+timedelta(days=1))
        with pytest.raises(HTTPException,match="locked"):
            lessons.save(roll_for(first),db,staff)
    cfg.exceptions=[w.model_copy(update={"scope":"daily"})]
    cfg=leave.configure(cfg,db,ctx)
    leave.unlocked(cfg,today,db,dest,ctx)
    from routes.register import Correction, correct
    correction=Correction(school_id=b.id,student=student.id,day=today,previous="late",status="present")
    assert roster(dest,today,db,ctx)[0]["correctable"]
    correct(dest,correction,db,ctx)
    with pytest.raises(HTTPException,match="changed"):
        correct(dest,correction,db,ctx)
    correct(dest,correction.model_copy(update={"previous":"present","status":"late"}),db,ctx)
    with pytest.raises(HTTPException,match="locked"):
        lessons.save(roll_for(first),db,ctx)
    cfg.exceptions=[]
    cfg.locked_through=None
    leave.configure(cfg,db,ctx)
    from routes import gradebook as gb
    from utils.school_policy import Gradebook
    settings=get_configuration(db,ctx)
    settings.rules.gradebook=Gradebook(moderation="independent",overrides=True,pass_mark=60,
        gpa=[dict(minimum=0,points=0),dict(minimum=90,points=4)],
        credits=dict(default=2,pass_mark=50),attendance=dict(weight=20,late=50))
    settings=save_configuration(settings,db,ctx)
    def decision(who=ctx,**kwargs):
        state=gb.review(exam.id,db,who)
        return gb.Decision(school_id=b.id,note="Review evidence",version=state["version"],sheet=state["sheet"],**kwargs)
    with pytest.raises(HTTPException,match="Review"):
        publish_assessment(exam.id,True,db,ctx)
    with pytest.raises(HTTPException):
        gb.review(exam.id,db,outsider)
    missing_test=test.model_copy(update={"title":"Unscored exam"})
    with pytest.raises(HTTPException,match="moderate"):
        create_assessment(missing_test.model_copy(update={"is_published":True}),db,ctx)
    with pytest.raises(HTTPException,match="School changed"):
        gb.decide(exam.id,"submit",decision().model_copy(update=dict(school_id=a.id)),db,ctx)
    gb.decide(exam.id,"submit",decision(),db,ctx)
    with pytest.raises(HTTPException,match="Another"):
        gb.decide(exam.id,"approve",decision(),db,ctx)
    gb.decide(exam.id,"return",decision(),db,ctx)
    stale=decision()
    with pytest.raises(HTTPException,match="reason"):
        upsert_assessment_result(exam.id,score.model_copy(update=dict(score=43)),db,ctx)
    gb.decide(exam.id,"override",decision(student=student.id,score=43),db,ctx)
    with pytest.raises(HTTPException,match="changed"):
        gb.decide(exam.id,"submit",stale,db,staff)
    changed=gb.review(exam.id,db,ctx)["history"][0]
    assert changed["kind"]=="override" and changed["change"]["after"]=="43"
    upsert_assessment_result(exam.id,score,db,staff)
    gb.decide(exam.id,"submit",decision(staff),db,staff)
    with pytest.raises(HTTPException,match="Another"):
        gb.decide(exam.id,"approve",decision(),db,ctx)
    settings.rules.gradebook.moderation="manager"
    settings=save_configuration(settings,db,ctx)
    gb.decide(exam.id,"submit",decision(staff),db,staff)
    gb.decide(exam.id,"approve",decision(),db,ctx)
    upsert_assessment_result(exam.id,score.model_copy(update=dict(remarks="Checked")),db,staff)
    with pytest.raises(HTTPException,match="Review"):
        publish_assessment(exam.id,True,db,ctx)
    gb.decide(exam.id,"submit",decision(staff),db,staff)
    gb.decide(exam.id,"approve",decision(),db,ctx)
    publish_assessment(exam.id, True, db, ctx)
    with pytest.raises(HTTPException,match="locked"):
        gb.decide(exam.id,"override",decision(student=student.id,score=40),db,ctx)
    card=report_card(student.id,term.id,db,ctx)
    assert card["overall_percentage"]==82 and card["gpa"]==4 and card["credits"]["earned"]==2
    assert card["attendance_contribution"]["days"]==1
    assert gb.reports(dest,term.id,None,db,ctx)["reports"]["Class positions"][0]["position"]==1
    assert gb.reports(dest,term.id,None,db,ctx)["reports"]["Subject performance"][0]["pass rate (%)"]==100
    assert _family_snapshot(db,ctx,student.id)["reports"][0]["average"]==82
    key=gb.capture(dest,term.id,gb.Command(school_id=b.id,note="First issue"),db,ctx)["id"]
    settings.rules.gradebook=Gradebook()
    save_configuration(settings,db,ctx)
    frozen=gb.reports(dest,term.id,key,db,ctx)["reports"]
    assert len(frozen)==5 and frozen["Term register"][0]["average"]==82
    assert gb.reports(dest,term.id,None,db,ctx)["reports"]["Term register"][0]["average"]==90
    with SessionLocal(bind=db.get_bind(),join_transaction_mode="create_savepoint") as separate:
        bind_school(separate,a.id)
        assert not separate.scalar(text("SELECT count(*) FROM grade_events"))
    assert _family_snapshot(db,ctx,student.id)["results"][0]["score"] == 45
    card = report_card(student.id, term.id, db, ctx)
    assert card["overall_percentage"] == 90
    assert card["overall_grade"] == card["subjects"][0]["grade"] == "Excellent"
    assert card["report_title"] == "Progress"
    from routes.portal import my_portal
    learner = SchoolContext(b.id, "student", student.id)
    from routes import lms
    monkeypatch.setattr(lms, "notify_user", lambda *args, **kwargs: None)
    from routes import learning_paths as paths
    subject = assignment.subject_id
    assert not paths.manage(dest, subject, db, ctx)["enabled"]
    assert not paths.mine(db, learner)["enabled"]
    steps = []
    for title in ("Introduction", "Revision"):
        lesson = lms.create_lesson(lms.LessonCreate(class_id=dest, subject_id=subject, title=title), db, staff)
        lms.publish_lesson(lesson.id, db, staff)
        steps.append(lesson.id)
    plan = paths.Path(school_id=b.id, room=dest, subject=subject, title="Unit one",
                      published=False, ordered=True, steps=steps)
    settings = get_configuration(db, ctx)
    settings.rules.learning_paths = True
    settings = save_configuration(settings, db, ctx)
    with pytest.raises(HTTPException, match="editing"):
        paths.save(plan, db, staff)
    settings.rules.teacher_paths = True
    save_configuration(settings, db, ctx)
    with pytest.raises(HTTPException, match="assigned"):
        paths.manage(dest, subject, db, outsider)
    with pytest.raises(HTTPException, match="distinct"):
        paths.save(plan.model_copy(update={"steps": steps[:1]*2}), db, staff)
    draft_path = paths.save(plan, db, staff)
    assert not paths.mine(db, learner)["paths"]
    plan = plan.model_copy(update=dict(draft_path, published=True))
    published = paths.save(plan, db, staff)
    with pytest.raises(HTTPException, match="changed"):
        paths.save(plan, db, staff)
    work = paths.mine(db, learner)
    mark = paths.Completion(**published, school_id=b.id, placement=work["placement"], lesson=steps[1])
    with pytest.raises(HTTPException, match="earlier"):
        paths.complete(mark, db, learner)
    with pytest.raises(HTTPException, match="unavailable"):
        paths.complete(mark.model_copy(update={"school_id":a.id}), db, learner)
    for step in [*steps, steps[0]]:
        paths.complete(mark.model_copy(update={"lesson":step}), db, learner)
    assert paths.mine(db, learner)["paths"][0]["done"] == steps
    assert paths.manage(dest, subject, db, staff)["paths"][0]["progress"][0]["count"] == 2
    paths.save(plan.model_copy(update=dict(published, published=False)), db, ctx)
    assert not paths.mine(db, learner)["paths"]
    with pytest.raises(HTTPException, match="changed"):
        paths.complete(mark, db, learner)
    flexible = paths.save(plan.model_copy(update=dict(id=None, revision=0, ordered=False)), db, ctx)
    paths.complete(mark.model_copy(update=flexible), db, learner)
    assert paths.mine(db, learner)["paths"][0]["done"] == [steps[1]]
    settings = get_configuration(db, ctx)
    settings.rules.learning_paths = False
    settings.rules.teacher_paths = False
    save_configuration(settings, db, ctx)
    assert not paths.mine(db, learner)["enabled"]
    with pytest.raises(HTTPException, match="unavailable"):
        paths.complete(mark.model_copy(update=flexible), db, learner)
    with SessionLocal(bind=db.get_bind(),join_transaction_mode="create_savepoint") as separate:
        bind_school(separate,a.id)
        assert not separate.scalar(text("SELECT count(*) FROM learning_paths"))
        assert not separate.scalar(text("SELECT count(*) FROM lesson_progress"))
    task = lms.create_assignment(lms.AssignmentCreate(
        class_id=dest, subject_id=assignment.subject_id, title="Practice", instructions="Show working"), db, staff)
    lms.publish_assignment(task.id, db, staff)
    lms.submit_assignment(task.id, lms.SubmissionCreate(answer_text="Step one"), db, learner)
    draft = lms.create_assignment(lms.AssignmentCreate(
        class_id=dest, subject_id=assignment.subject_id, title="Draft", instructions="Unreleased"), db, staff)
    for role in ("student", "prefect"):
        view = my_portal(db, SchoolContext(b.id, role, student.id))
        assert view["portal"] == "student" and view["admission_number"] == number
        assert view["assignments"] == [task] and view["submissions"][0].answer_text == "Step one"
        assert view["submissions"][0].student_id == student.id
        assert view["subjects"][str(assignment.subject_id)]
        assert view["results"][0]["score"] == 45 and "statement" not in view
        assert view["attendance_days"] == [{"date": today, "status": "late"}]
    with pytest.raises(HTTPException, match="active enrolment"):
        my_portal(db, SchoolContext(b.id, "student", user.id))
    assert set(lms.list_assignments(dest, db, staff)) == {task, draft}
    assert lms.list_submissions(task.id, db, staff)[0]["learner"] == "Test student"
    assert len(my_portal(db, staff)["pending_marking"]) == 1
    classes_assignment.is_active = False
    db.flush()
    assert not lms.list_assignments(dest, db, staff)
    assert not my_portal(db, staff)["pending_marking"]
    with pytest.raises(HTTPException, match="not assigned"):
        lms.list_submissions(task.id, db, staff)
    classes_assignment.is_active = True
    db.flush()
    assert report_pdf(student.id, term.id, db, learner).body.startswith(b"%PDF")
    with pytest.raises(HTTPException,match="denied"):
        report_pdf(student.id, term.id, db, SchoolContext(b.id,"parent",user.id))
    assert my_portal(db,learner)["attendance"]=={"late":1}
    assert my_portal(db,learner)["reports"][0]["id"]==term.id
    with pytest.raises(HTTPException, match="locked"):
        upsert_assessment_result(exam.id, score, db, staff)
    exercise_report_review(db, ctx, learner, staff, classes_assignment, term, a)
    from routes import quiz
    monkeypatch.setattr(quiz,"notify_user",lambda *args,**kwargs:None)
    online = create_assessment(test.model_copy(update={"title":"Online","assessment_type":"quiz"}), db, staff)
    with pytest.raises(HTTPException,match="full assessment"):
        quiz.open_quiz(online.id,db,ctx)
    question = quiz.add_quiz_question(online.id,quiz.QuizQuestionCreate(
        prompt="Half of ten",topic_key="Fractions",correct_answer="5",points=50),db,staff)
    quiz.open_quiz(online.id,db,ctx)
    assert quiz.available_quizzes(db, learner)[0]["id"] == online.id
    safe = quiz.get_quiz(online.id, db, learner)["questions"][0]
    assert "correct_answer" not in safe and "explanation" not in safe
    attempt=quiz.start_attempt(online.id,db,learner)
    assert quiz.start_attempt(online.id,db,learner).id==attempt.id
    config = get_configuration(db, ctx)
    config.rules.weights = {"test": 40, "quiz": 60}
    config.rules.promotion = Promotion(average=96, pass_mark=80, subjects=1)
    config.rules.template = "detailed"
    config.rules.signature = "Principal"
    save_configuration(config, db, ctx)
    assert report_card(student.id, term.id, db, ctx)["promotion"] == "Incomplete"
    submitted=quiz.submit_attempt(attempt.id,quiz.AttemptSubmission(responses={str(question.id):"5"}),db,learner)
    assert submitted.score==50 and submitted.status=="graded"
    assert online.quiz_open and not online.is_published
    assert mark_sheet(online.id, db, staff)[0]["source"] == "quiz"
    assert not any(r["title"] == "Online" for r in my_portal(db, learner)["results"])
    publish_assessment(online.id,True,db,ctx)
    weighted = report_card(student.id, term.id, db, ctx)
    assert weighted["overall_percentage"] == 96 and weighted["promotion"] == "Eligible"
    assert weighted["signature"] == "Principal" and weighted["template"] == "detailed"
    assert report_pdf(student.id, term.id, db, learner).body.startswith(b"%PDF")
    with pytest.raises(HTTPException,match="locked"):
        quiz.start_attempt(online.id,db,learner)
    linked = task.assessment_id
    assert linked and lms.publish_assignment(task.id, db, staff).assessment_id == linked
    first = lms.list_submissions(task.id, db, staff)[0]["id"]
    lms.grade_submission(first, lms.GradeSubmission(score=70), db, staff)
    later = lms.submit_assignment(task.id, lms.SubmissionCreate(answer_text="Revised"), db, learner)
    with pytest.raises(HTTPException, match="Finish marking"):
        publish_assessment(linked, True, db, ctx)
    lms.grade_submission(later.id, lms.GradeSubmission(score=80), db, staff)
    lms.grade_submission(first, lms.GradeSubmission(score=95), db, staff)
    synced, = mark_sheet(linked, db, staff)
    assert synced["score"] == "80.00" and synced["source"] == "assignment"
    with pytest.raises(HTTPException, match="original"):
        upsert_assessment_result(linked, score, db, staff)
    assert my_portal(db, learner)["reports"][0]["average"] == 96
    publish_assessment(linked, True, db, ctx)
    with pytest.raises(HTTPException, match="locked"):
        lms.grade_submission(later.id, lms.GradeSubmission(score=10), db, staff)
    config = get_configuration(db, ctx)
    config.rules.weights = {"assignment": 40, "quiz": 60}
    save_configuration(config, db, ctx)
    card = report_card(student.id, term.id, db, learner)
    assert card["overall_percentage"] == 92
    summary = my_portal(db, learner)["reports"][0]
    assert summary["average"] == 92 and summary["grade"] == card["overall_grade"]
    assert report_pdf(student.id, term.id, db, learner).body.startswith(b"%PDF")
    written = create_assessment(test.model_copy(update={"title": "Written", "assessment_type": "quiz",
                                                        "weight": Decimal("3")}), db, staff)
    questions = [quiz.add_quiz_question(written.id, quiz.QuizQuestionCreate(
        prompt=prompt, question_type="long_answer", points=25), db, staff)
        for prompt in ("Explain the method", "Give an example")]
    quiz.open_quiz(written.id, db, ctx)
    attempt = quiz.start_attempt(written.id, db, learner)
    quiz.submit_attempt(attempt.id, quiz.AttemptSubmission(
        responses={str(q.id): "A written answer" for q in questions}), db, learner)
    answers = quiz.assessment_attempts(written.id, db, staff)[0]["responses"]
    quiz.mark_response(answers[0]["id"], quiz.ManualMark(awarded_points=20), db, staff)
    assert not mark_sheet(written.id, db, staff)[0]["saved"]
    with pytest.raises(HTTPException, match="Finish marking"):
        publish_assessment(written.id, True, db, ctx)
    quiz.mark_response(answers[1]["id"], quiz.ManualMark(awarded_points=10), db, staff)
    assert mark_sheet(written.id, db, staff)[0]["score"] == "30.00"
    publish_assessment(written.id, True, db, ctx)
    # 40% assignment at 80, 60% quizzes at (100 + 3 * 60) / 4.
    final = report_card(student.id, term.id, db, learner)
    assert final["overall_percentage"] == 74 and final["overall_grade"] == "Developing"
    from utils.school_policy import QuizPolicy, PortfolioPolicy
    from datetime import timedelta as delta
    from decimal import Decimal as D
    rules = get_configuration(db, ctx)
    rules.rules.quizzes = QuizPolicy(minutes=3, attempts=2, basis="average", passing=50, until_pass=True)
    rules.rules.portfolio = PortfolioPolicy(enabled=True, skills=["Halves"], threshold=50, minimum=2)
    rules = save_configuration(rules, db, ctx)
    timed = create_assessment(test.model_copy(update={"title":"Timed","assessment_type":"quiz"}), db, staff)
    q = quiz.add_quiz_question(timed.id, quiz.QuizQuestionCreate(
        prompt="Half of six", topic_key="Halves", correct_answer="3", points=50), db, staff)
    quiz.open_quiz(timed.id, db, ctx)
    rules.rules.quizzes = QuizPolicy()
    save_configuration(rules, db, ctx)
    with pytest.raises(HTTPException, match="Start a timed"):
        quiz.get_quiz(timed.id, db, learner)
    first_try = quiz.start_attempt(timed.id, db, learner)
    assert first_try.deadline == first_try.started_at + delta(minutes=3)
    assert quiz.get_quiz(timed.id, db, learner)["policy"].attempts == 2
    with pytest.raises(HTTPException, match="Finish marking"):
        publish_assessment(timed.id, False, db, ctx)
    save = quiz.Draft(version=0, responses={q.id:"4"})
    quiz.save_draft(first_try.id, save, db, learner)
    with pytest.raises(HTTPException, match="newer draft"):
        quiz.save_draft(first_try.id, save, db, learner)
    assert quiz.start_attempt(timed.id, db, learner).draft[str(q.id)] == "4"
    first_try.deadline = first_try.started_at - delta(seconds=1)
    db.commit()
    with pytest.raises(HTTPException, match="expired"):
        quiz.save_draft(first_try.id, quiz.Draft(version=1,responses={q.id:"3"}), db, learner)
    late = quiz.submit_attempt(first_try.id, quiz.AttemptSubmission(responses={str(q.id):"3"}), db, learner)
    assert late.timed_out and late.score == 0 and late.passed is False
    with pytest.raises(HTTPException, match="has closed"):
        quiz.start_attempt(timed.id, db, learner, first_try.id)
    second = quiz.start_attempt(timed.id, db, learner)
    with pytest.raises(HTTPException, match="still running"):
        quiz.submit_attempt(second.id, quiz.AttemptSubmission(expired_only=True), db, learner)
    with pytest.raises(HTTPException, match="Cannot mark"):
        upsert_assessment_result(timed.id, score.model_copy(update={"score":None,"is_absent":True}), db, staff)
    quiz.save_draft(second.id, quiz.Draft(version=0,responses={q.id:"3"}), db, learner)
    second.deadline = second.started_at - delta(microseconds=1)
    db.commit()
    quiz.expire_due(db, b.id)
    quiz.expire_due(db, b.id)
    db.refresh(second)
    assert second.timed_out and second.score == 50 and second.grade_score == 25 and second.passed
    assert mark_sheet(timed.id, db, staff)[0]["score"] == "25.00"
    assert len(quiz.assessment_attempts(timed.id, db, staff)) == 2
    with pytest.raises(HTTPException, match="already been submitted"):
        quiz.start_attempt(timed.id, db, learner)
    assert not quiz.skills(None,None,db,learner)["learners"][0]["skills"]
    publish_assessment(timed.id, False, db, ctx)
    with pytest.raises(HTTPException, match="Published"):
        quiz.start_attempt(timed.id, db, learner)
    skill = quiz.skills(None,None,db,learner)["learners"][0]["skills"][0]
    assert skill["achieved"] and skill["percent"] == 50 and len(skill["evidence"]) == 2
    assert quiz.skills(dest,timed.subject_id,db,staff)["learners"][0]["skills"] == [skill]
    with pytest.raises(HTTPException, match="assigned"):
        quiz.skills(dest,timed.subject_id,db,outsider)
    for basis, expected in zip(["first","latest","best","average"], [7,5,9,7]):
        assert quiz.grade([D(7),D(9),D(5)],basis)==expected
    assert not quiz.eligible(QuizPolicy(attempts=None, passing=50, until_pass=True), [second])
    publish_assessment(timed.id, True, db, ctx)
    change_term(term.id,"activate",db,ctx)
    change_term(term.id,"close",db,ctx)
    with pytest.raises(HTTPException,match="closed"):
        create_timetable_entry(slot,db,ctx)


def test_setup_and_support_http_roles(workspace):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from database.session import get_db
    from routes import school_setup, school_services, register
    from utils.auth.tokens import get_current_user
    db, user, (a, b), _ = workspace
    app = FastAPI()
    for module in (school_setup, school_services, register):
        app.include_router(module.router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: user
    with TestClient(app, headers={"X-School-ID": str(b.id)}) as client:
        assert client.get("/workspace/setup").status_code == 200
        assert client.get("/workspace/register").json()["rooms"] == []
        assert client.post("/workspace/services/tickets", json={"message":"Help please"}).status_code == 201
        assert client.get("/workspace/services").json()["tickets"][0]["message"] == "Help please"
        assert client.get(f"/platform/schools/{b.id}/services").status_code == 403


def test_appoint_requires_existing_identity_and_never_overwrites(workspace):
    from routes.school_services import Appointment, appoint
    db, actor, (a, b), _ = workspace
    select_school(db, actor, b)
    target = User(auth_user_id=uuid4(), username="Test", email=f"{uuid4()}@example.org", role="teacher")
    db.add(target)
    db.flush()
    payload = Appointment(auth_user_id=target.auth_user_id, email=target.email, reason="School opened")
    with pytest.raises(HTTPException, match="Confirm"):
        appoint(b.id, payload.model_copy(update={"email":"other@example.org"}), db, actor)
    appoint(b.id, payload, db, actor)
    assert db.query(SchoolMembership).filter_by(school_id=b.id,user_id=target.id).one().role == "school_admin"
    with pytest.raises(HTTPException, match="Existing"):
        appoint(b.id, payload, db, actor)


def test_payroll_ledger_and_payslip(workspace):
    from decimal import Decimal
    from routes.finance_management.desk import salary, Salary, payroll, payslip
    from routes.finance_management.employee_managemen.service.payrol_service import EmployeePayrollService
    from routes.finance_management.employee_managemen.service.payment_allocation_service import EmployeePaymentService
    from database.multi_tenant_school_management.models import Employee
    db,user,(a,b),_ = workspace
    ctx = select_school(db,user,b)
    employee = Employee(school_id=b.id,employee_number="TEST")
    db.add(employee)
    db.flush()
    payload = Salary(basic_salary="1000",housing_allowance="120",tax_percentage="10",pension_percentage="5",expected=None)
    assert salary(employee.id,payload,db,ctx)["net_salary"] == Decimal("952.00")
    with pytest.raises(HTTPException,match="changed"):
        salary(employee.id,payload,db,ctx)
    generate = EmployeePayrollService.generate_payroll
    first = generate(db,employee.id,"January",2027)
    assert generate(db,employee.id,"01",2027).id == first.id
    pay = EmployeePaymentService.pay_employee
    pay(db,employee.id,400,"cash","PAY-1")
    assert first.balance == 552
    with pytest.raises(HTTPException, match="already"):
        pay(db,employee.id,400,"cash","pay-1")
    assert pay(db,employee.id,600,"cash","PAY-2")["remaining_credit"] == 48
    second = generate(db,employee.id,"2",2027)
    assert second.amount_paid == 48 and second.balance == 904
    assert len(payroll(db,ctx)["payments"]) == 2
    assert payslip(second.id,db,ctx).body.startswith(b"%PDF")
    from database.session import bind_school
    from utils.school_context import SchoolContext
    conn, other_id, payroll_id, actor = db.get_bind(), a.id, second.id, user.id
    db.close()
    with SessionLocal(bind=conn,join_transaction_mode="create_savepoint") as other:
        bind_school(other,other_id)
        other_ctx=SchoolContext(other_id,"school_admin",actor)
        assert payroll(other,other_ctx)["payrolls"]==[]
        with pytest.raises(HTTPException,match="not found"):
            payslip(payroll_id,other,other_ctx)


def test_billing_and_receipt(workspace, tmp_path, monkeypatch):
    from database.multi_tenant_school_management.models import academic_core  # Register enrolment foreign keys.
    from datetime import date
    from routes.finance_management.desk import fees,bill
    from routes.finance_management.feePayment import create_payment,receipt
    from database.finace_management.schemas.feePayment import FeePaymentCreate
    from database.multi_tenant_school_management.models import (
        Person, Student, StudentEnrollment, Grade, Class, SchoolClass,
        SchoolFeeConfiguration, FeePlan, FeePaymentAllocation
    )
    monkeypatch.chdir(tmp_path)
    db,user,(a,b),_ = workspace
    ctx = select_school(db,user,b)
    grade=Grade(name=uuid4().hex)
    config=SchoolFeeConfiguration(school_id=b.id, year_start=date(2027,1,1),year_end=date(2027,12,31),
                                  fee_structure="QUARTERLY")
    db.add_all([config,grade])
    db.flush()
    room=Class(grade_id=grade.id,name="A")
    db.add(room)
    db.flush()
    db.add(SchoolClass(school_id=b.id,class_id=room.id,capacity=10))
    db.add(FeePlan(feeConfig_id=config.id,grade_id=grade.id,name="Tuition",
                   first_quarter=100,second_quarter=100,third_quarter=100,fourth_quarter=100))
    db.add(Person(id=user.id,first_name="Test",last_name="Learner",gender="female",
                  date_of_birth=date(2010,1,1),nationality="Mosotho"))
    db.add(Student(id=user.id, admission_number=uuid4().hex,class_id=room.id))
    db.flush()
    db.add(StudentEnrollment(school_id=b.id,student_id=user.id,class_id=room.id,start_date=date.today()))
    db.commit()
    assert bill(user.id,db,ctx)["created"]==4
    with pytest.raises(HTTPException,match="already"):
        bill(user.id,db,ctx)
    data=FeePaymentCreate(amount_paid=125.25,student_id=user.id,payment_method="cash",reference="TEST-1")
    payment=asyncio.run(create_payment(data,db,ctx))
    assert receipt(payment.id,db,ctx).path.read_bytes().startswith(b"%PDF")
    from routes.finance_management import operations as ops
    with pytest.raises(HTTPException, match="disabled"):
        ops.ledger(db, ctx)
    ops.configure(ops.Settings(school_id=b.id, providers=["Cash"], statements=True,
                               export=True, debit="1010", credit="1200"), db, ctx)
    export = ops.ledger(db, ctx).body.decode().splitlines()
    assert len(export) == 3 and export[1].endswith("1010,125.25,") and export[2].endswith("1200,,125.25")
    assert ops.safe(" =SUM(1)") == "' =SUM(1)"
    check = ops.Statement(school_id=b.id, provider="Cash",
        rows=f"reference,amount,currency\nTEST-1,125.25,{b.currency}\nunknown,50.00,{b.currency}")
    assert [r["status"] for r in ops.compare(check, db, ctx)] == ["matched", "missing"]
    check.rows += f"\ntest-1,125.25,{b.currency}"
    assert ops.compare(check, db, ctx)[0]["status"] == "duplicate"
    with pytest.raises(HTTPException,match="already"):
        asyncio.run(create_payment(data,db,ctx))
    snapshot=fees(db,ctx)
    assert sum(i.balance for i in snapshot["invoices"])==274.75
    assert len(snapshot["payments"])==1
    asyncio.run(create_payment(data.model_copy(update={"amount_paid":300,"reference":"TEST-2"}),db,ctx))
    assert fees(db,ctx)["credits"][0].amount==25.25
    config.year_start,config.year_end=date(2028,1,1),date(2028,12,31)
    db.commit()
    bill(user.id,db,ctx)
    assert sum(i.amount_allocated for i in db.query(FeePaymentAllocation))==425.25
    assert not fees(db,ctx)["credits"]
    from database.session import bind_school
    from utils.school_context import SchoolContext
    conn, other_id, receipt_id, actor = db.get_bind(), a.id, payment.id, user.id
    db.close()
    with SessionLocal(bind=conn,join_transaction_mode="create_savepoint") as other:
        bind_school(other,other_id)
        other_ctx=SchoolContext(other_id,"school_admin",actor)
        assert fees(other,other_ctx)["payments"]==[]
        with pytest.raises(HTTPException,match="not found"):
            receipt(receipt_id,other,other_ctx)


@pytest.mark.parametrize("role,fees,payroll", [
    ("teacher",403,403), ("cashier",200,403), ("payroll_officer",403,200),
    ("accountant",200,200), ("student",403,403), ("parent",403,403)
])
def test_finance_access_matrix(workspace, role, fees, payroll):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from database.session import get_db
    from routes.finance_management import desk
    from utils.auth.tokens import get_current_user
    db,user,(a,b),links=workspace
    select_school(db,user,a)
    links[0].role=role
    db.flush()
    app=FastAPI()
    app.include_router(desk.router)
    app.dependency_overrides[get_db]=lambda: db
    app.dependency_overrides[get_current_user]=lambda: user
    with TestClient(app,headers={"X-School-ID":str(a.id)}) as client:
        assert client.get("/finance/fees").status_code==fees
        assert client.get("/finance/payroll").status_code==payroll


def test_family_access_and_adaptive_practice(workspace, monkeypatch):
    from datetime import date
    from database.multi_tenant_school_management.models import (
        Grade, Subject, Class, SchoolClass, SchoolGradeSubject, Student, StudentEnrollment,
        Person, ParentStudent,
    )
    from database.multi_tenant_school_management.models.tutor_completion import MasteryRecord, Lesson
    from routes import families, lms, tutor_coach as coach
    from routes.portal import my_portal
    from utils.school_context import SchoolContext
    db,user,(a,b),_=workspace
    ctx=select_school(db,user,b)
    student=User(username="Learner",role="student",email=f"{uuid4()}@example.org",school_id=b.id)
    parent=User(username="Family",role="parent",email=f"{uuid4()}@example.org",auth_user_id=uuid4())
    grade=Grade(name=uuid4().hex)
    subject=Subject(name=uuid4().hex)
    db.add_all([student,parent,grade,subject])
    db.flush()
    room=Class(name="A",grade_id=grade.id)
    other=Class(name="B",grade_id=grade.id)
    db.add_all([room,other,SchoolMembership(school_id=b.id,user_id=student.id,role="student")])
    db.flush()
    db.add_all([Person(id=student.id,first_name="Test",last_name="Child",gender="female",
                       date_of_birth=date(2014,1,1),nationality="Mosotho"),
                Student(id=student.id,class_id=room.id,admission_number=uuid4().hex),
                SchoolClass(school_id=b.id,class_id=room.id,capacity=25),
                SchoolClass(school_id=b.id,class_id=other.id,capacity=25),
                SchoolGradeSubject(school_id=b.id,grade_id=grade.id,subject_id=subject.id,
                                   daily_credit_hours=1,weekly_credit_hours=5)])
    db.flush()
    db.add(StudentEnrollment(student_id=student.id,school_id=b.id,class_id=room.id,start_date=date.today()))
    db.commit()
    learner=SchoolContext(b.id,"student",student.id)
    family=SchoolContext(b.id,"parent",parent.id)
    assert not my_portal(db,family)["children"]
    payload=families.FamilyLink(student_id=student.id,auth_user_id=parent.auth_user_id,email=parent.email,
                                role="parent",verified=True)
    link=families.link_family(payload,db,ctx)
    from routes import records
    from fastapi import Response
    house,pickup,secret=uuid4(),uuid4(),uuid4()
    config=records.Settings(school_id=b.id,revision=0,journal=True,siblings=True,fields=[
        dict(kind="student",id=house,label="House",format="choice",choices=["North","South"],visible=True,required=True),
        dict(kind="student",id=secret,label="Office notes",format="text"),
        dict(kind="guardian",id=pickup,label="Collection",format="authorization",visible=True,export=True)])
    assert records.configure(config,db,ctx).revision==1
    with pytest.raises(HTTPException):
        records.configure(config,db,ctx)
    directory=records.directory(Response(),db,ctx)
    assert directory["people"]["guardian"][0]["id"]==link["id"]
    def info(values):
        return records.Profile(school_id=b.id,revision=0,values=values,settings_revision=1)
    with pytest.raises(HTTPException):
        records.save("student",student.id,info({house:"West"}),db,ctx)
    with pytest.raises(HTTPException):
        records.save("student",student.id,info({house:"North",pickup:"approved"}),db,ctx)
    records.save("student",student.id,info({house:"North",secret:"staff only"}),db,ctx)
    with pytest.raises(HTTPException,match="Reload"):
        records.save("student",student.id,info({house:"South"}),db,ctx)
    records.save("guardian",link["id"],info({pickup:"approved"}),db,ctx)
    assert b"approved" in records.export("guardian",db,ctx).body
    assert [r["value"] for r in records.family(student.id,Response(),db,learner)]==["North"]
    assert [r["value"] for r in records.family(student.id,Response(),db,family)]==["North","approved"]
    records.journal(student.id,records.Note(school_id=b.id,day=date.today(),entry="Private"),db,ctx)
    assert records.history(student.id,Response(),db,ctx)["notes"][0]["entry"]=="Private"
    with pytest.raises(HTTPException):
        records.sibling(student.id,records.Sibling(school_id=b.id,sibling=uuid4(),confirmed=True),db,ctx)
    from database.session import bind_school
    with SessionLocal(bind=db.get_bind(),join_transaction_mode="create_savepoint") as separate:
        bind_school(separate,a.id)
        for table in ("learner_journal","record_settings","school_records"):
            assert separate.scalar(text(f"SELECT count(*) FROM {table}"))==0
    from routes.portal import family_statement
    child = my_portal(db,family)["children"][0]
    assert child["grade"] == grade.name and child["classroom"] == room.name
    assert child["admission_number"] == db.get(Student,student.id).admission_number
    assert family_statement(student.id,db,family).body.startswith(b"%PDF")
    invoice_id = exercise_invoice_access(workspace, ctx, student, family, learner)
    with pytest.raises(HTTPException,match="Family access"):
        family_statement(student.id,db,SchoolContext(b.id,"guardian",user.id))
    with pytest.raises(HTTPException,match="already"):
        families.link_family(payload,db,ctx)
    notice=families.Notice(audience="families",title="School day",message="Open at seven")
    assert families.announce(notice,db,ctx)["recipients"]==1
    from routes.notification import _visible_notifications
    assert not _visible_notifications(db,user,ctx).filter_by(event="school.announcement").count()
    assert any(n["message"] == notice.message for n in my_portal(db,family)["notices"])
    assert not my_portal(db,learner).get("notices")
    course=dict(class_id=room.id,subject_id=subject.id)
    lesson=lms.create_lesson(lms.LessonCreate(**course,title="Fractions",body="The denominator counts equal parts."),db,ctx)
    prompt=coach.Prompt(text="What is the denominator?")
    assert not coach.ask(prompt,db,learner)["sources"]
    lms.publish_lesson(lesson.id,db,ctx)
    db.add(Lesson(school_id=b.id,class_id=other.id,subject_id=subject.id,status="published",
                  title="Other class",body="Different denominator"))
    db.commit()
    assert [s["lesson_id"] for s in coach.ask(prompt,db,learner)["sources"]]==[lesson.id]
    assert len(my_portal(db,family)["children"][0]["lessons"])==1
    q=lms.QuestionCreate(**course,topic_key="Fractions",prompt="Half of 6?",correct_answer="3",explanation="Divide by two.")
    first=lms.create_question(q,db,ctx)
    lms.create_question(q.model_copy(update={"class_id":other.id}),db,ctx)
    with pytest.raises(HTTPException,match="quiz editor"):
        lms.create_question(q.model_copy(update={"assessment_id":uuid4()}),db,ctx)
    practice=coach.practice_questions(student.id,10,db,learner)
    assert [r["id"] for r in practice]==[first.id] and "correct_answer" not in practice[0]
    assert not coach.answer(first.id,coach.Prompt(text="4"),db,learner)["correct"]
    with pytest.raises(HTTPException,match="today"):
        coach.answer(first.id,coach.Prompt(text="3"),db,learner)
    assert db.query(MasteryRecord).one().evidence_count==1
    assert not coach.practice_questions(student.id,10,db,learner)
    assert coach.auto_study_plan(student.id,db,learner).items[0]["topic"]=="Fractions"
    monkeypatch.setattr(lms,"notify_user",lambda *args,**kwargs:None)
    task=lms.create_assignment(lms.AssignmentCreate(**course,title="Practice",instructions="Show your calculation",
                                                     allow_resubmission=False),db,ctx)
    lms.publish_assignment(task.id,db,ctx)
    submission=lms.submit_assignment(task.id,lms.SubmissionCreate(answer_text="6 / 2"),db,learner)
    with pytest.raises(HTTPException,match="resubmission"):
        lms.submit_assignment(task.id,lms.SubmissionCreate(answer_text="Again"),db,learner)
    lms.grade_submission(submission.id,lms.GradeSubmission(score=90,feedback="Good"),db,ctx)
    assert my_portal(db,family)["children"][0]["submissions"][0].feedback=="Good"
    families.unlink(link["id"],db,ctx)
    with pytest.raises(HTTPException):
        records.family(student.id,Response(),db,family)
    assert b"approved" not in records.export("guardian",db,ctx).body
    with pytest.raises(HTTPException,match="Family access"):
        family_statement(student.id,db,family)
    from routes.portal import family_invoice
    with pytest.raises(HTTPException, match="Family access"):
        family_invoice(student.id, invoice_id, db, family)
    assert not my_portal(db,family)["children"]
    with pytest.raises(HTTPException):
        lms.learner_mastery(student.id,db,family)
    assert not db.query(ParentStudent).count()
    exercise_operations(db,ctx,student.id)
    with pytest.raises(HTTPException,match="No active"):
        families.announce(notice,db,ctx)


def exercise_invoice_access(workspace, ctx, student, family, learner):
    from datetime import date
    from routes.portal import my_portal
    from utils.school_context import SchoolContext
    from routes.finance_management import family_invoices as pdf
    from routes.portal import family_invoice
    from database.multi_tenant_school_management.models import FeeInvoice
    from io import BytesIO
    from pypdf import PdfReader

    db, user, (a, b), _ = workspace
    inv = FeeInvoice(school_id=b.id, student_id=student.id, invoice_number=uuid4().hex,
                     assignment_id=pdf.log(db, ctx, "plan", {"summary":{"currency":"ZAR"}}),
                     description="Class & books", amount_due=125, amount_paid=25, balance=100,
                     status="partial", academic_year="Test")
    db.add(inv)
    db.commit()
    def listed():
        return my_portal(db, family)["children"][0]["statement"]["invoices"][0]["pdf_id"]
    def download(actor=family):
        return family_invoice(student.id, inv.id, db, actor)
    assert listed() is None
    with pytest.raises(HTTPException, match="unavailable"):
        download()
    with pytest.raises(HTTPException, match="School changed"):
        pdf.configure(pdf.Access(school_id=a.id, enabled=True), db, ctx)
    cmd = pdf.Access(school_id=b.id, enabled=True, instructions="Use <reference> & code",
                     contact="Accounts office")
    saved = pdf.configure(cmd, db, ctx)
    assert not pdf.policy(db, a.id).enabled
    with pytest.raises(HTTPException, match="Reload"):
        pdf.configure(cmd, db, ctx)
    assert listed() == inv.id
    for actor in (learner, ctx, SchoolContext(b.id,"guardian",user.id), SchoolContext(a.id,"parent",family.user_id)):
        with pytest.raises(HTTPException, match="Family access"):
            download(actor)
    with pytest.raises(HTTPException, match="unavailable"):
        family_invoice(student.id, uuid4(), db, family)
    result = download()
    assert result.headers["cache-control"] == "private, no-store"
    def contents(response):
        return PdfReader(BytesIO(response.body)).pages[0].extract_text()
    body = contents(result)
    assert all(v in body for v in (inv.invoice_number,"ZAR 100.00","Class & books","Accounts office","Payment instructions"))
    from routes.finance_management import operations as ops
    from datetime import datetime
    from database.multi_tenant_school_management.models import Notification
    from fastapi import Response
    inv.due_date = date.today()
    db.commit()
    assert not ops.settings(db, b.id).sandbox
    cfg = ops.Settings(school_id=b.id, providers=["Demo"], sandbox=True, automatic=True,
                       offsets=[0], hour=0, export=True, debit="Cash", credit="Receivable")
    saved_ops = ops.configure(cfg, db, ctx)
    with pytest.raises(HTTPException, match="Reload"):
        ops.configure(cfg, db, ctx)
    assert not ops.settings(db, a.id).sandbox
    attempt = ops.Checkout(school_id=b.id, student=student.id, invoice=inv.id, version=saved_ops.version,
                           provider="Demo", amount="100.00", currency="ZAR", scenario="approved", request=uuid4())
    with pytest.raises(HTTPException, match="Family"):
        ops.checkout(attempt, db, learner)
    with pytest.raises(HTTPException, match="Balance"):
        ops.checkout(attempt.model_copy(update={"currency":"USD"}), db, family)
    first = ops.checkout(attempt, db, family)
    assert first["status"] == "matched" and ops.checkout(attempt, db, family) == first
    attempt.scenario = "mismatch"
    with pytest.raises(HTTPException, match="already used"):
        ops.checkout(attempt, db, family)
    attempt.request = uuid4()
    assert ops.checkout(attempt, db, family)["status"] == "exception"
    saved_ops.automatic = False
    attempt.version = ops.configure(saved_ops, db, ctx).version
    attempt.request, attempt.scenario = uuid4(), "approved"
    pending = ops.checkout(attempt, db, family)
    assert pending["status"] == "pending"
    assert ops.review(pending["id"], ops.Change(school_id=b.id), db, ctx)["status"] == "matched"
    assert len(ops.dashboard(Response(), None, db, ctx)["transactions"]) == 3
    assert inv.balance == 100 and b"TEST-" not in ops.ledger(db, ctx).body
    for _ in range(2):
        ops.remind(db, b.id, datetime.now())
    assert db.query(Notification).filter_by(school_id=b.id, user_id=family.user_id, event="fee_reminder").count() == 1
    saved.from_date = date.max
    saved = pdf.configure(saved, db, ctx)
    assert listed() is None
    saved.from_date = None
    saved = pdf.configure(saved, db, ctx)
    inv.status, inv.balance, inv.amount_paid = "paid", 0, 125
    db.commit()
    assert listed() is None
    saved.include_settled = True
    saved = pdf.configure(saved, db, ctx)
    assert "Payment instructions" not in contents(download())
    saved.enabled = False
    saved = pdf.configure(saved, db, ctx)
    with pytest.raises(HTTPException, match="unavailable"):
        download()
    saved.enabled = True
    pdf.configure(saved, db, ctx)
    assert listed() == inv.id
    return inv.id


def exercise_operations(db,ctx,student_id):
    from datetime import datetime, timezone, timedelta
    from routes import school_operations as ops
    assert [row["id"] for row in ops.learners(db,ctx)]==[student_id]
    book=ops.add_book(ops.BookCreate(title="Geometry",copies_total=2),db,ctx)
    data=ops.LoanCreate(book_id=book.id,student_id=student_id,due_at=datetime.now(timezone.utc)+timedelta(days=7))
    loan=ops.borrow_book(data,db,ctx)
    assert len(ops.loans(db,ctx))==1 and book.copies_available==1
    with pytest.raises(HTTPException,match="already"):
        ops.borrow_book(data,db,ctx)
    ops.return_book(loan.id,db,ctx)
    ops.return_book(loan.id,db,ctx)
    assert not ops.loans(db,ctx) and book.copies_available==2
    route=ops.add_route(ops.RouteCreate(name="Campus"),db,ctx)
    ride=ops.TransportAssign(student_id=student_id,route_id=route.id,pickup_stop="North")
    item=ops.assign_transport(ride,db,ctx)
    with pytest.raises(HTTPException,match="already"):
        ops.assign_transport(ride,db,ctx)
    ops.remove_passenger(item.id,db,ctx)
    assert not ops.passengers(db,ctx)
    assert ops.assign_transport(ride,db,ctx).id==item.id
    asset=ops.add_asset(ops.AssetCreate(name="Chairs",asset_code="CH",quantity=10),db,ctx)
    count=ops.StockCount(expected=10,quantity=9,reason="Damaged chair")
    assert ops.count_asset(asset.id,count,db,ctx)["quantity"]==9
    with pytest.raises(HTTPException,match="changed"):
        ops.count_asset(asset.id,count,db,ctx)


def test_subscription_billing(workspace):
    from routes.school_services import (Invoice, Resolution, issue_invoice, resolve_invoice,
        subscribe, Subscription, services)
    from routes.workspace_access import platform
    db,user,(a,b),_=workspace
    select_school(db,user,b)
    with pytest.raises(HTTPException,match="Platform"):
        platform(user)
    invoice=Invoice(starts="2027-01-01",ends="2027-01-31",due="2027-01-10",amount="50.25",version=1,currency="LSL")
    with pytest.raises(HTTPException,match="saved package"):
        issue_invoice(b.id,invoice,db,user)
    subscribe(b.id,Subscription(package="Core",modules=set(),version=0,expires=None,reason="Test"),db,user)
    first=issue_invoice(b.id,invoice,db,user)["id"]
    with pytest.raises(HTTPException,match="overlaps"):
        issue_invoice(b.id,invoice,db,user)
    assert not services(db,a.id)["invoices"]
    void=Resolution(status="void",reference="Correction")
    resolve_invoice(b.id,first,void,db,user)
    second=issue_invoice(b.id,invoice,db,user)["id"]
    paid=Resolution(status="paid",reference="Test-123")
    resolve_invoice(b.id,second,paid,db,user)
    with pytest.raises(HTTPException,match="unavailable"):
        resolve_invoice(b.id,second,void,db,user)
    from datetime import date
    third=issue_invoice(b.id,invoice.model_copy(update={"starts":date(2027,2,1),"ends":date(2027,2,28)}),db,user)["id"]
    with pytest.raises(HTTPException,match="already"):
        resolve_invoice(b.id,third,paid,db,user)
    rows=services(db,b.id)["invoices"]
    assert {i["status"] for i in rows}=={"open","void","paid"}
    assert all(i["amount"]=="50.25" and "resolution" not in i for i in rows)


def test_local_invitation_isolated_from_platform_and_other_tenants(workspace, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from database.session import get_db
    from database.multi_tenant_school_management.schemas.school import SchoolCreate
    from routes import auth, school, workspace_access
    from scripts.provision_local_school import provision
    from utils.auth.local_school import COOKIE
    from utils import central_auth
    from secrets import token_urlsafe

    fixture_db, _, (other, _), _links = workspace
    conn = fixture_db.connection()
    address = f"{uuid4()}@example.org"
    with SessionLocal(bind=conn, join_transaction_mode="create_savepoint") as db:
        invite = provision(db, address, SchoolCreate(name=str(uuid4()), category="learning_center"))
    app = FastAPI()
    for router in [auth.router, school.router, workspace_access.router]:
        app.include_router(router)

    def session():
        with SessionLocal(bind=conn, join_transaction_mode="create_savepoint") as db:
            yield db

    def offline(*args, **kwargs):
        raise AssertionError("Local login must not need central services")

    monkeypatch.setattr(central_auth, "validate_central_access_token", offline)
    monkeypatch.setattr(auth.httpx, "post", offline)
    app.dependency_overrides[get_db] = session
    origin = auth.settings.TUTOR_FRONTEND_URL.rstrip("/")
    data = {"email": address, "password": token_urlsafe(28)}
    with TestClient(app, base_url=origin) as client:
        login = "/auth/school/login"
        setup = "/auth/school/activate"
        assert client.post(login, json=data).status_code == 403
        client.headers["origin"] = origin
        assert client.post(login, json=data).status_code == 401
        assert client.post(setup, json=dict(data, invite="wrong")).status_code == 401
        assert client.post(setup, json=dict(data, invite=invite)).status_code == 200
        assert client.post(setup, json=dict(data, invite=invite)).status_code == 401
        assert client.post(login, json=dict(data, password="wrong")).status_code == 401
        assert client.post(login, json=data).status_code == 200
        cookie = client.cookies[COOKIE]
        assert client.get("/auth/me").json()["email"] == address
        result = client.get("/schools/workspace").json()
        assert result["role"] == "school_admin" and not result["is_platform_admin"]
        assert client.get("/platform/schools").status_code == 403
        assert client.get("/schools/workspace", headers={"X-School-ID": str(other.id)}).status_code == 403
        assert client.post("/auth/logout").status_code == 200
        client.cookies.set(COOKIE, cookie)
        assert client.get("/auth/me").status_code == 401


def test_registration_review_cycle(workspace):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routes import school, workspace_access
    from database.session import get_db
    from utils.auth.tokens import get_current_user

    db, user, (a, b), _ = workspace
    reviewer = User(username="Reviewer", email=f"{uuid4()}@example.org", role="super_admin")
    db.add(reviewer)
    db.flush()
    app = FastAPI()
    app.include_router(workspace_access.router)
    app.include_router(school.router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: user
    submit = "/workspace/registration"
    base = f"/platform/schools/{b.id}"
    profile = f"/schools/{b.id}"
    with TestClient(app, headers={"X-School-ID": str(b.id)}) as client:
        def request(revision=None):
            return client.post(submit, json=dict(expected_revision=revision, note="District record 21"))

        def decide(revision, action="verified", reason="Confirmed with registrar"):
            return client.post(base+"/registration", json=dict(
                expected_revision=revision, decision=action, reason=reason))

        new_school = dict(name="New school", category="learning_center")
        assert client.post("/schools/", json=new_school).status_code == 403
        assert client.get(submit).json()["status"] == "draft"
        assert request().status_code == 422
        assert client.put(profile, json={"is_registered": True}).status_code == 409
        assert client.put(profile, json={"certificate_number": "forged"}).status_code == 409
        assert client.put(profile, json={"address": "Maseru", "phone": "55555555"}).status_code == 200
        first = request().json()
        assert first["status"] == "pending"
        assert request().status_code == 409
        assert decide(first["revision"]).status_code == 403
        app.dependency_overrides[get_current_user] = lambda: reviewer
        assert client.post("/schools/", json=new_school).status_code == 201
        assert decide(first["revision"], reason=" ").status_code == 422
        result = decide(first["revision"], "changes_requested", "Correct address").json()
        assert result["verified"] is False
        app.dependency_overrides[get_current_user] = lambda: user
        assert client.get(submit).json()["reason"] == "Correct address"
        assert client.put(profile, json={"address": "Maseru Central"}).status_code == 200
        second = request(result["review"]["revision"]).json()
        app.dependency_overrides[get_current_user] = lambda: reviewer
        assert decide(first["revision"]).status_code == 409
        approved = decide(second["revision"]).json()
        assert approved["verified"] is True
        assert decide(second["revision"]).status_code == 409
        assert decide(approved["review"]["revision"], "revoked", "Record withdrawn").status_code == 200
        app.dependency_overrides[get_current_user] = lambda: user
        third = request(client.get(submit).json()["revision"]).json()
        app.dependency_overrides[get_current_user] = lambda: reviewer
        assert decide(third["revision"]).json()["verified"]
        app.dependency_overrides[get_current_user] = lambda: user
        assert client.put(profile, json={"motto": "Learn"}).json()["is_registered"]
        assert client.put(profile, json={"name": str(uuid4())}).json()["verification_status"] == "draft"
        assert not a.is_registered and not b.is_registered
        app.dependency_overrides[get_current_user] = lambda: reviewer
        changes = client.get(base+"/history").json()
        assert {row["action"] for row in changes} >= {"registration.pending", "registration.verified",
            "registration.changes_requested", "registration.revoked", "registration.draft"}


def test_registration_denied_to_other_school_teacher(workspace):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routes.workspace_access import router
    from database.session import get_db
    from utils.auth.tokens import get_current_user
    db, user, (a, _), _links = workspace
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: user
    with TestClient(app, headers={"X-School-ID": str(a.id)}) as client:
        assert client.get("/workspace/registration").status_code == 403
        assert client.post("/workspace/registration", json={"expected_revision": None}).status_code == 403


def test_local_platform_login_and_review(workspace, monkeypatch):
    from secrets import token_urlsafe
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from database.session import get_db
    from routes import auth, school, workspace_access
    from scripts.provision_local_platform import provision
    from utils.auth.local_school import COOKIE
    from utils import central_auth
    from utils.school_registration import transition

    db, author, (_, target), _links = workspace
    address = f"{uuid4()}@example.org"
    with pytest.raises(ValueError):
        provision(db, author.email.upper(), "Same mailbox")
    transition(db, target, author.id, "pending", "Test record")
    revision = target.registration_review["revision"]
    invite = provision(db, address, "Reviewer")
    db.commit()
    with pytest.raises(ValueError):
        provision(db, address.upper(), "Duplicate")

    def offline(*args, **kwargs):
        raise AssertionError("No central login needed")

    monkeypatch.setattr(central_auth, "validate_central_access_token", offline)
    monkeypatch.setattr(auth.httpx, "post", offline)
    app = FastAPI()
    for router in (auth.router, school.router, workspace_access.router):
        app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    origin = auth.settings.TUTOR_FRONTEND_URL.rstrip("/")
    credentials = dict(email=address, password=token_urlsafe(28))
    setup = dict(credentials, invite=invite)
    login = "/auth/platform/login"
    activate = "/auth/platform/activate"
    with TestClient(app, base_url=origin) as client:
        assert client.post(login, json=credentials).status_code == 403
        client.headers["origin"] = origin
        assert client.post(login, json=credentials).status_code == 401
        assert client.post("/auth/school/activate", json=setup).status_code == 401
        assert client.post(activate, json=setup).status_code == 200
        assert client.post(activate, json=setup).status_code == 401
        assert client.post("/auth/school/login", json=credentials).status_code == 401
        assert client.post(login, json=credentials).status_code == 200
        current = client.get("/auth/me").json()
        assert current["role"] == "super_admin" and current["email"] == address
        assert current["auth_user_id"] is None and current["school_id"] is None
        assert client.get("/platform/schools").status_code == 200
        url = f"/platform/schools/{target.id}/registration"
        decision = dict(expected_revision=revision, decision="verified", reason="Confirmed by registrar")
        db.execute(text("UPDATE tutor_local_accounts SET school_identity_id=:uid WHERE email=:email"),
                   {"uid": author.id, "email": address})
        db.commit()
        assert client.post(url, json=decision).status_code == 403
        db.execute(text("UPDATE tutor_local_accounts SET school_identity_id=NULL WHERE email=:email"),
                   {"email": address})
        db.commit()
        assert client.post(url, json=decision).json()["verified"]
        cookie = client.cookies[COOKIE]
        assert client.post("/auth/logout").status_code == 200
        client.cookies.set(COOKIE, cookie)
        assert client.get("/platform/schools").status_code == 401
        assert client.post(login, json=credentials).status_code == 200
        db.execute(text("UPDATE tutor_local_accounts SET enabled=false WHERE email=:email"), {"email": address})
        db.commit()
        assert client.get("/platform/schools").status_code == 401


def test_one_time_single_admin_approval(workspace, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from database.session import get_db
    from routes import workspace_access as access
    from utils.auth.tokens import get_current_user
    from utils.school_registration import transition

    db, author, (other, school), _links = workspace
    reviewer = User(username="Operator", email=f"{uuid4()}@example.org",
                    channel="local_platform", role="super_admin")
    db.add(reviewer)
    db.flush()
    reviewer.local_login_email = reviewer.email
    db.execute(text("""INSERT INTO tutor_local_accounts
        (user_id, email, password_hash, school_identity_id) VALUES (:uid,:email,'fixture',:author)"""),
        dict(uid=reviewer.id, email=reviewer.email, author=author.id))
    transition(db, school, author.id, "pending", "Test reference")
    db.commit()
    revision = school.registration_review["revision"]
    grant = f"{school.id}:{revision}:{reviewer.id}"
    base = f"/platform/schools/{school.id}"
    url = base + "/registration"
    app = FastAPI()
    app.include_router(access.router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: reviewer
    with TestClient(app) as client:
        def decide(**changes):
            payload = dict(decision="verified", reason="Checked school records",
                           acknowledge_self_review=True, expected_revision=revision)
            return client.post(url, json={**payload, **changes})

        def visible():
            rows = client.get("/platform/schools").json()
            return [r["id"] for r in rows if r["review"].get("allow_single_admin")]

        for invalid in ("", grant.replace(revision, str(uuid4())),
                        grant.replace(str(school.id), str(other.id)),
                        grant.replace(str(reviewer.id), str(uuid4()))):
            monkeypatch.setattr(access.settings, "TUTOR_SINGLE_ADMIN_APPROVAL", invalid)
            assert visible() == [] and decide().status_code == 403
        monkeypatch.setattr(access.settings, "TUTOR_SINGLE_ADMIN_APPROVAL", grant)
        assert visible() == [str(school.id)]
        assert decide(acknowledge_self_review=False).status_code == 403
        assert decide(acknowledge_self_review="true").status_code == 422
        assert decide(reason="  ").status_code == 422
        assert decide(decision="changes_requested").status_code == 403
        assert decide(expected_revision=str(uuid4())).status_code == 409
        secondary = User(username="Second", email=f"{uuid4()}@example.org", role="super_admin")
        db.add(secondary)
        db.commit()
        assert visible() == [] and decide().status_code == 403
        db.delete(secondary)
        db.commit()
        school.is_active = False
        db.commit()
        assert decide().status_code == 403
        school.is_active = True
        old_name = school.name
        school.name = "Changed"
        db.commit()
        assert decide().status_code == 403
        school.name = old_name
        db.commit()
        result = decide().json()
        assert result["verified"] and result["review"]["single_admin_approval"]
        assert visible() == [] and decide().status_code == 409
        audit = client.get(base+"/history").json()[0]
        assert audit["actor_id"] == str(reviewer.id)
        assert audit["details"]["submitted_by"] == str(author.id)
        assert audit["details"]["previous_revision"] == revision
        assert audit["details"]["single_admin_approval"] is True
        assert audit["details"]["reason"] == "Checked school records"
        assert not other.is_registered


def test_school_configured_calendar(workspace):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routes.academic_core import router
    from database.session import get_db
    from utils.auth.tokens import get_current_user

    db, user, (a, b), _ = workspace
    app = FastAPI()
    app.include_router(router)
    connection = db.connection()

    def session():
        with SessionLocal(bind=connection, join_transaction_mode="create_savepoint") as request_db:
            yield request_db

    app.dependency_overrides[get_db] = session
    app.dependency_overrides[get_current_user] = lambda: user
    payload = dict(name="2027", start_date="2027-01-01", end_date="2027-12-31",
                   terms=[dict(name=name, start_date=f"2027-{month:02d}-01", end_date=f"2027-{month+1:02d}-28")
                          for month, name in zip((1, 4, 7, 10), ("First", "Winter", "Third", "Final"))])
    with TestClient(app, headers={"X-School-ID": str(b.id)}) as client:
        def save(**changes):
            return client.post("/academic/calendar", json={**payload, **changes})

        path = "/academic/configuration"
        config = client.get(path).json()
        assert config["revision"] == 0 and config["school_id"] == str(b.id)
        for invalid in ({"attendance_days": []}, {"exam_days": [8]}, {"leave_limit": 0},
                        {"grades": [{"minimum": 10, "label": "A"}]}):
            assert client.put(path, json={**config, "rules": {**config["rules"], **invalid}}).status_code == 422
        assert client.put(path, json={**config, "school_id":str(a.id)}).status_code == 409
        config["rules"]["leave_limit"] = 3
        assert client.put(path, json=config).json()["revision"] == 1
        assert client.get(path).json()["rules"]["leave_limit"] == 3
        assert client.put(path, json=config).status_code == 409
        from utils.school_policy import rules_for
        assert rules_for(db, a.id).leave_limit is None
        first = payload["terms"][0]
        assert save(terms=[]).status_code == 422
        assert save(terms=[first, dict(first, name="Another")]).status_code == 422
        assert save(terms=[first, dict(payload["terms"][1], name=" FIRST ")]).status_code == 422
        assert save(end_date="2027-08-31").status_code == 422
        assert save(current_sequence=5).status_code == 422
        assert save(school_id=str(a.id)).status_code == 422
        assert client.get("/academic/years").json() == []
        assert save(current_sequence=4).status_code == 201
        assert save().status_code == 409
        terms = sorted(client.get("/academic/terms").json(), key=lambda t: t["sequence"])
        assert [t["name"] for t in terms] == [t["name"] for t in payload["terms"]]
        assert [t["is_current"] for t in terms] == [False, False, False, True]
        later = dict(name="Session", start_date="2028-01-10", end_date="2028-05-15")
        assert save(name="2028", start_date="2028-01-01", end_date="2028-12-31", terms=[later]).status_code == 201
        assert [t["name"] for t in client.get("/academic/terms").json() if t["is_current"]] == ["Final"]
        client.headers["X-School-ID"] = str(a.id)
        assert client.get("/academic/years").json() == []
        assert client.get("/academic/terms").json() == []
        assert save().status_code == 403
        assert client.get(path).status_code == 403
        assert client.put(path, json=config).status_code == 403


def test_school_policy_leave_and_profile(workspace):
    from datetime import date
    from database.multi_tenant_school_management.models import Employee
    from database.multi_tenant_school_management.schemas.school import SchoolUpdate
    from routes.academic_core import get_configuration, save_configuration
    from routes.administration import LeaveCreate, request_leave
    from routes.service.crud.school import update_school
    from utils.school_policy import KEY

    db, user, (_, school), _ = workspace
    ctx = select_school(db, user, school)
    employee = Employee(school_id=school.id, employee_number="LEAVE-1")
    db.add(employee)
    school.settings_json = {"custom": "keep"}
    db.flush()
    config = get_configuration(db, ctx)
    config.rules.leave_limit = 2
    save_configuration(config, db, ctx)
    assert school.settings_json["custom"] == "keep"
    with pytest.raises(HTTPException, match="School Configurations"):
        update_school(db, school, SchoolUpdate(settings_json={KEY: {}}))
    update_school(db, school, SchoolUpdate(settings_json={"custom": "updated"}))
    assert get_configuration(db, ctx).rules.leave_limit == 2
    leave = LeaveCreate(employee_id=employee.id, leave_type="Annual",
                        start_date=date(2027, 1, 1), end_date=date(2027, 1, 3))
    with pytest.raises(HTTPException, match="2 calendar days"):
        request_leave(leave, db, ctx)
    leave.end_date = date(2027, 1, 2)
    assert request_leave(leave, db, ctx).employee_id == employee.id


def test_extended_configuration_validation(workspace):
    from pydantic import ValidationError
    from utils.school_policy import Rules, rules_for, Promotion
    db, _, (a, b), _ = workspace
    original = rules_for(db, a.id).model_dump()
    holiday = dict(name="Break", start="2027-04-01", end="2027-04-05")
    for invalid in (dict(weights={"exam": 50}), dict(weights={"made_up": 100}),
                    dict(holidays=[holiday, holiday]), dict(holidays=[dict(holiday, end="2027-03-01")]),
                    dict(numbering={"prefix": "../"}), dict(template="html")):
        with pytest.raises(ValidationError):
            Rules(**{**original, **invalid})
    policy = rules_for(db, b.id)
    policy.promotion = Promotion(average=60, pass_mark=50, subjects=2)
    assert policy.recommendation([100, 40], 70) == "Review"
    assert policy.recommendation([70, 50], 60) == "Eligible"
    assert policy.recommendation([100, None], 100) == "Incomplete"
    assert rules_for(db, a.id).promotion is None


@pytest.mark.parametrize("leaving", [False, True])
def test_year_end_mixed_rollover(workspace, monkeypatch, leaving):
    from datetime import date
    from database.multi_tenant_school_management.models import (
        Class, Grade, SchoolClass, Student, StudentEnrollment, Person, Subject)
    from database.multi_tenant_school_management.models.academic_core import AcademicYear, AcademicTerm, Assessment
    from routes import year_end as end
    from routes.academic_core import CalendarCreate, create_calendar, report_card
    from routes.students import read_students
    from utils.school_context import SchoolContext

    db, user, (a, b), _ = workspace
    ctx = select_school(db, user, b)
    monkeypatch.setattr(end, "school_today", lambda *_: date(2027, 1, 1))
    def calendar(year, current):
        dates = dict(start_date=date(year, 1, 1), end_date=date(year, 12, 31))
        return create_calendar(CalendarCreate(name=str(year), **dates, current_sequence=current,
                               terms=[dict(name="Block A", **dates)]), db, ctx)
    old, new = calendar(2026, 1), calendar(2027, None)
    term = db.query(AcademicTerm).filter_by(academic_year_id=old.id).one()
    rooms = []
    for i in range(2):
        grade = Grade(name=uuid4().hex)
        db.add(grade)
        db.flush()
        room = Class(name=uuid4().hex, grade_id=grade.id)
        db.add(room)
        db.flush()
        db.add(SchoolClass(class_id=room.id, school_id=b.id, capacity=3 if not i else 1))
        rooms.append(room.id)
    pupils = []
    for _ in range(3):
        uid = uuid4()
        db.add(User(id=uid, school_id=b.id, username=str(uid), email=f"{uid}@example.org", role="student"))
        db.flush()
        db.add(SchoolMembership(school_id=b.id, user_id=uid, role="student"))
        db.flush()
        db.add(Person(id=uid, first_name="Test", last_name="Learner", gender="female",
                      date_of_birth=date(2010, 1, 1), nationality="Mosotho"))
        db.add(Student(id=uid, admission_number=uuid4().hex[:12], class_id=rooms[0]))
        db.flush()
        row = StudentEnrollment(school_id=b.id, student_id=uid, class_id=rooms[0],
                                academic_year_id=old.id, start_date=old.start_date)
        db.add(row)
        pupils.append(row)
    db.flush()
    assert len(end.workspace(db, ctx)["learners"]) == 3
    plan = end.Plan(school_id=b.id, source=old.id, target=new.id, decisions=[
        end.Choice(enrollment=pupils[0].id, action="promote", destination=rooms[1]),
        end.Choice(enrollment=pupils[1].id, action="repeat", destination=rooms[0]),
        end.Choice(enrollment=pupils[2].id, action="graduate")])
    with pytest.raises(HTTPException, match="calendar changed"):
        end.preview(plan.model_copy(update={"school_id":a.id}), db, ctx)
    with pytest.raises(HTTPException, match="exactly once"):
        end.preview(plan.model_copy(update={"decisions":plan.decisions[:2]}), db, ctx)
    with pytest.raises(HTTPException, match="different grade"):
        end.preview(plan.model_copy(update={"decisions":[plan.decisions[0].model_copy(
            update={"destination":rooms[0]}), *plan.decisions[1:]]}), db, ctx)
    with pytest.raises(HTTPException, match="places"):
        end.preview(plan.model_copy(update={"decisions":[*plan.decisions[:2],
            end.Choice(enrollment=pupils[2].id, action="promote", destination=rooms[1])]}), db, ctx)
    from routes import leavers
    monkeypatch.setattr(leavers, "school_today", lambda *_: date(2027, 1, 1))
    from fastapi import Response
    from database.multi_tenant_school_management.models import FeeInvoice
    from routes.finance_management.batches import log
    registrar = SchoolContext(b.id, "registrar", user.id)
    if leaving:
        plan.decisions[1] = end.Choice(enrollment=pupils[1].id, action="leave")
        with pytest.raises(HTTPException, match="disabled"):
            end.preview(plan, db, ctx)
        with pytest.raises(HTTPException, match="disabled"):
            leavers.register(Response(), db=db, ctx=registrar)
        cmd = leavers.Policy(school_id=b.id, allow_departure=True, alumni=True, leavers=True,
            registrar=True, certificates=True, balances=True, title="Departure confirmation", signatory="Registrar")
        with pytest.raises(HTTPException, match="School changed"):
            leavers.configure(cmd.model_copy(update={"school_id":a.id}), db, ctx)
        saved = leavers.configure(cmd, db, ctx)
        assert not leavers.policy(db,a.id).leavers
        with pytest.raises(HTTPException, match="Settings changed"):
            leavers.configure(cmd, db, ctx)
        with pytest.raises(HTTPException, match="departure reason"):
            end.preview(plan, db, ctx)
        with pytest.raises(HTTPException, match="departure reason"):
            end.check_row(pupils[1].id,plan,db,ctx)
        plan.decisions[1].leave_reason = "Relocation"
        assert end.check_row(pupils[1].id,plan,db,ctx)["enrollment"] == pupils[1].id
        with pytest.raises(HTTPException, match="unavailable"):
            leavers.certificate(pupils[1].id,db,ctx)
        db.add(FeeInvoice(school_id=b.id,student_id=pupils[1].student_id,invoice_number=uuid4().hex,
            assignment_id=log(db,ctx,"plan",{"summary":{"currency":"ZAR"}}),
            amount_due=45,amount_paid=0,balance=45,status="unpaid"))
        db.commit()
    reviewed = end.preview(plan, db, ctx)
    confirm = end.Confirm(school_id=b.id, preview=reviewed["preview"], confirm=True)
    assert all(row.is_current for row in pupils)
    monkeypatch.setattr(end, "school_today", lambda *_: date(2026, 12, 31))
    with pytest.raises(HTTPException, match="Finalisation opens"):
        end.complete(confirm, db, ctx)
    monkeypatch.setattr(end, "school_today", lambda *_: date(2027, 1, 1))
    with pytest.raises(HTTPException, match="not found"):
        end.complete(confirm, db, SchoolContext(b.id, "school_admin", uuid4()))
    subject = Subject(name=uuid4().hex)
    db.add(subject)
    db.flush()
    exam = Assessment(school_id=b.id, academic_year_id=old.id, term_id=term.id,
                      subject_id=subject.id, class_id=rooms[0], title="Final", max_score=100,
                      assessment_date=term.end_date)
    db.add(exam)
    db.flush()
    with pytest.raises(HTTPException, match="lock"):
        end.complete(confirm, db, ctx)
    exam.is_locked = exam.is_published = True
    db.flush()
    capacity = db.query(SchoolClass).filter_by(school_id=b.id,class_id=rooms[1]).one()
    capacity.capacity = 2
    db.flush()
    with pytest.raises(HTTPException, match="changed"):
        end.complete(confirm, db, ctx)
    assert old.is_current and all(row.is_current for row in pupils)
    confirm.preview = end.preview(plan, db, ctx)["preview"]
    result = end.complete(confirm, db, ctx)
    assert result["counts"] == {"graduate":1,"promote":1,("leave" if leaving else "repeat"):1}
    assert old.is_closed and term.is_closed and new.is_current
    assert db.query(AcademicTerm).filter_by(academic_year_id=new.id).one().is_current
    assert [p.status for p in pupils] == ["completed","withdrawn" if leaving else "completed","graduated"]
    assert all(p.end_date == old.end_date and not p.is_current for p in pupils)
    assert not db.query(SchoolMembership).filter_by(school_id=b.id,user_id=pupils[2].student_id).one().is_active
    expected = {pupils[0].student_id:rooms[1]}
    if leaving:
        from io import BytesIO
        from pypdf import PdfReader
        assert pupils[1].withdrawal_reason == "Relocation"
        assert not db.query(SchoolMembership).filter_by(school_id=b.id,user_id=pupils[1].student_id).one().is_active
        entries = leavers.register(Response(), "Test Learner", 0, db, registrar)["entries"]
        assert {r["status"] for r in entries} == {"withdrawn","graduated"}
        result_pdf = leavers.certificate(pupils[1].id, db, registrar)
        contents = PdfReader(BytesIO(result_pdf.body)).pages[0].extract_text()
        assert "Departure confirmation" in contents and "Withdrawn" in contents
        assert "Relocation" not in contents and "ZAR" not in contents
        assert leavers.balances(pupils[1].id, Response(), db, ctx) == {"ZAR":"45.00"}
        with pytest.raises(HTTPException):
            leavers.admin(registrar)
        with pytest.raises(HTTPException):
            leavers.certificate(pupils[1].id, db, SchoolContext(a.id,"school_admin",user.id))
        leavers.configure(saved.model_copy(update={"certificates":False}),db,ctx)
        with pytest.raises(HTTPException, match="disabled"):
            leavers.certificate(pupils[1].id,db,registrar)
    else:
        expected[pupils[1].student_id] = rooms[0]
    assert {r["id"]:r["class_id"] for r in read_students(db,ctx)} == expected
    assert report_card(pupils[2].student_id,term.id,db,ctx)["class_id"] == str(rooms[0])
    assert any(h["action"] == "year_end.complete" for h in end.history(db,ctx))
    assert end.register_pdf(result["id"],db,ctx).body.startswith(b"%PDF")
    with pytest.raises(HTTPException,match="not found"):
        end.register_pdf(result["id"],db,SchoolContext(a.id,"principal",user.id))
    with pytest.raises(HTTPException):
        end.complete(confirm, db, ctx)
    assert db.query(AcademicYear).filter_by(school_id=b.id,is_current=True).count() == 1
    if leaving:
        exercise_progression(db, ctx, a, b, old, new, pupils, rooms, result, monkeypatch)


def exercise_progression(db, ctx, a, b, old, new, pupils, rooms, result, monkeypatch):
    from datetime import date
    from uuid import UUID
    from fastapi import Response
    from routes import progression as pg, leavers, programmes
    from routes.finance_management import planning
    from database.multi_tenant_school_management.models import SchoolGradeSubject, Subject, FeeInvoice, Class
    from utils.school_context import SchoolContext
    monkeypatch.setattr(pg,"school_today",lambda *_:date(2027,1,2))
    run = result["id"]
    placement = UUID(result["placements"][str(pupils[0].id)])
    with pytest.raises(HTTPException):
        pg.ceremonies(Response(), db, ctx)
    with pytest.raises(HTTPException):
        pg.roster(run, Response(), db, SchoolContext(a.id,"school_admin",ctx.user_id))
    enabled = leavers.policy(db,b.id).model_copy(update=dict(corrections=True,course_transition=True,
                                                           fee_transition=True,ceremonies=True))
    leavers.configure(enabled,db,ctx)
    assert pg.roster(run,Response(),db,ctx)["rows"][0]["id"]==placement
    change = pg.Row(school_id=b.id,revision=0,placement=placement,destination=rooms[0],reason="Repeat")
    assert pg.process(run,change,db,ctx)["status"]=="corrected"
    with pytest.raises(HTTPException,match="Row changed"):
        pg.process(run,change,db,ctx)
    change.destination, change.undo, change.revision = None, True, 1
    assert pg.process(run,change,db,ctx)["status"]=="reversed"
    grade = db.get(Class,rooms[1]).grade_id
    subject = Subject(name=uuid4().hex)
    db.add(subject)
    db.flush()
    db.add(SchoolGradeSubject(school_id=b.id, grade_id=grade, subject_id=subject.id,
                              daily_credit_hours=1,weekly_credit_hours=2))
    db.flush()
    course = programmes.save_course(programmes.Course(school_id=b.id,revision=0,programme="Science",name="Test",
        year=new.id,grade=grade,start=new.start_date,end=new.end_date,min_credits=1,min_choices=0,
        units=[dict(subject=subject.id,core=True,credits=1)]),db,ctx)
    choice = pg.Row(school_id=b.id,revision=2,placement=placement,course=course.id,
                    course_revision=course.revision,draft=uuid4(),draft_revision=1)
    failed = pg.process(run,choice,db,ctx)
    assert failed["status"]=="failed" and placement not in programmes.latest(db,b.id)
    draft = planning.save(planning.Plan(school_id=b.id,year=new.id,grade=grade,name="Annual",
        items=[dict(name="Tuition",amount="100",kind="fixed",discount=0)],
        schedule=[dict(due=new.end_date,weight=1)]),db,ctx)
    choice.draft,choice.revision = draft["id"],failed["revision"]
    assert pg.process(run,choice,db,ctx)["status"]=="assigned"
    assert programmes.latest(db,b.id)[placement].course==course.id
    assert not db.query(FeeInvoice).filter_by(student_id=pupils[0].student_id).first()
    change.destination, change.undo, change.revision = rooms[0],False,4
    assert "Dependent records" in pg.process(run,change,db,ctx)["error"]
    event = pg.Ceremony(school_id=b.id,revision=0,year=old.id,name="Graduation",venue="Hall",
        day=date(2027,1,5),capacity=2,guests=2,learner_docs=["ID"],open=True)
    key = UUID(pg.save_event(event,db,ctx)["id"])
    booking = pg.Booking(school_id=b.id,revision=0,ceremony_revision=1,enrollment=pupils[2].id)
    with pytest.raises(HTTPException,match="documents"):
        pg.book(key,booking,db,ctx)
    booking.documents_checked=True
    for guests,message in [(["A","B","C"],"Guest limit"),(["A","B"],"Insufficient seats")]:
        with pytest.raises(HTTPException,match=message):
            pg.book(key,booking.model_copy(update=dict(guests=guests)),db,ctx)
    with pytest.raises(HTTPException,match="eligible"):
        pg.book(key,booking.model_copy(update=dict(enrollment=pupils[1].id)),db,ctx)
    booking.guests=["A"]
    pg.book(key,booking,db,ctx)
    with pytest.raises(HTTPException,match="changed"):
        pg.book(key,booking,db,ctx)
    assert pg.attendees(key,Response(),db,ctx)["used"]==2
    booking.cancel,booking.revision=True,1
    pg.book(key,booking,db,ctx)
    assert pg.attendees(key,Response(),db,ctx)["used"]==0 and pupils[2].status=="graduated"




def test_year_end_permissions_and_override():
    from routes import year_end as end
    from utils.school_context import SchoolContext
    school, actor, source, target, placement, room = [uuid4() for _ in range(6)]
    with pytest.raises(HTTPException) as denied:
        end.managers(SchoolContext(school, "teacher", actor))
    assert denied.value.status_code == 403
    data = dict(school_id=school,source=source,target=target,rooms=[
        dict(id=room,grade=uuid4(),reserved=0,capacity=1,name="A")],
        learners=[dict(enrollment=placement,room=room,recommendation="Eligible")])
    plan = end.Plan(school_id=school,source=source,target=target,decisions=[
        end.Choice(enrollment=placement,action="repeat",destination=room)])
    with pytest.raises(HTTPException, match="reason"):
        end._review(data,plan)
    plan.reason = "Approved by staff after review"
    assert end._review(data,plan)["overrides"] == 1
    plan.decisions[0].destination = uuid4()
    with pytest.raises(HTTPException, match="this school"):
        end._review(data,plan)


def intake_workspace(workspace, monkeypatch, future):
    from datetime import date
    from routes.service import intake_calendar
    from database.multi_tenant_school_management.models.academic_core import AcademicYear, AcademicTerm
    from fastapi import FastAPI
    from database.session import get_db
    from database.multi_tenant_school_management.models import (
        Class, Grade, SchoolClass)
    from routes import school_intake as intake, admissions
    from utils.auth.tokens import get_current_user
    db, user, (a,b), links = workspace
    select_school(db,user,b)
    b.is_registered=True
    clock = [date(2026,12,22) if future else date(2027,2,2)]
    for module in [intake, intake_calendar]:
        monkeypatch.setattr(module, "school_today", lambda *_: clock[0])
    year = AcademicYear(school_id=b.id,name="2027",start_date=date(2027,1,1),end_date=date(2027,12,31))
    db.add(year)
    db.flush()
    term = AcademicTerm(school_id=b.id,academic_year_id=year.id,name="Term 1",sequence=1,
                        start_date=date(2027,1,18),end_date=date(2027,3,26))
    db.add(term)
    db.flush()
    grade=Grade(name=uuid4().hex[:8])
    db.add(grade)
    db.flush()
    room=Class(grade_id=grade.id,name="North")
    db.add(room)
    db.flush()
    db.add(SchoolClass(school_id=b.id,class_id=room.id,capacity=1))
    db.flush()
    sid,other,grade_id,room_id=b.id,a.id,grade.id,room.id
    connection=db.connection()
    app=FastAPI()
    app.include_router(intake.router)
    app.include_router(admissions.router)

    def session():
        with SessionLocal(bind=connection,join_transaction_mode="create_savepoint") as request_db:
            yield request_db

    app.dependency_overrides[get_db]=session
    app.dependency_overrides[get_current_user]=lambda:user
    admin={"X-School-ID":str(sid)}
    return app, admin, clock, year, term, grade_id, room_id, connection


@pytest.mark.parametrize("future", [False, True])
@pytest.mark.parametrize("reply", ["staff","accept","decline","full"])
def test_school_intake_journey(workspace, monkeypatch, future, reply):
    import json
    from datetime import date
    from fastapi.testclient import TestClient
    from database.multi_tenant_school_management.models.academic_core import AcademicYear
    from database.multi_tenant_school_management.models import SchoolClass, StudentEnrollment, ParentStudent
    from routes.service import intake_calendar
    from utils.auth.local_school import activate

    db, _, (a, b), _ = workspace
    app, admin, clock, year, term, grade_id, room_id, connection = intake_workspace(workspace, monkeypatch, future)
    sid, other = b.id, a.id
    with TestClient(app, client=(f"192.0.2.{50+int(future)+2*["staff","accept","decline","full"].index(reply)}", 5050)) as client:
        public=f"/admissions/public/{sid}"
        assert client.get(public).status_code==404
        setup=dict(school_id=str(sid),enabled=True,checklist=["Birth record"],revision=0)
        assert client.put("/admissions/intake",headers=admin,json=dict(setup,academic_year_id=str(uuid4()))).status_code==409
        setup["academic_year_id"]=str(year.id)
        assert client.put("/admissions/intake",headers=admin,json=setup).status_code==200
        assert client.get(public).json()["year"]["name"]=="2027"
        assert client.put("/admissions/intake",headers=admin,json=setup).status_code==409
        assert client.get(public).json()["grades"][0]["id"]==str(grade_id)
        address=f"parent-{uuid4().hex}@example.org"
        form=dict(applicant_first_name="Test",applicant_last_name="Learner",date_of_birth="2014-01-01",
                  gender="female",nationality="Mosotho",guardian_name="Test Guardian",
                  guardian_email=address,guardian_phone="50123456",desired_grade_id=str(grade_id),
                  revision=1,consent=True,academic_year_id=str(year.id))

        def submit(data=b"%PDF-1.4 test"):
            return client.post(public,data={"details":json.dumps(form)},files={"documents":("record.pdf",data)})
        form["academic_year_id"]=str(uuid4())
        assert submit().status_code==409
        form["academic_year_id"]=str(year.id)
        assert submit(b"bad").status_code==422
        first=submit()
        assert first.status_code==201,first.text
        aid=first.json()["reference"]
        track = public + "/track"
        credentials = {"reference": aid, "email": address.upper()}
        receipt = client.post(track, json=credentials)
        assert receipt.headers["cache-control"] == "no-store"
        assert set(receipt.json()) == {"school", "status", "label", "detail", "letter_available"}
        assert not receipt.json()["letter_available"]
        letter = public + "/letter"
        assert client.post(letter, json=credentials).status_code == 404
        assert receipt.json()["status"] == "submitted"
        fail = client.post(track, json=dict(credentials, email="other@example.org"))
        assert fail.status_code == 404
        assert client.post(track, json=dict(credentials, reference=str(uuid4()))).json() == fail.json()
        assert client.post(f"/admissions/public/{other}/track", json=credentials).status_code == 404
        assert submit().status_code==409
        path=f"/admissions/file/{aid}"
        doc=client.get(path,headers=admin).json()[0]
        file=path+"/"+doc["id"]
        assert client.get(file,headers={"X-School-ID":str(other)}).status_code==403
        assert client.get(file,headers=admin).content.startswith(b"%PDF")
        from database.session import bind_school
        with SessionLocal(bind=connection,join_transaction_mode="create_savepoint") as other_db:
            bind_school(other_db, other)
            assert other_db.scalar(text("SELECT count(*) FROM admission_mail")) == 0
            assert other_db.scalar(text("SELECT count(*) FROM application_evidence")) == 0
            assert other_db.scalar(text("SELECT count(*) FROM school_intakes")) == 0
            assert other_db.scalar(text("SELECT count(*) FROM admission_applications")) == 0
        def approve(ref):
            return client.put(f"/admissions/applications/{ref}/decision",headers=admin,json={"status":"accepted"})
        assert approve(aid).status_code==409
        assert client.put(file,headers=admin,json={"status":"rejected","reason":"Unreadable"}).is_success
        assert approve(aid).status_code==409
        old_file = file
        new_file = client.post(file,headers=admin,files={"document":("new.pdf",b"%PDF-1.4 new")})
        assert new_file.is_success and new_file.json()["status"] == "pending"
        file = path + "/" + new_file.json()["id"]
        assert old_file != file
        assert client.get(old_file,headers=admin).status_code == 404
        assert client.put(old_file,headers=admin,json={"status":"verified"}).status_code == 404
        assert client.post(old_file,headers=admin,files={"document":("old.pdf",b"%PDF-1.4 old")}).status_code == 409
        assert client.get(file,headers=admin).content == b"%PDF-1.4 new"
        assert approve(aid).status_code == 409
        assert client.put(file,headers=admin,json={"status":"verified"}).is_success
        # A new intake must not redirect an existing applicant to a different year.
        later=AcademicYear(school_id=sid,name="2028",start_date=date(2028,1,1),end_date=date(2028,12,31))
        db.add(later)
        db.flush()
        changed=dict(setup,revision=1,academic_year_id=str(later.id))
        assert client.put("/admissions/intake",headers=admin,json=changed).status_code==200
        assert client.get(public).json()["year"]["name"]=="2028"
        if reply != "staff":
            from utils.admission_mail import deliver_code, deliver_status
            endpoint=public+"/offer"
            decision_url=f"/admissions/applications/{aid}/decision"
            assert client.put(decision_url,headers=admin,json={"status":"accepted","verified_guardian":True}).is_success
            assert client.post(track,json=credentials).json()["offer"]
            assert client.post(endpoint+"/code",json=dict(credentials,email="wrong@example.org")).status_code==404
            assert client.post(endpoint+"/code",json=credentials).is_success
            messages=[]
            with SessionLocal(bind=connection,join_transaction_mode="create_savepoint") as worker:
                assert deliver_code(worker,sid,messages.append)
                assert not deliver_code(worker,sid,messages.append)
            assert messages[0]["To"]==address
            otp=messages[0].get_content().split("Offer code: ")[1].split()[0]
            answer=dict(credentials,code=otp,decision="decline" if reply=="decline" else "accept")
            assert client.post(endpoint,json=dict(answer,code="wrong")).status_code==400
            if reply=="full":
                db.query(SchoolClass).filter_by(school_id=sid,class_id=room_id).update({"capacity":0})
            response=client.post(endpoint,json=answer)
            expected={"full":"waitlisted","accept":"enrolled","decline":"declined"}[reply]
            assert response.status_code==200,response.text
            assert response.json()["status"]==expected
            assert "setup" not in response.json() and "invite=" not in response.text
            assert client.post(endpoint,json=answer).status_code==404
            assert client.post(track,json=credentials).json()["status"]==expected
            assert db.query(StudentEnrollment).filter_by(school_id=sid).count()==int(reply=="accept")
            with SessionLocal(bind=connection,join_transaction_mode="create_savepoint") as worker:
                for _ in range(4):
                    assert deliver_status(worker,sid,messages.append)
                assert not deliver_status(worker,sid,messages.append)
            body=messages[-1].get_content()
            if reply=="accept":
                assert response.json()["scheduled"] is future
                assert response.json()["room"] in body
                token=body.split("/login#invite=")[1].split()[0]
                with SessionLocal(bind=connection,join_transaction_mode="create_savepoint") as guardian_db:
                    activate(guardian_db,address,token,"test password for intake only")
            else:
                assert "#invite=" not in body
            return
        assert approve(aid).json()["status"]=="accepted"
        assert client.post(public+"/offer/code",json=credentials).status_code==404
        assert client.post(track, json=credentials).json()["letter_available"]
        original = client.post(letter, json=credentials)
        assert original.headers["content-type"] == "application/pdf"
        assert "no-store" in original.headers["cache-control"]
        assert original.content.startswith(b"%PDF-")
        assert client.post(letter, json=dict(credentials,email="another@example.org")).status_code==404
        assert client.post(f"/admissions/public/{other}/letter", json=credentials).status_code==404
        url=f"/admissions/placement/{aid}"
        confirm=dict(school_id=str(sid),verified_guardian=True)
        assert client.post(url,headers=admin,json={**confirm,"class_id":str(uuid4())}).status_code==409
        result=client.post(url,headers=admin,json=confirm)
        assert result.status_code==200,result.text
        assert result.json()["scheduled"] is future
        entry=db.query(StudentEnrollment).filter_by(school_id=sid).one()
        assert entry.academic_year_id==year.id and entry.term_id==term.id
        assert entry.start_date==max(clock[0],year.start_date) and entry.is_current is not future
        assert result.json()["number"].startswith("2027") and result.json()["status"]=="enrolled"
        assert client.post(url,headers=admin,json=confirm).status_code==409
        rotated=client.post(url+"/renew",headers=admin)
        assert rotated.is_success and rotated.json()["setup"] != result.json()["setup"]
        code=rotated.json()["setup"].split("invite=")[1]
        with SessionLocal(bind=connection,join_transaction_mode="create_savepoint") as guardian_db:
            activate(guardian_db,address,code,"test password for intake only")
        assert client.post(url+"/renew",headers=admin).status_code==409
        assert db.query(ParentStudent).filter_by(school_id=sid).count()==(0 if future else 1)
        assert db.query(StudentEnrollment).filter_by(school_id=sid,class_id=room_id).count()==1
        assert client.put("/admissions/intake",headers=admin,json=dict(setup,revision=2)).status_code==200
        form["revision"]=3
        form["applicant_first_name"]="Sibling"
        second=submit().json()["reference"]
        docs=f"/admissions/file/{second}"
        fid=client.get(docs,headers=admin).json()[0]["id"]
        assert client.put(docs+"/"+fid,headers=admin,json={"status":"verified"}).is_success
        assert approve(second).json()["status"]=="waitlisted"
        assert client.post(letter, json=dict(credentials,reference=second)).status_code==404
        db.query(SchoolClass).filter_by(school_id=sid,class_id=room_id).update({"capacity":2})
        assert approve(second).json()["status"]=="accepted"
        from utils.admission_mail import deliver_status
        messages = []
        with SessionLocal(bind=connection,join_transaction_mode="create_savepoint") as mail_db:
            def offline(_):
                raise RuntimeError("offline")
            with pytest.raises(RuntimeError, match="offline"):
                deliver_status(mail_db, sid, offline)
            mail_db.rollback()
            while deliver_status(mail_db, sid, messages.append):
                assert len(messages) <= 8
            assert not deliver_status(mail_db, sid, messages.append)
        assert [m["Subject"].split(" — ")[1] for m in messages] == [
            "Submitted", "Under review", "Accepted", "Enrolled", "Submitted", "Under review", "Waiting list", "Accepted"]
        for message in messages:
            assert message["To"] == address
            body = message.get_body().get_content()
            assert f"/apply?school={sid}&track=1" in body
            assert "Unreadable" not in body
            files = list(message.iter_attachments())
            assert len(files) == int(message["Subject"].endswith("Accepted"))
            assert len(message.as_bytes()) <= 512 * 1024
        attachment = next(messages[2].iter_attachments())
        assert attachment.get_content_type()=="application/pdf"
        assert attachment.get_payload(decode=True)==original.content
        assert client.post(letter,json=credentials).content==original.content
        assert aid in messages[0].get_content()
        assert client.post(track, json=credentials).json()["status"] == "enrolled"
        sibling=client.post(f"/admissions/placement/{second}",headers=admin,json=confirm)
        assert sibling.status_code==200 and sibling.json()["setup"] is None
        form["applicant_first_name"]="Third"
        third=submit().json()["reference"]
        decision=client.put(f"/admissions/applications/{third}/decision", headers=admin,
                            json={"status":"rejected","notes":"Staff only"})
        assert decision.is_success
        assert client.put("/admissions/intake", headers=admin, json=dict(setup,revision=3,enabled=False)).is_success
        assert client.get(public).status_code == 404
        closed = client.post(track, json=dict(credentials, reference=third))
        assert client.post(letter,json=dict(credentials,reference=third)).status_code==404
        assert client.post(letter,json=credentials).content==original.content
        assert closed.json()["status"] == "rejected" and "Staff only" not in closed.text
        with SessionLocal(bind=connection,join_transaction_mode="create_savepoint") as mail_db:
            for _ in range(3):
                assert deliver_status(mail_db, sid, messages.append)
            assert not deliver_status(mail_db, sid, messages.append)
        assert "Not accepted" in messages[-1]["Subject"]
        assert "Staff only" not in messages[-1].get_content()
        if future:
            from routes.portal import my_portal
            from utils.school_context import SchoolContext
            from fastapi import Response
            from routes.portal import family_access
            from routes.school import current_school_workspace
            family_actor = SchoolContext(sid, "guardian", entry.scheduled_guardian_id)
            scheduled = my_portal(db, family_actor)
            assert len(scheduled["scheduled"])==2 and not scheduled["children"]
            assert all(item["classroom"]=="North" and item["admission_number"].startswith("2027")
                       for item in scheduled["scheduled"])
            account = SchoolContext(sid, "student", entry.student_id)
            preview = my_portal(db, account)
            assert preview["status"] == "scheduled" and preview["classroom"] == "North"
            assert preview["start"] == entry.start_date and preview["student_id"] == entry.student_id
            assert preview["admission_number"].startswith("2027")
            assert set(preview) == {"portal", "status", "student_id", "name", "admission_number",
                                    "grade", "classroom", "year", "start"}
            def placement_state():
                [key] = current_school_workspace(Response(), account, db).learner_placements
                scope = family_access(Response(), db, family_actor)
                assert scope["school_id"] == sid and key in scope["placements"]
                assert len(set(scope["placements"])) == 2
                return key, scope

            before, reserved = placement_state()
            siblings = sorted(row["student_id"] for row in scheduled["scheduled"])
            assert reserved["scheduled"] == siblings and not reserved["active"]
            assert reserved["placements"] == sorted(row["placement"] for row in scheduled["scheduled"])
            assert intake_calendar.activate_due(db,sid)==0
            assert placement_state() == (before, reserved)
            assert db.query(StudentEnrollment).filter_by(status="scheduled").count()==2
            clock[0]=date(2027,1,1)
            assert intake_calendar.activate_due(db,sid)==2
            active = my_portal(db, account)
            assert "assignments" in active and active["admission_number"] == preview["admission_number"]
            after, admitted = placement_state()
            assert after != before and set(reserved["placements"]).isdisjoint(admitted["placements"])
            assert admitted["active"] == siblings and not admitted["scheduled"]
            children = my_portal(db, family_actor)["children"]
            assert admitted["placements"] == sorted(row["placement"] for row in children)
            def events():
                return set(db.scalars(text("SELECT id FROM tutor_access_log WHERE school_id=:sid"), {"sid":sid}))
            recorded = events()
            assert intake_calendar.activate_due(db,sid)==0
            db.flush()
            assert placement_state() == (after, admitted) and events() == recorded
        assert db.query(ParentStudent).filter_by(school_id=sid).count()==2
        from utils.auth.local_school import start, current, COOKIE
        from routes.portal import my_portal
        from fastapi import Response
        with SessionLocal(bind=connection,join_transaction_mode="create_savepoint") as login_db:
            response=Response()
            start(login_db,address,"test password for intake only",response)
            cookie=response.headers["set-cookie"].split(";")[0]
            assert cookie.startswith(COOKIE+"=")
        with SessionLocal(bind=connection,join_transaction_mode="create_savepoint") as portal_db:
            visitor=Request({"type":"http","method":"GET","headers":[(b"cookie",cookie.encode())]})
            guardian=current(visitor,portal_db)
            family=select_school(portal_db,guardian,b)
            assert family.role=="guardian" and len(my_portal(portal_db,family)["children"])==2
            if future:
                assert family_access(Response(), portal_db, family) == admitted
                with pytest.raises(HTTPException) as foreign:
                    select_school(portal_db, guardian, a)
                assert foreign.value.status_code == 403


def test_school_reset(workspace):
    from secrets import token_urlsafe
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from database.session import get_db
    from database.multi_tenant_school_management.schemas.school import SchoolCreate
    from routes import auth
    from scripts.provision_local_school import provision
    from scripts.provision_local_platform import provision as platform
    from utils.auth import recovery, local_school

    fixture_db, *_ = workspace
    conn = fixture_db.connection()
    def session():
        with SessionLocal(bind=conn, join_transaction_mode="create_savepoint") as db:
            yield db
    app = FastAPI()
    app.include_router(auth.router)
    app.dependency_overrides[get_db] = session
    origin = auth.settings.TUTOR_FRONTEND_URL.rstrip("/")
    email, other = [f"{uuid4()}@example.org" for _ in range(2)]
    old, new = token_urlsafe(24), token_urlsafe(24)
    for db in session():
        invite = provision(db, email, SchoolCreate(name=str(uuid4()), category="learning_center"))
    for db in session():
        key = platform(db, other, "Reviewer")
        db.commit()
    for db in session():
        local_school.activate(db, other, key, old, channel="local_platform")
    mailbox = []
    forgot, reset = "/auth/school/forgot-password", "/auth/school/reset-password"
    with TestClient(app, base_url=origin, client=("192.0.2.48", 50000)) as client:
        assert client.post(forgot, json={"email": email}).status_code == 403
        client.headers["origin"] = origin
        for address in [other, email, "missing@example.org"]:
            assert client.post(forgot, json={"email": address}).json() == {"accepted": True}
        for db in session():
            assert not recovery.deliver_one(db, mailbox.append)
            local_school.activate(db, email, invite, old, channel="local_school")
        def login(password):
            return client.post("/auth/school/login", json=dict(email=email,password=password)).status_code
        assert login(old) == 200
        assert client.post(forgot, json={"email": email.upper()}).status_code == 202
        for db in session():
            assert recovery.deliver_one(db, mailbox.append)
            recovery.request_link(db, email)
            assert not recovery.deliver_one(db, mailbox.append)
            db.execute(text("UPDATE tutor_local_accounts SET reset_expires=now()-interval '1 minute', reset_requested=now()-interval '6 minutes' WHERE email=:e"),{"e":email})
            db.commit()
        def submit(address=email, password=new):
            token = mailbox[-1].get_content().split("#reset=")[1].split()[0]
            return client.post(reset, json=dict(email=address, password=password, token=token)).status_code
        assert submit() == 401
        for db in session():
            recovery.request_link(db, email)
            assert recovery.deliver_one(db, mailbox.append)
        assert submit(other) == 401
        assert submit(password="short") == 422
        assert submit(password=old) == 409
        assert client.get("/auth/me").status_code == 200
        assert submit() == 200
        assert client.get("/auth/me").status_code == 401
        assert submit() == 401
        assert login(old) == 401
        assert login(new) == 200


def test_admin_school_users(workspace):
    from fastapi import Response
    from routes import school_users as users
    from routes.school_setup import configure, Setup, options
    from database.multi_tenant_school_management.models import Grade, Subject
    from utils.auth.invitations import deliver_invitation
    from utils.school_context import SchoolContext
    from utils.school_date import school_today
    db, actor, (other, school), _ = workspace
    ctx = select_school(db, actor, school)
    sid = school.id
    with pytest.raises(HTTPException):
        users.admins(SchoolContext(sid, "teacher", actor.id))
    db.add_all([Grade(name=uuid4().hex), Subject(name=uuid4().hex)])
    db.flush()
    catalog = options(db, ctx)
    today = school_today(db, sid)
    dates = dict(start_date=today.replace(month=1, day=1), end_date=today.replace(month=12, day=31))
    configure(Setup(school_id=sid, calendar=dict(name="Year", **dates, terms=[dict(name="First", **dates)]),
        classes=[dict(grade_id=catalog["grades"][0]["id"], name=uuid4().hex, capacity=1,
                      subjects=[catalog["subjects"][0]["id"]])]), db, ctx)
    data = users.directory(Response(), db, ctx)
    def profile(role, **kwargs):
        return users.Registration(school_id=sid, role=role, first_name=role, last_name="Test",
            email=f"{uuid4()}@example.org", date_of_birth="2001-03-04", gender="female",
            nationality="Mosotho", **kwargs)
    teacher = profile("teacher", send=True)
    with pytest.raises(HTTPException, match="School changed"):
        users.register(teacher.model_copy(update={"school_id": other.id}), db, ctx)
    key = users.register(teacher, db, ctx)["id"]
    with pytest.raises(HTTPException, match="unique"):
        users.register(teacher, db, ctx)
    invite = users.Invitation(school_id=sid, email=teacher.email)
    with pytest.raises(HTTPException, match="wait"):
        users.invite(key, invite, db, ctx)
    with pytest.raises(HTTPException, match="School user not found"):
        users.invite(key, users.Invitation(school_id=other.id, email=teacher.email), db,
                     SchoolContext(other.id, "school_admin", actor.id))
    sent = []
    assert deliver_invitation(db, sent.append)
    assert sent[0]["To"] == teacher.email and "/login#invite=" in sent[0].get_content()
    assert not deliver_invitation(db, sent.append)
    pause = users.Access(school_id=sid, active=False, expected_active=True, reason="Temporary leave")
    users.access(key, pause, db, ctx)
    with pytest.raises(HTTPException, match="Access changed"):
        users.access(key, pause, db, ctx)
    with pytest.raises(HTTPException, match="active"):
        users.invite(key, invite, db, ctx)
    assert db.scalar(text("SELECT invite_digest IS NULL FROM tutor_local_accounts WHERE email=:email"),
                     {"email":teacher.email})
    users.access(key, pause.model_copy(update={"active":True, "expected_active":False}), db, ctx)
    student = profile("student", class_id=data["rooms"][0]["id"], year_id=data["years"][0]["id"])
    registered = users.register(student, db, ctx)
    assert registered["number"] and not registered["queued"]
    entries = users.directory(Response(), db, ctx)["people"]
    assert any(row["teacher"] and row["active"] for row in entries)
    assert any(row["number"] == registered["number"] and row["placement"]["status"] == "active" for row in entries)
    with pytest.raises(HTTPException, match="full"):
        users.register(student.model_copy(update={"email":f"{uuid4()}@example.org","first_name":"Second"}), db, ctx)


@pytest.mark.parametrize("basis", ["annual", "final"])
def test_school_progression_policy(workspace, monkeypatch, basis):
    from datetime import date
    from database.multi_tenant_school_management.models import (
        Class, Grade, Person, SchoolClass, SchoolGradeSubject, Student, StudentEnrollment, Subject)
    from database.multi_tenant_school_management.models.academic_core import (
        AcademicTerm, Assessment, AssessmentResult)
    from routes import academic_core as ac, year_end as end
    from utils.school_policy import Promotion

    db, user, (other, school), _ = workspace
    ctx = select_school(db, user, school)
    sid = school.id
    monkeypatch.setattr(end, "school_today", lambda *_: date(2028, 1, 1))

    def calendar(year, current):
        return ac.create_calendar(ac.CalendarCreate(name=str(year), start_date=date(year, 1, 1),
            end_date=date(year, 12, 31), current_sequence=current, terms=[dict(name=f"Term {i+1}",
            start_date=date(year, i*3+1, 1), end_date=date(year, i*3+3, 28)) for i in range(4)]), db, ctx)

    old, new = calendar(2027, 4), calendar(2028, None)
    terms = db.query(AcademicTerm).filter_by(academic_year_id=old.id).order_by(AcademicTerm.sequence).all()
    prefix = uuid4().hex[:10] + "-"
    subjects = [Subject(name=prefix+n) for n in ("English", "Mathematics", "Sesotho", "Science", "Life Skills", "Social Studies")]
    grades = [Grade(name=prefix+n) for n in ("Grade-R", "Grade-1", "Grade-2", "Grade-12")]
    db.add_all(grades + subjects)
    db.flush()
    rooms = []
    for grade in grades:
        room = Class(name=prefix+"A", grade_id=grade.id)
        db.add(room)
        db.flush()
        rooms.append(room.id)
        db.add(SchoolClass(school_id=sid, class_id=room.id, capacity=10))
        for subject in subjects:
            db.add(SchoolGradeSubject(school_id=sid, grade_id=grade.id, subject_id=subject.id,
                                      daily_credit_hours=1, weekly_credit_hours=5))
    db.flush()
    cfg = ac.get_configuration(db, ctx)
    cfg.rules.weights = {"assignment": 20, "quiz": 10, "test": 20, "exam": 50}
    cfg.rules.promotion = Promotion(average=50, pass_mark=50, subjects=4, basis=basis,
        all_subjects=True, compulsory=[s.id for s in subjects[:3]], grade_order=[g.id for g in grades])
    bad = cfg.model_copy(deep=True)
    bad.rules.promotion.compulsory = [uuid4()]
    with pytest.raises(HTTPException, match="Compulsory"):
        ac.save_configuration(bad, db, ctx)
    ac.save_configuration(cfg, db, ctx)
    pupils = []
    for room in (rooms[1], rooms[1], rooms[-1]):
        uid = uuid4()
        db.add(User(id=uid, school_id=sid, username=str(uid), email=f"{uid}@example.org", role="student"))
        db.flush()
        db.add(SchoolMembership(school_id=sid, user_id=uid, role="student"))
        db.flush()
        db.add(Person(id=uid, first_name="Test", last_name="Learner", gender="female",
                      date_of_birth=date(2010, 1, 1), nationality="Mosotho"))
        db.flush()
        db.add(Student(id=uid, admission_number=uuid4().hex[:12], class_id=room))
        db.flush()
        pupils.append(StudentEnrollment(school_id=sid, student_id=uid, class_id=room,
                                         academic_year_id=old.id, start_date=old.start_date))
    db.add_all(pupils)
    db.flush()
    for term in terms:
        for room in (rooms[1], rooms[-1]):
            for subject in subjects:
                for category in cfg.rules.weights:
                    item = Assessment(id=uuid4(), school_id=sid, academic_year_id=old.id, term_id=term.id,
                        subject_id=subject.id, class_id=room, title=category, assessment_type=category,
                        assessment_date=term.end_date, max_score=100, weight=1, is_locked=True, is_published=True)
                    db.add(item)
                    db.flush()
                    for i, pupil in enumerate(pupils):
                        if pupil.class_id != room:
                            continue
                        score = (60 if term.sequence < 4 else 80) if i == 0 else 70
                        if i == 0:
                            # Offsetting differences under the default 20% assignment / 50% exam.
                            score += {"assignment": -25, "exam": 10}.get(category, 0)
                        if i == 1 and subject == subjects[2]:
                            score = 49
                        result = AssessmentResult(school_id=sid, assessment_id=item.id,
                                                  student_id=pupil.student_id, score=score)
                        db.add(result)
    db.flush()
    data = end.workspace(db, ctx)
    by_id = {r["student"]: r for r in data["learners"]}
    assert [by_id[p.student_id]["recommendation"] for p in pupils] == ["Eligible", "Review", "Eligible"]
    assert by_id[pupils[0].student_id]["mean"] == (65 if basis == "annual" else 80)
    card = ac.report_card(pupils[0].student_id, terms[-1].id, db, ctx)
    assert card["annual_average"] == (65 if basis == "annual" else None)
    assert card["promotion"] == "Eligible"
    result.score = None
    db.flush()
    assert next(r for r in end.workspace(db, ctx)["learners"] if r["student"] == pupils[-1].student_id
                )["recommendation"] == "Incomplete"
    result.score = 70
    db.flush()
    from utils.school_policy import GradeRules
    from routes.portal import my_portal
    from utils.school_context import SchoolContext
    cfg = ac.get_configuration(db, ctx)
    extra = Subject(name=prefix+"Music")
    db.add(extra)
    db.flush()
    db.add(SchoolGradeSubject(school_id=sid, grade_id=grades[1].id, subject_id=extra.id,
                              daily_credit_hours=1, weekly_credit_hours=5))
    db.flush()
    options = ac.progression_options(db, ctx)
    assert extra.id not in {s["id"] for s in options["subjects"]}
    assert [g["id"] for g in options["grades"] if extra.id in {s["id"] for s in g["subjects"]}] == [grades[1].id]
    cfg.rules.grade_rules = {grades[-1].id: GradeRules(
        promotion=Promotion(average=50, pass_mark=50, subjects=3, compulsory=[extra.id]))}
    with pytest.raises(HTTPException, match="Compulsory"):
        ac.save_configuration(cfg, db, ctx)
    cfg.rules.grade_rules = {uuid4(): GradeRules(weights={"exam": 100})}
    with pytest.raises(HTTPException, match="grade offered"):
        ac.save_configuration(cfg, db, ctx)
    cfg.rules.grade_rules = {grades[1].id: GradeRules(weights={"exam": 100},
        promotion=Promotion(average=60, pass_mark=60, subjects=4, basis="annual", all_subjects=False,
                            compulsory=[subjects[2].id])),
        grades[-1].id: GradeRules(promotion=Promotion(average=71, pass_mark=50, subjects=3, basis="final"))}
    bad = cfg.model_copy(deep=True)
    bad.rules.grade_rules[grades[1].id].promotion.compulsory = [uuid4()]
    with pytest.raises(HTTPException, match="Compulsory"):
        ac.save_configuration(bad, db, ctx)
    from utils.school_policy import Band, ReportTemplate
    cfg.rules.grades = [Band(minimum=0, label="Default")]
    junior = cfg.rules.grade_rules[grades[1].id]
    junior.grades = [Band(minimum=0, label="Learning"), Band(minimum=90, label="Mastered")]
    junior.report = ReportTemplate(template="detailed", report_title="Junior results",
                                   report_note="Keep learning", signature="Class teacher")
    cfg.rules.grade_rules[grades[-1].id].report = ReportTemplate(
        template="summary", report_title="Senior results", report_note="")
    saved = ac.save_configuration(cfg, db, ctx)
    assert saved.rules.weights["exam"] == 50
    from routes.report_review import class_position
    room = db.get(Class, rooms[1])
    def place(index):
        return class_position(db, sid, room, terms[-1].id, pupils[index].student_id)
    assert place(0) == "1 of 2 ranked" and place(1) == "2 of 2 ranked"
    with db.begin_nested() as transaction:
        db.query(AssessmentResult).filter_by(school_id=sid, student_id=pupils[1].student_id).update({"score": 90})
        assert place(0) == place(1) == "1 of 2 ranked"
        db.query(AssessmentResult).filter_by(school_id=sid, student_id=pupils[1].student_id).update({"score": None})
        assert place(0) == "1 of 1 ranked" and place(1) == "Incomplete"
        transaction.rollback()
    by_id = {r["student"]: r for r in end.workspace(db, ctx)["learners"]}
    assert [by_id[p.student_id]["recommendation"] for p in pupils] == ["Eligible", "Review", "Review"]
    assert [by_id[p.student_id]["mean"] for p in pupils] == [75, 66.5, 70]
    assert [by_id[p.student_id]["annual"] for p in pupils] == [True, True, False]
    learner = SchoolContext(sid, "student", pupils[0].student_id)
    card = ac.report_card(learner.user_id, terms[-1].id, db, learner)
    assert card["overall_percentage"] == 90 and card["annual_average"] == 75
    assert card["overall_grade"] == "Mastered" and card["template"] == "detailed"
    assert card["report_note"] == "Keep learning" and card["signature"] == "Class teacher"
    assert all(row["grade"] == "Mastered" for row in card["subjects"])
    senior = ac.report_card(pupils[-1].student_id, terms[-1].id, db, ctx)
    assert senior["overall_grade"] == "Default" and senior["template"] == "summary"
    assert my_portal(db, learner)["reports"][0]["grade"] == "Mastered"
    assert my_portal(db, learner)["reports"][0]["average"] == 90
    assert ac.report_pdf(learner.user_id, terms[-1].id, db, learner).body.startswith(b"%PDF")
    del saved.rules.grade_rules[grades[-1].id]
    ac.save_configuration(saved, db, ctx)
    plan = end.Plan(school_id=sid, source=old.id, target=new.id, decisions=[
        end.Choice(enrollment=pupils[0].id, action="promote", destination=rooms[2]),
        end.Choice(enrollment=pupils[1].id, action="repeat", destination=rooms[1]),
        end.Choice(enrollment=pupils[2].id, action="graduate")])
    for action, dest, error in [("graduate", None, "final grade"), ("promote", rooms[3], "next grade")]:
        invalid = plan.model_copy(deep=True)
        invalid.decisions[0] = end.Choice(enrollment=pupils[0].id, action=action, destination=dest)
        with pytest.raises(HTTPException, match=error):
            end.preview(invalid, db, ctx)
    preview = end.preview(plan, db, ctx)
    assert not preview["overrides"]
    outcome = end.complete(end.Confirm(school_id=sid, preview=preview["preview"], confirm=True), db, ctx)
    assert outcome["counts"] == {"promote": 1, "repeat": 1, "graduate": 1}
    assert pupils[2].status == "graduated"
    assert {r.student_id: r.class_id for r in db.query(StudentEnrollment).filter_by(
        school_id=sid, is_current=True, academic_year_id=new.id)} == {
            pupils[0].student_id: rooms[2], pupils[1].student_id: rooms[1]}

    # The learner is now in Grade 2, but the report still uses Grade 1 settings.
    previous = ac.report_card(learner.user_id, terms[-1].id, db, learner)
    assert previous["report_title"] == "Junior results" and previous["overall_grade"] == "Mastered"
    assert ac.report_card(learner.user_id, terms[-1].id, db, learner)["overall_percentage"] == 90
    assert my_portal(db, learner)["reports"][0]["average"] == 90


def test_grade_policy_inheritance():
    from pydantic import ValidationError
    from utils.school_policy import GradeRules, Promotion, Rules
    grade = uuid4()
    defaults = Rules(grades=[], attendance_days=[1], exam_days=[2], report_title="Test",
                     report_note="", leave_limit=None, weights={"quiz": 100},
                     promotion=Promotion(average=45, pass_mark=40, subjects=1))
    defaults.grade_rules[grade] = GradeRules(promotion="manual")
    assert defaults.for_grade(grade).promotion is None
    assert defaults.for_grade(grade).weights == {"quiz": 100}
    defaults.grade_rules[grade] = GradeRules(weights={})
    assert defaults.for_grade(grade).weights == {}
    assert defaults.for_grade(grade).promotion == defaults.promotion
    assert defaults.for_grade(uuid4()).weights == {"quiz": 100}
    with pytest.raises(ValidationError):
        GradeRules(weights={"assignment": 99})
    with pytest.raises(ValidationError):
        GradeRules(promotion=Promotion(average=50, pass_mark=45, subjects=2, grade_order=[grade]))


def test_grade_report_validation_and_inheritance():
    from pydantic import ValidationError
    from utils.school_policy import GradeRules, Rules
    grade = uuid4()
    rules = Rules(grades=[dict(minimum=0, label="Pass")], attendance_days=[1], exam_days=[1],
                  leave_limit=None, report_title="School report", report_note="School note")
    rules.grade_rules[grade] = GradeRules(grades=[])
    assert rules.for_grade(grade).grade(80) is None
    assert rules.for_grade(grade).report_title == "School report"
    assert rules.for_grade(uuid4()).grade(80) == "Pass"
    for bands in [[(10, "A")], [(0, "A"), (50, "a")], [(0, "C"), (70, "B"), (60, "A")]]:
        with pytest.raises(ValidationError):
            GradeRules(grades=[dict(minimum=m, label=n) for m, n in bands])
    with pytest.raises(ValidationError):
        GradeRules(report=dict(report_title="Test", report_note="", template="invalid"))


def exercise_report_review(db, ctx, learner, staff, assignment, term, other):
    from base64 import b64encode, b64decode
    from io import BytesIO
    from PIL import Image
    from routes import report_review as rr
    from routes.portal import my_portal
    from utils.school_context import SchoolContext

    uid = learner.user_id
    image = BytesIO()
    Image.new("RGB", (50, 30), "navy").save(image, format="PNG")
    logo = b64encode(image.getvalue()).decode()
    style = rr.save_style(rr.Style(reviewed=True, logo=logo, attendance=True, position=True), db, ctx)
    assert rr.get_style(db, SchoolContext(other.id, "school_admin", ctx.user_id)).logo == ""
    with pytest.raises(HTTPException, match="class teacher"):
        rr.get_draft(uid, term.id, db, staff)
    assignment.is_class_teacher = True
    db.flush()
    teacher = rr.Sign(comment="Good work", name="Teacher", image=logo)
    principal = rr.Sign(comment="Well done", name="Principal", image=logo)
    with pytest.raises(HTTPException, match="Principal"):
        rr.edit(uid, term.id, rr.Edit(revision=0, teacher=teacher, principal=principal), db, staff)
    rr.edit(uid, term.id, rr.Edit(revision=0, teacher=teacher), db, staff)
    old = rr.preview(uid, term.id, db, ctx)
    rr.edit(uid, term.id, rr.Edit(revision=1, teacher=teacher, principal=principal), db, ctx)
    assert rr.get_draft(uid, term.id, db, staff)["principal"] is None
    with pytest.raises(HTTPException, match="changed"):
        rr.publish(uid, term.id, rr.Approval(preview=old["preview"]), db, ctx)
    with pytest.raises(HTTPException, match="awaiting"):
        rr.ac.report_pdf(uid, term.id, db, learner)
    assert not my_portal(db, learner)["reports"][0]["available"]
    preview = rr.preview(uid, term.id, db, ctx)
    rr.publish(uid, term.id, rr.Approval(preview=preview["preview"]), db, ctx)
    assert my_portal(db, learner)["reports"][0]["available"]
    assert rr.ac.report_pdf(uid, term.id, db, learner).body == b64decode(preview["pdf"])
    rr.edit(uid, term.id, rr.Edit(revision=3, teacher=rr.Sign(comment="Private correction")), db, staff)
    assert rr.ac.report_pdf(uid, term.id, db, learner).body == b64decode(preview["pdf"])
    with pytest.raises(HTTPException, match="restricted"):
        rr.ac.report_pdf(uid, term.id, db, staff)
    from routes import class_reports as bulk
    room = assignment.class_id
    assert room in [x["id"] for x in bulk.classes(db,ctx)]
    assert uid in [x["id"] for x in bulk.roster(room,term.id,db,ctx)]
    pending = bulk.preview(room,term.id,uid,db,ctx)
    assert not pending["unchanged"]
    batch = bulk.Batch(reports=[bulk.Item(student=uid,preview=pending["preview"])])
    with pytest.raises(HTTPException,match="Roster"):
        bulk.publish(room,term.id,bulk.Batch(reports=batch.reports*2),db,ctx)
    with pytest.raises(HTTPException,match="changed"):
        bulk.publish(room,term.id,bulk.Batch(reports=[bulk.Item(student=uid,preview=preview["preview"])]),db,ctx)
    assert bulk.publish(room,term.id,batch,db,ctx)=={"published":1,"queued":0}
    assert bulk.preview(room,term.id,uid,db,ctx)["unchanged"]
    from routes import class_exports as exports
    from zipfile import ZipFile
    from pypdf import PdfReader
    from fastapi import Response
    assert exports.summary(room,term.id,Response(),db,ctx)["count"] == 1
    rr.edit(uid,term.id,rr.Edit(revision=5,teacher=rr.Sign(comment="Unpublished note")),db,staff)
    archive = exports.export(room,term.id,"zip",db,ctx)
    with ZipFile(BytesIO(archive.body)) as z:
        name, = z.namelist()
        assert "/" not in name and z.read(name)==b64decode(pending["pdf"])
    result = exports.export(room,term.id,"pdf",db,ctx)
    assert result.headers["Cache-Control"] == "private, no-store"
    content = PdfReader(BytesIO(result.body)).pages[0].extract_text()
    assert "Private correction" in content and "Unpublished note" not in content
    with pytest.raises(HTTPException,match="Delivery"):
        exports.retry(room,term.id,exports.Retry(keys=["stale"]),db,ctx)
    with pytest.raises(HTTPException):
        exports.export(room,term.id,"zip",db,SchoolContext(other.id,"school_admin",ctx.user_id))
    assert rr.ac.report_pdf(uid,term.id,db,learner).body == b64decode(pending["pdf"])
    with pytest.raises(HTTPException,match="changed"):
        bulk.publish(room,term.id,batch,db,ctx)
    exercise_activity(db,ctx,room,term.id,uid,learner)
    rr.save_style(rr.Style(revision=rr.get_style(db,ctx).revision), db, ctx)
    with pytest.raises(HTTPException,match="Enable"):
        bulk.roster(room,term.id,db,ctx)


def test_report_artwork_and_permissions():
    from routes import report_review as rr
    from pydantic import ValidationError
    from utils.school_context import SchoolContext
    for bad in [dict(logo="not an image"), dict(primary="white"), dict(accent="#12")]:
        with pytest.raises(ValidationError):
            rr.Style(**bad)
    for role in ("teacher", "class_teacher", "student", "guardian"):
        with pytest.raises(HTTPException):
            rr.managers(SchoolContext(uuid4(), role, uuid4()))


def test_report_mail_private_attachment_and_relay_limit():
    from types import SimpleNamespace
    from utils.report_mail import message_for
    row = SimpleNamespace(school_id=uuid4(),student_id=uuid4(),term_id=uuid4(),guardian_id=uuid4(),
                          published_at="stamp",name="Test",published=b"%PDF-test")
    msg = message_for(row,"family@example.org")
    assert list(msg.iter_attachments())[0].get_payload(decode=True) == row.published
    assert msg["To"]=="family@example.org" and not msg["Cc"] and not msg["Bcc"]
    row.published = b"x"*524288
    alternate = message_for(row,"family@example.org")
    assert not list(alternate.iter_attachments()) and len(alternate.as_bytes()) < 524288
    assert "family=results" in alternate.get_body().get_content()


def exercise_activity(db,ctx,room,term,uid,learner):
    from types import SimpleNamespace
    from fastapi import Response
    from routes import class_exports,report_tracking as track,report_review as rr
    from routes.school_intake import _guardian
    from database.multi_tenant_school_management.models import ParentStudent
    from utils.school_context import SchoolContext
    from utils.report_mail import deliver_reminder

    sid = ctx.school_id
    email = f"{uuid4()}@example.org"
    guardian,_ = _guardian(db,SimpleNamespace(school_id=sid,guardian_email=email,guardian_name="Parent"),ctx.user_id)
    db.add(ParentStudent(school_id=sid,parent_id=guardian,student_id=uid))
    db.execute(text("UPDATE tutor_local_accounts SET password_hash='test' WHERE user_id=:g"),dict(g=guardian))
    db.get(School,sid).is_registered=True
    db.commit()
    parent = SchoolContext(sid,"guardian",guardian)
    def activity():
        return class_exports.summary(room,term,Response(),db,ctx)["activity"][0]
    from routes.report_monitor import monitor
    def dashboard():
        response = Response()
        data = monitor(response,db,ctx)
        assert "no-store" in response.headers["Cache-Control"]
        return next(x for x in data["rows"] if x["student_id"]==uid and x["guardian"]==guardian)
    initial = activity()
    # End just the placement in a savepoint. The identity, role, historical
    # term, published PDF and family link remain valid in this fixture.
    from database.multi_tenant_school_management.models import StudentEnrollment
    from routes import portal, school
    def places():
        return school.current_school_workspace(Response(), learner, db).learner_placements
    original_places = places()
    assert original_places
    savepoint = db.begin_nested()
    try:
        current = db.query(StudentEnrollment).filter_by(
            school_id=sid, student_id=uid, is_current=True, status="active").one()
        current.is_current, current.status = False, "completed"
        current.end_date = current.start_date
        db.flush()
        assert places() != original_places
        assert uid not in portal.family_access(Response(), db, parent)["active"]
        with pytest.raises(HTTPException) as hidden:
            portal.my_portal(db, learner)
        assert hidden.value.status_code == 404
        for audience in (learner, parent):
            for read in (rr.ac.report_card, rr.ac.report_pdf):
                with pytest.raises(HTTPException) as denied:
                    read(uid, term, db, audience)
                assert denied.value.status_code == 403
        with pytest.raises(HTTPException) as stale:
            track.confirm(uid,term,track.Receipt(publication=initial["stamp"]),db,parent)
        assert stale.value.status_code == 403
    finally:
        savepoint.rollback()
    assert places() == original_places
    assert activity() == initial
    assert dashboard()["status"]=="off"
    assert initial["eligible"] and not initial["downloaded"]
    selection = track.Selection(keys=[initial["key"]])
    assert track.remind(room,term,selection,db,ctx)["queued"]==1
    assert track.remind(room,term,selection,db,ctx)["queued"]==0
    assert dashboard()["status"]=="manual" and dashboard()["next_at"]
    box = []
    assert deliver_reminder(db,sid,box.append)
    assert box[0]["To"]==email and not list(box[0].iter_attachments())
    assert activity()["cooldown"] and not activity()["eligible"]
    rr.ac.report_pdf(uid,term,db,parent,inline=True)
    assert activity()["opened"] and not activity()["downloaded"]
    rr.ac.report_pdf(uid,term,db,parent)
    assert activity()["downloaded"]
    receipt=track.Receipt(publication=initial["stamp"])
    with pytest.raises(HTTPException):
        track.confirm(uid,term,receipt,db,learner)
    track.confirm(uid,term,receipt,db,parent)
    assert activity()["confirmed"]
    tracked = dashboard()
    assert tracked["confirmed"] and tracked["downloaded"] and tracked["opened"]
    assert tracked["status"]=="seen" and not tracked["next_at"]
    assert [e["status"] for e in tracked["history"]]==["queued","sent"]
    db.execute(text("UPDATE tutor_report_review SET published_at=clock_timestamp()+interval '1 second' WHERE student_id=:uid AND term_id=:term"),dict(uid=uid,term=term))
    db.commit()
    with pytest.raises(HTTPException,match="changed"):
        track.confirm(uid,term,receipt,db,parent)
    latest = activity()
    assert latest["eligible"] and not latest["confirmed"]
    assert track.remind(room,term,selection,db,ctx)["queued"]==0
    assert track.remind(room,term,track.Selection(keys=[latest["key"]]),db,ctx)["queued"]==1
    rr.ac.report_pdf(uid,term,db,parent)
    assert not deliver_reminder(db,sid,box.append) and len(box)==1
    from utils.report_mail import deliver_automatic
    previous = rr.get_style(db,ctx)
    schedule = rr.save_style(previous.model_copy(update=dict(automatic=True,first_days=2,interval_days=4,max_reminders=2)),db,ctx)
    assert not deliver_automatic(db,sid,box.append)
    # Give this new publication its own timestamp within the test's outer transaction.
    db.execute(text("DELETE FROM tutor_report_activity WHERE student_id=:uid"),dict(uid=uid))
    rr.save_pdf(db,ctx,uid,term,b"%PDF-test","test")
    db.commit()
    assert not deliver_automatic(db,sid,box.append)
    def age(days):
        for table in ("tutor_report_review","tutor_report_activity"):
            db.execute(text(f"""UPDATE {table} SET published_at=now()-interval '24 hours'*:days
                WHERE student_id=:uid AND term_id=:term"""),dict(uid=uid,term=term,days=days))
        db.commit()
    age(1)
    from datetime import timedelta
    tracked = dashboard()
    assert tracked["status"]=="automatic" and tracked["next_at"]==tracked["published_at"]+timedelta(days=2)
    assert not tracked["history"]
    assert not deliver_automatic(db,sid,box.append)
    age(2)
    assert deliver_automatic(db,sid,box.append)
    assert len(box)==2 and box[-1]["To"]==email and not list(box[-1].iter_attachments())
    assert not deliver_automatic(db,sid,box.append)
    def since(days):
        db.execute(text("""UPDATE tutor_report_activity SET auto_last_at=now()-interval '24 hours'*:days,
            reminded_at=now()-interval '24 hours'*:days WHERE student_id=:uid"""),dict(uid=uid,days=days))
        db.commit()
    since(3)
    assert not deliver_automatic(db,sid,box.append)
    since(4)
    assert deliver_automatic(db,sid,box.append)
    assert activity()["automatic_count"]==2
    assert dashboard()["status"]=="exhausted" and dashboard()["next_at"] is None
    assert [e["attempt"] for e in dashboard()["history"]]==[1,2]
    from routes.report_monitor import MonitorFilters, export_monitor
    from io import BytesIO
    from openpyxl import load_workbook
    from pypdf import PdfReader
    selected = MonitorFilters(room=str(room), term=str(term), query=email.upper(), status="exhausted")
    workbook = export_monitor("xlsx", selected, db, ctx)
    assert "no-store" in workbook.headers["Cache-Control"]
    sheets = load_workbook(BytesIO(workbook.body))
    assert sheets["Limit reached"]["F5"].value == email
    assert sheets["Parent activity"]["N5"].value == 2
    assert sheets["Parent activity"]["P5"].value is None
    assert sheets["Reminder history"].max_row == 6
    assert dict(list(sheets["Summary"].values)[4:])["Limit reached"] == 1
    report = export_monitor("pdf", selected, db, ctx)
    printed = " ".join(page.extract_text() for page in PdfReader(BytesIO(report.body)).pages)
    assert "Limit reached" in printed and "Reminder history" in printed and "2/2" in printed
    for change in (dict(room=str(uuid4())), dict(term=str(uuid4())), dict(status="scheduled")):
        with pytest.raises(HTTPException) as missing:
            export_monitor("xlsx", selected.model_copy(update=change), db, ctx)
        assert missing.value.status_code == 404
    since(8)
    assert not deliver_automatic(db,sid,box.append)
    schedule = rr.save_style(schedule.model_copy(update={"max_reminders":3}),db,ctx)
    def offline(message):
        raise RuntimeError("test relay offline")
    with pytest.raises(RuntimeError,match="offline"):
        deliver_automatic(db,sid,offline)
    assert dashboard()["history"][-1]["status"]=="failed"
    assert activity()["automatic_state"]=="failed" and activity()["automatic_count"]==3
    schedule = rr.save_style(schedule.model_copy(update={"automatic":False}),db,ctx)
    assert not db.scalar(text("SELECT auto_address FROM tutor_report_activity WHERE student_id=:uid"),dict(uid=uid))
    rr.save_style(schedule.model_copy(update={"automatic":True,"max_reminders":4}),db,ctx)
    since(5)
    assert not deliver_automatic(db,sid,box.append)


def test_school_reminder_fields():
    from routes.report_review import Style
    from pydantic import ValidationError
    assert not Style().automatic
    for data in [dict(first_days=0),dict(interval_days=-1),dict(max_reminders=31),dict(interval_days=2.5)]:
        with pytest.raises(ValidationError):
            Style(**data)


def test_policy_versions_per_school(workspace, monkeypatch):
    from datetime import date, timedelta
    from routes import academic_core as ac
    from utils import school_policy as policy

    db, user, (a, b), _ = workspace
    ctx = select_school(db, user, b)
    today = date(2030, 1, 1)
    tomorrow = today + timedelta(days=1)
    monkeypatch.setattr(ac, "local_day", lambda zone: today)
    monkeypatch.setattr(policy, "local_day", lambda zone: today)
    original = ac.get_configuration(db, ctx)
    update = ac.PolicyChange(**original.model_dump(), effective_on=tomorrow)
    update.rules.leave_limit = 3
    update.rules.holidays = [policy.Holiday(name="Break", start=tomorrow, end=tomorrow)]
    update.rules.restrict_holiday_attendance = False
    with pytest.raises(HTTPException, match="future"):
        ac.save_configuration(update.model_copy(update={"effective_on": today}), db, ctx)
    with pytest.raises(HTTPException, match="School changed"):
        ac.save_configuration(update.model_copy(update={"school_id": a.id}), db, ctx)
    scheduled = ac.save_configuration(update, db, ctx)
    assert scheduled.pending.effective_on == tomorrow and scheduled.rules.leave_limit is None
    with pytest.raises(HTTPException, match="Reload"):
        ac.save_configuration(update, db, ctx)
    from routes.workspace_access import history as access_history
    from database.multi_tenant_school_management.schemas.school import SchoolResponse
    assert "previous" not in access_history(db, b.id)[0]["details"]
    assert policy.KEY not in SchoolResponse.model_validate(b).model_dump()["settings_json"]
    with pytest.raises(HTTPException, match="Cancel the scheduled"):
        ac.save_configuration(update.model_copy(update={"revision": scheduled.revision}), db, ctx)
    cancel = ac.CancelPolicy(school_id=b.id, revision=scheduled.revision)
    cancelled = ac.cancel_configuration(cancel, db, ctx)
    assert not cancelled.pending and cancelled.rules.leave_limit is None
    update.revision = cancelled.revision
    scheduled = ac.save_configuration(update, db, ctx)
    monkeypatch.setattr(policy, "local_day", lambda zone: tomorrow)
    active = ac.get_configuration(db, ctx)
    assert active.revision > scheduled.revision and not active.pending
    assert policy.rules_for(db, b.id).leave_limit == 3
    policy.check_attendance(db, b.id, tomorrow)
    with pytest.raises(HTTPException, match="School holiday"):
        active.rules.check_day(tomorrow)
    with pytest.raises(HTTPException, match="Reload"):
        ac.cancel_configuration(ac.CancelPolicy(school_id=b.id, revision=scheduled.revision), db, ctx)
    history = ac.configuration_history(None, db, ctx)
    assert len(history) == 3 and history[1]["action"] == "configuration.cancel"
    active.rules = policy.Rules(**history[0]["details"]["previous"])
    restored = ac.save_configuration(active, db, ctx)
    assert restored.rules.leave_limit is None and restored.revision > active.revision
    from database.session import bind_actor
    with SessionLocal(bind=db.get_bind(), join_transaction_mode="create_savepoint") as second:
        bind_actor(second, user.id)
        other = select_school(second, user, a)
        assert ac.configuration_history(None, second, other) == []
        assert ac.get_configuration(second, other).revision == 0
        with pytest.raises(HTTPException):
            require_school_roles(*ac.ACADEMIC_MANAGERS)(other)


def test_separate_admission_registers(workspace, monkeypatch):
    import json
    from datetime import date
    from fastapi.testclient import TestClient

    db, _, (a, b), _ = workspace
    app, admin, clock, year, _, grade_id, _, connection = intake_workspace(workspace, monkeypatch, True)
    sid, other = b.id, a.id
    with TestClient(app, client=(f"192.0.2.{85}", 5050)) as client:
        public=f"/admissions/public/{sid}"
        assert client.get(public).status_code==404
        path="/admissions/registers"
        cfg=dict(school_id=str(sid), academic_year_id=str(year.id), grade_ids=[str(grade_id)],
                 name="Main intake",opens="2026-12-22",closes="2026-12-23", enabled=True,
                 checklist=["Record"], revision=0, capacity=1, min_age=6, max_age=7,
                 questions=[dict(label="Language", kind="choice", required=True, choices=["A","B"])])
        def save(**kwargs):
            return client.put(path, headers=admin, json=dict(cfg, **kwargs))
        assert client.put(path, headers={"X-School-ID":str(other)}, json=cfg).status_code == 403
        assert save(school_id=str(other)).status_code == 409
        assert save(grade_ids=[str(uuid4())]).status_code == 422
        assert save(academic_year_id=str(uuid4())).status_code == 409
        assert save(name="Draft",enabled=False).status_code == 200
        assert client.get(public).status_code == 404
        response=save()
        assert response.status_code == 200, response.text
        reg=client.get(public).json()["registers"][0]
        assert reg["name"]=="Main intake"
        assert save(name="Other",questions=[]).status_code==200
        assert len(client.get(public).json()["registers"])==2
        assert save(id=reg["id"]).status_code==409
        form=dict(applicant_first_name="Sample",applicant_last_name="Learner",date_of_birth="2021-01-01",
                  gender="female",nationality="Mosotho",guardian_name="Test Guardian",
                  guardian_email=f"{uuid4().hex}@example.org",guardian_phone="50123456",
                  desired_grade_id=str(grade_id), revision=1,consent=True,
                  academic_year_id=str(year.id),register_id=reg["id"],answers=["B"])
        def submit(**kwargs):
            return client.post(public,data={"details":json.dumps(dict(form,**kwargs))},
                               files={"documents":("record.pdf",b"%PDF-1.4 test")})
        assert submit(answers=["wrong"]).status_code==422
        assert submit(date_of_birth="2021-01-02").status_code==422
        assert submit(revision=0).status_code==409
        assert submit(register_id=str(uuid4())).status_code==409
        assert submit().status_code==201
        assert submit(applicant_first_name="Second").status_code==409
        assert len(client.get(public).json()["registers"])==1
        assert save(id=reg["id"],revision=1,questions=[],capacity=3).status_code==200
        snapshot=client.get("/admissions/applications",headers=admin).json()[0]["intake"]
        assert snapshot["definition"]["questions"][0]["label"]=="Language"
        assert snapshot["answers"]==["B"]
        clock[0]=date(2026,12,24)
        assert client.get(public).status_code==404
    from database.session import bind_school
    with SessionLocal(bind=connection,join_transaction_mode="create_savepoint") as alternate:
        bind_school(alternate, other)
        assert alternate.scalar(text("SELECT count(*) FROM admission_registers")) == 0


def test_register_eligibility_and_required_documents(workspace, monkeypatch):
    import json
    from fastapi.testclient import TestClient

    db, _, (other, school), _ = workspace
    app, admin, _, year, _, grade_id, _, _ = intake_workspace(workspace, monkeypatch, True)
    sid = str(school.id)
    question = dict(label="Prerequisite", kind="choice", required=True,
                    choices=["Complete", "Pending", "Missing"],
                    eligibility={"Pending": "review", "Missing": "block"})
    config = dict(school_id=sid, academic_year_id=str(year.id), grade_ids=[str(grade_id)],
                  name="Scholarship intake", enabled=True, revision=0,
                  checklist=["Record", "Letter"], questions=[question])
    with TestClient(app, client=("192.0.2.116", 5050)) as client:
        path = "/admissions/registers"
        for invalid in [dict(required=False), dict(eligibility={"Unknown": "block"}),
                        dict(eligibility=dict.fromkeys(question["choices"], "block"))]:
            bad = dict(config, questions=[dict(question, **invalid)])
            assert client.put(path, headers=admin, json=bad).status_code == 422
        saved = client.put(path, headers=admin, json=config)
        assert saved.status_code == 200, saved.text
        register = saved.json()["registers"][0]
        assert register["questions"][0]["eligibility"] == question["eligibility"]
        public = "/admissions/public/" + sid
        assert "eligibility" not in client.get(public).json()["registers"][0]["questions"][0]
        details = dict(applicant_first_name="Sample", applicant_last_name="Learner",
                       date_of_birth="2021-01-01", gender="female", nationality="Mosotho",
                       guardian_name="Test Guardian", guardian_email=f"{uuid4().hex}@example.org",
                       guardian_phone="50123456", desired_grade_id=str(grade_id), revision=1,
                       consent=True, academic_year_id=str(year.id), register_id=register["id"])
        files = [("documents", (name + ".pdf", b"%PDF-1.4 sample")) for name in config["checklist"]]

        def submit(answer, assisted=False, uploads=files):
            return client.post("/admissions/assisted/" + sid if assisted else public,
                               headers=admin if assisted else {},
                               data={"details": json.dumps(dict(details, answers=[answer]))}, files=uploads)

        assert submit("Missing").status_code == 422
        assert submit("Missing", assisted=True).status_code == 422
        assert submit("Complete", uploads=files[:1]).status_code == 409
        reply = submit("Pending")
        assert reply.status_code == 201, reply.text
        aid = reply.json()["reference"]
        # A later revision must not remove a submitted review requirement.
        updated = dict(config, id=register["id"], revision=1, questions=[], checklist=["Record"])
        assert client.put(path, headers=admin, json=updated).status_code == 200
        application = client.get("/admissions/applications", headers=admin).json()[0]
        assert application["intake"]["review_questions"] == [0]
        decision = f"/admissions/applications/{aid}/decision"
        docs = f"/admissions/file/{aid}"
        records = client.get(docs, headers=admin).json()
        assert len(records) == 2
        accept = {"status": "accepted", "eligibility_reviewed": True}
        assert client.put(decision, headers={"X-School-ID": str(other.id)}, json=accept).status_code == 403
        for entry in records:
            assert client.put(decision, headers=admin, json=accept).status_code == 409
            file = docs + "/" + entry["id"]
            assert client.post(file, headers=admin, files={"document": ("new.pdf", b"%PDF-1.4")}).status_code == 409
            assert client.put(file, headers=admin, json={"status": "verified"}).is_success
        blocked = client.put(decision, headers=admin, json={"status": "accepted"})
        assert blocked.status_code == 409 and "flagged" in blocked.text
        assert client.put(decision, headers=admin, json=dict(accept, eligibility_reviewed="yes")).status_code == 422
        ids = [entry["id"] for entry in records]
        for stale_ids in [ids[:1], [ids[0], ids[0]], [ids[0], str(uuid4())]]:
            stale = client.put(decision, headers=admin, json=dict(accept, reviewed_document_ids=stale_ids))
            assert stale.status_code == 409 and "documents changed" in stale.text
        reviewed = dict(accept, reviewed_document_ids=ids[::-1])
        assert client.put(decision, headers=admin, json=reviewed).json()["status"] == "accepted"
        assert db.scalar(text("""SELECT count(*) FROM tutor_access_log
            WHERE school_id=:sid AND action='admissions.eligibility'
              AND details->>'application'=:aid"""), dict(sid=school.id, aid=aid)) == 1


def test_applicant_workflow(workspace, monkeypatch):
    import json
    from datetime import datetime, timedelta, timezone
    from fastapi.testclient import TestClient
    from routes import applicant as flow
    from database.session import bind_school

    db,user,(a,b),_=workspace
    app,admin,clock,year,_,grade,_,connection=intake_workspace(workspace,monkeypatch,True)
    app.include_router(flow.router)
    sid=b.id
    base="/admissions/applicant"
    portal=f"{base}/{sid}"
    public=f"/admissions/public/{sid}"
    time=[datetime(2026,12,23,7,tzinfo=timezone.utc)]
    monkeypatch.setattr(flow,"now",lambda:time[0])

    def process():
        messages=[]
        with SessionLocal(bind=connection,join_transaction_mode="create_savepoint") as session:
            flow.process(session,sid,messages.append)
        return messages

    with TestClient(app,client=("192.0.2.87",5050)) as client:
        assert not client.get(portal+"/options").json()["portal"]
        policy=dict(school_id=str(sid),revision=0,portal=True,draft_days=7,withdrawals=True,
                    interviews=True,pass_mark=60,offer_days=2)
        assert client.put(base+"/settings",headers=admin,json=policy).status_code==200
        assert client.put(base+"/settings",headers=admin,json=policy).status_code==409
        setup=dict(school_id=str(sid),enabled=True,checklist=["Record"],revision=0,academic_year_id=str(year.id))
        assert client.put("/admissions/intake",headers=admin,json=setup).status_code==200
        email="family@example.org"

        def login(address):
            assert client.post(portal+"/code",json={"email":address}).is_success
            msg=process()[0]
            code=msg.get_content().split("Sign-in code: ")[1].split()[0]
            data=dict(email=address,code=code)
            result=client.post(portal+"/verify",json=data)
            assert result.is_success,result.text
            assert client.post(portal+"/verify",json=data).status_code==400
            return {"X-Applicant-Session":result.json()["token"]}

        family=login(email)
        other=login("second@example.org")
        data=dict(intake_revision=1,revision=0,fields={"applicant_first_name":"Sample"})
        draft=client.put(portal+"/draft",headers=family,json=data)
        assert draft.is_success,draft.text
        saved=draft.json()
        assert client.get(portal+"/home",headers=other).json()["drafts"]==[]
        assert client.get(portal+"/home",headers=family).json()["drafts"][0]["data"]["fields"]==data["fields"]
        assert client.put(portal+"/draft",headers=other,json={**data,**saved}).status_code==409
        with SessionLocal(bind=connection,join_transaction_mode="create_savepoint") as second:
            bind_school(second,a.id)
            for table in ["applicant_access","applicant_policy","applicant_drafts"]:
                assert second.scalar(text(f"SELECT count(*) FROM {table}"))==0
        form=dict(applicant_first_name="Sample",applicant_last_name="Test",date_of_birth="2020-01-01",
                  gender="other",nationality="Mosotho",guardian_name="Sample Parent",guardian_email=email,
                  guardian_phone="50000000",desired_grade_id=str(grade),revision=1,consent=True,
                  academic_year_id=str(year.id))
        def submit(**fields):
            response=client.post(public,headers=family,data={"details":json.dumps(dict(form,**fields))},
                                 files={"documents":("record.pdf",b"%PDF-1.4 test")})
            assert response.status_code==201,response.text
            return response.json()["reference"]
        aid=submit(draft_id=saved["id"],draft_revision=saved["revision"])
        sibling=submit(applicant_first_name="Sibling")
        assert not client.get(portal+"/home",headers=family).json()["drafts"]
        assert not client.get(portal+"/home",headers=other).json()["applications"]
        doc=client.get("/admissions/file/"+aid,headers=admin).json()[0]
        assert client.put(f"/admissions/file/{aid}/"+doc["id"],headers=admin,json={"status":"verified"}).is_success

        def approve():
            return client.put(f"/admissions/applications/{aid}/decision",headers=admin,
                              json={"status":"accepted","verified_guardian":True})
        assert approve().status_code==409
        slot=dict(start="2026-12-23T10:00",minutes=20,venue="Room 1",panel=[str(user.id)])
        meeting=client.put(base+"/interview/"+aid,headers=admin,json=slot)
        assert meeting.is_success,meeting.text
        from routes import rooms
        with SessionLocal(bind=connection,join_transaction_mode="create_savepoint") as scoped:
            bind_school(scoped,sid)
            from utils.school_context import SchoolContext
            ctx=SchoolContext(sid,"school_admin",user.id)
            room=rooms.save_room(rooms.Room(school_id=sid,name="Room 1",revision=0),scoped,ctx)["id"]
            check=rooms.Booking(school_id=sid,room=room,revision=0,size=1,day="2026-12-23",
                                starts="10:10",ends="10:30",purpose="Test")
            with pytest.raises(HTTPException,match="interview"):
                rooms.book(check,scoped,ctx)
            assert set(rooms.calendar(check.day,scoped,ctx)["interviews"][0])=={"room","starts","ends"}
        assert client.put(base+"/interview/"+sibling,headers=admin,json=slot).status_code==409
        assert client.post(portal+"/withdraw/"+sibling,headers=other).status_code==409
        assert client.post(portal+"/withdraw/"+sibling,headers=family).is_success
        assert "Room 1" in process()[0].get_content()
        time[0]+=timedelta(hours=2)
        def score(value):
            return client.put(base+"/score/"+aid,headers=admin,json=dict(interview=meeting.json()["id"],score=value))
        assert score(50).is_success
        assert approve().status_code==409
        assert score(80).is_success
        assert approve().is_success
        query=dict(reference=aid,email=email)
        assert client.post(public+"/track",json=query).json()["deadline"]
        time[0]+=timedelta(days=2)
        assert client.post(public+"/track",json=query).json()["status"]=="expired"
        assert client.post(public+"/letter",json=query).status_code==404
        assert client.post(public+"/offer/code",json=query).status_code==409
        process()
        assert client.post(public+"/track",json=query).json()["status"]=="expired"
        assert client.post(portal+"/logout",headers=family).is_success
        assert client.get(portal+"/home",headers=family).status_code==401


def test_programme_registration(workspace):
    from datetime import date
    from database.multi_tenant_school_management.models import (
        Grade, Subject, Class, SchoolClass, SchoolGradeSubject, Student, StudentEnrollment,
        Person, ParentStudent,
    )
    from database.multi_tenant_school_management.models.tutor_completion import MasteryRecord, Lesson
    from utils.school_context import SchoolContext
    db,user,(a,b),_=workspace
    ctx=select_school(db,user,b)
    student=User(username="Learner",role="student",email=f"{uuid4()}@example.org",school_id=b.id)
    parent=User(username="Family",role="parent",email=f"{uuid4()}@example.org",auth_user_id=uuid4())
    grade=Grade(name=uuid4().hex)
    subject=Subject(name=uuid4().hex)
    db.add_all([student,parent,grade,subject])
    db.flush()
    room=Class(name="A",grade_id=grade.id)
    other=Class(name="B",grade_id=grade.id)
    db.add_all([room,other,SchoolMembership(school_id=b.id,user_id=student.id,role="student")])
    db.flush()
    db.add_all([Person(id=student.id,first_name="Test",last_name="Child",gender="female",
                       date_of_birth=date(2014,1,1),nationality="Mosotho"),
                Student(id=student.id,class_id=room.id,admission_number=uuid4().hex),
                SchoolClass(school_id=b.id,class_id=room.id,capacity=25),
                SchoolClass(school_id=b.id,class_id=other.id,capacity=25),
                SchoolGradeSubject(school_id=b.id,grade_id=grade.id,subject_id=subject.id,
                                   daily_credit_hours=1,weekly_credit_hours=5)])
    db.flush()
    from database.multi_tenant_school_management.models.academic_core import AcademicYear
    from routes import programmes as p, lms
    from utils.registration import selected
    year = AcademicYear(school_id=b.id, name="Year", start_date=date(2027,1,1), end_date=date(2027,12,31))
    art, music = Subject(name=uuid4().hex), Subject(name=uuid4().hex)
    db.add_all([year, art, music])
    db.flush()
    for item in (art, music):
        db.add(SchoolGradeSubject(school_id=b.id, grade_id=grade.id, subject_id=item.id,
                                  daily_credit_hours=1, weekly_credit_hours=2))
    for item in (subject, art, music):
        db.add(Lesson(school_id=b.id, subject_id=item.id, class_id=room.id, title=item.name, status="published"))
    e = StudentEnrollment(student_id=student.id, school_id=b.id, class_id=room.id, academic_year_id=year.id,
                          start_date=year.start_date)
    db.add(e)
    db.commit()
    assert selected(db, e) is None
    data = dict(school_id=b.id, revision=0, programme="Programme", name="Course", year=year.id,
                grade=grade.id, start=year.start_date, end=year.end_date, capacity=1,
                min_credits=5, max_credits=5, min_choices=1, max_choices=1,
                units=[dict(subject=x.id, core=x==subject, credits=3 if x==subject else 2)
                       for x in (subject, art, music)])
    c = p.save_course(p.Course(**data), db, ctx)
    assert p.directory(db,ctx)["learners"][0]["id"] == e.id
    def approve(keys, rev=0, course=c):
        return p.approve(p.Approval(school_id=b.id, placement=e.id, course=course.id if course else None,
                         course_revision=course.revision if course else 0, revision=rev, electives=keys), db, ctx)
    for bad in ([], [art.id, music.id], [art.id, art.id], [subject.id], [uuid4()]):
        with pytest.raises(HTTPException):
            approve(bad)
    assert approve([art.id])["credits"] == 5
    assert selected(db,e) == {subject.id, art.id}
    with pytest.raises(HTTPException):
        approve([music.id])
    from database.multi_tenant_school_management.models.academic_core import AcademicTerm, Assessment, AssessmentResult
    term = AcademicTerm(school_id=b.id, academic_year_id=year.id, name="First", start_date=year.start_date, end_date=year.end_date)
    db.add(term)
    db.flush()
    exam = Assessment(school_id=b.id, academic_year_id=year.id, term_id=term.id, class_id=room.id,
                      subject_id=art.id, title="Art", assessment_date=year.start_date, max_score=10)
    db.add(exam)
    db.flush()
    db.add(AssessmentResult(school_id=b.id, assessment_id=exam.id, student_id=student.id, score=8))
    db.commit()
    from routes.academic_core import mark_sheet
    assert mark_sheet(exam.id, db, ctx)[0]["id"] == student.id
    approve([music.id], 1)
    assert mark_sheet(exam.id, db, ctx) == []
    assert db.query(AssessmentResult).filter_by(assessment_id=exam.id).one().score == 8
    assert selected(db,e) == {subject.id, music.id}
    assert {x.subject_id for x in lms.list_lessons(None,None,db,SchoolContext(b.id,"student",student.id))} == selected(db,e)
    assert db.execute(text("SELECT count(*) FROM subject_registrations")).scalar() == 2
    approve([],2,None)
    assert selected(db,e) is None
    from database.multi_tenant_school_management.models import SchoolFeeConfiguration, FeePlan, FeeInvoice
    config=SchoolFeeConfiguration(school_id=b.id, year_start=year.start_date, year_end=year.end_date, fee_structure="QUARTERLY")
    db.add(config)
    db.flush()
    plan=FeePlan(feeConfig_id=config.id, grade_id=grade.id, name="Tuition",first_quarter=100,
                 second_quarter=100,third_quarter=100,fourth_quarter=100)
    db.add(plan)
    db.flush()
    learner = SchoolContext(b.id,"student",student.id)
    assert not p.mine(db,learner)["places"][0]["options"]
    policy=p.Policy(self_service=True,pass_mark=60,minimum=2,require_core=True,
                    plan=plan.id,due=year.end_date,fixed=10,per_credit=3)
    for invalid in [dict(prerequisite=c.id), dict(plan=uuid4()), dict(minimum=9),
                    dict(opens=year.end_date,closes=year.start_date)]:
        with pytest.raises(HTTPException):
            p.save_course(c.model_copy(update={"policy":policy.model_copy(update=invalid)}),db,ctx)
    course=p.save_course(c.model_copy(update={"policy":policy}),db,ctx)
    choice=p.Approval(school_id=b.id,course=course.id,course_revision=course.revision,
                      placement=e.id,revision=3,electives=[art.id])
    stranger=SchoolContext(b.id,"student",user.id)
    with pytest.raises(HTTPException):
        p.request_course(choice,db,stranger)
    ticket=p.Decision(school_id=b.id,**p.request_course(choice,db,learner))
    assert selected(db,e) is None
    with pytest.raises(HTTPException):
        p.withdraw(ticket,db,stranger)
    p.withdraw(ticket,db,learner)
    ticket=p.Decision(school_id=b.id,**p.request_course(choice,db,learner))
    assert p.review(ticket,False,db,ctx)["status"]=="declined"
    ticket=p.Decision(school_id=b.id,**p.request_course(choice,db,learner))
    p.review(ticket,True,db,ctx)
    act=p.Action(school_id=b.id,placement=e.id,revision=4)
    assert p.directory(db,ctx)["learners"][0]["request"]["status"]=="approved"
    bill=p.invoice(act,db,ctx)
    assert p.invoice(act,db,ctx)==bill
    assert db.query(FeeInvoice).one().balance==25
    from routes.finance_management.service.feeInvoice import editable_invoice
    with pytest.raises(HTTPException):
        editable_invoice(db, db.query(FeeInvoice).one().id, b.id)
    with pytest.raises(HTTPException):
        p.preview(act,db,ctx)
    follow=p.save_course(p.Course(**{**data,"name":"Advanced","policy":p.Policy(prerequisite=course.id)}),db,ctx)
    assert not p.eligible(db,b.id,student.id,follow)
    exam.is_published=exam.is_locked=True
    core=Assessment(school_id=b.id,academic_year_id=year.id,term_id=term.id,class_id=room.id,
                    subject_id=subject.id,title="Core",assessment_date=year.start_date,max_score=10,
                    is_published=True,is_locked=True)
    db.add(core)
    db.flush()
    db.add(AssessmentResult(school_id=b.id,assessment_id=core.id,student_id=student.id,score=7))
    db.commit()
    result=p.preview(act,db,ctx)
    assert result["earned"]==5 and result["passed"]
    core_result=db.query(AssessmentResult).filter_by(assessment_id=core.id).one()
    core_result.score=4
    db.flush()
    assert not p.preview(act,db,ctx)["passed"]
    core_result.score=7
    db.flush()
    with pytest.raises(HTTPException):
        p.award(p.Final(**act.model_dump(),preview={}),db,ctx)
    p.award(p.Final(**act.model_dump(),preview=result),db,ctx)
    assert p.eligible(db,b.id,student.id,follow)
    assert not p.eligible(db,b.id,user.id,follow)
    assert p.transcript(None,db,learner).body.startswith(b"%PDF")
    with pytest.raises(HTTPException):
        p.transcript(e.id,db,stranger)
    with pytest.raises(HTTPException):
        p.transcript(None,db,stranger)
    from database.session import bind_actor
    with SessionLocal(bind=db.get_bind(), join_transaction_mode="create_savepoint") as second:
        bind_actor(second, user.id)
        other = select_school(second, user, a)
        with pytest.raises(HTTPException):
            p.manage(other)
        assert not p.catalog(second, b.id)
        assert not second.execute(text("SELECT count(*) FROM subject_registrations")).scalar()
        for table in ("course_bills","course_requests","course_awards"):
            assert second.scalar(text(f"SELECT count(*) FROM {table}")) == 0


def test_learner_leave(workspace, monkeypatch):
    from datetime import date
    from database.multi_tenant_school_management.models import (
        Grade, Subject, Class, SchoolClass, SchoolGradeSubject, Student, StudentEnrollment,
        Person, ParentStudent,
    )
    from utils.school_context import SchoolContext
    db,user,(a,b),_=workspace
    ctx=select_school(db,user,b)
    student=User(username="Learner",role="student",email=f"{uuid4()}@example.org",school_id=b.id)
    parent=User(username="Family",role="parent",email=f"{uuid4()}@example.org",auth_user_id=uuid4())
    grade=Grade(name=uuid4().hex)
    subject=Subject(name=uuid4().hex)
    db.add_all([student,parent,grade,subject])
    db.flush()
    room=Class(name="A",grade_id=grade.id)
    other=Class(name="B",grade_id=grade.id)
    db.add_all([room,other,SchoolMembership(school_id=b.id,user_id=student.id,role="student")])
    db.flush()
    db.add_all([Person(id=student.id,first_name="Test",last_name="Child",gender="female",
                       date_of_birth=date(2014,1,1),nationality="Mosotho"),
                Student(id=student.id,class_id=room.id,admission_number=uuid4().hex),
                SchoolClass(school_id=b.id,class_id=room.id,capacity=25),
                SchoolClass(school_id=b.id,class_id=other.id,capacity=25),
                SchoolGradeSubject(school_id=b.id,grade_id=grade.id,subject_id=subject.id,
                                   daily_credit_hours=1,weekly_credit_hours=5)])
    db.flush()
    from database.multi_tenant_school_management.models.academic_core import AcademicYear
    year = AcademicYear(school_id=b.id, name="Year", start_date=date(2027,1,1), end_date=date(2027,12,31))
    from database.multi_tenant_school_management.models import Parent
    from database.multi_tenant_school_management.models.academic_core import AcademicTerm
    from routes import learner_leave as leave, register
    from routes.academic_core import get_configuration, save_configuration
    from utils.school_policy import Holiday
    from database.session import bind_school
    db.add_all([year,Parent(id=parent.id)])
    db.flush()
    link=ParentStudent(school_id=b.id,parent_id=parent.id,student_id=student.id)
    db.add_all([link,AcademicTerm(school_id=b.id,academic_year_id=year.id,name="First",
                start_date=year.start_date,end_date=year.end_date),
                StudentEnrollment(student_id=student.id,school_id=b.id,class_id=room.id,
                                  academic_year_id=year.id,start_date=year.start_date)])
    db.commit()
    guardian=SchoolContext(b.id,"parent",parent.id)
    child=SchoolContext(b.id,"student",student.id)
    first,holiday,last,today=[date(2027,1,i) for i in range(4,8)]
    for mod in (leave,register):
        monkeypatch.setattr(mod,"school_today",lambda *_:today)
    policy=get_configuration(db,ctx)
    policy.rules.attendance_days=[1,2,3,4,5]
    policy.rules.holidays=[Holiday(name="Break",start=holiday,end=holiday)]
    save_configuration(policy,db,ctx)
    p=leave.Request(school_id=b.id,student=student.id,category="Trip",starts=first,ends=last)
    with pytest.raises(HTTPException,match="disabled"):
        leave.request(p,db,guardian)
    cfg=leave.configure(leave.Rules(school_id=b.id,revision=0,guardians=True,categories=["Trip"],maximum=2),db,ctx)
    with pytest.raises(HTTPException,match="disabled"):
        leave.request(p,db,child)
    register.mark(room.id,register.Roll(day=first,marks={student.id:"absent"}),db,ctx)
    disabled = leave.sheet(room.id, first, db, ctx)
    assert disabled == {"detail": False, "dates": [], "rows": leave.monthly(room.id, first, db, ctx)}
    assert "days" not in disabled["rows"][0]
    with pytest.raises(HTTPException):
        leave.manage(guardian)
    with pytest.raises(HTTPException):
        leave.manage(SchoolContext(b.id, "teacher", user.id))
    cfg.attendance_detail = True
    cfg = leave.configure(cfg, db, ctx)
    with pytest.raises(HTTPException, match="Class unavailable"):
        leave.sheet(uuid4(), first, db, ctx)
    assert leave.sheet(other.id, first, db, ctx)["rows"] == []
    assert leave.sheet(room.id, date(2027, 2, 1), db, ctx)["dates"] == []
    initial = leave.sheet(room.id, first, db, ctx)
    assert initial["detail"] and initial["dates"][-1] == today
    initial_row = initial["rows"][0]
    assert initial_row["absent"] == 1
    assert initial_row["days"][str(first)] == "absent"
    assert initial_row["days"][str(holiday)] == "holiday"
    assert initial_row["days"]["2027-01-03"] == "off"
    assert initial_row["days"][str(last)] == "unmarked"
    action=leave.Action(school_id=b.id,**leave.request(p,db,guardian))
    assert leave.review(db,ctx)[0]["days"]==[first,last]
    with pytest.raises(HTTPException,match="already"):
        leave.request(p,db,guardian)
    with pytest.raises(HTTPException):
        leave.decide("approve",action,db,guardian)
    leave.decide("approve",action,db,ctx)
    assert leave.monthly(room.id,first,db,ctx)[0]["excused"]==2
    excused = leave.sheet(room.id, first, db, ctx)["rows"][0]
    assert excused["days"][str(first)] == "leave_excused"
    assert excused["absent"] == 0 and excused["excused"] == 2
    assert "reason" not in excused and "category" not in excused
    cfg.locked_through=first
    cfg=leave.configure(cfg,db,ctx)
    with pytest.raises(HTTPException,match="locked"):
        leave.decide("cancel",action,db,ctx)
    cfg.locked_through=None
    leave.configure(cfg,db,ctx)
    leave.decide("cancel",action,db,ctx)
    totals=leave.monthly(room.id,first,db,ctx)[0]
    assert totals["absent"]==1 and totals["excused"]==0
    assert leave.sheet(room.id, first, db, ctx) == initial
    future=date(2027,1,8)
    p.starts=p.ends=future
    action=leave.Action(school_id=b.id,**leave.request(p,db,guardian))
    leave.decide("approve",action,db,ctx)
    row=register.roster(room.id,future,db,ctx)[0]
    assert row["on_leave"] and row["status"] is None and "reason" not in row
    assert future not in leave.sheet(room.id, first, db, ctx)["dates"]
    today=future
    upcoming = leave.sheet(room.id, first, db, ctx)["rows"][0]
    assert upcoming["days"][str(future)] == "leave" and upcoming["excused"] == 0
    with pytest.raises(HTTPException,match="excused"):
        register.mark(room.id,register.Roll(day=future,marks={student.id:"present"}),db,ctx)
    register.mark(room.id,register.Roll(day=future,marks={student.id:"excused"}),db,ctx)
    leave.decide("cancel",action,db,ctx)
    assert register.roster(room.id,future,db,ctx)[0]["status"] is None
    cfg=leave.settings(db,ctx)
    cfg.learners=True
    leave.configure(cfg,db,ctx)
    action=leave.Action(school_id=b.id,**leave.request(p,db,child))
    with pytest.raises(HTTPException):
        leave.decide("withdraw",action,db,guardian)
    leave.decide("withdraw",action,db,child)
    assert leave.mine(student.id,db,child)["requests"][0]["status"]=="withdrawn"
    db.delete(link)
    db.commit()
    with pytest.raises(HTTPException,match="linked"):
        leave.mine(student.id,db,guardian)
    with SessionLocal(bind=db.get_bind(),join_transaction_mode="create_savepoint") as separate:
        bind_school(separate,a.id)
        assert separate.scalar(text("SELECT count(*) FROM learner_leave"))==0
        assert not leave.config(separate, a.id).attendance_detail
        with pytest.raises(HTTPException, match="Class unavailable"):
            leave.sheet(room.id, first, separate, SchoolContext(a.id, "school_admin", user.id))


def test_assessment_templates_and_custom_grade_weights(workspace):
    from datetime import date, timedelta
    from decimal import Decimal
    from pydantic import ValidationError
    from routes import academic_core as ac
    from routes.school_setup import configure, Setup, options
    from routes.register import classes
    from database.multi_tenant_school_management.models import Grade, Subject
    from utils.school_policy import Rules, rules_for
    from database.session import bind_school
    db,user,(a,b),_=workspace
    ctx=select_school(db,user,b)
    db.add_all([Grade(name=uuid4().hex),Subject(name=uuid4().hex)])
    db.flush()
    catalog=options(db,ctx)
    grade=catalog["grades"][0]["id"]
    subject=catalog["subjects"][0]["id"]
    start=date(2027,1,4)
    dates=dict(start_date=start,end_date=date(2027,4,1))
    configure(Setup(school_id=b.id,calendar=dict(name="Year",**dates,terms=[dict(name="Term",**dates)]),
                    classes=[dict(grade_id=grade,name=uuid4().hex,capacity=5,subjects=[subject])]),db,ctx)
    room=classes(db,ctx)["rooms"][0]
    term=db.query(ac.AcademicTerm).filter_by(school_id=b.id).one()
    cfg=ac.get_configuration(db,ctx)
    data=cfg.rules.model_dump()
    data.update(categories=[dict(name="Oral",exam_days=True)],exam_days=[2,3],
                holidays=[dict(name="Closed",start=start+timedelta(days=1),end=start+timedelta(days=1))],
                grade_rules={grade:dict(weights={"Oral":30,"test":70})},
                periods=[dict(name="Speaking",category="Oral",first_day=1,last_day=5,max_score=20,weight="0.5")])
    with pytest.raises(ValidationError):
        Rules(**{**data,"categories":[dict(name="Oral"),dict(name="oral")]})
    with pytest.raises(ValidationError):
        Rules(**{**data,"weights":{"Foreign":100}})
    cfg.rules=Rules(**data)
    saved=ac.save_configuration(cfg,db,ctx)
    opts=ac.assessment_options(term.id,db,ctx)
    chosen=opts["periods"][0]
    assert chosen["suggested"]==start+timedelta(days=2)
    assert saved.rules.for_grade(room["grade"]).percentage({"Oral":[Decimal("0.9"),1],"test":[Decimal("0.7"),1]})==76
    assert saved.rules.weights=={}
    test=ac.AssessmentCreate(academic_year_id=term.academic_year_id,term_id=term.id,class_id=room["id"],
        subject_id=subject,title="Oral exercise",assessment_type="Oral",period_template="Speaking",
        assessment_date=chosen["suggested"],max_score=chosen["max_score"],weight=chosen["weight"])
    for fields in (dict(assessment_type="Foreign"),dict(assessment_date=start),dict(assessment_date=start+timedelta(days=9))):
        with pytest.raises(HTTPException):
            ac.create_assessment(test.model_copy(update=fields),db,ctx)
    item=ac.create_assessment(test,db,ctx)
    assert item.assessment_type=="Oral" and item.max_score==20 and item.weight==Decimal("0.5")
    saved.rules.periods=[]
    saved.rules.categories[0].active=False
    ac.save_configuration(saved,db,ctx)
    assert "Oral" not in ac.assessment_options(term.id,db,ctx)["categories"]
    assert db.get(ac.Assessment,item.id).assessment_type=="Oral"
    with SessionLocal(bind=db.get_bind(),join_transaction_mode="create_savepoint") as other:
        bind_school(other,a.id)
        assert "Oral" not in rules_for(other,a.id).available_categories()


def test_gradebook_rounding_incomplete_and_exempt():
    from decimal import Decimal
    from utils.school_policy import Gradebook
    from utils.term_indicators import metrics, rounded
    from pydantic import ValidationError
    book=Gradebook(gpa=[dict(minimum=0,points=0),dict(minimum=50,points=3)],
                   credits=dict(pass_mark=50,default=1,programme=True))
    first,second=str(uuid4()),str(uuid4())
    rows=[dict(subject_id=first,percentage=50),dict(subject_id=second,percentage=49.99)]
    assert metrics(book,rows,{first:3})==dict(gpa=2.25,credits=dict(attempted=4,earned=3))
    rows[1]["percentage"]=None
    assert metrics(book,rows)["gpa"] is None
    rows[1]["exempt"]=True
    assert metrics(book,rows)["gpa"]==3
    assert rounded(Decimal("2.345"))==2.35
    assert metrics(Gradebook(),rows)=={}
    with pytest.raises(ValidationError):
        Gradebook(gpa=[dict(minimum=50,points=2)])


def test_school_fee_planning(workspace):
    from datetime import date
    from decimal import Decimal
    from pydantic import ValidationError
    from database.session import bind_school
    from database.multi_tenant_school_management.models import Grade, Class, SchoolClass, FeeInvoice
    from database.multi_tenant_school_management.models.academic_core import AcademicYear
    from routes.finance_management import planning as fp
    db, user, (a, b), _ = workspace
    ctx = select_school(db, user, b)
    year = AcademicYear(name="Sample", school_id=b.id, start_date=date(2028,1,1), end_date=date(2028,12,31))
    grade = Grade(name=uuid4().hex)
    db.add_all([year,grade])
    db.flush()
    room = Class(grade_id=grade.id, name="A")
    db.add(room)
    db.flush()
    db.add(SchoolClass(school_id=b.id, class_id=room.id, capacity=30))
    db.commit()
    def plan(count):
        return fp.Plan(school_id=b.id, year=year.id, grade=grade.id, name="Standard",
            items=[dict(name="Tuition",amount="100.05",kind="percent",discount=10),
                   dict(name="Books",amount=15,kind="fixed",discount="5.03")],
            schedule=[dict(due=date(2028,1+i*(12//count),1),weight=1) for i in range(count)])
    for count in [1,4,12]:
        result = fp.preview(plan(count), db, ctx)
        assert result["net"] == "100.01"
        assert sum(Decimal(p["amount"]) for p in result["schedule"]) == Decimal("100.01")
    assert result["schedule"][0]["amount"] == "8.34"
    with pytest.raises(ValidationError):
        fp.Item(name="Books", amount=10, kind="percent", discount=101)
    with pytest.raises(HTTPException, match="School changed"):
        fp.save(plan(1).model_copy(update={"school_id":a.id}), db, ctx)
    with pytest.raises(HTTPException, match="grade"):
        fp.save(plan(1).model_copy(update={"grade":uuid4()}), db, ctx)
    bad = plan(1)
    bad.schedule[0].due = date(2029,1,1)
    with pytest.raises(HTTPException, match="within"):
        fp.save(bad, db, ctx)
    saved = fp.save(plan(1), db, ctx)
    changed = plan(4).model_copy(update=dict(id=saved["id"],revision=1))
    changed.schedule[0].weight = 2
    revised = fp.save(changed, db, ctx)
    assert revised["preview"]["schedule"][0]["amount"] == "40.01"
    with pytest.raises(HTTPException, match="changed"):
        fp.save(changed, db, ctx)
    drafts = fp.catalog(db, ctx)["drafts"]
    assert len(drafts)==1 and drafts[0].revision==2
    assert not db.query(FeeInvoice).filter_by(school_id=b.id).count()
    with SessionLocal(bind=db.get_bind(),join_transaction_mode="create_savepoint") as separate:
        bind_school(separate,a.id)
        assert not separate.scalar(text("SELECT count(*) FROM fee_drafts"))


@pytest.mark.parametrize("automatic", [True,False])
def test_learner_fee_runs(workspace,automatic,monkeypatch):
    from datetime import date, datetime, timezone
    from decimal import Decimal
    from database.session import bind_school
    from database.multi_tenant_school_management.models import (
        Person, Student, StudentEnrollment, Grade, Class, SchoolClass,
        SchoolFeeConfiguration, FeeInvoice, FeePayment, StudentCredit, FeePaymentAllocation)
    from database.multi_tenant_school_management.models.academic_core import AcademicYear
    from routes.finance_management import batches as f, planning as fp
    from routes.finance_management.service.feeInvoice import editable_invoice
    from routes.finance_management.service.create_fee_payment import issue
    db,user,(a,b),_ = workspace
    ctx = select_school(db,user,b)
    start,end=date(2027,1,1),date(2027,12,31)
    year=AcademicYear(school_id=b.id,name="Sample",start_date=start,end_date=end)
    grade=Grade(name=uuid4().hex)
    config=SchoolFeeConfiguration(school_id=b.id,year_start=start,year_end=end,fee_structure="ANNUAL")
    db.add_all([year,grade,config])
    db.flush()
    room=Class(grade_id=grade.id,name="A")
    db.add(room)
    db.flush()
    db.add(SchoolClass(school_id=b.id,class_id=room.id,capacity=10))
    other=User(username=uuid4().hex,email=uuid4().hex+"@example.org",role="student",school_id=b.id)
    db.add(other)
    db.flush()
    placements=[]
    db.add(SchoolMembership(school_id=b.id,user_id=other.id,role="student"))
    db.flush()
    for u in [user,other]:
        db.add(Person(id=u.id,first_name="Sample",last_name="Learner",gender="female",
                      date_of_birth=date(2010,1,1),nationality="Mosotho"))
        db.add(Student(id=u.id, admission_number=uuid4().hex,class_id=room.id))
        db.flush()
        e=StudentEnrollment(school_id=b.id,student_id=u.id,class_id=room.id,academic_year_id=year.id,start_date=start)
        db.add(e)
        placements.append(e)
    payment=FeePayment(school_id=b.id,student_id=user.id,amount_paid=110,payment_number=uuid4().hex[:12])
    db.add(payment)
    db.flush()
    created = StudentCredit(student_id=user.id,source_payment_id=payment.id,amount=110)
    before = datetime.now(timezone.utc).replace(tzinfo=None)
    db.add(created)
    db.flush()
    assert created.created_at.tzinfo is None
    assert before <= created.created_at <= datetime.now(timezone.utc).replace(tzinfo=None)
    db.commit()
    draft=fp.save(fp.Plan(school_id=b.id,year=year.id,grade=grade.id,name="Plan",
        items=[dict(name="Tuition",amount=120,kind="fixed",discount=10)],
        schedule=[dict(due=start,weight=1),dict(due=end,weight=1)]),db,ctx)
    first,second=placements
    cmd=f.Assignment(school_id=b.id,placement=first.id,state="assigned",version=None,
        draft=draft["id"],revision=1,reduction="10",reason="Award")
    f.assign(cmd,db,ctx)
    assert not issue(db,user.id,config,grade.id)
    with pytest.raises(HTTPException,match="changed"):
        f.assign(cmd,db,ctx)
    selection=f.Selection(school_id=b.id,year=year.id,operation="invoice",placements=[first.id,second.id])
    def confirm(pre):
        return f.post(f.Confirm(school_id=b.id,preview=pre["id"]),db,ctx)
    disabled=f.preview(selection,db,ctx)
    assert not db.query(FeeInvoice).count()
    with pytest.raises(HTTPException,match="Enable"):
        confirm(disabled)
    f.configure(f.Settings(school_id=b.id,enabled=True,scheduled=False,version=None,
                          credit="automatic" if automatic else "manual"),db,ctx)
    with pytest.raises(HTTPException,match="changed"):
        confirm(disabled)
    current = f.policy(db,b.id)
    strict = f.configure(f.Settings(school_id=b.id,enabled=True,scheduled=False,strict=True,
        version=current["version"],credit=current["credit"]),db,ctx)
    with pytest.raises(HTTPException,match="deselect"):
        confirm(f.preview(selection,db,ctx))
    assert not db.query(FeeInvoice).count()
    f.configure(f.Settings(school_id=b.id,enabled=True,scheduled=False,
        version=strict["version"],credit=current["credit"]),db,ctx)
    before=f.preview(selection,db,ctx)
    second.status="withdrawn"
    db.commit()
    with pytest.raises(HTTPException,match="changed"):
        confirm(before)
    pre=f.preview(selection,db,ctx)
    assert pre["eligible"]==1 and Decimal(pre["total"])==100
    result=confirm(pre)
    assert result==confirm(pre)
    assert {r["issue"] for r in result["rows"]}=={"","Inactive placement"}
    assert db.query(FeeInvoice).count()==2
    if not automatic:
        assert f.collections(start,end,db,ctx)["totals"]["balance"]=="100.00"
        request=f.preview(selection.model_copy(update={"operation":"credit"}),db,ctx)
        assert confirm(request)==confirm(request)
    assert db.query(StudentCredit).one().amount==10
    assert sum(p.amount_allocated for p in db.query(FeePaymentAllocation))==Decimal(100)
    report=f.collections(start,end,db,ctx)
    assert report["totals"]["allocated"]==report["totals"]["credits"]=="100.00"
    assert report["totals"]["balance"]=="0.00"
    assert all(row["status"]=="paid" for row in report["rows"])
    with pytest.raises(HTTPException,match="Posted"):
        editable_invoice(db,db.query(FeeInvoice).first().id,b.id)
    with pytest.raises(HTTPException,match="No eligible"):
        confirm(f.preview(selection,db,ctx))
    assert len(f.accounts(year.id,db,ctx)["history"])==(1 if automatic else 2)
    with SessionLocal(bind=db.get_bind(),join_transaction_mode="create_savepoint") as separate:
        bind_school(separate,a.id)
        assert not separate.scalar(text("SELECT count(*) FROM fee_actions"))
    # Restore the sample placement, hold it, then simulate a failure after inserts.
    from sqlalchemy.exc import IntegrityError
    second.status="active"
    db.commit()
    hold=f.assign(f.Assignment(school_id=b.id,placement=second.id,version=None,
                               state="held",reason="Review"),db,ctx)
    assert {r["issue"] for r in f.preview(selection,db,ctx)["rows"]}=={"Issued","On hold"}
    f.assign(cmd.model_copy(update={"placement":second.id,"version":hold["version"]}),db,ctx)
    pending=f.preview(selection,db,ctx)
    original=f.issue
    def failed_issue(*args):
        original(*args)
        raise IntegrityError("simulated posting conflict",{},Exception())
    with monkeypatch.context() as m:
        m.setattr(f,"issue",failed_issue)
        failed=confirm(pending)
        assert all(r["issue"] for r in failed["rows"])
    assert confirm(pending)==failed
    assert db.query(FeeInvoice).count()==2
    retry=f.preview(selection,db,ctx)
    assert retry["eligible"]==1
    assert sum(not r["issue"] for r in confirm(retry)["rows"])==1
    assert db.query(FeeInvoice).count()==4
    assert db.query(StudentCredit).one().amount==10
    assert f.collections(start,end,db,ctx)["totals"]["balance"]=="100.00"
