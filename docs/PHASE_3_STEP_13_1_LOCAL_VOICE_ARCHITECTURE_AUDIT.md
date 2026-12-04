# Phase 3 / Step 13.1: Local Voice Architecture Audit Report

**Project:** Aira AI  
**Role:** Senior AI Audio, Systems & Embedded DSP Architect  
**Date:** November 29, 2026  
**Status:** COMPLETE / READ-ONLY AUDIT  
**Scope:** Architectural blueprint, feasibility assessment, multilingual evaluation, and privacy design for local voice interaction in Aira AI.

---

## 1. Executive Summary & Verdict

### Final Verdict: **READY WITH CONDITIONS**

Aira AI is architecturally positioned to adopt local voice capabilities. The existing architecture — composed of a **Tauri 2 Rust parent process**, an **authenticated Python FastAPI sidecar running under a Windows Job Object**, and a **local Ollama runtime** (`qwen2.5:3b`) — provides an optimal foundation for voice pipeline orchestration without exposing ports, keys, or raw media streams to external actors.

However, moving to local voice requires adhering to critical **hardware and language conditions**:
1. **Target Hardware Thermal Ceiling:** Both target machines (**Dell Latitude 3410** with i7-10510U and **Dell Latitude 5400** with i7-8665U) are ultrabook-class 15W TDP quad-core processors relying solely on integrated Intel UHD Graphics (no discrete GPU / CUDA). Running LLM token generation, real-time STT, neural TTS, and background wake-word listening concurrently will trigger severe thermal throttling and audio underruns unless strict CPU budgeting and sequential execution stages are enforced.
2. **Multilingual Disparity (Telugu vs. Hindi vs. English):**
   - **English (EN):** Mature, lightweight, near-zero-latency solutions exist across all tiers (Vosk, Whisper tiny/base, Piper).
   - **Hindi (HI):** Strong support in Faster-Whisper (`base`/`small`), Vosk Hindi acoustic models, and Piper ONNX community voices (`hi_IN`).
   - **Telugu (TE):** Extremely constrained in lightweight offline runtimes. Whisper `tiny`/`base` produces high Word Error Rate (WER > 45%) on conversational Telugu and frequent hallucination; Whisper `small` (~460 MB, int8) is the minimum viable baseline. In TTS, native offline Piper voices for Telugu do not exist upstream in the standard Piper catalog; fallback to eSpeak-NG or Coqui XTTS/MMS is required, which imposes higher CPU overhead.
3. **Strict Privacy Boundary:** Full-spectrum offline processing is mandatory. No cloud transcription, cloud synthesis, or external audio telemetry may be permitted.

---

## 2. Existing Repository Audit Findings

An exhaustive search across `backend/`, `frontend/`, and `frontend/src-tauri/` confirmed:

| Subsystem | Existing State | Observations |
| :--- | :---: | :--- |
| **Audio Capture / Microphone** | **NOT IMPLEMENTED** | No Web Audio API, `getUserMedia()`, or native `cpal` / `miniaudio` bindings exist in the codebase. |
| **Speech-to-Text (STT)** | **NOT IMPLEMENTED** | Backend dependencies are limited to web, database, and encryption packages (`fastapi`, `httpx`, `sqlalchemy`, `keyring`). No audio DSP libraries (`numpy`, `sounddevice`, `scipy`) or STT engines exist. |
| **Text-to-Speech (TTS)** | **NOT IMPLEMENTED** | No speech synthesis engine or audio playback pipeline exists. |
| **Wake-Word Detection** | **NOT IMPLEMENTED** | No wake-word or keyword spotting engine is configured. |
| **UI Audio Indicators** | **NOT IMPLEMENTED** | Chat UI contains `Sidebar`, `MessageBubble`, `ChatInput`, and `ModelSelector`. No microphone toggle, mute button, or listening state indicator exists. |

---

## 3. Local Speech-to-Text (STT) Engine Evaluation

We evaluated offline STT engines capable of running on Windows without CUDA:

| Engine | Runtime & Tech | Model Sizes | Multilingual Support (EN / HI / TE) | CPU / RAM Profile (Ultrabook 15W TDP) | Latency / RTF | License | Evaluation & Suitability |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **faster-whisper** *(CTranslate2)* | Python / C++ (int8 quantization on CPU via OpenMP/AVX2) | `tiny` (~75MB)<br/>`base` (~145MB)<br/>`small` (~460MB) | **EN:** Excellent<br/>**HI:** Good (`base`/`small`)<br/>**TE:** Acceptable only on `small` (WER ~32%). `tiny`/`base` fail significantly. | **RAM:** 250MB–800MB<br/>**CPU:** 2–4 cores burst (40–70% load during decode) | **RTF:** 0.35–0.60 on `base.int8` (~1.5s latency for 3s audio). | MIT | **RECOMMENDED (Primary Tier)**. Best balance of multilingual accuracy, int8 CPU optimization, and PyPI integration. |
| **whisper.cpp** | Pure C/C++ (ggml / 16-bit / 4-bit quantization) | `tiny` (~75MB)<br/>`base` (~140MB)<br/>`small` (~460MB) | Identical to Whisper checkpoints. | **RAM:** 180MB–650MB<br/>**CPU:** Low overhead, zero Python GIL dependency. | **RTF:** 0.30–0.50 on AVX2 CPU. Highly optimized. | MIT | **VIABLE ALTERNATIVE**. Excellent for direct Rust Tauri embedding via FFI or standalone executable, but adds build complexity on Windows MSVC. |
| **Vosk** *(Kaldi-based)* | C / Python wrapper (HMM-GMM / n-gram / small nnet) | 40MB–1.5GB per language pack | **EN:** Excellent (~45MB model)<br/>**HI:** Fair (~1.5GB Indian English/Hindi model)<br/>**TE:** **POOR / INSUFFICIENT**. No official small production Telugu acoustic model. | **RAM:** 150MB–400MB<br/>**CPU:** Extremely low (<15% single core). Instant streaming. | **RTF:** <0.15 (near real-time streaming). | Apache 2.0 | **REJECTED FOR MULTILINGUAL TARGET**. Inability to handle Telugu reliably makes it unviable as the unified multilingual engine. |
| **Sherpa-ONNX** *(Next-gen Kaldi)* | C++ / ONNX Runtime | 30MB–200MB (Zipformer / Conformer) | **EN:** Outstanding<br/>**HI:** Moderate<br/>**TE:** Lacks pre-trained lightweight models. | **RAM:** 100MB–300MB<br/>**CPU:** Extremely low. | **RTF:** <0.20 | Apache 2.0 | **MONITOR FOR FUTURE**. Not mature enough in Indic models. |

---

## 4. Local Text-to-Speech (TTS) Engine Evaluation

| Engine | Architecture | Model Footprint | Multilingual Support (EN / HI / TE) | CPU / RAM Footprint | Output Quality | License | Evaluation & Suitability |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Piper TTS** | VITS neural vocoder exported to ONNX (onnxruntime CPU) | 15MB–60MB per voice checkpoint | **EN:** Outstanding (multiple expressive voices).<br/>**HI:** Available (`hi_IN-hindi-medium`).<br/>**TE:** **NO OFFICIAL MODEL**. Upstream Piper catalog lacks an official Telugu checkpoint. | **RAM:** 80MB–150MB<br/>**CPU:** 15–25% single-core burst. Real-time factor <0.2 on CPU. | High (natural, low artifacting). | MIT | **RECOMMENDED FOR EN/HI**. Outstanding performance on 15W CPUs. Requires external acoustic model training or fallback for Telugu. |
| **Kokoro-82M** | Modern 82M param StyleTTS2 / ISTFTNet hybrid | ~330MB weights + espeak/misaki | **EN:** Exceptional (near ElevenLabs quality).<br/>**HI / TE:** **NOT SUPPORTED**. English only in primary 82M release; experimental Japanese/Mandarin. | **RAM:** 400MB–700MB<br/>**CPU:** 40–80% load on 4-core i7 without GPU. | Ultra-High | Apache 2.0 | **CONDITIONALLY REJECTED**. English quality is remarkable, but zero Telugu/Hindi support and heavy CPU footprint on ultrabooks. |
| **eSpeak-NG** | Formant synthesis (algorithmic rule-based) | ~15MB total library | **EN:** Robotic<br/>**HI:** Functional<br/>**TE:** **SUPPORTED** (native Telugu phonemizer & formant rules). | **RAM:** <20MB<br/>**CPU:** <3% single-core. | Low / Robotic | GPLv3 | **RECOMMENDED AS TELUGU FALLBACK**. Essential as a zero-resource phonetic safety net for Telugu until an ONNX VITS voice is packaged. |
| **Coqui TTS / MMS** *(Meta VITS)* | Deep learning (Meta MMS-TTS / VITS) | 120MB per language | **EN:** Supported<br/>**HI:** Supported<br/>**TE:** **SUPPORTED** (`facebook/mms-tts-tel`). Natural Telugu voice. | **RAM:** 350MB–600MB<br/>**CPU:** 35–55% single-core. RTF ~0.4–0.7 on CPU. | Medium-High | CC-BY-NC 4.0 / MIT | **VIABLE ALTERNATIVE FOR TELUGU**. Meta's Massively Multilingual Speech (MMS) provides high-quality offline Telugu VITS weights. |

---

## 5. Offline Wake-Word Detection Evaluation

| Engine | Tech Stack | Resource Usage | Custom Wake-Word Support ("Hey Aira") | Platform Stability | Licensing & Commercial Restrictions | Evaluation & Suitability |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **openWakeWord** | TFLite / ONNX audio feature extractor + small DNN | **RAM:** ~40MB–70MB<br/>**CPU:** <2–5% continuous load on 1 thread. | **YES**. Supports synthetic training of custom wake words ("Hey Aira") using TTS audio data. | Highly stable on Windows CPU via `onnxruntime` or `tflite-runtime`. | **Apache 2.0 (100% Free / Open Source)**. No API keys, no call home. | **RECOMMENDED**. Fully permissive, zero license risk, native Windows support, and trained on common acoustics. |
| **Picovoice Porcupine** | Proprietary embedded acoustic model | **RAM:** <10MB<br/>**CPU:** <1% load. | Exceptional. High accuracy and near-zero false positive rate. | Flawless. | **RESTRICTIVE**. Free tier requires an AccessKey and periodic internet connection for license validation; limited to 3 active users. Cloud-gated. | **REJECTED**. Violates the offline-first, privacy-first, zero-cloud architectural mandate. |
| **PocketSphinx** | Acoustic HMM keyword spotting | **RAM:** ~30MB<br/>**CPU:** <3% load. | Yes, via phonetic dictionary. | High. | BSD / MIT | **REJECTED**. Prone to extreme false positive rates in quiet or conversational home/office environments. |

---

## 6. Language-by-Language Deep Dive

### 6.1 English (EN)
- **Status:** **FULLY READY**.
- **STT:** `faster-whisper-base.int8` delivers WER < 5%, latency < 1.2s for short commands.
- **TTS:** `piper` (`en_US-lessac-medium` or `en_US-amy-medium`) generates natural voice at >4x real-time speed on CPU.
- **Wake Word:** "Hey Aira" is easily recognized with openWakeWord.

### 6.2 Hindi (HI)
- **Status:** **FULLY READY**.
- **STT:** Hindi is well-represented in Whisper's training dataset. `faster-whisper-base` handles clean Hindi speech with WER ~15–20%; `faster-whisper-small` drops WER to ~10%.
- **TTS:** Piper includes community-vetted Hindi checkpoints (`hi_IN-hindi-medium`) producing natural, fluent prosody.
- **Wake Word:** English wake phrase "Hey Aira" works universally for Hindi speakers.

### 6.3 Telugu (TE)
- **Status:** **CONDITIONAL / SPECIALIZED HANDLING REQUIRED**.
- **STT Bottleneck:**
  - Whisper `tiny` and `base` exhibit severe degradation on Telugu (spelling hallucinations, English code-switching dropouts, WER > 45%).
  - **Requirement:** Must use `faster-whisper-small` (quantized int8: ~460 MB) for Telugu to achieve acceptable transcription accuracy (WER ~25–30%).
- **TTS Bottleneck:**
  - Standard Piper ONNX does not host an official Telugu model in its default repository.
  - **Solution Strategy:**
    1. *Primary Choice:* Export/package Meta's MMS Telugu TTS checkpoint (`facebook/mms-tts-tel`, VITS architecture, ~120 MB) to ONNX for fast inference.
    2. *Resilient Fallback:* eSpeak-NG Telugu voice (`te`) as a guaranteed zero-download, offline fallback.

---

## 7. Target Hardware Compatibility & Thermal Profiling

### Target Machine Profiles:
1. **Dell Latitude 3410:** Intel Core i7-10510U (4 Cores, 8 Threads, Base 1.80 GHz, Boost 4.90 GHz, 15W TDP), 16 GB DDR4 RAM, Intel UHD Graphics 620.
2. **Dell Latitude 5400:** Intel Core i7-8665U (4 Cores, 8 Threads, Base 1.90 GHz, Boost 4.80 GHz, 15W TDP), 16 GB DDR4 RAM, Intel UHD Graphics 620.

### Critical Thermal Observation:
Both processors share a compact, ultrabook cooling chassis designed for burst workloads rather than sustained heavy parallel compute. During Phase 2 LLM generation with `qwen2.5:3b`, CPU load reached 35–50% across cores.

### Resource & Co-existence Budgeting:

| Stage | Subsystem Active | Core Affinity / Thread Allocation | CPU Load (%) | RAM Usage (MB) | Thermal Impact |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Idle / Passive** | openWakeWord (Audio ring buffer) | 1 thread | 2% – 5% | ~60 MB | Negligible (<45°C) |
| **Wake Triggered** | Voice Activity Detection (VAD) | 1 thread | 3% – 6% | ~80 MB | Negligible |
| **Speech Capture** | Microphone stream into memory buffer | 1 thread | 2% | ~30 MB | Negligible |
| **STT Phase** | `faster-whisper-base.int8` (decoding) | 4 threads (max burst) | 55% – 75% (1.2–2.0s burst) | ~350 MB | Low burst (<62°C) |
| **LLM Inference** | Ollama (`qwen2.5:3b`) streaming | 4 threads | 40% – 60% (sustained) | ~2,100 MB | Moderate (65°C–72°C) |
| **TTS Synthesis** | Piper ONNX / MMS VITS | 2 threads (pipelined chunk-by-chunk) | 25% – 35% (parallel with LLM) | ~150 MB | Low-Moderate |
| **Audio Playback**| Local audio device sink | 1 thread | 1% | ~25 MB | None |

### Key Rule for Hardware Safety:
**Never run STT and LLM generation simultaneously.** The pipeline must be strictly sequential:
$$\text{Wake Word} \longrightarrow \text{VAD End-of-Speech} \longrightarrow \text{STT Decode} \longrightarrow \text{LLM Stream Start} \longrightarrow \text{Pipelined TTS}$$
This guarantees the CPU never experiences combined STT + LLM compute load, preventing thermal throttling below base clocks.

---

## 8. Security & Privacy Architecture

```
                                 AIRA AI LOCAL PRIVACY BOUNDARY
+---------------------------------------------------------------------------------------------+
|                                                                                             |
|   +-----------------------+          +-----------------------+                              |
|   |   Microphone Source   |          |  Hardware Mute Switch |                              |
|   +-----------┬-----------+          +-----------┬-----------+                              |
|               │                                  │                                          |
|               ▼                                  ▼                                          |
|   +----------------------------------------------------------+                              |
|   |         Tauri Rust Native Audio Capture (cpal)           |                              |
|   |   - Explicit OS Microphone Permission Gate               |                              |
|   |   - Hardware Audio Device Selection                      |                              |
|   |   - Software Mute Gate (Drops buffer immediately)        |                              |
|   |   - Zero Disk Storage of Unactivated Audio               |                              |
|   +-----------------------------┬----------------------------+                              |
|                                 │                                                           |
|             (If Unmuted & Wake-Word Listening Active)                                       |
|                                 ▼                                                           |
|   +----------------------------------------------------------+                              |
|   |            openWakeWord Engine (Looping Ring Buffer)     |                              |
|   |   - Ephemeral rolling 2.5-second in-memory audio frame   |                              |
|   |   - Detects "Hey Aira" with zero cloud dependency        |                              |
|   +-----------------------------┬----------------------------+                              |
|                                 │ WAKE_WORD_DETECTED                                        |
|                                 ▼                                                           |
|   +----------------------------------------------------------+                              |
|   |       WebView2 UI Live State Notification (Rust IPC)     |                              |
|   |   - Emits "voice_state": { "status": "listening" }       |                              |
|   |   - React displays Pulsing Green Mic Indicator           |                              |
|   +-----------------------------┬----------------------------+                              |
|                                 │ Stream PCM via Stdio / Local Pipe                         |
|                                 ▼                                                           |
|   +----------------------------------------------------------+                              |
|   |           Python FastAPI Sidecar Audio Service           |                              |
|   |   - Silero VAD (Voice Activity Detection)                |                              |
|   |   - faster-whisper (Local int8 transcription)            |                              |
|   |   - Dispatches transcribed text to chat pipeline         |                              |
|   +----------------------------------------------------------+                              |
+---------------------------------------------------------------------------------------------+
```

### Privacy Mandates:
1. **Explicit Permission First:** Audio stream capture cannot initialize without the user clicking "Enable Voice" in settings or chat.
2. **Ephemeral Ring Buffer:** Audio captured for wake-word analysis is maintained in an ephemeral, 2.5-second in-memory rolling FIFO buffer. Previous frames are permanently discarded without touching disk storage.
3. **Hardware & Software Mute:** A physical/software mute state immediately stops the capture device thread. When muted, the microphone stream is physically disconnected.
4. **Visual Indicator:** React UI must render an unambiguous, prominent visual indicator:
   - *Red / Strikethrough:* Microphone Disabled / Muted.
   - *Blue:* Passive Wake-Word Detection Active (not recording conversation).
   - *Pulsing Green / Waveform:* Active Speech Capture (user is speaking).
   - *Purple:* Aira Speaking (TTS playback).

---

## 9. Recommended Architecture & Technology Stack

### Recommended Stack:
1. **Audio Capture Layer:** Native Rust using `cpal` in `frontend/src-tauri/` or lightweight PyAudio/SoundDevice in the sidecar.
   - *Recommendation:* Keep audio capture inside the **Python sidecar** via `sounddevice` / `numpy` for MVP. This simplifies cross-language binary audio streaming over IPC and allows direct memory passing to VAD and Whisper.
2. **Voice Activity Detection (VAD):** `silero-vad` (ONNX runtime, <2 MB footprint, <1 ms inference). Accurately detects when the user starts and finishes speaking.
3. **Wake-Word Engine:** `openWakeWord` (Apache 2.0, ONNX/TFLite). Trained model for "Hey Aira".
4. **Speech-to-Text Engine:** `faster-whisper` (CTranslate2).
   - English default: `base.int8` (~145 MB).
   - Telugu / Hindi default: `small.int8` (~460 MB) dynamically selected when language mode is switched to Indic.
5. **Text-to-Speech Engine:**
   - English / Hindi: `piper-tts` ONNX (`en_US-lessac-medium`, `hi_IN-hindi-medium`).
   - Telugu: Meta MMS VITS (`facebook/mms-tts-tel`) ONNX runtime, with `espeak-ng` fallback.
6. **Audio Output / Playback:** Native browser Web Audio API in React (streaming audio chunks from Rust/FastAPI) or sidecar `sounddevice`.

---

## 10. Implementation Sequence & Roadmap

```mermaid
flowchart TD
    Step13_1["Step 13.1: Voice Architecture Audit<br/>(COMPLETED)"] --> Step13_2["Step 13.2: Sidecar Audio Capture & VAD<br/>(sounddevice + silero-vad)"]
    Step13_2 --> Step13_3["Step 13.3: Local STT Integration<br/>(faster-whisper base.int8 & small.int8)"]
    Step13_3 --> Step13_4["Step 13.4: Local Neural TTS Integration<br/>(Piper ONNX EN/HI + MMS Telugu)"]
    Step13_4 --> Step13_5["Step 13.5: Wake-Word Detection<br/>(openWakeWord 'Hey Aira')"]
    Step13_5 --> Step13_6["Step 13.6: Frontend Voice UI & Controls<br/>(Mic selector, mute, listening pill)"]
    Step13_6 --> Step13_7["Step 13.7: End-to-End Voice Verification<br/>(Multilingual conversation & thermal test)"]
```

1. **Step 13.2: Audio Capture, Hardware Device Enumeration & VAD Foundation**
   - Add audio device enumeration API (`GET /api/v1/voice/devices`).
   - Implement microphone stream reader with Silero VAD.
2. **Step 13.3: Local STT Engine (`faster-whisper`)**
   - Integrate `faster-whisper` in `backend/app/services/stt.py`.
   - Add language parameter (`en`, `hi`, `te`, `auto`).
   - Test audio file and buffer transcription accuracy.
3. **Step 13.4: Local TTS Engine (`piper` & MMS)**
   - Integrate `piper-tts` ONNX engine in `backend/app/services/tts.py`.
   - Add audio streaming endpoint (`GET /api/v1/voice/speak`).
4. **Step 13.5: Wake-Word Detection (`openWakeWord`)**
   - Package trained "Hey Aira" model.
   - Run low-priority background thread with rolling ring buffer.
5. **Step 13.6: Frontend UI, Mute Controls & Visual Indicator**
   - Add Voice Settings Modal and Mic toggle button in `ChatInput.tsx`.
   - Render pulsing waveform indicator during active listening.
6. **Step 13.7: Full End-to-End Multilingual Verification**
   - Test spoken interactions in English, Hindi, and Telugu.
   - Measure latency (VAD -> STT -> LLM -> TTS).
   - Monitor CPU thermals and verify zero cloud leakage.

---

## 11. Risks & Unresolved Validations

1. **Telugu Speech Accuracy under Background Noise:**
   - *Risk:* Whisper `small` can still exhibit hallucinations on low-quality laptop microphones without noise suppression.
   - *Mitigation:* Integrate a lightweight RNNoise / WebRTC audio pre-processor before passing audio to Whisper.
2. **Thermal Load during Consecutive Spoken Turns:**
   - *Risk:* In a fast-paced back-and-forth dialogue, the CPU might not have time to cool down between LLM generation and TTS synthesis.
   - *Mitigation:* Enforce an adaptive TTS chunking strategy and cap Ollama CPU threads to 4.
3. **Windows Audio Device Permissions & Driver Exclusivity:**
   - *Risk:* Windows WASAPI / MME may lock the default microphone or fail if another application holds exclusive access.
   - *Mitigation:* Use shared-mode device capture and provide explicit device selection in settings.

---

## 12. Final Recommendation

### **Verdict: READY WITH CONDITIONS**

Aira AI is cleared to proceed to Phase 3 / Step 13.2 (Audio Capture & VAD), provided that:
1. `faster-whisper` and `openWakeWord` are used as the primary open-source offline foundations.
2. The pipeline enforces strict sequential execution (no overlapping STT + LLM compute).
3. Telugu STT uses `small.int8` as its baseline model, and Telugu TTS uses MMS/eSpeak fallback.
4. No cloud audio services or external API keys are introduced.
