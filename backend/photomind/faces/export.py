"""Export / import of user-curated identity data — the only data a re-index cannot rebuild.

Faces are referenced by (photo content hash, normalised bbox), so the file survives a full
re-index, a different face backend, or a new machine.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from photomind.core.timeutil import now_ms
from photomind.db.connection import transaction
from photomind.faces.clustering import drop_empty_people, refresh_covers
from photomind.pipeline.stages.faces import IOU_CARRY, iou, refresh_face_count

FORMAT = "photomind.people/v1"


def export_people(conn: sqlite3.Connection) -> dict[str, Any]:
    people = [
        {
            "key": r["id"],
            "name": r["name"],
            "is_me": bool(r["is_me"]),
            "hidden": bool(r["hidden"]),
            "aliases": [
                a[0] for a in conn.execute("SELECT alias FROM person_aliases WHERE person_id=?", (r["id"],))
            ],
        }
        for r in conn.execute("SELECT id, name, is_me, hidden FROM people ORDER BY id")
    ]

    def face_ref(r: sqlite3.Row) -> dict[str, Any]:
        return {
            "photo": r["content_hash"].hex(),
            "bbox": [r["bbox_x"], r["bbox_y"], r["bbox_w"], r["bbox_h"]],
        }

    assignments = [
        {**face_ref(r), "person": r["person_id"]}
        for r in conn.execute(
            """SELECT p.content_hash, f.bbox_x, f.bbox_y, f.bbox_w, f.bbox_h, pf.person_id
               FROM person_faces pf JOIN faces f ON f.id=pf.face_id JOIN photos p ON p.id=f.photo_id
               WHERE pf.source='user'"""
        )
    ]
    not_person = [
        {**face_ref(r), "person": r["person_id"]}
        for r in conn.execute(
            """SELECT p.content_hash, f.bbox_x, f.bbox_y, f.bbox_w, f.bbox_h, c.person_id
               FROM face_constraints c JOIN faces f ON f.id=c.face_id JOIN photos p ON p.id=f.photo_id"""
        )
    ]
    statuses = [
        {**face_ref(r), "status": r["status"]}
        for r in conn.execute(
            """SELECT p.content_hash, f.bbox_x, f.bbox_y, f.bbox_w, f.bbox_h, f.status
               FROM faces f JOIN photos p ON p.id=f.photo_id WHERE f.status IN ('ignored','not_face')"""
        )
    ]
    return {
        "format": FORMAT,
        "exported_at": now_ms(),
        "people": people,
        "assignments": assignments,
        "not_person": not_person,
        "face_status": statuses,
    }


def import_people(conn: sqlite3.Connection, data: dict[str, Any]) -> dict[str, int]:
    if data.get("format") != FORMAT:
        raise ValueError("not a PhotoMind people export")
    stats = {"people": 0, "assignments": 0, "unmatched": 0}
    t = now_ms()
    with transaction(conn):
        key_to_id: dict[int, int] = {}
        for p in data["people"]:
            existing = None
            if p.get("name"):
                existing = conn.execute(
                    "SELECT id FROM people WHERE name = ? COLLATE NOCASE", (p["name"],)
                ).fetchone()
            if existing:
                pid = int(existing[0])
            else:
                pid = int(
                    conn.execute(
                        "INSERT INTO people(name, hidden, created_at, updated_at) VALUES (?,?,?,?)",
                        (p.get("name"), int(p.get("hidden", False)), t, t),
                    ).lastrowid
                    or 0
                )
                stats["people"] += 1
            if p.get("is_me"):
                conn.execute("UPDATE people SET is_me=0 WHERE is_me=1")
                conn.execute("UPDATE people SET is_me=1 WHERE id=?", (pid,))
            conn.executemany(
                "INSERT OR IGNORE INTO person_aliases(person_id, alias) VALUES (?,?)",
                [(pid, a) for a in p.get("aliases", [])],
            )
            key_to_id[int(p["key"])] = pid

        cache: dict[str, list[sqlite3.Row]] = {}

        def match(ref: dict[str, Any]) -> sqlite3.Row | None:
            h = ref["photo"]
            if h not in cache:
                cache[h] = conn.execute(
                    "SELECT f.id, f.photo_id, f.bbox_x, f.bbox_y, f.bbox_w, f.bbox_h FROM faces f "
                    "JOIN photos p ON p.id=f.photo_id WHERE p.content_hash=?",
                    (bytes.fromhex(h),),
                ).fetchall()
            b = tuple(ref["bbox"])
            best = max(cache[h], key=lambda r: iou((r[2], r[3], r[4], r[5]), b), default=None)  # type: ignore[arg-type]
            if best is None or iou((best[2], best[3], best[4], best[5]), b) < IOU_CARRY:  # type: ignore[arg-type]
                return None
            return best

        touched: set[int] = set()
        for a in data["assignments"]:
            f = match(a)
            if f is None or a["person"] not in key_to_id:
                stats["unmatched"] += 1
                continue
            conn.execute(
                "INSERT INTO person_faces(face_id, person_id, source, confidence, assigned_at) "
                "VALUES (?,?, 'user', 1.0, ?) ON CONFLICT(face_id) DO UPDATE SET "
                "person_id=excluded.person_id, source='user', confidence=1.0",
                (f[0], key_to_id[a["person"]], t),
            )
            conn.execute("UPDATE faces SET status='confirmed' WHERE id=?", (f[0],))
            touched.add(int(f[1]))
            stats["assignments"] += 1
        for c in data["not_person"]:
            f = match(c)
            if f is not None and c["person"] in key_to_id:
                conn.execute(
                    "INSERT OR IGNORE INTO face_constraints(face_id, person_id, created_at) VALUES (?,?,?)",
                    (f[0], key_to_id[c["person"]], t),
                )
        for s in data["face_status"]:
            f = match(s)
            if f is not None:
                conn.execute("DELETE FROM person_faces WHERE face_id=?", (f[0],))
                conn.execute("UPDATE faces SET status=? WHERE id=?", (s["status"], f[0]))
                touched.add(int(f[1]))
        refresh_face_count(conn, list(touched))
        refresh_covers(conn)
        drop_empty_people(conn)
    return stats
