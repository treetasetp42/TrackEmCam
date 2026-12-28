"""Tests for single WAL-mode SQLite schema, immutability triggers, and composite outbox keys."""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path
from uuid import uuid4

import pytest

from trackemcam.config import (
    DestinationConfig,
    ObservationEventV1,
    load_config_file,
)
from trackemcam.storage import Database, Repository


def _sample_event(camera_id: str = "cam-sim-01", zone_id: str = "11111111-1111-4111-8111-111111111101") -> ObservationEventV1:
    return ObservationEventV1(
        eventId=str(uuid4()),
        eventType="zone.entered",
        cameraId=camera_id,
        cameraName="Simulated Front Camera",
        stationId="Area 1",
        zoneId=zone_id,
        zoneName="Drop Zone A",
        qrPayload="TAG_00042",
        observedAt="2026-12-28T05:00:00.000Z",
        confirmedAt="2026-12-28T05:00:00.700Z",
        configRevision="abc123def4567890",
        evidenceReference=None,
    )


def test_wal_mode_and_tables_exist(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.sqlite3")
    try:
        diag = db.diagnostics()
        assert diag["journalMode"].lower() == "wal"
        assert diag["foreignKeys"] is True
        assert diag["integrity"] == "ok"
        assert set(diag["tableCounts"].keys()) == {
            "cameras",
            "zones",
            "events",
            "evidence",
            "destinations",
            "delivery_outbox",
            "delivery_attempts",
        }
    finally:
        db.close()


def test_events_table_is_immutable(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.sqlite3")
    repo = Repository(db)
    try:
        cfg = load_config_file(Path("config/config.example.json"))
        repo.apply_config(cfg)
        ev = _sample_event()
        repo.record_event(ev, detector_type="qr")

        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            with db.transaction() as conn:
                conn.execute("UPDATE events SET qr_payload = 'TAMPERED' WHERE event_id = ?", (ev.eventId,))

        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            with db.transaction() as conn:
                conn.execute("DELETE FROM events WHERE event_id = ?", (ev.eventId,))
    finally:
        db.close()


def test_outbox_composite_pk_and_evidence_metadata(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.sqlite3")
    repo = Repository(db)
    try:
        cfg = load_config_file(Path("config/config.example.json"))
        cfg.destinations.append(
            DestinationConfig(
                destinationId="webhook-a",
                name="Webhook A",
                adapterType="http_receiver_v1",
                baseUrl="https://receiver-a.example.test",
            )
        )
        cfg.destinations.append(
            DestinationConfig(
                destinationId="webhook-b",
                name="Webhook B",
                adapterType="http_receiver_v1",
                baseUrl="https://receiver-b.example.test",
            )
        )
        repo.apply_config(cfg)

        ev = _sample_event()
        fake_bytes = b"jpeg-bytes"
        sha = hashlib.sha256(fake_bytes).hexdigest()
        enqueued = repo.record_event(
            ev,
            detector_type="qr",
            evidence_items=[
                {
                    "evidence_id": str(uuid4()),
                    "kind": "crop",
                    "relative_path": "2026-12-28/sample.jpg",
                    "mime_type": "image/jpeg",
                    "byte_size": len(fake_bytes),
                    "sha256": sha,
                    "width": 120,
                    "height": 120,
                    "expires_at": "2027-01-11T05:00:00.000Z",
                }
            ],
        )
        assert sorted(enqueued) == ["webhook-a", "webhook-b"]

        events = repo.list_events()
        assert len(events) == 1
        assert events[0]["evidence"][0]["sha256"] == sha
        assert len(events[0]["deliveries"]) == 3  # local-default + webhook-a + webhook-b

        # Composite PK prevents duplicate (event_id, destination_id) rows.
        with pytest.raises(sqlite3.IntegrityError):
            with db.transaction() as conn:
                conn.execute(
                    """
                    INSERT INTO delivery_outbox (
                        event_id, destination_id, bound_base_url, idempotency_key,
                        status, attempt_count, created_at, updated_at
                    ) VALUES (?, 'webhook-a', 'https://x', ?, 'queued', 0, 't', 't')
                    """,
                    (ev.eventId, ev.eventId),
                )
    finally:
        db.close()
