"""Face backends: detect + align + embed. All local, no identity lookup.

- `yunet-sface` (default, permissive licences): OpenCV YuNet detector + SFace (128-d), CPU.
- `insightface-buffalo-l` (user-downloaded, non-commercial): SCRFD-10G + ArcFace R50
  (512-d) via ONNX Runtime, GPU when available.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import cv2
import numpy as np

from photomind.faces.align import norm_crop
from photomind.faces.quality import blur_score, frontalness, quality
from photomind.models.runtime import create_session


@dataclass
class DetectedFace:
    bbox: tuple[float, float, float, float]  # x, y, w, h in pixels of the input image
    landmarks: np.ndarray  # (5, 2) pixels
    det_score: float
    embedding: np.ndarray  # L2-normalised float32
    face_px: float
    quality: float
    aligned: np.ndarray = field(repr=False)  # 112x112 RGB crop


@dataclass(frozen=True)
class Thresholds:
    auto_assign: float  # cosine: assign to a person automatically
    suggest: float  # cosine: ask the user
    cluster: float  # cosine: link faces when forming new clusters
    margin: float = 0.05  # required lead over the second-best person


class FaceBackend(Protocol):
    model_id: str
    dim: int
    thresholds: Thresholds

    def analyze(self, img_rgb: np.ndarray) -> list[DetectedFace]: ...


def _l2n(v: np.ndarray) -> np.ndarray:
    return v / max(float(np.linalg.norm(v)), 1e-12)


def _finish(img_rgb: np.ndarray, bbox: np.ndarray, kps: np.ndarray, score: float, emb_fn) -> DetectedFace:  # type: ignore[no-untyped-def]
    aligned = norm_crop(img_rgb, kps)
    face_px = float(min(bbox[2], bbox[3]))
    q = quality(face_px, score, blur_score(aligned), frontalness(kps))
    return DetectedFace(
        bbox=(float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])),
        landmarks=kps.astype(np.float32),
        det_score=float(score),
        embedding=_l2n(emb_fn(aligned)).astype(np.float32),
        face_px=face_px,
        quality=q,
        aligned=aligned,
    )


class YuNetSFace:
    model_id = "yunet-sface"
    dim = 128
    # SFace: OpenCV's reference same-person cosine threshold is 0.363.
    thresholds = Thresholds(auto_assign=0.50, suggest=0.36, cluster=0.45)

    def __init__(self, model_dir: Path, score_threshold: float = 0.7) -> None:
        self._det = cv2.FaceDetectorYN.create(str(model_dir / "yunet.onnx"), "", (320, 320), score_threshold)
        self._rec = cv2.FaceRecognizerSF.create(str(model_dir / "sface.onnx"), "")
        self._lock = threading.Lock()

    def _embed(self, aligned_rgb: np.ndarray) -> np.ndarray:
        bgr = cv2.cvtColor(aligned_rgb, cv2.COLOR_RGB2BGR)
        return np.asarray(self._rec.feature(bgr), dtype=np.float32).reshape(-1)

    def analyze(self, img_rgb: np.ndarray) -> list[DetectedFace]:
        bgr = cv2.cvtColor(img_rgb, cv2.COLOR_RGB2BGR)
        h, w = bgr.shape[:2]
        with self._lock:
            self._det.setInputSize((w, h))
            _, rows = self._det.detect(bgr)
            out: list[DetectedFace] = []
            for r in rows if rows is not None else []:
                kps = r[4:14].reshape(5, 2)
                out.append(_finish(img_rgb, r[:4], kps, float(r[14]), self._embed))
        return out


class InsightFaceBuffaloL:
    model_id = "insightface-buffalo-l"
    dim = 512
    thresholds = Thresholds(auto_assign=0.50, suggest=0.35, cluster=0.42)

    _STRIDES = (8, 16, 32)
    _ANCHORS = 2

    def __init__(self, model_dir: Path, det_size: int = 640, score_threshold: float = 0.5) -> None:
        self._det = create_session(model_dir / "det_10g.onnx")
        self._rec = create_session(model_dir / "w600k_r50.onnx")
        self._det_in = self._det.get_inputs()[0].name
        self._rec_in = self._rec.get_inputs()[0].name
        self.det_size = det_size
        self.score_threshold = score_threshold
        self._centers: dict[tuple[int, int], np.ndarray] = {}

    def _anchor_centers(self, h: int, w: int, stride: int) -> np.ndarray:
        key = (h * 1000 + w, stride)
        c = self._centers.get(key)
        if c is None:
            ys, xs = np.mgrid[:h, :w]
            c = (np.stack([xs, ys], axis=-1).reshape(-1, 2) * stride).astype(np.float32)
            c = np.repeat(c, self._ANCHORS, axis=0)
            self._centers[key] = c
        return c

    def _detect(self, img_rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        h, w = img_rgb.shape[:2]
        scale = self.det_size / max(h, w)
        nh, nw = round(h * scale), round(w * scale)
        canvas = np.zeros((self.det_size, self.det_size, 3), dtype=np.uint8)
        canvas[:nh, :nw] = cv2.resize(img_rgb, (nw, nh))
        blob = ((canvas.astype(np.float32) - 127.5) / 128.0).transpose(2, 0, 1)[None]
        outs = self._det.run(None, {self._det_in: blob})
        n = len(self._STRIDES)
        boxes, scores, kpss = [], [], []
        for i, stride in enumerate(self._STRIDES):
            sc = np.asarray(outs[i]).reshape(-1)
            bb = np.asarray(outs[i + n]).reshape(-1, 4) * stride
            kp = np.asarray(outs[i + 2 * n]).reshape(-1, 10) * stride
            fh = fw = self.det_size // stride
            centers = self._anchor_centers(fh, fw, stride)
            keep = sc >= self.score_threshold
            c = centers[keep]
            b = bb[keep]
            boxes.append(
                np.stack([c[:, 0] - b[:, 0], c[:, 1] - b[:, 1], c[:, 0] + b[:, 2], c[:, 1] + b[:, 3]], 1)
            )
            k = kp[keep].reshape(-1, 5, 2) + c[:, None, :]
            kpss.append(k)
            scores.append(sc[keep])
        boxes_a = np.concatenate(boxes) / scale
        kps_a = np.concatenate(kpss) / scale
        scores_a = np.concatenate(scores)
        if len(scores_a) == 0:
            return boxes_a, kps_a, scores_a
        xywh = np.stack(
            [boxes_a[:, 0], boxes_a[:, 1], boxes_a[:, 2] - boxes_a[:, 0], boxes_a[:, 3] - boxes_a[:, 1]], 1
        )
        keep_idx = cv2.dnn.NMSBoxes(xywh.tolist(), scores_a.tolist(), self.score_threshold, 0.4)
        keep_idx = np.array(keep_idx, dtype=np.int64).reshape(-1)
        return xywh[keep_idx], kps_a[keep_idx], scores_a[keep_idx]

    def _embed_batch(self, aligned: list[np.ndarray]) -> np.ndarray:
        batch = np.stack([(a.astype(np.float32) - 127.5) / 127.5 for a in aligned]).transpose(0, 3, 1, 2)
        return np.asarray(self._rec.run(None, {self._rec_in: batch})[0], dtype=np.float32)

    def analyze(self, img_rgb: np.ndarray) -> list[DetectedFace]:
        boxes, kpss, scores = self._detect(img_rgb)
        faces = [
            _finish(img_rgb, b, k, float(s), lambda a: np.zeros(self.dim, np.float32))
            for b, k, s in zip(boxes, kpss, scores, strict=True)
        ]
        if faces:
            embs = self._embed_batch([f.aligned for f in faces])
            for f, e in zip(faces, embs, strict=True):
                f.embedding = _l2n(e).astype(np.float32)
        return faces


def load_backend(model_id: str, model_dir: Path) -> FaceBackend:
    if model_id == YuNetSFace.model_id:
        return YuNetSFace(model_dir)
    if model_id == InsightFaceBuffaloL.model_id:
        return InsightFaceBuffaloL(model_dir)
    raise ValueError(f"unknown face backend {model_id}")


THRESHOLDS: dict[str, Thresholds] = {
    YuNetSFace.model_id: YuNetSFace.thresholds,
    InsightFaceBuffaloL.model_id: InsightFaceBuffaloL.thresholds,
}
