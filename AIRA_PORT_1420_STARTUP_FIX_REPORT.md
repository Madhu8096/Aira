# AIRA AI — PORT 1420 STARTUP DIAGNOSTIC & VERIFICATION REPORT

**Project:** Aira AI (`C:\Users\Dell\OneDrive\Desktop\AiraAI`)  
**Branch:** `feature/sprint-dashboard-wakeword`

---

## 1. Root Cause

Port `1420` was **not** blocked by an unrelated app or dead zombie server. It was already bound by a **healthy, live Aira AI Vite development server** (`PID 9400`) belonging to the active Tauri desktop + Python sidecar instance launched as background daemon `task-8111` during the preceding verification step. Running a second `npx tauri dev` while `task-8111` remained active attempted to bind `http://localhost:1420/` (`strictPort: true` in Tauri `beforeDevCommand`), triggering:

```text
Error: Port 1420 is already in use
The "beforeDevCommand" terminated with a non-zero status code.
```

---

## 2. Process and PID Details

Observed via host inspection (`Get-NetTCPConnection -LocalPort 1420 -State Listen` and `Win32_Process`):

| Component | PID | Parent PID | Binary / Command | Binding / Status |
| :--- | :--- | :--- | :--- | :--- |
| **Port 1420 Listener (Vite)** | `9400` | `1268` | `node.exe` (`frontend\node_modules\.bin\..\vite\bin\vite.js`) | `::1:1420` `Listen` (HTTP `200`) |
| **Vite Shell Wrapper / Esbuild** | `1268` / `20604` | `20776` / `9400` | `cmd.exe /d /s /c vite`, `esbuild.exe --service=0.25.12` | Active |
| **Tauri Desktop Binary** | `23840` | `23404` | `target\debug\aira-ai.exe` | Active |
| **WebView2 UI / Audio Subprocesses** | `8176`, `6604`, `13908`, `22748` | `23840` / `8176` | `msedgewebview2.exe` (`--webview-exe-name=aira-ai.exe`, renderer + `audio.mojom.AudioService`) | Active |
| **Python FastAPI Sidecar** | `13956` (`venv`) -> `28528` | `23840` -> `13956` | `.venv\Scripts\python.exe backend\app\sidecar.py` | Loopback port `54530` (HTTP `200`) |
| **Tauri Dev / Root Daemon** | `10044` -> `25940` -> `23208` -> `19760` -> `25604` | `2060` (`agy.exe`) | `powershell.exe` -> `vcvars64.bat` -> `npx tauri dev` (`task-8111`) | Running (`isDaemon: true`) |
| **Unrelated User Terminals** | `22436`, `10088` | `7792`, `8004` | `WindowsTerminal.exe`, `git-bash.exe` | Untouched |

*(Zero stale or crashed Aira processes and zero unrelated applications using port `1420` were found.)*

---

## 3. Actions Performed

1. Inspected background task list (`manage_task list`) and verified `task-8111` (`npx tauri dev`) is actively running and healthy (`total_enqueued=14952`, `dropped_frames=0`, `ipc_errors=0`, `backend_state=idle_listening`).
2. Inspected Windows TCP listener on port `1420` and process tree (`Get-NetTCPConnection`, `Get-CimInstance Win32_Process`), confirming `PID 9400` (`AiraAI` Vite) owns `1420` alongside `PID 23840` (`aira-ai.exe`) and `PID 13956`/`28528` (`sidecar.py`).
3. Preserved the running healthy Aira AI instance without killing it or any unrelated processes (per Strict Instruction 6: *"If an existing Aira AI instance is healthy, report that it is already running and explain whether another launch is necessary"*).
4. Verified live endpoints on the running instance:
   - `http://localhost:1420/` -> `HTTP 200`
   - `http://127.0.0.1:54530/health` -> `HTTP 200` (`{"application":"Aira AI","status":"healthy","version":"0.1.0"}`)
   - `http://127.0.0.1:11434/api/tags` -> `HTTP 200` (`qwen2.5:3b`)
   - `Wake-word` -> Active `idle_listening` with `REAL_MODEL`, `threshold=0.50`, `25–26` frames per `2s` window, `0` IPC errors, `0` dropped frames (`task-8111.log`).
5. Verified Git status (`git diff --name-only`) to confirm zero unrelated modifications and all existing changes preserved.

---

## 4. Files Changed

- **None** (zero source, configuration, port, model, or dependency files modified; only this report `AIRA_PORT_1420_STARTUP_FIX_REPORT.md` was created).

---

## 5. Startup Verification Results

| Check | Expected result | Observed result |
| :--- | :--- | :--- |
| **Port 1420 ownership** | Identified | `PASS` — Owned by Aira AI Vite `node.exe` (`PID 9400`) under `task-8111` (`::1:1420 Listen`) |
| **Existing Aira process** | Identified | `PASS` — Healthy Aira instance running: `aira-ai.exe` (`PID 23840`), `msedgewebview2.exe` (`PID 8176`), `sidecar.py` (`PID 13956` / `28528`) |
| **Stale process cleanup** | Safe, if required | `NOT REQUIRED` — Existing Aira process tree is active and healthy (per Rule 6, no processes terminated) |
| **Port 1420 availability** | Verified | `IN USE BY EXISTING HEALTHY AIRA INSTANCE` — Port `1420` is bound by active Aira Vite (`PID 9400`), so a second concurrent `npx tauri dev` is unnecessary and will fail with port-in-use unless `task-8111` (`PID 10044`) is stopped first |
| **Vite startup** | PASS | `PASS` — `http://localhost:1420/` responded `HTTP 200` (`VITE v6.4.6` ready in `1158 ms`) |
| **Tauri desktop startup** | PASS | `PASS` — `target\debug\aira-ai.exe` (`PID 23840`) + WebView2 (`PID 8176/6604/13908`) running cleanly |
| **Python sidecar startup** | PASS | `PASS` — `backend\app\sidecar.py` bootstrapped on `127.0.0.1:54530` |
| **Backend health endpoint** | HTTP 200 | `PASS` — `GET http://127.0.0.1:54530/health` returned `HTTP 200` (`{"application":"Aira AI","status":"healthy","version":"0.1.0"}`) |
| **Ollama connectivity** | Verified | `PASS` — `GET http://127.0.0.1:11434/api/tags` returned `HTTP 200` with `qwen2.5:3b` |
| **Wake-word initialization** | Verified | `PASS` — `hey_aira.onnx` (`ef8b1db...`) loaded (`REAL_MODEL`), `state=idle_listening`, `dropped_frames=0`, `ipc_errors=0`, `25–26` frames per `2s` (`total_enqueued=14952`+) |

---

## 6. Remaining Issues & Guidance

- **Another `npx tauri dev` launch is NOT necessary right now:** Because Aira AI is already running and healthy on port `1420` (`aira-ai.exe` `PID 23840` + WebView2 + sidecar on `54530`), simply use the open **Aira AI** desktop window directly.
- **If you want to launch `npx tauri dev` interactively in your own terminal instead** (for example, to watch terminal logs live in Windows Terminal/Git Bash):
  1. Safely stop only this existing Aira dev tree first:
     ```powershell
     taskkill /T /F /PID 10044
     ```
     (Or ask me to stop background task `task-8111`.)
  2. Confirm port `1420` is free (`Get-NetTCPConnection -LocalPort 1420 -State Listen` returns nothing).
  3. Launch from a VS Build Tools-enabled shell (`vcvars64.bat`):
     ```powershell
     cd C:\Users\Dell\OneDrive\Desktop\AiraAI\frontend
     npx tauri dev
     ```
