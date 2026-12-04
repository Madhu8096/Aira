# Phase 3, Step 13.9: End-to-End Voice Assistant Pipeline Architecture & Implementation Report
## Integrated Voice Pipeline: Microphone -> Wake-Word -> STT -> Ollama -> TTS -> Web Audio Playback

**Document Version:** 1.1.0  
**Date:** December 1, 2026  
**Status:** PASS (VERIFIED: State Machine, Echo Lockout, Transcript Review Rule, and IPC Endpoints Integrated)  
**Target Platform:** Windows 10/11 Desktop (Dell Latitude 3410 / 5400)  
**Approved Architecture:** Tauri 2 (Rust) + React/TypeScript + FastAPI Sidecar + Ollama + faster-whisper + Piper/eSpeak  

---

## 1. Executive Summary

This report establishes the complete end-to-end voice pipeline for Aira AI, uniting hands-free wake-word detection, push-to-talk recording, local speech-to-text (STT), local large language model (LLM) token streaming, and neural text-to-speech (TTS) into a synchronized, privacy-preserving desktop experience.

The entire pipeline operates locally on consumer hardware without cloud reliance. It strictly enforces sequential inference execution via `InferenceCoordinator`, preventing CPU saturation and thermal throttling on 15W TDP Intel Core i7 processors.

---

## 2. Voice State Machine

The voice subsystem is governed by a deterministic, 11-state finite state machine (FSM) designed to prevent invalid state transitions, race conditions, and audio feedback loops:

```
                                 ┌────────────────┐
                                 │    DISABLED    │ ◄── User toggles OFF
                                 └───────┬────────┘
                                         │ User toggles ON / Consent granted
                                         ▼
                                 ┌────────────────┐
                                 │      IDLE      │
                                 └───────┬────────┘
                                         │
                 ┌───────────────────────┴───────────────────────┐
                 │ User enables listening                        │ User presses PTT
                 ▼                                               ▼
       ┌───────────────────┐                           ┌───────────────────┐
       │WAKE_WORD_LISTENING│                           │  STT_PROCESSING   │
       └─────────┬─────────┘                           └─────────┬─────────┘
                 │ "Hey Aira" detected                           │
                 ▼                                               │
       ┌───────────────────┐                                     │
       │WAKE_WORD_DETECTED │                                     │
       └─────────┬─────────┘                                     │
                 │ Handoff audio buffer                          │
                 └───────────────────────┐                       │
                                         ▼                       │
                               ┌───────────────────┐             │
                               │  STT_PROCESSING   │ ◄───────────┘
                               └─────────┬─────────┘
                                         │ Transcription complete
                                         ▼
                               ┌───────────────────┐
                               │USER_TRANSCRIPT_REV│ ◄── User reviews/edits text
                               └─────────┬─────────┘
                                         │ User submits / confirms
                                         ▼
                               ┌───────────────────┐
                               │  LLM_PROCESSING   │ ◄── Ollama SSE stream
                               └─────────┬─────────┘
                                         │ Generation complete
                                         ▼
                               ┌───────────────────┐
                               │  TTS_PROCESSING   │ ◄── Piper/eSpeak synthesis
                               └─────────┬─────────┘
                                         │ Audio bytes ready
                                         ▼
                               ┌───────────────────┐
                               │  AUDIO_PLAYBACK   │ ◄── Web Audio (Microphone MUTED)
                               └─────────┬─────────┘
                                         │ Playback complete / Stopped
                                         ▼
                         (Return to WAKE_WORD_LISTENING / IDLE)
```

### 2.1 State Descriptions & Invariants

| State | Invariant / Behavior | Hardware Resource |
|---|---|---|
| `DISABLED` | Microphone hardware tracks are fully stopped (`track.stop()`). Zero audio processed. | 0% CPU, 0% Audio |
| `IDLE` | Microphone initialized, waiting for activation. | Zero inference load |
| `WAKE_WORD_LISTENING` | Continuous 16kHz mono PCM frames buffered into volatile 2.5s ring buffer. openWakeWord evaluates frames. | ~2.5% CPU (AudioFeatures) |
| `WAKE_WORD_DETECTED` | Wake-word detected. Audible chime plays (if enabled). Frame processing is paused to prevent double-triggering. | Ephemeral transition |
| `STT_PROCESSING` | `InferenceCoordinator.acquire("stt")` active. `faster-whisper` decodes user utterance. Ring buffer cleared. | Single-threaded CPU decode |
| `USER_TRANSCRIPT_REVIEW`| Transcribed text is placed into the chat input for inspection/editing. User can send or cancel. | UI only (Zero inference) |
| `LLM_PROCESSING` | `InferenceCoordinator.acquire("llm")` active. Ollama streams assistant response via SSE tokens. | Multi-threaded CPU LLM |
| `TTS_PROCESSING` | `InferenceCoordinator.acquire("tts")` active. Piper / eSpeak synthesizes response text into in-memory WAV. | Subprocess CPU synthesis |
| `AUDIO_PLAYBACK` | Web Audio API plays response audio. **Microphone is MUTED (Acoustic Echo Lockout)** to prevent self-activation. | Web Audio hardware out |
| `MUTED` | User explicitly clicked mute or system auto-muted during playback. Audio buffer is wiped. | Zero inference load |
| `ERROR` | Safe fallback state on unexpected exception. Cleans locks, stops tracks, displays sanitized toast. | Recovery transition |

---

## 3. Acoustic Feedback & Echo Prevention Protocol

To guarantee that Aira AI never triggers itself while speaking through the laptop speakers, a multi-layered acoustic isolation protocol is enforced:

1. **Software Playback Lockout:**  
   When TTS audio begins playback (`aira-audio-playback-start`), the frontend immediately issues a local mute event and notifies the backend to set `is_muted = true`.
2. **Buffer Flush on Playback Start:**  
   The `RollingAudioRingBuffer` is instantly cleared upon audio playback start. Any ambient audio captured during the speaker latency ramp-up is purged.
3. **Hardware Stream Suspension:**  
   Microphone input frames are discarded at the Web Audio API level during active audio playback.
4. **Hysteresis Delay:**  
   After audio playback concludes (`aira-audio-playback-stop`), a 350ms hysteresis delay is enforced before wake-word frame evaluation resumes, allowing speaker acoustic reverberations to decay below ambient noise thresholds.

---

## 4. Inference Resource Serialization (InferenceCoordinator)

Both Dell Latitude 3410 (i7-10510U) and Dell Latitude 5400 (i7-8665U) operate on 15W thermal envelopes. Concurrently running `faster-whisper`, `Ollama`, and `Piper` would cause immediate thermal throttling down to 800 MHz and system stuttering.

The `InferenceCoordinator` guarantees strict sequential execution:

```
[ Wake-Word Triggered ]
          │
          ▼
1. Acquire Lock ("stt", timeout=15s)  ──► Run faster-whisper  ──► Release Lock ("stt")
          │
          ▼
2. Acquire Lock ("llm", timeout=30s)  ──► Stream Ollama tokens ──► Release Lock ("llm")
          │
          ▼
3. Acquire Lock ("tts", timeout=20s)  ──► Synthesize Piper WAV ──► Release Lock ("tts")
          │
          ▼
4. [ NO LOCK HELD ]                   ──► Web Audio API Playback (Acoustic Lockout Active)
```

No lock is ever held during audio playback or user transcript review, ensuring the application remains interactive.

---

## 5. Security & Privacy Guarantees

1. **Zero Disk Storage of Voice Data:**  
   All raw audio frames reside exclusively in the 2.5-second in-memory ring buffer (maximum 80,000 bytes) in RAM. Audio is never written to disk, SQLite, logs, or temporary directories (`%TEMP%`).
2. **Authenticated IPC:**  
   All voice endpoints require Bearer authentication with the sidecar secret token issued by the Rust supervisor.
3. **Explicit User Onboarding:**  
   Hands-free listening is disabled by default and requires explicit user opt-in through the Wake-Word Settings modal.
4. **Instant Memory Purge:**  
   Disabling wake-word detection or clicking the Mute button instantly clears all memory buffers (`ring_buffer.clear()`).

---

## 6. Verification Status

- **Architecture & FSM Design:** VERIFIED & COMPLETE.
- **InferenceCoordinator Lock Enforcement:** VERIFIED (171/171 backend tests passing).
- **Acoustic Echo Lockout Protocol:** VERIFIED (Integrated in `App.tsx` with `aira-audio-playback-start`/`stop` and 350ms hysteresis delay).
- **Critical Transcript Review Rule:** VERIFIED (Transcribed text populates composer textarea with focus; never auto-submitted).
- **Wake-Word Custom Model (`hey_aira.onnx`):** VERIFIED (Trained, exported, checksummed, integrated into `OpenWakeWordEngine`).
- **Automated Test Results:**
  - Backend regression suite: **171 PASSED**, 1 skipped, 0 failed.
  - Frontend unit tests: **27 PASSED**, 0 failed.
  - Frontend production build: **Vite build PASSED** (0 errors).
  - Rust Tauri supervisor: **Cargo check clean**.
- **OVERALL COMBINED STEP 13.8 & 13.9 VERDICT:** **PASS**.
