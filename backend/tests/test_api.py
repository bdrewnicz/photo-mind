"""API + real scheduler (process pool) end-to-end."""

from __future__ import annotations

import time
from pathlib import Path

from fastapi.testclient import TestClient

from photomind.app import create_app
from photomind.core.paths import DataPaths

TOKEN = "test-token"
H = {"Authorization": f"Bearer {TOKEN}"}


def _wait_idle(client: TestClient, timeout: float = 60) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        j = client.get("/api/jobs", headers=H).json()
        active = sum(j["jobs"].get("ingest", {}).get(s, 0) for s in ("queued", "leased"))
        if j["scan"] is None and active == 0:
            stats = client.get("/api/stats", headers=H).json()
            if stats["files"] > 0:
                return stats
        time.sleep(0.2)
    raise AssertionError("pipeline did not become idle")


def test_end_to_end(tmp_path: Path, library: Path) -> None:
    app = create_app(DataPaths(tmp_path / "appdata"), TOKEN, workers=2)
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/roots").status_code == 401
        assert client.get("/api/roots?token=wrong").status_code == 401

        r = client.post("/api/roots", json={"path": str(library)}, headers=H)
        assert r.status_code == 200, r.text
        root_id = r.json()["id"]
        # overlapping root rejected
        assert client.post("/api/roots", json={"path": str(library / "2023")}, headers=H).status_code == 409

        stats = _wait_idle(client)
        assert stats["photos"] == 6
        assert stats["files_unreadable"] == 1

        # keyset paging over all photos
        seen: list[int] = []
        cursor = None
        while True:
            q = "/api/photos?limit=2" + (f"&cursor={cursor}" if cursor else "")
            page = client.get(q, headers=H).json()
            seen += [p["id"] for p in page["items"]]
            cursor = page["next_cursor"]
            if not cursor:
                break
        assert len(seen) == len(set(seen)) == 6

        pid = seen[0]
        d = client.get(f"/api/photos/{pid}", headers=H).json()
        assert d["files"] and d["stages"] == {"metadata": "done", "thumbs": "done"}
        thumb = client.get(f"/api/thumbs/{d['hash']}/256?token={TOKEN}")
        assert thumb.status_code == 200 and thumb.headers["content-type"] == "image/webp"
        orig = client.get(f"/api/photos/{pid}/original", headers=H)
        assert orig.status_code == 200 and len(orig.content) == d["files"][0]["size"]

        # pause/resume persists in jobs summary
        client.post("/api/jobs/ingest/pause", headers=H)
        assert client.get("/api/jobs", headers=H).json()["paused"] == ["ingest"]
        client.post("/api/jobs/ingest/resume", headers=H)
        assert client.get("/api/jobs", headers=H).json()["paused"] == []

        # removing a root removes index rows, never files
        assert client.delete(f"/api/roots/{root_id}", headers=H).status_code == 200
        assert client.get("/api/stats", headers=H).json()["photos"] == 0
        assert (library / "2023/IMG_0001.jpg").exists()


def test_openapi_generates() -> None:
    app = create_app(DataPaths(Path("/nonexistent")), None, start_scheduler=False)
    spec = app.openapi()
    assert "/api/photos" in spec["paths"]
