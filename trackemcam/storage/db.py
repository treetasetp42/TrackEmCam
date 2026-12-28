"""Single WAL-mode SQLite database manager and versioned schema migrations."""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from trackemcam.config.schema import utc_now_iso

MIGRATION_1_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version     INTEGER PRIMARY KEY,
    applied_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_settings (
    key         TEXT PRIMARY KEY,
    value_json  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cameras (
    camera_id           TEXT PRIMARY KEY,
    name                TEXT NOT NULL,
    station_id          TEXT NOT NULL DEFAULT '',
    enabled             INTEGER NOT NULL DEFAULT 1,
    source_type         TEXT NOT NULL CHECK (source_type IN ('rtsp', 'webcam', 'video_file', 'simulation')),
    source_config_json  TEXT NOT NULL,
    detectors_json      TEXT NOT NULL,
    prefix_filter       TEXT,
    credential_ref      TEXT,
    config_revision     TEXT NOT NULL,
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS zones (
    zone_id         TEXT PRIMARY KEY,
    camera_id       TEXT NOT NULL REFERENCES cameras(camera_id) ON DELETE CASCADE,
    name            TEXT NOT NULL,
    geometry_type   TEXT NOT NULL CHECK (geometry_type IN ('polygon', 'rectangle')),
    points_json     TEXT NOT NULL,
    color_hex       TEXT NOT NULL DEFAULT '#38bdf8',
    metadata_json   TEXT NOT NULL DEFAULT '{}',
    enabled         INTEGER NOT NULL DEFAULT 1,
    sort_order      INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    event_id            TEXT PRIMARY KEY,
    schema_name         TEXT NOT NULL DEFAULT 'trackemcam-observation',
    schema_version      INTEGER NOT NULL DEFAULT 1,
    event_type          TEXT NOT NULL CHECK (event_type IN ('zone.entered', 'zone.exited', 'tracking.lost')),
    camera_id           TEXT NOT NULL,
    camera_name         TEXT NOT NULL,
    station_id          TEXT NOT NULL,
    zone_id             TEXT NOT NULL,
    zone_name           TEXT NOT NULL,
    qr_payload          TEXT NOT NULL,
    detector_type       TEXT NOT NULL,
    observed_at         TEXT NOT NULL,
    confirmed_at        TEXT NOT NULL,
    config_revision     TEXT NOT NULL,
    evidence_reference  TEXT,
    payload_json        TEXT NOT NULL,
    created_at          TEXT NOT NULL
);

CREATE TRIGGER IF NOT EXISTS trg_events_no_update
BEFORE UPDATE ON events
BEGIN
    SELECT RAISE(ABORT, 'events table is immutable');
END;

CREATE TRIGGER IF NOT EXISTS trg_events_no_delete
BEFORE DELETE ON events
BEGIN
    SELECT RAISE(ABORT, 'events table is immutable');
END;

CREATE TABLE IF NOT EXISTS evidence (
    evidence_id     TEXT PRIMARY KEY,
    event_id        TEXT NOT NULL REFERENCES events(event_id) ON DELETE RESTRICT,
    kind            TEXT NOT NULL CHECK (kind IN ('crop', 'frame')),
    relative_path   TEXT NOT NULL,
    mime_type       TEXT NOT NULL,
    byte_size       INTEGER NOT NULL,
    sha256          TEXT NOT NULL CHECK (length(sha256) = 64),
    width           INTEGER NOT NULL,
    height          INTEGER NOT NULL,
    created_at      TEXT NOT NULL,
    expires_at      TEXT,
    purged_at       TEXT
);

CREATE TABLE IF NOT EXISTS destinations (
    destination_id      TEXT PRIMARY KEY,
    name                TEXT NOT NULL,
    adapter_type        TEXT NOT NULL CHECK (adapter_type IN ('local_only', 'http_receiver_v1', 'generic_webhook', 'mqtt')),
    base_url            TEXT,
    enabled             INTEGER NOT NULL DEFAULT 1,
    tls_verify          INTEGER NOT NULL DEFAULT 1 CHECK (tls_verify = 1),
    allow_redirects     INTEGER NOT NULL DEFAULT 0 CHECK (allow_redirects = 0),
    timeout_seconds     REAL NOT NULL DEFAULT 10.0,
    retry_policy_json   TEXT NOT NULL,
    credential_ref      TEXT,
    config_json         TEXT NOT NULL DEFAULT '{}',
    config_revision     TEXT NOT NULL,
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS delivery_outbox (
    event_id            TEXT NOT NULL REFERENCES events(event_id) ON DELETE RESTRICT,
    destination_id      TEXT NOT NULL REFERENCES destinations(destination_id) ON DELETE RESTRICT,
    bound_base_url      TEXT NOT NULL,
    idempotency_key     TEXT NOT NULL,
    status              TEXT NOT NULL CHECK (status IN ('queued', 'retrying', 'accepted', 'needs_review', 'skipped')),
    attempt_count       INTEGER NOT NULL DEFAULT 0,
    next_attempt_at     TEXT,
    last_http_status    INTEGER,
    last_error          TEXT,
    remote_receipt_json TEXT,
    accepted_at         TEXT,
    locked_by           TEXT,
    locked_until        TEXT,
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL,
    PRIMARY KEY (event_id, destination_id)
);

CREATE TABLE IF NOT EXISTS delivery_attempts (
    attempt_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id            TEXT NOT NULL,
    destination_id      TEXT NOT NULL,
    attempt_number      INTEGER NOT NULL,
    request_method      TEXT NOT NULL CHECK (request_method IN ('POST', 'GET')),
    request_url         TEXT NOT NULL,
    started_at          TEXT NOT NULL,
    completed_at        TEXT NOT NULL,
    duration_ms         INTEGER NOT NULL,
    http_status         INTEGER,
    outcome             TEXT NOT NULL CHECK (outcome IN (
                            'accepted', 'receipt_confirmed', 'retryable_error',
                            'permanent_error', 'timeout', 'tls_error', 'redirect_blocked'
                        )),
    error_detail        TEXT,
    response_snippet    TEXT,
    FOREIGN KEY (event_id, destination_id)
        REFERENCES delivery_outbox(event_id, destination_id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_zones_camera_id ON zones(camera_id);
CREATE INDEX IF NOT EXISTS idx_events_confirmed_at ON events(confirmed_at DESC);
CREATE INDEX IF NOT EXISTS idx_events_camera_zone ON events(camera_id, zone_id, confirmed_at DESC);
CREATE INDEX IF NOT EXISTS idx_events_payload ON events(qr_payload);
CREATE INDEX IF NOT EXISTS idx_evidence_event_id ON evidence(event_id);
CREATE INDEX IF NOT EXISTS idx_evidence_expires_at ON evidence(expires_at) WHERE purged_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_outbox_pending ON delivery_outbox(status, next_attempt_at) WHERE status IN ('queued', 'retrying');
CREATE INDEX IF NOT EXISTS idx_attempts_event_dest ON delivery_attempts(event_id, destination_id, attempt_number);
"""

MIGRATIONS: list[tuple[int, str]] = [
    (1, MIGRATION_1_SQL),
]


class Database:
    """Thread-safe WAL-mode SQLite database handle."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = self._open_connection()
        self.migrate()

    def _open_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(
            str(self.path),
            timeout=10.0,
            isolation_level=None,
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = NORMAL;")
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA busy_timeout = 5000;")
        return conn

    def migrate(self) -> None:
        with self._lock:
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);"
            )
            applied = {
                row["version"]
                for row in self._conn.execute("SELECT version FROM schema_migrations").fetchall()
            }
            for version, sql in MIGRATIONS:
                if version not in applied:
                    self._conn.executescript(sql)
                    self._conn.execute(
                        "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                        (version, utc_now_iso()),
                    )
                    # Re-apply connection pragmas after executescript.
                    self._conn.execute("PRAGMA journal_mode = WAL;")
                    self._conn.execute("PRAGMA foreign_keys = ON;")

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE;")
            try:
                yield self._conn
            except Exception:
                self._conn.execute("ROLLBACK;")
                raise
            else:
                self._conn.execute("COMMIT;")

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            yield self._conn

    def diagnostics(self) -> dict[str, object]:
        with self.read() as conn:
            journal_mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
            integrity = conn.execute("PRAGMA quick_check;").fetchone()[0]
            fk_enabled = conn.execute("PRAGMA foreign_keys;").fetchone()[0]
            counts = {}
            for tbl in ("cameras", "zones", "events", "evidence", "destinations", "delivery_outbox", "delivery_attempts"):
                counts[tbl] = conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
        wal_path = self.path.with_name(self.path.name + "-wal")
        shm_path = self.path.with_name(self.path.name + "-shm")
        return {
            "dbPath": str(self.path),
            "journalMode": str(journal_mode),
            "foreignKeys": bool(fk_enabled),
            "integrity": str(integrity),
            "dbBytes": self.path.stat().st_size if self.path.exists() else 0,
            "walBytes": wal_path.stat().st_size if wal_path.exists() else 0,
            "shmBytes": shm_path.stat().st_size if shm_path.exists() else 0,
            "tableCounts": counts,
        }

    def close(self) -> None:
        with self._lock:
            self._conn.close()
