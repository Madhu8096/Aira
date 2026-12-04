# AIRA AI — PHASE 1.4 / STEP 10.1 SECURITY DESIGN REVIEW
# Hybrid IPC Security Architecture Deep-Dive & Control Validation

**Status:** REVISED & FULLY HARDENED SPECIFICATION  
**Author:** Principal Security Architect & Windows Systems Engineer  
**Date:** 2026-11-28  
**Scope:** In-depth security analysis and protocol specification for the hybrid IPC architecture across Tauri 2 (Rust core) and the Python FastAPI sidecar on Windows 11.

---

## 1. Executive Summary & Design Decisions

This review addresses all implementation-level details, security controls, and verification parameters required prior to beginning implementation of the Tauri-to-FastAPI hybrid IPC architecture.

### Key Architectural Resolutions:
1. **Zero Token Exposure to Frontend:** The ephemeral bearer authentication token is **never exposed** to the React / WebView2 JavaScript context. All communication between the frontend and sidecar is mediated exclusively through restricted Tauri commands (`tauri::command`) in the Rust host core.
2. **OS-Derived Parent PID Verification:** The Python sidecar queries Windows kernel APIs (`ntdll.dll!NtQueryInformationProcess` or `Toolhelp32Snapshot`) to independently resolve its true parent PID, comparing it against the handshake payload and refusing to proceed if mismatched.
3. **Rust Token Lifetime & Secure Memory Cleanup:** The 256-bit authentication token is generated via Windows CSPRNG (`BCryptGenRandom` / `ring::rand::SystemRandom`), held in a locked memory structure using the `secrecy` or `zeroize` crates, and scrubbed via `zeroize_on_drop` when the sidecar process exits.
4. **Framed Stdio Protocol & Channel Separation:** A strict newline-delimited, length-bounded (maximum 4096 bytes) single-line JSON framing protocol is established over redirected Stdio handles. `stdout` is strictly reserved for the single JSON handshake; all runtime diagnostics, stack traces, and framework logs are routed exclusively to `stderr` or rotating logfiles.
5. **Fail-Closed Bootstrap Behavior:** Any malformed, oversized (> 4096 bytes), timed-out (> 10s), or unauthenticated bootstrap message results in immediate process termination of the child sidecar.
6. **Windows Job Object & Handle Inheritance:** The child process is spawned with `CREATE_SUSPENDED`. The child handle is assigned to a `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` Job Object before `ResumeThread()`. Handle inheritance is explicitly disabled (`bInheritHandles = FALSE`) except for redirected standard IO pipe handles.
7. **End-to-End Streaming, Backpressure & Cancellation:** Rust consumes the FastAPI SSE stream (`reqwest` chunk stream), manages backpressure by pacing events to the WebView via `app_handle.emit()`, and supports idempotent cancellation with a realistic, measurable SLA:
   - Cancellation signal reception & acknowledgment: **< 150ms**
   - Inference worker thread termination & SQLite commit: **< 1500ms**

---

## 2. Mandatory Security Evaluations & Deep-Dive Specifications

### 2.1 Frontend Token Exposure Analysis & Proxy Architecture

| Architecture Variant | Token Exposure | Threat Vectors | Assessment |
| :--- | :--- | :--- | :--- |
| **Option A: Direct Frontend HTTP (`fetch`)** | **Exposed to JS** (Token stored in JS memory / state) | Any XSS, malicious npm dependency, devtools console injection, or DOM-based inspection can steal the token and invoke unrestricted endpoints. | **REJECTED** (High Risk) |
| **Option B: Tauri Host as Restricted IPC Proxy** | **Zero Exposure** (Token resides strictly in Rust core memory) | WebView2 JavaScript invokes strictly typed Tauri commands (`tauri::command`). Rust core appends `X-Aira-Auth-Token` to loopback requests. | **RECOMMENDED** (Least Privilege) |
| **Option C: Custom Protocol Scheme / Local Proxy** | **Zero Exposure** (Cookies / internal headers) | Requires complex custom URI handler registrations (`aira://`) and potential caching/MIME-type complications. | **OVER-ENGINEERED** |

#### Rust Core Proxy Flow:
```mermaid
sequenceDiagram
    autonumber
    participant UI as React UI (WebView2 Context)
    participant Core as Tauri 2 Rust Core (Process Boundary)
    participant Sidecar as Python FastAPI (127.0.0.1:DynamicPort)

    Note over UI,Core: Strict Tauri IPC Boundary (Token Absent in JS)
    UI->>Core: invoke("send_message", {conv_id, content, client_msg_id})
    Note over Core: Rust retrieves token from protected memory (ZeroizeOnDrop)
    Core->>Sidecar: POST /api/v1/conversations/{id}/messages/stream\nHeaders: X-Aira-Auth-Token: <SECRET_IN_RUST_ONLY>\nBody: {content, client_message_id}
    loop SSE Stream Relay (with Backpressure Handling)
        Sidecar-->>Core: SSE Event (text/event-stream chunks)
        Core-->>UI: app_handle.emit("chat_stream_chunk", {event_data})
    end
```
- **Trust Boundary Enforcement:** The WebView2 execution sandbox does not have access to the bearer token, filesystem paths, or the backend port. If an attacker achieves arbitrary code execution inside WebView2, they cannot forge arbitrary HTTP requests to the sidecar with valid credentials or access endpoints not exposed as Tauri commands.

---

### 2.2 Rust Token Storage, Lifetime, and Secure Cleanup

1. **Generation:** Generated at application startup in Rust using `ring::rand::SystemRandom` or `BCryptGenRandom` to create 32 bytes (256 bits) of cryptographic entropy, encoded as a 64-character lowercase hexadecimal string.
2. **Storage:** Stored in native Rust memory inside a wrapper type decorated with `Zeroize` and `ZeroizeOnDrop` (from the `zeroize` crate):
   ```rust
   use secrecy::{SecretString, ExposeSecret};
   use zeroize::{Zeroize, ZeroizeOnDrop};

   #[derive(Zeroize, ZeroizeOnDrop)]
   pub struct SidecarAuthToken(String);
   ```
3. **Lifetime:** Bound to the lifecycle of the active child sidecar process.
4. **Secure Invalidation & Cleanup:**
   - When the sidecar terminates, crashes, or shuts down, the token is dropped.
   - The memory buffer backing the token is securely overwritten with zeros (`std::ptr::write_volatile` / `Zeroize`) before memory is reclaimed.
   - When a new sidecar is spawned, a fresh CSPRNG token is generated. Reusing old tokens across process restarts is strictly prohibited.

---

### 2.3 OS-Derived Parent PID Verification & Stdio Bootstrap

To prevent a spoofed handshake where a rogue process launches `aira-backend.exe` directly and passes a false `parent_pid` via Stdin:

1. **OS-Derived Parent PID Query:**
   The Python sidecar does not merely trust `"parent_pid"` from the JSON payload. Instead, it queries the Windows kernel to find the true process that created it:
   ```python
   import ctypes
   from ctypes import wintypes

   class PROCESS_BASIC_INFORMATION(ctypes.Structure):
       _fields_ = [
           ("Reserved1", ctypes.c_void_p),
           ("PebBaseAddress", ctypes.c_void_p),
           ("Reserved2", ctypes.c_void_p * 2),
           ("UniqueProcessId", ctypes.c_void_p),
           ("InheritedFromUniqueProcessId", ctypes.c_void_p),
       ]

   def get_actual_parent_pid() -> int:
       ntdll = ctypes.WinDLL("ntdll.dll")
       kernel32 = ctypes.WinDLL("kernel32.dll")
       h_proc = kernel32.GetCurrentProcess()
       pbi = PROCESS_BASIC_INFORMATION()
       ret_len = wintypes.ULONG()
       status = ntdll.NtQueryInformationProcess(
           h_proc, 0, ctypes.byref(pbi), ctypes.sizeof(pbi), ctypes.byref(ret_len)
       )
       if status != 0:
           raise RuntimeError(f"NtQueryInformationProcess failed with status {status}")
       return int(pbi.InheritedFromUniqueProcessId)
   ```
2. **Verification Condition:**
   `expected_parent_pid == get_actual_parent_pid()`
   If the PID from the Stdio handshake does not match the OS-derived parent PID, the sidecar writes an error to `stderr` and terminates immediately with `sys.exit(101)`.

3. **Message Framing & Stdio Protocol:**
   - **Transport:** Anonymous OS pipe redirected via `std::process::Stdio::piped()`.
   - **Framing:** **Single-line JSON** terminated by ASCII newline (`\n`).
   - **Maximum Buffer Size:** Exactly **4096 bytes** (4 KB). Any line exceeding 4096 bytes triggers an immediate buffer overflow error and process abort.
   - **Startup Timeout:**
     - Child read timeout on Stdin: **5.0 seconds**.
     - Host read timeout on Child Stdout: **10.0 seconds**.

4. **Stdout / Stderr Separation:**
   - **Stdout Rule:** Python sidecar stdout is reserved **strictly and exclusively** for the single `READY` handshake JSON frame:
     `{"protocol_version": "1.0", "status": "READY", "port": 54321, "sidecar_pid": 67890}\n`
   - **Stderr Rule:** All Python framework logs (Uvicorn, FastAPI), library outputs, and tracebacks are routed to `stderr` or directly to an internal rotating file log (`aira_backend.log`).
   - `PYTHONUNBUFFERED=1` is injected into the child process environment.

5. **Fail-Closed Malformed Behavior:**
   - If the Stdin message is malformed JSON, missing fields, or protocol version mismatch: Sidecar calls `sys.exit(102)`.
   - If the Host reads malformed JSON or times out (> 10s): Host kills child process via `TerminateJobObject()` and flags the backend engine as failed.

---

### 2.4 Loopback Security, Origin Validation, and CSRF Protection

1. **Exclusive Loopback Binding:**
   The sidecar binds exclusively to `127.0.0.1:0`. It refuses to bind to `0.0.0.0` or external interface adapters.
2. **Host Header Validation:**
   FastAPI ASGI middleware validates:
   `request.headers.get("host") in (f"127.0.0.1:{assigned_port}", f"localhost:{assigned_port}")`
   Requests with forged or external host headers are rejected with `HTTP 400 Bad Request` prior to routing, defeating DNS Rebinding.
3. **Origin & CORS Lockdown:**
   - CORS middleware configured with `allow_origins=[]` (empty list; no wildcards).
   - Browser cross-origin requests trigger CORS failure.
   - Requests mediated by the Tauri Rust core use native HTTP (`reqwest`) without a browser `Origin` header, bypassing browser CORS while preventing browser-based CSRF attacks.
4. **Unauthorized Local Process Access:**
   Any unauthorized local software on the machine that attempts to port-scan loopback and issue requests without the 256-bit `X-Aira-Auth-Token` receives an immediate `HTTP 401 Unauthorized` via constant-time comparison (`secrets.compare_digest`).

---

### 2.5 Windows Job Object & Handle Inheritance Hardening

1. **Job Object Creation & Assignment:**
   ```rust
   // Native Windows Job Object Configuration
   let job = CreateJobObjectW(null, null)?;
   let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = zeroed();
   info.BasicLimitInformation.LimitFlags = 
       JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | 
       JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION;
   SetInformationJobObject(job, JobObjectExtendedLimitInformation, &info, ...)?;
   ```
2. **Elimination of Spawn Race Conditions:**
   - To eliminate the millisecond window where a parent crash could leave a child running before Job assignment, the child is created with the `CREATE_SUSPENDED` flag (`0x00000004`).
   - The Rust core assigns the child handle to the Job Object *before* calling `ResumeThread()`.
   - If Job assignment fails for any reason, the suspended process is immediately terminated via `TerminateProcess` and never allowed to execute.
3. **Handle Inheritance Restrictions:**
   The child process is created with `bInheritHandles = FALSE`. Only the specific handles for redirected `stdin`, `stdout`, and `stderr` pipes are made inheritable via `STARTUPINFOEX` and `LPPROC_THREAD_ATTRIBUTE_LIST`, preventing security token handle leakage.
4. **Crash Cleanup:**
   When the Tauri parent process crashes, hangs, or is killed in Task Manager, the Windows kernel closes the last handle to the Job Object, immediately and unconditionally terminating the Python sidecar.

---

### 2.6 Server-Sent Events (SSE), Backpressure, and Measurable Cancellation SLA

1. **Tauri Rust-to-WebView Streaming Event Relay:**
   - The React frontend does not open a direct `EventSource` to the sidecar.
   - The React frontend invokes a Tauri command: `invoke("start_chat_stream", { conv_id, content, client_message_id })`.
   - Rust initiates an HTTP POST request to the sidecar using `reqwest` and consumes the response as an asynchronous byte stream (`response.bytes_stream()`).
   - As each complete SSE event line (`data: {...}\n\n`) is parsed by Rust, it emits an event to the WebView:
     `app_handle.emit_to("main", "chat_token", event_payload)`.

2. **Backpressure & Buffer Management:**
   - If the WebView2 rendering pipeline slows down, Rust buffers incoming chunks in an in-memory bounded queue (maximum 256 events).
   - If the buffer limit is approached, Rust pauses pulling from the `reqwest` byte stream, causing TCP window exhaustion on the loopback socket, which in turn pauses the Python generator (natural TCP backpressure).

3. **Disconnect & Network Interruption Handling:**
   - If the WebView2 window reloads or closes, the Rust event emitter detects that the window is no longer listening.
   - Rust immediately drops the `reqwest` stream, severing the loopback TCP connection.
   - The Python FastAPI ASGI server detects the client TCP disconnect (`await request.is_disconnected()`), immediately cancels the underlying LLM generator task, and logs the stream as interrupted.

4. **Idempotent Cancellation Flow & SQLite Safety:**
   - User clicks "Stop" button in React UI.
   - UI invokes `invoke("cancel_chat_stream", { client_message_id })`.
   - Rust sends `POST /api/v1/conversations/{id}/messages/cancel` with `{"client_message_id": "..."}`.
   - Python locates the active task in its `ActiveStreamRegistry`, issues `task.cancel()`, and catches `asyncio.CancelledError`.
   - The partial response text generated up to that chunk is committed to SQLite inside an explicit database transaction with `status = 'interrupted'`.
   - Python responds with `HTTP 200 OK {"status": "cancelled", "tokens_generated": N}`.

5. **Measurable Cancellation SLA Test Criteria:**
   - **Signal Receipt SLA:** Rust cancel POST dispatched and received by FastAPI within **< 150ms**.
   - **Task Cancellation SLA:** FastAPI marks task as cancelled and returns 200 OK within **< 300ms**.
   - **Database Persistence SLA:** SQLite commits partial response with status `'interrupted'` within **< 500ms**.
   - **End-to-End Test Target:** From user click on "Stop" to UI reflecting interrupted state: **Total SLA < 1500ms** (accounting for local LLM token quantization step boundaries).

---

## 3. Explicit Trust Boundaries

```
[ UNTRUSTED ZONE: Local LAN, External Web, Other Windows User Accounts ]
       │  (Blocked by Windows User Access Controls & 127.0.0.1 binding)
       ▼
[ SEMI-TRUSTED ZONE: Other processes running under CURRENT Windows User ]
       │  (Blocked by Port 0 + 256-bit Token + Stdio Handshake)
       ▼
[ HOST TRUSTED ZONE: Tauri 2 Process (Rust Core) ]
       │  (Manages Auth Token in Rust memory only with ZeroizeOnDrop)
       │  (Mediates all WebView commands and streams)
       ▼
[ RESTRICTED IPC: Local Loopback Sockets with X-Aira-Auth-Token ]
       ▼
[ BACKEND TRUSTED ZONE: Python FastAPI Sidecar (Local SQLite WAL Engine) ]
```

---

## 4. Testable Acceptance Criteria

1. **Zero Secret in WebView:** Inspecting `window`, local storage, session storage, and network panel inside WebView2 DevTools confirms **zero occurrences** of `auth_token` or raw sidecar port numbers.
2. **OS Parent Verification:** Unit test proving that passing a forged `parent_pid` to the sidecar results in immediate exit code 101.
3. **Suspended Spawn & Job Assignment:** Verification that `aira-backend.exe` is assigned to the Job Object before thread resumption.
4. **Unauthenticated Access Rejection:** Verification that HTTP requests without `X-Aira-Auth-Token` return HTTP 401 within 5ms.
5. **DNS Rebinding Resistance:** Submitting `Host: evil.com` receives HTTP 400 Bad Request.
6. **Orphan Cleanup Verification:** Running `taskkill /F /IM aira-ai.exe` results in the immediate death of `aira-backend.exe` verified by PID query within 500ms.
7. **Stream Abort Verification:** Submitting a cancel request halts the token stream and verifies partial message persistence in SQLite with status `'interrupted'` within 1500ms.
