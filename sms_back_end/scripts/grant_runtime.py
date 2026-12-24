"""Grant existing application role access after running migrations as owner."""
import os

from sqlalchemy import text

from database.session import engine


if __name__ == "__main__":
    name = os.environ["TUTOR_RUNTIME_ROLE"]
    role = engine.dialect.identifier_preparer.quote_identifier(name)
    with engine.begin() as conn:
        allowed = conn.scalar(text("""SELECT rolcanlogin AND NOT rolsuper AND NOT rolbypassrls
            AND NOT rolcreaterole AND NOT rolcreatedb AND rolname <> current_user
            FROM pg_roles WHERE rolname=:name"""), {"name": name})
        if not allowed:
            raise RuntimeError("Use a separate restricted Tutor login for runtime")
        conn.exec_driver_sql(f"GRANT USAGE ON SCHEMA public TO {role}")
        conn.exec_driver_sql(f"GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO {role}")
        conn.exec_driver_sql(f"GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA public TO {role}")
        conn.exec_driver_sql(f"REVOKE UPDATE,DELETE ON tutor_access_log FROM {role}")
        conn.exec_driver_sql(f"REVOKE UPDATE,DELETE ON fee_actions,fee_drafts FROM {role}")
        conn.exec_driver_sql(f"REVOKE INSERT,UPDATE,DELETE ON alembic_version FROM {role}")
