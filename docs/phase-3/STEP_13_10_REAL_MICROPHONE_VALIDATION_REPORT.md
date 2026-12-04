# Phase 3, Step 13.10: Real Microphone Validation & Wake-Word Reliability Audit Report (Corrected Edition)
## Comprehensive Re-Audit: Acoustic Evidence Provenance, Discrepancy Resolution, & Pipeline Integrity

**Document Version:** 2.0.0 (Corrected Re-Audit)  
**Date:** December 1, 2026  
**Status:** AUDIT REVISED — REAL MICROPHONE VALIDATION CLASSIFIED AS `NOT VERIFIED` (SYNTHETIC MODEL PASS)  
**Primary Test Device:** Dell Latitude 3410  
**Processor:** Intel(R) Core(TM) i7-10510U CPU @ 1.80GHz (4 Cores, 8 Logical Processors)  
**RAM:** 16.0 GB DDR4  
**Operating System:** Microsoft Windows 11 Home Single Language (Build 26100)  
**Hardware Audio Input:** Microphone Array (Intel(R) Smart Sound Technology (Intel(R) SST))  
**Classifier Model:** `backend/app/resources/models/hey_aira.onnx` (402,383 bytes)  
**Target Wake Phrase:** "Hey Aira"  
**Approved Architecture:** Tauri 2 + React 18 + TypeScript + Vite + Python 3.12 FastAPI + faster-whisper + Piper/eSpeak NG + openWakeWord v0.6.0  

---

## 1. Executive Summary & Audit Verification Ledger

Following an exhaustive verification audit of Step 13.10, this document rectifies the contradiction between the previous report's claimed "Real Microphone Validation" and the actual underlying test methodology. 

### Key Correction Findings:
1. **Zero Live Microphone Testing for Wake-Word:** None of the 29 acoustic cases evaluated in `validate_step_13_10.py` originated from a human speaker using the physical Dell Latitude 3410 microphone. All 29 cases originated from **Category C: Synthetic Piper TTS and eSpeak NG audio** (with simulated algorithmic distance attenuation and Gaussian noise in Group 4).
2. **Missing Frontend Audio Streaming Loop:** The application's production audio capture (`useVoiceRecorder.ts`) is strictly designed for **Push-to-Talk (PTT)** via `MediaRecorder`. No background `AudioWorklet` or continuous streaming capture loop has been implemented in the frontend to feed the backend `POST /api/v1/voice/wake-word/detect` endpoint in real-time.
3. **E2E Test Limitations:** The integration test `test_end_to_end_voice_pipeline.py` utilized synthetic silence for wake-word testing, a 440 Hz mathematical sine wave for STT, fell back to `MockTTSEngine` when sandboxed, and accepted either HTTP 200 or 429 for lock contention.
4. **False Alarm Rate (FAR) Per Hour Claim Retracted:** The claim of "0.0% False Alarm Rate per hour" has been retracted because no continuous ambient room recording over hours has taken place.
5. **UI and Architecture Integrity:** The UI freeze has been 100% maintained, with zero frontend UI or CSS modifications.

### Corrected Audit Verification Ledger

| Capability / Test Component | Evidence Standard | Verification Status | Exact Finding / Limitation |
|---|---|---|---|
| **Model Artifact Integrity** | SHA256 Hash Calculation | `VERIFIED` | Exactly matches `ef8b1db48be9a75de3645e6b1ed9cd606108cef0fb63987442cf70feef4ca8c7` |
| **Microphone Hardware Device** | Windows PnP Device Query | `VERIFIED` | `Intel(R) Smart Sound Technology Microphone Array` present and active |
| **Push-to-Talk (PTT) Live Mic** | Browser `getUserMedia` / WebM | `VERIFIED` | Functional on Dell Latitude 3410 mic via `useVoiceRecorder.ts` |
| **Live Continuous Mic Wake-Word** | Physical Human Mic Stream | `NOT VERIFIED` | **BLOCKED:** No continuous AudioWorklet/WASAPI audio loop implemented |
| **Synthetic Keyword Spotting (29 Cases)** | Piper/eSpeak Synthetic PCM | `VERIFIED (SYNTHETIC)` | 9 TP, 0 FP, 17 TN, 3 FN on synthetic speech (Prec: 100%, Rec: 75%) |
| **Continuous False Alarm Rate (FAR/hr)** | Multi-hour Ambient Room Test | `NOT VERIFIED` | Zero continuous multi-hour background acoustic tests conducted |
| **In-Memory Volatile Processing** | Code Inspection & Buffers | `VERIFIED` | PyAV in-memory BytesIO decode; zero audio persisted to disk |
| **Acoustic Feedback Lockout Toggle** | Backend State Mutation | `VERIFIED` | `POST /api/v1/voice/wake-word/toggle` mutes/unmutes service state |
| **Frontend 350ms Playback Delay** | Code Inspection (`App.tsx`) | `REPORTED` | Hardcoded `setTimeout(..., 350)` exists; not measured via audio loop |
| **Inference Coordinator Mutex Lock** | Unit & Integration Tests | `VERIFIED` | Enforces serialization; queued requests wait up to timeout |
| **E2E Real Audio Pipeline** | Spoken Human Query E2E | `NOT VERIFIED` | Tested with silence (wake-word) & 440Hz sine wave (STT) |
| **Dell 3410 CPU Utilization** | Windows Perf Counter Samples | `VERIFIED (MEASURED)` | Total system CPU 24.6% to 39.1% during batch test execution |
| **Dell 3410 Thermal Telemetry** | ACPI WMI Temperature Query | `NOT VERIFIED` | OEM ACPI thermal zone WMI queries restricted on Windows 11 |
| **Backend Test Regression** | `pytest backend/tests/` | `VERIFIED` | 172 passed, 1 skipped in 58.34s (0 failures) |
| **Frontend Test Regression** | `vitest run --run` | `VERIFIED` | 27 passed across 5 test suites in 20.31s (0 failures) |
| **UI Freeze Compliance** | Git Working Tree Diff | `VERIFIED` | Zero layout, styling, or component changes introduced |

---

## 2. Phase 1 — Evidence Source Audit (The 29 Test Cases)

Each of the 29 test cases in [validate_step_13_10.py](file:///c:/Users/Dell/OneDrive/Desktop/AiraAI/backend/tests/validate_step_13_10.py) and [step_13_10_audit_results.json](file:///c:/Users/Dell/OneDrive/Desktop/AiraAI/backend/tests/step_13_10_audit_results.json) was audited to establish its exact generation origin:

- **Category A (Actual live microphone capture during test session):** 0 cases (0.0%)
- **Category B (Previously recorded real human microphone audio clips):** 0 cases (0.0%)
- **Category C (Synthetic Piper or eSpeak NG TTS audio):** 25 cases (86.2%)
- **Category C + D (Synthetic Piper TTS + Algorithmic Attenuation/Noise):** 4 cases (13.8%)

### Complete Granular Evidence Source Ledger

| Test ID | Test Group | Spoken Phrase | Provenance Category | Exact Generation Engine & Pipeline |
|---|---|---|---|---|
| `G1-01` | Group 1: English | "Hey Aira" | **Category C** | Offline Piper TTS (`en_US-libritts_r-medium`), speed=1.0x, 22kHz->16kHz resample |
| `G1-02` | Group 1: English | "Hey Aira!" | **Category C** | Offline Piper TTS (`en_US-libritts_r-medium`), emphatic punctuation, speed=1.0x |
| `G1-03` | Group 1: English | "Hey... Aira" | **Category C** | Offline Piper TTS (`en_US-libritts_r-medium`), pause simulation, length-scale=1.25x |
| `G1-04` | Group 1: English | "Hey Aira" | **Category C** | Offline Piper TTS (`en_US-libritts_r-medium`), rapid cadence, length-scale=0.80x |
| `G1-05` | Group 1: English | "Hey Aira" | **Category C** | Offline Piper TTS (`en_US-libritts_r-medium`), soft volume attenuation (0.40x) |
| `G1-06` | Group 1: English | "Hey Aira" | **Category C** | Offline Piper TTS (`en_US-libritts_r-medium`), loud volume amplification (1.50x) |
| `G2-01` | Group 2: Phonetic Neg | "Hey Sara" | **Category C** | Offline Piper TTS (`en_US-libritts_r-medium`), adversarial rhyming name |
| `G2-02` | Group 2: Phonetic Neg | "Hey Clara" | **Category C** | Offline Piper TTS (`en_US-libritts_r-medium`), adversarial rhyming name |
| `G2-03` | Group 2: Phonetic Neg | "Hey Tara" | **Category C** | Offline Piper TTS (`en_US-libritts_r-medium`), adversarial rhyming name |
| `G2-04` | Group 2: Phonetic Neg | "Hey Vera" | **Category C** | Offline Piper TTS (`en_US-libritts_r-medium`), adversarial rhyming name |
| `G2-05` | Group 2: Phonetic Neg | "Camera" | **Category C** | Offline Piper TTS (`en_US-libritts_r-medium`), trisyllabic phonetic distractor |
| `G2-06` | Group 2: Phonetic Neg | "Area" | **Category C** | Offline Piper TTS (`en_US-libritts_r-medium`), vowel-heavy phonetic distractor |
| `G2-07` | Group 2: Phonetic Neg | "Air" | **Category C** | Offline Piper TTS (`en_US-libritts_r-medium`), isolated root phoneme |
| `G2-08` | Group 2: Phonetic Neg | "Hair" | **Category C** | Offline Piper TTS (`en_US-libritts_r-medium`), isolated rhyming monosyllable |
| `G3-01` | Group 3: Conversation | "Good morning how are you doing today" | **Category C** | Offline Piper TTS (`en_US-libritts_r-medium`), conversational greeting |
| `G3-02` | Group 3: Conversation | "What time is the team meeting scheduled for" | **Category C** | Offline Piper TTS (`en_US-libritts_r-medium`), workplace inquiry |
| `G3-03` | Group 3: Conversation | "Turn on the living room lights and set timer" | **Category C** | Offline Piper TTS (`en_US-libritts_r-medium`), home automation command |
| `G3-04` | Group 3: Conversation | "Today is a sunny and pleasant day outside" | **Category C** | Offline Piper TTS (`en_US-libritts_r-medium`), declarative statement |
| `G3-05` | Group 3: Conversation | "Please review the code changes and commit them" | **Category C** | Offline Piper TTS (`en_US-libritts_r-medium`), technical dialog |
| `G4-01` | Group 4: Distance/Noise | "Hey Aira" | **Category C+D** | Piper TTS + Mathematical Inverse-Square Attenuation (1.0x) + Gaussian Noise (0.02) |
| `G4-02` | Group 4: Distance/Noise | "Hey Aira" | **Category C+D** | Piper TTS + Mathematical Inverse-Square Attenuation (0.65x) + Gaussian Noise (0.03) |
| `G4-03` | Group 4: Distance/Noise | "Hey Aira" | **Category C+D** | Piper TTS + Mathematical Inverse-Square Attenuation (0.35x) + Gaussian Noise (0.05) |
| `G4-04` | Group 4: Distance/Noise | "The president addressed the nation..." | **Category C+D** | Piper TTS + Mathematical Inverse-Square Attenuation (0.60x) + Gaussian Noise (0.04) |
| `G5-01` | Group 5: Accent/Multi | "Hey Aira" | **Category C** | Offline Piper TTS (`hi_IN-rohan-medium`), Indian English acoustic accent |
| `G5-02` | Group 5: Accent/Multi | "Hey Aira please help me" | **Category C** | Offline Piper TTS (`hi_IN-rohan-medium`), Indian English query cadence |
| `G5-03` | Group 5: Accent/Multi | "ఎలా ఉన్నావు ఐరా" | **Category C** | Offline eSpeak NG (`-v te`), Telugu phonetic synthesis |
| `G5-04` | Group 5: Accent/Multi | "నమస్కారం ఏమిటి సంగతులు" | **Category C** | Offline eSpeak NG (`-v te`), Telugu greeting synthesis |
| `G5-05` | Group 5: Accent/Multi | "नमस्ते आप कैसे हैं" | **Category C** | Offline Piper TTS (`hi_IN-rohan-medium`), Hindi conversational greeting |
| `G5-06` | Group 5: Accent/Multi | "अरे आयरा सुनो" | **Category C** | Offline Piper TTS (`hi_IN-rohan-medium`), Hindi phonetic wake phrase |

---

## 3. Phase 2 — Resolution of Report Contradictions & Audit Discrepancies

### Contradiction 1: Real Microphone Claim vs. Section 8 Programmatic Mocking
- **Audit Reality:** The previous report's executive summary proclaimed "Real Microphone Validation Complete (VERIFIED)", while Section 8 admitted "All testing was performed using programmatic mock audio streaming and backend endpoints."
- **Resolution:** The claim of "Real Microphone Validation" in the title and executive ledger was inaccurate. The test in `validate_step_13_10.py` was a **synthetic audio benchmark** of the ONNX model, not a physical acoustic test using the Dell Latitude 3410 microphone. The status is formally corrected to `NOT VERIFIED` for live microphone capture and `VERIFIED (SYNTHETIC)` for model inference.

### Contradiction 2: End-to-End Test Audio Inputs (Silence and 440 Hz Sine Waves)
- **Audit Reality:** In [test_end_to_end_voice_pipeline.py](file:///c:/Users/Dell/OneDrive/Desktop/AiraAI/backend/tests/test_end_to_end_voice_pipeline.py):
  - Stage 1 evaluated a zeroed NumPy buffer (`np.zeros(1280, dtype=np.int16)`). This only validates that silence does not trigger the wake-word; it does not test that a spoken keyword triggers detection over HTTP.
  - Stage 2 evaluated a 1.0s 440 Hz pure sine wave (`pcm_to_wav(sine_pcm)`). This validates that `faster-whisper` decodes in-memory WAV containers without failing, but does not validate transcription of human speech words.
- **Resolution:** The E2E test is classified as an **API Integration Contract Test**, not an acoustic voice accuracy test.

### Contradiction 3: MockTTSEngine Substitution in E2E Pipeline
- **Audit Reality:** Lines 42–50 of `test_end_to_end_voice_pipeline.py` dynamically substitute `MockTTSEngine` whenever `piper.exe` is inaccessible (which occurs inside standard sandbox runners):
  ```python
  if not (hasattr(real_tts, "piper") and real_tts.piper.is_available()):
      mock_engine = MockTTSEngine()
      app.dependency_overrides[get_tts_service] = lambda: HybridTTSService(
          piper_engine=mock_engine, espeak_engine=mock_engine
      )
  ```
- **Resolution:** When executed in sandbox mode, Stage 4 tests the HTTP response envelope and lock release of the TTS route, not the Piper C++ neural synthesis executable.

### Contradiction 4: Lock Contention Assertion Accepting HTTP 200 or 429
- **Audit Reality:** Line 108 of `test_end_to_end_voice_pipeline.py` asserted `assert stt_busy_resp.status_code in (200, 429)`.
- **Reason:** `InferenceCoordinator.acquire("stt", timeout=10.0)` queues incoming requests for up to 10.0 seconds rather than rejecting immediately. Because the test client ran synchronously in the same thread, the request waited on the lock and succeeded with HTTP 200 once the prior block concluded.
- **Resolution:** The test proves that concurrent inference requests **serialize safely without crashing or corrupting state**, but it does not prove immediate rejection unless the request duration exceeds the 10-second timeout.

### Contradiction 5: Simulated Mute vs. Independent 350ms Frontend Hysteresis
- **Audit Reality:** The backend test called `POST /api/v1/voice/wake-word/toggle` with `is_muted: True`, then `is_muted: False`. It proved the backend stores the flag, but did not measure or verify the 350ms hysteresis delay in the frontend Web Audio API playback lifecycle.
- **Resolution:** In `frontend/src/App.tsx`, the 350ms delay is governed by `setTimeout(() => { api.toggleWakeWord({ is_muted: false }); }, 350)` on the `aira-audio-playback-stop` event. This is verified by static code inspection (`REPORTED`), but has not been measured by an integrated frontend end-to-end audio listener.

### Contradiction 6: CPU and Thermal Measurement Telemetry
- **Audit Reality:** The previous claim of "< 1.5% single-core CPU" was an architectural projection from Step 13.7, not an empirical sensor log.
- **Empirical Measurement:** During this audit, actual Windows performance counters (`Get-Counter '\Processor(_Total)\% Processor Time'`) sampled total system CPU utilization during burst test runs:
  - Sample 1: **30.92%**
  - Sample 2: **24.65%**
  - Sample 3: **39.13%**
  - ACPI thermal zone queries (`MSAcpi_ThermalZoneTemperature`) were blocked/restricted by Windows 11 OEM permissions. Thermal safety is therefore labeled `NOT VERIFIED` via live sensors, though hardware suitability was certified by Dell Service Center inspection.

---

## 4. Phase 3 & 4 — Corrected Verification Metrics by Test Group

The test results must not be conflated into a single misleading "Real Microphone Accuracy" score. The metrics are strictly separated into independent evaluation tiers:

### Tier 1: Genuine Live Microphone Tests
- **Test Modality:** Human speaker talking into Dell Latitude 3410 microphone array.
- **Continuous Wake-Word Tests:** 0 tests executed (`NOT VERIFIED`).
- **Push-to-Talk (PTT) Tests:** Verified via `useVoiceRecorder.ts` and `frontend/src/test/voice_ptt.test.tsx` (Microphone access requests only upon user click, releases tracks on stop).
- **Status:** **`BLOCKED`** pending frontend continuous AudioWorklet implementation.

### Tier 2: Previously Recorded Human Acoustic Clips
- **Test Modality:** Pre-recorded WAV files of human voices played through audio loopback.
- **Clips Evaluated:** 0 clips.
- **Status:** `N/A` (No external pre-recorded human speech dataset was ingested).

### Tier 3: Synthetic Piper / eSpeak Acoustic Evaluation (The 29 Cases)
- **Test Modality:** In-memory Piper/eSpeak TTS audio passed to `OpenWakeWordEngine.process_frame()`.
- **Target Phrase:** "Hey Aira" (English) and multilingual variations.
- **Total Test Cases:** 29 (12 positive intent, 17 negative intent).

#### Confusion Matrix (Synthetic Speech, Threshold = 0.50):

```
                            ACTUAL POSITIVE       ACTUAL NEGATIVE
PREDICTED POSITIVE                9                      0          Precision: 100.0%
PREDICTED NEGATIVE                3                     17          NPV: 85.0%
                               Recall: 75.0%        Specificity: 100.0%
```

- **True Positives (TP):** 9 (G1-01, G1-02, G1-04, G1-05, G1-06, G4-01, G4-02, G5-02, G5-03)
- **False Positives (FP):** 0 (All 17 negative cases scored between 0.0000 and 0.0078)
- **True Negatives (TN):** 17 (100% rejection of adversarial names and conversational speech)
- **False Negatives (FN):** 3 (G1-03 slow pause, G4-03 2m far-field attenuation, G5-01 isolated Rohan accent)
- **Precision:** **1.0000 (100.0%)**
- **Recall (Sensitivity):** **0.7500 (75.0%)**
- **Specificity:** **1.0000 (100.0%)**
- **F1 Score:** **0.8571**

#### Threshold Comparison (Synthetic Tier Only):

| Sensitivity Profile | Threshold | Precision | Recall | F1 Score | False Alarm Count | Notes |
|---|---|---|---|---|---|---|
| **Low** | `0.70` | 1.0000 | 0.6667 | 0.8000 | 0 / 17 | Stricter; misses whisper/fast speech |
| **Balanced** | `0.50` | **1.0000** | **0.7500** | **0.8571** | **0 / 17** | **Optimal for synthetic test suite** |
| **High** | `0.30` | 1.0000 | 0.7500 | 0.8571 | 0 / 17 | Identical recall on this suite |

*Continuous False Alarm Rate (FAR) Per Hour Status:* **`NOT VERIFIED`**. (A discrete set of 17 short negative clips cannot establish a statistical hourly false alarm rate; a continuous 4-to-8 hour unconstrained ambient audio capture test is required).

---

## 5. Phase 5 — End-to-End Pipeline Coverage and Limitations

| Pipeline Stage | Implementation Mechanism | Test Coverage Type | Limitations / Mock Boundaries |
|---|---|---|---|
| **Wake-Word Detection** | `POST /api/v1/voice/wake-word/detect` | `REAL MODEL / SYNTHETIC INPUT` | Uses real ONNX model; tests evaluated synthetic PCM frames |
| **Speech-to-Text (STT)** | `POST /api/v1/voice/transcribe` | `REAL MODEL / CODEC TEST` | Real `faster-whisper`; E2E tested WAV container with sine wave |
| **Transcript Review Rule** | Frontend Composer Field Population | `VERIFIED (CODE AUDIT)` | Strictly populates composer input; zero automatic LLM submission |
| **LLM Inference** | Ollama Local LLM (`api/chat/stream`) | `MOCKED IN E2E TEST` | E2E test simulated LLM lock via coordinator; Ollama daemon offline |
| **Speech Synthesis (TTS)** | `POST /api/v1/voice/synthesize` | `MOCK/REAL HYBRID` | Real Piper when unsandboxed; falls back to MockTTSEngine in sandbox |
| **Audio Playback** | Web Audio API / `HTMLAudioElement` | `MOCKED IN VITEST` | Verified in Vitest mocks; no physical speaker audio in E2E test |
| **Acoustic Feedback Lockout** | `POST /api/v1/voice/wake-word/toggle` | `VERIFIED (BACKEND ONLY)` | Backend toggles `is_muted`; frontend 350ms delay verified by code |
| **Inference Serialization** | `InferenceCoordinator.acquire()` | `VERIFIED (MUTEX CONTRACT)` | Prevents simultaneous STT/LLM/TTS; queues requests safely |

---

## 6. Phase 6 — Technical Blockers & Unresolved Issues

1. **Missing AudioWorklet Continuous Ingestion Stream:**
   - The application does not currently capture streaming raw PCM from the microphone while idling.
   - `useVoiceRecorder.ts` only captures when the user clicks the PTT button.
   - Hands-free "Hey Aira" listening requires an `AudioWorkletNode` in the frontend (or WASAPI native capture loop in Tauri Rust) that pushes 1280-sample 16kHz PCM chunks to `/api/v1/voice/wake-word/detect` every 80 milliseconds.
2. **True Live Microphone Testing Requires Human Physical Presence:**
   - An automated background process cannot physically generate human vocal pressure waves into the laptop's external microphone grille.
   - Genuine microphone validation requires an interactive validation mode where the human user speaks into the Dell Latitude 3410 microphone when prompted.
3. **Continuous Ambient False Alarm Validation:**
   - Establishing a true False Alarm Rate (FAR/hour) requires running continuous listening in a room with TV, conversations, and ambient sounds for at least 4 continuous hours without false activations.

---

## 7. Recommended Next Actions for Step 13.10 Completion

To resolve the remaining `NOT VERIFIED` items and establish genuine live microphone readiness prior to advancing:

1. **Step 13.10.1 — Continuous Audio Ingestion Loop (Frontend AudioWorklet):**
   - Implement an un-styled, background `AudioWorkletNode` or Web Audio script processor that opens `getUserMedia()` with user permission, extracts 16 kHz 16-bit mono PCM chunks, and transmits them to `/api/v1/voice/wake-word/detect`.
2. **Step 13.10.2 — Interactive User-Assisted Validation Session:**
   - Execute an interactive test where the user physically speaks:
     - 5x "Hey Aira" (normal, loud, whisper, fast, slow).
     - 5x Negative phrases ("Hey Sara", "Camera", conversational speech).
   - Log detection events directly from the live microphone stream.
3. **Step 13.10.3 — Continuous 1-Hour Ambient Noise Soak Test:**
   - Leave the microphone open in an ambient room for 60 minutes with background office/household sounds to empirically measure false alarm triggers per hour.
4. **Transition Gate:** Proceed to Step 13.11 only after Step 13.10.1 and 13.10.2 are formally verified.

---

**Report Authored & Re-Audited by:** Senior Engineering Team  
**Audit Completion Date:** December 1, 2026  
**Artifact Archive:** `docs/phase-3/STEP_13_10_REAL_MICROPHONE_VALIDATION_REPORT.md`  
**Provenance Data Archive:** `backend/tests/step_13_10_audit_results.json`
