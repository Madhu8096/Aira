"""Tests for Alembic migrations using isolated temporary databases."""

from pathlib import Path
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text


def test_alembic_upgrade_downgrade_lifecycle(tmp_path: Path):
    """Verify fresh SQLite database upgrade to head, verify tables/indexes, and downgrade to base."""
    test_db = tmp_path / "migration_test.db"
    db_url = f"sqlite:///{test_db.as_posix()}"

    # Configure Alembic pointing to temporary database
    ini_path = Path(__file__).resolve().parent.parent / "alembic.ini"
    alembic_cfg = Config(str(ini_path))
    alembic_cfg.set_main_option("sqlalchemy.url", db_url)
    alembic_cfg.set_main_option("script_location", str(ini_path.parent / "alembic"))

    # 1. Upgrade from empty to head
    command.upgrade(alembic_cfg, "head")

    # 2. Inspect created tables
    engine = create_engine(db_url)
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())

    expected_tables = {
        "alembic_version",
        "assistant_profiles",
        "conversations",
        "messages",
        "attachments",
        "memories",
        "tasks",
        "tool_executions",
        "settings",
    }
    assert expected_tables.issubset(tables)

    # 3. Verify indexes on messages
    msg_indexes = {idx["name"] for idx in inspector.get_indexes("messages")}
    assert "idx_messages_conversation_created" in msg_indexes
    assert "idx_messages_client_message_id" in msg_indexes

    # 4. Verify foreign key enforcement and CASCADE on created schema
    with engine.connect() as conn:
        conn.execute(text("PRAGMA foreign_keys=ON"))
        # Insert profile
        conn.execute(text(
            "INSERT INTO assistant_profiles (id, name, system_prompt, default_model, created_at, updated_at) "
            "VALUES ('prof_1', 'Aira', 'Prompt', 'llama3', '2026-11-28 00:00:00', '2026-11-28 00:00:00')"
        ))
        # Insert conversation
        conn.execute(text(
            "INSERT INTO conversations (id, profile_id, title, created_at, updated_at) "
            "VALUES ('conv_1', 'prof_1', 'Conv', '2026-11-28 00:00:00', '2026-11-28 00:00:00')"
        ))
        # Insert message
        conn.execute(text(
            "INSERT INTO messages (id, conversation_id, role, content, created_at, updated_at) "
            "VALUES ('msg_1', 'conv_1', 'user', 'Hi', '2026-11-28 00:00:00', '2026-11-28 00:00:00')"
        ))
        conn.commit()

        # Delete conversation and ensure message cascaded
        conn.execute(text("DELETE FROM conversations WHERE id = 'conv_1'"))
        conn.commit()
        remaining_msgs = conn.execute(text("SELECT count(*) FROM messages WHERE id = 'msg_1'")).scalar()
        assert remaining_msgs == 0

    engine.dispose()

    # 5. Downgrade to base
    command.downgrade(alembic_cfg, "base")

    # Inspect tables again; all domain tables should be dropped
    engine2 = create_engine(db_url)
    inspector2 = inspect(engine2)
    tables_after = set(inspector2.get_table_names())
    assert "conversations" not in tables_after
    assert "messages" not in tables_after
    engine2.dispose()

    # 6. Re-upgrade to head succeeds
    command.upgrade(alembic_cfg, "head")
    engine3 = create_engine(db_url)
    inspector3 = inspect(engine3)
    assert "conversations" in set(inspector3.get_table_names())
    engine3.dispose()
