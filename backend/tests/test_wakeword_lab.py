"""Unit & integration tests for tools.wakeword_lab and opt-in experimental model mode."""

import json
from pathlib import Path
import wave

import numpy as np
import pytest

from backend.app.services import wake_word as ww_mod
from tools.wakeword_lab.dataset_validator import validate_dataset
from tools.wakeword_lab.evaluate_candidate import evaluate_candidate
from tools.wakeword_lab.train_candidate import train_experimental_candidate


def _write_wav(path: Path, samples: np.ndarray, sr: int = 16000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(samples.astype(np.int16).tobytes())


def test_validator_rejects_bad_samples_and_duplicates(tmp_path: Path):
    raw = tmp_path / "raw"
    rng = np.random.default_rng(7)

    # 1. Valid unique pos sample
    t = np.linspace(0, 1.0, 16000, endpoint=False)
    sig1 = (np.sin(2 * np.pi * 440 * t) * 4000).astype(np.int16)
    _write_wav(raw / "pos" / "pos_1.wav", sig1)

    # 2. Exact duplicate pos sample -> rejected
    _write_wav(raw / "pos" / "pos_2_dup.wav", sig1)

    # 3. Silent pos sample -> rejected
    _write_wav(raw / "pos" / "pos_3_silent.wav", np.zeros(16000, dtype=np.int16))

    # 4. Wrong sample rate -> rejected
    _write_wav(raw / "pos" / "pos_4_44k.wav", np.ones(44100, dtype=np.int16) * 2000, sr=44100)

    # 5. Excessive clipping -> rejected
    _write_wav(raw / "pos" / "pos_5_clip.wav", np.full(16000, 32767, dtype=np.int16))

    # 6. Valid background noise
    bg = rng.normal(0, 100, 32000).astype(np.int16)
    _write_wav(raw / "neg_bg" / "bg_1.wav", bg)

    summary = validate_dataset(tmp_path, tmp_path / "manifest.json")
    assert summary.ready_for_training is False
    assert summary.valid_counts["pos"] == 1
    assert summary.rejected_counts["pos"] == 4
    assert summary.valid_counts["neg_bg"] == 1
    assert len(summary.duplicate_pairs) == 1
    assert any("positive" in d for d in summary.deficits)


def test_end_to_end_lab_pipeline_split_train_eval_and_safe_guard(tmp_path: Path):
    raw = tmp_path / "raw"
    rng = np.random.default_rng(99)

    # Build 20 distinct positives and 15 negatives (8 neg_similar, 4 neg_conv, 3 neg_bg)
    t_short = np.linspace(0, 1.0, 16000, endpoint=False)
    for i in range(20):
        freq = 260 + i * 19
        amp = 3000 + i * 120
        wave_arr = (np.sin(2 * np.pi * freq * t_short) * amp + rng.normal(0, 40, 16000)).astype(np.int16)
        _write_wav(raw / "pos" / f"pos_{i:02d}.wav", wave_arr)

    for i in range(8):
        freq = 750 + i * 25
        wave_arr = (np.sin(2 * np.pi * freq * t_short) * 3500 + rng.normal(0, 50, 16000)).astype(np.int16)
        _write_wav(raw / "neg_similar" / f"nsim_{i:02d}.wav", wave_arr)

    t_long = np.linspace(0, 2.2, 35200, endpoint=False)
    for i in range(4):
        freq = 180 + i * 35
        wave_arr = (np.sin(2 * np.pi * freq * t_long) * 3200 + rng.normal(0, 60, 35200)).astype(np.int16)
        _write_wav(raw / "neg_conv" / f"nconv_{i:02d}.wav", wave_arr)

    for i in range(3):
        bg = rng.normal(0, 150 + i * 20, 32000).astype(np.int16)
        _write_wav(raw / "neg_bg" / f"nbg_{i:02d}.wav", bg)

    manifest_path = tmp_path / "validated_manifest.json"
    summary = validate_dataset(tmp_path, manifest_path)
    assert summary.ready_for_training is True
    assert summary.valid_counts["pos"] == 20
    assert summary.valid_counts["neg_total"] == 15

    # Verify zero overlap across train/val/test filepaths
    train_files = {x["filepath"] for x in summary.splits["train"]}
    val_files = {x["filepath"] for x in summary.splits["val"]}
    test_files = {x["filepath"] for x in summary.splits["test"]}
    assert train_files.isdisjoint(test_files)
    assert val_files.isdisjoint(test_files)
    assert len(test_files) >= 5

    prod_dummy = tmp_path / "hey_aira.onnx"
    prod_dummy.write_bytes(b"prod-sentinel")
    cand_onnx = tmp_path / "experimental" / "hey_aira_candidate.onnx"

    # Safety rule: must refuse overwriting production path
    with pytest.raises(RuntimeError, match="never equal production"):
        train_experimental_candidate(manifest_path, prod_dummy, prod_dummy)
    assert prod_dummy.read_bytes() == b"prod-sentinel"

    # Train candidate cleanly into experimental dir
    train_info = train_experimental_candidate(manifest_path, cand_onnx, prod_dummy)
    assert cand_onnx.is_file()
    assert len(train_info["candidate_sha256"]) == 64
    assert prod_dummy.read_bytes() == b"prod-sentinel"

    # Evaluate strictly on held-out test split
    eval_out = tmp_path / "candidate_eval.json"
    eval_report = evaluate_candidate(manifest_path, cand_onnx, report_out_path=eval_out)
    assert eval_out.is_file()
    assert eval_report["held_out_clip_count"] == len(test_files)
    assert len(eval_report["threshold_sweep_candidate"]) == 5


def test_opt_in_experimental_env_override_without_touching_production(monkeypatch, tmp_path: Path):
    prod_onnx = Path("backend/app/resources/models/hey_aira.onnx")
    cand_copy = tmp_path / "cand_copy.onnx"
    cand_copy.write_bytes(prod_onnx.read_bytes())

    monkeypatch.setattr(ww_mod, "_wake_word_service", None)
    monkeypatch.setenv("AIRA_EXPERIMENTAL_WAKE_WORD_MODEL", str(cand_copy))

    svc = ww_mod.get_wake_word_service()
    assert svc.engine.is_ready() is True
    assert svc.engine._model_path == str(cand_copy)

    # Restore global singleton cleanly
    monkeypatch.setattr(ww_mod, "_wake_word_service", None)
    monkeypatch.delenv("AIRA_EXPERIMENTAL_WAKE_WORD_MODEL", raising=False)
