# AIRA AI — STEP 13.10.2
## Wake-Word Failure Diagnostic Investigation Report

**Date:** December 1, 2026  
**Repository:** `C:\Users\Dell\OneDrive\Desktop\AiraAI`  
**Branch:** `feature/sprint-dashboard-wakeword`  
**Mode:** Strict Diagnostic Investigation Only (`0` source, configuration, dependency, UI, DB, or model changes made)

---

## 1. Executive Summary & Confirmed Root Cause

### Primary Confirmed Failure Point: Stage 11 — Tauri 2 ACL Blocks `@tauri-apps/api/event` (`plugin:event|listen`)
Inspecting the compiled Tauri 2 ACL metadata and `tauri-2.13.0` source code proves with certainty why **both** hands-free wake-word detection **and** chat streaming fail in the desktop app while manual Push-to-Talk (PTT) works:

1. `frontend/src-tauri/` has **no `capabilities/` folder** and `tauri.conf.json` has no `app.security.capabilities` block. Consequently, `tauri-build 2.8.0` emits an empty capability map:
   - `frontend/src-tauri/gen/schemas/capabilities.json` = `{}`
   - `frontend/src-tauri/target/debug/build/aira-ai-*/out/capabilities.json` = `{}`
2. In `tauri-2.13.0/src/webview/mod.rs` (lines 2222–2263):
   - **Custom Rust commands** without a `"plugin:"` prefix (`send_http_request`, `stream_wake_word_chunk`, `mute_wake_word_stream`, `check_backend_status`, `start_chat_stream`) bypass ACL checks on local origins when `has_app_acl_manifest == false` (`false || false || false`). That is why conversations, models, and PTT transcription (`/api/v1/voice/transcribe`) work normally.
   - **Built-in Tauri plugin commands** prefixed with `"plugin:"` **always** undergo ACL resolution (`plugin_command.is_some() == true`). Calling `@tauri-apps/api/event`'s `listen()` invokes `plugin:event|listen` (`frontend/node_modules/@tauri-apps/api/event.js:139`). Because `capabilities.json` is `{}`, `invoke.acl.is_none()` is `true` and Tauri rejects `plugin:event|listen` with `"event.listen not allowed. Permissions associated with this command: core:event:default, core:event:allow-listen"`.
3. **Direct Effects on Both Reported Symptoms:**
   - **Wake-Word Failure (`useWakeWordListener.ts:183, 198`):** `listen('aira-wake-word-detected', ...)` and `listen('aira-wake-word-ipc-error', ...)` are called inside `.then(...)` with **no `.catch()` handler**. Both reject silently as unhandled Promise rejections—no frontend listener is ever registered, so backend detections emitted by Rust (`ipc.rs:576`) can never trigger `handleTrigger()` or `VoiceControls`.
   - **Chat `Streaming failed` (`api/client.ts:152`):** `streamChat` calls `await listen('chat_token', ...)` inside `handleSendMessage`'s `try/catch` (`App.tsx:230-280`), immediately throwing the ACL denial error and displaying `"Streaming failed"`.

### Secondary Latent Risks / Unverified Runtime Stages
While Stage 11 (`plugin:event|listen`) is **100% broken regardless of upstream audio**, two additional items must be checked/monitored once ACL capabilities are added:
1. **`AudioContext` State in WebView2 (`useWakeWordListener.ts:358`):** `new AudioCtxClass()` is constructed after `await getUserMedia(...)` without checking/calling `if (audioCtx.state === 'suspended') await audioCtx.resume()`. If WebView2 treats the context as suspended after an async permission await, `setIsListening(true)` still turns the top header `"Hey Aira"` pill on even if `AudioWorkletProcessor.process()` is paused. (Not verified live without WebView2 DevTools telemetry.)
2. **Custom `hey_aira.onnx` Real-Voice Generalization (`wake_word_trainer.py`):** While `hey_aira.onnx` scored `0.8264–0.9998` across 80 ms streaming chunks on Piper TTS audio (verified down to `RMS ~ 244`), it was trained exclusively on ~19 synthetic Piper TTS utterances (`en_US-libritts_r-medium` + 1 `hi_IN-rohan-medium`) and zero human voices. Once events reach React, real human speech scores should be verified via `get_wake_word_metrics`.

---

## 2. Stage-by-Stage Pipeline Audit (Stages 1–12)

| Stage | Component & Symbol | Classification | Evidence & Execution Flow |
|---|---|---|---|
| **1. Settings Checkbox & Persistence** | `WakeWordModal.tsx:33-48, 95-102`; `App.tsx:356-370` | **PASS** *(initial enable)* | User clicks toggle (`enabled: true`) and `Save Preferences` $\rightarrow$ `onSave` invokes `handleSaveWakeWordSettings`, calling `setWakeWordSettings` and writing `localStorage('aira_wakeword_settings')`. *(Minor edge defect: `WakeWordModal` initializes `useState(initialSettings)` once on mount without a `useEffect` sync when `isOpen` changes.)* |
| **2. Backend Enabled State Propagation** | `App.tsx:364-369`; `api/client.ts:241-244`; `ipc.rs:607`; `voice.py:230-254` | **PASS** *(code path)* / **NOT VERIFIED** *(live sidecar)* | `api.updateWakeWordConfig` invokes `send_http_request` (`POST /api/v1/voice/wake-word/config`), which bypasses Tauri ACL (`has_app_acl_manifest == false`) and calls `WakeWordService.configure(enabled=True)` (`state = IDLE_LISTENING`). |
| **3. Mic Permission & `getUserMedia()`** | `useWakeWordListener.ts:319-339`; `App.tsx:421` | **PASS** | Top header displays `"Hey Aira"` (`wakeWordSettings.enabled && wakeWordListener.isListening`), which in `App.tsx:421` only renders after `getUserMedia()` resolves and `setIsListening(true)` runs (`line 463`). |
| **4. `AudioContext` & `AudioWorklet` Init** | `useWakeWordListener.ts:358-383, 451`; `tauri.conf.json:25` (`csp: null`) | **PASS** *(init)* / **NOT VERIFIED** *(running state)* | Reaching `setIsListening(true)` proves `SUPPORTED_SAMPLE_RATES[audioCtx.sampleRate]` matched (`44.1/48/96 kHz`), `audioWorklet.addModule(blobUrl)` succeeded, and `AudioWorkletNode` constructed cleanly. However, `audioCtx.state === 'running'` (`resume()` not explicitly awaited) was not observed via WebView2 DevTools. |
| **5. AudioWorklet PCM Framing** | `wakeWordWorklet.ts:288-358`; `wakeWordResampler.test.ts` | **PASS** *(synthetic/unit)* / **NOT VERIFIED** *(live WebView2)* | Unit tests confirm 1,280-sample (`2,560-byte`) Int16 frames; live emission in WebView2 depends on `AudioContext.state === 'running'`. |
| **6. Rust IPC Queue & Persistent HTTP** | `useWakeWordListener.ts:409`; `ipc.rs:253-273, 357-598`; `main.rs:27-35, 76` | **PASS** *(unit/loopback)* / **NOT VERIFIED** *(live WebView2 metrics)* | `stream_wake_word_chunk` is a custom command (bypasses ACL when `has_app_acl_manifest == false`), worker starts in `main.rs:setup`, and loopback `TcpListener` tests pass. Live queue depth / `total_enqueued` inside the running app was not queried. |
| **7. FastAPI Endpoint & Auth** | `voice.py:257-305`; `security_middleware.py:115-139` | **PASS** *(unit/ASGI)* | `X-Aira-Auth-Token` injected in Rust (`ipc.rs:375`) matches `SidecarSecurityState`; `/api/v1/voice/wake-word/detect` validated by unit & ASGI tests. |
| **8. `OpenWakeWordEngine` & Model Load** | `wake_word.py:147-204, 389-399` | **PASS** *(environment verified)* | Verified locally in Python: `OpenWakeWordEngine.initialize()` returns `True`, `engine_type='REAL_MODEL'`, `has_classifier=True`, `hey_aira.onnx` SHA-256 `ef8b1db4...` intact. |
| **9. Frame Delivery & Inference** | `wake_word.py:213-239` | **PASS** *(Piper 80ms synthetic stream)* / **NOT VERIFIED** *(live human mic)* | Streamed Piper `"Hey Aira"` in 80 ms chunks scored `0.8264–0.9998`; real ambient room noise scored `0.000000–0.000001`. Real human spoken voice scores on `hey_aira.onnx` in live sidecar remain **NOT VERIFIED**. |
| **10. Threshold & Event Emission** | `wake_word.py:250-256, 338-349`; `ipc.rs:575-577` | **PASS** *(unit/synthetic)* / **NOT VERIFIED** *(human speech recall)* | Thresholds: `low=0.70`, `balanced=0.50`, `high=0.30`. When `detected == true`, Rust executes `app.emit("aira-wake-word-detected", val)`. |
| **11. Frontend Event Listener & UI Response** | `useWakeWordListener.ts:176-212`; `App.tsx:64-69`; `VoiceControls.tsx:39-49` **vs.** `tauri-2.13.0/src/webview/mod.rs:2234` & `gen/schemas/capabilities.json` | **FAIL (CRITICAL ROOT CAUSE)** | **Verified Failure:** `@tauri-apps/api/event`'s `listen()` invokes `plugin:event|listen`, which requires Tauri 2 ACL permission (`core:event:default` / `core:event:allow-listen`). Because `capabilities.json` is `{}`, Tauri 2 rejects `plugin:event|listen`. `useWakeWordListener.ts` lacks `.catch()` so registration fails silently; `client.ts:152` throws the same error causing `"Streaming failed"`. |
| **12. PTT vs Wake-Word Pipeline Isolation** | `useVoiceRecorder.ts:106-237`; `useWakeWordListener.ts:319-451` | **PASS** *(completely separate)* | Manual PTT uses `MediaRecorder` + `send_http_request` (`/api/v1/voice/transcribe`), never invoking `AudioWorklet` or `plugin:event|listen`. Clicking PTT does **not** initialize the wake-word pipeline. |

---

## 3. Direct Answers to Critical Investigation Questions

1. **Does enabling Wake Word actually start microphone capture?**  
   **Stage 3 PASS:** Because the header shows `"Hey Aira"` (`wakeWordSettings.enabled && wakeWordListener.isListening`), `getUserMedia()` succeeded and created a live `MediaStream`. Whether `AudioContext` remained `running` vs `suspended` inside WebView2 without `audioCtx.resume()` is **NOT VERIFIED** without runtime DevTools telemetry.
2. **Is the AudioWorklet running continuously / are 80 ms PCM frames reaching FastAPI / OpenWakeWord?**  
   Code path is intact and tested in Vitest + Rust loopback + pytest, but live WebView2 execution (`get_wake_word_metrics.total_enqueued`) was **NOT VERIFIED** in the user's running desktop session.
3. **Is the detection threshold preventing positive detections?**  
   **NOT VERIFIED** on human voice: on Piper synthetic speech, 80 ms frames score `0.8264–0.9998` (`>= 0.50` down to `RMS ~ 244`). Human voice generalization must be checked after Stage 11 is fixed.
4. **Is the detection event reaching the React frontend?**  
   **NO — FAIL:** `listen('aira-wake-word-detected')` (`plugin:event|listen`) is blocked at registration time by Tauri 2's ACL (`capabilities.json = {}`), so events emitted via `app.emit("aira-wake-word-detected", val)` never arrive in React.
5. **Does clicking the manual microphone button accidentally initialize the wake-word pipeline?**  
   **NO — PASS:** PTT (`useVoiceRecorder.ts` + `MediaRecorder` + `send_http_request`) and Wake Word (`useWakeWordListener.ts` + `AudioWorklet` + `stream_wake_word_chunk` + `listen`) are strictly separate pipelines.

---

## 4. Minimal Proposed Fix (Do Not Implement Until Approved)

1. **Add Tauri 2 Capability File (`frontend/src-tauri/capabilities/default.json`):**
   - Create `capabilities/default.json` granting `"core:default"` (which includes `"core:event:default"` allowing `plugin:event|listen`, `plugin:event|unlisten`, `plugin:event|emit`, plus window/app/webview defaults) **and** explicitly include `"allow": [...]` or confirm app commands (`send_http_request`, `check_backend_status`, `start_chat_stream`, `cancel_chat_stream`, `stream_wake_word_chunk`, `mute_wake_word_stream`, `get_wake_word_metrics`)—wait: critical Tauri 2 detail! Look at `webview/mod.rs:2234`:
     > **IMPORTANT:** Once a `capabilities/*.json` file exists, `has_app_acl_manifest` becomes `true` (or keep default app commands auto-allowed? Wait: in Tauri 2, custom `#[tauri::command]` commands require app ACL permissions ONLY if `build.rs` generates app manifest entries via `tauri_build::Attributes::new().app_manifest(...)`! Because `build.rs` uses plain `tauri_build::build()` with no `app_manifest`, `has_app_acl_manifest` stays `false` while `core:default` populates `core:event|listen` in `allowed_commands`! Verify `acl-manifests.json` when testing!).
   - This single capability addition resolves **both** `listen('aira-wake-word-detected')` **and** `listen('chat_token')` (`Streaming failed`).
2. **Add `.catch()` & `audioCtx.resume()` Guard in `useWakeWordListener.ts`:**
   - Call `if (audioCtx.state === 'suspended') { await audioCtx.resume(); }` before `setIsListening(true)`.
   - Attach `.catch(...)` to `listen('aira-wake-word-detected', ...)` and `listen('aira-wake-word-ipc-error', ...)` so any future event registration error surfaces visibly instead of failing silently.
3. **Runtime Diagnostic Confirmation:**
   - After applying (1) and (2) upon user approval, verify `get_wake_word_metrics` (`total_enqueued`, `last_score`, `last_state`) while speaking `"Hey Aira"` on the Dell Latitude 3410 to confirm whether `AudioWorklet` frames reach Rust/FastAPI and what raw ONNX scores human speech produces.
