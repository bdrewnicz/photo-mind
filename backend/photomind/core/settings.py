"""Typed app settings stored in the `settings` table (JSON values)."""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Literal

from pydantic import BaseModel, Field

from photomind.models.ollama import DEFAULT_MODEL, DEFAULT_URL

Language = Literal["en", "pl"]
LANGUAGE_NAMES: dict[str, str] = {"en": "English", "pl": "Polish"}


class AppSettings(BaseModel):
    language: Language = "en"
    describe_enabled: bool = True
    vlm_url: str = DEFAULT_URL
    vlm_model: str = Field(default=DEFAULT_MODEL, max_length=200)
    ollama_autostart: bool = True  # start a local Ollama server when PhotoMind runs
    ollama_path: str | None = Field(default=None, max_length=500)  # custom binary location


_KEYS = set(AppSettings.model_fields)


def load(conn: sqlite3.Connection) -> AppSettings:
    raw: dict[str, Any] = {}
    for k, v in conn.execute("SELECT key, value FROM settings"):
        if k in _KEYS:
            try:
                raw[k] = json.loads(v)
            except json.JSONDecodeError:
                continue
    try:
        return AppSettings.model_validate(raw)
    except ValueError:
        return AppSettings()


def save(conn: sqlite3.Connection, s: AppSettings) -> None:
    conn.executemany(
        "INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        [(k, json.dumps(v)) for k, v in s.model_dump().items()],
    )
