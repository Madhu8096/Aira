# AIRA AI — PHASE 1.4 / STEP 10 ARCHITECTURE SPECIFICATION
# Secure Desktop-to-Sidecar IPC Architecture Design

**Status:** APPROVED DESIGN SPECIFICATION  
**Author:** Principal Security Architect & Systems Engineer  
**Date:** 2026-11-28  
**Scope:** Design-only evaluation and specification for inter-process communication between Tauri 2 (Rust core) and Python FastAPI sidecar on Windows 11.

---

## 1. Executive Summary & Design Context

Aira AI operates as a local-first, privacy-focused desktop assistant. The execution environment consists of:
- **Frontend / Host Process:** Tauri 2 desktop shell running Rust core with an isolated Microsoft Edge WebView2 rendering React/TypeScript.
- **Backend / Engine Process:** A local Python FastAPI sidecar service orchestrating SQLite WAL persistence, local/private LLM execution, memory management, and background tasks.
- **Primary Target OS:** Windows 11 Enterprise/Pro (64-bit).

Because both processes execute locally under the user's OS session without cloud brokering, the Inter-Process Communication (IPC) mechanism represents a critical security boundary. An insecure IPC channel would allow unauthorized processes running under the same user session or network namespace to impersonate the frontend, inspect conversations, execute tool actions, or tamper with the SQLite database.

This document evaluates the architectural candidates, details the recommended hybrid communication architecture, and specifies protocols for handshake, authentication, message streaming, lifecycle management, and failure recovery.

---

## 2. Evaluation of Architectural Candidates

We analyze three IPC paradigms against Windows 11 platform constraints, security boundaries, throughput requirements for streaming LLM tokens, and developer maintainability.

### Candidate A: Loopback HTTP/WebSocket with Ephemeral Bearer Authentication
- **Mechanism:** Python binds to `127.0.0.1` on a dynamically assigned OS port (`port 0`). Tauri launches Python with an ephemeral cryptographic secret passed via standard input or protected command-line descriptor. All requests/WebSockets must supply this token in custom headers.
- **Pros:** Native FastAPI/Starlette support; excellent cross-language tooling; native Server-Sent Events (SSE) and WebSocket support; straightforward debugging in development.
- **Cons:** Any non-sandboxed process running under any user on the machine can connect to `127.0.0.1:PORT` and probe endpoints. Susceptible to port scanning, local brute-forcing, and DNS rebinding attacks if Host header validation is neglected. Windows Defender Firewall may trigger interactive alert popups on certain port bindings depending on group policies.

### Candidate B: Windows Named Pipes with Restrictive Security Descriptors (SDDL)
- **Mechanism:** Python and Rust communicate over `\\.\pipe\aira-ipc-<UUID>`. Windows kernel validates client tokens against an explicit Security Descriptor Definition Language (SDDL) Access Control List (ACL) permitting only the exact user SID.
- **Pros:** True OS-level access control. Completely invisible to network adapters and port scanners; bypasses Windows Defender Firewall entirely; allows server impersonation validation (`GetNamedPipeClientProcessId`).
- **Cons:** Standard ASGI frameworks (FastAPI/Uvicorn) have poor native support for Named Pipes on Windows without complex `asyncio` transport overrides. Streaming protocols over raw duplex pipes require custom framing (length-prefixing or chunked frames) and multiplexing logic.

### Candidate C: The Recommended Hybrid Architecture
- **Mechanism:**
  1. **Control & Bootstrap Channel (Named Pipe / Stdio Pipe):** Tauri initiates Python with bidirectional anonymous standard input/output pipes or a private Named Pipe locked with a strict SDDL ACL (`D:(A;;GA;;;OW)`). This channel carries the initialization handshake, ephemeral secret exchange, and process lifecycle heartbeats.
  2. **Data & Streaming Channel (Strictly-Authenticated Loopback REST/SSE):** Once bootstrapped, Python binds to a randomized loopback port on `127.0.0.1`. Every HTTP request and SSE stream requires mutual authentication:
     - Ephemeral high-entropy bearer token in custom header (`X-Aira-Auth-Token`).
     - Loopback origin verification and strict `Host: 127.0.0.1:<PORT>` validation (defeating DNS rebinding).
     - Ephemeral process ID validation to ensure connections originate strictly from the Tauri host PID.
- **Justification:** Combines the strict OS-level access control of Windows pipes during the bootstrap and secret negotiation phase with the rich, battle-tested FastAPI ecosystem for SSE streaming, Pydantic validation, and OpenAPI contracts.

---

## 3. High-Level Architecture Diagram

```mermaid
flowchart TD
    subgraph Tauri_Host ["Tauri 2 Native Host (aira-ai.exe)"]
        UI["WebView2 Frontend (React)"]
        IPC_Bridge["Tauri Rust Core IPC Bridge"]
        Proc_Mgr["Sidecar Process Manager"]
        Token_Gen["Cryptographic CSPRNG Token Generator"]
    end

    subgraph OS_Boundary ["Windows 11 OS Kernel Boundary"]
        Stdio_Pipes["Restricted Stdio / SDDL Named Pipe"]
        Loopback["Loopback Interface (127.0.0.1:RandomPort)"]
    end

    subgraph Python_Sidecar ["Python FastAPI Sidecar (aira-backend.exe)"]
        ASGI["Uvicorn / FastAPI ASGI Core"]
        Auth_MW["Sidecar Security Middleware"]
        SSE_Engine["SSE Streaming Engine"]
        DB_Layer["SQLite WAL + SQLModel Repositories"]
    end

    UI -->|"Tauri Internal IPC (Invoke/Events)"| IPC_Bridge
    Proc_Mgr -->|"1. Spawn Process with Stdio Pipe"| Stdio_Pipes
    Token_Gen -->|"2. Transmit Ephemeral Secret"| Stdio_Pipes
    Stdio_Pipes -->|"3. Read Boot Config & Secret"| ASGI
    ASGI -->|"4. Bind Port 0 & Report Dynamic Port"| Stdio_Pipes
    Stdio_Pipes -->|"5. Handshake Complete"| Proc_Mgr
    IPC_Bridge -->|"6. Authenticated REST / SSE (X-Aira-Auth-Token)"| Loopback
    Loopback --> Auth_MW
    Auth_MW -->|"Verify Token, Origin, Host"| SSE_Engine
    SSE_Engine --> DB_Layer
```

---

## 4. Detailed Component Design

### 4.1 Ephemeral Secret Lifecycle Management

```mermaid
sequenceDiagram
    autonumber
    participant Host as Tauri Rust Core (Process Manager)
    participant Pipe as Anonymous Stdio Pipe
    participant Sidecar as Python FastAPI Sidecar

    Note over Host: Startup Initialization
    Host->>Host: Generate 256-bit CSPRNG Secret (Token_A)
    Host->>Host: Generate Unique Session UUID
    Host->>Sidecar: Spawn `aira-backend.exe` (Stdio Redirected)
    Host->>Pipe: Write JSON Handshake Payload to Stdin:\n{"auth_token": "Token_A", "session_id": "UUID", "parent_pid": 1234}
    Host->>Pipe: Flush & Close Stdin Write Handle (or keep heartbeat)

    Note over Sidecar: Boot & Verification
    Sidecar->>Pipe: Read Handshake from Stdin
    Sidecar->>Sidecar: Store Token_A in Secure Memory (ctypes / in-process only)
    Sidecar->>Sidecar: Bind Loopback `127.0.0.1:0` (OS Assigns Free Port)
    Sidecar->>Pipe: Write Handshake Response to Stdout:\n{"status": "READY", "port": 54321, "sidecar_pid": 5678}
    Sidecar->>Pipe: Flush Stdout

    Note over Host: Endpoint Discovery & Verification
    Host->>Pipe: Read JSON from Sidecar Stdout
    Host->>Host: Verify sidecar_pid and record port 54321
    Host->>Sidecar: GET http://127.0.0.1:54321/api/v1/health\nHeaders: X-Aira-Auth-Token: Token_A
    Sidecar-->>Host: 200 OK {"status": "healthy"}
    Note over Host,Sidecar: IPC Channel Ready for Encrypted/Authenticated Traffic
```

#### Token Security Specifications:
1. **Entropy:** 256-bit cryptographically secure pseudorandom token generated via `ring::rand::SystemRandom` or `windows::Win32::Security::Cryptography::BCryptGenRandom`.
2. **Transmission:** Passed strictly over in-memory redirected pipes. Never passed via command-line arguments (which are readable by any process via `NtQueryInformationProcess(ProcessCommandLineInformation)` or `Get-CimInstance Win32_Process`).
3. **Storage:** Stored in memory only. Never written to disk, SQLite, logs, `.env`, or temporary files.
4. **Invalidation:** Automatically invalidated on sidecar exit or host restart. The sidecar process terminates immediately if its parent process dies or if standard input closes.

---

### 4.2 Endpoint Discovery & Anti-Spoofing Protocol

To prevent malicious local software from pre-binding ports or spoofing the backend:
1. **Dynamic Port Binding (`Port 0`):** The sidecar requests port `0` from the OS network stack (`bind(("127.0.0.1", 0))`). The Windows kernel allocates an ephemeral unreserved port dynamically.
2. **Parent Process Verification:** The sidecar inspects its parent PID via `GetProcessId` and verifies that the calling process matches the expected parent handle before accepting incoming network requests.
3. **Mutual Handshake Acknowledgment:** The frontend does not trust any port until it receives the structured JSON response through the redirected standard output pipe.
4. **Host and Origin Enforcement Middleware:**
   ```python
   # Sidecar security middleware check
   async def security_middleware(request: Request, call_next):
       # 1. Reject non-loopback clients
       if request.client.host not in ("127.0.0.1", "::1"):
           return JSONResponse(status_code=403, content={"error": "Forbidden: Non-loopback"})
       
       # 2. Prevent DNS Rebinding: Host header must strictly match 127.0.0.1 or localhost
       host_header = request.headers.get("host", "")
       if not (host_header.startswith("127.0.0.1:") or host_header.startswith("localhost:")):
           return JSONResponse(status_code=400, content={"error": "Invalid Host Header"})

       # 3. Require valid auth token on all non-health routes
       if request.url.path != "/health":
           auth_token = request.headers.get("X-Aira-Auth-Token")
           if not auth_token or not hmac.compare_digest(auth_token, EXPECTED_TOKEN):
               return JSONResponse(status_code=401, content={"error": "Unauthorized"})

       return await call_next(request)
   ```

---

### 4.3 Streaming Protocol and Cancellation Architecture

```mermaid
sequenceDiagram
    autonumber
    participant UI as React UI (WebView2)
    participant Core as Tauri Rust Core
    participant Sidecar as FastAPI SSE Endpoint
    participant Agent as LLM Inference Agent

    UI->>Core: invoke("send_chat_message", {conv_id, content, client_msg_id})
    Core->>Sidecar: POST /api/v1/conversations/{id}/messages/stream\nHeaders: X-Aira-Auth-Token, X-Request-ID\nBody: {content, client_message_id}
    Sidecar->>Agent: Spawn background Task(client_msg_id)
    
    loop Token Generation
        Agent-->>Sidecar: Token Chunk
        Sidecar-->>Core: SSE Event: message_start / message_delta
        Core-->>UI: emit("chat_delta", {chunk})
    end

    alt User Clicks Stop Button
        UI->>Core: invoke("cancel_generation", {client_msg_id})
        Core->>Sidecar: POST /api/v1/conversations/{id}/messages/cancel\nHeaders: X-Aira-Auth-Token\nBody: {client_message_id}
        Sidecar->>Agent: abort_task(client_msg_id)
        Sidecar-->>Core: SSE Event: message_aborted
        Core-->>UI: emit("chat_aborted")
    else Generation Completes
        Agent-->>Sidecar: Finished
        Sidecar-->>Core: SSE Event: message_complete
        Core-->>UI: emit("chat_complete")
    end
```

#### Protocol Details:
- **Streaming Format:** W3C Server-Sent Events (`text/event-stream`) over HTTP/1.1 with persistent TCP connection and `Transfer-Encoding: chunked`.
- **Cancellation Guarantee:** Every streaming message carries a client-generated idempotent `client_message_id`. Cancellation sends a dedicated cancel POST request containing this ID. The sidecar maintains an in-memory task registry mapping `client_message_id` to the active `asyncio.Task`, allowing immediate cancellation of the generation generator.

---

### 4.4 Process Lifecycle, Crash Recovery, and Heartbeats

1. **Job Objects for Automatic Process Cleanup:**
   On Windows, orphaned background processes are a major reliability and security issue. When Tauri launches `aira-backend.exe`, it assigns the process to a Windows **Job Object** configured with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`. If `aira-ai.exe` terminates, crashes, or is killed via Task Manager, the Windows kernel automatically terminates the Python sidecar process immediately.
2. **Reverse Watchdog (Stdin EOF):**
   The Python sidecar runs an asynchronous reader thread on `sys.stdin`. When the parent process closes the handle or dies, `stdin.read()` returns EOF (`0 bytes`). Upon detecting EOF, the sidecar triggers a clean shutdown, flushing SQLite WAL checkpoints and exiting within 1.5 seconds.
3. **Crash Recovery & Re-attachment:**
   If the Python sidecar crashes unexpectedly while the Tauri application is active:
   - Tauri's process monitor catches the child process exit event.
   - Tauri generates a new cryptographic ephemeral token (`Token_B`).
   - Tauri increments a bounded backoff retry counter (maximum 3 restarts within 60 seconds).
   - Tauri re-launches the sidecar, executes the handshake, updates the in-memory endpoint port, and emits a notification to the React frontend.
   - If the crash limit is exceeded, the application locks into a safe "Engine Stopped" diagnostic state with an option for the user to view diagnostics or restart manually.

---

### 4.5 Request Validation, Schema Versioning, and Replay Protection

1. **Schema Versioning:**
   All routes are versioned explicitly (`/api/v1/...`). API payloads use Pydantic v2 schemas configured with `extra = "forbid"` to reject unexpected attributes.
2. **Request IDs & Idempotency:**
   Every mutating request includes an `X-Request-ID` UUIDv4. Idempotent requests (such as message submissions with `client_message_id`) check the database repository to ensure network glitches do not cause duplicate message insertion or repeated LLM calls.
3. **Payload Size & Rate Limits:**
   - **Maximum JSON Payload Size:** 10 MB (enforced via ASGI middleware).
   - **Maximum Message Content:** 64,000 characters per message.
   - **Local Rate Limiting:** 60 requests per second per IP (`127.0.0.1`), preventing runaway loops or resource exhaustion from buggy frontend plugins.

---

## 5. Logging, Diagnostics, and Secret Masking

1. **Sanitized Diagnostics:**
   Log formatters strip all values corresponding to sensitive keys (`X-Aira-Auth-Token`, `Authorization`, `token`, `secret`, `api_key`).
2. **Prompt Privacy:**
   Chat prompts and generated text are logged only at `TRACE` level in dedicated developer builds and are never emitted in release binaries.
3. **Audit Trails:**
   Database restore and schema recovery logs record timestamps, checksums, and execution status, without storing message content.

---

## 6. Implementation Acceptance Criteria

1. **Zero Plaintext Token on Disk or Command Line:** Verification via Process Explorer / PowerShell confirming `aira-backend.exe` command line contains no secrets.
2. **Loopback Only:** Sidecar refuses to bind to `0.0.0.0` or external network adapters.
3. **Fail-Closed Authentication:** Any request lacking the correct `X-Aira-Auth-Token` receives HTTP `401 Unauthorized`.
4. **DNS Rebinding Proof:** Requests with forged Host headers (e.g., `Host: attacker.com`) are rejected with HTTP `400 Bad Request`.
5. **Clean Orphan Termination:** Terminating `aira-ai.exe` via Task Manager results in immediate kernel termination of `aira-backend.exe` within 500ms via Job Object.
6. **Graceful Stream Abort:** User cancellation halts generation within 200ms and commits partial response without database corruption.

---

## 7. Open Questions & Technical Risks

1. **Windows SmartScreen / Antivirus Heuristics:**
   Spawning a Python backend binary from a Tauri host can occasionally trigger heuristic false-positives in third-party antivirus software. The production packaging must digitally sign both `aira-ai.exe` and `aira-backend.exe` with a valid Authenticode certificate.
2. **High-DPI / Multi-Window Scaling:**
   If multiple application windows are opened in future versions, they must route through the central Tauri Rust Core bridge rather than opening separate direct connections to the sidecar.
3. **Python Packaging Footprint:**
   PyInstaller or PyOxidizer compilation must package the minimal standard library and wheels to ensure quick cold-boot times (< 1.2s on standard NVMe drives).
