"""Faces & people: grouping, user operations, invariants, export/import. No models needed."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

import numpy as np
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from photomind.core.paths import DataPaths
from photomind.core.timeutil import now_ms
from photomind.db.connection import connect, transaction
from photomind.db.migrate import migrate
from photomind.faces import people as ops
from photomind.faces.backends import DetectedFace, Thresholds
from photomind.faces.clustering import assign_to_people, run_grouping
from photomind.faces.export import export_people, import_people
from photomind.jobs import queue
from photomind.pipeline.stages import faces as faces_stage
from photomind.scanner.scan import scan_root
from tests.conftest import add_root, drain_ingest

MODEL = "yunet-sface"
DIM = 128


def identity_vectors(
    n_people: int, per_person: int, noise: float, seed: int = 0
) -> list[tuple[int, np.ndarray]]:
    """(true_identity, unit vector) — tight clusters around random orthogonal-ish centres."""
    rng = np.random.default_rng(seed)
    centres = rng.normal(size=(n_people, DIM))
    out = []
    for pid in range(n_people):
        for _ in range(per_person):
            v = centres[pid] / np.linalg.norm(centres[pid]) + rng.normal(scale=noise, size=DIM)
            out.append((pid, (v / np.linalg.norm(v)).astype(np.float32)))
    return out


def insert_faces(conn: sqlite3.Connection, vecs: list[np.ndarray], quality: float = 0.9) -> list[int]:
    """One photo per face; returns face ids."""
    t = now_ms()
    ids = []
    with transaction(conn):
        for i, v in enumerate(vecs):
            h = os.urandom(32)
            pid = conn.execute(
                "INSERT INTO photos(content_hash, mime, sort_ts, added_at, updated_at) VALUES (?, 'image/jpeg', ?, ?, ?)",
                (h, t + i, t, t),
            ).lastrowid
            fid = conn.execute(
                "INSERT INTO faces(photo_id, model_id, bbox_x, bbox_y, bbox_w, bbox_h, det_score, quality, face_px, "
                "clusterable, created_at) VALUES (?,?, 0.4,0.3,0.2,0.25, 0.9, ?, 120, 1, ?)",
                (pid, MODEL, quality, t),
            ).lastrowid
            conn.execute(
                "INSERT INTO face_embeddings(face_id, vec) VALUES (?, ?)", (fid, v.astype("<f4").tobytes())
            )
            ids.append(int(fid or 0))
    return ids


def person_of(conn: sqlite3.Connection, face_id: int) -> int | None:
    r = conn.execute("SELECT person_id FROM person_faces WHERE face_id=?", (face_id,)).fetchone()
    return None if r is None else int(r[0])


def groups(conn: sqlite3.Connection, face_ids: list[int]) -> dict[int | None, list[int]]:
    out: dict[int | None, list[int]] = {}
    for f in face_ids:
        out.setdefault(person_of(conn, f), []).append(f)
    return out


# ---------------------------------------------------------------- grouping quality


def test_grouping_separates_identities(conn: sqlite3.Connection) -> None:
    data = identity_vectors(n_people=5, per_person=12, noise=0.05)
    ids = insert_faces(conn, [v for _, v in data])
    truth = {fid: t for fid, (t, _) in zip(ids, data, strict=True)}
    res = run_grouping(conn, MODEL)
    assert res.new_people == 5
    # no false merges: every group contains a single true identity
    for pid, members in groups(conn, ids).items():
        assert pid is not None
        assert len({truth[m] for m in members}) == 1


def test_new_faces_join_existing_people_incrementally(conn: sqlite3.Connection) -> None:
    data = identity_vectors(n_people=2, per_person=10, noise=0.05, seed=3)
    first = insert_faces(conn, [v for _, v in data[:5]] + [v for _, v in data[10:15]])
    run_grouping(conn, MODEL)
    later = insert_faces(conn, [data[7][1], data[17][1]])
    r = assign_to_people(conn, MODEL, later)
    assert r.assigned == 2
    assert person_of(conn, later[0]) == person_of(conn, first[0])
    assert person_of(conn, later[1]) == person_of(conn, first[5])


def test_low_quality_faces_never_grouped(conn: sqlite3.Connection) -> None:
    data = identity_vectors(1, 6, 0.03)
    ids = insert_faces(conn, [v for _, v in data])
    conn.execute("UPDATE faces SET clusterable=0 WHERE id=?", (ids[0],))
    run_grouping(conn, MODEL)
    assert person_of(conn, ids[0]) is None
    assert person_of(conn, ids[1]) is not None


def test_ambiguous_face_becomes_suggestion(conn: sqlite3.Connection) -> None:
    data = identity_vectors(1, 6, 0.03, seed=5)
    ids = insert_faces(conn, [v for _, v in data])
    run_grouping(conn, MODEL)
    pid = person_of(conn, ids[0])
    # a face moderately similar to the person: between suggest (0.36) and auto (0.50)
    centre = np.mean([v for _, v in data], axis=0)
    centre /= np.linalg.norm(centre)
    rng = np.random.default_rng(9)
    other = rng.normal(size=DIM)
    other -= other @ centre * centre
    other /= np.linalg.norm(other)
    v = (0.43 * centre + np.sqrt(1 - 0.43**2) * other).astype(np.float32)
    (fid,) = insert_faces(conn, [v])
    r = assign_to_people(conn, MODEL, [fid])
    assert r.assigned == 0 and r.suggested == 1
    assert conn.execute("SELECT person_id FROM face_suggestions WHERE face_id=?", (fid,)).fetchone()[0] == pid
    ops.accept_suggestion(conn, fid)
    assert person_of(conn, fid) == pid


# ---------------------------------------------------------------- user operations


def test_name_merge_split_assign(conn: sqlite3.Connection) -> None:
    data = identity_vectors(2, 6, 0.05, seed=11)
    ids = insert_faces(conn, [v for _, v in data])
    run_grouping(conn, MODEL)
    a, b = person_of(conn, ids[0]), person_of(conn, ids[6])
    assert a and b and a != b

    ops.update_person(conn, a, name="Anna", is_me=True)
    ops.merge(conn, a, [b])  # user decides they are the same person
    assert {person_of(conn, f) for f in ids} == {a}
    assert conn.execute("SELECT COUNT(*) FROM people").fetchone()[0] == 1

    new_id = ops.split(conn, a, ids[6:], name="Tomek")
    assert {person_of(conn, f) for f in ids[6:]} == {new_id}
    # split faces are cannot-linked to the old person
    assert conn.execute("SELECT COUNT(*) FROM face_constraints WHERE person_id=?", (a,)).fetchone()[0] == 6

    ops.unassign_face(conn, ids[0])
    assert person_of(conn, ids[0]) is None
    run_grouping(conn, MODEL, reset=True)
    assert person_of(conn, ids[0]) != a  # never re-added to the person it was removed from

    ops.assign_face(conn, ids[0], a)  # user changes their mind: constraint lifted
    assert person_of(conn, ids[0]) == a

    ops.set_face_status(conn, ids[1], "not_face")
    assert person_of(conn, ids[1]) is None
    run_grouping(conn, MODEL, reset=True)
    assert person_of(conn, ids[1]) is None


def test_only_one_me(conn: sqlite3.Connection) -> None:
    a, b = ops.create_person(conn, "A"), ops.create_person(conn, "B")
    ops.update_person(conn, a, is_me=True)
    ops.update_person(conn, b, is_me=True)
    assert [r[0] for r in conn.execute("SELECT id FROM people WHERE is_me=1")] == [b]


@settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(
    actions=st.lists(
        st.tuples(st.sampled_from(["assign", "unassign", "not_face", "split", "merge"]), st.integers(0, 15)),
        min_size=1,
        max_size=12,
    ),
    reset=st.booleans(),
)
def test_grouping_never_overrides_user_decisions(
    tmp_path_factory: pytest.TempPathFactory, actions, reset
) -> None:  # type: ignore[no-untyped-def]
    paths = DataPaths(tmp_path_factory.mktemp("prop"))
    paths.ensure()
    conn = connect(paths.db)
    migrate(conn)
    data = identity_vectors(3, 6, 0.06, seed=2)
    ids = insert_faces(conn, [v for _, v in data])
    run_grouping(conn, MODEL)
    extra = ops.create_person(conn, "Manual")
    for kind, i in actions:
        f = ids[i % len(ids)]
        try:
            if kind == "assign":
                ops.assign_face(conn, f, extra)
            elif kind == "unassign":
                ops.unassign_face(conn, f)
            elif kind == "not_face":
                ops.set_face_status(conn, f, "not_face")
            elif kind == "split" and (p := person_of(conn, f)) is not None:
                ops.split(conn, p, [f])
            elif kind == "merge":
                people = [r[0] for r in conn.execute("SELECT id FROM people ORDER BY id LIMIT 2")]
                if len(people) == 2:
                    ops.merge(conn, people[0], [people[1]])
                    if extra == people[1]:
                        extra = people[0]
        except ops.PeopleError:
            pass
    user = dict(conn.execute("SELECT face_id, person_id FROM person_faces WHERE source='user'").fetchall())
    banned = conn.execute("SELECT face_id, person_id FROM face_constraints").fetchall()
    not_faces = {r[0] for r in conn.execute("SELECT id FROM faces WHERE status IN ('not_face','ignored')")}

    run_grouping(conn, MODEL, reset=reset)

    after = dict(conn.execute("SELECT face_id, person_id FROM person_faces").fetchall())
    for fid, pid in user.items():
        assert after.get(fid) == pid, "user assignment changed by automatic grouping"
    for fid, pid in banned:
        assert after.get(fid) != pid, "cannot-link violated"
    assert not (not_faces & after.keys()), "not-a-face grouped"
    conn.close()


# ---------------------------------------------------------------- export / import


def test_export_import_roundtrip(tmp_path: Path, conn: sqlite3.Connection) -> None:
    data = identity_vectors(2, 5, 0.05, seed=21)
    ids = insert_faces(conn, [v for _, v in data])
    run_grouping(conn, MODEL)
    a = person_of(conn, ids[0])
    assert a is not None
    ops.update_person(conn, a, name="Ola", is_me=True)
    ops.assign_face(conn, ids[1], a)
    ops.unassign_face(conn, ids[2])
    ops.set_face_status(conn, ids[9], "not_face")
    dump = export_people(conn)

    # simulate a full re-index: same photos and faces, no people
    with transaction(conn):
        conn.execute("DELETE FROM people")
        conn.execute("DELETE FROM face_constraints")
        conn.execute("UPDATE faces SET status='auto'")
    stats = import_people(conn, dump)
    assert stats["assignments"] == 1 and stats["unmatched"] == 0
    ola = conn.execute("SELECT id, is_me FROM people WHERE name='Ola'").fetchone()
    assert ola[1] == 1 and person_of(conn, ids[1]) == ola[0]
    assert conn.execute(
        "SELECT 1 FROM face_constraints WHERE face_id=? AND person_id=?", (ids[2], ola[0])
    ).fetchone()
    assert conn.execute("SELECT status FROM faces WHERE id=?", (ids[9],)).fetchone()[0] == "not_face"


# ---------------------------------------------------------------- stage + carry-over


class FakeFaceBackend:
    """One face per image; identity = dominant colour channel."""

    model_id = MODEL
    dim = DIM
    thresholds = Thresholds(auto_assign=0.5, suggest=0.36, cluster=0.45)

    def __init__(self) -> None:
        self.centres = np.random.default_rng(1).normal(size=(3, DIM))

    def analyze(self, img: np.ndarray) -> list[DetectedFace]:
        h, w = img.shape[:2]
        c = int(np.argmax(img.reshape(-1, 3).mean(axis=0)))
        v = self.centres[c] / np.linalg.norm(self.centres[c])
        lm = np.array(
            [
                [0.4 * w, 0.4 * h],
                [0.6 * w, 0.4 * h],
                [0.5 * w, 0.5 * h],
                [0.42 * w, 0.6 * h],
                [0.58 * w, 0.6 * h],
            ]
        )
        return [
            DetectedFace(
                bbox=(0.3 * w, 0.25 * h, 0.4 * w, 0.5 * h),
                landmarks=lm,
                det_score=0.95,
                embedding=v.astype(np.float32),
                face_px=0.4 * w,
                quality=0.9,
                aligned=np.zeros((112, 112, 3), np.uint8),
            )
        ]


def _run_faces(conn: sqlite3.Connection, paths: DataPaths, backend: FakeFaceBackend) -> list[int]:
    new: list[int] = []
    while True:
        with transaction(conn):
            jobs = queue.claim(conn, "faces", 8, "t")
        if not jobs:
            return new
        new += faces_stage.run_batch(conn, paths, backend, jobs)  # type: ignore[arg-type]


def test_faces_stage_and_reanalysis_keeps_user_choices(
    conn: sqlite3.Connection, paths: DataPaths, library: Path
) -> None:
    scan_root(conn, add_root(conn, library))
    drain_ingest(conn, paths)
    backend = FakeFaceBackend()
    new = _run_faces(conn, paths, backend)
    assert len(new) == 6  # one face per photo
    assert all(paths.face_crop_path(f).is_file() for f in new)
    assert conn.execute("SELECT SUM(face_count) FROM photos").fetchone()[0] == 6
    run_grouping(conn, MODEL)

    red_face = conn.execute(
        "SELECT f.id FROM faces f JOIN files fl ON fl.photo_id=f.photo_id WHERE fl.rel_path='2023/IMG_0001.jpg'"
    ).fetchone()[0]
    me = ops.create_person(conn, "Me")
    ops.assign_face(conn, red_face, me)

    # re-analysis (e.g. switching backend): faces are replaced, the user's assignment survives
    assert faces_stage.enqueue_missing(conn, MODEL) == 0
    conn.execute("UPDATE stage_status SET stage_version='0:old' WHERE stage='faces'")
    assert faces_stage.enqueue_missing(conn, MODEL) == 6
    _run_faces(conn, paths, backend)
    new_red = conn.execute(
        "SELECT f.id FROM faces f JOIN files fl ON fl.photo_id=f.photo_id WHERE fl.rel_path='2023/IMG_0001.jpg'"
    ).fetchone()[0]
    assert new_red != red_face
    assert person_of(conn, new_red) == me
    assert conn.execute("SELECT status FROM faces WHERE id=?", (new_red,)).fetchone()[0] == "confirmed"


def test_people_api_and_person_filters(paths: DataPaths) -> None:
    from fastapi.testclient import TestClient

    from photomind.app import create_app

    app = create_app(paths, None, start_scheduler=False)
    with TestClient(app) as c:
        conn = connect(paths.db)
        data = identity_vectors(2, 4, 0.05, seed=31)
        ids = insert_faces(conn, [v for _, v in data])
        # photo with both people together
        with transaction(conn):
            both_photo = conn.execute("SELECT photo_id FROM faces WHERE id=?", (ids[0],)).fetchone()[0]
            conn.execute("UPDATE faces SET photo_id=? WHERE id=?", (both_photo, ids[4]))
        run_grouping(conn, MODEL)
        a, b = person_of(conn, ids[0]), person_of(conn, ids[4])
        conn.close()

        people = c.get("/api/people").json()
        assert len(people) == 2 and all(p["face_count"] == 4 for p in people)
        assert c.patch(f"/api/people/{a}", json={"name": "John"}).json()["name"] == "John"
        assert c.patch(f"/api/people/{b}", json={"name": "Sarah"}).status_code == 200

        def photos(q: str) -> set[int]:
            return {p["id"] for p in c.get("/api/photos?" + q).json()["items"]}

        assert len(photos(f"person={a}")) == 4
        assert photos(f"person={a}&person={b}") == {both_photo}  # together
        assert len(photos(f"person={a}&person={b}&person_mode=any")) == 7

        # filter-only search works without the search model
        r = c.post("/api/search", json={"q": "", "person_ids": [a, b]}).json()
        assert [h["id"] for h in r["items"]] == [both_photo]
        assert c.post("/api/search", json={"q": ""}).status_code == 422

        faces = c.get(f"/api/photos/{both_photo}/faces").json()
        assert {f["person_name"] for f in faces} == {"John", "Sarah"}
        assert c.post(f"/api/faces/{ids[0]}/assign", json={"new_person_name": "Johnny"}).status_code == 200
        assert c.post("/api/people/merge", json={"target_id": a, "source_ids": [999]}).status_code == 404
        sim = c.get(f"/api/people/{b}/similar").json()
        assert a in [p["id"] for p in sim] and b not in [p["id"] for p in sim]
        assert [p["similarity"] for p in sim] == sorted((p["similarity"] for p in sim), reverse=True)
        exported = c.get("/api/people-export").json()
        assert exported["format"] == "photomind.people/v1"
