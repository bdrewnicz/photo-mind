"""ONNX Runtime session factory with execution-provider fallback.

Order: CUDA -> DirectML -> CoreML -> CPU. A provider that fails to create a session
(missing driver/libs, unsupported GPU) is skipped, so the app always works on CPU.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Literal

import onnxruntime as ort

log = logging.getLogger(__name__)

Device = Literal["auto", "gpu", "cpu"]
_GPU_PROVIDERS = ("CUDAExecutionProvider", "DmlExecutionProvider", "CoreMLExecutionProvider")
_dlls_preloaded = False


def _preload() -> None:
    global _dlls_preloaded
    if _dlls_preloaded:
        return
    _dlls_preloaded = True
    preload = getattr(ort, "preload_dlls", None)
    if preload is not None and "CUDAExecutionProvider" in ort.get_available_providers():
        try:
            preload()  # CUDA/cuDNN from the nvidia-* pip wheels
        except Exception as e:  # pragma: no cover - depends on host
            log.warning("could not preload CUDA libraries: %s", e)


def candidate_providers(device: Device) -> list[str]:
    available = ort.get_available_providers()
    if device == "cpu" or os.environ.get("PHOTOMIND_FORCE_CPU"):
        return ["CPUExecutionProvider"]
    return [p for p in _GPU_PROVIDERS if p in available] + ["CPUExecutionProvider"]


def create_session(model: Path, device: Device = "auto", threads: int | None = None) -> ort.InferenceSession:
    _preload()
    opts = ort.SessionOptions()
    opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    opts.log_severity_level = 3
    if threads:
        opts.intra_op_num_threads = threads
    last_err: Exception | None = None
    for provider in candidate_providers(device):
        providers: list[str | tuple[str, dict[str, object]]] = [provider]
        if provider != "CPUExecutionProvider":
            providers.append("CPUExecutionProvider")  # for ops the GPU EP lacks
        try:
            sess = ort.InferenceSession(str(model), sess_options=opts, providers=providers)
            log.info("loaded %s on %s", model.name, sess.get_providers()[0])
            return sess
        except Exception as e:
            last_err = e
            log.warning("provider %s failed for %s: %s", provider, model.name, e)
    raise RuntimeError(f"could not create an inference session for {model}") from last_err
