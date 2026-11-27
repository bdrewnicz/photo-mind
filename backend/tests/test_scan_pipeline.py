"""Integration: scan -> ingest -> rescan with moves, edits, deletes, duplicates."""

from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
from pathlib import Path

from PIL import Image

from photomind.core.paths import DataPaths
from photomind.db.connection import transaction
from photomind.jobs import queue
from photomind.scanner.scan import scan_root
from tests.conftest import add_root, drain_ingest, make_jpeg

ACTIVE_INGEST = "SELECT COUNT(*) FROM jobs WHERE stage='ingest' AND state IN ('queued','leased')"


def _count(conn: sqlite3.Connection, sql: str, *args: object) -> int:
    return int(conn.execute(sql, args).fetchone()[0])


def _tree_hashes(root: Path) -> dict[str, tuple[str, int]]:
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[str(p)] = (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
    return out


def test_initial_scan_and_ingest(conn: sqlite3.Connection, paths: DataPaths, library: Path) -> None:
    root_id = add_root(conn, library)
    st = scan_root(conn, root_id)
    # 4 jpg + dupe + png + heic + broken = 8 (empty, txt, hidden excluded)
    assert st.state == "done"
    assert st.files_new == 8
    drain_ingest(conn, paths)

    assert _count(conn, "SELECT COUNT(*) FROM photos WHERE status='active'") == 6  # dupe merged
    assert _count(conn, "SELECT COUNT(*) FROM files WHERE status='unreadable'") == 1
    assert _count(conn, "SELECT COUNT(*) FROM jobs WHERE state='failed'") == 1
    assert _count(conn, ACTIVE_INGEST) == 0
    assert _count(conn, "SELECT COUNT(*) FROM thumbnails") == 12

    # orientation 6 => stored dims are rotated (480x640) and thumbnail is portrait
    r = conn.execute(
        "SELECT p.width, p.height, p.content_hash FROM photos p JOIN files f ON f.photo_id=p.id "
        "WHERE f.rel_path='2023/IMG_0002.jpg'"
    ).fetchone()
    assert (r[0], r[1]) == (480, 640)
    with Image.open(paths.thumb_path(r[2].hex(), 256)) as t:
        assert t.height > t.width

    # GPS reverse geocoded to Warsaw
    city = conn.execute("SELECT pl.city FROM photo_metadata m JOIN places pl ON pl.id=m.place_id").fetchone()
    assert city is not None and city[0] == "Warsaw"

    # polish filename indexed
    assert (
        _count(conn, "SELECT COUNT(*) FROM files WHERE rel_path='misc/zdjęcie_ąę.jpg' AND status='present'")
        == 1
    )


def test_rescan_unchanged_does_nothing(conn: sqlite3.Connection, paths: DataPaths, library: Path) -> None:
    root_id = add_root(conn, library)
    scan_root(conn, root_id)
    drain_ingest(conn, paths)
    st = scan_root(conn, root_id)
    assert (st.files_new, st.files_changed, st.files_missing) == (0, 0, 0)
    assert drain_ingest(conn, paths) == 0


def test_move_keeps_photo_id(conn: sqlite3.Connection, paths: DataPaths, library: Path) -> None:
    root_id = add_root(conn, library)
    scan_root(conn, root_id)
    drain_ingest(conn, paths)
    pid = conn.execute("SELECT photo_id FROM files WHERE rel_path='misc/alpha.png'").fetchone()[0]

    (library / "moved").mkdir()
    shutil.move(library / "misc/alpha.png", library / "moved/alpha-renamed.png")
    st = scan_root(conn, root_id)
    assert st.files_new == 1 and st.files_missing == 1
    drain_ingest(conn, paths)

    new_pid = conn.execute("SELECT photo_id FROM files WHERE rel_path='moved/alpha-renamed.png'").fetchone()[
        0
    ]
    assert new_pid == pid
    assert conn.execute("SELECT status FROM photos WHERE id=?", (pid,)).fetchone()[0] == "active"


def test_delete_and_modify(conn: sqlite3.Connection, paths: DataPaths, library: Path) -> None:
    root_id = add_root(conn, library)
    scan_root(conn, root_id)
    drain_ingest(conn, paths)
    heic_pid = conn.execute("SELECT photo_id FROM files WHERE rel_path='misc/phone.heic'").fetchone()[0]
    orig_pid = conn.execute("SELECT photo_id FROM files WHERE rel_path='misc/zdjęcie_ąę.jpg'").fetchone()[0]

    (library / "misc/phone.heic").unlink()
    target = library / "misc/zdjęcie_ąę.jpg"
    make_jpeg(target, color=(1, 2, 3))
    os.utime(target, ns=(target.stat().st_atime_ns, target.stat().st_mtime_ns + 5_000_000_000))

    st = scan_root(conn, root_id)
    assert st.files_missing == 1 and st.files_changed == 1
    drain_ingest(conn, paths)
    assert conn.execute("SELECT status FROM photos WHERE id=?", (heic_pid,)).fetchone()[0] == "missing"
    new_pid = conn.execute("SELECT photo_id FROM files WHERE rel_path='misc/zdjęcie_ąę.jpg'").fetchone()[0]
    assert new_pid != orig_pid
    assert conn.execute("SELECT status FROM photos WHERE id=?", (orig_pid,)).fetchone()[0] == "missing"


def test_duplicate_removal_keeps_photo_active(
    conn: sqlite3.Connection, paths: DataPaths, library: Path
) -> None:
    root_id = add_root(conn, library)
    scan_root(conn, root_id)
    drain_ingest(conn, paths)
    (library / "dupes/copy.jpg").unlink()
    scan_root(conn, root_id)
    pid = conn.execute("SELECT photo_id FROM files WHERE rel_path='2023/IMG_0001.jpg'").fetchone()[0]
    assert conn.execute("SELECT status FROM photos WHERE id=?", (pid,)).fetchone()[0] == "active"


def test_offline_root_marks_nothing_missing(
    conn: sqlite3.Connection, paths: DataPaths, library: Path, tmp_path: Path
) -> None:
    root_id = add_root(conn, library)
    scan_root(conn, root_id)
    drain_ingest(conn, paths)
    library.rename(tmp_path / "unplugged")
    st = scan_root(conn, root_id)
    assert st.state == "offline"
    assert _count(conn, "SELECT COUNT(*) FROM files WHERE status='missing'") == 0


def test_cancelled_scan_marks_nothing_missing(
    conn: sqlite3.Connection, paths: DataPaths, library: Path
) -> None:
    root_id = add_root(conn, library)
    scan_root(conn, root_id)
    st = scan_root(conn, root_id, should_stop=lambda: True)
    assert st.state == "cancelled"
    assert _count(conn, "SELECT COUNT(*) FROM files WHERE status='missing'") == 0


def test_interrupted_jobs_are_recovered(conn: sqlite3.Connection, paths: DataPaths, library: Path) -> None:
    root_id = add_root(conn, library)
    scan_root(conn, root_id)
    with transaction(conn):
        leased = queue.claim(conn, "ingest", 3, "crashed-worker")
    assert len(leased) == 3
    # simulate crash: leases are never completed; on startup they are recovered
    assert queue.recover_expired(conn, all_leases=True) == 3
    drain_ingest(conn, paths)
    assert _count(conn, "SELECT COUNT(*) FROM photos") == 6
    assert _count(conn, ACTIVE_INGEST) == 0


def test_originals_untouched(conn: sqlite3.Connection, paths: DataPaths, library: Path) -> None:
    before = _tree_hashes(library)
    for p in library.rglob("*"):
        p.chmod(0o555 if p.is_dir() else 0o444)
    library.chmod(0o555)
    try:
        root_id = add_root(conn, library)
        scan_root(conn, root_id)
        drain_ingest(conn, paths)
        assert _count(conn, "SELECT COUNT(*) FROM photos") == 6
    finally:
        for p in [library, *library.rglob("*")]:
            p.chmod(0o755 if p.is_dir() else 0o644)
    assert _tree_hashes(library) == before
