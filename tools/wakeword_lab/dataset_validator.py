"""Phase 3 — Local Human Voice Dataset Validator & Stratified Split Generator."""

from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple
import wave

import numpy as np

EXPECTED_SAMPLE_RATE = 16000
EXPECTED_CHANNELS = 1
EXPECTED_SAMPLE_WIDTH = 2  # 16-bit PCM

MIN_REQUIRED_COUNTS = {
    "pos": 20,
    "neg_total": 15,
    "neg_similar": 8,
    "neg_conv": 4,
    "neg_bg": 3,
}

DURATION_BOUNDS_SEC = {
    "pos": (0.5, 4.5),
    "neg_similar": (0.5, 5.0),
    "neg_conv": (1.5, 12.0),
    "neg_bg": (1.5, 12.0),
}


@dataclass
class SampleValidationResult:
    sample_id: str
    filepath: str
    category: str  # pos | neg_similar | neg_conv | neg_bg
    prompt_text: str
    condition_tag: str
    valid: bool
    reasons: List[str]
    sample_rate: int
    channels: int
    sample_width: int
    duration_sec: float
    rms: float
    dbfs: float
    clipping_ratio: float
    sha256: str


@dataclass
class DatasetValidationSummary:
    ready_for_training: bool
    total_files_scanned: int
    valid_counts: Dict[str, int]
    rejected_counts: Dict[str, int]
    duplicate_pairs: List[Tuple[str, str, str]]
    deficits: List[str]
    split_counts: Dict[str, Dict[str, int]]
    samples: List[SampleValidationResult]
    splits: Dict[str, List[Dict[str, str]]]


def read_pcm_wav(path: Path) -> Tuple[int, int, int, np.ndarray]:
    """Read a WAV file strictly returning (sample_rate, channels, sample_width, int16 ndarray)."""
    with wave.open(str(path), "rb") as wf:
        sr = wf.getframerate()
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        nframes = wf.getnframes()
        raw = wf.readframes(nframes)
    if sw != 2:
        return sr, ch, sw, np.array([], dtype=np.int16)
    arr = np.frombuffer(raw, dtype=np.int16)
    return sr, ch, sw, arr


def _compute_fingerprint(arr: np.ndarray, target_len: int = 4000) -> np.ndarray:
    """Compute a normalized signed time-domain waveform vector for true re-submission detection.

    Distinct spoken takes (even of the same phrase by the same speaker) differ cleanly in phase/timing,
    whereas re-uploaded/re-encoded copies of the same recording correlate near 1.0.
    """
    if len(arr) == 0:
        return np.zeros(target_len, dtype=np.float32)
    f = arr.astype(np.float32)
    f = f - float(np.mean(f))
    idx = np.linspace(0, len(f) - 1, target_len)
    sampled = np.interp(idx, np.arange(len(f), dtype=np.float32), f).astype(np.float32)
    norm = float(np.linalg.norm(sampled))
    return sampled / norm if norm > 1e-8 else sampled


def validate_dataset(data_dir: Path, manifest_out: Optional[Path] = None) -> DatasetValidationSummary:
    """Validate all local WAV recordings under raw/, detect duplicates, and build train/val/test split."""
    raw_dir = data_dir / "raw"
    meta_path = raw_dir / "metadata.json"
    meta_map: Dict[str, Dict[str, str]] = {}
    if meta_path.is_file():
        try:
            loaded = json.loads(meta_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                meta_map = loaded
        except Exception:
            meta_map = {}

    results: List[SampleValidationResult] = []
    seen_hashes: Dict[str, str] = {}
    valid_envelopes: List[Tuple[str, str, float, np.ndarray]] = []
    duplicate_pairs: List[Tuple[str, str, str]] = []

    categories = ("pos", "neg_similar", "neg_conv", "neg_bg")
    for category in categories:
        cat_dir = raw_dir / category
        if not cat_dir.is_dir():
            continue
        for wav_path in sorted(cat_dir.glob("*.wav")):
            rel_key = f"{category}/{wav_path.name}"
            meta = meta_map.get(rel_key, {})
            sample_id = str(meta.get("id") or wav_path.stem)
            prompt_text = str(meta.get("prompt") or category)
            condition_tag = str(meta.get("condition") or "default")

            reasons: List[str] = []
            file_bytes = wav_path.read_bytes()
            sha = hashlib.sha256(file_bytes).hexdigest()

            sr, ch, sw, pcm = 0, 0, 0, np.array([], dtype=np.int16)
            try:
                sr, ch, sw, pcm = read_pcm_wav(wav_path)
            except Exception as exc:
                reasons.append(f"corrupted_wav: {exc}")

            if sr != EXPECTED_SAMPLE_RATE:
                reasons.append(f"invalid_sample_rate: {sr} != {EXPECTED_SAMPLE_RATE}")
            if ch != EXPECTED_CHANNELS:
                reasons.append(f"invalid_channels: {ch} != {EXPECTED_CHANNELS}")
            if sw != EXPECTED_SAMPLE_WIDTH:
                reasons.append(f"invalid_sample_width: {sw} != {EXPECTED_SAMPLE_WIDTH}")

            duration = float(len(pcm)) / float(sr) if sr > 0 and ch > 0 else 0.0
            min_d, max_d = DURATION_BOUNDS_SEC[category]
            if duration < min_d or duration > max_d:
                reasons.append(f"duration_out_of_range: {duration:.2f}s not in [{min_d}, {max_d}]")

            if len(pcm) > 0:
                norm_pcm = pcm.astype(np.float32) / 32768.0
                rms = float(np.sqrt(np.mean(norm_pcm ** 2)))
                dbfs = float(20.0 * np.log10(max(rms, 1e-7)))
                clipping_ratio = float(np.mean(np.abs(pcm) >= 32760))
            else:
                rms, dbfs, clipping_ratio = 0.0, -140.0, 0.0

            if clipping_ratio >= 0.01:
                reasons.append(f"excessive_clipping: {clipping_ratio * 100:.2f}% >= 1.0%")

            if category in ("pos", "neg_similar", "neg_conv") and rms < 0.005:
                reasons.append(f"too_quiet_or_silent: rms={rms:.5f} < 0.005")

            if sha in seen_hashes:
                reasons.append(f"exact_duplicate_of: {seen_hashes[sha]}")
                duplicate_pairs.append((rel_key, seen_hashes[sha], "exact_sha256"))
            else:
                seen_hashes[sha] = rel_key
                if not reasons and category != "neg_bg":
                    fp = _compute_fingerprint(pcm)
                    for prev_key, prev_cat, prev_dur, prev_fp in valid_envelopes:
                        if prev_cat == category and abs(prev_dur - duration) <= 0.15:
                            sim = abs(float(np.dot(fp, prev_fp)))
                            if sim >= 0.985:
                                reasons.append(f"near_duplicate_of: {prev_key} (sim={sim:.4f})")
                                duplicate_pairs.append((rel_key, prev_key, f"waveform_sim={sim:.4f}"))
                                break
                    if not reasons:
                        valid_envelopes.append((rel_key, category, duration, fp))

            results.append(
                SampleValidationResult(
                    sample_id=sample_id,
                    filepath=str(wav_path),
                    category=category,
                    prompt_text=prompt_text,
                    condition_tag=condition_tag,
                    valid=len(reasons) == 0,
                    reasons=reasons,
                    sample_rate=sr,
                    channels=ch,
                    sample_width=sw,
                    duration_sec=round(duration, 3),
                    rms=round(rms, 5),
                    dbfs=round(dbfs, 2),
                    clipping_ratio=round(clipping_ratio, 5),
                    sha256=sha,
                )
            )

    valid_counts = {c: 0 for c in categories}
    rejected_counts = {c: 0 for c in categories}
    valid_by_cat: Dict[str, List[SampleValidationResult]] = {c: [] for c in categories}
    for r in results:
        if r.valid:
            valid_counts[r.category] += 1
            valid_by_cat[r.category].append(r)
        else:
            rejected_counts[r.category] += 1

    valid_counts["neg_total"] = (
        valid_counts["neg_similar"] + valid_counts["neg_conv"] + valid_counts["neg_bg"]
    )

    deficits: List[str] = []
    if valid_counts["pos"] < MIN_REQUIRED_COUNTS["pos"]:
        deficits.append(
            f"Need at least {MIN_REQUIRED_COUNTS['pos']} valid positive 'Hey Aira' clips (have {valid_counts['pos']})."
        )
    for k in ("neg_similar", "neg_conv", "neg_bg", "neg_total"):
        if valid_counts[k] < MIN_REQUIRED_COUNTS[k]:
            deficits.append(
                f"Need at least {MIN_REQUIRED_COUNTS[k]} valid '{k}' clips (have {valid_counts[k]})."
            )

    # Stratified deterministic split per category & condition (60% train / 20% val / 20% test)
    splits: Dict[str, List[Dict[str, str]]] = {"train": [], "val": [], "test": []}
    split_counts: Dict[str, Dict[str, int]] = {
        s: {c: 0 for c in categories} for s in ("train", "val", "test")
    }

    for category in categories:
        items = sorted(
            valid_by_cat[category],
            key=lambda x: (x.condition_tag, x.prompt_text, x.sha256),
        )
        n = len(items)
        if n == 0:
            continue
        # Ensure at least 1 test and 1 val item when n >= 3
        n_test = max(1, round(n * 0.20)) if n >= 3 else 0
        n_val = max(1, round(n * 0.20)) if n >= 4 else 0
        n_train = max(1, n - n_test - n_val)
        while n_train + n_val + n_test > n:
            if n_val > 0:
                n_val -= 1
            elif n_test > 0:
                n_test -= 1
            else:
                break

        # Deterministic interleaved assignment across sorted condition_tags
        assigned_idx = 0
        split_buckets: List[str] = []
        for idx in range(n):
            mod = idx % 5
            if mod == 4 and split_buckets.count("test") < n_test:
                split_buckets.append("test")
            elif mod == 2 and split_buckets.count("val") < n_val:
                split_buckets.append("val")
            else:
                split_buckets.append("train")

        # Adjust exact counts cleanly
        while split_buckets.count("test") < n_test:
            for idx in range(len(split_buckets) - 1, -1, -1):
                if split_buckets[idx] == "train":
                    split_buckets[idx] = "test"
                    break
        while split_buckets.count("val") < n_val:
            for idx in range(len(split_buckets) - 1, -1, -1):
                if split_buckets[idx] == "train":
                    split_buckets[idx] = "val"
                    break

        for item, split_name in zip(items, split_buckets):
            splits[split_name].append(
                {
                    "id": item.sample_id,
                    "filepath": item.filepath,
                    "category": item.category,
                    "label": "1" if item.category == "pos" else "0",
                    "prompt": item.prompt_text,
                    "condition": item.condition_tag,
                    "duration_sec": str(item.duration_sec),
                    "rms": str(item.rms),
                    "sha256": item.sha256,
                }
            )
            split_counts[split_name][category] += 1
            assigned_idx += 1

    ready = len(deficits) == 0
    summary = DatasetValidationSummary(
        ready_for_training=ready,
        total_files_scanned=len(results),
        valid_counts=valid_counts,
        rejected_counts=rejected_counts,
        duplicate_pairs=duplicate_pairs,
        deficits=deficits,
        split_counts=split_counts,
        samples=results,
        splits=splits,
    )

    if manifest_out is not None:
        manifest_out.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "ready_for_training": summary.ready_for_training,
            "valid_counts": summary.valid_counts,
            "rejected_counts": summary.rejected_counts,
            "duplicate_pairs": summary.duplicate_pairs,
            "deficits": summary.deficits,
            "split_counts": summary.split_counts,
            "splits": summary.splits,
            "samples": [asdict(s) for s in summary.samples],
        }
        manifest_out.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    return summary


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[2]
    data_dir = root / "local_wakeword_data"
    manifest = data_dir / "validated_manifest.json"
    summary = validate_dataset(data_dir, manifest)
    print(f"Scanned: {summary.total_files_scanned}")
    print(f"Valid counts: {summary.valid_counts}")
    print(f"Rejected counts: {summary.rejected_counts}")
    print(f"Split counts: {summary.split_counts}")
    print(f"Ready for training: {summary.ready_for_training}")
    if summary.deficits:
        print("Deficits:")
        for d in summary.deficits:
            print(" -", d)
