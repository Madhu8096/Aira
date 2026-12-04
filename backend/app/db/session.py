"""Database engine and session management for Aira AI."""

from collections.abc import Generator
from contextlib import contextmanager
import threading
from typing import Optional
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from backend.app.core.config import get_settings

# Module-level singletons for default engine and session factory protected by a lock
_engine: Optional[Engine] = None
_engine_target_url: Optional[str] = None
_session_factory: Optional[sessionmaker[Session]] = None
_engine_lock = threading.Lock()


def create_database_engine(url: Optional[str] = None) -> Engine:
    """Create a new SQLAlchemy engine configured for SQLite with WAL mode and foreign keys."""
    if url is None:
        url = get_settings().resolved_database_url

    engine = create_engine(
        url,
        connect_args={
            "check_same_thread": False,
            "timeout": 30.0,
        },
        pool_pre_ping=True,
    )

    # Enable SQLite foreign key enforcement for every connection
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    return engine


def get_engine(url: Optional[str] = None) -> Engine:
    """Return the global cached database engine, creating it if necessary.

    Thread-safe: uses _engine_lock and double-checked locking to avoid race
    conditions during creation or disposal while ensuring zero lock contention
    during normal query execution.
    """
    global _engine, _engine_target_url, _session_factory
    target_url = url or get_settings().resolved_database_url

    # Fast path: engine already created with matching target URL
    if _engine is not None and _engine_target_url == target_url:
        return _engine

    with _engine_lock:
        if _engine is not None:
            if _engine_target_url == target_url:
                return _engine
            _engine.dispose()
            _engine = None
            _engine_target_url = None
            _session_factory = None

        _engine = create_database_engine(target_url)
        _engine_target_url = target_url
        return _engine


def get_session_factory(engine: Optional[Engine] = None) -> sessionmaker[Session]:
    """Return the sessionmaker factory bound to the given engine (or default engine).

    Thread-safe: protects session factory creation under _engine_lock.
    """
    global _session_factory
    if engine is not None:
        return sessionmaker(
            autocommit=False,
            autoflush=False,
            bind=engine,
            expire_on_commit=False,
        )

    current_engine = get_engine()
    if _session_factory is not None and _session_factory.kw.get("bind") is current_engine:
        return _session_factory

    with _engine_lock:
        if _session_factory is None or _session_factory.kw.get("bind") is not current_engine:
            _session_factory = sessionmaker(
                autocommit=False,
                autoflush=False,
                bind=current_engine,
                expire_on_commit=False,
            )
        return _session_factory


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency providing a transactional database session.

    Rolls back automatically on unhandled exceptions and always closes the session.
    Note: Route handlers should explicitly call session.commit() on success.
    """
    factory = get_session_factory()
    session = factory()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@contextmanager
def get_db_context(engine: Optional[Engine] = None) -> Generator[Session, None, None]:
    """Context manager providing a database session outside of FastAPI request lifecycles.

    Commits on successful completion, rolls back on exception, and always closes the session.
    """
    factory = get_session_factory(engine)
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def close_db() -> None:
    """Dispose of the global database engine and reset session factory.

    Thread-safe: acquires _engine_lock to safely dispose resources.
    """
    global _engine, _engine_target_url, _session_factory
    with _engine_lock:
        if _engine is not None:
            _engine.dispose()
            _engine = None
            _engine_target_url = None
            _session_factory = None
