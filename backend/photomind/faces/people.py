"""User operations on people and faces. Every user decision is a hard constraint for
automatic grouping (`source='user'`, cannot-link rows)."""

from __future__ import annotations

import sqlite3
from typing import Literal

from photomind.core.timeutil import now_ms
from photomind.db.connection import transaction
from photomind.faces.clustering import drop_empty_people, refresh_covers
from photomind.pipeline.stages.faces import refresh_face_count


class PeopleError(Exception):
    pass


def _photo_of(conn: sqlite3.Connection, face_id: int) -> int:
    row = conn.execute("SELECT photo_id FROM faces WHERE id=?", (face_id,)).fetchone()
    if row is None:
        raise PeopleError("face not found")
    return int(row[0])


def _require_person(conn: sqlite3.Connection, person_id: int) -> None:
    if conn.execute("SELECT 1 FROM people WHERE id=?", (person_id,)).fetchone() is None:
        raise PeopleError("person not found")


def create_person(conn: sqlite3.Connection, name: str | None) -> int:
    t = now_ms()
    cur = conn.execute(
        "INSERT INTO people(name, created_at, updated_at) VALUES (?,?,?)",
        (name.strip() if name else None, t, t),
    )
    return int(cur.lastrowid or 0)


def update_person(
    conn: sqlite3.Connection,
    person_id: int,
    *,
    name: str | None = None,
    clear_name: bool = False,
    is_me: bool | None = None,
    hidden: bool | None = None,
    cover_face_id: int | None = None,
) -> None:
    with transaction(conn):
        _require_person(conn, person_id)
        t = now_ms()
        if clear_name:
            conn.execute("UPDATE people SET name=NULL, updated_at=? WHERE id=?", (t, person_id))
        elif name is not None:
            conn.execute(
                "UPDATE people SET name=?, updated_at=? WHERE id=?", (name.strip() or None, t, person_id)
            )
        if is_me is not None:
            if is_me:
                conn.execute("UPDATE people SET is_me=0 WHERE is_me=1")
            conn.execute("UPDATE people SET is_me=? WHERE id=?", (int(is_me), person_id))
        if hidden is not None:
            conn.execute("UPDATE people SET hidden=? WHERE id=?", (int(hidden), person_id))
        if cover_face_id is not None:
            ok = conn.execute(
                "SELECT 1 FROM person_faces WHERE face_id=? AND person_id=?", (cover_face_id, person_id)
            ).fetchone()
            if not ok:
                raise PeopleError("cover face does not belong to this person")
            conn.execute(
                "UPDATE people SET cover_face_id=?, cover_by_user=1 WHERE id=?", (cover_face_id, person_id)
            )


def merge(conn: sqlite3.Connection, target_id: int, source_ids: list[int]) -> int:
    """Move all faces of `source_ids` into `target_id` (sources are deleted)."""
    sources = [s for s in dict.fromkeys(source_ids) if s != target_id]
    with transaction(conn):
        _require_person(conn, target_id)
        for s in sources:
            _require_person(conn, s)
        moved = 0
        for s in sources:
            row = conn.execute("SELECT name, is_me FROM people WHERE id=?", (s,)).fetchone()
            # merging into an unnamed person adopts the source's name / "me" flag
            conn.execute(
                "UPDATE people SET name = COALESCE(name, ?), is_me = MAX(is_me, ?) WHERE id=?",
                (row[0], row[1], target_id),
            )
            if row[0]:
                conn.execute(
                    "INSERT OR IGNORE INTO person_aliases(person_id, alias) VALUES (?,?)", (target_id, row[0])
                )
            moved += conn.execute(
                "UPDATE person_faces SET person_id=? WHERE person_id=?", (target_id, s)
            ).rowcount
            conn.execute(
                "INSERT OR IGNORE INTO person_aliases(person_id, alias) "
                "SELECT ?, alias FROM person_aliases WHERE person_id=?",
                (target_id, s),
            )
            conn.execute("UPDATE face_suggestions SET person_id=? WHERE person_id=?", (target_id, s))
            # "not <source>" now means "not <target>" (same identity)
            conn.execute(
                "INSERT OR IGNORE INTO face_constraints(face_id, person_id, created_at) "
                "SELECT face_id, ?, created_at FROM face_constraints WHERE person_id=?",
                (target_id, s),
            )
            conn.execute("DELETE FROM people WHERE id=?", (s,))
        # The merge is the user's latest decision: it overrides older "not this person"
        # constraints on faces that now belong to the target.
        conn.execute(
            "DELETE FROM face_constraints WHERE person_id=? AND face_id IN "
            "(SELECT face_id FROM person_faces WHERE person_id=?)",
            (target_id, target_id),
        )
        # a face cannot be both suggested for and assigned to the same person
        conn.execute("DELETE FROM face_suggestions WHERE face_id IN (SELECT face_id FROM person_faces)")
        conn.execute(
            "DELETE FROM person_aliases WHERE person_id=? AND alias = (SELECT name FROM people WHERE id=?)",
            (target_id, target_id),
        )
        refresh_covers(conn)
    return moved


def assign_face(conn: sqlite3.Connection, face_id: int, person_id: int) -> None:
    with transaction(conn):
        photo_id = _photo_of(conn, face_id)
        _require_person(conn, person_id)
        t = now_ms()
        conn.execute(
            "INSERT INTO person_faces(face_id, person_id, source, confidence, assigned_at) VALUES (?,?, 'user', 1.0, ?) "
            "ON CONFLICT(face_id) DO UPDATE SET person_id=excluded.person_id, source='user', confidence=1.0, "
            "assigned_at=excluded.assigned_at",
            (face_id, person_id, t),
        )
        conn.execute("DELETE FROM face_constraints WHERE face_id=? AND person_id=?", (face_id, person_id))
        conn.execute("DELETE FROM face_suggestions WHERE face_id=?", (face_id,))
        conn.execute("UPDATE faces SET status='confirmed' WHERE id=?", (face_id,))
        refresh_face_count(conn, [photo_id])
        refresh_covers(conn)
        drop_empty_people(conn)


def unassign_face(conn: sqlite3.Connection, face_id: int) -> None:
    """'This is not <person>': remove and remember, so grouping never re-adds it."""
    with transaction(conn):
        photo_id = _photo_of(conn, face_id)
        row = conn.execute("SELECT person_id FROM person_faces WHERE face_id=?", (face_id,)).fetchone()
        if row is not None:
            conn.execute(
                "INSERT OR IGNORE INTO face_constraints(face_id, person_id, created_at) VALUES (?,?,?)",
                (face_id, row[0], now_ms()),
            )
            conn.execute("DELETE FROM person_faces WHERE face_id=?", (face_id,))
        conn.execute("UPDATE faces SET status='auto' WHERE id=?", (face_id,))
        refresh_face_count(conn, [photo_id])
        refresh_covers(conn)
        drop_empty_people(conn)


def set_face_status(
    conn: sqlite3.Connection, face_id: int, status: Literal["auto", "ignored", "not_face"]
) -> None:
    with transaction(conn):
        photo_id = _photo_of(conn, face_id)
        if status in ("ignored", "not_face"):
            conn.execute("DELETE FROM person_faces WHERE face_id=?", (face_id,))
            conn.execute("DELETE FROM face_suggestions WHERE face_id=?", (face_id,))
        conn.execute("UPDATE faces SET status=? WHERE id=?", (status, face_id))
        refresh_face_count(conn, [photo_id])
        refresh_covers(conn)
        drop_empty_people(conn)


def split(conn: sqlite3.Connection, person_id: int, face_ids: list[int], name: str | None = None) -> int:
    """Move the selected faces of a person into a new person; they are cannot-linked to the old one."""
    if not face_ids:
        raise PeopleError("no faces selected")
    with transaction(conn):
        _require_person(conn, person_id)
        q = f"SELECT face_id FROM person_faces WHERE person_id=? AND face_id IN ({','.join('?' * len(face_ids))})"
        owned = [r[0] for r in conn.execute(q, (person_id, *face_ids))]
        if len(owned) != len(set(face_ids)):
            raise PeopleError("some faces do not belong to this person")
        t = now_ms()
        new_id = int(
            conn.execute(
                "INSERT INTO people(name, created_at, updated_at) VALUES (?,?,?)",
                (name.strip() if name else None, t, t),
            ).lastrowid
            or 0
        )
        conn.executemany(
            "UPDATE person_faces SET person_id=?, source='user', confidence=1.0, assigned_at=? WHERE face_id=?",
            [(new_id, t, f) for f in owned],
        )
        conn.executemany(
            "INSERT OR IGNORE INTO face_constraints(face_id, person_id, created_at) VALUES (?,?,?)",
            [(f, person_id, t) for f in owned],
        )
        conn.executemany("UPDATE faces SET status='confirmed' WHERE id=?", [(f,) for f in owned])
        refresh_covers(conn)
        drop_empty_people(conn)
    return new_id


def accept_suggestion(conn: sqlite3.Connection, face_id: int) -> None:
    row = conn.execute("SELECT person_id FROM face_suggestions WHERE face_id=?", (face_id,)).fetchone()
    if row is None:
        raise PeopleError("no suggestion for this face")
    assign_face(conn, face_id, int(row[0]))


def reject_suggestion(conn: sqlite3.Connection, face_id: int) -> None:
    with transaction(conn):
        row = conn.execute("SELECT person_id FROM face_suggestions WHERE face_id=?", (face_id,)).fetchone()
        if row is None:
            raise PeopleError("no suggestion for this face")
        conn.execute(
            "INSERT OR IGNORE INTO face_constraints(face_id, person_id, created_at) VALUES (?,?,?)",
            (face_id, row[0], now_ms()),
        )
        conn.execute("DELETE FROM face_suggestions WHERE face_id=?", (face_id,))
