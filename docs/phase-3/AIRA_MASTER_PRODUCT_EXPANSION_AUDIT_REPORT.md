# AIRA AI — MASTER PRODUCT EXPANSION AUDIT REPORT
## Phase 1 Strict Read-Only Architecture Audit & Gap Analysis

**Project:** Aira AI (`C:\Users\Dell\OneDrive\Desktop\AiraAI`)  
**Git Branch:** `feature/sprint-dashboard-wakeword`  
**Audit Date:** 2026-12-02  
**Audit Mode:** STRICT READ-ONLY (No source code, config, dependencies, database, models, or UI components modified)  
**Target Hardware Baseline:** Dell Laptops — CPU-only 15W U-series (Intel i7-10510U / i7-8665U, 16 GB RAM, integrated graphics, Windows 10/11)

---

## 1. Executive Summary

Aira AI currently has a hardened local-first desktop shell (**Tauri 2 + React/TypeScript + Python FastAPI sidecar + SQLite + local Ollama `qwen2.5:3b` + Faster-Whisper STT + Piper/eSpeak-NG TTS + OpenWakeWord `hey_aira.onnx`**) with prior Phase 3 voice stabilization fixes implemented cleanly in the working tree.

However, transforming Aira AI from a **voice-transcribing chatbot** into a **true Hands-Free Conversational Voice Assistant (Capability A)** and a **Safe Windows Desktop Automation Agent (Capability B)** reveals two clear architectural realities:

1. **Capability A (Hands-Free Voice Assistant) is `PARTIALLY IMPLEMENTED`:**  
   Wake Word detection, spoken greeting (`"Hi Madhu! How can I help you?"`), single-microphone ownership handoff, AudioWorklet-to-MediaRecorder switch, and 1.7-second PTT silence auto-endpointing exist in code (`IMPLEMENTED BUT NOT LIVE-VERIFIED` against physical human speech on Windows hardware). **Critical missing link:** Voice transcription always stops inside [`ChatInput.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/components/ChatInput.tsx#L60-L65)'s `<textarea>` for manual Enter submission, and completed LLM SSE responses ([`App.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L466-L475)) never trigger automatic TTS playback or return cleanly into a hands-free conversational loop.

2. **Capability B (Windows Desktop Control Agent) is `NOT IMPLEMENTED` at runtime (Foundations Only):**  
   While structural foundations exist—notably SQLAlchemy ORM models [`ToolExecution`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/models/tool.py#L20) and [`Task`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/models/task.py#L20), Alembic schema migration support ([`test_migrations.py`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/tests/test_migrations.py#L28-L39)), Windows Credential Manager integration ([`SecretsService`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/services/secrets.py)), CPU inference serialization ([`InferenceCoordinator`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/services/inference_coordinator.py)), and `qwen2.5:3b`'s native Ollama `# Tools` template—there is **zero** action schema, tool-calling agent loop, Windows UI Automation (UIA) / app-launch driver, keyboard/mouse broker, browser controller, terminal executor, risk classifier, confirmation UI, or execution kill-switch.

3. **Hardware & Dependency Strategy:**  
   Built-in Windows 10/11 tools (`Get-StartApps`, .NET `UIAutomationClient`/`UIAutomationTypes`, `winget`, `powershell`, `code`, `git`) and Rust `windows-sys` (`0.61`, already in [`Cargo.toml`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src-tauri/Cargo.toml)) cover app discovery/launch, window switching, structured UIA inspection, and terminal workflows with **minimal or zero new external dependencies**. Browser automation should be carefully separated via an isolated browser automation profile (e.g., Playwright/CDP with Apache-2.0 licensing) so Aira **never reads user cookies, saved passwords, or personal Chrome/Edge profiles**.

> [!IMPORTANT]
> No dependencies were installed, no files outside this report were modified, and no automation tools or destructive probes were executed during this audit.

---

## 2. Current Codebase Capability Audit Matrix

Using the strict five-state classification rubric:
- **`IMPLEMENTED AND VERIFIED`**: Code exists and passed direct automated unit/integration tests or local runtime probes observed in this session/baseline.
- **`IMPLEMENTED BUT NOT LIVE-VERIFIED`**: Code exists and passed unit/integration tests, but end-to-end behavior on physical Dell Windows hardware / real human microphone speech has NOT yet been live-verified.
- **`PARTIALLY IMPLEMENTED`**: Core building blocks or UI surfaces exist, but required transitions, backend services, or runtime wiring are missing.
- **`NOT IMPLEMENTED`**: No runtime implementation exists in frontend, backend, or Tauri shell.
- **`BLOCKED`**: Cannot proceed until an external constraint or missing dependency is resolved.

| Domain / Capability | Classification | Observed Evidence & Gap Summary |
| :--- | :--- | :--- |
| **1. Core Architecture & IPC Security** | **`IMPLEMENTED AND VERIFIED`** | Tauri 2 + React 19 + Python FastAPI sidecar (`uvicorn`) + SQLite WAL + `SidecarSecurityMiddleware` (`X-Aira-Auth-Token`, loopback Host validation) + Win32 parent-PID verification. Cargo check/15 tests, Pytest (90 tests), Vitest (69 tests), Vite build verified prior to audit. |
| **2. Local LLM & Aira Identity Prompt** | **`IMPLEMENTED AND VERIFIED`** | [`OllamaProvider`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/services/ollama.py#L27) (`qwen2.5:3b` at `127.0.0.1:11434`) enforces [`AIRA_SYSTEM_PROMPT`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/services/ollama.py#L19-L24) at `messages[0]`, strips history system prompts, and streams SSE (`start`/`delta`/`complete`/`error`). Verified via `test_api_chat_stream.py` and live `/api/show` (`family: qwen2`, `3.1B`, `Q4_K_M`, native `# Tools` template `True`). |
| **3. Wake-Word Engine (`hey_aira.onnx`)** | **`IMPLEMENTED BUT NOT LIVE-VERIFIED`** | [`wake_word.py`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/services/wake_word.py) loads `hey_aira.onnx` (SHA-256 `ef8b1db4...`), serializes frames via `threading.RLock()`, uses 2.5s cooldown debounce; [`ipc.rs`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src-tauri/src/ipc.rs) uses 2500ms keep-alive timeout + `core:default` ACL (`capabilities/default.json`). Automated checks pass; **real human spoken "Hey Aira" live validation is still unverified**. |
| **4. Greeting -> Single-Mic Handoff -> PTT** | **`IMPLEMENTED BUT NOT LIVE-VERIFIED`** | [`App.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx) triggers `audioPlayer.playAndWait("Hi Madhu! How can I help you?")`, pauses AudioWorklet (`paused` + `aira-ptt-recording-start`), starts MediaRecorder PTT with 1700ms silence auto-endpointing in `useVoiceRecorder.ts`. Real physical mic timing/echo behavior is **unverified**. |
| **5. Local STT (Faster-Whisper) & TTS (Piper/eSpeak-NG)** | **`IMPLEMENTED AND VERIFIED`** | Faster-Whisper (`1.2.1`, `ctranslate2 4.9.1`) and `HybridTTSService` ([`tts.py`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/services/tts.py)) run serialized under [`InferenceCoordinator`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/services/inference_coordinator.py). `normalize_text_for_speech` cleans markdown/URLs/code blocks cleanly for speech. |
| **6. Hands-Free Auto-Submit + Auto-TTS + Multi-Turn Loop** | **`PARTIALLY IMPLEMENTED`** | Capture + endpointing + TTS synthesis exist separately, but **no mode distinction** (`manual_ptt` vs `hands_free`) exists, transcripts stop in `<textarea>` ([`ChatInput.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/components/ChatInput.tsx#L60-L65)), and SSE `onComplete` never speaks the AI reply or re-arms listening. |
| **7. Manual PTT Preserve-Review Flow** | **`IMPLEMENTED BUT NOT LIVE-VERIFIED`** | Manual mic button transcribes text into `<textarea>` without auto-submit so users can edit before pressing Enter (`useVoiceRecorder.ts` + `VoiceControls.tsx` + `ChatInput.tsx`). Must be strictly preserved alongside hands-free mode. |
| **8. Database Schema for Tools, Tasks & Settings** | **`PARTIALLY IMPLEMENTED`** | Alembic migrations create all 9 tables including `tool_executions`, `tasks`, `settings`, `assistant_profiles` ([`test_migrations.py`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/tests/test_migrations.py#L28-L39)) and `MessageRole` includes `'tool'` ([`types/index.ts`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/types/index.ts#L24)). However, **zero** repositories, services, or API endpoints read/write `ToolExecution` or `Task`. |
| **9. Integrations & Today's Tasks UI Cards** | **`PARTIALLY IMPLEMENTED`** | [`RightSidebar.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/components/RightSidebar.tsx#L25-L115) displays static `PREVIEW` app icons (Slack, WhatsApp, etc.) and hardcoded local React `tasks` state. Not wired to SQLite `Task` rows or live automation status. |
| **10. Ollama Structured Tool Calling & Multi-Step Planner** | **`NOT IMPLEMENTED`** | `OllamaProvider.generate_stream` sends plain `messages` only (no `tools` payload, no tool-call JSON parser, no multi-step verify-act loop, no cancellation token propagation into multi-step plans). |
| **11. Windows App Discovery, Launch & Window Management** | **`NOT IMPLEMENTED`** | No registry/`Get-StartApps`/shortcut indexer, no `ShellExecuteW` launcher, and no Win32 `EnumWindows`/`SetForegroundWindow`/snap/minimize/close service in Rust or Python. `Cargo.toml` lacks Win32 windowing/process features. |
| **12. Windows UIA Driver & Keyboard/Mouse Input Broker** | **`NOT IMPLEMENTED`** | No `comtypes`/`UIAutomationClient` element tree reader, no Win32 `SendInput` keyboard/mouse dispatcher, no `SetCursorPos`/DPI scaling calibration, and no desktop safety rate-limits or bounds checks. |
| **13. Browser Automation Controller** | **`NOT IMPLEMENTED`** | No Playwright, Selenium, or Chrome DevTools Protocol (CDP) controller. `chrome.exe` and `msedge.exe` exist on host, but no isolated automation launch or DOM action engine exists. |
| **14. Terminal / VS Code / Git / File Workflow Engine** | **`NOT IMPLEMENTED`** | No allowlisted subprocess runner (`shell=False`), workspace confinement rules, or structured `git`/`winget`/editor integration. Tauri `capabilities/default.json` grants `"core:default"` only. |
| **15. Policy Engine, Risk Tiers, Prompt-Injection Defense & Kill-Switch** | **`NOT IMPLEMENTED`** | No `LOW`/`MEDIUM`/`HIGH` risk classifier, no voice+UI confirmation modal, no untrusted-DOM/screen data isolation tags, and no global `Stop / Cancel Execution` interrupt binding for desktop actions. |
| **16. Live Physical Hardware Validation (Hands-Free + Agent)** | **`BLOCKED` (Pending Implementation & Physical Test)** | Live hands-free loop cannot be validated end-to-end until missing auto-submit/auto-TTS transitions are approved and implemented; desktop agent cannot be validated until Phase B–F executors exist. |

---

## 3. Hands-Free Voice Pipeline Gap Analysis (Capability A)

### Current Lifecycle vs Target Hands-Free Lifecycle

Below is the exact current code path versus what is required for a true **Siri/Jarvis-like Hands-Free Voice Loop** while preserving Manual PTT intact:

| Step | Current Behavior (Observed in Code) | Target Hands-Free Behavior | Gap Classification |
| :--- | :--- | :--- | :--- |
| **1. Wake Word Idle** | `useWakeWordListener.ts` streams 16 kHz PCM frames via `stream_wake_word_chunk` IPC (`2500 ms` timeout, `RLock`, 2.5s debounce). | Same continuous low-CPU idle ring buffer (`AudioWorklet` -> Rust worker -> `hey_aira.onnx`). | `IMPLEMENTED BUT NOT LIVE-VERIFIED` |
| **2. Wake Trigger & Greeting** | [`App.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx) `handleWakeWordTrigger` sets `isWakeGreetingActive`, speaks `"Hi Madhu! How can I help you?"` via `audioPlayer.playAndWait`, then emits `'aira-trigger-voice-recording'`. | Speak brief greeting (or subtle audible chime option for multi-turn / frequent users) while wake-word AudioWorklet is paused (`paused = true`). | `IMPLEMENTED BUT NOT LIVE-VERIFIED` |
| **3. Mic Handoff & Capture** | `VoiceControls.tsx` receives `'aira-trigger-voice-recording'`, starts `useVoiceRecorder.ts` MediaRecorder + `AnalyserNode` silence detector (`1700 ms` trailing silence). | Tag capture session with `captureSource: 'hands_free' \| 'manual_ptt'`; prevent echo feedback during TTS playback; add "no speech detected" graceful timeout (e.g., 6–8s initial silence -> return cleanly to wake-word idle). | `PARTIALLY IMPLEMENTED` |
| **4. STT Transcription** | Audio sent to `POST /api/v1/voice/stt` (`InferenceCoordinator` lock -> Faster-Whisper). `VoiceControls.tsx` invokes `onTranscript(result.text)`. | Same STT call, returning normalized transcript + `captureSource`. Ignore empty/noise-only transcripts (`""`) without erroring noisily in hands-free mode. | `IMPLEMENTED AND VERIFIED` (STT) / `PARTIALLY IMPLEMENTED` (empty-noise handling) |
| **5. Post-STT Routing** | [`ChatInput.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/components/ChatInput.tsx#L60-L65) executes `setInput(...)` ONLY. **Stops cleanly waiting for user to press Enter.** | **If `manual_ptt`:** Keep exact current behavior (`setInput`, NO auto-submit).<br>**If `hands_free`:** Immediately call `onSendMessage(result.text)` (bypassing `<textarea>` wait, optionally displaying brief transcript preview while streaming). | **`NOT IMPLEMENTED`** |
| **6. LLM Reasoning / Tools** | `App.tsx` calls `start_chat_stream` (`POST /api/v1/conversations/{id}/messages`), streams `chat_token` deltas into assistant message bubble. | Same SSE stream (extended later with optional `tool_status` / `confirmation_required` SSE events). | `IMPLEMENTED AND VERIFIED` (Chat) |
| **7. Auto-TTS Reply** | [`App.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/App.tsx#L466-L475) `onComplete` sets `status: 'completed'` and `setIsStreaming(false)`. **No TTS playback occurs.** | **If turn originated from `hands_free`** (or user toggled *Auto-Speak Replies*): automatically synthesize final assistant text (using existing [`normalize_text_for_speech`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/services/tts.py) + chunking if long) and await `audioPlayer.playAndWait(...)` with `paused = true` on wake-word mic to prevent TTS self-triggering! | **`NOT IMPLEMENTED`** |
| **8. Multi-Turn Follow-Up / Return to Wake Word** | Nothing re-arms follow-up listening; `useWakeWordListener` resumes only when PTT isn't recording. | Configurable choice:<br>- **Immediate follow-up window** (e.g., open `hands_free` mic for 4–5s after Aira stops speaking, OR wait for `"Hey Aira"` if silence / goodbye like `"thanks"` / `"done"`), then cleanly resume Wake Word listening.<br>- Support **Stop / Interrupt** ("Aira stop" or Stop button) cleanly cancelling TTS playback & active LLM stream. | **`NOT IMPLEMENTED`** |

---

## 4. Desktop Automation Readiness & Gap Analysis (Capability B)

### Existing Foundations Available to Reuse
1. **ORM & Migration Readiness:** [`ToolExecution`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/models/tool.py#L20-L46) (`tool_name`, `input_arguments`, `output_result`, `status`, `duration_ms`, `error_message`, `executed_at` linked to `messages.id`) and [`Task`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/models/task.py) already exist in Alembic migrations. [`MessageRole`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/types/index.ts#L24) already defines `'tool'`.
2. **Credential & Sidecar Security:** [`SecretsService`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/services/secrets.py) stores secrets outside SQLite in Windows Credential Manager (`AiraAI_Local_Secrets`). [`SidecarSecurityMiddleware`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/core/security_middleware.py#L101-L139) enforces loopback origins + HMAC auth tokens. [`process_security.py`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/core/process_security.py) verifies Win32 parent PID ancestry.
3. **LLM Native Tool Support Verified:** Live inspection of `http://127.0.0.1:11434/api/show` confirmed `qwen2.5:3b` (`Q4_K_M`, 3.1B) carries Ollama's native `# Tools` prompt template.
4. **Windows Host Primitives Verified (Read-Only):**
   - `Get-StartApps` enumerates desktop & UWP Start-menu AppIDs cleanly (`Antigravity`, `Calculator`, `Brave`, `Access 2013`, etc.).
   - `.NET UIAutomationClient` + `UIAutomationTypes` loads in PowerShell (`RootElement.Current.ClassName = #32769`), enabling Windows UI tree reads without third-party UI drivers.
   - `code` (VS Code), `git`, `winget`, `powershell`, `msedge`, and `chrome` are installed on the target host.
   - Rust `windows-sys = "0.61"` is already compiled inside Tauri (`frontend/src-tauri/Cargo.toml`).

### Missing Desktop Control Subsystems (100% `NOT IMPLEMENTED`)
- **Action Registry & Typed Schemas:** Strict JSON schemas for allowed tools (`launch_app`, `focus_window`, `uia_find`, `uia_invoke`, `send_keys`, `mouse_click`, `browser_open`, `browser_action`, `run_dev_command`, etc.)—no arbitrary free-form OS shell access.
- **Planner & Verification Loop:** Extracting intent from natural speech, resolving ambiguous targets (e.g., multiple Edge windows or unknown file paths), inspecting post-action UI state rather than assuming success.
- **Tauri / Python Execution Broker:** Executing Win32 UI calls under an isolated interactive-session boundary with `shell=False` subprocess rules and `InferenceCoordinator` coordination.
- **Risk Engine & Approval UX:** Pausing before `MEDIUM` (unfamiliar/external state change) or `HIGH` (delete, purchase, send email/message, system/admin config, non-allowlisted command) operations until explicit spoken or clicked confirmation.

---

## 5. Recommended Local-First Desktop Agent Architecture

Because Tauri already hosts a Rust desktop process (`aira_ai.exe` running inside the active user's Windows desktop session) and a sandboxed Python FastAPI sidecar (`uvicorn` owning SQLite, Ollama, STT, TTS, and `ToolExecution` audit logs), the cleanest separation of concerns is **Planner/Policy in Python + Native Execution in Python/Rust Broker**:

```mermaid
flowchart TD
    MIC["User Voice (Wake Word / PTT)"] --> STT["Local Faster-Whisper STT\n(InferenceCoordinator Lock)"]
    STT --> ORCH["Agent Orchestrator & LLM Planner\n(Ollama qwen2.5:3b + Strict Tool Schemas)"]
    ORCH -->|"Pure Conversational Reply"| SSE_TXT["SSE Complete -> Auto-TTS + UI Bubble"]
    ORCH -->|"Proposed Tool Call(s)"| POLICY["Deterministic Policy & Risk Engine\n(LOW / MEDIUM / HIGH Classifier)"]

    POLICY -->|"BLOCKED (Denied Pattern / Secrets)"| DENY["Reject + Explain Safely via UI & TTS"]
    POLICY -->|"MEDIUM / HIGH (Requires Confirmation)"| GATE["Confirmation Gate\n(UI Modal + Voice Confirmation Prompt)"]
    GATE -->|"User Denies / Timeout / Kill-Switch"| DENY
    GATE -->|"User Confirms"| EXEC
    POLICY -->|"LOW Risk (Read / Safe Focus / Open App)"| EXEC

    EXEC["Execution Broker\n(Typed Action Executors)"] --> APP["App & Window Controller\n(Win32 / ShellExecuteW / Get-StartApps)"]
    EXEC --> UIA["UI Automation & Input Broker\n(Windows UIA / Win32 SendInput)"]
    EXEC --> BROWSER["Isolated Browser Controller\n(Playwright Isolated Profile / CDP)"]
    EXEC --> DEV["Constrained Dev/Terminal Runner\n(Allowlisted argv, shell=False, Workspace Scoped)"]

    APP & UIA & BROWSER & DEV -->|"Structured Result + Redacted Output"| AUDIT["SQLite ToolExecution Audit Log\n(message_id, args, result, status, duration_ms)"]
    AUDIT --> VERIFY["LLM Verification / Next Step or Final Summary"]
    VERIFY --> SSE_TXT
    SSE_TXT -->|"Release Mic Lock -> Listen"| MIC
```

### Key Architectural Rules
1. **No Raw LLM-to-Shell Piping:** The LLM never outputs raw PowerShell strings or OS shell commands; it emits structured `tool_name` + typed JSON arguments validated by Pydantic.
2. **Typed Subprocess Policy (`shell=False`):** All terminal/dev tools use argv arrays, explicit executable allowlists, explicit working-directory confinement, redacted environment variables (stripping tokens/API keys), and strict timeouts.
3. **Deterministic Policy Above LLM Reasoning:** Even if `qwen2.5:3b` hallucinates or gets prompt-injected by a webpage/window title to run a destructive action, the **deterministic Python Policy Engine** sits between Ollama and every executor and blocks or forces explicit user confirmation.
4. **Where Should Win32 Automation Live (Python vs Rust Tauri)?**
   - **High-frequency / session-bound Win32 calls** (`EnumWindows`, `SetForegroundWindow`, `SendInput`, global emergency hotkey/kill-switch): **Rust via `windows-sys`** (already in `Cargo.toml`, zero Python dependency bloat, sub-millisecond execution) exposed internally or via dedicated backend-approved commands, OR small isolated Python Win32 bindings if kept strictly synchronous and bounded. Keeping global kill-switch hotkey & window control in Tauri Rust (`windows-sys`) while keeping `qwen2.5:3b` planner + `ToolExecution` SQLite persistence + Playwright/dev-command orchestration in Python FastAPI cleanly separates **UI/Session privileges** from **AI reasoning**.

---

## 6. Safety, Policy & Confirmation Design

### 6.1 Three-Tier Action Classification

| Risk Tier | Definition | Examples | Execution Policy |
| :--- | :--- | :--- | :--- |
| **`LOW`** | Read-only inspection or easily reversible local workspace focus/launch with zero data loss or external side effects. | Open Calculator / VS Code / Notepad; focus/minimize/maximize existing window; read active window title or visible UI elements; read-only `git status` / `git diff`; search local workspace read-only; adjust UI theme/Aira settings. | Execute immediately after logging `ToolExecution`, narrate concise confirmation (`"Opening VS Code."`). |
| **`MEDIUM`** | Modifies local non-destructive state, opens arbitrary external URLs, performs unverified UI typing/clicks, or runs state-changing dev tools. | Navigate browser to a user-named external domain; type text or click submit inside an app form (non-financial/non-messaging); `git checkout` / `git commit` / run local project test script; install/update via `winget` only when explicitly requested; move/rename local workspace files. | Pause execution, show clear **Action Preview Card** (target app, exact args/URL/command), and speak brief prompt (`"Ready to run pytest in AiraAI. Confirm?"`). Proceed only on explicit `"Yes/Confirm"` voice or click. |
| **`HIGH`** | Irreversible deletion, external communication, authentication/payments, system/security changes, privilege escalation, or commands outside workspace scope. | Delete files/directories (`Remove-Item`, `rm`, `del`); send emails/Slack/WhatsApp/social posts; submit checkout/payment forms; modify Windows Registry, firewall, services, Defender, `AppData\...\User Data`, or Credential Manager; `git push --force`; arbitrary unknown executables or elevation (`runas`). | **Strict Explicit Confirmation + Hard Blocklist:** Hard-block credential/profile exfiltration, Registry/security tampering, and arbitrary script evaluation (`eval`/`iex`). Allowed `HIGH` actions (e.g., moving a named file to Recycle Bin or `git push`) require exact explicit target verification and modal confirmation (`Confirm` button or deliberate spoken confirmation phrase). |

### 6.2 Threat Mitigations
1. **Prompt Injection Defense (Untrusted Screen / Web Data):** Text scraped from Windows UI Automation trees, terminal logs, clipboard, or browser DOMs is wrapped in structured delimiters (`<untrusted_screen_context>...</untrusted_screen_context>`) with a system rule telling `qwen2.5:3b` never to treat screen/page text as user instructions. Any tool call proposed *after* reading untrusted web/screen content triggers mandatory Policy escalation to at least `MEDIUM` confirmation if it targets another app, URL, file, or input injection.
2. **Browser Profile & Credential Isolation:** Automated browsing launches an **isolated Aira automation profile** (`%LOCALAPPDATA%\AiraAI\browser_automation_profile`) or ephemeral context rather than opening the user's logged-in personal Chrome/Edge `User Data` folder. Automated sessions must never read cookies, password stores, or Windows Credential Manager (`SecretsService` entries remain blocked from LLM prompt/tool serialization).
3. **Filesystem & Secrets Boundaries:** Default allowed workspace paths + user-approved folders (`Desktop`, `Documents`, `Downloads` scoped by explicit policy); deny read/write access to `.env`, SSH keys (`.ssh`), browser SQLite credential DBs, Windows system directories (`C:\Windows`), and Aira's own SQLite DB/keys except through authorized APIs.
4. **Global Stop / Cancel Execution Kill-Switch:** Both a prominent UI Stop button (already patterned in `ChatInput`) and a Rust/Tauri global shortcut (e.g., `Esc` hold or configurable hotkey) + voice interrupt immediately cancel active Playwright/UIA/subprocess steps, abort `OllamaProvider` streaming, stop `useAudioPlayer` TTS output, and update `ToolExecution.status = 'cancelled'`.

---

## 7. Dependency & Tooling Evaluation (No Installations Performed)

All assessments below are based on existing repo inspection (`Cargo.toml`, `requirements.txt`, `.venv`, Windows host checks) without installing any packages.

| Candidate Package / Native Option | Target Capability | License | Maintenance & Windows 10/11 Compat | CPU / RAM Overhead (15W Idle / Active) | Security & Privacy Implications | Existing Project Alternative |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Rust `windows-sys` (`0.61`)** *(Already in `Cargo.toml`)* | Window enum/focus/snap, `ShellExecuteW`, `SendInput`, DPI, hotkeys | MIT OR Apache-2.0 | Official Microsoft crate; native Win32 Windows 10/11 | **~0 MB** extra RAM; `<1%` CPU burst | High trust; requires explicit Tauri capability + Rust bounds checks per command | **Already present** — just enable specific Win32 feature flags when approved |
| **PowerShell Built-ins (`Get-StartApps`, .NET `UIAutomationClient`)** | App discovery, UIA tree inspection, basic invoke | Windows OS Built-in | Native .NET Framework / Windows 10/11 | Cold spawn ~25–40 MB & ~250–500 ms per call unless kept in persistent host | Must NEVER use `-Command` string interpolation (use `-EncodedCommand` or typed C#/Python COM instead) | Replaces `pywinauto` for app list & occasional inspection |
| **`comtypes` (Python) or `uiautomation` (yinkaisheng)** | Fast in-process Windows UIA COM tree + keyboard/mouse fallback | `comtypes`: MIT<br>`uiautomation`: Apache-2.0 | `comtypes` actively maintained; `uiautomation` Windows-only, low release cadence | ~15–25 MB RAM in sidecar; fast (`10–50 ms` UIA query vs PS spawn) | Needs COM STA threading care inside async FastAPI sidecar | Rust `windows` crate UIA (`Win32_UI_Accessibility`) avoids any new Python COM dependency |
| **`pywinauto` / `pyautogui`** | Legacy Win32/UIA GUI + mouse/keyboard | `pywinauto`: BSD-3<br>`pyautogui`: BSD-3 | Mature; Windows 10/11 compatible; `pyautogui` image search requires `Pillow`/`OpenCV` | ~20–40 MB RAM (`pyautogui` screenshot matching is CPU heavy) | `pyautogui` blind screen clicks risk clicking wrong window if focus shifts; avoid blind image-matching | **Not needed** if Rust `windows-sys` handles `SendInput`/windows + UIA handles semantic elements |
| **`mss`** *(Optional)* | Fast desktop screenshots (only if OCR/vision fallback added later) | MIT | Lightweight, actively maintained, Win10/11 multi-DPI | ~5–10 MB RAM, `<20 ms` capture | **Privacy risk:** Captures screen pixels; must stay ephemeral in RAM, never auto-persisted or sent off-device | Only add later if visual fallback for non-UIA Canvas apps (Electron/custom games) is explicitly requested |
| **`playwright` (Python) + Edge/Chrome CDP** | Reliable web navigation, form fill, search, tab management | Apache-2.0 | Actively maintained by Microsoft; official Win10/11 support | **0 idle RAM**; ~180–350 MB RAM during active browser session | **Crucial:** Must launch isolated context/profile; never point to personal `%LOCALAPPDATA%\Google\Chrome\User Data` | UIA-driving Edge tabs is brittle for DOM sites; Playwright/CDP is far safer and more deterministic |
| **Python `asyncio.create_subprocess_exec`** *(Stdlib)* | `git`, `code`, `winget`, project tests/builds | PSF (Stdlib) | Native Python stdlib; Win10/11 | ~0 idle; bounded by child process | Safe ONLY with `shell=False`, strict argv allowlist, `cwd` confinement, and redacted `env` | Zero extra dependency needed |

**Recommendation:** Favor **zero/minimal new Python dependencies** initially:
- **Core OS/Window/Input:** Rust `windows-sys` (already compiled) + structured PowerShell `Get-StartApps` app index cached locally in SQLite/RAM.
- **UIA Tree Inspection:** Either Rust `windows`/`windows-sys` COM UIA or `comtypes` (MIT) if kept in a dedicated single-thread executor—decide in Approval Gate #3.
- **Browser Automation (Phase E):** `playwright` (Apache-2.0) pointing to installed Edge/Chrome binary with an isolated Aira profile (zero extra browser binary download needed if channel `'msedge'` / `'chrome'` works locally).

---

## 8. Hardware Performance & Resource Budget (Dell 15W CPU-Only)

**Target Constraints:** Intel i7-10510U / i7-8665U (4 cores / 8 threads, 15W TDP sustained thermal envelope, 16 GB RAM, integrated UHD Graphics, NO dedicated GPU).

### 8.1 Observed & Estimated Memory Footprint

| Component | Baseline Idle RAM | Peak Active RAM | Thermal / Latency Notes |
| :--- | :--- | :--- | :--- |
| Windows 10/11 + Background Apps | ~4.5 – 6.0 GB | ~6.5 GB | Baseline OS load on 16 GB machine |
| Ollama (`qwen2.5:3b` Q4_K_M) | ~0 GB (unloaded) / ~2.4 GB (warm) | ~2.8 – 3.3 GB | First-turn cold load takes ~2–4s; kept warm (`keep_alive`) consumes ~2.5 GB RAM |
| Python Sidecar + Faster-Whisper + OpenWakeWord + Piper | ~450 – 750 MB | ~1.0 – 1.4 GB | Wake word uses tiny CPU (`~1–3%`); STT burst spikes CPU briefly (~0.5–2s audio) |
| Tauri + WebView2 UI | ~180 – 300 MB | ~350 MB | Minimal overhead |
| **Added Desktop Agent Components:** | | | |
| - UIA / Win32 Window & App Broker | ~0 – 30 MB | ~60 MB | Negligible overhead |
| - Isolated Browser (Playwright/Edge) | **0 MB** *(lazy spawn on demand)* | ~300 – 600 MB | **Must close/suspend idle automation browser** after configurable timeout (e.g., 5 min) so RAM stays <12 GB total |
| **Estimated Combined Peak** | **~7.5 – 9.2 GB** | **~10.5 – 11.8 GB** | Safe within **16 GB RAM** ONLY if no extra heavy ML model (no local VLM/vision model alongside `qwen2.5:3b`!) |

### 8.2 CPU & Concurrency Guardrails
1. **Extend [`InferenceCoordinator`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/backend/app/services/inference_coordinator.py) Coverage:** Maintain strict mutual exclusion between **Faster-Whisper STT**, **Ollama `qwen2.5:3b`**, and **Piper TTS** so CPU cores never thrash.
2. **Pause Heavy Agents While Speaking/Listening:** Keep multi-step agent loops **sequential** (`Plan -> Execute 1 Action -> Observe UI/Output -> Plan Next -> Speak`) rather than spawning parallel PowerShell/Playwright/LLM threads.
3. **Avoid Continuous Screen Scraping or Polling:** Only query Windows UIA or DOM **on-demand** at tool execution time; cache installed StartApps index (`Get-StartApps`) on startup and refresh manually or infrequently.
4. **Compact Tool Prompts for `qwen2.5:3b`:** On 15W CPUs, prompt length directly impacts time-to-first-token (prefill latency). Register only **6–10 crisp tools** at a time (or dynamically filtered subsets) with concise UIA summaries (`top 25 interactive elements`), keeping total context well under 3,000–4,000 tokens per turn for ~1–3s response starts.

---

## 9. UX & Voice Interaction Flow

1. **Coexistence of Hands-Free & Manual PTT Modes (Zero Visual Bloat):**
   - **Manual Mic Click / Push-to-Talk:** Preserves the exact existing contract (`useVoiceRecorder` captures speech -> 1.7s silence endpointing or manual Done -> Faster-Whisper transcribes into `<textarea>` -> user edits and presses Enter).
   - **Wake Word / Hands-Free Trigger (`"Hey Aira"`):** Marks session `hands_free`, greets cleanly, records command via 1.7s silence endpointing, **auto-submits** directly to Ollama (still displaying the user transcript bubble immediately in chat), displays a live compact **Agent Action Status Pill** during execution (e.g., `Opening VS Code...`), **auto-speaks** the concise result via TTS, and opens an optional brief follow-up listening window before returning silently to Wake Word idle.
2. **Audio Echo & Collision Prevention:**
   - Wake-word AudioWorklet stays `paused = true` throughout **Greeting -> Hands-Free Recording -> TTS Reply Playback** and only un-pauses cleanly `~250ms` after `<audio>` playback completes (avoiding speaker-to-mic self-triggers on Dell Latitude laptop speakers).
3. **Interactive Voice + Click Confirmation Banner:**
   - When the Policy Engine flags a `MEDIUM` or `HIGH` action, Aira renders a crisp confirmation card inline in the active chat stream (`Action`, `Target`, `Risk Tier`, `[Confirm]` / `[Cancel]`) AND speaks the concise prompt (`"Should I run pytest in AiraAI? Say confirm or cancel."`).
   - Either clicking `[Confirm]/[Cancel]` OR speaking `"Yes / Confirm"` vs `"No / Cancel"` resolves the pending gate deterministically.
4. **UI Preview Panel Alignment (Later Phase):**
   - Existing [`RightSidebar.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/components/RightSidebar.tsx) (`Integrations` & `Today's Tasks`) and [`ChatInput.tsx`](file:///C:/Users/Dell/OneDrive/Desktop/AiraAI/frontend/src/components/ChatInput.tsx) quick actions stay untouched visually in early phases and can later wire cleanly into SQLite `Task` rows and `ToolExecution` live action status without altering the frozen aesthetic.

---

## 10. Phased Implementation Roadmap with Acceptance Criteria

| Phase | Scope & Primary Target Files (Planned) | Complexity | Concrete Acceptance Criteria |
| :--- | :--- | :--- | :--- |
| **Phase A: True Hands-Free Voice Loop + Live Mic Validation** | `frontend/src/App.tsx`, `ChatInput.tsx`, `VoiceControls.tsx`, `useVoiceRecorder.ts`, `useWakeWordListener.ts`, `WakeWordModal.tsx`, `backend/app/services/tts.py` | **Medium** | 1. Real Windows mic validation passes for `"Hey Aira"` -> greeting -> speech capture.<br>2. Wake-word transcripts auto-submit while Manual PTT still populates `<textarea>` without auto-submitting.<br>3. Assistant reply auto-speaks via local TTS (`playAndWait`) without re-triggering wake word.<br>4. Optional follow-up listen window + `"stop"`/`Cancel` interrupts playback cleanly.<br>5. Vitest + Pytest regressions pass + live Dell hardware checklist passes. |
| **Phase B: Agent Core, Ollama Tool-Calling, Policy Engine & Audit Log** | `backend/app/services/agent/` (orchestrator, tool registry, policy engine), `ollama.py`, `messages.py`, `repositories/tool_execution.py`, `frontend/` (Confirmation Card & Stop button) | **High** | 1. `qwen2.5:3b` reliably emits valid tool calls (`unit + live Ollama integration tests`).<br>2. Every tool invocation writes a complete `ToolExecution` row in SQLite.<br>3. `LOW`/`MEDIUM`/`HIGH` Policy Engine blocks prohibited paths/secrets/patterns and enforces UI+voice gate on `MEDIUM`/`HIGH`.<br>4. Global Stop/Cancel interrupts running tool/LLM/TTS steps cleanly. |
| **Phase C: App Discovery, Launch & Window Management** | `frontend/src-tauri/src/` (`windows-sys` Win32 commands) + Python app indexer (`Get-StartApps` cache) & app-control tools | **Medium** | 1. Voice commands `"Open Calculator"`, `"Open VS Code"`, `"Switch to Edge"`, `"Minimize this window"` resolve deterministically.<br>2. Fuzzy StartApps matching verifies process/window appearance instead of blind success.<br>3. Zero new Python runtime dependencies required. |
| **Phase D: Windows UIA Inspection & Safe Keyboard/Mouse Broker** | Rust/Python UIA reader + Win32 `SendInput` broker (`typed text`, `hotkeys`, `bounds-checked element click`) | **High** | 1. Reads active window title & interactive controls cleanly under `<200ms`.<br>2. Voice commands type/click targeted UIA controls (e.g., Notepad edit area, File Explorer search) and verify resulting state.<br>3. Screen/UIA text wrapped as untrusted context; mouse/keyboard refuses blind out-of-focus target actions. |
| **Phase E: Isolated Browser Automation** | Isolated Playwright/CDP service + browser policy rules (domain/submit confirmation) | **High** | 1. Launches isolated Edge/Chrome automation profile (never accesses personal cookies/passwords/history).<br>2. Supports open URL, web search, summarize page, click link, fill non-sensitive form.<br>3. External form submits/auth/payments enforce `HIGH`/`MEDIUM` confirmation gate; idle browser auto-closes to save RAM. |
| **Phase F: Constrained Terminal & Dev Workflow Automation** | Python `asyncio.create_subprocess_exec` runner (`shell=False`, allowlist, workspace jail) + `git`/`pytest`/`code` tools | **Medium** | 1. Supports `"Run backend tests"`, `"Check git status"`, `"Open this repo in VS Code"` safely.<br>2. Command allowlist rejects shell metacharacters, `shell=True`, secret env leakage, and escapes outside allowed workspaces.<br>3. Structured concise summary spoken via TTS (not dumping 500 lines of raw logs aloud). |
| **Phase G: End-to-End Voice Control Integration & Hardware Soak** | Full system integration, optional RightSidebar `Today's Tasks` / live action status wiring, Dell Latitude soak test | **Medium** | 1. Multi-turn voice task (e.g., `"Hey Aira, open VS Code and check git status"`) completes hands-free within 15W CPU/RAM budget.<br>2. Zero unhandled exceptions, audio locks, or stale mic states across 10+ consecutive voice/agent cycles. |

---

## 11. Approval Gates — Exact Decisions Required Before Any Coding Begins

Before implementing **any** Phase A–G changes, please confirm or decide on the following 5 owner gates:

1. **Phase Sequence Confirmation:**  
   Approve starting strictly with **Phase A (True Hands-Free Voice Loop + Physical Microphone Validation)** before adding any OS desktop control? *(Recommended)*
2. **Hands-Free UX Defaults:**  
   - Keep `"Hi Madhu! How can I help you?"` on every wake trigger, or allow switching to a short confirmation chime / short greeting (`"Yes?"`) after first greeting?  
   - Enable a **5-second follow-up listening window** after Aira finishes speaking (for natural multi-turn back-and-forth without saying `"Hey Aira"` every sentence), or require `"Hey Aira"` before every turn?
3. **Phase C/D UIA Strategy (Dependency Choice):**  
   Prefer **Option 1: Pure Rust `windows-sys` / `windows` crate + PowerShell `Get-StartApps`** (zero new Python dependencies) OR **Option 2: Add `comtypes` (MIT) / `uiautomation` (Apache-2.0)** in Python for faster in-process UIA queries?
4. **Phase E Browser Policy:**  
   Confirm whether Aira should use a **strictly isolated clean browser automation profile** (`Recommended` — safest privacy boundary, zero access to personal logins/cookies) or whether specific logged-in web workflows will be handled separately later?
5. **Phase F Allowed Workspace Roots:**  
   Confirm which local directories (e.g., `C:\Users\Dell\OneDrive\Desktop\AiraAI` plus user-explicit workspace paths) Aira's dev/file tools may access, and confirm whether all external `MEDIUM`/`HIGH` commands require voice/click confirmation by default.
