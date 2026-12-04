# AIRA AI — STEP 13.10.2
## Minimal Tauri ACL & Wake-Word Event Fix — Implementation & Verification Report

**Date:** December 1, 2026  
**Repository:** `C:\Users\Dell\OneDrive\Desktop\AiraAI`  
**Branch:** `feature/sprint-dashboard-wakeword`  
**Final Status:** **`PARTIAL`** *(All three approved fixes implemented and verified across Rust/Tauri ACL build checks, `cargo test`, `vitest`, and `tsc && vite build`; interactive live Windows human-voice & chat-stream validation in the desktop GUI requires a human operator and remains **NOT VERIFIED**).*

---

## 1. Original Root Cause

Per `STEP_13_10_2_WAKEWORD_FAILURE_DIAGNOSTIC_REPORT.md` and confirmed in `tauri-2.13.0/src/webview/mod.rs` (lines 2222–2263):
- `frontend/src-tauri/` had no `capabilities/` directory and `tauri.conf.json` defined no `app.security.capabilities`, causing `tauri-build 2.8.0` to generate an empty `capabilities.json` (`{}`).
- Custom Rust commands without a `"plugin:"` prefix (`send_http_request`, `stream_wake_word_chunk`, `start_chat_stream`) bypassed ACL checks on local origins (`has_app_acl_manifest == false`), whereas `@tauri-apps/api/event`'s `listen()` invokes **`plugin:event|listen`**, which was **denied** by Tauri 2 ACL (`invoke.acl.is_none() == true`).
- That single ACL denial broke both `listen('aira-wake-word-detected')` (unhandled silent rejection in `useWakeWordListener.ts`) and `listen('chat_token')` (producing `"Streaming failed"` on message send in `client.ts` / `App.tsx`).
- Additionally, `useWakeWordListener.ts` lacked an explicit `if (audioCtx.state === 'suspended') await audioCtx.resume()` guard and `.catch(...)` handlers on Tauri `listen()` registrations.

---

## 2. Exact Files Changed

Within strict Step 13.10.2 minimal scope (zero UI/CSS, model, Rust queue/IPC, AudioWorklet DSP, PTT, or FastAPI changes):

1. **`frontend/src-tauri/capabilities/default.json`** *(Created)*
2. **`frontend/src-tauri/gen/schemas/capabilities.json`** *(Auto-updated by `tauri-build` during `cargo check`)*
3. **`frontend/src/hooks/useWakeWordListener.ts`** *(Modified: AudioContext resume + event listener `.catch()` & duplicate-guard)*
4. **`frontend/src/test/useWakeWordListener.test.ts`** *(Modified: Added 5 unit tests for suspended/running AudioContext resume and Tauri listener registration/rejection)*

Unchanged model checksum verified:
`backend/app/resources/models/hey_aira.onnx` SHA-256 = `ef8b1db48be9a75de3645e6b1ed9cd606108cef0fb63987442cf70feef4ca8c7`.

---

## 3. Exact Modifications Made

1. **Created `frontend/src-tauri/capabilities/default.json`:**
   ```json
   {
     "$schema": "../gen/schemas/desktop-schema.json",
     "identifier": "default",
     "description": "Default application capabilities",
     "windows": ["main"],
     "permissions": [
       "core:default"
     ]
   }
   ```
   *(Verified in `tauri-utils-2.11.0/src/config.rs:2874-2876` that `WindowConfig` without an explicit `"label"` in `tauri.conf.json` defaults to `"main"`.)*

2. **Updated `frontend/src/hooks/useWakeWordListener.ts`:**
   - **Event Listener Error & Cleanup Guard (lines 175–254):**
     - Attached `.catch(...)` error handling to `listen('aira-wake-word-detected', ...)`, `listen('aira-wake-word-ipc-error', ...)`, and `import('@tauri-apps/api/event')`, logging errors via `console.error`, setting `errorMessage`, and notifying `onErrorRef.current?.(reason)` instead of failing silently.
     - Added duplicate-registration guards (`if (unlistenTauriRef.current) unlistenTauriRef.current()`) before storing new unlisten handles.
   - **`AudioContext.resume()` Handling (lines 482–495):**
     - Added `if (audioCtx.state === 'suspended') { try { await audioCtx.resume(); } catch (resumeErr) { throw new Error(...); } }` after `micSource.connect(workletNode)` and checked `if (isCancelled)` cleanly before setting `isListening(true)`.

3. **Updated `frontend/src/test/useWakeWordListener.test.ts`:**
   - Added `@tauri-apps/api/event` and `@tauri-apps/api/core` test mocks and 5 unit tests covering suspended resume, running non-recreation, rejected `resume()` track cleanup, Tauri `aira-wake-word-detected` registration/trigger/unmount unlisten, and Tauri `listen()` rejection catch handling.

---

## 4. Tauri Capability & Permission Verification

- **`cargo check` compilation:** Discovered `frontend/src-tauri/capabilities/default.json` cleanly via `tauri-build 2.8.0`.
- **Generated manifests verified:**
  - `frontend/src-tauri/gen/schemas/capabilities.json`: `{"default":{"identifier":"default","description":"Default application capabilities","local":true,"windows":["main"],"permissions":["core:default"]}}`
  - `frontend/src-tauri/target/debug/build/aira-ai-7622d84c3ff28ce3/out/capabilities.json`: identical compiled capability entry.
- **Permission Scope Confirmed (`gen/schemas/acl-manifests.json`):** `core:default` includes `core:event:default` (`allow-listen`, `allow-unlisten`, `allow-emit`, `allow-emit-to`). Zero shell, filesystem, process, HTTP, or unrelated permissions were added.

---

## 5. AudioContext Resume Verification (Automated Unit Tests)

Verified in `frontend/src/test/useWakeWordListener.test.ts` (mocked Web Audio environment):
- **Suspended start:** `AudioCtxMock` called once (zero duplicates), `mockAudioCtx.resume` called once, `state` transitions to `'running'`, and `isListening` becomes `true`.
- **Running start:** `mockAudioCtx.resume` is **not** called (`0` calls).
- **Resume rejection:** `onError` receives `Failed to resume AudioContext for wake-word capture: ...`, `isListening` stays `false`, `track.stop()` and `audioCtx.close()` run cleanly.
- **Startup privacy:** `enabled: false` still skips `getUserMedia()` and `AudioContext` creation completely.

---

## 6. Event Listener Error-Handling Verification (Automated Unit Tests)

Verified in `frontend/src/test/useWakeWordListener.test.ts`:
- When `__TAURI_INTERNALS__` is present, `listen('aira-wake-word-detected', ...)` and `listen('aira-wake-word-ipc-error', ...)` register cleanly; emitting `{ detected: true, score: 0.91 }` invokes `onTrigger()` once and updates `lastScore`; unmounting invokes both `unlisten` functions once.
- When `listen` rejects with `event.listen not allowed`, `.catch()` traps the error cleanly (**0 unhandled rejections**), calls `console.error`, populates `errorMessage`, and reports via `onError`.

---

## 7. Automated Test & Build Results (After Final Edit)

| Check | Command | Outcome | Notes |
|---|---|---|---|
| **Frontend Vitest Suite** | `cd frontend; npm test -- --run` | **PASS (`57 / 57` tests, `7` files, `0` unhandled errors)** | `sse.test.ts` (4), `wakeWordResampler.test.ts` (16), `useWakeWordListener.test.ts` (14), `model_selector.test.tsx` (7), `components.test.tsx` (3), `tts_player.test.tsx` (6), `voice_ptt.test.tsx` (7). |
| **TypeScript & Vite Build** | `cd frontend; npm run build` (`tsc && vite build`) | **PASS (`0` TS errors, `11.79s`)** | Built cleanly after final edit. |
| **Rust / Tauri Compilation** | `cargo check --manifest-path frontend/src-tauri/Cargo.toml` | **PASS (`0` errors)** | Built with updated `capabilities/default.json`. |
| **Rust Unit & IPC Tests** | `cargo test --manifest-path frontend/src-tauri/Cargo.toml` | **PASS (`15 / 15` tests, `0.28s`)** | Queue capacity, mutex, loopback HTTP keep-alive & auth intact. |

---

## 8. Chat Streaming & Wake-Word Event Verification Summary

- **`chat_token` (`api/client.ts:152`):** Shares the same `plugin:event|listen` Tauri ACL boundary now permitted via `core:default` (`core:event:default`) in `capabilities/default.json`. Runtime delivery in the desktop app requires an interactive test with Ollama running (**NOT VERIFIED** live here).
- **`aira-wake-word-detected` (`useWakeWordListener.ts:183`):** Automated unit test confirms listener registration, trigger invocation, cleanup, and `.catch()` error handling under mocked `@tauri-apps/api/event`.

---

## 9. Live Windows Validation (Section 7F)

- **Status:** **`NOT VERIFIED`**
- **Reason:** Live human voice utterance (`"Hey Aira"`) and interactive GUI clicking/transcript sending inside the desktop Tauri window require a human operator present at the Dell Latitude 3410. In accordance with project rules, synthetic or loopback audio was not substituted for live human speech.

---

## 10. Privacy & Security Acceptance Checklist

- [x] Microphone OFF by default on application startup (`enabled: false` in `App.tsx`)
- [x] Explicit user consent required before `getUserMedia()`
- [x] Audio processing remains 100% local in volatile memory (zero disk writes, zero cloud APIs)
- [x] No automatic transcript submission to LLM
- [x] Existing `hey_aira.onnx` SHA-256 unchanged (`ef8b1db48be9a75de3645e6b1ed9cd606108cef0fb63987442cf70feef4ca8c7`)
- [x] Frozen UI layout, styling, PTT implementation, and Rust IPC queue untouched
- [x] Minimal Tauri ACL scoped strictly to `["main"]` and `["core:default"]`

---

## 11. Next Manual Verification Step for Owner

Run `cd frontend; npx tauri dev` in your interactive Windows terminal on the Dell Latitude 3410 and check:
1. Send a chat message — confirm `Streaming failed` ACL rejection is resolved (requires Ollama running locally for token stream).
2. Enable Wake Word in Settings, allow mic, say `"Hey Aira"` — confirm detection triggers chime & PTT recording bar cleanly without clicking the mic button, and check `invoke('get_wake_word_metrics')` telemetry in DevTools if scores need calibration.
