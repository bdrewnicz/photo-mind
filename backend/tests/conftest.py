from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

import pillow_heif
import pytest
from PIL import Image

from photomind.core.paths import DataPaths
from photomind.db.connection import connect, transaction
from photomind.db.migrate import migrate
from photomind.jobs import queue
from photomind.pipeline.persist import apply_ingest
from photomind.pipeline.stages.ingest import ingest_file


def make_jpeg(
    path: Path,
    size: tuple[int, int] = (640, 480),
    color: tuple[int, int, int] = (200, 30, 30),
    *,
    taken: datetime | None = None,
    orientation: int | None = None,
    gps: tuple[float, float] | None = None,
    make: str = "TestCam",
) -> Path:
    img = Image.new("RGB", size, color)
    # a marker in the top-left corner so orientation can be checked
    for x in range(size[0] // 8):
        for y in range(size[1] // 8):
            img.putpixel((x, y), (0, 0, 255))
    exif = Image.Exif()
    exif[0x010F] = make
    exif[0x0110] = "Model X"
    if orientation:
        exif[0x0112] = orientation
    if taken:
        sub = exif.get_ifd(0x8769)
        sub[0x9003] = taken.strftime("%Y:%m:%d %H:%M:%S")
        sub[0x9011] = "+02:00"
    if gps:
        lat, lon = gps

        def dms(v: float) -> tuple[float, float, float]:
            v = abs(v)
            d = int(v)
            m = int((v - d) * 60)
            s = round((v - d - m / 60) * 3600, 2)
            return (float(d), float(m), s)

        g = exif.get_ifd(0x8825)
        g[1] = "N" if lat >= 0 else "S"
        g[2] = dms(lat)
        g[3] = "E" if lon >= 0 else "W"
        g[4] = dms(lon)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "JPEG", exif=exif, quality=90)
    return path


@pytest.fixture
def library(tmp_path: Path) -> Path:
    root = tmp_path / "photos"
    make_jpeg(root / "2023/IMG_0001.jpg", taken=datetime(2023, 7, 14, 15, 30), gps=(52.23, 21.01))
    make_jpeg(root / "2023/IMG_0002.jpg", color=(30, 200, 30), orientation=6)
    make_jpeg(root / "misc/IMG_20190102_101112.jpg", color=(30, 30, 200), make="NoDate")
    make_jpeg(root / "misc/zdjęcie_ąę.jpg", color=(120, 120, 0))
    # duplicate content at another path
    (root / "dupes").mkdir(parents=True)
    (root / "dupes/copy.jpg").write_bytes((root / "2023/IMG_0001.jpg").read_bytes())
    # PNG with alpha
    Image.new("RGBA", (300, 200), (10, 20, 30, 128)).save(root / "misc/alpha.png")
    # HEIC
    heif = pillow_heif.from_pillow(Image.new("RGB", (400, 300), (90, 10, 160)))
    heif.save(root / "misc/phone.heic")
    # corrupt + ignored files
    (root / "misc/broken.jpg").write_bytes(b"\xff\xd8\xff\xe0 not really a jpeg")
    (root / "misc/empty.jpg").write_bytes(b"")
    (root / "misc/notes.txt").write_text("not an image")
    (root / ".hidden").mkdir()
    make_jpeg(root / ".hidden/secret.jpg")
    return root


@pytest.fixture
def paths(tmp_path: Path) -> DataPaths:
    p = DataPaths(tmp_path / "data")
    p.ensure()
    return p


@pytest.fixture
def conn(paths: DataPaths) -> Iterator[sqlite3.Connection]:
    c = connect(paths.db)
    migrate(c)
    yield c
    c.close()


def add_root(conn: sqlite3.Connection, root: Path) -> int:
    cur = conn.execute("INSERT INTO library_roots(path, created_at) VALUES (?, 0)", (str(root.resolve()),))
    return int(cur.lastrowid or 0)


def drain_ingest(conn: sqlite3.Connection, paths: DataPaths) -> int:
    """Run all queued ingest jobs in-process (no worker pool)."""
    n = 0
    while True:
        with transaction(conn):
            jobs = queue.claim(conn, "ingest", 50, "test")
        if not jobs:
            return n
        for job in jobs:
            row = conn.execute(
                "SELECT r.path, f.rel_path, f.mtime_ns FROM files f "
                "JOIN library_roots r ON r.id=f.root_id WHERE f.id=?",
                (job.file_id,),
            ).fetchone()
            result = ingest_file(str(Path(row[0]) / row[1]), row[2], str(paths.root))
            apply_ingest(conn, job, result)
            n += 1
