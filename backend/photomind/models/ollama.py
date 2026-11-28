"""Minimal client for a local Ollama server (vision-language model + text tasks).

Only loopback URLs are accepted, so photos can never be sent to a remote host by a
misconfiguration. Pulling a model is a user-initiated network action.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from typing import Any
from urllib.parse import urlparse

DEFAULT_URL = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen3.5:9b"
_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


class OllamaError(Exception):
    pass


def check_local(url: str) -> str:
    host = urlparse(url).hostname
    if host not in _LOCAL_HOSTS:
        raise OllamaError(f"only a local Ollama server is allowed (got {host!r})")
    return url.rstrip("/")


class Ollama:
    def __init__(self, url: str = DEFAULT_URL, timeout: float = 180.0) -> None:
        self.url = check_local(url)
        self.timeout = timeout

    def _req(self, path: str, body: dict[str, Any] | None = None, timeout: float | None = None) -> Any:
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(
            self.url + path,
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST" if body is not None else "GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as r:
                return json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            raise OllamaError(f"ollama {path}: HTTP {e.code} {e.read()[:300]!r}") from e
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            raise OllamaError(f"ollama not reachable: {e}") from e

    def version(self) -> str | None:
        try:
            return str(self._req("/api/version", timeout=2)["version"])
        except OllamaError:
            return None

    def models(self) -> list[str]:
        return [m["name"] for m in self._req("/api/tags", timeout=5).get("models", [])]

    def has_model(self, model: str) -> bool:
        try:
            names = self.models()
        except OllamaError:
            return False
        return model in names or f"{model}:latest" in names

    def chat_json(
        self,
        model: str,
        system: str,
        user: str,
        schema: dict[str, Any],
        images_b64: list[str] | None = None,
        temperature: float = 0.1,
    ) -> dict[str, Any]:
        msg: dict[str, Any] = {"role": "user", "content": user}
        if images_b64:
            msg["images"] = images_b64
        out = self._req(
            "/api/chat",
            {
                "model": model,
                "messages": [{"role": "system", "content": system}, msg],
                "format": schema,
                "stream": False,
                "think": False,
                "keep_alive": "30m",  # loading a 9B model takes long on first use
                "options": {"temperature": temperature, "num_ctx": 4096},
            },
        )
        content = out.get("message", {}).get("content", "")
        try:
            return json.loads(content)
        except json.JSONDecodeError as e:
            raise OllamaError(f"model returned invalid JSON: {content[:200]!r}") from e

    def pull(self, model: str, on_progress: Callable[[int, int, str], None]) -> None:
        """Download a model into Ollama (user-initiated), streaming progress."""
        req = urllib.request.Request(
            self.url + "/api/pull",
            data=json.dumps({"model": model, "stream": True}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=3600) as r:
                for ev in _ndjson(r):
                    if "error" in ev:
                        raise OllamaError(str(ev["error"]))
                    on_progress(
                        int(ev.get("completed") or 0), int(ev.get("total") or 0), str(ev.get("status", ""))
                    )
        except urllib.error.URLError as e:
            raise OllamaError(f"ollama not reachable: {e}") from e


def _ndjson(resp: Any) -> Iterator[dict[str, Any]]:
    for line in resp:
        line = line.strip()
        if line:
            yield json.loads(line)
