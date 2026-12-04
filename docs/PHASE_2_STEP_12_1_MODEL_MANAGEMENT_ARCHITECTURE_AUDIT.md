# Phase 2 / Step 12.1: Model Management Architecture Audit

**Project:** Aira AI  
**Role:** Senior Desktop, Rust & AI Systems Architect  
**Date:** November 29, 2026  
**Status:** COMPLETE / READ-ONLY AUDIT  
**Scope:** Architecture evaluation for Model Discovery, Management, and Switching without code modifications.

---

## 1. Executive Summary

A comprehensive, read-only architectural audit was conducted on the Aira AI codebase across the backend (Python FastAPI sidecar), desktop IPC host (Tauri 2 / Rust), and frontend (React 19 / TypeScript) to establish the technical foundation for **Model Management and Switching**.

### High-Level Verdict:
The application has strong existing abstractions (`BaseLLMProvider`, `OllamaProvider`, `ChatRequest.model`, `Message.model`, and Rust-mediated HTTP/SSE forwarding). Crucially, `OllamaProvider.list_available_models()` is **already implemented**, and `ChatRequest` already supports an optional `model` override. However, the path from React through Tauri IPC to the FastAPI sidecar currently lacks:
1. A dedicated REST route to query installed models (`GET /api/v1/models`).
2. Inclusion of the optional `model` field in the Rust `start_chat_stream` IPC command payload.
3. Model selector UI components and client state in React.

Implementing model management requires **zero database schema migrations**, **zero changes to the Job Object/process supervisor**, and **zero credential leaks** to WebView2.

---

## 2. Classification of Existing Architecture Findings

Each capability has been verified against the current codebase:

| Component / Capability | Status | Source Location | Description |
| :--- | :---: | :--- | :--- |
| **`OllamaProvider` streaming & generation** | **VERIFIED** | `backend/app/services/ollama.py:54-148` | Fully functional local streaming from `POST /api/chat`. Accepts optional `model` override. |
| **Installed-model discovery in Ollama** | **VERIFIED** | `backend/app/services/ollama.py:42-52` | `list_available_models()` queries `GET /api/tags` with a 3.0s timeout and returns list of installed tags. |
| **`BaseLLMProvider` contract** | **VERIFIED** | `backend/app/services/provider.py:38-50` | Defines `generate_stream(...)` taking `model: Optional[str] = None`. |
| **`MockLLMProvider` test double** | **VERIFIED** | `backend/app/services/provider.py:53-98` | Deterministic canned responses for offline testability. Fully preserved. |
| **`ChatRequest` API model field** | **VERIFIED** | `backend/app/schemas/message.py:16-22` | Schema defines `model: Optional[str] = Field(None, max_length=100)`. |
| **`Message` DB model column** | **VERIFIED** | `backend/app/models/message.py:46` | Column `model: Mapped[str | None] = mapped_column(String(100), nullable=True)` already persists model used. |
| **Backend REST endpoint for model listing** | **NOT IMPLEMENTED** | `backend/app/api/v1/router.py` | No route exists (`/api/v1/models`) exposing `list_available_models()`. |
| **Runtime active model configuration** | **VERIFIED** | `backend/app/core/config.py:108-114` | Configured via `AIRA_OLLAMA_MODEL` (default: `qwen2.5:3b`) in `Settings`. |
| **Tauri Rust-mediated HTTP proxy** | **VERIFIED** | `frontend/src-tauri/src/ipc.rs:22-72` | `send_http_request` forwards authenticated requests to loopback sidecar. |
| **Tauri `start_chat_stream` model parameter** | **NOT IMPLEMENTED** | `frontend/src-tauri/src/ipc.rs:75-155` | Command currently accepts `(conversation_id, content, client_message_id)`. Omit `model`. |
| **Frontend Model Selector State & UI** | **NOT IMPLEMENTED** | `frontend/src/App.tsx` | UI displays brand header and status dot; no model dropdown, settings modal, or active model state. |
| **Database Conversation Default Model** | **NOT IMPLEMENTED** | `backend/app/models/conversation.py` | `Conversation` stores `profile_id`, `title`, `is_pinned`, but not a conversation-level default model. |

---

## 3. Current Provider & Model Selection Flow

### 3.1 Provider Selection Flow (Application Startup)
```
Environment Variable: AIRA_LLM_PROVIDER
          │
          ├── "ollama" ──> get_llm_provider() ──> OllamaProvider(base_url, default_model, timeout)
          └── "mock"   ──> get_llm_provider() ──> MockLLMProvider()
```
- Implemented in `backend/app/services/provider.py:104-124`.
- Lazy singleton initialized on first access.
- Controlled strictly via environment variables/settings; safe against unintended remote network calls.

### 3.2 Model Selection Flow (Per-Message Request)
```
React ChatInput.tsx (handleSendMessage)
          │ (Omit model parameter)
          ▼
Tauri IPC: start_chat_stream(conversation_id, content, client_message_id)
          │ (Hardcoded JSON payload without "model")
          ▼
POST /api/v1/conversations/{id}/messages
          │ ChatRequest schema receives payload.model = None
          ▼
messages.py: event_generator()
          │ provider.generate_stream(..., model=payload.model)
          ▼
OllamaProvider.generate_stream(...)
          │ target_model = model if model and model != "mock-model" else self.default_model
          ▼
Ollama Service (http://127.0.0.1:11434/api/chat)
          │ Invoked with target_model = "qwen2.5:3b"
```
**Key Finding:** Because `frontend/src-tauri/src/ipc.rs` does not include `model` in the JSON serialization, any client-side model choice is currently dropped before reaching FastAPI.

---

## 4. Installed-Model Discovery Capability

### 4.1 Current Backend Capability
`OllamaProvider.list_available_models()` in `backend/app/services/ollama.py` already executes:
```python
async with httpx.AsyncClient(timeout=httpx.Timeout(3.0)) as client:
    resp = await client.get(f"{self.base_url}/api/tags")
    if resp.status_code == 200:
        data = resp.json()
        return [m.get("name", "") for m in data.get("models", []) if m.get("name")]
```
- Queries the local loopback port only (`http://127.0.0.1:11434`).
- Non-blocking with 3.0s timeout.
- Fails closed: returns empty list `[]` on error or when Ollama is offline.
- Tested live: returned `['qwen2.5:3b']`.

### 4.2 Missing Bridge to UI
While the provider method exists:
1. `BaseLLMProvider` does not declare `list_available_models()` in its abstract interface (only `OllamaProvider` implements it directly, while `MockLLMProvider` lacks it).
2. There is no API route in FastAPI to expose model discovery.
3. There is no client method in `frontend/src/api/client.ts` to request models.

---

## 5. Security & Privacy Analysis

### 5.1 Threat Vector: Frontend Token Exposure
- **Current State:** The secret bootstrap bearer token (`X-Aira-Auth-Token`) and dynamic ephemeral port reside **exclusively in Rust memory** inside `SidecarSupervisor`. The React WebView2 runtime has zero access to them.
- **Model Management Requirement:** When React requests the list of installed models or selects a model, all communication MUST proceed through the existing Rust commands (`ipc::send_http_request` or a dedicated `ipc::list_models`). Under no circumstances should React connect directly to `127.0.0.1:11434` or the FastAPI port.

### 5.2 Threat Vector: Arbitrary Model Tag Injection / Model Spoofing
- **Risk:** An attacker or malicious input passing an arbitrary string in `model` (e.g. `../../etc/passwd` or uninstalled models).
- **Mitigation:**
  1. Input validation: `ChatRequest.model` regex validation `^[a-zA-Z0-9_.:-]+$` (max length 100).
  2. Model verification: If the requested model is not in the installed models list, either reject with HTTP 400 or safely fall back to `default_model` with a warning log.
  3. Strict loopback binding: Ollama base URL remains constrained to loopback by `Settings.validate_ollama_base_url`.

### 5.3 Threat Vector: Model Download / Exfiltration
- **Constraint:** Model switching must only allow selecting from **already installed** local models. It must never invoke Ollama's `POST /api/pull` or download external weights over the internet.

---

## 6. Required Changes for Model Management & Switching

### 6.1 Backend Changes
1. **`backend/app/services/provider.py`:**
   - Add `async def list_available_models(self) -> list[str]` to `BaseLLMProvider` (defaulting to returning `[]`).
   - Implement `list_available_models()` on `MockLLMProvider` returning `["mock-model-v1", "mock-model-v2"]` for offline testing.
2. **`backend/app/api/v1/models.py` (New Endpoint):**
   - Create a router exposing `GET /api/v1/models`.
   - Response schema: `{"models": ["qwen2.5:3b"], "current_default": "qwen2.5:3b"}`.
   - Requires valid `X-Aira-Auth-Token` (protected by existing auth dependency).
3. **`backend/app/api/v1/router.py`:**
   - Register `models_router` under `/api/v1`.

### 6.2 Tauri / Rust Changes
1. **`frontend/src-tauri/src/ipc.rs`:**
   - Update `start_chat_stream` signature to accept `model: Option<String>`.
   - Include `"model": model` in the serialized JSON request body sent to the sidecar.
2. **HTTP Proxy Reuse:**
   - The new `GET /api/v1/models` route can immediately be called via existing `send_http_request("GET", "/api/v1/models", None)`. No new Rust commands required for model discovery.

### 6.3 Frontend Changes
1. **`frontend/src/types/index.ts`:**
   - Add interface `ModelsResponse { models: string[]; current_default: string; }`.
   - Update `ChatRequest` to allow specifying `model?: string | null`.
2. **`frontend/src/api/client.ts`:**
   - Add `async getModels(): Promise<ModelsResponse>` using `tauriRequest('GET', '/api/v1/models')` in desktop mode or `fetch` in web dev mode.
   - Update `streamChat` to pass `payload.model` to `invoke('start_chat_stream', { ..., model: payload.model })`.
3. **`frontend/src/App.tsx` & UI Components:**
   - Add state: `const [availableModels, setAvailableModels] = useState<string[]>([]);`
   - Add state: `const [selectedModel, setSelectedModel] = useState<string>('qwen2.5:3b');`
   - Fetch models on initial load alongside `checkHealth`.
   - Render a clean, dark-themed Model Selector Dropdown in the header or sidebar.
   - Pass `selectedModel` into `api.streamChat(..., { model: selectedModel, ... })`.

### 6.4 Database Changes
- **Genuine Necessity Assessment:** **NONE**.
- The `messages` table already contains the column:
  `model: Mapped[str | None] = mapped_column(String(100), nullable=True)`
- Every message already records the exact model tag that generated it.
- Storing a default per-conversation model is optional and not strictly required for MVP model switching; the client can supply the active model per generation, or we can use existing schemas without breaking migrations.

---

## 7. Recommended Implementation Sequence

```mermaid
flowchart TD
    StepA["Step 12.2: Backend Model Discovery Route<br/>(GET /api/v1/models & BaseLLMProvider contract)"] --> StepB["Step 12.3: Rust IPC Parameter Expansion<br/>(Update start_chat_stream to forward optional model)"]
    StepB --> StepC["Step 12.4: Frontend Model Selector UI & State<br/>(Dropdown in header + activeModel state in React)"]
    StepC --> StepD["Step 12.5: Full Verification & Automated Tests<br/>(Switching tests, offline mock fallback, regression check)"]
```

1. **Phase 2 / Step 12.2: Backend Provider Contract & API Route**
   - Update `BaseLLMProvider` and `MockLLMProvider`.
   - Create `backend/app/api/v1/models.py` with `GET /api/v1/models`.
   - Add unit tests in `backend/tests/test_api_models.py`.
2. **Phase 2 / Step 12.3: Tauri Rust IPC Expansion**
   - Add `model: Option<String>` to `ipc::start_chat_stream`.
   - Build and verify with `cargo check`.
3. **Phase 2 / Step 12.4: Frontend UI Integration**
   - Implement `api.getModels()` in `client.ts`.
   - Add model selector dropdown in `App.tsx` header.
   - Bind selector to `streamChat` payload.
4. **Phase 2 / Step 12.5: Verification & End-to-End Testing**
   - Verify model switching dynamically between mock models in test mode.
   - Verify selection of `qwen2.5:3b` in Ollama mode.
   - Verify message database records reflect the selected model.

---

## 8. Test Plan & Acceptance Criteria

### Test Plan
1. **Unit Test — Model Listing Route:**
   - Test `GET /api/v1/models` returns HTTP 200 with list of available models.
   - Test unauthenticated request is rejected with HTTP 401.
   - Test offline provider returns empty list or default without 500 crash.
2. **Integration Test — Model Selection in Chat Generation:**
   - Post message with `model="qwen2.5:3b"`; verify response generated and message record has `model="qwen2.5:3b"`.
   - Post message with `model="mock-model-v2"` (under mock provider); verify message record has `model="mock-model-v2"`.
3. **Tauri IPC Test:**
   - Execute `start_chat_stream` with a specific model parameter and verify sidecar receives `"model": "<name>"`.
4. **UI Regression Test:**
   - Vitest component test for Model Selector rendering and change event.
   - Dark theme consistency and mobile/desktop layout stability.

### Acceptance Criteria
- [ ] No bearer tokens, ports, or secrets exposed to React JavaScript.
- [ ] No network calls made outside loopback `127.0.0.1`.
- [ ] No automatic model downloading.
- [ ] `MockLLMProvider` remains fully functional for tests.
- [ ] All 129 backend pytest tests and 7 frontend vitest tests remain passing.

---

## 9. Files That Would Need Modification

| File Path | Purpose of Modification |
| :--- | :--- |
| `backend/app/services/provider.py` | Add `list_available_models` to `BaseLLMProvider` and `MockLLMProvider`. |
| `backend/app/api/v1/models.py` *(New)* | Expose `GET /api/v1/models` returning installed models and current default. |
| `backend/app/api/v1/router.py` | Register `models_router` under `/api/v1`. |
| `frontend/src-tauri/src/ipc.rs` | Accept `model: Option<String>` in `start_chat_stream` and serialize into JSON body. |
| `frontend/src/types/index.ts` | Add `ModelsResponse` type definition. |
| `frontend/src/api/client.ts` | Add `getModels()` API method; pass `model` in `streamChat` Tauri invoke. |
| `frontend/src/App.tsx` | Add model selector state, initial model fetch, and header UI dropdown. |
| `frontend/src/styles/app.css` | Style model selector dropdown matching dark theme aesthetics. |

---

## 10. Architectural Recommendation

### **Recommendation: READY FOR IMPLEMENTATION**

The existing system is exceptionally well-suited for model management. The foundational pieces (`ChatRequest.model`, `Message.model`, `OllamaProvider.list_available_models`, and authenticated loopback IPC) are already built and tested. Implementing model switching is a clean, low-risk extension requiring no database migrations or structural redesigns.
