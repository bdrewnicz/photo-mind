"""Descriptions + localisation with a fake Ollama (no server or model needed)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from photomind.core import settings as app_settings
from photomind.core.paths import DataPaths
from photomind.db.connection import transaction
from photomind.jobs import queue
from photomind.models.ollama import Ollama, OllamaError, check_local
from photomind.pipeline.stages import describe
from photomind.scanner.scan import scan_root
from tests.conftest import add_root, drain_ingest

MODEL = "qwen3.5:9b"


class FakeVLM(Ollama):
    def __init__(self, bad_json_times: int = 0) -> None:
        super().__init__()
        self.calls: list[dict[str, Any]] = []
        self.bad = bad_json_times

    def chat_json(self, model, system, user, schema, images_b64=None, temperature=0.1):  # type: ignore[no-untyped-def,override]
        self.calls.append({"images": bool(images_b64), "schema": schema})
        if images_b64:
            if self.bad > 0:
                self.bad -= 1
                return {"caption": 123, "people_count": "many"}  # fails validation
            return {
                "scene": "car interior",
                "environment": "indoor",
                "location_type": ["car"],
                "time_of_day": "day",
                "weather": "unknown",
                "lighting": "natural",
                "people_count": 2,
                "people": [],
                "animals": [{"name": "dog", "color": "golden", "attributes": []}],
                "objects": [],
                "activities": ["selfie"],
                "colors": ["gray"],
                "text_in_image": [],
                "tags": ["car", "dog", "selfie"],
                "caption": "two people and a dog in a car.",
            }
        src = json.loads(user)
        return {"caption": "Dwie osoby i pies w samochodzie.", "tags": [f"pl:{t}" for t in src["tags"]]}


def _setup(conn: sqlite3.Connection, paths: DataPaths, library: Path) -> None:
    scan_root(conn, add_root(conn, library))
    drain_ingest(conn, paths)


def _run(conn: sqlite3.Connection, paths: DataPaths, vlm: FakeVLM, lang: str) -> None:
    while True:
        with transaction(conn):
            jobs = queue.claim(conn, "localize", 10, "t") or queue.claim(conn, "describe", 10, "t")
        if not jobs:
            return
        for j in jobs:
            if j.stage == "describe":
                describe.describe_one(conn, paths, vlm, MODEL, j, lang)
            else:
                describe.localize_one(conn, vlm, MODEL, j, lang)


def test_describe_and_localize(conn: sqlite3.Connection, paths: DataPaths, library: Path) -> None:
    _setup(conn, paths, library)
    assert describe.enqueue_missing(conn, MODEL) == 6
    vlm = FakeVLM()
    _run(conn, paths, vlm, "pl")
    assert conn.execute("SELECT COUNT(*) FROM descriptions").fetchone()[0] == 6
    cap = conn.execute("SELECT caption FROM descriptions LIMIT 1").fetchone()[0]
    assert cap == "Two people and a dog in a car."  # sentence-cased
    # every schema property is required (VLMs otherwise only fill the caption)
    schema = vlm.calls[0]["schema"]
    assert set(schema["required"]) == set(schema["properties"])
    assert list(schema["properties"])[-1] == "caption"  # caption written last
    rows = conn.execute("SELECT lang, caption, tags_json FROM description_i18n").fetchall()
    assert (
        len(rows) == 6 and rows[0][0] == "pl" and json.loads(rows[0][2]) == ["pl:car", "pl:dog", "pl:selfie"]
    )
    # up to date: nothing queued again
    assert describe.enqueue_missing(conn, MODEL) == 0
    assert describe.enqueue_localize(conn, "pl") == 0
    assert describe.enqueue_localize(conn, "en") == 0


def test_invalid_output_is_retried_then_recorded(
    conn: sqlite3.Connection, paths: DataPaths, library: Path
) -> None:
    _setup(conn, paths, library)
    describe.enqueue_missing(conn, MODEL)
    with transaction(conn):
        (job,) = queue.claim(conn, "describe", 1, "t")
    assert describe.describe_one(conn, paths, FakeVLM(bad_json_times=1), MODEL, job, "en")  # retry succeeds
    with transaction(conn):
        (job2,) = queue.claim(conn, "describe", 1, "t")
    assert not describe.describe_one(conn, paths, FakeVLM(bad_json_times=2), MODEL, job2, "en")
    assert conn.execute("SELECT state FROM jobs WHERE id=?", (job2.id,)).fetchone()[0] == "failed"


def test_folders_with_descriptions_off_are_skipped(
    conn: sqlite3.Connection, paths: DataPaths, library: Path
) -> None:
    _setup(conn, paths, library)
    conn.execute("UPDATE library_roots SET describe=0")
    assert describe.enqueue_missing(conn, MODEL) == 0


def test_only_local_ollama_allowed() -> None:
    assert check_local("http://127.0.0.1:11434/") == "http://127.0.0.1:11434"
    assert check_local("http://localhost:11434") == "http://localhost:11434"
    with pytest.raises(OllamaError):
        check_local("https://example.com:11434")


def test_api_language_switch_and_photo_description(paths: DataPaths, library: Path) -> None:
    from fastapi.testclient import TestClient

    from photomind.app import create_app
    from photomind.db.connection import connect

    app = create_app(paths, None, start_scheduler=False)
    with TestClient(app) as c:
        conn = connect(paths.db)
        _setup(conn, paths, library)
        describe.enqueue_missing(conn, MODEL)
        _run(conn, paths, FakeVLM(), "en")
        pid = conn.execute("SELECT photo_id FROM descriptions LIMIT 1").fetchone()[0]

        d = c.get(f"/api/photos/{pid}").json()
        assert d["description_state"] == "done"
        assert d["description"]["lang"] == "en" and d["description"]["caption"].startswith("Two people")

        r = c.patch("/api/settings", json={"language": "pl"})
        assert r.status_code == 200 and r.json()["settings"]["language"] == "pl"
        d = c.get(f"/api/photos/{pid}").json()["description"]
        assert d["translation_pending"] is True and d["lang"] == "en"  # English shown until translated

        assert conn.execute("SELECT COUNT(*) FROM jobs WHERE stage='localize'").fetchone()[0] == 6
        _run(conn, paths, FakeVLM(), "pl")
        d = c.get(f"/api/photos/{pid}").json()["description"]
        assert d["lang"] == "pl" and d["caption"].startswith("Dwie osoby") and not d["translation_pending"]

        assert c.patch("/api/settings", json={"vlm_url": "http://example.com:11434"}).status_code == 400
        assert app_settings.load(conn).vlm_url.startswith("http://127.0.0.1")
        conn.close()


def test_viewed_photo_jumps_queue_and_newest_first(paths: DataPaths, library: Path) -> None:
    from fastapi.testclient import TestClient

    from photomind.app import create_app
    from photomind.db.connection import connect

    app = create_app(paths, None, start_scheduler=False)
    with TestClient(app) as c:
        conn = connect(paths.db)
        _setup(conn, paths, library)
        describe.enqueue_missing(conn, MODEL)
        newest = conn.execute("SELECT id FROM photos ORDER BY sort_ts DESC, id DESC LIMIT 1").fetchone()[0]
        oldest = conn.execute("SELECT id FROM photos ORDER BY sort_ts ASC, id ASC LIMIT 1").fetchone()[0]
        with transaction(conn):
            (j,) = queue.claim(conn, "describe", 1, "t")
            queue.release(conn, [j.id])
        assert j.photo_id == newest  # newest photos are described first
        assert c.get(f"/api/photos/{oldest}").json()["description_state"] == "queued"
        with transaction(conn):
            (j,) = queue.claim(conn, "describe", 1, "t")
        assert j.photo_id == oldest  # the photo being viewed jumps the queue
        conn.close()


def test_turning_descriptions_off_cancels_queued_work(paths: DataPaths, library: Path) -> None:
    from fastapi.testclient import TestClient

    from photomind.app import create_app
    from photomind.db.connection import connect

    app = create_app(paths, None, start_scheduler=False)
    with TestClient(app) as c:
        conn = connect(paths.db)
        _setup(conn, paths, library)
        describe.enqueue_missing(conn, MODEL)
        assert c.patch("/api/settings", json={"describe_enabled": False}).json()["to_describe"] == 0
        assert describe.enqueue_missing(conn, MODEL) == 6  # re-enabling re-queues everything
        conn.close()
