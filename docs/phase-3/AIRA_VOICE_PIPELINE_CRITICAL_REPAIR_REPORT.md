# Aira AI — Critical Voice Pipeline & Offline Status Repair Report

**Date:** December 2, 2026  
**Repository:** `C:\Users\Dell\OneDrive\Desktop\AiraAI`  
**Branch:** `feature/sprint-dashboard-wakeword`  
**Status:** Fixes Implemented & Verified (Automated + Live Sidecar/Ollama/Tauri Launch Verified; Live Spoken Microphone Interaction Marked `PARTIAL` Pending Physical User Test)

---

## 1. Executive Summary

Investigation of the five reported desktop runtime issues (`Offline` status badge, `mock-model-v1` model selector, `"Hey Aira"` wake-word non-trigger, unreliable manual microphone start, and prior `Streaming failed` errors / `OSError: [Errno 22] Invalid argument` log spam) confirmed **four distinct, interacting root causes**:

1. **False `Offline` Status & One-Shot Startup Race (`frontend/src/App.tsx`, `frontend/src/api/client.ts`, `frontend/src-tauri/src/ipc.rs`):**
   - `App.tsx` performed backend initialization (`api.checkHealth()` + `api.listConversations()`) only once on mount with zero retry or health recovery polling.
   - Inside Tauri desktop mode, `api.checkHealth()` in `client.ts` fell back to `fetch('http://127.0.0.1:8000/health')` whenever `check_backend_status` returned `false`, even though the sidecar binds an ephemeral loopback port (`port = 0`, e.g., `55996`/`60267`). That caused a Winsock connection-refused delay (~2s), after which `App.tsx` locked `backendOnline = false` (`Offline`) while `api.getModels()` could still succeed moments later.
   - Because `App.tsx` passes `disabled={!backendOnline}` to `<ChatInput>`, being stuck `Offline` disabled both the Push-to-Talk (`.voice-mic-btn`) button and `VoiceControls`'s `aira-trigger-voice-recording` listener.
   - `ipc.rs::send_http_request` also did not inspect HTTP response status codes (`2xx`), letting non-2xx error bodies pass back to `tauriRequest` instead of failing cleanly.

2. **`mock-model-v1` Displayed Instead of Installed Ollama Model (`qwen2.5:3b`):**
   - Live Ollama was running on `http://127.0.0.1:11434` with `qwen2.5:3b` installed.
   - `.env` omitted `LLM_PROVIDER`, so `backend/app/core/config.py` defaulted `LLM_PROVIDER = "mock"`, causing `get_llm_provider()` (`backend/app/services/provider.py`) to instantiate `MockLLMProvider` (`mock-model-v1`, `mock-model-v2`).

3. **Windows `OSError: [Errno 22] Invalid argument` in Sidecar Logging (`backend/app/core/logging.py`):**
   - `supervisor.rs::start()` spawns `backend/app/sidecar.py` with `stdout` piped and `stderr` inherited, reads the single `READY` JSON line from `stdout`, and drops the `ChildStdout` reader—closing the Windows `stdout` pipe handle.
   - `logging.py` attached `logging.StreamHandler(sys.stdout)` (`AIRA_HANDLER_NAME`), causing every subsequent `logger.info(...)` / `logger.warning(...)` call in Python to raise `OSError: [Errno 22] Invalid argument` on `stream.write(...)`.

4. **Manual Microphone Reliability & Wake-Word Coordination (`frontend/src/hooks/useVoiceRecorder.ts`, `frontend/src/components/VoiceControls.tsx`, `frontend/src-tauri/capabilities/default.json`):**
   - `backendOnline === false` disabled `.voice-mic-btn` and caused `VoiceControls` to ignore `aira-trigger-voice-recording`.
   - `useVoiceRecorder.ts` had no constraint fallback if a Windows audio driver/device rejected `{ channelCount: 1, sampleRate: 16000, ... }`.
   - Active PTT recording did not mute background wake-word ingestion (`aira-ptt-recording-start` / `stop`), unlike TTS playback.
   - Prior `Streaming failed` and blocked `aira-wake-word-detected` event delivery were resolved by `frontend/src-tauri/capabilities/default.json` (`"core:default"`) and `audioCtx.resume()` + listener `.catch(...)` in `frontend/src/hooks/useWakeWordListener.ts`.

---

## 2. Root-Cause Findings & Code Fixes Applied

### Fix 1 — Eliminate Windows `OSError: [Errno 22] Invalid argument`
- **File:** [`logging.py`](file:///c:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/core/logging.py#L41-L49)
- **Change:** Switched `AIRA_HANDLER_NAME` from `logging.StreamHandler(sys.stdout)` to `logging.StreamHandler(sys.stderr)`, leaving `sys.stdout` strictly for the structured `READY` JSON frame consumed by Rust bootstrap.
- **Regression Test Added:** [`test_logging.py`](file:///c:/Users/Dell/OneDrive/Desktop/AiraAI/backend/tests/test_logging.py#L106-L115) (`test_application_handler_uses_stderr_not_stdout`).

### Fix 2 — Enable Local Ollama (`qwen2.5:3b`) via Environment Configuration
- **File:** [`.env`](file:///c:/Users/Dell/OneDrive/Desktop/AiraAI/.env#L1-L6) *(local untracked environment configuration)*
- **Change:** Added `LLM_PROVIDER="ollama"`, `OLLAMA_BASE_URL="http://127.0.0.1:11434"`, and `OLLAMA_MODEL="qwen2.5:3b"`.
- **Test Isolation Fix:** Updated [`test_api_models.py`](file:///c:/Users/Dell/OneDrive/Desktop/AiraAI/backend/tests/test_api_models.py#L76-L92) (`test_models_endpoint_mock_provider`) to mock `get_settings` with `Settings(LLM_PROVIDER="mock", _env_file=None)`, matching the existing isolation pattern used by the Ollama test cases in that file so local `.env` does not break mock-provider unit assertions.

### Fix 3 — Fix False `Offline` Status, Port 8000 Fallback, and HTTP Status Handling
- **Files:**
  - [`client.ts`](file:///c:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/api/client.ts#L54-L69): Removed invalid Tauri fallback to `http://127.0.0.1:8000/health` when `check_backend_status` is `false`; now throws `ApiError(503, 'Local backend sidecar is not ready yet')` and verifies `data.status === 'healthy'`.
  - [`ipc.rs`](file:///c:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src-tauri/src/ipc.rs#L650-L674): Updated `send_http_request` to check the HTTP status line and return `Err(...)` for non-2xx status codes instead of passing error payloads silently to JSON parsing.
  - [`App.tsx`](file:///c:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L107-L198): Added startup retry (`bootstrapWithRetry`, up to 20 attempts at 750ms intervals) plus 5s periodic health polling (`loadBackendState`) that updates `backendOnline`, loads conversations/models upon recovery, and synchronizes `wakeWordSettings` (`api.updateWakeWordConfig`) when `enabled` is true.
- **Regression Test Added:** [`client_health.test.ts`](file:///c:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/test/client_health.test.ts).

### Fix 4 — Manual Microphone Reliability & Wake-Word Coexistence
- **Files:**
  - [`useVoiceRecorder.ts`](file:///c:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/hooks/useVoiceRecorder.ts#L104-L132): Added automatic `getUserMedia` fallback to `{ audio: { echoCancellation: true, noiseSuppression: true } }` when explicit 16 kHz / mono constraints fail (preserving permission/device-not-found errors).
  - [`VoiceControls.tsx`](file:///c:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/components/VoiceControls.tsx#L51-L59) and [`App.tsx`](file:///c:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L392-L407): Dispatched `aira-ptt-recording-start` / `aira-ptt-recording-stop` while PTT recording/requesting is active and wired them into `App.tsx`'s wake-word auto-mute/hysteresis handler so active PTT pauses background wake-word detection cleanly.
- **Regression Test Added:** [`voice_ptt.test.tsx`](file:///c:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/test/voice_ptt.test.tsx#L347-L370) (`falls back to unconstrained audio constraints if 16 kHz getUserMedia constraint fails`).

*(Preserved from prior Step 13.10.2 repair on this branch: [`default.json`](file:///c:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src-tauri/capabilities/default.json) and `audioCtx.resume()` / listener error handling in [`useWakeWordListener.ts`](file:///c:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/hooks/useWakeWordListener.ts).)*

---

## 3. Verification Results Observed

| Suite / Probe | Command / Target | Exact Observed Result |
|---|---|---|
| **Frontend Vitest** | `npm test -- --run` (in `frontend/`) | **60 passed (60)** across 8 test files (0 failed) |
| **Frontend Build** | `npm run build` (`tsc && vite build`) | **Exited 0** (`dist/` built cleanly in 15.09s) |
| **Rust / Tauri Tests** | `cargo test --manifest-path frontend/src-tauri/Cargo.toml` | **15 passed; 0 failed** (0 ignored) |
| **Backend Targeted Suite** | `.venv\Scripts\python.exe -m pytest backend/tests/test_logging.py backend/tests/test_api_models.py backend/tests/test_api_chat_stream.py backend/tests/test_voice_wakeword.py backend/tests/test_sidecar_security.py backend/tests/test_health.py backend/tests/test_config.py backend/tests/test_end_to_end_voice_pipeline.py -v` | **60 passed** in 53.55s (0 failed, 0 skipped) |
| **Baseline Full Backend Suite** *(pre-fix)* | `.venv\Scripts\python.exe -m pytest backend/tests/ -q` | **174 passed, 1 skipped, 1 pre-existing Windows lock failure** (`test_restore.py::test_lock_release_after_process_termination` — unrelated OS file lock timing, untouched) |
| **Live Sidecar Pipe Probe** | `.venv\Scripts\python.exe .../scratch/probe_sidecar.py` *(post-fix, stdout closed after `READY`)* | `READY` in 6434.1ms (port `60267`), `GET /health` `200`, `GET /api/v1/conversations` `200`, `GET /api/v1/models` `200` returning `{"models":["qwen2.5:3b"],"current_default":"qwen2.5:3b"}`; **0 `OSError: [Errno 22]` entries** |
| **Live Ollama Generation** | `OllamaProvider().generate_stream("Hi", [], model="qwen2.5:3b")` | Streamed **58 live token chunks** from `127.0.0.1:11434` (`"Hello ! How can I assist you today ? ..."`) |
| **Live OpenWakeWord Inference** | `get_wake_word_service().process_chunk_with_score(bytes(2560))` | Model `hey_aira.onnx` loaded (`REAL_MODEL`, SHA-256 `ef8b1db48be9a75de3645e6b1ed9cd606108cef0fb63987442cf70feef4ca8c7`), frame latency `5.2 ms` (cold) / `3.4 ms` (warm) |
| **Live Tauri Dev Launch** | `npx tauri dev` (observed 47.8s via helper script, then terminated cleanly) | Vite ready (`http://localhost:1420/` HTTP `200`), `aira-ai.exe` running, `Sidecar successfully bootstrapped on port 55996`, `Database initialized successfully`, `httpx` logged live `GET http://127.0.0.1:11434/api/tags "HTTP/1.1 200 OK"`, **0 `OSError` / `Invalid argument` log lines** |

---

## 4. Acceptance Criteria Assessment

| # | Criterion | Grade | Notes |
|---|---|---|---|
| 1 | Backend sidecar starts and shows `Online` reliably | **PASS** *(code & launch verified)* | `Offline` lock & port-8000 fallback removed; retry + 5s poll added; live `npx tauri dev` bootstrapped on port `55996` and frontend queried `/models` -> Ollama `200 OK`. |
| 2 | Real Ollama model (`qwen2.5:3b`) appears instead of `mock-model-v1` | **PASS** | Verified via live sidecar `GET /api/v1/models` (`{"models":["qwen2.5:3b"],"current_default":"qwen2.5:3b"}`) and live `npx tauri dev` Ollama query. |
| 3 | Manual microphone button opens listening cleanly and transcribes | **PARTIAL** | `disabled={!backendOnline}` lock resolved, constraint fallback added, 8/8 `voice_ptt.test.tsx` tests + E2E backend STT test pass; live hardware click inside WebView2 pending human test. |
| 4 | Chat streaming with selected Ollama model completes without `Streaming failed` | **PARTIAL** | Tauri ACL (`capabilities/default.json`) verified, `OllamaProvider.generate_stream` streamed 58 chunks live with `qwen2.5:3b`, `test_api_chat_stream.py` passes; interactive desktop chat send pending human test. |
| 5 | Wake-word `"Hey Aira"` listens after user opt-in and hands off to PTT | **PARTIAL** | ACL, `audioCtx.resume()`, backend config resync on online, and `VoiceControls` PTT mute/trigger wiring fixed; 14/14 hook tests + 16/16 resampler tests + 10/10 backend wake-word tests pass; live spoken utterance inside desktop app pending human test (`hey_aira.onnx` model unchanged). |
| 6 | Transcript review before submit preserved | **PASS** | Confirmed in `ChatInput.tsx` and `voice_ptt.test.tsx` (transcript populates textarea; send remains explicit). |
| 7 | Zero `OSError: [Errno 22] Invalid argument` in sidecar logs | **PASS** | Verified in both closed-stdout `probe_sidecar.py` and live `npx tauri dev` logs after switching logging handler to `sys.stderr`. |
| 8 | Existing `hey_aira.onnx` model & SHA-256 preserved | **PASS** | SHA-256 `ef8b1db48be9a75de3645e6b1ed9cd606108cef0fb63987442cf70feef4ca8c7` verified intact. |
| 9 | Frozen UI layout and approved architecture preserved | **PASS** | Zero UI redesign, zero new external services, zero DB schema changes. |
| 10 | Consolidated report created with honest grades | **PASS** | Documented in this report. |
