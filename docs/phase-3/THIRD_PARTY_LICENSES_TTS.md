# Aira AI — Third-Party TTS Licenses and Model Attribution

This document records the exact licensing terms, origins, copyrights, attribution requirements, and distribution compliance notices for the third-party Text-to-Speech (TTS) engines and voice models utilized by the Aira AI Windows desktop application.

---

## 1. Summary Matrix

| Component | Role | Upstream Project / Creator | License | Commercial Use | Distribution Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Piper TTS Engine** | Neural synthesis binary (`piper.exe`) | Michael Hansen / RHVoice Foundation / Home Assistant | GPL-3.0-or-later | Permitted under GPL-3.0 | Conditionally suitable; runtime redistribution requires formal legal review |
| **eSpeak NG Engine** | Formant / rule-based binary (`espeak-ng.exe`) | Jonathan Duddington / eSpeak NG Community | GPL-3.0-or-later | Permitted under GPL-3.0 | Conditionally suitable; runtime redistribution requires formal legal review |
| **LibriTTS-R English Voice** | English Piper ONNX voice (`en_US-libritts_r-medium`) | Koizumi et al. / LibriTTS-R / Piper Voices | CC BY 4.0 | Permitted with attribution | Verified approved for local execution & redistribution with attribution |
| **IIT Madras Hindi Voice** | Hindi Piper ONNX voice (`hi_IN-rohan-medium`) | Speech & Music Info Processing Lab, IIT Madras / Piper Voices | CC BY 4.0 | Permitted with attribution | Verified approved for local execution & redistribution with attribution |
| **Telugu eSpeak NG Voice** | Telugu phonetic voice data (`-v te`) | eSpeak NG Community / Dravidian language rules | GPL-3.0-or-later | Permitted under GPL-3.0 | Bundled with eSpeak NG; subject to GPL-3.0 obligations |

---

## 2. Piper TTS Engine

- **Component Name:** Piper TTS Standalone Windows Runtime (`piper.exe`, `piper_phonemize.dll`, `onnxruntime.dll`, `espeak-ng.dll`)
- **Upstream Repository:** `https://github.com/rhasspy/piper`
- **Authors & Contributors:** Michael Hansen (@synesthesiam), RHVoice Foundation, Home Assistant contributors.
- **License:** GNU General Public License v3.0 or later (GPL-3.0-or-later).
- **Installed Version:** Piper 1.2.0 (Windows x86_64, release `2023.11.14-2`).
- **Archive SHA256:** `f3c58906402b24f3a96d92145f58acba6d86c9b5db896d207f78dc80811efcea`
- **Execution Architecture in Aira AI:**
  - Invoked strictly as an isolated OS subprocess via standard pipes (`stdin` for text, `stdout` for raw PCM audio).
  - No Python C-extensions or Rust dynamic linking against Piper shared libraries.
- **Distribution Notice & Legal Advisory:**
  - Subprocess boundary execution alone does not automatically exempt an application from copyleft obligations if distributed or bundled as a single packaged installer.
  - While private local execution does not trigger copyleft requirements, any commercial bundling or installer distribution of Piper binaries requires formal legal review to confirm distributor obligations (including source code availability for Piper modifications and GPL license notice distribution).

---

## 3. eSpeak NG Engine

- **Component Name:** eSpeak NG Speech Synthesizer Standalone Runtime (`espeak-ng.exe`, `espeak-ng-data/`)
- **Upstream Repository:** `https://github.com/espeak-ng/espeak-ng`
- **Authors & Contributors:** Jonathan Duddington (original author), eSpeak NG community contributors.
- **License:** GNU General Public License v3.0 or later (GPL-3.0-or-later).
- **Installed Version:** eSpeak NG 1.52.0 (Windows x86_64 MSI package).
- **MSI SHA256:** `5368d9dab4e1371f35b2cdc4f4053e28060d450c3328038a783bdb9d2476e3bf`
- **Execution Architecture in Aira AI:**
  - Invoked strictly as an isolated child process using CLI flags (`--path <espeak_data> -v te --stdout`).
  - Raw WAV data streamed in memory directly via `stdout`.
- **Distribution Notice & Legal Advisory:**
  - Same GPLv3 terms apply as Piper: bundling or distributing eSpeak NG binaries with Aira AI requires legal review and full compliance with GPLv3 source distribution terms.

---

## 4. Voice Model Citations and Attribution

### 4.1 English Voice: LibriTTS-R Medium (`en_US-libritts_r-medium`)
- **Model Files:** `en_US-libritts_r-medium.onnx` (78,580,914 bytes) and `en_US-libritts_r-medium.onnx.json` (20,123 bytes).
- **ONNX SHA256:** `10bb85e071d616fcf4071f369f1799d0491492ab3c5d552ec19fb548fac13195`
- **License:** Creative Commons Attribution 4.0 International (CC BY 4.0).
- **Permitted Uses:** Sharing, adaptation, and commercial use with appropriate credit and license link.
- **Attribution Citation:**
  > "This application incorporates the LibriTTS-R English voice model trained by the Piper project based on the LibriTTS-R dataset (Koizumi et al., 2023), distributed under Creative Commons Attribution 4.0 International (CC BY 4.0)."
- **Upstream Source:** `https://huggingface.co/rhasspy/piper-voices/tree/v1.0.0/en/en_US/libritts_r/medium`

### 4.2 Hindi Voice: IIT Madras Rohan Medium (`hi_IN-rohan-medium`)
- **Model Files:** `hi_IN-rohan-medium.onnx` (63,221,984 bytes) and `hi_IN-rohan-medium.onnx.json` (6,357 bytes).
- **ONNX SHA256:** `e82106e40596a508ee0fabea75cdcd0386cb2a7df87a26e81aef9b08d79eb592`
- **License:** Creative Commons Attribution 4.0 International (CC BY 4.0).
- **Original Dataset / Training Source:** Speech and Music Info Processing Lab (SMIP), Indian Institute of Technology Madras (IIT Madras) Indic TTS dataset; converted and trained for Piper by Michael Hansen / Piper contributors.
- **Permitted Uses:** Commercial use permitted with explicit attribution to IIT Madras.
- **Attribution Citation:**
  > "This application incorporates the Hindi Rohan voice model trained for Piper TTS using the Indic TTS Hindi speech corpus developed by the Indian Institute of Technology Madras (IIT Madras), distributed under Creative Commons Attribution 4.0 International (CC BY 4.0)."
- **Upstream Source:** `https://huggingface.co/rhasspy/piper-voices/tree/v1.0.0/hi/hi_IN/rohan/medium`

### 4.3 Telugu Voice: eSpeak NG Baseline
- **Phoneme Data & Rules:** eSpeak NG `espeak-ng-data/lang/dra/te` (Dravidian Telugu rule set and dictionaries).
- **License:** GNU General Public License v3.0 or later (GPL-3.0-or-later).
- **Attribution Citation:**
  > "Telugu speech synthesis uses phonetic rule data from the eSpeak NG speech synthesizer project, licensed under GNU GPL v3.0."

---

## 5. Compliance Checklist for Application Packaging

When creating installation bundles or public releases of Aira AI:

- [x] All voice models originate from open datasets under CC BY 4.0 permitting redistribution with attribution.
- [x] Attribution statements are present in product documentation and third-party notices.
- [x] Subprocess communication via stdio enforces runtime isolation without dynamic linking.
- [!] **Legal Advisory Requirement:** Before commercial installer distribution of bundled Piper or eSpeak NG executables, obtain written legal counsel confirming the distribution mechanism complies with GPL-3.0-or-later obligations (including offering corresponding source code for the runtime components).
