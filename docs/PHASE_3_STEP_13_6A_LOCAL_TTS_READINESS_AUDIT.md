# Aira AI — Phase 3 / Step 13.6A: Local Text-to-Speech (TTS) Readiness Audit

## 1. Executive Summary

This document presents a comprehensive, read-only technical audit evaluating the readiness of the **Aira AI** local desktop application for offline Text-to-Speech (TTS) synthesis.

The audit assesses:
1. **Existing Architecture:** Audio, voice, playback, and backend services.
2. **TTS Technologies:** Piper, eSpeak NG, Sherpa-ONNX, Kokoro-82M, Coqui XTTS/MMS.
3. **Multilingual Feasibility:** Acoustic voice availability and phonemic coverage for English, Hindi, and Telugu.
4. **Licensing & Commercial Use:** Review of engine licenses, voice model datasets, and redistribution restrictions.
5. **Hardware Compatibility & Thermals:** Compute, RAM, and thermal viability on the dual target machines:
   - Dell Latitude 3410 (Intel Core i7-10510U, 15W TDP, 16 GB RAM, Intel UHD Graphics)
   - Dell Latitude 5400 (Intel Core i7-8665U, 15W TDP, 16 GB RAM, Intel UHD Graphics)
6. **System Integration:** Compatibility with Python 3.12.10, Windows 11, the FastAPI sidecar, the `InferenceCoordinator`, and Tauri 2 audio playback.
7. **Pipeline Scheduling:** Sequential execution strategy across Wake Word, STT, LLM, and TTS to minimize CPU pressure and eliminate concurrency contention.

### Final Verdict: **READY WITH CONDITIONS**

Aira AI's architecture is positioned for local, offline TTS integration. However, production readiness is subject to **critical unresolved conditions**:
- **Acoustic Asymmetry in Indic Languages:** English (`en_US`) and Hindi (`hi_IN`) have mature ONNX VITS voices in Piper. In contrast, **Telugu (`te`) has NO official upstream model in Piper's standard release catalog**. While eSpeak NG provides algorithmic Telugu phoneme rules, presence of phoneme tables does not establish natural pronunciation or intelligibility; actual Telugu voice quality requires human listening tests.
- **Strict Serialization Mandate:** Given the 15W TDP ceiling of both target laptops and historical thermal throttling observations, TTS neural synthesis must never run concurrently with STT decoding or LLM generation. The existing `InferenceCoordinator` must be extended to serialize TTS tasks alongside STT and LLM workloads. Sequential execution reduces concurrent CPU pressure, but thermal safety remains unverified without hardware sensor telemetry and cooling inspections.
- **Audio Output Responsibility:** Audio playback must occur in the frontend (via the Web Audio API/HTML5 Audio inside Tauri 2 WebView2) using in-memory audio buffers received through the authenticated Rust IPC proxy, ensuring zero temporary audio files are written to disk. Playback operates without holding the inference lock.

---

## 2. Existing Voice & Audio Architecture Findings

A thorough inspection of the repository across `backend/`, `frontend/`, and `frontend/src-tauri/` reveals the following current state:

| Component / Subsystem | Repository Location | Current Implementation State | Supporting Evidence / File Reference |
| :--- | :--- | :--- | :--- |
| **TTS Backend Service** | `backend/app/services/` | **NOT IMPLEMENTED** | Only `stt.py`, `ollama.py`, `inference_coordinator.py`, `memory.py`, `secrets.py`, `attachment.py`, `provider.py` exist. No `tts.py`. |
| **TTS API Endpoint** | `backend/app/api/v1/` | **NOT IMPLEMENTED** | `backend/app/api/v1/voice.py` contains only the `/transcribe` STT endpoint. No `/synthesize` or `/speak` endpoint exists. |
| **TTS Configuration** | `backend/app/core/config.py` | **NOT IMPLEMENTED** | Settings include `STT_PROVIDER`, `STT_MODEL_SIZE`, `STT_CPU_THREADS`, `OLLAMA_MODEL`, but zero `TTS_*` fields. |
| **Inference Coordinator** | `backend/app/services/inference_coordinator.py` | **PARTIAL (STT + LLM only)** | `InferenceCoordinator` enforces mutual exclusion with `task_name` limited by convention to `'stt'` and `'llm'`. TTS is not yet integrated. |
| **Audio Output / Playback** | `frontend/src/` | **NOT IMPLEMENTED** | Only `useVoiceRecorder.ts` exists for microphone capture (`MediaRecorder`). No audio player hook, audio element, or speech playback controller exists. |
| **Rust IPC Proxy** | `frontend/src-tauri/src/ipc.rs` | **READY FOR BASE64 PAYLOADS** | `send_http_request` proxies JSON strings to the authenticated FastAPI sidecar over TCP loopback. Can transport base64-encoded audio WAV/PCM responses. |
| **Python Environment** | `.venv` | **PARTIALLY EQUIPPED** | Python 3.12.10 contains `onnxruntime==1.32.0`, `numpy==2.5.5`, `av==19.0.2`, `faster-whisper==1.2.1`. No `piper-tts`, `piper-phonemize`, or `espeak` packages are installed. |

---

## 3. Local TTS Engine Evaluation & Technology Comparison

Five offline, CPU-executable speech synthesis engines were evaluated against Aira AI’s architectural mandates: local-only execution, low CPU footprint, compatibility with Windows 11 x64, and low latency.

*Note: All latency, RTF, CPU, and RAM figures listed below are external documentation benchmarks and published project estimates, not measurements gathered on Aira AI target hardware.*

| Engine | Core Architecture & Runtime | Estimated Model Footprint | Estimated Latency / RTF (External Benchmarks) | Multilingual Support (EN / HI / TE) | Windows 11 x64 Compatibility | License | Architectural Suitability |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Piper TTS** | VITS neural vocoder exported to ONNX; runs via `onnxruntime` CPU with `piper-phonemize` (eSpeak NG phonemes). | ~15 MB to 60 MB per voice checkpoint (`.onnx` + `.json`). | **Estimated RTF: 0.05 – 0.15** (~10x to 20x real-time speed on reference x86 CPUs). | **EN:** Mature.<br/>**HI:** Available (`hi_IN-hindi-medium`).<br/>**TE:** **NO OFFICIAL MODEL** in standard catalog. | **High** (Prebuilt Windows C++ binaries and Python bindings exist; uses ONNX Runtime). | **Engine: MIT**; Voice datasets vary (MIT, Public Domain, CC-BY-SA). Requires per-voice license audit. | **RECOMMENDED PRIMARY ENGINE**. Low CPU overhead, natural prosody, compact memory footprint in external profiles. |
| **eSpeak NG** | Algorithmic formant synthesis (rule-based phoneme & formant generator). | ~10 MB to 15 MB for entire multi-language binary and data tables. | **Estimated RTF: < 0.01** (Algorithmic; instantaneous in external benchmarks). | **EN:** Supported (synthetic/robotic).<br/>**HI:** Supported.<br/>**TE:** **NATIVELY SUPPORTED** (phoneme tables exist; intelligibility unverified). | **High** (Standard Windows executable and dynamic C library `libespeak-ng.dll`). | **GPLv3** (Copyleft. Subprocess isolation is an architectural design consideration, not a definitive legal clearance). | **RECOMMENDED FALLBACK ENGINE**. Zero-download offline fallback; intelligibility and naturalness must be verified via listening tests. |
| **Sherpa-ONNX** | Next-gen Kaldi / VITS / Matcha-TTS running on ONNX Runtime. | ~30 MB to 150 MB per voice checkpoint. | **Estimated RTF: 0.10 – 0.25** on reference CPUs. | **EN:** Good.<br/>**HI:** Limited.<br/>**TE:** Lacks pre-trained lightweight models. | **High** (Cross-platform C++ and Python wheels for Windows). | **Apache 2.0** | **VIABLE ALTERNATIVE**. Strong C++ standalone runtime, but smaller Indic voice ecosystem compared to Piper. |
| **Kokoro-82M** | Modern 82M parameter StyleTTS2 / ISTFTNet hybrid with misaki/espeak. | ~330 MB model weights + external vocoder. | **Estimated RTF: 0.45 – 0.85** on 4-core i7 without GPU. Heavy CPU burst. | **EN:** Exceptional (near studio-grade quality).<br/>**HI:** **NOT SUPPORTED**.<br/>**TE:** **NOT SUPPORTED**. | **Moderate** (Requires PyTorch or custom ONNX export with heavy ops). | **Apache 2.0** | **REJECTED FOR MVP**. English quality is high, but lacks Hindi/Telugu and demands excessive compute for 15W TDP hardware. |
| **Coqui XTTS v2** | Multi-speaker autoregressive neural TTS with voice cloning. | ~1.8 GB to 3.0 GB model weights (PyTorch, transformers, torchaudio). | **Estimated RTF: 2.5 – 6.0** on CPU (Slower than real-time; severe underruns on CPU). | **EN:** Supported.<br/>**HI:** Supported.<br/>**TE:** Not officially supported in base XTTS v2. | **Poor / Fragile** on Windows CPU without CUDA. | **CPAL 1.0 (Coqui Public Available License)**: Non-commercial only. | **REJECTED**. Prohibitive resource requirements, slow on CPU, and non-commercial license restriction. |

---

## 4. English, Hindi, and Telugu Voice Availability Matrix

A critical requirement of this audit is evaluating **actual acoustic availability and quality** rather than assuming language label coverage.

| Language | ISO Code | Piper TTS Availability & Models | eSpeak NG Availability | Meta MMS-TTS Availability | Recommended Strategy |
| :--- | :---: | :--- | :--- | :--- | :--- |
| **English** | `en_US` / `en_GB` | **Officially Supported & Mature**<br/>- `en_US-lessac-medium` (~35 MB, MIT)<br/>- `en_US-amy-medium` (~35 MB, Public Domain)<br/>- `en_US-ryan-medium` (~35 MB) | Supported (Robotic quality) | Supported | **Use Piper `en_US-lessac-medium`** for natural voice synthesis. |
| **Hindi** | `hi_IN` | **Officially / Community Available**<br/>- `hi_IN-hindi-medium` (~35 MB, VITS ONNX)<br/>Trained on Indic acoustic corpora. | Supported (Algorithmic / Robotic) | Supported (`facebook/mms-tts-hin`) | **Use Piper `hi_IN-hindi-medium`** as primary. Fallback to eSpeak NG if model missing. Dataset redistribution terms must be verified. |
| **Telugu** | `te_IN` | **NO OFFICIAL UPSTREAM MODEL**<br/>The official Piper voice repository (`rhasspy/piper-voices`) currently does **NOT** contain a pre-built `te_IN` voice checkpoint. Third-party community checkpoints are experimental and unverified. | **Natively Supported (Phoneme Rules)**<br/>`te` voice is built into eSpeak NG phoneme tables. **Presence of phoneme tables does not establish natural pronunciation or intelligibility; actual voice quality requires human listening tests.** | Supported (`facebook/mms-tts-tel`, VITS architecture, ~120 MB). Natural voice, but restricted by CC-BY-NC 4.0 non-commercial terms. | **Two-Tier Strategy:**<br/>1. **Primary Fallback:** eSpeak NG `te` as an offline baseline, subject to human listening verification.<br/>2. **Secondary Phase:** Evaluate converted ONNX export of Meta MMS-TTS Telugu (`facebook/mms-tts-tel`) strictly for non-commercial environments. |

---

## 5. License & Commercial Usage Review

Aira AI must maintain strict licensing transparency to avoid intellectual property risks and distribution blocks. Legal conclusions cannot be made definitively without formal legal review.

| Technology / Artifact | License | Commercial Distribution Viability | Key Legal & Redistribution Conditions |
| :--- | :--- | :---: | :--- |
| **Piper TTS Core Engine** | **MIT License** | **Permissive** | Core C++ and Python wrapper code is MIT. Engine code permits commercial and personal distribution. |
| **Piper Voices (`en_US-lessac`)** | **Per-Model (MIT / Public Domain)** | **Permissive** | Trained on Lessac dataset or LibriTTS; commercially unencumbered. Each voice model must be audited independently. |
| **Piper Voice (`hi_IN-hindi`)** | **Per-Model (Open Data / CC-BY-SA)** | **Requires Attribution / Compliance** | Checkpoint datasets are derived from public Indic datasets (e.g., IIT-M / OpenSLR). Attribution, share-alike, and commercial redistribution conditions must be explicitly verified prior to release. |
| **eSpeak NG** | **GPLv3** | **Requires Copyleft Isolation** | GPLv3 copyleft license. Invoking eSpeak NG as an isolated external command-line process (`espeak-ng.exe`) is an architectural design consideration to avoid copyleft infection of Aira AI's proprietary code, but this architectural separation does not constitute a definitive legal clearance. |
| **Meta MMS-TTS (`facebook/mms-tts-*`)** | **CC-BY-NC 4.0** | **PROHIBITED for Commercial Use** | Meta's MMS speech weights are released under Creative Commons Attribution-NonCommercial 4.0. **Must NOT be used in any commercial distribution or commercial workflow.** |
| **Coqui XTTS v2** | **CPAL-1.0** | **PROHIBITED without Enterprise License** | Explicitly prohibits commercial exploitation without a proprietary enterprise license. |
| **ONNX Runtime (`onnxruntime`)** | **MIT License** | **Permissive** | Already present in Aira AI `.venv` (`onnxruntime==1.32.0`). Permissive MIT license. |

> [!WARNING]
> **Licensing Summary:**
> 1. Engine licensing (MIT) and individual voice-model licensing must be reviewed separately.
> 2. Hindi voice dataset attribution and redistribution conditions must be verified before bundling.
> 3. Meta MMS-TTS non-commercial restrictions (CC-BY-NC 4.0) must be strictly respected.
> 4. Subprocess execution of eSpeak NG is an architectural pattern; definitive legal clearance requires counsel.

---

## 6. Hardware Compatibility & Thermal Profiling

### Target Hardware Profiles

1. **Host 1: Dell Latitude 3410**
   - **Processor:** Intel Core i7-10510U @ 1.80 GHz (4 Cores, 8 Threads, Comet Lake, 14nm).
   - **TDP Ceiling:** 15W nominal (Short burst PL2 ~25W, long PL1 15W).
   - **Memory:** 15.77 GB RAM (5.63 GB free at quiescent baseline).
   - **Graphics:** Intel UHD Graphics 620 (Shared system memory).

2. **Host 2: Dell Latitude 5400**
   - **Processor:** Intel Core i7-8665U @ 1.90 GHz (4 Cores, 8 Threads, Whiskey Lake, 14nm).
   - **TDP Ceiling:** 15W nominal.
   - **Memory:** 16.0 GB RAM.
   - **Graphics:** Intel UHD Graphics 620.

### Thermal Reality & Throttling Context

During Phase 2 (Step 12.5) and Phase 3 (Step 13.5C), physical testing and observations confirmed:
- Both machines utilize compact ultrabook cooling solutions intended for intermittent burst workloads rather than sustained multi-model execution.
- Ollama `qwen2.5:3b` token generation consumes 40–55% aggregate CPU across threads, bringing the package power directly to the 15W TDP wall.
- Faster-Whisper `base` utilizes up to 4 threads during decoding bursts.
- Historical thermal and power-limit throttling (PL1 clamping) has been observed on both target laptops during sustained compute.
- **Sequential execution reduces concurrent CPU pressure, but does NOT guarantee thermal safety.** Thermal safety remains unverified on both machines because hardware thermal sensors are not accessible in unprivileged user mode. Physical cooling inspection, fan curve evaluation, and hardware sensor telemetry are mandatory prerequisites for sustained voice workloads.

---

## 7. Model Footprint, CPU, RAM, and Storage Estimates

The resource estimates below are derived from **external documentation, upstream benchmarks, and published ONNX Runtime profiles**, rather than empirical measurements on Aira AI target machines:

| Resource Metric | Baseline System (Idle Measured) | STT Active (`faster-whisper-base` Measured) | LLM Active (`qwen2.5:3b` Measured) | Piper TTS (Estimated from External Docs) | Combined Peak Under Sequential Execution (Projection) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Disk Storage** | N/A | ~141 MB (Measured) | ~1.92 GB (Measured) | **~35 MB – 70 MB** per voice (Estimated) | **~2.15 GB total (Projected)** |
| **RAM Footprint** | ~10.14 GB (Measured) | ~10.29 GB (Measured) | ~12.06 GB (Measured) | **~80 MB – 150 MB** (Estimated) | **~12.15 GB – 12.25 GB (Projected Estimate)** |
| **CPU Thread Allocation** | System idle | 4 threads | 4 threads | **1 – 2 threads** (Estimated) | **Max 4 threads active (Sequential)** |
| **CPU Core Load** | 10% – 25% | 45% – 70% | 40% – 55% | **20% – 35%** (Estimated burst) | **< 60% transient (Sequential)** |
| **Real-Time Factor (RTF)**| N/A | 0.01 – 0.05 (Measured) | ~9.6 tok/s post-TTFT (Measured) | **0.08 – 0.15** (Estimated) | Fast interactive handoff (Projected) |
| **Synthesis Latency** | N/A | ~100 ms (Measured) | ~8.7s TTFT cold / ~1.0s warm | **~120 ms for 20 words** (Estimated) | Sequential pipeline (Projected) |

> [!IMPORTANT]
> **RAM Headroom Qualification:** The projected peak memory usage of ~12.15 GB is an **estimate based on theoretical additions** to the measured LLM peak (12.06 GB). It is **not a measured result** on Aira AI hardware. Empirical RAM validation must be performed during Step 13.6C testing.

---

## 8. Integration Architecture & Inference Coordination

### Extending the `InferenceCoordinator`

Currently, `backend/app/services/inference_coordinator.py` implements an asynchronous mutex that manages locks for `'stt'` and `'llm'`:

```python
# Existing InferenceCoordinator lock acquisition
async with coordinator.acquire("stt", timeout=15.0):
    ...
async with coordinator.acquire("llm", timeout=30.0):
    ...
```

To integrate TTS safely without race conditions or thermal spikes, the coordinator must be updated to treat `'tts'` as a first-class inference citizen:

```python
# Proposed coordinator integration for TTS
async with coordinator.acquire("tts", timeout=15.0):
    audio_wav_bytes = await tts_service.synthesize(text, language=lang)
```

### Strict Sequential Execution Architecture

To eliminate concurrent compute pressure and avoid thread contention on 15W laptops, the conversational stages must execute in **strict serial order**:

1. **Speech Capture:** Microphone stream is buffered into volatile memory (Lock: None).
2. **STT Transcription:** `FasterWhisperSTTService` acquires `'stt'` lock, decodes speech to text, and **releases the lock upon completion**.
3. **LLM Generation:** Ollama service acquires `'llm'` lock, generates full response text, and **releases the lock upon completion**.
4. **TTS Synthesis:** TTS service acquires `'tts'` lock, synthesizes the complete text into in-memory WAV audio bytes, and **releases the lock upon completion**.
5. **Frontend Audio Playback:** The synthesized audio payload is sent over the authenticated IPC proxy to the React frontend. The Web Audio API initiates playback. **Playback proceeds without holding the inference lock**, as DAC playback consumes negligible CPU (< 1%).
6. **Acoustic Isolation:** The microphone / wake-word detection stream is muted during frontend audio playback to prevent acoustic feedback loops.

```
[User Speech Input]
        │
        ▼
1. Capture Microphone Buffer (Memory)
        │
        ▼
2. STT Transcription (`faster-whisper-base.int8`)
        │  [InferenceCoordinator: ACQUIRES 'stt' LOCK]
        │  (CPU: 4 threads, decode audio)
        │  [InferenceCoordinator: RELEASES 'stt' LOCK] ──► Lock is RELEASED
        ▼
3. LLM Generation (`qwen2.5:3b` via Ollama)
        │  [InferenceCoordinator: ACQUIRES 'llm' LOCK]
        │  (CPU: 4 threads, generate full response)
        │  [InferenceCoordinator: RELEASES 'llm' LOCK] ──► Lock is RELEASED
        ▼
4. TTS Synthesis (Piper ONNX / eSpeak NG)
        │  [InferenceCoordinator: ACQUIRES 'tts' LOCK]
        │  (CPU: 1-2 threads, synthesize WAV bytes)
        │  [InferenceCoordinator: RELEASES 'tts' LOCK] ──► Lock is RELEASED
        ▼
5. Audio Playback (Tauri React Web Audio API)
        │  [NO INFERENCE LOCK HELD]
        │  (Microphone muted during playback to prevent acoustic feedback)
        ▼
[Ready for Next Input]
```

> [!CAUTION]
> **No Overlapping Synthesis During LLM Generation:** Earlier concepts of sentence-chunked pipelining (running TTS synthesis concurrently while the LLM continues generating subsequent tokens) are **explicitly rejected**. Concurrent execution of neural synthesis and LLM generation directly violates the mutual exclusion requirement and risks severe thermal throttling on 15W processors. **CPU core affinity or thread pinning must NOT be used as a substitute for mutual exclusion.** Strict serialization must be enforced.

---

## 9. Audio Output Options in Tauri Desktop Application

Three architectural options were audited for rendering generated audio:

| Option | Architecture | Complexity | Pros | Cons | Recommendation |
| :--- | :--- | :---: | :--- | :--- | :--- | :--- |
| **Option A: Frontend Web Audio API / HTML5 Audio** | Sidecar returns base64 WAV payload over authenticated IPC; React frontend decodes into `AudioBuffer` and plays via `AudioContext`. | Low | - Native browser media controls.<br/>- Smooth UI waveform synchronization.<br/>- Zero disk files created.<br/>- Works across all OS platforms seamlessly. | Requires base64 JSON serialization over IPC (minimal overhead for <1 MB audio). | **RECOMMENDED (Primary)** |
| **Option B: Backend Audio Sink (`sounddevice` / `miniaudio`)** | FastAPI sidecar opens local Windows WASAPI audio device directly and plays audio stream. | Medium | - Eliminates base64 IPC overhead. | - Decouples audio playback from UI state.<br/>- Cannot visualize audio waveforms in React.<br/>- Prone to WASAPI device-locking conflicts. | **REJECTED** |
| **Option C: Native Rust Playback (`rodio` / `cpal`)** | Tauri Rust layer receives audio bytes and feeds them to `rodio` output sink. | High | - Low latency in native code. | - Adds heavyweight Rust crate dependencies (`rodio`, `cpal`) to `Cargo.toml`.<br/>- More complex IPC event flow. | **REJECTED FOR MVP** |

---

## 10. Security, Privacy, and Failure-Handling Requirements

### Privacy Guarantees
- **100% Offline Operation:** No audio data or synthesized text leaves the local machine. All ONNX and eSpeak runtime operations execute locally on loopback.
- **In-Memory Audio Life Cycle:** Audio WAV buffers generated by the sidecar are retained exclusively in volatile memory and destroyed once transmitted over IPC. No temporary `.wav` files may be written to disk.
- **Acoustic Echo Isolation:** The microphone capture stream must be automatically muted/suspended while TTS audio is playing through the laptop speakers to prevent acoustic feedback loops and false wake-word activations.

### Error & Failure Handling
1. **Model Missing on Disk:** If a requested Piper voice (`.onnx`) is not installed or corrupted, the service must gracefully fall back to eSpeak NG or return a structured HTTP 422 error without crashing the sidecar.
2. **Sidecar Timeout:** If synthesis exceeds a 10-second timeout, the coordinator must release the `'tts'` lock and return an `InferenceBusyError` or `TTSTimeoutError`.
3. **Punctuation / Unpronounceable Characters:** Text must be sanitized before synthesis: strip Markdown formatting, code fences, and emojis to prevent phonetic engine crashes or repetitive noise.

---

## 11. Recommended TTS Implementation Plan

### Recommended Solution: Two-Tier Offline Engine
1. **Tier 1 (High-Quality Neural): Piper TTS via ONNX Runtime**
   - **Engine:** `piper-tts` (or ONNX Runtime with `piper-phonemize`).
   - **Voices:**
     - English: `en_US-lessac-medium.onnx` (~35 MB, MIT License).
     - Hindi: `hi_IN-hindi-medium.onnx` (~35 MB, Open License; requires attribution/redistribution review).
   - **Target RTF:** 0.08 – 0.15 (Estimated based on external documentation).

2. **Tier 2 (Guaranteed Fallback & Telugu Support): eSpeak NG**
   - **Role:** Fallback for English and Hindi; **Baseline engine for Telugu (`te`)**.
   - **Invocation:** Subprocess execution of `espeak-ng.exe` or standalone C-API DLL wrapper, preserving GPLv3 process boundaries.
   - **Validation Requirement:** Telugu voice quality and intelligibility must be validated through human listening tests.

### Implementation Prerequisites (Before Step 13.6B)
1. **Do NOT install anything yet** (this audit is strictly read-only).
2. The following prerequisites must be resolved prior to implementation:
   - Formally approve the strict sequential execution strategy (no concurrent LLM + TTS synthesis).
   - Review and verify license terms for specific voice model checkpoints (Hindi dataset attribution; Telugu non-commercial constraints).
   - Acknowledge that eSpeak NG Telugu provides phonemic synthesis whose intelligibility requires empirical human evaluation.
   - Acknowledge that thermal safety remains unverified on target hardware until direct thermal sensor telemetry is established.

---

## 12. Audit Results Matrix & Final Verdict

| Audit Domain | Evaluation Criterion | Observed State / Audit Finding | Status |
| :--- | :--- | :--- | :---: |
| **Backend TTS Architecture** | Existing service or endpoint present | Zero TTS code in backend; clean greenfield integration | **READY FOR IMPLEMENTATION** |
| **Frontend Audio Output** | Playback mechanism available | Web Audio API / HTML5 Audio in Tauri 2 WebView2 | **READY** |
| **IPC Infrastructure** | Secure audio transport capability | Authenticated Rust IPC proxy handles base64 JSON | **READY** |
| **Python Runtime** | Python 3.12.10 on Windows 11 x64 | ONNX Runtime 1.32.0 already installed; compatible | **READY** |
| **English Support** | Natural offline neural voice | Piper `en_US-lessac-medium` (MIT, ~35 MB) | **READY** |
| **Hindi Support** | Natural offline neural voice | Piper `hi_IN-hindi-medium` (Open, ~35 MB; dataset terms to verify) | **READY (with dataset verification)** |
| **Telugu Support** | Offline voice availability & quality | **No official Piper voice**. eSpeak NG `te` available as baseline; **intelligibility unverified (requires listening tests)** | **CONDITIONAL** |
| **Licensing** | Commercial use & copyleft safety | Piper (MIT) + eSpeak NG (GPLv3 subprocess; legal review recommended). Meta MMS-TTS non-commercial only | **READY WITH CONDITIONS** |
| **Hardware & Thermals** | 15W TDP CPU & 16GB RAM limits | Sequential execution reduces CPU pressure; **thermal safety unverified** on target laptops | **READY WITH CONDITIONS** |
| **Inference Coordination** | Mutex protection across pipelines | `InferenceCoordinator` must be extended for `'tts'` task with strict serialization | **READY FOR INTEGRATION** |

### Final Verdict: **READY WITH CONDITIONS**

**Unresolved Conditions Before Step 13.6B Implementation:**
1. **Enforce Strict Sequential Execution:** The `InferenceCoordinator` must serialize `'tts'` after `'llm'` completion. No concurrent synthesis during LLM generation is permitted. Core affinity must not be used to bypass mutual exclusion.
2. **Thermal Safety Acknowledgment:** Sequential execution mitigates peak CPU load, but thermal safety remains unverified. Thermal throttling risks on Dell Latitude 3410 and 5400 persist until sensor-based monitoring and cooling validation are conducted.
3. **Telugu Intelligibility Testing:** eSpeak NG Telugu availability does not guarantee acceptable pronunciation or naturalness. Human acoustic verification is required before deploying Telugu voice output.
4. **Independent Voice Licensing Audits:** Licensing for individual voice datasets (particularly Hindi attribution terms and Meta MMS non-commercial restrictions) must be confirmed separately from the engine license. Subprocess isolation for eSpeak NG is an architectural pattern, not formal legal clearance.
5. **Empirical Resource Measurement:** RAM and latency figures derived from external documentation must be treated as estimates until measured directly on target hardware.
