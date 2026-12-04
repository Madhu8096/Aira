# AIRA AI — STEP 13.10.2
## REAL WINDOWS MICROPHONE VALIDATION REPORT

**Date:** December 1, 2026  
**Target Machine:** Dell Latitude 3410 (Windows)  
**Branch:** `feature/sprint-dashboard-wakeword`  
**Application Code Changes During Step 13.10.2:** None (`0` files modified)  
**Verdict:** **`PARTIAL`** *(Windows microphone hardware access, 44.1/48/96 kHz stereo capture, real ambient `hey_aira.onnx` false-trigger audit, and Tauri desktop build verified; interactive Tauri/Chrome WebView2 UI controls, spoken human `"Hey Aira"` utterance, and physical mic disconnect require an interactive human user on the desktop and remain **NOT TESTED / BLOCKED** in this unattended session).*

---

## 1. Environment & Hardware Telemetry Observed

1. **Windows Audio Capture Device (`winmm.dll` `waveInGetNumDevs` / `waveInGetDevCapsW`):**
   - Device Count: `1`
   - Device `0`: `'Microphone Array (Intel® Smart '` (Intel Smart Sound Technology Microphone Array), **`2` channels**, `dwFormats = 0x000fffff`
   - Tested capture formats (`waveInOpen`):
     - `44,100 Hz, 2ch, 16-bit`: **`rc = 0`** (supported)
     - `48,000 Hz, 2ch, 16-bit`: **`rc = 0`** (1.0 s capture = `192,000` bytes, `RMS = 112.64`)
     - `96,000 Hz, 2ch, 16-bit`: **`rc = 0`** (supported)
   - Additional `16,000 Hz, 1ch` probe (`1.0 s`): `32,000` bytes recorded, `RMS = 116.84`, `Peak = 434`, `15,113 / 16,000` non-zero samples.
2. **Real Ambient Room Audio -> `OpenWakeWordEngine` (`hey_aira.onnx`, SHA-256 `ef8b1db4...`):**
   - Captured **`4.0` seconds (`128,000` bytes, `50` consecutive `80 ms` frames)** of live ambient room audio in volatile memory via `Microphone Array (Intel® Smart Sound Technology)` (`RMS = 57.31`, `Peak = 566`).
   - Inference scores across all `50` real-mic frames: `min = 0.000000`, `mean = 0.000000`, `max = 0.000001`.
   - False triggers at `BALANCED` threshold (`0.50`): **`0 / 50`**.
3. **Tauri Desktop Binary & Chrome DevTools Launch Check:**
   - Updated debug binary built cleanly: `frontend/src-tauri/target/debug/aira-ai.exe` (`cargo build`).
   - Launched `aira-ai.exe` paired with `npm run dev` on `http://localhost:1420`: process started and stayed alive (`APP_ALIVE=True`), though automated GUI interaction/inspection inside WebView2 is not available headless.
   - Launched FastAPI (`127.0.0.1:8000`) + Vite (`127.0.0.1:1420`) and invoked the Chrome `browser` subagent: **blocked immediately** because Chrome remote debugging was not active (`ENOENT: DevToolsActivePort not found at C:\Users\Dell\AppData\Local\Google\Chrome\User Data\DevToolsActivePort`). Temporary servers were terminated cleanly afterward.
   - WMI/Registry probes (`Get-CimInstance Win32_SoundDevice`, `HKCU\...\ConsentStore\microphone`) failed inside the terminal sandbox (`CimException`).

---

## 2. Step-by-Step Test Results (Tests 1–12)

> **Audio Source Rule:** Real hardware tests below used actual Windows microphone input captured from `Microphone Array (Intel® Smart Sound Technology)`. No synthetic audio was substituted for any physical test. Tests requiring human speech or live GUI permission/device interactions could not be executed in an unattended session and are strictly marked `NOT TESTED`.

| # | Test Procedure | Status | Audio Source | Evidence / Measurements & Notes |
|---|---|---|---|---|
| **1** | Startup does NOT request mic permission | **NOT TESTED** *(Live UI)* | N/A | **Blocker:** Chrome DevTools (`DevToolsActivePort` missing) and WebView2 GUI unreachable for live DOM inspection. Code behavior verified only in mocked unit tests (`useWakeWordListener.test.ts`). |
| **2** | Enable wake-word listening manually | **NOT TESTED** *(Live UI)* | N/A | **Blocker:** Same live GUI/browser automation blocker (`DevToolsActivePort` missing). |
| **3** | Verify Windows mic permission & actual `AudioContext` `sampleRate` | **PARTIAL** | Real OS mic (`winmm.dll`) | **Windows OS Hardware:** Real mic `Microphone Array (Intel® Smart ` opened cleanly at `44100`, `48000` (`192,000` bytes/s, `RMS = 112.64`), and `96000` Hz stereo (`rc = 0`). **`AudioContext.sampleRate` inside WebView2/Chrome:** **NOT TESTED** due to browser/GUI blocker. |
| **4** | Speak `"Hey Aira"` naturally at normal distance | **NOT TESTED** | Real human voice required | **Blocker:** Unattended AI session cannot physically speak `"Hey Aira"`. Synthetic playback intentionally **not** used. Attempts: `0`; Detections: `N/A`; Latency: `N/A`. |
| **5** | Verify detection & trigger event | **NOT TESTED** *(Positive Speech)* / **PASS** *(Real Ambient Noise)* | Real ambient mic (`4.0 s`) | `50` consecutive real-room `80 ms` frames scored by `OpenWakeWordEngine` (`hey_aira.onnx`): `max score = 0.000001`, **`0` false triggers**. Positive trigger latency (`score >= 0.50`) on live speech **NOT TESTED**. |
| **6** | Verify existing PTT recording flow starts | **NOT TESTED** *(Live UI)* | N/A | Dependent on Test #4/#5 wake-word trigger in live GUI. |
| **7** | Verify recognized text presented for review & NOT auto-submitted | **NOT TESTED** *(Live UI)* | N/A | Dependent on Test #4–#6 live speech transcription in GUI. |
| **8** | Test mute and unmute | **NOT TESTED** *(Live UI)* | N/A | Requires live GUI click on `"Hey Aira"` / `"Muted"` header pill (`DevToolsActivePort` missing). |
| **9** | Test microphone permission denial | **NOT TESTED** *(Live UI)* | N/A | Requires interactive browser/WebView2 OS permission prompt denial. |
| **10** | Test unplugging/disabling microphone during listening | **NOT TESTED** | Hardware disconnect required | Requires physical mic unplug or interactive Windows Device Manager disable during active GUI stream. |
| **11** | Test TTS playback while wake-word listening is enabled | **NOT TESTED** *(Live UI)* | N/A | Requires live GUI playback & active Web Audio capture (`DevToolsActivePort` missing). |
| **12** | Close application & verify mic tracks and worker threads stop | **NOT TESTED** *(Interactive E2E)* | N/A | Headless `aira-ai.exe` spawn (`APP_ALIVE=True`) and exit test via OS process termination did not cover active mic-track teardown (`track.stop()` / `RunEvent::Exit` interactive close). |

---

## 3. Exact Blockers & Limitations

1. **Interactive Human Speech Required (Tests #4–#7):** Speaking `"Hey Aira"` at normal room distance requires a human user physically present in front of the Dell Latitude 3410. Using speakers or synthetic audio files violates Step 13.10.2 rules and was strictly avoided.
2. **Browser / WebView2 Remote Inspection Unavailable (Tests #1–#3, #8–#9, #11):**
   - Chrome DevTools failed to attach because Chrome was not launched with remote debugging (`C:\Users\Dell\AppData\Local\Google\Chrome\User Data\DevToolsActivePort` missing).
   - Tauri WebView2 has no automated headless driver in the current repository.
3. **Physical Hardware Disconnect (Test #10):** Unplugging or disabling the Intel Smart Sound Technology Microphone Array requires manual user action on Windows.
4. **Telemetry Scope:** Real-mic `OpenWakeWordEngine` scoring (`0.000000–0.000001` across 50 frames) captured real room audio via `winmm.dll` rather than through WebView2's `AudioWorklet` -> Rust IPC path, because the GUI audio graph could not be started unattended.

---

## 4. Recommended Interactive Runbook for User Sign-Off on Dell Latitude 3410

To complete Tests #1–#12 with human speech and WebView2 runtime confirmation:
1. Run `npm run tauri dev` inside `frontend/` (or launch `cargo tauri dev` / built desktop app) on Windows.
2. **Test #1:** Confirm the header shows `"Wake Word Off"` and no Windows microphone icon appears in the system tray on startup.
3. **Tests #2 & #3:** Click `"Wake Word Off"` -> enable wake-word detection -> Save -> accept the WebView2 microphone permission prompt; open WebView2 DevTools (`Ctrl+Shift+I`) Console/Network to observe `AudioContext.sampleRate` (`48000` Hz expected) and smooth `Hey Aira` indicator.
4. **Tests #4–#7:** Speak `"Hey Aira"` clearly 5–10 times from ~50 cm; log detections, misses, false triggers, PTT start, chime, and verify transcribed speech sits in the input box without auto-sending to Ollama.
5. **Tests #8–#12:** Toggle mute/unmute, test TTS Speak during active listening, test Device Manager mic disable/unplug, test a denied mic permission session, and verify mic privacy indicator clears immediately upon closing Aira AI.

---

## 5. Step 13.10.2 Final Verdict

**VERDICT: `PARTIAL` (Hardware capture path verified via Windows `winmm.dll`; Full end-to-end GUI & human voice validation BLOCKED pending interactive desktop session)**

- Real Dell Latitude 3410 microphone hardware (`Microphone Array (Intel® Smart Sound Technology)`) was verified openable at `44.1 / 48 / 96 kHz` stereo, and 4.0 s of live ambient room audio produced `0 / 50` false triggers (`max score 0.000001`) on `hey_aira.onnx`.
- All remaining interactive GUI, `AudioContext.sampleRate`, human spoken `"Hey Aira"` latency/recall, mute/TTS UI, permission-denial, and physical disconnect checks were **not** falsified or mocked and await an interactive user runbook execution before proceeding to Step 13.10.3.
