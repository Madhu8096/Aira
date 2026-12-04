"""Comprehensive Tests for Wake-Word Service, Ring Buffer, and OpenWakeWordEngine Adapter."""

import numpy as np
import pytest
from backend.app.core.security_middleware import SidecarSecurityState
from backend.app.services.wake_word import (
    BaseWakeWordEngine,
    MockWakeWordEngine,
    OpenWakeWordEngine,
    RollingAudioRingBuffer,
    SensitivityLevel,
    WakeWordService,
    WakeWordState,
    get_wake_word_service,
)


@pytest.fixture(autouse=True)
def clean_sidecar_security_state():
    """Prevent SidecarSecurityState leakage across test modules."""
    SidecarSecurityState.clear()
    yield
    SidecarSecurityState.clear()


def test_rolling_ring_buffer_capacity():
    # 16000 Hz * 2 bytes * 0.1s = 3200 bytes max
    buffer = RollingAudioRingBuffer(sample_rate=16000, duration_seconds=0.1)
    assert buffer.max_bytes == 3200
    assert buffer.current_bytes == 0

    chunk = b"\x00" * 1600
    buffer.push(chunk)
    assert buffer.current_bytes == 1600

    # Exceed capacity
    buffer.push(b"\x01" * 2000)
    # Total added: 3600 -> should pop oldest chunk, keeping <= 3200
    assert buffer.current_bytes <= 3200
    assert len(buffer.get_snapshot()) == buffer.current_bytes

    buffer.clear()
    assert buffer.current_bytes == 0
    assert buffer.get_snapshot() == b""


def test_wake_word_service_lifecycle_and_mute():
    engine = MockWakeWordEngine()
    engine.initialize()
    service = WakeWordService(engine=engine)

    assert service.state == WakeWordState.DISABLED

    # Enable listening
    service.configure(enabled=True, sensitivity=SensitivityLevel.BALANCED)
    assert service.state == WakeWordState.IDLE_LISTENING
    assert service.get_threshold() == 0.50

    # Sensitivity adjustments
    service.configure(enabled=True, sensitivity=SensitivityLevel.LOW)
    assert service.get_threshold() == 0.70

    service.configure(enabled=True, sensitivity=SensitivityLevel.HIGH)
    assert service.get_threshold() == 0.30

    # Mute
    service.set_muted(True)
    assert service.state == WakeWordState.MUTED

    service.set_muted(False)
    assert service.state == WakeWordState.IDLE_LISTENING

    # Disable
    service.configure(enabled=False)
    assert service.state == WakeWordState.DISABLED


def test_wake_word_trigger_detection():
    engine = MockWakeWordEngine()
    engine.initialize()
    service = WakeWordService(engine=engine)
    service.configure(enabled=True, sensitivity=SensitivityLevel.BALANCED)

    triggered = []
    service.register_trigger_callback(lambda: triggered.append(True))

    # Low score chunk
    engine.set_next_scores([0.1])
    ret = service.process_incoming_audio_chunk(b"\x00" * 640)
    assert ret is False
    assert len(triggered) == 0
    assert service.state == WakeWordState.IDLE_LISTENING

    # High score chunk (exceeds 0.50)
    engine.set_next_scores([0.85])
    ret = service.process_incoming_audio_chunk(b"\x00" * 640)
    assert ret is True
    assert len(triggered) == 1
    assert service.state == WakeWordState.TRIGGERED


def test_real_openwakeword_engine_initialization_and_inference():
    """Verify that OpenWakeWordEngine initializes successfully with downloaded base ONNX models."""
    engine = OpenWakeWordEngine()
    success = engine.initialize()
    assert success is True
    assert engine.is_ready() is True

    # Generate 80ms of 16kHz 16-bit mono PCM silence (1280 samples * 2 bytes = 2560 bytes)
    dummy_frame = np.zeros(1280, dtype=np.int16).tobytes()
    score = engine.process_frame(dummy_frame, SensitivityLevel.BALANCED)
    assert isinstance(score, float)
    assert 0.0 <= score <= 1.0


def test_get_wake_word_service_singleton_status():
    """Verify the global singleton provider returns a ready service with diagnostic status."""
    service = get_wake_word_service()
    assert service is not None
    status = service.get_status()
    assert status["is_ready"] is True
    assert "openwakeword" in status["engine"]
    assert status["threshold"] == 0.5
    assert status["engine_type"] in ("REAL_MODEL", "REAL_FEATURE_BASE", "MOCK_TEST")


def test_custom_hey_aira_onnx_model_loading_and_inference():
    """Verify custom hey_aira.onnx model loading, input contract, and checksum verification."""
    import os
    model_path = r"backend\app\resources\models\hey_aira.onnx"
    assert os.path.isfile(model_path), f"Expected hey_aira.onnx at {model_path}"

    engine = OpenWakeWordEngine(model_path=model_path)
    success = engine.initialize()
    assert success is True
    assert engine.is_ready() is True
    assert engine.has_classifier is True
    assert engine.model_sha256 is not None
    assert len(engine.model_sha256) == 64

    # Feed 16kHz audio frame
    audio_frame = np.zeros(1280, dtype=np.int16).tobytes()
    score = engine.process_frame(audio_frame, SensitivityLevel.BALANCED)
    assert isinstance(score, float)
    assert 0.0 <= score <= 1.0


def test_wake_word_detect_and_toggle_endpoints():
    """Verify wake-word detect and toggle API endpoints."""
    import base64
    from fastapi.testclient import TestClient
    from backend.app.main import app
    from backend.app.core.security_middleware import SidecarSecurityState

    token = "test_wakeword_secret"
    SidecarSecurityState.set_credentials(
        auth_token=token,
        session_id="wakeword_session",
        assigned_port=8000,
        parent_pid=1234,
    )
    client = TestClient(app)

    # 1. Status endpoint
    status_resp = client.get("/api/v1/voice/wake-word/status", headers={"X-Aira-Auth-Token": token})
    assert status_resp.status_code == 200
    data = status_resp.json()
    assert "engine_type" in data
    assert "is_ready" in data

    # 2. Toggle enable
    toggle_resp = client.post(
        "/api/v1/voice/wake-word/toggle",
        headers={"X-Aira-Auth-Token": token},
        json={"enabled": True, "is_muted": False},
    )
    assert toggle_resp.status_code == 200
    assert toggle_resp.json()["state"] == "idle_listening"

    # 3. Detect endpoint with valid frame
    raw_pcm = np.zeros(1280, dtype=np.int16).tobytes()
    b64_pcm = base64.b64encode(raw_pcm).decode("ascii")
    detect_resp = client.post(
        "/api/v1/voice/wake-word/detect",
        headers={"X-Aira-Auth-Token": token},
        json={"audio_base64": b64_pcm, "reset_buffer": True},
    )
    assert detect_resp.status_code == 200
    detect_data = detect_resp.json()
    assert "detected" in detect_data
    assert "score" in detect_data
    assert detect_data["detected"] is False  # Silence should not trigger

    # 4. Detect empty payload rejected
    bad_resp = client.post(
        "/api/v1/voice/wake-word/detect",
        headers={"X-Aira-Auth-Token": token},
        json={"audio_base64": ""},
    )
    assert bad_resp.status_code == 400

    # 5. Toggle mute (Acoustic lockout test)
    mute_resp = client.post(
        "/api/v1/voice/wake-word/toggle",
        headers={"X-Aira-Auth-Token": token},
        json={"is_muted": True},
    )
    assert mute_resp.status_code == 200
    assert mute_resp.json()["is_muted"] is True
    assert mute_resp.json()["state"] == "muted"

    # 6. Unauthenticated call rejected
    unauth_resp = client.get("/api/v1/voice/wake-word/status")
    assert unauth_resp.status_code == 401


def test_wake_word_service_reset():
    """Verify reset() flushes ring buffer and resets underlying engine state."""
    mock_engine = MockWakeWordEngine()
    mock_engine.initialize()
    service = WakeWordService(engine=mock_engine)
    service.configure(enabled=True)

    # Push some simulated audio and trigger once
    chunk = b"\x00\x00" * 1280
    service.process_chunk_with_score(chunk)
    assert service.ring_buffer.current_seconds > 0.0

    mock_engine.set_next_scores([0.88])
    triggered, _ = service.process_chunk_with_score(chunk)
    assert triggered is True
    assert service.state == WakeWordState.TRIGGERED

    # Now call with reset_buffer=True -> clears ring buffer, clears stale scores, restores IDLE_LISTENING, runs new clean stream
    mock_engine.set_next_scores([0.92])
    triggered2, score2 = service.process_chunk_with_score(chunk, reset_buffer=True)
    assert service.ring_buffer.current_seconds == round(1280 / 16000.0, 4)
    assert len(mock_engine._simulated_scores) == 0
    assert triggered2 is False
    assert score2 == 0.05  # Default score after stale simulated scores cleared
    assert service.state == WakeWordState.IDLE_LISTENING


def test_real_openwakeword_engine_reset_and_checksum():
    """Verify real OpenWakeWordEngine.reset() clears AudioFeatures buffers & preserves model checksum."""
    from backend.app.services.wake_word import OpenWakeWordEngine

    engine = OpenWakeWordEngine()
    assert engine.initialize() is True
    assert engine.has_classifier is True
    assert engine.model_sha256 == "ef8b1db48be9a75de3645e6b1ed9cd606108cef0fb63987442cf70feef4ca8c7"

    # Feed non-zero speech-like frame, verify accumulation, then reset()
    pcm = (np.sin(np.linspace(0, 20 * np.pi, 1280)) * 5000).astype(np.int16).tobytes()
    s1 = engine.process_frame(pcm, SensitivityLevel.BALANCED)
    assert 0.0 <= s1 <= 1.0
    assert len(engine._preprocessor.raw_data_buffer) > 0

    engine.reset()
    assert len(engine._preprocessor.raw_data_buffer) == 0
    assert engine._preprocessor.accumulated_samples == 0

    # Verify a fresh stream can immediately run cleanly after reset
    silence = np.zeros(1280, dtype=np.int16).tobytes()
    s2 = engine.process_frame(silence, SensitivityLevel.BALANCED)
    assert 0.0 <= s2 < 0.5


def test_wake_word_detect_validation_and_auth():
    """Verify invalid reset types, malformed frames, and missing auth fail safely."""
    import base64
    from fastapi.testclient import TestClient
    from backend.app.main import app
    from backend.app.core.security_middleware import SidecarSecurityState

    token = "validation-test-token"
    SidecarSecurityState.set_credentials(
        auth_token=token,
        session_id="test-session",
        assigned_port=8000,
        parent_pid=1234,
    )
    client = TestClient(app)

    valid_b64 = base64.b64encode(np.zeros(1280, dtype=np.int16).tobytes()).decode("ascii")

    # 1. Missing authentication rejected on /wake-word/detect and /wake-word/toggle
    assert client.post("/api/v1/voice/wake-word/detect", json={"audio_base64": valid_b64}).status_code == 401
    assert client.post("/api/v1/voice/wake-word/toggle", json={"enabled": True}).status_code == 401

    # 2. Invalid non-boolean reset_buffer rejected safely (422)
    bad_reset = client.post(
        "/api/v1/voice/wake-word/detect",
        headers={"X-Aira-Auth-Token": token},
        json={"audio_base64": valid_b64, "reset_buffer": "invalid_bool"},
    )
    assert bad_reset.status_code == 422

    # 3. Invalid base64 rejected safely (400)
    bad_b64 = client.post(
        "/api/v1/voice/wake-word/detect",
        headers={"X-Aira-Auth-Token": token},
        json={"audio_base64": "!!!not-base64!!!", "reset_buffer": False},
    )
    assert bad_b64.status_code == 400

    # 4. Odd byte length rejected safely (400)
    odd_bytes = base64.b64encode(b"\x01\x02\x03").decode("ascii")
    bad_len = client.post(
        "/api/v1/voice/wake-word/detect",
        headers={"X-Aira-Auth-Token": token},
        json={"audio_base64": odd_bytes, "reset_buffer": True},
    )
    assert bad_len.status_code == 400

    # 5. Valid detect with reset_buffer=True followed by normal stream compatible
    client.post(
        "/api/v1/voice/wake-word/toggle",
        headers={"X-Aira-Auth-Token": token},
        json={"enabled": True, "is_muted": False},
    )
    ok1 = client.post(
        "/api/v1/voice/wake-word/detect",
        headers={"X-Aira-Auth-Token": token},
        json={"audio_base64": valid_b64, "reset_buffer": True},
    )
    assert ok1.status_code == 200
    assert ok1.json()["buffer_seconds"] == 0.08
    ok2 = client.post(
        "/api/v1/voice/wake-word/detect",
        headers={"X-Aira-Auth-Token": token},
        json={"audio_base64": valid_b64},
    )
    assert ok2.status_code == 200
    assert ok2.json()["buffer_seconds"] == 0.16


def test_wake_word_cooldown_debounce_and_thread_serialization():
    """Verify duplicate detections within cooldown are suppressed and concurrent calls are serialized."""
    import concurrent.futures
    import time

    mock_engine = MockWakeWordEngine()
    mock_engine.initialize()
    service = WakeWordService(engine=mock_engine, cooldown_seconds=0.15)
    service.configure(enabled=True, sensitivity=SensitivityLevel.BALANCED)

    triggered = []
    service.register_trigger_callback(lambda: triggered.append(True))

    chunk = b"\x00\x00" * 1280
    # Feed consecutive high-score frames within cooldown window -> only 1 trigger fires
    mock_engine.set_next_scores([0.95, 0.95, 0.95])
    t1, _ = service.process_chunk_with_score(chunk)
    t2, _ = service.process_chunk_with_score(chunk)
    t3, _ = service.process_chunk_with_score(chunk)
    assert t1 is True
    assert t2 is False
    assert t3 is False
    assert len(triggered) == 1

    # Wait for cooldown expiry -> state resumes and next high score triggers cleanly
    time.sleep(0.18)
    mock_engine.set_next_scores([0.92])
    t4, _ = service.process_chunk_with_score(chunk)
    assert t4 is True
    assert len(triggered) == 2

    # Reset and run concurrent frames via ThreadPoolExecutor (serialized by internal lock)
    service.cooldown_seconds = 0.0
    service.reset()
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: service.process_chunk_with_score(chunk), range(12)))
    assert len(results) == 12
    assert all(isinstance(r[0], bool) and isinstance(r[1], float) for r in results)


def test_wake_word_diagnostics_log_transitions_without_raw_audio(caplog):
    """Verify rate-limited wake-word diagnostics distinguish disabled vs active low scores without logging PCM bytes."""
    import logging

    mock_engine = MockWakeWordEngine()
    mock_engine.initialize()
    service = WakeWordService(engine=mock_engine)

    with caplog.at_level(logging.INFO, logger="aira.services.wakeword"):
        # Disabled frame should emit rate-limited disabled skip diagnostic
        triggered, score = service.process_chunk_with_score(b"\x12\x34" * 640)
        assert triggered is False
        assert score == 0.0

        # Enable and force diagnostic window expiry so inference_window logs
        service.configure(enabled=True, sensitivity=SensitivityLevel.BALANCED)
        service._diag_last_summary_monotonic -= 3.0
        mock_engine.set_next_scores([0.24])
        triggered2, score2 = service.process_chunk_with_score(b"\x12\x34" * 640)
        assert triggered2 is False
        assert score2 == pytest.approx(0.24)

    text = caplog.text
    assert "[WakeWordDiag] frame_skipped reason=disabled" in text
    assert "[WakeWordDiag] state_transition action=configure" in text
    assert "[WakeWordDiag] inference_window state=idle_listening" in text
    assert "peak_score=0.2400" in text
    assert "1234" not in text


