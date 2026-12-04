"""Tests for Conversation REST API endpoints."""

from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.db.base import Base
from backend.app.db.session import get_db
from backend.app.main import app


@pytest.fixture
def client_with_db(tmp_path: Path, monkeypatch):
    """Provide TestClient with an isolated SQLite database."""
    test_db = tmp_path / "test_api.db"
    db_url = f"sqlite:///{test_db.as_posix()}"
    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)

    Session = sessionmaker(bind=engine)

    def override_get_db():
        session = Session()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)

    yield client

    app.dependency_overrides.clear()
    engine.dispose()


def test_create_and_get_conversation(client_with_db):
    """Verify creating a conversation and retrieving it by ID."""
    res = client_with_db.post("/api/v1/conversations", json={"title": "Design Discussion"})
    assert res.status_code == 201
    data = res.json()
    assert data["title"] == "Design Discussion"
    assert data["id"] is not None
    assert data["is_pinned"] is False
    assert data["is_archived"] is False
    conv_id = data["id"]

    get_res = client_with_db.get(f"/api/v1/conversations/{conv_id}")
    assert get_res.status_code == 200
    assert get_res.json()["id"] == conv_id


def test_list_conversations_pagination_and_ordering(client_with_db):
    """Verify listing conversations with pagination and ordering."""
    # Create 3 conversations
    c1 = client_with_db.post("/api/v1/conversations", json={"title": "Session 1"}).json()
    c2 = client_with_db.post("/api/v1/conversations", json={"title": "Session 2"}).json()
    c3 = client_with_db.post("/api/v1/conversations", json={"title": "Session 3"}).json()

    # Pin c2
    client_with_db.patch(f"/api/v1/conversations/{c2['id']}", json={"is_pinned": True})

    # List conversations
    res = client_with_db.get("/api/v1/conversations?limit=10")
    assert res.status_code == 200
    items = res.json()
    assert len(items) == 3
    # Pinned c2 must come first
    assert items[0]["id"] == c2["id"]


def test_update_and_soft_delete_conversation(client_with_db):
    """Verify updating metadata and soft-deleting conversation."""
    conv = client_with_db.post("/api/v1/conversations", json={"title": "To Delete"}).json()
    conv_id = conv["id"]

    # Update title
    patch_res = client_with_db.patch(f"/api/v1/conversations/{conv_id}", json={"title": "Updated Title"})
    assert patch_res.status_code == 200
    assert patch_res.json()["title"] == "Updated Title"

    # Soft delete
    del_res = client_with_db.delete(f"/api/v1/conversations/{conv_id}")
    assert del_res.status_code == 204

    # GET returns 404
    get_res = client_with_db.get(f"/api/v1/conversations/{conv_id}")
    assert get_res.status_code == 404


def test_get_nonexistent_conversation_returns_404(client_with_db):
    """Verify 404 on invalid conversation ID."""
    res = client_with_db.get("/api/v1/conversations/non_existent_id_999")
    assert res.status_code == 404
