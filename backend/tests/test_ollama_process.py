"""Automatic Ollama start/stop with a fake `ollama` binary (a tiny HTTP server)."""

from __future__ import annotations

import socket
import sys
import time
from pathlib import Path

import pytest

from photomind.models import ollama_process
from photomind.models.ollama import Ollama
from photomind.models.ollama_process import OllamaSupervisor, find_binary

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="fake binary is a POSIX script")

FAKE = """#!{python}
import json, os, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
assert sys.argv[1:] == ["serve"], sys.argv
assert os.environ["OLLAMA_NO_CLOUD"] == "1"
host, port = os.environ["OLLAMA_HOST"].split(":")
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({{"version": "fake-1"}} if self.path == "/api/version" else {{"models": []}}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
        self.wfile.write(body)
    def log_message(self, *a): pass
HTTPServer((host, int(port)), H).serve_forever()
"""


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture
def fake_bin(tmp_path: Path) -> Path:
    p = tmp_path / "bin" / "ollama"
    p.parent.mkdir()
    p.write_text(FAKE.format(python=sys.executable))
    p.chmod(0o755)
    return p


def test_find_binary_order(tmp_path: Path, fake_bin: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", "/nonexistent")
    monkeypatch.delenv("PHOTOMIND_OLLAMA_BIN", raising=False)
    monkeypatch.setattr(ollama_process, "candidate_paths", lambda: [tmp_path / "nope", fake_bin])
    assert find_binary() == fake_bin  # standard install location
    other = tmp_path / "custom-ollama"
    other.write_text("x")
    monkeypatch.setenv("PHOTOMIND_OLLAMA_BIN", str(other))
    assert find_binary() == other  # env beats install locations
    assert find_binary(str(fake_bin)) == fake_bin  # settings beat env
    monkeypatch.setattr(ollama_process, "candidate_paths", lambda: [])
    monkeypatch.delenv("PHOTOMIND_OLLAMA_BIN")
    assert find_binary() is None


def test_starts_and_stops_owned_server(tmp_path: Path, fake_bin: Path) -> None:
    url = f"http://127.0.0.1:{_free_port()}"
    sup = OllamaSupervisor(tmp_path / "logs")
    assert sup.ensure_running(url, str(fake_bin)) == "started"
    assert sup.owned and Ollama(url).version() == "fake-1"
    assert sup.ensure_running(url, str(fake_bin)) == "started"  # idempotent, no second process
    sup.stop()
    time.sleep(0.3)
    assert not sup.owned and Ollama(url).version() is None


def test_uses_external_server_and_never_stops_it(tmp_path: Path, fake_bin: Path) -> None:
    import subprocess

    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    external = subprocess.Popen(
        [str(fake_bin), "serve"], env={"OLLAMA_HOST": f"127.0.0.1:{port}", "OLLAMA_NO_CLOUD": "1"}
    )
    try:
        for _ in range(100):
            if Ollama(url).version():
                break
            time.sleep(0.05)
        sup = OllamaSupervisor(tmp_path / "logs")
        assert sup.ensure_running(url, str(fake_bin)) == "external"
        assert not sup.owned
        sup.stop()
        assert Ollama(url).version() == "fake-1"  # still running: it is not ours
    finally:
        external.terminate()
        external.wait()


def test_not_installed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", "/nonexistent")
    monkeypatch.delenv("PHOTOMIND_OLLAMA_BIN", raising=False)
    monkeypatch.setattr(ollama_process, "candidate_paths", lambda: [])
    sup = OllamaSupervisor(tmp_path / "logs")
    assert sup.ensure_running(f"http://127.0.0.1:{_free_port()}") == "not_installed"


def test_crashing_binary_backs_off(tmp_path: Path) -> None:
    bad = tmp_path / "ollama"
    bad.write_text("#!/bin/sh\nexit 3\n")
    bad.chmod(0o755)
    sup = OllamaSupervisor(tmp_path / "logs")
    url = f"http://127.0.0.1:{_free_port()}"
    assert sup.ensure_running(url, str(bad)) == "failed"
    assert "code 3" in (sup.error or "")
    t = time.monotonic()
    assert sup.ensure_running(url, str(bad)) == "failed"  # within back-off: no new attempt
    assert time.monotonic() - t < 1
