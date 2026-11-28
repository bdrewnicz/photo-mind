"""Offline reverse geocoding (GeoNames cities via reverse_geocoder). Loaded lazily."""

from __future__ import annotations

import sqlite3
import threading
from typing import Any

_lock = threading.Lock()
_loaded = False


def _search(coords: list[tuple[float, float]]) -> list[dict[str, Any]]:
    global _loaded
    import reverse_geocoder as rg

    with _lock:
        res = rg.search(coords, mode=1, verbose=False)
        _loaded = True
    return list(res)


def place_id_for(conn: sqlite3.Connection, lat: float | None, lon: float | None) -> int | None:
    """Look up (or create) a `places` row for coordinates. Must be called inside a transaction."""
    if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    try:
        r = _search([(lat, lon)])[0]
    except Exception:
        return None
    key = (r.get("cc"), r.get("admin1"), r.get("name"))
    row = conn.execute(
        "SELECT id FROM places WHERE country_code IS ? AND admin1 IS ? AND city IS ?", key
    ).fetchone()
    if row:
        return int(row[0])
    cur = conn.execute(
        "INSERT INTO places(country_code, admin1, admin2, city, lat, lon) VALUES (?,?,?,?,?,?)",
        (*key[:2], r.get("admin2"), key[2], float(r["lat"]), float(r["lon"])),
    )
    return int(cur.lastrowid or 0)
