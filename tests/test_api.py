"""Smoke tests for FastAPI REST endpoints."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from trackemcam.api import create_app


def test_api_health_cameras_config_and_diagnostics(tmp_path: Path) -> None:
    app = create_app(
        db_path=tmp_path / "api.sqlite3",
        evidence_dir=tmp_path / "evidence",
        config_path=Path("config/config.example.json"),
        auto_start_engine=False,
        start_outbox_worker=False,
    )
    with TestClient(app) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["mode"] == "SIM"

        cams = client.get("/api/cameras")
        assert cams.status_code == 200
        assert len(cams.json()) == 1
        cam_id = cams.json()[0]["cameraId"]

        cloned = client.post(f"/api/cameras/{cam_id}/clone")
        assert cloned.status_code == 201
        assert len(client.get("/api/cameras").json()) == 2

        exported = client.post("/api/config/export")
        assert exported.status_code == 200
        payload = exported.json()
        assert payload["schema"] == "trackemcam-config"

        diff = client.post("/api/config/diff", json=payload)
        assert diff.status_code == 200

        bad_payload = dict(payload)
        bad_payload["secret"] = "leak"
        rejected = client.post("/api/config/import", json=bad_payload)
        assert rejected.status_code == 400

        diag = client.get("/api/diagnostics")
        assert diag.status_code == 200
        assert diag.json()["database"]["journalMode"].lower() == "wal"

        outbox = client.get("/api/outbox")
        assert outbox.status_code == 200
        assert "summary" in outbox.json()
