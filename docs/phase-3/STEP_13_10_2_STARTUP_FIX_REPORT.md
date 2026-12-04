# AIRA AI — STEP 13.10.2
## Tauri Development Startup Failure: Diagnostic & Minimal Fix Report

**Date:** December 1, 2026  
**Repository:** `C:\Users\Dell\OneDrive\Desktop\AiraAI`  
**Branch:** `feature/sprint-dashboard-wakeword`

---

## 1. Root Causes Identified

1. **Tauri Rust Crate vs. Frontend API Version Mismatch:**
   - `frontend/src-tauri/Cargo.toml` specifies `tauri = { version = "2", features = [] }`, which was resolved in `Cargo.lock` to **`tauri 2.13.0`** (with `tauri-runtime 2.13.0`, `tauri-runtime-wry 2.13.0`).
   - `frontend/package.json` specified `"@tauri-apps/api": "^2.2.0"` and `"@tauri-apps/cli": "^2.2.7"`, locked in `package-lock.json` at **`2.12.5`** and **`2.12.6`** respectively.
   - Tauri 2 CLI enforces minor-version parity between Rust `tauri` (`2.13.0`) and `@tauri-apps/api` (`2.12.5`), aborting `npx tauri dev` with `Found version mismatched Tauri packages`.

2. **Vite File Watcher Locking Rust Build Artifacts (`EBUSY`):**
   - `frontend/` serves as Vite's project root, and `src-tauri/` is nested inside `frontend/`.
   - `frontend/vite.config.ts` did not ignore `src-tauri/target/**` in `server.watch`.
   - When `beforeDevCommand` (`npm run dev`) started Vite concurrently with Cargo builds, Vite's chokidar watcher attempted to watch `frontend/src-tauri/target/debug/deps/aira_ai.exe` while Cargo held exclusive Windows write/rename file locks, producing `Error: EBUSY: resource busy or locked, watch frontend/src-tauri/target/debug/deps/aira_ai.exe`.

---

## 2. Files Changed & Exact Changes

Only 3 configuration/lockfile artifacts were modified (zero application source, UI, wake-word, audio, or Rust code changes):

1. **`frontend/vite.config.ts`** — Added `server.watch.ignored` exclusion for `src-tauri/target/**`:
   ```ts
   server: {
     port: 1420,
     strictPort: true,
     watch: {
       ignored: ['**/src-tauri/target/**'],
     },
   },
   ```
2. **`frontend/package.json`** — Updated only the two Tauri packages in `devDependencies`:
   - `"@tauri-apps/api": "^2.2.0"` $\rightarrow$ `"^2.13.0"`
   - `"@tauri-apps/cli": "^2.2.7"` $\rightarrow$ `"^2.13.0"`
3. **`frontend/package-lock.json`** — Updated cleanly via `npm install -D "@tauri-apps/api@^2.13.0" "@tauri-apps/cli@^2.13.0"` (`changed 3 packages`; lockfile preserved intact).

*(Note: `Cargo.toml` and `Cargo.lock` were left untouched.)*

---

## 3. Dependency Versions Before & After

| Package / Crate | Manifest Before | Locked Before | Manifest After | Locked After |
|---|---|---|---|---|
| Rust `tauri` (`Cargo.lock`) | `"2"` | `2.13.0` | `"2"` | `2.13.0` *(unchanged)* |
| Rust `tauri-build` (`Cargo.lock`) | `"2"` | `2.8.0` | `"2"` | `2.8.0` *(unchanged)* |
| npm `@tauri-apps/api` | `^2.2.0` | `2.12.5` | `^2.13.0` | **`2.13.0`** |
| npm `@tauri-apps/cli` | `^2.2.7` | `2.12.6` | `^2.13.0` | **`2.13.0`** |

No unrelated npm, Cargo, or Python dependencies were modified.

---

## 4. Commands Executed & Actual Results

| Command | Outcome | Observed Result |
|---|---|---|
| `npm view @tauri-apps/api version; npm view @tauri-apps/cli version` *(host)* | **PASS** | Both published at `2.13.0` |
| `npm install -D "@tauri-apps/api@^2.13.0" "@tauri-apps/cli@^2.13.0"` *(host)* | **PASS** | `changed 3 packages` in `4s` |
| `npm ls @tauri-apps/api @tauri-apps/cli` *(sandbox)* | **PASS** | `@tauri-apps/api@2.13.0`, `@tauri-apps/cli@2.13.0` |
| `npm test -- --run` *(sandbox)* | **PASS** | `7` test files, `52 passed` (`22.89s`) |
| `npm run build` *(sandbox)* | **PASS** | `tsc && vite build` built in `10.52s`, `0` TS errors |
| `cargo check --manifest-path frontend/src-tauri/Cargo.toml` *(sandbox)* | **PASS** | Compiled in `11.97s`, exit `0` |
| `npx tauri dev` *(sandbox retry x2)* | **Sandbox EPERM** | Passed Tauri version check; hit sandbox `EPERM: operation not permitted, rmdir 'frontend\node_modules\.vite\deps'` |
| `npx tauri dev` *(host shell, outside sandbox)* | **PASS (Startup)** | Re-optimized Vite deps cleanly, started Vite `v6.4.6` on `http://localhost:1420/` (`1053 ms`), built `aira-ai.exe` (`23.46s`), launched `target\debug\aira-ai.exe` (PID `7992`), printed `Sidecar successfully bootstrapped on port 59202`, and spawned `msedgewebview2` processes (`SessionId = 1`). |

---

## 5. Desktop Window & Runtime Observations

- **Tauri Startup & Process Launch:** Verified in `npx tauri dev` host run (`task-6743.log`):
  - Zero `Found version mismatched Tauri packages` errors.
  - Zero `EBUSY: resource busy or locked, watch ... aira_ai.exe` errors.
  - Vite (`http://localhost:1420/`) and `target\debug\aira-ai.exe` (PID `7992`) + Python sidecar (`port 59202`, `init_db` initialized `sqlite:///<APP_DATA_DIR>/aira.db`) + `msedgewebview2` child processes all initialized cleanly.
- **Window Handle Caveat (Non-Interactive Background Runner):** When inspected from the background agent runner via `Get-Process`, `aira-ai` reported `SessionId = 1` with `MainWindowHandle = 0` (typical of non-interactive background job creation in agent shells). Therefore, visual UI rendering inside an interactive desktop window was not visually inspected by screenshot here and should be confirmed directly by launching `npx tauri dev` in your interactive Windows terminal.
- **Unrelated Existing Sidecar Log Note:** Sidecar emitted non-fatal `--- Logging error --- OSError: [Errno 22] Invalid argument` to Python logging stream handlers during stdio bootstrap, while continuing execution normally. Left untouched per safety rules.
- **Process Cleanup:** Only the test `aira-ai.exe` (PID `7992`) and its spawned `tauri dev` tree were terminated (`PORT_1420=CLOSED`). No unrelated Chrome DevTools MCP Node processes were terminated.

---

## 6. Remaining Blockers

- **Tauri Development Startup Blockers:** **Resolved** (both package mismatch and Vite watcher `EBUSY` eliminated).
- **Sandbox Limitation Note:** Running Vite's initial dependency re-optimization (`rmdir node_modules/.vite/deps`) fails inside the restricted terminal sandbox (`EPERM`), whereas normal host terminal execution (`npx tauri dev`) runs cleanly.
- **Step 13.10.2 Physical Validation:** Ready for interactive execution by the user (`cd frontend; npx tauri dev`).

---

## 7. Confirmation of Unchanged Subsystems

Verified via `git diff` that **zero** edits were introduced to:
- Frozen dashboard UI components, layouts, or CSS (`App.tsx`, `Sidebar`, `ChatInput`, `WakeWordModal`, `app.css`)
- AudioWorklet DSP & resampler (`frontend/src/audio/wakeWordWorklet.ts`)
- Wake-word listener hook & microphone permissions (`frontend/src/hooks/useWakeWordListener.ts`)
- Rust IPC protocol (`frontend/src-tauri/src/ipc.rs`, `main.rs`, `supervisor.rs`)
- Backend FastAPI wake-word, STT, LLM, TTS engines, or database schemas
