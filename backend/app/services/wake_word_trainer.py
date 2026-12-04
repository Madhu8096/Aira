"""Local Wake-Word Dataset Generator, Trainer, and ONNX Exporter for "Hey Aira" (Steps 13.8 & 13.9).

100% Local, Offline, Privacy-First:
- Uses installed Piper TTS binaries and voice models to generate positive and negative speech samples.
- Resamples audio from 22050Hz to 16000Hz mono PCM.
- Extracts acoustic features using openWakeWord AudioFeatures (melspectrogram.onnx + embedding_model.onnx).
- Trains a compact binary classifier (MLPClassifier) on 1536-dimensional feature representations.
- Exports a standard ONNX model accepting input shape [batch, 16, 96] and output [batch, 1].
- Strictly separates Training and Held-Out Validation sets (zero sample leakage).
- Measures confusion matrix, precision, recall, F1, and threshold performance.
"""

from dataclasses import dataclass
import hashlib
import io
import json
import logging
import os
import subprocess
import time
from typing import Dict, List, Optional, Tuple

import numpy as np
import onnx
from onnx import helper, TensorProto
import onnxruntime as ort
from scipy import signal
from sklearn.metrics import confusion_matrix, f1_score, precision_score, recall_score, roc_auc_score
from sklearn.neural_network import MLPClassifier

from openwakeword.utils import AudioFeatures

logger = logging.getLogger("aira.wakeword.trainer")


@dataclass
class DatasetMetrics:
    total_samples: int
    train_samples: int
    test_samples: int
    train_positives: int
    train_negatives: int
    test_positives: int
    test_negatives: int


@dataclass
class EvaluationMetrics:
    precision: float
    recall: float
    f1: float
    roc_auc: float
    confusion_matrix: List[List[int]]
    threshold_metrics: Dict[str, Dict[str, float]]
    model_size_bytes: int
    model_sha256: str
    inference_latency_ms: float


class HeyAiraTrainer:
    """End-to-end local synthetic dataset generation, training, evaluation, and ONNX export."""

    POSITIVE_PHRASES = [
        "Hey Aira",
        "Hey Aira!",
        "Hey Aira.",
        "Hey Aira?",
        "Hey, Aira",
        "Hey Aira please",
        "Hey Aira listen",
        "Hey Aira help me",
        "Hey Aira wake up",
        "Hey Aira good morning",
    ]

    ADVERSARIAL_NEGATIVE_PHRASES = [
        "Hey Sara",
        "Hey Clara",
        "Hey Vera",
        "Hey Tara",
        "Hey Maya",
        "Hey Siri",
        "Hey Alexa",
        "Hey Google",
        "Aira",
        "Area",
        "Era",
        "Camera",
        "Hair",
        "Air",
    ]

    GENERAL_NEGATIVE_PHRASES = [
        "Good morning everyone",
        "What time is it right now",
        "How is the weather outside",
        "Turn on the living room lights",
        "Open the web browser",
        "Today is a productive workday",
        "Thank you very much",
        "Goodbye see you tomorrow",
        "Setting an alarm for seven AM",
        "What is the capital city of France",
        "System check completed successfully",
        "Battery percentage is eighty five percent",
    ]

    def __init__(
        self,
        piper_exe: str = r"C:\Users\Dell\AppData\Local\AiraAI\runtimes\piper\piper.exe",
        english_model: str = r"C:\Users\Dell\AppData\Local\AiraAI\models\tts\en_US-libritts_r-medium.onnx",
        hindi_model: str = r"C:\Users\Dell\AppData\Local\AiraAI\models\tts\hi_IN-rohan-medium.onnx",
        output_onnx_path: str = r"backend\app\resources\models\hey_aira.onnx",
    ):
        self.piper_exe = piper_exe
        self.english_model = english_model
        self.hindi_model = hindi_model
        self.output_onnx_path = output_onnx_path
        self.feature_engine: Optional[AudioFeatures] = None

    def initialize_feature_engine(self) -> None:
        """Initialize openWakeWord AudioFeatures with ONNX CPU runtime."""
        logger.info("Initializing openWakeWord AudioFeatures...")
        self.feature_engine = AudioFeatures(inference_framework="onnx")

    def _synthesize_piper(self, text: str, model_path: str, length_scale: float = 1.0) -> bytes:
        """Run Piper TTS locally to generate raw 22050Hz 16-bit mono PCM bytes."""
        cmd = [self.piper_exe, "--model", model_path, "--output-raw", "--length-scale", str(length_scale)]
        config_path = f"{model_path}.modified.json"
        if os.path.isfile(config_path):
            cmd.extend(["--config", config_path])

        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        raw_pcm, _ = proc.communicate(input=text.encode("utf-8"), timeout=15)
        if proc.returncode != 0:
            raise RuntimeError(f"Piper synthesis failed with code {proc.returncode}")
        return raw_pcm

    def _resample_to_16k(self, raw_pcm_22k: bytes) -> np.ndarray:
        """Resample 22050Hz 16-bit mono PCM bytes to 16000Hz int16 array."""
        audio_22k = np.frombuffer(raw_pcm_22k, dtype=np.int16).astype(np.float32)
        num_target_samples = int(len(audio_22k) * 16000 / 22050)
        audio_16k = signal.resample(audio_22k, num_target_samples)
        return np.clip(audio_16k, -32768, 32767).astype(np.int16)

    def _extract_embedding_features(self, audio_16k: np.ndarray) -> np.ndarray:
        """Extract 16-frame Google AudioSet embedding feature vector (shape: 1536)."""
        assert self.feature_engine is not None, "Feature engine not initialized"
        # Reset internal audio buffer for isolated feature extraction
        self.feature_engine.raw_data = np.array([], dtype=np.int16)
        self.feature_engine.features = np.zeros((1, 96), dtype=np.float32)

        # Pad audio to at least 1.5 seconds if shorter
        min_samples = 24000  # 1.5s at 16kHz
        if len(audio_16k) < min_samples:
            padding = np.zeros(min_samples - len(audio_16k), dtype=np.int16)
            audio_16k = np.concatenate([audio_16k, padding])

        # Feed chunks through feature engine
        self.feature_engine(audio_16k)
        features_3d = self.feature_engine.get_features(16)  # shape (1, 16, 96)
        return features_3d.reshape(1536).astype(np.float32)

    def generate_synthetic_samples(self) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, DatasetMetrics]:
        """Generate local synthetic dataset split strictly into train and held-out test sets."""
        self.initialize_feature_engine()

        models_to_use = [self.english_model]
        if os.path.isfile(self.hindi_model):
            models_to_use.append(self.hindi_model)

        X_train_list, y_train_list = [], []
        X_test_list, y_test_list = [], []

        logger.info("Generating POSITIVE training and held-out test samples...")
        # Train positives: 8 phrases
        for i, phrase in enumerate(self.POSITIVE_PHRASES[:8]):
            model_path = self.english_model
            pcm = self._synthesize_piper(phrase, model_path, length_scale=1.0)
            audio_16k = self._resample_to_16k(pcm)
            feat = self._extract_embedding_features(audio_16k)
            X_train_list.append(feat)
            y_train_list.append(1)

            # Add jittered variant (different speed)
            pcm_fast = self._synthesize_piper(phrase, model_path, length_scale=0.85)
            audio_fast = self._resample_to_16k(pcm_fast)
            feat_fast = self._extract_embedding_features(audio_fast)
            X_train_list.append(feat_fast)
            y_train_list.append(1)

        # Hindi model positive sample if available
        if os.path.isfile(self.hindi_model):
            pcm_hi = self._synthesize_piper("Hey Aira", self.hindi_model, length_scale=1.0)
            feat_hi = self._extract_embedding_features(self._resample_to_16k(pcm_hi))
            X_train_list.append(feat_hi)
            y_train_list.append(1)

        # Held-out test positives: remaining 2 phrases (zero train overlap)
        for phrase in self.POSITIVE_PHRASES[8:]:
            for speed in [0.95, 1.15]:
                pcm = self._synthesize_piper(phrase, self.english_model, length_scale=speed)
                feat = self._extract_embedding_features(self._resample_to_16k(pcm))
                X_test_list.append(feat)
                y_test_list.append(1)

        logger.info("Generating ADVERSARIAL NEGATIVE samples...")
        # Adversarial negatives: 10 train, 4 test
        for phrase in self.ADVERSARIAL_NEGATIVE_PHRASES[:10]:
            pcm = self._synthesize_piper(phrase, self.english_model, length_scale=1.0)
            feat = self._extract_embedding_features(self._resample_to_16k(pcm))
            X_train_list.append(feat)
            y_train_list.append(0)

        for phrase in self.ADVERSARIAL_NEGATIVE_PHRASES[10:]:
            pcm = self._synthesize_piper(phrase, self.english_model, length_scale=1.05)
            feat = self._extract_embedding_features(self._resample_to_16k(pcm))
            X_test_list.append(feat)
            y_test_list.append(0)

        logger.info("Generating GENERAL CONVERSATIONAL NEGATIVE samples...")
        # General negatives: 8 train, 4 test
        for phrase in self.GENERAL_NEGATIVE_PHRASES[:8]:
            pcm = self._synthesize_piper(phrase, self.english_model, length_scale=1.0)
            feat = self._extract_embedding_features(self._resample_to_16k(pcm))
            X_train_list.append(feat)
            y_train_list.append(0)

        for phrase in self.GENERAL_NEGATIVE_PHRASES[8:]:
            pcm = self._synthesize_piper(phrase, self.english_model, length_scale=1.0)
            feat = self._extract_embedding_features(self._resample_to_16k(pcm))
            X_test_list.append(feat)
            y_test_list.append(0)

        # Add ambient silence and noise negatives
        for _ in range(8):
            noise = (np.random.randn(24000) * 150).astype(np.int16)
            feat = self._extract_embedding_features(noise)
            X_train_list.append(feat)
            y_train_list.append(0)

        for _ in range(4):
            noise = (np.random.randn(24000) * 200).astype(np.int16)
            feat = self._extract_embedding_features(noise)
            X_test_list.append(feat)
            y_test_list.append(0)

        X_train = np.array(X_train_list, dtype=np.float32)
        y_train = np.array(y_train_list, dtype=np.int32)
        X_test = np.array(X_test_list, dtype=np.float32)
        y_test = np.array(y_test_list, dtype=np.int32)

        metrics = DatasetMetrics(
            total_samples=len(X_train) + len(X_test),
            train_samples=len(X_train),
            test_samples=len(X_test),
            train_positives=int((y_train == 1).sum()),
            train_negatives=int((y_train == 0).sum()),
            test_positives=int((y_test == 1).sum()),
            test_negatives=int((y_test == 0).sum()),
        )
        return X_train, y_train, X_test, y_test, metrics

    def train_classifier(self, X_train: np.ndarray, y_train: np.ndarray) -> MLPClassifier:
        """Train scikit-learn MLPClassifier on 1536-dimensional feature representations."""
        logger.info("Training MLPClassifier on %d samples...", len(X_train))
        clf = MLPClassifier(
            hidden_layer_sizes=(64, 32),
            activation="relu",
            solver="adam",
            alpha=0.001,
            max_iter=300,
            random_state=42,
            early_stopping=True,
            n_iter_no_change=15,
        )
        clf.fit(X_train, y_train)
        return clf

    def export_to_onnx(self, clf: MLPClassifier, output_path: str) -> Tuple[int, str]:
        """Export trained MLP to standard ONNX model with [batch, 16, 96] input and [batch, 1] output."""
        os.makedirs(os.path.dirname(output_path), exist_ok=True)

        W1 = clf.coefs_[0].astype(np.float32)       # (1536, 64)
        b1 = clf.intercepts_[0].astype(np.float32)   # (64,)
        W2 = clf.coefs_[1].astype(np.float32)       # (64, 32)
        b2 = clf.intercepts_[1].astype(np.float32)   # (32,)
        W3 = clf.coefs_[2].astype(np.float32)       # (32, 1)
        b3 = clf.intercepts_[2].astype(np.float32)   # (1,)

        # Define 3D input tensor matching OpenWakeWord contract: [batch, 16, 96]
        input_tensor = helper.make_tensor_value_info("input", TensorProto.FLOAT, ["batch", 16, 96])
        output_tensor = helper.make_tensor_value_info("output", TensorProto.FLOAT, ["batch", 1])

        # Initializers
        W1_init = helper.make_tensor("W1", TensorProto.FLOAT, W1.shape, W1.flatten())
        b1_init = helper.make_tensor("b1", TensorProto.FLOAT, b1.shape, b1.flatten())
        W2_init = helper.make_tensor("W2", TensorProto.FLOAT, W2.shape, W2.flatten())
        b2_init = helper.make_tensor("b2", TensorProto.FLOAT, b2.shape, b2.flatten())
        W3_init = helper.make_tensor("W3", TensorProto.FLOAT, W3.shape, W3.flatten())
        b3_init = helper.make_tensor("b3", TensorProto.FLOAT, b3.shape, b3.flatten())
        shape_init = helper.make_tensor("shape_flat", TensorProto.INT64, [2], [-1, 1536])

        # Nodes
        node_reshape = helper.make_node("Reshape", ["input", "shape_flat"], ["flat_features"])
        node_gemm1 = helper.make_node("Gemm", ["flat_features", "W1", "b1"], ["dense1"])
        node_relu1 = helper.make_node("Relu", ["dense1"], ["relu1"])
        node_gemm2 = helper.make_node("Gemm", ["relu1", "W2", "b2"], ["dense2"])
        node_relu2 = helper.make_node("Relu", ["dense2"], ["relu2"])
        node_gemm3 = helper.make_node("Gemm", ["relu2", "W3", "b3"], ["dense3"])
        node_sigmoid = helper.make_node("Sigmoid", ["dense3"], ["output"])

        graph = helper.make_graph(
            [node_reshape, node_gemm1, node_relu1, node_gemm2, node_relu2, node_gemm3, node_sigmoid],
            "hey_aira_classifier",
            [input_tensor],
            [output_tensor],
            initializer=[shape_init, W1_init, b1_init, W2_init, b2_init, W3_init, b3_init],
        )

        model = helper.make_model(
            graph,
            producer_name="aira_openwakeword",
            opset_imports=[helper.make_opsetid("", 14)],
        )
        onnx.checker.check_model(model)
        onnx.save(model, output_path)

        file_size = os.path.getsize(output_path)
        with open(output_path, "rb") as f:
            sha256 = hashlib.sha256(f.read()).hexdigest()

        logger.info("Exported ONNX model to %s (size: %d bytes, sha256: %s)", output_path, file_size, sha256)
        return file_size, sha256

    def evaluate(
        self,
        onnx_model_path: str,
        X_test: np.ndarray,
        y_test: np.ndarray,
        model_size: int,
        sha256: str,
    ) -> EvaluationMetrics:
        """Run held-out evaluation on exported ONNX model."""
        session = ort.InferenceSession(onnx_model_path, providers=["CPUExecutionProvider"])
        input_name = session.get_inputs()[0].name

        # Reshape X_test to 3D [N, 16, 96]
        X_test_3d = X_test.reshape(-1, 16, 96).astype(np.float32)

        t0 = time.perf_counter()
        raw_preds = session.run(None, {input_name: X_test_3d})[0]  # shape (N, 1)
        latency_ms = ((time.perf_counter() - t0) * 1000.0) / len(X_test)

        scores = raw_preds.flatten()
        y_pred_binary = (scores >= 0.50).astype(int)

        prec = float(precision_score(y_test, y_pred_binary, zero_division=0))
        rec = float(recall_score(y_test, y_pred_binary, zero_division=0))
        f1 = float(f1_score(y_test, y_pred_binary, zero_division=0))
        auc = float(roc_auc_score(y_test, scores))
        cm = confusion_matrix(y_test, y_pred_binary).tolist()

        # Calibration across presets
        thresholds = {"low_0.70": 0.70, "balanced_0.50": 0.50, "high_0.30": 0.30}
        thresh_metrics = {}
        for name, th in thresholds.items():
            preds_th = (scores >= th).astype(int)
            thresh_metrics[name] = {
                "threshold": th,
                "precision": float(precision_score(y_test, preds_th, zero_division=0)),
                "recall": float(recall_score(y_test, preds_th, zero_division=0)),
                "f1": float(f1_score(y_test, preds_th, zero_division=0)),
            }

        return EvaluationMetrics(
            precision=prec,
            recall=rec,
            f1=f1,
            roc_auc=auc,
            confusion_matrix=cm,
            threshold_metrics=thresh_metrics,
            model_size_bytes=model_size,
            model_sha256=sha256,
            inference_latency_ms=latency_ms,
        )
