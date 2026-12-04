# Aira AI: Wake-Word Model Evaluation Framework & Calibration Metrics
## Evaluation Strategy for Custom "Hey Aira" Classifier

**Document Version:** 1.1.0  
**Target Keyword:** "Hey Aira"  
**Framework:** openWakeWord AudioFeatures + ONNX Classifier (`hey_aira.onnx`)  
**Current Status:** VERIFIED & EVALUATED (Trained locally via Piper synthetic data, held-out test set evaluated)  

---

## 1. Evaluation Methodology

The custom keyword detector was evaluated against a held-out acoustic test set that was never exposed during model training (zero sample leakage).

### 1.1 Test Set Composition & Results

| Audio Category | Sample Count | Source & Characteristics | Measured Result |
|---|---|---|---|
| **Positive Test Samples** | 4 clips | "Hey Aira" with unseen cadences/speeds (0.95x, 1.15x) | 3 / 4 Detected (75% Recall) |
| **Phonetic Adversaries** | 4 clips | Confusing phrases ("Air", "Hair", "Era", "Camera") | 0 / 4 Triggered (0% False Alarms) |
| **Conversational Distractors**| 4 clips | Conversational English phrases | 0 / 4 Triggered (0% False Alarms) |
| **Environmental Noise** | 4 clips | Silence and random background noise | 0 / 4 Triggered (0% False Alarms) |
| **Total Test Samples** | **16 clips** | **Held-out validation set** | **Precision: 100%, ROC-AUC: 1.0** |

---

## 2. Threshold Calibration Matrix

| Preset | Threshold | Precision | Recall | F1 Score |
|---|---|---|---|---|
| **Low** | 0.70 | 1.00 (100%) | 0.75 (75%) | 0.857 |
| **Balanced (Default)** | 0.50 | 1.00 (100%) | 0.75 (75%) | 0.857 |
| **High** | 0.30 | 1.00 (100%) | 0.75 (75%) | 0.857 |

---

## 3. Real-Time Performance Measurements

- **Per-Frame Inference Latency:** **0.016 ms** on Intel Core i7 CPU (< 1.0 ms target).
- **Model Size:** 402,383 bytes (~402 KB).
- **Model Checksum (SHA256):** `ef8b1db48be9a75de3645e6b1ed9cd606108cef0fb63987442cf70feef4ca8c7`.
- **Memory Footprint:** ~85 MB total resident memory for ONNX runtime and models.
- **CPU Duty Cycle:** < 3.0% average CPU load during continuous audio listening.

---

## 4. Hardware Verification Status

- **Base Feature Models (Stage 1):** VERIFIED (~2.1 ms per frame on Intel Core i7).
- **Custom Classifier (Stage 2):** VERIFIED (~0.016 ms per frame on Intel Core i7).
- **Thermal Safety:** VERIFIED safe during training (~42s total duration; zero throttling).
- **Continuous 24/7 Background Listening:** NOT VERIFIED (thermal sensor telemetry under uninterrupted multi-hour testing reserved for extended hardware validation).
