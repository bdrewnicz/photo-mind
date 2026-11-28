"""Sidecar entry point.

Electron runs: `photomind serve --port 0 --token <random>`; we bind 127.0.0.1 only and
print `READY <port>` on stdout once the server is listening.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import socket
import sys
import threading
from pathlib import Path

import uvicorn

from photomind.core.logging import setup_logging
from photomind.core.paths import DataPaths, default_data_paths


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def serve(args: argparse.Namespace) -> None:
    from photomind.app import create_app

    paths = DataPaths(Path(args.data_dir).resolve()) if args.data_dir else default_data_paths()
    paths.ensure()
    setup_logging(paths.logs, logging.DEBUG if args.debug else logging.INFO)
    token = args.token or os.environ.get("PHOTOMIND_TOKEN") or None
    if token is None and not args.dev:
        print("refusing to start without --token (use --dev for local development)", file=sys.stderr)
        sys.exit(2)
    port = args.port or _free_port()
    cors = ["http://localhost:5173", "http://127.0.0.1:5173"] if args.dev else None
    app = create_app(paths, token, workers=args.workers, cors_origins=cors)

    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)
    server = uvicorn.Server(config)

    orig_startup = server.startup

    async def startup(sockets: list[socket.socket] | None = None) -> None:
        await orig_startup(sockets)
        print(f"READY {port}", flush=True)

    server.startup = startup  # type: ignore[method-assign]

    if args.exit_on_stdin_close:
        # Parent (Electron) died or closed the pipe: shut down gracefully.
        def watch_stdin() -> None:
            try:
                while sys.stdin.buffer.read(1024):
                    pass
            finally:
                server.should_exit = True

        threading.Thread(target=watch_stdin, name="pm-stdin-watch", daemon=True).start()
    server.run()


def openapi(args: argparse.Namespace) -> None:
    from photomind.app import create_app

    app = create_app(default_data_paths(), None, start_scheduler=False)
    out = json.dumps(app.openapi(), indent=2)
    if args.out:
        Path(args.out).write_text(out + "\n", encoding="utf-8")
    else:
        print(out)


def cli() -> None:
    ap = argparse.ArgumentParser(prog="photomind")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="run the API sidecar")
    s.add_argument("--port", type=int, default=0)
    s.add_argument("--token")
    s.add_argument("--data-dir")
    s.add_argument("--workers", type=int)
    s.add_argument("--dev", action="store_true", help="allow no token + CORS for Vite")
    s.add_argument("--debug", action="store_true")
    s.add_argument("--exit-on-stdin-close", action="store_true", help="used by the Electron supervisor")
    s.set_defaults(fn=serve)
    o = sub.add_parser("openapi", help="print the OpenAPI schema")
    o.add_argument("--out")
    o.set_defaults(fn=openapi)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    cli()
