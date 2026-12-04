"""Unit and integration tests for STT service, in-memory PyAV decoding,
InferenceCoordinator, and Voice API (/api/v1/voice/transcribe).
"""

import asyncio
import base64
import io
import os
import wave
import av
import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.app.core.security_middleware import SidecarSecurityState
from backend.app.main import app
from backend.app.services.inference_coordinator import (
    InferenceBusyError,
    InferenceCoordinator,
    get_inference_coordinator,
)
from backend.app.services.stt import (
    AudioDurationError,
    AudioFormatError,
    BaseSTTService,
    FasterWhisperSTTService,
    MockSTTService,
    STTError,
    SupportedLanguage,
    TranscriptionResult,
    decode_audio_in_memory,
    get_stt_service,
    set_stt_service,
)


def _generate_test_wav_bytes(duration_sec: float = 1.0, sample_rate: int = 16000) -> bytes:
    """Generate in-memory valid PCM WAV audio data for testing."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav_file:
        wav_file.setnchannels(1)  # Mono
        wav_file.setsampwidth(2)  # 16-bit
        wav_file.setframerate(sample_rate)
        t = np.linspace(0, duration_sec, int(duration_sec * sample_rate), False)
        # 440 Hz tone
        sine_wave = (np.sin(2 * np.pi * 440 * t) * 16000).astype(np.int16)
        wav_file.writeframes(sine_wave.tobytes())
    return buf.getvalue()


def _generate_test_webm_opus_bytes(duration_sec: float = 1.0, sample_rate: int = 48000) -> bytes:
    """Generate in-memory valid WebM/Opus audio bytes using PyAV."""
    buf = io.BytesIO()
    with av.open(buf, mode="w", format="webm") as container:
        stream = container.add_stream("libopus", rate=sample_rate)
        stream.layout = "mono"
        t = np.linspace(0, duration_sec, int(duration_sec * sample_rate), False)
        sine = (np.sin(2 * np.pi * 440 * t) * 16000).astype(np.int16)
        frame = av.AudioFrame.from_ndarray(sine[np.newaxis, :], format="s16", layout="mono")
        frame.rate = sample_rate
        for packet in stream.encode(frame):
            container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)
    return buf.getvalue()


@pytest.fixture(autouse=True)
def setup_voice_test():
    """Ensure clean security state and active mock STT service."""
    SidecarSecurityState.clear()
    set_stt_service(MockSTTService())
    yield
    SidecarSecurityState.clear()
    set_stt_service(MockSTTService())


# 1. Mock STT Regression Tests
def test_mock_stt_service_multilingual_transcription():
    """Verify MockSTTService produces correct transcripts for English, Hindi, and Telugu."""
    service = MockSTTService()
    wav_bytes = _generate_test_wav_bytes(1.0)

    res_en = service.transcribe(wav_bytes, SupportedLanguage.ENGLISH)
    assert "Hello Aira" in res_en.text
    assert res_en.language == "en"

    res_hi = service.transcribe(wav_bytes, SupportedLanguage.HINDI)
    assert "नमस्ते ऐरा" in res_hi.text
    assert res_hi.language == "hi"

    res_te = service.transcribe(wav_bytes, SupportedLanguage.TELUGU)
    assert "నమస్కారం ఐరా" in res_te.text
    assert res_te.language == "te"


def test_mock_stt_service_empty_audio_rejected():
    """Verify empty audio bytes trigger AudioFormatError in Mock."""
    service = MockSTTService()
    with pytest.raises(AudioFormatError, match="empty"):
        service.transcribe(b"")


# 2. PyAV In-Memory Audio Decoding Tests
def test_decode_audio_in_memory_wav():
    """Verify in-memory decoding of WAV audio produces 16kHz mono float32 array."""
    wav_bytes = _generate_test_wav_bytes(1.5, 16000)
    arr, dur = decode_audio_in_memory(wav_bytes)

    assert isinstance(arr, np.ndarray)
    assert arr.dtype == np.float32
    assert 1.4 <= dur <= 1.6
    assert len(arr) == int(dur * 16000)


def test_decode_audio_in_memory_webm_opus():
    """Verify in-memory decoding of WebM/Opus audio produces 16kHz mono float32 array."""
    webm_bytes = _generate_test_webm_opus_bytes(1.0, 48000)
    arr, dur = decode_audio_in_memory(webm_bytes)

    assert isinstance(arr, np.ndarray)
    assert arr.dtype == np.float32
    assert 0.9 <= dur <= 1.1
    assert len(arr) == int(dur * 16000)


def test_decode_audio_in_memory_corrupted_data():
    """Verify malformed audio bytes raise AudioFormatError."""
    corrupted_bytes = b"NOT_A_VALID_AUDIO_CONTAINER_OR_CODEC"
    with pytest.raises(AudioFormatError, match="Invalid or corrupted"):
        decode_audio_in_memory(corrupted_bytes)


def test_decode_audio_in_memory_empty_bytes():
    """Verify empty audio bytes raise AudioFormatError."""
    with pytest.raises(AudioFormatError, match="empty"):
        decode_audio_in_memory(b"")


def test_decode_audio_in_memory_duration_limit_exceeded():
    """Verify audio exceeding maximum duration raises AudioDurationError."""
    wav_bytes = _generate_test_wav_bytes(duration_sec=3.0)
    with pytest.raises(AudioDurationError, match="exceeds maximum"):
        decode_audio_in_memory(wav_bytes, max_duration_seconds=2.0)


def test_decode_audio_in_memory_size_limit_exceeded():
    """Verify payload exceeding byte size raises AudioFormatError."""
    data = b"\x00" * 500
    with pytest.raises(AudioFormatError, match="exceeds maximum limit"):
        decode_audio_in_memory(data, max_size_bytes=100)


# 3. Real Faster-Whisper STT Service Tests
def test_faster_whisper_service_initialization_and_availability():
    """Verify FasterWhisperSTTService checks runtime dependencies correctly."""
    service = FasterWhisperSTTService(model_size_or_path="base", cpu_threads=4)
    assert service.is_available() is True
    assert service.cpu_threads == 4
    assert service.compute_type == "int8"
    assert service.device == "cpu"


def test_faster_whisper_offline_model_loading_and_transcription():
    """Verify FasterWhisperSTTService loads local base model and transcribes audio."""
    service = FasterWhisperSTTService(model_size_or_path="base", cpu_threads=4)
    wav_bytes = _generate_test_wav_bytes(duration_sec=1.0)

    res = service.transcribe(wav_bytes, language=SupportedLanguage.ENGLISH)
    assert isinstance(res, TranscriptionResult)
    assert res.duration_seconds > 0
    assert res.processing_time_ms > 0
    assert "faster-whisper-base" in res.model_name


def test_faster_whisper_offline_missing_model_no_auto_download():
    """Verify requesting a non-existent model raises STTError without attempting internet downloads."""
    service = FasterWhisperSTTService(model_size_or_path="non_existent_model_12345")
    with pytest.raises(STTError, match="not found in local cache"):
        service.transcribe(b"dummy")


# 4. Inference Coordinator Tests (Strict STT/LLM Mutual Exclusion)
@pytest.mark.anyio
async def test_inference_coordinator_mutual_exclusion():
    """Verify that STT and LLM cannot acquire inference lock concurrently."""
    coord = InferenceCoordinator(default_timeout_seconds=0.2)
    execution_order = []

    async def run_task(name: str, sleep_dur: float):
        async with coord.acquire(task_name=name):
            execution_order.append(f"{name}_start")
            await asyncio.sleep(sleep_dur)
            execution_order.append(f"{name}_end")

    # Start task 1 (llm) and task 2 (stt) concurrently
    t1 = asyncio.create_task(run_task("llm", 0.05))
    await asyncio.sleep(0.01)  # ensure t1 acquires first
    t2 = asyncio.create_task(run_task("stt", 0.05))

    await asyncio.gather(t1, t2)

    # Order must strictly be sequential: llm_start -> llm_end -> stt_start -> stt_end
    assert execution_order == ["llm_start", "llm_end", "stt_start", "stt_end"]
    assert coord.is_busy is False
    assert coord.active_task is None


@pytest.mark.anyio
async def test_inference_coordinator_timeout_raises_busy_error():
    """Verify that acquiring lock when busy beyond timeout raises InferenceBusyError."""
    coord = InferenceCoordinator(default_timeout_seconds=0.05)

    async with coord.acquire(task_name="llm"):
        assert coord.is_busy is True
        assert coord.active_task == "llm"
        with pytest.raises(InferenceBusyError, match="busy with 'llm'"):
            async with coord.acquire(task_name="stt", timeout=0.02):
                pass  # Should not reach here

    # Lock must be released after outer block
    assert coord.is_busy is False


@pytest.mark.anyio
async def test_inference_coordinator_lock_release_on_exception():
    """Verify lock is deterministically released even if task raises an exception."""
    coord = InferenceCoordinator()

    with pytest.raises(RuntimeError, match="Simulated crash"):
        async with coord.acquire(task_name="faulty_task"):
            assert coord.is_busy is True
            raise RuntimeError("Simulated crash")

    assert coord.is_busy is False
    assert coord.active_task is None


@pytest.mark.anyio
async def test_inference_coordinator_lock_release_on_cancellation():
    """Verify lock is released if task coroutine is cancelled."""
    coord = InferenceCoordinator()

    async def long_task():
        async with coord.acquire(task_name="cancellable"):
            await asyncio.sleep(10.0)

    task = asyncio.create_task(long_task())
    await asyncio.sleep(0.02)
    assert coord.is_busy is True

    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass

    assert coord.is_busy is False
    assert coord.active_task is None


# 5. Voice API Endpoint Integration Tests
def test_voice_transcribe_endpoint_authenticated_success():
    """Verify POST /api/v1/voice/transcribe succeeds with valid auth token."""
    token = "voice_auth_token_secret"
    SidecarSecurityState.set_credentials(
        auth_token=token,
        session_id="voice_session",
        assigned_port=8000,
        parent_pid=1234,
    )

    client = TestClient(app)
    wav_bytes = _generate_test_wav_bytes(1.0)
    audio_b64 = base64.b64encode(wav_bytes).decode("ascii")

    resp = client.post(
        "/api/v1/voice/transcribe",
        headers={"X-Aira-Auth-Token": token},
        json={"audio_base64": audio_b64, "language": "te"},
    )

    assert resp.status_code == 200
    res_json = resp.json()
    assert "text" in res_json
    assert res_json["language"] == "te"
    assert "నమస్కారం" in res_json["text"]
    assert res_json["duration_seconds"] > 0
    assert res_json["processing_time_ms"] >= 0


def test_voice_transcribe_endpoint_unauthenticated_rejected():
    """Verify POST /api/v1/voice/transcribe rejects missing auth token with 401 when security is active."""
    token = "voice_auth_token_secret"
    SidecarSecurityState.set_credentials(
        auth_token=token,
        session_id="voice_session",
        assigned_port=8000,
        parent_pid=1234,
    )

    client = TestClient(app)
    wav_bytes = _generate_test_wav_bytes(1.0)
    audio_b64 = base64.b64encode(wav_bytes).decode("ascii")

    resp = client.post(
        "/api/v1/voice/transcribe",
        json={"audio_base64": audio_b64, "language": "en"},
    )
    assert resp.status_code == 401


def test_voice_transcribe_empty_file_rejected():
    """Verify POST /api/v1/voice/transcribe rejects 0-byte audio payload with 400."""
    token = "voice_auth_token_secret"
    SidecarSecurityState.set_credentials(
        auth_token=token,
        session_id="voice_session",
        assigned_port=8000,
        parent_pid=1234,
    )

    client = TestClient(app)
    resp = client.post(
        "/api/v1/voice/transcribe",
        headers={"X-Aira-Auth-Token": token},
        json={"audio_base64": "", "language": "en"},
    )
    assert resp.status_code == 400


def test_stt_dependency_injection_override():
    """Verify runtime substitution of STT service via set_stt_service."""
    class CustomSTT(BaseSTTService):
        def is_available(self) -> bool:
            return True

        def transcribe(self, audio_data, language=SupportedLanguage.AUTO):
            return TranscriptionResult(
                text="Custom transcribed text",
                language="en",
                duration_seconds=1.0,
                processing_time_ms=5.0,
                model_name="custom-stt",
                confidence=1.0,
            )

    set_stt_service(CustomSTT())
    svc = get_stt_service()
    assert isinstance(svc, CustomSTT)

    res = svc.transcribe(b"test")
    assert res.text == "Custom transcribed text"
    assert res.model_name == "custom-stt"


def test_voice_transcribe_stt_config_error_returns_503():
    """Verify STTConfigError returns sanitized HTTP 503 status cleanly."""
    from backend.app.services.stt import STTConfigError

    class BrokenConfigSTT(BaseSTTService):
        def is_available(self) -> bool:
            return False

        def transcribe(self, audio_data, language=SupportedLanguage.AUTO):
            raise STTConfigError("Missing model file C:\\secret\\path")

    token = "voice_auth_token_secret"
    SidecarSecurityState.set_credentials(
        auth_token=token,
        session_id="voice_session",
        assigned_port=8000,
        parent_pid=1234,
    )
    set_stt_service(BrokenConfigSTT())
    client = TestClient(app)
    audio_b64 = base64.b64encode(_generate_test_wav_bytes(1.0)).decode("ascii")

    resp = client.post(
        "/api/v1/voice/transcribe",
        headers={"X-Aira-Auth-Token": token},
        json={"audio_base64": audio_b64, "language": "en"},
    )
    assert resp.status_code == 503
    assert resp.json()["detail"] == "Local speech recognition model is unavailable."


def test_faster_whisper_logs_decoded_audio_stats(caplog):
    """Verify FasterWhisperSTTService logs meaningful non-persisted audio stats before/after VAD."""
    import logging

    service = FasterWhisperSTTService(model_size_or_path="base", cpu_threads=4)
    wav_bytes = _generate_test_wav_bytes(duration_sec=1.0)

    with caplog.at_level(logging.INFO, logger="aira.services.stt"):
        res = service.transcribe(wav_bytes, language=SupportedLanguage.ENGLISH)

    assert res.duration_seconds > 0
    stats_records = [r for r in caplog.records if "STT decoded audio stats:" in r.message]
    assert len(stats_records) == 1
    msg = stats_records[0].message
    assert "duration=" in msg
    assert "samples=16000" in msg
    assert "rms=" in msg
    assert "peak=" in msg
    assert "segments=" in msg
