"""Rehearse logical recovery of the disposable two-school browser fixture only."""
import os
import re
import subprocess
from contextlib import closing
from time import monotonic

import psycopg2
from psycopg2 import sql

SOURCE = "tutor_browser_test"
RESTORED = "tutor_browser_restore"
RUNTIME = f"postgresql+psycopg2://browser_runtime:runtime_ci_only@127.0.0.1:55432/{RESTORED}"


def restore(container):
    # Use the service's own PostgreSQL tools. No host mount, backup file or artifact.
    def run(tool, *args, data=b""):
        return subprocess.run(
            ["docker", "exec", "-i", container, tool, "-h", "/var/run/postgresql",
             "-U", "postgres", *args],
            input=data, stdout=subprocess.PIPE, check=True, timeout=25,
        ).stdout

    started = monotonic()
    run("createdb", "--template=template0", RESTORED)  # Refuse to reuse any database.
    dump = run("pg_dump", "--format=custom", "--lock-wait-timeout=5s", SOURCE)
    run("pg_restore", "--exit-on-error", "--single-transaction", "--dbname", RESTORED, data=dump)
    print(f"PASS recovery fresh logical restore in {monotonic() - started:.2f}s")


def connect(database):
    db = psycopg2.connect(host="127.0.0.1", port=55432, dbname=database,
                          user="postgres", password="browser_ci_only", connect_timeout=4,
                          options="-c statement_timeout=5000 -c lock_timeout=2000")
    db.set_session(readonly=True, isolation_level="REPEATABLE READ")
    return db


def compare():
    # The authenticated browser job has stopped writing. Compare actual rows, including
    # duplicates, without printing their values or credentials on any mismatch.
    with closing(connect(SOURCE)) as original, closing(connect(RESTORED)) as recovered:
        with original.cursor() as src, recovered.cursor() as dest:
            catalog = """
                SELECT n.nspname, c.relname, c.relkind, c.relrowsecurity, c.relforcerowsecurity,
                       pg_get_userbyid(c.relowner)
                FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
                  AND c.relkind IN ('r','p','S','m')
                ORDER BY 1,2
            """
            src.execute(catalog)
            dest.execute(catalog)
            relations = src.fetchall()
            if not relations or relations != dest.fetchall():
                raise RuntimeError("Relation, owner or row security mismatch")
            rows = sequences = 0
            for schema, name, kind, *_ in relations:
                if kind == "S":
                    query = "SELECT last_value, is_called FROM {}"
                    sequences += 1
                else:
                    query = 'SELECT to_jsonb(t)::text COLLATE "C" FROM {} AS t ORDER BY 1'
                statement = sql.SQL(query).format(sql.Identifier(schema, name))
                src.execute(statement)
                dest.execute(statement)
                if src.fetchall() != dest.fetchall():
                    raise RuntimeError(f"Restored data differs for {schema}.{name}")
                if kind != "S":
                    rows += src.rowcount
            print(f"PASS recovery equality across {len(relations) - sequences} tables, "
                  f"{rows} rows and {sequences} sequences")


def verify_runtime():
    os.environ["DATABASE_URL"] = RUNTIME
    from sqlalchemy import text
    from sqlalchemy.engine import make_url
    from sqlalchemy.exc import DBAPIError
    from database.session import SessionLocal, engine
    from browser_rooms import admin_scope, check_records

    if engine.url != make_url(RUNTIME):
        raise RuntimeError("Unexpected runtime configuration")
    check_records()
    schools = {}
    for name in ("north", "south"):
        with SessionLocal() as db:
            _, sid = admin_scope(db, name)
            schools[name] = sid
            assert db.scalar(text("SELECT current_user")) == "browser_runtime"
            assert db.scalar(text("SELECT row_security_active('room_bookings')"))
            assert not db.scalar(text("""
                SELECT has_table_privilege(current_user,'tutor_access_log','UPDATE,DELETE,TRUNCATE')
            """))
            # Deliberately omit school filters. Database policies must constrain the result.
            assert db.execute(text("SELECT school_id, count(*) FROM room_bookings GROUP BY 1")).all() == [(sid, 5)]
            assert db.scalars(text("SELECT DISTINCT school_id FROM tutor_access_log")).all() == [sid]
            # Exercise the restored privileges on a real synthetic audit row.
            # The savepoint isolates each denied statement from the next check.
            entry = db.execute(text("""
                SELECT id FROM tutor_access_log WHERE action='booking.save' LIMIT 1
            """)).scalar_one()
            for statement in (
                "UPDATE tutor_access_log SET action='restore.probe' WHERE id=:entry",
                "DELETE FROM tutor_access_log WHERE id=:entry",
            ):
                try:
                    with db.begin_nested():
                        db.execute(text(statement), {"entry": entry})
                        raise AssertionError("Restricted audit mutation was not denied")
                except DBAPIError as error:
                    if error.orig.pgcode != "42501":  # insufficient_privilege
                        raise
                assert db.scalar(text("SELECT action FROM tutor_access_log WHERE id=:entry"),
                                 {"entry": entry}) == "booking.save"
            print("PASS audit protection", name, "update and delete denied, event unchanged")
    assert schools["north"] != schools["south"]
    for name, other in (("north", "south"), ("south", "north")):
        with SessionLocal() as db:
            admin_scope(db, name)
            assert db.execute(text("""
                UPDATE room_bookings SET purpose='Denied' WHERE school_id=:other
            """), {"other": schools[other]}).rowcount == 0
            assert db.execute(text("""
                UPDATE room_bookings SET purpose='Restore probe' WHERE purpose=:lesson
                RETURNING school_id
            """), {"lesson": name + " lesson"}).scalar_one() == schools[name]
            db.rollback()
        print("PASS recovery", name, "isolated reads, protected audit, denied foreign write, own write rolled back")


if __name__ == "__main__":
    container = os.getenv("PG_CONTAINER", "")
    if (not __debug__ or os.getenv("GITHUB_ACTIONS") != "true"
            or not re.fullmatch(r"[0-9a-f]{12}(?:[0-9a-f]{52})?", container)):
        raise RuntimeError("Requires the Actions browser database service and assertions")
    restore(container)
    compare()
    verify_runtime()
    compare()  # Recheck the entire fixture after both rollback probes.
