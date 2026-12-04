# AIRA AI — FINAL WAKE WORD FAILURE INVESTIGATION REPORT
## Strict Read-Only Code Audit

**Final Determination:** **`ROOT CAUSE NOT CONFIRMED`**  
*(While a concrete **Startup Sidecar-Boot Race** defect, an unguarded `isPttHandoffPending` lock risk, and synthetic classifier cadence/distance sensitivity [`G1-03 = 0.0395` on paused English `"Hey... Aira"`, `G4-03 = 0.3744` at 2 m] are directly proven by source inspection and test artifacts, the repository currently emits zero runtime diagnostics for `WakeWordService.state`, live PCM frame delivery/drops, or sub-threshold inference scores `< 0.50`. Therefore, which exact transition fails on inconsistent physical `"Hey Aira"` utterances cannot be confirmed from existing logs alone without live runtime telemetry.)*

---

## 1. Executive Summary

Aira AI launches cleanly on Windows (`Online`, `qwen2.5:3b` ready, Manual PTT + Faster-Whisper STT + Ollama functional), and previously triggered once at `score=0.92 >= 0.50`, yet does **not** consistently detect `"Hey Aira"` during real physical microphone testing (so `"Hi Madhu! How can I help you?"` and automatic conversation capture do not start when missed).

Strict read-only inspection across commit `73e181c` established:
1. **Confirmed Defect (Suspected Cause A — Sidecar Startup Race):** [`App.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L211-L290) sets `wakeWordSettings.enabled = true` on mount *before* `backendOnline === true`, and `paused` does not include `!backendOnline`. Rust's [`start_wake_word_worker`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src-tauri/src/ipc.rs#L510-L524) hits 5 `"Sidecar is not running"` errors (~500 ms), emits `'aira-wake-word-ipc-error'`, and React's [`handleWakeWordError`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L197-L208) silently disables Wake Word (`enabled = false`, zero auto-recovery) while still invoking `api.toggleWakeWord({ enabled: false })` (which still prints `OpenWakeWordEngine` initialization logs on the backend).
2. **Clarification on `0.1629` Score & Model Sensitivity (Suspected Cause B):** Direct transcription verification in `.venv` (`task-7908`) proved Piper's Hindi voice (`hi_IN-rohan-medium`) mispronounced Latin text `"Hey Aira"` as **`"Hey, aye."`** (`1.14s`) vs English Piper **`"Hey, Ira."`** (`0.84s`). Thus `0.1629` (`task-7883`) and `0.0201` (`G5-01`) came from an **invalid cross-script TTS test artifact**, NOT representative Indian-English speech. However, **real acoustic fragility in `hey_aira.onnx` IS evidenced** in US-English audit results ([`step_13_10_audit_results.json`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/tests/step_13_10_audit_results.json#L39-L55,L381-L397)): slow cadence `G1-03` (`"Hey... Aira"`, `1.25x`) scored **`0.0395`** and 2 m far-field `G4-03` scored **`0.3744`** (below `0.50`) because [`wake_word_trainer.py`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/services/wake_word_trainer.py#L180-L203) trained purely on synthetic Piper samples with zero natural human speakers.
3. **Missing Runtime Diagnostics:** Neither `useWakeWordListener.ts`, `ipc.rs`, nor `wake_word.py` logs active state, live frame throughput/drops, or ONNX scores `< 0.50` (`wake_word.py:369` logs only when `score >= threshold`).

---

## 2. Git Status and Existing Modifications

Checked on commit `73e181c`:
- **Branch:** `feature/sprint-dashboard-wakeword`
- **HEAD Commit:** `73e181c` (`2nd commit`)
- **Working Tree Status Before Report Creation:** `nothing to commit, working tree clean` (`git diff --name-only` empty; all prior code and earlier report files were already committed in `73e181c`).
- **Files Created/Modified by This Investigation:** Only this standalone read-only report `AIRA_FINAL_WAKE_WORD_ROOT_CAUSE_REPORT.md` (zero edits to source, config, env, `hey_aira.onnx`, thresholds, permissions, Tauri capabilities, dependencies, UI, or existing tests).

---

## 3. Complete Wake-Word Source-Code Lifecycle (Stages 1–18)

| # | Stage | File, Function & Lines | Exact Events / Payloads / State Values | Expected vs Actual Behavior & Error Handling | Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **1** | **App Startup** | [`App.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L16-L106) | `wakeWordSettings.enabled = false` initially; `savedWakeWordPrefRef` reads `localStorage['aira_wakeword_settings']` | Safe initial OFF state prevents unprompted mic capture before preference validation. | Verified (Vitest + code) |
| **2** | **Saved Pref Restore** | [`App.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L227-L307) (`verifyAndRestoreWakeWord`) | Reads `savedPref.enabled`, checks permissions + `getUserMedia`, calls `setWakeWordSettings(savedPref)` | **Defect:** Runs on mount before sidecar readiness; fires un-awaited `api.updateWakeWordConfig(...).catch(() => {})`, swallowing early errors. | Verified by code inspection |
| **3** | **Mic Permission Verify** | [`App.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L244-L278) | `permissions.query({ name: 'microphone' })` + `getUserMedia({ audio: true })` | If `'denied'` or error, disables saved pref & shows banner. If `'prompt'`, returns early leaving `enabled=false` without prompting or retrying. | Verified (Vitest + code) |
| **4** | **Sidecar Startup & Readiness** | [`main.rs`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src-tauri/src/main.rs#L35-L65), [`App.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L326-L396) (`loadBackendState`) | `GET /health` via `checkHealth()`, then `setBackendOnline(true)` and syncs `updateWakeWordConfig` (`lines 368-375`) | Polls every `750 ms` up to 20 attempts. Python sidecar takes ~1–2 s before `READY` + FastAPI ready. | Verified (live logs + code) |
| **5** | **Wake Word Engine Init** | [`wake_word.py`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/services/wake_word.py#L158-L204,L423-L435) (`OpenWakeWordEngine.initialize`, `get_wake_word_service`) | Loads `hey_aira.onnx` (CPU ONNX); computes SHA256 | Lazy singleton initialized on *any* `/wake-word/*` request—even `toggleWakeWord({ enabled: false })`! Falls back to `MockWakeWordEngine` on load error. | Verified (live logs + pytest) |
| **6** | **AudioWorklet Init** | [`useWakeWordListener.ts`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/hooks/useWakeWordListener.ts#L345-L433), [`wakeWordWorklet.ts`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/audio/wakeWordWorklet.ts#L204-L372) | `activeCaptureEnabled = enabled && !paused`; loads `blob:` URL worklet | Rejects sample rates not in `{44100, 48000, 96000}`; resumes `'suspended'` `AudioContext`; connects `micSource -> workletNode`. | Verified (Vitest) / Inferred (WebView2 live) |
| **7** | **Mic Audio Capture** | [`useWakeWordListener.ts`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/hooks/useWakeWordListener.ts#L360-L392) | `getUserMedia({ audio: { channelCount: 1, echoCancellation: false, noiseSuppression: false, autoGainControl: false } })` | Dedicated raw stream; attaches `ended` track handler (`onError`). No constraint fallback if hardware rejects `channelCount: 1`. | Verified (mocked Vitest) / Unverified (live telemetry) |
| **8** | **Resampling to 16 kHz** | [`wakeWordWorklet.ts`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/audio/wakeWordWorklet.ts#L257-L357) (`process`) | Mono mixdown -> 6th-order Chebyshev Type II SOS -> linear interp to 16 kHz Int16 -> `1,280`-sample `FRAME` (`sequenceId++`) | Transfers `[frameCopy.buffer]` ownership cleanly; drops frames if `this.isMuted`. | Verified (DSP math tests) |
| **9** | **Audio Frame Tauri IPC** | [`useWakeWordListener.ts`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/hooks/useWakeWordListener.ts#L439-L463), [`ipc.rs`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src-tauri/src/ipc.rs#L66-L128,L259-L277) (`stream_wake_word_chunk`) | `invoke('stream_wake_word_chunk', { pcmBase64, sequenceId })` | Skips send if `isMutedRef \|\| isAcousticMutedRef`; Rust drops >4 queued frames (`need_reset=true`); 3 consecutive invoke failures stop pipeline. | Verified (Rust + Vitest mocks) |
| **10** | **Rust Wake Word Worker** | [`ipc.rs`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src-tauri/src/ipc.rs#L492-L608) (`start_wake_word_worker`) | HTTP/1.1 keep-alive `POST /api/v1/voice/wake-word/detect` `{ audio_base64, reset_buffer }`, 2500 ms read timeout | Reconnects cleanly on idle EOF (`line 593`). **Defect (`510-524`):** 5× `"Sidecar is not running"` (~500 ms) emits `"aira-wake-word-ipc-error"` and disables frontend listener! | Verified (code inspect) |
| **11** | **Python Wake Word Inference** | [`voice.py`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/api/v1/voice.py#L287-L327), [`wake_word.py`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/services/wake_word.py#L335-L383) | `asyncio.to_thread` -> `WakeWordService.process_chunk_with_score` under `RLock` | If `state == DISABLED` or `is_muted`: returns `(False, 0.0)` without invoking ONNX! Else pushes to 2.5 s ring buffer and calls engine. | Verified (pytest) |
| **12** | **ONNX Input & Output** | [`wake_word.py`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/services/wake_word.py#L214-L240) (`process_frame`) | `np.frombuffer(..., int16)` -> `AudioFeatures(audio_data)` -> `get_features(16)` `(batch, 16, 96)` -> ONNX `[batch, 1]` | Clamps score `[0.0, 1.0]`. Zero runtime score logging below threshold. | Verified (`.venv` ONNX probe + pytest) |
| **13** | **Threshold Comparison** | [`wake_word.py`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/services/wake_word.py#L270-L276,L358-L382) | `LOW=0.70`, `BALANCED=0.50`, `HIGH=0.30`; `cooldown_seconds=2.5` (`_last_trigger_monotonic=None` initially) | `score >= threshold` triggers once (`state=TRIGGERED`), logs `Wake word detected (score=... >= ...)`, invokes callbacks, resets engine. Cooldown does NOT block 1st trigger. | Verified (pytest) |
| **14** | **Detection Event Emission** | [`voice.py`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/api/v1/voice.py#L318-L324), [`ipc.rs`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src-tauri/src/ipc.rs#L567-L583) | JSON `{ detected, score, threshold, state, buffer_seconds }` -> `app.emit("aira-wake-word-detected", val)` | Requires `core:default` in [`capabilities/default.json`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src-tauri/capabilities/default.json#L6-L8) (present). | Verified (prior `0.92` live test + code) |
| **15** | **React Event Listener** | [`useWakeWordListener.ts`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/hooks/useWakeWordListener.ts#L178-L257) | Subscribes on mount (`[]`-stable `handleTrigger` & `stopAudioPipeline`) to `'aira-wake-word-detected'` & `'aira-wake-word-ipc-error'` | Registered before capture starts; catches `listen()` rejections cleanly. | Verified (Vitest + code) |
| **16** | **`handleWakeWordTrigger()`** | [`App.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L119-L195) | Guards re-entry via `isHandlingWakeTriggerRef`; sets `isWakeGreetingActive=true` | Prepends greeting bubble `"Hi Madhu! How can I help you?"`, speaks via `playAndWait`. | Verified (Vitest) |
| **17** | **Greeting TTS Playback** | [`useAudioPlayer.ts`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/hooks/useAudioPlayer.ts#L188-L282) (`playAndWait`) | `POST /api/v1/voice/synthesize` -> Web Audio decode + `source.start(0)` | Resolves `true` on `onended`; `false` on error/stop (App waits 250 ms fallback if `false`, 350 ms echo decay if `true`). | Verified (Vitest + prior live TTS) |
| **18** | **Auto Mic Handoff** | [`App.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L166-L194), [`VoiceControls.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/components/VoiceControls.tsx#L88-L108) | Sets `isPttHandoffPending=true`, clears `isWakeGreetingActive=false`, dispatches `'aira-trigger-voice-recording'` `{ source: 'hands_free', initialSilenceTimeoutMs: 8000 }` | **Risk:** If `VoiceControls` ignores event (`disabled \|\| isRecording \|\| isTranscribing`), `isPttHandoffPending` stays `true` forever, keeping `wakeWordListener` paused indefinitely. | Verified (Vitest + code) |

---

## 4. Confirmed Root Cause(s) vs Ruled-Out / Partial Causes (Suspected Causes A–E)

### Confirmed Code Defects Established Against Current Files (`73e181c`)
- **Suspected Cause A (`Sidecar Startup Race` — CONFIRMED PRESENT):** [`App.tsx:281`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L281) sets `wakeWordSettings.enabled = true` immediately on mount when mic permission succeeds, while `paused` ([`App.tsx:211-224`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L211-L224)) does **not** include `!backendOnline`. Rust's [`ipc.rs:510-524`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src-tauri/src/ipc.rs#L510-L524) counts 5 `"Sidecar is not running"` errors (~500 ms) and emits `"aira-wake-word-ipc-error"`. [`handleWakeWordError`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L197-L208) permanently disables Wake Word for the session (`enabled: false`) and calls `api.toggleWakeWord({ enabled: false })`—generating healthy backend ONNX initialization logs even though `WakeWordService.state` sits in `DISABLED`.
- **Secondary Startup Defect:** `permissions.query({ name: 'microphone' })` `'prompt'` early-return (`App.tsx:258-262`) aborts restore leaving `enabled = false` without prompting or retrying.

### Re-Evaluation of Causes B–E
- **Suspected Cause B (`Wake Word Model Accuracy` — PARTIALLY CONFIRMED FRAGILITY; `0.1629` INVALID ARTIFACT):** Synthetic acoustic audit data proves `hey_aira.onnx` drops sharply on slow pauses (`G1-03 = 0.0395`) and 2 m distance (`G4-03 = 0.3744`), whereas the `0.1629` test score was an invalid cross-script Hindi-voice pronunciation test (`"Hey, aye."`). See Section 9.
- **Suspected Cause C (`Microphone & Audio Pipeline` — NO STATIC CONTRACT DEFECT FOUND; LIVE UNVERIFIED):** DSP, `AudioWorklet`, and single-mic PTT teardown/restart (`useWakeWordListener.ts:345-537`) align cleanly by contract, except: (1) unguarded `isPttHandoffPending` stalls `paused = true` forever if `VoiceControls` rejects `'aira-trigger-voice-recording'`; (2) real Dell mic hardware behavior/frame rates remain unlogged live.
- **Suspected Cause D (`Rust IPC & Event Forwarding` — PARTIALLY RULED OUT AFTER BOOT):** Beyond the startup boot race (`ipc.rs:510-524`), queue cap (max 4 frames), 2500 ms keep-alive timeout, idle EOF reconnect (`ipc.rs:593`), and `"aira-wake-word-detected"` emission match React cleanly.
- **Suspected Cause E (`React Listener & State Management` — STALE CLOSURE RULED OUT; TRANSIENT MUTE & ERROR RECOVERY DEFECTS CONFIRMED):** Event listeners use `[]`-stable refs (`onTriggerRef`, `onErrorRef`)—no stale closure bug. However, [`handleWakeWordError`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L197-L208) has no auto-recovery, and [`handleSaveWakeWordSettings`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L704-L718) can persist transient `isMuted: true` into `localStorage` if saved while auto-muted.

---

## 5. Exact Failing Transition & Contributing Factors

Confirmed code-level failing transitions:
1. **`verifyAndRestoreWakeWord()` (`App.tsx:281`) -> `start_wake_word_worker()` (`ipc.rs:510-524`) -> `handleWakeWordError()` (`App.tsx:197-208`):** Un-gated startup audio streaming hits the booting sidecar -> 5 consecutive IPC errors -> silent session disablement of Wake Word before `loadBackendState()` marks `Online`.
2. **`OpenWakeWordEngine.process_frame()` -> Threshold Check (`score >= 0.50`, `wake_word.py:361`):** Zero real human voice training data + cadence/distance drop-off (`G1-03 = 0.0395`, `G4-03 = 0.3744`) -> silent sub-threshold scores `< 0.50` with zero diagnostic logging.
3. **Unhandled `'aira-trigger-voice-recording'` (`VoiceControls.tsx:90`) -> `isPttHandoffPending` (`App.tsx:167, 218`):** Permanently pauses `useWakeWordListener` if trigger occurs while `disabled || isRecording || isTranscribing`.

*(Because runtime logs omit `WakeWordService.state`, live frame counts, and sub-threshold scores `< 0.50`, which exact transition fired during each failed live `"Hey Aira"` utterance cannot be confirmed without live diagnostic telemetry.)*

---

## 6. AudioWorklet & PCM Resampling Verification

- **Sample Rates:** [`wakeWordWorklet.ts`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/audio/wakeWordWorklet.ts#L204-L372) restricts `SUPPORTED_SAMPLE_RATES` to `{44100, 48000, 96000}` and constructs an inline `blob:` `AudioWorkletProcessor` (`WakeWordIngestionProcessor`).
- **DSP Chain:** Multi-channel input mixes down to mono -> 6th-order Chebyshev Type II SOS anti-aliasing filter -> linear interpolation via `StreamingAudioResampler` to 16 kHz Int16 -> emitted in `1,280`-sample (`80 ms`) frames (`sequenceId++`) with transferred `ArrayBuffer`.
- **Gap:** `useWakeWordListener.ts:360-392` requests `{ channelCount: 1, echoCancellation: false, noiseSuppression: false, autoGainControl: false }` with no fallback constraint retry if a Windows driver rejects `channelCount: 1`, and zero live frame throughput/RMS telemetry is logged in production.

---

## 7. Tauri IPC & Rust Worker Inspection

- **Command Contract:** [`stream_wake_word_chunk`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src-tauri/src/ipc.rs#L66-L128,L259-L277) receives `{ pcmBase64, sequenceId }` and caps the bounded queue at `4` frames (`2560`-byte chunks; drops set `need_reset=true`).
- **Worker Loop:** [`start_wake_word_worker`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src-tauri/src/ipc.rs#L492-L608) maintains an HTTP/1.1 keep-alive connection with `2500 ms` read timeout, cleanly reconnects on idle EOF (`line 593`), and emits `"aira-wake-word-detected"` (`lines 580-582`) under `core:default` capability ([`capabilities/default.json`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src-tauri/capabilities/default.json#L6-L8)).
- **Confirmed Defect (`lines 510-524`):** When `supervisor.get_endpoint_and_token()` returns `Err(err_msg)` during sidecar startup, `consecutive_failures >= 5` emits `"aira-wake-word-ipc-error"` (`{ "reason": err_msg }`), killing frontend capture prematurely.

---

## 8. Backend WakeWordService & Endpoint Inspection

- **State & Mute Gating (`wake_word.py:260, 341-342`):** Initial state is `WakeWordState.DISABLED`. `process_chunk_with_score` returns `(False, 0.0)` immediately without running ONNX whenever `self.state == WakeWordState.DISABLED` or `self.is_muted` is `True`.
- **Thresholds & Cooldown (`wake_word.py:270-276, 358-382`):** `LOW=0.70`, `BALANCED=0.50`, `HIGH=0.30`; `cooldown_seconds=2.5` (`_last_trigger_monotonic=None` initially, so cooldown never suppresses the first detection).
- **Silent Misses & Misleading Logs (`wake_word.py:369` & `voice.py`):** Only detections (`score >= threshold`) emit logs (`Wake word detected (score=... >= ...)`). Meanwhile, `get_wake_word_service()` initializes `OpenWakeWordEngine` even when called by `toggleWakeWord({ enabled: false })`, printing healthy initialization logs despite `DISABLED` state.

---

## 9. Model Integrity, Input Tensor Contract & Synthetic vs Acoustic Evaluation

- **Model SHA256 (Verified on `73e181c`):** `ef8b1db48be9a75de3645e6b1ed9cd606108cef0fb63987442cf70feef4ca8c7` on `backend/app/resources/models/hey_aira.onnx`.
- **ONNX Tensor Contract (Verified via `.venv`):** `INPUTS: [('input', ['batch', 16, 96], 'tensor(float)')]`, `OUTPUTS: [('output', ['batch', 1], 'tensor(float)')]`. `OpenWakeWordEngine.process_frame` (`wake_word.py:214-240`) feeds `16 kHz` `int16` chunks to `AudioFeatures`, requests `get_features(16)` `(1, 16, 96)`, and clamps output to `[0.0, 1.0]`.
- **Verification of `0.1629` Score:** Read-only Whisper transcription (`task-7908`) confirmed Piper `hi_IN-rohan-medium` rendered `"Hey Aira"` as **`"Hey, aye."`** (`1.14s`) rather than English Piper **`"Hey, Ira."`** (`0.84s`). Both `0.1629` (`task-7883`) and `G5-01` (`0.0201` in [`step_13_10_audit_results.json`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/tests/step_13_10_audit_results.json)) tested corrupted Hindi-voice phoneme output, NOT valid Indian-English speech.
- **Confirmed Acoustic Fragility:** Valid US-English synthetic runs in `step_13_10_audit_results.json` hit `0.9938 / 0.9922` clean (`task-7883`, Gaussian noise `0.0000`), yet dropped to **`0.0395`** on paused slow cadence (`G1-03`: `"Hey... Aira"`, `1.25x`) and **`0.3744`** at `2 m` distance (`G4-03`) because [`wake_word_trainer.py`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/services/wake_word_trainer.py#L180-L203) trained purely on synthetic TTS with zero human speakers.

---

## 10. Frontend React State, Microphone Ownership & Event Lifecycle

- **Single Mic Ownership & Pauses (`App.tsx:211-224`):** `paused: isPttRecording || isWakeGreetingActive || isHandsFreeSpeaking || isPttHandoffPending || isStreaming`. Missing `!backendOnline` allows capture before sidecar readiness.
- **Permission Check (`App.tsx:244-263`):** `'prompt'` returns early without prompting or scheduling retry.
- **PTT Handoff Lock (`App.tsx:167, 677` vs `VoiceControls.tsx:90`):** `App.tsx` sets `isPttHandoffPending=true` and clears it inside `handlePttStart` (`line 677`); if `VoiceControls` ignores `'aira-trigger-voice-recording'` while `disabled || isRecording || isTranscribing`, `isPttHandoffPending` remains stuck `true`.
- **Transient Mute Leakage (`App.tsx:704-718`):** Saving settings in `WakeWordModal` while transiently auto-muted can persist `isMuted: true` into `localStorage['aira_wakeword_settings']`.

---

## 11. Automated Test Results & Coverage Limitations (Observed on `73e181c`)

- **Frontend Vitest (`cd frontend; npx vitest run src/test/useWakeWordListener.test.ts src/test/wakeWordResampler.test.ts src/test/app_voice_flow.test.tsx src/test/voice_ptt.test.tsx`):** **4 test files, 51 passed (0 failed)**.
  - *Limitation:* Mocks Web Audio and `@tauri-apps/api/*`; `app_voice_flow.test.tsx` resolves `api.checkHealth()` synchronously in its mock, completely masking the real sidecar startup boot race!
- **Backend Pytest (`.venv\Scripts\pytest.exe backend/tests/test_voice_wakeword.py -v`):** **11 passed in 26.40s (0 failed)**.
  - *Limitation:* Uses synthetic zero/sine/mock frames; does not evaluate real multi-speaker human microphone audio continuously.

---

## 12. Physical Windows Verification Gaps & Missing Diagnostics

No existing runtime logs on disk record:
1. Live Windows Dell microphone PCM amplitude/RMS, sample rate negotiation, or `Worklet -> invoke` frame counts.
2. Rust `start_wake_word_worker` queue depths, dropped frames (`need_reset=true`), or startup error counts during real `npx tauri dev` launches.
3. Live backend `WakeWordService.state`, `is_muted`, and raw `hey_aira.onnx` frame scores `< 0.50` while speaking `"Hey Aira"`.

Without those runtime metrics, the physical failure mode cannot be attributed cleanly between (a) the startup race disabling wake-word before speaking vs (b) natural human speech scoring `< 0.50`.

---

## 13. Minimal Proposed Fixes (Not Implemented — Awaiting Approval)

1. **Fix Startup Boot Race, Handoff Lock & Modal Mute Leakage (`frontend/src/App.tsx`, `frontend/src-tauri/src/ipc.rs`):**
   - Include `!backendOnline` in `paused` (`App.tsx:214`) so audio frames do not stream before `checkHealth()` succeeds and `loadBackendState()` calls `updateWakeWordConfig`.
   - In `ipc.rs` `start_wake_word_worker`, avoid counting initial `"Sidecar is not running"` errors before first sidecar readiness toward the 5-error `"aira-wake-word-ipc-error"` fatal emit.
   - Strip transient auto-mute state when persisting `WakeWordModal` settings, and add a timeout/fallback reset for `isPttHandoffPending` if `VoiceControls` rejects `'aira-trigger-voice-recording'`.
2. **Add Rate-Limited Non-Persisted Wake-Word Diagnostics (`useWakeWordListener.ts`, `ipc.rs`, `wake_word.py`):**
   - Log state transitions (`IDLE_LISTENING`, `DISABLED`, `MUTED`, `TRIGGERED`), frame counters (`frames_sent`, `dropped_frames`, `reset_buffer`), and peak scalar ONNX scores per `~1.5–2 s` window when `score >= 0.05` (no raw audio persisted) so real physical testing measures exact confidence levels for `"Hey Aira"`.

---

## 14. Risks, Regression Impact & Verification Plan

- **Risks / Regression Impact:**
  - Gating `useWakeWordListener` on `!backendOnline` delays initial wake-word mic startup by ~1–2 s until the sidecar reports `Online`; `app_voice_flow.test.tsx` must be checked with both sync and async `checkHealth()` behavior.
  - Diagnostic logging must stay strictly rate-limited (`1.5–2 s` scalar aggregation) so the `12.5 Hz` (`80 ms`) audio cadence never saturates terminal/IPC I/O.
- **Post-Approval Verification Plan:**
  - Run targeted Vitest (`useWakeWordListener`, `wakeWordResampler`, `app_voice_flow`, `voice_ptt`), backend `pytest` (`test_voice_wakeword.py`), and `cargo test` for Rust IPC changes, followed by a physical `npx tauri dev` session speaking `"Hey Aira"` 5–10 times naturally while observing rate-limited peak ONNX scores before deciding on any threshold or model retraining.

---

## 15. Recommended Implementation Order & Final Verification Status

1. Fix the startup `!backendOnline` pause gate, `ipc.rs` startup grace handling, transient `isMuted` persistence guard, and `isPttHandoffPending` safety timeout.
2. Add rate-limited scalar diagnostics across Frontend Worklet IPC -> Rust worker -> Python `WakeWordService`.
3. Add regression tests covering async `checkHealth()` startup gating and startup error tolerance (`app_voice_flow.test.tsx`, `ipc.rs`, `test_voice_wakeword.py`).
4. Run live physical Windows verification via `npx tauri dev` to measure natural-voice `"Hey Aira"` ONNX scores and confirm whether acoustic calibration/model improvement is needed afterward.

**Final Verification Status:** **`ROOT CAUSE NOT CONFIRMED`**
