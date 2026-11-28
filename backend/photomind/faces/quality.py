"""Face quality: only good faces form clusters; poor ones stay assignable by hand."""

from __future__ import annotations

import cv2
import numpy as np

MIN_FACE_PX = 40  # short side in source-preview pixels
MIN_QUALITY = 0.45


def blur_score(aligned_rgb: np.ndarray) -> float:
    gray = cv2.cvtColor(aligned_rgb, cv2.COLOR_RGB2GRAY)
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def frontalness(landmarks: np.ndarray) -> float:
    """1.0 = frontal. Compares nose position to the eye midpoint relative to eye distance."""
    le, re, nose = landmarks[0], landmarks[1], landmarks[2]
    eye_dist = float(np.linalg.norm(re - le))
    if eye_dist < 1e-3:
        return 0.0
    mid = (le + re) / 2
    offset = abs(float(nose[0] - mid[0])) / eye_dist
    return float(max(0.0, 1.0 - offset * 1.6))


def quality(face_px: float, det_score: float, blur: float, frontal: float) -> float:
    """Composite in [0, 1]."""
    size_q = min(1.0, max(0.0, (face_px - 24) / 56))  # 24px -> 0, 80px+ -> 1
    blur_q = min(1.0, blur / 120.0)
    return float(0.35 * size_q + 0.25 * min(1.0, det_score) + 0.2 * blur_q + 0.2 * frontal)


def is_clusterable(face_px: float, q: float) -> bool:
    return face_px >= MIN_FACE_PX and q >= MIN_QUALITY
