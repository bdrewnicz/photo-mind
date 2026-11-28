"""`describe` + `localize` VLM stages.

describe: the 1024 px preview (downscaled to 768) -> structured English description
          (DescriptionV1) via a local VLM with a JSON schema.
localize: caption + tags translated into the UI language with a fast text-only call.
          Switching language only re-runs this, never the image analysis.
"""

from __future__ import annotations

import base64
import io
import json
import logging
import sqlite3
from typing import Any

from PIL import Image
from pydantic import BaseModel, Field, ValidationError

from photomind.core.paths import DataPaths
from photomind.core.settings import LANGUAGE_NAMES
from photomind.core.timeutil import now_ms
from photomind.db.connection import transaction
from photomind.jobs import queue
from photomind.models.ollama import Ollama, OllamaError

log = logging.getLogger(__name__)

NAME = "describe"
PROMPT_VERSION = "1"
INPUT_SIZE = 768


# ---------------------------------------------------------------- schema


class PersonDesc(BaseModel):
    position: str = Field("", description="e.g. left, centre, right, background")
    apparent_age_group: str = Field("unknown", description="child, teenager, adult, senior or unknown")
    clothing: list[str] = Field(default_factory=list, description="visible clothing with colours")
    accessories: list[str] = Field(default_factory=list)
    action: str = ""
    expression: str = Field("", description="e.g. smiling, neutral, laughing")


class ThingDesc(BaseModel):
    name: str
    color: str = ""
    attributes: list[str] = Field(default_factory=list)


class DescriptionV1(BaseModel):
    # Field order matters: the model fills fields in order, so details come first and the
    # caption last, summarising them.
    scene: str = Field("", description="short scene label, e.g. 'car interior', 'beach', 'restaurant'")
    environment: str = Field("unknown", description="exactly one of: indoor, outdoor, unknown")
    location_type: list[str] = Field(default_factory=list)
    time_of_day: str = Field("unknown", description="morning, day, sunset, evening, night or unknown")
    weather: str = Field("unknown")
    lighting: str = ""
    people_count: int = Field(0, ge=0, le=200)
    people: list[PersonDesc] = Field(default_factory=list, description="one entry per visible person")
    animals: list[ThingDesc] = Field(default_factory=list)
    objects: list[ThingDesc] = Field(default_factory=list)
    activities: list[str] = Field(default_factory=list)
    colors: list[str] = Field(default_factory=list, description="dominant colours")
    text_in_image: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list, description="5-12 short search keywords")
    caption: str = Field(
        "",
        description="2-3 natural sentences summarising the photo: who/what is visible, what they "
        "wear or do, and the setting",
    )


class Localized(BaseModel):
    caption: str
    tags: list[str]


def strict_schema(model: type[BaseModel]) -> dict[str, Any]:
    """JSON schema with every property required: with optional fields, VLMs tend to fill
    in only the caption. Defaults stay for validation of older / partial data."""

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("type") == "object" and "properties" in node:
                node["required"] = list(node["properties"])
                node["additionalProperties"] = False
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    schema = model.model_json_schema()
    walk(schema)
    return schema


DESCRIPTION_SCHEMA = strict_schema(DescriptionV1)
LOCALIZED_SCHEMA = strict_schema(Localized)


SYSTEM = (
    "You describe personal photos for a private, offline photo search index. "
    "Describe only what is clearly visible. Never identify people, never guess names, ethnicity, "
    "religion, health, sexual orientation or other sensitive traits. If unsure, use 'unknown' or "
    "leave a field empty. Write in English. The caption is 1-3 plain sentences."
)
USER = (
    "Describe this photo. Fill in every field of the JSON schema: list the people (count them), "
    "animals and notable objects with colours, the scene, setting and activities, and 5-12 short "
    "lowercase search tags (plain words, no underscores)."
)


def model_id(vlm_model: str) -> str:
    return f"ollama:{vlm_model}"


def stage_version(vlm_model: str) -> str:
    return f"{PROMPT_VERSION}:{model_id(vlm_model)}"


# ---------------------------------------------------------------- queueing


def enqueue_missing(conn: sqlite3.Connection, vlm_model: str) -> int:
    """Queue active photos (in folders with descriptions enabled) lacking a current description."""
    ver = stage_version(vlm_model)
    t = now_ms()
    cur = conn.execute(
        """INSERT INTO jobs(stage, photo_id, state, priority, attempts, created_at, updated_at)
           SELECT 'describe', p.id, 'queued', 200, 0, ?, ? FROM photos p
           WHERE p.status='active'
             AND EXISTS (SELECT 1 FROM files f JOIN library_roots r ON r.id=f.root_id
                         WHERE f.photo_id=p.id AND f.status='present' AND r.describe=1)
             AND NOT EXISTS (SELECT 1 FROM stage_status s WHERE s.photo_id=p.id AND s.stage='describe'
                             AND s.stage_version=? AND s.state='done')
           ON CONFLICT(stage, photo_id) WHERE photo_id IS NOT NULL DO UPDATE SET
             state='queued', attempts=0, error=NULL, updated_at=excluded.updated_at
             WHERE jobs.state NOT IN ('queued','leased')""",
        (t, t, ver),
    )
    return cur.rowcount


def enqueue_localize(conn: sqlite3.Connection, lang: str) -> int:
    """Queue translation of described photos that lack an up-to-date text in `lang`."""
    if lang == "en":
        return 0
    t = now_ms()
    cur = conn.execute(
        """INSERT INTO jobs(stage, photo_id, state, priority, attempts, created_at, updated_at)
           SELECT 'localize', d.photo_id, 'queued', 150, 0, ?, ? FROM descriptions d
           WHERE NOT EXISTS (SELECT 1 FROM description_i18n i WHERE i.photo_id=d.photo_id AND i.lang=?
                             AND i.source_at=d.created_at)
           ON CONFLICT(stage, photo_id) WHERE photo_id IS NOT NULL DO UPDATE SET
             state='queued', attempts=0, error=NULL, updated_at=excluded.updated_at
             WHERE jobs.state NOT IN ('queued','leased')""",
        (t, t, lang),
    )
    return cur.rowcount


# ---------------------------------------------------------------- work


def _sentence(text: str) -> str:
    t = " ".join(text.split())
    return t[:1].upper() + t[1:] if t else t


def _image_b64(paths: DataPaths, content_hash: bytes) -> str:
    with Image.open(paths.thumb_path(content_hash.hex(), 1024)) as im:
        img = im.convert("RGB")
    img.thumbnail((INPUT_SIZE, INPUT_SIZE), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode()


def describe_one(
    conn: sqlite3.Connection, paths: DataPaths, vlm: Ollama, vlm_model: str, job: queue.Job, lang: str
) -> bool:
    """Describe one photo; returns True on success. Failures are recorded on the job."""
    row = conn.execute("SELECT content_hash FROM photos WHERE id=?", (job.photo_id,)).fetchone()
    if row is None:
        with transaction(conn):
            queue.complete(conn, job.id)
        return False
    try:
        raw = vlm.chat_json(vlm_model, SYSTEM, USER, DESCRIPTION_SCHEMA, [_image_b64(paths, row[0])])
        try:
            desc = DescriptionV1.model_validate(raw)
        except ValidationError:  # one retry, slightly warmer, before giving up
            raw = vlm.chat_json(vlm_model, SYSTEM, USER, DESCRIPTION_SCHEMA, [_image_b64(paths, row[0])], 0.4)
            desc = DescriptionV1.model_validate(raw)
    except OllamaError as e:
        with transaction(conn):
            queue.fail(conn, job, f"describe: {e}", retryable="not reachable" in str(e))
        return False
    except (ValidationError, OSError) as e:
        with transaction(conn):
            queue.fail(conn, job, f"describe: {type(e).__name__}: {str(e)[:300]}", retryable=False)
        return False

    t = now_ms()
    with transaction(conn):
        conn.execute(
            """INSERT INTO descriptions(photo_id, model_id, prompt_version, data_json, caption, people_count, created_at)
               VALUES (?,?,?,?,?,?,?) ON CONFLICT(photo_id) DO UPDATE SET model_id=excluded.model_id,
               prompt_version=excluded.prompt_version, data_json=excluded.data_json, caption=excluded.caption,
               people_count=excluded.people_count, created_at=excluded.created_at""",
            (
                job.photo_id,
                model_id(vlm_model),
                PROMPT_VERSION,
                desc.model_dump_json(),
                _sentence(desc.caption),
                desc.people_count,
                t,
            ),
        )
        conn.execute(
            "INSERT OR REPLACE INTO stage_status(photo_id, stage, stage_version, state, updated_at) "
            "VALUES (?, 'describe', ?, 'done', ?)",
            (job.photo_id, stage_version(vlm_model), t),
        )
        queue.complete(conn, job.id)
        if lang != "en":
            queue.enqueue_photo_job(conn, "localize", int(job.photo_id or 0), priority=150)
    return True


def localize_one(conn: sqlite3.Connection, vlm: Ollama, vlm_model: str, job: queue.Job, lang: str) -> bool:
    row = conn.execute(
        "SELECT caption, data_json, created_at FROM descriptions WHERE photo_id=?", (job.photo_id,)
    ).fetchone()
    if row is None or lang == "en":
        with transaction(conn):
            queue.complete(conn, job.id)
        return False
    tags = json.loads(row[1]).get("tags", [])
    language = LANGUAGE_NAMES.get(lang, lang)
    system = (
        f"You translate photo descriptions from English into natural, fluent {language}. "
        "Keep the meaning exactly; do not add details. Translate every tag to a short "
        f"{language} keyword (plain words, no underscores). If the tag list is empty, return an empty "
        "list. Respond with JSON matching the schema."
    )
    user = json.dumps({"caption": row[0], "tags": tags}, ensure_ascii=False)
    try:
        out = Localized.model_validate(vlm.chat_json(vlm_model, system, user, LOCALIZED_SCHEMA))
    except OllamaError as e:
        with transaction(conn):
            queue.fail(conn, job, f"localize: {e}", retryable="not reachable" in str(e))
        return False
    except ValidationError as e:
        with transaction(conn):
            queue.fail(conn, job, f"localize: {str(e)[:300]}", retryable=False)
        return False
    with transaction(conn):
        conn.execute(
            """INSERT OR REPLACE INTO description_i18n(photo_id, lang, caption, tags_json, model_id, source_at, created_at)
               VALUES (?,?,?,?,?,?,?)""",
            (
                job.photo_id,
                lang,
                _sentence(out.caption),
                json.dumps(out.tags, ensure_ascii=False),
                model_id(vlm_model),
                row[2],
                now_ms(),
            ),
        )
        queue.complete(conn, job.id)
    return True
