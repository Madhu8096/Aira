"""Voice and Speech-to-Text (STT) API endpoints for Aira AI."""

import asyncio
import base64
import logging
from typing import Annotated, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field, StrictBool

from backend.app.services.inference_coordinator import (
    InferenceBusyError,
    InferenceCoordinator,
    get_inference_coordinator,
)
from backend.app.services.stt import (
    AudioDurationError,
    AudioFormatError,
    BaseSTTService,
    STTConfigError,
    STTError,
    SupportedLanguage,
    TranscriptionResult,
    get_stt_service,
)
from backend.app.services.tts import (
    HybridTTSService,
    SynthesisResult,
    TTSConfigError,
    TTSError,
    TTSTimeoutError,
    TTSValidationError,
    get_tts_service,
)

logger = logging.getLogger("aira.api.voice")

router = APIRouter(prefix="/voice", tags=["voice"])


class STTRequest(BaseModel):
    """Transcription request schema accepting base64-encoded audio payload."""
    audio_base64: str = Field(..., description="Base64-encoded PCM WAV audio bytes")
    language: SupportedLanguage = Field(default=SupportedLanguage.AUTO, description="Target language code or auto")


class STTResponse(BaseModel):
    """Transcription response payload."""
    text: str = Field(..., description="Transcribed speech text")
    language: str = Field(..., description="Detected or specified speech language")
    duration_seconds: float = Field(..., description="Audio duration in seconds")
    processing_time_ms: float = Field(..., description="Inference and processing latency in milliseconds")
    model_name: str = Field(..., description="STT model identifier used for transcription")
    confidence: float | None = Field(None, description="Language detection confidence score")


@router.post("/transcribe", response_model=STTResponse)
async def transcribe_audio(
    payload: STTRequest,
    stt_service: Annotated[BaseSTTService, Depends(get_stt_service)],
    coordinator: Annotated[InferenceCoordinator, Depends(get_inference_coordinator)],
) -> STTResponse:
    """Transcribe user-authorized voice audio payload.
    
    Accepts JSON with base64-encoded audio bytes.
    Guarantees:
    - Zero cloud uploads or third-party telemetry.
    - Temporary audio buffer is processed strictly in-memory with PyAV.
    - Strict mutual exclusion with LLM inference via InferenceCoordinator.
    - Offloads CPU-bound transcription to worker threads to keep event loop responsive.
    - Sanitized error mapping without leaking filesystem paths.
    """
    if not payload.audio_base64 or not payload.audio_base64.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Audio payload is empty (0 bytes).",
        )

    try:
        audio_bytes = base64.b64decode(payload.audio_base64)
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid base64 encoding in audio payload.",
        )

    if len(audio_bytes) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Decoded audio data is empty (0 bytes).",
        )

    try:
        async with coordinator.acquire(task_name="stt", timeout=25.0):
            result: TranscriptionResult = await asyncio.to_thread(
                stt_service.transcribe,
                audio_bytes,
                payload.language,
            )
    except InferenceBusyError as e:
        logger.warning("STT transcription delayed/rejected by coordinator: %s", e)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(e),
        )
    except AudioFormatError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except AudioDurationError as e:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail=str(e))
    except STTConfigError as e:
        logger.error("STT configuration error: %s", e)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Local speech recognition model is unavailable.",
        )
    except STTError as e:
        logger.error("STT transcription failed: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Audio transcription failed while processing audio.",
        )

    return STTResponse(
        text=result.text,
        language=result.language,
        duration_seconds=result.duration_seconds,
        processing_time_ms=result.processing_time_ms,
        model_name=result.model_name,
        confidence=result.confidence,
    )


class TTSRequest(BaseModel):
    """Synthesis request schema."""
    text: str = Field(..., description="Text content to synthesize to speech")
    language: str = Field(default="en", description="Target language code ('en', 'hi', 'te')")
    voice: Optional[str] = Field(None, description="Optional specific voice model override")


class TTSResponse(BaseModel):
    """Synthesis response containing in-memory base64 WAV payload."""
    audio_base64: str = Field(..., description="Base64-encoded WAV audio bytes")
    mime_type: str = Field(default="audio/wav", description="Audio MIME format")
    duration_seconds: float = Field(..., description="Estimated or calculated audio duration")
    processing_time_ms: float = Field(..., description="Synthesis execution latency in milliseconds")
    language: str = Field(..., description="Language used for synthesis")
    voice_name: str = Field(..., description="Voice model identifier used")
    engine: str = Field(..., description="Synthesis engine used ('piper' or 'espeak')")


@router.post("/synthesize", response_model=TTSResponse)
async def synthesize_speech(
    payload: TTSRequest,
    tts_service: Annotated[HybridTTSService, Depends(get_tts_service)],
    coordinator: Annotated[InferenceCoordinator, Depends(get_inference_coordinator)],
) -> TTSResponse:
    """Synthesize speech audio from text.
    
    Guarantees:
    - Zero cloud transmission or external telemetry.
    - Audio output is strictly generated in-memory (no temporary disk files).
    - Strict mutual exclusion with STT and LLM workloads via InferenceCoordinator.
    - Offloaded to worker thread/subprocess to protect FastAPI event loop.
    - Masked sanitized error messages without filesystem leakage.
    """
    if not payload.text or not payload.text.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Synthesis text cannot be empty.",
        )

    try:
        async with coordinator.acquire(task_name="tts", timeout=20.0):
            result: SynthesisResult = await tts_service.synthesize(
                text=payload.text,
                language=payload.language,
                timeout=30.0,
            )
    except InferenceBusyError as e:
        logger.warning("TTS synthesis delayed/rejected by coordinator: %s", e)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(e),
        )
    except TTSValidationError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except TTSConfigError as e:
        logger.error("TTS configuration error: %s", e)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Requested voice engine or model is unavailable locally.",
        )
    except TTSTimeoutError as e:
        logger.error("TTS execution timeout: %s", e)
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Speech synthesis timed out.",
        )
    except TTSError as e:
        logger.error("TTS synthesis failed: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Speech synthesis failed.",
        )

    b64_audio = base64.b64encode(result.audio_bytes).decode("ascii")

    return TTSResponse(
        audio_base64=b64_audio,
        mime_type="audio/wav",
        duration_seconds=result.duration_seconds,
        processing_time_ms=result.processing_time_ms,
        language=result.language,
        voice_name=result.voice_name,
        engine=result.engine,
    )


class WakeWordConfigUpdate(BaseModel):
    """Configuration payload for wake-word listener."""
    enabled: bool = Field(..., description="Whether wake-word listening is enabled")
    sensitivity: Optional[str] = Field(default=None, description="'low', 'balanced', or 'high'")
    is_muted: Optional[bool] = Field(default=None, description="Whether microphone wake-word listening is muted")
    chime_enabled: Optional[bool] = Field(default=None, description="Play audio confirmation chime on wake word trigger")


@router.get("/wake-word/status")
async def get_wake_word_status():
    """Retrieve current wake-word detector status and readiness without blocking event loop."""
    from backend.app.services.wake_word import get_wake_word_service

    def _status():
        service = get_wake_word_service()
        return service.get_status()

    return await asyncio.to_thread(_status)


@router.post("/wake-word/config")
async def update_wake_word_config(payload: WakeWordConfigUpdate):
    """Update wake-word sensitivity, enabled, and mute settings off the event loop."""
    from backend.app.services.wake_word import (
        SensitivityLevel,
        get_wake_word_service,
    )

    sens = None
    if payload.sensitivity:
        try:
            sens = SensitivityLevel(payload.sensitivity.lower())
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid sensitivity: {payload.sensitivity}. Expected 'low', 'balanced', or 'high'",
            )

    def _configure():
        service = get_wake_word_service()
        service.configure(
            enabled=payload.enabled,
            sensitivity=sens,
            is_muted=payload.is_muted,
            chime_enabled=payload.chime_enabled,
        )
        return service.get_status()

    return await asyncio.to_thread(_configure)


class WakeWordDetectRequest(BaseModel):
    """Audio frame payload for wake-word evaluation."""
    audio_base64: str = Field(..., description="Base64-encoded 16kHz 16-bit mono PCM audio chunk")
    reset_buffer: StrictBool = Field(default=False, description="Flush preprocessor and ring buffer after frame drop or reconnect")


class WakeWordDetectResponse(BaseModel):
    """Detection result for audio frame."""
    detected: bool
    score: float
    threshold: float
    state: str
    buffer_seconds: float


@router.post("/wake-word/detect", response_model=WakeWordDetectResponse)
async def detect_wake_word(payload: WakeWordDetectRequest):
    """Process incoming audio frame against wake-word engine off the asyncio event loop."""
    from backend.app.services.wake_word import get_wake_word_service

    if not payload.audio_base64 or not payload.audio_base64.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Audio frame is empty.",
        )

    try:
        frame_bytes = base64.b64decode(payload.audio_base64, validate=True)
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid base64 encoding in audio frame.",
        )

    if len(frame_bytes) == 0 or len(frame_bytes) % 2 != 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Audio frame must be a non-empty 16-bit PCM byte buffer (even byte length).",
        )

    def _detect():
        service = get_wake_word_service()
        triggered, score = service.process_chunk_with_score(
            frame_bytes,
            reset_buffer=payload.reset_buffer,
        )
        return WakeWordDetectResponse(
            detected=triggered,
            score=round(score, 4),
            threshold=service.get_threshold(),
            state=service.state.value,
            buffer_seconds=round(service.ring_buffer.current_seconds, 2),
        )

    return await asyncio.to_thread(_detect)


class WakeWordToggleRequest(BaseModel):
    """Payload to toggle wake-word listening or mute status."""
    enabled: Optional[bool] = None
    is_muted: Optional[bool] = None


@router.post("/wake-word/toggle")
async def toggle_wake_word(payload: WakeWordToggleRequest):
    """Quickly toggle wake-word enable or mute states off the event loop."""
    from backend.app.services.wake_word import get_wake_word_service

    def _toggle():
        service = get_wake_word_service()
        if payload.enabled is not None:
            service.configure(enabled=payload.enabled)
        if payload.is_muted is not None:
            service.set_muted(payload.is_muted)
        return service.get_status()

    return await asyncio.to_thread(_toggle)


