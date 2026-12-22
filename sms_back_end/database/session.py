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
    if not transaction.nested and "school_id" in session.info:
        _apply_school(connection, session.info["school_id"])


def bind_school(session, school_id):
    """Bind one validated workspace for the lifetime of a request session."""
    if session.info.get("school_id", school_id) != school_id:
        raise RuntimeError("Cannot switch school within a database session")
    connection = session.connection()
    session.info["school_id"] = school_id
    _apply_school(connection, school_id)
