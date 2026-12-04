"""Inference Coordination Service for Aira AI.

Enforces strict serialization between CPU-intensive inference workloads:
- Faster-Whisper Speech-to-Text (STT) decoding
- Ollama Large Language Model (LLM) generation
- Piper / eSpeak NG Text-to-Speech (TTS) synthesis

Guarantees:
- Only one inference workload executes on the CPU at any time.
- Prevents thermal throttling on 15W TDP mobile processors.
- Offloads blocking inference to worker threads or subprocesses, keeping FastAPI event loop responsive.
- Deterministic cleanup and lock release on completion, cancellation, and exceptions.
"""

import asyncio
from contextlib import asynccontextmanager
import logging
import time
from typing import AsyncGenerator, Optional

logger = logging.getLogger("aira.services.coordinator")


class InferenceBusyError(Exception):
    """Raised when an inference request cannot acquire the coordinator within timeout."""
    pass


class InferenceCoordinator:
    """Singleton coordinator managing mutual exclusion between STT and LLM workloads."""

    def __init__(self, default_timeout_seconds: float = 30.0):
        self._lock = asyncio.Lock()
        self._active_task: Optional[str] = None
        self._active_task_start: Optional[float] = None
        self._default_timeout = default_timeout_seconds

    @property
    def is_busy(self) -> bool:
        """Return True if an inference workload is currently executing."""
        return self._lock.locked()

    @property
    def active_task(self) -> Optional[str]:
        """Return identifier of active task ('stt' | 'llm' | 'tts') or None."""
        return self._active_task

    @property
    def active_duration(self) -> float:
        """Return duration in seconds of current active inference task."""
        if self._active_task_start is None:
            return 0.0
        return max(0.0, time.perf_counter() - self._active_task_start)

    @asynccontextmanager
    async def acquire(
        self,
        task_name: str,
        timeout: Optional[float] = None,
    ) -> AsyncGenerator[None, None]:
        """Acquire exclusive inference access for a task ('stt' | 'llm' | 'tts').

        Guarantees release on exit, cancellation, or exception.
        """
        acquire_timeout = timeout if timeout is not None else self._default_timeout
        t0 = time.perf_counter()

        logger.debug("Task '%s' requesting inference lock (timeout=%.1fs)...", task_name, acquire_timeout)

        try:
            await asyncio.wait_for(self._lock.acquire(), timeout=acquire_timeout)
        except asyncio.TimeoutError:
            waited = time.perf_counter() - t0
            current = self._active_task or "unknown"
            logger.warning(
                "Task '%s' timed out waiting for inference lock after %.2fs. Currently active: '%s'",
                task_name,
                waited,
                current,
            )
            raise InferenceBusyError(
                f"Inference engine is busy with '{current}'. Request timed out after {waited:.1f}s."
            )

        self._active_task = task_name
        self._active_task_start = time.perf_counter()
        logger.info("Task '%s' acquired inference lock.", task_name)

        try:
            yield
        finally:
            elapsed = time.perf_counter() - self._active_task_start if self._active_task_start else 0.0
            self._active_task = None
            self._active_task_start = None
            self._lock.release()
            logger.info("Task '%s' released inference lock after %.2fs.", task_name, elapsed)


# Global singleton instance
_coordinator = InferenceCoordinator()


def get_inference_coordinator() -> InferenceCoordinator:
    """Dependency provider returning singleton InferenceCoordinator."""
    return _coordinator
