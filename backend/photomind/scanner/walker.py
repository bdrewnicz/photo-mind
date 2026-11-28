"""Iterative directory walk yielding supported image files with size/mtime."""

from __future__ import annotations

import fnmatch
import logging
import os
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from photomind.media.formats import SUPPORTED_EXTS

log = logging.getLogger(__name__)

DEFAULT_EXCLUDES = (
    ".*",  # hidden files/dirs (.git, .thumbnails, .Trash-1000 ...)
    "@eaDir",
    "#recycle",
    "$RECYCLE.BIN",
    "System Volume Information",
    "node_modules",
    "__MACOSX",
)


@dataclass(frozen=True)
class FoundFile:
    rel_path: str  # POSIX-style, relative to root
    size: int
    mtime_ns: int


def _excluded(name: str, patterns: tuple[str, ...]) -> bool:
    return any(fnmatch.fnmatch(name, p) for p in patterns)


def walk(
    root: Path,
    exclude: tuple[str, ...] = DEFAULT_EXCLUDES,
    should_stop: callable = lambda: False,  # type: ignore[valid-type]
) -> Iterator[FoundFile]:
    stack: list[Path] = [root]
    while stack:
        if should_stop():
            return
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                entries = list(it)
        except OSError as e:
            log.warning("cannot list directory: %s", e)
            continue
        entries.sort(key=lambda e: e.name)
        subdirs: list[Path] = []
        for e in entries:
            if _excluded(e.name, exclude):
                continue
            try:
                if e.is_dir(follow_symlinks=False):
                    subdirs.append(Path(e.path))
                    continue
                if not e.is_file(follow_symlinks=False):
                    continue
                ext = os.path.splitext(e.name)[1].lower()
                if ext not in SUPPORTED_EXTS:
                    continue
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            if st.st_size == 0:
                continue
            rel = Path(e.path).relative_to(root).as_posix()
            yield FoundFile(rel_path=rel, size=st.st_size, mtime_ns=st.st_mtime_ns)
        stack.extend(reversed(subdirs))
