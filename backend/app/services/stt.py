"""Speech-to-Text (STT) service abstraction and implementations for Aira AI.

Supports local transcription using faster-whisper (CTranslate2 int8) with in-memory
PyAV audio decoding, and provides a deterministic MockSTTService for offline testing.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
import io
import logging
import os
import threading
import time
from typing import BinaryIO, Optional, Union

import numpy as np

from backend.app.core.config import get_settings

logger = logging.getLogger("aira.services.stt")


class SupportedLanguage(str, Enum):
    """Supported transcription language options."""
    AUTO = "auto"
    ENGLISH = "en"
    HINDI = "hi"
    TELUGU = "te"


@dataclass
class TranscriptionResult:
    """Standardized result returned by STT engines."""
    text: str
    language: str
    duration_seconds: float
    processing_time_ms: float
    model_name: str
    confidence: Optional[float] = None


class STTError(Exception):
    """Base exception for Speech-to-Text failures."""
    pass


class STTConfigError(STTError):
    """Raised when the local STT model or runtime configuration is missing/invalid."""
    pass


class AudioFormatError(STTError):
    """Raised when audio data format, header, or size is invalid."""
    pass


class AudioDurationError(STTError):
    """Raised when audio length exceeds allowed limits."""
    pass


def decode_audio_in_memory(
    audio_data: bytes,
    target_sample_rate: int = 16000,
    max_size_bytes: int = 25 * 1024 * 1024,
    max_duration_seconds: float = 60.0,
) -> tuple[np.ndarray, float]:
    """Decode raw audio bytes in-memory using PyAV and resample to 16kHz mono float32.

    Guarantees:
    - Zero temporary disk files.
    - In-memory decoding of WebM, Opus, MP4, AAC, Ogg, and WAV containers.
    - Automatic validation of sample counts and duration against thermal limits.
    """
    if not audio_data or len(audio_data) == 0:
        raise AudioFormatError("Audio data payload is empty (0 bytes).")
    if len(audio_data) > max_size_bytes:
        raise AudioFormatError(
            f"Audio payload size ({len(audio_data)} bytes) exceeds maximum limit of {max_size_bytes} bytes."
        )

    try:
        import av
    except ImportError as exc:
        raise STTError("PyAV is not installed. In-memory audio decoding unavailable.") from exc

    in_buf = io.BytesIO(audio_data)
    try:
        container = av.open(in_buf, mode="r")
    except Exception as exc:
        raise AudioFormatError(f"Invalid or corrupted audio container: {exc}") from exc

    try:
        audio_streams = [s for s in container.streams if s.type == "audio"]
        if not audio_streams:
            raise AudioFormatError("No audio stream found in container.")

        audio_stream = audio_streams[0]
        resampler = av.AudioResampler(format="flt", layout="mono", rate=target_sample_rate)

        chunks: list[np.ndarray] = []
        total_samples = 0

        try:
            for frame in container.decode(audio_stream):
                for resampled in resampler.resample(frame):
                    arr = resampled.to_ndarray()[0]
                    chunks.append(arr)
                    total_samples += len(arr)
        except Exception as decode_exc:
            # Windows WebView2 MediaRecorder can occasionally stop mid-cluster leaving a trailing
            # incomplete packet after valid audio was already decoded. Preserve decoded samples if usable.
            if total_samples == 0:
                raise decode_exc
            logger.warning(
                "Ignored trailing audio packet error after decoding %d samples: %s",
                total_samples,
                decode_exc,
            )

        for resampled in resampler.resample(None):
            arr = resampled.to_ndarray()[0]
            chunks.append(arr)
            total_samples += len(arr)

        if not chunks or total_samples == 0:
            raise AudioFormatError("Decoded audio contains 0 audio samples.")

        duration = float(total_samples) / float(target_sample_rate)
        if duration > max_duration_seconds:
            raise AudioDurationError(
                f"Audio duration ({duration:.1f}s) exceeds maximum allowed limit of {max_duration_seconds:.1f}s."
            )

        audio_array = np.concatenate(chunks).astype(np.float32)
        return audio_array, duration
    except (AudioFormatError, AudioDurationError):
        raise
    except Exception as exc:
        raise AudioFormatError(f"Audio decoding failed: {exc}") from exc
    finally:
        try:
            container.close()
        except Exception:
            pass


class BaseSTTService(ABC):
    """Abstract interface for local speech-to-text engines."""

    @abstractmethod
    def transcribe(
        self,
        audio_data: Union[bytes, BinaryIO, str, np.ndarray],
        language: SupportedLanguage = SupportedLanguage.AUTO,
    ) -> TranscriptionResult:
        """Transcribe audio data into text."""
        pass

    @abstractmethod
    def is_available(self) -> bool:
        """Check if STT engine runtime and model weights are ready."""
        pass


class MockSTTService(BaseSTTService):
    """Deterministic mock STT service for unit tests and offline fallback."""

    def __init__(self, model_name: str = "mock-whisper-v1"):
        self.model_name = model_name
        self.canned_transcripts = {
            SupportedLanguage.ENGLISH: "Hello Aira, what is the weather today?",
            SupportedLanguage.HINDI: "नमस्ते ऐरा, आप कैसी हैं?",
            SupportedLanguage.TELUGU: "నమస్కారం ఐరా, మీరు ఎలా ఉన్నారు?",
            SupportedLanguage.AUTO: "Hello Aira, this is an automated transcript.",
        }

    def is_available(self) -> bool:
        return True

    def transcribe(
        self,
        audio_data: Union[bytes, BinaryIO, str, np.ndarray],
        language: SupportedLanguage = SupportedLanguage.AUTO,
    ) -> TranscriptionResult:
        t0 = time.perf_counter()

        if isinstance(audio_data, bytes) and len(audio_data) == 0:
            raise AudioFormatError("Audio data payload is empty (0 bytes).")
        if isinstance(audio_data, np.ndarray) and len(audio_data) == 0:
            raise AudioFormatError("Audio data array is empty (0 samples).")

        lang_key = language if language in self.canned_transcripts else SupportedLanguage.AUTO
        text = self.canned_transcripts[lang_key]
        elapsed_ms = (time.perf_counter() - t0) * 1000

        return TranscriptionResult(
            text=text,
            language=language.value if language != SupportedLanguage.AUTO else "en",
            duration_seconds=2.5,
            processing_time_ms=round(elapsed_ms, 2),
            model_name=self.model_name,
            confidence=0.98,
        )


class FasterWhisperSTTService(BaseSTTService):
    """Local Speech-to-Text service backed by faster-whisper (CTranslate2 int8 on CPU)."""

    MAX_FILE_SIZE_BYTES = 25 * 1024 * 1024  # 25 MB limit
    MAX_DURATION_SECONDS = 60.0  # 60s per push-to-talk turn

    def __init__(
        self,
        model_size_or_path: str = "base",
        device: str = "cpu",
        compute_type: str = "int8",
        cpu_threads: int = 4,
        num_workers: int = 1,
    ):
        self.model_size_or_path = model_size_or_path
        self.device = device
        self.compute_type = compute_type
        self.cpu_threads = cpu_threads
        self.num_workers = num_workers
        self._model = None
        self._lock = threading.Lock()
        self._resolved_model_path: Optional[str] = None

    def is_available(self) -> bool:
        try:
            import faster_whisper
            import av
            return True
        except ImportError:
            return False

    def _resolve_model_path(self) -> str:
        """Find local model directory without triggering internet downloads."""
        if self._resolved_model_path:
            return self._resolved_model_path

        # If already a valid directory
        if os.path.isdir(self.model_size_or_path):
            self._resolved_model_path = self.model_size_or_path
            return self._resolved_model_path

        candidates = []

        # 1. Custom model path from settings or env
        settings = get_settings()
        if settings.STT_MODEL_PATH and os.path.isdir(settings.STT_MODEL_PATH):
            candidates.append(settings.STT_MODEL_PATH)

        # 2. Workspace models/ directory
        workspace_path = os.path.join("models", "stt", f"faster-whisper-{self.model_size_or_path}")
        candidates.append(os.path.abspath(workspace_path))
        candidates.append(os.path.abspath(os.path.join("models", "stt", self.model_size_or_path)))

        # 3. %LOCALAPPDATA%/AiraAI/models/stt
        local_app_data = os.environ.get("LOCALAPPDATA", r"C:\Users\Dell\AppData\Local")
        candidates.append(os.path.join(local_app_data, "AiraAI", "models", "stt", f"faster-whisper-{self.model_size_or_path}"))
        candidates.append(os.path.join(local_app_data, "AiraAI", "models", "stt", self.model_size_or_path))

        for cand in candidates:
            if os.path.isdir(cand) and os.path.exists(os.path.join(cand, "model.bin")):
                logger.info("Resolved local Faster-Whisper model at: %s", cand)
                self._resolved_model_path = cand
                return cand

        raise STTConfigError(
            f"Local Faster-Whisper model '{self.model_size_or_path}' not found in local cache. "
            "Offline policy strictly prevents automatic internet downloads."
        )

    def _ensure_model_loaded(self):
        if self._model is not None:
            return

        with self._lock:
            if self._model is not None:
                return

            try:
                from faster_whisper import WhisperModel

                resolved_path = self._resolve_model_path()
                logger.info(
                    "Loading faster-whisper model from '%s' (device=%s, compute_type=%s, threads=%d, workers=%d)...",
                    resolved_path,
                    self.device,
                    self.compute_type,
                    self.cpu_threads,
                    self.num_workers,
                )
                t0 = time.perf_counter()
                self._model = WhisperModel(
                    resolved_path,
                    device=self.device,
                    compute_type=self.compute_type,
                    cpu_threads=self.cpu_threads,
                    num_workers=self.num_workers,
                    local_files_only=True,
                )
                logger.info("Whisper model loaded in %.2f seconds.", time.perf_counter() - t0)
            except STTConfigError:
                raise
            except Exception as exc:
                logger.error("Failed to load faster-whisper model: %s", exc)
                raise STTConfigError(f"Failed to initialize Whisper model: {exc}") from exc

    def transcribe(
        self,
        audio_data: Union[bytes, BinaryIO, str, np.ndarray],
        language: SupportedLanguage = SupportedLanguage.AUTO,
    ) -> TranscriptionResult:
        """Transcribe audio data using in-memory decoding and Faster-Whisper."""
        self._ensure_model_loaded()
        t0 = time.perf_counter()

        # 1. Decode audio in-memory to float32 16kHz mono array
        if isinstance(audio_data, bytes):
            audio_array, duration_seconds = decode_audio_in_memory(
                audio_data,
                target_sample_rate=16000,
                max_size_bytes=self.MAX_FILE_SIZE_BYTES,
                max_duration_seconds=self.MAX_DURATION_SECONDS,
            )
        elif isinstance(audio_data, np.ndarray):
            if len(audio_data) == 0:
                raise AudioFormatError("Audio array is empty (0 samples).")
            audio_array = audio_data.astype(np.float32)
            duration_seconds = float(len(audio_array)) / 16000.0
        elif isinstance(audio_data, str):
            if not os.path.exists(audio_data):
                raise AudioFormatError(f"Audio file '{audio_data}' not found.")
            with open(audio_data, "rb") as f:
                audio_array, duration_seconds = decode_audio_in_memory(f.read())
        else:
            # File-like BinaryIO
            raw_bytes = audio_data.read()
            audio_array, duration_seconds = decode_audio_in_memory(raw_bytes)

        # 2. Compute non-persisted amplitude telemetry before VAD/transcription
        sample_count = int(len(audio_array))
        audio_rms = float(np.sqrt(np.mean(np.square(audio_array)))) if sample_count > 0 else 0.0
        audio_peak = float(np.max(np.abs(audio_array))) if sample_count > 0 else 0.0

        # 3. Translate language parameter
        lang_param = None if language == SupportedLanguage.AUTO else language.value

        try:
            segments, info = self._model.transcribe(
                audio_array,
                language=lang_param,
                beam_size=5,
                vad_filter=True,
                vad_parameters=dict(min_silence_duration_ms=500),
            )

            segment_texts = []
            for segment in segments:
                segment_texts.append(segment.text.strip())

            full_transcript = " ".join(segment_texts).strip()
            elapsed_ms = (time.perf_counter() - t0) * 1000
            logger.info(
                "STT decoded audio stats: duration=%.3fs samples=%d rms=%.5f peak=%.5f segments=%d transcript_chars=%d elapsed_ms=%.1f",
                duration_seconds,
                sample_count,
                audio_rms,
                audio_peak,
                len(segment_texts),
                len(full_transcript),
                elapsed_ms,
            )

            return TranscriptionResult(
                text=full_transcript,
                language=info.language or (lang_param or "unknown"),
                duration_seconds=round(duration_seconds, 2),
                processing_time_ms=round(elapsed_ms, 2),
                model_name=f"faster-whisper-{self.model_size_or_path}",
                confidence=round(info.language_probability, 4) if hasattr(info, "language_probability") else None,
            )
        except Exception as exc:
            if isinstance(exc, (AudioFormatError, AudioDurationError)):
                raise
            logger.error("Transcription execution failed: %s", exc)
            raise STTError(f"Transcription failure: {exc}") from exc


# Global singleton and dependency injection provider
_active_stt_service: Optional[BaseSTTService] = None


def get_stt_service() -> BaseSTTService:
    """FastAPI dependency returning active STT engine based on configuration."""
    global _active_stt_service
    if _active_stt_service is not None:
        return _active_stt_service

    settings = get_settings()

    if settings.STT_PROVIDER == "faster-whisper":
        try:
            service = FasterWhisperSTTService(
                model_size_or_path=settings.STT_MODEL_SIZE,
                device=settings.STT_DEVICE,
                compute_type=settings.STT_COMPUTE_TYPE,
                cpu_threads=settings.STT_CPU_THREADS,
                num_workers=settings.STT_NUM_WORKERS,
            )
            if service.is_available():
                _active_stt_service = service
                return _active_stt_service
            logger.warning("Faster-Whisper dependencies not available; falling back to MockSTTService.")
        except Exception as exc:
            logger.error("Failed to initialize FasterWhisperSTTService: %s; falling back to Mock.", exc)

    _active_stt_service = MockSTTService()
    return _active_stt_service


def set_stt_service(service: BaseSTTService) -> None:
    """Override active STT service for testing or runtime initialization."""
    global _active_stt_service
    _active_stt_service = service
