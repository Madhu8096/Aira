# AIRA AI — WAKE WORD DETECTION FAILURE ROOT CAUSE REPORT

**Final Status:** **`ROOT CAUSE NOT YET CONFIRMED`** *(Two distinct defect paths are confirmed in repository code and model evaluation—**Category 1: Startup Sidecar-Boot Race silently disabling Wake Word while still triggering ONNX init logs**, and **Category 4: Natural/non-US accent acoustic scores below `0.50` (`0.1629` reproduced on Indian-English `"Hey Aira"`)**—but the existing codebase has zero runtime logging of `WakeWordService.state`, IPC frame counts, or sub-threshold scores to prove which one occurred during the failed live test run without adding targeted diagnostic telemetry.)*

---

## 1. Executive Summary

During the latest `npx tauri dev` desktop test on Windows, terminal logs confirmed:
- `Sidecar successfully bootstrapped`
- `Database initialized successfully`
- `Custom wake-word classifier loaded` (`hey_aira.onnx`, SHA256 `ef8b1db48be9a75de3645e6b1ed9cd606108cef0fb63987442cf70feef4ca8c7`)
- `OpenWakeWordEngine initialized successfully`

Yet speaking `"Hey Aira"` produced **no detection**, **no greeting**, and **no hands-free recording**, while **Manual PTT + Faster-Whisper + Ollama worked normally**.

Read-only code tracing across all 5 pipeline stages (`Startup -> Mic Ownership -> AudioWorklet/IPC -> OpenWakeWord Inference -> Event Delivery`) established:

1. **Event forwarding & AudioWorklet DSP are NOT broken (`Categories 2, 3, 5, 6, 7, 8` intact by contract and previously observed `score=0.92 >= 0.50` run):** Tauri capabilities (`core:default`), Rust event emission (`aira-wake-word-detected`), React event subscription, `StreamingAudioResampler` (`44.1 / 48 / 96 kHz -> 16 kHz`), `hey_aira.onnx` tensor contract (`[batch, 16, 96]`), and `OpenWakeWordEngine` `AudioFeatures` execution all match end-to-end.
2. **Confirmed Code Defect — Startup Sidecar-Boot Race (`Category 1: Capture/Service Disabled Silently After Startup`):** When Wake Word was saved `enabled: true` in `localStorage`, [`App.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L281-L289) restores `wakeWordSettings.enabled = true` immediately upon mic verification **before `backendOnline` is `true`**. Because `paused` in [`App.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L211-L224) omits `!backendOnline`, [`useWakeWordListener.ts`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/hooks/useWakeWordListener.ts#L345-L531) immediately streams 80 ms PCM chunks while the Python sidecar is still booting. In [`ipc.rs`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src-tauri/src/ipc.rs#L510-L524), 5 consecutive `"Sidecar is not running"` errors (~500 ms total) emit `"aira-wake-word-ipc-error"`, causing [`handleWakeWordError`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L197-L208) to flip `wakeWordSettings.enabled = false`, stop `AudioWorklet`, and call `api.toggleWakeWord({ enabled: false })`—which **still instantiates `OpenWakeWordEngine` and logs `Custom wake-word classifier loaded` + `OpenWakeWordEngine initialized successfully`** in the terminal even though `WakeWordService.state` is `disabled`!
3. **Confirmed Secondary Risks & Missing Telemetry (`Category 1` UI/Permissions + `Category 4` Sub-Threshold Scores):**
   - [`App.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L244-L263) aborts startup restoration if `navigator.permissions.query({ name: 'microphone' })` reports `'prompt'`.
   - [`App.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L282-L289) does not await `api.updateWakeWordConfig(...)`, leaving `WakeWordService.state = DISABLED` until [`loadBackendState`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L368-L375) succeeds ~750 ms later.
   - Read-only streaming evaluation of `hey_aira.onnx` proved `en_US-libritts_r-medium` scores `0.9938 / 0.9922`, whereas `hi_IN-rohan-medium` (Indian English `"Hey Aira"`) peaks at **`0.1629`**—far below `0.50` (`BALANCED`) and `0.30` (`HIGH`) because the classifier was trained on synthetic TTS rather than diverse human voices. Because neither `wake_word.py`, `ipc.rs`, nor `useWakeWordListener.ts` logs sub-threshold scores or active state transitions, silent misses (`< 0.50`) and `DISABLED`/`MUTED` states produce identical terminal logs.

---

## 2. Current Repository & Branch

- **Repository:** `C:\Users\Dell\OneDrive\Desktop\AiraAI`
- **Git Branch:** `feature/sprint-dashboard-wakeword`
- **Investigation Mode:** Strict Read-Only (zero source, config, model, DB, UI, or test files edited).

---

## 3. Files Inspected

- [frontend/src/App.tsx](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx)
- [frontend/src/hooks/useWakeWordListener.ts](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/hooks/useWakeWordListener.ts)
- [frontend/src/audio/wakeWordWorklet.ts](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/audio/wakeWordWorklet.ts)
- [frontend/src/components/VoiceControls.tsx](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/components/VoiceControls.tsx)
- [frontend/src/components/WakeWordModal.tsx](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/components/WakeWordModal.tsx)
- [frontend/src/hooks/useVoiceRecorder.ts](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/hooks/useVoiceRecorder.ts)
- [frontend/src/hooks/useAudioPlayer.ts](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/hooks/useAudioPlayer.ts)
- [frontend/src-tauri/src/ipc.rs](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src-tauri/src/ipc.rs)
- [frontend/src-tauri/src/main.rs](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src-tauri/src/main.rs)
- [frontend/src-tauri/capabilities/default.json](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src-tauri/capabilities/default.json)
- [frontend/src-tauri/tauri.conf.json](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src-tauri/tauri.conf.json)
- [backend/app/api/v1/voice.py](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/api/v1/voice.py)
- [backend/app/services/wake_word.py](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/services/wake_word.py)
- [backend/app/services/wake_word_trainer.py](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/services/wake_word_trainer.py)
- [backend/tests/test_voice_wakeword.py](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/tests/test_voice_wakeword.py)
- [frontend/src/test/useWakeWordListener.test.ts](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/test/useWakeWordListener.test.ts)
- [frontend/src/test/wakeWordResampler.test.ts](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/test/wakeWordResampler.test.ts)

---

## 4. Exact Startup-to-Detection Lifecycle

1. **Mount Initialization:** [`App.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L44-L100) reads `localStorage.getItem('aira_wakeword_settings')` into `savedWakeWordPrefRef` but initializes `wakeWordSettings.enabled = false` (`paused = false`).
2. **Permission Verification & Early Enable:** [`verifyAndRestoreWakeWord()`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L227-L307) runs immediately on mount `[]`:
   - If `savedPref.enabled === false`: Wake Word remains `OFF` until Settings `Save Preferences` ([`handleSaveWakeWordSettings`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L704-L718)) is clicked.
   - If `savedPref.enabled === true`: queries `navigator.permissions.query({ name: 'microphone' })`. If `'prompt'` or `'denied'`, aborts and keeps `enabled = false`. Otherwise runs a brief `getUserMedia({ audio: true })` probe, stops tracks, sets `setWakeWordSettings(savedPref)` (`enabled = true`) at line 281, and fires an un-awaited `api.updateWakeWordConfig(...)` at lines 282–289.
3. **Sidecar Health & Backend Config Sync:** Independently, [`loadBackendState()`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L326-L396) polls `api.checkHealth()` every `750 ms`. Once online (`setBackendOnline(true)`), lines 368–375 sync `api.updateWakeWordConfig(...)` if `wakeWordSettingsRef.current.enabled` is still `true`.
4. **Wake-Word Pipeline Startup:** Whenever `activeCaptureEnabled = enabled && !paused` flips `true`, [`useWakeWordListener`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/hooks/useWakeWordListener.ts#L345-L537) opens `getUserMedia`, starts `AudioContext` + `AudioWorkletNode`, unmutes Rust queue (`mute_wake_word_stream(false)`), and streams 2,560-byte PCM frames via `stream_wake_word_chunk`.
5. **Detection & Handoff:** Rust worker `start_wake_word_worker` ([`ipc.rs`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src-tauri/src/ipc.rs#L492-L608)) posts frames to `/api/v1/voice/wake-word/detect`. If `detected: true`, Rust emits `"aira-wake-word-detected"` -> [`useWakeWordListener.ts`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/hooks/useWakeWordListener.ts#L186-L192) invokes `handleTrigger()` -> [`App.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L119-L195) (`handleWakeWordTrigger`) plays greeting TTS and starts hands-free recording after 350 ms.

---

## 5. Microphone Permission and Ownership Findings

| State / Owner | Location & Lines | Observed Behavior & Evidence |
| :--- | :--- | :--- |
| **`wakeWordSettings.enabled`** | [`App.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L90-L100), [`#L197-L208`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L197-L208), [`#L227-L307`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L227-L307) | Defaults `false` on mount. Flips `true` either in `verifyAndRestoreWakeWord()` (line 281) or Settings save (line 710). **Disabled immediately (`enabled = false`) by `handleWakeWordError()`** if `ipc-error` arrives during startup before sidecar readiness. |
| **Listener `paused` flag** | [`App.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L211-L224) | `paused = isPttRecording \|\| isWakeGreetingActive \|\| isHandsFreeSpeaking \|\| isPttHandoffPending \|\| isStreaming`. **Crucial omission:** Does NOT pause while `!backendOnline`, letting audio frames fail against unstarted sidecar. |
| **`isWakeGreetingActive`** | [`App.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L103,125,169) | Starts `false`; set `true` only inside `handleWakeWordTrigger`; reset `false` in `finally`. Cannot stall unless trigger ran. |
| **`isPttHandoffPending`** | [`App.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L105,167,677) | Starts `false`; set `true` when greeting/reply ends; cleared by `handlePttStart` (`VoiceControls` dispatch), `handleAutoSubmitTranscript`, `handleHandsFreeSessionEnd`, or `handleStop`. **Potential trap:** If [`VoiceControls.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/components/VoiceControls.tsx#L90) ignores `aira-trigger-voice-recording` when `isRecording \|\| isTranscribing \|\| disabled`, `isPttHandoffPending` stays `true` indefinitely. |
| **`handsFreeAbortRef`** | [`App.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L113,124,522,622) | Starts `false`; set `true` only on `handleStop`; reset on new trigger or send. Does not pause `useWakeWordListener`. |
| **Manual PTT & Mic Tracks** | [`useWakeWordListener.ts`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/hooks/useWakeWordListener.ts#L314-L367), [`VoiceControls.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/components/VoiceControls.tsx#L111-L118) | When `paused === false && enabled === true`, `useWakeWordListener` opens its own `getUserMedia` stream (`channelCount: 1`, no AEC/NS/AGC). Manual PTT stops `wakeWordListener` via `aira-ptt-recording-start` + `isPttRecording=true`, and cleanup dispatches `aira-ptt-recording-stop`, cleanly re-enabling `startAudioPipeline()` afterward. |
| **`isMuted` State** | [`App.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L637-L673), [`#L704-L727`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L704-L727) | `handlePlaybackStart` auto-mutes `wakeWordSettings.isMuted = true`; `handlePlaybackStop` unmutes after 350 ms. However, clicking `Save Preferences` in [`WakeWordModal`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/components/WakeWordModal.tsx#L18) while `isMuted` is transiently `true` persists `isMuted: true` to `localStorage`. |

---

## 6. Audio Frame Capture and IPC Findings

- **Sample Rate & Worklet DSP ([`wakeWordWorklet.ts`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/audio/wakeWordWorklet.ts#L41-L361)):** Supports `44100`, `48000`, and `96000 Hz` via 6th-order Chebyshev Type II low-pass SOS + causal linear resampling to exact **16,000 Hz**, emitting exact **1,280 Int16 samples (2,560 bytes / 80 ms)** per frame with monotonically incrementing `sequenceId`.
- **Frontend -> Rust IPC ([`useWakeWordListener.ts`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/hooks/useWakeWordListener.ts#L435-L463)):** Encodes each 1,280-sample frame as base64 and calls `invoke('stream_wake_word_chunk', { pcmBase64, sequenceId })`—only active when `isTauriEnv()` and `!(isMutedRef.current || isAcousticMutedRef.current)`.
- **Rust Bounded Queue ([`ipc.rs`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src-tauri/src/ipc.rs#L66-L139)):** Enforces exact 2,560-byte length, drops oldest above 4 queued frames (`need_reset = true`), and checks `self.is_muted`.
- **Rust -> Sidecar HTTP Keep-Alive ([`ipc.rs`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src-tauri/src/ipc.rs#L492-L608)):** Uses persistent loopback TCP (`2500 ms` read timeout, `1000 ms` write timeout). **Critical startup flaw at lines 510–524:** If `supervisor.get_endpoint_and_token()` returns `Err("Sidecar is not running")` 5 times (~500 ms during sidecar launch), Rust emits `"aira-wake-word-ipc-error"`, permanently disabling Wake Word in React for the session!
- **Observability Gap:** Neither `useWakeWordListener.ts`, `ipc.rs`, nor `voice.py` logs continuous frame arrival rates, mute drops, or `reset_buffer` counts at runtime.

---

## 7. OpenWakeWord Inference Findings

- **Endpoint Offloading & Validation ([`voice.py`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/api/v1/voice.py#L287-L327)):** Validates strict base64, even PCM byte length, and dispatches via `asyncio.to_thread(_detect)`.
- **State Gating ([`wake_word.py`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/services/wake_word.py#L335-L383)):** Synchronized by `threading.RLock()`. Lines 341–342 return **`(False, 0.0)` without invoking the ONNX model** if `self.state == WakeWordState.DISABLED` or `self.is_muted`.
- **Cooldown Debounce ([`wake_word.py`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/services/wake_word.py#L344-L366)):** Uses `cooldown_seconds = 2.5`. At initial construction (`self._last_trigger_monotonic = None`, line 267), cooldown **does not block the first detection**.
- **ONNX Feature Pipeline & Classifier ([`wake_word.py`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/services/wake_word.py#L180-L235)):** Verified `hey_aira.onnx` tensor I/O (`input: ['batch', 16, 96]` float32, `output: ['batch', 1]` float32). Feeds 1,280 int16 samples -> `AudioFeatures(inference_framework="onnx")` -> `get_features(16)` -> ONNX session -> sigmoid scalar clamped `[0.0, 1.0]`. Verified in `.venv`: `INIT=True`, `HAS_CLF=True`, `SHA=ef8b1db4...`, and state transitions cleanly under `configure(enabled=True)`.

---

## 8. Model Score and Threshold Findings

- **Configured Thresholds ([`wake_word.py`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/services/wake_word.py#L270-L276)):** `LOW = 0.70`, `BALANCED = 0.50` (default), `HIGH = 0.30`. Properly passed and compared at line 361 (`if score >= threshold:`).
- **Measured Streaming Scores (Read-Only Probe on Local Models):**
  - 16 ambient Gaussian noise frames: `0.0` across all frames.
  - Piper `en_US-libritts_r-medium` (`"Hey Aira"` streamed 80 ms/frame):
    - `rms = 0.1644` -> **`max_score = 0.9938`** (`[0.9938, 0.9853]`)
    - `rms = 0.0524` -> **`max_score = 0.9922`** (`[0.9547, 0.9922]`)
  - Piper `hi_IN-rohan-medium` (`"Hey Aira"` streamed 80 ms/frame, Indian-English cadence):
    - `rms = 0.1272` -> **`max_score = 0.1629`** (`[0.1031, 0.1629]`, fails both `0.50` and `0.30`!).
- **Missing Score Visibility:** `wake_word.py` only logs when `score >= threshold` (line 369: `Wake word detected ...`). Any frame scoring `0.05–0.49` is completely invisible in terminal logs.

---

## 9. Backend Event Emission Findings

[`WakeWordService.process_chunk_with_score`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/services/wake_word.py#L369-L382) logs detection and returns `triggered=True` synchronously in the HTTP JSON payload of `POST /api/v1/voice/wake-word/detect`: `{"detected": true, "score": ..., "threshold": ..., "state": "triggered", "buffer_seconds": ...}` ([`voice.py`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/api/v1/voice.py#L318-L324)). No separate WebSocket/SSE push is needed because Rust inspects the HTTP response directly.

---

## 10. Rust / Tauri Event Forwarding Findings

- [`ipc.rs`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src-tauri/src/ipc.rs#L567-L583): Parses `"detected"` boolean from `/wake-word/detect` JSON response and calls `app.emit("aira-wake-word-detected", val)`.
- [`capabilities/default.json`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src-tauri/capabilities/default.json#L1-L9): Grants `"core:default"` to `"main"` window, permitting `plugin:event|listen` cleanly (and verified in the earlier `score=0.92` live test and `test_persistent_http_connection_reuse_and_auth_header_over_loopback`).
- **Critical Exception:** Before sidecar bootstrap finishes, [`ipc.rs`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src-tauri/src/ipc.rs#L510-L524) emits `"aira-wake-word-ipc-error"` after 5 failed endpoint lookups (`~500 ms`).

---

## 11. Frontend Event Subscription Findings

- [`useWakeWordListener.ts`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/hooks/useWakeWordListener.ts#L178-L257): Registers `listen('aira-wake-word-detected', ...)` and `listen('aira-wake-word-ipc-error', ...)` immediately on mount—**before** capture starts (`enabled=false` initially). Event name (`'aira-wake-word-detected'`) and payload fields (`payload.detected`, `payload.score`) match Rust & Python schemas cleanly.
- When `'aira-wake-word-detected'` fires with `detected === true`, `handleTrigger()` runs `onTriggerRef.current()` -> [`handleWakeWordTrigger`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L119-L195).

---

## 12. Exact First Failing Transition

Evaluated strictly against the 8 failure categories:

- **Failure Categories 2, 3, 5, 6, 7, 8 are NOT broken by static/protocol contracts** (previously succeeded with `score=0.92 >= 0.50` in the prior live test run using the same Worklet, Rust worker, Tauri capabilities, `OpenWakeWordEngine`, and greeting player).
- **Two Failure Categories remain empirically indistinguishable from the current logs (zero runtime observability below threshold or in `DISABLED` state):**
  1. **Category 1 — Model loaded, but microphone capture / Wake Word listener stopped or stayed disabled before/after startup:**
     - Driven deterministically if Wake Word is auto-restored on launch while sidecar takes >500 ms to boot (`App.tsx:214` missing `!backendOnline` -> `ipc.rs:516` emits `aira-wake-word-ipc-error` -> `handleWakeWordError` sets `enabled=false` and calls `toggleWakeWord({ enabled: false })`, which still triggers `OpenWakeWordEngine initialized successfully` logs!), OR if `navigator.permissions.query` returns `'prompt'` (`App.tsx:258`), OR if `WakeWordService.state` remained `DISABLED` (`wake_word.py:260, 341`).
  2. **Category 4 — Inference executes, but real spoken human scores stay `< 0.50`:**
     - Proven possible via local read-only test (`hi_IN-rohan-medium` `"Hey Aira"` peaked at `0.1629` vs `0.50` threshold, `task-7883`), with zero diagnostic logging when `score < 0.50`.

---

## 13. Root Cause with Source File and Function References

1. **[`App.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L211-L224) & [`App.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L279-L290) (`verifyAndRestoreWakeWord`, `wakeWordListener` `paused` prop) + [`ipc.rs`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src-tauri/src/ipc.rs#L510-L524) (`start_wake_word_worker`) + [`useWakeWordListener.ts`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/hooks/useWakeWordListener.ts#L212-L218):**
   - `verifyAndRestoreWakeWord()` enables capture (`enabled = true`) before `backendOnline === true`, while `paused` does not check `!backendOnline`. Rust `start_wake_word_worker` counts 5 `"Sidecar is not running"` errors (~500 ms) as fatal IPC disconnects, emits `aira-wake-word-ipc-error`, and frontend disables Wake Word (`handleWakeWordError` sets `enabled = false` + invokes `toggleWakeWord({ enabled: false })`, which initializes `OpenWakeWordEngine` and prints the observed healthy-looking terminal logs while listening is dead).
2. **[`App.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L244-L263) (`verifyAndRestoreWakeWord` Permissions Check):**
   - Early returns with `enabled = false` whenever WebView2 `permissions.query` reports `'prompt'`.
3. **[`wake_word.py`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/services/wake_word.py#L341-L383) (`WakeWordService.process_chunk_with_score`) & [`wake_word_trainer.py`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/services/wake_word_trainer.py#L182-L203):**
   - Zero runtime logging of `DISABLED`/`MUTED` frame drops or sub-threshold ONNX scores (`< 0.50`), combined with synthetic-TTS-heavy classifier training that scored `0.1629` on Indian-English Piper speech.

---

## 14. Existing Test Coverage and Limitations

| Test File & Scope | Evidence Type | What Is Covered vs Missing / Limitation |
| :--- | :--- | :--- |
| [test_voice_wakeword.py](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/tests/test_voice_wakeword.py) | **Unit & Mocked / Synthetic Audio** | Covers ring buffer, `MockWakeWordEngine` trigger/threshold, `hey_aira.onnx` load + SHA256 + single zero/sine frame, endpoints, `reset()`, cooldown, thread lock. **Does NOT test real human speech or startup sidecar boot race.** |
| [useWakeWordListener.test.ts](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/test/useWakeWordListener.test.ts) | **Unit (Mocked Web Audio & Mocked Tauri IPC)** | Covers Int16 base64, chime, `getUserMedia` start/stop, sample-rate errors, resume, mocked Tauri event listen, pause/resume. **Mocks `@tauri-apps/api/*`; cannot detect Rust `"Sidecar is not running"` startup race.** |
| [wakeWordResampler.test.ts](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/test/wakeWordResampler.test.ts) | **Mathematical / DSP Unit Tests** | Verifies Chebyshev Type II poles, attenuation, DC preservation, causal lookahead resampling parity. **Offline DSP only; not WebView2 hardware capture.** |
| [app_voice_flow.test.tsx](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/test/app_voice_flow.test.tsx) | **Component Unit Tests (Mocked Hooks)** | Mocks `useWakeWordListener` & `useAudioPlayer`; verifies fresh install stays OFF & `permissions: granted` restores ON **when `api.checkHealth()` resolves synchronously in test mock**—completely hides the real `1.5s` Tauri sidecar startup race! |
| `ipc.rs` Rust unit tests (`cargo test`) | **Rust Unit Tests** | Tests bounded queue, chunked framing, persistent TCP loopback against mock listener. **Does not test `start_wake_word_worker` spawning while `SidecarSupervisor` is still `None`.** |
| **Physical Windows Microphone Tests** | **Real Hardware (User Sessions Only)** | Prior `Step 13.10.2` tested `winmm.dll` noise floor (`0/50` FP). User's prior run achieved `score=0.92` once; latest run failed silently with zero per-frame score/state logs. |

---

## 15. Minimal Proposed Fix (Without Implementation)

> [!NOTE]
> Diagnostic telemetry should be tested alongside fixing the confirmed startup boot race **before** altering any ONNX model or threshold.

1. **[`frontend/src/App.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx):**
   - Add `!backendOnline` to `wakeWordListener`'s `paused` expression (`paused: !backendOnline || isPttRecording || ...`) so `useWakeWordListener` never streams PCM chunks into Rust before the Python sidecar is online (`SidecarSupervisor` initialized).
   - Also keep `api.updateWakeWordConfig(...)` strictly synchronized inside `loadBackendState()` when `backendOnline` transitions `false -> true`, and avoid persisting transient auto-mute `isMuted: true` into `localStorage`.
2. **[`frontend/src-tauri/src/ipc.rs`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src-tauri/src/ipc.rs):**
   - In `start_wake_word_worker`, treat `SidecarSupervisor` not-yet-initialized (`Err("Sidecar is not running")`) during startup as transient wait/mute-drop without counting toward the 5-error fatal `"aira-wake-word-ipc-error"` shutoff until the sidecar has bootstrapped (or after a generous startup grace deadline).
3. **Structured Diagnostic Observability (`useWakeWordListener.ts`, `ipc.rs`, `wake_word.py`):**
   - Add temporary rate-limited diagnostic logs (once per ~2s or peak score > `0.10`, zero raw audio persisted) recording: frontend capture active/paused state + frames sent, Rust `total_enqueued` / `dropped_frames` / `ipc_errors`, and Python `WakeWordService.state` + peak frame `score` vs `threshold`.

---

## 16. Regression Risks

- **Low Risk:** Adding `!backendOnline` to `paused` delays wake-word mic activation by ~1–2s during sidecar startup (only while `Offline`), which is desirable—wake-word inference cannot succeed before the sidecar is online anyway.
- **Verification Caution:** Ensure `app_voice_flow.test.tsx` resolves `checkHealth()` before asserting `Hey Aira` indicator visibility, since `!backendOnline` pauses `wakeWordListener` until online.

---

## 17. Targeted Verification Plan (Post-Approval)

1. **Automated Tests:** Add a Vitest test in `app_voice_flow.test.tsx` delaying `api.checkHealth()` resolution and verifying `useWakeWordListener` remains `paused = true` until `Online` (preventing premature `"Sidecar is not running"` IPC errors), plus a Rust test checking `start_wake_word_worker` behavior before supervisor endpoint readiness. Run `vitest`, `tsc`, `vite build`, `cargo check`/`cargo test`, and `pytest`.
2. **Physical Windows Laptop Verification (`npx tauri dev`):**
   - Launch with Wake Word enabled -> confirm UI displays **`Hey Aira`** (not `Wake Word Off` or `Muted`) after backend transitions `Offline -> Online`.
   - Speak `"Hey Aira"` naturally at ~50 cm -> inspect diagnostic logs to observe: (a) frames sent & processed in `idle_listening`, (b) actual peak `score` printed in Python logs (proving cleanly whether real voice triggers `>= 0.50` or scores `0.15–0.49` needing calibration), and (c) full greeting -> STT -> Ollama -> TTS -> 5s follow-up handoff.

---

## 18. Final Status

**`ROOT CAUSE NOT YET CONFIRMED`**

While two concrete failure mechanisms are **directly proven in repository inspection and model evaluation**—(1) the **Startup Sidecar-Boot Race** (`App.tsx:214,281` + `ipc.rs:510-524` + `App.tsx:197-208`) which silently disables Wake Word (`enabled=false`, `state="disabled"`) while still triggering `OpenWakeWordEngine initialized successfully` terminal logs, and (2) **Acoustic Score Under-Threshold Risk** (`0.1629 < 0.50` observed on local Indian-English `"Hey Aira"`)—the repository currently lacks runtime logs for `WakeWordService.state`, frontend IPC frame counters, and sub-threshold scores to prove definitively which of these two occurred in the user's failed test session.
