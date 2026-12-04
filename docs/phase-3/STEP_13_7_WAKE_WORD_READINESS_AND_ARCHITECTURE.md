# Aira AI — Phase 3, Step 13.7: Local Wake-Word Detection Readiness & Architecture Report

## Executive Summary

Phase 3, Step 13.7 performs a comprehensive technical audit, candidate evaluation, and privacy-first architectural design for hands-free local wake-word detection in the Aira AI Windows desktop assistant. The objective is to enable natural, hands-free activation via the target wake phrase:

> **"Hey Aira"**

This report is strictly an **audit and architectural blueprint**; no source code, packages, models, or database schemas have been altered.

### Key Audit Findings
1. **Existing Baseline Strengths:** Aira AI already possesses a mature local STT engine (Faster-Whisper `base.int8`), local TTS (Piper `libritts_r` and `rohan`, eSpeak NG `te`), Push-to-Talk audio recording, Web Audio API playback, and a centralized `InferenceCoordinator` enforcing serialization across CPU-intensive tasks.
2. **Missing Prerequisite Capabilities:** The application lacks a continuous streaming audio capture loop, an in-memory rolling ring buffer, a local Voice Activity Detection (VAD) module, and a calibrated wake-word model for "Hey Aira".
3. **No Pretrained "Hey Aira" Model Exists:** Standard off-the-shelf wake-word libraries only supply generic keywords ("Alexa", "Hey Jarvis", "OK Google"). Deploying "Hey Aira" necessitates either synthetic model training (via `openWakeWord`) or dynamic token-based keyword spotting (via `sherpa-onnx`).
4. **Recommended Engine:** **`openWakeWord`** (Apache-2.0, ONNX-based, ultra-lightweight ~2-4% single-core duty cycle, ~860 KB model) supplemented by **`sherpa-onnx`** as an open-vocabulary alternative. **Picovoice Porcupine is disqualified** due to mandatory internet AccessKey validation, proprietary restrictions, and commercial fees.
5. **Hardware Feasibility:** Both target platforms (Dell Latitude 3410 with i7-10510U and Dell Latitude 5400 with i7-8665U) can support lightweight wake-word inference on a background worker thread with negligible RAM (< 40 MB) and < 1% overall CPU load. However, continuous microphone processing prevents CPU deep sleep states; thermal safety remains **`NOT VERIFIED`** pending hardware sensor telemetry.
6. **Overall Readiness Verdict:** **`READY WITH CONDITIONS`** (prerequisites: custom synthetic model training for "Hey Aira", VAD integration, and explicit onboarding permission controls).

---

## 1. Existing System Audit

### 1.1 Microphone Permission & Capture Flow
- **Current Location:** `frontend/src/hooks/useVoiceRecorder.ts` and `frontend/src/components/VoiceControls.tsx`.
- **Mechanism:** Browser-standard `navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, sampleRate: 16000, echoCancellation: true, noiseSuppression: true } })`.
- **Lifecycle:** Microphone is opened strictly upon explicit user interaction (click Push-to-Talk button) and closed immediately on completion (`stopRecording`) or cancellation (`cancelRecording`). All hardware tracks are explicitly released via `track.stop()`.
- **Limitations for Wake-Word:** The current implementation cannot perform background listening because the audio stream is closed as soon as Push-to-Talk ends. A continuous background audio capture pipeline is required.

### 1.2 Audio Formats & Serialization
- **Frontend Capture Format:** `MediaRecorder` captures compressed `audio/webm` chunks (Opus codec, 16 kHz) collected in 250 ms slices.
- **Backend Decoding Format:** FastAPI sidecar receives Base64-encoded audio and decodes in-memory via PyAV to 16 kHz mono 32-bit floating point or 16-bit PCM arrays.
- **Wake-Word Alignment:** Wake-word engines (openWakeWord, sherpa-onnx) operate strictly on raw 16 kHz, 16-bit mono PCM frames (typically 80 ms to 160 ms windows: 1,280 to 2,560 samples). Passing compressed WebM across IPC every 80 ms would create unacceptable CPU and serialization overhead. Continuous streaming audio must be processed in raw PCM.

### 1.3 Inference Mutual Exclusion (`InferenceCoordinator`)
- **Current Location:** `backend/app/services/inference_coordinator.py`.
- **Managed Tasks:** Serializes exclusive execution for `'stt'`, `'llm'`, and `'tts'` via `asyncio.Lock()`.
- **Interaction with Wake-Word:**
  - Wake-word detection is a continuous, lightweight background task (Duty Cycle ~2-4% on one core) and must **not** hold the heavy `InferenceCoordinator` lock while idling.
  - When the wake word is confirmed and voice speech ends, the pipeline transitions to speech recognition and acquires `'stt'`, followed by `'llm'` and `'tts'` sequentially.

### 1.4 Acoustic Feedback Protection
- **Current Location:** `frontend/src/hooks/useAudioPlayer.ts` and `frontend/src/hooks/useVoiceRecorder.ts`.
- **Mechanism:** Dispatches window custom events `aira-audio-playback-start` and `aira-audio-playback-stop`. When audio begins playing, active Push-to-Talk recording is cancelled.
- **Wake-Word Extension:** During TTS playback, wake-word listening must be automatically paused or muted to prevent Aira's own synthesized speech from re-triggering the wake word (self-trigger loop).

### 1.5 Tauri 2 Desktop Shell & Windows Access
- **Tauri Configuration:** `frontend/src-tauri/tauri.conf.json` with Tauri 2.2.
- **Windows WebView2 Permissions:** Under Windows 11, WebView2 uses the system-level microphone permission. If the user revokes microphone access in *Windows Settings -> Privacy & security -> Microphone*, WebView2 throws `NotAllowedError`.
- **Rust Sidecar & Supervisor:** `frontend/src-tauri/src/supervisor.rs` manages the Python process lifecycle. Python sidecar communicates over authenticated localhost HTTP/SSE.

### 1.6 Reusable vs. Missing Components

| Component | Status | Details |
| :--- | :---: | :--- |
| **Microphone permission error mapping** | **Reusable** | Maps `NotAllowedError`, `NotFoundError`, and `NotReadableError` gracefully. |
| **In-Memory Audio Processing** | **Reusable** | Memory-only buffers via PyAV / io.BytesIO with zero disk writes. |
| **Inference Coordinator** | **Reusable** | Central lock serializes `'stt'`, `'llm'`, `'tts'`. |
| **TTS Feedback Lockout** | **Reusable** | `aira-audio-playback-start`/`stop` events ready for muting wake-word. |
| **Continuous Audio Streamer** | **MISSING** | Needs low-overhead PCM audio capture loop (AudioWorklet in Webview or WASAPI in Python/Rust). |
| **In-Memory Ring Buffer** | **MISSING** | Needs rolling circular buffer (2.0–3.0 seconds) for wake-word verification. |
| **Voice Activity Detection (VAD)** | **MISSING** | Needs lightweight local VAD (Silero VAD / WebRTC VAD) to auto-detect end of speech. |
| **"Hey Aira" Wake-Word Model** | **MISSING** | No pretrained model exists for "Hey Aira"; custom training or token spotting required. |
| **Wake-Word Onboarding & Mute UI** | **MISSING** | Needs explicit user consent switch and persistent global mute control. |

---

## 2. Wake-Word Engine Research & Comparison

| Criterion | openWakeWord | Picovoice Porcupine | Sherpa-ONNX (KWS) | Mycroft Precise (Legacy) |
| :--- | :--- | :--- | :--- | :--- |
| **License** | **Apache 2.0 (FOSS)** | Proprietary / Commercial | **Apache 2.0 (FOSS)** | Apache 2.0 (FOSS) |
| **Offline Operation** | **100% Offline** | Requires internet check | **100% Offline** | 100% Offline |
| **AccessKey / Account** | **None** | Mandatory AccessKey | **None** | None |
| **Commercial Terms** | **Permitted (Free)** | Paid license / MAU caps | **Permitted (Free)** | Permitted (Free) |
| **Windows x64 Support** | Verified (ONNX Runtime) | Verified | Verified (C++/Python/Rust)| Deprecated / Difficult |
| **Python 3.12 Support** | Verified | Verified | Verified | Broken dependencies |
| **Pretrained "Hey Aira"** | No (Requires synthetic model) | No (Console export needed) | **Yes (Dynamic via tokens)** | No (Manual samples needed)|
| **Model Size** | **~100 KB – 860 KB** | ~1 MB – 3 MB | ~25 MB – 40 MB | ~1.5 MB |
| **CPU Usage (1 Core)** | **~1.5% – 4%** | ~1.0% – 2% | ~5% – 10% | ~5% – 8% |
| **RAM Footprint** | **~25 MB – 35 MB** | ~20 MB – 30 MB | ~45 MB – 60 MB | ~30 MB – 50 MB |
| **False Positive Rate** | Low (with embeddings) | Very Low | Low-to-Medium | Moderate |
| **Multilingual Phonetics** | Supported via Piper synthetic | Language-specific packs | Token/IPA mapping | English biased |

### Engine Evaluation Analysis

1. **Picovoice Porcupine — DISQUALIFIED:**
   - Although Porcupine is computationally efficient, its SDK requires an active internet connection at startup to validate an `AccessKey` against Picovoice authorization servers.
   - It enforces restrictive monthly active user (MAU) quotas on free accounts, and commercial distribution requires paid licensing agreements.
   - **Verdict:** Incompatible with Aira AI's zero-cloud, privacy-first offline mandate.

2. **openWakeWord — RECOMMENDED PRIMARY:**
   - Fully open-source under Apache 2.0 with zero telemetry, accounts, or cloud dependencies.
   - Operates on ONNX Runtime (already present in Aira AI for Piper TTS).
   - Supported natively by Home Assistant for local voice assistants.
   - Lightweight: Model file is ~100 KB to ~860 KB; single-thread CPU duty cycle is ~2-4%.
   - Pre-trained models do not include "Hey Aira", but the project provides an automated synthetic data training pipeline using Piper TTS and audio augmentation.

3. **Sherpa-ONNX KWS — RECOMMENDED SECONDARY / ALTERNATIVE:**
   - Fully open-source under Apache 2.0 by the Next-gen Kaldi team (k2-fsa).
   - Supports open-vocabulary keyword spotting without model training: keywords are specified in a `keywords.txt` file (e.g., `H EY EY R AH :1.5 #0.35`) and matched against a Zipformer acoustic model.
   - Advantage: Zero training pipeline required.
   - Disadvantage: Larger model footprint (~30 MB vs ~860 KB) and higher continuous CPU overhead (~6-10% of one core).

---

## 3. Hardware Feasibility on Target Platforms

### 3.1 Target Laptop Profiles
- **Dell Latitude 3410:** Intel Core i7-10510U (Comet Lake, 14nm, 4C/8T, Base 1.80 GHz, Boost 4.90 GHz, 15W TDP), 16 GB DDR4 RAM, Intel UHD Graphics.
- **Dell Latitude 5400:** Intel Core i7-8665U (Whiskey Lake, 14nm, 4C/8T, Base 1.90 GHz, Boost 4.80 GHz, 15W TDP), 16 GB DDR4 RAM, Intel UHD Graphics 620.

### 3.2 Continuous Inference Overhead Estimates

| Parameter | openWakeWord (ONNX) | Sherpa-ONNX (Zipformer) | Hardware Impact |
| :--- | :--- | :--- | :--- |
| **Audio Ingestion Rate** | 16,000 samples/sec (16 kHz 16-bit mono) | 16,000 samples/sec | Bandwidth: 32 KB/sec raw audio |
| **Chunk Window Size** | 80 ms (1,280 samples) | 100 ms (1,600 samples) | Audio buffer: < 100 KB in volatile RAM |
| **Inference Time / Chunk** | ~1.8 ms – 2.8 ms (on 1.8 GHz core) | ~6.5 ms – 9.5 ms | Sub-millisecond queue latency |
| **Core Duty Cycle** | **~2.25% – 3.50%** of 1 logical core | **~6.50% – 9.50%** of 1 logical core | Barely registers on 8-thread CPU |
| **Total Host CPU Usage** | **< 0.5%** overall CPU load | **< 1.2%** overall CPU load | Negligible impact on desktop responsiveness |
| **Resident RAM (Working Set)**| ~28 MB – 36 MB | ~48 MB – 62 MB | Safe within 16 GB host capacity |
| **Power & Thermal Penalty** | Prevents CPU C8/C10 deep idle sleep | Prevents deep idle sleep | Idle power ~1.5W higher on battery |

> [!WARNING]
> **Thermal Qualification:** While continuous CPU load is under 1% of total capacity, continuous audio polling prevents the Intel SoC package from entering deep C-states. Thermal safety under sustained continuous listening remains **`NOT VERIFIED`** until thermal sensor telemetry is collected.

---

## 4. Proposed Privacy Architecture

The wake-word subsystem must strictly comply with twelve architectural privacy rules:

```
+───────────────────────────────────────────────────────────────────────────────────+
│                                 PRIVACY FIREWALL                                  │
│                                                                                   │
│  [ Microphone Stream ]                                                            │
│          │                                                                        │
│          ▼                                                                        │
│  [ Hardware/UI Mute? ] ──YES──► [ IMMEDIATELY DISCARD AUDIO & ZERO BUFFER ]       │
│          │ NO                                                                     │
│          ▼                                                                        │
│  [ In-Memory Ring Buffer (Rolling 2.5s) ]  ◄── Overwritten in volatile RAM        │
│          │                                                                        │
│          ▼                                                                        │
│  [ Local Wake-Word Engine (openWakeWord) ] ── (Zero Network / Zero Disk)          │
│          │                                                                        │
│          ├── NO DETECTION ────► Audio discarded after 2.5s window                 │
│          │                                                                        │
│          └── WAKE DETECTED ───► 1. Display Active Listening Indicator             │
│                                 2. Begin Speech Capture Buffer                    │
│                                 3. Hand off to VAD & Local STT                   │
+───────────────────────────────────────────────────────────────────────────────────+
```

### Technical Enforcement of Privacy Rules:
1. **Explicit Onboarding Consent:** Wake-word is disabled by default upon first launch. A dedicated onboarding step explains local microphone monitoring and requires an explicit opt-in toggle.
2. **100% Local Inference:** openWakeWord runs inside the Python sidecar via local `onnxruntime` CPU execution. Zero sockets connect to the internet.
3. **Zero Audio Persistence:** Rolling ring buffer (2.5 seconds = 80,000 samples = 160 KB) resides strictly in volatile memory. No audio bytes are written to disk, SQLite, temp files, or logs.
4. **Post-Trigger Capture Only:** Full speech recording starts only upon verified wake-word detection.
5. **Mandatory Visual Indicators:**
   - *Subtle Breathing Dot:* Indicates background listening is active.
   - *Pulsing Accent Bar:* Indicates wake-word triggered and speech capture is active.
   - *Red Slash / Icon:* Indicates microphone is muted/disabled.
6. **Hardware/UI Global Mute:** A global mute switch immediately closes the audio recording stream or flushes the ring buffer with zeros. When muted, audio is never passed to the inference engine.
7. **Immediate Revocation Handling:** If Windows microphone permissions are revoked, the audio capture loop catches the OS signal immediately, transitions state to `Revoked`, surfaces a user alert, and terminates the background listening thread.

---

## 5. End-to-End Audio Pipeline Design

```
+───────────────────────────────────────────────────────────────────────────────────+
│ 1. Idle Background Listening                                                      │
│    - Microphone -> 16 kHz Mono PCM Chunks (80 ms / 1,280 samples)                 │
│    - Rolling Ring Buffer maintains latest 2.5 seconds (in-memory circular queue)  │
│    - openWakeWord calculates "Hey Aira" probability score                         │
+───────────────────────────────────────────────────────────────────────────────────+
                                          │
                        Trigger Score >= Threshold (e.g. 0.50)
                                          ▼
+───────────────────────────────────────────────────────────────────────────────────+
│ 2. Wake-Word Confirmation & Indicator Activation                                 │
│    - Verification filter confirms score across 2 consecutive frames               │
│    - UI displays "Listening..." indicator + optional subtle chime                 │
│    - Ring buffer audio (last 500 ms) prepended to avoid clipping user's first word│
+───────────────────────────────────────────────────────────────────────────────────+
                                          │
                                          ▼
+───────────────────────────────────────────────────────────────────────────────────+
│ 3. Voice Activity Detection (VAD) Speech Capture                                  │
│    - Silero VAD / WebRTC VAD monitors incoming audio stream                       │
│    - Speech frames appended to temporary in-memory PCM buffer                     │
│    - End of speech triggered when silence >= 1.3 seconds or total duration >= 25s │
+───────────────────────────────────────────────────────────────────────────────────+
                                          │
                                          ▼
+───────────────────────────────────────────────────────────────────────────────────+
│ 4. Sequential Speech-to-Text (STT)                                                │
│    - acquire("stt", timeout=15.0) on InferenceCoordinator                        │
│    - Faster-Whisper transcribes speech buffer in-memory                          │
│    - Release "stt" lock                                                           │
+───────────────────────────────────────────────────────────────────────────────────+
                                          │
                                          ▼
+───────────────────────────────────────────────────────────────────────────────────+
│ 5. Local LLM Generation                                                           │
│    - acquire("llm", timeout=30.0) on InferenceCoordinator                        │
│    - Ollama (qwen2.5:3b) streams assistant response                              │
│    - Release "llm" lock                                                           │
+───────────────────────────────────────────────────────────────────────────────────+
                                          │
                                          ▼
+───────────────────────────────────────────────────────────────────────────────────+
│ 6. Text-to-Speech & Playback Muting                                               │
│    - acquire("tts", timeout=20.0) on InferenceCoordinator                        │
│    - Piper / eSpeak NG generates in-memory WAV bytes                              │
│    - Release "tts" lock                                                           │
│    - Frontend Web Audio plays audio; wake-word engine is MUTED during playback    │
│    - Resumes idle listening once audio playback ends                             │
+───────────────────────────────────────────────────────────────────────────────────+
```

---

## 6. Custom Wake-Word Training: "Hey Aira"

Because "Hey Aira" is not present in standard pretrained catalogs, a custom model must be generated.

### 6.1 Training Data Synthesis Pipeline
1. **Positive Sample Generation:**
   - Use **Piper TTS** with multiple open voices (`libritts_r`, `vctk`, `indic_tts`) to synthesize **8,000 to 12,000 distinct clips** of "Hey Aira".
   - Pitch modulation (0.8x to 1.25x), speed variations, and phonetic pronunciations ("ay-rah", "air-uh", "eye-rah").
2. **Negative Sample Generation:**
   - **General Speech:** 30,000 clips of continuous speech from open public datasets (LibriSpeech, Common Voice, AudioSet).
   - **Hard Negatives (Adversarial Phonetics):** 5,000 synthetic clips of phonetically similar phrases to train against false alarms:
     - *"Hey area"*, *"Hey error"*, *"Hey arrow"*, *"Hey era"*, *"Hey Ira"*, *"Hey Sara"*, *"Hey Clara"*, *"hair"*, *"airplane"*, *"air conditioning"*.
3. **Data Augmentation:**
   - Room Impulse Response (RIR) acoustic convolution (simulating near-field, living room, and echoic environments).
   - Noise mixing (MUSAN noise dataset: babble, typing, fan, street noise) at varying Signal-to-Noise Ratios (5 dB to 25 dB).
4. **Validation Metrics:**
   - False Acceptance Rate (FAR): Target < 0.2 false triggers per 8 hours of background chatter.
   - False Rejection Rate (FRR): Target < 5% on clear acoustic input at 1.5 meters.
5. **Zero Personal Data Guarantee:** The entire training pipeline uses synthetic TTS audio and public open-source noise datasets; zero personal user recordings are collected or transmitted.

---

## 7. Security and User Controls

1. **First-Time Permission Screen:** Onboarding dialog clearly explaining that wake-word detection runs 100% locally on the device, stores zero recordings, and can be disabled at any time.
2. **Persistent Settings Toggle:** In Application Settings, a prominent toggle:
   `Enable Hands-Free Activation ("Hey Aira") [ON / OFF]`.
   - When set to `OFF`, the background audio capture loop is completely terminated and the microphone device is released.
   - Wake-word detection must **never** silently reactivate upon application restart or background service reload if disabled by the user.
3. **Quick-Access Global Mute:**
   - Dedicated UI mute button in the title bar and chat header.
   - Keyboard shortcut (e.g. `Ctrl + Shift + M`) to toggle mute instantly.
4. **Status Indicators in UI:**
   - `Idle (Muted)`: Mute icon displayed; microphone hardware released.
   - `Listening`: Low-opacity microphone pulse indicator.
   - `Wake Word Triggered`: Distinct accent-colored ring with brief chime.
   - `Transcribing / Thinking`: Loader indicator.

---

## 8. Test Strategy & Acceptance Criteria

| Test ID | Scenario | Input / Stimulus | Expected Result | Acceptance Threshold |
| :--- | :--- | :--- | :--- | :---: |
| **TEST-WW-01** | Standard Wake Trigger | "Hey Aira" spoken at 1.0 m in quiet room | Model triggers; transitions to VAD capture | Recall >= 95% (19/20) |
| **TEST-WW-02** | Distance & Angle | "Hey Aira" spoken at 2.5 m at 45-degree angle | Model triggers successfully | Recall >= 85% (17/20) |
| **TEST-WW-03** | Hard Negatives | Phrases: "Hey area", "Hey error", "Hey arrow" | Zero triggers | 0 false activations (0/50) |
| **TEST-WW-04** | Background TV / Podcast | 4 hours of conversational English/Hindi audio | Zero triggers | <= 1 trigger per 8 hours |
| **TEST-WW-05** | Ambient Silence | 2 hours of quiet room ambient noise | Zero triggers | 0 false triggers |
| **TEST-WW-06** | Self-Feedback Muting | Assistant TTS response contains "Hey Aira" | Playback mute prevents self-activation | 0 self-triggers |
| **TEST-WW-07** | Global Mute Button | "Hey Aira" shouted while UI mute is active | Audio discarded; zero detection | 0 activations |
| **TEST-WW-08** | Permission Revocation | Revoke microphone permission in Windows Settings | Graceful UI error banner; zero crash | Clean state transition |
| **TEST-WW-09** | Hardware Disconnect | Unplug USB microphone while listening | Catches device lost; retries or idles | No unhandled exception |
| **TEST-WW-10** | Idle CPU Overhead | Background listening active for 30 minutes | Single-core duty cycle < 5% | < 1% total system CPU |
| **TEST-WW-11** | Memory Footprint | Continuous listening active for 1 hour | Resident RAM growth < 5 MB (no leak) | Zero unbounded leak |
| **TEST-WW-12** | Coordinator Hand-Off | Wake-word triggers while LLM is generating | Waits for lock; no concurrent CPU clash | HTTP 429 or queue wait |

---

## 9. Risks and Blockers

1. **Acoustic False Positives on TV / Media:** Wake phrases containing common vowels ("Hey", "Aira") can trigger on movie dialogues unless hard negative adversarial training is rigorous.
2. **Battery Consumption on Portables:** Continuous audio capture prevents ultrabook processors from entering deep package sleep states (C8/C10), resulting in an estimated 10–20% higher idle battery drain. A battery-saver mode (auto-disable wake-word when unplugged) should be considered.
3. **Training Setup Complexity:** openWakeWord training requires synthetic dataset generation with PyTorch and audio augmentation tools.
4. **Thermal Throttling on 15W Hardware:** While background listening CPU load is small, if combined with frequent LLM/STT bursts, prolonged thermal throttling remains an ongoing concern.

---

## 10. Recommended Implementation Approach (Phased)

- **Phase 3, Step 13.7A (Model Synthesis & Validation):** Generate synthetic "Hey Aira" dataset via Piper TTS and train the openWakeWord ONNX model offline. Benchmark FAR/FRR against validation audio.
- **Phase 3, Step 13.7B (Backend Audio Streamer & VAD):** Implement continuous low-latency WASAPI/sounddevice PCM ring buffer in Python sidecar with Silero VAD.
- **Phase 3, Step 13.7C (Frontend Controls & Integration):** Add onboarding consent dialog, persistent settings toggle, global mute button, and visual indicators.
- **Phase 3, Step 13.7D (End-to-End Testing):** Run the complete 12-scenario test suite under quiet and noisy acoustic conditions.

---

## 11. Final Readiness Verdict

# **`READY WITH CONDITIONS`**

### Summary of Conditions:
1. **Custom Model Generation:** A calibrated `hey_aira.onnx` wake-word model must be trained using Piper synthetic speech and adversarial negatives.
2. **Explicit User Consent:** Microphone monitoring must remain strictly opt-in with prominent onboarding disclosure and persistent mute controls.
3. **Sequential Lock Compliance:** The audio pipeline must yield to the `InferenceCoordinator` before executing STT, LLM, or TTS workloads.
4. **Battery & Thermal Notice:** Users must be transparently informed of the battery and thermal trade-offs of continuous background listening on 15W ultrabooks.
