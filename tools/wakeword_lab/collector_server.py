"""Phase 2 — Local Interactive Voice Sample Collector Server (Explicit User-Initiated Recording Only).

Runs strictly on 127.0.0.1. Stores local 16kHz 16-bit mono WAV files under local_wakeword_data/raw/
(Git-ignored). Never uploads audio externally, never records continuously or without explicit user clicks.
"""

import argparse
from dataclasses import asdict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import time
import urllib.parse
import webbrowser

from tools.wakeword_lab.dataset_validator import validate_dataset

ROOT_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT_DIR / "local_wakeword_data"
RAW_DIR = DATA_DIR / "raw"
VALID_CATEGORIES = ("pos", "neg_similar", "neg_conv", "neg_bg")
SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9_.-]+\.wav$")

PROMPT_PLAN = [
    # 25 positive "Hey Aira" variations covering natural Indian-English cadence, speeds, volumes, and distances
    *[
        {"category": "pos", "prompt": "Hey Aira", "condition": f"natural_0.4m_{i}"}
        for i in range(1, 7)
    ],
    *[
        {"category": "pos", "prompt": "Hey Aira", "condition": f"fast_cadence_{i}"}
        for i in range(1, 5)
    ],
    *[
        {"category": "pos", "prompt": "Hey Aira", "condition": f"slow_relaxed_{i}"}
        for i in range(1, 5)
    ],
    *[
        {"category": "pos", "prompt": "Hey Aira", "condition": f"soft_volume_{i}"}
        for i in range(1, 4)
    ],
    *[
        {"category": "pos", "prompt": "Hey Aira", "condition": f"loud_emphatic_{i}"}
        for i in range(1, 4)
    ],
    *[
        {"category": "pos", "prompt": "Hey Aira", "condition": f"distance_0.8m_to_1m_{i}"}
        for i in range(1, 5)
    ],
    # 16 similar-sounding negative phrases
    {"category": "neg_similar", "prompt": "Hey Sara", "condition": "similar_1"},
    {"category": "neg_similar", "prompt": "Hey Sara", "condition": "similar_2"},
    {"category": "neg_similar", "prompt": "Hey Sara", "condition": "similar_3"},
    {"category": "neg_similar", "prompt": "Hey Mia", "condition": "similar_1"},
    {"category": "neg_similar", "prompt": "Hey Mia", "condition": "similar_2"},
    {"category": "neg_similar", "prompt": "Hey Mia", "condition": "similar_3"},
    {"category": "neg_similar", "prompt": "Hey Alexa", "condition": "similar_1"},
    {"category": "neg_similar", "prompt": "Hey Alexa", "condition": "similar_2"},
    {"category": "neg_similar", "prompt": "Hey Alexa", "condition": "similar_3"},
    {"category": "neg_similar", "prompt": "Hey Clara", "condition": "similar_1"},
    {"category": "neg_similar", "prompt": "Hey Clara", "condition": "similar_2"},
    {"category": "neg_similar", "prompt": "Hey Clara", "condition": "similar_3"},
    {"category": "neg_similar", "prompt": "Aira (alone, without Hey)", "condition": "partial_1"},
    {"category": "neg_similar", "prompt": "Aira (alone, without Hey)", "condition": "partial_2"},
    {"category": "neg_similar", "prompt": "Hey Tara / Area", "condition": "similar_other_1"},
    {"category": "neg_similar", "prompt": "Hey Tera / Era", "condition": "similar_other_2"},
    # 6 ordinary conversational speech negatives (3-6s)
    {"category": "neg_conv", "prompt": "Speak 3-5s normal conversation: 'What is the weather like today?'", "condition": "conv_1"},
    {"category": "neg_conv", "prompt": "Speak 3-5s normal conversation: 'Can you summarize these notes for me?'", "condition": "conv_2"},
    {"category": "neg_conv", "prompt": "Speak 3-5s normal conversation: 'Please set a reminder for tomorrow morning.'", "condition": "conv_3"},
    {"category": "neg_conv", "prompt": "Speak 3-5s casual speech in natural accent (without Hey Aira)", "condition": "conv_4"},
    {"category": "neg_conv", "prompt": "Speak 3-5s sentence mentioning work or coding (without Hey Aira)", "condition": "conv_5"},
    {"category": "neg_conv", "prompt": "Speak 3-5s sentence with word 'air' or 'area' in context", "condition": "conv_6"},
    # 5 silence & background noise samples (3-5s)
    {"category": "neg_bg", "prompt": "Stay quiet for 3s (room silence baseline)", "condition": "silence_1"},
    {"category": "neg_bg", "prompt": "Stay quiet for 3s (laptop fan / room ambient)", "condition": "ambient_2"},
    {"category": "neg_bg", "prompt": "Type on keyboard / move mouse for 3s", "condition": "keyboard_3"},
    {"category": "neg_bg", "prompt": "Background ambient noise / distant speech 3-4s", "condition": "bg_speech_4"},
    {"category": "neg_bg", "prompt": "Chair movement / ambient room sound 3s", "condition": "ambient_5"},
]

HTML_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Aira AI — Local Wake-Word Sample Studio</title>
<style>
  body { font-family: system-ui, -apple-system, sans-serif; background:#0f172a; color:#e2e8f0; margin:0; padding:24px; }
  .wrap { max-width: 960px; margin: 0 auto; }
  h1 { margin: 0 0 6px; font-size: 22px; color:#38bdf8; }
  .sub { color:#94a3b8; margin-bottom:18px; font-size:13px; }
  .card { background:#1e293b; border:1px solid #334155; border-radius:12px; padding:18px; margin-bottom:16px; }
  .row { display:flex; gap:12px; flex-wrap:wrap; align-items:center; }
  .pill { background:#0f172a; border:1px solid #334155; border-radius:999px; padding:6px 12px; font-size:13px; }
  .ok { color:#34d399; border-color:#059669; }
  .warn { color:#fbbf24; border-color:#b45309; }
  .err { color:#f87171; border-color:#b91c1c; }
  button { border:none; border-radius:8px; padding:10px 16px; font-weight:600; cursor:pointer; font-size:14px; }
  .btn-rec { background:#0ea5e9; color:#082f49; }
  .btn-stop { background:#ef4444; color:#fff; }
  .btn-sec { background:#334155; color:#e2e8f0; padding:6px 10px; font-size:12px; }
  .btn-del { background:#7f1d1d; color:#fecaca; padding:6px 10px; font-size:12px; }
  button:disabled { opacity:0.5; cursor:not-allowed; }
  .prompt-box { font-size:20px; font-weight:700; color:#f8fafc; margin:10px 0 4px; }
  .cond-tag { font-size:13px; color:#38bdf8; margin-bottom:12px; }
  table { width:100%; border-collapse:collapse; font-size:13px; }
  th, td { text-align:left; padding:8px 6px; border-bottom:1px solid #334155; }
  th { color:#94a3b8; font-weight:600; }
  select { background:#0f172a; color:#e2e8f0; border:1px solid #334155; border-radius:6px; padding:8px; font-size:13px; }
</style>
</head>
<body>
<div class="wrap">
  <h1>Aira AI — Local Wake-Word Recorder (Phase 2)</h1>
  <div class="sub">100% local loopback studio. Recordings stay on disk under <code>local_wakeword_data/raw/</code> (Git-ignored). Mic activates ONLY when you click Start Recording.</div>

  <div class="card">
    <div class="row" id="progressBar">Loading...</div>
    <div id="deficitsBox" style="margin-top:10px; font-size:13px; color:#fbbf24;"></div>
  </div>

  <div class="card">
    <div class="row" style="justify-content:space-between;">
      <div>
        <label style="font-size:12px; color:#94a3b8;">Next Guided Prompt:</label>
        <div class="prompt-box" id="curPrompt">—</div>
        <div class="cond-tag" id="curCond">—</div>
      </div>
      <div>
        <select id="promptSelect"></select>
      </div>
    </div>
    <div class="row">
      <button class="btn-rec" id="btnStart">Start Recording</button>
      <button class="btn-stop" id="btnStop" disabled>Stop & Save Clip</button>
      <span id="recStatus" style="font-size:13px; color:#94a3b8;">Idle (microphone closed)</span>
    </div>
  </div>

  <div class="card">
    <h3 style="margin-top:0; font-size:16px;">Recorded Samples</h3>
    <table>
      <thead>
        <tr><th>Category</th><th>Condition / Prompt</th><th>Dur (s)</th><th>dBFS</th><th>Valid</th><th>Actions</th></tr>
      </thead>
      <tbody id="samplesBody"></tbody>
    </table>
  </div>
</div>

<script>
const PROMPT_PLAN = __PROMPT_PLAN__;
let currentIdx = 0;
let audioCtx = null, mediaStream = null, sourceNode = null, procNode = null;
let pcmChunks = [];

function resampleLinear(samples, srcRate, dstRate) {
  if (srcRate === dstRate) return samples;
  const ratio = srcRate / dstRate;
  const outLen = Math.floor(samples.length / ratio);
  const out = new Float32Array(outLen);
  for (let i = 0; i < outLen; i++) {
    const pos = i * ratio;
    const idx = Math.floor(pos);
    const frac = pos - idx;
    const s0 = samples[idx] || 0;
    const s1 = samples[Math.min(idx + 1, samples.length - 1)] || 0;
    out[i] = s0 + frac * (s1 - s0);
  }
  return out;
}

function encodeWav16k(floatSamples) {
  const buf = new ArrayBuffer(44 + floatSamples.length * 2);
  const view = new DataView(buf);
  const writeStr = (off, s) => { for (let i=0;i<s.length;i++) view.setUint8(off+i, s.charCodeAt(i)); };
  writeStr(0, 'RIFF');
  view.setUint32(4, 36 + floatSamples.length * 2, true);
  writeStr(8, 'WAVEfmt ');
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, 16000, true);
  view.setUint32(28, 32000, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeStr(36, 'data');
  view.setUint32(40, floatSamples.length * 2, true);
  for (let i = 0; i < floatSamples.length; i++) {
    const s = Math.max(-1, Math.min(1, floatSamples[i]));
    view.setInt16(44 + i * 2, s < 0 ? s * 32768 : s * 32767, true);
  }
  return buf;
}

function renderPromptSelector(existingConds) {
  const sel = document.getElementById('promptSelect');
  sel.innerHTML = '';
  let firstTodo = -1;
  PROMPT_PLAN.forEach((p, idx) => {
    const done = existingConds.has(p.category + '::' + p.condition);
    if (!done && firstTodo === -1) firstTodo = idx;
    const opt = document.createElement('option');
    opt.value = idx;
    opt.textContent = (done ? '[Done] ' : '[ ] ') + p.category + ' — ' + p.prompt + ' (' + p.condition + ')';
    sel.appendChild(opt);
  });
  if (firstTodo !== -1) currentIdx = firstTodo;
  sel.value = String(currentIdx);
  updatePromptDisplay();
}

function updatePromptDisplay() {
  const p = PROMPT_PLAN[currentIdx] || PROMPT_PLAN[0];
  document.getElementById('curPrompt').textContent = p.prompt;
  document.getElementById('curCond').textContent = 'Category: ' + p.category + ' | Condition: ' + p.condition;
}

document.getElementById('promptSelect').addEventListener('change', (e) => {
  currentIdx = parseInt(e.target.value, 10) || 0;
  updatePromptDisplay();
});

async function refreshState() {
  const res = await fetch('/api/list');
  const data = await res.json();
  const vc = data.valid_counts;
  document.getElementById('progressBar').innerHTML = `
    <span class="pill ${vc.pos >= 20 ? 'ok' : 'warn'}">Positives ("Hey Aira"): ${vc.pos} / 25 (min 20)</span>
    <span class="pill ${vc.neg_similar >= 8 ? 'ok' : 'warn'}">Similar Negs: ${vc.neg_similar} / 16 (min 8)</span>
    <span class="pill ${vc.neg_conv >= 4 ? 'ok' : 'warn'}">Conversation: ${vc.neg_conv} / 6 (min 4)</span>
    <span class="pill ${vc.neg_bg >= 3 ? 'ok' : 'warn'}">Silence / BG: ${vc.neg_bg} / 5 (min 3)</span>
    <span class="pill ${data.ready_for_training ? 'ok' : 'warn'}">Training Ready: ${data.ready_for_training ? 'YES' : 'NO'}</span>
  `;
  document.getElementById('deficitsBox').textContent =
    data.deficits.length ? 'Remaining: ' + data.deficits.join(' | ') : 'All minimum counts & validation checks satisfied! Ready for Phase 4 training.';

  const existingConds = new Set(data.samples.filter(s => s.valid).map(s => s.category + '::' + s.condition_tag));
  renderPromptSelector(existingConds);

  const tbody = document.getElementById('samplesBody');
  tbody.innerHTML = '';
  data.samples.slice().reverse().forEach((s) => {
    const fname = s.filepath.split(/[\\\\/]/).pop();
    const tr = document.createElement('tr');
    tr.innerHTML = `
      <td>${s.category}</td>
      <td><b>${s.prompt_text}</b><br><span style="color:#94a3b8;font-size:11px;">${s.condition_tag}</span></td>
      <td>${s.duration_sec}s</td>
      <td>${s.dbfs} dBFS</td>
      <td>${s.valid ? '<span class="ok">VALID</span>' : '<span class="err">' + s.reasons.join(', ') + '</span>'}</td>
      <td>
        <audio controls preload="none" src="/api/audio/${s.category}/${fname}" style="height:28px; vertical-align:middle;"></audio>
        <button class="btn-sec" onclick="rerecord('${s.category}','${fname}','${s.condition_tag}')">Re-record</button>
        <button class="btn-del" onclick="delSample('${s.category}','${fname}')">Delete</button>
      </td>
    `;
    tbody.appendChild(tr);
  });
}

window.delSample = async (cat, fname) => {
  await fetch('/api/delete', {
    method: 'POST',
    headers: {'Content-Type':'application/json'},
    body: JSON.stringify({ category: cat, filename: fname })
  });
  await refreshState();
};

window.rerecord = async (cat, fname, cond) => {
  await delSample(cat, fname);
  const idx = PROMPT_PLAN.findIndex(p => p.category === cat && p.condition === cond);
  if (idx >= 0) {
    currentIdx = idx;
    document.getElementById('promptSelect').value = String(idx);
    updatePromptDisplay();
  }
};

document.getElementById('btnStart').addEventListener('click', async () => {
  const statusEl = document.getElementById('recStatus');
  try {
    pcmChunks = [];
    mediaStream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
    audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    if (audioCtx.state === 'suspended') await audioCtx.resume();
    sourceNode = audioCtx.createMediaStreamSource(mediaStream);
    procNode = audioCtx.createScriptProcessor(4096, 1, 1);
    procNode.onaudioprocess = (ev) => {
      pcmChunks.push(new Float32Array(ev.inputBuffer.getChannelData(0)));
    };
    sourceNode.connect(procNode);
    procNode.connect(audioCtx.destination);
    document.getElementById('btnStart').disabled = true;
    document.getElementById('btnStop').disabled = false;
    statusEl.textContent = 'Recording explicitly... speak now, then click Stop & Save';
    statusEl.style.color = '#f87171';
  } catch (err) {
    statusEl.textContent = 'Mic error: ' + err.message;
  }
});

document.getElementById('btnStop').addEventListener('click', async () => {
  const statusEl = document.getElementById('recStatus');
  const srcRate = audioCtx ? audioCtx.sampleRate : 48000;
  try {
    if (procNode) procNode.disconnect();
    if (sourceNode) sourceNode.disconnect();
    if (mediaStream) mediaStream.getTracks().forEach(t => t.stop());
    if (audioCtx && audioCtx.state !== 'closed') await audioCtx.close();
  } catch {}
  document.getElementById('btnStart').disabled = false;
  document.getElementById('btnStop').disabled = true;

  const totalLen = pcmChunks.reduce((acc, c) => acc + c.length, 0);
  const merged = new Float32Array(totalLen);
  let off = 0;
  for (const c of pcmChunks) { merged.set(c, off); off += c.length; }
  const resampled = resampleLinear(merged, srcRate, 16000);
  const wavBuf = encodeWav16k(resampled);
  const bytes = new Uint8Array(wavBuf);
  let bin = '';
  for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
  const b64 = btoa(bin);

  const p = PROMPT_PLAN[currentIdx] || PROMPT_PLAN[0];
  statusEl.textContent = 'Saving and validating clip locally...';
  statusEl.style.color = '#38bdf8';

  const saveRes = await fetch('/api/save', {
    method: 'POST',
    headers: {'Content-Type':'application/json'},
    body: JSON.stringify({ category: p.category, prompt: p.prompt, condition: p.condition, wav_base64: b64 })
  });
  const saveJson = await saveRes.json();
  statusEl.textContent = saveJson.valid
    ? 'Saved cleanly (' + saveJson.duration_sec + 's, ' + saveJson.dbfs + ' dBFS)'
    : 'Saved with warning: ' + (saveJson.reasons || []).join(', ');
  statusEl.style.color = saveJson.valid ? '#34d399' : '#fbbf24';
  await refreshState();
});

refreshState();
</script>
</body>
</html>
"""


def _read_metadata() -> dict:
    meta_path = RAW_DIR / "metadata.json"
    if meta_path.is_file():
        try:
            return json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def _write_metadata(meta: dict) -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    (RAW_DIR / "metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")


class CollectorHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # Suppress raw payload logging; keep clean console output
        pass

    def _send_json(self, payload: dict, code: int = 200) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/":
            html = HTML_PAGE.replace("__PROMPT_PLAN__", json.dumps(PROMPT_PLAN)).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)
            return

        if parsed.path == "/api/list":
            summary = validate_dataset(DATA_DIR, DATA_DIR / "validated_manifest.json")
            self._send_json(
                {
                    "ready_for_training": summary.ready_for_training,
                    "valid_counts": summary.valid_counts,
                    "rejected_counts": summary.rejected_counts,
                    "deficits": summary.deficits,
                    "samples": [asdict(s) for s in summary.samples],
                }
            )
            return

        if parsed.path.startswith("/api/audio/"):
            parts = parsed.path[len("/api/audio/") :].split("/", 1)
            if len(parts) == 2 and parts[0] in VALID_CATEGORIES and SAFE_FILENAME_RE.match(parts[1]):
                target = RAW_DIR / parts[0] / parts[1]
                if target.is_file():
                    data = target.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", "audio/wav")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
            self.send_error(HTTPStatus.NOT_FOUND)
            return

        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self):
        import base64

        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > 10 * 1024 * 1024:
            self._send_json({"error": "Invalid payload size"}, 400)
            return

        body = json.loads(self.rfile.read(length).decode("utf-8"))
        if self.path == "/api/save":
            cat = str(body.get("category", ""))
            prompt = str(body.get("prompt", ""))
            cond = str(body.get("condition", "sample"))
            b64 = str(body.get("wav_base64", ""))
            if cat not in VALID_CATEGORIES or not b64:
                self._send_json({"error": "Invalid category or empty audio"}, 400)
                return

            wav_bytes = base64.b64decode(b64)
            cat_dir = RAW_DIR / cat
            cat_dir.mkdir(parents=True, exist_ok=True)
            safe_cond = re.sub(r"[^A-Za-z0-9_-]", "_", cond)
            fname = f"{cat}_{safe_cond}_{int(time.time() * 1000)}.wav"
            out_path = cat_dir / fname
            out_path.write_bytes(wav_bytes)

            meta = _read_metadata()
            meta[f"{cat}/{fname}"] = {
                "id": out_path.stem,
                "prompt": prompt,
                "condition": cond,
            }
            _write_metadata(meta)

            summary = validate_dataset(DATA_DIR, DATA_DIR / "validated_manifest.json")
            matched = next((s for s in summary.samples if s.filepath == str(out_path)), None)
            self._send_json(asdict(matched) if matched else {"valid": False, "reasons": ["validation_missing"]})
            return

        if self.path == "/api/delete":
            cat = str(body.get("category", ""))
            fname = str(body.get("filename", ""))
            if cat not in VALID_CATEGORIES or not SAFE_FILENAME_RE.match(fname):
                self._send_json({"error": "Invalid delete target"}, 400)
                return
            target = RAW_DIR / cat / fname
            if target.is_file():
                target.unlink()
            meta = _read_metadata()
            meta.pop(f"{cat}/{fname}", None)
            _write_metadata(meta)
            validate_dataset(DATA_DIR, DATA_DIR / "validated_manifest.json")
            self._send_json({"deleted": True})
            return

        self.send_error(HTTPStatus.NOT_FOUND)


def main():
    parser = argparse.ArgumentParser(description="Local Wake-Word Voice Sample Studio")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    server = ThreadingHTTPServer(("127.0.0.1", args.port), CollectorHandler)
    url = f"http://127.0.0.1:{args.port}/"
    print(f"Aira Local Wake-Word Collector running at {url}")
    print(f"Recordings stored locally at {RAW_DIR} (excluded from Git).")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nCollector stopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
