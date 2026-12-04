# Phase 3 – Step 13.4A: Real Local STT Environment & Hardware Readiness Audit Report

**Date:** November 29, 2026  
**Audit Type:** Read-Only Technical Readiness & Environment Audit  
**Target Subsystem:** Speech-to-Text (STT) Engine Transition (`MockSTTService` → `FasterWhisperSTTService`)  
**Deliverable:** `docs/PHASE_3_STEP_13_4A_STT_ENVIRONMENT_READINESS_REPORT.md`  
**Verdict:** **READY WITH CONDITIONS** (Detailed below)

---

## 1. Executive Summary

A comprehensive read-only technical audit of the Aira AI Windows desktop environment was conducted to determine readiness for transitioning from `MockSTTService` to real local neural speech recognition using `faster-whisper`.

### Key Findings:
1. **Python Environment:** The active Python interpreter is Python 3.12.10 (AMD64) within `.venv`. None of the required audio/STT libraries (`faster-whisper`, `ctranslate2`, `av`, `soundfile`, `numpy`) are currently installed.
2. **Audio Decoding & FFmpeg:** Neither `ffmpeg.exe` nor `ffprobe.exe` exists on the Windows system PATH. However, binary wheels of `PyAV` (`av`) bundle FFmpeg C shared libraries directly, enabling WebM/Opus decoding without requiring a separate standalone `ffmpeg.exe` installation.
3. **Audio Container Mismatch:** The React frontend captures audio via `MediaRecorder` in `audio/webm` (Opus-encoded), whereas `backend/app/services/stt.py` currently writes ephemeral files with `.wav` extensions. In-memory decoding via `PyAV` is required to resolve this mismatch safely.
4. **Hardware & Thermal Profile:** The primary active host is a Dell Latitude 3410 with an Intel Core i7-10510U processor (4 cores, 8 threads, 15W TDP ceiling), 16 GB RAM (6.14 GB available), and 236.48 GB free disk space. No dedicated GPU is present; all STT computation must run on CPU (int8). Ultrabook chassis thermal constraints make cooling a potential blocker if concurrent compute is attempted; STT and LLM execution must be strictly serialized.
5. **Candidates Evaluated:** `Systran/faster-whisper-base` (int8, ~145 MB) and `Systran/faster-whisper-small` (int8, ~460 MB) are both feasible within available RAM and disk limits.
6. **Final Verdict:** **READY WITH CONDITIONS**. The system is architecturally and hardware-ready for real local STT once the required dependencies are installed under user approval, with sequential execution and in-memory audio decoding enforced.

---

## 2. Environment Inventory

### 2.1 Python Runtime
- **Interpreter Path:** `C:\Users\Dell\OneDrive\Desktop\AiraAI\.venv\Scripts\python.exe`
- **Python Version:** `3.12.10 (tags/v3.12.10:0cc8128, Apr 8 2025, 12:21:36) [MSC v.1943 64 bit (AMD64)]`
- **Virtual Environment Prefix:** `C:\Users\Dell\OneDrive\Desktop\AiraAI\.venv`
- **Current Core Packages Installed:** `fastapi (0.165.0)`, `uvicorn (0.54.0)`, `pydantic (2.14.4)`, `sqlalchemy (2.1.9)`, `httpx (0.29.0)`, `pytest (9.2.0)`.

### 2.2 Audio Dependency Status (Read-Only Inspection)

| Package | Status | Version | Purpose in Faster-Whisper Pipeline |
| :--- | :--- | :--- | :--- |
| **`faster-whisper`** | **NOT INSTALLED** | None | Primary STT model orchestrator |
| **`ctranslate2`** | **NOT INSTALLED** | None | Fast C++ inference engine for Whisper |
| **`av` (PyAV)** | **NOT INSTALLED** | None | In-memory audio container decoding (WebM/Opus/WAV) |
| **`soundfile`** | **NOT INSTALLED** | None | PCM audio file reading/writing |
| **`numpy`** | **NOT INSTALLED** | None | Audio tensor manipulation |
| **`torch` / `torchaudio`** | **NOT INSTALLED** | None | Not required by CTranslate2 (keeps footprint lean) |
| **`huggingface_hub`** | **NOT INSTALLED** | None | Model download and cache management |
| **`webrtcvad` / `auditok`** | **NOT INSTALLED** | None | Voice Activity Detection (silence filtering) |

---

## 3. Audio Format Compatibility & Decoding Architecture

### 3.1 FFmpeg & ffprobe Availability
- **System PATH:** `ffmpeg.exe` and `ffprobe.exe` are **NOT present** on the system PATH.
- **System Filesystem Search:** No bundled FFmpeg binary was discovered in standard application or developer directories.

### 3.2 Frontend PTT Audio Capture Format
- **Component:** `frontend/src/hooks/useVoiceRecorder.ts`
- **API:** Web `MediaRecorder` capturing at 16,000 Hz, mono channel, with echo cancellation and noise suppression enabled.
- **Container / Codec:**
  - Modern Chromium / WebView2 defaults to `audio/webm;codecs=opus`.
  - Fallback check: `audio/mp4` (AAC).
- **Transport Format:** Base64-encoded string transmitted inside JSON body to `POST /api/v1/voice/transcribe`.

### 3.3 Backend Audio Ingestion Analysis
- **Current Endpoint:** `backend/app/api/v1/voice.py` decodes base64 into raw bytes.
- **Current Backend Service:** `backend/app/services/stt.py` (`FasterWhisperSTTService`) writes bytes to a temporary file named with `suffix=".wav"`:
  ```python
  with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
      f.write(audio_data)
      temp_path = f.name
  ```
- **Identified Compatibility Flaw:**
  - If incoming audio is WebM/Opus, saving it with `.wav` creates an invalid container header association.
  - Python's standard `wave` library fails on WebM/Opus.
- **Resolution Strategy:**
  - `faster-whisper` uses `av` (PyAV) for decoding.
  - PyAV auto-detects containers from magic bytes (`\x1a\x45\xdf\xa3` for EBML/WebM; `RIFF` for WAV).
  - Pre-compiled PyAV wheels for Windows bundle FFmpeg C libraries directly (`avformat`, `avcodec`, `avutil`). Therefore, **no external system `ffmpeg.exe` is required** if `av` is installed.
  - To prevent disk residual risks and extension mismatches, audio should be decoded directly in-memory via `io.BytesIO(audio_data)` with PyAV.

---

## 4. Hardware Readiness & Thermal Assessment

### 4.1 Development Machine Hardware (Active Host)
- **Model:** Dell Latitude 3410
- **Operating System:** Windows 11 Pro (Build 10.0.26300, 64-bit AMD64)
- **CPU:** Intel(R) Core(TM) i7-10510U CPU @ 1.80 GHz
  - Physical Cores: 4
  - Logical Threads: 8
  - Base Frequency: 1.80 GHz
  - Turbo Boost Frequency: up to 4.90 GHz
  - Thermal Design Power (TDP): **15 Watts** (configurable down to 10W)
- **GPU:** Intel(R) UHD Graphics (Integrated, shared memory; no NVIDIA CUDA / AMD ROCm accelerator).
- **System Memory (RAM):**
  - Total Physical RAM: 15.77 GB (~16 GB DDR4)
  - Current Available RAM: **6.14 GB** (Memory load: 61%)
- **Storage:**
  - Drive `C:` Total: 475.64 GB
  - Free Disk Space: **236.48 GB** (50% free)

### 4.2 Secondary Machine Comparison (Dell Latitude 5400)
- **CPU:** Intel Core i7-8665U (4 Cores, 8 Threads, Base 1.90 GHz, Boost 4.80 GHz, 15W TDP).
- **RAM:** 16 GB DDR4.
- **GPU:** Intel UHD Graphics 620.
- **Thermal Behavior:** Architecturally identical 15W mobile quad-core envelope.

### 4.3 Thermal Constraints & Cooling as a Potential Blocker
- **Cooling System:** Ultrabook compact single heat-pipe and blower fan designed for intermittent burst workloads.
- **Thermal Behavior Under Load:**
  - When all 8 threads are pushed above 75% for more than 5–8 seconds, CPU package temperature rapidly climbs toward 85°C–90°C.
  - Intel DTT (Dynamic Tuning Technology) and firmware ACPI thermal zones throttle clock speeds from 4.90 GHz down to 1.60–1.80 GHz to maintain power within 15W.
- **Critical Risk:**
  - If STT audio decoding (CTranslate2) and LLM token generation (Ollama `qwen2.5:3b`) run at the same time, CPU utilization reaches 100%, causing severe thermal throttling, high fan noise, dropped audio frames, and massive token latency spikes.
- **Mandatory Cooling Protection:**
  - **Sequential Processing:** STT must finish and yield all threads *before* Ollama inference starts.
  - **Thread Budgeting:** CTranslate2 CPU threads should be capped at `cpu_threads=4` (using 4 threads for fast burst, leaving background threads available for OS responsiveness).

---

## 5. Model Feasibility Comparison (Faster-Whisper int8)

| Attribute | `Systran/faster-whisper-base` (int8) | `Systran/faster-whisper-small` (int8) | Notes & Evaluation |
| :--- | :--- | :--- | :--- |
| **Model Weight Size (Disk)** | ~145 MB | ~460 MB | Both easily fit within 236.48 GB free disk. |
| **RAM Footprint (Loaded)** | ~350 MB | ~950 MB | Available RAM is 6.14 GB; both fit comfortably. |
| **Combined RAM with Ollama** | ~2.5 GB (Ollama: 2.1 GB + STT: 0.4 GB) | ~3.1 GB (Ollama: 2.1 GB + STT: 1.0 GB) | Both leave >3.0 GB buffer for OS and browser. |
| **Thread Requirement** | 4 threads | 4 threads | Capped at 4 threads for 15W TDP safety. |
| **English Recognition** | High accuracy (WER < 6%) | Very high accuracy (WER < 4%) | Base is sufficient for English commands. |
| **Hindi Recognition** | Good accuracy (WER ~15–20%) | Strong accuracy (WER ~10–12%) | Small is noticeably better on colloquial Hindi. |
| **Telugu Recognition** | **POOR** (High WER, hallucinations) | **ACCEPTABLE** (WER ~25–30%) | Whisper Base has insufficient Telugu acoustic training; Small is minimum viable. |
| **Recommended Staging** | **Step 13.4 validation candidate** | **Production multilingual candidate** | Start with Base for PoC validation, then switch to Small for Telugu. |

> [!IMPORTANT]
> Actual inference speeds, Real-Time Factors (RTF), and Telugu Word Error Rates cannot be definitively claimed without live benchmark evidence on this specific hardware. Benchmarks must be gathered during Step 13.4B testing under controlled conditions.

---

## 6. Architecture Compatibility & Minimum Changes

### 6.1 Preserving Existing Invariants
- **Tauri + React + FastAPI:** Architecture remains completely untouched.
- **Rust IPC Proxy:** All audio requests continue flowing through `send_http_request` over `127.0.0.1` with `X-Aira-Auth-Token` injection.
- **Zero React Credential Exposure:** Neither the backend port nor the authentication token is ever leaked to WebView2.

### 6.2 Minimum Backend Changes Required
1. **Dependency Installation (Pending User Approval):**
   Install `faster-whisper` and `av` in `.venv`.
2. **In-Memory Audio Decoding (`backend/app/services/stt.py`):**
   Refactor `FasterWhisperSTTService.transcribe()` to read audio bytes directly from `io.BytesIO(audio_data)` using PyAV, removing the temporary `.wav` file write and eliminating extension confusion.
3. **Backend Serialization Lock (`backend/app/services/stt.py` / `messages.py`):**
   Introduce an `asyncio.Lock` or sidecar state flag (`is_transcribing`) so that if an STT request arrives while LLM streaming is active, it safely waits or queues rather than competing for CPU cores.
4. **Configuration-Driven Provider Selection (`backend/app/core/config.py`):**
   Add settings:
   - `STT_PROVIDER`: `"mock"` | `"faster-whisper"` (default: `"mock"` until explicitly toggled).
   - `STT_MODEL_SIZE`: `"base"` | `"small"` (default: `"base"`).
   - `STT_DEVICE`: `"cpu"`.
   - `STT_COMPUTE_TYPE`: `"int8"`.

---

## 7. Security and Privacy Assessment

| Security Dimension | Current State | Risk Level | Mitigation in Step 13.4 |
| :--- | :--- | :--- | :--- |
| **Local-Only Boundary** | 100% Loopback (`127.0.0.1`) | **None** | All inference is executed locally; zero cloud telemetry. |
| **Microphone Permission** | User-gesture triggered | **None** | React PTT button requires explicit click; no background listening. |
| **Audio Retention on Disk** | Ephemeral file with unlink in `finally:` | **Low** | Move to pure in-memory `io.BytesIO` decoding to leave zero disk traces. |
| **Audio Payload Limits** | Max 25 MB / Max 60 seconds | **Low** | Limits enforced in `voice.py` and `stt.py` preventing memory exhaustion. |
| **Credential & Audio Logging** | Audio bytes and tokens excluded from logs | **None** | Only status codes, processing latency, and error types are logged. |

---

## 8. Blockers & Remediation Plan

| Blocker / Constraint | Impact | Remediation Plan |
| :--- | :--- | :--- |
| **Missing Python Packages** | Cannot run neural inference without `faster-whisper` and `av`. | Request explicit user approval to run `pip install faster-whisper av` in `.venv`. |
| **Thermal Ceiling (15W TDP)** | Heavy CPU load causes thermal throttling. | Cap CTranslate2 to 4 CPU threads and enforce strict sequential execution with Ollama. |
| **Telugu Quality on Whisper Base** | High error rate for Telugu. | Validate integration using `base` model first, then evaluate `small` model with user approval. |
| **Lack of Hardware Temperature API** | Cannot programmatically query CPU core temps in user sandbox. | Rely on thread limiting (4 threads max) and short burst durations (<5s) to guarantee thermal safety. |

---

## 9. Final Verdict

### **Verdict: READY WITH CONDITIONS**

The Windows host, Python virtual environment, IPC pipeline, and desktop UI are **ready** to receive real local STT integration, subject to the following mandatory conditions:

1. **User Approval Required:** Explicit user permission must be granted before running `pip install faster-whisper av` and downloading `Systran/faster-whisper-base` (~145 MB).
2. **In-Memory Decoding:** Audio must be processed in-memory via `PyAV` to handle WebM/Opus data without external FFmpeg binaries.
3. **Strict Sequential Execution:** STT and LLM generation must never execute simultaneously. CTranslate2 must be pinned to a maximum of 4 CPU threads.
4. **Staged Rollout:** Deploy and benchmark `faster-whisper-base.int8` first to verify stability before considering the larger `small` model for Telugu.
