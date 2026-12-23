"""Read-only checks on the application connection after migration or restore."""
from sqlalchemy import text

from database.session import engine


def check(connection):
    connection.execute(text("SET TRANSACTION READ ONLY"))
    if not connection.scalar(text("""SELECT NOT (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb)
            FROM pg_roles WHERE rolname=current_user""")):
        raise RuntimeError("Expected the restricted application role")
    heads = connection.scalars(text("SELECT version_num FROM alembic_version")).all()
    if heads != ["tutor20270110_auto_reminders"]:
        raise RuntimeError("Unexpected migration head")
    if connection.scalar(text("""SELECT has_table_privilege('tutor_access_log','UPDATE,DELETE')
            OR has_table_privilege('alembic_version','INSERT,UPDATE,DELETE')""")):
        raise RuntimeError("Runtime can change audit history or migration state")
    missing = connection.scalars(text("""SELECT DISTINCT c.relname FROM pg_class c
        JOIN pg_attribute a ON a.attrelid=c.oid
        WHERE c.relnamespace='public'::regnamespace AND c.relkind='r'
        AND a.attname IN ('school_id','source_school_id','destination_school_id')
        AND c.relname <> 'users' AND NOT (c.relforcerowsecurity AND row_security_active(c.oid))""")).all()
    if missing:
        raise RuntimeError(f"School tables without forced active policies: {missing}")
    count = connection.scalar(text("""SELECT count(*) FROM pg_class WHERE relnamespace='public'::regnamespace
        AND relforcerowsecurity AND row_security_active(oid)"""))
    if count < 76:
        raise RuntimeError("Expected at least 76 tables with active row security")
    if connection.scalar(text("""SELECT EXISTS(SELECT FROM parent_students)
        OR EXISTS(SELECT FROM tutor_practice)
        OR EXISTS(SELECT FROM tutor_subscription_invoices)""")):
        raise RuntimeError("School records visible without a selected workspace")
    return count


if __name__ == "__main__":
    with engine.begin() as connection:
        print(f"School release checks passed on the restricted role. {check(connection)} protected tables.")
