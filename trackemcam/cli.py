"""Command-line entry point for running TrackEmCam locally."""

from __future__ import annotations

import argparse

import uvicorn

from trackemcam.api import create_app


def main() -> None:
    parser = argparse.ArgumentParser(description="TrackEmCam standalone camera monitoring console")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8080, help="Bind port (default: 8080)")
    parser.add_argument("--db", default="data/trackemcam.sqlite3", help="SQLite WAL database path")
    parser.add_argument("--evidence-dir", default="data/evidence", help="Evidence snapshot storage path")
    parser.add_argument("--config", default="config/config.example.json", help="Initial seed config JSON path")
    parser.add_argument("--no-autostart", action="store_true", help="Do not automatically start cameras on boot")
    args = parser.parse_args()

    app = create_app(
        db_path=args.db,
        evidence_dir=args.evidence_dir,
        config_path=args.config,
        auto_start_engine=not args.no_autostart,
    )
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
