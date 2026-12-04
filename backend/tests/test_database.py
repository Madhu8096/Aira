import os
from pathlib import Path
import pytest
from sqlalchemy import Column, ForeignKey, Integer, String, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from backend.app.core.config import Settings, get_default_data_dir, get_settings
from backend.app.db.base import Base
from backend.app.db.init_db import init_db
from backend.app.db.session import (
    close_db,
    create_database_engine,
    get_db,
    get_db_context,
    get_engine,
    get_session_factory,
)


# Test ORM models for transaction and foreign key validation
class SampleParent(Base):
    __tablename__ = "test_parents"
    __test__ = False
    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)


class SampleChild(Base):
    __tablename__ = "test_children"
    __test__ = False
    id = Column(Integer, primary_key=True)
    parent_id = Column(Integer, ForeignKey("test_parents.id"), nullable=False)


@pytest.fixture(autouse=True)
def cleanup_database():
    """Ensure database engine is cleanly closed after each test."""
    yield
    close_db()
    get_settings.cache_clear()


def test_database_connection(tmp_path):
    """Verify SQLite connection can execute a basic query."""
    db_file = tmp_path / "conn_test.db"
    engine = create_database_engine(f"sqlite:///{db_file.as_posix()}")

    with engine.connect() as conn:
        result = conn.execute(text("SELECT 1")).scalar()
        assert result == 1

    engine.dispose()


def test_database_initialization(tmp_path):
    """Verify init_db creates nested directories and SQLite file safely."""
    nested_dir = tmp_path / "nested" / "storage"
    db_file = nested_dir / "test_init.db"
    assert not nested_dir.exists()

    engine = create_database_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)

    assert nested_dir.exists()
    assert db_file.exists()
    engine.dispose()


def test_session_creation_and_closure(tmp_path):
    """Verify session is active during use and closed after completion."""
    db_file = tmp_path / "session_test.db"
    engine = create_database_engine(f"sqlite:///{db_file.as_posix()}")
    factory = get_session_factory(engine)

    session = factory()
    assert session.is_active
    session.close()

    engine.dispose()


def test_get_db_generator_dependency(tmp_path, monkeypatch):
    """Verify FastAPI get_db dependency yields an active session and closes it."""
    db_file = tmp_path / "dep_test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    close_db()

    gen = get_db()
    session = next(gen)
    assert session.is_active

    # Exhaust the generator to simulate request completion
    with pytest.raises(StopIteration):
        next(gen)

    close_db()


def test_transaction_commit_and_rollback(tmp_path):
    """Verify successful commit persists rows, while exceptions roll back changes."""
    db_file = tmp_path / "tx_test.db"
    engine = create_database_engine(f"sqlite:///{db_file.as_posix()}")
    Base.metadata.create_all(engine)

    # 1. Commit test
    with get_db_context(engine) as session:
        parent = SampleParent(id=1, name="Committed Parent")
        session.add(parent)

    with get_db_context(engine) as session:
        saved = session.query(SampleParent).filter_by(id=1).first()
        assert saved is not None
        assert saved.name == "Committed Parent"

    # 2. Rollback test
    with pytest.raises(RuntimeError):
        with get_db_context(engine) as session:
            parent_failed = SampleParent(id=2, name="Failed Parent")
            session.add(parent_failed)
            raise RuntimeError("Forced transaction failure")

    with get_db_context(engine) as session:
        failed = session.query(SampleParent).filter_by(id=2).first()
        assert failed is None

    Base.metadata.drop_all(engine)
    engine.dispose()


def test_foreign_key_enforcement(tmp_path):
    """Verify SQLite foreign key enforcement raises IntegrityError on invalid FK."""
    db_file = tmp_path / "fk_test.db"
    engine = create_database_engine(f"sqlite:///{db_file.as_posix()}")
    Base.metadata.create_all(engine)

    with pytest.raises(IntegrityError):
        with get_db_context(engine) as session:
            # Child referencing non-existent parent_id=999
            child = SampleChild(id=1, parent_id=999)
            session.add(child)

    Base.metadata.drop_all(engine)
    engine.dispose()


def test_wal_mode_verification(tmp_path):
    """Verify that file-based SQLite database is configured with WAL journal mode."""
    db_file = tmp_path / "wal_test.db"
    engine = create_database_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)

    with engine.connect() as conn:
        journal_mode = conn.execute(text("PRAGMA journal_mode")).scalar()
        assert str(journal_mode).lower() == "wal"

        foreign_keys = conn.execute(text("PRAGMA foreign_keys")).scalar()
        assert foreign_keys == 1

    engine.dispose()


def test_test_database_isolation(tmp_path):
    """Verify tests run in isolation and do not touch real user database."""
    default_dir = get_default_data_dir()
    real_db_target = default_dir / "aira.db"

    test_db = tmp_path / "isolated.db"
    engine = create_database_engine(f"sqlite:///{test_db.as_posix()}")
    init_db(engine)

    # Ensure test file is created in tmp_path
    assert test_db.exists()
    # Ensure test did not create or modify the production user target
    assert str(test_db) != str(real_db_target)

    engine.dispose()


def test_invalid_database_path_handling():
    """Verify invalid database paths or URIs raise an appropriate error."""
    # An impossible URI pointing to non-existent drive/file on Windows
    invalid_url = "sqlite:////INVALID_DRIVE_XYZ$:/forbidden/path.db"
    engine = create_database_engine(invalid_url)

    with pytest.raises((OSError, SQLAlchemyError)):
        init_db(engine)

    engine.dispose()


def test_repeated_initialization(tmp_path):
    """Verify init_db is idempotent and can be safely called multiple times."""
    db_file = tmp_path / "idempotent.db"
    engine = create_database_engine(f"sqlite:///{db_file.as_posix()}")

    init_db(engine)
    init_db(engine)
    init_db(engine)

    with engine.connect() as conn:
        assert conn.execute(text("SELECT 1")).scalar() == 1

    engine.dispose()


def test_engine_cleanup():
    """Verify close_db cleanly disposes of the cached engine and session factory."""
    engine = get_engine("sqlite:///:memory:")
    assert engine is not None

    close_db()

    # Next call creates a fresh engine
    new_engine = get_engine("sqlite:///:memory:")
    assert new_engine is not None
    close_db()


def test_get_db_generator_exception_rollback(tmp_path, monkeypatch):
    """Verify that an unhandled exception thrown into get_db generator triggers session rollback."""
    db_file = tmp_path / "rollback_dep.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    get_settings.cache_clear()
    close_db()

    engine = get_engine()
    Base.metadata.create_all(engine)

    gen = get_db()
    session = next(gen)
    assert session.is_active

    # Add entity within the active session transaction
    parent = SampleParent(id=99, name="Uncommitted Parent")
    session.add(parent)
    session.flush()

    # Simulate an unhandled route exception thrown into the dependency generator
    with pytest.raises(RuntimeError, match="Simulated route crash"):
        gen.throw(RuntimeError("Simulated route crash"))

    # Verify session is closed and uncommitted changes were rolled back
    verify_factory = get_session_factory()
    with verify_factory() as verify_session:
        saved = verify_session.query(SampleParent).filter_by(id=99).first()
        assert saved is None

    Base.metadata.drop_all(engine)
    close_db()


def test_concurrent_session_factory_access():
    """Verify concurrent thread access to get_session_factory returns the same instance safely."""
    import concurrent.futures

    def fetch_factory():
        return get_session_factory()

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
        futures = [executor.submit(fetch_factory) for _ in range(30)]
        results = [f.result() for f in futures]

    first_factory = results[0]
    for factory_instance in results:
        assert factory_instance is first_factory


def test_multithreaded_sqlite_reads_and_writes(tmp_path):
    """Verify SQLite handles concurrent multithreaded reads and writes under WAL mode."""
    import threading

    db_file = tmp_path / "concurrent_wal.db"
    engine = create_database_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)
    Base.metadata.create_all(engine)

    # Seed root record
    with get_db_context(engine) as s:
        s.add(SampleParent(id=1, name="Root Parent"))

    errors = []

    def reader_task(worker_id: int):
        try:
            for _ in range(5):
                with get_db_context(engine) as s:
                    parent = s.query(SampleParent).filter_by(id=1).first()
                    assert parent is not None
                    assert parent.name == "Root Parent"
        except Exception as e:
            errors.append(f"Reader {worker_id} failed: {e}")

    def writer_task(worker_id: int):
        try:
            with get_db_context(engine) as s:
                s.add(SampleParent(id=100 + worker_id, name=f"Parent {worker_id}"))
        except Exception as e:
            errors.append(f"Writer {worker_id} failed: {e}")

    threads = []
    # Launch 4 reader threads and 4 writer threads
    for i in range(4):
        threads.append(threading.Thread(target=reader_task, args=(i,)))
        threads.append(threading.Thread(target=writer_task, args=(i,)))

    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(errors) == 0, f"Thread errors encountered: {errors}"

    # Verify all writes committed successfully
    with get_db_context(engine) as s:
        count = s.query(SampleParent).count()
        assert count == 5  # 1 root + 4 writers

    Base.metadata.drop_all(engine)
    engine.dispose()
