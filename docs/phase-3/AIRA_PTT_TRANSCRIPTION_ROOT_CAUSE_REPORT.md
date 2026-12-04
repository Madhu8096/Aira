# Aira AI — Manual Push-to-Talk (PTT) Transcription Root-Cause Report

**Date:** December 2, 2026  
**Repository:** `C:\Users\Dell\OneDrive\Desktop\AiraAI`  
**Branch:** `feature/sprint-dashboard-wakeword`  
**Mode:** Strict Read-Only Diagnosis (`0` repository source/config files modified during investigation)

---

## 1. Executive Summary & Exact Root Cause

Live hardware, Edge Chromium (`WebView2` engine), PyAV, sidecar TCP, and `faster-whisper` probes confirm that **Windows microphone capture, WebM/Opus encoding, PyAV decoding, and local Faster-Whisper STT initialization/inference all succeed on this Dell Latitude 3410**.

The observed failure (*"Clicking the microphone changes the UI to Listening. Speaking into the microphone produces NO transcript."*) stems from a **frontend capture-architecture and state-feedback defect** in the manual Push-to-Talk (PTT) pipeline:

1. **Primary Root Cause — Manual PTT Does Not Stream Audio or Auto-Stop on Speech End (`useVoiceRecorder.ts`, `VoiceControls.tsx`):**
   - Unlike the wake-word pipeline (`useWakeWordListener.ts`), manual PTT does **not** create an `AudioContext` / `AudioWorklet` or stream PCM frames over Tauri IPC.
   - Clicking the microphone starts a browser `MediaRecorder` (`audio/webm;codecs=opus`, `250 ms` chunks) stored strictly in JS memory (`audioChunksRef.current`) and displays `Listening...` with `[Cancel]` and `[Done]`.
   - `useVoiceRecorder.ts` performs **no live STT streaming** and **no automatic silence / end-of-speech detection (VAD auto-endpointing)**. Speaking while `Listening...` is shown buffers compressed chunks in memory and **never** sends audio to `/api/v1/voice/transcribe` until the user explicitly triggers `stopRecording()` via **`Done`** or clicking the mic button again.
2. **Contributing Defect A — Empty Transcript (`text: ""`) Silently Treated as Success (`useVoiceRecorder.ts`, `VoiceControls.tsx`, `ChatInput.tsx`):**
   - When `stopRecording()` runs (`Done` clicked) and `/api/v1/voice/transcribe` returns `HTTP 200 OK` with `text: ""` (e.g., silence, hardware mute, speech < 250 ms, or VAD filtering all audio), `useVoiceRecorder.ts` (`lines 253-256`) treats it as success (`setState('idle')`, calls `onTranscriptionSuccess(result)`), `VoiceControls.tsx` passes `""` to `handleVoiceTranscript("")`, and `ChatInput` leaves the input blank with **zero error or warning feedback**.
3. **Contributing Defect B — Unhandled `inactive` `MediaRecorder` State & Zero Live Input Meter (`useVoiceRecorder.ts`, `VoiceControls.tsx`):**
   - `Listening...` renders as soon as `recorder.onstart` fires without verifying live non-zero audio energy, and in `stopRecording()` (`lines 266-274`), if `recorder.state === 'inactive'` when `Done` is clicked, `recorder.stop()` is skipped so `recorder.onstop` never fires and the stop promise hangs without resetting state.

---

## 2. Stage-by-Stage Trace (Stages 1–11)

| Stage | Expected Sequence | Actual Implementation & Observed Runtime Status | Result |
|---|---|---|---|
| **1. Microphone button click** | Click triggers capture | `VoiceControls.tsx` (`lines 151-170`) calls `startRecording()` in `useVoiceRecorder.ts` (`line 76`). | **PASS** |
| **2. `getUserMedia()` permission & stream** | Opens mic track | `useVoiceRecorder.ts` (`lines 106-132`). Edge Chromium on Dell Latitude 3410 opened `Default - Microphone Array (Intel® Smart Sound Technology (Intel® SST))` (`readyState: "live"`, `muted: false`, `sampleRate: 48000`, `channelCount: 1`), both standalone and concurrently with a second wake-word `getUserMedia` stream. | **PASS** |
| **3. `AudioContext` creation & state** | *(Checked per prompt)* | **Not used by manual PTT.** PTT uses `MediaRecorder` (`AudioContext` + `AudioWorklet` exist only in `useWakeWordListener.ts`). | **N/A (Not in PTT path)** |
| **4. `AudioWorklet` initialization** | *(Checked per prompt)* | **Not used by manual PTT.** Edge `AudioContext` + `AnalyserNode` diagnostic independently verified live non-zero mic samples (`maxPeak: 0.39637`, `nonZeroCount: 23515` at `48000 Hz`). | **N/A (Not in PTT path)** |
| **5. PCM frame generation** | *(Checked per prompt)* | **Not used by manual PTT.** `MediaRecorder` encodes `audio/webm;codecs=opus` chunks every `250 ms` (`chunkCount: 6`, `blobSize: 24375` in 1.5s Edge test; `19529` bytes in 1.2s dual-stream test). No automatic end-of-speech trigger exists here. | **STOP POINT (Requires `Done` click)** |
| **6. Frame delivery through Tauri IPC** | Audio sent to backend | During `Listening...`: **0 bytes sent** (`audioChunksRef` buffers in RAM). On `Done` (`stopRecording()`): `blobToBase64()` -> `api.transcribeAudio()` -> `invoke('send_http_request', { method: 'POST', path: '/api/v1/voice/transcribe', ... })` (`client.ts:212-215`, `ipc.rs:607-675`). | **FAIL IF `Done` NOT CLICKED / `recorder.state === 'inactive'`** |
| **7. Python backend ingestion** | `/api/v1/voice/transcribe` receives base64 | `voice.py` (`lines 55-122`) decodes `audio_base64` and invokes `stt_service.transcribe()` under `InferenceCoordinator`. Verified over raw TCP loopback to `sidecar.py` (`HTTP 200 OK`, `44,661`-byte POST in `5753.7 ms`). | **PASS (when invoked)** |
| **8. Audio buffering & decoding** | Container decoded to 16 kHz float32 | `decode_audio_in_memory()` (`stt.py:58-131`) decoded real Edge `audio/webm;codecs=opus` bytes (`24000` samples, `1.5s`, `peak=0.3825`) and dual-stream Edge WebM (`19200` samples, `1.2s`, `rms=0.0213`, `peak=0.4917`) cleanly with PyAV. | **PASS** |
| **9. Local STT initialization & inference** | `faster-whisper-base` loads & runs | **Succeeds cleanly.** Resolves `C:\Users\Dell\OneDrive\Desktop\AiraAI\models\stt\faster-whisper-base`; loads in `1.41s`; transcribes WebM/Opus speech (`"testing manual push to talk transcription in IRRAI."`, `confidence: 0.9976`, `3499.43 ms`) and speech attenuated down to `rms=0.00032` with `vad_filter=True`. Returns `text=""` on ambient room noise (`confidence: 0.5744`). | **PASS** |
| **10. Transcription response to React** | `STTResponse` returned to hook | Matches `STTResponse` schema (`text`, `language`, `duration_seconds`, `processing_time_ms`, `model_name`, `confidence`). **Defect:** empty `text: ""` resolves as success (`setState('idle')`) instead of surfacing a "no speech detected" notice. | **PARTIAL / UX DEFECT** |
| **11. Transcript displayed in chat input** | `textarea` populated | `VoiceControls.tsx:33` -> `ChatInput.tsx:60-65` appends `result.text`. If `result.text === ""`, input remains blank with no error banner. | **FAIL ON EMPTY `text`** |

---

## 3. Last Successful Stage & First Failing Stage

- **Last Successful Stage:** **Stage 5 (in-memory `MediaRecorder` chunk collection in `Listening...` state)** when only speaking without clicking `Done`; and **Stage 9 (backend `FasterWhisperSTTService` returning `STTResponse`)** when `Done` is clicked with real spoken audio.
- **First Failing Stage:**
  - **Stage 6 (Triggering IPC delivery)** if the user speaks while `Listening...` is active without clicking `Done` (no VAD silence auto-stop or streaming STT exists) or if `recorder.state === 'inactive'` causes `stopRecording()` (`useVoiceRecorder.ts:267`) to hang.
  - **Stage 10/11 (Empty transcript handling)** if `Done` is clicked and STT returns `text: ""` (silently dismissed as success with no error/prompt in `useVoiceRecorder.ts:253-256` and `VoiceControls.tsx:32-36`).

---

## 4. Relevant Files & Functions

- [`useVoiceRecorder.ts`](file:///c:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/hooks/useVoiceRecorder.ts#L76-L276) — `startRecording`, `stopRecording`, `blobToBase64`, `MediaRecorder` lifecycle, and silent handling of `result.text === ""` / `recorder.state === 'inactive'`.
- [`VoiceControls.tsx`](file:///c:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/components/VoiceControls.tsx#L32-L170) — `Listening...` bar (`Done`/`Cancel`), `onTranscriptionSuccess`, and `.voice-mic-btn` click handler.
- [`ChatInput.tsx`](file:///c:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/components/ChatInput.tsx#L60-L65) — `handleVoiceTranscript` textarea update.
- [`client.ts`](file:///c:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/api/client.ts#L38-L51) & [`client.ts`](file:///c:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/api/client.ts#L212-L222) — `tauriRequest` & `api.transcribeAudio`.
- [`ipc.rs`](file:///c:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src-tauri/src/ipc.rs#L607-L675) — `send_http_request` TCP HTTP proxy (`30s` read timeout).
- [`voice.py`](file:///c:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/api/v1/voice.py#L55-L122) — `transcribe_audio` (`POST /api/v1/voice/transcribe`).
- [`stt.py`](file:///c:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/services/stt.py#L58-L131) & [`stt.py`](file:///c:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/services/stt.py#L192-L359) — `decode_audio_in_memory` and `FasterWhisperSTTService`.

---

## 5. Diagnostic Measurements & Evidence

- **Windows `winmm.dll` Hardware Capture:** `waveInGetNumDevs = 1` (`'Microphone Array (Intel® Smart '`, `2 ch`), `waveInOpen(16kHz, 1ch, 16-bit) rc = 0`, `0.55s` capture = `16000 bytes`, `7434 / 8000` non-zero samples (`rms_i16 = 105.15`, `peak_i16 = 429`).
- **Edge Chromium Single-Stream `MediaRecorder` + `AudioContext`:**
  - Track: `Default - Microphone Array (Intel® Smart Sound Technology (Intel® SST))`, `readyState: "live"`, `muted: false`, `sampleRate: 48000`.
  - Web Audio `AnalyserNode`: `maxPeak = 0.39637`, `nonZeroCount = 23515`.
  - `MediaRecorder`: `mimeType = "audio/webm;codecs=opus"`, `chunkCount = 6`, `blobSize = 24375`, `dataUrlPrefix = "data:audio/webm;codecs=opus;base64,..."`.
  - PyAV decode: `24000` float32 samples (`1.5s` @ `16 kHz`), `peak = 0.3825`, `min = -0.4445`.
  - Ambient room STT result: `TranscriptionResult(text='', language='en', duration_seconds=1.5, processing_time_ms=3169.26, model_name='faster-whisper-base', confidence=0.5744)`.
- **Edge Chromium Dual-Stream (Wake-Word + PTT Concurrently):**
  - `DUAL_MIC_OK = True`, `pttTrack.readyState = "live"`, `blobSize = 19529`, `chunkCount = 5`.
  - PyAV decode: `19200` samples (`1.2s`), `rms = 0.02132`, `peak = 0.49165`.
- **Faster-Whisper Model & VAD Sensitivity:**
  - `STT_PROVIDER = faster-whisper`, `STT_MODEL_SIZE = base`, resolved path `C:\Users\Dell\OneDrive\Desktop\AiraAI\models\stt\faster-whisper-base`.
  - Synthesized WebM/Opus (`26,661` bytes): `"Testing push to talk microphone transcription."` in `4709.63 ms` (`confidence: 0.9955`).
  - Attenuation sweep down to `rms = 0.00032` (`scale = 0.002`): accurately transcribed `"Hello, Ira. Please check my schedule for today."` with `vad_filter=True`.
- **Live Sidecar TCP `POST /api/v1/voice/transcribe` Probe:**
  - `44,661`-byte payload completed in `5753.7 ms` (`HTTP/1.1 200 OK`), model loaded in `1.41s`, inference in `3499.43 ms`, `text = "testing manual push to talk transcription in IRRAI."`, `confidence = 0.9976`.

---

## 6. Minimal Recommended Fix *(Not Implemented — Awaiting Approval)*

1. **Add Clean Silence Auto-Endpointing (optional/bounded `AnalyserNode` VAD) + Clear Recording Prompt in `useVoiceRecorder.ts` / `VoiceControls.tsx`:**
   - Monitor the active `MediaStream` via an `AnalyserNode` during recording: confirm non-zero audio energy (`hasSpeech`), auto-stop cleanly after e.g. `1.5–2.0s` of trailing silence following detected speech (keeping manual `Done` / `Cancel` / mic-stop functional at any time), or clearly prompt `"Listening... Speak, then click Done"` and show live mic activity without changing the frozen layout.
2. **Surface Empty Transcripts & Guard `inactive` `MediaRecorder` in `useVoiceRecorder.ts`:**
   - If `!result.text || !result.text.trim()`, display an inline voice status/error message (`"No speech was detected. Please speak clearly and try again."`) instead of silently clearing to blank input.
   - In `stopRecording()`, handle `recorder.state === 'inactive'` so it drains any already-collected `audioChunksRef` (or surfaces an error/resets to `'idle'`) instead of leaving a hanging Promise.
3. **Increase STT HTTP Read Timeout Margin (`ipc.rs:622`):**
   - Increase `send_http_request` read timeout (or STT request timeout) from `30s` to `60s` to accommodate longer PTT turns + cold model load on 15W CPU without dropping the response.

---

## 7. Verification Tests Needed After Approval & Fix

1. **Vitest (`voice_ptt.test.tsx`):**
   - Empty `STTResponse.text === ""` triggers user-visible feedback (`"No speech was detected..."`) and leaves `error` state dismissible instead of silently doing nothing.
   - Calling `stopRecording()` when `MediaRecorder.state === 'inactive'` resolves cleanly without hanging in `Listening...`.
   - Silence-after-speech auto-stop test (if auto-endpointing is approved) verifies automatic `api.transcribeAudio()` trigger and manual `Done` override.
2. **Rust (`cargo test`):** Verify `ipc.rs` HTTP proxy timeout/status tests pass.
3. **Live Windows Tauri Desktop Verification (`npx tauri dev`):**
   - Click microphone -> speak `"Hello Aira, what is today's date"` -> confirm `Done` (or auto-stop) triggers `POST /api/v1/voice/transcribe`, displays transcript in chat input without auto-sending, and shows clear message on silent click.
