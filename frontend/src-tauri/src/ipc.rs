use std::collections::VecDeque;
use std::io::{Read, Write};
use std::net::TcpStream;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Condvar, Mutex};
use std::time::{Duration, Instant};

use tauri::{AppHandle, Emitter, State};

use crate::supervisor::SidecarSupervisor;

#[derive(Default)]
pub struct ActiveStreamState {
    pub cancel_flag: Arc<AtomicBool>,
}

pub struct AudioFrame {
    pub seq_id: u64,
    pub pcm_bytes: Vec<u8>,
    pub reset_buffer: bool,
}

pub struct AudioQueueInner {
    pub queue: VecDeque<AudioFrame>,
    pub dropped_frames: u64,
    pub total_enqueued: u64,
    pub reconnect_count: u64,
    pub ipc_errors: u64,
    pub need_reset: bool,
    pub last_score: f32,
    pub last_state: String,
}

#[derive(Clone)]
pub struct WakeWordStreamState {
    pub inner: Arc<(Mutex<AudioQueueInner>, Condvar)>,
    pub is_muted: Arc<AtomicBool>,
    pub is_running: Arc<AtomicBool>,
}

impl Default for WakeWordStreamState {
    fn default() -> Self {
        Self {
            inner: Arc::new((
                Mutex::new(AudioQueueInner {
                    queue: VecDeque::with_capacity(4),
                    dropped_frames: 0,
                    total_enqueued: 0,
                    reconnect_count: 0,
                    ipc_errors: 0,
                    need_reset: false,
                    last_score: 0.0,
                    last_state: "disabled".to_string(),
                }),
                Condvar::new(),
            )),
            is_muted: Arc::new(AtomicBool::new(false)),
            is_running: Arc::new(AtomicBool::new(true)),
        }
    }
}

impl WakeWordStreamState {
    /// Non-blocking bounded enqueue of raw 2,560-byte 16 kHz mono PCM frame.
    /// Drops oldest frame on overflow and flags `need_reset` for discontinuity recovery.
    pub fn enqueue_pcm(&self, pcm_bytes: Vec<u8>, sequence_id: u64) -> Result<EnqueueResult, String> {
        if !self.is_running.load(Ordering::Acquire) {
            return Err("Wake-word stream is shut down".to_string());
        }

        if self.is_muted.load(Ordering::Acquire) {
            return Ok(EnqueueResult {
                enqueued: false,
                queue_len: 0,
                dropped_frames: 0,
            });
        }

        if pcm_bytes.len() != 2560 {
            return Err(format!(
                "Invalid PCM frame size: expected 2560 bytes (1280 samples @ 16kHz mono), got {}",
                pcm_bytes.len()
            ));
        }

        let (lock, cvar) = &*self.inner;
        let mut inner = lock.lock().map_err(|e| e.to_string())?;

        // Re-check mute/running under lock to avoid racing with concurrent mute/shutdown
        if !self.is_running.load(Ordering::Acquire) {
            return Err("Wake-word stream is shut down".to_string());
        }
        if self.is_muted.load(Ordering::Acquire) {
            return Ok(EnqueueResult {
                enqueued: false,
                queue_len: 0,
                dropped_frames: inner.dropped_frames,
            });
        }

        // Bound queue to 4 frames (320ms max buffered latency)
        if inner.queue.len() >= 4 {
            inner.queue.pop_front();
            inner.dropped_frames += 1;
            inner.need_reset = true;
        }

        let reset_buffer = inner.need_reset;
        if reset_buffer {
            inner.need_reset = false;
        }

        inner.queue.push_back(AudioFrame {
            seq_id: sequence_id,
            pcm_bytes,
            reset_buffer,
        });
        inner.total_enqueued += 1;

        let res = EnqueueResult {
            enqueued: true,
            queue_len: inner.queue.len(),
            dropped_frames: inner.dropped_frames,
        };

        cvar.notify_one();
        Ok(res)
    }

    /// Mute or unmute the stream; immediately flushes queued audio and wakes workers.
    pub fn set_muted(&self, is_muted: bool) -> Result<(), String> {
        self.is_muted.store(is_muted, Ordering::SeqCst);
        let (lock, cvar) = &*self.inner;
        let mut inner = lock.lock().map_err(|e| e.to_string())?;
        inner.queue.clear();
        inner.need_reset = true;
        cvar.notify_all();
        Ok(())
    }

    /// Mark shutdown state, discard pending audio, and wake all waiting workers.
    pub fn shutdown(&self) {
        self.is_running.store(false, Ordering::SeqCst);
        let (lock, cvar) = &*self.inner;
        if let Ok(mut inner) = lock.lock() {
            inner.queue.clear();
            inner.need_reset = true;
        }
        cvar.notify_all();
    }

    /// Reset running flag for clean restart in tests or lifecycle restarts.
    pub fn reset_for_restart(&self) {
        let (lock, cvar) = &*self.inner;
        if let Ok(mut inner) = lock.lock() {
            inner.queue.clear();
            inner.need_reset = true;
        }
        self.is_running.store(true, Ordering::SeqCst);
        self.is_muted.store(false, Ordering::SeqCst);
        cvar.notify_all();
    }

    /// Block until an unmuted frame is available or shutdown occurs.
    pub fn pop_next_frame_blocking(&self) -> Option<AudioFrame> {
        let (lock, cvar) = &*self.inner;
        let mut inner = lock.lock().ok()?;

        loop {
            if !self.is_running.load(Ordering::Acquire) {
                return None;
            }
            if !self.is_muted.load(Ordering::Acquire) {
                if let Some(mut frame) = inner.queue.pop_front() {
                    if inner.need_reset {
                        frame.reset_buffer = true;
                        inner.need_reset = false;
                    }
                    return Some(frame);
                }
            } else {
                inner.queue.clear();
            }

            inner = cvar.wait(inner).ok()?;
        }
    }

    /// Called on transport error/timeout: zero retransmission, discard stale queued frames,
    /// increment reconnect telemetry, and require `reset_buffer` on the next valid frame.
    pub fn handle_transport_failure(&self) {
        let (lock, _) = &*self.inner;
        if let Ok(mut inner) = lock.lock() {
            inner.queue.clear();
            inner.need_reset = true;
            inner.reconnect_count += 1;
            inner.ipc_errors += 1;
        }
    }
}

pub fn decode_base64(s: &str) -> Result<Vec<u8>, String> {
    let mut out = Vec::with_capacity((s.len() * 3) / 4);
    let mut buf: u32 = 0;
    let mut bits: u32 = 0;
    for &b in s.as_bytes() {
        if b == b'=' || b.is_ascii_whitespace() {
            continue;
        }
        let val = match b {
            b'A'..=b'Z' => (b - b'A') as u32,
            b'a'..=b'z' => (b - b'a' + 26) as u32,
            b'0'..=b'9' => (b - b'0' + 52) as u32,
            b'+' => 62,
            b'/' => 63,
            _ => return Err("Invalid base64 character".to_string()),
        };
        buf = (buf << 6) | val;
        bits += 6;
        if bits >= 8 {
            bits -= 8;
            out.push((buf >> bits) as u8);
        }
    }
    Ok(out)
}

pub fn encode_base64(bytes: &[u8]) -> String {
    const TABLE: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::with_capacity((bytes.len() + 2) / 3 * 4);
    for chunk in bytes.chunks(3) {
        let b0 = chunk[0] as usize;
        let b1 = if chunk.len() > 1 { chunk[1] as usize } else { 0 };
        let b2 = if chunk.len() > 2 { chunk[2] as usize } else { 0 };
        out.push(TABLE[b0 >> 2] as char);
        out.push(TABLE[((b0 & 0x03) << 4) | (b1 >> 4)] as char);
        if chunk.len() > 1 {
            out.push(TABLE[((b1 & 0x0f) << 2) | (b2 >> 6)] as char);
        } else {
            out.push('=');
        }
        if chunk.len() > 2 {
            out.push(TABLE[b2 & 0x3f] as char);
        } else {
            out.push('=');
        }
    }
    out
}

#[derive(serde::Serialize, Clone, Debug)]
pub struct EnqueueResult {
    pub enqueued: bool,
    pub queue_len: usize,
    pub dropped_frames: u64,
}

#[tauri::command]
pub fn stream_wake_word_chunk(
    state: State<'_, WakeWordStreamState>,
    pcm_base64: String,
    sequence_id: u64,
) -> Result<EnqueueResult, String> {
    if !state.is_running.load(Ordering::Acquire) {
        return Err("Wake-word stream is shut down".to_string());
    }
    if state.is_muted.load(Ordering::Acquire) {
        return Ok(EnqueueResult {
            enqueued: false,
            queue_len: 0,
            dropped_frames: 0,
        });
    }

    let pcm_bytes = decode_base64(&pcm_base64)?;
    state.enqueue_pcm(pcm_bytes, sequence_id)
}

#[tauri::command]
pub fn mute_wake_word_stream(
    state: State<'_, WakeWordStreamState>,
    is_muted: bool,
) -> Result<(), String> {
    state.set_muted(is_muted)
}

#[derive(serde::Serialize, Clone, Debug)]
pub struct WakeWordMetricsResult {
    pub dropped_frames: u64,
    pub total_enqueued: u64,
    pub reconnect_count: u64,
    pub ipc_errors: u64,
    pub queue_len: usize,
    pub last_score: f32,
    pub last_state: String,
    pub is_muted: bool,
}

#[tauri::command]
pub fn get_wake_word_metrics(
    state: State<'_, WakeWordStreamState>,
) -> Result<WakeWordMetricsResult, String> {
    let (lock, _) = &*state.inner;
    let inner = lock.lock().map_err(|e| e.to_string())?;
    Ok(WakeWordMetricsResult {
        dropped_frames: inner.dropped_frames,
        total_enqueued: inner.total_enqueued,
        reconnect_count: inner.reconnect_count,
        ipc_errors: inner.ipc_errors,
        queue_len: inner.queue.len(),
        last_score: inner.last_score,
        last_state: inner.last_state.clone(),
        is_muted: state.is_muted.load(Ordering::Relaxed),
    })
}

const MAX_WAKE_WORD_HTTP_BODY: usize = 1_048_576;
const MAX_GENERAL_HTTP_BODY: usize = 16 * 1024 * 1024;
const MAX_HTTP_HEADER_LINES: usize = 64;

fn read_chunked_http_body<R: std::io::BufRead>(
    reader: &mut R,
    max_body_bytes: usize,
) -> Result<Vec<u8>, String> {
    let mut body = Vec::new();
    let mut size_line = String::new();
    loop {
        size_line.clear();
        let n = reader.read_line(&mut size_line).map_err(|e| e.to_string())?;
        if n == 0 {
            return Err("Unexpected EOF in chunked response".to_string());
        }
        let hex_str = size_line.trim().split(';').next().unwrap_or("").trim();
        let chunk_size = usize::from_str_radix(hex_str, 16)
            .map_err(|_| format!("Malformed chunk size '{}'", hex_str))?;
        if chunk_size == 0 {
            // Drain trailing CRLF / empty line
            size_line.clear();
            let _ = reader.read_line(&mut size_line);
            break;
        }
        if body.len() + chunk_size > max_body_bytes {
            return Err("Chunked response exceeded maximum size".to_string());
        }
        let mut chunk = vec![0u8; chunk_size];
        reader.read_exact(&mut chunk).map_err(|e| e.to_string())?;
        body.extend_from_slice(&chunk);

        let mut crlf = [0u8; 2];
        reader.read_exact(&mut crlf).map_err(|e| e.to_string())?;
        if &crlf != b"\r\n" {
            return Err("Missing CRLF after HTTP chunk".to_string());
        }
    }
    Ok(body)
}

/// Sends a single authenticated wake-word PCM frame over a persistent HTTP/1.1 stream
/// and parses the bounded HTTP response (`Content-Length`, `Transfer-Encoding: chunked`,
/// or `Connection: close`). Returns `(json_value, should_close_socket)`.
pub fn send_wake_word_http_frame<S: Read + Write>(
    reader: &mut std::io::BufReader<S>,
    port: u16,
    token: &str,
    frame: &AudioFrame,
) -> Result<(serde_json::Value, bool), String> {
    use std::io::BufRead;

    let b64 = encode_base64(&frame.pcm_bytes);
    let payload = serde_json::json!({
        "audio_base64": b64,
        "reset_buffer": frame.reset_buffer,
    });
    let payload_str = payload.to_string();

    let request = format!(
        "POST /api/v1/voice/wake-word/detect HTTP/1.1\r\n\
         Host: 127.0.0.1:{}\r\n\
         X-Aira-Auth-Token: {}\r\n\
         Content-Type: application/json\r\n\
         Content-Length: {}\r\n\
         Connection: keep-alive\r\n\
         \r\n{}",
        port, token, payload_str.len(), payload_str
    );

    reader
        .get_mut()
        .write_all(request.as_bytes())
        .map_err(|e| format!("Socket write error: {}", e))?;
    reader
        .get_mut()
        .flush()
        .map_err(|e| format!("Socket flush error: {}", e))?;

    let mut line = String::new();
    let mut content_length: Option<usize> = None;
    let mut is_chunked = false;
    let mut is_close = false;
    let mut status_ok = false;
    let mut status_line_seen = false;

    for header_idx in 0..=MAX_HTTP_HEADER_LINES {
        line.clear();
        let bytes_read = reader
            .read_line(&mut line)
            .map_err(|e| format!("Header read error: {}", e))?;
        if bytes_read == 0 {
            return Err("EOF while reading HTTP headers".to_string());
        }
        if line == "\r\n" || line == "\n" {
            break;
        }
        if header_idx == MAX_HTTP_HEADER_LINES {
            return Err("Too many HTTP response headers".to_string());
        }

        let trimmed = line.trim();
        if !status_line_seen {
            status_line_seen = true;
            if trimmed.starts_with("HTTP/1.") {
                let code_ok = trimmed
                    .split_whitespace()
                    .nth(1)
                    .map(|c| c == "200")
                    .unwrap_or(false);
                if !code_ok {
                    return Err(format!("Unexpected HTTP status line: {}", trimmed));
                }
                status_ok = true;
            } else {
                return Err(format!("Malformed HTTP status line: {}", trimmed));
            }
            continue;
        }

        if let Some((name, val)) = trimmed.split_once(':') {
            let lower_name = name.trim().to_ascii_lowercase();
            let trimmed_val = val.trim();
            if lower_name == "content-length" {
                let parsed = trimmed_val
                    .parse::<usize>()
                    .map_err(|_| format!("Invalid Content-Length: {}", trimmed_val))?;
                if parsed > MAX_WAKE_WORD_HTTP_BODY {
                    return Err("Response Content-Length exceeds 1MB limit".to_string());
                }
                content_length = Some(parsed);
            } else if lower_name == "connection" {
                if trimmed_val.to_ascii_lowercase().contains("close") {
                    is_close = true;
                }
            } else if lower_name == "transfer-encoding" {
                if trimmed_val.to_ascii_lowercase().contains("chunked") {
                    is_chunked = true;
                }
            }
        }
    }

    if !status_ok {
        return Err("Missing HTTP status line".to_string());
    }

    let body_buf = if is_chunked {
        read_chunked_http_body(reader, MAX_WAKE_WORD_HTTP_BODY)?
    } else if let Some(len) = content_length {
        if len == 0 {
            return Err("Empty HTTP response body (Content-Length: 0)".to_string());
        }
        let mut buf = vec![0u8; len];
        reader
            .read_exact(&mut buf)
            .map_err(|e| format!("Truncated HTTP response body: {}", e))?;
        buf
    } else if is_close {
        let mut buf = Vec::new();
        reader
            .take(MAX_WAKE_WORD_HTTP_BODY as u64)
            .read_to_end(&mut buf)
            .map_err(|e| format!("Failed reading close-delimited body: {}", e))?;
        buf
    } else {
        return Err("Missing Content-Length and Transfer-Encoding on keep-alive response".to_string());
    };

    let json_val = serde_json::from_slice::<serde_json::Value>(&body_buf)
        .map_err(|e| format!("Malformed JSON response body: {}", e))?;

    Ok((json_val, is_close))
}

/// Decide whether an IPC failure count should emit `aira-wake-word-ipc-error` to React.
/// During initial sidecar startup (`!has_connected_once` and `"Sidecar is not running"`),
/// tolerate normal bootstrap latency before surfacing an error; after initial readiness,
/// tolerate short transient hiccups before signalling recoverable IPC failure.
pub fn should_emit_wake_word_ipc_error(
    has_connected_once: bool,
    consecutive_failures: u32,
    is_sidecar_not_running: bool,
) -> bool {
    if !has_connected_once && is_sidecar_not_running {
        return consecutive_failures >= 50;
    }
    consecutive_failures >= 8
}

pub fn start_wake_word_worker(
    app: AppHandle,
    supervisor: SidecarSupervisor,
    state: WakeWordStreamState,
) {
    // Persistent HTTP/1.1 keep-alive connection over loopback TCP:
    // Uvicorn sidecar uses default keep-alive (5s), exceeding 80ms frame cadence while keeping
    // the X-Aira-Auth-Token strictly isolated inside Rust memory and off frontend IPC/HTTP bridges.
    std::thread::spawn(move || {
        let mut transport: Option<(std::io::BufReader<TcpStream>, u16, String)> = None;
        let mut consecutive_failures: u32 = 0;
        let mut has_connected_once = false;
        let mut last_diag_at = Instant::now();
        let mut last_startup_wait_log_at: Option<Instant> = None;
        let mut window_frames_sent: u64 = 0;
        let mut window_peak_score: f32 = 0.0;

        while state.is_running.load(Ordering::Acquire) {
            let frame = match state.pop_next_frame_blocking() {
                Some(f) => f,
                None => break,
            };

            let (port, token) = match supervisor.get_endpoint_and_token() {
                Ok(res) => res,
                Err(err_msg) => {
                    state.handle_transport_failure();
                    consecutive_failures += 1;
                    let is_not_running = err_msg.contains("Sidecar is not running");

                    if last_startup_wait_log_at
                        .map(|t| t.elapsed() >= Duration::from_secs(2))
                        .unwrap_or(true)
                    {
                        eprintln!(
                            "[WakeWordIPC] Waiting for sidecar endpoint (attempt={}, has_connected_once={}, reason={})",
                            consecutive_failures, has_connected_once, err_msg
                        );
                        last_startup_wait_log_at = Some(Instant::now());
                    }

                    if should_emit_wake_word_ipc_error(
                        has_connected_once,
                        consecutive_failures,
                        is_not_running,
                    ) {
                        eprintln!(
                            "[WakeWordIPC] Emitting recoverable aira-wake-word-ipc-error after {} failures: {}",
                            consecutive_failures, err_msg
                        );
                        let _ = app.emit(
                            "aira-wake-word-ipc-error",
                            serde_json::json!({
                                "reason": err_msg,
                                "recoverable": true,
                                "duringStartup": !has_connected_once
                            }),
                        );
                        consecutive_failures = 0;
                    }
                    std::thread::sleep(Duration::from_millis(150));
                    continue;
                }
            };

            if let Some((_, cur_port, ref cur_token)) = &transport {
                if *cur_port != port || cur_token != &token {
                    transport = None;
                }
            }

            let was_reused_transport = transport.is_some();
            if transport.is_none() {
                let addr = format!("127.0.0.1:{}", port);
                match addr
                    .parse()
                    .ok()
                    .and_then(|sa| TcpStream::connect_timeout(&sa, Duration::from_millis(500)).ok())
                {
                    Some(stream) => {
                        let _ = stream.set_read_timeout(Some(Duration::from_millis(2500)));
                        let _ = stream.set_write_timeout(Some(Duration::from_millis(1000)));
                        let _ = stream.set_nodelay(true);
                        transport = Some((std::io::BufReader::new(stream), port, token.clone()));
                        if !has_connected_once {
                            println!(
                                "[WakeWordIPC] Connected persistent HTTP/1.1 transport to sidecar port {}",
                                port
                            );
                        }
                        has_connected_once = true;
                    }
                    None => {
                        state.handle_transport_failure();
                        consecutive_failures += 1;
                        if should_emit_wake_word_ipc_error(
                            has_connected_once,
                            consecutive_failures,
                            false,
                        ) {
                            eprintln!(
                                "[WakeWordIPC] Emitting recoverable aira-wake-word-ipc-error: TCP connection refused on port {}",
                                port
                            );
                            let _ = app.emit(
                                "aira-wake-word-ipc-error",
                                serde_json::json!({
                                    "reason": "Sidecar TCP connection refused",
                                    "recoverable": true,
                                    "duringStartup": !has_connected_once
                                }),
                            );
                            consecutive_failures = 0;
                        }
                        std::thread::sleep(Duration::from_millis(100));
                        continue;
                    }
                }
            }

            let reader = &mut transport.as_mut().unwrap().0;
            match send_wake_word_http_frame(reader, port, &token, &frame) {
                Ok((val, should_close)) => {
                    consecutive_failures = 0;
                    has_connected_once = true;
                    let detected = val.get("detected").and_then(|v| v.as_bool()).unwrap_or(false);
                    let score = val.get("score").and_then(|v| v.as_f64()).unwrap_or(0.0) as f32;
                    let threshold =
                        val.get("threshold").and_then(|v| v.as_f64()).unwrap_or(0.5) as f32;
                    let state_str = val
                        .get("state")
                        .and_then(|v| v.as_str())
                        .unwrap_or("idle_listening")
                        .to_string();

                    window_frames_sent += 1;
                    if score > window_peak_score {
                        window_peak_score = score;
                    }
                    let window_last_state = state_str.clone();
                    let window_last_threshold = threshold;

                    if let Ok(mut g) = state.inner.0.lock() {
                        g.last_score = score;
                        g.last_state = state_str.clone();
                        if last_diag_at.elapsed() >= Duration::from_secs(2) {
                            println!(
                                "[WakeWordIPC] Telemetry window: frames_sent={}, total_enqueued={}, queue_len={}, dropped_frames={}, reconnects={}, ipc_errors={}, backend_state={}, peak_score={:.4}, threshold={:.2}",
                                window_frames_sent,
                                g.total_enqueued,
                                g.queue.len(),
                                g.dropped_frames,
                                g.reconnect_count,
                                g.ipc_errors,
                                window_last_state,
                                window_peak_score,
                                window_last_threshold
                            );
                            last_diag_at = Instant::now();
                            window_frames_sent = 0;
                            window_peak_score = 0.0;
                        }
                    }

                    if detected {
                        println!(
                            "[WakeWordIPC] Emitting aira-wake-word-detected (score={:.4}, threshold={:.2}, state={})",
                            score, threshold, state_str
                        );
                        let _ = app.emit("aira-wake-word-detected", val);
                    }

                    if should_close {
                        transport = None;
                    }
                }
                Err(err_msg) => {
                    // Strict Zero-Retransmission: discard frame and stale queued frames, reset next valid frame
                    transport = None;
                    state.handle_transport_failure();
                    // Uvicorn closes idle keep-alive sockets after ~5s; reconnect cleanly without treating reused-socket EOF as fatal
                    if was_reused_transport && err_msg.contains("EOF while reading HTTP headers") {
                        continue;
                    }
                    consecutive_failures += 1;
                    if should_emit_wake_word_ipc_error(
                        has_connected_once,
                        consecutive_failures,
                        false,
                    ) {
                        eprintln!(
                            "[WakeWordIPC] Emitting recoverable aira-wake-word-ipc-error after {} failures: {}",
                            consecutive_failures, err_msg
                        );
                        let _ = app.emit(
                            "aira-wake-word-ipc-error",
                            serde_json::json!({
                                "reason": err_msg,
                                "recoverable": true,
                                "duringStartup": !has_connected_once
                            }),
                        );
                        consecutive_failures = 0;
                    }
                }
            }
        }
    });
}

#[tauri::command]
pub fn check_backend_status(supervisor: State<'_, SidecarSupervisor>) -> bool {
    supervisor.is_running()
}

pub fn execute_loopback_http_request(
    port: u16,
    token: &str,
    method: &str,
    path: &str,
    body: Option<&str>,
) -> Result<String, String> {
    let addr = format!("127.0.0.1:{}", port)
        .parse()
        .map_err(|e| format!("Invalid backend address: {}", e))?;

    let mut stream = TcpStream::connect_timeout(&addr, Duration::from_secs(5))
        .map_err(|e| format!("Connection error: {}", e))?;

    stream
        .set_write_timeout(Some(Duration::from_secs(15)))
        .map_err(|e| e.to_string())?;
    stream
        .set_read_timeout(Some(Duration::from_secs(90)))
        .map_err(|e| e.to_string())?;

    let content_len = body.map(|b| b.len()).unwrap_or(0);
    let request_headers = format!(
        "{} {} HTTP/1.1\r\n\
         Host: 127.0.0.1:{}\r\n\
         X-Aira-Auth-Token: {}\r\n\
         Content-Type: application/json\r\n\
         Content-Length: {}\r\n\
         Connection: close\r\n\
         \r\n",
        method, path, port, token, content_len
    );

    stream
        .write_all(request_headers.as_bytes())
        .map_err(|e| format!("Request write error: {}", e))?;

    if let Some(b) = body {
        stream
            .write_all(b.as_bytes())
            .map_err(|e| format!("Request body write error: {}", e))?;
    }
    stream
        .flush()
        .map_err(|e| format!("Request flush error: {}", e))?;

    let mut reader = std::io::BufReader::new(stream);
    use std::io::BufRead;

    let mut line = String::new();
    let mut status_code: Option<u16> = None;
    let mut content_length: Option<usize> = None;
    let mut is_chunked = false;

    for header_idx in 0..=MAX_HTTP_HEADER_LINES {
        line.clear();
        let bytes_read = reader
            .read_line(&mut line)
            .map_err(|e| format!("HTTP response read error: {}", e))?;
        if bytes_read == 0 {
            return Err("Backend closed connection before completing HTTP headers".to_string());
        }
        if line == "\r\n" || line == "\n" {
            break;
        }
        if header_idx == MAX_HTTP_HEADER_LINES {
            return Err("Too many HTTP response headers".to_string());
        }

        let trimmed = line.trim();
        if status_code.is_none() {
            if trimmed.starts_with("HTTP/1.") {
                status_code = trimmed
                    .split_whitespace()
                    .nth(1)
                    .and_then(|c| c.parse::<u16>().ok());
            }
            if status_code.is_none() {
                return Err(format!("Malformed HTTP status line: {}", trimmed));
            }
            continue;
        }

        if let Some((name, val)) = trimmed.split_once(':') {
            let lower_name = name.trim().to_ascii_lowercase();
            let trimmed_val = val.trim();
            if lower_name == "content-length" {
                if let Ok(parsed) = trimmed_val.parse::<usize>() {
                    if parsed > MAX_GENERAL_HTTP_BODY {
                        return Err("HTTP response exceeded maximum allowed size".to_string());
                    }
                    content_length = Some(parsed);
                }
            } else if lower_name == "transfer-encoding" {
                if trimmed_val.to_ascii_lowercase().contains("chunked") {
                    is_chunked = true;
                }
            }
        }
    }

    let body_bytes = if is_chunked {
        read_chunked_http_body(&mut reader, MAX_GENERAL_HTTP_BODY)?
    } else if let Some(len) = content_length {
        let mut buf = vec![0u8; len];
        reader
            .read_exact(&mut buf)
            .map_err(|e| format!("Truncated HTTP response body: {}", e))?;
        buf
    } else {
        let mut buf = Vec::new();
        reader
            .take(MAX_GENERAL_HTTP_BODY as u64)
            .read_to_end(&mut buf)
            .map_err(|e| format!("HTTP response read error: {}", e))?;
        buf
    };

    let body_text = String::from_utf8_lossy(&body_bytes).to_string();
    if let Some(code) = status_code {
        if !(200..300).contains(&code) {
            let detail = body_text.trim();
            if detail.is_empty() {
                return Err(format!("HTTP {} error", code));
            }
            return Err(format!("HTTP {}: {}", code, detail));
        }
    }

    Ok(body_text)
}

#[tauri::command]
pub async fn send_http_request(
    supervisor: State<'_, SidecarSupervisor>,
    method: String,
    path: String,
    body: Option<String>,
) -> Result<String, String> {
    let (port, token) = supervisor.get_endpoint_and_token()?;
    tauri::async_runtime::spawn_blocking(move || {
        execute_loopback_http_request(port, &token, &method, &path, body.as_deref())
    })
    .await
    .map_err(|e| format!("IPC worker task failed: {}", e))?
}

/// Validates that an optional model parameter adheres to safe identifier rules.
pub fn validate_model_parameter(model: Option<&str>) -> Result<Option<String>, String> {
    match model {
        None => Ok(None),
        Some(m) => {
            let trimmed = m.trim();
            if trimmed.is_empty() {
                return Ok(None);
            }
            if trimmed.len() > 100 {
                return Err("Model parameter exceeds maximum length of 100 characters".to_string());
            }
            // Allow alphanumeric, colon, dash, underscore, and dot (common tag formats, e.g. qwen2.5:3b)
            if !trimmed
                .chars()
                .all(|c| c.is_ascii_alphanumeric() || c == ':' || c == '-' || c == '_' || c == '.')
            {
                return Err("Model parameter contains invalid characters".to_string());
            }
            Ok(Some(trimmed.to_string()))
        }
    }
}

/// Helper function to construct the JSON payload for chat message generation.
pub fn construct_chat_payload(
    content: &str,
    client_message_id: &str,
    model: Option<&str>,
) -> Result<serde_json::Value, String> {
    let validated_model = validate_model_parameter(model)?;

    let mut payload = serde_json::json!({
        "content": content,
        "client_message_id": client_message_id,
    });

    if let Some(m) = validated_model {
        payload["model"] = serde_json::Value::String(m);
    }

    Ok(payload)
}

#[tauri::command]
pub fn start_chat_stream(
    app: AppHandle,
    supervisor: State<'_, SidecarSupervisor>,
    stream_state: State<'_, ActiveStreamState>,
    conversation_id: String,
    content: String,
    client_message_id: String,
    model: Option<String>,
) -> Result<(), String> {
    // Validate model parameter upfront before attempting network or thread spawn
    let validated_payload = construct_chat_payload(&content, &client_message_id, model.as_deref())?;
    let payload_str = validated_payload.to_string();

    let (port, token) = supervisor.get_endpoint_and_token()?;

    stream_state.cancel_flag.store(false, Ordering::SeqCst);
    let cancel_flag = Arc::clone(&stream_state.cancel_flag);

    std::thread::spawn(move || {
        let mut stream = match TcpStream::connect_timeout(
            &format!("127.0.0.1:{}", port).parse().unwrap(),
            Duration::from_secs(5),
        ) {
            Ok(s) => s,
            Err(e) => {
                let _ = app.emit("chat_token", serde_json::json!({
                    "event": "error",
                    "data": format!("Failed to connect to backend: {}", e),
                }));
                return;
            }
        };

        let _ = stream.set_read_timeout(Some(Duration::from_secs(60)));

        let path = format!("/api/v1/conversations/{}/messages", conversation_id);
        let request_headers = format!(
            "POST {} HTTP/1.1\r\n\
             Host: 127.0.0.1:{}\r\n\
             X-Aira-Auth-Token: {}\r\n\
             Content-Type: application/json\r\n\
             Content-Length: {}\r\n\
             Connection: close\r\n\
             \r\n{}",
            path, port, token, payload_str.len(), payload_str
        );

        if stream.write_all(request_headers.as_bytes()).is_err() {
            return;
        }

        use std::io::BufRead;
        let mut reader = std::io::BufReader::new(stream);
        let mut line = String::new();
        let mut current_event = String::new();

        while let Ok(n) = reader.read_line(&mut line) {
            if n == 0 || cancel_flag.load(Ordering::SeqCst) {
                break;
            }

            let trimmed = line.trim();
            if trimmed.starts_with("event: ") {
                current_event = trimmed[7..].to_string();
            } else if trimmed.starts_with("data: ") {
                let data = &trimmed[6..];
                let _ = app.emit("chat_token", serde_json::json!({
                    "event": current_event,
                    "data": data,
                }));
            } else if trimmed.is_empty() {
                current_event.clear();
            }

            line.clear();
        }
    });

    Ok(())
}

#[tauri::command]
pub fn cancel_chat_stream(stream_state: State<'_, ActiveStreamState>) -> Result<(), String> {
    stream_state.cancel_flag.store(true, Ordering::SeqCst);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_validate_model_parameter_none_and_empty() {
        assert_eq!(validate_model_parameter(None), Ok(None));
        assert_eq!(validate_model_parameter(Some("")), Ok(None));
        assert_eq!(validate_model_parameter(Some("   ")), Ok(None));
    }

    #[test]
    fn test_validate_model_parameter_valid_tags() {
        assert_eq!(
            validate_model_parameter(Some("qwen2.5:3b")),
            Ok(Some("qwen2.5:3b".to_string()))
        );
        assert_eq!(
            validate_model_parameter(Some("llama3.2:1b-instruct-q4_K_M")),
            Ok(Some("llama3.2:1b-instruct-q4_K_M".to_string()))
        );
        assert_eq!(
            validate_model_parameter(Some("  custom-model_v1.0:latest  ")),
            Ok(Some("custom-model_v1.0:latest".to_string()))
        );
    }

    #[test]
    fn test_validate_model_parameter_length_rejection() {
        let long_model = "a".repeat(101);
        let result = validate_model_parameter(Some(&long_model));
        assert!(result.is_err());
        assert!(result.unwrap_err().contains("exceeds maximum length of 100"));
    }

    #[test]
    fn test_validate_model_parameter_invalid_characters() {
        assert!(validate_model_parameter(Some("model/with/slashes")).is_err());
        assert!(validate_model_parameter(Some("model;rm -rf")).is_err());
        assert!(validate_model_parameter(Some("model$(whoami)")).is_err());
        assert!(validate_model_parameter(Some("model with spaces")).is_err());
        assert!(validate_model_parameter(Some("model<script>")).is_err());
    }

    #[test]
    fn test_construct_chat_payload_with_model() {
        let payload = construct_chat_payload(
            "Hello world",
            "client_123",
            Some("qwen2.5:3b"),
        )
        .expect("Payload construction should succeed");

        assert_eq!(payload["content"], "Hello world");
        assert_eq!(payload["client_message_id"], "client_123");
        assert_eq!(payload["model"], "qwen2.5:3b");
    }

    #[test]
    fn test_construct_chat_payload_without_model() {
        let payload = construct_chat_payload(
            "Hello world",
            "client_123",
            None,
        )
        .expect("Payload construction should succeed");

        assert_eq!(payload["content"], "Hello world");
        assert_eq!(payload["client_message_id"], "client_123");
        assert!(payload.get("model").is_none());
    }

    #[test]
    fn test_base64_roundtrip() {
        let original = vec![0u8, 1, 2, 255, 128, 64, 32, 16, 8, 4, 2, 1];
        let encoded = encode_base64(&original);
        let decoded = decode_base64(&encoded).expect("Decoded cleanly");
        assert_eq!(original, decoded);
    }

    #[test]
    fn test_bounded_audio_queue_drop_oldest_and_reset_flag() {
        let state = WakeWordStreamState::default();
        let (lock, _) = &*state.inner;

        // Frame is 2560 bytes
        let frame_pcm = vec![0u8; 2560];
        let _b64 = encode_base64(&frame_pcm);

        // Enqueue 4 frames (capacity limit)
        for i in 0..4 {
            let mut inner = lock.lock().unwrap();
            let reset_buffer = inner.need_reset;
            if reset_buffer { inner.need_reset = false; }
            inner.queue.push_back(AudioFrame {
                seq_id: i,
                pcm_bytes: frame_pcm.clone(),
                reset_buffer,
            });
            inner.total_enqueued += 1;
        }

        {
            let inner = lock.lock().unwrap();
            assert_eq!(inner.queue.len(), 4);
            assert_eq!(inner.dropped_frames, 0);
            assert_eq!(inner.queue.front().unwrap().seq_id, 0);
            assert_eq!(inner.queue.front().unwrap().reset_buffer, false);
        }

        // Push 5th frame - should drop oldest (seq 0) and flag need_reset
        {
            let mut inner = lock.lock().unwrap();
            if inner.queue.len() >= 4 {
                inner.queue.pop_front();
                inner.dropped_frames += 1;
                inner.need_reset = true;
            }
            let reset_buffer = inner.need_reset;
            if reset_buffer { inner.need_reset = false; }
            inner.queue.push_back(AudioFrame {
                seq_id: 4,
                pcm_bytes: frame_pcm.clone(),
                reset_buffer,
            });
            inner.total_enqueued += 1;
        }

        {
            let inner = lock.lock().unwrap();
            assert_eq!(inner.queue.len(), 4);
            assert_eq!(inner.dropped_frames, 1);
            // Oldest is now seq 1
            assert_eq!(inner.queue.front().unwrap().seq_id, 1);
            // Newest is seq 4 and must have reset_buffer = true because continuity was broken!
            assert_eq!(inner.queue.back().unwrap().seq_id, 4);
            assert_eq!(inner.queue.back().unwrap().reset_buffer, true);
        }
    }

    #[test]
    fn test_mutex_contention_benchmark() {
        use std::time::Instant;
        let state = WakeWordStreamState::default();
        let (lock, _) = &*state.inner;

        let iterations = 10_000;
        let start = Instant::now();
        for _ in 0..iterations {
            let mut inner = lock.lock().unwrap();
            inner.total_enqueued += 1;
        }
        let elapsed = start.elapsed();
        let avg_micros = elapsed.as_micros() as f64 / iterations as f64;
        println!("Average uncontended mutex lock time: {:.3} µs", avg_micros);
        // Ensure typical latency is well under 50 µs per lock
        assert!(avg_micros < 50.0);
    }

    #[test]
    fn test_enqueue_pcm_validation_and_capacity_metrics() {
        let state = WakeWordStreamState::default();
        // Reject invalid frame lengths
        assert!(state.enqueue_pcm(vec![0u8; 100], 0).is_err());

        let valid_pcm = vec![1u8; 2560];
        for seq in 0..6 {
            let res = state.enqueue_pcm(valid_pcm.clone(), seq).expect("enqueue ok");
            assert!(res.enqueued);
            assert!(res.queue_len <= 4);
        }

        let (lock, _) = &*state.inner;
        let inner = lock.lock().unwrap();
        assert_eq!(inner.queue.len(), 4);
        assert_eq!(inner.dropped_frames, 2);
        assert_eq!(inner.total_enqueued, 6);
        assert_eq!(inner.queue.front().unwrap().seq_id, 2);
        assert_eq!(inner.queue.back().unwrap().seq_id, 5);
    }

    #[test]
    fn test_mute_clears_queue_wakes_worker_and_sets_reset_after_unmute() {
        let state = WakeWordStreamState::default();
        let valid_pcm = vec![2u8; 2560];
        state.enqueue_pcm(valid_pcm.clone(), 0).unwrap();
        state.enqueue_pcm(valid_pcm.clone(), 1).unwrap();

        // Start a worker thread waiting after queue drains or during mute
        let state_worker = state.clone();
        let handle = std::thread::spawn(move || state_worker.pop_next_frame_blocking());

        // Drain initial frames? Wait: mute immediately flushes queue and leaves worker waiting, then shutdown wakes it
        state.set_muted(true).unwrap();
        {
            let inner = state.inner.0.lock().unwrap();
            assert_eq!(inner.queue.len(), 0);
            assert!(inner.need_reset);
        }

        // Enqueue while muted must not queue anything
        let r = state.enqueue_pcm(valid_pcm.clone(), 2).unwrap();
        assert!(!r.enqueued);
        assert_eq!(r.queue_len, 0);

        // Unmute and send new frame: must have reset_buffer = true
        state.set_muted(false).unwrap();
        state.enqueue_pcm(valid_pcm, 3).unwrap();

        let popped = handle.join().unwrap().expect("should receive post-unmute frame");
        assert_eq!(popped.seq_id, 3);
        assert!(popped.reset_buffer);
    }

    #[test]
    fn test_shutdown_wakes_waiting_worker_and_discards_stale_frames() {
        let state = WakeWordStreamState::default();
        state.enqueue_pcm(vec![3u8; 2560], 10).unwrap();

        // Drain first frame
        let f = state.pop_next_frame_blocking().unwrap();
        assert_eq!(f.seq_id, 10);

        // Now worker blocks on empty queue
        let state_worker = state.clone();
        let worker = std::thread::spawn(move || state_worker.pop_next_frame_blocking());
        std::thread::sleep(Duration::from_millis(20));

        // Shutdown wakes worker cleanly with None
        state.shutdown();
        let exited = worker.join().unwrap();
        assert!(exited.is_none());

        // Enqueue while shut down fails
        assert!(state.enqueue_pcm(vec![3u8; 2560], 11).is_err());

        // Restart leaves zero stale frames and flags reset
        state.reset_for_restart();
        state.enqueue_pcm(vec![4u8; 2560], 12).unwrap();
        let popped = state.pop_next_frame_blocking().unwrap();
        assert_eq!(popped.seq_id, 12);
        assert!(popped.reset_buffer);
    }

    #[test]
    fn test_concurrent_enqueue_dequeue() {
        let state = WakeWordStreamState::default();
        let producer_state = state.clone();
        let consumer_state = state.clone();

        let producer = std::thread::spawn(move || {
            for seq in 0..50u64 {
                producer_state.enqueue_pcm(vec![5u8; 2560], seq).unwrap();
                std::thread::sleep(Duration::from_micros(200));
            }
            std::thread::sleep(Duration::from_millis(30));
            producer_state.shutdown();
        });

        let consumer = std::thread::spawn(move || {
            let mut count = 0u64;
            while let Some(_frame) = consumer_state.pop_next_frame_blocking() {
                count += 1;
            }
            count
        });

        producer.join().unwrap();
        let consumed = consumer.join().unwrap();
        assert!(consumed >= 1);
    }

    #[test]
    fn test_persistent_http_connection_reuse_and_auth_header_over_loopback() {
        use std::io::{BufRead, BufReader};
        use std::net::TcpListener;
        use std::sync::atomic::AtomicUsize;

        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let accept_count = Arc::new(AtomicUsize::new(0));
        let accept_count_srv = accept_count.clone();

        let server = std::thread::spawn(move || {
            let (stream, _) = listener.accept().unwrap();
            accept_count_srv.fetch_add(1, Ordering::SeqCst);
            let mut writer = stream.try_clone().unwrap();
            let mut reader = BufReader::new(stream);

            // Handle 5 sequential requests on ONE persistent keep-alive TCP socket
            for _ in 0..5 {
                let mut content_len = 0usize;
                let mut auth_header = String::new();
                let mut line = String::new();
                loop {
                    line.clear();
                    let n = reader.read_line(&mut line).unwrap();
                    if n == 0 || line == "\r\n" {
                        break;
                    }
                    let lower = line.to_ascii_lowercase();
                    if lower.starts_with("content-length:") {
                        content_len = line.split(':').nth(1).unwrap().trim().parse().unwrap();
                    } else if lower.starts_with("x-aira-auth-token:") {
                        auth_header = line.split(':').nth(1).unwrap().trim().to_string();
                    }
                }
                let mut body = vec![0u8; content_len];
                reader.read_exact(&mut body).unwrap();
                assert_eq!(auth_header, "secret-rust-token-123");

                let resp_body = r#"{"detected":false,"score":0.02,"threshold":0.5,"state":"idle_listening","buffer_seconds":0.08}"#;
                let resp = format!(
                    "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: keep-alive\r\n\r\n{}",
                    resp_body.len(),
                    resp_body
                );
                writer.write_all(resp.as_bytes()).unwrap();
                writer.flush().unwrap();
            }
        });

        let client_stream = TcpStream::connect(("127.0.0.1", port)).unwrap();
        client_stream.set_read_timeout(Some(Duration::from_secs(2))).unwrap();
        let mut reader = BufReader::new(client_stream);

        for seq in 0..5 {
            let frame = AudioFrame {
                seq_id: seq,
                pcm_bytes: vec![0u8; 2560],
                reset_buffer: seq == 0,
            };
            let (val, should_close) =
                send_wake_word_http_frame(&mut reader, port, "secret-rust-token-123", &frame)
                    .expect("Persistent HTTP request should succeed");
            assert_eq!(val["detected"], false);
            assert!(!should_close);
        }

        server.join().unwrap();
        assert_eq!(accept_count.load(Ordering::SeqCst), 1);
    }

    #[test]
    fn test_http_auth_rejection_malformed_and_timeout_handling() {
        use std::io::BufReader;
        use std::net::TcpListener;

        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();

        let server = std::thread::spawn(move || {
            // Case 1: 401 Unauthorized
            {
                let (mut stream, _) = listener.accept().unwrap();
                let mut buf = [0u8; 4096];
                let _ = stream.read(&mut buf);
                stream
                    .write_all(b"HTTP/1.1 401 Unauthorized\r\nContent-Length: 2\r\n\r\n{}")
                    .unwrap();
            }
            // Case 2: Malformed JSON body
            {
                let (mut stream, _) = listener.accept().unwrap();
                let mut buf = [0u8; 4096];
                let _ = stream.read(&mut buf);
                stream
                    .write_all(b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\n{bad!")
                    .unwrap();
            }
            // Case 3: Ambiguous timeout (server accepts, reads request, never replies)
            {
                let (mut stream, _) = listener.accept().unwrap();
                let mut buf = [0u8; 4096];
                let _ = stream.read(&mut buf);
                std::thread::sleep(Duration::from_millis(250));
            }
            // Case 4: Chunked encoding response with Connection: close
            {
                let (mut stream, _) = listener.accept().unwrap();
                let mut buf = [0u8; 4096];
                let _ = stream.read(&mut buf);
                let json = r#"{"detected":true,"score":0.95,"threshold":0.5,"state":"triggered","buffer_seconds":0.08}"#;
                let resp = format!(
                    "HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n{:x}\r\n{}\r\n0\r\n\r\n",
                    json.len(),
                    json
                );
                stream.write_all(resp.as_bytes()).unwrap();
            }
        });

        let dummy_frame = AudioFrame {
            seq_id: 1,
            pcm_bytes: vec![0u8; 2560],
            reset_buffer: false,
        };

        // 1. 401 Unauthorized fails cleanly
        let s1 = TcpStream::connect(("127.0.0.1", port)).unwrap();
        let mut r1 = BufReader::new(s1);
        let e1 = send_wake_word_http_frame(&mut r1, port, "wrong", &dummy_frame).unwrap_err();
        assert!(e1.contains("401"));

        // 2. Malformed JSON fails cleanly
        let s2 = TcpStream::connect(("127.0.0.1", port)).unwrap();
        let mut r2 = BufReader::new(s2);
        let e2 = send_wake_word_http_frame(&mut r2, port, "tok", &dummy_frame).unwrap_err();
        assert!(e2.contains("Malformed JSON"));

        // 3. Timeout fails, zero retransmission, handle_transport_failure discards stale queue & flags reset
        let s3 = TcpStream::connect(("127.0.0.1", port)).unwrap();
        s3.set_read_timeout(Some(Duration::from_millis(60))).unwrap();
        let mut r3 = BufReader::new(s3);
        let state = WakeWordStreamState::default();
        state.enqueue_pcm(vec![9u8; 2560], 99).unwrap(); // stale queued frame
        assert!(send_wake_word_http_frame(&mut r3, port, "tok", &dummy_frame).is_err());
        state.handle_transport_failure();
        {
            let inner = state.inner.0.lock().unwrap();
            assert_eq!(inner.queue.len(), 0); // stale frames discarded!
            assert!(inner.need_reset);
            assert_eq!(inner.reconnect_count, 1);
        }
        // Next valid frame gets reset_buffer = true
        state.enqueue_pcm(vec![7u8; 2560], 100).unwrap();
        let next = state.pop_next_frame_blocking().unwrap();
        assert_eq!(next.seq_id, 100);
        assert!(next.reset_buffer);

        // 4. Chunked + Connection: close parsed accurately
        let s4 = TcpStream::connect(("127.0.0.1", port)).unwrap();
        let mut r4 = BufReader::new(s4);
        let (val4, should_close4) =
            send_wake_word_http_frame(&mut r4, port, "tok", &dummy_frame).unwrap();
        assert_eq!(val4["detected"], true);
        assert!(should_close4);

        server.join().unwrap();
    }

    #[test]
    fn test_execute_loopback_http_request_chunked_and_errors() {
        use std::io::{Read, Write};
        use std::net::TcpListener;

        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();

        let server = std::thread::spawn(move || {
            // 1. Chunked 200 OK JSON (e.g., STT response)
            {
                let (mut stream, _) = listener.accept().unwrap();
                let mut buf = [0u8; 4096];
                let _ = stream.read(&mut buf);
                let json = r#"{"text":"hello aira","language":"en","duration_seconds":1.2,"processing_time_ms":85.0,"model_name":"faster-whisper-base"}"#;
                let resp = format!(
                    "HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n{:x}\r\n{}\r\n0\r\n\r\n",
                    json.len(),
                    json
                );
                stream.write_all(resp.as_bytes()).unwrap();
                let _ = stream.flush();
                let _ = stream.shutdown(std::net::Shutdown::Write);
                let _ = stream.read(&mut buf);
            }
            // 2. HTTP 500 error propagation
            {
                let (mut stream, _) = listener.accept().unwrap();
                let mut buf = [0u8; 4096];
                let _ = stream.read(&mut buf);
                let err_json = r#"{"detail":"Audio transcription failed while processing audio."}"#;
                let resp = format!(
                    "HTTP/1.1 500 Internal Server Error\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
                    err_json.len(),
                    err_json
                );
                stream.write_all(resp.as_bytes()).unwrap();
                let _ = stream.flush();
                let _ = stream.shutdown(std::net::Shutdown::Write);
                let _ = stream.read(&mut buf);
            }
        });

        let ok_body = execute_loopback_http_request(
            port,
            "tok",
            "POST",
            "/api/v1/voice/transcribe",
            Some(r#"{"audio_base64":"dGVzdA==","language":"auto"}"#),
        )
        .expect("Chunked 200 OK should succeed");
        assert!(ok_body.contains("hello aira"));

        let err = execute_loopback_http_request(
            port,
            "tok",
            "POST",
            "/api/v1/voice/transcribe",
            Some(r#"{"audio_base64":"dGVzdA==","language":"auto"}"#),
        )
        .expect_err("HTTP 500 should return descriptive Err");
        assert!(err.contains("HTTP 500:"));
        assert!(err.contains("Audio transcription failed while processing audio."));

        server.join().unwrap();
    }

    #[test]
    fn test_wake_word_ipc_error_startup_grace_and_recovery_threshold() {
        // During initial sidecar startup, transient "Sidecar is not running" polls must not
        // prematurely abort wake-word at 500ms (~5 polls).
        assert!(!should_emit_wake_word_ipc_error(false, 1, true));
        assert!(!should_emit_wake_word_ipc_error(false, 5, true));
        assert!(!should_emit_wake_word_ipc_error(false, 49, true));
        assert!(should_emit_wake_word_ipc_error(false, 50, true));

        // Non-startup TCP errors tolerate short hiccups and signal at 8 failures
        assert!(!should_emit_wake_word_ipc_error(false, 5, false));
        assert!(should_emit_wake_word_ipc_error(false, 8, false));

        // After sidecar has connected once, transient hiccups tolerate up to 7 failures
        assert!(!should_emit_wake_word_ipc_error(true, 5, true));
        assert!(!should_emit_wake_word_ipc_error(true, 7, false));
        assert!(should_emit_wake_word_ipc_error(true, 8, false));
    }
}
