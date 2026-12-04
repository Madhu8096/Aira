"""Phase 5 — Held-Out Candidate False-Positive & Recognition Evaluator.

Evaluates exported candidate ONNX via production OpenWakeWordEngine (80ms streaming)
strictly on the held-out `test` split (plus baseline production ONNX comparison).
"""

from dataclasses import dataclass, asdict
import json
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

from backend.app.services.wake_word import OpenWakeWordEngine, SensitivityLevel
from tools.wakeword_lab.dataset_validator import read_pcm_wav

CHUNK_SAMPLES = 1280  # 80ms @ 16kHz


@dataclass
class ClipEvalResult:
    sample_id: str
    category: str
    prompt: str
    condition: str
    duration_sec: float
    rms: float
    baseline_peak_score: Optional[float]
    candidate_peak_score: float


def stream_peak_score(engine: OpenWakeWordEngine, pcm: np.ndarray) -> float:
    """Stream 16kHz int16 mono PCM through OpenWakeWordEngine in exact 80ms chunks."""
    engine.reset()
    stream = np.concatenate([np.zeros(3840, dtype=np.int16), pcm, np.zeros(14080, dtype=np.int16)])
    peak = 0.0
    for i in range(0, len(stream) - CHUNK_SAMPLES + 1, CHUNK_SAMPLES):
        chunk = stream[i : i + CHUNK_SAMPLES]
        score = engine.process_frame(chunk.tobytes(), SensitivityLevel.BALANCED)
        if score > peak:
            peak = score
    return round(float(peak), 4)


def compute_threshold_metrics(
    clip_results: List[ClipEvalResult],
    threshold: float,
    total_neg_seconds: float,
    use_baseline: bool = False,
) -> Dict[str, object]:
    pos_scores = [
        (r.baseline_peak_score if use_baseline else r.candidate_peak_score) or 0.0
        for r in clip_results
        if r.category == "pos"
    ]
    neg_items = [r for r in clip_results if r.category != "pos"]
    neg_scores = [
        (r.baseline_peak_score if use_baseline else r.candidate_peak_score) or 0.0
        for r in neg_items
    ]

    tp = sum(1 for s in pos_scores if s >= threshold)
    fn = len(pos_scores) - tp
    fp = sum(1 for s in neg_scores if s >= threshold)
    tn = len(neg_scores) - fp

    tpr = (tp / len(pos_scores)) if pos_scores else 0.0
    fpr = (fp / len(neg_scores)) if neg_scores else 0.0
    false_per_hour = (fp / (total_neg_seconds / 3600.0)) if total_neg_seconds > 0 else 0.0

    return {
        "threshold": threshold,
        "tp": tp,
        "fn": fn,
        "fp": fp,
        "tn": tn,
        "tpr_recall": round(tpr, 4),
        "fpr": round(fpr, 4),
        "estimated_false_triggers_per_hour": round(false_per_hour, 2),
    }


def evaluate_candidate(
    manifest_path: Path,
    candidate_onnx_path: Path,
    production_onnx_path: Optional[Path] = None,
    report_out_path: Optional[Path] = None,
) -> Dict[str, object]:
    """Run held-out evaluation on `test` split (plus full category score breakdown)."""
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    test_items = manifest["splits"]["test"]
    if not test_items:
        raise RuntimeError("No held-out `test` split samples found in validated_manifest.json.")

    cand_engine = OpenWakeWordEngine(model_path=str(candidate_onnx_path))
    if not cand_engine.initialize() or not cand_engine.has_classifier:
        raise RuntimeError(f"Failed to load candidate ONNX: {candidate_onnx_path}")

    base_engine: Optional[OpenWakeWordEngine] = None
    if production_onnx_path and production_onnx_path.is_file():
        be = OpenWakeWordEngine(model_path=str(production_onnx_path))
        if be.initialize() and be.has_classifier:
            base_engine = be

    clip_results: List[ClipEvalResult] = []
    total_neg_seconds = 0.0
    for item in test_items:
        _, _, _, pcm = read_pcm_wav(Path(item["filepath"]))
        dur = len(pcm) / 16000.0
        rms = float(np.sqrt(np.mean((pcm.astype(np.float32) / 32768.0) ** 2))) if len(pcm) > 0 else 0.0
        if item["category"] != "pos":
            total_neg_seconds += dur

        cand_score = stream_peak_score(cand_engine, pcm)
        base_score = stream_peak_score(base_engine, pcm) if base_engine is not None else None
        clip_results.append(
            ClipEvalResult(
                sample_id=item["id"],
                category=item["category"],
                prompt=item["prompt"],
                condition=item["condition"],
                duration_sec=round(dur, 2),
                rms=round(rms, 4),
                baseline_peak_score=base_score,
                candidate_peak_score=cand_score,
            )
        )

    pos_scores = [r.candidate_peak_score for r in clip_results if r.category == "pos"]
    neg_scores = [r.candidate_peak_score for r in clip_results if r.category != "pos"]

    def stats(arr: List[float]) -> Dict[str, Optional[float]]:
        if not arr:
            return {"count": 0, "min": None, "median": None, "mean": None, "max": None}
        return {
            "count": len(arr),
            "min": round(float(np.min(arr)), 4),
            "median": round(float(np.median(arr)), 4),
            "mean": round(float(np.mean(arr)), 4),
            "max": round(float(np.max(arr)), 4),
        }

    thresholds = [0.30, 0.40, 0.50, 0.60, 0.70]
    cand_sweep = [compute_threshold_metrics(clip_results, th, total_neg_seconds, False) for th in thresholds]
    base_sweep = (
        [compute_threshold_metrics(clip_results, th, total_neg_seconds, True) for th in thresholds]
        if base_engine is not None
        else []
    )

    # Pick recommended threshold: highest recall subject to fp == 0 (prefer >= 0.50 if tied!)
    zero_fp = [m for m in cand_sweep if m["fp"] == 0]
    if zero_fp:
        # Prefer standard 0.50 if it achieves within 0.05 of best zero-fp recall
        best_recall = max(m["tpr_recall"] for m in zero_fp)
        std_050 = next((m for m in zero_fp if m["threshold"] == 0.50), None)
        if std_050 and std_050["tpr_recall"] >= best_recall - 0.01:
            rec_threshold = 0.50
            rec_reason = "Preserves default Balanced threshold 0.50 with 0 held-out false positives and optimal recall."
        else:
            best_m = sorted(zero_fp, key=lambda m: (-m["tpr_recall"], abs(m["threshold"] - 0.50)))[0]
            rec_threshold = float(best_m["threshold"])
            rec_reason = f"Achieves highest recall ({best_m['tpr_recall']}) with 0 held-out false positives."
    else:
        best_m = sorted(cand_sweep, key=lambda m: (m["fp"], -m["tpr_recall"]))[0]
        rec_threshold = float(best_m["threshold"])
        rec_reason = "Smallest false-positive count across evaluated held-out negatives."

    missed_at_050 = [
        asdict(r) for r in clip_results if r.category == "pos" and r.candidate_peak_score < 0.50
    ]
    false_pos_at_050 = [
        asdict(r) for r in clip_results if r.category != "pos" and r.candidate_peak_score >= 0.50
    ]

    by_category: Dict[str, Dict[str, Optional[float]]] = {}
    for cat in ("pos", "neg_similar", "neg_conv", "neg_bg"):
        cat_scores = [r.candidate_peak_score for r in clip_results if r.category == cat]
        by_category[cat] = stats(cat_scores)

    report = {
        "candidate_model_path": str(candidate_onnx_path),
        "candidate_sha256": cand_engine.model_sha256,
        "baseline_sha256": base_engine.model_sha256 if base_engine else None,
        "held_out_clip_count": len(clip_results),
        "held_out_negative_seconds": round(total_neg_seconds, 2),
        "sample_size_limitation": (
            f"Evaluated on {len(clip_results)} held-out human recordings ({len(pos_scores)} positive, "
            f"{len(neg_scores)} negative totaling {round(total_neg_seconds, 1)}s). Zero false positives on a small "
            "held-out set does not prove 0% false positives across arbitrary multi-hour continuous listening."
        ),
        "candidate_score_distribution": {
            "positive": stats(pos_scores),
            "negative": stats(neg_scores),
            "by_category": by_category,
        },
        "threshold_sweep_candidate": cand_sweep,
        "threshold_sweep_baseline": base_sweep,
        "recommended_threshold": rec_threshold,
        "recommendation_justification": rec_reason,
        "missed_positives_at_0_50": missed_at_050,
        "false_positives_at_0_50": false_pos_at_050,
        "clips": [asdict(r) for r in clip_results],
    }

    if report_out_path is not None:
        report_out_path.parent.mkdir(parents=True, exist_ok=True)
        report_out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    return report


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[2]
    data_dir = root / "local_wakeword_data"
    manifest = data_dir / "validated_manifest.json"
    cand = root / "backend" / "app" / "resources" / "models" / "experimental" / "hey_aira_candidate.onnx"
    prod = root / "backend" / "app" / "resources" / "models" / "hey_aira.onnx"
    out = data_dir / "candidate_eval_report.json"
    res = evaluate_candidate(manifest, cand, prod, out)
    print(json.dumps({k: v for k, v in res.items() if k != "clips"}, indent=2))
