"""LLM Provider abstraction for local model runtime integration."""

import asyncio
from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator
from dataclasses import dataclass
import logging
from typing import Optional

logger = logging.getLogger("aira.services.provider")


@dataclass
class GenerationChunk:
    """A streaming token chunk emitted by an AI provider."""
    delta: str
    is_final: bool = False
    finish_reason: Optional[str] = None
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None


class ProviderError(Exception):
    """Raised when an AI provider fails or encounters a connection issue."""
    pass


class ProviderConnectionError(ProviderError):
    """Raised when the AI provider service is offline or unreachable."""
    pass


class ProviderTimeoutError(ProviderError):
    """Raised when the AI provider times out."""
    pass


class BaseLLMProvider(ABC):
    """Abstract interface for local and testing LLM runtimes."""

    async def list_available_models(self) -> list[str]:
        """Retrieve the list of model identifiers available in this provider runtime.
        
        Default implementation returns an empty list if model discovery is unsupported.
        """
        return []

    @abstractmethod
    async def generate_stream(
        self,
        prompt: str,
        conversation_history: list[dict[str, str]],
        model: Optional[str] = None,
        temperature: float = 0.7,
    ) -> AsyncGenerator[GenerationChunk, None]:
        """Stream token chunks for a given prompt and message history."""
        yield GenerationChunk(delta="")  # type: ignore[misc]


class MockLLMProvider(BaseLLMProvider):
    """Deterministic mock provider for unit tests and offline development."""

    def __init__(
        self,
        canned_responses: Optional[list[str]] = None,
        simulate_error: Optional[Exception] = None,
        chunk_delay_ms: float = 25.0,
        available_models: Optional[list[str]] = None,
    ):
        self.canned_responses = canned_responses or [
            "Hello! I am Aira, your local-first personal AI assistant."
        ]
        self.simulate_error = simulate_error
        self.chunk_delay_ms = chunk_delay_ms
        self.available_models = ["mock-model-v1", "mock-model-v2"] if available_models is None else available_models
        self._call_count = 0

    async def list_available_models(self) -> list[str]:
        """Return deterministic mock model list for tests and offline development."""
        return list(self.available_models)

    async def generate_stream(
        self,
        prompt: str,
        conversation_history: list[dict[str, str]],
        model: Optional[str] = None,
        temperature: float = 0.7,
    ) -> AsyncGenerator[GenerationChunk, None]:
        if self.simulate_error is not None:
            raise self.simulate_error

        if "long" in prompt.lower() or "cancel" in prompt.lower():
            response_text = " ".join([f"word_{i}" for i in range(1, 61)])
        else:
            response_text = self.canned_responses[self._call_count % len(self.canned_responses)]
        self._call_count += 1

        words = response_text.split(" ")
        for i, word in enumerate(words):
            if self.chunk_delay_ms > 0:
                await asyncio.sleep(self.chunk_delay_ms / 1000.0)
            chunk_str = word + (" " if i < len(words) - 1 else "")
            is_last = (i == len(words) - 1)
            yield GenerationChunk(
                delta=chunk_str,
                is_final=is_last,
                finish_reason="stop" if is_last else None,
                prompt_tokens=len(prompt.split()),
                completion_tokens=len(words) if is_last else None,
            )


# Module-level active provider singleton with setter for dependency injection/testing
_active_provider: Optional[BaseLLMProvider] = None


def get_llm_provider() -> BaseLLMProvider:
    """Dependency provider returning the currently configured LLM provider.
    
    Lazily initializes according to settings.LLM_PROVIDER:
    - "ollama": OllamaProvider connected to local Ollama service
    - "mock": MockLLMProvider for testing and offline development
    """
    global _active_provider
    if _active_provider is None:
        from backend.app.core.config import get_settings
        settings = get_settings()
        if settings.LLM_PROVIDER.lower() == "ollama":
            from backend.app.services.ollama import OllamaProvider
            _active_provider = OllamaProvider(
                base_url=settings.OLLAMA_BASE_URL,
                default_model=settings.OLLAMA_MODEL,
                timeout_seconds=settings.OLLAMA_TIMEOUT_SECONDS,
            )
        else:
            _active_provider = MockLLMProvider()
    return _active_provider


def set_llm_provider(provider: BaseLLMProvider) -> None:
    """Override active provider (used by test fixtures)."""
    global _active_provider
    _active_provider = provider
