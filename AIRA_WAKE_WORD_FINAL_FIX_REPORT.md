# AIRA AI — WAKE WORD BUG FIX & END-TO-END REPORT

**Branch:** `feature/sprint-dashboard-wakeword` (base commit `73e181c`)  
**Model Preserved:** `backend/app/resources/models/hey_aira.onnx` (`SHA256: ef8b1db48be9a75de3645e6b1ed9cd606108cef0fb63987442cf70feef4ca8c7`, thresholds unchanged: `LOW=0.70`, `BALANCED=0.50`, `HIGH=0.30`)

---

## Status Summary

- **Automated Tests:** **PASS** (`Vitest`: 9 files, 83 passed, 0 failed; `tsc --noEmit`: 0 errors)
- **Build:** **PASS** (`npm run build` / `vite build` clean in 11.00s)
- **Backend:** **PASS** (`pytest`: 38 passed, 0 failed — `test_voice_wakeword.py`: 12, `test_voice_stt.py`: 21, `test_api_chat_stream.py`: 5)
- **Rust:** **PASS** (`cargo check` 0 errors; `cargo test`: 17 passed, 0 failed)
- **Live Wake Word:** **NOT TESTED** for spoken human voice *(Live Windows `npx tauri dev` startup & continuous physical microphone audio streaming IS verified running with `0` IPC errors and `0` dropped frames; speaking `"Hey Aira"` aloud requires human microphone interaction)*
- **Full Hands-Free Conversation:** **NOT TESTED** live *(Verified end-to-end across mocked frontend Vitest suites; physical live multi-turn Windows voice test requires human interaction)*

---

## 1. Confirmed Root Causes Fixed

1. **Startup Sidecar-Boot Race & Permanent Error Disablement (`frontend/src/App.tsx`, `frontend/src-tauri/src/ipc.rs`):**
   - `verifyAndRestoreWakeWord()` enabled `wakeWordSettings.enabled = true` on mount before `backendOnline === true`, while `wakeWordListener` `paused` omitted `!backendOnline` and backend sync state.
   - Early frames triggered 5 `"Sidecar is not running"` errors (~500 ms) in Rust's `start_wake_word_worker()`, emitting `"aira-wake-word-ipc-error"`.
   - `handleWakeWordError()` immediately flipped `enabled: false` with zero recovery retry and sent `toggleWakeWord({ enabled: false })`, leaving Python `WakeWordService` in `DISABLED` while initialization logs looked healthy.
2. **Backend/Frontend Sync Gap:** `loadBackendState()` called `api.updateWakeWordConfig()` un-awaited after `setBackendOnline(true)` and did not re-sync automatically after transient offline/online transitions or recovery.
3. **Permission `'prompt'` Recovery Gap (`App.tsx`):** `verifyAndRestoreWakeWord()` returned early when `permStatus.state === 'prompt'` with no `change` listener or retry trigger if access was later granted.
4. **`isPttHandoffPending` & Mic Overlap Gaps (`App.tsx`, `VoiceControls.tsx`, `useVoiceRecorder.ts`):**
   - Dispatched `'aira-trigger-voice-recording'` events ignored by `VoiceControls` when `disabled || isRecording || isTranscribing` (or failed `startRecording` calls) could leave `isPttHandoffPending` or `isPttRecording` stuck `true`.
   - Wake Word lacked a `paused` guard during STT (`isTranscribing`), risking transient mic reopen/teardown between recording stop and SSE stream start.
   - `useWakeWordListener` async `isCancelled` cleanup could overwrite newer pipeline refs on rapid restarts.
5. **Transient Mute Preference Leakage (`App.tsx`):** Opening and saving `WakeWordModal` while TTS/PTT auto-mute (`wasAutoMutedForPlaybackRef`) held `isMuted: true` persisted `isMuted: true` permanently to `localStorage`.
6. **Zero Runtime Wake-Word Telemetry (`wake_word.py`, `ipc.rs`, `useWakeWordListener.ts`):** No rate-limited logs existed for `WakeWordService.state`, live PCM frame counts, IPC transport state, or sub-threshold ONNX scores.
7. **Windows Loopback TCP RST Test Flake (`ipc.rs`):** `test_execute_loopback_http_request_chunked_and_errors` dropped server test sockets without `flush()`/`shutdown(Shutdown::Write)` before reading remaining request bytes, causing intermittent Windows Winsock RST races.

---

## 2. Exact Files Changed

- [`frontend/src/App.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx): Added `backendOnline !== true` & `!isWakeWordBackendSynced` & `isWakeWordRecovering` & `isPttTranscribing` to `paused`; centralized backend sync/recovery `useEffect`; separated `handleWakeWordRecoverableError` from fatal permission/hardware `handleWakeWordError`; added `Permissions API` `'change'` listener + post-PTT prompt retry; added `userMutedPrefRef` protection so transient auto-mute never persists to `localStorage`; added 2000ms `pttHandoffTimerRef` watchdog & explicit `clearPttHandoffPending`.
- [`frontend/src/hooks/useWakeWordListener.ts`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/hooks/useWakeWordListener.ts): Added `onRecoverableError` callback + `recoverable` IPC error routing, monotonic `pipelineGenerationRef` concurrency cleanup protection, `OverconstrainedError` fallback constraint retry, and rate-limited `[AiraWakeWord]` AudioContext/Worklet/PCM/event diagnostics (zero raw audio logged).
- [`frontend/src/hooks/useVoiceRecorder.ts`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/hooks/useVoiceRecorder.ts): `startRecording()` now returns `Promise<boolean>` indicating whether recording initialization proceeded cleanly.
- [`frontend/src/components/VoiceControls.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/components/VoiceControls.tsx): Added `'aira-ptt-transcribing-start'` / `'aira-ptt-transcribing-stop'` lifecycle events; paired rejected/failed hands-free triggers with `onHandsFreeCancel` and failed `beginPttRecording` starts with `'aira-ptt-recording-stop'`.
- [`frontend/src-tauri/src/ipc.rs`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src-tauri/src/ipc.rs): Added `should_emit_wake_word_ipc_error()` tolerating initial sidecar startup (`50 * 150ms`), marked IPC errors `recoverable: true`, added `[WakeWordIPC]` rate-limited 2-second frame/score telemetry + startup wait/connect logs, and stabilized `test_execute_loopback_http_request_chunked_and_errors`.
- [`backend/app/services/wake_word.py`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/services/wake_word.py): Preserved existing working-copy trigger diff while adding `[WakeWordDiag]` state transition logs (`configure`, `set_muted`, cooldown expiry), rate-limited `disabled`/`muted` skip diagnostics, and 2-second `inference_window` peak-score scalar logs (zero PCM bytes logged).
- [`frontend/src/test/app_voice_flow.test.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/test/app_voice_flow.test.tsx): Added 7 integration tests covering delayed `checkHealth()` startup gating, recoverable IPC recovery, `'prompt' -> 'granted'` permission change retry, transient mute modal save protection, repeated hands-free turns + empty STT handling, `Stop` abort cleanup, and `Cancel` / handoff cleanup.
- [`frontend/src/test/useWakeWordListener.test.ts`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/test/useWakeWordListener.test.ts): Added unit test for `onRecoverableError` routing on `aira-wake-word-ipc-error`.
- [`backend/tests/test_voice_wakeword.py`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/tests/test_voice_wakeword.py): Added `test_wake_word_diagnostics_log_transitions_without_raw_audio`.

---

## 3. Before / After Behavior

| Scenario | Before Fix | After Fix |
| :--- | :--- | :--- |
| **App launch with Wake Word saved ON** | Starts capturing audio immediately before sidecar boots -> 5 `"Sidecar is not running"` errors -> permanently disables Wake Word | Stays paused cleanly (`paused=true`) until `backendOnline === true` AND `updateWakeWordConfig` confirms `state=idle_listening`; Rust startup tolerates boot delay |
| **Transient sidecar/IPC disconnect** | Flips `wakeWordSettings.enabled = false` + calls `toggleWakeWord({ enabled: false })`; never recovers | Keeps user opt-in intact, releases mic (`paused=true`), auto-retries after `checkHealth()`, re-syncs backend, clears error & resumes |
| **Permission `prompt` at startup** | Returns early without listener; stays Off even after user grants permission later | Monitors `Permissions API` `'change'` event and retries verification automatically when granted |
| **Saving Settings modal during TTS/PTT** | Saves transient `isMuted: true` into `localStorage` | Separates `userMutedPrefRef` from `wasAutoMutedForPlaybackRef`; `localStorage` preserves user's true unmuted preference |
| **STT transition after hands-free speech** | Wake-word mic could briefly reopen between `recording` -> `streaming` | `isPttTranscribing` keeps Wake Word paused seamlessly across `TRANSCRIBING -> AI_THINKING -> AI_SPEAKING` |
| **Diagnostics** | Silent `< 0.50` scores & unlogged IPC drops | Rate-limited 2s logs across React (`[AiraWakeWord]`), Rust (`[WakeWordIPC]`), and Python (`[WakeWordDiag]`) |

---

## 4. Model & Synthetic Multi-Accent / Distance Evaluation (Step 4)

Without modifying `hey_aira.onnx` or thresholds, streaming 80 ms frame evaluation (`eval_wakeword_speech.py` in `.venv`) measured:
- **US Piper (`en_US-libritts_r-medium`) `"Hey Aira"`:** `0.9872` (0.3 m near), `0.9952` (0.6 m laptop, SNR 20 dB), `0.9814` (1.0 m, SNR 15 dB), `0.9880` (1.5 m, SNR 12 dB), `0.9991` (slow 1.15x), `0.9284` (`"Hey... Aira"` 1.25x), `0.9970` (fast 0.85x).
- **Indian Phonology (`hi_IN-rohan-medium` Devanagari):**
  - `"हे आइरा"` (`Aa-ee-ra` vowel): **`0.8905`** (DETECTS cleanly `>= 0.50`).
  - `"हे ऐरा"` (`Ai-ra` `/ɛː/` vowel, common Indian-English pronunciation variant): **`0.0056`** (MISSES).
- **Unseen Formant Voices (`eSpeak NG` `en-in`, `en-us`, `en-gb`):** **`0.0000 – 0.0011`** across all tested variants.
- **Negatives (`"Hey Sara"`, `"Hey Alexa"`):** **`0.0004` / `0.0001`**.

**Engineering Assessment:** Lowering the `0.50` threshold cannot fix out-of-distribution `0.0056` or `0.0011` scores. If live Dell microphone diagnostics (`[WakeWordDiag] inference_window`) show peak scores consistently below `0.15` for the owner's natural `"Hey Aira"` voice, a separate proposal to collect ~20–30 natural human voice samples (including `"Ai-ra"` / `"Eye-ra"` variants) and retrain `hey_aira.onnx` is recommended.

---

## 5. Automated Verification Results

| Check | Command | Result | Details |
| :--- | :--- | :--- | :--- |
| **Frontend Tests** | `npx vitest run` | **PASS** | **9 test files passed, 83 tests passed (0 failed)** (`useWakeWordListener`, `app_voice_flow`, `voice_ptt`, `wakeWordResampler`, `useAudioPlayer`, `ChatInput`, `MessageBubble`, `Sidebar`, `App`) |
| **TypeScript** | `npx tsc --noEmit` | **PASS** | 0 errors |
| **Production Build** | `npm run build` | **PASS** | `vite build` built `dist/` cleanly in 11.00s |
| **Rust Check & Tests** | `cargo check && cargo test` | **PASS** | 0 errors, **17 passed, 0 failed** (with MSVC `vcvars64.bat`); 2 pre-existing `dead_code` warnings in `src/ipc.rs` (`AudioFrame.seq_id`, `WakeWordStreamState::reset_for_restart`) and Windows OneDrive hardlink/incremental GC warnings |
| **Backend Tests** | `.venv\Scripts\pytest.exe backend/tests/test_voice_wakeword.py backend/tests/test_voice_stt.py backend/tests/test_api_chat_stream.py -v` | **PASS** | **38 passed in 36.13s (0 failed)** (`12` wake-word + `21` STT + `5` chat stream) |

---

## 6. Live Windows `npx tauri dev` Startup Check & User Checklist

`npx tauri dev` was launched and verified on Windows (`task-8111`, currently running cleanly for immediate physical voice testing):
- Sidecar bootstrapped on dynamic loopback port `54530`, SQLite initialized, Ollama `http://127.0.0.1:11434/api/tags` returned `200 OK`.
- `hey_aira.onnx` (`sha256: ef8b1db48be9a75de3645e6b1ed9cd606108cef0fb63987442cf70feef4ca8c7`) loaded cleanly.
- Backend immediately transitioned `disabled -> idle_listening` (`engine_type=REAL_MODEL`, `threshold=0.50`, `is_muted=False`).
- Persistent Rust worker connected (`[WakeWordIPC] Connected persistent HTTP/1.1 transport to sidecar port 54530`) and streamed `25–26` PCM frames per 2s window (`dropped_frames=0`, `reconnects=0`, `ipc_errors=0`, `queue_len=0`, `buffer_sec=2.48`).

### Physical Microphone Acceptance Checklist (User Interaction Required)

If Testing in Settings: open Settings (gear icon) once to confirm **"Enable Wake-Word Detection"** is ON with **Balanced** sensitivity (`0.50`), then perform the checks in the open Aira desktop window:

1. **Startup & Auto Wake Word:** Confirm top-right header shows **Online**, `qwen2.5:3b`, and the pulsing **Hey Aira** pill (if launching fresh: `cd frontend && npx tauri dev` after opening VS Build Tools environment or Dev Prompt).
2. **Wake Detection:** Without clicking anything, say `"Hey Aira"` naturally at ~0.4–0.6 m. Watch terminal logs (`[WakeWordDiag] inference_window ... peak_score=...`) — if missed, note the logged `peak_score` (and retry slightly closer to `"Hey Eye-ra"` cadence to distinguish model pronunciation sensitivity).
3. **Greeting Playback:** Confirm chime plays (if enabled) and Aira speaks `"Hi Madhu! How can I help you?"`.
4. **Automatic Question Recording:** Confirm **"Listening..."** opens right after greeting ends (without TTS triggering a false self-wake).
5. **Question & Auto-Submit:** Ask e.g. `"What is the capital of France?"` and pause ~1.7s. Confirm **Listening -> Transcribing -> Automatic Send** without pressing Enter or Send.
6. **Spoken Answer:** Confirm `qwen2.5:3b` streams answer and local Piper TTS speaks it aloud cleanly.
7. **Second Consecutive Turn:** Within 5 seconds after TTS finishes speaking the answer, confirm Listening re-opens automatically and ask `"What is its population?"` without saying `"Hey Aira"` or clicking.
8. **Return to Wake Listening:** After the 2nd answer finishes speaking, remain silent for >5 seconds; confirm the Follow-Up recorder closes quietly with zero error banner and the pulsing **Hey Aira** pill resumes.
9. **Manual PTT Fallback:** Click the mic button manually, speak a short phrase, wait ~1.7s -> confirm transcript fills the input box **without auto-submitting**.
10. **Stop & Cancel:** Click **Stop** during an AI response / **Cancel** during recording -> confirm clean stop and return to **Hey Aira** listening.
