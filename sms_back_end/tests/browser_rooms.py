"""Loopback-only browser test. No main app lifespan, workers or external auth."""
import os
import sys
from pathlib import Path
from uuid import UUID

import uvicorn
from fastapi import FastAPI, Request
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


def seed_timetable(db, sid, name, room, term):
    from datetime import date, time
    from uuid import uuid4
    from database.multi_tenant_school_management.models import (
        Employee, Person, SchoolMembership, Subject, Teacher, User,
    )
    from database.multi_tenant_school_management.models.academic_core import (
        Assessment, TeachingAssignment, TimetableEntry,
    )

    uid = uuid4()
    db.add(User(id=uid, username=f"science-{name}", school_id=sid, role="teacher",
                channel="local_school", email=f"science-{name}@example.org"))
    db.flush()
    db.add(SchoolMembership(school_id=sid, user_id=uid, role="teacher"))
    db.flush()
    employee = Employee(school_id=sid, employee_number=f"SCI-{name}")
    subject = Subject(name=f"Science {name}")
    db.add_all([employee, subject, Person(id=uid, first_name="Science", last_name=name,
                gender="female", date_of_birth=date(1990, 1, 1), nationality="Mosotho")])
    db.flush()
    teacher = Teacher(school_id=sid, employee_id=employee.id, user_id=uid)
    db.add(teacher)
    db.flush()
    scope = dict(school_id=sid, academic_year_id=term.academic_year_id, term_id=term.id)
    course = dict(**scope, class_id=room.id, teacher_id=teacher.id, subject_id=subject.id)
    assignment = TeachingAssignment(**course)
    db.add(assignment)
    db.flush()
    day = date(2025, 2, 11)
    db.add(TimetableEntry(**scope, teaching_assignment_id=assignment.id, day_of_week=day.isoweekday(),
                          start_time=time(11), end_time=time(12), room="SCIENCE   LAB"))
    db.add(Assessment(**course, title="Science practical", max_score=50, assessment_date=day))
    db.flush()
    return uid


def seed_register(name):
    from datetime import date, timedelta
    from secrets import token_urlsafe
    from uuid import uuid4
    from sqlalchemy import text
    from database.session import SessionLocal
    from database.multi_tenant_school_management.models import (
        Class, Grade, Person, School, SchoolClass, SchoolMembership, Student, StudentEnrollment, User,
    )
    from database.multi_tenant_school_management.models.academic_core import AcademicTerm, AcademicYear
    from utils.auth.local_school import activate, digest

    address = f"learner-{name}@example.org"
    invite = token_urlsafe(32)
    with SessionLocal() as db:
        _, sid = admin_scope(db, name)
        from utils.school_date import school_today
        db.get(School, sid).is_registered = True
        today = school_today(db, sid)
        stay_dates = dict(start_date=today, end_date=today + timedelta(days=14))
        boarding_year = AcademicYear(school_id=sid, name="Boarding fixture", **stay_dates)
        db.add(boarding_year)
        db.flush()
        db.add(AcademicTerm(school_id=sid, academic_year_id=boarding_year.id, name="Boarding term", **stay_dates))
        next_year = boarding_year.end_date.year + 1
        intake = AcademicYear(school_id=sid, name="Admissions fixture",
                              start_date=date(next_year, 1, 1), end_date=date(next_year, 12, 31))
        db.add(intake)
        db.flush()
        db.add(AcademicTerm(school_id=sid, academic_year_id=intake.id, name="Intake term",
                            start_date=intake.start_date, end_date=intake.end_date))
        dates = dict(start_date=date(2025, 2, 1), end_date=date(2025, 2, 28))
        year = AcademicYear(school_id=sid, name="Fixture year", **dates)
        grade = Grade(name=f"Grade {name}")
        db.add_all([year, grade])
        db.flush()
        room = Class(name="A", grade_id=grade.id)
        term = AcademicTerm(school_id=sid, academic_year_id=year.id, name="First", **dates)
        db.add_all([room, term])
        db.flush()
        db.add(SchoolClass(school_id=sid, class_id=room.id, capacity=25))
        db.flush()
        teacher_id = seed_timetable(db, sid, name, room, term)
        if name == "north":
            teacher_invite = token_urlsafe(32)
            db.execute(text("""INSERT INTO tutor_local_accounts
                (user_id,email,invite_digest,invite_expires)
                VALUES (:uid,'science-north@example.org',:digest,now()+interval '1 hour')"""),
                dict(uid=teacher_id,digest=digest(teacher_invite)))
            # An independent administrator can change access without demoting the last admin.
            reviewer = uuid4()
            db.add(User(id=reviewer, username="north-reviewer", school_id=sid, role="school_admin",
                        channel="local_school", email="north-reviewer@example.org"))
            db.flush()
            db.add(SchoolMembership(school_id=sid, user_id=reviewer, role="school_admin"))
            db.flush()
            reviewer_invite = token_urlsafe(32)
            db.execute(text("""INSERT INTO tutor_local_accounts
                (user_id,email,invite_digest,invite_expires)
                VALUES (:uid,:email,:digest,now()+interval '1 hour')"""),
                dict(uid=reviewer, email="north-reviewer@example.org", digest=digest(reviewer_invite)))
        for first in ("Avery", "Blake", "Casey", "Drew", "Ellis"):
            # Boarders belong to the current term, outside the historical register.
            boarder = first in ("Drew", "Ellis")
            class_id = None if boarder else room.id
            enrolled = boarding_year if boarder else year
            uid = uuid4()
            db.add(User(id=uid, username=f"{first}-{name}", school_id=sid, role="student",
                        channel="local_school", email=f"{uid}@example.org"))
            db.flush()
            db.add(SchoolMembership(school_id=sid, user_id=uid, role="student"))
            db.flush()
            db.add(Person(id=uid, first_name=first, last_name=name, gender="female",
                          date_of_birth=date(2014, 1, 1), nationality="Mosotho"))
            db.add(Student(id=uid, class_id=class_id, admission_number=f"{name}-{first}"))
            db.flush()
            db.add(StudentEnrollment(school_id=sid, student_id=uid, class_id=class_id,
                                     academic_year_id=enrolled.id, start_date=enrolled.start_date))
            if first == "Blake":
                db.execute(text("""INSERT INTO tutor_local_accounts
                    (user_id,email,invite_digest,invite_expires)
                    VALUES (:uid,:email,:digest,now()+interval '1 hour')"""),
                    dict(uid=uid, email=address, digest=digest(invite)))
        db.commit()
    with SessionLocal() as db:
        activate(db, address, invite, os.environ["BROWSER_PASSWORD"])
    if name == "north":
        with SessionLocal() as db:
            activate(db, "north-reviewer@example.org", reviewer_invite, os.environ["BROWSER_PASSWORD"])
        with SessionLocal() as db:
            activate(db, "science-north@example.org", teacher_invite, os.environ["BROWSER_PASSWORD"])


def check_boarding(db, actor, sid, reviewer):
    from sqlalchemy import text
    from database.multi_tenant_school_management.models import FeeInvoice, FeePayment

    stays = db.execute(text("""SELECT id, student, room, bed, status, arrival, checked_in, checked_out
        FROM boarding_stays WHERE school_id=:sid"""), {"sid": sid}).all()
    assert len(stays) == 2
    [first] = [r for r in stays if r.status == "departed"]
    [second] = [r for r in stays if r.status == "cancelled"]
    assert first.arrival == first.checked_in == first.checked_out == second.arrival
    assert first.student != second.student and first.room == second.room and first.bed == second.bed == "A"
    assert second.checked_in is None and second.checked_out is None
    assert not db.scalar(text("SELECT count(*) FROM boarding_nights WHERE school_id=:sid"), {"sid": sid})
    entries = db.execute(text("""SELECT actor_id, action, details->>'id' AS target, details FROM tutor_access_log
        WHERE school_id=:sid AND action LIKE 'boarding.%' ORDER BY created_at, id"""), {"sid": sid}).all()
    assert all("expected_actor" not in row.details for row in entries)
    events = [row for row in entries if row.actor_id == actor]
    changes = [row for row in entries if row.actor_id != actor]
    if reviewer:
        assert all(row.actor_id == reviewer for row in changes)
        assert [(row.action, row.details["revision"]) for row in changes] == [
            ("boarding.policy", 2), ("boarding.room", 2), ("boarding.room", 3), ("boarding.policy", 3)
        ]
        assert [changes[i].details["allow_wardens"] for i in (0, 3)] == [True, False]
        assert [changes[i].details["billing"] for i in (0, 3)] == ["estimate", "estimate"]
        assert [changes[i].target for i in (1, 2)] == [str(first.room)] * 2
        assert [changes[i].details.get("warden") for i in (1, 2)] == [str(actor), None]
        print("PASS warden audit two policy changes and assignment then revocation by reviewer")
    else:
        assert not changes
    assert sorted(row.action for row in events) == [
        "boarding.cancel", "boarding.check_in", "boarding.check_out", "boarding.policy",
        "boarding.reserve", "boarding.reserve", "boarding.room", "boarding.room", "boarding.room",
    ]
    reservations = {row.target: row.details.get("reservation_ref") for row in events
                    if row.action == "boarding.reserve"}
    assert UUID(reservations[str(first.id)]).version == 4
    assert reservations[str(second.id)] is None
    print("PASS reservation receipt audit", "one browser reservation and one legacy reservation")
    for stay, expected in [(first, ["boarding.check_in", "boarding.check_out", "boarding.reserve"]),
                           (second, ["boarding.cancel", "boarding.reserve"])]:
        assert sorted(row.action for row in events if row.target == str(stay.id)) == expected
    for model in (FeeInvoice, FeePayment):
        assert db.query(model).filter_by(school_id=sid).count() == 0


def check_placement(db, name, sid, actor, aid, event):
    from sqlalchemy import text
    from database.multi_tenant_school_management.models import (
        ParentStudent, Student, StudentAdmissionReservation, StudentEnrollment,
    )
    from database.multi_tenant_school_management.models.academic_core import AcademicYear
    from database.multi_tenant_school_management.models.tutor_completion import AdmissionApplication

    app = db.query(AdmissionApplication).filter_by(school_id=sid, id=UUID(aid)).one()
    assert app.status == "enrolled" and app.reviewed_by == actor and app.enrolled_student_id
    year = db.query(AcademicYear).filter_by(school_id=sid, name="Admissions fixture").one()
    seat = db.query(StudentEnrollment).filter_by(school_id=sid, academic_year_id=year.id).one()
    assert seat.status == "scheduled" and not seat.is_current and seat.start_date == year.start_date
    assert seat.student_id == app.enrolled_student_id and seat.scheduled_guardian_id
    student = db.get(Student, seat.student_id)
    assert student.class_id is None and student.admission_number
    assert db.query(StudentAdmissionReservation).filter_by(
        admission_number=student.admission_number, is_used=True).count() == 1
    assert not db.query(ParentStudent).filter_by(school_id=sid, student_id=seat.student_id).count()
    guardian = db.execute(text("""
        SELECT m.user_id FROM school_memberships m JOIN tutor_local_accounts t ON t.user_id=m.user_id
        WHERE m.school_id=:sid AND m.role='guardian' AND m.is_active AND t.email=:email
        AND t.enabled AND t.invite_digest IS NOT NULL AND t.password_hash IS NULL
    """), {"sid": sid, "email": app.guardian_email}).scalar_one()
    assert guardian == seat.scheduled_guardian_id
    assert event.subject_id == seat.student_id
    assert event.details == dict(application=aid, room=str(seat.class_id), guardian=str(guardian),
                                 verified=True, via="staff", year=str(year.id),
                                 start=year.start_date.isoformat(), scheduled=True)
    print("PASS placement audit", name, "one seat, claimed number, deferred guardian, matching event")


def check_booking_history(db, sid, actor, name, records):
    """The same exact write history must survive restore and load."""
    from collections import Counter
    from sqlalchemy import text

    events = db.execute(text("""
        SELECT action, actor_id, details->>'id' AS booking FROM tutor_access_log
        WHERE school_id=:sid AND action IN ('booking.save','booking.cancel') ORDER BY created_at,id
    """), {"sid":sid}).all()
    cancelled = [r.booking for r in events if r.action == "booking.cancel"]
    assert len(set(cancelled)) == len(cancelled) == (2 if name == "north" else 1)
    retained = {str(row.id) for row in records}
    assert not retained.intersection(cancelled)
    lesson = cancelled[-1]
    expected = [("booking.save", actor, identity) for identity in retained]
    expected += [("booking.save", actor, lesson)] * 2 + [("booking.cancel", actor, lesson)]
    if name == "north":
        reviewer = db.execute(text("""
            SELECT m.user_id FROM school_memberships m JOIN tutor_local_accounts a ON m.user_id=a.user_id
            WHERE m.school_id=:sid AND a.email='north-reviewer@example.org'
        """), {"sid":sid}).scalar_one()
        booking = cancelled[0]
        edits = [("booking.save", actor, booking)] * 2 + [
            ("booking.save", reviewer, booking), ("booking.cancel", reviewer, booking)]
        assert [tuple(r) for r in events if r.booking == booking] == edits
        expected += edits
    assert Counter(map(tuple, events)) == Counter(expected)
    return lesson


def check_records():
    from sqlalchemy import text
    from database.session import SessionLocal

    for name in ("north", "south"):
        with SessionLocal() as db:
            actor, sid = admin_scope(db, name)
            session = db.execute(text("""SELECT session_digest IS NULL AS revoked,
                expires_at < now() AS expired FROM tutor_local_accounts WHERE user_id=:uid"""),
                {"uid": actor}).one()
            assert (session.revoked, session.expired) == ((False, True) if name == "north" else (True, None))
            print("PASS session audit", name, "expired" if name == "north" else "revoked")
            appearance = db.execute(text("""
                SELECT actor_id, details FROM tutor_access_log
                WHERE school_id=:sid AND action='dashboard.theme' ORDER BY created_at, id
            """), {"sid": sid}).all()
            chosen = "dark" if name == "north" else "light"
            assert [tuple(row) for row in appearance] == [
                (actor, {"theme": chosen}), (actor, {"theme": None}), (actor, {"theme": chosen})
            ]
            settings = db.execute(text("""
                SELECT actor_id, details->>'revision', details->>'personal_theme' FROM tutor_access_log
                WHERE school_id=:sid AND action='dashboard.settings' ORDER BY created_at, id
            """), {"sid": sid}).all()
            assert [tuple(row) for row in settings] == [
                (actor, "1", "true"), (actor, "2", "false"), (actor, "3", "true")
            ]
            print("PASS appearance audit", name, "three preferences, three policy versions, no denied writes")
            access = db.execute(text("""
                SELECT actor_id, subject_id, details->>'expected_role', details->>'role'
                FROM tutor_access_log WHERE school_id=:sid AND action='staff.access'
                ORDER BY created_at, id
            """), {"sid": sid}).all()
            if name == "north":
                reviewer = db.execute(text("""
                    SELECT user_id FROM school_memberships WHERE school_id=:sid AND user_id<>:actor
                    AND role='school_admin' AND is_active
                """), {"sid": sid, "actor": actor}).scalar_one()
                assert db.scalar(text("""SELECT session_digest IS NULL AND expires_at IS NULL
                    FROM tutor_local_accounts WHERE user_id=:uid"""), {"uid": reviewer})
                registrar = [
                    (reviewer, actor, "school_admin", "registrar"),
                    (reviewer, actor, "registrar", "school_admin"),
                ]
                # Calendar recovery, booking, daily correction and placement, then warden and session changes.
                assert [tuple(event) for event in access] == registrar * 4 + [
                    (reviewer, actor, "school_admin", "hostel_master"),
                    (reviewer, actor, "hostel_master", "school_admin"),
                ] + registrar * 2
            else:
                assert not access
            print("PASS access audit", name, len(access), "staff changes")
            saved = db.execute(text("""
                SELECT id, purpose, assessment FROM room_bookings WHERE school_id=:sid ORDER BY starts
            """), {"sid": sid}).all()
            assert len(saved) == 5
            lesson_booking = check_booking_history(db, sid, actor, name, saved)
            assert [row.purpose for row in saved[:2]] == [name + " lesson", "Lab practical"]
            assert saved[2].purpose in ("Race A", "Race B")
            assert [row.purpose for row in saved[3:]] == ["Science practical", "After assessment"]
            assert saved[3].assessment and sum(r.assessment is not None for r in saved) == 1
            from collections import Counter
            period = db.execute(text("SELECT id FROM timetable_entries WHERE school_id=:sid"),
                                {"sid":sid}).scalar_one()
            assert db.scalar(text("SELECT count(*) FROM lesson_changes WHERE school_id=:sid"), {"sid":sid}) == 0
            actions = db.execute(text("""
                SELECT action, actor_id, details->>'id' FROM tutor_access_log
                WHERE school_id=:sid AND action IN ('lesson.skip','lesson.restore','booking.cancel')
                ORDER BY created_at, id
            """), {"sid":sid}).all()
            if name == "north":
                assert tuple(actions[0])[:2] == ("booking.cancel",reviewer)
                actions = actions[1:]
                print("PASS booking audit competing reviewer edit and cancellation, two original administrator saves")
            assert [tuple(row) for row in actions] == [
                ("lesson.skip",actor,str(period)), ("booking.cancel",actor,lesson_booking),
                ("lesson.restore",actor,str(period)), ("lesson.restore",actor,str(period))]
            print("PASS booking audit", name, "five retained, one moved, edited and cancelled, both lessons restored, exact actor")
            from routes.schedule import rules as scheduling_rules
            lab, hall = db.execute(text("""
                SELECT id, name, facilities, revision FROM school_rooms
                WHERE school_id=:sid ORDER BY name
            """), {"sid": sid}).all()
            assert (lab.name, hall.name) == ("Science lab", "Study hall")
            assert hall.revision == 1
            assert lab.revision == (2 if name == "north" else 1)
            assert lab.facilities == (["Projector"] if name == "north" else [])
            schedule = scheduling_rules(db, sid)
            assert schedule.revision == (0 if name == "north" else 1)
            assert (str(schedule.opens) if schedule.opens is not None else None) == (
                None if name == "north" else "00:00:00")
            edits = db.execute(text("""
                SELECT actor_id, action, details->>'id' FROM tutor_access_log
                WHERE school_id=:sid AND action IN ('room.save','schedule.configure')
            """), {"sid": sid}).all()
            expected = [(actor, "room.save", str(lab.id)), (actor, "room.save", str(hall.id))]
            expected.append((actor, "room.save", str(lab.id)) if name == "north"
                            else (actor, "schedule.configure", str(sid)))
            assert Counter(tuple(row) for row in edits) == Counter(expected)
            print("PASS scheduling audit", name, "one recovered change, matching actor and revisions")
            from database.multi_tenant_school_management.models import StudentAttendance
            marks = db.query(StudentAttendance).filter_by(school_id=sid).all()
            assert len(marks) == 3 and {str(m.attendance_date) for m in marks} == {"2025-02-03"}
            assert sorted(m.status for m in marks) == ["absent", "absent", "late"]
            events = db.execute(text("""SELECT action,actor_id FROM tutor_access_log
                WHERE school_id=:sid AND action IN ('attendance.record','learner_leave.approved',
                'learner_leave.cancelled','learner_leave.request')"""), {"sid": sid}).all()
            if name == "north":
                parent = db.execute(text("""SELECT id FROM users WHERE school_id=:sid AND username='parent-north'"""),
                                    dict(sid=sid)).scalar_one()
                child = db.execute(text("""SELECT id FROM users WHERE school_id=:sid AND username='Avery-north'"""),
                                   dict(sid=sid)).scalar_one()
                args = dict(sid=sid, parent=parent)
                row = db.execute(text("""SELECT id,student,status FROM learner_leave
                    WHERE school_id=:sid AND requester=:parent"""), args).one()
                assert (row.student, row.status) == (child, "withdrawn")
                audit = db.execute(text("""SELECT action,details FROM tutor_access_log
                    WHERE school_id=:sid AND actor_id=:parent AND action LIKE 'learner_leave.%'
                    ORDER BY action"""), args).all()
                assert [tuple(e) for e in audit] == [
                    ("learner_leave."+action, {"id":str(row.id)}) for action in ("request", "withdrawn")]
                removal = db.execute(text("""SELECT actor_id,details FROM tutor_access_log
                    WHERE school_id=:sid AND subject_id=:parent AND action='family.remove'"""), args).one()
                assert tuple(removal) == (reviewer, {"learner":str(child)})
                events = [event for event in events if event.actor_id != parent]
                print("PASS parent audit, one request and withdrawal, one reviewer unlink, no private reason")
            assert sorted(event.action for event in events) == [
                "attendance.record", "learner_leave.approved", "learner_leave.cancelled", "learner_leave.request"
            ]
            assert all((event.actor_id == actor) == (event.action != "learner_leave.request") for event in events)
            print("PASS attendance audit", name, "original marks restored, no fabricated marks, distinct actors")
            from routes.learner_leave import config as leave_config
            rules = leave_config(db, sid)
            assert rules.maximum is None and rules.backdate is None and not rules.attendance_export
            # Disabled schools retain the settings shape understood by older readers.
            stored = db.scalar(text("SELECT data FROM learner_leave_rules WHERE school_id=:sid"), {"sid":sid})
            assert stored["revision"] == rules.revision and "attendance_export" not in stored
            files = db.execute(text("""SELECT actor_id, details FROM tutor_access_log
                WHERE school_id=:sid AND action='attendance.export_generated'
                ORDER BY (details->>'revision')::int"""), {"sid":sid}).all()
            assert len(files) == 4
            assert [entry.details["detail"] for entry in files] == [False,True,True,True]
            for entry in files:
                assert entry.actor_id == actor
                assert entry.details == dict(room=str(marks[0].classroom_id),month="2025-02",rows=3,
                                             revision=2 if entry.details["detail"] else 1,
                                             detail=entry.details["detail"])
            print("PASS monthly export audit",name,"two downloaded, two withheld, actor, scope and counts only")
            changes = db.execute(text("""SELECT actor_id, details FROM tutor_access_log
                WHERE school_id=:sid AND action='learner_leave.configure'
                ORDER BY (details->>'after')::int"""), dict(sid=sid)).all()
            assert len(changes) == rules.revision > 0
            for revision, event in enumerate(changes,1):
                assert event.details["id"] == str(sid)
                assert (event.details["before"], event.details["after"]) == (revision-1,revision)
            limits = [(e.actor_id,e.details["changed"]) for e in changes
                      if {"maximum","backdate"}.intersection(e.details["changed"])]
            if name == "north":
                assert limits == [(reviewer,["backdate"]), (reviewer,["attendance_export","maximum"]),
                                  (reviewer,["attendance_export","backdate","maximum"])]
            else:
                assert not limits and all(e.actor_id == actor for e in changes)
            print("PASS leave revision audit", name, rules.revision, "consecutive changes, original limits restored")
            learner = db.scalar(text("SELECT id FROM users WHERE school_id=:sid AND username=:user"),
                                dict(sid=sid, user="Avery-"+name))
            assert learner and next(m for m in marks if m.student_id == learner).status == "absent"
            corrections = db.execute(text("""SELECT actor_id, subject_id, details FROM tutor_access_log
                WHERE school_id=:sid AND action='attendance.correction' ORDER BY created_at, id"""),
                dict(sid=sid)).all()
            expected = [(actor, learner, "2025-02-03", "absent", "present"),
                        (actor, learner, "2025-02-03", "present", "absent")]
            if name == "north":
                teacher = db.execute(text("""SELECT user_id FROM tutor_local_accounts
                    WHERE email='science-north@example.org' AND session_digest IS NULL AND expires_at IS NULL""")).scalar_one()
                expected.extend([(teacher, learner, "2025-02-03", "absent", "late"),
                                 (reviewer, learner, "2025-02-03", "late", "absent")])
            assert [(c.actor_id, c.subject_id, c.details["day"], c.details["previous"], c.details["status"])
                    for c in corrections] == expected
            lesson = db.execute(text("""SELECT actor,student,day,status,revision,period FROM lesson_attendance
                WHERE school_id=:sid"""), dict(sid=sid)).one()
            assert (lesson.actor, lesson.student, str(lesson.day), lesson.status, lesson.revision) == (
                actor, learner, "2025-02-11", "late", 1)
            event = db.execute(text("""SELECT actor_id, details FROM tutor_access_log
                WHERE school_id=:sid AND action='attendance.lesson'"""), dict(sid=sid)).one()
            assert event.actor_id == actor and event.details == dict(
                day=str(lesson.day), period=str(lesson.period), changes={str(learner): [None, "late"]})
            print("PASS correction audit", name, len(expected), "daily changes restored, one distinct lesson event, correct actors")
            actions = db.execute(text("""SELECT action, actor_id, subject_id, details FROM tutor_access_log
                WHERE school_id=:sid AND action LIKE 'admissions.%'"""), {"sid": sid}).all()
            assert all(row.actor_id == actor for row in actions)
            def single(action):
                [item] = [row.details for row in actions if row.action == "admissions." + action]
                return item

            aid = single("received")["application"]
            [event] = [row for row in actions if row.action == "admissions.enrolled"]
            assert not any(row.action == "admissions.full" for row in actions)
            renewals = [row for row in actions if row.action == "admissions.invite_renewed"]
            assert len(renewals) == (2 if name == "north" else 0)
            assert all(row.details == {"application": aid} and
                       str(row.subject_id) == event.details["guardian"] for row in renewals)
            print("PASS guardian renewal audit", name, len(renewals), "rotations without private links")
            check_placement(db, name, sid, actor, aid, event)
            replacement = single("replaced")
            assert replacement["application"] == aid and replacement["id"] != replacement["replacement"]
            assert single("eligibility") == dict(application=aid, revision=1, questions=[0], outcome="accepted")
            assert single("decision")["to"] == "accepted"
            files = db.execute(text("""SELECT id, status, reviewer FROM application_evidence
                WHERE school_id=:sid AND application_id=:aid"""), {"sid": sid, "aid": aid}).all()
            assert len(files) == 2 and all(f.status == "verified" and f.reviewer == actor for f in files)
            ids = {str(f.id) for f in files}
            assert replacement["replacement"] in ids and replacement["id"] not in ids
            print("PASS admissions audit", name, "replacement chain, reviewer, one eligibility and one decision event")

            [online] = db.execute(text("""SELECT id, status, intake FROM admission_applications
                WHERE school_id=:sid AND intake->>'source'='online'"""), {"sid": sid}).all()
            assert online.status == "submitted" and online.intake["consent"] is True
            assert online.intake["answers"] == ["Pending"] and online.intake["review_questions"] == [0]
            pending = db.execute(text("""SELECT label, reviewer FROM application_evidence
                WHERE school_id=:sid AND application_id=:aid ORDER BY label"""),
                {"sid": sid, "aid": online.id}).all()
            assert [tuple(r) for r in pending] == [("Record", None), ("Transfer letter", None)]
            assert db.scalar(text("SELECT count(*) FROM application_evidence WHERE school_id=:sid"),
                             {"sid": sid}) == 4
            print("PASS online admissions audit", name, "one submission, one review flag, two unreviewed files")

            from database.multi_tenant_school_management.models import Class, SchoolClass, Student, StudentEnrollment
            from routes.service.capacity import occupancy
            moves = db.execute(text("""SELECT actor_id, subject_id, details FROM tutor_access_log
                WHERE school_id=:sid AND action='student.move'"""), {"sid":sid}).all()
            setup = db.execute(text("""SELECT action, actor_id, details FROM tutor_access_log
                WHERE school_id=:sid AND action IN ('class.capacity','teaching.assign') ORDER BY action"""),
                {"sid":sid}).all()
            if name == "north":
                rooms = dict(db.query(Class.name, Class.id).join(SchoolClass, SchoolClass.class_id == Class.id)
                             .filter(SchoolClass.school_id == sid).all())
                assert set(rooms) == {"A", "B"}
                [move] = moves
                assert move.actor_id == reviewer and move.details == {"from":str(rooms["A"]), "to":str(rooms["B"])}
                casey = next(m.student_id for m in marks if m.status == "late")
                assert move.subject_id == casey and db.get(Student, casey).class_id == rooms["B"]
                placements = db.query(StudentEnrollment).filter_by(school_id=sid, student_id=casey).all()
                assert len(placements) == 2
                [past] = [e for e in placements if not e.is_current]
                [active] = [e for e in placements if e.is_current]
                assert past.class_id == rooms["A"] and past.status == "completed"
                assert active.class_id == rooms["B"] and active.status == "active"
                assert (active.start_date - past.end_date).days == 1
                assert all(m.classroom_id == rooms["A"] for m in marks)
                assert [occupancy(db, sid, rooms[k]) for k in ("A","B")] == [2,1]
                from database.multi_tenant_school_management.models.academic_core import AcademicYear, TeachingAssignment
                year = db.query(AcademicYear).filter_by(school_id=sid, is_current=True).one()
                assignment = db.query(TeachingAssignment).filter_by(school_id=sid, class_id=rooms["B"]).one()
                assert assignment.is_active and assignment.academic_year_id == year.id and assignment.term_id is None
                assert db.query(SchoolClass).filter_by(school_id=sid, class_id=rooms["A"]).one().capacity == 24
                assert [tuple(row) for row in setup] == [
                    ("class.capacity", reviewer, dict(room=str(rooms["A"]), before=25, after=24)),
                    ("teaching.assign", reviewer, dict(id=str(assignment.id), class_id=str(rooms["B"]),
                        teacher_id=str(assignment.teacher_id), subject_id=str(assignment.subject_id),
                        academic_year_id=str(year.id), term_id=None, is_class_teacher=False))
                ]
            else:
                assert not moves and not setup
            print("PASS capacity and teaching audit", name, len(setup), "events")
            print("PASS transfer audit", name, len(moves), "moves, historical marks intact")
            check_boarding(db, actor, sid, reviewer if name == "north" else None)
            print("PASS boarding audit", name, "two stays retained, nine original events, no remaining nights, invoices or payments")


def main():
    url = make_url(os.environ["DATABASE_URL"])
    if (os.getenv("GITHUB_ACTIONS") != "true" or url.host != "127.0.0.1"
            or url.port != 55432 or url.database != "tutor_browser_test"
            or url.username != "browser_runtime" or url.query):
        raise RuntimeError("Requires the disposable browser service and restricted login")

    from database.session import SessionLocal, engine
    if engine.url != url:
        raise RuntimeError("Unexpected database configuration")
    if sys.argv[1:] in (["--restrict-north"], ["--restore-north"], ["--assign-north-warden"],
                        ["--revoke-north-room"], ["--restore-north-admin"]):
        # Exercise a real membership change with the existing cookie, without
        # exposing a role-changing endpoint or touching any other membership.
        from sqlalchemy import text
        from database.session import bind_actor, bind_school
        from routes.workspace_access import AccessAction, change_access
        from utils.school_context import SchoolContext
        command = sys.argv[1]
        warden_probe = command in ("--assign-north-warden", "--revoke-north-room", "--restore-north-admin")
        before, after = ("school_admin", "hostel_master" if warden_probe else "registrar")
        if command in ("--restore-north", "--restore-north-admin"):
            before, after = after, before
        with SessionLocal() as db:
            target, sid = admin_scope(db, "north")
            membership = db.execute(text("""
                SELECT id FROM school_memberships WHERE user_id=:target AND school_id=:sid
            """), {"target": target, "sid": sid}).scalar_one()
            reviewer, link = db.execute(text("""
                SELECT user_id, id FROM school_memberships WHERE school_id=:sid AND user_id<>:target
                AND role='school_admin' AND is_active
            """), {"sid": sid, "target": target}).one()
        with SessionLocal() as db:
            bind_actor(db, reviewer)
            bind_school(db, sid)
            context = SchoolContext(school_id=sid, user_id=reviewer, membership_id=link, role="school_admin")
            if warden_probe:
                from routes import boarding
                [room] = [r for r in boarding.inventory(db, sid).values()
                          if (r.campus, r.hostel, r.room) == ("Hill", "West", "Suite")]
                rules = boarding.policy(db, sid)
                assert rules.enabled and rules.billing == "estimate"
                if command == "--revoke-north-room":
                    assert room.warden == target
                    boarding.save_room(room.model_copy(update={"warden": None}), db, context)
                    return
                assert room.warden is None
                if command == "--restore-north-admin":
                    assert rules.allow_wardens
                    boarding.configure(rules.model_copy(update={"allow_wardens": False}), db, context)
            action = AccessAction(role=after, active=True, expected_role=before,
                                  expected_active=True, reason="Synthetic visible session check")
            result = change_access(membership, action, db, context)
            assert result["role"] == after
            if command == "--assign-north-warden":
                assert not rules.allow_wardens
                boarding.configure(rules.model_copy(update={"allow_wardens": True}), db, context)
                boarding.save_room(room.model_copy(update={"warden": target}), db, context)
        return
    if sys.argv[1:] in (["--withdraw-course"], ["--restore-course"]):
        # Simulate a course change independently of membership and cookies.
        # Only the disposable school with one fixture course is eligible.
        from database.multi_tenant_school_management.models.academic_core import TeachingAssignment
        with SessionLocal() as db:
            _, sid = admin_scope(db, "north")
            course = db.query(TeachingAssignment).filter_by(school_id=sid).with_for_update().one()
            active = sys.argv[1] == "--restore-course"
            assert course.is_active != active
            course.is_active = active
            db.commit()
        return
    if sys.argv[1:] in (["--move-booking"], ["--cancel-booking"]):
        # A second authorized editor uses the service in an independent transaction.
        from database.multi_tenant_school_management.models import SchoolMembership
        from routes import rooms
        from sqlalchemy import text
        from utils.school_context import SchoolContext
        with SessionLocal() as db:
            actor, sid = admin_scope(db, "north-reviewer")
            membership = db.query(SchoolMembership).filter_by(user_id=actor, school_id=sid,
                                                              role="school_admin", is_active=True).one()
            ctx = SchoolContext(school_id=sid, user_id=actor, membership_id=membership.id, role=membership.role)
            row = db.execute(text("""SELECT id,room,day,revision FROM room_bookings
                WHERE school_id=:sid AND purpose='Editor fixture'"""), {"sid":sid}).one()
            if sys.argv[1] == "--move-booking":
                assert (str(row.day),row.revision) == ("2027-01-21",2)
                payload = rooms.Booking(school_id=sid, id=row.id, room=row.room, purpose="Editor fixture",
                                        size=7, day="2027-01-22", starts="13:00", ends="14:00", revision=2)
                rooms.book(payload, db, ctx)
            else:
                assert (str(row.day),row.revision) == ("2027-01-22",3)
                rooms.cancel(rooms.Change(school_id=sid,id=row.id,revision=3), db, ctx)
        return
    if sys.argv[1:] == ["--unlink-avery"]:
        from database.multi_tenant_school_management.models import ParentStudent, SchoolMembership, User
        from routes.families import unlink
        from utils.school_context import SchoolContext
        with SessionLocal() as db:
            actor, sid = admin_scope(db, "north-reviewer")
            membership = db.query(SchoolMembership).filter_by(user_id=actor, school_id=sid,
                                                              role="school_admin", is_active=True).one()
            ctx = SchoolContext(school_id=sid, user_id=actor, membership_id=membership.id, role=membership.role)
            def identity(name):
                return db.query(User).filter_by(username=name+"-north", school_id=sid).one().id
            link = db.query(ParentStudent).filter_by(school_id=sid, parent_id=identity("parent"),
                                                    student_id=identity("Avery")).one()
            unlink(link.id, db, ctx)
        return
    if sys.argv[1:] == ["--move-class"]:
        # Add a destination only after the original single-class flows.
        from database.multi_tenant_school_management.models import Class, SchoolClass, SchoolGradeSubject, Subject
        from database.multi_tenant_school_management.models.academic_core import AcademicYear
        with SessionLocal() as db:
            _, sid = admin_scope(db, "north")
            source = db.query(Class).join(SchoolClass, SchoolClass.class_id == Class.id).filter(
                SchoolClass.school_id == sid).one()
            destination = Class(grade_id=source.grade_id, name="B")
            db.add(destination)
            db.flush()
            db.add(SchoolClass(school_id=sid, class_id=destination.id, capacity=2))
            years = db.query(AcademicYear).filter_by(school_id=sid)
            years.update({AcademicYear.is_current:False})
            assert years.filter_by(name="Boarding fixture").update({AcademicYear.is_current:True}) == 1
            subject = db.query(Subject).filter_by(name="Science north").one()
            db.add(SchoolGradeSubject(school_id=sid, grade_id=source.grade_id, subject_id=subject.id,
                                      daily_credit_hours=1, weekly_credit_hours=5, is_core=True))
            from secrets import token_urlsafe
            from uuid import uuid4
            from sqlalchemy import text
            from database.multi_tenant_school_management.models import Parent, ParentStudent, SchoolMembership, User
            from utils.auth.local_school import activate, digest
            uid, invite = uuid4(), token_urlsafe(32)
            email = "parent-north@example.org"
            db.add(User(id=uid, username="parent-north", school_id=sid, role="parent",
                        channel="local_school", email=email))
            db.flush()
            db.add(SchoolMembership(school_id=sid, user_id=uid, role="parent"))
            db.add(Parent(id=uid))
            db.flush()
            for first in ("Avery", "Blake"):
                student = db.query(User).filter_by(username=first+"-north", school_id=sid).one()
                db.add(ParentStudent(school_id=sid, parent_id=uid, student_id=student.id))
            db.execute(text("""INSERT INTO tutor_local_accounts
                (user_id,email,invite_digest,invite_expires)
                VALUES (:uid,:email,:digest,now()+interval '1 hour')"""),
                dict(uid=uid, email=email, digest=digest(invite)))
            db.commit()
        with SessionLocal() as db:
            activate(db, email, invite, os.environ["BROWSER_PASSWORD"])
        return
    if sys.argv[1:] == ["--expire-north"]:
        # Age just the synthetic admin session without exposing an HTTP test endpoint.
        from sqlalchemy import text
        with SessionLocal() as db:
            actor, _ = admin_scope(db, "north")
            expired = db.execute(text("""UPDATE tutor_local_accounts
                SET expires_at=now() - interval '1 second'
                WHERE user_id=:actor AND email='north@example.org'
                AND session_digest IS NOT NULL AND expires_at>now() RETURNING user_id"""),
                {"actor": actor}).scalar_one()
            assert expired == actor
            db.commit()
        return
    if sys.argv[1:] == ["--verify"]:
        check_records()
        return
    if sys.argv[1:]:
        raise RuntimeError("Unexpected browser fixture command")

    from database.multi_tenant_school_management.schemas.school import SchoolCreate
    from routes import academic_core, admissions, applicant, auth, boarding, dashboards, learner_leave, lesson_register, portal, register, rooms, school, school_intake
    from scripts.provision_local_school import provision
    from utils.auth.local_school import activate

    for name in ("north", "south"):
        email = f"{name}@example.org"
        with SessionLocal() as db:
            invite = provision(db, email, SchoolCreate(name=f"Fixture {name}", category="primary_school"))
        with SessionLocal() as db:
            activate(db, email, invite, os.environ["BROWSER_PASSWORD"])

        seed_register(name)

    # Run only selected routers, without any mail worker. Use the actual
    # router paths under a mount so module-level school checks see /rooms.
    api = FastAPI(openapi_url=None)
    allowed = {"/auth/school/login", "/auth/me", "/auth/logout",
               "/schools/mine", "/schools/workspace", "/schools/"}
    for router in (auth.router, school.router):
        api.router.routes.extend(route for route in router.routes if route.path in allowed and
                                 (route.path != "/schools/" or "GET" in route.methods))
    # Exercise the real no-refresh-cookie path only. Never contact central identity.
    @api.post("/auth/refresh")
    def refresh_local(request: Request):
        if auth.settings.AUTH_REFRESH_COOKIE_NAME in request.cookies:
            raise RuntimeError("Unexpected central refresh cookie in local test")
        return auth.refresh(request)

    from routes import school_classes
    api.router.routes.extend(route for route in school_classes.router.routes
                             if route.path == "/school-classes/{school_class_id}/capacity" and "PATCH" in route.methods)
    api.router.routes.extend(route for route in academic_core.router.routes
                             if route.path == "/academic/assignments" and route.methods & {"GET","POST"})
    api.router.routes.extend(route for route in portal.router.routes
                             if route.path in {"/portal/me", "/portal/family/access"} and "GET" in route.methods)
    # Only the settings and appearance endpoints. No inbox or notification actions.
    api.router.routes.extend(route for route in dashboards.router.routes
                             if route.path in {"/workspace/dashboard", "/workspace/dashboard/theme",
                                               "/workspace/dashboard/settings"})
    from routes import schedule
    api.include_router(rooms.router)
    api.router.routes.extend(route for route in schedule.router.routes
                             if (route.path == "/rooms/rules" and "PUT" in route.methods)
                             or (route.path in {"/rooms/skip", "/rooms/restore"} and "POST" in route.methods))
    api.include_router(boarding.router)
    api.include_router(register.router)
    api.include_router(lesson_register.router)
    api.include_router(learner_leave.router)
    api.include_router(admissions.router)
    api.include_router(school_intake.router)
    # The public form reads portal availability. Do not mount code delivery or account actions.
    api.router.routes.extend(route for route in applicant.router.routes
                             if route.path == "/admissions/applicant/{sid}/options" and "GET" in route.methods)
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
