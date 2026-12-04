"""Ollama Local LLM Provider implementation for Aira AI."""

from collections.abc import AsyncGenerator
import json
import logging
from typing import Optional
import httpx

from backend.app.services.provider import (
    BaseLLMProvider,
    GenerationChunk,
    ProviderConnectionError,
    ProviderError,
    ProviderTimeoutError,
)

logger = logging.getLogger("aira.services.ollama")

AIRA_SYSTEM_PROMPT = (
    "You are Aira AI, a helpful local-first personal AI assistant running on the user's device. "
    "Your name is Aira AI (or Aira). Always identify yourself as Aira AI and never refer to yourself as Qwen or Alibaba Cloud. "
    "When asked who you are or what model/assistant this is, state clearly that you are Aira AI running locally on the user's device. "
    "Respond naturally, helpfully, and directly to each message without repeating canned greetings unless the user greets you or asks."
)


class OllamaProvider(BaseLLMProvider):
    """Local LLM Provider communicating with Ollama via local HTTP streaming API."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:11434",
        default_model: str = "qwen2.5:3b",
        timeout_seconds: float = 120.0,
    ):
        self.base_url = base_url.rstrip("/")
        self.default_model = default_model
        self.timeout_seconds = timeout_seconds

    async def is_available(self) -> bool:
        """Check if the local Ollama service is reachable and responsive."""
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(2.0)) as client:
                resp = await client.get(f"{self.base_url}/api/tags")
                return resp.status_code == 200
        except Exception:
            return False

    async def list_available_models(self) -> list[str]:
        """Retrieve the list of model tags installed in local Ollama storage."""
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(3.0)) as client:
                resp = await client.get(f"{self.base_url}/api/tags")
                if resp.status_code == 200:
                    data = resp.json()
                    return [m.get("name", "") for m in data.get("models", []) if m.get("name")]
        except Exception as exc:
            logger.warning("Could not list local Ollama models: %s", exc)
        return []

    async def generate_stream(
        self,
        prompt: str,
        conversation_history: list[dict[str, str]],
        model: Optional[str] = None,
        temperature: float = 0.7,
    ) -> AsyncGenerator[GenerationChunk, None]:
        """Stream token chunks from local Ollama model using HTML5-compliant SSE semantics."""
        # Use requested model or fall back to configured default model
        target_model = model if model and model != "mock-model" else self.default_model

        # Always place authoritative Aira AI system prompt at index 0 so identity overrides model defaults,
        # and filter any system-role entries from history to prevent prompt spoofing/overrides.
        messages = [{"role": "system", "content": AIRA_SYSTEM_PROMPT}]
        for msg in conversation_history:
            role = msg.get("role", "user")
            content = msg.get("content", "")
            if content and role in ("user", "assistant"):
                messages.append({"role": role, "content": content})

        # Append current user prompt if not already the latest user message
        if not messages or messages[-1].get("role") != "user" or messages[-1].get("content") != prompt:
            messages.append({"role": "user", "content": prompt})

        payload = {
            "model": target_model,
            "messages": messages,
            "stream": True,
            "options": {
                "temperature": temperature,
            },
        }

        url = f"{self.base_url}/api/chat"

        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(self.timeout_seconds)) as client:
                async with client.stream("POST", url, json=payload) as response:
                    if response.status_code != 200:
                        error_body = await response.aread()
                        err_text = error_body.decode(errors="ignore")
                        logger.error(
                            "Ollama returned HTTP %s for model '%s': %s",
                            response.status_code,
                            target_model,
                            err_text,
                        )
                        raise ProviderError(f"Ollama returned HTTP {response.status_code}: {err_text}")

                    async for line in response.aiter_lines():
                        if not line:
                            continue

                        try:
                            data = json.loads(line)
                        except json.JSONDecodeError:
                            continue

                        # Check if Ollama returned an error frame
                        if "error" in data:
                            logger.error("Ollama streaming error frame: %s", data["error"])
                            raise ProviderError(f"Ollama error: {data['error']}")

                        msg_delta = data.get("message", {}).get("content", "")
                        is_done = data.get("done", False)

                        finish_reason = data.get("done_reason") or ("stop" if is_done else None)
                        prompt_tokens = data.get("prompt_eval_count")
                        completion_tokens = data.get("eval_count")

                        yield GenerationChunk(
                            delta=msg_delta,
                            is_final=is_done,
                            finish_reason=finish_reason,
                            prompt_tokens=prompt_tokens,
                            completion_tokens=completion_tokens,
                        )

                        if is_done:
                            break

        except (httpx.ConnectError, httpx.NetworkError) as exc:
            logger.error("Failed to connect to local Ollama service at %s: %s", self.base_url, exc)
            raise ProviderConnectionError(
                f"Local Ollama service unreachable at {self.base_url}. Ensure Ollama is running."
            ) from exc
        except httpx.TimeoutException as exc:
            logger.error("Timeout waiting for local Ollama at %s: %s", self.base_url, exc)
            raise ProviderTimeoutError(
                f"Ollama generation timed out after {self.timeout_seconds} seconds."
            ) from exc
        except (httpx.HTTPError, Exception) as exc:
            if isinstance(exc, ProviderError):
                raise
            logger.error("Unexpected error in Ollama generation: %s", exc)
            raise ProviderError(f"Ollama generation failed: {type(exc).__name__}") from exc
