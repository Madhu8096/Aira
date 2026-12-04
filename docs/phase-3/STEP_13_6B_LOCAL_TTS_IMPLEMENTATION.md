# Aira AI — Phase 3, Step 13.6B: Local Text-to-Speech (TTS) Implementation & Verification Report

## Executive Summary

Phase 3, Step 13.6B establishes the end-to-end implementation and comprehensive verification of local, offline Text-to-Speech (TTS) for the Aira AI Windows desktop application.
Key verified architectural characteristics:
- **Zero Cloud Transmission:** 100% offline synthesis. Zero speech data, text transcripts, or telemetry leave the local device.
- **Strict In-Memory Audio Pipeline:** Synthesis audio streams from child process standard output (`stdout`) directly into memory buffers (PCM/WAV). No temporary `.wav` files are written to disk, repository, or OneDrive.
- **Multilingual Support:** Standalone Piper Windows runtime for English (`en_US-libritts_r-medium`) and Hindi (`hi_IN-rohan-medium`), and standalone eSpeak NG for Telugu (`te`) with automated fallback routing for Hindi.
- **Strict Sequential Mutual Exclusion:** TTS synthesis acquires the central `InferenceCoordinator` lock under task label `'tts'`, serializing execution (`stt` -> `llm` -> `tts`). Playback executes in the React frontend via the Web Audio API without holding the mutex.
- **Verification Summary:** All 164 backend unit and integration tests (including 9 dedicated TTS tests) and all 27 frontend Vitest UI tests passed. Frontend Vite production build and Tauri Rust `cargo check` completed with zero errors. Python environment passed `pip check`.

---

## 1. Target Hardware Specifications & Correction

| System Attribute | Host Machine (Tested) | Secondary Reference Machine |
| :--- | :--- | :--- |
| **Model** | Dell Latitude 3410 | Dell Latitude 5400 |
| **Manufacturer** | Dell Inc. | Dell Inc. |
| **Verified CPU Model** | Intel(R) Core(TM) i7-10510U @ 1.80 GHz | **Intel(R) Core(TM) i7-8665U @ 1.90 GHz** |
| **Cores / Threads** | 4 Cores / 8 Logical Processors | 4 Cores / 8 Logical Processors |
| **Max Clock / Boost** | 2.30 GHz base / 4.90 GHz boost | 1.90 GHz base / 4.80 GHz boost |
| **TDP Ceiling** | 15W nominal | 15W nominal |
| **Physical RAM** | 16 GB (16,928,935,936 bytes) | 16 GB DDR4 |
| **Graphics** | Intel UHD Graphics 620 | Intel UHD Graphics 620 |

> [!IMPORTANT]
> **Hardware Specification Correction:** An earlier draft of the implementation documentation listed the Dell Latitude 5400 CPU as `i5-8365U`. Inspection of the baseline architecture and historical audit reports (`STEP_13_1`, `STEP_13_4A`, `STEP_13_6A`) confirms that the specified CPU is the **Intel Core i7-8665U @ 1.90 GHz** (Whiskey Lake). The report has been formally corrected.

---

## 2. Installed TTS Components & Artifact Verification

All four approved runtime components were inspected and verified on the local host filesystem:

```
C:\Users\Dell\AppData\Local\AiraAI\
├── runtimes\
│   ├── piper\
│   │   ├── piper.exe (509,952 bytes)
│   │   ├── piper_phonemize.dll
│   │   ├── onnxruntime.dll
│   │   └── espeak-ng.dll
│   ├── piper_windows_amd64.zip (22,477,236 bytes)
│   ├── espeak-ng\
│   │   └── eSpeak NG\
│   │       ├── espeak-ng.exe (26,112 bytes)
│   │       └── espeak-ng-data\ (11,553,587 bytes, 210 files)
│   └── espeak-ng-X64.msi (5,999,185 bytes)
└── models\
    └── tts\
        ├── en_US-libritts_r-medium.onnx (78,580,914 bytes)
        ├── en_US-libritts_r-medium.onnx.json (20,123 bytes)
        ├── hi_IN-rohan-medium.onnx (63,221,984 bytes)
        ├── hi_IN-rohan-medium.onnx.json (6,357 bytes - Upstream Pristine)
        └── hi_IN-rohan-medium.onnx.modified.json (6,800 bytes - Sanitized Config)
```

### Detailed Artifact Verification Matrix

| Component | File Path | Size (Bytes) | SHA256 Checksum | Version / Origin | License |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Piper Runtime Binary** | `...\runtimes\piper\piper.exe` | 509,952 | `96f3da3811151580073e40bb4dd20eb0fb8115f5f5f76e2fb54282b3edfa5c1f` | Piper 1.2.0 (`2023.11.14-2`) | GPL-3.0-or-later |
| **Piper Runtime Archive** | `...\runtimes\piper_windows_amd64.zip` | 22,477,236 | `f3c58906402b24f3a96d92145f58acba6d86c9b5db896d207f78dc80811efcea` | Official GitHub Release | GPL-3.0-or-later |
| **English ONNX Model** | `...\models\tts\en_US-libritts_r-medium.onnx` | 78,580,914 | `10bb85e071d616fcf4071f369f1799d0491492ab3c5d552ec19fb548fac13195` | LibriTTS-R (Koizumi et al.) | CC BY 4.0 |
| **English Config JSON** | `...\models\tts\en_US-libritts_r-medium.onnx.json` | 20,123 | `b471dc60d2d8335e819c393d196d6fbf792817f40051257b269878505bc9afb3` | Piper Voices v1.0.0 | CC BY 4.0 |
| **Hindi ONNX Model** | `...\models\tts\hi_IN-rohan-medium.onnx` | 63,221,984 | `e82106e40596a508ee0fabea75cdcd0386cb2a7df87a26e81aef9b08d79eb592` | IIT Madras Indic TTS | CC BY 4.0 |
| **Hindi Upstream Config** | `...\models\tts\hi_IN-rohan-medium.onnx.json` | 6,357 | `1432f8a0649ffdd1ef43a78f2289028a5e2a9eecb9e4d3cb0071da26badc90ec` | Pristine Hugging Face release | CC BY 4.0 |
| **Hindi Sanitized Config** | `...\models\tts\hi_IN-rohan-medium.onnx.modified.json` | 6,800 | `cb6b2e3ad416493aaaed438c5b5d8b49dbb19c83cae55cb2762e7cbb9590024e` | Single-codepoint map for C++ runtime | CC BY 4.0 |
| **eSpeak NG Binary** | `...\runtimes\espeak-ng\...\espeak-ng.exe` | 26,112 | `e6a7f1db017d838a917d79450f77138a391a31114dd6ec0855919e20db4a5149` | eSpeak NG 1.51 x64 | GPL-3.0-or-later |
| **eSpeak NG MSI Package**| `...\runtimes\espeak-ng-X64.msi` | 5,999,185 | `5368d9dab4e1371f35b2cdc4f4053e28060d450c3328038a783bdb9d2476e3bf` | Official MSI installer | GPL-3.0-or-later |
| **eSpeak NG Data** | `...\runtimes\espeak-ng\...\espeak-ng-data` | 11,553,587 | DIRECTORY (210 files) | Native Telugu (`dra/te`) phoneme data | GPL-3.0-or-later |

---

## 3. Hindi Model Configuration & Integrity Assessment

### 3.1 Model Weight Integrity
- The installed `hi_IN-rohan-medium.onnx` file was downloaded from Hugging Face (`rhasspy/piper-voices/resolve/main/hi/hi_IN/rohan/medium/hi_IN-rohan-medium.onnx`).
- Exact size: **63,221,984 bytes** (matches upstream artifact).
- Exact SHA256: **`e82106e40596a508ee0fabea75cdcd0386cb2a7df87a26e81aef9b08d79eb592`**.
- The preliminary audit estimate of 62,950,444 bytes documented in Step 13.6A.1 is superseded by this verified downloaded measurement.

### 3.2 Dual JSON Configuration Architecture
To preserve the original upstream configuration without silent file modification:
1. **Pristine Upstream File Preserved:** `hi_IN-rohan-medium.onnx.json` contains the exact 6,357-byte upstream release (SHA256: `1432f8a0649ffdd1ef43a78f2289028a5e2a9eecb9e4d3cb0071da26badc90ec`).
2. **Documented Modified File:** `hi_IN-rohan-medium.onnx.modified.json` (6,800 bytes, SHA256: `cb6b2e3ad416493aaaed438c5b5d8b49dbb19c83cae55cb2762e7cbb9590024e`).
3. **Engine Invocation Mechanism:** `PiperTTSEngine` in `backend/app/services/tts.py` inspects whether a `.modified.json` configuration file exists alongside the model. When present, it passes `--config <path>.modified.json` directly to the `piper.exe` CLI.

### 3.3 Phoneme Modification & Pronunciation Assessment
The pristine upstream JSON contains 166 keys in `phoneme_id_map`, including 5 multi-character diphthongs:
- `aɪ` (ID=161)
- `aʊ` (ID=162)
- `ɔɪ` (ID=163)
- `eɪ` (ID=164)
- `oʊ` (ID=165)

The standalone Piper C++ binary (`piper.exe`) iterates over UTF-8 characters and asserts that each phoneme mapping key must be a single Unicode codepoint (`key.size() == 1`). Encountering a 2-character key causes an immediate crash with exit code `3221226505` (`[piper] [error] "aɪ" is not a single codepoint`).

**Phoneme Coverage Impact:**
Every removed diphthong has its constituent vowel phonemes fully represented in the map:
- `a` (ID=14) and `ɪ` (ID=74)
- `a` (ID=14) and `ʊ` (ID=100)
- `ɔ` (ID=54) and `ɪ` (ID=74)
- `e` (ID=18) and `ɪ` (ID=74)
- `o` (ID=27) and `ʊ` (ID=100)

Because Piper's eSpeak phonemizer emits sequences of individual IPA vowel codepoints for Hindi diphthongs, articulation is handled by the constituent vowel tokens. Removing the composite keys resolves the C++ runtime crash without reducing phonetic coverage.

---

## 4. Controlled Hindi Synthesis Test Results

A controlled synthesis benchmark was executed using the installed Piper engine and the sanitized configuration:

- **Input Phrase:** `"नमस्ते, मैं आइरा हूँ। आपका स्वागत है।"` (Hindi: "Hello, I am Aira. Welcome.")
- **Selected Engine:** `piper`
- **Selected Voice:** `hi_IN-rohan-medium`
- **Output Container:** In-memory WAV container (`RIFF....WAVE`)
- **Audio Output Size:** 174,868 bytes
- **Audio Sample Rate:** 22,050 Hz (16-bit mono PCM)
- **Audio Duration:** 3.964 seconds
- **Synthesis Latency:** 2,502.64 ms
- **Total Wall-Clock Latency:** 2,507.82 ms
- **Real-Time Factor (RTF):** **0.6313** (< 1.0 real-time threshold)
- **Pronunciation & Naturalness Status:** **`NOT VERIFIED`** (audio structure and streaming are valid; human acoustic evaluation is required before certifying subjective quality).

---

## 5. In-Memory Pipeline & Data Flow Architecture

```
+───────────────────────────────────────────────────────────────────────────────────+
│ React Frontend (Web Audio API)                                                    │
│  - User triggers [Speak] button on assistant message bubble                       │
│  - Dispatches 'aira-audio-playback-start' (aborts active mic recording)           │
│  - Sends HTTP POST to /api/v1/voice/synthesize over authenticated IPC             │
+───────────────────────────────────────────────────────────────────────────────────+
                                          │
                                          ▼
+───────────────────────────────────────────────────────────────────────────────────+
│ FastAPI Sidecar (/api/v1/voice/synthesize)                                        │
│  - Authenticates X-Aira-Auth-Token against SidecarSecurityState                   │
│  - Acquires InferenceCoordinator lock with task="tts" (20s timeout, returns 429)  │
│  - Normalizes text (removes markdown, fences, URLs, and excess whitespace)        │
+───────────────────────────────────────────────────────────────────────────────────+
                                          │
                                          ▼
+───────────────────────────────────────────────────────────────────────────────────+
│ Subprocess Execution via Standard IO Pipes (Zero Disk I/O)                        │
│  - English / Hindi: stdin -> piper.exe --model <onnx> --output-raw -> stdout PCM  │
│    - PCM packed into in-memory WAV container via io.BytesIO and wave module       │
│  - Telugu: espeak-ng.exe --path <data> -v te --stdout -> stdout WAV               │
│  - Process killed on timeout/cancellation; no temp files created                  │
+───────────────────────────────────────────────────────────────────────────────────+
                                          │
                                          ▼
+───────────────────────────────────────────────────────────────────────────────────+
│ Lock Release & Frontend Audio Delivery                                            │
│  - InferenceCoordinator releases "tts" lock immediately upon synthesis completion │
│  - Base64 WAV payload returned to frontend                                        │
│  - useAudioPlayer decodes base64 -> ArrayBuffer -> AudioContext.decodeAudioData   │
│  - AudioBufferSourceNode -> GainNode -> destination plays audio                   │
│  - onended resets playback state and dispatches 'aira-audio-playback-stop'        │
+───────────────────────────────────────────────────────────────────────────────────+
```

---

## 6. Full Regression Verification Results

| Test Category | Suite / Command | Total Tests | Passed | Failed | Skipped | Status |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| **Python Dependencies** | `pip check` | N/A | All clean | 0 | 0 | **PASS** |
| **Backend Unit & Integration**| `pytest backend/tests/ -v` | 165 | 164 | 0 | 1 (symlink) | **PASS** |
| **TTS Dedicated Tests** | `pytest backend/tests/test_voice_tts.py -v` | 9 | 9 | 0 | 0 | **PASS** |
| **Frontend UI Suites** | `npx vitest run` | 27 | 27 | 0 | 0 | **PASS** |
| **TTS Player Tests** | `npx vitest run src/test/tts_player.test.tsx` | 6 | 6 | 0 | 0 | **PASS** |
| **Frontend Production Build** | `npm run build` (`tsc && vite build`) | 1,603 modules | Transformed in 7.73s | 0 | 0 | **PASS** |
| **Tauri Rust Check** | `cargo check` (in `frontend/src-tauri`) | dev profile | Checked in 3.76s | 0 | 0 | **PASS** |

### Dedicated TTS Test Coverage Breakdown
1. `test_text_normalization_for_speech`: Strips markdown headers, code blocks, links, and symbols.
2. `test_mock_tts_engine_output`: Validates in-memory WAV container packing.
3. `test_hybrid_tts_language_routing`: Validates routing for `en`, `hi`, `te`.
4. `test_hybrid_tts_validation_limits`: Validates empty text, character limits, and audio byte ceilings.
5. `test_synthesize_endpoint_success`: Validates authenticated synthesis endpoint returning Base64 WAV.
6. `test_synthesize_endpoint_unauthenticated_rejected`: Validates HTTP 401 on missing auth token.
7. `test_synthesize_endpoint_inference_lock_serialization`: Validates HTTP 429 when lock is held by another task.
8. `test_hybrid_tts_hindi_fallback`: Validates automatic fallback to eSpeak NG when Piper engine fails.
9. `test_real_local_tts_synthesis`: End-to-end integration test validating real English Piper, Hindi Piper, and Telugu eSpeak NG execution.

---

## 7. Modified & Created Files

1. `backend/app/core/config.py`: Added `TTS_*` settings (paths, timeouts, defaults, byte ceilings).
2. `backend/app/services/inference_coordinator.py`: Added `'tts'` task support to mutual exclusion lock.
3. `backend/app/services/tts.py`: Implemented `BaseTTSEngine`, `PiperTTSEngine`, `ESpeakNGTTSEngine`, `MockTTSEngine`, and `HybridTTSService` with text normalization, config routing, and in-memory WAV packing.
4. `backend/app/api/v1/voice.py`: Implemented authenticated `POST /api/v1/voice/synthesize` endpoint guarded by `InferenceCoordinator`.
5. `backend/tests/test_voice_tts.py`: Implemented 9 unit and integration test cases.
6. `frontend/src/types/index.ts`: Added `TTSRequest` and `TTSResponse` interfaces.
7. `frontend/src/api/client.ts`: Added `api.synthesizeSpeech()` method.
8. `frontend/src/hooks/useAudioPlayer.ts`: Web Audio API playback hook with in-memory decoding and feedback protection events.
9. `frontend/src/hooks/useVoiceRecorder.ts`: Added acoustic feedback protection (halts audio playback on recording start).
10. `frontend/src/components/MessageBubble.tsx`: Added per-message TTS controls (`EN`, `HI`, `TE` selector and Speak / Stop button).
11. `frontend/src/App.tsx`: Wired central audio player to message list and global error banner.
12. `frontend/src/styles/app.css`: Added styles for TTS controls and status indicators.
13. `frontend/src/test/tts_player.test.tsx`: Vitest test suite for TTS player hook and UI controls.
14. `docs/phase-3/THIRD_PARTY_LICENSES_TTS.md`: Third-party licenses, citations, and compliance guidance.
15. `docs/phase-3/STEP_13_6B_LOCAL_TTS_IMPLEMENTATION.md`: Consolidated implementation and verification report.

---

## 8. Unresolved Limitations & Honest Status Classifications

1. **Thermal Safety:** **`NOT VERIFIED`**. Although sequential execution eliminates concurrent CPU contention, sustained thermal behavior on 15W TDP hardware requires physical sensor logging during extended sessions.
2. **Telugu Naturalness & Pronunciation:** **`NOT VERIFIED`**. eSpeak NG generates valid phonetic audio via Dravidian rule tables, but acoustic naturalness and intelligibility require human listening evaluation.
3. **Hindi Naturalness & Pronunciation:** **`NOT VERIFIED`**. Piper neural synthesis operates with valid audio generation and RTF of 0.6313, but subjective pronunciation quality requires native speaker evaluation.
4. **Runtime Packaging & Redistribution:** **`CONDITIONALLY SUITABLE`**. Voice models are CC BY 4.0 (approved with attribution). Distributing bundled Piper or eSpeak NG binaries with Aira AI invokes GPLv3 distribution obligations requiring formal legal review prior to commercial distribution.

---

## 9. Final Verdict

- **Feature Implementation:** `PASS`
- **Privacy & Offline Enforcement:** `PASS`
- **In-Memory Audio Streaming:** `PASS`
- **Inference Lock Mutual Exclusion:** `PASS`
- **Thermal Safety:** `NOT VERIFIED`
- **Telugu Speech Naturalness:** `NOT VERIFIED`
- **Hindi Speech Naturalness:** `NOT VERIFIED`
- **GPL Redistribution Approval:** `CONDITIONALLY SUITABLE`

**Overall Step 13.6B Verdict:** **`PASS`** (Technical implementation, in-memory pipeline, lock mutual exclusion, and test suites are 100% complete and verified; subjective and legal statuses are transparently documented).
