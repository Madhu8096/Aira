# AIRA AI — PHASE 1.4 / STEP 10 & 10.1 THREAT MODEL
# Inter-Process Communication (IPC) Threat Model & Risk Assessment

**Status:** REVISED & APPROVED THREAT MODEL (POST STEP 10.1 REVIEW)  
**Author:** Principal Security Architect & Vulnerability Analyst  
**Date:** 2026-11-28  
**Scope:** Formal threat modeling of the IPC boundary between the Tauri 2 host and the Python FastAPI sidecar on Windows 11, incorporating frontend token shielding, suspended process spawn, and Stdio message framing.

---

## 1. Threat Modeling Methodology & Trust Boundaries

We evaluate the system using the **STRIDE** methodology (Spoofing, Tampering, Repudiation, Information Disclosure, Denial of Service, Elevation of Privilege) combined with formal attack trees and the **DREAD** risk scoring framework.

### Trust Boundaries & Actors
- **Hostile Untrusted Actors:** Malicious unprivileged local applications; browser-based attackers attempting DNS rebinding or cross-origin requests; network adversaries on LAN/Wi-Fi.
- **Untrusted Scripting Context:** The React / WebView2 frontend JavaScript runtime (treated as untrusted regarding direct credential handling).
- **Trusted Host Domain:** The Tauri 2 Rust core process (`aira-ai.exe`).
- **Trusted Engine Domain:** The Python backend binary (`aira-backend.exe`).

```mermaid
flowchart TD
    subgraph Untrusted_JS_Context ["WebView2 Context (Untrusted)"]
        ReactUI["React / TypeScript UI"]
    end

    subgraph Host_Trust_Boundary ["Tauri 2 Rust Core (Trusted Host)"]
        TauriCmd["Tauri Commands (Strictly Typed IPC)"]
        TokenStore["Rust Memory Auth Token Store (Never Exposed to JS)"]
        JobManager["Windows Job Object Controller"]
    end

    subgraph OS_Kernel_Boundary ["Windows 11 Kernel Isolation"]
        SuspendedSpawn["CREATE_SUSPENDED Process + Job Assignment"]
        FramedStdio["Single-Line Framed Stdio Pipe (4KB Limit)"]
        LoopbackNet["Loopback 127.0.0.1 (Dynamic Ephemeral Port)"]
    end

    subgraph Engine_Trust_Boundary ["Python FastAPI Sidecar (Trusted Engine)"]
        AuthMiddleware["Constant-Time Token & Host Validator"]
        ActiveRegistry["Active Stream Task Registry"]
        SQLiteEngine["SQLite WAL Repositories"]
    end

    ReactUI -->|"Tauri Invoke (No Token)"| TauriCmd
    TauriCmd --> TokenStore
    JobManager -->|"Assign Job Object"| SuspendedSpawn
    TokenStore -->|"Send Auth Token over Pipe"| FramedStdio
    FramedStdio --> AuthMiddleware
    TauriCmd -->|"Authenticated HTTP/SSE (X-Aira-Auth-Token)"| LoopbackNet
    LoopbackNet --> AuthMiddleware
    AuthMiddleware --> ActiveRegistry
    ActiveRegistry --> SQLiteEngine
```

---

## 2. Updated STRIDE Assessment Matrix (Post-Step 10.1)

| Threat Category | Threat Description | Attack Vector | Severity | Mitigation Strategy (Step 10.1 Hardened) |
| :--- | :--- | :--- | :--- | :--- |
| **Spoofing (Identity)** | Malicious process impersonates Python sidecar before Tauri connects. | Attacker pre-binds a local port and intercepts traffic. | **HIGH** | Ephemeral dynamic port (`port 0`) + Mutual parent PID validation + Single-line handshake over Stdio pipe. |
| **Spoofing (Client)** | Malicious local process invokes FastAPI endpoints directly. | Attacker probes loopback ports. | **CRITICAL** | Ephemeral 256-bit CSPRNG bearer token (`X-Aira-Auth-Token`) validated with `secrets.compare_digest`. Token resides strictly in Rust memory and is **never passed to WebView2**. |
| **Tampering (In-Flight)** | In-flight payload alteration or memory tampering. | Traffic sniffing on local sockets. | **MEDIUM** | Strict loopback binding (`127.0.0.1`), strict Pydantic v2 validation (`extra='forbid'`), and Rust-mediated requests. |
| **Information Disclosure (Token Leak)** | Malicious dependency in npm steals bearer token. | DOM scraping, `window` inspection, or XSS in WebView2. | **CRITICAL** | **Token Shielding:** The authentication token is strictly kept in Rust memory. The WebView2 frontend never handles or observes the bearer token. |
| **Information Disclosure (CLI)** | Local process inspects sidecar arguments. | `Get-CimInstance Win32_Process` logging command lines. | **CRITICAL** | Zero tokens or secrets on command line. Secrets transmitted strictly via redirected Stdio pipe. |
| **Denial of Service (Orphan)** | Parent crashes, leaving sidecar running indefinitely. | Unhandled parent exception or Task Manager kill. | **HIGH** | Windows Job Object configured with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`. Child spawned with `CREATE_SUSPENDED` to prevent orphan race conditions. |
| **Denial of Service (Stdio)** | Sidecar stdout floods or outputs unexpected logs, deadlocking host. | Third-party library writes unformatted text to stdout. | **MEDIUM** | **Framed Stdio Protocol:** 4 KB maximum line length. Non-JSON lines ignored during boot. `PYTHONUNBUFFERED=1` enforced. |
| **Elevation of Privilege** | Unrestricted command execution via prompt injection. | Attacker tricks LLM into invoking arbitrary system shell commands. | **CRITICAL** | Complete ban on shell execution (`shell=True`, `cmd.exe /c`); explicit confirmation required for sensitive actions. |

---

## 3. Detailed Attack Scenarios & Updated Mitigations

### Scenario 1: Malicious Frontend npm Dependency / XSS
- **Attack Flow:** A compromised third-party npm package in the React frontend executes malicious JavaScript, attempting to read authentication headers or local storage to make unauthorized requests.
- **Old Vulnerability:** If the token were stored in React state, the attacker could steal it and access all backend APIs directly.
- **Step 10.1 Mitigation:** The token **does not exist** in the WebView2 context. The frontend can only invoke declared Tauri commands (`invoke("send_message", ...)`). The Rust host attaches the token internally when dispatching loopback HTTP requests.

### Scenario 2: Startup Race Condition & Orphaned Process Leak
- **Attack Flow:** If the Tauri parent process crashes or is killed immediately after calling `CreateProcess`, the child sidecar might begin execution before being assigned to a Job Object, leaving an unmanaged orphan process.
- **Step 10.1 Mitigation:** The child process is created suspended via `CREATE_SUSPENDED`. The Rust core assigns the child handle to the Windows Job Object *before* executing `ResumeThread()`. This guarantees the kernel terminates the child if the parent dies at any instant.

### Scenario 3: Stdio Buffer Deadlock / Log Corruption
- **Attack Flow:** A Python dependency logs an unbuffered startup banner to `stdout`. The host expects strict JSON and either deadlocks waiting for a closing bracket or crashes parsing invalid data.
- **Step 10.1 Mitigation:** The Stdio reader implements a strict 4096-byte line buffer. Lines not starting with `{` are classified as diagnostic startup logs and discarded. The handshake fails closed if no valid `{"status": "READY", ...}` frame is parsed within a 10-second timeout.

---

## 4. DREAD Risk Assessment Comparison

| Threat Scenario | DREAD Score (Initial) | DREAD Score (Step 10.1 Post-Review) | Residual Risk |
| :--- | :---: | :---: | :--- |
| **Frontend Token Snooping (XSS)** | 8.8 (High) | **1.2 (Negligible)** | Mitigated via Rust-only token handling. |
| **Orphan Process Leak on Startup Race** | 7.6 (High) | **1.8 (Low)** | Mitigated via `CREATE_SUSPENDED` + Job Object. |
| **Stdio Pipe Deadlock / Log Corruption** | 6.8 (Medium) | **2.0 (Low)** | Mitigated via Framed 4KB single-line parser. |
| **DNS Rebinding Data Exfiltration** | 8.2 (High) | **2.2 (Low)** | Mitigated via Host header enforcement. |
| **Command-Line Token Snooping** | 9.2 (Critical) | **1.0 (Negligible)** | Mitigated via in-memory Stdio pipe. |

---

## 5. Summary & Implementation Prerequisites

The Step 10.1 review establishes that the Hybrid Architecture is robust against local privilege boundaries, network rebinding, and frontend token exfiltration. 

The implementation phase (Step 11+) can proceed safely provided that:
1. `auth_token` generation and loopback HTTP client dispatching reside strictly within the Tauri Rust codebase.
2. Windows `CREATE_SUSPENDED` and Job Object logic are implemented before executing sidecar threads.
3. The Stdio framing parser adheres to the 4096-byte line limit.
