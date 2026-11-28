"""Face grouping.

Invariants (property-tested):
- `source='user'` assignments are never changed by automatic grouping.
- a face is never automatically assigned to a person it is cannot-linked to.
- faces marked `not_face` / `ignored` are never grouped.

Precision first: a false merge (two people in one group) is worse than a split, which the
user fixes with one merge.
"""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass

import numpy as np
from sklearn.cluster import AgglomerativeClustering

from photomind.core.timeutil import now_ms
from photomind.db.connection import transaction
from photomind.faces.backends import THRESHOLDS, Thresholds

log = logging.getLogger(__name__)

EXEMPLARS_PER_PERSON = 80  # best-quality faces used to represent a person
MAX_CLUSTER_BATCH = 15_000  # agglomerative is O(n^2) memory; larger backlogs run in passes
MIN_NEW_CLUSTER = 2
TOP_K = 3


@dataclass
class GroupingResult:
    assigned: int = 0
    suggested: int = 0
    new_people: int = 0


def _vecs(conn: sqlite3.Connection, face_ids: list[int]) -> np.ndarray:
    if not face_ids:
        return np.zeros((0, 0), dtype=np.float32)
    rows: dict[int, bytes] = {}
    for i in range(0, len(face_ids), 900):
        chunk = face_ids[i : i + 900]
        q = f"SELECT face_id, vec FROM face_embeddings WHERE face_id IN ({','.join('?' * len(chunk))})"
        rows.update({r[0]: r[1] for r in conn.execute(q, chunk)})
    return np.stack([np.frombuffer(rows[f], dtype="<f4") for f in face_ids])


def person_exemplars(conn: sqlite3.Connection, model_id: str) -> dict[int, np.ndarray]:
    """person_id -> (k, dim) best faces of that person for the active backend."""
    rows = conn.execute(
        """SELECT pf.person_id, f.id FROM person_faces pf JOIN faces f ON f.id = pf.face_id
           JOIN people p ON p.id = pf.person_id
           WHERE f.model_id = ? AND f.status IN ('auto','confirmed')
           ORDER BY pf.person_id, (pf.source = 'user') DESC, f.quality DESC""",
        (model_id,),
    ).fetchall()
    by_person: dict[int, list[int]] = {}
    for pid, fid in rows:
        lst = by_person.setdefault(pid, [])
        if len(lst) < EXEMPLARS_PER_PERSON:
            lst.append(fid)
    all_ids = [f for ids in by_person.values() for f in ids]
    if not all_ids:
        return {}
    vecs = _vecs(conn, all_ids)
    out: dict[int, np.ndarray] = {}
    i = 0
    for pid, ids in by_person.items():
        out[pid] = vecs[i : i + len(ids)]
        i += len(ids)
    return out


def _person_scores(v: np.ndarray, exemplars: dict[int, np.ndarray]) -> dict[int, float]:
    """Mean of the top-k similarities to each person's exemplars (robust to one odd photo)."""
    out = {}
    for pid, ex in exemplars.items():
        sims = ex @ v
        k = min(TOP_K, len(sims))
        out[pid] = float(np.sort(sims)[-k:].mean())
    return out


def _constraints(conn: sqlite3.Connection, face_ids: list[int]) -> dict[int, set[int]]:
    out: dict[int, set[int]] = {}
    for i in range(0, len(face_ids), 900):
        chunk = face_ids[i : i + 900]
        for fid, pid in conn.execute(
            f"SELECT face_id, person_id FROM face_constraints WHERE face_id IN ({','.join('?' * len(chunk))})",
            chunk,
        ):
            out.setdefault(fid, set()).add(pid)
    return out


def _unassigned(conn: sqlite3.Connection, model_id: str, only: list[int] | None = None) -> list[int]:
    sql = """SELECT f.id FROM faces f
             WHERE f.model_id = ? AND f.status = 'auto' AND f.clusterable = 1
               AND NOT EXISTS (SELECT 1 FROM person_faces pf WHERE pf.face_id = f.id)"""
    ids = [r[0] for r in conn.execute(sql + " ORDER BY f.quality DESC", (model_id,))]
    if only is not None:
        wanted = set(only)
        ids = [i for i in ids if i in wanted]
    return ids


def assign_to_people(
    conn: sqlite3.Connection, model_id: str, face_ids: list[int] | None = None
) -> GroupingResult:
    """Attach unassigned faces to existing people (auto) or record suggestions."""
    th: Thresholds = THRESHOLDS[model_id]
    res = GroupingResult()
    ids = _unassigned(conn, model_id, face_ids)
    exemplars = person_exemplars(conn, model_id)
    if not ids or not exemplars:
        return res
    vecs = _vecs(conn, ids)
    cons = _constraints(conn, ids)
    t = now_ms()
    with transaction(conn):
        for fid, v in zip(ids, vecs, strict=True):
            scores = _person_scores(v, exemplars)
            for banned in cons.get(fid, ()):
                scores.pop(banned, None)
            if not scores:
                continue
            ranked = sorted(scores.items(), key=lambda kv: -kv[1])
            best_pid, best = ranked[0]
            second = ranked[1][1] if len(ranked) > 1 else -1.0
            if best >= th.auto_assign and best - second >= th.margin:
                conn.execute(
                    "INSERT INTO person_faces(face_id, person_id, source, confidence, assigned_at) "
                    "VALUES (?,?, 'cluster', ?, ?)",
                    (fid, best_pid, best, t),
                )
                conn.execute("DELETE FROM face_suggestions WHERE face_id=?", (fid,))
                res.assigned += 1
            elif best >= th.suggest:
                conn.execute(
                    "INSERT OR REPLACE INTO face_suggestions(face_id, person_id, score, created_at) VALUES (?,?,?,?)",
                    (fid, best_pid, best, t),
                )
                res.suggested += 1
    return res


def cluster_new_people(conn: sqlite3.Connection, model_id: str) -> GroupingResult:
    """Group faces that match nobody into new unnamed people (average-linkage, cosine)."""
    th = THRESHOLDS[model_id]
    res = GroupingResult()
    ids = _unassigned(conn, model_id)
    # faces that already have a suggestion wait for the user instead of founding a new person
    suggested = {r[0] for r in conn.execute("SELECT face_id FROM face_suggestions")}
    ids = [i for i in ids if i not in suggested][:MAX_CLUSTER_BATCH]
    if len(ids) < MIN_NEW_CLUSTER:
        return res
    vecs = _vecs(conn, ids)
    labels = AgglomerativeClustering(
        n_clusters=None,  # type: ignore[arg-type]
        metric="cosine",
        linkage="average",
        distance_threshold=1 - th.cluster,
    ).fit_predict(vecs)
    t = now_ms()
    with transaction(conn):
        for lab in np.unique(labels):
            members = np.where(labels == lab)[0]
            if len(members) < MIN_NEW_CLUSTER:
                continue
            cur = conn.execute("INSERT INTO people(created_at, updated_at) VALUES (?, ?)", (t, t))
            pid = int(cur.lastrowid or 0)
            centroid = vecs[members].mean(axis=0)
            centroid /= max(float(np.linalg.norm(centroid)), 1e-12)
            conn.executemany(
                "INSERT INTO person_faces(face_id, person_id, source, confidence, assigned_at) "
                "VALUES (?,?, 'cluster', ?, ?)",
                [(ids[i], pid, float(vecs[i] @ centroid), t) for i in members],
            )
            res.new_people += 1
            res.assigned += len(members)
    return res


def similar_people(
    conn: sqlite3.Connection, model_id: str, person_id: int, limit: int = 8
) -> list[tuple[int, float]]:
    """Other people ranked by face similarity — merge candidates ("same person?")."""
    ex = person_exemplars(conn, model_id)
    mine = ex.pop(person_id, None)
    if mine is None or not ex:
        return []
    scores = []
    for pid, other in ex.items():
        sims = (mine @ other.T).reshape(-1)
        k = min(TOP_K * 3, len(sims))
        scores.append((pid, float(np.sort(sims)[-k:].mean())))
    scores.sort(key=lambda x: -x[1])
    return scores[:limit]


def refresh_covers(conn: sqlite3.Connection) -> None:
    """Cover = best-quality face unless the user picked one."""
    conn.execute(
        """UPDATE people SET cover_face_id = (
             SELECT f.id FROM person_faces pf JOIN faces f ON f.id = pf.face_id
             WHERE pf.person_id = people.id AND f.status IN ('auto','confirmed')
             ORDER BY (pf.source='user') DESC, f.quality DESC LIMIT 1)
           WHERE cover_by_user = 0 OR cover_face_id IS NULL
              OR cover_face_id NOT IN (SELECT face_id FROM person_faces WHERE person_id = people.id)"""
    )


def drop_empty_people(conn: sqlite3.Connection) -> int:
    """Unnamed people with no faces left disappear; named people are kept."""
    cur = conn.execute(
        "DELETE FROM people WHERE name IS NULL AND is_me = 0 "
        "AND NOT EXISTS (SELECT 1 FROM person_faces pf WHERE pf.person_id = people.id)"
    )
    return cur.rowcount


def run_grouping(conn: sqlite3.Connection, model_id: str, *, reset: bool = False) -> GroupingResult:
    """Full grouping pass. `reset` drops automatic groupings of *unnamed* people first;
    user assignments and named people are always kept as anchors."""
    t = now_ms()
    cur = conn.execute(
        "INSERT INTO cluster_runs(kind, model_id, started_at) VALUES (?,?,?)",
        ("reset" if reset else "cluster", model_id, t),
    )
    run_id = int(cur.lastrowid or 0)
    if reset:
        with transaction(conn):
            conn.execute(
                "DELETE FROM person_faces WHERE source='cluster' AND person_id IN "
                "(SELECT id FROM people WHERE name IS NULL AND is_me = 0)"
            )
            conn.execute("DELETE FROM face_suggestions")
            drop_empty_people(conn)
    total = GroupingResult()
    for step in (assign_to_people, cluster_new_people):
        r = step(conn, model_id)
        total.assigned += r.assigned
        total.suggested += r.suggested
        total.new_people += r.new_people
    with transaction(conn):
        refresh_covers(conn)
        drop_empty_people(conn)
        conn.execute(
            "UPDATE cluster_runs SET assigned=?, new_people=?, finished_at=? WHERE id=?",
            (total.assigned, total.new_people, now_ms(), run_id),
        )
    log.info("grouping %s: %s", model_id, total)
    return total
