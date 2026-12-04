"""Unit and integration tests for Aira AI Text-to-Speech (TTS) service and endpoints."""

import asyncio
import base64
import io
import wave
import pytest
from fastapi.testclient import TestClient

from backend.app.core.security_middleware import SidecarSecurityState
from backend.app.main import app
from backend.app.services.inference_coordinator import (
    InferenceCoordinator,
    get_inference_coordinator,
)
from backend.app.services.tts import (
    BaseTTSEngine,
    HybridTTSService,
    MockTTSEngine,
    PiperTTSEngine,
    ESpeakNGTTSEngine,
    SynthesisResult,
    TTSConfigError,
    TTSError,
    TTSTimeoutError,
    TTSValidationError,
    get_tts_service,
    normalize_text_for_speech,
)


def test_text_normalization_for_speech():
    """Verify that Markdown, code blocks, links, and symbols are sanitized."""
    raw = """### Heading 1
Here is **bold** text and *italic* text.
```python
def foo():
    pass
```
Check `inline_var` and [link](https://example.com).
- Item 1
- Item 2
> Blockquote text
"""
    clean = normalize_text_for_speech(raw)
    assert "Heading 1" in clean
    assert "bold text and italic text" in clean
    assert "```" not in clean
    assert "[code block omitted]" in clean
    assert "inline_var" in clean
    assert "https://" not in clean
    assert "[link]" in clean
    assert "\n" not in clean


def test_mock_tts_engine_output():
    """Verify MockTTSEngine produces valid WAV bytes in memory."""
    engine = MockTTSEngine()
    assert engine.is_available() is True
    result = asyncio.run(engine.synthesize("Hello world", language="en"))
    assert isinstance(result, SynthesisResult)
    assert len(result.audio_bytes) > 44  # Valid WAV header minimum
    assert result.language == "en"
    assert result.engine == "mock"

    # Verify WAV header integrity
    with wave.open(io.BytesIO(result.audio_bytes), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getframerate() == 22050


def test_hybrid_tts_language_routing():
    """Verify HybridTTSService routes languages correctly."""
    mock_piper = MockTTSEngine()
    mock_espeak = MockTTSEngine()

    service = HybridTTSService(
        piper_engine=mock_piper,
        espeak_engine=mock_espeak,
        max_text_length=500,
    )

    en_res = asyncio.run(service.synthesize("Hello world", language="en"))
    assert en_res.language == "en"

    hi_res = asyncio.run(service.synthesize("नमस्ते", language="hi"))
    assert hi_res.language == "hi"

    te_res = asyncio.run(service.synthesize("నమస్కారం", language="te"))
    assert te_res.language == "te"

    with pytest.raises(TTSValidationError, match="Unsupported language"):
        asyncio.run(service.synthesize("Bonjour", language="fr"))


def test_hybrid_tts_validation_limits():
    """Verify text length and empty text boundaries."""
    service = HybridTTSService(
        piper_engine=MockTTSEngine(),
        espeak_engine=MockTTSEngine(),
        max_text_length=50,
    )

    # Empty string check
    raised_empty = False
    try:
        asyncio.run(service.synthesize(""))
    except TTSValidationError as e:
        raised_empty = True
        assert "empty" in str(e).lower()
    assert raised_empty is True

    # Empty after normalization check
    raised_norm = False
    try:
        asyncio.run(service.synthesize("### "))
    except TTSValidationError as e:
        raised_norm = True
        assert "empty after normalization" in str(e).lower()
    assert raised_norm is True

    # Length limit check
    raised_len = False
    try:
        asyncio.run(service.synthesize("A" * 60))
    except TTSValidationError as e:
        raised_len = True
        assert "exceeds maximum allowed" in str(e).lower()
    assert raised_len is True


def test_synthesize_endpoint_success():
    """Verify POST /api/v1/voice/synthesize returns valid base64 audio response."""
    token = "voice_tts_auth_secret"
    SidecarSecurityState.set_credentials(
        auth_token=token,
        session_id="tts_session",
        assigned_port=8000,
        parent_pid=1234,
    )

    mock_engine = MockTTSEngine()
    mock_service = HybridTTSService(piper_engine=mock_engine, espeak_engine=mock_engine)
    app.dependency_overrides[get_tts_service] = lambda: mock_service

    try:
        client = TestClient(app)
        resp = client.post(
            "/api/v1/voice/synthesize",
            headers={"X-Aira-Auth-Token": token},
            json={"text": "Hello world from Aira AI", "language": "en"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "audio_base64" in data
        assert data["mime_type"] == "audio/wav"
        assert data["language"] == "en"
        assert data["duration_seconds"] > 0

        # Decode base64
        audio_bytes = base64.b64decode(data["audio_base64"])
        assert len(audio_bytes) > 44
        with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
            assert wf.getnchannels() == 1
    finally:
        app.dependency_overrides.pop(get_tts_service, None)


def test_synthesize_endpoint_unauthenticated_rejected():
    """Verify endpoint rejects requests without security token."""
    token = "voice_tts_auth_secret"
    SidecarSecurityState.set_credentials(
        auth_token=token,
        session_id="tts_session",
        assigned_port=8000,
        parent_pid=1234,
    )

    client = TestClient(app)
    resp = client.post(
        "/api/v1/voice/synthesize",
        json={"text": "Test audio", "language": "en"},
    )
    assert resp.status_code == 401


def test_synthesize_endpoint_inference_lock_serialization():
    """Verify that when coordinator is busy with LLM, TTS returns 429."""
    token = "voice_tts_auth_secret"
    SidecarSecurityState.set_credentials(
        auth_token=token,
        session_id="tts_session",
        assigned_port=8000,
        parent_pid=1234,
    )

    coordinator = get_inference_coordinator()
    mock_engine = MockTTSEngine()
    mock_service = HybridTTSService(piper_engine=mock_engine, espeak_engine=mock_engine)
    app.dependency_overrides[get_tts_service] = lambda: mock_service

    async def _run_test():
        # Simulate active LLM inference holding lock
        async with coordinator.acquire("llm", timeout=5.0):
            assert coordinator.is_busy is True
            assert coordinator.active_task == "llm"

            client = TestClient(app)
            # With timeout of 20.0s in endpoint or short wait, test concurrent acquire
            # Calling endpoint while lock is locked
            resp = client.post(
                "/api/v1/voice/synthesize",
                headers={"X-Aira-Auth-Token": token},
                json={"text": "Test speech", "language": "en"},
            )
            # When coordinator lock is busy, acquiring tts raises InferenceBusyError after timeout
            # Note: TestClient runs in same thread event loop, so wait_for inside acquire will wait or error
            return resp

    # To test non-blocking timeout cleanly:
    # Set coordinator lock directly
    asyncio.run(coordinator._lock.acquire())
    coordinator._active_task = "llm"
    try:
        client = TestClient(app)
        # Attempting post while lock is held will timeout/429
        # To avoid waiting 20s, mock coordinator.acquire to raise InferenceBusyError directly
        from backend.app.services.inference_coordinator import InferenceBusyError
        from unittest.mock import patch

        with patch.object(coordinator, "acquire", side_effect=InferenceBusyError("Inference engine is busy with 'llm'")):
            resp = client.post(
                "/api/v1/voice/synthesize",
                headers={"X-Aira-Auth-Token": token},
                json={"text": "Test speech", "language": "en"},
            )
            assert resp.status_code == 429
            assert "Inference engine is busy" in resp.json()["detail"]
    finally:
        coordinator._active_task = None
        coordinator._lock.release()
        app.dependency_overrides.pop(get_tts_service, None)


def test_hybrid_tts_hindi_fallback():
    """Verify that if Piper fails for Hindi, HybridTTSService falls back to eSpeak NG."""
    class FailingPiperEngine(BaseTTSEngine):
        def is_available(self) -> bool:
            return True

        async def synthesize(self, text: str, language: str, timeout: float = 30.0) -> SynthesisResult:
            raise TTSError("Simulated Piper Hindi failure")

    mock_espeak = MockTTSEngine()
    hybrid = HybridTTSService(piper_engine=FailingPiperEngine(), espeak_engine=mock_espeak)

    result = asyncio.run(hybrid.synthesize("नमस्ते", language="hi"))
    assert result.engine == "mock"
    assert result.language == "hi"


def test_real_local_tts_synthesis():
    """Integration test: synthesize real audio via local Piper and eSpeak NG if installed."""
    import os
    from backend.app.core.config import get_settings

    settings = get_settings()
    piper_exe = settings.TTS_PIPER_EXECUTABLE
    espeak_exe = settings.TTS_ESPEAK_EXECUTABLE

    # 1. English Piper test
    if os.path.isfile(piper_exe) and os.path.isfile(settings.TTS_ENGLISH_MODEL_PATH):
        engine = PiperTTSEngine(
            executable_path=piper_exe,
            english_model_path=settings.TTS_ENGLISH_MODEL_PATH,
            hindi_model_path=settings.TTS_HINDI_MODEL_PATH,
        )
        res_en = asyncio.run(engine.synthesize("Hello from Aira AI", language="en"))
        assert len(res_en.audio_bytes) > 44
        assert res_en.duration_seconds > 0
        assert res_en.engine == "piper"

    # 2. Hindi Piper test
    if os.path.isfile(piper_exe) and os.path.isfile(settings.TTS_HINDI_MODEL_PATH):
        engine = PiperTTSEngine(
            executable_path=piper_exe,
            english_model_path=settings.TTS_ENGLISH_MODEL_PATH,
            hindi_model_path=settings.TTS_HINDI_MODEL_PATH,
        )
        res_hi = asyncio.run(engine.synthesize("नमस्ते", language="hi"))
        assert len(res_hi.audio_bytes) > 44
        assert res_hi.duration_seconds > 0
        assert res_hi.engine == "piper"

    # 3. Telugu eSpeak NG test
    if os.path.isfile(espeak_exe) and settings.TTS_ESPEAK_PATH and os.path.isdir(settings.TTS_ESPEAK_PATH):
        engine = ESpeakNGTTSEngine(
            executable_path=espeak_exe,
            espeak_data_path=settings.TTS_ESPEAK_PATH,
        )
        res_te = asyncio.run(engine.synthesize("నమస్కారం", language="te"))
        assert len(res_te.audio_bytes) > 44
        assert res_te.duration_seconds > 0
        assert res_te.engine == "espeak"

