# Aira AI: Complete Voice Pipeline Architecture
## Technical Reference, Inter-Process Communication, and Data Flow

**Document Version:** 1.0.0  
**Phase:** Phase 3 (Steps 13.1 – 13.9)  
**Security Classification:** Local Privacy-First Architecture  

---

## 1. System Overview

Aira AI combines a secure native Windows desktop host with an authenticated Python backend sidecar. Voice processing comprises three distinct local AI pipelines:

1. **Wake-Word Spotting (openWakeWord v0.6.0):**  
   Continuous background acoustic feature evaluation on CPU using ONNX Runtime. Evaluates 80ms frames against a rolling 2.5s volatile RAM buffer.
2. **Speech-to-Text (faster-whisper / CTranslate2):**  
   Converts spoken user audio to text in-memory via PyAV container decoding and INT8 quantized Whisper model inference.
3. **Text-to-Speech (Piper / eSpeak NG):**  
   Synthesizes assistant responses to WAV audio in-memory via subprocess pipes.
4. **Large Language Model (Ollama):**  
   Generates conversational responses locally using quantized GGUF models.

---

## 2. Process Architecture & IPC Security

```
┌─────────────────────────────────────────────────────────────┐
│                       Tauri 2 (Rust)                        │
│  - Application Window & Native Desktop Shell                │
│  - Sidecar Process Supervisor (Monitors PID, Restart)       │
│  - Authenticated IPC Proxy (Injects X-Aira-Auth-Token)      │
└──────────────┬──────────────────────────────▲───────────────┘
               │ Process Bootstrap            │ Authenticated Local
               │ & Health Checks              │ HTTP / SSE Requests
               ▼                              │
┌─────────────────────────────────────────────┴───────────────┐
│                 Python FastAPI Sidecar                      │
│  - Bound to 127.0.0.1 (Dynamic Port)                        │
│  - Token Authentication Enforcement                         │
│  - Local Database (SQLite + WAL Mode)                       │
│  - InferenceCoordinator (Locks STT / LLM / TTS)             │
│  - openWakeWord / faster-whisper / Piper / eSpeak           │
└─────────────────────────────────────────────────────────────┘
```

---

## 3. End-to-End Sequence Diagram

```
User          Frontend (React)         FastAPI Sidecar       Ollama / Models
 │                   │                        │                     │
 │ "Hey Aira"        │                        │                     │
 ├──────────────────►│ AudioWorklet Frame     │                     │
 │                   ├───────────────────────►│ OpenWakeWord        │
 │                   │                        │ (score >= 0.50)     │
 │                   │◄───────────────────────┤ Trigger Event       │
 │ Audible Chime     │                        │                     │
 │◄──────────────────┤                        │                     │
 │                   │                        │                     │
 │ Speaks Query...   │ Audio Utterance Buffer │                     │
 ├──────────────────►├───────────────────────►│ InferenceCoordinator│
 │                   │                        │ .acquire("stt")     │
 │                   │                        │ faster-whisper      │
 │                   │◄───────────────────────┤ TranscriptionResult │
 │ Review Transcript │                        │                     │
 ├──────────────────►│ Confirmed Query        │                     │
 │                   ├───────────────────────►│ InferenceCoordinator│
 │                   │                        │ .acquire("llm")     │
 │                   │                        ├────────────────────►│
 │                   │◄───────────────────────┴── SSE Token Stream ─┤
 │ Displays Response │                        │                     │
 │                   │ Synthesize Request     │                     │
 │                   ├───────────────────────►│ InferenceCoordinator│
 │                   │                        │ .acquire("tts")     │
 │                   │                        │ Piper Neural TTS    │
 │                   │◄───────────────────────┤ SynthesisResult(WAV)│
 │ Play Response     │ Web Audio API          │                     │
 │◄──────────────────┤ (Microphone MUTED)     │                     │
 │                   │                        │                     │
```
