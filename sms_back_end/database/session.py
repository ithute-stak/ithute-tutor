from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker
from database.config.config import settings

# SQLAlchemy engine
engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,  # ensures broken connections are recycled
)

# Session local class
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# FastAPI dependency
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _apply_school(connection, school_id):
    if connection.dialect.name == "postgresql":
        connection.execute(
            text("SELECT set_config('app.tutor_school_id', :school, true)"),
            {"school": str(school_id)},
        )


@event.listens_for(SessionLocal, "after_begin")
def _restore_school(session, transaction, connection):
    # A handler can commit and refresh in the same request. Each new
    # transaction needs its own setting, including on pooled connections.
    if not transaction.nested:
        if "actor" in session.info:
            _setting(connection, "actor", session.info["actor"])
        if "school_id" in session.info:
            _apply_school(connection, session.info["school_id"])


def _setting(connection, key, value):
    if connection.dialect.name == "postgresql":
        connection.execute(text("SELECT set_config(:key, :value, true)"),
                           {"key": "app.tutor_" + key, "value": str(value)})


def bind_actor(session, user_id):
    if session.info.get("actor", user_id) != user_id:
        raise RuntimeError("Cannot change authenticated actor in a request")
    connection = session.connection()
    if connection.dialect.name == "postgresql" and "actor" not in session.info:
        privileged = connection.scalar(text(
            "SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname=current_user"))
        if privileged:
            from fastapi import HTTPException
            raise HTTPException(503, "Tutor requires a runtime database role subject to row security")
    _setting(connection, "actor", user_id)
    session.info["actor"] = user_id


def transfer_scope(session, **values):
    # A transfer grant never survives commit or rollback.
    for key, value in values.items():
        _setting(session.connection(), key, value)



def bind_school(session, school_id):
    """Bind one validated workspace for the lifetime of a request session."""
    if session.info.get("school_id", school_id) != school_id:
        raise RuntimeError("Cannot switch school within a database session")
    connection = session.connection()
    session.info["school_id"] = school_id
    _apply_school(connection, school_id)
