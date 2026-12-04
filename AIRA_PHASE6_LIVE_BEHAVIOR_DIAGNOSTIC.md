# AIRA AI — Phase 6 Live Behavior Diagnostic Report

**Mode:** Strict Read-Only Investigation (zero source, configuration, threshold, UI, or model edits performed)  
**Session Analyzed:** Live experimental run started `2026-12-04 22:34:11 IST` (`task-8433`, sidecar port `60661`, `AIRA_EXPERIMENTAL_WAKE_WORD_MODEL=backend/app/resources/models/experimental/hey_aira_candidate.onnx`)  
**Model Integrity Verified:**
- Production `backend/app/resources/models/hey_aira.onnx`: `SHA256 = EF8B1DB48BE9A75DE3645E6B1ED9CD606108CEF0FB63987442CF70FEEF4CA8C7` (unchanged)
- Experimental `backend/app/resources/models/experimental/hey_aira_candidate.onnx`: `SHA256 = 11A346F899C402BD8FE4429D340E5CF4C42E2E5E2ADF49AE592C503118176851` (unchanged)

---

## 1. Stage-by-Stage Status Summary

| Stage | Status | Summary of Observed Evidence |
|---|---|---|
| **A. Wake-word detection & IPC** | **PARTIAL / FAIL (False/Borderline Triggers)** | Engine loaded candidate ONNX (`threshold=0.50`) with `dropped_frames=0`. However, 5 activations occurred (`0.5169–0.7768`, 4 of 5 narrowly above `0.50` at `0.5169–0.5596`) alongside frequent ambient sub-threshold spikes (`0.26–0.48`), plus 3 harmless keep-alive `reconnects` after `>5s` muted turns. |
| **B. Voice capture & STT transcription** | **FAIL** | Capture started reliably after greetings, but `useVoiceRecorder.ts` (`ADAPTIVE_MAX_THRESHOLD_RMS = 0.055`) triggered on ambient room audio (`rms = 0.047–0.067`) and `faster-whisper-base` (`language='auto'`) mis-transcribed `"Hey Aira, open Visual Studio"` (`"Open Wizard's studio."` / `'7.1 open J What is a cat love India?'`) and hallucinated Hindi/Telugu/Greek gibberish taking `18.4s–58.5s`. |
| **C. Chat endpoint & Ollama LLM** | **PASS (for received text)** | Every transcribed turn (`8/8` DB user/assistant message pairs) reached `POST /api/v1/conversations/{id}/messages`, called `POST http://127.0.0.1:11434/api/chat` (`qwen2.5:3b`) with `HTTP 200 OK`, and persisted `completed` replies in `15.4s–33.8s`. No 500s, timeouts, or stream errors. |
| **D. Text-to-Speech (TTS) & Playback** | **PARTIAL** | All `10` backend `Task 'tts'` synthesis lock acquisitions succeeded (`1.61s–7.87s`). However, `App.tsx` hardcodes `language='en'` when calling `playAndWait`, and `speakReplyAndStartFollowUp()` unconditionally opens a 5s hands-free recording window after every spoken reply, chaining ambient noise into multi-turn clarification loops. Also, 1 reload/re-configure interrupted TTS at `22:51:47`. |
| **E. Periodic 5–6 minute speech** | **ROOT CAUSE IDENTIFIED (No Timer)** | Code audit confirms **zero periodic greeting timers** exist. The perceived ~5–6 min speech is caused by periodic borderline wake-word triggers (`22:36:33`, `22:42:16`, `22:45:53`, `22:51:43`, `22:57:03`) **plus** the post-reply `speakReplyAndStartFollowUp()` loop capturing ambient noise -> Whisper hallucination -> Ollama speaking clarification questions aloud. |
| **F. Desktop actions (`open Visual Studio`)** | **FAIL (Unsupported)** | **Not implemented.** Aira has zero app-launching tools, zero Tauri shell capabilities (`capabilities/default.json` contains only `core:default`), and zero LLM function/tool-calling dispatchers. |

---

## 2. Timestamped Event Sequence (`2026-12-04 IST` / `UTC` DB)

All runtime log timestamps are local `IST` (`UTC+05:30`); SQLite `aira.db` (`%LOCALAPPDATA%\AiraAI_Dev\aira.db`) timestamps are `UTC` (`17:04+` UTC = `22:34+` IST).

| Local Time (IST) | Event / Stage | Observed Metrics / Details |
|---|---|---|
| `22:34:11–22:34:19` | Startup | Sidecar port `60661`, DB ready, experimental model loaded (`sha256: 11a346f8...`, `threshold=0.50`, `idle_listening`), Ollama `GET /api/tags 200 OK`. |
| `22:34:29–22:36:25` | Idle monitoring | Ambient/room speech windows reached `peak_score = 0.3966`, `0.2997`, `0.2630`, `0.3835` without triggering (`< 0.50`). |
| `22:36:33` | **Trigger #1** | `Wake word detected (score=0.5169 >= 0.50)` -> muted -> Greeting TTS (`5.11s`, cold Piper). |
| `22:36:41–22:36:52` | Capture Turn 1 | Hands-free capture ran (`10.320s` audio, `rms=0.09088`, `peak=0.89029`). |
| `22:36:57–22:37:03` | STT Turn 1 | `faster-whisper` VAD removed `4.496s`; detected `'en'` (`prob=0.28`); `elapsed_ms=5101.2ms`; saved transcript (`89` chars, `17:07:04 UTC`): `"I'll link to it in the organization and we'll be going on to serve. Open Wizard's studio."` |
| `22:37:04–22:37:42` | LLM + TTS Turn 1 | `qwen2.5:3b` (`33.85s`, `200 OK`) responded conversationally about opening `"Wizard's"` studio -> Piper TTS (`4.84s`). |
| `22:37:53–22:37:58` | Auto Follow-up Turn 2 | `speakReplyAndStartFollowUp()` opened 5s follow-up capture (`4.380s`, `rms=0.04846`, near background floor). STT detected `'hi'` (`0.59`), took **`42.16s`**, emitted `208` Devanagari/garbled chars (`17:08:41 UTC`) -> `qwen2.5:3b` (`20.04s`) asked user to clarify -> TTS (`3.96s`). |
| `22:39:18–22:41:19` | Auto Follow-up Turn 3 | Follow-up opened again -> captured **`36.240s`** of `rms=0.04714` audio -> STT detected `'te'` (`0.91`), took **`55.13s`**, emitted `89` mixed-script chars (`17:10:50 UTC`) -> `qwen2.5:3b` (`15.43s`) asked user to clarify -> TTS (`3.17s`) -> returned to `idle_listening` at `22:41:25` (`reconnects=1` on stale Uvicorn keep-alive socket). |
| `22:42:16` | **Trigger #2** *(+5m 43s from #1)* | `Wake word detected (score=0.5596 >= 0.50)` -> Greeting TTS (`1.69s`) -> `12.240s` capture (`rms=0.06169`) -> STT `'hi'` (`0.34`, **`58.53s`**, `182` Devanagari chars at `17:13:31 UTC`) -> `qwen2.5:3b` (`21.35s`) asked clarification -> TTS (`3.32s`) -> `idle_listening` at `22:44:16` (`reconnects=2`). |
| `22:44:48` | Idle spike | Sub-threshold ambient spike `peak_score=0.4296`. |
| `22:45:53` | **Trigger #3** *(+3m 37s from #2)* | `Wake word detected (score=0.5536 >= 0.50)` -> Greeting TTS (`1.61s`) -> `6.720s` capture (`rms=0.05461`) -> STT `'hi'` (`0.41`, `18.43s`, `45` chars `'tawa na hai...'` at `17:16:23 UTC`) -> `qwen2.5:3b` (`16.67s`) asked about phrase -> TTS (`3.29s`). |
| `22:46:53–22:48:29` | Auto Follow-up Turn 6 | Follow-up capture (`7.020s`, `rms=0.05883`) -> STT `'te'` (`0.43`, **`51.46s`**, `28` Urdu/Latin chars `'...routing'`) -> `qwen2.5:3b` (`15.65s`) asked user to clarify routing -> TTS (`3.29s`) -> `idle_listening` (`reconnects=3`). |
| `22:49:55` | Idle spike | Sub-threshold ambient spike `peak_score=0.4757`. |
| `22:51:43–22:51:50` | **Trigger #4** *(+5m 50s from #3)* + Reload | `Wake word detected (score=0.7768 >= 0.50)` -> `Task 'tts'` started (`22:51:43`). At `22:51:47`, `action=configure` + `GET /api/tags` ran (matching `App.tsx` mount-only `loadBackendState`/`syncConfig`), a second `Task 'tts'` ran (`2.88s`), and no STT capture occurred. |
| `22:53:12 / 22:55:50` | Idle spikes | Sub-threshold ambient spikes `peak_score=0.3981` and `0.3832`. |
| `22:57:03` | **Trigger #5** *(+5m 20s from #4)* | `Wake word detected (score=0.5173 >= 0.50)` -> Greeting TTS (`2.43s`) -> `8.340s` capture (`rms=0.06654`) -> STT `'hi'` (`0.41`, `5.30s`, `36` chars `'7.1 open J What is a cat love India?'` at `17:27:23 UTC`) -> `qwen2.5:3b` (`33.37s`) -> TTS (`6.58s`). |
| `22:58:17–22:59:20` | Auto Follow-up Turn 8 | Follow-up capture (`6.960s`, `rms=0.04788`) -> STT `'el'` (`0.16`, `26.03s`, `80` Greek chars at `17:28:51 UTC`) -> `qwen2.5:3b` (`21.02s`) replied in Greek -> TTS (`7.87s`, Piper `'en'` engine reading Greek text). |

---

## 3. Root Causes for Each User-Observed Problem

### Problem 1 & 2: *"Aira says 'Hi Madhu! How can I help you?' ... User says 'Hey Aira, open Visual Studio', but Aira does not provide a response or open Visual Studio."*
Three distinct failures combined:
1. **Desktop actions are unsupported (`F`):** Code search across `backend/app/`, `frontend/src/`, and `frontend/src-tauri/` shows zero desktop command execution, zero LLM tool/function-calling support, and `frontend/src-tauri/capabilities/default.json` grants only `"core:default"` (no `tauri-plugin-shell`). Even with a perfect transcript, Aira can only generate conversational text.
2. **Whisper `base` (`language='auto'`) mis-transcription & long buffer capture (`B`):**
   - At `22:36:57`, `"open Visual Studio"` was captured inside a `10.320s` clip (`4.496s` non-speech removed by VAD) and mis-transcribed as `"I'll link to it in the organization and we'll be going on to serve. Open Wizard's studio."`
   - At `22:57:17`, a second `8.340s` utterance was mis-detected as `'hi'` (`0.41`) and transcribed as `'7.1 open J What is a cat love India?'`.
3. **40–95 second end-to-end voice latency (`B+C`):**
   - After greeting TTS (`1.6–5.1s`), capture + `1.7s` trailing silence + CPU `faster-whisper-base` (`5.1s–58.5s`) + `qwen2.5:3b` (`15.4s–33.8s`) delayed any audible answer by ~40–90 seconds, making Aira appear unresponsive to immediate commands.

### Problem 3: *"User repeats: 'Hey, are you there?' but the expected conversation flow is unclear."*
1. **Wake-word is intentionally paused/muted during capture, STT, LLM streaming, and TTS (`App.tsx:291–304, 883–954`).** Saying `"Hey Aira"` or `"Hey, are you there?"` while STT (`18s–58s`) or Ollama (`15s–34s`) is busy will not re-trigger wake-word listening.
2. **Unconstrained `language='auto'` + sensitive VAD:** In `VoiceControls.tsx:30`, default STT language is `'auto'` (`language=None` in `stt.py:351`). On short or noisy laptop-mic clips (`rms=0.047–0.067`), `faster-whisper-base` mis-identifies low-confidence languages (`'hi' 0.34–0.59`, `'te' 0.43–0.91`, `'el' 0.16`), causing 26–58s decoding stalls and nonsensical responses.
3. **Reload/re-mount anomaly at `22:51:47`:** During Trigger #4's greeting TTS (`22:51:43`), `action=configure` and `GET /api/tags` fired (`App.tsx` mount-only calls), resetting the greeting/handoff flow so no STT capture followed.

### Problem 4: *"Aira appears to ask something or speak spontaneously every 5–6 minutes."*
Verified by searching all `setInterval`, `setTimeout`, and `asyncio.create_task` call sites across `frontend/src/` and `backend/app/`: **there is no timer or scheduled prompt that triggers greetings.** The behavior arises from two mechanisms:
1. **Spontaneous wake-word threshold crossings (`A`):** Room audio and background speech repeatedly spiked to `0.26–0.48` and crossed `threshold = 0.50` at intervals of **5m 43s**, **3m 37s**, **5m 50s**, and **5m 20s** (`0.5169`, `0.5596`, `0.5536`, `0.7768`, `0.5173`). Notice single-frame scoring (`ipc.rs` / `wake_word.py:424`: `if score >= threshold:`) triggers immediately on a single 80ms frame without multi-frame persistence or cooldown gating across restarts.
2. **Self-sustaining follow-up question loop (`B+D`):** After every completed hands-free reply, `speakReplyAndStartFollowUp()` (`App.tsx:733–745`) automatically triggers a 5s hands-free mic capture. Because `useVoiceRecorder.ts` (`ADAPTIVE_MAX_THRESHOLD_RMS = 0.055`, `DEFAULT_SUSTAINED_SPEECH_MS = 150`) treats brief room noise/echo above `0.055` RMS (`0.047–0.059` average) as sustained speech, it cancels `initialSilenceTimerRef`, submits ambient noise to Whisper -> receives hallucinated Hindi/Telugu/Greek text -> sends it to `qwen2.5:3b` -> Ollama generates clarification questions (*"Could you please clarify..."*) -> Piper TTS speaks that question aloud -> opens follow-up mic again.

---

## 4. Telemetry & IPC Health Observations

- **IPC Stream (`ipc.rs`):** `dropped_frames=0` across `9,800+` enqueued frames (`queue_len=0` steady state). `reconnects=3, ipc_errors=3` corresponds strictly to Uvicorn closing idle HTTP/1.1 keep-alive sockets after `>5s` muted periods during STT/LLM/TTS turns (lines `ipc.rs:686–690` increment `reconnect_count`/`ipc_errors` on reused-socket EOF before cleanly reconnecting).
- **Privacy:** Zero raw audio payloads persisted to disk or logs.

---

## 5. Recommended Minimal Next Steps (Not Implemented Here)

1. **Fix ambient-noise STT hallucination loop (highest impact):**
   - Raise `useVoiceRecorder.ts` adaptive VAD ceiling/margin above the laptop's observed ambient floor (`~0.045–0.060` RMS) and require stricter sustained speech / minimum peak ratio before cancelling `initialSilenceTimerRef`.
   - Default `VoiceControls.tsx` STT language to `'en'` (with user toggle for `'hi'`/`'te'`/`'auto'`) or reject low-probability / noisy Whisper hallucinations before submitting to LLM.
   - Make automatic post-reply follow-up listening (`speakReplyAndStartFollowUp`) optional or bounded to 1 clean turn instead of chaining after clarification prompts.
2. **Eliminate false wake-word activations in continuous listening:**
   - Require `>= 2` consecutive or `2-of-3` sliding frames `>= threshold` (debounce/patience) and/or evaluate `sensitivity='low'` (`threshold=0.70`) — note that `4 of 5` triggers in this run scored `0.517–0.560`, while the clearest trigger scored `0.7768`.
3. **Desktop app launching (`open Visual Studio`):**
   - Treat desktop automation as a separate, explicitly scoped feature requiring `tauri-plugin-shell` / allowlisted Tauri commands and explicit user confirmation before executing OS commands.
