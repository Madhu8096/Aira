"""Automated tests for Sidecar Security Middleware and Stdio Bootstrap."""

import json
import os
import subprocess
import sys
import pytest
from fastapi.testclient import TestClient

from backend.app.core.process_security import get_actual_parent_pid
from backend.app.core.security_middleware import SidecarSecurityMiddleware, SidecarSecurityState
from backend.app.main import app


@pytest.fixture(autouse=True)
def reset_security_state(tmp_path):
    """Ensure SidecarSecurityState and DB session are clean before and after each test."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from backend.app.db.base import Base
    from backend.app.db.session import get_db

    SidecarSecurityState.clear()

    test_db = tmp_path / "test_sidecar.db"
    engine = create_engine(f"sqlite:///{test_db.as_posix()}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)

    def override_get_db():
        session = Session()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    yield
    app.dependency_overrides.clear()
    engine.dispose()
    SidecarSecurityState.clear()


def test_parent_pid_resolution():
    """Verify that get_actual_parent_pid returns a positive integer on the OS."""
    pid = get_actual_parent_pid()
    assert isinstance(pid, int)
    assert pid > 0


def test_health_check_unauthenticated_allowed():
    """Confirm /health is accessible without X-Aira-Auth-Token."""
    SidecarSecurityState.set_credentials(
        auth_token="secret_token_123",
        session_id="session_abc",
        assigned_port=54321,
        parent_pid=os.getpid(),
    )
    client = TestClient(app)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


def test_protected_route_rejects_missing_token():
    """Protected endpoints must reject requests lacking X-Aira-Auth-Token."""
    SidecarSecurityState.set_credentials(
        auth_token="secret_token_123",
        session_id="session_abc",
        assigned_port=54321,
        parent_pid=os.getpid(),
    )
    client = TestClient(app)
    response = client.get("/api/v1/conversations")
    assert response.status_code == 401
    assert "Missing authentication token" in response.json()["error"]


def test_protected_route_rejects_invalid_token():
    """Protected endpoints must reject requests with wrong X-Aira-Auth-Token."""
    SidecarSecurityState.set_credentials(
        auth_token="secret_token_123",
        session_id="session_abc",
        assigned_port=54321,
        parent_pid=os.getpid(),
    )
    client = TestClient(app)
    response = client.get(
        "/api/v1/conversations",
        headers={"X-Aira-Auth-Token": "invalid_token_xyz"},
    )
    assert response.status_code == 401
    assert "Invalid authentication token" in response.json()["error"]


def test_protected_route_accepts_valid_token():
    """Protected endpoints succeed when valid X-Aira-Auth-Token is provided."""
    SidecarSecurityState.set_credentials(
        auth_token="secret_token_123",
        session_id="session_abc",
        assigned_port=54321,
        parent_pid=os.getpid(),
    )
    client = TestClient(app)
    response = client.get(
        "/api/v1/conversations",
        headers={"X-Aira-Auth-Token": "secret_token_123"},
    )
    assert response.status_code == 200


def test_dns_rebinding_rejected():
    """Requests with forged or foreign Host headers must be rejected with 400 Bad Request."""
    SidecarSecurityState.set_credentials(
        auth_token="secret_token_123",
        session_id="session_abc",
        assigned_port=54321,
        parent_pid=os.getpid(),
    )
    client = TestClient(app)
    response = client.get(
        "/api/v1/conversations",
        headers={
            "Host": "evil-attacker.com",
            "X-Aira-Auth-Token": "secret_token_123",
        },
    )
    assert response.status_code == 400
    assert "Invalid or untrusted Host header" in response.json()["error"]


def test_sidecar_bootstrap_wrong_parent_pid_fails():
    """Launching sidecar with mismatched parent_pid must terminate immediately with exit code 106."""
    payload = {
        "protocol_version": "1.0",
        "session_id": "test_sess",
        "auth_token": "token_123",
        "parent_pid": 9999999,  # Intentionally wrong parent PID
    }
    env = os.environ.copy()
    env["AIRA_SIDECAR_MODE"] = "1"
    env["PYTHONUNBUFFERED"] = "1"

    proc = subprocess.Popen(
        [sys.executable, "-m", "backend.app.sidecar"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        text=True,
    )

    stdout, stderr = proc.communicate(input=json.dumps(payload) + "\n", timeout=10)
    assert proc.returncode == 106
    assert "Parent PID mismatch" in stderr


def test_sidecar_bootstrap_oversized_payload_fails():
    """Bootstrap payload exceeding 4096 bytes must be rejected with exit code 102."""
    oversized_data = "A" * 5000
    payload = {
        "protocol_version": "1.0",
        "session_id": oversized_data,
        "auth_token": "token_123",
        "parent_pid": os.getpid(),
    }
    env = os.environ.copy()
    env["AIRA_SIDECAR_MODE"] = "1"
    env["PYTHONUNBUFFERED"] = "1"

    proc = subprocess.Popen(
        [sys.executable, "-m", "backend.app.sidecar"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        text=True,
    )

    stdout, stderr = proc.communicate(input=json.dumps(payload) + "\n", timeout=10)
    assert proc.returncode == 102
    assert "exceeded 4096 bytes" in stderr
