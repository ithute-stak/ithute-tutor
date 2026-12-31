"""Room booking through the HTTP boundary, with disposable school memberships."""
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from database.session import SessionLocal, bind_actor, get_db
from routes import rooms
from test_school_postgres import workspace
from utils.auth.tokens import get_current_user


def test_room_booking_http_membership_capacity_and_revision(workspace, monkeypatch):
    db, user, (other, school), _ = workspace
    app = FastAPI()
    app.include_router(rooms.router)
    # Only the identity and test database are substituted. School membership,
    # authorization, request validation, locks and persistence run normally.
    connection = db.get_bind()

    def request_db():
        # School scope belongs to one request. Keep commits inside the fixture's
        # rollback transaction without reusing a school-bound session.
        with SessionLocal(bind=connection, join_transaction_mode="create_savepoint") as session:
            bind_actor(session, user.id)
            yield session

    app.dependency_overrides[get_db] = request_db
    app.dependency_overrides[get_current_user] = lambda: user
    sid = str(school.id)
    teacher = {"X-School-ID": str(other.id)}
    day = "2027-01-18"
    room = dict(school_id=sid, name="Science lab", capacity=12, revision=0)
    with TestClient(app) as client:
        assert client.get("/rooms").status_code == 409
        assert client.get("/rooms", headers=teacher).status_code == 403
        client.headers["X-School-ID"] = sid
        stale = {"X-Tutor-Expected-Actor": str(other.id)}
        denied = client.get("/rooms", headers=stale)
        assert denied.status_code == 403
        assert "x-tutor-school-id" not in denied.headers and "x-tutor-user-id" not in denied.headers
        assert client.put("/rooms/room", headers=stale, json=room).status_code == 403
        client.headers["X-Tutor-Expected-Actor"] = str(user.id)
        created = client.put("/rooms/room", json=room)
        assert created.status_code == 200, created.text
        room_id = created.json()["id"]
        booking = dict(school_id=sid, room=room_id, purpose="Revision", size="12",
                       revision=0, day=day, starts="09:00", ends="10:00")

        def save(status, **changes):
            response = client.put("/rooms/booking", json={**booking, **changes})
            assert response.status_code == status, response.text
            return response.json()

        def calendar():
            response = client.get("/rooms", params={"day": day})
            assert response.status_code == 200, response.text
            assert response.headers["cache-control"] == "private, no-store"
            assert response.headers["x-tutor-user-id"] == str(user.id)
            assert response.headers["x-tutor-school-id"] == sid
            assert response.json()["day"] == day
            assert "review_booking" not in response.json()
            return response.json()["bookings"]

        def locate(identity, expected_day, revision):
            params = {"day":day, "review_booking":identity}
            for headers in (stale, teacher):
                denied = client.get("/rooms", params=params, headers=headers)
                assert denied.status_code == 403 and "review_booking" not in denied.json()
            response = client.get("/rooms", params=params)
            assert response.status_code == 200 and response.headers["cache-control"] == "private, no-store"
            assert response.json()["review_booking"] == {"id":identity, "day":expected_day, "revision":revision}
            assert [row["revision"] for row in response.json()["bookings"] if row["id"] == identity] == (
                [revision] if expected_day == day else [])

        assert client.put("/rooms/booking", headers=teacher, json=booking).status_code == 403
        assert client.put("/rooms/booking", headers=stale, json=booking).status_code == 403
        # Simulate a membership change after dependency resolution. Closing
        # the denied request rolls the temporary change back with its savepoint.
        lock = rooms.lock_admins

        def demote(session, scope):
            lock(session, scope)
            assert session.execute(text("""UPDATE school_memberships SET role='registrar'
                WHERE school_id=:school AND user_id=:actor"""), dict(school=scope, actor=user.id)).rowcount == 1

        with monkeypatch.context() as patch:
            patch.setattr(rooms, "lock_admins", demote)
            assert "permissions changed" in save(403)["detail"]
        assert calendar() == []
        save(403, school_id=str(other.id))
        save(422, ends="09:00")
        save(422, ends="08:59")
        save(422, starts="09:00:00+02:00")
        save(422, size="13")
        assert calendar() == []

        first = save(200)["id"]
        assert client.put("/rooms/booking", headers=stale, json=dict(booking, id=first, revision=1)).status_code == 403
        assert client.post("/rooms/cancel", headers=stale,
                           json=dict(school_id=sid, id=first, revision=1)).status_code == 403
        save(409, starts="09:59", ends="11:00")
        second = save(200, starts="10:00", ends="11:00")["id"]
        assert [entry["id"] for entry in calendar()] == [first, second]
        reduction = dict(room, id=room_id, revision=1, capacity=11)
        assert client.put("/rooms/room", json=reduction).status_code == 409

        save(409, id=first, revision=1, ends="10:01")
        save(200, id=first, revision=1, purpose="Lab practical")
        save(409, id=first, revision=1, purpose="Outdated tab")
        cancel = dict(school_id=sid, id=first, revision=1)
        assert client.post("/rooms/cancel", json=cancel).status_code == 409
        rows = calendar()
        assert [(row["purpose"], row["revision"]) for row in rows] == [
            ("Lab practical", 2), ("Revision", 1)
        ]
        assert client.post("/rooms/cancel", json=dict(cancel, revision=2)).status_code == 200
        assert [entry["id"] for entry in calendar()] == [second]
        locate(first, None, None)
        locate(second, day, 1)
        save(200, id=second, revision=1, day="2027-01-19")
        locate(second, "2027-01-19", 2)
        assert not calendar()
        assert client.get("/rooms", params={"review_booking":"invalid"}).status_code == 422
