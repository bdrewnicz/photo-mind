"""Model registry. Every downloadable file is pinned to an exact revision + SHA-256.

Restricted-licence models are marked `requires_acceptance`; the app never ships them
and downloads them only after the user accepts the licence (FR-PRIV-02).
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class ModelFile:
    name: str  # local file name inside the model dir
    url: str
    sha256: str
    size: int
    # If set, `name` is a zip archive: after verification only these members are
    # extracted and the archive is deleted.
    extract: tuple[str, ...] = ()


@dataclass(frozen=True)
class ModelSpec:
    id: str
    task: str  # image_text | face
    title: str
    license: str  # SPDX id or short name
    license_url: str
    source_url: str
    files: tuple[ModelFile, ...]
    requires_acceptance: bool = False
    params: dict[str, object] = field(default_factory=dict)

    @property
    def total_size(self) -> int:
        return sum(f.size for f in self.files)


_SIGLIP2_REPO = "onnx-community/siglip2-base-patch16-256-ONNX"
_SIGLIP2_REV = "d1114256522a37ffa257a0a58017348ab0058db2"


def _hf(repo: str, rev: str, path: str) -> str:
    return f"https://huggingface.co/{repo}/resolve/{rev}/{path}"


SIGLIP2_B16_256 = ModelSpec(
    id="siglip2-b16-256",
    task="image_text",
    title="SigLIP 2 Base (multilingual image-text embeddings)",
    license="Apache-2.0",
    license_url="https://huggingface.co/google/siglip2-base-patch16-256",
    source_url=f"https://huggingface.co/{_SIGLIP2_REPO}",
    files=(
        ModelFile(
            "vision_model.onnx",
            _hf(_SIGLIP2_REPO, _SIGLIP2_REV, "onnx/vision_model.onnx"),
            "f5cb16728a704703f05516ded628397e11dbca4de2eb5db04b0c0bcee988aa7a",
            371992072,
        ),
        ModelFile(
            "text_model_fp16.onnx",
            _hf(_SIGLIP2_REPO, _SIGLIP2_REV, "onnx/text_model_fp16.onnx"),
            "80954edffdc689599e5d5bc6a1738380bc9e8139a18e5c8892485f248b6b4890",
            564862230,
        ),
        ModelFile(
            "tokenizer.json",
            _hf(_SIGLIP2_REPO, _SIGLIP2_REV, "tokenizer.json"),
            "cb9140fae3ac5122c972d37adf83e1248471a38147ad76f8215c8872c6fd8322",
            34363039,
        ),
    ),
    params={"image_size": 256, "dim": 768, "max_text_len": 64},
)

_YUNET_REPO, _YUNET_REV = "opencv/face_detection_yunet", "3cc26e7f1014a5ee5d74a42acee58bafc9d0a310"
_SFACE_REPO, _SFACE_REV = "opencv/face_recognition_sface", "3d7082438a6e4551e840c9b2bb60b71e8da4b524"

YUNET_SFACE = ModelSpec(
    id="yunet-sface",
    task="face",
    title="YuNet + SFace (OpenCV Zoo face detection and recognition)",
    license="MIT (YuNet) / Apache-2.0 (SFace)",
    license_url="https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface",
    source_url="https://github.com/opencv/opencv_zoo",
    files=(
        ModelFile(
            "yunet.onnx",
            _hf(_YUNET_REPO, _YUNET_REV, "face_detection_yunet_2023mar.onnx"),
            "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
            232589,
        ),
        ModelFile(
            "sface.onnx",
            _hf(_SFACE_REPO, _SFACE_REV, "face_recognition_sface_2021dec.onnx"),
            "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79",
            38696353,
        ),
    ),
    params={"dim": 128},
)

INSIGHTFACE_BUFFALO_L = ModelSpec(
    id="insightface-buffalo-l",
    task="face",
    title="InsightFace buffalo_l (SCRFD-10G + ArcFace R50) — most accurate",
    license="Non-commercial research only (InsightFace model licence)",
    license_url="https://github.com/deepinsight/insightface/tree/master/python-package#license",
    source_url="https://github.com/deepinsight/insightface",
    requires_acceptance=True,
    files=(
        ModelFile(
            "buffalo_l.zip",
            "https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_l.zip",
            "80ffe37d8a5940d59a7384c201a2a38d4741f2f3c51eef46ebb28218a7b0ca2f",
            288621354,
            extract=("det_10g.onnx", "w600k_r50.onnx"),
        ),
    ),
    params={"dim": 512},
)

MODELS: dict[str, ModelSpec] = {m.id: m for m in (SIGLIP2_B16_256, YUNET_SFACE, INSIGHTFACE_BUFFALO_L)}
DEFAULT_IMAGE_TEXT = SIGLIP2_B16_256.id
DEFAULT_FACE = YUNET_SFACE.id
