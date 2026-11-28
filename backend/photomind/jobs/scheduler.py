"""Pipeline scheduler.

Threads:
- scan thread: processes queued scan requests (walk + diff), one root at a time
- pipeline thread: claims `ingest` jobs, runs them in a process pool, persists results
- embed thread: claims `embed_image` jobs and runs SigLIP 2 on the GPU (ONNX Runtime
  releases the GIL), only once the model is installed

The pipeline thread owns the only connection that writes pipeline results; the scan
thread writes file rows via its own connection (WAL + busy_timeout handle contention).
"""

from __future__ import annotations

import json
import logging
import os
import queue as pyqueue
import sqlite3
import threading
import time
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path
from typing import Any

from photomind.core import settings as app_settings
from photomind.core.events import EventBus
from photomind.core.paths import DataPaths
from photomind.db.connection import connect, transaction
from photomind.faces.clustering import assign_to_people, run_grouping
from photomind.faces.service import FaceService
from photomind.jobs import queue
from photomind.models.ollama import Ollama, OllamaError
from photomind.models.ollama_process import OllamaSupervisor
from photomind.pipeline.persist import apply_ingest
from photomind.pipeline.stages import describe as describe_stage
from photomind.pipeline.stages import embed_image
from photomind.pipeline.stages import faces as faces_stage
from photomind.pipeline.stages.ingest import ingest_file
from photomind.scanner.scan import ScanStats, scan_root
from photomind.search.service import AIService

log = logging.getLogger(__name__)

STAGES = ("ingest", "embed_image", "faces", "describe", "localize")
PROGRESS_INTERVAL_S = 0.5


def default_workers() -> int:
    return max(1, (os.cpu_count() or 2) - 1)


class Scheduler:
    def __init__(
        self,
        paths: DataPaths,
        bus: EventBus,
        ai: AIService,
        faces: FaceService,
        workers: int | None = None,
    ) -> None:
        self.paths = paths
        self.bus = bus
        self.ai = ai
        self.faces = faces
        self._grouping_dirty = True  # run grouping once the faces backlog drains
        self._vlm_wake = threading.Event()
        self.ollama = OllamaSupervisor(paths.logs)
        self.vlm_status: dict[str, Any] = {"reachable": False, "version": None, "model_present": False}
        self._group_lock = threading.Lock()
        self.workers = workers or default_workers()
        self._stop = threading.Event()
        self._scan_cancel = threading.Event()
        self._scan_requests: pyqueue.Queue[int] = pyqueue.Queue()
        self._paused: set[str] = set()
        self._wake = threading.Event()
        self._embed_wake = threading.Event()
        self._threads: list[threading.Thread] = []
        self._pool: ProcessPoolExecutor | None = None
        self._last_progress = 0.0
        self.current_scan: dict[str, Any] | None = None
        self.worker_id = f"pid{os.getpid()}"

    # ---------- lifecycle ----------
    def start(self) -> None:
        conn = connect(self.paths.db)
        try:
            n = queue.recover_expired(conn, all_leases=True)
            if n:
                log.info("recovered %d interrupted jobs", n)
            row = conn.execute("SELECT value FROM settings WHERE key='paused_stages'").fetchone()
            if row:
                self._paused = set(json.loads(row[0]))
            if self.ai.ready():
                embed_image.enqueue_missing(conn, self.ai.model_id)
            if self.faces.ready():
                faces_stage.enqueue_missing(conn, self.faces.model_id)
        finally:
            conn.close()
        for target, name in (
            (self._scan_loop, "scan"),
            (self._pipeline_loop, "pipeline"),
            (self._gpu_loop, "gpu"),
            (self._vlm_loop, "vlm"),
        ):
            t = threading.Thread(target=target, name=f"pm-{name}", daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self, timeout: float = 10.0) -> None:
        self._stop.set()
        self._scan_cancel.set()
        self._wake.set()
        self._embed_wake.set()
        self._vlm_wake.set()
        for t in self._threads:
            t.join(timeout=timeout)
        if self._pool is not None:
            self._pool.shutdown(wait=False, cancel_futures=True)
        self.ollama.stop()

    # ---------- control ----------
    def request_scan(self, root_id: int) -> None:
        self._scan_requests.put(root_id)

    def cancel_scan(self) -> None:
        self._scan_cancel.set()
        while not self._scan_requests.empty():
            try:
                self._scan_requests.get_nowait()
            except pyqueue.Empty:
                break

    def is_paused(self, stage: str) -> bool:
        return stage in self._paused

    def set_paused(self, stage: str, paused: bool) -> None:
        if paused:
            self._paused.add(stage)
        else:
            self._paused.discard(stage)
        conn = connect(self.paths.db)
        try:
            conn.execute(
                "INSERT INTO settings(key, value) VALUES('paused_stages', ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (json.dumps(sorted(self._paused)),),
            )
        finally:
            conn.close()
        self._wake.set()
        self._publish_progress(force=True)

    def wake(self) -> None:
        self._wake.set()
        self._embed_wake.set()
        self._vlm_wake.set()

    def on_model_installed(self) -> None:
        conn = connect(self.paths.db)
        try:
            if self.ai.ready():
                n = embed_image.enqueue_missing(conn, self.ai.model_id)
                log.info("queued %d photos for embedding", n)
            if self.faces.ready():
                n = faces_stage.enqueue_missing(conn, self.faces.model_id)
                log.info("queued %d photos for face analysis", n)
        finally:
            conn.close()
        self.wake()

    def regroup(self, *, reset: bool = False) -> None:
        """Run face grouping now (API-triggered); serialised with the GPU thread's runs."""
        conn = connect(self.paths.db)
        try:
            with self._group_lock:
                run_grouping(conn, self.faces.model_id, reset=reset)
        finally:
            conn.close()
        self.bus.publish("people.changed", {})

    @property
    def paused_stages(self) -> list[str]:
        return sorted(self._paused)

    # ---------- scan thread ----------
    def _scan_loop(self) -> None:
        conn = connect(self.paths.db)
        try:
            while not self._stop.is_set():
                try:
                    root_id = self._scan_requests.get(timeout=0.5)
                except pyqueue.Empty:
                    continue
                self._scan_cancel.clear()

                def progress(st: ScanStats, root_id: int = root_id) -> None:
                    self.current_scan = {"root_id": root_id, **st.__dict__}
                    self.bus.publish("scan.progress", self.current_scan)
                    self._wake.set()

                try:
                    st = scan_root(conn, root_id, self._scan_cancel.is_set, progress)
                    self.bus.publish("scan.finished", {"root_id": root_id, **st.__dict__})
                except Exception:
                    log.exception("scan failed for root %s", root_id)
                    self.bus.publish("scan.finished", {"root_id": root_id, "state": "failed"})
                finally:
                    self.current_scan = None
                    self._wake.set()
        finally:
            conn.close()

    # ---------- pipeline thread ----------
    def _new_pool(self) -> ProcessPoolExecutor:
        import multiprocessing as mp

        ctx = mp.get_context("spawn")  # safe with threads; same behaviour on all OSes
        return ProcessPoolExecutor(max_workers=self.workers, mp_context=ctx)

    def _file_abs_path(self, conn: sqlite3.Connection, file_id: int) -> tuple[str, int] | None:
        row = conn.execute(
            "SELECT r.path, f.rel_path, f.mtime_ns FROM files f "
            "JOIN library_roots r ON r.id=f.root_id WHERE f.id=?",
            (file_id,),
        ).fetchone()
        if row is None:
            return None
        return str(Path(row[0]) / row[1]), int(row[2])

    def _pipeline_loop(self) -> None:
        conn = connect(self.paths.db)
        self._pool = self._new_pool()
        inflight: dict[Future[dict[str, Any]], queue.Job] = {}
        max_inflight = self.workers * 3
        try:
            while not self._stop.is_set():
                # fill
                if not self.is_paused("ingest") and len(inflight) < max_inflight:
                    with transaction(conn):
                        jobs = queue.claim(conn, "ingest", max_inflight - len(inflight), self.worker_id)
                    for job in jobs:
                        loc = self._file_abs_path(conn, job.file_id) if job.file_id else None
                        if loc is None:
                            with transaction(conn):
                                queue.complete(conn, job.id)
                            continue
                        fut = self._pool.submit(ingest_file, loc[0], loc[1], str(self.paths.root))
                        inflight[fut] = job

                if not inflight:
                    self._publish_progress()
                    self._wake.wait(timeout=1.0)
                    self._wake.clear()
                    continue

                done, _ = wait(list(inflight), timeout=0.5, return_when=FIRST_COMPLETED)
                for fut in done:
                    job = inflight.pop(fut, None)
                    if job is None:  # already handled by a pool recreation
                        continue
                    try:
                        result = fut.result()
                    except BrokenProcessPool:
                        result = {"error": "worker crashed"}
                        log.error("worker pool crashed; recreating")
                        self._recreate_pool(conn, inflight)
                    except Exception as e:
                        result = {"error": f"{type(e).__name__}: {e}"}
                    try:
                        photo_id, is_new = apply_ingest(conn, job, result)
                        if is_new:
                            self.bus.publish("photo.added", {"photo_id": photo_id})
                            self._embed_wake.set()
                    except Exception:
                        log.exception("failed to persist job %s", job.id)
                self._publish_progress()
        finally:
            if inflight:
                with transaction(conn):
                    queue.release(conn, [j.id for j in inflight.values()])
            conn.close()

    def _recreate_pool(
        self, conn: sqlite3.Connection, inflight: dict[Future[dict[str, Any]], queue.Job]
    ) -> None:
        # Return other in-flight jobs to the queue (attempt counted), then restart the pool.
        with transaction(conn):
            for job in inflight.values():
                queue.fail(conn, job, "worker crashed", retryable=True)
        inflight.clear()
        if self._pool is not None:
            self._pool.shutdown(wait=False, cancel_futures=True)
        self._pool = self._new_pool()

    # ---------- GPU thread ----------
    def _embed_batch(self, conn: sqlite3.Connection) -> bool:
        if self.is_paused("embed_image") or not self.ai.ready():
            return False
        with transaction(conn):
            jobs = queue.claim(conn, "embed_image", embed_image.BATCH, self.worker_id)
        if not jobs:
            return False
        try:
            encoder = self.ai.image_encoder()
            ids, vecs = embed_image.run_batch(
                conn, self.paths, encoder, self.ai.model_row(conn), self.ai.model_id, jobs
            )
            self.ai.on_embedded(ids, vecs)
        except Exception as e:
            log.exception("embedding batch failed")
            with transaction(conn):
                for job in jobs:
                    queue.fail(conn, job, f"{type(e).__name__}: {e}", retryable=True)
            time.sleep(2.0)
        return True

    def _faces_batch(self, conn: sqlite3.Connection) -> bool:
        if self.is_paused("faces") or not self.faces.ready():
            return False
        with transaction(conn):
            jobs = queue.claim(conn, "faces", faces_stage.BATCH, self.worker_id)
        if not jobs:
            return False
        try:
            new_ids = faces_stage.run_batch(conn, self.paths, self.faces.backend(), jobs)
            if new_ids:
                with self._group_lock:
                    assign_to_people(conn, self.faces.model_id, new_ids)
                self._grouping_dirty = True
        except Exception as e:
            log.exception("faces batch failed")
            with transaction(conn):
                for job in jobs:
                    queue.fail(conn, job, f"{type(e).__name__}: {e}", retryable=True)
            time.sleep(2.0)
        return True

    def _gpu_loop(self) -> None:
        """One thread owns GPU work so models never compete for VRAM; stages alternate."""
        conn = connect(self.paths.db)
        try:
            while not self._stop.is_set():
                did_embed = self._embed_batch(conn)
                did_faces = self._faces_batch(conn)
                if did_embed or did_faces:
                    self._publish_progress()
                    continue
                if self._grouping_dirty and self.faces.ready() and not self.is_paused("faces"):
                    self._grouping_dirty = False
                    try:
                        with self._group_lock:
                            res = run_grouping(conn, self.faces.model_id)
                        if res.assigned or res.new_people:
                            self.bus.publish("people.changed", {})
                    except Exception:
                        log.exception("face grouping failed")
                    self._publish_progress(force=True)
                    continue
                self._embed_wake.wait(timeout=2.0)
                self._embed_wake.clear()
        finally:
            conn.close()

    # ---------- VLM thread (descriptions) ----------
    def _vlm_check(self, s: app_settings.AppSettings) -> Ollama | None:
        try:
            vlm = Ollama(s.vlm_url)
        except OllamaError as e:
            self.vlm_status = {"reachable": False, "version": None, "model_present": False, "error": str(e)}
            return None
        if s.describe_enabled and s.ollama_autostart:
            self.ollama.ensure_running(s.vlm_url, s.ollama_path)
        elif self.ollama.owned:
            self.ollama.stop()  # descriptions turned off: free the GPU memory we were using
        version = vlm.version()
        present = version is not None and vlm.has_model(s.vlm_model)
        was_ready = self.vlm_status.get("reachable") and self.vlm_status.get("model_present")
        self.vlm_status = {
            "reachable": version is not None,
            "version": version,
            "model_present": present,
            "server": self.ollama.state,
            "binary": self.ollama.binary,
            "error": self.ollama.error,
        }
        if present and not was_ready:
            self.bus.publish("vlm.ready", self.vlm_status)
        return vlm if present else None

    def _vlm_loop(self) -> None:
        """Descriptions run one photo at a time on a local Ollama server. Translations of
        captions (fast, user-visible) go first."""
        conn = connect(self.paths.db)
        last_check = 0.0
        last_enqueue = 0.0
        vlm: Ollama | None = None
        try:
            while not self._stop.is_set():
                s = app_settings.load(conn)
                now = time.monotonic()
                if now - last_check > (5 if vlm is None else 30):
                    vlm = self._vlm_check(s)  # may take a while if it starts Ollama
                    last_check = now
                    s = app_settings.load(conn)  # settings may have changed meanwhile
                if vlm is None or not s.describe_enabled:
                    self._vlm_wake.wait(timeout=5.0)
                    self._vlm_wake.clear()
                    continue
                client: Ollama = vlm
                if now - last_enqueue > 30:
                    describe_stage.enqueue_missing(conn, s.vlm_model)
                    describe_stage.enqueue_localize(conn, s.language)
                    last_enqueue = now
                did = False
                if not self.is_paused("localize"):
                    with transaction(conn):
                        jobs = queue.claim(conn, "localize", 1, self.worker_id)
                    for job in jobs:
                        did = True
                        if describe_stage.localize_one(conn, client, s.vlm_model, job, s.language):
                            self.bus.publish("photo.described", {"photo_id": job.photo_id})
                if not did and not self.is_paused("describe"):
                    with transaction(conn):
                        jobs = queue.claim(conn, "describe", 1, self.worker_id)
                    for job in jobs:
                        did = True
                        if describe_stage.describe_one(
                            conn, self.paths, client, s.vlm_model, job, s.language
                        ):
                            self.bus.publish("photo.described", {"photo_id": job.photo_id})
                        elif "not reachable" in str(
                            conn.execute("SELECT error FROM jobs WHERE id=?", (job.id,)).fetchone() or ""
                        ):
                            last_check = 0.0  # re-check the server before the next attempt
                            vlm = None
                if did:
                    self._publish_progress()
                else:
                    self._vlm_wake.wait(timeout=10.0)
                    self._vlm_wake.clear()
        finally:
            conn.close()

    # ---------- progress ----------
    def _publish_progress(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self._last_progress < PROGRESS_INTERVAL_S:
            return
        self._last_progress = now
        try:
            conn = connect(self.paths.db, readonly=True)
            try:
                summary = queue.summary(conn)
            finally:
                conn.close()
        except sqlite3.Error:
            return
        self.bus.publish(
            "jobs.progress",
            {
                "jobs": summary,
                "paused": self.paused_stages,
                "scan": self.current_scan,
                "vlm": self.vlm_status,
            },
        )
