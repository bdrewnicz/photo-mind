"""Data-directory layout. Originals never live here; everything here is regenerable
except user-curated data (people, assignments, tags), which is exportable."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from platformdirs import user_data_dir

APP_NAME = "PhotoMind"


@dataclass(frozen=True)
class DataPaths:
    root: Path

    @property
    def db(self) -> Path:
        return self.root / "photomind.db"

    @property
    def thumbs(self) -> Path:
        return self.root / "thumbs"

    @property
    def faces(self) -> Path:
        return self.root / "faces"

    @property
    def models(self) -> Path:
        # Overridable so several data dirs (dev, tests) can share one downloaded copy.
        override = os.environ.get("PHOTOMIND_MODELS_DIR")
        return Path(override).expanduser() if override else self.root / "models"

    @property
    def logs(self) -> Path:
        return self.root / "logs"

    def ensure(self) -> None:
        for p in (self.root, self.thumbs, self.faces, self.models, self.logs):
            p.mkdir(parents=True, exist_ok=True)

    def thumb_path(self, content_hash_hex: str, size: int) -> Path:
        h = content_hash_hex
        return self.thumbs / h[:2] / h[2:4] / f"{h}_{size}.webp"

    def face_crop_path(self, face_id: int) -> Path:
        s = f"{face_id:08d}"
        return self.faces / s[-2:] / f"{face_id}.webp"


def default_data_paths() -> DataPaths:
    override = os.environ.get("PHOTOMIND_DATA_DIR")
    root = Path(override) if override else Path(user_data_dir(APP_NAME, appauthor=False))
    return DataPaths(root=root.expanduser().resolve())
