"""Database session + SQLAlchemy declarative base. SQLite/PostgreSQL compatible."""
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base
from sqlalchemy.pool import StaticPool
from .config import DATABASE_URL

_is_sqlite_mem = DATABASE_URL.startswith("sqlite") and ":memory:" in DATABASE_URL
if _is_sqlite_mem:
    # In-memory SQLite needs StaticPool so every connection shares the SAME database
    # (otherwise each thread/connection gets its own empty in-memory DB).
    engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False},
                           poolclass=StaticPool, future=True)
else:
    connect_args = {}
    if DATABASE_URL.startswith("sqlite"):
        # File SQLite: allow cross-thread use and wait (up to 30s) on a busy table
        # instead of raising "database is locked" when concurrent discovery workers
        # each commit a small connector-log row at the same time.
        connect_args = {"check_same_thread": False, "timeout": 30}
    engine = create_engine(DATABASE_URL, connect_args=connect_args, pool_pre_ping=True, future=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    """FastAPI dependency: yields a DB session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db():
    """Create all tables. Equivalent to `alembic upgrade head` for the dev DB."""
    from .. import models  # noqa: F401  (ensure models are imported)
    Base.metadata.create_all(bind=engine)
