"""Bounded in-process HTTP load against the disposable restored browser database."""
import asyncio
import json
import math
import os
from collections import defaultdict
from contextlib import AsyncExitStack
from datetime import date, timedelta
from time import perf_counter
from uuid import uuid4

import httpx
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.engine import make_url

from browser_recovery import RUNTIME
from browser_rooms import admin_scope

ORIGIN = "https://127.0.0.1:3218"
DAY = "2027-01-18"
SCHOOLS = ("north", "south")
ROUNDS = 77


def snapshot(name):
    from database.session import SessionLocal

    with SessionLocal() as db:
        actor, sid = admin_scope(db, name)
        records = db.execute(text("""
            SELECT id, room, purpose, day, starts, ends, revision, size FROM room_bookings
        """)).all()
        log = db.execute(text("""
            SELECT actor_id, details->>'id' FROM tutor_access_log WHERE action='booking.save'
        """)).all()
        cancelled = db.execute(text("""
            SELECT actor_id, details->>'id' FROM tutor_access_log WHERE action='booking.cancel'
        """)).one()
        assert cancelled[0] == actor and cancelled[1] not in {str(row.id) for row in records}
        from collections import Counter
        expected = [(actor, str(row.id)) for row in records] + [tuple(cancelled)] * 2
        assert Counter(tuple(row) for row in log) == Counter(expected)
        assert len({row.id for row in records}) == len(records)
        return str(sid), {str(row.id): row for row in records}


def report(stage, samples, expected):
    assert sum(map(len, samples.values())) == expected
    for kind, values in sorted(samples.items()):
        p95 = sorted(values)[math.ceil(len(values) * .95) - 1]
        print(f"{stage} {kind} n={len(values)} p95={p95 * 1000:.1f}ms")
        assert p95 < (2 if kind == "write" else 1), f"{kind} exceeded p95 budget"


def slot(index):
    return f"{11 + index // 60:02}:{index % 60:02}"


async def exercise_receipts(clients, ids):
    """Race the same reference across two schools on the restored fixture."""
    from database.session import SessionLocal

    url = "/api/operations/boarding"
    reference = str(uuid4())

    async def race(index, name):
        group = clients[index * 4:index * 4 + 4]
        sid = ids[name]
        headers = {"X-School-ID": sid}

        async def register():
            result = await group[0].get(url, headers=headers, params={"reservation_ref": reference})
            assert result.status_code == 200 and result.headers["cache-control"] == "private, no-store"
            assert result.headers["x-tutor-user-id"] == str(actor)
            return result.json()

        with SessionLocal() as db:
            actor, school = admin_scope(db, name)
            assert str(school) == sid
        before = await register()
        assert before["confirmed_stay"] is None and before["policy"]["billing"] == "estimate"
        assert len(before["stays"]) == 2 and before["summary"]["reserved"] == 0
        [term] = [t for t in before["terms"] if t["name"] == "Boarding term"]
        [room] = [r for r in before["rooms"] if r["hostel"] == "West" and r["room"] == "Suite"]
        # Class moves place additional learners in this academic year.
        # Race the two original boarders against the same two beds.
        numbers = {f"{name}-Drew", f"{name}-Ellis"}
        boarders = [s for s in before["students"] if s["year"] == term["year"] and s["number"] in numbers]
        assert {s["number"] for s in boarders} == numbers
        learners = [s["id"] for s in boarders]
        assert len(set(learners)) == len(learners) == 2
        day = date.fromisoformat(before["today"])
        # Four combinations include independently valid learner and bed pairs.
        attempts = [dict(school_id=sid, expected_actor=str(actor), reservation_ref=reference,
                         student=learner, room=room["id"], term=term["id"], bed=bed,
                         arrival=str(day), departure=str(day + timedelta(days=2)),
                         currency=before["currency"], policy_revision=before["policy"]["revision"],
                         room_revision=room["revision"])
                    for learner in learners for bed in ("A", "B")]
        responses = await asyncio.gather(*(client.post(url + "/stays", headers=headers, json=payload)
                                           for client, payload in zip(group, attempts)))
        assert sorted(r.status_code for r in responses) == [200, 409, 409, 409]
        assert all("already processed" in r.json()["detail"] for r in responses if r.status_code == 409)
        [(key, sent)] = [(r.json()["id"], payload) for r, payload in zip(responses, attempts)
                         if r.status_code == 200]
        saved = await register()
        assert saved["confirmed_stay"] == key and saved["summary"]["reserved"] == 1
        assert len(saved["stays"]) == 3
        foreign = await group[1].get(url, headers={"X-School-ID": ids[SCHOOLS[1 - index]]},
                                     params={"reservation_ref": reference})
        assert foreign.status_code == 403 and "confirmed_stay" not in foreign.json()
        with SessionLocal() as db:
            admin_scope(db, name)
            rows = db.execute(text("""SELECT student, bed, night FROM boarding_nights
                WHERE school_id=:sid AND stay=:key ORDER BY night"""), {"sid": school, "key": key}).all()
            assert [(str(r.student), r.bed, r.night) for r in rows] == [
                (sent["student"], sent["bed"], day + timedelta(days=i)) for i in (0, 1)]
        cancel = await group[2].post(url + "/stays/" + key, headers=headers, json={
            "school_id": sid, "action": "cancel", "expected_actor": str(actor),
            "policy_revision": before["policy"]["revision"]})
        assert cancel.status_code == 200
        replay = await group[3].post(url + "/stays", headers=headers, json=sent)
        assert replay.status_code == 409 and "already processed" in replay.json()["detail"]
        after = await register()
        assert after["confirmed_stay"] == key and after["summary"] == before["summary"]
        assert [row for row in after["stays"] if row["id"] != key] == before["stays"]
        assert [row["status"] for row in after["stays"] if row["id"] == key] == ["cancelled"]
        with SessionLocal() as db:
            admin_scope(db, name)
            events = db.execute(text("""SELECT actor_id, action, details FROM tutor_access_log
                WHERE school_id=:sid AND details->>'id'=:key ORDER BY action"""),
                {"sid": school, "key": key}).all()
            assert [r.action for r in events] == ["boarding.cancel", "boarding.reserve"]
            assert all(r.actor_id == actor for r in events)
            assert events[1].details["reservation_ref"] == reference
            assert not db.scalar(text("SELECT count(*) FROM boarding_nights WHERE school_id=:sid"), {"sid": school})
        return key

    async with asyncio.timeout(15):
        keys = await asyncio.gather(*(race(i, name) for i, name in enumerate(SCHOOLS)))
    assert len(set(keys)) == 2
    print("PASS restored reservation races 8 writers, one shared reference, one winner per school, cancellation and audit matched")


async def exercise_last_seat(clients, ids):
    """Competing staff placements on the disposable restored copy, without mail workers."""
    from database.session import SessionLocal
    from database.multi_tenant_school_management.models import (
        Class, Grade, SchoolClass, StudentAdmissionReservation, StudentEnrollment,
    )
    from database.multi_tenant_school_management.models.academic_core import AcademicYear
    from database.multi_tenant_school_management.models.tutor_completion import AdmissionApplication

    url = "/api/admissions"
    for index, name in enumerate(SCHOOLS):
        first, second = clients[index * 4:index * 4 + 2]
        sid = ids[name]
        with SessionLocal() as db:
            actor, school = admin_scope(db, name)
            assert sid == str(school)
            year = db.query(AcademicYear).filter_by(school_id=school, name="Admissions fixture").one()
            year_id = str(year.id)
            grade = Grade(name="Final place " + name)
            db.add(grade)
            db.flush()
            room = Class(name="Single", grade_id=grade.id)
            db.add(room)
            db.flush()
            grade_id, room_id = str(grade.id), room.id
            db.add(SchoolClass(school_id=school, class_id=room_id, capacity=1))
            before = db.query(StudentAdmissionReservation).count()
            db.commit()

        headers = {"X-School-ID": sid, "X-Tutor-Expected-Reviewer": str(actor)}
        result = await first.put(url + "/registers", headers=headers, json=dict(
            school_id=sid, revision=0, name="One seat", enabled=True, academic_year_id=year_id,
            grade_ids=[grade_id], checklist=["Record"]))
        assert result.status_code == 200
        [register] = [r for r in result.json()["registers"] if r["name"] == "One seat"]
        candidates = {}
        for label in ("First", "Second"):
            email = f"seat-{name}-{label.lower()}@example.org"
            form = dict(register_id=register["id"], revision=register["revision"], academic_year_id=year_id,
                        applicant_first_name=label, applicant_last_name="Candidate", date_of_birth="2018-01-01",
                        gender="female", nationality="Mosotho", desired_grade_id=grade_id, consent=True,
                        guardian_name="Fixture Guardian", guardian_phone="50000000", guardian_email=email)
            sent = await first.post(url + "/assisted/" + sid, headers=headers,
                                    data={"details": json.dumps(form)},
                                    files={"documents": ("record.pdf", b"%PDF-1.4 synthetic", "application/pdf")})
            assert sent.status_code == 201
            key = sent.json()["reference"]
            candidates[key] = email
            files = url + "/file/" + key
            [doc] = (await first.get(files, headers=headers)).json()
            checked = await first.put(files + "/" + doc["id"], headers=headers,
                                      json=dict(expected_status="pending", status="verified"))
            assert checked.status_code == 200
            # Verification moves a new submission into review. An approval based
            # on the earlier view must fail without consuming capacity.
            application = url + "/applications/" + key
            decision = dict(status="accepted", expected_reviewer=str(actor), reviewed_document_ids=[doc["id"]])
            stale = await first.put(application + "/decision", headers=headers,
                                    json=dict(**decision, expected_status="submitted"))
            assert stale.status_code == 412
            current = await first.get(application, headers=headers)
            assert current.status_code == 200 and current.json()["status"] == "under_review"
            approved = await first.put(application + "/decision", headers=headers,
                                       json=dict(**decision, expected_status=current.json()["status"]))
            assert approved.status_code == 200, approved.status_code
            assert approved.json()["status"] == "accepted"
        assert len(candidates) == 2
        placement = url + "/placement/"
        payload = dict(school_id=sid, verified_guardian=True, class_id=str(room_id))
        replies = await asyncio.gather(*(client.post(placement + key, headers=headers, json=payload)
                                         for client, key in zip((first, second), candidates)))
        assert [r.status_code for r in replies] == [200, 200]
        outcomes = {r.json()["status"]: key for key, r in zip(candidates, replies)}
        assert set(outcomes) == {"enrolled", "waitlisted"}
        winner, waiting = outcomes["enrolled"], outcomes["waitlisted"]
        for key, reply in zip(candidates, replies):
            if key == waiting:
                assert reply.json() == {"status": "waitlisted"}
            else:
                assert reply.json()["scheduled"] and reply.json()["room"].endswith(" · Single")
            assert (await second.post(placement + key, headers=headers, json=payload)).status_code == 409
        with SessionLocal() as db:
            admin_scope(db, name)
            seat = db.query(StudentEnrollment).filter_by(school_id=school, class_id=room_id).one()
            assert seat.status == "scheduled" and not seat.is_current
            rows = db.query(AdmissionApplication).filter_by(school_id=school).all()
            assert {str(a.id): (a.status, a.enrolled_student_id) for a in rows if str(a.id) in candidates} == {
                winner: ("enrolled", seat.student_id), waiting: ("waitlisted", None)}
            assert db.query(StudentAdmissionReservation).count() == before + 1
            guardians = db.execute(text("""SELECT user_id, email FROM tutor_local_accounts
                WHERE email IN (:first, :second)"""), dict(first=candidates[winner], second=candidates[waiting])).all()
            assert [tuple(row) for row in guardians] == [(seat.scheduled_guardian_id, candidates[winner])]
            events = db.execute(text("""SELECT action, actor_id, subject_id, details->>'application'
                FROM tutor_access_log WHERE school_id=:school AND action IN ('admissions.enrolled','admissions.full')
                AND details->>'application' IN (:winner,:waiting) ORDER BY action"""),
                dict(school=school, winner=winner, waiting=waiting)).all()
            assert [tuple(row) for row in events] == [
                ("admissions.enrolled", actor, seat.student_id, winner), ("admissions.full", actor, None, waiting)]
        print("PASS restored last seat", name, "one placement, one waitlist, one guardian and number, audit matched")


async def exercise_move_races(first, reviewer, learner, guardian, ids):
    """Two distinct authorized sessions on the restored copy, with both lock orders."""
    from database.session import SessionLocal
    from routes.workspace_access import lock_admins
    from utils.school_date import school_today

    with SessionLocal() as db:
        actor, sid = admin_scope(db, "north")
        day = str(school_today(db, sid))
    with SessionLocal() as db:
        other, school = admin_scope(db, "north-reviewer")
        assert sid == school and actor != other and str(sid) == ids["north"]
    login = await reviewer.post("/api/auth/school/login", json={
        "email":"north-reviewer@example.org", "password":os.environ["BROWSER_PASSWORD"]})
    assert login.status_code == 200
    def headers(user):
        return {"X-School-ID":str(sid),"X-Tutor-Expected-Actor":str(user)}

    path = "/api/workspace/register"
    options = await first.get(path, headers=headers(actor))
    assert options.status_code == 200
    source, target = options.json()["rooms"]
    assert target["capacity"] == 2

    async def roster(room, when=day):
        result = await first.get(path + "/" + room["id"], params={"day":when}, headers=headers(actor))
        assert result.status_code == 200
        return result.json()

    before = await roster(source, "2025-02-03")
    assert len(before) == 3
    rows = await roster(source)
    assert len(rows) == 2 and len(await roster(target)) == 1
    url = path + "/" + source["id"]
    [child] = [row["id"] for row in rows if row["name"] == "Blake north"]
    for browser, account in ((learner, "learner-north"), (guardian, "parent-north")):
        signed = await browser.post("/api/auth/school/login", json={
            "email":account+"@example.org", "password":os.environ["BROWSER_PASSWORD"]})
        assert signed.status_code == 200

    async def placement(room):
        space = await learner.get("/api/schools/workspace", headers=headers(child))
        assert space.status_code == 200 and space.headers["x-tutor-user-id"] == child
        assert space.headers["cache-control"] == "private, no-store"
        workspace = space.json()
        assert workspace["role"] == "student" and workspace["school"]["id"] == str(sid)
        [key] = workspace["learner_placements"]
        assert len(key) == 64 and child not in key
        family = await guardian.get("/api/portal/family/access")
        assert family.status_code == 200 and family.json()["active"] == [child]
        assert family.json()["placements"] == [key]
        mine = await learner.get("/api/portal/me", headers=headers(child))
        assert mine.status_code == 200
        actual = mine.json()["enrollment"]
        assert (actual["student_id"], actual["id"], actual["status"], actual["class_id"]) == (
            child, room["enrollment"], "active", room["class_id"])
        assert (await learner.get("/api/portal/me", headers=headers(other))).status_code == 403
        return key

    [original] = [row for row in rows if row["id"] == child]
    old_key = await placement(dict(enrollment=original["enrollment"], class_id=source["id"]))

    async def wait_for_blocked(db, count, task):
        # Observe the actual waiter chain in this disposable database. Timing
        # alone cannot prove that a competing request reached the lock.
        async with asyncio.timeout(4):
            while True:
                if task.done():
                    raise AssertionError(f"writer returned before release: {task.result().status_code}")
                waiting = db.scalar(text("""
                    SELECT count(DISTINCT pid) FROM pg_locks
                    WHERE NOT granted AND pid<>pg_backend_pid()
                    AND locktype IN ('transactionid','tuple')
                """))
                if waiting >= count:
                    return
                await asyncio.sleep(.02)

    async def contend(winner, loser):
        async with asyncio.TaskGroup() as tasks:
            with SessionLocal() as db:
                admin_scope(db, "north")
                db.execute(text("SET LOCAL statement_timeout='6s'"))
                lock_admins(db,sid)
                one = tasks.create_task(winner())
                await wait_for_blocked(db,1,one)
                two = tasks.create_task(loser())
                await wait_for_blocked(db,2,two)
                assert not one.done()
                db.rollback()
        return one, two

    for move_first, name in ((False,"Avery north"), (True,"Blake north")):
        [row] = [r for r in rows if r["name"] == name]
        payload = dict(destination=target["id"], enrollment=row["enrollment"], expected_day=day)

        async def move():
            return await reviewer.post(url+"/move", headers=headers(other), json=payload)

        async def mark():
            return await first.post(url+"/attendance", headers=headers(actor),
                                    json={"day":day, "marks":{row["id"]:"present"}})

        winner, loser = (move,mark) if move_first else (mark,move)
        one, two = await contend(winner, loser)
        assert one.result().status_code == 200, one.result().status_code
        assert two.result().status_code == 409, two.result().status_code
        detail = two.result().json()["detail"]
        assert ("Class list changed" if move_first else "attendance was recorded") in detail
        assert (await move()).status_code == 409
        assert (await mark()).status_code == 409

    [left] = await roster(source)
    assert (left["name"],left["status"]) == ("Avery north","present")
    moved = await roster(target)
    assert sorted(r["name"] for r in moved) == ["Blake north","Casey north"]
    assert all(r["current"] and r["status"] is None for r in moved)
    [current] = [row for row in moved if row["id"] == child]
    assert await placement(dict(enrollment=current["enrollment"], class_id=target["id"])) != old_key
    print("PASS learner and guardian placement changed across actual transfer with unchanged school and role")
    after = await roster(source, "2025-02-03")
    history = lambda items: sorted((r["id"],r["enrollment"],r["status"]) for r in items)
    assert history(after) == history(before)
    with SessionLocal() as db:
        admin_scope(db,"north")
        changes = db.execute(text("""SELECT actor_id, subject_id, details FROM tutor_access_log
            WHERE school_id=:sid AND action='student.move'"""),dict(sid=sid)).all()
        assert len(changes) == 2 and {str(c.subject_id) for c in changes} == {r["id"] for r in moved}
        assert all(c.actor_id == other and c.details == {"from":source["id"],"to":target["id"]} for c in changes)
        [event] = db.execute(text("""SELECT actor_id, details FROM tutor_access_log
            WHERE school_id=:sid AND action='attendance.record' AND details->>'day'=:day"""),
            dict(sid=sid,day=day)).all()
        assert event.actor_id == actor and event.details == dict(day=day,room=source["id"],count=1)
    with SessionLocal() as db:
        admin_scope(db,"south")
        assert db.scalar(text("SELECT count(*) FROM tutor_access_log WHERE action='student.move'")) == 0
    print("PASS move and attendance contention, both lock orders, stale replays denied, seats, history and actors matched")

    # Both administrators have seen the same seat count. Only the first
    # change can be accepted. Neither losing request may add an audit row.
    assert source["capacity"] == 24
    seats = "/api/school-classes/" + source["link"] + "/capacity"
    async def resize(client, user, size):
        return await client.patch(seats, headers=headers(user), params={"capacity":size,"expected_capacity":24})

    one, two = await contend(lambda: resize(first,actor,23), lambda: resize(reviewer,other,22))
    assert (one.result().status_code, two.result().status_code) == (200,409)
    assert "capacity changed" in two.result().json()["detail"]
    updated = await reviewer.get(path, headers=headers(other))
    assert updated.status_code == 200 and updated.json()["rooms"][0]["capacity"] == 23

    assignments = "/api/academic/assignments"
    data = options.json()
    course = dict(academic_year_id=data["year"], teacher_id=data["teachers"][0]["id"],
                  subject_id=data["subjects"][0]["id"], class_id=source["id"])
    async def assign(client,user):
        return await client.post(assignments, headers=headers(user), json=course, params={"current_year_only":True})

    one, two = await contend(lambda: assign(reviewer,other), lambda: assign(first,actor))
    assert (one.result().status_code, two.result().status_code) == (201,409)
    assert "already covers" in two.result().json()["detail"]
    found = await first.get(assignments, headers=headers(actor), params=course)
    assert found.status_code == 200 and found.json() == [one.result().json()]
    with SessionLocal() as db:
        admin_scope(db,"north")
        logs = db.execute(text("""SELECT action, actor_id, details FROM tutor_access_log
            WHERE school_id=:sid AND action IN ('class.capacity','teaching.assign')"""), dict(sid=sid)).all()
        assert len(logs) == 4
        [resize_event] = [e for e in logs if e.action=="class.capacity" and e.details["before"]==24]
        assert resize_event.actor_id == actor and resize_event.details == dict(room=source["id"],before=24,after=23)
        [new] = [e for e in logs if e.action=="teaching.assign" and e.details["class_id"]==source["id"]]
        assert new.actor_id == other and new.details == dict(**course,term_id=None,is_class_teacher=False,
                                                            id=one.result().json()["id"])
    with SessionLocal() as db:
        admin_scope(db,"south")
        assert db.scalar(text("""SELECT count(*) FROM tutor_access_log
            WHERE action IN ('class.capacity','teaching.assign')""")) == 0
    print("PASS capacity and teaching contention, two stale saves denied, one event per winner")


async def exercise(stack):
    from routes import admissions, auth, boarding, rooms, register, school_intake

    api = FastAPI(openapi_url=None)
    api.router.routes.extend(r for r in auth.router.routes if r.path == "/auth/school/login")
    from routes import school_classes, academic_core, school, portal
    api.router.routes.extend(r for r in school.router.routes if r.path == "/schools/workspace")
    api.router.routes.extend(r for r in portal.router.routes if r.path in ("/portal/me", "/portal/family/access"))
    api.router.routes.extend(r for r in school_classes.router.routes
                             if r.path == "/school-classes/{school_class_id}/capacity" and "PATCH" in r.methods)
    api.router.routes.extend(r for r in academic_core.router.routes
                             if r.path == "/academic/assignments" and r.methods & {"GET","POST"})
    api.include_router(rooms.router)
    api.include_router(boarding.router)
    api.include_router(register.router)
    api.include_router(admissions.router)
    api.include_router(school_intake.router)
    app = FastAPI(openapi_url=None)
    app.mount("/api", api)

    async def client():
        return await stack.enter_async_context(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=ORIGIN,
            headers={"Origin": ORIGIN}, trust_env=False,
        ))

    baseline = {name: snapshot(name) for name in SCHOOLS}
    ids = {name: state[0] for name, state in baseline.items()}
    assert len(set(ids.values())) == 2
    rooms_by_name = {}
    clients = []
    for name in SCHOOLS:
        rows = baseline[name][1]
        assert len(rows) == 5
        [room] = [str(r.room) for r in rows.values() if r.purpose == name + " lesson"]
        rooms_by_name[name] = room
        first = await client()
        login = await first.post("/api/auth/school/login", json={
            "email": name + "@example.org", "password": os.environ["BROWSER_PASSWORD"]})
        assert login.status_code == 200
        clients.append(first)
        for _ in range(3):
            peer = await client()
            peer.cookies.update(first.cookies)
            clients.append(peer)

    samples = defaultdict(list)
    winners = {name: {} for name in SCHOOLS}

    async def send(i, kind, index):
        name = SCHOOLS[i // 4]
        sid = ids[SCHOOLS[1 - i // 4]] if kind == "denied" else ids[name]
        headers = {"X-School-ID": sid}
        start = perf_counter()
        if kind == "write":
            payload = dict(school_id=sid, room=rooms_by_name[name], purpose=f"{name} load {index} {i}",
                           revision=0, size=1, day=DAY, starts=slot(index), ends=slot(index + 1))
            response = await clients[i].put("/api/rooms/booking", headers=headers, json=payload)
        else:
            path = "/api/workspace/register" if kind == "register" else "/api/rooms?day=" + DAY
            response = await clients[i].get(path, headers=headers)
        samples[kind].append(perf_counter() - start)
        data = response.json()
        if kind == "write":
            assert response.status_code in (200, 409)
            if response.status_code == 200:
                assert data["id"] not in winners[name]
                winners[name][data["id"]] = payload
            else:
                assert data["detail"] == "Room, teacher or class already reserved."
        elif kind == "denied":
            assert response.status_code == 403 and "bookings" not in data
        elif kind == "register":
            assert response.status_code == 200
            expected = ["Grade north · A", "Grade north · B"] if name == "north" else ["Grade south · A"]
            assert [r["name"] for r in data["rooms"]] == expected
        else:
            assert response.status_code == 200
            bookings = data["bookings"]
            assert len(bookings) == 3 and bookings[0]["purpose"] == name + " lesson"
            assert all(r["id"] in baseline[name][1] and r["room"] == rooms_by_name[name] for r in bookings)
        return response.status_code

    for index in range(50):
        await asyncio.gather(*(send(i, ("calendar", "register", "denied")[(i + index) % 3], index)
                               for i in range(8)))
    report("burst", samples, 400)
    assert all(snapshot(name) == baseline[name] for name in SCHOOLS)
    print("PASS burst 400 requests across 8 clients and 2 schools")

    samples.clear()
    start = perf_counter()
    for index in range(ROUNDS):
        await asyncio.sleep(max(0, start + index * .8 - perf_counter()))
        kinds = ("write", "write", "register", "denied")
        statuses = await asyncio.gather(*(send(i, kinds[i % 4], index) for i in range(8)))
        for base in (0, 4):
            assert sorted(statuses[base:base + 2]) == [200, 409]
    elapsed = perf_counter() - start
    assert elapsed >= 60
    report("mixed", samples, 8 * ROUNDS)
    for name in SCHOOLS:
        sid, after = snapshot(name)
        before = baseline[name][1]
        assert sid == ids[name] and len(winners[name]) == ROUNDS
        assert set(after) == set(before) | set(winners[name]) and len(after) == 5 + ROUNDS
        assert all(after[key] == row for key, row in before.items())
        for key, sent in winners[name].items():
            row = after[key]
            assert str(row.room) == sent["room"] and row.purpose == sent["purpose"]
            assert str(row.day) == DAY and (row.revision, row.size) == (1, 1)
            assert [t.isoformat(timespec="minutes") for t in (row.starts, row.ends)] == [
                sent["starts"], sent["ends"]]
    print(f"PASS mixed {8 * ROUNDS} requests in {elapsed:.1f}s, {2 * ROUNDS} races, records and audit matched")
    async with asyncio.timeout(18):
        await exercise_move_races(clients[0], await client(), await client(), await client(), ids)
    await exercise_receipts(clients, ids)
    async with asyncio.timeout(20):
        await exercise_last_seat(clients, ids)


async def main():
    if (not __debug__ or os.getenv("GITHUB_ACTIONS") != "true" or not os.getenv("BROWSER_PASSWORD")
            or os.getenv("DATABASE_URL") != RUNTIME or os.getenv("TUTOR_FRONTEND_URL") != ORIGIN):
        raise RuntimeError("Requires the disposable recovery service")
    from database.session import engine
    if engine.url != make_url(RUNTIME):
        raise RuntimeError("Unexpected runtime configuration")
    async with asyncio.timeout(105), AsyncExitStack() as stack:
        await exercise(stack)


if __name__ == "__main__":
    asyncio.run(main())
