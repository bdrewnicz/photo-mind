"""SigLIP 2 image/text encoders (ONNX). Multilingual text tower => Polish queries work directly."""

from __future__ import annotations

import math
import threading
from pathlib import Path

import numpy as np
from PIL import Image
from tokenizers import Tokenizer

from photomind.models.runtime import Device, create_session

# From google/siglip2-base-patch16-256 (model.safetensors): used to turn cosine similarity
# into a calibrated match probability: sigmoid(exp(scale) * cos + bias).
LOGIT_SCALE = math.exp(4.726512908935547)
LOGIT_BIAS = -16.77180290222168


def match_probability(cos: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-(LOGIT_SCALE * cos + LOGIT_BIAS)))


def cos_for_probability(p: float) -> float:
    return (math.log(p / (1 - p)) - LOGIT_BIAS) / LOGIT_SCALE


def _l2n(x: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(x, axis=-1, keepdims=True)
    return x / np.maximum(n, 1e-12)


class SiglipImageEncoder:
    def __init__(self, model_dir: Path, image_size: int = 256, device: Device = "auto") -> None:
        self.size = image_size
        self.session = create_session(model_dir / "vision_model.onnx", device)
        self.provider = self.session.get_providers()[0]
        self._lock = threading.Lock()

    def preprocess(self, img: Image.Image) -> np.ndarray:
        img = img.convert("RGB").resize((self.size, self.size), Image.Resampling.BILINEAR)
        a = np.asarray(img, dtype=np.float32) / 255.0
        a = (a - 0.5) / 0.5
        return a.transpose(2, 0, 1)

    def encode(self, batch: np.ndarray) -> np.ndarray:
        """batch: (N, 3, H, W) float32 -> (N, D) L2-normalised float32."""
        with self._lock:
            out = self.session.run(["pooler_output"], {"pixel_values": batch})[0]
        return _l2n(np.asarray(out, dtype=np.float32))


class SiglipTextEncoder:
    def __init__(self, model_dir: Path, max_len: int = 64, device: Device = "cpu") -> None:
        self.tok = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        self.tok.enable_truncation(max_len)
        self.tok.enable_padding(length=max_len, pad_id=0, pad_token="<pad>")
        # fp16 text tower on CPU (~60 ms/query). The int8 variant was measurably worse for
        # Polish queries (tools/eval/lang_parity.py), so it is not used.
        self.session = create_session(model_dir / "text_model_fp16.onnx", device)
        self._lock = threading.Lock()

    def encode(self, texts: list[str]) -> np.ndarray:
        # SigLIP 2 was trained on lower-cased text.
        enc = self.tok.encode_batch([t.lower() for t in texts])
        ids = np.array([e.ids for e in enc], dtype=np.int64)
        with self._lock:
            out = self.session.run(["pooler_output"], {"input_ids": ids})[0]
        return _l2n(np.asarray(out, dtype=np.float32))

    def encode_query(self, query: str) -> np.ndarray:
        """Average of the raw query and a captioning template; returns a unit vector (D,)."""
        q = query.strip()
        v = self.encode([q, f"a photo of {q}"]).mean(axis=0)
        return _l2n(v)
