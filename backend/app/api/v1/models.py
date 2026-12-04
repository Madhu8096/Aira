"""Models discovery API endpoint."""

import logging
from typing import Annotated
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from backend.app.core.config import Settings, get_settings
from backend.app.services.ollama import OllamaProvider
from backend.app.services.provider import BaseLLMProvider, MockLLMProvider, get_llm_provider

logger = logging.getLogger("aira.api.models")

router = APIRouter(prefix="/models", tags=["models"])


class ModelsResponse(BaseModel):
    """Response schema for installed and default model discovery."""
    models: list[str] = Field(..., description="List of installed/available model identifiers")
    current_default: str = Field(..., description="Configured default model identifier")


@router.get("", response_model=ModelsResponse)
async def list_models(
    provider: Annotated[BaseLLMProvider, Depends(get_llm_provider)],
) -> ModelsResponse:
    """Discover currently installed and default models from the active LLM provider.
    
    Safe against offline or unreachable providers: returns an empty models list if
    the provider cannot discover models, while preserving the configured current_default.
    """
    settings = get_settings()
    if isinstance(provider, OllamaProvider):
        configured_default = provider.default_model or settings.OLLAMA_MODEL
    elif settings.LLM_PROVIDER.lower() == "ollama":
        configured_default = settings.OLLAMA_MODEL
    elif isinstance(provider, MockLLMProvider) and provider.available_models:
        configured_default = provider.available_models[0]
    else:
        configured_default = "mock-model-v1"

    try:
        discovered_models = await provider.list_available_models()
    except Exception as exc:
        logger.warning("Failed to discover models from provider %s: %s", type(provider).__name__, exc)
        discovered_models = []

    return ModelsResponse(
        models=discovered_models,
        current_default=configured_default,
    )
