"""Text-to-Speech (TTS) service module for Aira AI.

Provides local-only, in-memory speech synthesis for:
- English (Piper neural VITS: en_US-libritts_r-medium)
- Hindi (Piper neural VITS: hi_IN-rohan-medium)
- Telugu (eSpeak NG: te baseline)

Guarantees:
- Zero cloud transmission or external telemetry.
- Audio synthesis stays strictly in volatile memory (stdout pipe to PCM/WAV buffer).
- No temporary .wav files written to disk, repository, or OneDrive.
- Child process lifecycle termination on cancellation or timeout.
- Clean text normalization for natural speech.
"""

import asyncio
from abc import ABC, abstractmethod
import io
import logging
import os
import re
import subprocess
import time
from typing import Optional
import wave

from pydantic import BaseModel, Field

logger = logging.getLogger("aira.services.tts")


class TTSError(Exception):
    """Base exception for Text-to-Speech service errors."""
    pass


class TTSConfigError(TTSError):
    """Raised when engine binary or voice model is missing/misconfigured."""
    pass


class TTSTimeoutError(TTSError):
    """Raised when synthesis execution times out."""
    pass


class TTSValidationError(TTSError):
    """Raised when input text fails validation constraints."""
    pass


class SynthesisResult(BaseModel):
    """In-memory speech synthesis result."""
    audio_bytes: bytes = Field(..., description="Raw WAV audio bytes")
    sample_rate: int = Field(default=22050, description="Audio sample rate in Hz")
    duration_seconds: float = Field(..., description="Estimated or calculated audio duration")
    processing_time_ms: float = Field(..., description="Synthesis execution latency in milliseconds")
    language: str = Field(..., description="Language code used for synthesis")
    voice_name: str = Field(..., description="Voice model or identifier used")
    engine: str = Field(..., description="Engine name ('piper' or 'espeak')")


def normalize_text_for_speech(text: str, language: str = "en") -> str:
    """Normalize input text for natural speech synthesis.
    
    Strips markdown formatting, code fences, URLs, and excessive whitespace.
    Preserves original sentences and punctuation.
    """
    if not text:
        return ""

    # Remove markdown code blocks (```...```)
    cleaned = re.sub(r"```[\s\S]*?```", " [code block omitted] ", text)
    # Remove inline code (`...`)
    cleaned = re.sub(r"`([^`]+)`", r"\1", cleaned)
    # Remove URLs
    cleaned = re.sub(r"https?://\S+|www\.\S+", " [link] ", cleaned)
    # Remove markdown headers, bold, italics, strikethrough, blockquotes
    cleaned = re.sub(r"^#{1,6}\s+", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"\*\*([^*]+)\*\*", r"\1", cleaned)
    cleaned = re.sub(r"\*([^*]+)\*", r"\1", cleaned)
    cleaned = re.sub(r"~~([^~]+)~~", r"\1", cleaned)
    cleaned = re.sub(r"^>\s+", "", cleaned, flags=re.MULTILINE)
    # Remove markdown list markers (- , * , 1. )
    cleaned = re.sub(r"^\s*[-*+]\s+", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"^\s*\d+\.\s+", "", cleaned, flags=re.MULTILINE)
    # Replace multiple newlines or tabs with a single space
    cleaned = re.sub(r"[\r\n\t]+", " ", cleaned)
    # Normalize multiple spaces
    cleaned = re.sub(r"\s{2,}", " ", cleaned)

    return cleaned.strip()


def pcm_to_wav(pcm_bytes: bytes, sample_rate: int = 22050, channels: int = 1, sample_width: int = 2) -> bytes:
    """Pack raw 16-bit PCM bytes into in-memory WAV container."""
    wav_io = io.BytesIO()
    with wave.open(wav_io, "wb") as wav_file:
        wav_file.setnchannels(channels)
        wav_file.setsampwidth(sample_width)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(pcm_bytes)
    return wav_io.getvalue()


class BaseTTSEngine(ABC):
    """Abstract base class for speech synthesis engines."""

    @abstractmethod
    def is_available(self) -> bool:
        """Return True if required executable and voice models exist on disk."""
        pass

    @abstractmethod
    async def synthesize(self, text: str, language: str, timeout: float = 30.0) -> SynthesisResult:
        """Synthesize text into WAV bytes in memory."""
        pass


class PiperTTSEngine(BaseTTSEngine):
    """Local Piper TTS provider using stdout raw audio streaming."""

    def __init__(self, executable_path: str, english_model_path: str, hindi_model_path: str):
        self.executable_path = executable_path
        self.english_model_path = english_model_path
        self.hindi_model_path = hindi_model_path

    def is_available(self) -> bool:
        return (
            os.path.isfile(self.executable_path)
            and (os.path.isfile(self.english_model_path) or os.path.isfile(self.hindi_model_path))
        )

    def get_model_for_language(self, language: str) -> tuple[str, str]:
        """Return (model_path, voice_name) for language code."""
        lang = language.lower().strip()
        if lang in ("en", "english"):
            if not os.path.isfile(self.english_model_path):
                raise TTSConfigError(f"English Piper voice model not found at '{self.english_model_path}'")
            return self.english_model_path, "en_US-libritts_r-medium"
        elif lang in ("hi", "hindi"):
            if not os.path.isfile(self.hindi_model_path):
                raise TTSConfigError(f"Hindi Piper voice model not found at '{self.hindi_model_path}'")
            return self.hindi_model_path, "hi_IN-rohan-medium"
        else:
            raise TTSValidationError(f"Piper does not support language '{language}'")

    async def synthesize(self, text: str, language: str, timeout: float = 30.0) -> SynthesisResult:
        if not os.path.isfile(self.executable_path):
            raise TTSConfigError(f"Piper executable not found at '{self.executable_path}'")

        model_path, voice_name = self.get_model_for_language(language)

        # Check for documented modified/sanitized config (e.g., single-codepoint map for Piper C++)
        config_path = None
        candidate_configs = [
            f"{model_path}.modified.json",
            model_path.replace(".onnx", ".onnx.modified.json"),
        ]
        for cfg in candidate_configs:
            if os.path.isfile(cfg):
                config_path = cfg
                break

        t0 = time.perf_counter()

        def _run_piper() -> tuple[bytes, str]:
            cmd = [self.executable_path, "--model", model_path, "--output-raw"]
            if config_path:
                cmd.extend(["--config", config_path])
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            try:
                raw_bytes, stderr_bytes = proc.communicate(input=text.encode("utf-8"), timeout=timeout)
                if proc.returncode != 0:
                    err_msg = stderr_bytes.decode("utf-8", errors="ignore").strip()
                    raise TTSError(f"Piper synthesis process failed (code {proc.returncode}): {err_msg}")
                return raw_bytes, stderr_bytes.decode("utf-8", errors="ignore")
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
                raise TTSTimeoutError(f"Piper synthesis timed out after {timeout:.1f} seconds")
            except Exception:
                proc.kill()
                proc.communicate()
                raise

        raw_pcm, _ = await asyncio.to_thread(_run_piper)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        if not raw_pcm:
            raise TTSError("Piper synthesis returned empty audio (0 bytes)")

        # Piper default sample rate is 22050 Hz for medium models, 16-bit mono
        sample_rate = 22050
        sample_width = 2
        channels = 1
        wav_bytes = pcm_to_wav(raw_pcm, sample_rate=sample_rate, channels=channels, sample_width=sample_width)
        duration_s = len(raw_pcm) / (sample_rate * channels * sample_width)

        return SynthesisResult(
            audio_bytes=wav_bytes,
            sample_rate=sample_rate,
            duration_seconds=round(duration_s, 2),
            processing_time_ms=round(elapsed_ms, 2),
            language=language,
            voice_name=voice_name,
            engine="piper",
        )


class ESpeakNGTTSEngine(BaseTTSEngine):
    """Local eSpeak NG provider using stdout WAV streaming with --path configuration."""

    def __init__(self, executable_path: str, espeak_data_path: str):
        self.executable_path = executable_path
        self.espeak_data_path = espeak_data_path

    def is_available(self) -> bool:
        return os.path.isfile(self.executable_path)

    async def synthesize(self, text: str, language: str, timeout: float = 30.0) -> SynthesisResult:
        if not os.path.isfile(self.executable_path):
            raise TTSConfigError(f"eSpeak NG executable not found at '{self.executable_path}'")

        lang = language.lower().strip()
        if lang in ("te", "telugu"):
            voice_code = "te"
        elif lang in ("hi", "hindi"):
            voice_code = "hi"
        else:
            voice_code = "en"

        t0 = time.perf_counter()

        def _run_espeak() -> bytes:
            cmd = [
                self.executable_path,
                "--path", self.espeak_data_path,
                "-v", voice_code,
                "--stdout",
                text,
            ]
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            try:
                wav_out, stderr_bytes = proc.communicate(timeout=timeout)
                if proc.returncode != 0:
                    err_msg = stderr_bytes.decode("utf-8", errors="ignore").strip()
                    raise TTSError(f"eSpeak NG failed (code {proc.returncode}): {err_msg}")
                return wav_out
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
                raise TTSTimeoutError(f"eSpeak NG timed out after {timeout:.1f} seconds")
            except Exception:
                proc.kill()
                proc.communicate()
                raise

        wav_bytes = await asyncio.to_thread(_run_espeak)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        if not wav_bytes or len(wav_bytes) < 44:
            raise TTSError("eSpeak NG synthesis returned invalid or empty WAV data")

        # Extract duration from WAV header
        try:
            with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
                framerate = wf.getframerate()
                nframes = wf.getnframes()
                duration_s = nframes / float(framerate) if framerate > 0 else 0.0
                sample_rate = framerate
        except Exception:
            duration_s = 0.0
            sample_rate = 22050

        return SynthesisResult(
            audio_bytes=wav_bytes,
            sample_rate=sample_rate,
            duration_seconds=round(duration_s, 2),
            processing_time_ms=round(elapsed_ms, 2),
            language=language,
            voice_name=f"espeak-ng-{voice_code}",
            engine="espeak",
        )


class MockTTSEngine(BaseTTSEngine):
    """Deterministic mock TTS engine generating valid silent WAV audio for unit testing."""

    def is_available(self) -> bool:
        return True

    async def synthesize(self, text: str, language: str, timeout: float = 30.0) -> SynthesisResult:
        sample_rate = 22050
        duration_s = 1.0
        n_samples = int(sample_rate * duration_s)
        silent_pcm = b"\x00\x00" * n_samples
        wav_bytes = pcm_to_wav(silent_pcm, sample_rate=sample_rate)
        return SynthesisResult(
            audio_bytes=wav_bytes,
            sample_rate=sample_rate,
            duration_seconds=duration_s,
            processing_time_ms=10.0,
            language=language,
            voice_name="mock-voice",
            engine="mock",
        )


class HybridTTSService:
    """Multi-language TTS service router:
    - English ('en') -> Piper
    - Hindi ('hi') -> Piper
    - Telugu ('te') -> eSpeak NG
    """

    def __init__(
        self,
        piper_engine: BaseTTSEngine,
        espeak_engine: BaseTTSEngine,
        max_text_length: int = 2000,
        max_audio_bytes: int = 10 * 1024 * 1024,
    ):
        self.piper = piper_engine
        self.espeak = espeak_engine
        self.max_text_length = max_text_length
        self.max_audio_bytes = max_audio_bytes

    async def synthesize(
        self,
        text: str,
        language: str = "en",
        timeout: float = 30.0,
    ) -> SynthesisResult:
        """Route synthesis to appropriate local engine."""
        if not text or not text.strip():
            raise TTSValidationError("Synthesis text is empty")

        clean_text = normalize_text_for_speech(text, language)
        if not clean_text:
            raise TTSValidationError("Text is empty after normalization")

        if len(clean_text) > self.max_text_length:
            raise TTSValidationError(
                f"Text length ({len(clean_text)}) exceeds maximum allowed ({self.max_text_length})"
            )

        lang = language.lower().strip()
        if lang in ("te", "telugu"):
            result = await self.espeak.synthesize(clean_text, language="te", timeout=timeout)
        elif lang in ("en", "english"):
            result = await self.piper.synthesize(clean_text, language="en", timeout=timeout)
        elif lang in ("hi", "hindi"):
            try:
                result = await self.piper.synthesize(clean_text, language="hi", timeout=timeout)
            except TTSError as exc:
                logger.warning(
                    "Piper Hindi synthesis failed (%s); attempting eSpeak NG Hindi fallback",
                    exc,
                )
                if self.espeak.is_available():
                    result = await self.espeak.synthesize(clean_text, language="hi", timeout=timeout)
                else:
                    raise
        else:
            raise TTSValidationError(f"Unsupported language code '{language}'. Supported: 'en', 'hi', 'te'")

        if len(result.audio_bytes) > self.max_audio_bytes:
            raise TTSError(
                f"Generated audio size ({len(result.audio_bytes)} bytes) exceeds limit ({self.max_audio_bytes})"
            )

        return result


# Global singleton factory
_tts_service: Optional[HybridTTSService] = None


def get_tts_service() -> HybridTTSService:
    """Dependency provider returning singleton HybridTTSService instance."""
    global _tts_service
    if _tts_service is None:
        from backend.app.core.config import get_settings
        settings = get_settings()

        if settings.TTS_PROVIDER == "mock":
            mock_engine = MockTTSEngine()
            _tts_service = HybridTTSService(
                piper_engine=mock_engine,
                espeak_engine=mock_engine,
                max_text_length=settings.TTS_MAX_TEXT_LENGTH,
                max_audio_bytes=settings.TTS_MAX_AUDIO_BYTES,
            )
        else:
            piper_engine = PiperTTSEngine(
                executable_path=settings.TTS_PIPER_EXECUTABLE,
                english_model_path=settings.TTS_ENGLISH_MODEL_PATH,
                hindi_model_path=settings.TTS_HINDI_MODEL_PATH,
            )
            espeak_engine = ESpeakNGTTSEngine(
                executable_path=settings.TTS_ESPEAK_EXECUTABLE,
                espeak_data_path=settings.TTS_ESPEAK_PATH,
            )
            _tts_service = HybridTTSService(
                piper_engine=piper_engine,
                espeak_engine=espeak_engine,
                max_text_length=settings.TTS_MAX_TEXT_LENGTH,
                max_audio_bytes=settings.TTS_MAX_AUDIO_BYTES,
            )
    return _tts_service
