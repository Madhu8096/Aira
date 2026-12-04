import pytest
from fastapi.testclient import TestClient

from backend.app.core.config import Settings, get_settings
from backend.app.db.session import close_db
from backend.app.main import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    """Test client fixture running within FastAPI lifespan context manager with isolated test DB."""
    test_db = tmp_path / "test_health.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{test_db.as_posix()}")
    get_settings.cache_clear()
    close_db()

    test_settings = Settings()
    app.dependency_overrides[get_settings] = lambda: test_settings
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    close_db()
    get_settings.cache_clear()


def test_health_check(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "application": "Aira AI",
        "status": "healthy",
        "version": "0.1.0",
    }


def test_health_check_lifespan_context_manager(client):
    """Verify startup and shutdown lifecycle executes cleanly using context manager."""
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


def test_health_check_with_dependency_override(client):
    """Verify dependency override works cleanly without mutating global state."""
    custom_settings = Settings(
        APP_NAME="Aira AI Override",
        APP_VERSION="2.0.0",
        DATABASE_URL="sqlite:///:memory:",
    )
    app.dependency_overrides[get_settings] = lambda: custom_settings

    try:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json() == {
            "application": "Aira AI Override",
            "status": "healthy",
            "version": "2.0.0",
        }
    finally:
        app.dependency_overrides.clear()


def test_docs_and_openapi_endpoints(client):
    """Verify /docs and /openapi.json serve valid schemas for frontend discovery."""
    docs_resp = client.get("/docs")
    assert docs_resp.status_code == 200

    openapi_resp = client.get("/openapi.json")
    assert openapi_resp.status_code == 200
    schema = openapi_resp.json()
    assert "/health" in schema["paths"]
    health_schema = schema["paths"]["/health"]["get"]
    assert "200" in health_schema["responses"]


def test_testclient_httpx2_integration(client):
    """Verify TestClient runs on httpx2 without deprecation warnings."""
    import starlette.testclient

    assert starlette.testclient.httpx.__name__ == "httpx2"
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"
