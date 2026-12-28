"""Tests for DPAPI secret store, credential API endpoints, and ArUco detector options."""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from trackemcam.api import create_app
from trackemcam.config import SecretStore, dpapi_supported, resolve_credential
from trackemcam.engine.detectors import ArucoMarkerDetector, matches_prefix_filter
from trackemcam.engine.sources.capture import _inject_rtsp_credential


def test_secret_store_roundtrip_and_no_plaintext(tmp_path: Path) -> None:
    store_path = tmp_path / "secrets.dpapi.json"
    store = SecretStore(
        store_path,
        protect_fn=lambda b: bytes(x ^ 0x5A for x in b),
        unprotect_fn=lambda b: bytes(x ^ 0x5A for x in b),
    )
    ref = "dpapi:camera_test_01"
    store.set_secret(ref, "operator:S3cr3t@Pass:word")
    raw_text = store_path.read_text(encoding="utf-8")
    assert "S3cr3t" not in raw_text
    assert "operator" not in raw_text
    assert resolve_credential(ref, secret_store=store) == "operator:S3cr3t@Pass:word"

    injected = _inject_rtsp_credential(
        "rtsp://192.168.0.60:554/stream1",
        ref,
        secret_resolver=lambda r: resolve_credential(r, secret_store=store),
    )
    assert injected == "rtsp://operator:S3cr3t%40Pass%3Aword@192.168.0.60:554/stream1"

    assert store.delete_secret(ref) is True
    assert resolve_credential(ref, secret_store=store) is None


@pytest.mark.skipif(not dpapi_supported(), reason="Windows DPAPI test requires win32")
def test_camera_credentials_and_settings_api(tmp_path: Path) -> None:
    app = create_app(
        db_path=tmp_path / "api.sqlite3",
        evidence_dir=tmp_path / "evidence",
        config_path=Path("config/config.example.json"),
        auto_start_engine=False,
        start_outbox_worker=False,
    )
    with TestClient(app) as client:
        cams = client.get("/api/cameras").json()
        cam_id = cams[0]["cameraId"]

        res = client.put(
            f"/api/cameras/{cam_id}/credentials",
            json={"username": "camuser", "password": "MyRealPassword!1"},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["credentialPresent"] is True
        assert body["credentialBackend"] == "dpapi"
        assert "MyRealPassword" not in json.dumps(body)

        # Ensure ciphertext file exists and contains no plaintext secret.
        secret_file = tmp_path / "secrets.dpapi.json"
        assert secret_file.exists()
        assert "MyRealPassword" not in secret_file.read_text(encoding="utf-8")

        # Exported config JSON must contain only credentialRef, never the password.
        exported = client.post("/api/config/export").text
        assert "MyRealPassword" not in exported
        assert body["credentialRef"] in exported

        # Clear credentials.
        cleared = client.delete(f"/api/cameras/{cam_id}/credentials")
        assert cleared.status_code == 200
        assert cleared.json()["credentialPresent"] is False

        # Global settings update endpoint.
        sres = client.put(
            "/api/settings",
            json={
                "mode": "local",
                "globalPrefixFilter": "PALLET_ID_",
                "evidence": {
                    "captureCrop": True,
                    "captureFrame": False,
                    "retentionDays": 14,
                    "storagePath": "data/evidence",
                },
            },
        )
        assert sres.status_code == 200
        assert sres.json()["settings"]["globalPrefixFilter"] == "PALLET_ID_"


def test_aruco_custom_prefix_dict_250_and_inverted() -> None:
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_250)
    marker = cv2.aruco.generateImageMarker(dictionary, 7, 160)
    canvas = np.full((320, 320, 3), 255, dtype=np.uint8)
    bgr = cv2.cvtColor(marker, cv2.COLOR_GRAY2BGR)
    canvas[80:240, 80:240] = bgr

    det = ArucoMarkerDetector(
        dictionary_name="DICT_4X4_250",
        payload_prefix="PALLET_ID_",
        detect_inverted=True,
    )
    hits = det.detect(canvas)
    assert len(hits) == 1
    assert hits[0].payload == "PALLET_ID_7"
    assert matches_prefix_filter(hits[0].payload, camera_prefix=None, global_prefix="PALLET_ID_") is True

    # Inverted marker on dark background.
    inverted = cv2.bitwise_not(canvas)
    inv_hits = det.detect(inverted)
    assert len(inv_hits) == 1
    assert inv_hits[0].payload == "PALLET_ID_7"
