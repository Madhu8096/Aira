# AIRA AI — Human Voice Wake-Word Model Validation Report (Phases 3–5)

**Repository:** `c:\Users\Dell\OneDrive\Desktop\AiraAI`  
**Candidate Model (Experimental):** `backend/app/resources/models/experimental/hey_aira_candidate.onnx`  
**Production Model (Unchanged):** `backend/app/resources/models/hey_aira.onnx`  
**Status:** Phases 3–5 completed. **STOPPED cleanly before Phase 6 (live experimental test) and production replacement.**

---

## 1. Executive Summary

Using the 60 local 16 kHz mono WAV recordings collected in Phase 2 (`pos: 24`, `neg_similar: 16`, `neg_conv: 6`, `neg_bg: 14`), the end-to-end validation, candidate training, and held-out offline evaluation completed with strong separation on the untouched held-out test split:

- **Production baseline (`hey_aira.onnx`):** **0 / 5 (0.0%)** recall on the user's held-out `"Hey Aira"` voice clips (`peak scores: 0.0000–0.0539`), **0 / 7 (0.0%)** false positives.
- **Experimental candidate (`hey_aira_candidate.onnx`):** **5 / 5 (100.0%)** recall on the held-out `"Hey Aira"` clips (`min = 0.9948`, `max = 0.9989`), **0 / 7 (0.0%)** false positives (`max negative score = 0.1369`), achieving **TP=5, FN=0, FP=0, TN=7 (Precision = 100%, Recall = 100%)** across every evaluated threshold (`0.30, 0.40, 0.50, 0.60, 0.70`).
- **Safety boundaries preserved:**
  - Production `hey_aira.onnx` was never modified (`SHA256: EF8B1DB48BE9A75DE3645E6B1ED9CD606108CEF0FB63987442CF70FEEF4CA8C7`).
  - Personal recordings (`local_wakeword_data/`) and experimental models (`backend/app/resources/models/experimental/`) remain untracked and excluded via `.gitignore`.
  - No production thresholds, frontend code, audio pipelines, or IPC behavior were modified.

---

## 2. Phase 3 — Dataset Validation (`dataset_validator.py`)

Command executed: `.venv\Scripts\python.exe -m tools.wakeword_lab.dataset_validator` -> Manifest: `local_wakeword_data/validated_manifest.json`

| Check | Observed Result |
|---|---|
| Total clips scanned | `60` |
| Valid / Rejected | `60` valid / `0` rejected (`pos: 0`, `neg_similar: 0`, `neg_conv: 0`, `neg_bg: 0`) |
| Valid counts by category | `pos: 24`, `neg_similar: 16`, `neg_conv: 6`, `neg_bg: 14` (`neg_total: 36`) |
| Audio format | `16000 Hz`, `1` channel (mono), `2`-byte signed 16-bit PCM across all 60 clips |
| Duration range | `1.022s` to `11.424s` |
| Max clipping ratio | `0.0` |
| Duplicate / near-duplicate pairs | `0` (`duplicate_pairs: []`) |
| Split integrity | Disjoint filepaths = `True`; Disjoint SHA256 hashes = `True` |
| Ready for training | `True` (`deficits: []`) |

### Train / Validation / Test Partition Counts

| Split | `pos` | `neg_similar` | `neg_conv` | `neg_bg` | Total |
|---|---:|---:|---:|---:|---:|
| `train` | 14 | 10 | 4 | 8 | 36 |
| `val` | 5 | 3 | 1 | 3 | 12 |
| `test` (held-out) | 5 | 3 | 1 | 3 | 12 |
| **Total** | **24** | **16** | **6** | **14** | **60** |

---

## 3. Phase 4 — Candidate Model Training (`train_candidate.py`)

Command executed: `.venv\Scripts\python.exe -m tools.wakeword_lab.train_candidate` -> Output summary: `local_wakeword_data/training_summary.json`

- **Data isolation:** Trained strictly on the `train` split (`14` positive recordings -> `224` aligned speech-end positive windows with speed/gain/noise augmentation; `22` human negative recordings + `12` synthetic Gaussian noise clips + local offline Piper hard-negative anchor phrases `"Hey Mia"`, `"Hey Sara"`, `"Hey Clara"`, `"Hey Tara"`, `"Hey Maya"`, `"Hey Vera"`, `"Hey Ira"`, `"Hey Siri"`, `"Hey Alexa"`, `"Area"`, `"Era"`, `"Aira"`, `"Hey"`). Held-out `test` clips were never read during training or hyperparameter selection.
- **Validation-selected configuration:** Selected strictly on `val` (`5` positive, `7` negative):
  - Architecture: `MLPClassifier(hidden_layer_sizes=[32, 16], alpha=1.5, seed=42)`
  - Train feature counts: `224` positive windows, `2,713` sampled base negative windows, `4` Round-2 mined hard negatives (`prob >= 0.08`)
  - Validation metrics (`val` split): `val_pos_min = 0.8509`, `val_pos_mean = 0.9384`, `val_neg_max = 0.8801`, `val_neg_mean = 0.1364`
- **Exported experimental artifact:**
  - Path: `backend/app/resources/models/experimental/hey_aira_candidate.onnx`
  - Size: `199,391` bytes
  - SHA256: `11a346f899c402bd8fe4429d340e5cf4c42e2e5e2adf49ae592c503118176851`
  - Verified ONNX contract: input `[('input', ['batch', 16, 96], 'tensor(float)')]`, output `[('output', ['batch', 1], 'tensor(float)')]` (batch probe `(2, 16, 96) -> (2, 1)` passed).

---

## 4. Phase 5 — Offline Held-Out Test Evaluation (`evaluate_candidate.py`)

Command executed: `.venv\Scripts\python.exe -m tools.wakeword_lab.evaluate_candidate` -> Report JSON: `local_wakeword_data/candidate_eval_report.json`

Evaluated on the untouched held-out `test` split (`12` clips: `5` positive, `7` negative totaling `28.42s`).

### 4.1 Baseline vs. Candidate Threshold Sweep

| Threshold | Model | TP | FN | FP | TN | Recall (TPR) | FPR | Est. False Triggers / hr |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| `0.30` | Production Baseline (`hey_aira.onnx`) | 0 | 5 | 0 | 7 | 0.0% | 0.0% | 0.0 |
| `0.30` | Candidate (`hey_aira_candidate.onnx`) | **5** | **0** | **0** | **7** | **100.0%** | **0.0%** | **0.0** |
| `0.40` | Production Baseline (`hey_aira.onnx`) | 0 | 5 | 0 | 7 | 0.0% | 0.0% | 0.0 |
| `0.40` | Candidate (`hey_aira_candidate.onnx`) | **5** | **0** | **0** | **7** | **100.0%** | **0.0%** | **0.0** |
| `0.50` | Production Baseline (`hey_aira.onnx`) | 0 | 5 | 0 | 7 | 0.0% | 0.0% | 0.0 |
| `0.50` | **Candidate (`hey_aira_candidate.onnx`)** | **5** | **0** | **0** | **7** | **100.0%** | **0.0%** | **0.0** |
| `0.60` | Production Baseline (`hey_aira.onnx`) | 0 | 5 | 0 | 7 | 0.0% | 0.0% | 0.0 |
| `0.60` | Candidate (`hey_aira_candidate.onnx`) | **5** | **0** | **0** | **7** | **100.0%** | **0.0%** | **0.0** |
| `0.70` | Production Baseline (`hey_aira.onnx`) | 0 | 5 | 0 | 7 | 0.0% | 0.0% | 0.0 |
| `0.70` | Candidate (`hey_aira_candidate.onnx`) | **5** | **0** | **0** | **7** | **100.0%** | **0.0%** | **0.0** |

**Recommended threshold:** `0.50` (preserves the existing Balanced default without modifying production threshold settings; at `0.50`, held-out Precision = `100.0%`, Recall = `100.0%`, F1 = `1.000`, with a `0.8579` margin between `max(negative) = 0.1369` and `min(positive) = 0.9948`).

### 4.2 Candidate Score Distribution by Held-Out Category

| Category | Count | Min | Median | Mean | Max |
|---|---:|---:|---:|---:|---:|
| `pos` (`Hey Aira`) | 5 | `0.9948` | `0.9975` | `0.9970` | `0.9989` |
| `neg_similar` | 3 | `0.0090` | `0.0845` | `0.0768` | `0.1369` |
| `neg_conv` | 1 | `0.0006` | `0.0006` | `0.0006` | `0.0006` |
| `neg_bg` | 3 | `0.0001` | `0.0012` | `0.0120` | `0.0346` |

### 4.3 Per-Clip Held-Out Test Comparison

| Sample ID | Category | Condition / Prompt | Duration (s) | RMS | Baseline Peak | Candidate Peak |
|---|---|---|---:|---:|---:|---:|
| `pos_fast_cadence_1_1796400445339` | `pos` | `fast_cadence_1` ("Hey Aira") | 1.21 | 0.1143 | `0.0000` | **`0.9980`** |
| `pos_loud_emphatic_2_1796400484450` | `pos` | `loud_emphatic_2` ("Hey Aira") | 1.11 | 0.1089 | `0.0000` | **`0.9989`** |
| `pos_natural_0_4m_4_1796400434422` | `pos` | `natural_0.4m_4` ("Hey Aira") | 1.76 | 0.1169 | `0.0000` | **`0.9948`** |
| `pos_slow_relaxed_3_1796400464523` | `pos` | `slow_relaxed_3` ("Hey Aira") | 1.67 | 0.0851 | `0.0001` | **`0.9958`** |
| `pos_soft_volume_3_1796400478497` | `pos` | `soft_volume_3` ("Hey Aira") | 1.30 | 0.0949 | `0.0539` | **`0.9975`** |
| `neg_similar_similar_1_1796400935320` | `neg_similar` | `similar_1` ("Hey Mia") | 2.14 | 0.0782 | `0.0000` | `0.0845` |
| `neg_similar_similar_3_1796400966352` | `neg_similar` | `similar_3` ("Hey Clara") | 2.23 | 0.0755 | `0.0002` | `0.1369` |
| `neg_similar_similar_other_1_1796400534253` | `neg_similar` | `similar_other_1` ("Hey Tara / Area") | 2.79 | 0.0689 | `0.0000` | `0.0090` |
| `neg_conv_conv_5_1796400581981` | `neg_conv` | `conv_5` (work/coding sentence) | 4.92 | 0.0524 | `0.0001` | `0.0006` |
| `neg_bg_ambient_5_1796400694016` | `neg_bg` | `ambient_5` (chair/room sound) | 3.16 | 0.0619 | `0.0006` | `0.0346` |
| `neg_bg_ambient_5_1796400673790` | `neg_bg` | `ambient_5` (chair/room sound) | 6.78 | 0.0437 | `0.0000` | `0.0012` |
| `neg_bg_silence_1_1796400598926` | `neg_bg` | `silence_1` (room silence) | 6.41 | 0.0459 | `0.0008` | `0.0001` |

Missed positives at `0.50`: `[]`  
False positives at `0.50`: `[]`

---

## 5. Automated Tests & Integrity Verification

- `pytest` (`backend/tests/test_wakeword_lab.py` and `backend/tests/test_voice_wakeword.py`): **`15 passed` in `116.66s`** (`1` `ConvergenceWarning` in synthetic test fixture).
- Production `backend/app/resources/models/hey_aira.onnx` SHA256 verified unchanged: `EF8B1DB48BE9A75DE3645E6B1ED9CD606108CEF0FB63987442CF70FEEF4CA8C7`.
- `git status --short` verified `local_wakeword_data/` and `backend/app/resources/models/experimental/` remain ignored/untracked.

---

## 6. Remaining Risks & Next Decision Point

1. **Sample-size limitation:** Held-out offline evaluation covers `12` clips (`5` positive, `7` negative totaling `28.42s`) from a single speaker on one laptop microphone. Zero false positives on `28.42s` of held-out audio does not establish zero false positives across multi-hour continuous ambient conversation or other speakers; additionally, one `val` negative clip (`neg_similar_similar_2_1796400513369.wav`) scored `0.8801` in validation before the held-out evaluation.
2. **Next gated step (requires explicit approval):**
   - **Phase 6 (optional opt-in live test):** Run `tools/wakeword_lab/run_experimental_live.ps1` with `AIRA_EXPERIMENTAL_WAKE_WORD_MODEL` pointing to `hey_aira_candidate.onnx` to verify real-time end-to-end wake-word detection and false-trigger behavior without touching production `hey_aira.onnx`.
   - **Production replacement:** Do **not** replace `backend/app/resources/models/hey_aira.onnx` until live testing succeeds and explicit approval is given.
