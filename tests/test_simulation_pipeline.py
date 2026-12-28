"""End-to-end simulation -> OpenCV QR detection -> zone event -> SHA-256 evidence test."""

from __future__ import annotations

import hashlib
from pathlib import Path

from trackemcam.config import load_config_file
from trackemcam.engine import EvidenceStore, ZoneTracker
from trackemcam.engine.detectors import QrDetector
from trackemcam.engine.sources import SimulationSource
from trackemcam.storage import Database, Repository


def test_simulation_detects_qr_and_persists_verified_evidence(tmp_path: Path) -> None:
    cfg = load_config_file(Path("config/config.example.json"))
    cam = cfg.cameras[0]

    db = Database(tmp_path / "sim.sqlite3")
    repo = Repository(db)
    repo.apply_config(cfg)
    ev_store = EvidenceStore(tmp_path / "evidence", cfg.settings.evidence)
    source = SimulationSource(cam.cameraId, cam.source)
    detector = QrDetector()
    tracker = ZoneTracker(cam, config_revision=repo.get_config_revision(), enter_confirm_frames=1)

    try:
        source.open()
        found_entered = False
        for i in range(0, 120, 4):
            frame = source.render_at(i, timestamp_iso=f"2026-12-28T05:00:{i // 2:02d}.000Z")
            dets = detector.detect(frame.image)
            transitions = tracker.process_frame(dets, timestamp_iso=frame.timestamp_iso, monotonic_now=float(i) * 0.2)
            for tr in transitions:
                if tr.event.eventType == "zone.entered":
                    bbox = tr.detection.bbox_norm if tr.detection else None
                    ev_items = ev_store.save_snapshots(frame.image, event_id=tr.event.eventId, bbox_norm=bbox)
                    assert ev_items
                    tr.event.evidenceReference = ev_items[0]["evidence_id"]
                    repo.record_event(tr.event, detector_type=tr.detector_type, evidence_items=ev_items)
                    saved_bytes = ev_store.read_bytes(ev_items[0]["relative_path"])
                    assert saved_bytes is not None
                    assert hashlib.sha256(saved_bytes).hexdigest() == ev_items[0]["sha256"]
                    found_entered = True
                    break
            if found_entered:
                break

        assert found_entered, "Expected real OpenCV QR detection inside a simulated zone"
        events = repo.list_events()
        assert len(events) == 1
        assert events[0]["event"]["qrPayload"] in {"TAG_00042", "TAG_00088"}
        assert events[0]["event"]["schema"] == "trackemcam-observation"

        # Verify expiry sweep removes file without deleting immutable event row.
        purged = ev_store.purge_expired(repo, now_iso="2099-01-01T00:00:00.000Z")
        assert purged == 1
        assert len(repo.list_events()) == 1
        assert repo.list_events()[0]["evidence"][0]["purged_at"] is not None
    finally:
        source.close()
        db.close()
