"""Rehearse logical recovery of the disposable two-school browser fixture only."""
import os
import re
import sys
import subprocess
from contextlib import closing
from time import monotonic

import psycopg2
from psycopg2 import sql

SOURCE = "tutor_browser_test"
RESTORED = "tutor_browser_restore"


def runtime_url(*, cold=False):
    port = 55433 if cold else 55432
    return f"postgresql+psycopg2://browser_runtime:runtime_ci_only@127.0.0.1:{port}/{RESTORED}"


RUNTIME = runtime_url()


def prepare_cold_cluster(source, target):
    if not re.fullmatch(r"[0-9a-f]{12}(?:[0-9a-f]{52})?", target) or target == source:
        raise RuntimeError("Requires two distinct Actions services")
    with closing(connect(SOURCE)) as original, closing(connect("postgres", cold=True)) as fresh:
        with original.cursor() as src, fresh.cursor() as dest:
            for cursor in (src, dest):
                cursor.execute("SELECT system_identifier FROM pg_control_system()")
            if src.fetchone() == dest.fetchone():
                raise RuntimeError("Expected a separate recovery cluster")
            dest.execute("""
                SELECT count(*) > 0 AND bool_and(error IS NULL AND auth_method = 'scram-sha-256')
                FROM pg_hba_file_rules
            """)
            if dest.fetchone() != (True,):
                raise RuntimeError("Recovery service must use SCRAM")
            dest.execute("""
                SELECT EXISTS (SELECT FROM pg_roles WHERE rolname = 'browser_runtime')
                    OR EXISTS (SELECT FROM pg_database WHERE NOT datistemplate AND datname <> 'postgres')
            """)
            if dest.fetchone() != (False,):
                raise RuntimeError("Expected a fresh recovery service")
    # No global role dump. Only recreate the fixture login. The archive
    # itself must restore all grants, revocations and school policies.
    with closing(connect("postgres", cold=True)) as setup:
        setup.set_session(readonly=False)
        with setup.cursor() as cursor:
            cursor.execute("""
                CREATE ROLE browser_runtime LOGIN PASSWORD 'runtime_ci_only'
                NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS
            """)
        setup.commit()
    print("PASS independent empty cluster, SCRAM and newly created restricted login")


def restore(container, *, schema_only=False, cold_container=None):
    # Use the service's own PostgreSQL tools. No host mount, backup file or artifact.
    def run(service, tool, *args, data=b""):
        return subprocess.run(
            ["docker", "exec", "-i", service, tool, "-h", "/var/run/postgresql",
             "-U", "postgres", *args],
            input=data, stdout=subprocess.PIPE, check=True, timeout=25,
        ).stdout

    started = monotonic()
    target = "tutor_browser_schema_restore" if schema_only else RESTORED
    destination = container if cold_container is None else cold_container
    run(destination, "createdb", "--template=template0", target)  # Refuse to reuse any database.
    options = ["--schema-only"] if schema_only else []
    dump = run(container, "pg_dump", "--format=custom", "--lock-wait-timeout=5s", *options, SOURCE)
    run(destination, "pg_restore", "--exit-on-error", "--single-transaction", "--dbname", target, data=dump)
    kind = "schema" if schema_only else "logical"
    print(f"PASS recovery fresh {kind} restore in {monotonic() - started:.2f}s")
    return target


def connect(database, *, cold=False):
    db = psycopg2.connect(host="127.0.0.1", port=55433 if cold else 55432, dbname=database,
                          user="postgres", password="browser_ci_only", connect_timeout=4,
                          options="-c statement_timeout=5000 -c lock_timeout=2000")
    db.set_session(readonly=True, isolation_level="REPEATABLE READ")
    return db


# PostgreSQL 16 can deparse an IN list as a varchar array cast to
# text[], then distribute the cast among its literals on re-import.
# Accept only that spelling change for simple literals in ANY expressions.
# Never remove predicates, sort values, or coerce arbitrary SQL expressions.
_VARCHAR = r"'[a-zA-Z0-9_ -]+'::character varying"
_ARRAY_CAST = re.compile(rf"ANY \(\(ARRAY\[({_VARCHAR}(?:, {_VARCHAR})*)\]\)::text\[\]\)")


def comparable(label, row):
    def normalize(value):
        if value is None:
            return None
        return _ARRAY_CAST.sub(
            lambda match: "ANY (ARRAY[" + ", ".join(
                f"({item})::text" for item in match[1].split(", ")
            ) + "])", value)

    if label == "policies":
        return (*row[:6], normalize(row[6]), normalize(row[7]))
    if label == "constraints":
        return (*row[:4], normalize(row[4]))
    return row


def policy_tree(expression):
    """Parse the catalog expression without executing SQL or querying any rows."""
    if expression is None:
        return None
    import json
    from pglast.parser import parse_sql_json

    def canonical(node):
        if isinstance(node, list):
            return [canonical(item) for item in node]
        if not isinstance(node, dict):
            return node
        # Source byte offsets vary with whitespace and redundant parentheses.
        result = {key: canonical(value) for key, value in node.items() if key != "location"}
        boolean = result.get("BoolExpr")
        if boolean and boolean["boolop"] in ("AND_EXPR", "OR_EXPR"):
            # PostgreSQL can flatten (a OR b) OR c on import. Keep operand
            # order and every predicate, including mixed AND, OR and NOT.
            operands = []
            for arg in boolean["args"]:
                nested = arg.get("BoolExpr")
                if nested and nested["boolop"] == boolean["boolop"]:
                    operands.extend(nested["args"])
                else:
                    operands.append(arg)
            boolean["args"] = operands
        return result

    return canonical(json.loads(parse_sql_json("SELECT (" + expression + ")")))


def same_policy(left, right):
    return left[:6] == right[:6] and all(
        a == b or policy_tree(a) == policy_tree(b) for a, b in zip(left[6:], right[6:]))


def check_comparator():
    source = "status = ANY ((ARRAY['under_review'::character varying, 'accepted'::character varying])::text[])"
    restored = "status = ANY (ARRAY[('under_review'::character varying)::text, ('accepted'::character varying)::text])"

    def policy(expression, role="staff", command="SELECT"):
        return comparable("policies", ("public", "terms", "scope", "PERMISSIVE", [role], command,
                                       "school_id = current_school() AND " + expression, None))

    def constraint(expression):
        return comparable("constraints", ("public", "applications", "status", True, f"CHECK ({expression})"))

    assert policy(source) == policy(restored)
    assert constraint(source) == constraint(restored)
    assert policy(source) != policy(restored, "public")
    assert policy(source) != policy(restored, command="ALL")
    for altered in (restored.replace("accepted", "rejected"), restored.replace("ANY", "ALL"),
                    restored.replace("::text", "::varchar"), restored + " OR true"):
        assert policy(source) != policy(altered)
        assert constraint(source) != constraint(altered)
    lhs = ("public", "transfers", "scope", "PERMISSIVE", ["staff"], "UPDATE", None)
    grouped = (*lhs, "((source = school OR destination = school) OR reviewer)")
    assert same_policy(grouped, (*lhs, "source = school OR destination = school OR reviewer"))
    assert not same_policy(grouped, (*lhs, "source = school OR destination = school"))
    assert not same_policy(grouped, (*lhs, "source = school OR destination = school AND reviewer"))
    assert not same_policy((*lhs, "(a OR b) AND c"), (*lhs, "a OR (b AND c)"))
    assert not same_policy((*lhs, "a AND NOT b"), (*lhs, "a AND b"))
    assert not same_policy((*lhs, "a AND b"), (*lhs, "b AND a"))
    assert not same_policy((*lhs, "a AND b"), (*lhs, None))
    print("PASS policy syntax controls preserve scope, mixed grouping, negation and order")
    print("PASS recovery comparator rejects altered grants, commands, predicates, casts and values")


def storage_layout(cursor):
    # Row equality cannot reveal a changed default, nullable column or the
    # next increment of an unused sequence. Ignore physical column numbers
    # (dropped columns leave gaps), but preserve the order of live columns.
    cursor.execute("""
        SELECT n.nspname, r.relname, a.attname, format_type(a.atttypid, a.atttypmod),
               a.attnotnull, a.attidentity, a.attgenerated, a.attcollation::regcollation::text,
               pg_get_expr(d.adbin, d.adrelid)
        FROM pg_attribute a JOIN pg_class r ON r.oid = a.attrelid
        JOIN pg_namespace n ON n.oid = r.relnamespace
        LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
        WHERE r.relkind IN ('r','p','m') AND a.attnum > 0 AND NOT a.attisdropped
          AND n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
        ORDER BY n.nspname, r.relname, a.attnum
    """)
    columns = cursor.fetchall()
    cursor.execute("""
        SELECT n.nspname, r.relname, format_type(s.seqtypid, NULL), s.seqstart,
               s.seqincrement, s.seqmin, s.seqmax, s.seqcache, s.seqcycle,
               pg_get_userbyid(r.relowner),
               has_sequence_privilege('browser_runtime', r.oid, 'USAGE'),
               has_sequence_privilege('browser_runtime', r.oid, 'SELECT'),
               has_sequence_privilege('browser_runtime', r.oid, 'UPDATE')
        FROM pg_sequence s JOIN pg_class r ON r.oid = s.seqrelid
        JOIN pg_namespace n ON n.oid = r.relnamespace
        WHERE n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
        ORDER BY n.nspname, r.relname
    """)
    sequences = cursor.fetchall()
    if not columns or not sequences:
        raise RuntimeError("Missing fixture columns or sequences")
    return columns, sequences


def verify_layout(expected, actual):
    for label, before, after in zip(("columns", "sequences"), expected, actual, strict=True):
        if before != after:
            raise RuntimeError("Restored layout differs for " + label)


def rehearse_layout_drift(target):
    # Only the empty, disposable schema restore is writable for these probes.
    if target != "tutor_browser_schema_restore":
        raise RuntimeError("Layout probes require the empty schema restore")
    with closing(connect(target)) as db, db.cursor() as cursor:
        db.set_session(readonly=False)
        cursor.execute("SELECT current_database()")
        if cursor.fetchone() != (target,):
            raise RuntimeError("Unexpected rehearsal database")
        expected = storage_layout(cursor)
        schema, name = expected[1][0][:2]
        cycle = "NO CYCLE" if expected[1][0][8] else "CYCLE"
        probes = [
            ("columns", "ALTER TABLE room_bookings ALTER COLUMN purpose SET DEFAULT 'synthetic restore probe'"),
            ("sequences", sql.SQL("ALTER SEQUENCE {} " + cycle).format(sql.Identifier(schema, name))),
        ]
        for label, statement in probes:
            try:
                cursor.execute(statement)
                verify_layout(expected, storage_layout(cursor))
            except RuntimeError as error:
                if str(error) != "Restored layout differs for " + label:
                    raise
            else:
                raise AssertionError("Missed drift in " + label)
            finally:
                db.rollback()
            verify_layout(expected, storage_layout(cursor))
            print("PASS empty restore detected and rolled back drift in", label)


def compare_definitions(src, dest):
    """Compare portable definitions, never database-local object identifiers."""
    expected = storage_layout(src)
    verify_layout(expected, storage_layout(dest))
    print("PASS recovery layout", len(expected[0]), "columns and", len(expected[1]), "sequences")
    checks = {
        "policies": """
            SELECT schemaname, tablename, policyname, permissive, roles, cmd, qual, with_check
            FROM pg_policies WHERE schemaname !~ '^pg_' AND schemaname <> 'information_schema'
            ORDER BY 1,2,3
        """,
        "table grants": """
            SELECT table_schema, table_name, grantor, grantee, privilege_type, is_grantable
            FROM information_schema.table_privileges
            WHERE table_schema !~ '^pg_' AND table_schema <> 'information_schema'
            ORDER BY 1,2,3,4,5,6
        """,
        "column grants": """
            SELECT table_schema, table_name, column_name, grantor, grantee, privilege_type, is_grantable
            FROM information_schema.column_privileges
            WHERE table_schema !~ '^pg_' AND table_schema <> 'information_schema'
            ORDER BY 1,2,3,4,5,6,7
        """,
        "constraints": """
            SELECT n.nspname, r.relname, c.conname, c.convalidated, pg_get_constraintdef(c.oid)
            FROM pg_constraint c JOIN pg_class r ON r.oid=c.conrelid
            JOIN pg_namespace n ON n.oid=r.relnamespace
            WHERE n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
            ORDER BY 1,2,3
        """,
        "indexes": """
            SELECT schemaname, tablename, indexname, indexdef
            FROM pg_indexes WHERE schemaname !~ '^pg_' AND schemaname <> 'information_schema'
            ORDER BY 1,2,3
        """,
        "triggers": """
            SELECT n.nspname, r.relname, t.tgname, t.tgenabled, pg_get_triggerdef(t.oid)
            FROM pg_trigger t JOIN pg_class r ON r.oid=t.tgrelid
            JOIN pg_namespace n ON n.oid=r.relnamespace
            WHERE NOT t.tgisinternal AND n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
            ORDER BY 1,2,3
        """,
    }
    counts = {}
    differences = []
    for label, query in checks.items():
        src.execute(query)
        dest.execute(query)
        original = src.fetchall()
        restored = dest.fetchall()
        if original != restored and label in ("policies", "constraints"):
            changed = sum(a != b for a, b in zip(original, restored))
            original = [comparable(label, row) for row in original]
            restored = [comparable(label, row) for row in restored]
            if original == restored:
                print("PASS recovery equivalent varchar array casts", label, changed)
        if label == "policies" and original != restored and len(original) == len(restored):
            pairs = [(a, b) for a, b in zip(original, restored) if a != b]
            if all(same_policy(a, b) for a, b in pairs):
                print("PASS equivalent PostgreSQL policy syntax trees", len(pairs))
                counts[label] = len(original)
                continue
        if original != restored:
            differences.append(label)
            # Report only catalog identifiers and limited definition changes.
            # Never emit table contents, login material or document data.
            print("MISMATCH", label, len(original), len(restored))
            for left, right in zip(original, restored):
                if left == right:
                    continue
                fields = [i for i, (x, y) in enumerate(zip(left, right)) if x != y]
                print("Object", left[:2], right[:2], "columns", fields)
                if label in ("policies", "constraints"):
                    for i in fields:
                        x, y = str(left[i]), str(right[i])
                        offset = next((n for n, pair in enumerate(zip(x, y)) if pair[0] != pair[1]),
                                      min(len(x), len(y)))
                        print("Definition column", i, "at", offset,
                              repr(x[max(0, offset-45):offset+240]), repr(y[max(0, offset-45):offset+240]))
                break
        if not original and label != "triggers":
            raise RuntimeError(f"No source {label} found")
        counts[label] = len(original)
    if differences:
        raise RuntimeError("Restored definitions differ for " + ", ".join(differences))
    print("PASS recovery definitions", counts)


def compare(*, cold=False):
    # The authenticated browser job has stopped writing. Compare actual rows, including
    # duplicates, without printing their values or credentials on any mismatch.
    with closing(connect(SOURCE)) as original, closing(connect(RESTORED, cold=cold)) as recovered:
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
            compare_definitions(src, dest)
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


def check_documents(db, actor, sid, foreign):
    """Exercise the download handler on restored bytes under the school role."""
    from fastapi import HTTPException
    from sqlalchemy import text
    from routes.school_intake import download
    from utils.school_context import SchoolContext

    membership = db.execute(text("""
        SELECT id FROM school_memberships WHERE user_id=:actor AND school_id=:sid
    """), {"actor": actor, "sid": sid}).scalar_one()
    context = SchoolContext(school_id=sid, user_id=actor, membership_id=membership, role="school_admin")
    assert db.scalar(text("SELECT row_security_active('application_evidence')"))
    # No tenant predicate here. A policy failure must be observable even
    # though the route also checks the school explicitly.
    files = db.execute(text("""
        SELECT e.school_id, e.application_id, e.id, e.label, a.intake->>'source' AS source
          FROM application_evidence e JOIN admission_applications a ON a.id=e.application_id
    """)).all()
    assert len(files) == 4 and all(row.school_id == sid for row in files)
    expected = {
        ("online", "Record"): b"%PDF-1.4 record.pdf",
        ("online", "Transfer letter"): b"%PDF-1.4 letter.pdf",
        ("staff", "Record"): b"%PDF-1.4 record.pdf",
        ("staff", "Transfer letter"): b"%PDF-1.4 new letter",
    }
    for row in files:
        result = download(row.application_id, row.id, db, context)
        assert result.body == expected.pop((row.source, row.label))
        assert result.headers["cache-control"] == "private, no-store"
        assert result.headers["x-content-type-options"] == "nosniff"
        assert result.headers["content-disposition"] == f'attachment; filename="document-{row.id}.pdf"'
    assert not expected
    try:
        download(foreign.application_id, foreign.id, db, context)
    except HTTPException as exc:
        assert exc.status_code == 404
    else:
        raise AssertionError("Foreign document visible after restore")


def verify_runtime(*, cold=False):
    runtime = runtime_url(cold=cold)
    os.environ["DATABASE_URL"] = runtime
    from sqlalchemy import text
    from sqlalchemy.engine import make_url
    from sqlalchemy.exc import DBAPIError
    from database.session import SessionLocal, engine
    from browser_rooms import admin_scope, check_records

    if engine.url != make_url(runtime):
        raise RuntimeError("Unexpected runtime configuration")
    check_records()
    schools = {}
    documents = {}
    for name in ("north", "south"):
        with SessionLocal() as db:
            _, sid = admin_scope(db, name)
            schools[name] = sid
            documents[name] = db.execute(text("""
                SELECT application_id, id FROM application_evidence WHERE school_id=:sid LIMIT 1
            """), {"sid": sid}).one()
            assert db.scalar(text("SELECT current_user")) == "browser_runtime"
            assert db.scalar(text("""
                SELECT rolcanlogin AND NOT (rolsuper OR rolbypassrls OR rolreplication
                    OR rolcreaterole OR rolcreatedb)
                    AND NOT EXISTS (SELECT FROM pg_auth_members WHERE member = r.oid)
                FROM pg_roles r WHERE rolname = current_user
            """)), "Unexpected runtime privileges"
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
            actor, sid = admin_scope(db, name)
            check_documents(db, actor, sid, documents[other])
            print("PASS recovered documents", name, "four exact byte fixtures, private headers, foreign 404")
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
    check_comparator()
    if sys.argv[1:] == ["--schema-only"]:
        target = restore(container, schema_only=True)
        with closing(connect(SOURCE)) as original, closing(connect(target)) as recovered:
            with original.cursor() as src, recovered.cursor() as dest:
                compare_definitions(src, dest)
        rehearse_layout_drift(target)
        sys.exit(0)
    cold = sys.argv[1:] == ["--cold"]
    if sys.argv[1:] and not cold:
        raise RuntimeError("Unexpected restore options")
    destination = None
    if cold:
        destination = os.getenv("PG_COLD_CONTAINER", "")
        prepare_cold_cluster(container, destination)
    restore(container, cold_container=destination)
    compare(cold=cold)
    verify_runtime(cold=cold)
    compare(cold=cold)  # Recheck the entire fixture after both rollback probes.
    if cold:
        print("PASS independent cluster restore with restricted two-school audits and files")
