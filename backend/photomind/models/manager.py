"""Model installation: resumable HTTPS download, SHA-256 verification, licence acceptance.

This module is the ONLY place that makes network requests, and only when the user
explicitly asks for a download.
"""

from __future__ import annotations

import hashlib
import json
import logging
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from photomind.core.timeutil import now_ms
from photomind.models.manifest import MODELS, ModelSpec

log = logging.getLogger(__name__)
CHUNK = 1 << 20


class ModelError(Exception):
    pass


@dataclass
class ModelStatus:
    id: str
    title: str
    task: str
    license: str
    license_url: str
    requires_acceptance: bool
    accepted: bool
    installed: bool
    size: int


class ModelManager:
    def __init__(self, models_dir: Path) -> None:
        self.dir = models_dir
        self.dir.mkdir(parents=True, exist_ok=True)

    def model_dir(self, model_id: str) -> Path:
        return self.dir / model_id

    def spec(self, model_id: str) -> ModelSpec:
        try:
            return MODELS[model_id]
        except KeyError as e:
            raise ModelError(f"unknown model {model_id}") from e

    def _state_path(self, model_id: str) -> Path:
        return self.model_dir(model_id) / "installed.json"

    def _state(self, model_id: str) -> dict[str, object]:
        p = self._state_path(model_id)
        if not p.exists():
            return {}
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}

    def is_installed(self, model_id: str) -> bool:
        spec = self.spec(model_id)
        d = self.model_dir(model_id)
        if self._state(model_id).get("verified") is not True:
            return False
        for f in spec.files:
            if f.extract:
                if not all((d / m).is_file() for m in f.extract):
                    return False
            elif not ((d / f.name).is_file() and (d / f.name).stat().st_size == f.size):
                return False
        return True

    def status(self, model_id: str) -> ModelStatus:
        spec = self.spec(model_id)
        st = self._state(model_id)
        return ModelStatus(
            id=spec.id,
            title=spec.title,
            task=spec.task,
            license=spec.license,
            license_url=spec.license_url,
            requires_acceptance=spec.requires_acceptance,
            accepted=bool(st.get("license_accepted_at")) or not spec.requires_acceptance,
            installed=self.is_installed(model_id),
            size=spec.total_size,
        )

    def install(
        self,
        model_id: str,
        *,
        accept_license: bool = False,
        on_progress: Callable[[int, int], None] = lambda done, total: None,
    ) -> None:
        spec = self.spec(model_id)
        if spec.requires_acceptance and not accept_license:
            raise ModelError(f"{spec.title} is licensed under {spec.license}; acceptance required")
        d = self.model_dir(model_id)
        d.mkdir(parents=True, exist_ok=True)
        total = spec.total_size
        done = 0
        for f in spec.files:
            dest = d / f.name
            if f.extract and all((d / m).is_file() for m in f.extract):
                done += f.size
                on_progress(done, total)
                continue
            if dest.is_file() and dest.stat().st_size == f.size and _sha256(dest) == f.sha256:
                done += f.size
                on_progress(done, total)
                continue
            base = done
            _download(f.url, dest, f.size, lambda n, base=base: on_progress(base + n, total))
            if _sha256(dest) != f.sha256:
                dest.unlink(missing_ok=True)
                raise ModelError(f"checksum mismatch for {f.name}")
            done += f.size
        for f in spec.files:
            if f.extract and (d / f.name).is_file():
                _extract(d / f.name, f.extract, d)
        self._state_path(model_id).write_text(
            json.dumps(
                {
                    "model_id": model_id,
                    "verified": True,
                    "installed_at": now_ms(),
                    "license": spec.license,
                    "license_accepted_at": now_ms() if spec.requires_acceptance else None,
                    "source": spec.source_url,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        log.info("installed model %s", model_id)


def _extract(archive: Path, members: tuple[str, ...], dest: Path) -> None:
    with zipfile.ZipFile(archive) as z:
        names = {Path(n).name: n for n in z.namelist()}
        for m in members:
            if m not in names:
                raise ModelError(f"{m} missing from {archive.name}")
            with z.open(names[m]) as src, open(dest / m, "wb") as out:  # flat names only
                while chunk := src.read(CHUNK):
                    out.write(chunk)
    archive.unlink()


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
    return h.hexdigest()


def _download(url: str, dest: Path, size: int, on_bytes: Callable[[int], None]) -> None:
    part = dest.with_suffix(dest.suffix + ".part")
    have = part.stat().st_size if part.exists() else 0
    if have > size:
        part.unlink()
        have = 0
    req = urllib.request.Request(url, headers={"User-Agent": "PhotoMind-model-manager"})
    if have:
        req.add_header("Range", f"bytes={have}-")
    with urllib.request.urlopen(req, timeout=60) as resp:
        if have and resp.status != 206:  # server ignored Range: restart
            have = 0
        with open(part, "ab" if have else "wb") as out:
            n = have
            while chunk := resp.read(CHUNK):
                out.write(chunk)
                n += len(chunk)
                on_bytes(n)
    if part.stat().st_size != size:
        raise ModelError(f"incomplete download of {dest.name}")
    part.replace(dest)
