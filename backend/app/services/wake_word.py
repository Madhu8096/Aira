"""Local Wake-Word Detection Service for Aira AI (Phase 3 Step 13.7).

Architecture and Design:
- Pluggable wake-word engine abstraction (BaseWakeWordEngine).
- Real openWakeWord engine adapter (OpenWakeWordEngine) utilizing local onnxruntime CPU execution:
  * Uses openWakeWord's AudioFeatures (melspectrogram.onnx + embedding_model.onnx) for feature extraction.
  * Supports loading target wake-word models when available (e.g. hey_aira.onnx).
  * Evaluates acoustic frame features locally on CPU with zero network egress.
- Development / Verification engine (MockWakeWordEngine) for deterministic unit and regression testing.
- Rolling volatile memory audio ring buffer (RollingAudioRingBuffer) for continuous 16kHz 16-bit mono PCM.
- Privacy & Security: Audio stays in volatile memory ring buffer; zero disk logging; zero network calls.
- Mutual Exclusion with InferenceCoordinator:
  * Idle listening runs in background and does NOT hold InferenceCoordinator lock (allowing chat/idle).
  * When a wake-phrase is detected:
    1. Wake-word audio stream transitions / halts.
    2. Coordinates with InferenceCoordinator to acquire("stt").
    3. Handoffs buffered utterance to STT engine (Faster-Whisper).
"""

from abc import ABC, abstractmethod
import asyncio
from collections import deque
from enum import Enum
import logging
import os
import threading
import time
from typing import Callable, Deque, Dict, List, Optional, Tuple

import numpy as np

logger = logging.getLogger("aira.services.wakeword")


class WakeWordState(str, Enum):
    """Wake-word listener lifecycle states."""
    DISABLED = "disabled"
    IDLE_LISTENING = "idle_listening"
    TRIGGERED = "triggered"
    MUTED = "muted"
    PROCESSING = "processing"
    ERROR = "error"


class SensitivityLevel(str, Enum):
    """Detection sensitivity threshold presets."""
    LOW = "low"          # Higher threshold, lower false accepts (~0.7)
    BALANCED = "balanced"  # Default balance (~0.5)
    HIGH = "high"        # Lower threshold, higher recall (~0.3)


class RollingAudioRingBuffer:
    """Fixed-size in-memory ring buffer holding 16kHz 16-bit mono raw PCM audio bytes.
    
    Default capacity: 2.5 seconds (2.5 * 16000 * 2 = 80,000 bytes).
    Guarantees strict memory bound in volatile RAM.
    """

    def __init__(self, sample_rate: int = 16000, duration_seconds: float = 2.5):
        self.sample_rate = sample_rate
        self.duration_seconds = duration_seconds
        # 16-bit mono = 2 bytes per sample
        self.max_bytes = int(sample_rate * 2 * duration_seconds)
        self._buffer: Deque[bytes] = deque()
        self._current_size = 0

    def push(self, chunk: bytes) -> None:
        """Push a raw PCM chunk into the buffer, discarding oldest bytes if capacity exceeded."""
        if not chunk:
            return
        self._buffer.append(chunk)
        self._current_size += len(chunk)
        while self._current_size > self.max_bytes and self._buffer:
            removed = self._buffer.popleft()
            self._current_size -= len(removed)

    def get_snapshot(self) -> bytes:
        """Return the contiguous concatenated bytes currently in the ring buffer."""
        return b"".join(self._buffer)

    def clear(self) -> None:
        """Reset the buffer."""
        self._buffer.clear()
        self._current_size = 0

    @property
    def current_bytes(self) -> int:
        return self._current_size

    @property
    def current_seconds(self) -> float:
        return self._current_size / (self.sample_rate * 2)


class BaseWakeWordEngine(ABC):
    """Abstract base class for wake-word inference engines."""

    @abstractmethod
    def initialize(self) -> bool:
        """Load model and verify runtime readiness."""
        pass

    @abstractmethod
    def process_frame(self, frame_bytes: bytes, sensitivity: SensitivityLevel) -> float:
        """Process an audio frame and return a confidence score [0.0, 1.0]."""
        pass

    @abstractmethod
    def is_ready(self) -> bool:
        """Return True if model is loaded and ready for inference."""
        pass

    @abstractmethod
    def reset(self) -> None:
        """Reset internal feature buffers and state."""
        pass


class MockWakeWordEngine(BaseWakeWordEngine):
    """Mock wake-word engine for unit testing and safe local verification without downloading models."""

    def __init__(self):
        self._ready = False
        self._simulated_scores: List[float] = []

    def initialize(self) -> bool:
        self._ready = True
        return True

    def set_next_scores(self, scores: List[float]) -> None:
        """Inject predetermined confidence scores for testing."""
        self._simulated_scores = list(scores)

    def process_frame(self, frame_bytes: bytes, sensitivity: SensitivityLevel) -> float:
        if not self._ready:
            return 0.0
        if self._simulated_scores:
            return self._simulated_scores.pop(0)
        return 0.05  # Default low background noise score

    def is_ready(self) -> bool:
        return self._ready

    def reset(self) -> None:
        self._simulated_scores.clear()


class OpenWakeWordEngine(BaseWakeWordEngine):
    """Real wake-word engine adapter utilizing openWakeWord's AudioFeatures on ONNX CPU."""

    def __init__(self, model_path: Optional[str] = None):
        self._ready = False
        self._preprocessor = None
        self._model_path = model_path
        self._classifier_session = None
        self._model_sha256: Optional[str] = None

    def initialize(self) -> bool:
        """Initialize openWakeWord AudioFeatures with ONNX CPU runtime."""
        try:
            from openwakeword.utils import AudioFeatures
            import onnxruntime as ort
            import hashlib

            # Initialize base ONNX feature pipeline (melspectrogram.onnx + embedding_model.onnx)
            self._preprocessor = AudioFeatures(inference_framework="onnx")

            # Resolve custom classifier model path if not explicitly passed
            if not self._model_path:
                candidates = [
                    os.path.join(os.path.dirname(os.path.dirname(__file__)), "resources", "models", "hey_aira.onnx"),
                    r"C:\Users\Dell\AppData\Local\AiraAI\models\wakeword\hey_aira.onnx",
                    r"backend\app\resources\models\hey_aira.onnx",
                ]
                for cand in candidates:
                    if os.path.isfile(cand):
                        self._model_path = cand
                        break

            # If a custom classifier model path exists, load ONNX session and compute checksum
            if self._model_path and os.path.exists(self._model_path):
                opts = ort.SessionOptions()
                opts.inter_op_num_threads = 1
                opts.intra_op_num_threads = 1
                self._classifier_session = ort.InferenceSession(
                    self._model_path,
                    sess_options=opts,
                    providers=["CPUExecutionProvider"],
                )
                with open(self._model_path, "rb") as f:
                    self._model_sha256 = hashlib.sha256(f.read()).hexdigest()
                logger.info(
                    "Custom wake-word classifier loaded from: %s (sha256: %s)",
                    self._model_path,
                    self._model_sha256,
                )

            self._ready = True
            logger.info("OpenWakeWordEngine initialized successfully with base ONNX features.")
            return True
        except Exception as e:
            logger.error("Failed to initialize OpenWakeWordEngine: %s", e)
            self._ready = False
            return False

    @property
    def has_classifier(self) -> bool:
        return self._classifier_session is not None

    @property
    def model_sha256(self) -> Optional[str]:
        return self._model_sha256

    def process_frame(self, frame_bytes: bytes, sensitivity: SensitivityLevel) -> float:
        """Process 16kHz 16-bit mono PCM bytes, run through openWakeWord feature pipelines."""
        if not self._ready or self._preprocessor is None:
            return 0.0

        try:
            # Convert raw 16-bit PCM bytes to numpy int16 array
            audio_data = np.frombuffer(frame_bytes, dtype=np.int16)
            if len(audio_data) == 0:
                return 0.0

            # Feed to openWakeWord feature extractor
            self._preprocessor(audio_data)

            # If a custom classifier model is loaded, run inference
            if self._classifier_session is not None:
                features = self._preprocessor.get_features(16)
                input_name = self._classifier_session.get_inputs()[0].name
                outputs = self._classifier_session.run(None, {input_name: features})
                score = float(outputs[0].flat[0])
                return max(0.0, min(1.0, score))

            # Baseline acoustic feature extraction verification (returns low background score)
            return 0.02
        except Exception as e:
            logger.warning("Error processing audio frame in OpenWakeWordEngine: %s", e)
            return 0.0

    def is_ready(self) -> bool:
        return self._ready

    def reset(self) -> None:
        """Reset internal openWakeWord AudioFeatures buffers."""
        if self._ready and self._preprocessor is not None:
            try:
                self._preprocessor.reset()
            except Exception as e:
                logger.warning("Error resetting OpenWakeWordEngine preprocessor: %s", e)


class WakeWordService:
    """Manages wake-word listening loop, ring buffer, user consent, mute, and inference handoff."""

    def __init__(self, engine: Optional[BaseWakeWordEngine] = None, cooldown_seconds: float = 2.5):
        self.engine = engine or MockWakeWordEngine()
        self.ring_buffer = RollingAudioRingBuffer(sample_rate=16000, duration_seconds=2.5)
        self.state = WakeWordState.DISABLED
        self.sensitivity = SensitivityLevel.BALANCED
        self.is_muted = False
        self.chime_enabled = True
        self.engine_name = "openwakeword (ONNX CPU)"
        self.trigger_callbacks: List[Callable[[], None]] = []
        self.cooldown_seconds = max(0.0, cooldown_seconds)
        self._last_trigger_monotonic: Optional[float] = None
        self._diag_frames = 0
        self._diag_max_score = 0.0
        self._diag_last_score = 0.0
        self._diag_last_summary_monotonic = time.monotonic()
        self._diag_skip_last_log_monotonic = 0.0
        self._lock = threading.RLock()

    def get_threshold(self) -> float:
        """Return the numerical threshold for the active sensitivity setting."""
        if self.sensitivity == SensitivityLevel.LOW:
            return 0.70
        elif self.sensitivity == SensitivityLevel.HIGH:
            return 0.30
        return 0.50

    def configure(
        self,
        enabled: bool,
        sensitivity: Optional[SensitivityLevel] = None,
        is_muted: Optional[bool] = None,
        chime_enabled: Optional[bool] = None,
    ) -> None:
        """Update wake-word configuration safely under lock."""
        with self._lock:
            prev_state = self.state
            prev_sens = self.sensitivity
            prev_muted = self.is_muted
            if sensitivity is not None:
                self.sensitivity = sensitivity
            if is_muted is not None:
                self.is_muted = is_muted
            if chime_enabled is not None:
                self.chime_enabled = chime_enabled

            if not enabled:
                self.state = WakeWordState.DISABLED
                self.ring_buffer.clear()
                self._last_trigger_monotonic = None
            else:
                if self.is_muted:
                    self.state = WakeWordState.MUTED
                else:
                    self.state = WakeWordState.IDLE_LISTENING

            if (
                prev_state != self.state
                or prev_sens != self.sensitivity
                or prev_muted != self.is_muted
            ):
                logger.info(
                    "[WakeWordDiag] state_transition action=configure prev_state=%s new_state=%s sensitivity=%s threshold=%.2f is_muted=%s engine_type=%s",
                    prev_state.value,
                    self.state.value,
                    self.sensitivity.value,
                    self.get_threshold(),
                    self.is_muted,
                    self.engine_type,
                )

    def set_muted(self, muted: bool) -> None:
        """Mute or unmute wake-word detection safely under lock."""
        with self._lock:
            prev_state = self.state
            self.is_muted = muted
            if self.state != WakeWordState.DISABLED:
                self.state = WakeWordState.MUTED if muted else WakeWordState.IDLE_LISTENING
            if prev_state != self.state:
                logger.info(
                    "[WakeWordDiag] state_transition action=set_muted prev_state=%s new_state=%s is_muted=%s",
                    prev_state.value,
                    self.state.value,
                    self.is_muted,
                )

    def register_trigger_callback(self, cb: Callable[[], None]) -> None:
        """Register a callback to be notified when wake-word triggers."""
        with self._lock:
            self.trigger_callbacks.append(cb)

    def reset(self) -> None:
        """Clear audio ring buffer and reset engine feature pipeline safely under lock."""
        with self._lock:
            self.ring_buffer.clear()
            if self.state == WakeWordState.TRIGGERED:
                self.state = WakeWordState.MUTED if self.is_muted else WakeWordState.IDLE_LISTENING
            try:
                self.engine.reset()
            except Exception as e:
                logger.warning("Error resetting engine in WakeWordService: %s", e)

    def process_incoming_audio_chunk(self, chunk: bytes, reset_buffer: bool = False) -> bool:
        """Process incoming 16kHz 16-bit mono PCM audio chunk.
        
        Returns True if wake-word triggered, False otherwise.
        """
        triggered, _ = self.process_chunk_with_score(chunk, reset_buffer=reset_buffer)
        return triggered

    def process_chunk_with_score(self, chunk: bytes, reset_buffer: bool = False) -> Tuple[bool, float]:
        """Process incoming 16kHz 16-bit mono PCM audio chunk sequentially and return (triggered, score)."""
        with self._lock:
            if reset_buffer:
                self.reset()

            now = time.monotonic()
            if self.state == WakeWordState.DISABLED or self.is_muted:
                if (now - self._diag_skip_last_log_monotonic) >= 3.0:
                    self._diag_skip_last_log_monotonic = now
                    logger.info(
                        "[WakeWordDiag] frame_skipped reason=%s state=%s is_muted=%s",
                        "disabled" if self.state == WakeWordState.DISABLED else "muted",
                        self.state.value,
                        self.is_muted,
                    )
                return False, 0.0

            if self.state == WakeWordState.TRIGGERED:
                if (
                    self._last_trigger_monotonic is not None
                    and (now - self._last_trigger_monotonic) < self.cooldown_seconds
                ):
                    return False, 0.0
                # Cooldown expired: resume listening state cleanly
                self.state = WakeWordState.MUTED if self.is_muted else WakeWordState.IDLE_LISTENING
                logger.info(
                    "[WakeWordDiag] state_transition action=cooldown_expired new_state=%s",
                    self.state.value,
                )

            # Add to volatile ring buffer
            self.ring_buffer.push(chunk)

            # Run frame through stateful engine strictly under lock
            score = self.engine.process_frame(chunk, self.sensitivity)
            threshold = self.get_threshold()

            self._diag_frames += 1
            self._diag_last_score = score
            if score > self._diag_max_score:
                self._diag_max_score = score

            if (now - self._diag_last_summary_monotonic) >= 2.0:
                logger.info(
                    "[WakeWordDiag] inference_window state=%s engine_type=%s frames=%d peak_score=%.4f last_score=%.4f threshold=%.2f buffer_sec=%.2f",
                    self.state.value,
                    self.engine_type,
                    self._diag_frames,
                    self._diag_max_score,
                    self._diag_last_score,
                    threshold,
                    self.ring_buffer.current_seconds,
                )
                self._diag_frames = 0
                self._diag_max_score = 0.0
                self._diag_last_summary_monotonic = now

            if score >= threshold:
                if (
                    self._last_trigger_monotonic is not None
                    and (time.monotonic() - self._last_trigger_monotonic) < self.cooldown_seconds
                ):
                    return False, score

                self._last_trigger_monotonic = time.monotonic()
                logger.info(f"Wake word detected (score={score:.2f} >= {threshold:.2f})")
                self.state = WakeWordState.TRIGGERED
                callbacks = list(self.trigger_callbacks)
                for cb in callbacks:
                    try:
                        cb()
                    except Exception as e:
                        logger.error(f"Error in wake-word callback: {e}")
                return True, score

            return False, score

    @property
    def engine_type(self) -> str:
        """Explicitly expose active engine type (REAL_MODEL, MOCK_TEST, INITIALIZATION_FAILED)."""
        if not self.engine.is_ready():
            return "INITIALIZATION_FAILED"
        if isinstance(self.engine, OpenWakeWordEngine):
            return "REAL_MODEL" if self.engine.has_classifier else "REAL_FEATURE_BASE"
        if isinstance(self.engine, MockWakeWordEngine):
            return "MOCK_TEST"
        return "UNKNOWN"

    def get_status(self) -> dict:
        """Return diagnostic status for frontend and health queries."""
        with self._lock:
            sha256 = None
            if isinstance(self.engine, OpenWakeWordEngine):
                sha256 = self.engine.model_sha256

            return {
                "state": self.state.value,
                "engine": self.engine_name,
                "engine_type": self.engine_type,
                "is_ready": self.engine.is_ready(),
                "model_sha256": sha256,
                "sensitivity": self.sensitivity.value,
                "threshold": self.get_threshold(),
                "is_muted": self.is_muted,
                "chime_enabled": self.chime_enabled,
                "buffer_seconds": round(self.ring_buffer.current_seconds, 2),
                "buffer_bytes": self.ring_buffer.current_bytes,
            }


# Singleton instance guarded by lock
_wake_word_service: Optional[WakeWordService] = None
_wake_word_service_lock = threading.Lock()


def get_wake_word_service() -> WakeWordService:
    global _wake_word_service
    if _wake_word_service is None:
        with _wake_word_service_lock:
            if _wake_word_service is None:
                exp_model_path = os.environ.get("AIRA_EXPERIMENTAL_WAKE_WORD_MODEL", "").strip()
                if exp_model_path:
                    if os.path.isfile(exp_model_path):
                        logger.info(
                            "[WakeWordExperimental] Loading opt-in experimental candidate model: %s",
                            exp_model_path,
                        )
                        engine = OpenWakeWordEngine(model_path=exp_model_path)
                    else:
                        logger.warning(
                            "[WakeWordExperimental] AIRA_EXPERIMENTAL_WAKE_WORD_MODEL path not found (%s); falling back to production model.",
                            exp_model_path,
                        )
                        engine = OpenWakeWordEngine()
                else:
                    engine = OpenWakeWordEngine()
                success = engine.initialize()
                if not success:
                    logger.warning("Falling back to MockWakeWordEngine.")
                    engine = MockWakeWordEngine()
                    engine.initialize()
                _wake_word_service = WakeWordService(engine=engine)
    return _wake_word_service
