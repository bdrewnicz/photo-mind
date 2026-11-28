"""Start a local Ollama server automatically, on any OS.

Policy:
- If an Ollama server already answers on the configured loopback URL, use it as is
  (it belongs to the user; we never stop it).
- Otherwise find the `ollama` binary and start `ollama serve` bound to that loopback
  address with cloud features disabled. We own that process: it is restarted if it dies
  and stopped when PhotoMind exits.
"""

from __future__ import annotations

import logging
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

from photomind.models.ollama import Ollama

log = logging.getLogger(__name__)

START_TIMEOUT_S = 30.0
RESTART_BACKOFF_S = (5, 15, 60, 300)


def candidate_paths() -> list[Path]:
    """Standard install locations per OS (checked after settings, env and PATH)."""
    home = Path.home()
    exe = "ollama.exe" if sys.platform == "win32" else "ollama"
    if sys.platform == "win32":
        local = Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local"))
        program_files = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
        return [local / "Programs" / "Ollama" / exe, program_files / "Ollama" / exe]
    if sys.platform == "darwin":
        return [
            Path("/Applications/Ollama.app/Contents/Resources/ollama"),
            home / "Applications/Ollama.app/Contents/Resources/ollama",
            Path("/opt/homebrew/bin/ollama"),
            Path("/usr/local/bin/ollama"),
        ]
    return [
        Path("/usr/local/bin/ollama"),
        Path("/usr/bin/ollama"),
        home / ".local/ollama/bin/ollama",
        home / ".local/bin/ollama",
    ]


def find_binary(configured: str | None = None) -> Path | None:
    for c in (configured, os.environ.get("PHOTOMIND_OLLAMA_BIN")):
        if c and Path(c).expanduser().is_file():
            return Path(c).expanduser()
    on_path = shutil.which("ollama")
    if on_path:
        return Path(on_path)
    return next((p for p in candidate_paths() if p.is_file()), None)


class OllamaSupervisor:
    def __init__(self, log_dir: Path) -> None:
        self.log_dir = log_dir
        self._proc: subprocess.Popen[bytes] | None = None
        self._lock = threading.Lock()
        self._failures = 0
        self._next_try = 0.0
        self.state = "unknown"  # external|started|starting|not_installed|failed|disabled|unknown
        self.binary: str | None = None
        self.error: str | None = None

    @property
    def owned(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def ensure_running(self, url: str, configured_bin: str | None = None) -> str:
        """Make sure a server answers at `url`. Safe to call often (rate-limited)."""
        with self._lock:
            if Ollama(url).version() is not None:
                if not self.owned:
                    self.state = "external"
                return self.state
            if time.monotonic() < self._next_try:
                return self.state
            binary = find_binary(configured_bin)
            if binary is None:
                self.state, self.binary, self.error = "not_installed", None, None
                self._next_try = time.monotonic() + 30
                return self.state
            self.binary = str(binary)
            self._stop_owned()
            self.state = "starting"
            try:
                self._proc = self._spawn(binary, url)
            except OSError as e:
                return self._failed(f"could not start Ollama: {e}")
            deadline = time.monotonic() + START_TIMEOUT_S
            while time.monotonic() < deadline:
                if self._proc.poll() is not None:
                    return self._failed(f"Ollama exited with code {self._proc.returncode} (see ollama.log)")
                if Ollama(url).version() is not None:
                    log.info("started Ollama (%s, pid %s)", binary, self._proc.pid)
                    self.state, self.error, self._failures = "started", None, 0
                    return self.state
                time.sleep(0.25)
            return self._failed("Ollama did not respond within 30 s")

    def _failed(self, msg: str) -> str:
        log.warning(msg)
        self._stop_owned()
        self.state, self.error = "failed", msg
        delay = RESTART_BACKOFF_S[min(self._failures, len(RESTART_BACKOFF_S) - 1)]
        self._failures += 1
        self._next_try = time.monotonic() + delay
        return self.state

    def _spawn(self, binary: Path, url: str) -> subprocess.Popen[bytes]:
        u = urlparse(url)
        env = {
            **os.environ,
            "OLLAMA_HOST": f"{u.hostname}:{u.port or 11434}",
            "OLLAMA_NO_CLOUD": "1",  # never use Ollama's cloud models / features
        }
        self.log_dir.mkdir(parents=True, exist_ok=True)
        out = open(self.log_dir / "ollama.log", "ab")  # noqa: SIM115 (lives as long as the process)
        kwargs: dict[str, object] = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW  # type: ignore[attr-defined]
        return subprocess.Popen(
            [str(binary), "serve"],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=out,
            **kwargs,  # type: ignore[call-overload]
        )

    def _stop_owned(self) -> None:
        p = self._proc
        self._proc = None
        if p is None or p.poll() is not None:
            return
        try:
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/pid", str(p.pid), "/T", "/F"], capture_output=True, check=False)
            else:
                p.send_signal(signal.SIGTERM)
            p.wait(timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            p.kill()

    def stop(self) -> None:
        """Stop Ollama only if PhotoMind started it."""
        with self._lock:
            if self.owned:
                log.info("stopping Ollama we started")
            self._stop_owned()
            if self.state == "started":
                self.state = "unknown"
