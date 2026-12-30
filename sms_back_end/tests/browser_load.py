"""Bounded in-process HTTP load against the disposable restored browser database."""
import asyncio
import math
import os
from collections import defaultdict
from contextlib import AsyncExitStack
from time import perf_counter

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
        assert len(log) == len(records) == len(set(log))
        assert set(log) == {(actor, str(row.id)) for row in records}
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


async def exercise(stack):
    from routes import auth, rooms, register

    api = FastAPI(openapi_url=None)
    api.router.routes.extend(r for r in auth.router.routes if r.path == "/auth/school/login")
    api.include_router(rooms.router)
    api.include_router(register.router)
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
            assert [r["name"] for r in data["rooms"]] == [f"Grade {name} · A"]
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
