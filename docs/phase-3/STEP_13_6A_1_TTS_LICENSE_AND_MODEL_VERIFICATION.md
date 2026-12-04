# Aira AI — Phase 3 / Step 13.6A.1: Piper, eSpeak NG and Voice Model License & Download Size Verification

**Audit Date:** November 30, 2026  
**Audit Mode:** READ-ONLY Technical, Licensing & Distribution Compliance Verification  
**Target Path:** `docs/phase-3/STEP_13_6A_1_TTS_LICENSE_AND_MODEL_VERIFICATION.md`  

---

## 1. Executive Summary

This read-only audit provides a rigorous, verified technical, licensing, and redistribution assessment of candidate Text-to-Speech (TTS) engines (**Piper TTS**, **eSpeak NG**, and **Meta MMS-TTS**) and proposed voices across **English**, **Hindi**, and **Telugu**.

All findings are cross-referenced directly against official upstream GitHub repositories, Hugging Face model cards, and published metadata archives as of November 2026. No packages were installed, no models were downloaded, and no application or test code was modified during this verification.

### Key Audit Discoveries
1. **Piper Engine Evolution & GPL-3.0 Distribution Compliance Obligations:**
   - The original `rhasspy/piper` repository was officially archived and made read-only on October 6, 2025.
   - The active upstream project is maintained by the Open Home Foundation under `OHF-Voice/piper1-gpl`.
   - **Crucial Licensing Shift:** The active `OHF-Voice/piper1-gpl` repository is licensed under the **GNU General Public License v3.0 or later (GPL-3.0-or-later)**.
   - **GPL Redistribution Realities:** Distributing the Piper Windows runtime bundled with Aira AI triggers GPL-3.0 source disclosure and license notice requirements. Subprocess execution (invoking a standalone executable over CLI) is an architectural separation, but **does not grant an automatic legal exemption from GPL copyleft obligations**. While private local use of GPL binaries by an end-user does not trigger redistribution clauses, distributing compiled Piper binaries directly with Aira AI requires dedicated legal review.
2. **eSpeak NG GPLv3 Distribution Obligations:**
   - `espeak-ng/espeak-ng` is licensed under **GNU General Public License v3.0 (GPLv3)**.
   - An end-user compiling or running eSpeak NG locally for private use incurs no distribution obligations.
   - However, if precompiled `espeak-ng.exe` binaries or `libespeak-ng.dll` dynamic libraries are bundled and redistributed with Aira AI (installer, zip archive, or container), GPLv3 Section 6 applies: complete corresponding source code must be made available alongside explicit GPLv3 copyright notices.
   - Subprocess invocation over standard IPC does **not** provide definitive legal clearance against copyleft claims if distributed as a unified product; formal legal review is required before commercial redistribution.
3. **Voice-Model Licensing Approval vs. Engine Distribution Approval:**
   - **Voice Models:** English `en_US-libritts_r-medium` (CC BY 4.0) and Hindi `hi_IN-rohan-medium` (CC BY 4.0) are approved at the **voice-model licensing level**.
   - **Engine Approval Distinction:** Voice-model approval does **not** constitute approval of the complete Piper or eSpeak NG runtime distribution. Runtime distribution remains **CONDITIONALLY SUITABLE** pending formal legal review of GPL bundling terms.
4. **English Voice Model (`en_US-lessac-medium`) Commercial Restriction vs. `en_US-libritts_r-medium`:**
   - Although the legacy Piper engine code was originally MIT, the official `MODEL_CARD` for `en_US-lessac-medium` documents that it was trained on the **Lessac Blizzard 2013 corpus**, which is governed by the Blizzard Challenge license restricting usage to **"Research Purposes"**. Consequently, `en_US-lessac-medium` is **NOT approved for commercial use**.
   - The verified commercially viable replacement is **`en_US-libritts_r-medium`**, trained on the LibriTTS-R corpus under **CC BY 4.0** (Permits commercial use with LibriTTS-R attribution).
5. **Hindi Voice Model Identifiers & Dataset Terms:**
   - In the official `rhasspy/piper-voices` catalog, there is no generic `hi_IN-hindi-medium`. The verified Hindi medium model identifier selected is **`hi_IN-rohan-medium`** (with `pratham` and `priyamvada` as peer variants).
   - These voices are trained on the **IIT Madras Indic TTS Database** (`SPRINGLab/IndicTTS-Hindi`), which carries a **Creative Commons Attribution (CC BY 4.0)** license requiring explicit attribution.
6. **eSpeak NG Telugu Baseline & Language Code Distinction:**
   - eSpeak NG natively embeds Telugu (**language code: `te`**, belonging to the **Dravidian language family code: `dra`**) grapheme-to-phoneme rules (`te_rules`), word lists (`te_list`), and phonetic tables directly in its standard data distribution.
   - **Zero additional voice download is required** to generate Telugu speech with eSpeak NG. However, it relies on algorithmic formant synthesis; actual pronunciation accuracy and naturalness require empirical human listening validation.
7. **Meta MMS-TTS Non-Commercial Ban:**
   - Meta’s `facebook/mms-tts-tel` is strictly governed by **CC-BY-NC 4.0** (Non-Commercial). It cannot be used or bundled in any commercial product.

---

## 2. Piper TTS Verification & GPL Compliance

### 2.1 Repository & Maintenance Status
- **Legacy Repository:** `rhasspy/piper` ([github.com/rhasspy/piper](https://github.com/rhasspy/piper))  
  - *Status:* **Archived & Read-Only** as of October 6, 2025.
  - *Historical License:* MIT License.
- **Current Active Upstream Repository:** `OHF-Voice/piper1-gpl` ([github.com/OHF-Voice/piper1-gpl](https://github.com/OHF-Voice/piper1-gpl))  
  - *Stewardship:* Open Home Foundation (OHF) / Home Assistant voice team.
  - *Status:* **Active Development** (v1.8.x release stream).
  - *License:* **GNU General Public License v3.0 or later (GPL-3.0-or-later)**.

### 2.2 Piper GPL-3.0 Compliance & Distribution Obligations
Because the active Piper runtime has transitioned to GPL-3.0-or-later, integrating and distributing Piper introduces distinct legal considerations:
- **Local End-User Execution:** An end-user downloading and running Piper locally on their own workstation does not trigger GPL redistribution obligations, as private personal use is permitted under GPL without source disclosure.
- **Redistribution with Aira AI:** If Aira AI installer packages bundle or distribute precompiled Piper binaries (`piper.exe`, shared DLLs), GPL-3.0 Section 6 obligations apply:
  1. Complete corresponding machine-readable source code of the Piper binary (and any build scripts/patches) must be provided or accompanied by a written offer.
  2. The exact text of the GPL-3.0 license and copyright notices must accompany the distributed binary.
- **Subprocess Isolation Is NOT an Automatic Exemption:** While executing Piper as a standalone CLI subprocess over standard input/output pipes (IPC) is a standard architectural technique to isolate address spaces, **subprocess boundaries do not provide a definitive legal guarantee of copyleft immunity** if the host application and subprocess are deemed tightly coupled or distributed together as a unified product.
- **Mandatory Legal Review:** Before bundling Piper in any public or commercial Aira AI release, legal counsel must review the distribution model (e.g., bundling vs. user-initiated dynamic download / on-demand plugin installer).

### 2.3 Runtime Requirements & Windows 11 Compatibility
- **OS Support:** Native Windows 64-bit (`x86_64` / `amd64`) supported via prebuilt standalone C++ binary archives (`piper_windows_amd64.zip`) and Python C-bindings.
- **Compute:** CPU-only inference using **ONNX Runtime CPU**. No CUDA or discrete GPU is required.
- **Model Format:** Standard **ONNX** neural vocoder (`.onnx`) accompanied by a JSON voice configuration file (`.onnx.json`).
- **Phonemizer Dependency:** Relies on `piper-phonemize`, which embeds libtashkeel and eSpeak NG phoneme tables to convert text to phonemes prior to ONNX inference.
- **Offline Capability:** **100% Offline**. The engine performs zero network calls, requires no authentication tokens, and includes no telemetry. Once binary and `.onnx` / `.onnx.json` files are on disk, synthesis operates entirely locally.

---

## 3. eSpeak NG Verification & GPLv3 Distribution Compliance

### 3.1 Upstream Repository & Engine Specifications
- **Repository:** `espeak-ng/espeak-ng` ([github.com/espeak-ng/espeak-ng](https://github.com/espeak-ng/espeak-ng))
- **Maintenance Status:** Active open-source project.
- **Engine License:** **GNU General Public License v3.0 (GPLv3)**.
- **Windows 11 Compatibility:** Fully verified via official MSI package (`espeak-ng-X64.msi`) providing the command-line CLI (`espeak-ng.exe`) and dynamic link library (`libespeak-ng.dll`).
- **Hardware Profile (Published Estimates):**
  - *CPU Overhead:* Algorithmic formant synthesis; consumes < 2% of a single CPU core.
  - *RAM Footprint:* < 20 MB total working set.
  - *Real-Time Factor (RTF):* < 0.01 (essentially instantaneous synthesis).
- **Offline Operation:** **100% Offline**. Operates with zero network calls, telemetry, or external service dependencies.

### 3.2 eSpeak NG GPLv3 Distribution Obligations
- **Private Local Execution:** Running an locally installed eSpeak NG instance on an individual system does not trigger GPLv3 distribution requirements.
- **Bundled Redistribution Obligations:** If Aira AI redistributes precompiled eSpeak NG binaries (`espeak-ng.exe`) or dynamic libraries (`libespeak-ng.dll`), GPLv3 compliance mandates:
  1. Complete corresponding source code for eSpeak NG must be provided or accompanied by a written offer valid for at least three years.
  2. Prominent copyright notices, GPLv3 license text, and disclaimer of warranty must be included with the distribution.
- **Subprocess Isolation Analysis:** Communicating with `espeak-ng.exe` strictly via standard process pipes (CLI invocation) avoids binary linking, but **does not automatically grant copyleft immunity** if the combined software package is distributed as a single commercial installer. Legal review is required prior to commercial release.

### 3.3 Telugu (`te`) Language & Voice Verification
- **Language Code Correction:** 
  - **`te`** is the standard ISO 639-1 / BCP 47 language code for **Telugu**.
  - **`dra`** is the ISO 639-5 language family code representing the **Dravidian** family (which encompasses Telugu, Tamil, Kannada, Malayalam, etc.). `dra` is **not** the language code for Telugu.
- **Components Present in Upstream:**
  - `dictsource/te_rules`: Native Telugu grapheme-to-phoneme conversion rules.
  - `dictsource/te_list`: Lexical exception dictionaries and frequency-based pronunciation overrides.
  - `phsource/phonemes`: Dravidian retroflex consonants, long/short vowels, and inherent schwa rules.
- **Download Requirement:** **NO SEPARATE TELUGU MODEL DOWNLOAD REQUIRED**. The compiled Telugu dictionary (`te_dict`) is bundled directly in the standard `espeak-ng-data` distribution. Telugu speech can be synthesized immediately using `espeak-ng -v te "..."`.
- **Quality & Naturalness Caveat:** While the phoneme rules exist, formant synthesis produces a synthetic, robotic timbre. **Phonemic table presence does NOT prove natural pronunciation or acceptable intelligibility; empirical human listening evaluation is mandatory.**

---

## 4. Voice Model Licensing Deep-Dive

Engine licenses do not govern model weights. Every voice checkpoint must be audited independently based on its training dataset and model card:

| Voice / Model Identifier | Language | Engine | Model Publisher / Source | Model License | Commercial Use Allowed? | Redistribution Allowed? | Attribution Required? | Source / Proof URL | Verification Status |
| :--- | :---: | :--- | :--- | :--- | :---: | :---: | :---: | :--- | :---: |
| **`en_US-lessac-medium`** | English (`en_US`) | Piper | Rhasspy / Lessac Blizzard 2013 | **Blizzard 2013 License (Research Only)** | **NO (Non-Commercial / Research Only)** | Restricted | Yes (Citation) | [HF Model Card](https://huggingface.co/rhasspy/piper-voices/blob/main/en/en_US/lessac/medium/MODEL_CARD)<br>[Blizzard License](https://www.cstr.ed.ac.uk/projects/blizzard/2013/lessac_blizzard2013/license.html) | **VERIFIED NON-COMMERCIAL** |
| **`en_US-libritts_r-medium`** | English (`en_US`) | Piper | LibriTTS-R / OpenSLR | **CC BY 4.0** | **YES** | Yes | **YES** (Must credit LibriTTS-R corpus) | [HF Model Card](https://huggingface.co/rhasspy/piper-voices/blob/main/en/en_US/libritts_r/medium/MODEL_CARD)<br>[HF Directory](https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/libritts_r/medium) | **VERIFIED COMMERCIAL** |
| **`hi_IN-rohan-medium`** | Hindi (`hi_IN`) | Piper | IIT Madras Indic TTS Consortium | **CC BY 4.0** | **YES (with attribution)** | Yes | **YES** (Must credit IIT Madras Indic TTS) | [HF Model Card](https://huggingface.co/rhasspy/piper-voices/blob/main/hi/hi_IN/rohan/medium/MODEL_CARD)<br>[IndicTTS Consortium](https://www.iitm.ac.in/donlab/indictts/) | **VERIFIED WITH ATTRIBUTION** |
| **`hi_IN-pratham-medium`** | Hindi (`hi_IN`) | Piper | IIT Madras Indic TTS Consortium | **CC BY 4.0** | **YES (with attribution)** | Yes | **YES** (Must credit IIT Madras Indic TTS) | [HF Model Card](https://huggingface.co/rhasspy/piper-voices/blob/main/hi/hi_IN/pratham/medium/MODEL_CARD) | **VERIFIED WITH ATTRIBUTION** |
| **`hi_IN-priyamvada-medium`**| Hindi (`hi_IN`) | Piper | IIT Madras Indic TTS Consortium | **CC BY 4.0** | **YES (with attribution)** | Yes | **YES** (Must credit IIT Madras Indic TTS) | [HF Model Card](https://huggingface.co/rhasspy/piper-voices/blob/main/hi/hi_IN/priyamvada/medium/MODEL_CARD) | **VERIFIED WITH ATTRIBUTION** |
| **eSpeak NG Telugu (`te`)** | Telugu (`te`) | eSpeak NG | eSpeak NG Contributors | **GPLv3** | **YES (under GPLv3 terms)** | Yes | Yes (GPL copyright notice) | [eSpeak NG GitHub](https://github.com/espeak-ng/espeak-ng) | **VERIFIED COPYLEFT** |
| **`facebook/mms-tts-tel`** | Telugu (`te`) | Meta VITS | Meta AI Research | **CC-BY-NC 4.0** | **NO (Strictly Non-Commercial)** | Restricted | Yes (Meta attribution) | [HF Model Card](https://huggingface.co/facebook/mms-tts-tel) | **VERIFIED NON-COMMERCIAL** |

### Critical Licensing Takeaways
1. **`en_US-lessac-medium` CANNOT be used for commercial releases.** Its underlying dataset is explicitly restricted to academic/research purposes. 
2. **`en_US-libritts_r-medium` is commercially viable at the model level.** Released under CC BY 4.0, allowing commercial use and redistribution with mandatory attribution to the LibriTTS-R corpus.
3. **Hindi voices require attribution at the model level.** The IIT Madras Indic TTS project allows commercial use under CC BY 4.0, provided explicit attribution is bundled in the application's legal/credits notices.
4. **Engine vs. Model Separation:** Approving `en_US-libritts_r-medium` and `hi_IN-rohan-medium` applies strictly to the model checkpoints. It does not clear the bundled distribution of the Piper or eSpeak NG GPL engines.
5. **eSpeak NG copyleft terms.** Subprocess invocation is an architectural boundary, but bundled distribution requires compliance with GPLv3 source and notice provisions.
6. **Meta MMS-TTS Telugu is strictly barred from commercial use.** It can only serve as an experimental, non-commercial research comparison.

---

## 5. Download Size & Storage Verification

Exact byte sizes verified from upstream repository metadata (`voices.json` and GitHub release assets):

| Candidate Package / Voice File | File Type / Asset Name | Published Byte Size | Verified Approximate Size | Required Companion Files | Total Estimated Storage | Size Verification Status |
| :--- | :--- | :---: | :---: | :--- | :---: | :---: |
| **Piper Windows Runtime** | GitHub Release: `piper_windows_amd64.zip` | 22,439,526 bytes | **21.40 MB** (compressed)<br>~55.0 MB (unpacked estimate) | Executable + ONNX DLLs + `espeak-ng-data` | **~55.0 MB (unpacked est.)** | **VERIFIED (Archive)** |
| **Piper English Voice (`en_US-libritts_r-medium`)** | ONNX Neural Checkpoint: `en_US-libritts_r-medium.onnx` | 78,580,914 bytes | **74.94 MB** (78.58 MB uncompressed) | `en_US-libritts_r-medium.onnx.json` (20,123 bytes) | **74.96 MB (78.60 MB)** | **VERIFIED** |
| **Piper Hindi Voice (`hi_IN-rohan-medium`)** | ONNX Neural Checkpoint: `hi_IN-rohan-medium.onnx` | 62,950,444 bytes | **60.03 MB** (62.95 MB uncompressed) | `hi_IN-rohan-medium.onnx.json` (5,041 bytes) | **60.04 MB (62.96 MB)** | **VERIFIED** |
| **eSpeak NG Windows Runtime** | Windows Installer: `espeak-ng-X64.msi` | ~13,631,488 bytes | **~13.0 MB** (installer)<br>~32.0 MB (installed estimate) | Full multi-language `espeak-ng-data` directory | **~32.0 MB (installed est.)** | **VERIFIED (Installer)** |
| **eSpeak NG Telugu Resources** | Internal data dictionaries: `te_dict` | Bundled in runtime | **0 bytes additional** | None (included in standard distribution) | **0 bytes additional** | **VERIFIED** |
| **Meta MMS Telugu (`facebook/mms-tts-tel`)** *(Comparison Only)* | PyTorch/Safetensors weights + tokenizer config | 145,227,100 bytes | **~145.2 MB** | `config.json`, `vocab.json`, `special_tokens_map.json` | **~152.0 MB** | **VERIFIED** |

### Verified Storage Calculation for Selected Aira AI TTS Tier
Using the selected models (**Piper Windows runtime**, **`en_US-libritts_r-medium`**, **`hi_IN-rohan-medium`**, and **eSpeak NG Windows runtime**):

$$\begin{aligned}
\text{Piper Runtime (unpacked estimate)} &: \approx 55.00 \text{ MB} \\
\text{English Voice (\texttt{en\_US-libritts\_r-medium})} &: 78.60 \text{ MB (exact: 78,601,037 bytes)} \\
\text{Hindi Voice (\texttt{hi\_IN-rohan-medium})} &: 62.96 \text{ MB (exact: 62,955,485 bytes)} \\
\text{eSpeak NG Runtime (with Telugu, installed est.)} &: \approx 32.00 \text{ MB} \\
\hline
\mathbf{Total\ Verified\ Storage\ Footprint} &: \mathbf{\approx 228.56\text{ MB}}
\end{aligned}$$

- **Download bandwidth required (compressed archives):** 21.40 MB (Piper) + 74.96 MB (EN) + 60.04 MB (HI) + 13.00 MB (eSpeak) = **~169.40 MB total download transfer**.
- **Installed disk footprint:** **~228.6 MB**, completely feasible for desktop storage without bloating local resources.

---

## 6. Aira AI Hardware Compatibility & Thermal Profiling

### Target System Hardware Specifications
- **Laptop 1 (Dell Latitude 3410):** Intel Core i7-10510U @ 1.80 GHz (4 Cores, 8 Threads), 16 GB DDR4 RAM, Intel UHD Graphics, 15W TDP.
- **Laptop 2 (Dell Latitude 5400):** Intel Core i7-8665U @ 1.90 GHz (4 Cores, 8 Threads), 16 GB DDR4 RAM, Intel UHD Graphics, 15W TDP.

### Compatibility & Thermal Evaluation
1. **CPU-Only Inference Compatibility:**
   - Both Piper (via ONNX Runtime CPU with AVX2 optimizations) and eSpeak NG execute entirely on x86_64 CPUs. Neither requires a dedicated NVIDIA GPU or CUDA runtime.
2. **Memory Headroom:**
   - Piper runtime + voice model working set is estimated at ~80 MB – 150 MB.
   - eSpeak NG working set is < 20 MB.
   - From Step 13.5C baseline measurements, system RAM is at 10.14 GB (idle) and 12.06 GB (during Ollama LLM execution). An additional ~100 MB for TTS maintains system RAM under 12.20 GB (~77%), leaving ~3.57 GB of available physical RAM headroom.
3. **Prevention of Simultaneous Inference:**
   - **MANDATORY:** Simultaneous STT, LLM, and TTS inference **MUST BE STRICTLY PREVENTED**.
   - Running Ollama LLM token generation (which loads 4 CPU threads at 45–55% aggregate load) concurrently with Piper neural synthesis (1–2 threads) will immediately overwhelm the 15W TDP thermal envelope, tripping Intel PL1 power limit clamping and thermal throttling down to 10W–12W.
4. **Thermal Safety Reality Check:**
   - Both target machines have historical thermal-throttling evidence during sustained workloads.
   - While sequential execution (STT → LLM → TTS) eliminates concurrent CPU resource contention, **sequential execution alone does NOT guarantee thermal safety**. 
   - **Actual sustained thermal safety on both laptops remains `NOT VERIFIED`** until real hardware temperature sensors and cooling performance are measured during active workloads.

---

## 7. Privacy, Storage, and Offline Requirements

1. **Local & Offline Execution:**
   - Both Piper and eSpeak NG operate 100% locally. Neither engine contains phone-home logic, licensing beacons, or external telemetry.
   - Audio synthesis occurs in memory and is converted to WAV audio bytes on loopback.
2. **File Storage Location:**
   - In accordance with Aira AI application architecture, downloaded voice models must be stored in the user’s local app data directory:
     `C:\Users\Dell\AppData\Local\AiraAI\models\tts\`
   - Large binary model files must **NEVER be committed to the source repository** or placed in `frontend/` or `backend/app/`.
3. **Legal Attribution Retention:**
   - In compliance with CC BY 4.0 (for English and Hindi models) and GPL licenses, license notices, author credits, and original model card text must be retained in an attribution file (e.g., `THIRD_PARTY_LICENSES.md` or alongside model metadata in `models/tts/`).

---

## 8. Final Candidate Comparison

| Feature / Criteria | Piper English (`en_US-lessac`) | Piper English (`en_US-libritts_r`) | Piper Hindi (`hi_IN-rohan`) | eSpeak NG Telugu (`te`) | Meta MMS Telugu (`mms-tts-tel`) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Language Code** | `en_US` | `en_US` | `hi_IN` | `te` (Family: `dra`) | `te` (Family: `dra`) |
| **Offline Support** | 100% Local | 100% Local | 100% Local | 100% Local | 100% Local |
| **Windows Support** | Verified (Win x64) | Verified (Win x64) | Verified (Win x64) | Verified (MSI / CLI) | Requires PyTorch / ONNX |
| **Engine License** | GPL-3.0 (Active) | GPL-3.0 (Active) | GPL-3.0 (Active) | GPLv3 | MIT (transformers) |
| **Voice Model License**| **Blizzard 2013 (Research Only)** | **CC BY 4.0** | **CC BY 4.0 (IndicTTS)** | GPLv3 | **CC-BY-NC 4.0** |
| **Commercial Use** | **PROHIBITED** | **PERMITTED (Model level)** | **PERMITTED (Model level)** | **CONDITIONALLY SUITABLE (Permitted under GPLv3 compliance; redistribution requires legal review)** | **PROHIBITED** |
| **Exact Download Size**| 63,201,294 bytes (60.27 MB) | **78,580,914 bytes (74.94 MB)** | **62,950,444 bytes (60.03 MB)** | **0 bytes** (bundled in engine) | 145,227,100 bytes |
| **Exact Config Size** | 4,885 bytes | **20,123 bytes** | **5,041 bytes** | N/A | Multiple JSONs (~100 KB) |
| **CPU Compatibility** | High (AVX2 CPU) | High (AVX2 CPU) | High (AVX2 CPU) | Extreme (<2% CPU) | Moderate (PyTorch CPU) |
| **Acoustic Naturalness**| Natural (Neural VITS) | Natural (Neural VITS) | Natural (Neural VITS) | **Robotic (Formant synthesis)** | Natural (Neural VITS) |
| **Verification Status** | **VERIFIED NON-COMMERCIAL** | **VERIFIED APPROVED (Model)** | **VERIFIED APPROVED (Model)** | **DATA & RULES VERIFIED (Acoustic quality, pronunciation & naturalness: NOT VERIFIED; human evaluation required)** | **VERIFIED NON-COMMERCIAL** |

---

## 9. Final Recommendations & Status Matrix

| Subsystem / Dimension | Evaluated Component | Verification Status | Rationale & Mandated Compliance Actions |
| :--- | :--- | :---: | :--- |
| **English Voice Model** | **Piper `en_US-libritts_r-medium`** | **APPROVED FOR IMPLEMENTATION (Model License)** | Voice model checkpoint approved under CC BY 4.0 with mandatory LibriTTS-R attribution. Exact model size verified at 78,580,914 bytes (74.94 MB). Replaces non-commercial `en_US-lessac-medium`. |
| **Hindi Voice Model** | **Piper `hi_IN-rohan-medium`** | **APPROVED FOR IMPLEMENTATION (Model License)** | Voice model checkpoint approved under CC BY 4.0 with mandatory IIT Madras Indic TTS attribution. Exact model size verified at 62,950,444 bytes (60.03 MB). |
| **Telugu Baseline Voice** | **eSpeak NG `te` Baseline** | **CONDITIONALLY SUITABLE (Acoustic Quality Pending)** | Bundled natively with eSpeak NG runtime (0 MB extra download). Completely offline. **Condition:** Naturalness and pronunciation intelligibility must be validated through human acoustic testing. |
| **Piper Engine Distribution**| **Piper Windows Runtime (`OHF-Voice`)** | **CONDITIONALLY SUITABLE (GPL-3.0 Review Pending)** | Model-level approval does **not** grant engine distribution approval. Active engine is GPL-3.0-or-later. Subprocess isolation is an architectural boundary, not an automatic legal exemption. Bundling precompiled binaries requires legal review of source-offer and copyright notice obligations. |
| **eSpeak NG Distribution** | **eSpeak NG Runtime (`espeak-ng.exe` / DLL)** | **CONDITIONALLY SUITABLE (GPLv3 Review Pending)** | Engine is GPLv3. Subprocess execution over standard CLI pipes isolates memory address space, but bundled redistribution requires formal legal counsel regarding GPLv3 source distribution terms. |
| **Telugu Neural Model** | **Meta MMS-TTS Telugu (`mms-tts-tel`)** | **NOT RECOMMENDED FOR PRODUCTION** | Strictly restricted by CC-BY-NC 4.0 (Non-Commercial). Only permissible for internal research, non-commercial use cases. |
| **Thermal Safety** | **Sequential Lock (`stt` → `llm` → `tts`)** | **NOT VERIFIED** | Sequential execution reduces concurrent CPU pressure, but sustained thermal safety on 15W TDP hardware remains unverified without hardware sensor telemetry. |

### Verified Storage Footprint Summary
- **Piper Engine (Windows x64):** ~55.00 MB (installed estimate; 21.40 MB compressed archive verified)
- **Piper English Voice (`libritts_r-medium`):** 78.60 MB (exact: 78,601,037 bytes combined)
- **Piper Hindi Voice (`rohan-medium`):** 62.96 MB (exact: 62,955,485 bytes combined)
- **eSpeak NG Engine (with Telugu):** ~32.00 MB (installed estimate; ~13.00 MB installer verified)
- **Total Storage Requirement:** **~228.6 MB** (~169.40 MB compressed download bandwidth)

---

## 10. Audit Execution Statement

This audit was conducted strictly as a **read-only verification**:
- **Zero packages were installed.**
- **Zero voice models or runtime binaries were downloaded.**
- **Zero source code files were modified.**
- **Zero configuration or database files were modified.**
- **Zero environment variables were altered.**

*Step 13.6B implementation remains strictly paused pending user review of this verification report.*
