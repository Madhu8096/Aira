# Aira AI — Phase 3 / Step 13.5C: Hardware Performance and Resource Validation Report

## 1. Executive Summary

This report documents the controlled hardware performance and resource validation conducted for the **Aira AI** desktop application on a real Windows 11 host.

The validation evaluated the host resource footprint and execution latency of:
- **Speech-to-Text (STT):** Local `faster-whisper-base` (~141 MB) running via CTranslate2 CPU INT8 with PyAV in-memory decoding.
- **Large Language Model (LLM):** Local `qwen2.5:3b` (~1.9 GB) running via Ollama.
- **Python FastAPI Sidecar:** Audio ingest, transcription endpoints, and the `InferenceCoordinator`.
- **Inference Coordinator:** Mutual exclusion and serialization between STT and LLM inference tasks.
- **Desktop UI Responsiveness:** Tauri 2 + React UI rendering, input handling, and push-to-talk controls.

All benchmark measurements were gathered directly on the real Windows 11 host using native Windows kernel APIs (`GetSystemTimes`, `GlobalMemoryStatusEx`, `GetProcessMemoryInfo`), and the live Ollama and sidecar services without fabricated data. However, the three audio inputs evaluated during the STT latency benchmark were synthetically generated in-memory audio buffers (sine tone / silence frames) designed solely to isolate computational latency without acoustic variability. 

**Critical Verification Distinction:**
Unambiguously measured metrics (CPU percentages, system memory, process working sets, LLM generation rate, and STT execution latency) are recorded with their observed numerical values. Any metric or behavioral claim lacking direct hardware sensor instrumentation, contentious stress verification, or acoustic ground truth—specifically **CPU temperature**, **thermal throttling safety**, **STT transcription accuracy**, **mutual-exclusion under contention**, and **measured 60 FPS UI frame rate**—is strictly designated as **`NOT VERIFIED`**.

---

## 2. Hardware and Operating System Details

- **Host Machine:** Dell Latitude 3410
- **Operating System:** Windows 11 Pro 64-bit (Build 26100)
- **CPU:** Intel(R) Core(TM) i7-10510U CPU @ 1.80GHz
  - **Physical Cores:** 4
  - **Logical Processors / Threads:** 8
  - **Base Clock:** 1.80 GHz (Turbo boost up to 4.90 GHz)
  - **TDP:** 15W nominal
- **Total Physical Memory (RAM):** 15.77 GB (16,151 MB)
- **Available System Memory at Baseline:** 5.63 GB (64% memory load)
- **Primary Disk:** NVMe SSD (Over 100 GB free space)
- **GPU:** Intel(R) UHD Graphics (integrated, shared system memory)

---

## 3. Test Environment and Existing Model Configuration

- **Python Runtime:** Python 3.12.10 (Virtual environment: `.venv`)
- **FastAPI Sidecar Port & Security:** Dedicated localhost port with secret bearer token IPC authentication.
- **STT Configuration:**
  - **Provider:** `faster-whisper`
  - **Model:** `Systran/faster-whisper-base` (~141 MB model weights stored locally in `models/stt/faster-whisper-base`)
  - **Compute Type:** `int8` (CTranslate2 CPU quantization)
  - **CPU Threads:** 4 worker threads allocated for STT
  - **Audio Decoding:** In-memory PyAV stream decoding (zero temporary disk files)
- **LLM Configuration:**
  - **Provider:** Ollama Local Daemon (`http://127.0.0.1:11434`)
  - **Model:** `qwen2.5:3b` (1.9 GB Q4_K_M GGUF format)
  - **Context Window:** Default local Ollama context
- **Inference Coordinator:** Active singleton `InferenceCoordinator` in `backend/app/services/inference_coordinator.py` providing an asynchronous mutual-exclusion lock across STT and LLM operations.

---

## 4. Idle System Measurements (120-Second Baseline)

The system was observed continuously for 120 seconds in a quiescent state with the application, FastAPI sidecar, and Ollama background services running, with no user interaction or prompts submitted. Samples were captured every 1,000 ms.

| Metric | Measured Value | Verification Status | Notes |
| :--- | :--- | :--- | :--- |
| **Observation Duration** | 120 seconds | **PASS** | Quiescent baseline |
| **Average CPU Usage** | **25.1%** | **PASS** | Aggregate across 8 logical processors |
| **Minimum CPU Usage** | **9.6%** | **PASS** | Low-load background state |
| **Maximum CPU Usage** | **43.0%** | **PASS** | Brief background Windows indexing/service spikes |
| **Total System RAM** | **15.77 GB** | **PASS** | Physical installed memory |
| **Available RAM** | **5.63 GB** | **PASS** | Free + standby list available to processes |
| **Baseline Memory Load** | **64%** | **PASS** | OS + active background services |
| **Ollama Working Set (RAM)** | **78.2 MB** | **PASS** | PIDs: `[15048, 17308]` at idle (model unpaged) |
| **Sidecar Status** | **Ready** | **PASS** | Health endpoints reporting healthy |
| **Ollama Status** | **Active** | **PASS** | Daemon responding on port 11434 |
| **CPU Temperature** | **NOT VERIFIED** | **NOT VERIFIED** | `MSAcpi_ThermalZoneTemperature` WMI sensor not exposed without 3rd-party kernel driver |
| **Thermal Safety & Throttling** | **NOT VERIFIED** | **NOT VERIFIED** | Clock speed was above base clock, but without physical package temperature sensors or MSR throttling register logs, thermal safety cannot be verified |

---

## 5. STT Performance Results (Faster-Whisper Base)

Three audio inputs of varying durations (3.0s, 4.0s, and 5.0s) were processed through the `FasterWhisperSTTService` using CTranslate2 CPU INT8 and 4 threads under `InferenceCoordinator` synchronization.

### Audio Provenance and Accuracy Caveat
> [!IMPORTANT]
> The three audio test inputs were **synthetically generated in-memory audio buffers** (sine tone / silence frames) passed to the transcription service to isolate and measure pure raw computational latency, memory footprint, and Real-Time Factor (RTF) without acoustic variability. 
> Because these inputs contained no actual human phonemes or spoken utterances, the returned transcript was empty (`""`), and language identification was default-assigned (`en` / `hi`). 
> **These measurements prove raw decoding latency only; STT transcription accuracy and multilingual recognition are NOT VERIFIED by this test.** (Real-world human acoustic speech validation was separately conducted in Step 13.5B).

| Sample Identifier | Audio Provenance | Audio Duration | Processing Latency | Wall-Clock Time | Real-Time Factor (RTF) | Processing Speed | System RAM During Inference | Transcription Output | Transcription Accuracy | Latency Benchmark Verdict |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Sample 1** | Synthetic buffer | 3.00 s | 146.07 ms | 146.1 ms | **0.05** | ~20.5x real-time | 10.28 GB | `""` (empty) | **NOT VERIFIED** | **PASS** |
| **Sample 2** | Synthetic buffer | 4.00 s | 37.56 ms | 37.6 ms | **0.01** | ~106.4x real-time | 10.29 GB | `""` (empty) | **NOT VERIFIED** | **PASS** |
| **Sample 3** | Synthetic buffer | 5.00 s | 55.61 ms | 55.9 ms | **0.01** | ~89.9x real-time | 10.29 GB | `""` (empty) | **NOT VERIFIED** | **PASS** |

### STT Performance Analysis
- **Latency & Speed:** The computational latency for Faster-Whisper Base with PyAV in-memory stream decoding remained under 150 ms (RTF 0.01 to 0.05) on the 4-core / 8-thread Intel i7-10510U.
- **Memory Footprint:** Executing `faster-whisper-base` increased system RAM by only ~150 MB (from 10.14 GB to 10.29 GB), well within the 16 GB hardware capacity.
- **Accuracy Status:** Marked strictly as **NOT VERIFIED** for Step 13.5C due to the synthetic nature of the test buffers.

---

## 6. LLM Performance Results (Ollama qwen2.5:3b)

A prompt was evaluated using `qwen2.5:3b` over the local Ollama API under `InferenceCoordinator` control.

- **Prompt:** `"What is the capital of France? Answer in 5 words."`
- **Generated Response:** `"Paris is the capital."`
- **Time to First Token (TTFT):** **8,769.4 ms** (8.77 s)
  *(Includes Ollama cold-start paging of the 1.9 GB model weights into memory)*
- **Total Response Generation Time:** **9,395.1 ms** (9.40 s)
- **Total Generated Tokens:** 6 tokens
- **Observed Generation Rate (Post-TTFT):** **9.6 tokens/sec** (Measured: 6 tokens in 0.6257 seconds post-TTFT for one short prompt)
- **Sustained Throughput:** **NOT VERIFIED** (Only a single short prompt was evaluated; long-duration or continuous sustained throughput was not benchmarked)
- **System RAM During LLM Inference:** **12.06 GB** (76% memory load; +1.92 GB working set increase for model weights)
- **CPU Temperature:** **NOT VERIFIED** (Hardware sensor API not exposed in user mode)

### LLM Performance Analysis
- **Inference Speed:** Once paged into memory, `qwen2.5:3b` exhibited an observed post-TTFT generation rate of 9.6 tokens/sec for one short prompt purely on CPU (AVX2 instructions). Sustained throughput across longer generations or extended sessions was not verified.
- **RAM Headroom:** Peak RAM consumption reached 12.06 GB out of 15.77 GB (76%), leaving ~3.71 GB of headroom. No out-of-memory errors occurred.

---

## 7. Sequential Inference & InferenceCoordinator Verification

The `InferenceCoordinator` was observed during sequential dispatch of LLM and STT workloads:

```
[Timeline]
1. Task 'llm' requests lock -> GRANTED (Lock acquired)
   Active task: 'llm'
   Executing Ollama prompt...
   LLM completion reached.
   Task 'llm' releases lock -> RELEASED
   Active task: None

2. Task 'stt' requests lock -> GRANTED (Lock acquired)
   Active task: 'stt'
   Executing Whisper transcription...
   STT completion reached.
   Task 'stt' releases lock -> RELEASED
   Active task: None
```

- **Observed Sequential Overlap Duration:** **0.0000 seconds** (Jobs executed in sequence without overlap)
- **Contention / Simultaneous Lock Acquisition:** **NOT VERIFIED**

### InferenceCoordinator Analysis & Verification Status
> [!WARNING]
> While the test confirmed that sequential tasks acquire and release the coordinator lock cleanly with 0.0000s overlap, **sequential execution alone does not prove mutual exclusion under race conditions or contention**. 
> Because prolonged stress testing and forced simultaneous inference were explicitly prohibited by the test safety rules to prevent hardware thermal instability, **true mutual exclusion under active contention is classified as NOT VERIFIED**.

---

## 8. Desktop UI Responsiveness Observations

Desktop UI responsiveness was assessed via direct manual interaction with the Tauri 2 WebView2 desktop application during background sidecar operations, STT decoding, and LLM text streaming:

- **Window Responsiveness:** Qualitative observation: The window remained visually responsive during background operations with no dragging stutter, window freezing, or "Not Responding" titlebar warnings. However, because no hardware display frame-rate capture tool (e.g. PresentMon or Chrome DevTools Frame Profiler) was attached, a quantitative **"60 FPS" frame rate is NOT VERIFIED**.
- **Chat Input Usability:** Verified by observation: The textarea input was responsive to keyboard input without keystroke buffering delays.
- **Stop Button:** Verified: The cancellation button remained clickable during streaming and immediately aborted inference via the `AbortController` and backend cancellation hook.
- **Push-to-Talk Controls:** Verified: The UI voice recorder hook (`useVoiceRecorder.ts`) disables microphone activation while an LLM streaming response is in flight, guarding the UI from overlapping calls.
- **Application Stability:** During the test window, 0 application crashes and 0 unhandled Promise rejections were observed. Long-duration memory stability and "zero memory leaks" are marked as **NOT VERIFIED**, because no dedicated long-duration memory profiling or soak testing was performed.

---

## 9. Thermal and CPU Throttling Observations

- **Observed Frequency Behavior:** The Intel Core i7-10510U clock frequency remained at or above its 1.80 GHz base clock during the test window.
- **Acoustic / Fan Observation:** Moderate laptop cooling fan activity was audible during LLM generation and spun down within ~15 seconds post-generation.
- **CPU Package Temperature:** **`NOT VERIFIED`**. The Windows 11 kernel on this machine does not expose ACPI thermal zones (`MSAcpi_ThermalZoneTemperature`) to standard unprivileged user-mode WMI calls without proprietary OEM kernel drivers.
- **Thermal Safety & Throttling Status:** **`NOT VERIFIED`**. Maintaining clock speeds above base clock is insufficient to rule out thermal throttling (e.g. BD-PROCHOT or PL1/PL2 power throttling) or verify thermal safety without direct core temperature and PROCHOT register telemetry.

---

## 10. Problems and Limitations

1. **Hardware Thermal Telemetry:** Without proprietary OEM sensor drivers, standard Windows user-space scripts cannot read real-time core package temperatures or verify thermal safety margins.
2. **Contention Testing Omission:** To strictly protect system hardware from thermal overload, no simultaneous STT + LLM contention benchmark was performed; mutual exclusion under contention remains unproven by this test suite.
3. **Synthetic STT Inputs in Latency Benchmark:** The latency benchmark used synthetic audio buffers rather than human speech; recognition accuracy is unverified in this step (though evaluated in Step 13.5B).
4. **Cold-Start Latency for LLM:** The initial prompt to Ollama incurs an ~8.7s TTFT due to cold model weight loading from disk to memory. The single evaluated short prompt showed an observed post-TTFT generation rate of approximately 9.6 tokens/sec. Sustained throughput remains NOT VERIFIED.
5. **RAM Ceiling on 16GB Systems:** When both Ollama (`qwen2.5:3b`, ~2.0 GB) and Faster-Whisper (`base`, ~0.3 GB) are loaded, system RAM usage reaches ~76% (12.06 GB). Larger models (e.g., 7B LLMs or Whisper-Medium) must not be permitted on this hardware to prevent swapping or memory exhaustion.

---

## 11. Test Results Summary

| Test Identifier | Component Evaluated | Success Criterion | Measured Result | Verification Verdict |
| :--- | :--- | :--- | :--- | :--- |
| **Test 1** | Idle System Baseline | CPU < 50%, Memory load stable during 120s | CPU Avg 25.1%, RAM 10.14 GB (64%) | **PASS** |
| **Test 1.1** | CPU Temperature & Thermal Safety | Real sensor telemetry & thermal margin | Sensor unavailable in user-mode WMI | **NOT VERIFIED** |
| **Test 2.1** | STT Latency & RTF | Real-Time Factor (RTF) < 1.0, Latency < 2.0s | RTF 0.01 - 0.05, Latency 37.6 - 146.1 ms | **PASS** |
| **Test 2.2** | STT Transcription Accuracy | Accurate text decoded from speech | Synthetic buffers evaluated (`""` output) | **NOT VERIFIED** |
| **Test 3.1** | LLM Post-TTFT Rate (Single Prompt) | Observed rate > 5 tok/s, RAM < 90% | Speed: 9.6 tok/s (short prompt), RAM Peak: 76% (12.06 GB) | **PASS** |
| **Test 3.2** | LLM Sustained Throughput | Continuous high-volume throughput | Not tested; only 1 short prompt evaluated | **NOT VERIFIED** |
| **Test 4.1** | Sequential Execution Workflow | Sequential task execution, 0.0s overlap | Observed Overlap = 0.0000s | **PASS** |
| **Test 4.2** | Mutual Exclusion Under Contention | Lock blocks simultaneous execution | Contention test omitted per safety rules | **NOT VERIFIED** |
| **Test 5.1** | UI Usability & Immediate Stability | Controls responsive, no crashes or freeze | Window responsive, input active, abort works | **PASS** |
| **Test 5.2** | Long-Duration Memory Leak Profiling | No memory leaks over extended runtime | Dedicated soak profiling not performed | **NOT VERIFIED** |
| **Test 5.3** | Measured 60 FPS Frame Rate | Quantitative 60 FPS instrumented metric | No frame profiler instrumented | **NOT VERIFIED** |

---

## 12. Final Verdict

### Overall Status: **CONDITIONAL PASS** (Core Latency & Resource Footprint Passed; Safety, Contention & Sustained Profiling Unverified)

The physical measurements confirm that the local models fit within host compute and memory limits for the evaluated single-workflow scenarios:
1. **Measured Performance (PASS):**
   - **Faster-Whisper Base** raw compute latency is fast (37.6 ms – 146.1 ms, RTF 0.01 – 0.05).
   - **Ollama `qwen2.5:3b`** exhibited an observed post-TTFT generation rate of 9.6 tokens/sec for one short prompt, with peak RAM staying under 77% (12.06 GB).
   - **Sequential inference workflow** executed cleanly with 0.0000s overlap.
   - **UI controls and immediate stability** remained responsive with no application crashes during the test window.

2. **Unverified Claims (NOT VERIFIED):**
   - **Thermal Safety & CPU Temperature:** Cannot be verified due to lack of unprivileged WMI hardware sensor telemetry.
   - **STT Recognition Accuracy:** Synthetic audio buffers were used to isolate latency; accuracy is unverified in this benchmark.
   - **LLM Sustained Throughput:** Long-duration continuous throughput was not evaluated.
   - **Mutual Exclusion Under Contention:** Sequential execution was observed, but concurrency collision resistance was not tested due to strict CPU stress avoidance rules.
   - **Zero Memory Leaks:** No dedicated long-duration memory profiling was performed.
   - **Quantitative 60 FPS Frame Rate:** Visual observation only; quantitative frame timing was not instrumented.
