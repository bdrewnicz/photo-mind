"""5-point similarity alignment to the canonical 112x112 ArcFace template."""

from __future__ import annotations

import cv2
import numpy as np

# Standard ArcFace template: left eye, right eye, nose, left mouth, right mouth.
ARCFACE_DST = np.array(
    [
        [38.2946, 51.6963],
        [73.5318, 51.5014],
        [56.0252, 71.7366],
        [41.5493, 92.3655],
        [70.7299, 92.2041],
    ],
    dtype=np.float32,
)


def norm_crop(img_rgb: np.ndarray, landmarks: np.ndarray, size: int = 112) -> np.ndarray:
    """Warp the face to the template. `landmarks`: (5, 2) pixel coords in `img_rgb`."""
    dst = ARCFACE_DST * (size / 112.0)
    m, _ = cv2.estimateAffinePartial2D(landmarks.astype(np.float32), dst, method=cv2.LMEDS)
    if m is None:  # degenerate landmarks: fall back to a plain least-squares fit
        m = cv2.getAffineTransform(landmarks[:3].astype(np.float32), dst[:3])
    return cv2.warpAffine(img_rgb, m, (size, size), borderValue=0.0)
