"""Active face backend (setting `face_backend`), loaded lazily on first use."""

from __future__ import annotations

import logging
import threading

from photomind.core.paths import DataPaths
from photomind.db.connection import connect
from photomind.faces.backends import FaceBackend, load_backend
from photomind.models.manager import ModelManager
from photomind.models.manifest import DEFAULT_FACE, MODELS

log = logging.getLogger(__name__)
SETTING = "face_backend"


class FaceService:
    def __init__(self, paths: DataPaths) -> None:
        self.paths = paths
        self.models = ModelManager(paths.models)
        self._lock = threading.Lock()
        self._backend: FaceBackend | None = None
        self.model_id = self._read_setting()

    def _read_setting(self) -> str:
        try:
            conn = connect(self.paths.db)
            try:
                row = conn.execute("SELECT value FROM settings WHERE key=?", (SETTING,)).fetchone()
            finally:
                conn.close()
        except Exception:
            row = None
        mid = row[0] if row else DEFAULT_FACE
        return mid if mid in MODELS and MODELS[mid].task == "face" else DEFAULT_FACE

    def set_backend(self, model_id: str) -> None:
        if model_id not in MODELS or MODELS[model_id].task != "face":
            raise ValueError(f"unknown face backend {model_id}")
        conn = connect(self.paths.db)
        try:
            conn.execute(
                "INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (SETTING, model_id),
            )
        finally:
            conn.close()
        with self._lock:
            self.model_id = model_id
            self._backend = None

    def ready(self) -> bool:
        return self.models.is_installed(self.model_id)

    def backend(self) -> FaceBackend:
        with self._lock:
            if self._backend is None or self._backend.model_id != self.model_id:
                self._backend = load_backend(self.model_id, self.models.model_dir(self.model_id))
                log.info("face backend loaded: %s", self.model_id)
            return self._backend
