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
            "text_model_int8.onnx",
            _hf(_SIGLIP2_REPO, _SIGLIP2_REV, "onnx/text_model_int8.onnx"),
            "6f59b39d880c413042314b79302b74d0dd93b273caf8fbfdb1eb2df61a7fefd4",
            283438275,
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

MODELS: dict[str, ModelSpec] = {m.id: m for m in (SIGLIP2_B16_256,)}
DEFAULT_IMAGE_TEXT = SIGLIP2_B16_256.id
