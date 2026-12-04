"""Tests for the Model Discovery API endpoint (/api/v1/models)."""

from unittest.mock import AsyncMock, patch
import pytest
from fastapi.testclient import TestClient

from backend.app.core.config import Settings
from backend.app.core.security_middleware import SidecarSecurityState
from backend.app.main import app
from backend.app.services.ollama import OllamaProvider
from backend.app.services.provider import (
    BaseLLMProvider,
    GenerationChunk,
    MockLLMProvider,
    get_llm_provider,
    set_llm_provider,
)


@pytest.fixture(autouse=True)
def setup_models_test():
    """Ensure clean provider and security state for every test."""
    SidecarSecurityState.clear()
    set_llm_provider(MockLLMProvider())
    yield
    SidecarSecurityState.clear()
    set_llm_provider(MockLLMProvider())


def test_models_endpoint_authenticated_success():
    """1. Authenticated request returns HTTP 200 with model list."""
    token = "test_valid_auth_token_xyz"
    SidecarSecurityState.set_credentials(
        auth_token=token,
        session_id="test_session",
        assigned_port=8000,
        parent_pid=1234,
    )

    client = TestClient(app)
    response = client.get(
        "/api/v1/models",
        headers={"X-Aira-Auth-Token": token},
    )

    assert response.status_code == 200
    data = response.json()
    assert "models" in data
    assert "current_default" in data
    assert isinstance(data["models"], list)


def test_models_endpoint_unauthenticated_rejected():
    """2. Unauthenticated request returns HTTP 401."""
    token = "test_valid_auth_token_xyz"
    SidecarSecurityState.set_credentials(
        auth_token=token,
        session_id="test_session",
        assigned_port=8000,
        parent_pid=1234,
    )

    client = TestClient(app)
    
    # Missing token
    resp_missing = client.get("/api/v1/models")
    assert resp_missing.status_code == 401
    assert "Missing authentication token" in resp_missing.text

    # Invalid token
    resp_invalid = client.get("/api/v1/models", headers={"X-Aira-Auth-Token": "wrong_token"})
    assert resp_invalid.status_code == 401
    assert "Invalid authentication token" in resp_invalid.text


def test_models_endpoint_mock_provider():
    """4. Mock provider returns its deterministic model list."""
    custom_mock = MockLLMProvider(available_models=["mock-model-v1", "mock-model-v2", "mock-model-custom"])
    set_llm_provider(custom_mock)

    client = TestClient(app)
    with patch("backend.app.api.v1.models.get_settings") as mock_settings:
        mock_settings.return_value = Settings(LLM_PROVIDER="mock", _env_file=None)
        response = client.get("/api/v1/models")
        assert response.status_code == 200
        data = response.json()
        assert data["models"] == ["mock-model-v1", "mock-model-v2", "mock-model-custom"]
        assert data["current_default"] == "mock-model-v1"


@pytest.mark.anyio
async def test_models_endpoint_ollama_provider_installed_models():
    """3. Ollama provider returns installed model names when available."""
    ollama_mock = OllamaProvider(base_url="http://127.0.0.1:11434", default_model="qwen2.5:3b")
    # Mock list_available_models to simulate installed models without live Ollama dependency
    ollama_mock.list_available_models = AsyncMock(return_value=["qwen2.5:3b", "llama3.2:1b"])
    set_llm_provider(ollama_mock)

    client = TestClient(app)
    with patch("backend.app.api.v1.models.get_settings") as mock_settings:
        mock_settings.return_value = Settings(
            LLM_PROVIDER="ollama",
            OLLAMA_MODEL="qwen2.5:3b",
        )
        response = client.get("/api/v1/models")
        assert response.status_code == 200
        data = response.json()
        assert data["models"] == ["qwen2.5:3b", "llama3.2:1b"]
        assert data["current_default"] == "qwen2.5:3b"


@pytest.mark.anyio
async def test_models_endpoint_ollama_offline_safe():
    """5. Ollama offline returns a safe response (empty list) without crashing."""
    offline_provider = OllamaProvider(base_url="http://127.0.0.1:19999", default_model="qwen2.5:3b")
    # Mock failure / network exception
    offline_provider.list_available_models = AsyncMock(side_effect=Exception("Connection refused"))
    set_llm_provider(offline_provider)

    client = TestClient(app)
    with patch("backend.app.api.v1.models.get_settings") as mock_settings:
        mock_settings.return_value = Settings(
            LLM_PROVIDER="ollama",
            OLLAMA_MODEL="qwen2.5:3b",
        )
        response = client.get("/api/v1/models")
        assert response.status_code == 200
        data = response.json()
        assert data["models"] == []
        assert data["current_default"] == "qwen2.5:3b"


def test_models_endpoint_empty_installed_list():
    """6. Empty installed-model list is handled gracefully."""
    empty_mock = MockLLMProvider(available_models=[])
    set_llm_provider(empty_mock)

    client = TestClient(app)
    response = client.get("/api/v1/models")
    assert response.status_code == 200
    data = response.json()
    assert data["models"] == []


def test_models_endpoint_current_default_consistency():
    """7. Current default model is reported consistently even if not installed."""
    custom_mock = MockLLMProvider(available_models=["other-model:latest"])
    set_llm_provider(custom_mock)

    client = TestClient(app)
    with patch("backend.app.api.v1.models.get_settings") as mock_settings:
        mock_settings.return_value = Settings(
            LLM_PROVIDER="ollama",
            OLLAMA_MODEL="qwen2.5:3b",
        )
        response = client.get("/api/v1/models")
        assert response.status_code == 200
        data = response.json()
        assert "other-model:latest" in data["models"]
        # current_default remains configured default even if not present in models
        assert data["current_default"] == "qwen2.5:3b"


def test_models_endpoint_dependency_injection():
    """8. Existing provider dependency injection continues working."""
    class DynamicProvider(BaseLLMProvider):
        async def list_available_models(self) -> list[str]:
            return ["dynamic-model-turn"]
        async def generate_stream(self, prompt, conversation_history, model=None, temperature=0.7):
            yield GenerationChunk(delta="OK", is_final=True)

    set_llm_provider(DynamicProvider())
    client = TestClient(app)
    response = client.get("/api/v1/models")
    assert response.status_code == 200
    assert response.json()["models"] == ["dynamic-model-turn"]
