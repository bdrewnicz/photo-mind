"""SQL fragments shared by the library listing and search."""

from __future__ import annotations

from typing import Literal

PersonMode = Literal["all", "any"]


def people_clause(person_ids: list[int], mode: PersonMode) -> tuple[str, list[object]]:
    """Photos containing all (or any) of the given people. `p` aliases `photos`."""
    ids = list(dict.fromkeys(person_ids))
    need = len(ids) if mode == "all" else 1
    sql = (
        "p.id IN (SELECT photo_id FROM photo_people WHERE person_id IN ("
        + ",".join("?" * len(ids))
        + ") GROUP BY photo_id HAVING COUNT(DISTINCT person_id) >= ?)"
    )
    return sql, [*ids, need]
