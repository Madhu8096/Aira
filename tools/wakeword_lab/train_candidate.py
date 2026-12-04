"""Phase 4 — Experimental Candidate Model Trainer for Human-Voice 'Hey Aira'.

Trains strictly on `train` split + selects hyperparameters on `val` split from `validated_manifest.json`.
Never touches the held-out `test` split and never modifies the production `hey_aira.onnx`.
Exports strictly to `backend/app/resources/models/experimental/hey_aira_candidate.onnx`.
"""

import hashlib
import json
import logging
import os
import subprocess
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import onnx
from onnx import TensorProto, helper
import onnxruntime as ort
from openwakeword.utils import AudioFeatures
from scipy import signal
from sklearn.neural_network import MLPClassifier

from tools.wakeword_lab.dataset_validator import read_pcm_wav

logger = logging.getLogger("aira.wakeword_lab.trainer")

CHUNK_SAMPLES = 1280  # 80ms @ 16kHz


def trim_speech_with_padding(
    pcm: np.ndarray,
    lead_samples: int = 3200,
    trail_samples: int = 8960,
) -> Tuple[np.ndarray, int]:
    """Locate active speech offset and frame clip with realistic leading/trailing context.

    Returns (padded_int16_stream, speech_end_sample_index).
    """
    if len(pcm) == 0:
        return np.zeros(CHUNK_SAMPLES * 20, dtype=np.int16), CHUNK_SAMPLES * 16

    f = pcm.astype(np.float32) / 32768.0
    frame_len = 320  # 20ms
    rms_vals = [
        float(np.sqrt(np.mean(f[i : i + frame_len] ** 2)))
        for i in range(0, max(1, len(f) - frame_len + 1), frame_len)
    ]
    peak_rms = max(rms_vals) if rms_vals else 0.0
    gate = max(0.008, peak_rms * 0.12)
    active_idx = [idx for idx, r in enumerate(rms_vals) if r >= gate]

    if active_idx:
        start_sample = max(0, active_idx[0] * frame_len - 800)
        end_sample = min(len(pcm), (active_idx[-1] + 1) * frame_len + 800)
        core = pcm[start_sample:end_sample]
    else:
        core = pcm

    lead = np.zeros(lead_samples, dtype=np.int16)
    trail = np.zeros(trail_samples, dtype=np.int16)
    stream = np.concatenate([lead, core, trail])
    if len(stream) < 25600:
        stream = np.concatenate([stream, np.zeros(25600 - len(stream), dtype=np.int16)])
    speech_end_idx = lead_samples + len(core)
    return stream.astype(np.int16), speech_end_idx


def extract_speech_end_windows(
    fe: AudioFeatures,
    pcm: np.ndarray,
    offsets_from_speech_end: Tuple[int, ...] = (0, 1),
) -> List[np.ndarray]:
    """Stream padded audio through AudioFeatures and extract windows aligned cleanly at phrase end."""
    stream, speech_end_idx = trim_speech_with_padding(pcm)
    fe.reset()
    all_feats: List[np.ndarray] = []
    for i in range(0, len(stream) - CHUNK_SAMPLES + 1, CHUNK_SAMPLES):
        fe(stream[i : i + CHUNK_SAMPLES])
        all_feats.append(fe.get_features(16).reshape(1536).astype(np.float32))

    if not all_feats:
        return []

    end_chunk_idx = min(len(all_feats) - 1, max(15, speech_end_idx // CHUNK_SAMPLES))
    windows: List[np.ndarray] = []
    for off in offsets_from_speech_end:
        idx = end_chunk_idx + off
        if 15 <= idx < len(all_feats):
            windows.append(all_feats[idx])
    if not windows:
        windows.append(all_feats[min(len(all_feats) - 1, end_chunk_idx)])
    return windows


# Backwards-compatible alias
extract_positive_windows = extract_speech_end_windows


def extract_negative_windows(
    fe: AudioFeatures,
    pcm: np.ndarray,
    stride_chunks: int = 1,
) -> List[np.ndarray]:
    """Slide over negative clip (similar phrases, conversation, silence/noise) in 80ms steps."""
    stream = np.concatenate([np.zeros(2560, dtype=np.int16), pcm, np.zeros(10240, dtype=np.int16)])
    fe.reset()
    windows: List[np.ndarray] = []
    n_chunks = (len(stream) - CHUNK_SAMPLES) // CHUNK_SAMPLES
    for idx in range(n_chunks):
        fe(stream[idx * CHUNK_SAMPLES : (idx + 1) * CHUNK_SAMPLES])
        if idx >= 10 and ((idx - 10) % stride_chunks == 0):
            windows.append(fe.get_features(16).reshape(1536).astype(np.float32))
    return windows


def augment_speech_clip(
    pcm: np.ndarray,
    rng: np.random.Generator,
    bg_clips: List[np.ndarray],
) -> List[np.ndarray]:
    """Generate mild, pronunciation-preserving augmentations symmetrically for speech clips."""
    variants: List[np.ndarray] = [pcm]

    # 1. Mild tempo variations (0.92x faster, 1.08x slower)
    for factor in (0.92, 1.08):
        n_target = max(CHUNK_SAMPLES, int(len(pcm) * factor))
        res = signal.resample(pcm.astype(np.float32), n_target)
        variants.append(np.clip(res, -32768, 32767).astype(np.int16))

    # 2. Gain scaling matching close/normal/desk mic distance
    for gain in (0.40, 0.70, 1.35):
        scaled = np.clip(pcm.astype(np.float32) * gain, -32768, 32767).astype(np.int16)
        variants.append(scaled)

    # 3. Ambient noise mixing (synthetic SNR 16dB & real room bg clip if available)
    sig_power = float(np.mean((pcm.astype(np.float32)) ** 2))
    if sig_power > 1.0:
        noise_power = sig_power / (10.0 ** (16.0 / 10.0))
        noise = rng.normal(0.0, np.sqrt(noise_power), size=len(pcm))
        variants.append(np.clip(pcm.astype(np.float32) + noise, -32768, 32767).astype(np.int16))

        if bg_clips:
            bg = bg_clips[int(rng.integers(0, len(bg_clips)))]
            if len(bg) >= len(pcm):
                start = int(rng.integers(0, len(bg) - len(pcm) + 1))
                bg_seg = bg[start : start + len(pcm)].astype(np.float32)
            else:
                repeats = (len(pcm) // max(1, len(bg))) + 1
                bg_seg = np.tile(bg.astype(np.float32), repeats)[: len(pcm)]
            bg_pow = float(np.mean(bg_seg ** 2))
            if bg_pow > 1.0:
                target_bg_pow = sig_power / (10.0 ** (15.0 / 10.0))
                scale = np.sqrt(target_bg_pow / bg_pow)
                variants.append(np.clip(pcm.astype(np.float32) + bg_seg * scale, -32768, 32767).astype(np.int16))

    return variants


# Backwards-compatible alias
augment_positive_clip = augment_speech_clip


def _extract_val_streams(
    fe: AudioFeatures,
    val_wavs: List[Tuple[str, np.ndarray]],
) -> List[Tuple[str, np.ndarray]]:
    """Pre-extract streaming AudioFeatures matrices once for validation items."""
    out: List[Tuple[str, np.ndarray]] = []
    for cat, pcm in val_wavs:
        stream = np.concatenate([np.zeros(3840, dtype=np.int16), pcm, np.zeros(14080, dtype=np.int16)])
        fe.reset()
        feats = []
        for i in range(0, len(stream) - CHUNK_SAMPLES + 1, CHUNK_SAMPLES):
            fe(stream[i : i + CHUNK_SAMPLES])
            feats.append(fe.get_features(16).reshape(1536).astype(np.float32))
        mat = np.array(feats, dtype=np.float32) if feats else np.empty((0, 1536), dtype=np.float32)
        out.append((cat, mat))
    return out


def _score_val_streams(
    clf: MLPClassifier,
    val_streams: List[Tuple[str, np.ndarray]],
) -> Tuple[List[float], List[float]]:
    val_pos_scores, val_neg_scores = [], []
    for cat, mat in val_streams:
        peak = float(np.max(clf.predict_proba(mat)[:, 1])) if len(mat) > 0 else 0.0
        if cat == "pos":
            val_pos_scores.append(peak)
        else:
            val_neg_scores.append(peak)
    return val_pos_scores, val_neg_scores


def export_mlp_to_onnx(clf: MLPClassifier, output_path: Path) -> Tuple[int, str]:
    """Export MLPClassifier strictly to ONNX [batch, 16, 96] -> [batch, 1]."""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    W1 = clf.coefs_[0].astype(np.float32)
    b1 = clf.intercepts_[0].astype(np.float32)
    W2 = clf.coefs_[1].astype(np.float32)
    b2 = clf.intercepts_[1].astype(np.float32)
    W3 = clf.coefs_[2].astype(np.float32)
    b3 = clf.intercepts_[2].astype(np.float32)

    input_tensor = helper.make_tensor_value_info("input", TensorProto.FLOAT, ["batch", 16, 96])
    output_tensor = helper.make_tensor_value_info("output", TensorProto.FLOAT, ["batch", 1])

    shape_init = helper.make_tensor("shape_flat", TensorProto.INT64, [2], [-1, 1536])
    inits = [
        shape_init,
        helper.make_tensor("W1", TensorProto.FLOAT, W1.shape, W1.flatten()),
        helper.make_tensor("b1", TensorProto.FLOAT, b1.shape, b1.flatten()),
        helper.make_tensor("W2", TensorProto.FLOAT, W2.shape, W2.flatten()),
        helper.make_tensor("b2", TensorProto.FLOAT, b2.shape, b2.flatten()),
        helper.make_tensor("W3", TensorProto.FLOAT, W3.shape, W3.flatten()),
        helper.make_tensor("b3", TensorProto.FLOAT, b3.shape, b3.flatten()),
    ]
    nodes = [
        helper.make_node("Reshape", ["input", "shape_flat"], ["flat_features"]),
        helper.make_node("Gemm", ["flat_features", "W1", "b1"], ["dense1"]),
        helper.make_node("Relu", ["dense1"], ["relu1"]),
        helper.make_node("Gemm", ["relu1", "W2", "b2"], ["dense2"]),
        helper.make_node("Relu", ["dense2"], ["relu2"]),
        helper.make_node("Gemm", ["relu2", "W3", "b3"], ["dense3"]),
        helper.make_node("Sigmoid", ["dense3"], ["output"]),
    ]
    graph = helper.make_graph(
        nodes,
        "hey_aira_candidate_classifier",
        [input_tensor],
        [output_tensor],
        initializer=inits,
    )
    model = helper.make_model(
        graph,
        producer_name="aira_wakeword_human_retrain",
        opset_imports=[helper.make_opsetid("", 14)],
    )
    onnx.checker.check_model(model)
    onnx.save(model, str(output_path))

    sess = ort.InferenceSession(str(output_path), providers=["CPUExecutionProvider"])
    in_meta = [(i.name, i.shape, i.type) for i in sess.get_inputs()]
    out_meta = [(o.name, o.shape, o.type) for o in sess.get_outputs()]
    if in_meta[0][1][1:] != [16, 96] or out_meta[0][1][1:] != [1]:
        raise RuntimeError(f"Unexpected exported ONNX shapes: in={in_meta}, out={out_meta}")

    data = output_path.read_bytes()
    return len(data), hashlib.sha256(data).hexdigest()


def train_experimental_candidate(
    manifest_path: Path,
    output_onnx_path: Path,
    production_onnx_path: Path,
    seed: int = 42,
) -> Dict[str, object]:
    """Train candidate ONNX strictly from train+val human clips; never touch held-out test or production ONNX."""
    if output_onnx_path.resolve() == production_onnx_path.resolve():
        raise RuntimeError("Safety abort: candidate output path must never equal production ONNX path.")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not manifest.get("ready_for_training"):
        raise RuntimeError(
            f"Dataset is not ready for training. Deficits: {manifest.get('deficits')}"
        )

    rng = np.random.default_rng(seed)
    fe = AudioFeatures(inference_framework="onnx")

    train_items = manifest["splits"]["train"]
    val_items = manifest["splits"]["val"]

    train_pos_wavs: List[np.ndarray] = []
    train_neg_items: List[Tuple[str, np.ndarray]] = []
    bg_clips: List[np.ndarray] = []

    for item in train_items:
        _, _, _, pcm = read_pcm_wav(Path(item["filepath"]))
        if item["category"] == "pos":
            train_pos_wavs.append(pcm)
        else:
            train_neg_items.append((item["category"], pcm))
            if item["category"] == "neg_bg":
                bg_clips.append(pcm)

    val_wavs: List[Tuple[str, np.ndarray]] = []
    for item in val_items:
        _, _, _, pcm = read_pcm_wav(Path(item["filepath"]))
        val_wavs.append((item["category"], pcm))
    val_streams = _extract_val_streams(fe, val_wavs)

    # Extract positives tightly aligned around speech offset
    X_pos: List[np.ndarray] = []
    for pcm in train_pos_wavs:
        for aug in augment_speech_clip(pcm, rng, bg_clips):
            X_pos.extend(extract_speech_end_windows(fe, aug, offsets_from_speech_end=(0, 1)))

    # Extract hard similar negatives symmetrically augmented (stride=1 + aligned phrase-end windows)
    X_neg_hard: List[np.ndarray] = []
    X_neg_other: List[np.ndarray] = []
    for cat, pcm in train_neg_items:
        if cat == "neg_similar":
            for aug in augment_speech_clip(pcm, rng, bg_clips):
                X_neg_hard.extend(extract_negative_windows(fe, aug, stride_chunks=1))
                X_neg_hard.extend(extract_speech_end_windows(fe, aug, offsets_from_speech_end=(-1, 0, 1, 2)))
        else:
            X_neg_other.extend(extract_negative_windows(fe, pcm, stride_chunks=2))

    # Add local offline Piper hard-negative anchor phrases when training real dataset (never cloud)
    piper_exe = r"C:\Users\Dell\AppData\Local\AiraAI\runtimes\piper\piper.exe"
    piper_models = [
        r"C:\Users\Dell\AppData\Local\AiraAI\models\tts\en_US-libritts_r-medium.onnx",
        r"C:\Users\Dell\AppData\Local\AiraAI\models\tts\hi_IN-rohan-medium.onnx",
    ]
    if len(train_pos_wavs) >= 10 and os.path.isfile(piper_exe):
        anchor_phrases = [
            "Hey Mia", "Hey Sara", "Hey Clara", "Hey Tara", "Hey Maya",
            "Hey Vera", "Hey Ira", "Hey Siri", "Hey Alexa", "Area", "Era", "Aira", "Hey",
        ]
        for model_path in piper_models:
            if not os.path.isfile(model_path):
                continue
            cfg_path = f"{model_path}.modified.json"
            for phrase in anchor_phrases:
                for lscale in (0.90, 1.05):
                    cmd = [piper_exe, "--model", model_path, "--output-raw", "--length-scale", str(lscale)]
                    if os.path.isfile(cfg_path):
                        cmd.extend(["--config", cfg_path])
                    try:
                        proc = subprocess.run(cmd, input=phrase.encode("utf-8"), capture_output=True, timeout=15)
                        if proc.returncode == 0 and proc.stdout:
                            pcm_22k = np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32)
                            n16 = max(CHUNK_SAMPLES, int(len(pcm_22k) * 16000 / 22050))
                            pcm_16k = np.clip(signal.resample(pcm_22k, n16), -32768, 32767).astype(np.int16)
                            X_neg_hard.extend(extract_negative_windows(fe, pcm_16k, stride_chunks=1))
                            X_neg_hard.extend(extract_speech_end_windows(fe, pcm_16k, offsets_from_speech_end=(0, 1)))
                    except Exception:
                        pass

    # Add synthetic Gaussian silence/noise negatives
    for _ in range(12):
        noise = rng.normal(0.0, 220.0, 32000).astype(np.int16)
        X_neg_other.extend(extract_negative_windows(fe, noise, stride_chunks=2))

    if len(X_pos) == 0 or (len(X_neg_hard) + len(X_neg_other)) == 0:
        raise RuntimeError("Empty feature extraction on train split.")

    X_pos_arr = np.array(X_pos, dtype=np.float32)
    X_neg_hard_arr = np.array(X_neg_hard, dtype=np.float32) if X_neg_hard else np.empty((0, 1536), dtype=np.float32)
    X_neg_other_arr = np.array(X_neg_other, dtype=np.float32) if X_neg_other else np.empty((0, 1536), dtype=np.float32)

    # Always retain ALL hard similar negative windows; cap only redundant background/conv windows
    max_other = max(len(X_pos_arr) * 2, 400)
    if len(X_neg_other_arr) > max_other:
        idx = rng.choice(len(X_neg_other_arr), size=max_other, replace=False)
        X_neg_other_kept = X_neg_other_arr[idx]
    else:
        X_neg_other_kept = X_neg_other_arr

    X_neg_all = np.vstack([X_neg_hard_arr, X_neg_other_arr]) if len(X_neg_hard_arr) and len(X_neg_other_arr) else (
        X_neg_hard_arr if len(X_neg_hard_arr) else X_neg_other_arr
    )
    X_neg_base = np.vstack([X_neg_hard_arr, X_neg_other_kept]) if len(X_neg_hard_arr) and len(X_neg_other_kept) else (
        X_neg_hard_arr if len(X_neg_hard_arr) else X_neg_other_kept
    )

    X_base = np.vstack([X_pos_arr, X_neg_base])
    y_base = np.concatenate([
        np.ones(len(X_pos_arr), dtype=np.int32),
        np.zeros(len(X_neg_base), dtype=np.int32),
    ])

    best_clf = None
    best_score = (-1e9, 0.0)
    best_cfg = {"hidden_layer_sizes": [32, 16], "alpha": 2.5}
    best_hard_count = 0
    best_val_pos: List[float] = []
    best_val_neg: List[float] = []

    # Hyperparameter selection strictly on val split (minimize val FP / max neg score while keeping high pos recall)
    candidates = [
        ((32, 16), 0.5),
        ((32, 16), 1.5),
        ((64, 32), 1.0),
        ((64, 32), 2.5),
    ]
    for hidden_sizes, alpha_val in candidates:
        perm = rng.permutation(len(X_base))
        clf_r1 = MLPClassifier(
            hidden_layer_sizes=hidden_sizes,
            activation="relu",
            solver="adam",
            alpha=alpha_val,
            max_iter=250,
            tol=1e-3,
            random_state=seed,
            early_stopping=False,
        )
        clf_r1.fit(X_base[perm], y_base[perm])

        # Hard-negative mining round 2 across ALL training negative windows (threshold 0.08)
        neg_probs = clf_r1.predict_proba(X_neg_all)[:, 1]
        hard_mask = neg_probs >= 0.08
        X_hard = X_neg_all[hard_mask]
        hard_count = int(len(X_hard))

        if hard_count > 0:
            X_r2 = np.vstack([X_base, X_hard, X_hard, X_hard])
            y_r2 = np.concatenate([y_base, np.zeros(hard_count * 3, dtype=np.int32)])
        else:
            X_r2, y_r2 = X_base, y_base

        perm2 = rng.permutation(len(X_r2))
        clf_r2 = MLPClassifier(
            hidden_layer_sizes=hidden_sizes,
            activation="relu",
            solver="adam",
            alpha=alpha_val,
            max_iter=250,
            tol=1e-3,
            random_state=seed + 1,
            early_stopping=False,
        )
        clf_r2.fit(X_r2[perm2], y_r2[perm2])

        v_pos, v_neg = _score_val_streams(clf_r2, val_streams)
        pos_tp = sum(1 for s in v_pos if s >= 0.50)
        neg_fp_50 = sum(1 for s in v_neg if s >= 0.50)
        neg_fp_30 = sum(1 for s in v_neg if s >= 0.30)
        mean_pos = float(np.mean(v_pos)) if v_pos else 0.0
        max_neg = max(v_neg) if v_neg else 0.0
        mean_neg = float(np.mean(v_neg)) if v_neg else 0.0

        # Rank strictly by: fewest val FP -> highest val TP -> lowest max_neg -> widest margin
        rank_tuple = (
            -neg_fp_50,
            pos_tp,
            -neg_fp_30,
            -max_neg,
            mean_pos - mean_neg,
        )
        if rank_tuple > best_score:
            best_score = rank_tuple
            best_clf = clf_r2
            best_cfg = {"hidden_layer_sizes": list(hidden_sizes), "alpha": alpha_val}
            best_hard_count = hard_count
            best_val_pos = v_pos
            best_val_neg = v_neg

    assert best_clf is not None
    size_bytes, sha256 = export_mlp_to_onnx(best_clf, output_onnx_path)

    return {
        "candidate_path": str(output_onnx_path),
        "candidate_sha256": sha256,
        "candidate_size_bytes": size_bytes,
        "train_pos_recordings": len(train_pos_wavs),
        "train_neg_recordings": len(train_neg_items),
        "train_pos_windows": int(len(X_pos_arr)),
        "train_neg_windows_sampled": int(len(X_neg_base)),
        "hard_negatives_mined": best_hard_count,
        "val_pos_count": len(best_val_pos),
        "val_neg_count": len(best_val_neg),
        "val_pos_min": round(min(best_val_pos), 4) if best_val_pos else None,
        "val_pos_mean": round(float(np.mean(best_val_pos)), 4) if best_val_pos else None,
        "val_neg_max": round(max(best_val_neg), 4) if best_val_neg else None,
        "val_neg_mean": round(float(np.mean(best_val_neg)), 4) if best_val_neg else None,
        "hyperparameters": {
            **best_cfg,
            "input_shape": ["batch", 16, 96],
            "output_shape": ["batch", 1],
            "seed": seed,
        },
    }


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    root = Path(__file__).resolve().parents[2]
    manifest = root / "local_wakeword_data" / "validated_manifest.json"
    candidate_out = root / "backend" / "app" / "resources" / "models" / "experimental" / "hey_aira_candidate.onnx"
    prod_path = root / "backend" / "app" / "resources" / "models" / "hey_aira.onnx"
    info = train_experimental_candidate(manifest, candidate_out, prod_path)
    out_meta = root / "local_wakeword_data" / "training_summary.json"
    out_meta.write_text(json.dumps(info, indent=2), encoding="utf-8")
    print(json.dumps(info, indent=2))
